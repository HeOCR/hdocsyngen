"""Invented Office packages for local PDF-D E smoke and fetch-preflight tests."""

from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from hdocsyngen.tree import Document, Meta, Paragraph, Run
from hdocsyngen.writers import docx


TEXT = ("המסמך המודפס משמש להדגמה בלבד.",
        "בדיקה חזותית לתוויות ממוספרות ותאים מסודרים.",
        "הדוגמה המלאכותית שומרת כותרות ומרווחים. פריט 1205.")
WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
ODF = "urn:oasis:names:tc:opendocument:xmlns:"
URL = "http://example.com/hdoc-fixture"
ODT_MIMETYPE = "application/vnd.oasis.opendocument.text"


def office(path: Path, fault=None, url=URL):
    if path.suffix == ".odt":
        content = f'''<office:document-content xmlns:office="{ODF}office:1.0" xmlns:text="{ODF}text:1.0"
            xmlns:style="{ODF}style:1.0" xmlns:fo="{ODF}xsl-fo-compatible:1.0"
            xmlns:svg="{ODF}svg-compatible:1.0" office:version="1.3">
            <office:font-face-decls><style:font-face style:name="Heebo" svg:font-family="Heebo"/></office:font-face-decls>
            <office:automatic-styles><style:style style:name="RTL" style:family="paragraph">
            <style:paragraph-properties style:writing-mode="rl-tb" fo:text-align="end"/>
            <style:text-properties style:font-name="Heebo" style:font-name-complex="Heebo" fo:font-size="12pt"/>
            </style:style></office:automatic-styles><office:body><office:text>
            {"".join(f'<text:p text:style-name="RTL">{escape(s)}</text:p>' for s in TEXT)}
            </office:text></office:body></office:document-content>'''
        manifest = f'''<manifest:manifest xmlns:manifest="{ODF}manifest:1.0" manifest:version="1.3">
            <manifest:file-entry manifest:full-path="/" manifest:media-type="{ODT_MIMETYPE}"/>
            <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
            <manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>
            </manifest:manifest>'''
        with ZipFile(path, "w", compression=ZIP_DEFLATED) as z:
            z.writestr("mimetype", ODT_MIMETYPE, compress_type=ZIP_STORED)
            z.writestr("content.xml", content)
            z.writestr("styles.xml", f'<office:document-styles xmlns:office="{ODF}office:1.0" office:version="1.3"><office:styles/></office:document-styles>')
            z.writestr("META-INF/manifest.xml", manifest)
        return
    tree = Document(doc_id="e-invented", meta=Meta(template="pdf-d-e-invented", look="plain", seed=7, font="Heebo"),
                    body=[Paragraph(f"p{i}", [Run(s)]) for i, s in enumerate(TEXT, 1)])
    path.write_bytes(docx.write(tree))
    if not fault:
        return
    with ZipFile(path) as z:
        parts = {name: z.read(name) for name in z.namelist()}
    if fault == "template":
        parts["word/settings.xml"] = parts["word/settings.xml"].replace(
            b"</w:settings>", f'<w:attachedTemplate xmlns:r="{REL}" r:id="rIdFetch"/></w:settings>'.encode())
        parts["word/_rels/settings.xml.rels"] = (
            f'<Relationships xmlns="{PKG}"><Relationship Id="rIdFetch" Type="{REL}/attachedTemplate"'
            f' TargetMode="External" Target="{escape(url)}"/></Relationships>').encode()
    if fault == "image":
        parts["word/_rels/document.xml.rels"] = parts["word/_rels/document.xml.rels"].replace(
            b"</Relationships>", (f'<Relationship Id="rIdFetch" Type="{REL}/image" TargetMode="External"'
                                    f' Target="{escape(url)}"/></Relationships>').encode())
        payload = f'''<w:p><w:r><w:pict><v:shape xmlns:v="urn:schemas-microsoft-com:vml">
                    <v:imagedata xmlns:r="{REL}" r:id="rIdFetch"/></v:shape></w:pict></w:r></w:p>'''
        parts["word/document.xml"] = parts["word/document.xml"].replace(
            b"<w:sectPr>", payload.encode() + b"<w:sectPr>")
    if fault == "field":
        payload = f'''<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>
            <w:r><w:instrText>INCLUDE</w:instrText></w:r><w:r><w:instrText>PICTURE "{escape(url)}"</w:instrText></w:r>
            <w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'''
        parts["word/document.xml"] = parts["word/document.xml"].replace(
            b"<w:sectPr>", payload.encode() + b"<w:sectPr>")
    if fault == "macro":
        parts["word/vbaProject.bin"] = b"inert test sentinel"
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)


def fixture_set(root):
    from hdocsyngen.pdf_e import INPUT_SCHEMA, digest, json_bytes

    root.mkdir(mode=0o700)
    names = ("plain.docx", "plain.odt", "template.docx", "image.docx", "field.docx", "macro.docx")
    rows = []
    for name in names:
        path = root/name
        office(path, None if path.stem == "plain" else path.stem)
        rows.append({"id": name.replace(".", "-"), "file": name, "sha256": digest(path)})
    listing = root/"selection.json"
    listing.write_bytes(json_bytes({"schema": INPUT_SCHEMA, "scope": "synthetic", "seed": 7, "documents": rows}))
    print(f"fixtures={len(rows)} list_sha256={digest(listing)}")


if __name__ == "__main__":
    import sys

    fixture_set(Path(sys.argv[1]))


def _replace_part(path, name, action):
    with ZipFile(path) as source:
        parts = {name: source.read(name) for name in source.namelist()}
    parts[name] = action(parts.get(name, b""))
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as result:
        for name, data in parts.items():
            result.writestr(name, data, compress_type=ZIP_STORED if name == "mimetype" else ZIP_DEFLATED)


def _word_body(path, payload):
    _replace_part(path, "word/document.xml", lambda xml: xml.replace(b"<w:sectPr>", payload.encode() + b"<w:sectPr>"))


def canary_set(root, url, local_uri, local_image=None):
    from hdocsyngen.pdf_e import POOL_SCHEMA, digest, json_bytes

    root.mkdir(mode=0o700)
    for ext in ("docx", "odt"):
        office(root/f"plain.{ext}")
    for fault in ("template", "image", "field", "macro"):
        office(root/f"{fault}.docx", fault, url + "/" + fault)
    if local_image:
        office(root/"local-image.docx", "image", local_image)
    for kind in ("nested", "local-file", "altchunk", "embed", "activex", "stray-web", "stray-file",
                 "stray-unc", "odt-image", "odt-linked-section", "odt-script", "odt-field"):
        source = root / (kind + (".odt" if kind.startswith("odt-") else ".docx"))
        office(source)
        if kind == "nested":
            _word_body(source, f'''<w:p><w:fldSimple w:instr="REF Invented">
              <w:fldSimple w:instr='INCLUDETEXT "{url}/nested"'><w:r><w:t>fallback</w:t></w:r></w:fldSimple>
              </w:fldSimple></w:p>''')
        elif kind == "local-file":
            _word_body(source, f'''<w:p><w:fldSimple w:instr='INCLUDETEXT "{local_uri}"'>
              <w:r><w:t>cached-invented</w:t></w:r></w:fldSimple></w:p>''')
        elif kind == "altchunk":
            _word_body(source, '<w:altChunk xmlns:r="' + REL + '" r:id="rIdChunk"/>')
            _replace_part(source, "word/afchunk.html",
                          lambda _: f'<img src="{url}/altchunk">'.encode())
            _replace_part(source, "word/_rels/document.xml.rels", lambda xml: xml.replace(
                b"</Relationships>", f'<Relationship Id="rIdChunk" Type="{REL}/aFChunk" Target="afchunk.html"/></Relationships>'.encode()))
        elif kind in {"embed", "activex"}:
            part = "word/embeddings/demo.bin" if kind == "embed" else "word/activeX/demo.bin"
            _replace_part(source, part, lambda _: (url + "/" + kind).encode())
        elif kind.startswith("stray"):
            value = {"stray-web": url + "/stray", "stray-file": local_uri, "stray-unc": r"\\127.0.0.1\canary\draft"}[kind]
            _word_body(source, f"<w:p><w:r><w:t>{escape(value)}</w:t></w:r></w:p>")
        else:
            payloads = {
                "odt-image": f'''<text:p><draw:frame draw:name="Canary" text:anchor-type="as-char" svg:width="1cm" svg:height="1cm">
                  <draw:image xlink:href="{url}/odt-image.png" xlink:type="simple" xlink:show="embed" xlink:actuate="onLoad"/>
                  </draw:frame></text:p>''',
                "odt-linked-section": f'''<text:section text:name="Linked"><text:section-source xlink:href="{url}/odt-section.odt"/>
                  <text:p>invented fallback</text:p></text:section>''',
                "odt-script": "<office:scripts/>",
                "odt-field": "<text:p><text:database-display>invented</text:database-display></text:p>",
            }
            _replace_part(source, "content.xml", lambda xml: xml.replace(
                b'<office:document-content ', (f'<office:document-content xmlns:draw="{ODF}drawing:1.0"'
                ' xmlns:xlink="http://www.w3.org/1999/xlink" ').encode()).replace(
                b"</office:text>", payloads[kind].encode() + b"</office:text>"))
    members = [{"id": p.name.replace(".", "-"), "file": p.name, "sha256": digest(p)} for p in sorted(root.iterdir())]
    listing = root/"pool.json"
    listing.write_bytes(json_bytes({"schema": POOL_SCHEMA, "scope": "synthetic", "documents": members}))
    return listing
