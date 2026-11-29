from hdocsyngen.layer_faults import Char, Line
from hdocsyngen.pdf_d import tree_for
from hdocsyngen.pdf_d_faults import _broken_map, _reverse_numbers
from hdocsyngen.pdf_d_writers import _chrome_export, producers
from hdocsyngen.tree import PageBreak, Table


def test_source_has_ruled_merge_columns_and_an_anchored_footnote():
    tree, columns = tree_for(29202801, "Heebo")
    assert tree == tree_for(29202801, "Heebo")[0]
    assert tree != tree_for(29202802, "Heebo")[0]
    ruled, prose = (block for block in tree.body if isinstance(block, Table))
    assert any(cell.colspan == 4 for cell in ruled.cells)
    assert prose.id == columns and prose.ruled == "none" and len(prose.cells) == 2
    assert sum(isinstance(block, PageBreak) for block in tree.body) == 1
    assert tree.notes[0].id == tree.body[-1].notes[0].note_id


def test_broken_cmap_changes_targets_inside_mappings_only():
    cmap = b"""1 begincodespacerange
<05D0> <FFFF>
endcodespacerange
2 beginbfchar
<05D0> <0021>
<0042> <05D0>
endbfchar
1 beginbfrange
<0010> <0012> [<05D1> <0030> <05D2>]
endbfrange
"""
    result, changed = _broken_map(cmap)
    assert changed == 3
    assert result == cmap.replace(b"<0042> <05D0>", b"<0042> <003F>").replace(
        b"[<05D1> <0030> <05D2>]", b"[<003F> <0030> <003F>]")


def test_numeric_direction_keeps_dots_and_digits_outside_the_token():
    line = Line([Char(char, i, 10, i + 1, 22) for i, char in enumerate("5 12.3")])
    assert _reverse_numbers([line], {"numbers": [{"box": [2, 10, 6, 22]}]}) == 1
    assert "".join(c.text for c in line.chars) == "5 32.1"


def test_chrome_export_retries_timeout_on_the_same_source(monkeypatch):
    attempts = []

    def print_pdf(source, out, *, timeout):
        attempts.append((source, out, timeout))
        if len(attempts) == 1:
            raise producers.ProducerError("timeout after 45s: Chrome")
        return {"version": "Chrome"}

    monkeypatch.setattr(producers, "chrome_convert", print_pdf)
    assert _chrome_export("source.html", "lane") == {"version": "Chrome"}
    assert attempts == [("source.html", "lane", 45), ("source.html", "lane", 45)]
