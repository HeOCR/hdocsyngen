"""Invented positive and deliberate-failure evidence for eval's rule review."""
from copy import deepcopy

import pytest

from hdocsyngen.problems import FORMATS, plan
from hdocsyngen.problems_pass import assess, criteria, disposition


def fixture(family, fmt):
    case = criteria(plan(family, 24000, fmt))
    text = case.get("order", case.get("spans", ["תוכן מומצא"]))
    pages = ["\n".join(spans) for spans in case.get("page_spans", [])]
    observed = {"status": "ok", "text": "\n".join(text + pages), "body": "\n".join(text),
                "pages": pages, **deepcopy(case.get("exact", {}))}
    return case, observed


@pytest.mark.parametrize("family,fmt", [(family, fmt) for family, formats in FORMATS.items() for fmt in formats])
def test_each_supported_family_rejects_wrong_target(family, fmt):
    case, good = fixture(family, fmt)
    assert assess(case, good) == ("pass", None)
    bad = deepcopy(good)
    if family.startswith("tracked_"):
        # A distinctive word is enough even when the reader drops the rest.
        leaked = case["excluded"][-1]
        assert " " not in leaked
        bad["text"] += "\n" + leaked
    elif family == "furniture":
        bad["body"] += "\n" + case["exact"]["furniture"]["header"]
    elif "exact" in case:
        key, = case["exact"]
        if key == "notes":
            bad[key][0]["offset"] += 1
        elif key == "list":
            bad[key][0]["label"] = "99."
        elif key in ("table", "cells"):
            bad[key][0]["text"] += " טעות"
        elif key == "page_types":
            bad[key][1] = "digital"
        elif key in ("fields", "footers"):
            bad[key].reverse()
        else:
            bad[key] = []
    elif "order" in case:
        bad["body"] = "\n".join(reversed(case["order"]))
    elif "page_spans" in case:
        bad["pages"].reverse()
    else:
        # A changed digit or punctuation in the full target span should not fold away.
        bad["text"] = good["text"].replace("2", "3", 1)
        if bad == good:
            bad["text"] += " טעות"
            bad["text"] = bad["text"].replace(case["spans"][0], case["spans"][0][1:], 1)
    result, reason = assess(case, bad)
    assert result == "fail", reason


@pytest.mark.parametrize("status", ["crash", "timeout", "unsupported", "unknown"])
def test_non_success_is_a_failure(status):
    case, good = fixture("bidi_runs", "pdf")
    assert assess(case, dict(good, status=status))[0] == "fail"


def test_empty_output_and_unsupported_heocr_office():
    case, good = fixture("rtl_dates", "pdf")
    assert assess(case, dict(good, text=" \n")) == ("fail", "empty output")
    for fmt in ("docx", "pptx", "xlsx"):
        assert disposition("heocr", "0.4.6", fmt) == "unsupported"
    assert disposition("heocr", "0.4.6", "pdf") == "run"


def test_wrong_page_fails_even_with_all_text_and_correct_type():
    case, good = fixture("mixed_scanned_pages", "pdf")
    good["pages"].reverse()
    assert assess(case, good) == ("fail", "page span")
