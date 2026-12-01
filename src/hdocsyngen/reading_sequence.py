"""One reading sequence for a page, taken from the source tree by script.

The order is the source's structure: body blocks in tree order (a multi-column page flows in that order, the right
column first), headings before their sections, lists in item order, tables row by row with the start (right) cell
first and each cell its own unit (a merged cell once, at its top-start position), then the footnotes in the order of
their numbers. Running headers, footers and page numbers are left out. A numbered paragraph's unit starts with its
label.

A tree with a structure that has no single obvious order is not given one: `leave_out` names the reasons and
`sequence` refuses it. No PDF stream order or PDF reader's order is used anywhere here.

These are block units. Splitting a block into its rendered lines needs the page's glyph positions and is not done here.
Footnote reference marks, which producers draw, are not part of any unit.
"""
from __future__ import annotations

from .numbering import model_labels
from .tree import Document, Heading, PageBreak, Paragraph, Table, text_of, validate

# Paragraph styles that set a paragraph in the plain flow. Any other style may place text beside other text.
FLOW_STYLES = frozenset({None, "title", "list"})


class LeftOut(ValueError):
    """The tree has no single obvious reading order."""

    def __init__(self, reasons: list[str]):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


def leave_out(doc: Document) -> list[str]:
    """Why this tree gets no sequence; an empty list means it gets one."""
    reasons = set()
    if validate(doc):
        reasons.add("invalid_tree")
    paragraphs = []
    for block in doc.body:
        if isinstance(block, PageBreak):
            reasons.add("page_break")
        elif isinstance(block, Table):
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
    if doc.meta.columns not in (1, 2):
        reasons.add("column_count")
    return sorted(reasons)


def sequence(doc: Document) -> list[dict]:
    """The units in reading order: {"id", "kind": body|heading|cell|footnote, "text"}, plus the table position of a
    cell. Empty cells give no unit. Raises LeftOut."""
    reasons = leave_out(doc)
    if reasons:
        raise LeftOut(reasons)
    labels = model_labels(doc)

    def joined(paragraphs) -> str:
        parts = []
        for p in paragraphs:
            text = text_of(p)
            if p.id in labels:
                text = f"{labels[p.id]} {text}"
            if text.strip():
                parts.append(text)
        return "\n".join(parts)

    units: list[dict] = []
    anchored: list[str] = []            # note ids in the order of their anchors, which is their numbering order

    def add(unit_id: str, kind: str, paragraphs, **extra):
        text = joined(paragraphs)
        if text:
            units.append({"id": unit_id, "kind": kind, "text": text, **extra})

    for block in doc.body:
        if isinstance(block, Table):
            for cell in sorted(block.cells, key=lambda c: (c.r, c.c)):      # c counts from the start (right) side
                add(cell.paragraphs[0].id if cell.paragraphs else f"{block.id}:{cell.r}:{cell.c}", "cell",
                    cell.paragraphs, table=block.id, r=cell.r, c=cell.c)
                anchored += [a.note_id for p in cell.paragraphs for a in sorted(p.notes, key=lambda a: a.offset)]
        else:
            add(block.id, "heading" if isinstance(block, Heading) else "body", [block])
            anchored += [a.note_id for a in sorted(block.notes, key=lambda a: a.offset)]
    notes = {n.id: n for n in doc.notes}
    for note_id in anchored:
        add(note_id, "footnote", notes[note_id].paragraphs)
    return units
