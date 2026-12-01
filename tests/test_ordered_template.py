from pathlib import Path

import pytest

from hdocsyngen.reading_sequence import leave_out, sequence
from hdocsyngen.templates import build, ordered
from hdocsyngen.textpool import TextPool
from hdocsyngen.tree import Table, dumps, iter_paragraphs, text_of, validate
from hdocsyngen.writers import docx, html


@pytest.fixture
def pool():
    return TextPool.load(Path(__file__).parent / "data" / "invented_pool.jsonl")


@pytest.mark.parametrize("family", ordered.FAMILIES)
def test_every_family_has_one_reading_sequence_that_covers_all_its_text(pool, family):
    for seed in range(25):
        doc = build("ordered", f"made-up-{seed}", seed, pool, family=family)
        declared = ordered.data_tables(doc)
        assert validate(doc) == [] and leave_out(doc, declared) == []
        units = sequence(doc, declared)
        said = ""
        for u in units:                                 # the text without the footnote numbers the sequence adds
            text = u["text"]
            for mark in reversed(u["marks"]):
                end = mark["offset"] + len(mark["text"]) + (u["kind"] == "footnote" and mark["offset"] == 0)
                text = text[:mark["offset"]] + text[end:]
            said += text
        for container, p in iter_paragraphs(doc):
            if container not in ("header", "footer"):
                assert text_of(p) in said
        assert len({u["id"] for u in units}) == len(units)
        notes = [u for u in units if u["kind"] == "footnote"]
        assert units[len(units) - len(notes):] == notes


@pytest.mark.parametrize("family", ordered.FAMILIES)
def test_builds_are_repeatable_and_both_writers_take_them(pool, family):
    first = build("ordered", "made-up", 7, pool, family=family)
    assert dumps(first) == dumps(build("ordered", "made-up", 7, pool, family=family))
    assert docx.write(first) and docx.write(first, twin=True) and html.write(first)


def test_families_have_the_structure_their_names_promise(pool):
    made = {f: [build("ordered", f"d{s}", s, pool, family=f) for s in range(10)] for f in ordered.FAMILIES}
    assert all(d.meta.columns == (2 if f == "bulletin" else 1) for f, docs in made.items() for d in docs)
    for family in ("register", "intake", "statement"):
        assert all(any(isinstance(b, Table) for b in d.body) for d in made[family])
    assert all(d.notes and d.nums for d in made["protocol"])
    assert not any(d.notes for f, docs in made.items() if f != "protocol" for d in docs)
    assert set(ordered.PRODUCERS) == set(ordered.FAMILIES)
    assert "chrome" not in ordered.PRODUCERS["protocol"] + ordered.PRODUCERS["bulletin"]


@pytest.mark.parametrize("family", ordered.FAMILIES)
def test_scale_changes_the_amount_of_text_and_keeps_the_look(pool, family):
    small, large = (build("ordered", "made-up", 3, pool, family=family, scale=s) for s in (0.7, 1.4))
    assert (small.meta.font, small.meta.font_size_pt) == (large.meta.font, large.meta.font_size_pt)
    count = lambda d: sum(len(text_of(p)) for _, p in iter_paragraphs(d))       # noqa: E731
    assert count(small) < count(large)


def test_without_a_named_family_the_seed_picks_one(pool):
    picked = {build("ordered", "made-up", s, pool).meta.template for s in range(60)}
    assert picked == {f"ordered:{f}" for f in ordered.FAMILIES}


def test_no_face_held_out_from_training_is_offered():
    from hdocsyngen.fonts import HELD_OUT_FAMILIES
    assert not set(ordered.FONTS) & HELD_OUT_FAMILIES


def test_strata_are_tagged_by_script_and_an_intake_grid_is_form_like_only(pool):
    tags = {}
    for family in ordered.FAMILIES:
        for seed in range(20):
            doc = build("ordered", f"d{seed}", seed, pool, family=family)
            got = ordered.strata(doc, sequence(doc, ordered.data_tables(doc)))
            tags.setdefault(family, set()).update(got)
            assert got[0] == ("two_columns" if family == "bulletin" else "single_column")
    assert "data_table" in tags["register"] & tags["statement"]
    assert "form_like" in tags["intake"] and "data_table" not in tags["intake"]
    assert [f for f in ordered.FAMILIES if "lists_and_footnotes" in tags[f]] == ["protocol"]
    assert "heavy_digits_latin" in tags["statement"] and "heavy_digits_latin" not in tags["circular"]
