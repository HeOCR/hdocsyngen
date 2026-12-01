"""Made-up glyphs on a made-up page: nothing is rendered."""
import pytest
from bidi.algorithm import get_display

from hdocsyngen.page_reference import (PageGlyph, attributed_glyphs, normalise, page_reference, seeded_order,
                                       take_in_order)
from hdocsyngen.pdfcheck import Glyph
from hdocsyngen.reading_sequence import digit_latin_share, sequence
from hdocsyngen.tree import AbstractNum, Cell, Document, Level, Meta, Note, NoteAnchor, Num, NumRef, Paragraph, Run, Table

FONT, PAGE = "Made-Regular", (600.0, 800.0)


def glyph(char, x, y, owner, size=10.0, font=FONT, error=False):
    return PageGlyph(1, Glyph(char, x, y - 2, x + 4, y + 0.7 * size, (x, y), (0, 0, 0), font, size, error), owner)


def line(text, y, owner, right=500.0, size=10.0):
    """The printed characters of a right-to-left line of `text`, one slot each, where they would be drawn."""
    shown = [c for c in get_display(text, base_dir="R") if not c.isspace()]
    return [glyph(c, right - 5 * (len(shown) - i), y, owner, size) for i, c in enumerate(shown)]


def doc(body, **kw):
    return Document("made-up", Meta(template="t", look="l", seed=1), list(body), **kw)


def para(i, text, **kw):
    return Paragraph(i, [Run(text)], **kw)


def read(units, glyphs, columns=1, furniture=(), page_number=None):
    return page_reference(units, glyphs, page_size=PAGE, columns=columns, allowed_fonts={FONT},
                          furniture=set(furniture), page_number=page_number)


def two_paragraphs():
    units = sequence(doc([para("a", "אבג דהו זחט"), para("b", "יכל מנס")]))
    glyphs = line("אבג דהו", 700, "a") + line("זחט", 686, "a") + line("יכל מנס", 660, "b")
    return units, glyphs


def test_blocks_are_split_into_their_drawn_lines_whatever_order_the_glyphs_come_in():
    units, glyphs = two_paragraphs()
    got = read(units, glyphs[::-1])
    assert got["held"] is None
    assert [(x["unit"], x["text"]) for x in got["lines"]] == [("a", "אבג דהו"), ("a", "זחט"), ("b", "יכל מנס")]


def test_a_mirrored_bracket_and_a_ligature_still_match():
    units = sequence(doc([para("a", "אב (ג) fi")]))
    drawn = line("אב (ג)", 700, "a")
    for g in drawn:                                  # a layer that stores each bracket as the mirrored character
        g.glyph.text = {"(": ")", ")": "("}.get(g.glyph.text, g.glyph.text)
    glyphs = drawn + [glyph("ﬁ", 440, 700, "a")]
    assert read(units, glyphs)["lines"][0]["text"] == "אב (ג) fi"


@pytest.mark.parametrize("change, reason", [
    (lambda g: g[:-1], "block_text_differs"),
    (lambda g: [x for x in g if x.owner != "b"], "block_missing"),
    (lambda g: g + [glyph("ק", 100, 600, None)], "unexplained_text"),
    (lambda g: g + [glyph("ק", 100, 600, "stranger")], "unexplained_text"),
    (lambda g: [glyph(g[0].glyph.text, *g[0].glyph.origin, "a", font="Other-Regular"), *g[1:]], "font_substitution"),
    (lambda g: [glyph(g[0].glyph.text, *g[0].glyph.origin, "a", error=True), *g[1:]], "missing_glyph"),
    (lambda g: [glyph(g[0].glyph.text, 598, 700, "a"), *g[1:]], "outside_page"),
    (lambda g: [PageGlyph(2, g[0].glyph, "a"), *g[1:]], "more_than_one_page"),
])
def test_a_page_with_any_doubt_is_held_and_gives_no_lines(change, reason):
    units, glyphs = two_paragraphs()
    assert read(units, change(glyphs)) == {"held": reason, "lines": []}


def test_characters_that_cross_from_one_line_to_another_hold_the_page():
    units = sequence(doc([para("a", "אבג דהו")]))
    glyphs = line("אבה", 700, "a") + line("דגו", 686, "a")
    assert read(units, glyphs)["held"] == "line_split_differs"


@pytest.mark.parametrize("backwards", ["digits", "words"])
def test_a_number_drawn_backwards_or_words_out_of_order_hold_the_page(backwards):
    units = sequence(doc([para("a", "אב 4071 גד")]))
    glyphs = line("אב 4071 גד", 700, "a")
    assert read(units, glyphs)["held"] is None
    by_place = sorted(glyphs, key=lambda g: g.glyph.x0)
    texts = [g.glyph.text for g in by_place]
    if backwards == "digits":
        texts[2:6] = texts[2:6][::-1]
    else:
        texts = texts[6:] + texts[2:6] + texts[:2]
    for g, text in zip(by_place, texts):
        g.glyph.text = text
    assert read(units, glyphs)["held"] == "visual_order_differs"


def test_positions_that_contradict_the_source_order_or_overlap_hold_the_page():
    units, _ = two_paragraphs()
    swapped = line("אבג דהו", 600, "a") + line("זחט", 586, "a") + line("יכל מנס", 700, "b")
    assert read(units, swapped)["held"] == "positions_contradict_order"
    stacked = line("אבג דהו", 700, "a") + line("זחט", 686, "a") + line("יכל מנס", 683, "b")
    assert read(units, stacked)["held"] == "overlapping_blocks"


def test_two_columns_read_the_right_one_first_and_a_block_may_continue_into_the_left_one():
    units, _ = two_paragraphs()
    glyphs = (line("אבג דהו", 100, "a", right=550) + line("זחט", 700, "a", right=250)
              + line("יכל מנס", 680, "b", right=250))
    assert [x["text"] for x in read(units, glyphs, columns=2)["lines"]] == ["אבג דהו", "זחט", "יכל מנס"]
    wrong_way = (line("אבג דהו", 700, "a", right=250) + line("זחט", 686, "a", right=250)
                 + line("יכל מנס", 700, "b", right=550))
    assert read(units, wrong_way, columns=2)["held"] == "positions_contradict_order"


def table_page(second_cell_right=300.0, second_row_y=680.0):
    cells = [Cell(r, c, [para(f"c{r}{c}", t)]) for (r, c), t in
             zip([(0, 0), (0, 1), (1, 0), (1, 1)], ["אב", "גד", "הו", "זח"])]
    units = sequence(doc([Table("t1", 2, 2, cells)]), {"t1"})
    glyphs = (line("אב", 700, "c00") + line("גד", 700, "c01", right=second_cell_right) + line("הו", second_row_y, "c10")
              + line("זח", second_row_y, "c11", right=second_cell_right))
    return units, glyphs


def test_table_cells_must_lie_right_to_left_and_rows_top_to_bottom():
    assert [x["text"] for x in read(*table_page())["lines"]] == ["אב", "גד", "הו", "זח"]
    assert read(*table_page(second_cell_right=560.0))["held"] == "positions_contradict_order"
    assert read(*table_page(second_row_y=720.0))["held"] == "positions_contradict_order"


def footnote_page():
    levels = AbstractNum(1, [Level("decimal", "%1.")])
    body = [para("a", "אבג", num=NumRef(1, 0), notes=[NoteAnchor("n1", 3)])]
    units = sequence(doc(body, notes=[Note("n1", "footnote", [para("np", "דהו")])], abstract_nums=[levels],
                         nums=[Num(1, 1)]))
    coloured = line("אבג", 700, "a", right=480) + line("דהו", 100, "np", right=480, size=8.0)
    label = [glyph("1", 490, 700, None), glyph(".", 485, 700, None)]
    mark = glyph("1", 458, 704, None, size=6.0)
    own = glyph("1", 484, 103, None, size=5.0)
    return units, coloured, label, mark, own


def test_labels_and_footnote_numbers_the_producer_draws_uncoloured_are_proven_and_kept():
    units, coloured, label, mark, own = footnote_page()
    got = read(units, coloured + label + [mark, own])
    assert got["held"] is None
    assert [x["text"] for x in got["lines"]] == ["1. אבג1", "1 דהו"]


@pytest.mark.parametrize("missing", ["mark", "own", "label"])
def test_a_footnote_number_or_label_that_is_not_on_the_page_holds_it(missing):
    units, coloured, label, mark, own = footnote_page()
    glyphs = coloured + (label if missing != "label" else []) + [g for name, g in (("mark", mark), ("own", own))
                                                                 if name != missing]
    assert read(units, glyphs)["held"] == "producer_mark_unverified"


def test_a_second_candidate_for_a_producer_mark_or_a_wrong_digit_holds_the_page():
    units, coloured, label, mark, own = footnote_page()
    twice = coloured + label + [mark, glyph("1", 440, 704, None, size=6.0), own]
    assert read(units, twice)["held"] == "producer_mark_unverified"
    moved = coloured + label + [glyph("1", 482, 704, None, size=6.0), own]       # beside the line, wrong place
    assert read(units, moved)["held"] in ("visual_order_differs", "overlapping_blocks")
    wrong = coloured + label + [glyph("2", 458, 704, None, size=6.0), own]
    assert read(units, wrong)["held"] == "producer_mark_unverified"


def test_headers_footers_and_the_page_number_are_masked_and_nothing_else_is():
    units, glyphs = two_paragraphs()
    footer = line("מסד", 40, "ft") + [glyph("1", 300, 40, None)]
    assert len(read(units, glyphs + footer, furniture=["ft"])["lines"]) == 3
    alone = [glyph("1", 300, 40, None)]
    assert read(units, glyphs + alone, page_number="1")["held"] is None
    assert read(units, glyphs + alone)["held"] == "unexplained_text"
    assert read(units, glyphs + [glyph("2", 300, 40, None)], page_number="1")["held"] == "unexplained_text"
    assert read(units, glyphs + [glyph("1", 300, 730, None)], page_number="1")["held"] == "unexplained_text"


def test_normalisation_folds_only_form_controls_and_white_space():
    assert normalise("  א‏ ב \n ג‫ ") == "א ב ג"
    assert normalise("Á ( )") == "Á ( )"


def test_the_candidate_order_is_fixed_by_the_seed_and_walked_in_turn():
    ids = [f"c{i}" for i in range(20)]
    order = seeded_order(ids, "made-up")
    assert order == seeded_order(ids[::-1], "made-up") != seeded_order(ids, "other") and sorted(order) == sorted(ids)
    with pytest.raises(ValueError):
        seeded_order(["a", "a"], "made-up")
    tried = []

    def reason(i):
        tried.append(i)
        return "held" if i == order[1] else None

    got = take_in_order(order, reason, 3)
    assert got == {"taken": [order[0], order[2], order[3]], "dropped": {order[1]: "held"}, "short_by": 0}
    assert tried == order[:4]
    limited = take_in_order(order, lambda i: None, 5, cluster_of=lambda i: "one", per_cluster=2)
    assert len(limited["taken"]) == 2 and limited["short_by"] == 3


def test_attribution_uses_the_twin_colour(monkeypatch):
    from hdocsyngen import page_reference as module
    from hdocsyngen.tree import twin_colours
    d = doc([para("a", "אב")])
    coloured = glyph("א", 10, 10, None).glyph
    coloured.rgb = twin_colours(d)["a"]
    plain = glyph("ב", 20, 10, None).glyph
    monkeypatch.setattr(module, "_chars", lambda pdf: [(1, coloured), (1, plain)])
    assert [g.owner for g in attributed_glyphs(d, "unused.pdf")] == ["a", None]


@pytest.mark.parametrize("change, reason", [
    ({}, None),
    ({"problems": ["x"]}, "gold_check_problem"),
    ({"not_rendered": ["a"]}, "block_not_fully_drawn"),
    ({"partially_rendered": ["a"]}, "block_not_fully_drawn"),
    ({"blocks": {"a": {"geometry_ok": False}}}, "twin_geometry_differs"),
])
def test_a_page_the_pixel_and_twin_checks_do_not_pass_is_held(change, reason):
    from hdocsyngen.page_reference import held_by_gold_checks
    report = {"problems": [], "not_rendered": [], "partially_rendered": [], "blocks": {"a": {"geometry_ok": True}}}
    assert held_by_gold_checks({**report, **change}) == reason


def test_digit_and_latin_share_counts_both_and_ignores_spaces():
    assert digit_latin_share(["אב 12", "ab גד"]) == 0.5
    assert digit_latin_share([]) == 0.0
