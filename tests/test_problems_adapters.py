"""Regression coverage for evidence that was lost while adapting real reader output."""
from hdocsyngen.problems_adapters import _html_grid, _native_grid, _positioned_cells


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
