"""Native Office carriers for the synthetic problem plans."""
from __future__ import annotations

from datetime import date
from io import BytesIO
import re
from zipfile import ZIP_DEFLATED, ZipFile

from .procurement_office import stable_office
from .tree import Paragraph, Table
from .writers import docx


def _patch_main_part(data, transform):
    with ZipFile(BytesIO(data)) as src:
        text = src.read("word/document.xml").decode()
        out = BytesIO()
        with ZipFile(out, "w", compression=ZIP_DEFLATED) as dst:
            for part in src.namelist():
                dst.writestr(part, transform(text).encode() if part == "word/document.xml" else src.read(part))
        return stable_office(out.getvalue())


def word(problem):
    targets = problem.targets
    data = docx.write(problem.tree, second_column_at=targets.get("second_column_at"))
    if not ("boxes" in targets or "revisions" in targets):
        return data

    def transform(xml):
        paragraphs = iter(p for p in problem.tree.body if isinstance(p, Paragraph))
        revisions = {r["block"]: r for r in targets.get("revisions", ())}

        def amend(match):
            p = next(paragraphs)
            raw = match[0]
            if p.id in targets.get("boxes", ()):
                idx = targets["boxes"].index(p.id)
                # Store native VML text in a distinct text box, in a body anchor.
                style = "width:190pt;height:34pt"
                return (f'<w:p><w:pPr><w:bidi/></w:pPr><w:r><w:pict>'
                        f'<v:rect xmlns:v="urn:schemas-microsoft-com:vml" id="ProblemBox{idx+1}" '
                        f'style="{style}" strokecolor="#484848" fillcolor="#ffffff">'
                        f'<v:textbox inset="5pt,4pt,5pt,4pt"><w:txbxContent>{raw}</w:txbxContent>'
                        f'</v:textbox></v:rect></w:pict></w:r></w:p>')
            revision = revisions.get(p.id)
            if revision is None:
                return raw
            ppr, content = raw[5:-6].split("</w:pPr>", 1)
            before = docx._t(revision["excluded"]).replace("w:t", "w:delText")
            if revision["kind"] == "insert":
                return (f'<w:p>{ppr}</w:pPr>'
                        f'<w:del w:id="1" w:author="Synthetic"><w:r>{before}</w:r></w:del>'
                        f'<w:ins w:id="2" w:author="Synthetic">{content}</w:ins></w:p>')
            if revision["kind"] == "delete":
                return (f'<w:p>{ppr}</w:pPr><w:del w:id="1" w:author="Synthetic">'
                        f'<w:r>{before}</w:r></w:del>{content}</w:p>')
            # Range markers couple the source and destination of a native move.
            return (f'<w:p>{ppr}</w:pPr>'
                    f'<w:moveFromRangeStart w:id="3" w:name="syntheticMove" w:author="Synthetic"/>'
                    f'<w:moveFrom w:id="4" w:author="Synthetic"><w:r>{before}</w:r></w:moveFrom>'
                    f'<w:moveFromRangeEnd w:id="3"/>'
                    f'<w:moveToRangeStart w:id="5" w:name="syntheticMove" w:author="Synthetic"/>'
                    f'<w:moveTo w:id="6" w:author="Synthetic">{content}</w:moveTo>'
                    f'<w:moveToRangeEnd w:id="5"/></w:p>')

        return re.sub(r"<w:p>.*?</w:p>", amend, xml)

    return _patch_main_part(data, transform)


def slide(problem):
    from pptx import Presentation
    from pptx.enum.text import PP_ALIGN
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.util import Inches, Pt

    deck = Presentation()
    page = deck.slides.add_slide(deck.slide_layouts[6])
    boxes = problem.targets.get("boxes", ())
    for i, p in enumerate(problem.tree.body):
        # Right to left for the two separate shapes. Both share a baseline.
        left, top, width = (0.6, 0.6 + i, 8.8)
        if p.id in boxes:
            left, top, width = ((5.2 if p.id == boxes[0] else .5), 2.6, 4.3)
        shape = page.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(.7))
        shape.name = p.id
        paragraph = shape.text_frame.paragraphs[0]
        paragraph.alignment = PP_ALIGN.RIGHT
        paragraph._p.get_or_add_pPr().set("rtl", "1")
        for item in p.runs:
            run = paragraph.add_run()
            run.text = item.text
            run.font.name = problem.tree.meta.font
            run.font.size = Pt(20)
            cs = OxmlElement("a:cs")
            cs.set("typeface", problem.tree.meta.font)
            run._r.get_or_add_rPr().append(cs)
    out = BytesIO()
    deck.save(out)
    return stable_office(out.getvalue())


def workbook_cells(problem):
    """Return the specifications for the authored worksheet cells."""
    data = []
    for row, block in enumerate(problem.tree.body, 1):
        if isinstance(block, Table):
            for cell in block.cells:
                runs = cell.paragraphs[0].runs
                data.append((row + cell.r, 1 + cell.c, runs, cell.rowspan, cell.colspan))
        elif block.id == problem.tree.body[0].id:
            data.append((row, 1, block.runs, 1, 1))
        else:
            for col, run in enumerate(block.runs, 1):
                data.append((row, col, [run], 1, 1))
    return data


def workbook_value(runs):
    """A typed value and its display format, or the authored literal text."""
    if len(runs) == 1:
        run = runs[0]
        if run.kind == "date" and run.lang == "num":
            return date.fromisoformat(run.text), "yyyy-mm-dd"
        if run.kind == "amount":
            return float(run.text.replace(",", "")), "#,##0.00" if "," in run.text else "0.00"
        if run.kind == "quantity":
            return int(run.text), "0"
        if run.kind == "percent":
            return int(run.text[:-1]) / 100, "0%"
    return "".join(run.text for run in runs), "@"


def workbook(problem):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter

    book = Workbook()
    sheet = book.active
    sheet.title = "גיליון תרגול"
    sheet.sheet_view.rightToLeft = True
    for r, c, runs, rowspan, colspan in workbook_cells(problem):
        value, number_format = workbook_value(runs)
        cell = sheet.cell(r, c, value)
        cell.number_format = number_format
        cell.font = Font(name=problem.tree.meta.font, size=12)
        cell.alignment = Alignment(horizontal="right", readingOrder=2)
        sheet.column_dimensions[get_column_letter(c)].width = 34
        if rowspan > 1 or colspan > 1:
            sheet.merge_cells(start_row=r, start_column=c, end_row=r+rowspan-1, end_column=c+colspan-1)
    out = BytesIO()
    book.save(out)
    return stable_office(out.getvalue())
