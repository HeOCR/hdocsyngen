"""Editable companions of a procurement page plan."""

from __future__ import annotations

import io
import re
import zipfile

from .tree import text_of


def stable_office(data):
    """Normalize ZIP timestamps and office package build dates."""
    with zipfile.ZipFile(io.BytesIO(data)) as src:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output:
            for name in sorted(src.namelist()):
                payload = src.read(name)
                if name == "docProps/core.xml":
                    payload = re.sub(
                        rb"(<dcterms:(?:created|modified)\b[^>]*>)[^<]*(</dcterms:(?:created|modified)>)",
                        rb"\g<1>2000-01-01T00:00:00Z\2", payload)
                info = zipfile.ZipInfo(name)
                info.compress_type = zipfile.ZIP_DEFLATED
                output.writestr(info, payload)
    return buf.getvalue()


def workbook(plans, widths, states, font):
    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    book = Workbook()
    book.remove(book.active)
    for plan in plans:
        sheet = book.create_sheet(f"Page {plan.number}")
        sheet.sheet_view.rightToLeft = True
        sheet.print_options.horizontalCentered = True
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.fitToWidth = sheet.page_setup.fitToHeight = 1
        sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
        sheet.print_area = f"A1:F{27 + len(plan.extra)}"
        for i, width in enumerate(widths, 1):
            sheet.column_dimensions[get_column_letter(i)].width = width / 4.9
        for row, paragraph in enumerate(plan.heading, 1):
            sheet.cell(row, 1, text_of(paragraph))
            sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
        border = Side(style="double" if plan.double else "thin", color="344045")
        for item in plan.table.cells:
            r, c = item.r + 4, item.c + 1
            cell = sheet.cell(r, c, text_of(item.paragraphs[0]))
            cell.number_format = "@"
            if plan.table.ruled != "none":
                cell.border = Border(top=border, bottom=border, left=border, right=border)
            if item.header:
                cell.fill = PatternFill("solid", fgColor="E3EBED")
            if item.colspan > 1 or item.rowspan > 1:
                sheet.merge_cells(start_row=r, start_column=c, end_row=r+item.rowspan-1,
                                  end_column=c+item.colspan-1)
        for i, (state, checkbox) in enumerate(zip(states, plan.check_labels, strict=True)):
            sheet.cell(14+i, 1, f"{state} {text_of(checkbox)}")
            sheet.merge_cells(start_row=14+i, start_column=1, end_row=14+i, end_column=6)
        columns = 6 // len(plan.columns)
        for column, lines in enumerate(plan.columns):
            for i, paragraph in enumerate(lines):
                first = 1 + columns * column
                sheet.cell(18+i, first, text_of(paragraph))
                sheet.merge_cells(start_row=18+i, start_column=first, end_row=18+i, end_column=first+columns-1)
        for i, note in enumerate([*plan.notes, *(line[0] for line in plan.extra)]):
            sheet.cell(25+i, 1, text_of(note))
            sheet.merge_cells(start_row=25+i, start_column=1, end_row=25+i, end_column=6)
        for row in sheet:
            for cell in row:
                if cell.value is not None:
                    cell.font = Font(name=font, size=10, bold=cell.row in (1, 4, 18))
                    cell.alignment = Alignment(horizontal="right", readingOrder=2, vertical="center")
    buf = io.BytesIO()
    book.save(buf)
    data = stable_office(buf.getvalue())
    verify = load_workbook(io.BytesIO(data))
    for sheet, plan in zip(verify.worksheets, plans, strict=True):
        for cell in plan.table.cells:
            literal = text_of(cell.paragraphs[0])
            read = sheet.cell(cell.r+4, cell.c+1).value or ""
            if read != literal:
                raise ValueError(f"XLSX value differs in {sheet.title} at {(cell.r, cell.c)}")
    return data
