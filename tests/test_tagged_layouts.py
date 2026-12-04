"""Offline checks for the source of truth and split of the tagged fixture."""
from collections import Counter
from hashlib import sha256
import random

from hdocsyngen.tagged_layouts import FAMILIES, UNSEEN, Layout, clean_words
from hdocsyngen.tagged_pages import Corpus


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
