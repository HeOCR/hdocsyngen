import pytest

pytest.importorskip("bidi")

from hdocsyngen.literal_verify import _source_visual, literal  # noqa: E402
from hdocsyngen.tree import Paragraph, Run  # noqa: E402


def accepted(runs):
    block = Paragraph("p", runs)
    return _source_visual(block, 0, sum(len(r.text) for r in runs))


@pytest.mark.parametrize("runs,right,wrong", [
    # list marker: read from the right it is "3", ".", word. The old writers drew ".", "3", word.
    ([Run("3. ", "num"), Run("אבג")], "גבא.3", "גבא3."),
    # a full stop after a number that ends a sentence belongs on its left
    ([Run("אבג "), Run("14:27.", "num"), Run(" דהו")], "והד.14:27גבא", "והד14:27.גבא"),
    ([Run("4) ", "num"), Run("אבג")], "גבא(4", "גבא4)"),
    # a currency sign apart from its number is a neutral: it goes to the number's left, not where an LTR unit puts it
    ([Run("אבג "), Run("45,345 ₪", "num", kind="amount")], "₪45,345גבא", "45,345₪גבא"),
    ([Run("אבג "), Run("₪ 1,443", "num", kind="amount")], "1,443₪גבא", "₪1,443גבא"),
    # two numbers apart from each other run right to left
    ([Run("אבג "), Run("12 34", "num")], "3412גבא", "1234גבא"),
])
def test_only_the_plain_bidi_order_is_accepted(runs, right, wrong):
    got = accepted(runs)
    assert literal(right) in got
    assert literal(wrong) not in got
