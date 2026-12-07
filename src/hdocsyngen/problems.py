"""Invented, source-tree-based *development* fixtures for the synthetic problems suite.

These are not a registered benchmark. The tree is the reference; producer-specific
rendering, field results and PDF geometry require separate verification.
"""
from __future__ import annotations

from .templates import Builder, table_from_rows
from .textpool import TextPool
from .tree import Document, Furniture, Meta, Note, NoteAnchor, Run, text_of, validate

FAMILIES = ("bidi_runs", "rtl_numbers", "rtl_dates", "footnotes", "rtl_tables")


def build(family: str, seed: int) -> Document:
    if family not in FAMILIES:
        raise ValueError(f"Unknown problem family: {family}")
    if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        raise ValueError("seed must be a non-negative integer")
    ident = f"synthetic-{family}-{seed:04d}"
    b = Builder(ident, seed, TextPool([], {}))
    serial = seed + 1000
    opening = b.para([Run("דף תרגול מומצא "), Run(str(serial), "num")])
    notes = []
    if family == "bidi_runs":
        body = [opening, b.para([Run("הקבוצה "), Run(f"LUMEN-{serial}", "en"),
                                  Run(" בודקת את "), Run(f"BOX-{serial + 17}", "en"),
                                  Run(" לפני הסגירה.")])]
    elif family == "rtl_numbers":
        body = [opening, b.para([Run("ערך לדוגמה: "), Run(f"{serial:,}.25", "num", kind="amount"),
                                  Run(" שקלים; שיעור: "), Run(f"{seed % 89 + 10}%", "num", kind="percent"),
                                  Run(" בלבד.")])]
    elif family == "rtl_dates":
        body = [opening, b.para([Run("הפעילות המדומה תחל ביום "),
                                  Run(f"2035-{seed % 12 + 1:02d}-{seed % 28 + 1:02d}", "num", kind="date"),
                                  Run(" ותסתיים לאחר יומיים.")])]
    elif family == "footnotes":
        anchor = b.para([Run("הערת הדוגמה צמודה למשפט הזה.")])
        note = Note(b.id("n"), "footnote", [b.para([Run(f"הבהרה מומצאת לסדרה {serial}.")])])
        anchor.notes.append(NoteAnchor(note.id, len(text_of(anchor))))
        notes.append(note)
        body = [opening, anchor, b.para([Run("זהו משפט סיום מדומה.")])]
    else:
        body = [opening, table_from_rows(b, [["פריט", "כמות", "ערך"],
            ["קוביית תרגול", [Run(str(seed + 11), "num", kind="quantity")],
             [Run(f"{serial}.25", "num", kind="amount")]],
            ["לוח דוגמה", [Run(str(seed + 21), "num", kind="quantity")],
             [Run(f"{serial + 7}.50", "num", kind="amount")]]])]
    meta = Meta(template="problems_dev", look=family, seed=seed, font="Noto Sans Hebrew",
                text_sources=[{"id": ident, "licence": "CC0-1.0", "source": "invented problems_dev generator"}])
    document = Document(ident, meta, body, notes=notes, furniture=Furniture())
    errors = validate(document)
    if errors:
        raise ValueError(errors)
    return document
