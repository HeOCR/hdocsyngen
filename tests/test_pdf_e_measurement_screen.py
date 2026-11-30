"""Invented DOCX units for the proposed measurement-only screen."""

from hashlib import sha256
from xml.etree.ElementTree import Element
from zipfile import ZipFile

import pytest

from hdocsyngen import pdf_e_measurement_screen as measurement, pdf_e_safety
from pdf_e_fixtures import REL, _replace_part, _word_body, office


def _content_type(path, extension, mime):
    entry = f'<Default Extension="{extension}" ContentType="{mime}"/>'.encode()
    _replace_part(path, "[Content_Types].xml", lambda xml: xml.replace(b"</Types>", entry + b"</Types>"))


def _relationship(path, role, target, ident, *, external=False):
    mode = ' TargetMode="External"' if external else ""
    row = f'<Relationship Id="{ident}" Type="{REL}/{role}" Target="{target}"{mode}/>'.encode()
    _replace_part(path, "word/_rels/document.xml.rels", lambda xml: xml.replace(
        b"</Relationships>", row + b"</Relationships>"))


def test_keeps_passive_links_unused_addresses_and_typed_unknown_parts(tmp_path):
    path = tmp_path / "invented.docx"
    office(path, "template", "https://example.com/invented.dotx")
    _content_type(path, "blob", "application/x-invented")
    _replace_part(path, "custom/unknown.blob", lambda _: b"invented auxiliary bytes")
    _relationship(path, "hyperlink", "https://example.com/invented", "rIdLink", external=True)
    _word_body(path, f'<w:p><w:hyperlink xmlns:r="{REL}" r:id="rIdLink">'
                     '<w:r><w:t>https://example.com/inert.png</w:t></w:r></w:hyperlink></w:p>')
    payload = path.read_bytes()
    measurement.screen_docx(payload)
    assert sha256(path.read_bytes()).digest() == sha256(payload).digest()
    with pytest.raises(pdf_e_safety.Rejected):
        pdf_e_safety.inspect_source(path)


@pytest.mark.parametrize("role", ["styles", "frame", "subDocument", "aFChunk", "madeUpKind", "image"])
@pytest.mark.parametrize("referenced", [True, False])
def test_blocks_every_nonpassive_external_relationship(tmp_path, role, referenced):
    path = tmp_path / "invented.docx"
    office(path)
    _relationship(path, role, "https://example.com/invented", "rIdOutside", external=True)
    if referenced:
        _word_body(path, f'<w:p xmlns:r="{REL}" r:id="rIdOutside"/>')
    with pytest.raises(measurement.ScreenDrop, match="^outside_visible_content$"):
        measurement.screen_docx(path.read_bytes())


def test_external_allowlist_matches_the_full_uri(tmp_path):
    path = tmp_path / "invented.docx"
    office(path)
    _relationship(path, "hyperlink", "https://example.com/invented", "rIdOutside", external=True)
    _replace_part(path, "word/_rels/document.xml.rels", lambda xml: xml.replace(
        f'{REL}/hyperlink'.encode(), b'https://example.com/relationship/hyperlink'))
    with pytest.raises(measurement.ScreenDrop, match="^outside_visible_content$"):
        measurement.screen_docx(path.read_bytes())


@pytest.mark.parametrize("role, namespace, element, attribute, allowed", [
    ("hyperlink", "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}", "hyperlink", "id", True),
    ("hyperlink", "{http://schemas.openxmlformats.org/drawingml/2006/main}", "hlinkClick", "id", True),
    ("hyperlink", "{urn:example:inert}", "hyperlink", "id", False),
    ("hyperlink", "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}", "p", "id", False),
    ("hyperlink", "{urn:schemas-microsoft-com:vml}", "imagedata", "id", False),
    ("hyperlink", "{urn:schemas-microsoft-com:office:office}", "OLEObject", "id", False),
    ("hyperlink", "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}", "hyperlink", "embed", False),
    ("attachedtemplate", "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}", "attachedTemplate", "id", True),
    ("attachedtemplate", "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}", "hyperlink", "id", False),
    ("hyperlink", "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}", "attachedTemplate", "id", False),
])
def test_external_references_must_match_element_and_attribute(role, namespace, element, attribute, allowed):
    node = Element(namespace + element, {f"{{{REL}}}{attribute}": "invented-id"})
    relationships = {"invented-id": measurement._Relationship(role, "", external=True)}
    if allowed:
        measurement._passive_references(node, relationships)
    else:
        with pytest.raises(measurement.ScreenDrop, match="^outside_visible_content$"):
            measurement._passive_references(node, relationships)


def test_document_screen_checks_external_reference_usage(tmp_path):
    path = tmp_path / "invented.docx"
    office(path)
    _relationship(path, "hyperlink", "#invented", "rIdLink", external=True)
    _word_body(path, f'<w:p xmlns:r="{REL}" r:id="rIdLink"/>')
    with pytest.raises(measurement.ScreenDrop, match="^outside_visible_content$"):
        measurement.screen_docx(path.read_bytes())


def test_every_unexpected_error_has_a_fixed_message(tmp_path, monkeypatch):
    path = tmp_path / "invented.docx"
    office(path)

    def fail(*_):
        raise RuntimeError("invented content in a downstream exception")

    monkeypatch.setattr(measurement, "_visible", fail)
    with pytest.raises(measurement.ScreenDrop, match="^malformed_package$") as failure:
        measurement.screen_docx(path.read_bytes())
    assert failure.value.__suppress_context__


@pytest.mark.parametrize("kind,reason", [("image", "outside_visible_content"), ("field", "outside_field"),
                                          ("macro", "macros_or_activex")])
def test_drops_invented_visible_dependencies_or_macros(tmp_path, kind, reason):
    path = tmp_path / "invented.docx"
    office(path, kind)
    with pytest.raises(measurement.ScreenDrop, match=f"^{reason}$"):
        measurement.screen_docx(path.read_bytes())


@pytest.mark.parametrize("layout", ["altChunk", "subDoc"])
def test_drops_imported_story_parts(tmp_path, layout):
    path = tmp_path / "invented.docx"
    office(path)
    _word_body(path, f'<w:{layout} xmlns:r="{REL}" r:id="rIdImported"/>')
    with pytest.raises(measurement.ScreenDrop, match="^outside_visible_content$"):
        measurement.screen_docx(path.read_bytes())


@pytest.mark.parametrize("instruction,valid", [("REF invented", True), ("DATE", False), ("DDEAUTO app topic", False)])
def test_internal_fields_and_no_unproven_clock_exemption(tmp_path, instruction, valid):
    path = tmp_path / "invented.docx"
    office(path)
    _word_body(path, f'<w:p><w:fldSimple w:instr="{instruction}"><w:r><w:t>Invented result</w:t></w:r>'
                     '</w:fldSimple></w:p>')
    if valid:
        measurement.screen_docx(path.read_bytes())
    else:
        with pytest.raises(measurement.ScreenDrop, match="^outside_field$"):
            measurement.screen_docx(path.read_bytes())


def test_template_style_update_and_unproved_link_with_embedded_copy_are_held(tmp_path):
    path = tmp_path / "invented.docx"
    office(path, "template", "https://example.com/invented.dotx")
    _replace_part(path, "word/settings.xml", lambda xml: xml.replace(b"</w:settings>", b"<w:linkStyles/></w:settings>"))
    with pytest.raises(measurement.ScreenDrop, match="^outside_visible_content$"):
        measurement.screen_docx(path.read_bytes())

    office(path)
    _content_type(path, "png", "image/png")
    _replace_part(path, "word/media/copy.png", lambda _: b"invented embedded image bytes")
    _relationship(path, "image", "media/copy.png", "rIdEmbed")
    _relationship(path, "image", "https://example.com/invented.png", "rIdLink", external=True)
    _word_body(path, f'<w:p><w:r><w:drawing><a:blip xmlns:r="{REL}" '
                     'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                     'r:embed="rIdEmbed" r:link="rIdLink"/></w:drawing></w:r></w:p>')
    with pytest.raises(measurement.ScreenDrop, match="^outside_visible_content$"):
        measurement.screen_docx(path.read_bytes())


def test_detects_visible_dependency_in_header_with_unusual_part_name(tmp_path):
    path = tmp_path / "invented.docx"
    office(path)
    namespace = measurement.WORD_NS[0]
    types = b'<Override PartName="/word/odd.dat" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
    _replace_part(path, "[Content_Types].xml", lambda xml: xml.replace(b"</Types>", types + b"</Types>"))
    _replace_part(path, "word/odd.dat", lambda _: (
        f'<w:hdr xmlns:w="{namespace}"><w:p><w:fldSimple w:instr="INCLUDETEXT &quot;invented&quot;"/>'
        '</w:p></w:hdr>').encode())
    _relationship(path, "header", "odd.dat", "rIdHeader")
    with pytest.raises(measurement.ScreenDrop, match="^outside_field$"):
        measurement.screen_docx(path.read_bytes())


def test_malformed_encrypted_and_outer_expanded_bounds(tmp_path, monkeypatch):
    path = tmp_path / "invented.docx"
    office(path)
    payload = path.read_bytes()
    for malformed in (b"invented noncontainer", payload[:-20]):
        with pytest.raises(measurement.ScreenDrop, match="^malformed_package$"):
            measurement.screen_docx(malformed)
    with pytest.raises(measurement.ScreenDrop, match="^encrypted_or_legacy_package$"):
        measurement.screen_docx(measurement.CFB + b"invented encrypted envelope")
    monkeypatch.setattr(measurement, "MAX_SOURCE", len(payload) - 1)
    with pytest.raises(measurement.ScreenDrop, match="^oversize$"):
        measurement.screen_docx(payload)
    monkeypatch.setattr(measurement, "MAX_SOURCE", len(payload))
    with ZipFile(path) as archive:
        size = sum(info.file_size for info in archive.infolist())
    monkeypatch.setattr(measurement, "MAX_EXPANDED", size - 1)
    with pytest.raises(measurement.ScreenDrop, match="^oversize$"):
        measurement.screen_docx(payload)


def test_odt_canary_is_outside_the_docx_measurement_lane(tmp_path):
    path = tmp_path / "invented.odt"
    office(path)
    with pytest.raises(measurement.ScreenDrop, match="^malformed_package$"):
        measurement.screen_docx(path.read_bytes())
