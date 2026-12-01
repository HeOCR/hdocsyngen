import pytest

from hdocsyngen.reading_sequence import LeftOut, leave_out, sequence
from hdocsyngen.tree import (AbstractNum, Cell, Document, Furniture, Heading, Level, Meta, Note, NoteAnchor, Num,
                             NumRef, PageBreak, Paragraph, Run, Table)


def para(i, text, **kw):
    return Paragraph(id=i, runs=[Run(text)], **kw)


def doc(body, notes=(), columns=1, **kw):
    return Document("made-up", Meta(template="t", look="l", seed=1, columns=columns), list(body), notes=list(notes),
                    **kw)


def table(i="t1", ruled="all", merged=False, **kw):
    cells = []
    for r in range(2):
        for c in range(3):
            if merged and (r, c) == (0, 1):
                continue
            cells.append(Cell(r, c, [para(f"{i}-{r}{c}", f"תא {r}{c}")], colspan=2 if merged and (r, c) == (0, 0) else 1))
    return Table(i, 2, 3, cells, ruled=ruled, **kw)


def declared(d):
    return {b.id for b in d.body if isinstance(b, Table)}


def ids(d):
    return [u["id"] for u in sequence(d, declared(d))]


def checked(d):
    return leave_out(d, declared(d))


def test_body_and_headings_keep_source_order_in_one_or_two_columns():
    body = [Heading("h1", 1, [Run("כותרת ראשונה")]), para("a", "פסקה אחת"), Heading("h2", 2, [Run("כותרת שנייה")]),
            para("b", "פסקה שתיים")]
    assert ids(doc(body)) == ids(doc(body, columns=2)) == ["h1", "a", "h2", "b"]
    assert [u["kind"] for u in sequence(doc(body))] == ["heading", "body", "heading", "body"]


def test_table_goes_row_by_row_from_the_start_cell_whatever_the_cell_list_order():
    t = table()
    t.cells.reverse()
    assert ids(doc([para("a", "לפני"), t, para("b", "אחרי")])) == [
        "a", "t1-00", "t1-01", "t1-02", "t1-10", "t1-11", "t1-12", "b"]


def test_merged_cell_appears_once_at_its_start_position_and_empty_cells_give_nothing():
    t = table(merged=True)
    t.cells[-1].paragraphs = [para("empty", "")]
    assert ids(doc([t])) == ["t1-00", "t1-02", "t1-10", "t1-11"]


def test_list_items_keep_order_and_carry_their_labels():
    levels = AbstractNum(1, [Level("decimal", "%1.")])
    items = [para(f"i{k}", f"פריט {w}", num=NumRef(1, 0)) for k, w in enumerate(["ראשון", "שני"])]
    units = sequence(doc(items, abstract_nums=[levels], nums=[Num(1, 1)]))
    assert [u["text"] for u in units] == ["1. פריט ראשון", "2. פריט שני"]


def test_footnotes_follow_the_whole_body_in_anchor_order_including_anchors_in_cells():
    t = table()
    t.cells[1].paragraphs[0].notes = [NoteAnchor("n2", 1)]
    first = para("a", "פסקה עם שתי הערות", notes=[NoteAnchor("n3", 9), NoteAnchor("n1", 2)])
    notes = [Note(f"n{k}", "footnote", [para(f"np{k}", f"הערה {k}")]) for k in (2, 3, 1)]
    assert ids(doc([first, t, para("z", "סוף")], notes=notes))[-4:] == ["z", "n1", "n3", "n2"]


def test_header_footer_and_page_number_are_left_out():
    furniture = Furniture(header=[para("hd", "כותרת רצה")],
                          footer=[Paragraph("ft", [Run("1", "num", field="page")])])
    assert ids(doc([para("a", "גוף")], furniture=furniture)) == ["a"]


@pytest.mark.parametrize("change, reason", [
    (lambda: doc([table(ruled="none")]), "unruled_table"),
    (lambda: doc([Table("t1", 1, 2, [Cell(0, 0, [para("x", "א")]), Cell(0, 1, [para("y", "ב")])])]),
     "one_row_or_column_table"),
    (lambda: doc([para("a", "ליד", style="margin-head")]), "placed_style"),
    (lambda: doc([para("a", "טור", style="twocol")]), "placed_style"),
    (lambda: doc([Paragraph("a", [Run("1", "num", field="page")])]), "field_in_body"),
    (lambda: doc([para("a", "א"), PageBreak("pb")]), "page_break"),
    (lambda: doc([para("a", "א", notes=[NoteAnchor("n1", 1)])],
                 notes=[Note("n1", "endnote", [para("np", "ב")])]), "endnote"),
    (lambda: doc([para("a", "א")], columns=3), "column_count"),
    (lambda: doc([para("a", "א"), para("a", "ב")]), "invalid_tree"),
])
def test_unclear_structures_are_left_out(change, reason):
    d = change()
    assert reason in checked(d)
    with pytest.raises(LeftOut) as stopped:
        sequence(d, declared(d))
    assert reason in stopped.value.reasons


def test_side_by_side_table_blocks_are_left_out():
    cells = [Cell(r, c, [para(f"c{r}{c}", "א")], header=r == 0) for r in range(3) for c in range(2)]
    assert "side_by_side_table" in checked(doc([Table("t1", 3, 2, cells, blocks=2)]))


def test_footnote_numbers_are_in_the_text_where_the_source_puts_them():
    first = para("a", "אחת שתיים", notes=[NoteAnchor("n2", 9), NoteAnchor("n1", 3)], num=NumRef(1, 0))
    notes = [Note("n1", "footnote", [para("p1", "הערה"), para("p2", "המשך")]),
             Note("n2", "footnote", [para("p3", "עוד")])]
    d = doc([first], notes=notes, abstract_nums=[AbstractNum(1, [Level("decimal", "%1.")])], nums=[Num(1, 1)])
    body, one, two = sequence(d)
    assert body["text"] == "1. אחת1 שתיים2"
    assert [body["text"][m["offset"]:][:len(m["text"])] for m in body["marks"]] == ["1", "2"]
    assert (one["id"], one["text"], one["marks"]) == ("n1", "1 הערה\nהמשך", [{"offset": 0, "text": "1"}])
    assert (two["id"], two["text"]) == ("n2", "2 עוד")


def test_mark_offsets_in_a_later_paragraph_of_a_cell_point_at_the_mark():
    t = table()
    t.cells[0].paragraphs = [para("x", "ראש"), para("y", "זנב", notes=[NoteAnchor("n1", 3)])]
    d = doc([t], notes=[Note("n1", "footnote", [para("np", "הערה")])])
    cell = sequence(d, {"t1"})[0]
    assert cell["text"] == "ראש\nזנב1"
    assert cell["marks"] == [{"offset": cell["text"].index("1"), "text": "1"}]


def test_a_footnote_no_body_or_cell_anchor_reaches_is_left_out():
    furniture = Furniture(header=[para("hd", "ראש", notes=[NoteAnchor("n1", 1)])])
    d = doc([para("a", "גוף")], notes=[Note("n1", "footnote", [para("np", "הערה")])], furniture=furniture)
    assert "unreached_footnote" in leave_out(d)


@pytest.mark.parametrize("ruled", ["all", "rows", "header", "inner"])
def test_a_ruled_table_needs_the_data_declaration_and_its_cells_record_the_ruling(ruled):
    d = doc([table(ruled=ruled)])
    assert leave_out(d) == ["undeclared_table"]
    assert {u["ruled"] for u in sequence(d, {"t1"})} == {ruled}


def test_the_declaration_does_not_admit_an_unruled_table():
    assert leave_out(doc([table(ruled="none")]), {"t1"}) == ["unruled_table"]
