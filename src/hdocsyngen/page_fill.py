"""How much of a one-page document's printable height carries text, and a search for the amount of text that fills it.

Print without a page-fixed footnote area (`html.write(..., page_layout=False)`): footnotes then follow the body, so
they can never lie on top of it and they count as used height.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

MIN_FILL = 0.85
MARGIN_PT = 72 * 2 / 2.54          # the HTML writer's 2 cm page margins


def page_fill(pdf_path: Path) -> tuple[int, float]:
    """(page count, share of page 1's printable height from its top to its lowest letter above the bottom margin).

    Text in the margins (running head and foot) is not counted. Rules and boxes without text are not counted.
    """
    import pypdfium2 as pdfium

    with pdfium.PdfDocument(str(pdf_path)) as pdf:
        page = pdf[0]
        height = page.get_size()[1]
        text = page.get_textpage()
        lowest = height - MARGIN_PT
        for i in range(text.count_chars()):
            if text.get_text_range(i, 1).strip():
                bottom = text.get_charbox(i)[1]
                if bottom >= MARGIN_PT - 3:          # allow descenders on the last line
                    lowest = min(lowest, bottom)
        return len(pdf), min(1.0, (height - MARGIN_PT - lowest) / (height - 2 * MARGIN_PT))


def fit_page(render: Callable[[float], tuple[int, float]], min_fill: float = MIN_FILL, tries: int = 8) -> float:
    """The first text scale at which `render(scale)` gives one page filled to at least `min_fill`.

    The search starts at 1.0, moves up or down and then bisects. It raises when no tried scale fits: hold that page.
    """
    low = high = None
    scale = 1.0
    for _ in range(tries):
        pages, fill = render(scale)
        if pages == 1 and fill >= min_fill:
            return scale
        if pages > 1:
            high = scale
        else:
            low = scale
        if low is None:
            scale = high * 0.82
        elif high is None:
            scale = low * min(1.6, max(1.08, 0.95 / max(fill, 0.1)))
        else:
            scale = (low + high) / 2
    raise ValueError(f"No text scale filled one page to {min_fill:.0%} in {tries} tries")
