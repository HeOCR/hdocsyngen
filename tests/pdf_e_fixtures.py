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
            </manifest:manifest>'''
        with ZipFile(path, "w", compression=ZIP_DEFLATED) as z:
            z.writestr("mimetype", ODT_MIMETYPE, compress_type=ZIP_STORED)
            z.writestr("content.xml", content)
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
