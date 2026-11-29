import re
from pathlib import Path

import pytest

from hdocsyngen.templates import build
from hdocsyngen.textpool import TextPool
from hdocsyngen.tree import Paragraph, iter_paragraphs, text_of, validate
from hdocsyngen.writers import html


@pytest.fixture
def pool():
    return TextPool.load(Path(__file__).parent / "data" / "invented_pool.jsonl")


def _docs(pool, n=60):
    return [build("layouts", f"d{seed}", seed, pool) for seed in range(n)]


def test_layouts_are_valid_repeatable_and_split_the_foot(pool):
    for doc in _docs(pool):
        assert validate(doc) == []
        assert sorted(p.style for p in doc.furniture.footer) == ["foot-end", "foot-start"]
        page = html.write(doc).decode()
        assert "@bottom-right" in page and "@bottom-left" in page and "@bottom-center" not in page
        assert doc == build("layouts", doc.doc_id, doc.meta.seed, pool)


def test_two_column_list_is_one_container_and_layout_css_follows_use(pool):
    doc = next(d for d in _docs(pool) if "columns" in d.meta.template)
    page = html.write(doc).decode()
    items = [b for b in doc.body if isinstance(b, Paragraph) and b.style == "twocol"]
    assert len(items) % 2 == 0 and page.count('<div class="twocol-list">') == 1
    marks = [int(re.match(r"\(?(\d+)[.)] ", text_of(item)).group(1)) for item in items]
    assert marks == list(range(1, len(items) + 1))
    assert "column-count: 2" in page
    assert "column-count: 2" not in html.write(build("tender", "d", 2, pool)).decode()


def test_margin_head_precedes_the_section_it_heads(pool):
    for doc in _docs(pool):
        for i, block in enumerate(doc.body):
            if isinstance(block, Paragraph) and block.style == "margin-head":
                assert re.match(r"\d+\. ", text_of(doc.body[i + 1]))


def test_prose_columns_share_one_container_and_keep_paragraphs_whole(pool):
    doc = next(d for d in _docs(pool, 200) if d.meta.template == "layouts:prose")
    page = html.write(doc).decode()
    assert page.count('<div class="prose-cols">') == 1 and "break-inside: avoid" in page
    styles = [b.style for b in doc.body if isinstance(b, Paragraph)]
    assert styles[0] == "sub-head" and set(styles[1:]) <= {"col-prose", "col-prose-more", "col-head"}


def test_layouts_draw_plain_bidi_with_straight_quotes(pool):
    pool.sentences[0].text = "זה \u201dציטוט\u201c קצר מאוד לבדיקה (abc 12)"
    for doc in _docs(pool):
        assert "<bdi" not in html.write(doc).decode()
        for _, p in iter_paragraphs(doc):
            assert not set(text_of(p)) & set("\u201c\u201d\u201e\u201f")
    assert "<bdi" in html.write(build("tender", "d", 2, pool)).decode()


def test_dense_plan_is_valid_and_keeps_cells_in_order(pool):
    docs = [d for d in _docs(pool, 200) if d.meta.template == "layouts:dense"]
    assert docs
    styles = set()
    for doc in docs:
        assert validate(doc) == []
        page = html.write(doc).decode()
        for _, p in iter_paragraphs(doc):
            styles.add(p.style)
            assert text_of(p)
        assert "<bdi" not in page
    assert {"dense-plain", "dense-small", "dense-boxed", "dense-bar"} <= styles
    assert "dense" not in html.write(build("tender", "d", 2, pool)).decode()
