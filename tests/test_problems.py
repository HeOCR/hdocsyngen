import importlib.util

import pytest

from hdocsyngen.problems import FORMATS, plan
from hdocsyngen.gold import gold
from hdocsyngen.problems_office import slide, word, workbook
from hdocsyngen.problems_verify import check_slide, check_word, check_workbook
from hdocsyngen.tree import dumps, loads

NATIVE = {"docx": (word, check_word, None), "pptx": (slide, check_slide, "pptx"),
          "xlsx": (workbook, check_workbook, "openpyxl")}


@pytest.mark.parametrize("family,fmt", [(family, fmt) for family, formats in FORMATS.items()
                                        for fmt in formats if fmt in NATIVE])
def test_invented_fixtures_have_source_gold_and_native_readback(family, fmt):
    write, check, dependency = NATIVE[fmt]
    if dependency and not importlib.util.find_spec(dependency):
        pytest.skip(f"{dependency} not installed")
    problem = plan(family, 7, fmt)
    doc = problem.tree
    assert loads(dumps(doc)) == doc
    data = write(problem)
    assert write(problem) == data
    check(problem, data)
    reference = gold(doc)
    assert reference["text_sources"][0]["licence"] == "CC0-1.0"
    assert reference["reading_order"]


def test_bad_inputs_are_rejected():
    with pytest.raises(ValueError):
        plan("unimplemented", 0, "docx")
    with pytest.raises(ValueError):
        plan("bidi_runs", -1, "docx")
    with pytest.raises(ValueError):
        plan("fields", 0, "xlsx")
