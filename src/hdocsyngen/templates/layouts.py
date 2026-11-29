"""`layouts`: one printed page built from the harder printed page layouts.

Margin headings beside numbered sections, unruled tables with a ruled header line, two-column lists, dotted fill-in
lines with captions under them, signature rows, inline blanks, check boxes, centred sub-headings, a split running
foot and a footnote. Running prose may be set in two columns, right first.
The tree order is the reading order: a margin heading comes just before the section it heads,
a two-column list is numbered down its columns and read column by column, and a form row is read cell by cell from the right.

Layout hints are paragraph styles, which only the HTML writer draws (Chrome); the DOCX writer prints plain paragraphs.
Prose, headings and list items come from the caller's text pool. Form labels are our own generic words (CC0).
"""
from __future__ import annotations

import re

from ..textpool import TextPool
from ..tree import Document, Furniture, Paragraph, Run, Table, iter_paragraphs
from .. import values as V
from . import Builder, table_from_rows

_HEBREW_WORD = re.compile("[א-ת]{2}")
_CURLY_DOUBLE = str.maketrans({c: '"' for c in "\u201c\u201d\u201e\u201f"})
KINDS = ("prose", "regulation", "schedule", "columns", "form", "approval")
FONTS = ["Frank Ruhl Libre", "Frank Ruehl CLM", "David Libre", "David CLM", "Hadasim CLM", "Noto Serif Hebrew",
         "Miriam Libre", "Noto Sans Hebrew", "Assistant"]
FIELD_LABELS = ["שם מלא", "מספר זהות", "מספר דרכון", "כתובת למשלוח דואר", "מספר טלפון", "דואר אלקטרוני",
                "תאריך הגשה", "מקום הרישום", "שם הגוף המגיש", "מספר תיק", "תפקיד", "שם הסניף", "מספר חשבון",
                "יישוב", "מיקוד", "מועד התחילה"]
CAPTION_ROWS = [["שם הנציג", "מועד המסירה", "אישור קבלה"], ["קוד הפריט", "תיאור קצר", "כמות מבוקשת"],
                ["שדרה", "קומה", "אזור", "ארץ"], ["איש קשר", "טלפון נייד", "שעות פעילות", "הערה"],
                ["בודק הבקשה", "דרגה", "ראשי תיבות"], ["מקבל הטופס", "שעת הקבלה", "מספר אסמכתה"]]
SIGNER_ROLES = ["מנהל היחידה", "עורך דין", "יושב ראש הוועדה", "חשב", "רשם", "מזכיר המועצה"]
PART_LETTERS = "אבגדה"
SUB_LETTERS = "אבגדהוזח"


def _straighten_quotes(paragraphs) -> None:
    """Curly double quotes become the ASCII quote: several open faces share one glyph between the opening and closing
    forms, so a PDF cannot say which was drawn and the exact line check holds the page."""
    for p in paragraphs:
        for run in p.runs:
            run.text = run.text.translate(_CURLY_DOUBLE)


def _phrase(b: Builder, lo: int, hi: int) -> str:
    """A pool phrase fit to stand alone: it has Hebrew letters and no half-open bracket."""
    for _ in range(40):
        text = b.pool.phrase(b.rng, lo, hi)
        if _HEBREW_WORD.search(text) and text.count("(") == text.count(")"):
            return text
    raise ValueError("The pool yields no stand-alone phrase")


def _prose(b: Builder, lo: int, hi: int) -> list[Run]:
    """Pool sentences, sometimes with a generated value, until the paragraph has lo..hi words."""
    runs: list[Run] = []
    target, words = b.rng.randint(lo, hi), 0
    while words < target:
        more = b.prose_runs(0.12, 3, 20)
        if runs:
            runs.append(Run(" "))
        runs += more
        words += sum(len(r.text.split()) for r in more)
    return runs


def _centre(b: Builder, text: str, style: str) -> Paragraph:
    return b.para([Run(text)], align="center", style=style)


def _dots(b: Builder, lo: int, hi: int) -> str:
    return "." * b.rng.randint(lo, hi)


def regulation(b: Builder, budget: int) -> list:
    body, section = [], b.rng.randint(1, 40)
    used = 0
    margin = b.rng.random() < 0.85
    while used < budget:
        if margin:
            body.append(b.para([Run(_phrase(b, 2, 4))], style="margin-head"))
        subs = b.rng.randint(1, 3)
        for k in range(subs):
            runs = [Run(f"({SUB_LETTERS[k]}) ")] if subs > 1 else []
            if k == 0:
                runs = [Run(f"{section}. ", "num"), *runs]
            text = _prose(b, 12, 55)
            body.append(b.para(runs + text, align="justify", style=None if k == 0 else "indent-first"))
            used += sum(len(r.text.split()) for r in text) + 8
        if b.rng.random() < 0.35:
            n = b.rng.randint(2, 4)
            for j in range(1, n + 1):
                end = "." if j == n else ";"
                body.append(b.para([Run(f"({j}) "), Run(_phrase(b, 3, 8) + end)], style="subitem"))
                used += 10
        section += 1
    return body


def schedule(b: Builder, budget: int) -> list:
    body = [_centre(b, _phrase(b, 1, 2), "sub-head"),
            _centre(b, "חלק " + b.rng.choice(PART_LETTERS) + "'", "sub-head"),
            b.para([Run("(תקנה "), Run(str(b.rng.randint(1, 90)), "num"), Run(")")], align="center")]
    cols = b.rng.choice([3, 3, 4])
    rows = [[_phrase(b, 1, 3) for _ in range(cols)]]
    for i in range(1, max(4, min(14, budget // 22)) + 1):
        label = [Run(f"{i}. ", "num"), Run(_phrase(b, 2, b.rng.choice([5, 5, 12])))]
        mid = [[Run(f"{b.rng.randint(1, 900)}.{b.rng.randint(0, 99):02d}", "num", kind="amount")]
               for _ in range(cols - 2)]
        rows.append([label, *mid, [Run(_phrase(b, 1, b.rng.choice([3, 3, 10])))]])
    widths = [2.4, *[1.0] * (cols - 2), 1.4]
    body.append(table_from_rows(b, rows, ruled="header", col_widths=widths))
    return body


def columns(b: Builder, budget: int) -> list:
    body = [_centre(b, _phrase(b, 1, 3), "sub-head"),
            b.para([Run("(סעיף "), Run(str(b.rng.randint(1, 30)), "num"), Run(")")], align="center")]
    n = max(8, min(30, budget // 5))
    n += n % 2
    # numbers run down the right column and go on in the left, so the page itself shows the reading order
    mark = b.rng.choice(("{}. ", "({}) ", "({}) "))
    items = [b.para([Run(mark.format(k), "num"), Run(_phrase(b, 1, 2))], style="twocol") for k in range(1, n + 1)]
    return body + items


def prose_columns(b: Builder, budget: int) -> list:
    """Running prose set in two columns, right first: a spanning head, then numbered sections.

    Each paragraph is short and is kept whole in one column, so its lines stay one block of one column.
    """
    body = [_centre(b, _phrase(b, 2, 4), "sub-head")]
    section, used = b.rng.randint(1, 30), 0
    while used < budget:
        if b.rng.random() < 0.25:
            body.append(b.para([Run(_phrase(b, 1, 3))], style="col-head"))
        for k in range(b.rng.randint(1, 3)):
            text = _prose(b, 10, 40)
            lead = [Run(f"{section}. ", "num")] if k == 0 else []
            body.append(b.para(lead + text, align="justify", style="col-prose" if k == 0 else "col-prose-more"))
            used += sum(len(r.text.split()) for r in text)
        section += 1
    return body


def _caption_table(b: Builder, captions: list[str]) -> Table:
    n = len(captions)
    lo, hi = {3: (24, 40), 4: (18, 26)}[n]
    rows = [[[Run(_dots(b, lo, hi))] for _ in captions], [[Run(c)] for c in captions]]
    table = table_from_rows(b, rows, header_rows=0, ruled="none")
    for cell in table.cells:
        for p in cell.paragraphs:
            p.align, p.style = "center", "caption" if cell.r else "dotline"
    return table


def _blank_grid(b: Builder) -> Table:
    heads = [_phrase(b, 1, 3) for _ in range(b.rng.choice([3, 4]))]
    rows = [[[Run(h)] for h in heads]]
    rows += [[[Run(_dots(b, 16, 26))] for _ in heads] for _ in range(b.rng.randint(2, 4))]
    table = table_from_rows(b, rows, ruled="none")
    for cell in table.cells:
        for p in cell.paragraphs:
            p.style = "uline" if cell.header else "dotline"
    return table


def form(b: Builder, budget: int) -> list:
    body, used, part = [], 0, 0
    while used < budget and part < 5:
        body.append(b.para([Run(f"חלק {PART_LETTERS[part]}': " + _phrase(b, 1, 3))], style="part-head"))
        part += 1
        for _ in range(b.rng.randint(1, 3)):
            pick = b.rng.choice(("fields", "captions", "grid", "checks", "prose"))
            if pick == "fields":
                for label in b.rng.sample(FIELD_LABELS, b.rng.randint(2, 6)):
                    body.append(b.para([Run(f"{label}: {_dots(b, 24, 70)}")], style="field"))
                    used += 11
            elif pick == "captions":
                body.append(_caption_table(b, b.rng.choice(CAPTION_ROWS)))
                used += 28
            elif pick == "grid":
                body.append(_blank_grid(b))
                used += 40
            elif pick == "checks":
                for _ in range(b.rng.randint(2, 3)):
                    body.append(b.para([Run(f"{_phrase(b, 3, 8)} {_dots(b, 12, 30)}")], style="check"))
                    used += 14
            else:
                text = _prose(b, 10, 35)
                body.append(b.para(text, align="justify"))
                used += sum(len(r.text.split()) for r in text) + 6
    return body


def approval(b: Builder, budget: int) -> list:
    year = b.rng.randint(2024, 2027)
    body = [_centre(b, "אישור", "sub-head"),
            b.para([Run("הריני לרשום כי הטופס נמסר למשרדנו בידי ______________ בשעות הקבלה, כי צורפו אליו "
                        "______________ נספחים, וכי העתק ממנו נשמר בתיק מספר ______________ לצורך המשך הטיפול.")],
                   align="justify"),
            b.para(_prose(b, 12, 30), align="justify")]
    for _ in range(b.rng.randint(1, 2)):
        body.append(_caption_table(b, b.rng.choice(CAPTION_ROWS)))
    body += [b.para([Run("תאריך: "), *V.date(b.rng, year, year)]),
             b.para([Run(_phrase(b, 2, 2))], align="end", style="spaced"),
             b.para([Run(b.rng.choice(SIGNER_ROLES))], align="end", style="signer-role")]
    return body


SECTIONS = {"prose": prose_columns, "regulation": regulation, "schedule": schedule, "columns": columns, "form": form, "approval": approval}
# page plans: (section kinds, word budget per section)
PLANS = [(("regulation",), (330,)), (("regulation",), (330,)), (("regulation", "schedule"), (110, 150)),
         (("schedule",), (260,)), (("approval", "columns"), (60, 110)), (("regulation", "columns"), (120, 100)),
         (("form",), (300,)), (("form",), (300,)), (("form", "approval"), (150, 60)),
         (("prose",), (520,)), (("prose",), (520,))]


def build(doc_id: str, seed: int, pool: TextPool) -> Document:
    b = Builder(doc_id, seed, pool)
    kinds, budgets = b.rng.choice(PLANS)
    body = [block for kind, budget in zip(kinds, budgets) for block in SECTIONS[kind](b, budget)]
    if b.rng.random() < 0.45:
        marked = [p for p in body if isinstance(p, Paragraph) and p.style in (None, "indent-first")]  # not in columns
        if marked:
            b.footnote(b.rng.choice(marked))
    title = _phrase(b, 2, 3)
    date = f"{b.rng.randint(1, 28)}.{b.rng.randint(1, 12)}.{b.rng.randint(1996, 2027)}"
    start = b.para([Run(f"{title} {b.rng.randint(1000, 9999)}, "), Run(date, "num", kind="date")], style="foot-start")
    end = b.para([Run(str(b.rng.randint(2, 1900)), "num")], style="foot-end")
    footer = [start, end] if b.rng.random() < 0.75 else [end, start]
    if footer[0] is end:                      # mirrored pages: the number sits at the right
        end.style, start.style = "foot-start", "foot-end"
    meta = b.meta(f"layouts:{'+'.join(kinds)}", "gazette", b.rng.choice(FONTS))
    meta.font_size_pt = b.rng.choice([9.5, 10.0, 10.5, 11.0])
    doc = Document(doc_id, meta, body, b.notes, Furniture(footer=footer))
    _straighten_quotes([p for _, p in iter_paragraphs(doc)])
    return doc
