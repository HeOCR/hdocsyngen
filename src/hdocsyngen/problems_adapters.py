"""Local reader output adapters for the synthetic regression pass rules.

Coordinates and structural evidence come from the reader's output. Adapters do
not inspect the input document or the authored reference.
"""
from __future__ import annotations

from collections import defaultdict
from copy import copy
import json
import re
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile


def _observed(blocks, body=None, **evidence):
    return {"status": "ok", "text": "\n".join(blocks), "body": "\n".join(blocks if body is None else body),
            **evidence}


def _positioned_cells(rows, rtl):
    """Recover spans only when the reader's exported boxes prove the grid."""
    cells = [c for row in rows for c in row]
    if not cells or not all(isinstance(c, dict) and len(c.get("bbox") or ()) == 4
                            and isinstance(c.get("text"), str) for c in cells):
        return None
    xs = sorted({c["bbox"][i] for c in cells for i in (0, 2)}, reverse=rtl)
    ys = sorted({c["bbox"][i] for c in cells for i in (1, 3)})
    covered = set()
    result = []
    for cell in cells:
        x0, y0, x1, y1 = cell["bbox"]
        row, row_end = ys.index(y0), ys.index(y1)
        col, col_end = sorted((xs.index(x0), xs.index(x1)))
        if row_end <= row or col_end <= col:
            return None
        slots = {(r,c) for r in range(row,row_end) for c in range(col,col_end)}
        if covered & slots:
            return None
        covered.update(slots)
        result.append({"r":row,"c":col,"rowspan":row_end-row,"colspan":col_end-col,"text":cell["text"]})
    if len(covered) != (len(xs)-1)*(len(ys)-1):
        return None
    return sorted(result,key=lambda c:(c["r"],c["c"]))


def _heocr_office_cells(rows):
    table = []
    for row, cells in enumerate(rows):
        col = 0
        for cell in cells:
            colspan = cell.get("colspan", 1)
            if "merged_above" not in cell.get("flags", ()):
                table.append({"r": row, "c": col, "rowspan": cell.get("rowspan", 1),
                              "colspan": colspan, "text": cell["text"]})
            col += colspan
    return table


def _heocr_block_text(block):
    if block.get("kind") == "table":
        return "\n".join(" ".join(cell["text"] for cell in row) for row in block.get("cells", ()))
    return block.get("text", "")


def _heocr(data, fmt):
    parsed = data["blocks"]
    blocks = [(b, _heocr_block_text(b)) for b in parsed]
    texts = [text for _, text in blocks if text]
    body = [text for b, text in blocks if text and b.get("role") in ("body", "textbox")]
    pages = data["pages"]
    page_text = ["\n".join(text for b, text in blocks if b.get("page") == page["index"] and text)
                 for page in pages]
    page_types = [{"T1": "digital", "T5": "image_only"}.get(p["class"], p["class"]) for p in pages]
    feet = [(b, text) for b, text in blocks if text and b.get("role") == "footer"]
    footers = [{"page": b["page"] + 1, "text": text} for b, text in feet if "page" in b]
    headers = [text for b, text in blocks if text and b.get("role") == "header"]
    furniture = {"header": headers[0], "footer": feet[0][1]} if len(headers) == len(feet) == 1 else None
    note_bodies = defaultdict(list)
    for block, text in blocks:
        if "note_id" in block and block.get("role") in ("footnote", "endnote"):
            note_bodies[block["role"], block["note_id"]].append(text)
    notes = []
    for block in parsed:
        anchors = (cell for row in block["cells"] for cell in row) if block.get("cells") else (block,)
        for anchor in anchors:
            for ref in anchor.get("note_refs", ()):
                parts = note_bodies.get((ref["kind"], ref["id"]))
                if parts:
                    notes.append({"kind": ref["kind"], "text": "\n".join(parts),
                                  "anchor": anchor["text"], "offset": ref["offset"]})
    tables = [b for b in parsed if b.get("kind") == "table" and b.get("cells")]
    table = None
    if len(tables) == 1:
        block = tables[0]
        if fmt in ("docx", "pptx", "xlsx"):
            table = _heocr_office_cells(block["cells"])
        elif block.get("direction") in ("rtl", "ltr"):
            table = _positioned_cells(block["cells"], block["direction"] == "rtl")
    table, cells = _native_grid(table, fmt)
    boxes = [text for b, text in blocks if text and b.get("role") == "textbox"]
    # DOCX fields as the reader reports them with their cached values (heocr --docx-fields).
    native_fields = [{"kind": f["kind"], "value": f["value"]} for b in parsed for f in (b.get("fields") or ())] or None
    # A list is evidence only where the reader states each item's depth (heocr 0.4.19 and later).
    items = [b for b in parsed if b.get("kind") == "list_item" and b.get("label")]
    listing = ([{"label": b["label"].strip(), "level": b["level"], "text": b["text"]} for b in items]
               if items and all(isinstance(b.get("level"), int) for b in items) else None)
    return _observed(texts, body, pages=page_text, page_types=page_types, footers=footers,
                     furniture=furniture, table=table, cells=cells, boxes=boxes, notes=notes, list=listing, fields=native_fields)


def _pandoc_inline(items):
    output = []
    for item in items:
        kind, data = item["t"], item.get("c")
        if kind == "Str":
            output.append(data)
        elif kind in ("Space", "SoftBreak", "LineBreak"):
            output.append(" ")
        elif kind in ("Code", "Math"):
            output.append(data[-1])
        elif kind in ("Span", "Image", "Link"):
            output.append(_pandoc_inline(data[1]))
        elif kind in ("Emph", "Strong", "Strikeout", "SmallCaps", "Superscript", "Subscript", "Underline"):
            output.append(_pandoc_inline(data))
    return "".join(output)


def _pandoc_text(nodes):
    return "\n".join(_pandoc_inline(n["c"]) for n in nodes if n["t"] in ("Plain", "Para"))


def _pandoc_table(table):
    _, _, _, head, bodies, foot = table
    rows = [*head[-1]]
    for entry in bodies:
        rows.extend(entry[-2])
        rows.extend(entry[-1])
    rows.extend(foot[-1])
    covered = set()
    result = []
    for row, (_, cells) in enumerate(rows):
        col = 0
        for _, _, rowspan, colspan, paragraphs in cells:
            while (row, col) in covered:
                col += 1
            result.append({"r": row, "c": col, "rowspan": rowspan, "colspan": colspan,
                           "text": _pandoc_text(paragraphs)})
            covered.update((r, c) for r in range(row,row+rowspan) for c in range(col,col+colspan))
            col += colspan
    return result


def _pandoc(data):
    body, note_text, notes, tables = [], [], [], []
    def walk(nodes):
        for node in nodes:
            kind, content = node["t"], node.get("c")
            if kind in ("Para", "Plain", "Header"):
                inlines = content[-1] if kind == "Header" else content
                text = _pandoc_inline(inlines)
                body.append(text)
                for i, inline in enumerate(inlines):
                    if inline["t"] == "Note":
                        note = _pandoc_text(inline["c"])
                        note_text.append(note)
                        # Pandoc's Note element conflates footnotes and endnotes.
                        notes.append({"kind": None, "text": note, "anchor": text,
                                      "offset": len(_pandoc_inline(inlines[:i]))})
            elif kind in ("Div", "BlockQuote"):
                walk(content[-1] if kind == "Div" else content)
            elif kind in ("OrderedList", "BulletList"):
                for item in content[-1] if kind == "OrderedList" else content:
                    walk(item)
            elif kind == "Table":
                tab = _pandoc_table(content)
                tables.append(tab)
                body.extend(c["text"] for c in tab)
    walk(data["blocks"])
    return _observed(body+note_text, body, table=tables[0] if len(tables)==1 else None, notes=notes)


def _native_grid(table, fmt):
    if fmt != "xlsx" or table is None:
        return table, None
    cells = [{"row":c["r"]+1,"col":c["c"]+1,"text":c["text"]} for c in table if c["r"]==1
             and re.fullmatch(r"[+−-]?\d[\d.,/%\-]*",c["text"].strip())]
    # This suite's worksheet has an opening title in row 1. Preserve
    # absolute addresses for scalar probes and rebase the following grid.
    return [dict(c,r=c["r"]-1) for c in table if c["r"]>0 and c["text"]], cells


def _docling(data, fmt):
    document = data["document"]
    groups = {item["self_ref"]: item for key in ("texts","groups","tables","pictures")
              for item in document.get(key,())}
    body, furniture, tables, labeled_boxes, items = [], {}, [], [], []
    pages = defaultdict(list)
    def walk(root, in_body, list_depth=0):
        list_depth += int(root.get("label") == "list")
        for child in root.get("children",()):
            item = groups.get(child.get("$ref"))
            if not item:
                continue
            text = item.get("text")
            if text:
                label = item.get("label")
                if label in ("page_header","page_footer"):
                    furniture.setdefault(label,[]).append((item.get("prov",[]),text))
                elif in_body:
                    body.append(text)
                    if label in ("text_box","textbox"):
                        labeled_boxes.append(text)
                    if label=="list_item" and item.get("enumerated") and "marker" in item and list_depth:
                        items.append({"text":text,"label":item["marker"],"level":list_depth-1})
                for page in {p["page_no"] for p in item.get("prov",())}:
                    pages[page].append(text)
            if item.get("label")=="table":
                raw_cells = item["data"]["table_cells"]
                tables.append(raw_cells)
                body.extend(c["text"] for c in raw_cells if c.get("text"))
            walk(item,in_body,list_depth)
    walk(document["body"],True)
    walk(document["furniture"],False)
    table = None
    if len(tables)==1:
        table = [{"r":c["start_row_offset_idx"],"c":c["start_col_offset_idx"],"rowspan":c["row_span"],
                  "colspan":c["col_span"],"text":c["text"]} for c in tables[0]]
    table, cells = _native_grid(table,fmt)
    footers = [{"page":prov[0]["page_no"],"text":text}
               for prov,text in furniture.get("page_footer",()) if prov]
    headers = furniture.get("page_header",())
    role_values = ({"header":headers[0][1],"footer":footers[0]["text"]}
                   if len(headers)==len(footers)==1 else None)
    # PDF provenance provides page positions. Native slides may expose text
    # blocks, but only a reader-provided box role is evidence of a distinct box.
    return _observed(body+[t for _,t in headers]+[t["text"] for t in footers],body,
                     pages=["\n".join(pages[n]) for n in sorted(map(int,document.get("pages",{})))],
                     table=table,cells=cells,boxes=labeled_boxes,furniture=role_values,footers=footers,list=items)


_N = {
    "table":"urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "office":"urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "text":"urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "draw":"urn:oasis:names:tc:opendocument:xmlns:drawing:1.0",
    "style":"urn:oasis:names:tc:opendocument:xmlns:style:1.0",
}


def _tag(s):
    ns, name = s.split(":")
    return "{"+_N[ns]+"}"+name


def _odf_text(node):
    text = [node.text or ""]
    for child in node:
        if child.tag == _tag("text:s"):
            text.append(" "*int(child.get(_tag("text:c"),"1")))
        elif child.tag in (_tag("text:line-break"),_tag("text:tab")):
            text.append(" ")
        elif child.tag not in (_tag("text:note"),_tag("text:tracked-changes")):
            text.append(_odf_text(child))
        text.append(child.tail or "")
    return "".join(text)


def _odf_paragraphs(root):
    return [text for node in root.iter(_tag("text:p")) if (text:=_odf_text(node).strip())]


def _odf_cells(table):
    result = []
    col_attr = _tag("table:number-columns-repeated")
    row_attr = _tag("table:number-rows-repeated")
    r = 0
    for row in table.iter(_tag("table:table-row")):
        c = 0
        for cell in row:
            if cell.tag not in (_tag("table:table-cell"),_tag("table:covered-table-cell")):
                continue
            repeat = int(cell.get(col_attr,"1"))
            value = "\n".join(_odf_paragraphs(cell))
            if cell.tag == _tag("table:table-cell") and value:
                result.extend({"r":r,"c":j,"rowspan":int(cell.get(_tag("table:number-rows-spanned"),"1")),
                               "colspan":int(cell.get(_tag("table:number-columns-spanned"),"1")),
                               "text":value,"value_type":cell.get(_tag("office:value-type"))}
                              for j in range(c,c+min(repeat,256)))
            c += repeat
        r += int(row.get(row_attr,"1"))
    return result


def _odf(path):
    with ZipFile(path) as package:
        content = ET.fromstring(package.read("content.xml"))
        styles = ET.fromstring(package.read("styles.xml"))
    body = content.find("office:body",_N)
    for parent in body.iter():
        for child in list(parent):
            if child.tag == _tag("text:tracked-changes"):
                parent.remove(child)
    body_text = _odf_paragraphs(body)
    tables = [_odf_cells(t) for t in body.iter(_tag("table:table"))]
    table = None
    cells = None
    if len(tables)==1:
        sheet = tables[0]
        cells = [{"row":c["r"]+1,"col":c["c"]+1,"text":c["text"]} for c in sheet
                 if c["value_type"] in ("float","date","percentage")]
        # On a sheet, row 1 is a spanning title. Retain the exported A1-based
        # addresses for scalar probes and rebase a following table's cell grid.
        table = []
        is_sheet = path.suffix==".ods"
        for c in sheet:
            if is_sheet and c["r"]==0:
                continue
            c = copy(c)
            c.pop("value_type")
            c["r"] -= int(is_sheet)
            table.append(c)
    notes = []
    for p in body.iter(_tag("text:p")):
        for n in p.findall("text:note",_N):
            note_body = n.find("text:note-body",_N)
            prefix = ET.Element(p.tag)
            prefix.text = p.text
            for child in list(p)[:list(p).index(n)]:
                prefix.append(child)
            notes.append({"kind":n.get(_tag("text:note-class")), "text":"\n".join(_odf_paragraphs(note_body)),
                          "anchor":_odf_text(p), "offset":len(_odf_text(prefix))})
    boxes = []
    if path.suffix in (".odt",".odp"):
        boxes = ["\n".join(_odf_paragraphs(b)) for b in body.iter(_tag("draw:text-box")) if _odf_paragraphs(b)]
        if path.suffix==".odp" and boxes:
            boxes = boxes[1:]       # opening text shape precedes the two target shapes
    headers = [p for n in styles.iter(_tag("style:header")) for p in _odf_paragraphs(n)]
    footers = [p for n in styles.iter(_tag("style:footer")) for p in _odf_paragraphs(n)]
    furniture = {"header":headers[0],"footer":footers[0]} if len(headers)==len(footers)==1 else None
    field_names = {_tag("text:page-number"):"PAGE",_tag("text:page-count"):"NUMPAGES"}
    fields = [{"kind":field_names[n.tag],"value":_odf_text(n)}
              for footer in styles.iter(_tag("style:footer")) for n in footer.iter() if n.tag in field_names]
    pages = ["\n".join(_odf_paragraphs(p)) for p in body.iter(_tag("draw:page"))]
    return _observed(body_text+headers+footers,body_text,tables=tables,table=table,cells=cells,
                     notes=notes,boxes=boxes,furniture=furniture,fields=fields,pages=pages)


def _html_grid(markup):
    try:
        table = ET.fromstring(markup)
    except ET.ParseError:
        return None
    if table.tag!="table":
        return None
    occupied = set()
    cells = []
    for row, tr in enumerate(table.iter("tr")):
        col = 0
        for node in tr:
            if node.tag not in ("th","td"):
                continue
            while (row,col) in occupied:
                col += 1
            rowspan, colspan = (int(node.get(k,"1")) for k in ("rowspan","colspan"))
            if not 1 <= rowspan <= 200 or not 1 <= colspan <= 200:
                return None
            slots = {(r,c) for r in range(row,row+rowspan) for c in range(col,col+colspan)}
            if occupied & slots:
                return None
            occupied.update(slots)
            cells.append({"r":row,"c":col,"rowspan":rowspan,"colspan":colspan,
                          "text":"".join(node.itertext())})
            col += colspan
    return cells


def _unstructured(data,fmt):
    body, pages, heads, feet, tables = [], defaultdict(list), [], [], []
    for item in data["elements"]:
        text = item.get("text","")
        kind = item.get("type")
        if kind == "Header":
            heads.append(text)
        elif kind == "Footer":
            feet.append(text)
        else:
            body.append(text)
        metadata = item.get("metadata",{})
        if kind=="Table" and metadata.get("text_as_html"):
            tables.append(_html_grid(metadata["text_as_html"]))
        page = metadata.get("page_number")
        if isinstance(page,int):
            pages[page].append(text)
    furniture = {"header":heads[0],"footer":feet[0]} if len(heads)==len(feet)==1 else None
    table, cells = _native_grid(tables[0] if len(tables)==1 else None,fmt)
    return _observed(body+heads+feet,body,pages=["\n".join(pages[n]) for n in sorted(pages)],
                     furniture=furniture,table=table,cells=cells)


def adapt(reader, path: Path, fmt):
    if reader == "libreoffice":
        return _odf(path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    if reader == "heocr":
        return _heocr(raw, fmt)
    if reader == "pandoc":
        return _pandoc(raw)
    if reader == "docling":
        return _docling(raw,fmt)
    if reader == "markitdown":
        return _observed([raw["markdown"] or ""])
    if reader == "unstructured":
        return _unstructured(raw,fmt)
    raise ValueError(f"Unknown reader {reader}")
