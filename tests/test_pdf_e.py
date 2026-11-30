from collections import Counter
from pathlib import Path
from types import SimpleNamespace
import json

import pytest

from hdocsyngen import pdf_e, pdf_e_export, pdf_e_runtime, pdf_e_safety, producers
from pdf_e_fixtures import REL, _word_body, _replace_part, canary_set, office


@pytest.mark.parametrize("extension", ["docx", "odt"])
def test_clean_package(tmp_path, extension):
    source = tmp_path / f"clean.{extension}"
    office(source)
    pdf_e_safety.inspect_source(source)


def _ledger(tmp_path):
    pool = canary_set(tmp_path / "pool", "http://127.0.0.1:9231", "file:///made-up-canary.txt")
    out = tmp_path / "screen.json"
    raw = {p.name: p.read_bytes() for p in pool.parent.iterdir()}
    pdf_e.screen(pool, pdf_e.digest(pool), pool.parent, out)
    assert raw == {p.name: p.read_bytes() for p in pool.parent.iterdir()}
    return pool, out, json.loads(out.read_bytes())


def test_canaries_drop_before_seeded_selection(tmp_path, capsys):
    _, _, ledger = _ledger(tmp_path)
    assert {row["file"] for row in ledger["kept"]} == {"plain.docx", "plain.odt"}
    expected = {
        "template.docx": "fetch_template", "image.docx": "fetch_image", "field.docx": "field_not_allowed",
        "macro.docx": "active_content", "nested.docx": "field_not_allowed", "local-file.docx": "field_not_allowed",
        "altchunk.docx": "unclassified_part", "embed.docx": "active_content", "activex.docx": "active_content",
        "stray-web.docx": "stray_address", "stray-file.docx": "stray_address", "stray-unc.docx": "stray_address",
        "odt-image.odt": "fetch_image", "odt-linked-section.odt": "active_content",
        "odt-script.odt": "active_content", "odt-field.odt": "field_not_allowed",
    }
    assert {r["file"]: r["reason"] for r in ledger["dropped"]} == expected
    assert json.loads(capsys.readouterr().out)["eligible"] == 2


def test_split_internal_and_nested_fields(tmp_path):
    source = tmp_path / "source.docx"
    office(source)
    _word_body(source, """<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>
      <w:r><w:instrText>PA</w:instrText></w:r><w:r><w:instrText>GE</w:instrText></w:r>
      <w:r><w:fldChar w:fldCharType="separate"/></w:r>
      <w:fldSimple w:instr="REF invented"><w:r><w:t>42</w:t></w:r></w:fldSimple>
      <w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>""")
    pdf_e_safety.inspect_source(source)


def test_ordinary_hyperlink_and_embedded_stray_address(tmp_path):
    source = tmp_path / "source.docx"
    office(source)
    url = "https://example.com/invented"
    _replace_part(source, "word/_rels/document.xml.rels", lambda xml: xml.replace(
        b"</Relationships>", f'<Relationship Id="rIdSafe" Type="{REL}/hyperlink" Target="{url}" TargetMode="External"/></Relationships>'.encode()))
    _word_body(source, f'''<w:p><w:hyperlink xmlns:r="{REL}" r:id="rIdSafe">
       <w:r><w:t>{url}</w:t></w:r></w:hyperlink></w:p>''')
    pdf_e_safety.inspect_source(source)
    _word_body(source, '<w:p><w:r><w:t>ht</w:t></w:r><w:r><w:t>tps://example.com/unused</w:t></w:r></w:p>')
    with pytest.raises(pdf_e_safety.Rejected, match="stray_address"):
        pdf_e_safety.inspect_source(source)


def test_svg_with_an_active_event_is_excluded(tmp_path):
    source = tmp_path / "source.docx"
    office(source)
    _replace_part(source, "[Content_Types].xml", lambda xml: xml.replace(
        b"</Types>", b'<Default Extension="svg" ContentType="image/svg+xml"/></Types>'))
    _replace_part(source, "word/media/fixture.svg", lambda _:
                  b'<svg xmlns="http://www.w3.org/2000/svg" onload="fixture()"><rect/></svg>')
    with pytest.raises(pdf_e_safety.Rejected, match="active_content"):
        pdf_e_safety.inspect_source(source)


@pytest.mark.parametrize("html", [
    '<meta http-equiv="refresh" content="0;url=https://example.com">',
    '<img src="https://example.com/a.png">', '<img src="../invented.png">',
    '<style>p { background: url(https://example.com/t.png); }</style>',
    '<script>fetch("http://127.0.0.1/file")</script>',
    '<a href="https://example.com/invented">ordinary source hyperlink</a>',
    '<p>http://example.com/invented</p>',
])
def test_browser_intermediate_rejects_active_markup(tmp_path, html):
    page = tmp_path / "main.html"
    page.write_text(html, encoding="utf-8")
    with pytest.raises(pdf_e_safety.Rejected, match="fetch_html"):
        pdf_e_safety.inspect_html(page)


def test_chrome_network_profile_keeps_native_sandbox(tmp_path, monkeypatch):
    seen = []
    def chrome(source, out, *, network_flags):
        seen.extend(network_flags)
        return {}
    monkeypatch.setattr(producers, "chrome_convert", chrome)
    assert pdf_e_runtime.chrome_print(tmp_path/"input.html", tmp_path)["network"]["native_sandbox"]
    assert "--proxy-bypass-list=<-loopback>" in seen
    assert any(flag.startswith("--proxy-server=http://127.0.0.1:") for flag in seen)
    assert not any("no-sandbox" in opt for opt in seen + list(producers.CHROME_FLAGS))


def test_coverage_threshold_and_pinned_adapter_contract(tmp_path, monkeypatch):
    state = {"eligible_words": 5, "matched_words": 3, "method": "verification_ocr", "substituted_fonts": []}
    monkeypatch.setattr(pdf_e, "quiet_run", lambda *_: SimpleNamespace(stdout=json.dumps(state)))
    source, pdf = tmp_path/"source.docx", tmp_path/"source.pdf"
    assert pdf_e._coverage(tmp_path/"adapter", source, pdf)["matched_words"] == 3
    state["matched_words"] = 2
    with pytest.raises(pdf_e_safety.Rejected, match="low_word_coverage"):
        pdf_e._coverage(tmp_path/"adapter", source, pdf)


def _selection(tmp_path):
    pool, screened, ledger = _ledger(tmp_path)
    return pool.parent, screened, ledger, {"schema": pdf_e.INPUT_SCHEMA, "scope": "synthetic", "seed": 7,
             "screen_sha256": pdf_e.digest(screened), "documents": [ledger["kept"][1]]}


def test_chosen_list_cannot_use_a_screened_drop(tmp_path):
    sources, screened, ledger, selection = _selection(tmp_path)
    selection["documents"] = ledger["dropped"][:1]
    with pytest.raises(ValueError, match="did not pass"):
        list(pdf_e.inputs(selection, sources, "synthetic", ledger, pdf_e.digest(screened), ["browser"]))


def _export_pin(optional=False, scope="synthetic"):
    chains = dict(pdf_e_export.REQUIRED)
    if optional:
        chains[pdf_e_export.OPTIONAL] = pdf_e_export.OPTIONAL_NAME
    return {"schema": pdf_e_export.PIN_SCHEMA, "scope": scope, "chains": chains, "versions": {},
            "page_count_chain": "libreoffice", "verification": {"pymupdf": "invented"}}


def _run_fixture(tmp_path, monkeypatch, *, optional=False, scope="synthetic"):
    sources, screened, _, selection = _selection(tmp_path)
    spec = _export_pin(optional, scope)
    pin, listing = tmp_path/"pin.json", tmp_path/"selection.json"
    pin.write_text(json.dumps(spec))
    listing.write_text(json.dumps(selection))
    monkeypatch.setattr(pdf_e_export, "snapshot", lambda *_: spec)
    monkeypatch.setattr(pdf_e_export, "LibreOfficeSandbox", lambda _: None)
    return (listing, pdf_e.digest(listing), pin, pdf_e.digest(pin), sources, tmp_path/"adapter",
            tmp_path/"output", screened, pdf_e.digest(screened))


@pytest.mark.parametrize(("optional", "failure", "kept", "pages", "optional_passes"), [
    (False, None, 1, 2, None),
    (False, "libreoffice", 0, 0, None),
    (False, "browser", 0, 0, None),
    (True, "pandoc_latex", 1, 2, 0),
    (True, None, 1, 2, 1),
    (True, "browser", 0, 0, 0),
])
def test_two_required_chains_and_native_page_count(tmp_path, monkeypatch, optional, failure, kept, pages, optional_passes):
    args = _run_fixture(tmp_path, monkeypatch, optional=optional)
    attempted = Counter()
    page_counts = {"libreoffice": 2, "browser": 4, "pandoc_latex": 6}

    def exporter(chain, local, where, *_args):
        attempted[chain] += 1
        if chain == failure:
            raise producers.ProducerError("private diagnostic")
        saved = where/"p.pdf"
        saved.write_bytes(b"test")
        return {"outputs":{"pdf":{"path":"p.pdf", "sha256":pdf_e.digest(saved)}}}, []

    monkeypatch.setattr(pdf_e_export, "_export", exporter)
    monkeypatch.setattr(pdf_e, "_pdf_check", lambda pdf: (page_counts[pdf.parent.name], ["Heebo"]))
    monkeypatch.setattr(pdf_e, "_coverage", lambda *_: {"method":"text_layer"})
    pdf_e_export.run(*args)
    summary = json.loads((args[6]/"manifest.json").read_text())["summary"]
    expected = {"libreoffice": 1, "browser": 1}
    if optional:
        expected["pandoc_latex"] = 1
        assert summary["optional"]["passed_on_admitted"] == optional_passes
    else:
        assert "optional" not in summary
    assert attempted == expected
    assert summary["kept"] == kept and summary["pages"] == pages
    assert summary["page_count_chain"] == "libreoffice"
    assert summary["disclosure"] == "Word is not among our export chains. Both required chains use LibreOffice to read the source file."


def test_word_go_cannot_be_added_to_amendment8_selection(tmp_path, monkeypatch):
    args = list(_run_fixture(tmp_path, monkeypatch))
    selection = json.loads(args[0].read_text())
    selection["word_go"] = "invented approval"
    args[0].write_text(json.dumps(selection))
    args[1] = pdf_e.digest(args[0])
    monkeypatch.setattr(pdf_e, "_members", lambda *_: pytest.fail("read a selected member"))
    with pytest.raises(ValueError, match="Word is outside"):
        pdf_e_export.run(*args)
    with pytest.raises(pdf_e_safety.IsolationError, match="Word is outside"):
        pdf_e_runtime.word_print(None, None, published=True)


def test_published_run_checks_canary_before_reading_a_selection(tmp_path, monkeypatch):
    args = list(_run_fixture(tmp_path, monkeypatch, scope="published"))
    args[0] = tmp_path/"selection-must-not-be-read.json"
    with pytest.raises(pdf_e_safety.IsolationError, match="canary receipt"):
        pdf_e_export.run(*args)


def test_canary_matches_chain_identity_and_included_optional_lane(tmp_path):
    pin = _export_pin(True, "published")
    report = {"schema": pdf_e_export.CANARY_SCHEMA, "scope": "synthetic",
              "chain_identity": pdf_e_export.chain_identity(pin), "accepted": 2, "negative_pdf_checks": 4,
              "accepted_listener_hits": 0, "accepted_local_marker_hits": 0, "page_count_chain": "libreoffice",
              "chrome_proxy_denial": True, "positive": {"browser_remote": True, "libreoffice_remote": True},
              "optional_passed_on_admitted": 2}
    path = tmp_path/"canary.json"
    path.write_text(json.dumps(report))
    pdf_e_export._require_canary(path, pdf_e.digest(path), pin)
    report["optional_passed_on_admitted"] = 1
    path.write_text(json.dumps(report))
    with pytest.raises(pdf_e_safety.IsolationError, match="pinned export chains"):
        pdf_e_export._require_canary(path, pdf_e.digest(path), pin)


def test_published_screen_requires_exact_eval_acceptance_before_members(tmp_path, monkeypatch):
    spec = tmp_path/"pool.json"
    spec.write_text(json.dumps({"schema": pdf_e.POOL_SCHEMA, "scope": "published", "documents": []}))
    monkeypatch.setattr(pdf_e, "_members", lambda *_: pytest.fail("screen reached published members"))
    with pytest.raises(ValueError, match="acceptance of this exact screen"):
        pdf_e.screen(spec, pdf_e.digest(spec), tmp_path, tmp_path/"screen.json")
