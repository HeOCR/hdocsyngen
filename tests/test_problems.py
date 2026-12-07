import pytest

from hdocsyngen import problems
from hdocsyngen.gold import gold
from hdocsyngen.tree import dumps, loads
from hdocsyngen.verify import verify_docx
from hdocsyngen.writers import docx


@pytest.mark.parametrize("family", problems.FAMILIES)
def test_invented_fixtures_have_source_gold_and_roundtrip(family):
    doc = problems.build(family, 7)
    assert loads(dumps(doc)) == doc
    data = docx.write(doc)
    assert docx.write(doc) == data
    assert verify_docx(doc, data) == []
    reference = gold(doc)
    assert reference["text_sources"][0]["licence"] == "CC0-1.0"
    assert reference["reading_order"]
    if family == "footnotes":
        assert len(reference["notes"]) == 1
    if family == "rtl_tables":
        assert len(reference["tables"][0]["cells"]) == 9
    if family in ("rtl_dates", "rtl_numbers"):
        assert any(block.get("values") for block in reference["blocks"])
    if family == "bidi_runs":
        assert any(block.get("ltr_runs") for block in reference["blocks"])


def test_bad_inputs_are_rejected():
    with pytest.raises(ValueError):
        problems.build("unimplemented", 0)
    with pytest.raises(ValueError):
        problems.build("bidi_runs", -1)
