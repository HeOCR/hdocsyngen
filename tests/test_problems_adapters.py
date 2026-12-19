"""Regression coverage for evidence that was lost while adapting real reader output."""
from hdocsyngen.problems_adapters import _heocr, _html_grid, _native_grid, _positioned_cells


def test_exports_can_prove_a_merged_rtl_cell_without_reference_data():
    rows = [[{"text":"right","bbox":[5,0,10,5]}, {"text":"left","bbox":[0,0,5,5]}],
            [{"text":"merged","bbox":[0,5,10,10]}]]
    table = _positioned_cells(rows,rtl=True)
    assert [(c["r"],c["c"],c["colspan"],c["text"]) for c in table] == [
        (0,0,1,"right"), (0,1,1,"left"), (1,0,2,"merged")]
    rows[1][0]["bbox"] = [0,5,5,10]
    assert _positioned_cells(rows,rtl=True) is None


def test_xlsx_html_keeps_absolute_scalar_addresses_and_rebases_the_table():
    table = _html_grid('<table><tr><td colspan="2">כותרת</td></tr><tr><td>ערך</td>'
                       '<td>2035-01-20</td></tr></table>')
    cells, scalar = _native_grid(table,"xlsx")
    assert scalar == [{"row":2,"col":2,"text":"2035-01-20"}]
    assert [(c["r"],c["c"],c["text"]) for c in cells] == [(0,0,"ערך"),(0,1,"2035-01-20")]


def test_heocr_native_word_projects_linked_notes_boxes_and_unpaginated_furniture():
    blocks = [
        {"role": "header", "text": "Running header"},
        {"role": "body", "text": "Anchor", "note_refs": [{"kind": "footnote", "id": "1", "offset": 6}]},
        {"role": "footnote", "note_id": "1", "text": "Linked note"},
        {"role": "endnote", "note_id": "1", "text": "Unlinked note"},
        {"role": "textbox", "text": "In a box"},
        {"role": "footer", "text": "Running footer"},
    ]
    record = _heocr({"pages": [], "blocks": blocks}, "docx")
    assert record["body"] == "Anchor\nIn a box"
    assert record["boxes"] == ["In a box"]
    assert record["notes"] == [{"kind": "footnote", "text": "Linked note", "anchor": "Anchor", "offset": 6}]
    assert record["furniture"] == {"header": "Running header", "footer": "Running footer"}
    assert record["footers"] == []


def test_heocr_native_sheet_skips_merge_placeholders_and_keeps_cell_addresses():
    blocks = [{"kind": "table", "role": "body", "direction": "rtl", "cells": [
        [{"text": "Title", "colspan": 3}],
        [{"text": "Across and down", "colspan": 2, "rowspan": 2}, {"text": "-17.50"}],
        [{"text": "", "colspan": 2, "flags": ["merged_above"]}, {"text": "Next"}],
    ]}]
    record = _heocr({"pages": [], "blocks": blocks}, "xlsx")
    assert record["cells"] == [{"row": 2, "col": 3, "text": "-17.50"}]
    assert record["table"] == [
        {"r": 0, "c": 0, "colspan": 2, "rowspan": 2, "text": "Across and down"},
        {"r": 0, "c": 2, "colspan": 1, "rowspan": 1, "text": "-17.50"},
        {"r": 1, "c": 2, "colspan": 1, "rowspan": 1, "text": "Next"},
    ]
    assert "-17.50" in record["text"]


def test_heocr_list_is_evidence_only_when_every_item_states_its_level():
    items = [{"kind": "list_item", "role": "body", "label": "1. ", "level": 0, "text": "First"},
             {"kind": "list_item", "role": "body", "label": "1.1. ", "level": 1, "text": "Nested"}]
    record = _heocr({"pages": [], "blocks": items}, "docx")
    assert record["list"] == [{"label": "1.", "level": 0, "text": "First"},
                              {"label": "1.1.", "level": 1, "text": "Nested"}]
    del items[1]["level"]
    assert _heocr({"pages": [], "blocks": items}, "docx")["list"] is None
    assert _heocr({"pages": [], "blocks": [{"kind": "text", "role": "body", "text": "Plain"}]}, "pdf")["list"] is None


def test_heocr_reports_native_fields_with_their_cached_values():
    blocks = [{"role": "body", "text": "Body"},
              {"role": "footer", "text": "Page 1 of 2", "fields": [{"kind": "PAGE", "value": "1", "extra": 1},
                                                                  {"kind": "NUMPAGES", "value": "2"}]}]
    assert _heocr({"pages": [], "blocks": blocks}, "docx")["fields"] == [
        {"kind": "PAGE", "value": "1"}, {"kind": "NUMPAGES", "value": "2"}]
    assert _heocr({"pages": [], "blocks": blocks[:1]}, "docx")["fields"] is None
