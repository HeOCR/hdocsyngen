"""Independent package and drawing checks for synthetic problems references."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from .fonts import pdf_font_ok
from .gold import gold
from .numbering import model_labels
from .tree import PageBreak, Table, text_of
from .verify import verify_docx

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def _text(node, tag):
    return "".join(part.text or "" for part in node.iter(tag))


def check_word(problem, data):
    with ZipFile(BytesIO(data)) as package:
        doc = ET.fromstring(package.read("word/document.xml"))
        footer = ET.fromstring(package.read("word/footer1.xml"))
    targets = problem.targets
    if "boxes" in targets or "revisions" in targets:
        body = doc.find(W + "body")
        actual = []
        for paragraph in body.findall(W + "p"):
            box = paragraph.find(f".//{W}txbxContent")
            actual.append(("box" if box is not None else "body", _text(paragraph, W + "t")))
        check(actual == [("box" if b.id in targets.get("boxes", ()) else "body", text_of(b))
                         for b in problem.tree.body], "Word body and text box sequence differs")
        for revision in targets.get("revisions", ()):
            paragraph = next(p for p in body.findall(W + "p")
                             if _text(p, W + "t") == revision["accepted"])
            kind = revision["kind"]
            deleted_tag = "moveFrom" if kind == "move" else "del"
            deleted, = list(paragraph.iter(W + deleted_tag))
            check(_text(deleted, W + "delText") == revision["excluded"], "Word deleted revision differs")
            if kind in ("move", "insert"):
                revision_tag = "moveTo" if kind == "move" else "ins"
                ins, = list(paragraph.iter(W + revision_tag))
                check(_text(ins, W + "t") == revision["accepted"], "Word accepted revision differs")
            if kind == "move":
                for move in ("moveTo", "moveFrom"):
                    start = paragraph.find(W + move + "RangeStart")
                    stop = paragraph.find(W + move + "RangeEnd")
                    check(start is not None and stop is not None
                          and start.get(W + "id") == stop.get(W + "id")
                          and start.get(W + "name") == "syntheticMove", "Unpaired move range")
    else:
        errors = verify_docx(problem.tree, data)
        check(not errors, f"Independent DOCX readback: {errors}")
    if "field_values" in targets:
        fields = [(f.get(W + "instr").strip(), _text(f, W + "t"))
                  for f in footer.iter(W + "fldSimple")]
        check(fields == [("PAGE", "1"), ("NUMPAGES", "2")], "Unexpected field codes or cached values")
    if "second_column_at" in targets:
        check(doc.find(f".//{W}cols").get(W + "num") == "2", "Missing two-column section")
        preceding = []
        for p in doc.find(W + "body").findall(W + "p"):
            if any(b.get(W + "type") == "column" for b in p.iter(W + "br")):
                break
            preceding.append(_text(p, W + "t"))
        else:
            raise ValueError("Missing column break")
        check(preceding == [text_of(p) for p in problem.tree.body[:2]], "Column break misplaced")


def check_slide(problem, data):
    with ZipFile(BytesIO(data)) as package:
        page = ET.fromstring(package.read("ppt/slides/slide1.xml"))
    shapes = page.findall(f".//{P}sp")
    check(len(shapes) == len(problem.tree.body), "Slide shape count differs")
    offsets = []
    for block, shape in zip(problem.tree.body, shapes, strict=True):
        runs = list(shape.iter(A + "t"))
        check([r.text for r in runs] == [r.text for r in block.runs], "Slide runs differ")
        props = shape.find(f".//{A}pPr")
        check(props is not None and props.get("rtl") == "1", "Slide RTL paragraph property missing")
        off = shape.find(f".//{A}off")
        offsets.append((int(off.get("x")), int(off.get("y"))))
    if "boxes" in problem.targets:
        check(offsets[1][0] > offsets[2][0] and offsets[1][1] == offsets[2][1] > offsets[0][1],
              "Slide does not position shapes right-to-left")


def check_workbook(problem, data):
    from openpyxl import load_workbook

    book = load_workbook(BytesIO(data), data_only=True)
    sheet, = book.worksheets
    check(sheet.sheet_view.rightToLeft, "Sheet is not RTL")
    values, merged = {}, set()
    for row, block in enumerate(problem.tree.body, 1):
        if isinstance(block, Table):
            for cell in block.cells:
                coord = (row + cell.r, cell.c + 1)
                values[coord] = cell.paragraphs[0].runs
                if cell.colspan > 1 or cell.rowspan > 1:
                    merged.add((*coord, coord[0] + cell.rowspan - 1, coord[1] + cell.colspan - 1))
        elif row == 1:
            values[row, 1] = block.runs
        else:
            values.update({(row, i): [run] for i, run in enumerate(block.runs, 1)})
    actual = {(c.row, c.column): c for row in sheet for c in row if c.value is not None}
    check(actual.keys() == values.keys(), "Workbook cell addresses differ")
    for coord, runs in values.items():
        cell = actual[coord]
        expected = "".join(r.text for r in runs)
        check(cell.alignment.readingOrder == 2, "A populated cell has no RTL reading order")
        if cell.number_format == "@":
            observed = cell.value
        elif cell.number_format == "yyyy-mm-dd" and isinstance(cell.value, datetime):
            observed = cell.value.date().isoformat()
        elif isinstance(cell.value, (int, float)):
            formats = {"0%": ".0%", "0": ".0f", "#,##0.00": ",.2f", "0.00": ".2f"}
            check(cell.number_format in formats, "Unknown worksheet number format")
            observed = format(cell.value, formats[cell.number_format])
        else:
            raise ValueError("Unexpected workbook cell type")
        check(expected == observed, f"Workbook display value differs at {coord}")
    check(merged == {(m.min_row, m.min_col, m.max_row, m.max_col) for m in sheet.merged_cells.ranges},
          "Workbook merged ranges differ")


def _pdf_expected(problem):
    from bidi import get_display

    def visual(text):
        return "".join(c for c in get_display(text, base_dir="R") if not c.isspace())

    tree = problem.tree
    pages = [{}]
    labels = model_labels(tree)
    for block in tree.body:
        if isinstance(block, PageBreak):
            pages.append({})
        elif isinstance(block, Table):
            for cell in block.cells:
                p, = cell.paragraphs
                pages[-1][p.id] = visual(text_of(p))
        else:
            v = visual(text_of(block))
            label = labels.get(block.id)
            if label:
                # Writer displays the final punctuation to the left of the decimal label.
                v += "." + label.removesuffix(".")
            pages[-1][block.id] = v
    for note in tree.notes:
        p, = note.paragraphs
        pages[0][p.id] = visual(text_of(p))
    for i, page in enumerate(pages, 1):
        for paragraph in tree.furniture.header + tree.furniture.footer:
            expected = "".join(run.text if not run.field else
                               str(i if run.field == "page" else len(pages)) for run in paragraph.runs)
            page[paragraph.id] = visual(expected)
    return pages


def _positioned_glyphs(page):
    lines = defaultdict(list)
    for span in page.get_texttrace():
        check(span["type"] == 0 and span["opacity"] == 1, "Unexpected invisible glyph")
        for codepoint, _, (x, y), box in span["chars"]:
            char = chr(codepoint)
            if not char.isspace():
                lines[round(y, 1)].append((x, char, box))
    return [sorted(line, key=lambda g: g[0]) for _, line in sorted(lines.items())]


def _verify_pixels(page, lines):
    import pymupdf as pdf

    pix = page.get_pixmap(matrix=pdf.Matrix(2, 2), colorspace=pdf.csGRAY, alpha=False)
    samples = pix.samples_mv
    for line in lines:
        for _, _, bounds in line:
            box = pdf.Rect(bounds)
            check(page.rect.contains(box), "Glyph clipped by page bounds")
            raster = (box * pdf.Matrix(2, 2)).irect
            has_ink = any(min(samples[y * pix.stride + raster.x0:y * pix.stride + raster.x1], default=255)
                          < 112 for y in range(raster.y0, raster.y1))
            check(has_ink, "Expected glyph has no visible ink")


def _boxes(page, expected, problem):
    import pymupdf as pdf

    lines = _positioned_glyphs(page)
    consumed = set()
    result = {}
    for ident, visual in expected.items():
        matches = [(row, col) for row, line in enumerate(lines)
                   for col in range(len(line) - len(visual) + 1)
                   if "".join(c for _, c, _ in line[col:col+len(visual)]) == visual
                   and all((row, c) not in consumed for c in range(col, col + len(visual)))]
        check(len(matches) == 1, f"Missing or ambiguous visual glyph sequence for {ident}")
        row, col = matches[0]
        bounds = pdf.Rect(lines[row][col][2])
        for c in range(col, col + len(visual)):
            consumed.add((row, c))
            bounds |= pdf.Rect(lines[row][c][2])
        result[ident] = bounds
    leftovers = [glyph for row, line in enumerate(lines) for col, glyph in enumerate(line)
                 if (row, col) not in consumed]
    for note in problem.tree.notes:
        label = "1" if note.kind == "footnote" else "i"
        check(len(leftovers) == 2 and all(c == label for _, c, _ in leftovers), "Unexpected PDF note marks")
        anchor = next(result[b.id] for b in problem.tree.body if hasattr(b, "notes") and b.notes)
        note_text = result[note.paragraphs[0].id]
        first, second = sorted((pdf.Rect(item[2]) for item in leftovers), key=lambda r: r.y0)
        check(abs(first.x1 - anchor.x0) < 5 and abs(first.y1 - anchor.y1) < 9
              and note_text.x1 <= second.x0 + 1 and abs(second.y1 - note_text.y1) < 8,
              "Note markers do not attach to the authored blocks")
        leftovers = []
    check(not leftovers, "Unexpected visible glyphs")
    _verify_pixels(page, lines)
    return result


def check_pdf(path, problem, font):
    """Verify the clean render. Return observed pages and positions, never replacement text."""
    import pymupdf as pdf

    expected = _pdf_expected(problem)
    records = []
    with pdf.open(path) as document:
        check(len(document) == len(expected), "PDF page count differs")
        for page, text in zip(document, expected, strict=True):
            fonts = [f[3] for f in page.get_fonts()]
            check(fonts and all(pdf_font_ok(f, {font}) for f in fonts), f"Unexpected PDF fonts: {fonts}")
            boxes = _boxes(page, text, problem)
            if page.number == 0:
                _check_layout(page, boxes, problem)
            for p in problem.tree.furniture.header:
                check(boxes[p.id].y1 < 50, "Header glyphs are outside the header")
            for p in problem.tree.furniture.footer:
                check(boxes[p.id].y0 > page.rect.height - 50, "Footer glyphs are outside the footer")
            records.append({"page": page.number + 1, "fonts": fonts,
                            "boxes": {ident: [round(x, 2) for x in rect] for ident, rect in boxes.items()}})
    return records


def _check_layout(page, boxes, problem):
    import pymupdf as pdf

    tree = problem.tree
    if problem.family in ("rtl_tables", "merged_cells"):
        expected = gold(tree)["tables"][0]
        observed, = page.find_tables().tables
        check((observed.row_count, observed.col_count) == (expected["rows"], expected["cols"]),
              "Rendered table grid differs")
        cells = observed.cells
        xs = sorted({round(rect[i], 1) for rect in cells for i in (0, 2)}, reverse=True)
        ys = sorted({round(rect[i], 1) for rect in cells for i in (1, 3)})
        for c in expected["cells"]:
            row, col = c["r"], c["c"]
            wanted = [xs[col+c["colspan"]], ys[row], xs[col], ys[row+c["rowspan"]]]
            check(any(max(abs(a-b) for a, b in zip(wanted, rect)) < .25 for rect in cells),
                  "Rendered cell span differs")
            bounds = pdf.Rect(wanted) + (-1, -1, 1, 1)
            check(bounds.contains(boxes[c["paragraphs"][0]]), "Rendered cell text is outside its cell")
    elif problem.family == "columns":
        first, second = [boxes[b.id] for b in tree.body[1:3]]
        check(first.x0 > page.rect.width / 2 and second.x1 < page.rect.width / 2,
              "Rendered columns are out of order")
    elif problem.family == "slide_shapes":
        first, second = [boxes[b.id] for b in tree.body[1:3]]
        check(first.x0 > second.x1 and abs(first.y0 - second.y0) < 2, "Slide shape positions differ")
    elif problem.family in ("text_boxes", "text_box_order"):
        first, second = [boxes[b.id] for b in tree.body[1:3]]
        check(boxes[tree.body[0].id].y1 < first.y0 < first.y1 < second.y0,
              "Rendered text boxes are out of order")
        check(all(any(d["type"] == "f" and d["rect"].contains(box) for d in page.get_drawings())
                  for box in (first, second)), "Rendered text is outside its text box")
        if problem.family == "text_box_order":
            check(second.y1 < boxes[tree.body[-1].id].y0, "Trailing body is before the text box")
    else:
        body = [boxes[b.id] for b in tree.body if b.id in boxes]
        check(all(a.y0 < b.y0 for a, b in zip(body, body[1:])), "Rendered body order differs")
