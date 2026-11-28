from hdocsyngen.tree import Run
from hdocsyngen.writers.bidi import split_neutral_edges


def parts(text, lang="num"):
    return [(r.text, r.lang) for r in split_neutral_edges([Run(text, lang)])]


def test_edges_move_to_the_hebrew_context():
    assert parts("3. ") == [("3", "num"), (". ", "he")]
    assert parts("4) ") == [("4", "num"), (") ", "he")]
    assert parts("14:27.") == [("14:27", "num"), (".", "he")]
    assert parts("TN-1003, ", "en") == [("TN-1003", "en"), (", ", "he")]


def test_inner_punctuation_and_touching_signs_stay():
    assert parts("12.5%") == [("12.5%", "num")]
    assert parts("1,250") == [("1,250", "num")]


def test_text_is_unchanged_and_kind_stays_on_the_value():
    runs = [Run("מחיר "), Run("3. ", "num", kind="item_no"), Run(" , ", "num")]
    out = split_neutral_edges(runs)
    assert "".join(r.text for r in out) == "".join(r.text for r in runs)
    assert [r.kind for r in out if r.text == "3"] == ["item_no"]


def test_neutrals_inside_a_run_return_to_the_hebrew_context():
    assert parts("45,345 ₪") == [("45,345", "num"), (" ₪", "he")]
    assert parts("₪ 1,443") == [("₪ ", "he"), ("1,443", "num")]
    assert parts("₪1,443") == [("₪1,443", "num")]
    assert parts("12 34") == [("12", "num"), (" ", "he"), ("34", "num")]
    assert parts("(5)") == [("(", "he"), ("5", "num"), (")", "he")]
    assert parts("-5") == [("-", "he"), ("5", "num")]
    assert parts("New York 15", "en") == [("New York 15", "en")]
    assert parts("name(x).", "en") == [("name(x)", "en"), (".", "he")]
    assert parts("3D", "en") == [("3D", "en")]


def test_written_spans_reproduce_plain_bidi_on_random_values():
    """Without brackets the spans must give exactly the plain display (bracket pairing can differ in contrived mixes,
    which the page verifier then rejects)."""
    pytest = __import__("pytest")
    get_display = pytest.importorskip("bidi").get_display
    rng = __import__("random").Random(7)
    atoms = ["12", "3.5", "1,250", "09:42", "TN-1003", "Paris", "kg", "e.g", "₪", "%", "$", "€", ",", ".", " ", " ",
             "-", "+", ":", "/", '"', "#", "x", "5"]

    def order(text):
        return "".join(c for c in get_display(text, base_dir="R") if not c.isspace() and c not in "\u2066\u2069")

    for _ in range(20000):
        value = "".join(rng.choice(atoms) for _ in range(rng.randint(1, 6)))
        before, after = rng.choice((("אבג ", " דהו"), ("", " דהו"), ("אבג ", ""), ("אבג: ", ".")))
        spans = split_neutral_edges([r for r in (Run(before), Run(value, "num"), Run(after)) if r.text])
        drawn = "".join(r.text if r.lang == "he" else "\u2066" + r.text + "\u2069" for r in spans)
        assert order(drawn) == order(before + value + after), value
