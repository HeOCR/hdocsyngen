"""`ordered`: one-page documents whose reading order the source states without doubt.

Six families: a circular (one column of headed prose), a bulletin (the same flow set in two columns, right first), a
register (a ruled data table between prose), an intake record (ruled label-and-value tables), a protocol (nested
numbered lists, bullets and footnotes) and a statement (references, amounts, dates and Latin addresses). Every one
passes `reading_sequence.leave_out` by construction: plain paragraph styles only, ruled tables only, footnotes only.

Two columns and footnotes need a paged word processor: `PRODUCERS` names the writer routes each family is for.
`build(..., scale=s)` keeps the family, face and size and changes the amount of text, for `page_fill.fit_page`.
Prose, headings and list items come from the caller's text pool. Fixed labels are our own generic words (CC0).
"""
from __future__ import annotations

import random

from ..reading_sequence import digit_latin_share
from ..textpool import TextPool
from ..tree import AbstractNum, Document, Furniture, Level, Num, NumRef, Run, Table
from .. import values as V
from . import Builder, bullet_numbering, table_from_rows

FAMILIES = ("circular", "bulletin", "register", "intake", "protocol", "statement")
PRODUCERS = {"circular": ("word", "libreoffice", "chrome"), "bulletin": ("word", "libreoffice"),
             "register": ("word", "libreoffice", "chrome"), "intake": ("word", "libreoffice", "chrome"),
             "protocol": ("word", "libreoffice"), "statement": ("word", "libreoffice", "chrome")}
FONTS = ["David Libre", "Frank Ruhl Libre", "Noto Serif Hebrew", "Noto Sans Hebrew", "Heebo", "Assistant", "Alef",
         "Rubik", "Miriam Libre"]
INTAKE_LABELS = ["כינוי הרשומה", "סוג הפנייה", "אופן הקבלה", "יחידה מטפלת", "מועד הרישום", "מספר סימוכין",
                 "רמת הדחיפות", "שפת הטיפול", "אמצעי המענה", "מצב נוכחי", "מספר הצרופות", "מועד המעקב"]
STATEMENT_LABELS = ["סימוכין", "תאריך הפקה", "תקופת החיוב", "לבירורים", "אתר מידע", "מזהה לקוח"]
COLUMN_HEADS = ["סעיף", "תיאור", "כמות", "סכום", "שיעור", "מועד", "מזהה", "הערה"]


def _words(runs) -> int:
    return sum(len(r.text.split()) for r in runs)


def _sections(b: Builder, budget: int, p_value: float = 0.15) -> list:
    body, used = [], 0
    while used < budget:
        body.append(b.heading(2, [Run(b.pool.phrase(b.rng, 2, 5))]))
        used += 5
        for k in range(b.rng.randint(1, 3)):
            if k and used >= budget:
                break
            runs = []
            for j in range(b.rng.randint(1, 3)):
                runs += ([Run(" ")] if j else []) + b.prose_runs(p_value, 6, 22)
            body.append(b.para(runs, align="justify"))
            used += _words(runs)
    return body


def _title(b: Builder) -> list:
    return [b.heading(1, [Run(b.pool.phrase(b.rng, 2, 6))]),
            b.para([Run("מסמך מספר "), Run(str(b.rng.randint(100, 9999)), "num", kind="id"), Run(", "),
                    *V.date(b.rng)])]


def circular(b: Builder, scale: float):
    return _title(b) + _sections(b, round(430 * scale)), {}


def bulletin(b: Builder, scale: float):
    return _title(b) + _sections(b, round(470 * scale), 0.1), {"columns": 2}


def _data_table(b: Builder, n_rows: int, n_cols: int):
    heads = b.rng.sample(COLUMN_HEADS, n_cols)
    rows: list[list] = [heads]
    for i in range(1, n_rows + 1):
        row: list = [b.pool.phrase(b.rng, 1, 3)]
        for _ in range(n_cols - 1):
            row.append(b.rng.choice([V.amount, V.percent, V.date])(b.rng) if b.rng.random() < 0.85
                       else b.pool.phrase(b.rng, 1, 2))
        rows.append(row)
    merges = {}
    if n_rows >= 6 and b.rng.random() < 0.5:                       # a group line across the table
        at = b.rng.randint(2, n_rows - 2)
        rows[at] = [b.pool.phrase(b.rng, 2, 4)] + [""] * (n_cols - 1)
        merges[(at, 0)] = (1, n_cols)
    widths = [2.0] + [1.0] * (n_cols - 1)
    return table_from_rows(b, rows, merges=merges, ruled=b.rng.choice(["all", "all", "rows", "header"]),
                           col_widths=widths)


def register(b: Builder, scale: float):
    rows = max(5, min(34, round(18 * scale)))
    body = _title(b) + [b.para(b.prose_runs(0.2, 12, 30), align="justify"),
                        _data_table(b, rows, b.rng.choice([3, 4, 4, 5]))]
    return body + _sections(b, round(90 * scale)), {}


def intake(b: Builder, scale: float):
    body, parts = _title(b), max(2, min(5, round(3 * scale)))
    for _ in range(parts):
        body.append(b.heading(2, [Run(b.pool.phrase(b.rng, 2, 4))]))
        labels = b.rng.sample(INTAKE_LABELS, b.rng.randint(3, 6))
        rows = [[label, b.rng.choice([V.date, V.fake_id])(b.rng) if b.rng.random() < 0.4
                 else b.pool.phrase(b.rng, 1, 6)] for label in labels]
        body.append(table_from_rows(b, rows, header_rows=0, ruled="all", col_widths=[1.0, 2.2]))
    return body + _sections(b, round(70 * scale)), {}


def protocol(b: Builder, scale: float):
    numbered = AbstractNum(1, [Level("decimal", "%1."), Level("hebrew1", "(%2)")])
    body, used, budget, listed = _title(b), 0, round(360 * scale), []
    while used < budget:
        body.append(b.heading(2, [Run(b.pool.phrase(b.rng, 2, 5))]))
        used += 5
        for _ in range(b.rng.randint(2, 4)):
            runs = b.prose_runs(0.2, 8, 28)
            item = b.para(runs, num=NumRef(1, 0), style="list")
            body.append(item)
            listed.append(item)
            used += _words(runs)
            if b.rng.random() < 0.4:
                for _ in range(b.rng.randint(2, 3)):
                    sub = [Run(b.pool.phrase(b.rng, 3, 10))]
                    body.append(b.para(sub, num=NumRef(1, 1), style="list"))
                    used += _words(sub)
        if b.rng.random() < 0.5:
            for _ in range(b.rng.randint(2, 4)):
                body.append(b.para([Run(b.pool.phrase(b.rng, 3, 9))], num=NumRef(2, 0), style="list"))
                used += 7
    for item in sorted(b.rng.sample(listed, min(len(listed), b.rng.randint(2, 4))), key=listed.index):
        b.footnote(item)
    return body, {"abstract_nums": [numbered, bullet_numbering()], "nums": [Num(1, 1), Num(2, 2)]}


def statement(b: Builder, scale: float):
    makers = {"סימוכין": V.fake_id, "תאריך הפקה": V.date, "תקופת החיוב": V.date, "לבירורים": V.email,
              "אתר מידע": V.url, "מזהה לקוח": V.fake_id}
    body = _title(b) + [b.para([Run(f"{label}: "), *makers[label](b.rng)]) for label in
                        b.rng.sample(STATEMENT_LABELS, b.rng.randint(4, 6))]
    rows = max(5, min(30, round(14 * scale)))
    body.append(_data_table(b, rows, b.rng.choice([4, 5])))
    for _ in range(max(2, round(5 * scale))):
        body.append(b.para([*b.prose_runs(1.0, 6, 18), Run(" "), *V.amount(b.rng)], align="justify"))
    return body, {}


_MAKERS = {"circular": circular, "bulletin": bulletin, "register": register, "intake": intake,
           "protocol": protocol, "statement": statement}


def data_tables(doc: Document) -> frozenset[str]:
    """The declaration `reading_sequence` asks for: every table these families build holds data, none is layout."""
    if not doc.meta.template.startswith("ordered:"):
        raise ValueError(f"not an `ordered` document: {doc.meta.template}")
    return frozenset(b.id for b in doc.body if isinstance(b, Table))


HEAVY_DIGITS_LATIN = 0.20            # share of the non-space characters of a page's units


def strata(doc: Document, units: list[dict]) -> list[str]:
    """The kinds of page this is, by script from the tree and its sequence units; a page may be of several. An intake
    record's label-and-value tables make it form-like, not a data-table page."""
    family = doc.meta.template.partition(":")[2]
    tags = ["two_columns" if doc.meta.columns == 2 else "single_column"]
    if family == "intake":
        tags.append("form_like")
    elif data_tables(doc):
        tags.append("data_table")
    if doc.nums or doc.notes:
        tags.append("lists_and_footnotes")
    if digit_latin_share([u["text"] for u in units]) >= HEAVY_DIGITS_LATIN:
        tags.append("heavy_digits_latin")
    return tags


def build(doc_id: str, seed: int, pool: TextPool, scale: float = 1.0, family: str | None = None) -> Document:
    b = Builder(doc_id, seed, pool)
    # the family and look have their own stream, so that they do not change with the amount of text
    look = random.Random(f"ordered-look:{seed}")
    family = family or look.choice(FAMILIES)
    face, size = look.choice(FONTS), look.choice([10.0, 10.5, 11.0, 12.0])
    body, extra = _MAKERS[family](b, scale)
    meta = b.meta(f"ordered:{family}", "ordered", face)
    meta.font_size_pt = size
    meta.columns = extra.pop("columns", 1)
    footer = [b.para([Run("1", "num", field="page")], align="center")]
    return Document(doc_id, meta, body, b.notes, Furniture(footer=footer), **extra)
