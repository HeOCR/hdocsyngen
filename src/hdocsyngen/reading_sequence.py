"""One reading sequence for a page, taken from the source tree by script.

The order is the source's structure: body blocks in tree order (a multi-column page flows in that order, the right
column first), headings before their sections, lists in item order, tables row by row with the start (right) cell
first and each cell its own unit (a merged cell once, at its top-start position), then the footnotes in the order of
their numbers. Running headers, footers and page numbers are left out. A numbered paragraph's unit starts with its
label.

Footnote numbers are printed text, so they are part of the units: the reference mark sits in its paragraph where the
source anchors it, and each footnote's unit starts with its own number. Both are listed in the unit's `marks`
([{"offset", "text"}], offsets into the unit's text). They are what the source says a producer draws: a page check
must confirm each against the drawn glyphs and hold a page where it cannot.

Every table must be declared by the caller as a data table (`data_tables`), never one used for layout. A cell's unit
records its table's ruling style.

A tree with a structure that has no single obvious order is not given one: `leave_out` names the reasons and
`sequence` refuses it. No PDF stream order or PDF reader's order is used anywhere here.

These are block units. Splitting a block into its rendered lines needs the page's glyph positions and is not done here.
"""
from __future__ import annotations

import unicodedata
from collections.abc import Collection

from .numbering import model_labels
from .tree import Document, Heading, PageBreak, Paragraph, Table, text_of, validate

# Paragraph styles that set a paragraph in the plain flow. Any other style may place text beside other text.
FLOW_STYLES = frozenset({None, "title", "list"})


class LeftOut(ValueError):
    """The tree has no single obvious reading order."""

    def __init__(self, reasons: list[str]):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


def digit_latin_share(lines: list[str]) -> float:
    """Digits and Latin letters as a share of the non-space characters."""
    chars = [c for line in lines for c in line if not c.isspace()]
    hits = sum(c.isdigit() or (c.isalpha() and unicodedata.name(c, "").startswith("LATIN")) for c in chars)
    return hits / len(chars) if chars else 0.0


def leave_out(doc: Document, data_tables: Collection[str] = ()) -> list[str]:
    """Why this tree gets no sequence; an empty list means it gets one."""
    reasons = set()
    if validate(doc):
        reasons.add("invalid_tree")
    paragraphs = []
    for block in doc.body:
        if isinstance(block, PageBreak):
            reasons.add("page_break")
        elif isinstance(block, Table):
            if block.id not in data_tables:
                reasons.add("undeclared_table")
            if block.ruled == "none":
                reasons.add("unruled_table")
            if block.blocks > 1:
                reasons.add("side_by_side_table")
            if block.rows < 2 or block.cols < 2:
                reasons.add("one_row_or_column_table")
            paragraphs += [p for cell in block.cells for p in cell.paragraphs]
        else:
            paragraphs.append(block)
    for note in doc.notes:
        if note.kind != "footnote":
            reasons.add("endnote")
        paragraphs += note.paragraphs
    for p in paragraphs:
        if isinstance(p, Paragraph) and p.style not in FLOW_STYLES:
            reasons.add("placed_style")
        if any(r.field is not None for r in p.runs):
            reasons.add("field_in_body")
    # a note must be numbered by an anchor in the body or in a table cell
    anchored = {a.note_id for block in doc.body if not isinstance(block, PageBreak)
                for p in ([q for c in block.cells for q in c.paragraphs] if isinstance(block, Table) else [block])
                for a in p.notes}
    if any(note.id not in anchored for note in doc.notes):
        reasons.add("unreached_footnote")
    if doc.meta.columns not in (1, 2):
        reasons.add("column_count")
    return sorted(reasons)


def sequence(doc: Document, data_tables: Collection[str] = ()) -> list[dict]:
    """The units in reading order: {"id", "kind": body|heading|cell|footnote, "text", "marks", "paragraphs"}, plus a
    cell's table, position and ruling style. `paragraphs` are the unit's printed source paragraphs, each with its own
    text and the strings in it that a producer draws itself (list label, footnote numbers). Empty cells give no unit.
    Raises LeftOut."""
    reasons = leave_out(doc, data_tables)
    if reasons:
        raise LeftOut(reasons)
    labels = model_labels(doc)
    units: list[dict] = []
    numbers: dict[str, int] = {}        # note id -> its number: anchors are numbered as the sequence meets them

    def add(unit_id: str, kind: str, paragraphs, number: int | None = None, **extra):
        text, marks, parts = "", [], []
        for p in paragraphs:
            raw, line, here, done = text_of(p), "", [], 0
            for anchor in sorted(p.notes, key=lambda a: a.offset):
                numbers[anchor.note_id] = len(numbers) + 1
                line += raw[done:anchor.offset]
                here.append((len(line), str(numbers[anchor.note_id])))
                line += here[-1][1]
                done = anchor.offset
            line += raw[done:]
            if p.id in labels:
                line = f"{labels[p.id]} {line}"
                here = [(at + len(labels[p.id]) + 1, mark) for at, mark in here]
            if not line.strip():
                continue
            if text:
                text += "\n"
            elif number is not None:                    # the footnote's own number opens its unit
                marks.append({"offset": 0, "text": str(number)})
                text = f"{number} "
            mine = [{"offset": at, "text": mark} for at, mark in here]
            opening = marks[:1] if number is not None and not parts else []
            parts.append({"id": p.id, "text": text + line if opening else line,
                          "drawn_by_producer": ([labels[p.id]] if p.id in labels else [])
                          + [m["text"] for m in opening + mine]})
            marks += [{"offset": len(text) + at, "text": mark} for at, mark in here]
            text += line
        if text:
            units.append({"id": unit_id, "kind": kind, "text": text, "marks": marks, "paragraphs": parts, **extra})

    for block in doc.body:
        if isinstance(block, Table):
            for cell in sorted(block.cells, key=lambda c: (c.r, c.c)):      # c counts from the start (right) side
                add(cell.paragraphs[0].id if cell.paragraphs else f"{block.id}:{cell.r}:{cell.c}", "cell",
                    cell.paragraphs, table=block.id, r=cell.r, c=cell.c, ruled=block.ruled)
        else:
            add(block.id, "heading" if isinstance(block, Heading) else "body", [block])
    notes = {n.id: n for n in doc.notes}
    for note_id, number in list(numbers.items()):
        add(note_id, "footnote", notes[note_id].paragraphs, number=number)
    return units
