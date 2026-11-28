from hdocsyngen.tree import Run
from hdocsyngen.writers.bidi import split_neutral_edges


def parts(text, lang="num"):
    return [(r.text, r.lang) for r in split_neutral_edges([Run(text, lang)])]


def test_edges_move_to_the_hebrew_context():
    assert parts("3. ") == [("3", "num"), (". ", "he")]
    assert parts("4) ") == [("4", "num"), (") ", "he")]
    assert parts("14:27.") == [("14:27", "num"), (".", "he")]
    assert parts("TN-1003, ", "en") == [("TN-1003", "en"), (", ", "he")]


def test_inner_punctuation_and_balanced_brackets_stay():
    assert parts("12.5%") == [("12.5%", "num")]
    assert parts("(5)") == [("(5)", "num")]
    assert parts("1,250") == [("1,250", "num")]


def test_text_is_unchanged_and_kind_stays_on_the_value():
    runs = [Run("מחיר "), Run("3. ", "num", kind="item_no"), Run(" , ", "num")]
    out = split_neutral_edges(runs)
    assert "".join(r.text for r in out) == "".join(r.text for r in runs)
    assert [r.kind for r in out if r.text == "3"] == ["item_no"]
