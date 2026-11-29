"""Seeded, invented procurement fixtures with page-local render witnesses."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from hashlib import sha256
from importlib.metadata import version
import importlib
import io
import json
import math
from pathlib import Path
import random
import re
import subprocess
import sys

from . import __version__
from .templates import Builder, table_from_rows
from .textpool import TextPool
from .tree import Document, Meta, PageBreak, Paragraph, Run, Table, dumps, text_of, validate
from .verify import verify_docx
from .writers import docx


SCHEMA = "hdoc_procurement_truth.v1"
RECIPE = "procurement-fixture-v1"
WIDTH, HEIGHT = 595.28, 841.89
DPI = 300
PAGES = 5
RIGHT = 551
TABLE_TOP, ROW_HEIGHT = 129, 27
WIDTHS = (64, 120, 39, 94, 63, 83)
FONT_KEY = "ProcurementFixture"
NUMBER = re.compile(
    r"(?:₪ ?)?[−-]?(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,2}[/.][0-9]{1,2}[/.][0-9]{4}"
    r"|[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)*)(?: ?[%₪])?"
)
HEADERS = ("סעיף", "תיאור רכיב", "כמות", "מחיר", "שינוי", "מועד")
COLUMN_KINDS = ("item_no", None, "quantity", "amount", "percent", "date")
ITEMS = ("מדפי קרטון", "סרט אריזה", "כיסוי בד", "מסגרת עץ", "קופסת דוגמה", "רשת קלה", "מכל תרגול")
LINE_LAYOUTS = ("dotted_leaders", "short_caption", "three_columns", "two_column_lists",
                "margin_headings", "unruled_table", "loose_next_to_tight", "stamp_logo_signature")
CHECKS = (("empty", "אישור קבלה"), ("ticked", "בדיקת דוגמה"), ("ambiguous", "סימון גבולי"))
SCAN_SETTINGS = {
    "paper_tint": {"strength": [0.12, 0.32], "color": [230, 227, 214]},
    "spatial_noise": {"sigma": [1.7, 4.2], "variation": [0.4, 0.9], "grid": 8},
    "recompress": {"quality": [62, 83], "long_edge": "native"},
}


@dataclass
class PagePlan:
    number: int
    rotation: int
    double: bool
    heading: list[Paragraph]
    table: Table
    check_labels: list[Paragraph]
    columns: list[list[Paragraph]]
    notes: list[Paragraph]
    layout: str | None = None
    extra: list[tuple[Paragraph, int, int, int, int, str]] = field(default_factory=list)


def page_plan(builder: Builder, page: int, index: int, line_layouts: bool = False) -> PagePlan:
    rng = builder.rng

    def para(text: str, kind: str | None = None) -> Paragraph:
        return builder.para([Run(text, kind=kind)])

    titles = ("מפרט לדוגמה", "המשך כתב כמויות", "תנאי אספקה", "טופס בדיקה", "הצעה לדוגמה")
    heading = [para(f"מסמך תרגול | {titles[page - 1]}"),
               para(f"סימוכין QA: {rng.randrange(110, 990)}.{page}", "item_no")]
    rows: list[list[str | list[Run]]] = [list(HEADERS), ["רשימת רכיבים לדוגמה"] + [""] * 5]
    for line in range(7):
        cents = rng.randrange(11_000, 9_500_000)
        price = f"{cents // 100:,}.{cents % 100:02d}"
        amount = (f"₪ {price}", f"{price} ₪", f"−{price} ₪")[(line + page + index) % 3]
        dt = date(2031 + (index % 3), rng.randint(1, 12), rng.randint(1, 28))
        formatted = (dt.isoformat(), dt.strftime("%d/%m/%Y"), dt.strftime("%d.%m.%Y"))[line % 3]
        fields = [f"{page}.{line + 1}.{1 + index % 8}", rng.choice(ITEMS),
                  str(rng.randrange(2, 981)), amount,
                  f"{'−' if line % 2 else ''}{rng.randrange(1, 29)}.5%", formatted]
        if line in (1, 4):
            fields[2 + (line // 3 + page + index) % 3] = ""
        rows.append([[Run(value, "num" if kind else "he", kind=kind)] if value else []
                     for value, kind in zip(fields, COLUMN_KINDS, strict=True)])
    table = table_from_rows(builder, rows, merges={(1, 0): (1, 6), (4, 1): (2, 1)},
                            col_widths=[w / sum(WIDTHS) for w in WIDTHS])
    check_labels = [para(label) for _, label in CHECKS]
    columns = [
        [para("אופן המילוי"), para(f"לפי סעיף {page}.2.1 יש לבדוק כל שורה.", "item_no"),
         para("אי התאמה תסומן בטופס לצד הכמות."),
         para(f"סף דוגמה: {rng.randint(11, 31)}.5% מהערך הרשום.", "percent"),
         para("הערת בדיקה (1) חלה על טור QA.", "ref"),
         para("יש להשאיר תאים ריקים לפי ההנחיה.")],
        [para("המשך ההליך"), para(f"בסעיף {page}.4 נבדקת מסגרת עץ.", "item_no"),
         para("הפרטים מיועדים לתרגול פנימי."),
         para(f"תקופת הדוגמה היא {rng.randrange(12, 96)} ימים.", "quantity"),
         para("הערת הסבר (2) מופיעה בתחתית.", "ref"),
         para("הטבלה מוצגת בסדר עמודות מימין.")],
    ]
    notes = [para("הערה 1: הסימון הגרפי הוא חלק מהדוגמה.", "ref"),
             para("הערה 2: המספרים בדף נוצרו לצורך תרגול.", "ref"),
             para(f"עמוד {page} מתוך {PAGES}", "ref")]
    rotation = ((90, 270, 180, 0)[index % 4] if page == 4 else 0)
    plan = PagePlan(page, rotation, (index + page) % 3 == 0, heading, table, check_labels, columns, notes)
    if line_layouts:
        plan.layout = LINE_LAYOUTS[(index * PAGES + page - 1) % len(LINE_LAYOUTS)]
        if plan.layout == "dotted_leaders":
            plan.extra = [(para("קוד מדף ................."), RIGHT, 454, 220, 10, "form_label"),
                          (para("ערך לדוגמה 41", "quantity"), 280, 454, 170, 10, "form_value")]
        elif plan.layout == "short_caption":
            plan.extra = [(para("תרשים 3: פירוט רכיבים", "ref"), RIGHT, 386, 171, 7, "caption")]
        elif plan.layout == "margin_headings":
            plan.extra = [(para("הפניה"), 84, 465, 54, 8, "margin_note"),
                          (para("בדיקה"), 561, 465, 52, 8, "margin_note")]
        elif plan.layout == "three_columns":
            plan.columns = [[para(title), para("יש לעיין ברשימה הקצרה."), para("כל שורה היא דוגמה."),
                             para(f"סימון {i + 1} מופיע בדף.", "ref")]
                            for i, title in enumerate(("הכנה", "בדיקה", "אישור"))]
        elif plan.layout == "two_column_lists":
            plan.columns = [[para(title), *(para(f"{i}. {label}", "item_no") for i, label in enumerate(items, 1))]
                            for title, items in (("רשימת אריזה", ("סידור מדפים", "הכנת מסגרת", "בדיקת בד")),
                                                 ("רשימת בדיקה", ("סימון קופסה", "מדידת רשת", "רישום כמות")))]
        elif plan.layout == "unruled_table":
            plan.double = False
            plan.table.ruled = "none"
        elif plan.layout == "stamp_logo_signature":
            plan.extra = [(para("תרגול"), 531, 452, 75, 8, "stamp"),
                          (para("סימון מאשר"), 275, 460, 150, 8, "form_label")]
    return plan


def visual(text: str) -> tuple[str, list[int]]:
    """Lay out a logical RTL line and keep the logical index of every painted glyph."""
    from bidi import algorithm as bidi

    logical = list(text)
    source = list(range(len(text)))
    # Embed numeric tokens as LTR groups, including their minus/currency marks.
    for match in reversed(list(NUMBER.finditer(text))):
        for at, control in ((match.end(), "\u202c"), (match.start(), "\u202a")):
            logical.insert(at, control)
            source.insert(at, -1)
    state = bidi.get_empty_storage()
    state.update(base_level=1, base_dir="R")
    bidi.get_embedding_levels("".join(logical), state)
    for char, index in zip(state["chars"], source, strict=True):
        char["index"] = index
    for stage in (bidi.explicit_embed_and_overrides, bidi.resolve_weak_types, bidi.resolve_neutral_types,
                  bidi.resolve_implicit_levels, bidi.reorder_resolved_levels, bidi.apply_mirroring):
        stage(state, debug=False)
    return "".join(c["ch"] for c in state["chars"]), [c["index"] for c in state["chars"]]


def numeric_value(literal: str, hint: str | None) -> tuple[str, str]:
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", literal):
        return "date", date.fromisoformat(literal).isoformat()
    if re.fullmatch(r"[0-9]{1,2}[/.][0-9]{1,2}[/.][0-9]{4}", literal):
        day, month, year = map(int, re.split(r"[/.]", literal))
        return "date", date(year, month, day).isoformat()
    value = literal.replace("−", "-").replace("₪", "").replace(",", "").replace("%", "").strip()
    if "₪" in literal:
        return "amount", value
    if "%" in literal:
        return "percent", value
    return ("clause" if hint == "item_no" else hint or "number"), value


def rect(canvas, box, width=0.55):
    left, bottom, right, top = box
    canvas.setLineWidth(width)
    canvas.rect(left, bottom, right - left, top - bottom, stroke=1, fill=0)


def points_box(left, top, width, height):
    return [left, HEIGHT - top - height, left + width, HEIGHT - top]


def paint_page(canvas, page: PagePlan, font):
    lines, cells, checks = [], [], []
    outlines = []

    def text(paragraph, x_right, top, width, size, role, owner=None):
        value = text_of(paragraph)
        if not value:
            return
        painted, indices = visual(value)
        missing = set(painted) - font
        if missing:
            raise ValueError(f"Open font is missing {sorted(missing)!r}")
        advance = canvas.stringWidth(painted, FONT_KEY, size)
        if advance > width:
            raise ValueError(f"Text exceeds intended width on {paragraph.id}: {value!r} ({advance:.2f}/{width})")
        baseline = HEIGHT - top
        canvas.setFillColorRGB(0.07, 0.09, 0.10)
        canvas.setFont(FONT_KEY, size)
        canvas.drawString(x_right - advance, baseline, painted)
        lines.append({"id": paragraph.id, "text": value, "painted": painted, "indices": indices,
                      "origin": [x_right - advance, baseline], "region": role, "cell_id": owner,
                      "hint": paragraph.runs[0].kind if paragraph.runs else None})

    text(page.heading[0], RIGHT, 70, 460, 22, "heading")
    text(page.heading[1], RIGHT, 99, 460, 11, "heading")
    logical_id = "t-continued" if page.number in (1, 2) else f"t-{page.number}"
    fragment_id = f"{logical_id}-p{page.number}"
    for cell in page.table.cells:
        cell_id = f"{fragment_id}-r{cell.r}c{cell.c}"
        x = RIGHT - sum(WIDTHS[:cell.c + cell.colspan])
        width = sum(WIDTHS[cell.c:cell.c + cell.colspan])
        top = TABLE_TOP + cell.r * ROW_HEIGHT
        box = points_box(x, top, width, ROW_HEIGHT * cell.rowspan)
        if cell.header:
            canvas.setFillColorRGB(0.89, 0.92, 0.93)
            canvas.rect(box[0], box[1], width, ROW_HEIGHT, stroke=0, fill=1)
        canvas.setStrokeColorRGB(0.20, 0.25, 0.27)
        if page.table.ruled != "none":
            rect(canvas, box)
            outlines.append(box)
        if page.double:
            inset = [box[0] + 1.5, box[1] + 1.5, box[2] - 1.5, box[3] - 1.5]
            rect(canvas, inset, width=0.35)
            outlines.append(inset)
        paragraph, = cell.paragraphs
        text(paragraph, box[2] - 6, top + 18, width - 12, 9.5, "cell", cell_id)
        logical_row = cell.r + (page.table.rows - 1 if page.number == 2 and cell.r else 0)
        cells.append({"id": cell_id, "table_id": logical_id, "fragment_id": fragment_id,
                      "row": logical_row, "fragment_row": cell.r, "col": cell.c, "rowspan": cell.rowspan,
                      "colspan": cell.colspan, "header": cell.header,
                      "repeat_header": bool(cell.header and page.number == 2),
                      "header_links": [] if cell.header else [
                          f"{fragment_id}-r0c{i}" for i in range(cell.c, cell.c + cell.colspan)],
                      "header_key": f"{logical_id}-h{cell.c}" if cell.header else None,
                      "text": text_of(paragraph), "box": box})

    for i, ((state, _), paragraph) in enumerate(zip(CHECKS, page.check_labels, strict=True)):
        x = RIGHT - 12 - i * 158
        box = points_box(x, 407, 12, 12)
        rect(canvas, box)
        outlines.append(box)
        if state != "empty":
            x0, y0 = box[:2]
            points = ([[x0 + 2.5, y0 + 6], [x0 + 5, y0 + 3], [x0 + 10, y0 + 9]]
                      if state == "ticked" else
                      [[x0 + 7.5, y0 + 5], [x0 + 10.5, y0 + 2.5], [x0 + 13, y0 + 5.5]])
            canvas.setLineWidth(0.8)
            for first, second in zip(points, points[1:]):
                canvas.line(*first, *second)
        else:
            points = []
        text(paragraph, x - (1.5 if state == "ambiguous" else 7), 417, 130, 10, "form_label")
        checks.append({"id": f"checkbox-{i + 1}", "state": state, "label_line_id": paragraph.id,
                       "box": box, "printed_mark": points})

    for extra in page.extra:
        text(*extra)
    if page.layout == "stamp_logo_signature":
        canvas.setStrokeColorRGB(0.42, 0.27, 0.31)
        canvas.setLineWidth(0.8)
        canvas.circle(519, HEIGHT - 449, 18, fill=0)
        canvas.bezier(159, HEIGHT-453, 164, HEIGHT-427, 181, HEIGHT-475, 208, HEIGHT-441)
        path = canvas.beginPath()
        path.moveTo(307, HEIGHT-435)
        path.lineTo(320, HEIGHT-447)
        path.lineTo(307, HEIGHT-459)
        path.lineTo(294, HEIGHT-447)
        path.close()
        canvas.drawPath(path)
    for column, paragraphs in enumerate(page.columns):
        offset, width = (171, 154) if len(page.columns) == 3 else (257, 236)
        spacing = (31 if column == 0 else 12) if page.layout == "loose_next_to_tight" else 23
        right = RIGHT - column * offset
        for index, paragraph in enumerate(paragraphs):
            text(paragraph, right, 492 + index * spacing, width, 14 if not index else 10.5,
                 f"column_{column + 1}")
    canvas.setLineWidth(0.55)
    canvas.line(365, HEIGHT - 671, RIGHT, HEIGHT - 671)
    for index, paragraph in enumerate(page.notes):
        text(paragraph, RIGHT, 697 + index * 21, 450, 9, "footnote" if index < 2 else "footer")
    return {"page": page.number, "rotation": page.rotation,
            **({"layout_tags": [page.layout]} if page.layout else {}), "table": {
        "id": logical_id, "fragment_id": fragment_id,
        "previous_page": 1 if page.number == 2 else None,
        "next_page": 2 if page.number == 1 else None,
        "rows": page.table.rows, "cols": page.table.cols,
        "border": "double" if page.double else "unruled" if page.table.ruled == "none" else "single"},
        "cells": cells, "checkboxes": checks, "text_plan": lines, "outlines": outlines}


def box_variant(pdf: bytes, plans: list[PagePlan], index: int) -> tuple[bytes, str, list[float]]:
    from pypdf import PdfWriter
    from pypdf.generic import NameObject, NumberObject, RectangleObject

    writer = PdfWriter(clone_from=io.BytesIO(pdf))
    inherited = index % 2 == 1
    media = [0, 0, WIDTH, HEIGHT]
    crop = [12, 17, WIDTH - 23, HEIGHT - 13] if (index // 2) % 2 else media
    boxes = {"/MediaBox": media, "/CropBox": crop}
    pages_tree = writer.root_object["/Pages"]
    for name, bounds in boxes.items():
        if inherited:
            pages_tree[NameObject(name)] = RectangleObject(bounds)
    for page, plan in zip(writer.pages, plans, strict=True):
        for name, bounds in boxes.items():
            if inherited:
                page.pop(NameObject(name), None)
            else:
                page[NameObject(name)] = RectangleObject(bounds)
        page[NameObject("/Rotate")] = NumberObject(plan.rotation)
    writer.add_metadata({"/Title": "HeOCR fictional procurement fixture", "/Producer": "hdocsyngen / ReportLab / pypdf"})
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue(), "inherited" if inherited else "direct", crop


def display_matrix(crop, rotation):
    left, bottom, right, top = crop
    # Row-major coefficients for x_px = a*x + b*y + c, y_px = d*x + e*y + f.
    points = {0: [1, 0, -left, 0, -1, top], 90: [0, 1, -bottom, 1, 0, -left],
              180: [-1, 0, right, 0, 1, -bottom], 270: [0, -1, top, -1, 0, right]}
    return [v * DPI / 72 for v in points[rotation]]


def raster_box(box, transform):
    a, b, c, d, e, f = transform
    x0, y0, x1, y1 = box
    points = [(a*x + b*y + c, d*x + e*y + f) for x in (x0, x1) for y in (y0, y1)]
    xs, ys = zip(*points, strict=True)
    return min(xs), min(ys), max(xs), max(ys)


def _near(first, second, tolerance=0.015):
    return all(abs(a - b) <= tolerance for a, b in zip(first, second, strict=True))


def verify_boxes(pdf, plans, placement, crop):
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(pdf), strict=True)
    pages_tree = reader.trailer["/Root"]["/Pages"]
    for ref, plan in zip(pages_tree["/Kids"], plans, strict=True):
        raw = ref.get_object()
        for name, wanted in (("/MediaBox", [0, 0, WIDTH, HEIGHT]), ("/CropBox", crop)):
            owner = raw if placement == "direct" else pages_tree
            if (name in raw) != (placement == "direct") or not _near(list(owner[name]), wanted):
                raise ValueError(f"Wrong {name} storage or bounds on page {plan.number}")
        if int(raw["/Rotate"]) != plan.rotation:
            raise ValueError(f"Wrong PDF rotation on page {plan.number}")


def verify_page(page, expected, crop):
    """Read native PDF glyphs and paths independently of the Canvas writer."""
    import fitz

    if not _near(list(page.cropbox), [crop[0], HEIGHT - crop[3], crop[2], HEIGHT - crop[1]]):
        raise ValueError(f"Resolved crop differs on page {expected['page']}")
    if page.rotation != expected["rotation"]:
        raise ValueError("Rendered page rotation differs from the page plan")
    left, _, _, top = crop

    def pdf_box(value):
        return [value[0] + left, top - value[3], value[2] + left, top - value[1]]

    def pdf_point(value):
        return [value[0] + left, top - value[1]]

    paths = page.get_drawings()
    found = [pdf_box(list(item[1])) for path in paths if "s" in path["type"]
             for item in path["items"] if item[0] == "re"]
    want = expected.pop("outlines")
    if len(found) != len(want) or not all(any(_near(box, candidate) for candidate in found) for box in want):
        raise ValueError(f"Ruled outlines differ on page {expected['page']}")
    segments = [pdf_point(item[1]) + pdf_point(item[2]) for path in paths
                for item in path["items"] if item[0] == "l"]
    for checkbox in expected["checkboxes"]:
        marks = checkbox["printed_mark"]
        if not all(any(_near(a + b, segment) for segment in segments)
                   for a, b in zip(marks, marks[1:])):
            raise ValueError(f"Missing checkbox mark on page {expected['page']}")

    spans = sorted(page.get_texttrace(), key=lambda span: span["seqno"])
    chars = iter([char for span in spans for char in span["chars"]])
    lines, tokens = [], []
    table_cells = {cell["id"]: cell for cell in expected["cells"]}
    for spec in expected.pop("text_plan"):
        glyphs = [next(chars, None) for _ in spec["painted"]]
        if any(c is None for c in glyphs) or "".join(chr(c[0]) for c in glyphs) != spec["painted"]:
            raise ValueError(f"Glyph readback mismatch on page {expected['page']}, line {spec['id']}")
        if not _near(pdf_point(glyphs[0][2]), spec["origin"]):
            raise ValueError(f"Glyph origin mismatch for {spec['id']}")
        boxes = [pdf_box(c[3]) for c in glyphs]
        box = union(boxes)
        if spec["cell_id"]:
            cell = table_cells[spec["cell_id"]]
            if not contains(cell["box"], box):
                raise ValueError(f"Line {spec['id']} leaves cell {cell['id']}")
        lines.append({key: spec[key] for key in ("id", "text", "region", "cell_id")} | {"box": box})
        for match in NUMBER.finditer(spec["text"]):
            # The source offsets define ownership. The reader supplies actual positioned glyph boxes.
            indices = [i for i, logical in enumerate(spec["indices"]) if match.start() <= logical < match.end()]
            literal = match.group()
            if "".join(chr(glyphs[i][0]) for i in indices) != literal:
                raise ValueError(f"Numeric glyph order mismatch for {spec['id']} at {match.start()}")
            kind, value = numeric_value(literal, spec["hint"])
            tokens.append({"id": f"n{len(tokens) + 1:03d}", "kind": kind, "literal": literal, "value": value,
                           "logical_span": [match.start(), match.end()], "line_id": spec["id"],
                           "cell_id": spec["cell_id"], "box": union([boxes[i] for i in indices])})
    if next(chars, None) is not None:
        raise ValueError(f"Unexpected native PDF glyphs on page {expected['page']}")

    matrix = display_matrix(crop, page.rotation)
    display_bounds = raster_box(crop, matrix)
    pix = page.get_pixmap(dpi=DPI, colorspace=fitz.csRGB, alpha=False)
    from PIL import Image

    image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    if not _near(display_bounds[:2], [0, 0]) or not _near(display_bounds[2:], image.size, 1.01):
        raise ValueError("PDF to raster size mismatch")
    for token in tokens:
        l, t, r, b = raster_box(token["box"], matrix)
        if l < 0 or t < 0 or r > pix.width or b > pix.height:
            raise ValueError(f"Number {token['id']} clips the raster")
        if image.crop((math.floor(l), math.floor(t), math.ceil(r), math.ceil(b))).getextrema()[0][0] > 160:
            raise ValueError(f"Number {token['id']} shows no raster ink")
    return image, expected | {"lines": lines, "numbers": tokens, "pdf_to_raster": matrix,
                              "raster_size": list(image.size), "dpi": DPI,
                              "verified": {"glyphs": sum(len(line["text"]) for line in lines),
                                           "numbers": len(tokens), "outlines": len(want),
                                           "checkboxes": len(expected["checkboxes"])}}


def contains(outer, inner, slop=0.015):
    return (outer[0] - slop <= inner[0] <= inner[2] <= outer[2] + slop
            and outer[1] - slop <= inner[1] <= inner[3] <= outer[3] + slop)


def union(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def prepare_scanifier(repo):
    path = repo / "experiments/scanifier_v2/degradations.py"
    rev = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    published = subprocess.check_output(["git", "-C", str(repo), "show",
                                         f"{rev}:experiments/scanifier_v2/degradations.py"])
    if path.read_bytes() != published:
        raise ValueError("Scanifier operators differ from their recorded Git revision")
    sys.path.insert(0, str(repo))
    module = importlib.import_module("experiments.scanifier_v2.degradations")
    if Path(module.__file__).resolve() != path.resolve():
        raise ValueError("Loaded an unexpected scanifier module")
    return module, {"repository": "HeOCR/hocrsyngen", "commit": rev, "module_sha256": sha256(published).hexdigest(),
                    "settings": SCAN_SETTINGS, "calibration": "invented parameters; no calibration captures"}


def degrade(image, seed, scans):
    settings = SCAN_SETTINGS
    scan = scans.paper_tint(image, seed, **settings["paper_tint"])
    scan = scans.spatial_noise(scan, seed + 1, **settings["spatial_noise"])
    edge = max(image.size)
    scan = scans.recompress(scan, seed + 2, long_edge=(edge, edge), quality=settings["recompress"]["quality"])
    if scan.size != image.size:
        raise ValueError("Scanifier changed the raster frame")
    return scan


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def put(folder, name, content, files):
    (folder / name).write_bytes(content)
    files[name] = {"sha256": sha256(content).hexdigest(), "bytes": len(content)}


def png(image):
    buffer = io.BytesIO()
    image.save(buffer, "PNG", dpi=(DPI, DPI), compress_level=3)
    return buffer.getvalue()


def office_tree(builder, plans, font):
    body = []
    symbols = {"empty": "☐", "ticked": "☑", "ambiguous": "☒"}
    for plan in plans:
        if plan.number > 1:
            body.append(PageBreak(builder.id("break")))
        body.extend(plan.heading)
        body.append(plan.table)
        for (state, _), paragraph in zip(CHECKS, plan.check_labels, strict=True):
            body.append(Paragraph(paragraph.id, [Run(symbols[state] + " "), *paragraph.runs]))
        body.extend(line[0] for line in plan.extra)
        for column in plan.columns:
            body.extend(column)
        body.extend(plan.notes)
    meta = Meta(template="procurement", look=RECIPE, seed=builder.seed, font=font, font_size_pt=10,
                text_sources=[{"id": "invented-recipe", "licence": "CC0-1.0", "source": RECIPE}])
    return Document(builder.doc_id, meta, body)


def generate(seed: int, count: int, out: Path, font_path: Path, scanifier: Path, *, line_layouts: bool = False):
    import cv2
    import fitz
    from fontTools.ttLib import TTFont
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont as ReportLabFont
    from reportlab.pdfgen.canvas import Canvas

    from .fonts import HELD_OUT_FAMILIES, HELD_OUT_SHA256, OPEN_FAMILIES
    from .procurement_office import stable_office, workbook

    if count < 1:
        raise ValueError("Document count must be positive")
    with TTFont(font_path, lazy=True) as metadata:
        family = metadata["name"].getDebugName(16) or metadata["name"].getDebugName(1)
        chars = {chr(code) for code in metadata.getBestCmap()}
    font_digest = sha256(font_path.read_bytes()).hexdigest()
    if family not in OPEN_FAMILIES or family in HELD_OUT_FAMILIES or font_digest in HELD_OUT_SHA256:
        raise ValueError("Use an approved open, unreserved font")
    pdfmetrics.registerFont(ReportLabFont(FONT_KEY, str(font_path)))
    scans, scan_provenance = prepare_scanifier(scanifier.resolve())
    cv2.setNumThreads(1)
    out.mkdir(parents=True, exist_ok=False)
    office_path = Path(__file__).with_name("procurement_office.py")
    provenance = {
        "recipe": RECIPE, "line_layouts": line_layouts,
        "output_licence": "CC0-1.0", "source_text": "authored fictional filler",
        "hdocsyngen_version": __version__,
        "code_sha256": {file.name: sha256(file.read_bytes()).hexdigest()
                        for file in (Path(__file__), office_path, Path(docx.__file__))},
        "tools": {name: version(name) for name in ("reportlab", "pypdf", "PyMuPDF", "Pillow",
                                                    "python-bidi", "openpyxl", "numpy", "fonttools")},
        "opencv": cv2.__version__, "python": sys.version.split()[0],
        "font": {"family": family, "file": font_path.name, "licence": OPEN_FAMILIES[family],
                 "sha256": font_digest},
        "scanifier": scan_provenance, "dpi": DPI,
        "pdf_writer": "ReportLab Canvas, then pypdf page metadata",
        "editable_sources": ["hdocsyngen DOCX", "openpyxl XLSX"],
    }
    manifest = {"schema": "hdoc_procurement_corpus.v1", "seed": seed, "provenance": provenance, "documents": []}
    inventory = {}
    totals = Counter()
    for index in range(count):
        doc_seed = seed + index
        doc_id = f"proc-{doc_seed}"
        builder = Builder(doc_id, doc_seed, TextPool([], {}))
        pages = [page_plan(builder, n, index, line_layouts) for n in range(1, PAGES+1)]
        office = office_tree(builder, pages, family)
        if errors := validate(office):
            raise ValueError(errors)
        editable = stable_office(docx.write(office))
        if errors := verify_docx(office, editable):
            raise ValueError(f"DOCX readback failed for {doc_id}: {errors[:3]}")
        spreadsheet = workbook(pages, WIDTHS, [state for state, _ in CHECKS], family)

        tmp = io.BytesIO()
        canvas = Canvas(tmp, pagesize=(WIDTH, HEIGHT), invariant=True, pageCompression=1,
                        initialFontName=FONT_KEY)
        expected = []
        for plan in pages:
            expected.append(paint_page(canvas, plan, chars))
            canvas.showPage()
        canvas.save()
        pdf, placement, crop = box_variant(tmp.getvalue(), pages, index)
        verify_boxes(pdf, pages, placement, crop)
        folder = out / doc_id
        folder.mkdir()
        files = {}
        truth = {"schema": SCHEMA, "document_id": doc_id, "seed": doc_seed, "pdf": "document.pdf",
                 "provenance": provenance,
                 "frame": {"name": "pdf_user_space", "unit": "pt", "origin": "MediaBox lower-left",
                           "axes": "x right, y up", "box_order": "x_min,y_min,x_max,y_max",
                           "rotation": "unrotated absolute PDF coordinates"},
                 "pages": []}
        put(folder, "document.pdf", pdf, files)
        put(folder, "source.docx", editable, files)
        put(folder, "source.xlsx", spreadsheet, files)
        put(folder, "source.tree.json", dumps(office).encode(), files)
        with fitz.open(stream=pdf, filetype="pdf") as native:
            for page, intended in zip(native, expected, strict=True):
                image, observed = verify_page(page, intended, crop)
                page_id = observed["page"]
                base = f"page-{page_id:02d}"
                scan_seed = random.Random(f"{RECIPE}/{doc_seed}/{page_id}").randrange(2**63)
                degraded = degrade(image, scan_seed, scans)
                put(folder, f"{base}.png", png(image), files)
                put(folder, f"{base}.scan.png", png(degraded), files)
                observed.update({"media_box": [0, 0, WIDTH, HEIGHT], "crop_box": crop,
                                 "box_storage": {"MediaBox": placement, "CropBox": placement},
                                 "raster": f"{base}.png", "degraded_raster": f"{base}.scan.png",
                                 "scan_seed": scan_seed})
                truth["pages"].append(observed)
                totals.update(observed["verified"])
                totals["pages"] += 1
                totals["cells"] += len(observed["cells"])
        put(folder, "truth.json", json_bytes(truth), files)
        manifest["documents"].append({"id": doc_id, "index": index, "seed": doc_seed,
                                      "pages": PAGES, "box_storage": placement, "files": files})
        inventory.update({f"{doc_id}/{name}": entry["sha256"] for name, entry in files.items()})
        if (index + 1) % 10 == 0:
            print(f"{index+1} documents verified", flush=True)
    manifest["counts"] = dict(totals) | {"documents": len(manifest["documents"])}
    content = json_bytes(manifest)
    (out / "manifest.json").write_bytes(content)
    inventory["manifest.json"] = sha256(content).hexdigest()
    (out / "SHA256SUMS").write_text(
        "".join(f"{pin}  {path}\n" for path, pin in sorted(inventory.items())), encoding="utf-8")
    return manifest
