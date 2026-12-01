"""The page reference: the rendered lines of each reading-sequence unit, proven from the page's own glyphs.

The order of units comes from the source (`reading_sequence`). This module only splits each unit's logical text into
the lines the producer drew, and checks that the page does not contradict the source. It reads glyph positions, colours
and fonts. It never uses a PDF's stream order or the order a PDF reader returns text in.

Within a line, the glyphs from left to right must be what the Unicode bidirectional algorithm, with a right-to-left
paragraph direction, makes of that line's logical text, as two implementations of it agree. So a number drawn backwards,
words out of order or a footnote mark away from its place hold the page.

Any doubt holds the whole page: `page_reference` returns the reasons and no lines.

Glyphs in a text layer need not be visible. A page is only usable if `pdfcheck.verify_pdf` also passed on it:
pass its report to `held_by_gold_checks`, which holds a page with a hidden, clipped or moved block.

A glyph is attributed to a source paragraph by its colour-twin colour. A producer draws list labels and footnote numbers
itself and may not colour them: such a glyph is claimed for a paragraph only when it is exactly what the paragraph
lacks, it is one the producer draws, and it sits beside one of the paragraph's lines, with no other glyph that could be
taken instead.
"""
from __future__ import annotations

import hashlib
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from .pdfcheck import MIRROR, Glyph, _chars, _slot_order
from .tree import Document, colour_index, twin_colours

# marks that only steer direction; they print nothing
_CONTROLS = dict.fromkeys(map(ord, "؜‎‏‪‫‬‭‮⁦⁧⁨⁩"))
SMALL = 0.8             # a glyph under this share of its paragraph's main size may be a raised mark
SAME_LINE = 0.25        # baselines within this share of the size are one line
REACH = 3.0             # a producer-drawn string may sit this many sizes beside its line
OVERLAP_PT = 0.5        # boxes of two paragraphs may touch by this much in each direction


class Held(ValueError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def normalise(text: str) -> str:
    """The reference's text form: NFC, no direction controls, each run of white space one space, trimmed. Nothing else
    is folded; a scorer's own folds are the scorer's."""
    return " ".join(unicodedata.normalize("NFC", text.translate(_CONTROLS)).split())


def _bag(text: str) -> Counter:
    """Printed characters as a multiset: compatibility forms folded, each mirrored bracket pair as one class."""
    out: Counter = Counter()
    for c in unicodedata.normalize("NFKC", text.translate(_CONTROLS)):
        if not c.isspace():
            out[min(c, MIRROR.get(c, c))] += 1
    return out


@dataclass
class PageGlyph:
    page: int
    glyph: Glyph
    owner: str | None       # the source paragraph id its colour names


def attributed_glyphs(doc: Document, twin_pdf: Path) -> list[PageGlyph]:
    """Every glyph of a rendered colour twin with the paragraph its colour names. A producer or font type whose colours
    are read wrongly shows up as a held page, not as a wrong line."""
    colours = {colour_index(c): pid for pid, c in twin_colours(doc).items()}
    return [PageGlyph(page, g, colours.get(colour_index(g.rgb)) if g.rgb is not None else None)
            for page, g in _chars(twin_pdf)]


def _printed(g: PageGlyph) -> bool:
    return bool(_bag(g.glyph.text))


def _font_ok(name: str, allowed: set[str]) -> bool:
    base = name.split("+", 1)[-1]
    # Word for Mac names a variable font's synthesised style `PSName_Style`
    return base in allowed or ("_" in base and base.split("_", 1)[0] in allowed)


def _lines(glyphs: list[PageGlyph], column_of) -> list[dict]:
    """The paragraph's lines in reading order: right column first, then top to bottom."""
    main_size = max(g.glyph.size for g in glyphs)
    lines: list[dict] = []
    for g in sorted(glyphs, key=lambda g: -g.glyph.size):
        column, y, size = column_of(g), g.glyph.origin[1], g.glyph.size
        raised = size < SMALL * main_size
        near = []
        for line in lines:
            if line["column"] != column:
                continue
            rise = y - line["base"]
            if abs(rise) <= SAME_LINE * main_size or (raised and 0 < rise <= main_size):
                near.append((abs(rise), len(near), line))
        if near:
            min(near)[2]["glyphs"].append(g)
        elif raised and any(line["column"] == column for line in lines):
            raise Held("stray_small_glyph")
        else:
            lines.append({"column": column, "base": y, "glyphs": [g]})
    return sorted(lines, key=lambda line: (line["column"], -line["base"]))


def _box(glyphs: list[PageGlyph]) -> tuple[float, float, float, float]:
    return (min(g.glyph.x0 for g in glyphs), min(g.glyph.y0 for g in glyphs),
            max(g.glyph.x1 for g in glyphs), max(g.glyph.y1 for g in glyphs))


def _claim(paragraph: dict, mine: list[PageGlyph], loose: list[PageGlyph]) -> list[PageGlyph]:
    """The uncoloured glyphs that are the paragraph's producer-drawn strings, or Held."""
    lacking = _bag(paragraph["text"]) - _bag("".join(g.glyph.text for g in mine))
    if not lacking:
        return []
    if not mine:
        raise Held("block_missing")
    if lacking - _bag("".join(paragraph["drawn_by_producer"])):
        raise Held("block_text_differs")
    bases = [(g.glyph.origin[1], g.glyph.size) for g in mine]
    x0, _, x1, _ = _box(mine)
    size = max(s for _, s in bases)

    def beside(g: PageGlyph) -> bool:
        return (g.page == mine[0].page and x0 - REACH * size <= g.glyph.x1 and g.glyph.x0 <= x1 + REACH * size
                and any(-SAME_LINE * s <= g.glyph.origin[1] - base <= s for base, s in bases))

    near = [g for g in loose if beside(g) and _printed(g) and not (_bag(g.glyph.text) - lacking)]
    found = Counter()
    for g in near:
        found += _bag(g.glyph.text)
    if found != lacking:
        raise Held("producer_mark_unverified")
    return near


def _split(text: str, lines: list[dict]) -> list[str]:
    """Cut the logical text where each drawn line ends; every cut must carry exactly that line's characters."""
    out, at = [], 0
    for line in lines:
        want = _bag("".join(g.glyph.text for g in line["glyphs"]))
        start, got = at, Counter()
        while at < len(text) and got.total() < want.total():
            got += _bag(text[at])
            at += 1
        if got != want:
            raise Held("line_split_differs")
        out.append(normalise(text[start:at]))
    if _bag(text[at:]):
        raise Held("line_split_differs")
    return out


def _check_visual_order(lines: list[dict], texts: list[str]) -> None:
    """Each line's glyphs, left to right, against the bidirectional layout of its logical text."""
    from bidi import get_display as rust_display
    from bidi.algorithm import get_display as python_display

    for line, text in zip(lines, texts, strict=True):
        drawn = _slot_order("".join(g.glyph.text for g in sorted(line["glyphs"], key=lambda g: g.glyph.origin[0])))
        logical = text.translate(_CONTROLS)
        if any(drawn != _slot_order(show(logical, base_dir="R")) for show in (python_display, rust_display)):
            raise Held("visual_order_differs")


def _intersect(a, b) -> bool:
    return min(a[2], b[2]) - max(a[0], b[0]) > OVERLAP_PT and min(a[3], b[3]) - max(a[1], b[1]) > OVERLAP_PT


def _below(later: list[dict], earlier: list[dict]) -> bool:
    """Whether the later lines can follow the earlier ones: further down the same column, or in a later column."""
    for b in later:
        for a in earlier:
            if b["column"] < a["column"] or (b["column"] == a["column"] and b["base"] >= a["base"]):
                return False
    return True


def _check_order(units: list[dict], placed: dict[str, list[dict]]) -> None:
    flow = [u for u in units if u["kind"] != "footnote"]
    regions: list[list[dict]] = []              # a table is one region of the flow
    for u in flow:
        if u["kind"] == "cell" and regions and regions[-1][0].get("table") == u["table"]:
            regions[-1].append(u)
        else:
            regions.append([u])
    lines_of = lambda group: [line for u in group for line in placed[u["id"]]]       # noqa: E731
    for earlier, later in zip(regions, regions[1:]):
        if not _below(lines_of(later), lines_of(earlier)):
            raise Held("positions_contradict_order")
    for region in regions:
        for i, a in enumerate(region):
            for b in region[i + 1:]:
                if a["kind"] != "cell":
                    continue
                a_box = _box([g for line in placed[a["id"]] for g in line["glyphs"]])
                b_box = _box([g for line in placed[b["id"]] for g in line["glyphs"]])
                if a["r"] == b["r"] and b_box[2] > a_box[0] + OVERLAP_PT:       # the later cell must lie to the left
                    raise Held("positions_contradict_order")
                if a["r"] < b["r"] and placed[b["id"]][0]["base"] > placed[a["id"]][0]["base"] + OVERLAP_PT:
                    raise Held("positions_contradict_order")
    notes = [u for u in units if u["kind"] == "footnote"]
    for earlier, later in zip(notes, notes[1:]):
        if not _below(placed[later["id"]], placed[earlier["id"]]):
            raise Held("positions_contradict_order")
    body = lines_of(flow)
    for note in notes:
        for line in placed[note["id"]]:
            if any(line["column"] == other["column"] and line["base"] >= other["base"] for other in body):
                raise Held("footnote_not_below_body")


def page_reference(units: list[dict], glyphs: list[PageGlyph], *, page_size: tuple[float, float], columns: int,
                   allowed_fonts: set[str], furniture: set[str], page_number: str | None = None) -> dict:
    """{"held": None, "lines": [{"unit", "kind", "text"}]} in reading order, or {"held": reason, "lines": []}.

    `furniture` is the ids of the header and footer paragraphs, which are masked. `page_number` is what the page-number
    field must print, if the document has one: producers may draw it uncoloured. `page_size` is in PDF points.
    """
    try:
        lines = _reference(units, glyphs, page_size, columns, allowed_fonts, furniture, page_number)
        return {"held": None, "lines": lines}
    except Held as stopped:
        return {"held": stopped.reason, "lines": []}


def _mask_page_number(loose, furniture_lines, lowest: float, page_number: str | None) -> list[PageGlyph]:
    """What is left over once the page number is masked: digits on a coloured header or footer line, or else exactly
    the expected number, on one line below every unit."""
    rest = [g for g in loose if not (g.glyph.text.isdigit() and any(
        abs(g.glyph.origin[1] - y) <= SAME_LINE * s for y, s in furniture_lines))]
    if rest and page_number is not None:
        rest.sort(key=lambda g: g.glyph.origin[0])
        base = rest[0].glyph.origin[1]
        if ("".join(g.glyph.text for g in rest) == page_number and rest[0].glyph.y1 < lowest
                and all(abs(g.glyph.origin[1] - base) <= SAME_LINE * g.glyph.size for g in rest)):
            return []
    return rest


def _reference(units, glyphs, page_size, columns, allowed_fonts, furniture, page_number) -> list[dict]:
    if not units or columns not in (1, 2):
        raise Held("nothing_to_check")
    width, height = page_size
    if any(g.page != 1 for g in glyphs):
        raise Held("more_than_one_page")
    for g in glyphs:
        if g.glyph.unicode_error or "�" in g.glyph.text:
            raise Held("missing_glyph")
        if _printed(g):
            if not _font_ok(g.glyph.fontname, allowed_fonts):
                raise Held("font_substitution")
            if g.glyph.x0 < 0 or g.glyph.y0 < 0 or g.glyph.x1 > width or g.glyph.y1 > height:
                raise Held("outside_page")

    def column_of(g: PageGlyph) -> int:        # 0 is the first column read: the right-hand one
        return 0 if columns == 1 or (g.glyph.x0 + g.glyph.x1) / 2 > width / 2 else 1

    owned: dict[str, list[PageGlyph]] = defaultdict(list)
    loose: list[PageGlyph] = []
    for g in glyphs:
        if not _printed(g):
            continue
        owned[g.owner].append(g) if g.owner is not None else loose.append(g)
    expected = {p["id"] for u in units for p in u["paragraphs"]}
    if set(owned) - expected - furniture:
        raise Held("unexplained_text")
    placed, texts, boxes = {}, {}, []
    for u in units:
        placed[u["id"]], texts[u["id"]] = [], []
        for paragraph in u["paragraphs"]:
            mine = owned.get(paragraph["id"], [])
            claimed = _claim(paragraph, mine, loose)
            taken = {id(g) for g in claimed}
            loose = [g for g in loose if id(g) not in taken]
            mine = mine + claimed
            if not mine:
                raise Held("block_missing")
            if _bag("".join(g.glyph.text for g in mine)) != _bag(paragraph["text"]):
                raise Held("block_text_differs")
            lines = _lines(mine, column_of)
            cut = _split(paragraph["text"], lines)
            _check_visual_order(lines, cut)
            texts[u["id"]] += cut
            if placed[u["id"]] and not _below(lines, placed[u["id"]]):
                raise Held("positions_contradict_order")
            placed[u["id"]] += lines
            boxes += [(paragraph["id"], _box(line["glyphs"])) for line in lines]
    # what is left over must be a page number: a digit on a header or footer line
    margin = [(g.glyph.origin[1], g.glyph.size) for pid in furniture for g in owned.get(pid, [])]
    if _mask_page_number(loose, margin, min(box[1] for _, box in boxes), page_number):
        raise Held("unexplained_text")
    for i, (a, box_a) in enumerate(boxes):
        if any(a != b and _intersect(box_a, box_b) for b, box_b in boxes[i + 1:]):
            raise Held("overlapping_blocks")
    _check_order(units, placed)
    return [{"unit": u["id"], "kind": u["kind"], "text": text} for u in units for text in texts[u["id"]]]


def held_by_gold_checks(report: dict) -> str | None:
    """Why `pdfcheck.verify_pdf`'s report holds the page, or None. These are the pixel and twin-geometry checks this
    module cannot make from glyphs."""
    if report["problems"]:
        return "gold_check_problem"
    if report["not_rendered"] or report["partially_rendered"]:
        return "block_not_fully_drawn"
    if any(not block["geometry_ok"] for block in report["blocks"].values()):
        return "twin_geometry_differs"
    return None


def seeded_order(candidate_ids, seed: str) -> list[str]:
    """The order candidates are tried in: by SHA-256 of the seed and the id, fixed before anything is rendered."""
    ids = list(candidate_ids)
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate candidate id")
    return sorted(ids, key=lambda i: hashlib.sha256(f"{seed}\0{i}".encode()).digest())


def take_in_order(ordered_ids: list[str], held_reason, wanted: int, cluster_of=lambda i: i,
                  per_cluster: int = 2) -> dict:
    """Walk the fixed order. A candidate that fails (`held_reason(id)` is not None) is dropped with its reason and the
    next one is tried; no candidate is tried out of turn. A cluster (one document) gives at most `per_cluster` pages."""
    taken, dropped, used = [], {}, Counter()
    for candidate in ordered_ids:
        if len(taken) == wanted:
            break
        if used[cluster_of(candidate)] >= per_cluster:
            dropped[candidate] = "document_page_limit"
            continue
        reason = held_reason(candidate)
        if reason is None:
            taken.append(candidate)
            used[cluster_of(candidate)] += 1
        else:
            dropped[candidate] = reason
    return {"taken": taken, "dropped": dropped, "short_by": wanted - len(taken)}
