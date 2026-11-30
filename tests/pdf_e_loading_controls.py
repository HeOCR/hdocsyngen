"""Mac positive controls using invented assets and native producer imports."""

from itertools import product
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from xml.sax.saxutils import escape

from hdocsyngen import pdf_e, producers
from hdocsyngen.pdf_e_safety import Rejected, inspect_html, inspect_source, quiet_run
from pdf_e_fixtures import ODF, _replace_part, _word_body, office


RGB = bytes((63, 31, 208))


def _writer_image(source, reference):
    office(source)
    ref = escape(reference, {'"': "&quot;"})
    if source.suffix == ".docx":
        _word_body(source, f'''<w:p><w:r><w:pict><v:shape xmlns:v="urn:schemas-microsoft-com:vml"
            style="width:18pt;height:18pt"><v:imagedata src="{ref}"/></v:shape></w:pict></w:r></w:p>''')
    else:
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
    with TemporaryDirectory(prefix=".e7-invented-image-", dir=producers.WORD_WORKDIR) as directory:
        word_asset = Path(directory)/"canary.png"
        asset = root/"canary.png"
        for location in (word_asset, asset):
            fitz.Pixmap(fitz.csRGB, 16, 16, RGB*256, False).save(location)
        for chain, kind in product(("word", "libreoffice", "chrome"), ("absolute", "home", "parent")):
            location = word_asset if chain == "word" else asset
            references = {"absolute": str(location), "home": "~/" + str(location.relative_to(Path.home())),
                          "parent": f"../{Path(directory).name}/canary.png" if chain == "word" else "../canary.png"}
            case = cases/f"{chain}-{kind}.{'docx' if chain == 'word' else 'odt' if chain == 'libreoffice' else 'html'}"
            name = case.stem
            check = inspect_source
            if chain == "chrome":
                case.write_text(f'<html><p>Invented local loading control</p><img src="{escape(references[kind])}"></html>')
                check = inspect_html
            else:
                _writer_image(case, references[kind])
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
                    if chain == "word":
                        receipt = producers.word_convert(case, out, outputs=("pdf",), safe_open=True, timeout=12)
                    elif chain == "libreoffice":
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
