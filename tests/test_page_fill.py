from pathlib import Path

import pytest

from hdocsyngen.page_fill import MIN_FILL, fit_page
from hdocsyngen.templates import build
from hdocsyngen.textpool import TextPool
from hdocsyngen.tree import iter_paragraphs, text_of, validate


@pytest.fixture
def pool():
    return TextPool.load(Path(__file__).parent / "data" / "invented_pool.jsonl")


def _size(doc):
    return sum(len(text_of(p)) for _, p in iter_paragraphs(doc))


def test_scale_changes_the_amount_of_text_and_not_the_look(pool):
    for seed in range(40):
        small, large = (build("layouts", "d", seed, pool, scale=s) for s in (0.6, 1.4))
        assert validate(small) == [] and validate(large) == []
        assert (small.meta.template, small.meta.font, small.meta.font_size_pt) == \
               (large.meta.template, large.meta.font, large.meta.font_size_pt)
        assert _size(large) > _size(small)
        assert large == build("layouts", "d", seed, pool, scale=1.4)


@pytest.mark.parametrize("per_scale", [0.35, 0.6, 0.93, 1.3, 1.9])
def test_fit_page_reaches_the_target_on_one_page(per_scale):
    def render(scale):
        height = scale * per_scale
        return (2, 1.0) if height > 1 else (1, height)

    scale = fit_page(render)
    assert MIN_FILL <= scale * per_scale <= 1


def test_fit_page_holds_a_page_that_cannot_fit():
    with pytest.raises(ValueError, match="No text scale"):
        fit_page(lambda scale: (1, 0.2) if scale < 1.2 else (2, 1.0))
