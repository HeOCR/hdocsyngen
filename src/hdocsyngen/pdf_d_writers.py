"""Native PDF-D G producer routes and controlled proof twins."""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import sys
import tempfile

from . import producers


@contextmanager
def external_scratch(scratch):
    prior = tempfile.tempdir
    env = os.environ.get("TMPDIR")
    tempfile.tempdir = str(scratch.resolve())
    os.environ["TMPDIR"] = tempfile.tempdir
    try:
        yield
    finally:
        tempfile.tempdir = prior
        if env is None:
            os.environ.pop("TMPDIR", None)
        else:
            os.environ["TMPDIR"] = env


def available_routes():
    try:
        chrome = producers.chrome_binary().is_file()
    except producers.ProducerError:
        chrome = False
    checks = {"word": (producers.WORD_APP.is_dir(), "Word for Mac absent"),
              "lo": (Path(producers.SOFFICE).is_file(), "LibreOffice absent"),
              "chrome": (chrome, "Chrome absent"),
              "quartz": (sys.platform == "darwin" and shutil.which("swiftc"), "Quartz Swift bridge unavailable"),
              "latex": (latex_command(), "XeLaTeX and Tectonic absent")}
    return {route: None if present else reason for route, (present, reason) in checks.items()}


def _chrome_export(source, lane):
    try:
        return producers.chrome_convert(source, lane, timeout=45)
    except producers.ProducerError as error:
        if not str(error).startswith("timeout after "):
            raise
    return producers.chrome_convert(source, lane, timeout=45)


def adapter(route, tree, sources, lane, font, column_id):
    if route in {"word", "lo", "chrome"}:
        writer = {"word": producers.word_convert, "lo": producers.lo_convert,
                  "chrome": _chrome_export}[route]
        suffix = "html" if route == "chrome" else "docx"
        opts = {} if route == "chrome" else {"outputs": ("pdf",)}
        build = producers.version_snapshot(route)
        receipt = writer(sources / f"plain.{suffix}", lane, **opts)
        witness = writer(sources / f"proof.{suffix}", lane, **opts)
        producers.require_receipt_version(route, receipt, build)
        producers.require_receipt_version(route, witness, build)
        receipt["proof_input_sha256"] = witness["input_sha256"]
        receipt["proof_pdf_sha256"] = witness["outputs"]["pdf"]["sha256"]
        return lane / receipt["outputs"]["pdf"]["path"], lane / witness["outputs"]["pdf"]["path"], receipt
    if route in {"quartz", "latex"}:
        return positioned_export(route, tree, lane, font, column_id)
    raise ValueError(f"Unknown PDF-D G producer: {route}")


def positioned(tree, font, column_id, *, twin):
    """Share the fixed page plan between the Quartz and LaTeX routes."""
    from bidi.algorithm import get_display
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    from .procurement import WIDTH, HEIGHT
    from .tree import PageBreak, Table, text_of, twin_colours

    pdfmetrics.registerFont(TTFont("PdfDMeasure", str(font)))
    colours = twin_colours(tree) if twin else {}
    page = {"labels": [], "rules": []}
    pages, y = [page], 779

    def add(block, right, baseline, width, size):
        source = text_of(block)
        if not source:
            return
        label = get_display(source, base_dir="R")
        advances = [pdfmetrics.stringWidth(c, "PdfDMeasure", size) for c in label]
        if sum(advances) > width:
            raise ValueError("Proof plan line exceeds its width")
        page["labels"].append({"text": label, "x": right - sum(advances), "y": baseline, "size": size,
                               "rgb": list(colours.get(block.id, (0, 0, 0))), "advances": advances})
        return right - sum(advances)

    def mark(x, baseline):
        size = 7
        page["labels"].append({"text": "1", "x": x, "y": baseline, "size": size,
                               "rgb": [0, 0, 0], "advances": [pdfmetrics.stringWidth("1", "PdfDMeasure", size)]})

    right, width = WIDTH-56, WIDTH-112
    for block in tree.body:
        if isinstance(block, PageBreak):
            page, y = {"labels": [], "rules": []}, 779
            pages.append(page)
        elif isinstance(block, Table):
            offsets = [0]
            for w in block.col_widths:
                offsets.append(offsets[-1] + width*w)
            for cell in block.cells:
                r = right - offsets[cell.c]
                w = offsets[cell.c+cell.colspan]-offsets[cell.c]
                top = y-cell.r*24
                if block.id != column_id:
                    page["rules"].append([r-w, top-24*cell.rowspan, w, 24*cell.rowspan])
                for j, p in enumerate(cell.paragraphs):
                    add(p, r-6, top-16-18*j, w-12, 11)
            y -= 24*block.rows + (48 if block.id == column_id else 22)
        else:
            title = block.style == "title"
            left = add(block, right, y, width, 18 if title else 12)
            if block.notes:
                mark(left - 5, y + 4)
                note, = tree.notes
                p, = note.paragraphs
                mark(right - 4, 64)
                add(p, right - 9, 64, width - 9, 9)
            y -= 34 if title else 22
    return {"width": WIDTH, "height": HEIGHT, "pages": pages}


def quartz_build(scratch):
    import subprocess

    source = Path(__file__).with_name("data") / "pdf_d_quartz.swift"
    exe = scratch / "quartz-export"
    if not exe.is_file():
        producers._run(["swiftc", str(source), "-module-cache-path", str(scratch/"swift-module-cache"),
                        "-o", str(exe)], 120)
    os_version = subprocess.check_output(["sw_vers", "-productVersion"], text=True).strip()
    build = subprocess.check_output(["sw_vers", "-buildVersion"], text=True).strip()
    return exe, f"Quartz PDFContext / macOS {os_version} ({build})"


def latex_command():
    return shutil.which("xelatex") or shutil.which("tectonic")


def tex_literal(plan, font):
    # Literal glyph nodes avoid a second bidi pass on an explicitly positioned line.
    lines = [r"\documentclass{article}", r"\usepackage{fontspec}", r"\usepackage{xcolor}",
             r"\usepackage{geometry}", r"\pagestyle{empty}",
             rf"\geometry{{paperwidth={plan['width']}bp,paperheight={plan['height']}bp,margin=0bp}}",
             rf"\setmainfont{{{font.name}}}[Path={{{font.parent.as_posix()}/}}]",
             r"\setlength{\parindent}{0pt}", r"\setlength{\unitlength}{1bp}", r"\begin{document}"]
    for idx, page in enumerate(plan["pages"]):
        if idx:
            lines.append(r"\newpage")
        lines.append(rf"\noindent\begin{{picture}}({plan['width']},{plan['height']})(0,0)")
        for l, b, w, h in page["rules"]:
            lines.append(rf"\put({l},{b}){{\framebox({w},{h}){{}}}}")
        for label in page["labels"]:
            rgb = ",".join(map(str, label["rgb"]))
            start = label["x"]
            for letter, advance in zip(label["text"], label["advances"], strict=True):
                if not letter.isspace():
                    glyph = rf'\char"{ord(letter):04X}{{}}'
                    lines.append(rf"\put({start},{label['y']}){{\color[RGB]{{{rgb}}}"
                                 rf"\fontsize{{{label['size']}bp}}{{{label['size']+1}bp}}\selectfont {glyph}}}")
                start += advance
        lines.append(r"\end{picture}")
    return "\n".join([*lines, r"\end{document}", ""])


def positioned_export(route, tree, out, font, column_id):
    from .native_pilot import _sha
    from .procurement import json_bytes

    options, results = {}, []
    if route == "quartz":
        tool, version = quartz_build(Path(tempfile.gettempdir()))
    else:
        tool = latex_command()
        if tool is None:
            raise producers.ProducerError("XeLaTeX or Tectonic is required")
        version = producers._run([tool, "--version"], 30).stdout.splitlines()[0]
    for twin, stem in ((False, "plain"), (True, "proof")):
        plan = positioned(tree, font, column_id, twin=twin)
        pdf = out/f"{stem}.{route}.pdf"
        if route == "quartz":
            source = out/f"{stem}.plan.json"
            source.write_bytes(json_bytes(plan))
            producers._run([str(tool), str(source), str(font), str(pdf)], 30)
            options = {"driver": "CoreGraphics PDFContext; CoreText positioned glyphs"}
        else:
            source = out/f"{stem}.{route}.tex"
            source.write_text(tex_literal(plan, font), encoding="utf-8")
            if Path(tool).name == "tectonic":
                args = [tool, "--only-cached", "--untrusted", "--outdir", str(out), str(source)]
            else:
                args = [tool, "-no-shell-escape", "-halt-on-error", "-interaction=batchmode",
                        f"-output-directory={out}", str(source)]
            producers._run(args, 120)
            options = {"engine": Path(tool).name, "flags": args[1:-1]}
        results.append((pdf, source))
    plain, proof = results
    return plain[0], proof[0], {"producer": route, "version": version, "options": options,
                                "input_sha256": _sha(plain[1]), "proof_input_sha256": _sha(proof[1]),
                                "proof_pdf_sha256": _sha(proof[0]),
                                "outputs": {"pdf": {"path": plain[0].name, "sha256": _sha(plain[0])}}}
