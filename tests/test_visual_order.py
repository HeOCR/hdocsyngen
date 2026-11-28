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
])
def test_edge_punctuation_on_the_wrong_side_is_rejected(runs, right, wrong):
    got = accepted(runs)
    assert literal(right) in got
    assert literal(wrong) not in got
