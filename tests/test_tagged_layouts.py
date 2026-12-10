"""Offline checks for the source of truth and split of the tagged fixture."""
from collections import Counter
from hashlib import sha256
import random

import pytest

from hdocsyngen.tagged_layouts import FAMILIES, UNSEEN, Layout, clean_words
from hdocsyngen.tagged_pages import Corpus
from hdocsyngen.tagged_pdf import _line_at


def test_pdf_object_assignment_checks_exact_line_before_tolerance():
    lines = [(0, 0, (0, 0, 10, 10)), (10.2, 1, (0, 10.2, 10, 20))]
    assert _line_at(5, 9.5, lines) == 0
    assert _line_at(5, 10.5, lines) == 1
    with pytest.raises(ValueError, match=r"matches DOM lines \[0, 1\]"):
        _line_at(5, 10.1, lines)


def test_fixed_labels_skip_standalone_punctuation():
    layout = Layout(0, ["---", ";", "כותרת", "תיעוד."])
    assert layout.take(2) == "כותרת תיעוד."
    assert layout.cursor == 4


def test_pilot_families_and_frames():
    words = "קבוצת מדידה תיעדה קטע משביל הניסיון והשאירה מפה בקצה הדרך.".split() * 1100
    counts = Counter()
    for ordinal in range(300):
        layout = Layout(ordinal, words).build()
        counts[layout.family] += 1
        assert all(b["x"] >= 0 and b["y"] >= 0 and b["x"] + b["w"] <= layout.width + .01
                   and b["y"] + b["h"] <= layout.height + .01 for b in layout.blocks)
        assert len({b["id"] for b in layout.blocks}) == len(layout.blocks)
        if layout.family == "mixed":
            combined = dict((name, value) for name, value in layout.choices if name != "columns")["mixed_families"]
            assert len(set(combined)) == 2 and not UNSEEN.intersection(combined)
        if layout.furniture:
            assert layout.blocks[0]["kind"] == "running_header"
            assert layout.blocks[-1]["kind"] == "footer"
        for ambiguity in layout.ambiguities:
            assert set(ambiguity["blocks"]) <= {b["id"] for b in layout.blocks}
    assert counts == dict.fromkeys(FAMILIES, 20)


def test_margin_notes_and_parallel_language_follow_dom_order():
    words = "קבוצת מדידה תיעדה קטע משביל הניסיון והשאירה מפה בקצה הדרך.".split() * 1100
    for ordinal, family in ((0, "margin_notes"), (13, "bilingual"), (15, "margin_notes")):
        layout = Layout(ordinal, words, family=family).build()
        sequence = {b["id"]: i for i, b in enumerate(layout.blocks)}
        for relation in layout.ambiguities:
            positions = [sequence[k] for k in relation["blocks"]]
            assert positions == sorted(positions)
        if family == "bilingual":
            kinds = [b["kind"] for b in layout.blocks]
            assert kinds.index("hebrew_translation") < kinds.index("english_translation")


def test_corpus_windows_are_deterministic_and_disjoint(tmp_path):
    tokens = tuple("בדיקה שביל תחנה סימון תיעוד הדגמה סיכום".split())
    rng = random.Random(40)
    source = tmp_path / "invented.txt"
    source.write_text("\n".join(f"{rng.choice(tokens)} מספר {i + 1}." for i in range(5000)), encoding="utf-8")
    corpus = Corpus(source, sha256(source.read_bytes()).hexdigest())
    windows = [corpus.words(i) for i in range(len(corpus.offsets))]
    assert len({window for window, _ in windows}) == len(windows)
    assert windows[5] == corpus.words(5)
    assert clean_words("שֶׁבִיל־הַדְגָּמָה “קטע”") == ["שביל-הדגמה", '"קטע"']


def test_scaled_set_varies_table_forms_and_bilingual_order():
    words = "קבוצת מדידה תיעדה קטע משביל הניסיון והשאירה מפה בקצה הדרך.".split() * 1100
    tables = []
    forms = set()
    bilingual = set()
    structured = 0
    for ordinal in range(300, 2300):
        layout = Layout(ordinal, words).build()
        choices = dict(layout.choices)
        structured += bool(layout.features & {"table", "form"})
        if "table" in choices:
            tables.append(choices["table"])
        if "form" in choices:
            forms.add((choices["fields_per_row"], choices["field_labels"]))
        if layout.family == "bilingual":
            mode = choices["translation_layout"]
            bilingual.add(mode)
            languages = [b["dir"] for b in layout.blocks if b["kind"].endswith("_translation")]
            pairs = choices["translated_pairs"]
            assert pairs >= 8
            if mode == "alternating_paragraphs":
                assert languages == ["rtl", "ltr"] * pairs
            else:
                assert languages == ["rtl"] * pairs + ["ltr"] * pairs
    assert .18 <= structured / 2000 <= .22
    assert {t["rows"] for t in tables} == set(range(3, 16))
    assert {t["columns"] for t in tables} == set(range(2, 8))
    assert {t["rules"] for t in tables} == {"grid", "horizontal", "none"}
    assert any(n == 0 for t in tables for row in t["cell_lines"] for n in row)
    assert any(n == 4 for t in tables for row in t["cell_lines"] for n in row)
    assert forms == {(n, kind) for n in (2, 3) for kind in ("above", "beside", "mixed")}
    assert bilingual == {"adjacent", "stacked", "alternating_paragraphs"}
