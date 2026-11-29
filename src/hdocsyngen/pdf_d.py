"""PDF-D G source, native producer matrix, and exact clean drawing audit."""

from __future__ import annotations

from collections import Counter, defaultdict
from math import ceil, floor
from pathlib import Path

from . import producers
from .fonts import HELD_OUT_FAMILIES, HELD_OUT_SHA256, OPEN_FAMILIES, Registry, doc_chars
from .gold import gold
from .pdfcheck import _chars
from .pilot_lines import physical_lines
from .procurement import NUMBER, SCHEMA, contains, json_bytes, numeric_value, union
from .native_pilot import _sha as digest
from .templates import Builder, table_from_rows
from .textpool import TextPool
from .tree import Document, Meta, Note, NoteAnchor, PageBreak, Run, dumps, text_of, validate
from .verify import verify_docx
from .writers import docx, html


SCENE = "pdf-d-g-v1"
DISCLAIMER = ("Results apply to made-up documents. HeOCR’s born-digital route was developed using "
              "hdocsyngen-made and D-bench documents.")


def tree_for(seed: int, font: str) -> tuple[Document, str]:
    ident = f"pdfdg-{seed}"
    b = Builder(ident, seed, TextPool([], {}))
    rng = b.rng

    def para(text, kind=None, style=None):
        return b.para([Run(text, kind=kind)], style=style)

    lot = rng.randrange(101, 995)
    item = rng.choice(("מגש ניסוי", "קופסת גוון", "מחיצת תרגול", "תווית מדף"))
    body = [para(f"סדרת בדיקה {lot}", "ref", "title"),
            para(f"סידור {item} לצורך תרגול מודפס."),
            para(f"הערך בקבוצת QA הוא {rng.randrange(120, 990)}.25 נקודות.", "amount")]
    grid = [["תווית", "מכסה", "ערך", "מועד"], ["קבוצת תרגול מודפסת", "", "", ""]]
    for n in range(4):
        grid.append([
            [Run(f"{lot}.{n+1}", "num", kind="item_no")],
            [Run(str(rng.randrange(10, 90)), "num", kind="quantity")],
            [Run(f"{rng.randrange(1020, 9500):,}.{rng.randrange(10, 99)}", "num", kind="amount")],
            [Run(f"2035-02-{n+13:02d}", "num", kind="date")]])
    body.append(table_from_rows(b, grid, merges={(1, 0): (1, 4)},
                                col_widths=[.19, .20, .28, .33]))
    body.extend([PageBreak(b.id("break")), para(f"נספח סדרה {lot}", "ref", "title")])
    columns = table_from_rows(b, [["", ""]], header_rows=0, ruled="none", col_widths=[.5, .5])
    columns.cells[0].paragraphs = [para("סידור מימין", style="subject"),
                                   para(f"יש להניח {item} בשורה."),
                                   para(f"סף המחשה הוא {rng.randrange(11, 81)}.5%.", "percent")]
    columns.cells[1].paragraphs = [para("בדיקה משמאל", style="subject"),
                                   para(f"מספר הפריטים בדוגמה הוא {rng.randrange(14, 98)}.", "quantity"),
                                   para("תוצאות התרגול אינן משמשות לתשלום.")]
    note = Note(b.id("n"), "footnote", [para("הסדרה מיועדת להמחשה בלבד.")])
    closing = para("יש לעיין בשני הטורים.")
    closing.notes.append(NoteAnchor(note.id, len(text_of(closing))))
    body.extend([columns, closing])
    meta = Meta(template="pdf-d-g", look=SCENE, seed=seed, font=font,
                text_sources=[{"id": ident, "source": SCENE, "licence": "CC0-1.0"}])
    tree = Document(doc_id=ident, meta=meta, body=body, notes=[note])
    if problems := validate(tree):
        raise ValueError(problems)
    return tree, columns.id


def _rectangles(page, table, by_block):
    import fitz

    candidates = page.find_tables().tables
    anchors = [b["box"] for cell in table["cells"] for ident in cell["paragraphs"]
               for b in by_block[ident]]
    matches = []
    for grid in candidates:
        left, top, right, bottom = grid.bbox
        outer = [left, page.rect.height - bottom, right, page.rect.height - top]
        if grid.row_count == table["rows"] and grid.col_count == table["cols"] and all(
                contains(outer, anchor, .6) for anchor in anchors):
            matches.append(grid)
    if len(matches) != 1:
        raise ValueError("Expected one physical ruled grid matching the source table")
    rects = [fitz.Rect(b) for b in matches[0].cells]
    xs = sorted({round(point, 1) for b in rects for point in (b.x0, b.x1)}, reverse=True)
    ys = sorted({round(point, 1) for b in rects for point in (b.y0, b.y1)})
    if len(xs) != table["cols"]+1 or len(ys) != table["rows"]+1:
        raise ValueError("Ruling axes differ from the authored grid")
    for cell in table["cells"]:
        c, r = cell["c"], cell["r"]
        planned = [xs[c+cell["colspan"]], ys[r], xs[c], ys[r+cell["rowspan"]]]
        observed = [box for box in rects if max(abs(a-b) for a, b in zip(planned, box)) <= .55]
        if len(observed) != 1:
            raise ValueError(f"Missing or ambiguous ruling for source cell {(r,c)}")
        box = observed[0]
        headers = [f'{table["id"]}:{h["r"]}:{h["c"]}' for h in table["cells"] if h["header"] and
                   h["r"] < r and h["c"] < c + cell["colspan"] and c < h["c"] + h["colspan"]]
        yield cell | {"id": f'{table["id"]}:{r}:{c}', "table_id": table["id"],
                      "fragment_id": table["id"], "row": r, "fragment_row": r, "col": c,
                      "repeat_header": False, "header_key": f'{table["id"]}:r{r}c{c}' if cell["header"] else None,
                      "header_links": [] if cell["header"] else headers,
                      "box": [box.x0, page.rect.height-box.y1, box.x1, page.rect.height-box.y0]}


def _number_boxes(lines, physical, blocks, block_kinds):
    tokens = []
    for row in lines:
        start, end = row["source_span"]
        label = blocks[row["block_id"]][start:end]
        if not NUMBER.search(label):
            continue
        local = [g for g in physical if contains(row["box"], [g.x0, g.y0, g.x1, g.y1], .65)]
        local.sort(key=lambda g: g.origin[0])
        for match in NUMBER.finditer(label):
            value = match.group()
            indices = [i for i in range(len(local)) if "".join(g.text for g in local[i:i+len(value)]) == value]
            if len(indices) != 1:
                raise ValueError(f"Number lacks a unique physical witness in {row['id']}")
            i, = indices
            kind, normalized = numeric_value(value, block_kinds.get(row["block_id"]))
            tokens.append({"id": f"n{len(tokens)+1:03d}", "kind": kind, "value": normalized, "literal": value,
                           "line_id": row["id"], "cell_id": row.get("cell_id"),
                           "logical_span": [start+i for i in match.span()],
                           "box": union([[g.x0, g.y0, g.x1, g.y1] for g in local[i:i+len(value)]])})
    return tokens


def verify_ink(page, glyphs):
    import fitz
    import numpy as np

    raster = page.get_pixmap(dpi=144, colorspace=fitz.csGRAY)
    pixels = np.frombuffer(raster.samples_mv, dtype=np.uint8).reshape(raster.height, raster.width)
    for g in glyphs:
        left, right = max(0, floor(2 * g.x0)), min(raster.width, ceil(2 * g.x1))
        top = max(0, floor(2 * (page.rect.height - g.y1)))
        bottom = min(raster.height, ceil(2 * (page.rect.height - g.y0)))
        if not (pixels[top:bottom, left:right] < 225).any():
            raise ValueError(f"Expected visible ink at a source glyph on page {page.number+1}")


def verify(tree, column_id, plain, twin, source_reference, font_family):
    import fitz

    from .tree import iter_paragraphs

    # Coloured twins bind each glyph back to a source block. Logical references
    # remain copies of the authored tree, even when the producer reflows.
    lines = physical_lines(tree, plain, twin, source_reference, digest(plain))
    expected_tables = [t for t in source_reference["tables"] if t["id"] != column_id]
    blocks = {b.id: text_of(b) for _, b in iter_paragraphs(tree)}
    kinds = {b.id: next((r.kind for r in b.runs if r.kind), None) for _, b in iter_paragraphs(tree)}
    position = defaultdict(list)
    for number, glyph in _chars(plain):
        if not glyph.text.isspace():
            position[number].append(glyph)
    pages = []
    with fitz.open(plain) as pdf:
        if len(pdf) != 2:
            raise ValueError("Producer did not preserve the two source pages")
        expected_font = "".join(c for c in font_family.casefold() if c.isalnum())
        for index, page in enumerate(pdf, 1):
            painted_fonts = {g.fontname for g in position[index] if g.fontname}
            painted_fonts.update(resource[3] for resource in page.get_fonts(full=True))
            if not position[index] or not painted_fonts or any(
                expected_font not in "".join(c for c in name.split("+")[-1].casefold() if c.isalnum())
                for name in painted_fonts
            ):
                raise ValueError("A producer used an undeclared or missing font")
            verify_ink(page, position[index])
            page_lines, by_block = [], defaultdict(list)
            for i, source in enumerate((row for row in lines if row["page"] == index), 1):
                zone = source["container_id"]
                region = ("column" if zone == column_id else "cell" if source.get("cell_id") else
                          "footnote" if zone.startswith("n") else "body")
                row = {"id": f"l{i:03d}", "order": i, "block_id": source["block_id"],
                       "text": source["text"], "box": source["bbox_pt_bottom_left"],
                       "region": region, "source_span": source["source_span"],
                       "cell_id": source["cell_id"] if region == "cell" else None}
                page_lines.append(row)
                by_block[row["block_id"]].append(row)
            if not page_lines:
                raise ValueError("Source has no printed lines on a page")
            cells, tables = [], []
            for table in expected_tables:
                if any(p in by_block for c in table["cells"] for p in c["paragraphs"]):
                    cells.extend(_rectangles(page, table, by_block))
                    tables.append({k: table[k] for k in ("id", "rows", "cols")} |
                                  {"fragment_id": table["id"], "previous_page": None,
                                   "next_page": None, "border": "single"})
            numbers = _number_boxes(page_lines, position[index], blocks, kinds)
            pages.append({"page": index, "rotation": page.rotation, "media_box": [0, 0, page.rect.width, page.rect.height],
                          "crop_box": [0, 0, page.rect.width, page.rect.height], "tables": tables,
                          "table": tables[0] if tables else None, "checkboxes": [],
                          "lines": page_lines, "cells": cells, "numbers": numbers,
                          "verified": {"glyphs": len(position[index]), "lines": len(page_lines),
                                       "cells": len(cells), "numbers": len(numbers)}})
    if sum(len(page["tables"]) for page in pages) != len(expected_tables):
        raise ValueError("Ruled table absent from producer")
    return {"schema": SCHEMA, "document_id": tree.doc_id, "seed": tree.meta.seed, "pdf": plain.name,
            "provenance": {"recipe": SCENE, "licence": "CC0-1.0", **source_reference["lineage"]},
            "frame": {"name": "pdf_user_space", "unit": "pt", "origin": "MediaBox lower-left",
                      "axes": "x right, y up", "box_order": "x_min,y_min,x_max,y_max",
                      "rotation": "unrotated absolute PDF coordinates"},
            "source": source_reference, "source_layout_only_tables": [column_id], "pages": pages}


def document(seed, font, output, routes):
    import fitz

    from .pdf_d_writers import adapter

    registry = Registry.scan([font.parent])
    faces = tuple(face for face in registry.files if Path(face.path) == font)
    if len(faces) != 1:
        raise ValueError("Expected one pinned open font file")
    family = faces[0].family
    if family in HELD_OUT_FAMILIES or faces[0].sha256 in HELD_OUT_SHA256:
        raise ValueError("This rehearsal requires a non-reserved font")
    tree, column_id = tree_for(seed, family)
    required_chars = doc_chars(tree) | set("אבגדהוזחטיכלמנסעפצקרשתךםןףץ0123456789")
    if required_chars - {chr(cp) for cp in faces[0].cmap}:
        raise ValueError("Pinned font does not cover the source and the Hebrew and digit sets")
    folder = output / tree.doc_id
    folder.mkdir()
    source = dumps(tree)
    reference = gold(tree, source)
    tree_path, gold_path = folder/"source.tree.json", folder/"source.gold.json"
    tree_path.write_text(source, encoding="utf-8")
    gold_path.write_bytes(json_bytes(reference))
    sources = {str(p.relative_to(output)): digest(p) for p in (tree_path, gold_path)}
    for twin in (False, True):
        name = "proof" if twin else "plain"
        package = docx.write(tree, twin=twin)
        if errors := verify_docx(tree, package):
            raise ValueError(errors)
        (folder/f"{name}.docx").write_bytes(package)
        (folder/f"{name}.html").write_bytes(html.write(tree, twin=twin, embedded_fonts=faces,
                                                       inline_note_marks=True))
    entries = []
    for route in routes:
        lane = folder/route
        lane.mkdir()
        plain, twin, receipt = adapter(route, tree, folder, lane, font, column_id)
        if receipt["outputs"]["pdf"]["sha256"] != digest(plain):
            raise ValueError("Native producer receipt mismatch")
        with fitz.open(plain) as pdf:
            receipt["pdf_producer"] = pdf.metadata["producer"]
        audit = verify(tree, column_id, plain, twin, reference, family)
        audit["font"] = {"family": family, "licence": OPEN_FAMILIES[family], "sha256": faces[0].sha256}
        audit["pdf_sha256"] = digest(plain)
        audit["producer"] = receipt
        path = lane/"truth.json"
        path.write_bytes(json_bytes(audit))
        entries.append({"id": tree.doc_id, "route": route, "pdf": str(plain.relative_to(output)),
                        "pdf_sha256": audit["pdf_sha256"], "producer_version": receipt["version"],
                        "pdf_producer": receipt["pdf_producer"],
                        "truth": str(path.relative_to(output)), "truth_sha256": digest(path),
                        "sources": sources})
    return entries


def run(seed, count, font, output, routes, faults, scratch):
    from importlib.metadata import version
    from tempfile import TemporaryDirectory

    from .pdf_d_faults import plant
    from .pdf_d_writers import available_routes
    import json

    output, font = output.resolve(), font.resolve()
    if count <= 0 or seed < 0:
        raise ValueError("Expected a nonnegative seed and positive count")
    available = available_routes()
    chosen = routes or tuple(route for route in ("word", "lo", "chrome", "quartz", "latex")
                             if available[route] is None)
    if not chosen or len(set(chosen)) != len(chosen):
        raise ValueError("Expected unique available producers")
    unavailable = {route: available[route] for route in chosen if available[route] is not None}
    if unavailable:
        raise ValueError(f"Requested producer unavailable: {unavailable}")
    output.mkdir(parents=True, exist_ok=False)
    scratch.mkdir(parents=True, exist_ok=True)
    manifest = {"schema": "hdoc_pdf_d_generated.v1", "recipe": SCENE, "seed": seed, "count": count,
                "licence": "CC0-1.0", "claim_disclosure": DISCLAIMER,
                "producers_requested": list(chosen),
                "absent_producers": {route: available[route] or "outside requested route selection"
                                     for route in available if route not in chosen} |
                                    {"indesign": "no native driver"},
                "software": {name: version(name) for name in ("pypdf", "PyMuPDF", "fonttools", "reportlab",
                                                               "pypdfium2", "python-bidi")},
                "font": {"path_name": font.name, "sha256": digest(font)},
                "clean_ink_witness": {"dpi": 144, "gray_below": 225, "glyphs": 0},
                "recipe_sha256": {p.name: digest(p) for p in (
                    Path(__file__), Path(__file__).with_name("pdf_d_faults.py"),
                    Path(__file__).with_name("pdf_d_writers.py"),
                    Path(__file__).with_name("data") / "pdf_d_quartz.swift")},
                "clean": [], "faulted": []}
    builds = {}
    from .pdf_d_writers import external_scratch

    for offset in range(count):
        with external_scratch(scratch):
            docs = document(seed+offset, font, output, chosen)
        for row in docs:
            route = row["route"]
            truth_path = output / row["truth"]
            truth = json.loads(truth_path.read_bytes())
            manifest["clean_ink_witness"]["glyphs"] += sum(p["verified"]["glyphs"] for p in truth["pages"])
            manifest["font"].update(truth["font"])
            build = {key: truth["producer"][key] for key in ("version", "bundle_version")
                     if key in truth["producer"]}
            if build != builds.setdefault(route, build):
                raise producers.VersionChanged(f"{route} version changed during the matrix")
            manifest["clean"].append(row)
            clean = output / row["pdf"]
            with TemporaryDirectory(prefix="faults-", dir=scratch) as tmp:
                for fault in faults:
                    dest = clean.parent / f"{fault}.pdf"
                    record = plant(clean, dest, font, fault, truth, Path(tmp))
                    transforms = [{"page": page["page"], "rotation_delta": 90}
                                  for page in truth["pages"] if fault == "rotated_page" and page["page"] == 2]
                    manifest["faulted"].append({
                        "id": row["id"], "route": route, "producer_version": row["producer_version"],
                        "clean_pdf_producer": row["pdf_producer"],
                        "pdf": str(dest.relative_to(output)), "pdf_sha256": digest(dest),
                        "clean_pdf_sha256": row["pdf_sha256"], "truth": row["truth"],
                        "truth_sha256": row["truth_sha256"], "truth_page_overrides": transforms, **record,
                    })
        print(f"{offset+1}/{count} source trees verified", flush=True)
    manifest["builds"] = builds
    manifest["counts"] = {"source_documents": count, "clean": len(manifest["clean"]),
                          "faulted": len(manifest["faulted"]),
                          "per_fault": dict(Counter(record["fault"] for record in manifest["faulted"]))}
    (output / "manifest.json").write_bytes(json_bytes(manifest))
    files = (path for path in sorted(output.rglob("*")) if path.is_file())
    (output / "SHA256SUMS").write_text("".join(f"{digest(p)}  {p.relative_to(output).as_posix()}\n" for p in files),
                                     encoding="utf-8")
    return manifest
