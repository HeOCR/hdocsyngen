"""Keep neutral characters at the edges of a non-Hebrew run outside its left-to-right span.

A run such as "3. " or "14:27." would otherwise be isolated (HTML `<bdi>`) or written as a non-RTL Word run, and its
trailing space and punctuation would be drawn on the wrong side: the space is lost between the list number and the
first word, and a sentence's full stop jumps to the other side of the number. The pixels then disagree with the
logical-order gold. Only the written spans change; the concatenated text, and so the gold, is the same.
"""
from __future__ import annotations

from dataclasses import replace

from ..tree import Run

EDGE = " \t\u00a0.,;:!?"


def split_neutral_edges(runs: list[Run]) -> list[Run]:
    out: list[Run] = []
    for r in runs:
        if r.lang == "he" or r.field is not None:
            out.append(r)
            continue
        core = r.text.strip(EDGE)
        # a closing bracket with no opener is a list-marker bracket ("4) "): it belongs to the Hebrew context too
        while core.endswith(")") and core.count(")") > core.count("("):
            core = core[:-1].rstrip(EDGE)
        if core == r.text:
            out.append(r)
            continue
        start = r.text.index(core) if core else len(r.text)
        for text, lang in ((r.text[:start], "he"), (core, r.lang), (r.text[start + len(core):], "he")):
            if text:
                out.append(replace(r, text=text, lang=lang, kind=r.kind if lang == r.lang else None))
    return out
