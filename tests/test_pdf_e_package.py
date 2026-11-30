from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZipFile

import pytest

from hdocsyngen.pdf_e_safety import Rejected, inspect_source
from pdf_e_fixtures import ODF, REL, WORD, _replace_part, _word_body, office


TYPE_BASE = "application/vnd.openxmlformats-officedocument.wordprocessingml."
CT_NAME = "[Content_Types].xml"
TINY_PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010804000000b51c0c020000"
                         "000b4944415478da63fcff1f0003030200e98f68660000000049454e44ae426082")


def _insert(path, part, ending, value):
    _replace_part(path, part, lambda xml: xml.replace(ending, value.encode() + ending))


def override(path, name, mime):
    _insert(path, CT_NAME, b"</Types>", f'<Override PartName="/{name}" ContentType="{mime}"/>')


@pytest.mark.parametrize("role", ["document", "header"])
@pytest.mark.parametrize("suffix", ["dat", "xml"])
def test_stories_are_bound_by_declaration_and_rels(tmp_path, role, suffix):
    path = tmp_path / "story.docx"
    office(path)
    name = f"word/{role}-actual.{suffix}"
    under = "document" if role == "document" else "hdr"
    ns = WORD.replace("http://", "http&#58;&#47;&#47;")
    field = "INCLUDETEXT" if role == "document" else "INCLUDEPICTURE"
    phrase = f'<w:p><w:fldSimple w:instr="{field} &quot;/invented/canary&quot;"><w:r><w:t>x</w:t></w:r></w:fldSimple></w:p>'
    if role == "document":
        # Leave the original document.xml as the decoy used in eval's probe.
        _replace_part(path, CT_NAME, lambda xml: xml.replace(b'PartName="/word/document.xml"',
                                                            f'PartName="/{name}"'.encode()))
        _replace_part(path, "_rels/.rels", lambda xml: xml.replace(b'Target="word/document.xml"',
                                                                  f'Target="{name}"'.encode()))
        phrase = f"<w:body>{phrase}</w:body>"
        if suffix == "xml":
            with ZipFile(path) as z:
                parts = {n: z.read(n) for n in z.namelist() if n != "word/document.xml"}
            parts["word/_rels/document-actual.xml.rels"] = parts.pop("word/_rels/document.xml.rels")
            with ZipFile(path, "w") as z:
                for n, b in parts.items():
                    z.writestr(n, b)
    else:
        override(path, name, TYPE_BASE + "header+xml")
        _insert(path, "word/_rels/document.xml.rels", b"</Relationships>",
                f'<Relationship Type="{REL}/header" Target="{Path(name).name}" Id="rIdOtherHeader"/>')
    _replace_part(path, name, lambda _: f'<w:{under} xmlns:w="{ns}">{phrase}</w:{under}>'.encode())
    expected = "field_not_allowed" if suffix == "xml" else "part_type_mismatch|unclassified_part"
    with pytest.raises(Rejected, match=expected):
        inspect_source(path)


def test_declared_secondary_story_cannot_resolve_to_a_picture(tmp_path):
    path = tmp_path/"misbound.docx"
    office(path)
    override(path, "word/media/p.png", "image/png")
    _replace_part(path, "word/media/p.png", lambda _: TINY_PNG)
    _insert(path, "word/_rels/document.xml.rels", b"</Relationships>",
            f'<Relationship Id="rIdWrong" Type="{REL}/header" Target="media/p.png"/>')
    with pytest.raises(Rejected, match="relationship_type_mismatch"):
        inspect_source(path)


def test_checked_part_can_be_renamed_within_its_type(tmp_path):
    path = tmp_path/"different-main.docx"
    office(path)
    with ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    parts["word/main.xml"] = parts.pop("word/document.xml")
    parts["word/_rels/main.xml.rels"] = parts.pop("word/_rels/document.xml.rels")
    for name in (CT_NAME, "_rels/.rels"):
        parts[name] = parts[name].replace(b"word/document.xml", b"word/main.xml")
    with ZipFile(path, "w") as z:
        for n, data in parts.items():
            z.writestr(n, data)
    inspect_source(path)


@pytest.mark.parametrize(("kind", "reason"), [
    ("duplicate-override", "duplicate_declaration"), ("duplicate-default", "duplicate_declaration"),
    ("unknown", "unclassified_part"), ("wrong-xml", "part_type_mismatch"),
    ("wrong-binary", "part_magic_mismatch"), ("duplicate-main", "invalid_main_part"),
])
def test_opc_closed_types(tmp_path, kind, reason):
    path = tmp_path/"type.docx"
    office(path)
    if kind == "duplicate-override":
        override(path, "word/document.xml", TYPE_BASE + "document.main+xml")
    elif kind == "duplicate-default":
        _insert(path, CT_NAME, b"</Types>", '<Default Extension="XML" ContentType="application/xml"/>')
    elif kind == "unknown":
        _replace_part(path, "word/undeclared.bin", lambda _: b"nondocument")
    elif kind == "wrong-xml":
        _replace_part(path, "word/header1.xml", lambda _: f'<w:document xmlns:w="{WORD}"/>'.encode())
    elif kind == "wrong-binary":
        override(path, "word/fake.png", "image/png")
        _replace_part(path, "word/fake.png", lambda _: b"not a PNG")
    else:
        _insert(path, "_rels/.rels", b"</Relationships>",
                f'<Relationship Id="rIdAnotherMain" Type="{REL}/officeDocument" Target="word/document.xml"/>')
    with pytest.raises(Rejected, match=reason):
        inspect_source(path)


@pytest.mark.parametrize(("file", "mime", "data", "reason"), [
    ("Pictures/fake.png", "image/png", b"<not-a-picture/>", "part_magic_mismatch"),
    ("Pictures/untyped.png", None, TINY_PNG, "unclassified_part"),
    ("content.dat", "text/xml", b"<not-an-odf-story/>", "unclassified_part"),
    ("Pictures/p.bmp", "image/png", TINY_PNG, "part_type_mismatch"),
])
def test_odf_manifest_binds_every_member(tmp_path, file, mime, data, reason):
    path = tmp_path/"odf.odt"
    office(path)
    _replace_part(path, file, lambda _: data)
    if mime:
        _insert(path, "META-INF/manifest.xml", b"</manifest:manifest>",
                f'<manifest:file-entry manifest:full-path="{file}" manifest:media-type="{mime}"/>')
    with pytest.raises(Rejected, match=reason):
        inspect_source(path)


def test_duplicate_odf_manifest_entry(tmp_path):
    path = tmp_path/"odf.odt"
    office(path)
    _insert(path, "META-INF/manifest.xml", b"</manifest:manifest>",
            '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>')
    with pytest.raises(Rejected, match="duplicate_declaration"):
        inspect_source(path)


@pytest.mark.parametrize("value", ["/invented/canary.png", "~/canary.png", "../canary.png",
                                  "canary.png", "%2fInvented%2fcanary.png"])
def test_vml_path_outside_relationship(tmp_path, value):
    path = tmp_path/"vml.docx"
    office(path)
    _word_body(path, f'<w:p><w:r><w:pict><v:shape xmlns:v="urn:schemas-microsoft-com:vml">'
                    f'<v:imagedata src="{escape(value)}"/></v:shape></w:pict></w:r></w:p>')
    with pytest.raises(Rejected, match="invalid_loading_reference"):
        inspect_source(path)


@pytest.mark.parametrize("value", ["/invented/canary.txt", "~/canary.txt", "../canary.txt"])
def test_local_in_other_attributes_or_allowlisted_field_argument(tmp_path, value):
    path = tmp_path/"local.docx"
    office(path)
    _word_body(path, f'<w:p><w:fldSimple w:instr="REF &quot;{value}&quot;"/></w:p>')
    with pytest.raises(Rejected, match="local_path"):
        inspect_source(path)
    office(path)
    _word_body(path, f'<w:p><w:tag w:val="{value}"/></w:p>')
    with pytest.raises(Rejected, match="local_path"):
        inspect_source(path)


def test_an_ambiguous_field_attribute_is_not_treated_as_an_internal_field(tmp_path):
    path = tmp_path/"ambiguous.docx"
    office(path)
    _word_body(path, '<w:p><w:fldSimple xmlns:f="urn:invented" w:instr="INCLUDETEXT &quot;/invented/canary&quot;" '
                    'f:instr="REF Invented"/></w:p>')
    with pytest.raises(Rejected, match="ambiguous_attributes"):
        inspect_source(path)


def test_direct_relationship_image_and_manifest_image_pass(tmp_path):
    docx = tmp_path/"image.docx"
    office(docx)
    override(docx, "word/media/p.png", "image/png")
    _replace_part(docx, "word/media/p.png", lambda _: TINY_PNG)
    _insert(docx, "word/_rels/document.xml.rels", b"</Relationships>",
            f'<Relationship Id="rIdSafeImage" Type="{REL}/image" Target="media/p.png"/>')
    _word_body(docx, f'<w:p><v:imagedata xmlns:v="urn:schemas-microsoft-com:vml" xmlns:r="{REL}" r:id="rIdSafeImage"/></w:p>')
    inspect_source(docx)
    odt = tmp_path/"image.odt"
    office(odt)
    _insert(odt, "META-INF/manifest.xml", b"</manifest:manifest>",
            '<manifest:file-entry manifest:full-path="Pictures/p.png" manifest:media-type="image/png"/>')
    _replace_part(odt, "Pictures/p.png", lambda _: TINY_PNG)
    _insert(odt, "content.xml", b"</office:text>",
            f'<text:p><draw:image xmlns:draw="{ODF}drawing:1.0" xmlns:xlink="http://www.w3.org/1999/xlink" '
            'xlink:href="Pictures/p.png"/></text:p>')
    inspect_source(odt)
