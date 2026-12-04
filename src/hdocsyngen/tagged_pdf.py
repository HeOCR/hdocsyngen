"""Read back PDF structure independently of Chrome's DOM and print order."""
from __future__ import annotations

import ctypes
from bisect import bisect_right
from io import BytesIO


def _line_at(x, y, lines):
    candidates = [(index, box) for _, index, box in lines
                  if box[0] - 1 <= x <= box[2] + 1 and box[1] - 1 <= y <= box[3] + 1]
    if len(candidates) > 1:
        # A glyph in a tight row can enter a neighbouring line's tolerance.
        # Prefer its actual line box before checking rank order independently.
        inside = [item for item in candidates if item[1][0] <= x <= item[1][2]
                  and item[1][1] <= y <= item[1][3]]
        if len(inside) == 1:
            return inside[0][0]
    if len(candidates) == 1:
        return candidates[0][0]
    raise ValueError(f"text object center ({x:.1f}, {y:.1f}) matches DOM lines {[i for i, _ in candidates]}")


def _order(raw, page):
    tree = raw.FPDF_StructTree_GetForPage(page.raw)
    if not tree:
        raise ValueError("PDF has no structure tree")
    ids = []

    def visit(element):
        for i in range(max(0, raw.FPDF_StructElement_CountChildren(element))):
            child = raw.FPDF_StructElement_GetChildAtIndex(element, i)
            if child:
                visit(child)
            else:
                mcid = raw.FPDF_StructElement_GetChildMarkedContentID(element, i)
                if mcid >= 0:
                    ids.append(mcid)

    try:
        for i in range(raw.FPDF_StructTree_CountChildren(tree)):
            element = raw.FPDF_StructTree_GetChildAtIndex(tree, i)
            if element:
                visit(element)
    finally:
        raw.FPDF_StructTree_Close(tree)
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("empty or repeated MCIDs in the PDF structure tree")
    return {mcid: rank for rank, mcid in enumerate(ids)}


def verify_pdf(pdf, expected, allowed_fonts, paper):
    """Check every text object has a tag, and geometry agrees with each ordered DOM line."""
    from pypdf import PdfReader
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    resources = PdfReader(BytesIO(pdf)).pages[0]["/Resources"]["/Font"]
    fonts = set()
    for ref in resources.values():
        font = ref.get_object()
        name = font.get("/BaseFont")
        if name is None:
            name = font["/FontDescriptor"]["/FontName"]
        fonts.add(str(name).lstrip("/").split("+")[-1])
    if fonts - allowed_fonts:
        raise ValueError(f"Chrome substituted unexpected fonts: {sorted(fonts - allowed_fonts)}")
    document = pdfium.PdfDocument(pdf)
    try:
        if len(document) != 1 or not raw.FPDFCatalog_IsTagged(document.raw):
            raise ValueError("expected one tagged PDF page")
        page = document[0]
        try:
            dimensions = page.get_size()
            if any(abs(actual - pixels * .75) > 1 for actual, pixels in zip(dimensions, paper, strict=True)):
                raise ValueError(f"PDF paper size {dimensions} does not match the requested size")
            height = dimensions[1] * 4 / 3
            ranks = _order(raw, page)
            lines = sorted((box[1], i, box) for i, box in enumerate(expected))
            tops = [line[0] for line in lines]
            reach = max(box[3] - box[1] for box in expected)
            assigned = [set() for _ in expected]
            count = empty = 0
            for i in range(raw.FPDFPage_CountObjects(page.raw)):
                obj = raw.FPDFPage_GetObject(page.raw, i)
                if raw.FPDFPageObj_GetType(obj) != raw.FPDF_PAGEOBJ_TEXT:
                    continue
                mcid = raw.FPDFPageObj_GetMarkedContentID(obj)
                if mcid not in ranks:
                    raise ValueError(f"PDF text object {i} has no tag (MCID {mcid})")
                coords = [ctypes.c_float() for _ in range(4)]
                if not raw.FPDFPageObj_GetBounds(obj, *coords):
                    raise ValueError(f"PDF text object {i} has no bounds")
                left, bottom, right, top = [value.value * 4 / 3 for value in coords]
                count += 1
                if right <= left or top <= bottom:
                    empty += 1
                    continue  # Chrome emits space-only drawing calls for justified lines
                x, y = (left + right) / 2, height - (bottom + top) / 2
                near = lines[bisect_right(tops, y - reach - 1):bisect_right(tops, y + 1)]
                assigned[_line_at(x, y, near)].add(ranks[mcid])
            for i, tagged in enumerate(assigned):
                if not tagged or i and min(tagged) <= max(assigned[i - 1]):
                    raise ValueError(f"tags are missing or out of DOM order at line {i + 1}")
            textpage = page.get_textpage()
            try:
                letters = sum("א" <= char <= "ת" for char in textpage.get_text_range())
            finally:
                textpage.close()
            return {"text_objects": count, "dom_lines": len(assigned), "marked_ids": len(ranks),
                    "space_objects": empty, "hebrew_characters": letters, "fonts": sorted(fonts),
                    "size_pt": dimensions}
        finally:
            page.close()
    finally:
        document.close()
