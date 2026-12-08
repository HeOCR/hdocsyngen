"""Proposed pass rule over adapter evidence for invented Hebrew regression files.

Adapters flatten output into logical blocks and report structural evidence they
actually observed. Matching never fills missing properties from the reference.
"""
from __future__ import annotations

import re
import unicodedata

from .gold import gold
from .numbering import model_labels
from .tree import PageBreak, Paragraph, text_of

TEXT = frozenset(("bidi_runs", "bidi_punctuation", "rtl_numbers", "rtl_dates", "hebrew_dates"))


def _canonical(text):
    # Preserve digits, punctuation, signs and case. Collapse layout whitespace
    # and remove controls used only to set Unicode display direction.
    text = unicodedata.normalize("NFC", text)
    text = re.sub("[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", text)
    return " ".join(text.split())


def _contains(text, span):
    return bool(re.search(r"(?<!\w)" + re.escape(span) + r"(?!\w)", text))


def criteria(problem):
    """Compile source goals to a portable reference. This does not inspect any reader output."""
    family, fmt, tree = problem.family, problem.format, problem.tree
    body = [text_of(b) for b in tree.body if isinstance(b, Paragraph)]
    ref = {"schema": "synthetic_problems_pass.v1", "family": family, "format": fmt}
    if family in TEXT:
        if fmt == "xlsx":
            ref["exact"] = {"cells": [{"row": 2, "col": col, "text": r.text}
                                     for col, r in enumerate(tree.body[1].runs, 1) if r.kind]}
        else:
            ref["spans"] = [body[1]]
    elif family in ("footnotes", "endnotes"):
        note, = tree.notes
        reference = gold(tree)["notes"][0]
        ref["exact"] = {"notes": [{"kind": note.kind, "text": text_of(note.paragraphs[0]),
                                  "anchor": body[1], "offset": reference["anchor_offset"]}]}
    elif family in ("text_boxes", "text_box_order", "slide_shapes"):
        ref["exact"] = {"boxes": body[1:3]}
        ref["order"] = body
    elif family == "fields":
        values = problem.targets["field_values"]
        if fmt == "pdf":
            ref["exact"] = {"footers": [{"page": v["page"], "text": f"עמוד {v['PAGE']} מתוך {v['NUMPAGES']} בגיליון"}
                                       for v in values]}
        else:
            ref["exact"] = {"fields": [{"kind": "PAGE", "value": "1"}, {"kind": "NUMPAGES", "value": "2"}]}
    elif family.startswith("tracked_"):
        ref["spans"] = body[1:]
        deleted = [r["excluded"] for r in problem.targets["revisions"]]
        accepted_tokens = set(" ".join(body).split())
        exclusive_tokens = {word for text in deleted for word in text.split()
                            if word.isalpha() and word not in accepted_tokens}
        ref["excluded"] = deleted + sorted(exclusive_tokens)
    elif family in ("rtl_tables", "merged_cells"):
        table, = gold(tree)["tables"]
        cols = ("r", "c", "rowspan", "colspan", "text")
        ref["exact"] = {"table": [{k: cell[k] for k in cols} for cell in table["cells"]]}
    elif family == "numbered_lists":
        labels = model_labels(tree)
        ref["exact"] = {"list": [{"text": text_of(b), "label": labels[b.id], "level": b.num.level}
                                 for b in tree.body if b.id in labels]}
    elif family == "columns":
        ref["order"] = body
    elif family == "furniture":
        ref["spans"] = [body[1]]
        ref["exact"] = {"furniture": {"header": text_of(tree.furniture.header[0]),
                                      "footer": text_of(tree.furniture.footer[0])}}
        ref["excluded_body"] = list(ref["exact"]["furniture"].values())
    elif family in ("broken_tounicode", "mixed_scanned_pages"):
        pages = [[]]
        for block in tree.body:
            if isinstance(block, PageBreak):
                pages.append([])
            else:
                pages[-1].append(text_of(block))
        ref["page_spans"] = pages
        if family == "mixed_scanned_pages":
            ref["exact"] = {"page_types": ["digital", "image_only"]}
    else:
        raise ValueError(f"No pass rule for {family}")
    return ref


def _normalize_evidence(value):
    if isinstance(value, str):
        return _canonical(value)
    if isinstance(value, list):
        return [_normalize_evidence(x) for x in value]
    if isinstance(value, dict):
        return {key: _normalize_evidence(x) for key, x in value.items()}
    return value


def assess(reference, observed):
    """Return pass/fail for a supported file, with the first unmet condition."""
    if observed.get("status") != "ok":
        return "fail", "reader status"
    text = observed.get("text", "")
    body = observed.get("body", "")
    if not isinstance(text, str) or not isinstance(body, str):
        return "fail", "malformed text"
    text, body = _canonical(text), _canonical(body)
    if not text:
        return "fail", "empty output"
    if any(not _contains(text, _canonical(span)) for span in reference.get("spans", ())):
        return "fail", "target span"
    if any(_contains(text, _canonical(span)) for span in reference.get("excluded", ())):
        return "fail", "excluded revision appeared"
    if "excluded_body" in reference and (not body or any(
            _contains(body, _canonical(span)) for span in reference["excluded_body"])):
        return "fail", "furniture mixed with body"
    if "order" in reference:
        source = body or text
        start = 0
        for span in reference["order"]:
            match = re.search(r"(?<!\w)" + re.escape(_canonical(span)) + r"(?!\w)", source[start:])
            if not match:
                return "fail", "reading order"
            start += match.end()
    if "page_spans" in reference:
        pages = observed.get("pages", [])
        if (not isinstance(pages, list) or len(pages) != len(reference["page_spans"])
                or any(not isinstance(page, str) for page in pages)
                or any(not _contains(_canonical(text_page), _canonical(span))
                       for spans, text_page in zip(reference["page_spans"], pages) for span in spans)):
            return "fail", "page span"
    for key, expected in reference.get("exact", {}).items():
        if _normalize_evidence(observed.get(key)) != _normalize_evidence(expected):
            return "fail", key
    return "pass", None


def disposition(tool, version, fmt):
    """Format coverage fixed by the registration, before reader execution."""
    if tool == "heocr" and version == "0.4.6" and fmt in ("docx", "pptx", "xlsx"):
        return "unsupported"
    return "run"
