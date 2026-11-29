"""Controlled PDF-D G faults. Source truth is supplied by the clean drawing audit."""

from __future__ import annotations

from dataclasses import replace
import io
import re
from pathlib import Path

from . import layer_faults as layer


FAULTS = (
    "missing_tounicode", "broken_tounicode", "visual_order", "number_direction",
    "subset_without_cmap", "unembedded_font", "invisible_text", "white_text",
    "text_under_image", "inherited_boxes", "rotated_page", "mixed_scanned",
)
RASTER_DPI = 144


def _font_objects(writer):
    seen = set()
    for page in writer.pages:
        resources = page.get("/Resources")
        if resources is None:
            continue
        fonts = resources.get_object().get("/Font", {})
        for ref in fonts.get_object().values() if hasattr(fonts, "get_object") else fonts.values():
            obj = ref.get_object()
            key = getattr(getattr(obj, "indirect_reference", None), "idnum", id(obj))
            if key not in seen:
                seen.add(key)
                yield obj


def _descriptors(font):
    fonts = font.get("/DescendantFonts") or (font,)
    for part in fonts:
        face = part.get_object()
        if "/FontDescriptor" in face:
            yield face["/FontDescriptor"]


def _broken_map(data):
    """Change destinations inside the CMap operators while keeping their code ranges."""
    total = 0
    operators = re.compile(rb"(beginbfchar|beginbfrange)\b(.*?)\bendbf(?:char|range)", re.S)

    def block(match):
        nonlocal total
        code_count = 1 if match[1] == b"beginbfchar" else 2
        # Real producer CMaps use a single mapping per row. An array can run
        # across rows, so split entries by their terminating hex value/array.
        groups = re.compile((rb"(<[a-fA-F0-9]+>\s*)" * code_count) +
                            rb"(\[\s*(?:<[a-fA-F0-9]+>\s*)+\]|<[a-fA-F0-9]+>)")

        def alter(entry):
            nonlocal total
            prefix = b"".join(entry.groups()[:code_count])
            targets = entry[code_count+1]

            def replace_hebrew(token):
                nonlocal total
                value = token[0][1:-1]
                if not re.search(rb"05[DE][0-9A-Fa-f]", value, re.I):
                    return token[0]
                total += 1
                return b"<" + re.sub(rb"05[DE][0-9A-Fa-f]", b"003F", value, flags=re.I) + b">"

            return prefix + re.sub(rb"<[a-fA-F0-9]+>", replace_hebrew, targets)

        return match[0][:len(match[1])] + groups.sub(alter, match[2]) + match[0][len(match[1])+len(match[2]):]

    return operators.sub(block, data), total


def _writer(path):
    from pypdf import PdfWriter

    return PdfWriter(clone_from=str(path))


def _save(writer, dest):
    with dest.open("wb") as stream:
        writer.write(stream)


def _replace_stream(writer, data):
    from pypdf.generic import DecodedStreamObject

    stream = DecodedStreamObject()
    stream.set_data(data)
    return writer._add_object(stream)


def _font_mutation(source, dest, fault):
    from fontTools.ttLib import TTFont
    from pypdf.generic import NameObject

    writer = _writer(source)
    changed = 0
    seen = set()
    for font in _font_objects(writer):
        if fault in {"missing_tounicode", "broken_tounicode"}:
            if "/ToUnicode" not in font:
                continue
            if fault == "missing_tounicode":
                del font["/ToUnicode"]
                changed += 1
            else:
                data, edits = _broken_map(font["/ToUnicode"].get_data())
                if edits:
                    font[NameObject("/ToUnicode")] = _replace_stream(writer, data)
                    changed += edits
            continue
        for desc in _descriptors(font):
            marker = id(desc)
            if marker in seen:
                continue
            seen.add(marker)
            if fault == "unembedded_font":
                for key in ("/FontFile", "/FontFile2", "/FontFile3"):
                    if key in desc:
                        del desc[key]
                        changed += 1
            elif "/FontFile2" in desc:
                with TTFont(io.BytesIO(desc["/FontFile2"].get_data()), recalcTimestamp=False) as glyphs:
                    if "cmap" not in glyphs:
                        continue
                    glyphs.getGlyphOrder()
                    del glyphs["cmap"]
                    raw = io.BytesIO()
                    glyphs.save(raw)
                stream = _replace_stream(writer, raw.getvalue())
                stream.get_object()[NameObject("/Length1")] = _pdf_int(len(raw.getvalue()))
                desc[NameObject("/FontFile2")] = stream
                changed += 1
    if not changed:
        raise ValueError(f"No supported objects to change for {fault}")
    _save(writer, dest)
    return changed


def _pdf_int(value):
    from pypdf.generic import NumberObject
    return NumberObject(value)


def _layout(source, dest, fault):
    from pypdf.generic import NameObject, RectangleObject

    writer = _writer(source)
    if fault == "rotated_page":
        writer.pages[1].rotate(90)
    else:
        root = writer.root_object["/Pages"]
        media, crop = list(writer.pages[0].mediabox), list(writer.pages[0].cropbox)
        if any(list(p.mediabox) != media or list(p.cropbox) != crop for p in writer.pages):
            raise ValueError("Common inherited box requires equal source pages")
        root[NameObject("/MediaBox")] = RectangleObject(media)
        root[NameObject("/CropBox")] = RectangleObject(crop)
        for page in writer.pages:
            page.pop(NameObject("/MediaBox"), None)
            page.pop(NameObject("/CropBox"), None)
    _save(writer, dest)
    if fault == "inherited_boxes":
        from pypdf import PdfReader
        pages = PdfReader(dest).trailer["/Root"]["/Pages"]
        if any(name in ref.get_object() for ref in pages["/Kids"] for name in ("/MediaBox", "/CropBox")):
            raise ValueError("A page box did not remain inherited")
    return 1


def _rasterize(source, dest, *, underlying=None, one_page=None):
    import fitz

    with fitz.open(source) as clean, fitz.open(underlying or source) as output:
        for i, src in enumerate(clean):
            if one_page is not None and i != one_page:
                continue
            pix = src.get_pixmap(dpi=RASTER_DPI, alpha=False)
            if one_page is not None:
                output.delete_page(i)
                page = output.new_page(i, width=src.rect.width, height=src.rect.height)
                page.insert_image(page.rect, stream=pix.tobytes("jpeg", jpg_quality=83))
            else:
                page = output[i]
                page.insert_image(page.rect, pixmap=pix, overlay=True)
        output.save(dest, deflate=True, garbage=3)
    return 1 if one_page is not None else 2


def _white_or_invisible(source, dest, font, invisible):
    import fitz

    with fitz.open(source) as pdf:
        page = pdf[0]
        page.insert_text((36, 24), "PDF-D rehearsal 87", fontname="FixtureHeebo", fontfile=str(font),
                         fontsize=8, color=(1, 1, 1), render_mode=3 if invisible else 0)
        pdf.save(dest, garbage=3, deflate=True)
    return 1


def _reverse_numbers(lines, truth):
    changed = 0
    for line in lines:
        for token in truth["numbers"]:
            l, b, r, t = token["box"]
            slots = [i for i, c in enumerate(line.chars) if c.text.isdecimal() and
                     l <= (c.x0+c.x1)/2 <= r and b-2.5 <= (c.y0+c.y1)/2 <= t+2.5]
            if len(slots) < 2:
                continue
            text = [line.chars[i].text for i in slots]
            if text == text[::-1]:
                continue
            for i, symbol in zip(slots, reversed(text), strict=True):
                line.chars[i] = replace(line.chars[i], text=symbol)
            changed += 1
    return changed


def _layer_fault(source, dest, font, fault, truth, scratch):
    pages = []
    changed = 0
    for ref, chars in zip(truth["pages"], layer.read_chars(source), strict=True):
        lines = layer.lines_from_chars(chars)
        if fault == "visual_order":
            changed += layer.visual_order(lines)
        elif fault == "number_direction":
            changed += _reverse_numbers(lines, ref)
        pages.append((ref["media_box"][2], ref["media_box"][3], lines))
    if fault in {"visual_order", "number_direction"} and not changed:
        raise ValueError(f"Fault made no change: {fault}")
    backing, text_pdf = scratch/"visible.pdf", scratch/"layer.pdf"
    layer.rasterised(source, backing, dpi=RASTER_DPI)
    layer.write_layer(pages, font, text_pdf)
    layer.merge(backing, text_pdf, dest)
    return changed


def _visible_difference(original, changed, fault):
    import fitz
    import numpy as np

    rows = []
    with fitz.open(original) as a, fitz.open(changed) as b:
        for index, (p, q) in enumerate(zip(a, b, strict=True)):
            x = p.get_pixmap(dpi=RASTER_DPI, colorspace=fitz.csGRAY)
            if fault == "rotated_page" and index == 1:
                if q.rotation != 90 or abs(p.rect.width-q.rect.height) > .1:
                    raise ValueError("Rotated page did not transpose the display")
                q.set_rotation(0)
            y = q.get_pixmap(dpi=RASTER_DPI, colorspace=fitz.csGRAY)
            if (x.width, x.height) != (y.width, y.height):
                raise ValueError(f"Fault changed the displayed frame on page {index+1}")
            left, right = (np.frombuffer(pix.samples_mv, np.uint8).astype(np.int16) for pix in (x, y))
            diff = (np.abs(left-right) > 64).mean()
            strict = fault in {"missing_tounicode", "broken_tounicode", "invisible_text", "white_text",
                                "inherited_boxes", "rotated_page"}
            if (strict and diff) or diff > .018:
                raise ValueError(f"Fault {fault} changed visible pixels unexpectedly on page {index+1}")
            rows.append({"page": index+1, "changed_pixels_over_64": round(float(diff), 7)})
    return rows


def _validate_structure(path, fault):
    import fitz

    if fault in {"missing_tounicode", "subset_without_cmap", "unembedded_font"}:
        from fontTools.ttLib import TTFont
        from pypdf import PdfReader

        fonts = list(_font_objects(PdfReader(path)))
        descriptors = [d for f in fonts for d in _descriptors(f)]
        if fault == "missing_tounicode" and any("/ToUnicode" in f for f in fonts):
            raise ValueError("ToUnicode is still present")
        if fault == "unembedded_font" and any(
            k in d for d in descriptors for k in ("/FontFile", "/FontFile2", "/FontFile3")
        ):
            raise ValueError("Font data is still embedded")
        if fault == "subset_without_cmap":
            stripped = [d for d in descriptors if "/FontFile2" in d]
            if not stripped:
                raise ValueError("Missing TrueType subset")
            for d in stripped:
                name = str(d["/FontName"])
                data = d["/FontFile2"].get_data()
                with TTFont(io.BytesIO(data)) as glyphs:
                    if re.match(r"/[A-Z]{6}\+", name) is None or "cmap" in glyphs:
                        raise ValueError("Expected a real embedded subset with no cmap")

    with fitz.open(path) as pdf:
        if fault == "mixed_scanned":
            if not pdf[0].get_texttrace() or pdf[1].get_texttrace() or not pdf[1].get_images():
                raise ValueError("Mixed artifact does not have digital and image-only pages")
        if fault == "text_under_image":
            for page in pdf:
                kinds = [e[0] for e in page.get_bboxlog()]
                if "fill-image" not in kinds or "fill-text" not in kinds or kinds[-1] != "fill-image":
                    raise ValueError("Image is not above the retained PDF letters")
        if fault == "invisible_text" and "ignore-text" not in [e[0] for e in pdf[0].get_bboxlog()]:
            raise ValueError("Invisible render mode not present")
        if fault == "white_text" and not any(
                (s["color"] == (1.0, 1.0, 1.0) or s["color"] == (1.0,))
                for s in pdf[0].get_texttrace()):
            raise ValueError("White text layer not present")


def plant(source: Path, dest: Path, font: Path, fault: str, truth: dict, scratch: Path):
    if fault not in FAULTS:
        raise ValueError(f"Unknown PDF-D G fault: {fault}")
    carrier = "native"
    if fault in {"missing_tounicode", "broken_tounicode"}:
        changed = _font_mutation(source, dest, fault)
    elif fault in {"inherited_boxes", "rotated_page"}:
        changed = _layout(source, dest, fault)
    elif fault in {"white_text", "invisible_text"}:
        changed = _white_or_invisible(source, dest, font, fault == "invisible_text")
    elif fault == "text_under_image":
        changed = _rasterize(source, dest)
        carrier = "native beneath raster"
    elif fault == "mixed_scanned":
        changed = _rasterize(source, dest, one_page=1)
        carrier = "digital plus image-only page"
    elif fault in {"visual_order", "number_direction"}:
        changed = _layer_fault(source, dest, font, fault, truth, scratch)
        carrier = "raster plus faulty invisible text"
    else:
        # A damaged TrueType mapping can also change rendering. Preserve the
        # verified drawing while keeping a genuinely mutated text layer.
        layer_pdf = scratch/"clean-invisible.pdf"
        mutated = scratch/"font-mutated.pdf"
        if not layer_pdf.is_file():
            _layer_fault(source, layer_pdf, font, "preserve", truth, scratch)
        changed = _font_mutation(layer_pdf, mutated, fault)
        mutated.replace(dest)
        carrier = "raster plus faulty invisible text"
    _validate_structure(dest, fault)
    import fitz

    with fitz.open(dest) as pdf:
        signature = pdf.metadata["producer"]
    return {"fault": fault, "changed_count": changed, "carrier": carrier,
            "pdf_producer": signature, "render_check": _visible_difference(source, dest, fault)}
