"""Source plans for the invented Hebrew problems regression suite."""
from __future__ import annotations

from dataclasses import dataclass, field
import random

from .templates import Builder, section_numbering, table_from_rows
from .textpool import TextPool
from .tree import Document, Furniture, Meta, Note, NoteAnchor, Num, NumRef, PageBreak, Run, text_of, validate

FORMATS = {
    "bidi_runs": ("docx", "pdf", "pptx"),
    "bidi_punctuation": ("docx", "pdf", "pptx"),
    "rtl_numbers": ("docx", "pdf", "xlsx"),
    "rtl_dates": ("docx", "pdf", "xlsx"),
    "hebrew_dates": ("docx", "pdf"),
    "footnotes": ("docx", "pdf"),
    "endnotes": ("docx", "pdf"),
    "text_boxes": ("docx", "pptx", "pdf"),
    "text_box_order": ("docx", "pdf"),
    "fields": ("docx", "pdf"),
    "tracked_insertions": ("docx",),
    "tracked_deletions": ("docx",),
    "rtl_tables": ("docx", "pdf", "xlsx"),
    "merged_cells": ("docx", "pdf", "xlsx"),
    "numbered_lists": ("docx", "pdf"),
    "columns": ("docx", "pdf"),
    "furniture": ("docx", "pdf"),
    "broken_tounicode": ("pdf",),
    "mixed_scanned_pages": ("pdf",),
    "slide_shapes": ("pptx", "pdf"),
}
FAMILIES = tuple(FORMATS)
TOPICS = ("לוחות גוון", "קוביות נייר", "סימוני מדף", "דגמי צל", "ריבועי בד",
          "מסגרות ניסוי", "טבעות צבע", "דגלי תרגול", "מגשי קרטון", "תגי תצוגה")
MONTHS = ("ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני", "יולי", "אוגוסט",
          "ספטמבר", "אוקטובר", "נובמבר", "דצמבר")


@dataclass
class Problem:
    tree: Document
    format: str
    targets: dict = field(default_factory=dict)

    @property
    def family(self):
        return self.tree.meta.look

    @property
    def id(self):
        return self.tree.doc_id


def plan(family: str, seed: int, fmt: str, font: str = "David Libre") -> Problem:
    if family not in FORMATS or fmt not in FORMATS[family]:
        raise ValueError(f"Unknown family or format: {family}/{fmt}")
    if type(seed) is not int or seed < 0:
        raise ValueError("seed must be a non-negative integer")
    ident = f"synthetic-{family.replace('_', '-')}-{seed:04d}"
    b = Builder(ident, seed, TextPool([], {}))
    rng = random.Random(seed)
    serial = 1000 + seed
    topic = rng.choice(TOPICS)
    n = 1087 + rng.randrange(8000)
    month, day = rng.randint(1, 12), rng.randint(1, 28)
    opening = b.para([Run(f"דף תרגול מומצא על {topic} "), Run(str(serial), "num")])
    targets = {}
    body = [opening]
    notes = []
    furniture = Furniture()
    meta = Meta(template="synthetic-problems-v0.1", look=family, seed=seed, font=font,
                text_sources=[{"id": ident, "licence": "CC0-1.0", "source": "invented source tree"}])

    def paragraph(text):
        return b.para([Run(text)])

    def target(runs):
        p = b.para(runs)
        body.append(p)
        return p

    if family == "bidi_runs":
        target([Run("הקבוצה "), Run(f"LUMEN-{serial}", "en"), Run(" בודקת את "),
                Run(f"BOX-{n}", "en"), Run(" לפני הסגירה")])
    elif family == "bidi_punctuation":
        target([Run("התקבלה הערה "), Run(f"QA(BOX-{n}, LAB)", "en"), Run(" להמשך הבדיקה")])
    elif family == "rtl_numbers":
        target([Run("ערך לדוגמה "), Run(f"{n:,}.25", "num", kind="amount"),
                Run(" שקלים ושיעור "), Run(f"{rng.randint(10, 98)}%", "num", kind="percent"),
                Run(" לסדרה")])
    elif family == "rtl_dates":
        target([Run("הפעילות המדומה תחל ביום "),
                Run(f"2035-{month:02d}-{day:02d}", "num", kind="date"), Run(" ותימשך יומיים")])
    elif family == "hebrew_dates":
        target([Run("התאריך המדומה הוא "),
                Run(f"{day} ב{MONTHS[month-1]} 2035", kind="date"), Run(" בבוקר")])
    elif family in ("footnotes", "endnotes"):
        anchor = paragraph(f"בקרת הגוון מחייבת עיון בהבהרה על {topic}")
        note = Note(b.id("n"), family[:-1], [paragraph(f"הבהרה מומצאת על {topic} לסדרה {serial}")])
        anchor.notes.append(NoteAnchor(note.id, len(text_of(anchor))))
        notes.append(note)
        body.extend([anchor, paragraph("המשפט הזה מסיים את התרגיל")])
    elif family in ("text_boxes", "text_box_order", "slide_shapes"):
        boxes = [paragraph(f"תיבה ימנית על {topic}"), paragraph(f"תיבה שמאלית לסדרה {serial}")]
        body.extend(boxes)
        targets["boxes"] = [p.id for p in boxes]
        if family == "text_box_order":
            body.append(paragraph(f"גוף המסמך נמשך בבדיקת סדרה {n}"))
    elif family == "fields":
        furniture.footer = [b.para([Run("עמוד "), Run("1", "num", field="page"), Run(" מתוך "),
                                    Run("2", "num", field="numpages"), Run(" בגיליון")])]
        body.extend([PageBreak(b.id("break")), paragraph(f"דף המשך לסדרה {serial}")])
        targets["field_values"] = [{"page": i, "PAGE": str(i), "NUMPAGES": "2"} for i in (1, 2)]
    elif family.startswith("tracked_"):
        targets["revisions"] = []
        kinds = ("insert",) if family == "tracked_insertions" else ("delete", "move")
        for i, kind in enumerate(kinds, 1):
            original = f"נתיב ישן שנגרע {serial+i}"
            accepted = f"נתיב חדש שנשמר {n+i}"
            body.append(paragraph(accepted))
            targets["revisions"].append({"kind": kind, "block": body[-1].id,
                                          "accepted": accepted, "excluded": original})
    elif family in ("rtl_tables", "merged_cells"):
        table = table_from_rows(b, [["פריט", "כמות", "ערך"],
            ["קוביית תרגול", [Run(str(n), "num", kind="quantity")],
             [Run(f"{serial}.25", "num", kind="amount")]],
            [f"לוח דוגמה {n + 7}", [Run(str(n + 11), "num", kind="quantity")],
             [Run(f"{serial + 7}.50", "num", kind="amount")]]],
            merges={(1, 0): (1, 2)} if family == "merged_cells" else None)
        body.append(table)
    elif family == "numbered_lists":
        for level, text in [(0, f"הכנת {topic}"), (1, f"סימון קבוצה {serial}"),
                            (1, f"בקרת תוצאה {n}"), (0, "סיכום הפעולה")]:
            body.append(b.para([Run(text)], num=NumRef(1, level)))
    elif family == "columns":
        meta.columns = 2
        body.extend([paragraph(f"טור ראשון מתאר {topic}"), paragraph(f"טור שני בודק סדרה {serial}"),
                     paragraph(f"טור שני מסיים בבקרה {n}")])
        targets["second_column_at"] = body[2].id
    elif family == "furniture":
        furniture.header = [paragraph(f"כותרת רצה לתרגיל {serial}")]
        furniture.footer = [paragraph(f"כותרת תחתונה על {topic}")]
        body.append(paragraph(f"גוף בדיקה לסדרה {n}"))
    else:
        body.append(paragraph(f"לקבוצת ההדפסה הוכנו {topic}"))
        body.extend([PageBreak(b.id("break")), paragraph(f"נספח לסדרה {serial}"),
                     paragraph(f"בקרת התרגיל מסומנת במספר {n}")])
        targets["fault"] = "mixed_scanned" if family == "mixed_scanned_pages" else family

    numbered = family == "numbered_lists"
    tree = Document(ident, meta, body, notes, furniture, [section_numbering()] if numbered else [],
                    [Num(1, 1)] if numbered else [])
    if errors := validate(tree):
        raise ValueError(errors)
    return Problem(tree, fmt, targets)


def build(family: str, seed: int) -> Document:
    """Return the source tree for the family's first native format."""
    if family not in FORMATS:
        raise ValueError(f"Unknown problem family: {family}")
    return plan(family, seed, FORMATS[family][0]).tree
