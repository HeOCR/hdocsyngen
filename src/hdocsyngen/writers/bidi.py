"""Write only the strictly left-to-right cores of a non-Hebrew run as left-to-right spans.

The convention: the pixels follow the plain Unicode bidi display of the logical text in a right-to-left paragraph, as
in an ordinary Word or Chrome document. A run such as "3. ", "14:27." or "45,345 ₪" written as ONE left-to-right span
(HTML `<bdi>`, a non-RTL Word run) overrides that: the space after a list number is lost, a full stop or a currency
sign lands on the other side. So spaces and neutrals go back to the Hebrew context. Only the written spans change; the
concatenated text, and so the gold, is the same.

What stays inside a left-to-right core:
- a number with single separators between its digits, and currency, percent and other "European terminator" signs
  that TOUCH it;
- Latin text from its first left-to-right letter to the last letter or number after it.
Numbers separated by a space are separate cores, so they are laid out right to left, as plain bidi does.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import replace

from ..tree import Run


# one letter per character by its Unicode bidi class; every other class is a neutral here
CLASSES = {"L": "L", "EN": "E", "ES": "S", "CS": "C", "ET": "T"}
# a number as the weak rules W4 and W5 join it: single separators between digits, terminator signs that touch a digit
NUMBER = re.compile(r"T*E(?:E|T|(?<=E)[SC](?=E))*")
BRACKETS = {")": "(", "]": "[", "}": "{"}


def _closes_inner_pair(core: str, closer: str) -> bool:
    depth = 0
    for char in core:
        depth += (char == BRACKETS[closer]) - (char == closer)
        depth = max(depth, 0)
    return depth > 0


def ltr_cores(text: str) -> list[tuple[int, int]]:
    """Character spans of a non-Hebrew run that are written left to right."""
    kinds = "".join("N" if unicodedata.bidirectional(c) == "NSM" else CLASSES.get(unicodedata.bidirectional(c), "N")
                    for c in text)
    first = kinds.find("L")
    head = len(text) if first < 0 else first
    spans = [m.span() for m in NUMBER.finditer(kinds, 0, head)]
    if first >= 0:
        # after the first left-to-right letter, later digits take its direction (W7)
        last = max(kinds.rfind("L"), kinds.rfind("E"))
        stop = last + 1
        if kinds[last] == "E":
            while stop < len(text) and kinds[stop] == "T":
                stop += 1
        # a closing bracket whose opener is inside the Latin text pairs with it (N0): "name(x)"
        while stop < len(text) and text[stop] in BRACKETS and _closes_inner_pair(text[first:stop], text[stop]):
            stop += 1
        # a number touching the first letter ("3D") shares its level and is drawn with it
        start = spans.pop()[0] if spans and spans[-1][1] == first else first
        spans.append((start, stop))
    return spans


def split_neutral_edges(runs: list[Run]) -> list[Run]:
    out: list[Run] = []
    for r in runs:
        if r.lang == "he" or r.field is not None:
            out.append(r)
            continue
        cores = ltr_cores(r.text)
        if cores == [(0, len(r.text))]:
            out.append(r)
            continue
        pos, pieces = 0, []
        for a, b in cores:
            pieces += [(pos, a, "he"), (a, b, r.lang)]
            pos = b
        pieces.append((pos, len(r.text), "he"))
        for a, b, lang in pieces:
            if a < b:
                out.append(replace(r, text=r.text[a:b], lang=lang, kind=r.kind if lang == r.lang else None))
    return out
