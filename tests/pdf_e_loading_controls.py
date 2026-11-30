"""Mac positive controls using invented assets and native producer imports."""

from itertools import product
import json
from pathlib import Path
import sys
from xml.sax.saxutils import escape

from hdocsyngen import pdf_e, producers
from hdocsyngen.pdf_e_safety import Rejected, inspect_html, inspect_source, quiet_run
from pdf_e_fixtures import ODF, _replace_part, office


RGB = bytes((63, 31, 208))


def _writer_image(source, reference):
    office(source)
    ref = escape(reference, {'"': "&quot;"})
    payload = f'''<text:p><draw:frame draw:name="Canary" text:anchor-type="as-char"
         svg:width="1cm" svg:height="1cm"><draw:image xlink:href="{ref}"
         xlink:type="simple" xlink:show="embed" xlink:actuate="onLoad"/></draw:frame></text:p>'''
    _replace_part(source, "content.xml", lambda xml: xml.replace(
        b"<office:document-content ", (f'<office:document-content xmlns:draw="{ODF}drawing:1.0"'
            ' xmlns:xlink="http://www.w3.org/1999/xlink" ').encode()).replace(
        b"</office:text>", payload.encode() + b"</office:text>"))


def run(root):
    import fitz

    root.mkdir(mode=0o700)
    cases = root / "cases"
    cases.mkdir(mode=0o700)
    results = {}
    profile = pdf_e.LO_PROFILE.replace(b'name="Link" oor:op="fuse"><value>2', b'name="Link" oor:op="fuse"><value>0')
    asset = root/"canary.png"
    fitz.Pixmap(fitz.csRGB, 16, 16, RGB*256, False).save(asset)
    refs = {"absolute": str(asset), "home": "~/" + str(asset.relative_to(Path.home())), "parent": "../canary.png"}
    for chain, kind in product(("libreoffice", "chrome"), refs):
        case = cases/f"{chain}-{kind}.{'odt' if chain == 'libreoffice' else 'html'}"
        name = case.stem
        if chain == "chrome":
            case.write_text(f'<html><p>Invented local loading control</p><img src="{escape(refs[kind])}"></html>')
            check = inspect_html
        else:
            _writer_image(case, refs[kind])
            check = inspect_source
        try:
            check(case)
        except Rejected:
            pass
        else:
            raise AssertionError(f"The screen admitted the invented {name} control")
        out = root / name
        try:
            # Bypass only on these exact, self-authored controls.
            with producers.command_scope(quiet_run):
                if chain == "libreoffice":
                    receipt = producers.lo_convert(case, out, outputs=("pdf",), timeout=20, profile_settings=profile)
                else:
                    receipt = producers.chrome_convert(case, out, timeout=20)
            with fitz.open(out / receipt["outputs"]["pdf"]["path"]) as pdf:
                bitmaps = (fitz.Pixmap(pdf, bitmap[0]) for pg in pdf for bitmap in pg.get_images())
                loaded = any(p.n >= 3 and all(abs(a-b) < 12 for a,b in zip(p.pixel(0,0), RGB)) for p in bitmaps)
            results[name] = "loaded_canary" if loaded else "no_canary_seen"
        except producers.ProducerError:
            results[name] = "export_failed"
    (root / "local-loading-receipt.json").write_bytes(pdf_e.json_bytes(results))
    print(json.dumps(results, sort_keys=True))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
