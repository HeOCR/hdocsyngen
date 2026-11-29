"""Verified line-truth sidecars for the immutable procurement corpus."""

from __future__ import annotations

from hashlib import file_digest, sha256
import json
import math
from pathlib import Path

from .procurement import json_bytes, raster_box, union, visual


SCHEMA = "hdoc_procurement_lines.v1"


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def check_member(folder, name, files):
    path = folder / name
    entry = files[name]
    if not path.is_file() or path.stat().st_size != entry["bytes"] or digest(path) != entry["sha256"]:
        raise ValueError(f"Corpus member differs: {folder.name}/{name}")
    return path, entry["sha256"]


def zone_for(line, cells, seen_columns):
    region = line["region"]
    if region == "cell":
        cell = cells[line["cell_id"]]
        return {"id": cell["id"], "kind": "table_cell", "table_id": cell["table_id"],
                "fragment_id": cell["fragment_id"], "row": cell["row"], "column": cell["col"],
                "rowspan": cell["rowspan"], "colspan": cell["colspan"]}
    if region.startswith("column_"):
        first = region not in seen_columns
        seen_columns.add(region)
        return {"id": line["id"] if first else region, "kind": "heading" if first else "column",
                "column_id": region}
    return {"id": line["id"] if region in {"form_label", "heading", "margin_note", "stamp", "caption"} else region,
            "kind": region}


def page_lines(page, record, image):
    """Bind the source order and each line's exact visual witness to the PNG."""
    chars = iter(c for span in sorted(page.get_texttrace(), key=lambda s: s["seqno"]) for c in span["chars"])
    crop_left, _, _, crop_top = record["crop_box"]
    cells = {c["id"]: c for c in record["cells"]}
    seen_columns = set()
    number = 0
    lines = []
    for line in record["lines"]:
        glyphs, _ = visual(line["text"])
        found = [next(chars, None) for _ in glyphs]
        if any(c is None for c in found) or "".join(chr(c[0]) for c in found) != glyphs:
            raise ValueError(f"Native glyphs differ from the line: {line['id']}")
        bounds = union([[c[3][0] + crop_left, crop_top - c[3][3],
                         c[3][2] + crop_left, crop_top - c[3][1]] for c in found])
        if any(abs(a - b) > .015 for a, b in zip(bounds, line["box"], strict=True)):
            raise ValueError(f"Native bbox differs from the line: {line['id']}")
        l, t, r, b = raster_box(bounds, record["pdf_to_raster"])
        if not (0 <= l < r <= image.width and 0 <= t < b <= image.height):
            raise ValueError(f"Line leaves its raster: {line['id']}")
        if image.crop((math.floor(l), math.floor(t), math.ceil(r), math.ceil(b))).getextrema()[0][0] > 160:
            raise ValueError(f"Line boxes contain no printed ink: {line['id']}")
        zone = zone_for(line, cells, seen_columns)
        ordered = zone["kind"] not in {"form_label", "form_value", "margin_note", "stamp"}
        item_order = None
        if ordered:
            number += 1
            item_order = number
        lines.append({"id": line["id"], "text": line["text"], "box": [l, t, r, b],
                      "order": item_order, "zone": zone})
    if next(chars, None) is not None:
        raise ValueError("Unbound PDF glyphs after line readback")
    return lines


def tags(page):
    columns = "three_columns" if "three_columns" in page.get("layout_tags", []) else "two_columns"
    tag = {"checkboxes", "checkbox_ambiguous", columns, "footnotes", "small_print",
           "merged_cells", "empty_cells", "narrow_columns", "bidi_numbers"}
    tag.add("table_" + page["table"].get("border", "single"))
    if page["table"]["previous_page"] is not None or page["table"]["next_page"] is not None:
        tag.add("continuation_table")
    if page["table"]["previous_page"] is not None:
        tag.add("repeated_header")
    if page["crop_box"] != page["media_box"]:
        tag.add("shifted_crop_box")
    if page["box_storage"]["MediaBox"] == "inherited":
        tag.add("inherited_page_boxes")
    if page["rotation"]:
        tag.add("rotated")
    return sorted(tag | set(page.get("layout_tags", [])))


def export(corpus: Path, font: Path, out: Path, limit: int | None = None):
    from fontTools.ttLib import TTFont
    from PIL import Image
    import fitz

    if limit is not None and limit < 1:
        raise ValueError("Page limit must be positive")
    source_manifest = corpus / "manifest.json"
    original = json.loads(source_manifest.read_bytes())
    if original["schema"] != "hdoc_procurement_corpus.v1":
        raise ValueError("Expected a verified procurement corpus")
    font_pin = original["provenance"]["font"]
    if digest(font) != font_pin["sha256"]:
        raise ValueError("Font does not match the frozen corpus")
    with TTFont(font, lazy=True) as native:
        cmap = native.getBestCmap()
        required = "אבגדהוזחטיכלמנסעפצקרשתךםןףץ0123456789"
        if not all(ord(c) in cmap for c in required):
            raise ValueError("The corpus font must cover Hebrew letters and digits")

    out.mkdir(parents=True, exist_ok=False)
    pages, sums = [], {}
    for doc in original["documents"]:
        folder = corpus / doc["id"]
        truth_file, truth_sha = check_member(folder, "truth.json", doc["files"])
        pdf, pdf_sha = check_member(folder, "document.pdf", doc["files"])
        truth = json.loads(truth_file.read_bytes())
        with fitz.open(pdf) as rendered:
            for page, record in zip(rendered, truth["pages"], strict=True):
                if limit is not None and len(pages) == limit:
                    break
                image_path, image_sha = check_member(folder, record["raster"], doc["files"])
                capture, capture_sha = check_member(folder, record["degraded_raster"], doc["files"])
                with Image.open(image_path) as im, Image.open(capture) as scan:
                    if im.size != tuple(record["raster_size"]) or im.size != scan.size:
                        raise ValueError("Clean and scan frame mismatch")
                    pixmap = page.get_pixmap(dpi=record["dpi"], colorspace=fitz.csRGB, alpha=False)
                    if page.rotation != record["rotation"] or (pixmap.width, pixmap.height) != im.size:
                        raise ValueError("PDF display frame differs from the PNG")
                    if pixmap.samples != im.convert("RGB").tobytes():
                        raise ValueError("Clean PNG pixels differ from the PDF render")
                    lines = page_lines(page, record, im)
                page_id = f"{doc['id']}-p{record['page']:02d}"
                payload = {
                    "schema": SCHEMA, "page_id": page_id, "document_id": doc["id"], "page": record["page"],
                    "pdf": {"path": str(pdf.relative_to(corpus)), "sha256": pdf_sha,
                            "page": record["page"], "rotation": record["rotation"]},
                    "image": {"path": str(image_path.relative_to(corpus)), "sha256": image_sha,
                              "dpi": record["dpi"], "size": record["raster_size"]},
                    "frame": {"unit": "pixel", "origin": "top left of displayed PNG",
                              "axes": "right, down", "box": "x0,y0,x1,y1 continuous pixel edges"},
                    "capture": {"id": f"{page_id}-scan", "parent_page_id": page_id,
                                "path": str(capture.relative_to(corpus)), "sha256": capture_sha,
                                "seed": record["scan_seed"], "recipe": original["provenance"]["scanifier"],
                                "line_box_transform": [1, 0, 0, 0, 1, 0]},
                    "truth_sha256": truth_sha, "tags": tags(record), "lines": lines,
                }
                name = f"{page_id}.lines.json"
                data = json_bytes(payload)
                (out / name).write_bytes(data)
                sums[name] = sha256(data).hexdigest()
                pages.append({"page_id": page_id, "file": name, "sha256": sums[name], "line_count": len(lines)})
        if limit is not None and len(pages) == limit:
            break
    manifest = {"schema": SCHEMA, "source_manifest_sha256": digest(source_manifest),
                "licence": original["provenance"]["output_licence"], "font": font_pin,
                "page_count": len(pages), "line_count": sum(p["line_count"] for p in pages), "pages": pages}
    content = json_bytes(manifest)
    (out / "manifest.json").write_bytes(content)
    sums["manifest.json"] = sha256(content).hexdigest()
    (out / "SHA256SUMS").write_text("".join(f"{pin}  {name}\n" for name, pin in sorted(sums.items())))
    return manifest
