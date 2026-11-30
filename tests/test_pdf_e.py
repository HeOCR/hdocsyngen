from collections import Counter
from pathlib import Path
from types import SimpleNamespace
import json

import pytest

from hdocsyngen import pdf_e, pdf_e_runtime, pdf_e_safety, producers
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


def test_word_go_precedes_reading_members_and_other_chains_can_proceed(tmp_path, monkeypatch):
    sources, screened, ledger, selection = _selection(tmp_path)
    selection.update(scope="published", lead_go="lead", eval_acceptance="eval")
    ledger.update(scope="published", screen_acceptance={"record": "invented-eval", "recipe_sha256": ledger["recipe_sha256"]})
    monkeypatch.setattr(pdf_e, "_members", lambda *_: pytest.fail("opened a source"))
    with pytest.raises(pdf_e_safety.IsolationError, match="explicit Word GO"):
        list(pdf_e.inputs(selection, sources, "published", ledger, pdf_e.digest(screened), ["word"]))
    monkeypatch.setattr(pdf_e, "_members", lambda *_: iter(()))
    assert list(pdf_e.inputs(selection, sources, "published", ledger, pdf_e.digest(screened), ["browser"])) == []


def test_chosen_list_cannot_use_a_screened_drop(tmp_path):
    sources, screened, ledger, selection = _selection(tmp_path)
    selection["documents"] = ledger["dropped"][:1]
    with pytest.raises(ValueError, match="did not pass"):
        list(pdf_e.inputs(selection, sources, "synthetic", ledger, pdf_e.digest(screened), ["browser"]))


@pytest.mark.parametrize("blocked_fetch", [False, True])
def test_batch_drops_on_one_failed_chain(tmp_path, monkeypatch, blocked_fetch):
    sources, screened, ledger, selection = _selection(tmp_path)
    spec = {"scope":"synthetic", "versions":{}}
    pin, listing = tmp_path/"pin.json", tmp_path/"selection.json"
    pin.write_text(json.dumps(spec))
    listing.write_text(json.dumps(selection))
    monkeypatch.setattr(pdf_e, "LibreOfficeSandbox", lambda _: None)
    monkeypatch.setattr(pdf_e, "snapshot", lambda *_: spec)
    monkeypatch.setattr(pdf_e, "_pdf_check", lambda _: (1, ["Heebo"]))
    monkeypatch.setattr(pdf_e, "_coverage", lambda *_: {"method":"text_layer"})
    calls = Counter()
    def exporter(chain, local, where, *_args, **_kwargs):
        calls[chain] += 1
        if chain == "libreoffice":
            if blocked_fetch:
                raise pdf_e_safety.FetchAttempt("fetch_attempt")
            raise producers.ProducerError("private diagnostic")
        saved = where/"p.pdf"
        saved.write_bytes(b"test")
        return {"outputs":{"pdf":{"path":"p.pdf", "sha256":pdf_e.digest(saved)}}}, []
    monkeypatch.setattr(pdf_e, "_export", exporter)
    out = tmp_path/"output"
    pdf_e.run(listing, pdf_e.digest(listing), pin, pdf_e.digest(pin), sources, tmp_path/"adapter", out,
              screened, pdf_e.digest(screened))
    summary = json.loads((out/"manifest.json").read_text())["summary"]
    assert summary["kept"] == 0
    expected = {"word": 1, "libreoffice": 1}
    if not blocked_fetch:
        expected["browser"] = 1
    assert calls == expected
    reason = "fetch_attempt" if blocked_fetch else "export_failed"
    assert summary["drops_by_reason"] == {f"libreoffice/{reason}": 1}


@pytest.mark.parametrize("blocked", ("outside", "form", None))
def test_published_word_checks_external_witness_and_cited_results(tmp_path, monkeypatch, blocked):
    sources, screened, ledger, selection = _selection(tmp_path)
    ledger.update(scope="published", screen_acceptance={"record": "invented-eval", "recipe_sha256": ledger["recipe_sha256"]})
    screened.write_text(json.dumps(ledger))
    selection.update(scope="published", lead_go="lead", eval_acceptance="eval", word_go="owner",
                     screen_sha256=pdf_e.digest(screened))
    spec = {"scope": "published", "versions": {}}
    pin, listing = tmp_path/"pin.json", tmp_path/"published.json"
    pin.write_text(json.dumps(spec))
    listing.write_text(json.dumps(selection))
    monkeypatch.setattr(pdf_e, "snapshot", lambda *_: spec)
    monkeypatch.setattr(pdf_e, "require_disconnected_word_host", lambda: None)
    calls = []

    def exporter(*args, **kwargs):
        calls.append(True)
        raise producers.ProducerError("synthetic failure")

    def witness(folder, *, published):
        assert published
        folder.mkdir()
        return {"internal": {"cached_ref_preserved": False,
                             "formtext_preserved": blocked != "form", "hyperlink_preserved": True}}

    def outside(folder, *, published):
        assert published
        folder.mkdir()
        if blocked == "outside":
            raise pdf_e_safety.IsolationError("read an invented outside-source witness")
        return {}

    monkeypatch.setattr(pdf_e, "_export", exporter)
    monkeypatch.setattr(pdf_e, "word_outside_witness", outside)
    monkeypatch.setattr(pdf_e, "word_field_witness", witness)
    args = (listing, pdf_e.digest(listing), pin, pdf_e.digest(pin), sources, tmp_path/"adapter",
            tmp_path/"output", screened, pdf_e.digest(screened), ["word"])
    if blocked:
        with pytest.raises(pdf_e_safety.IsolationError):
            pdf_e.run(*args)
        assert calls == []
    else:
        pdf_e.run(*args)
        assert calls == [True]


def test_published_screen_requires_exact_eval_acceptance_before_members(tmp_path, monkeypatch):
    spec = tmp_path/"pool.json"
    spec.write_text(json.dumps({"schema": pdf_e.POOL_SCHEMA, "scope": "published", "documents": []}))
    monkeypatch.setattr(pdf_e, "_members", lambda *_: pytest.fail("screen reached published members"))
    with pytest.raises(ValueError, match="acceptance of this exact screen"):
        pdf_e.screen(spec, pdf_e.digest(spec), tmp_path, tmp_path/"screen.json")


def test_word_disconnect_needs_more_than_an_inactive_wifi_link(monkeypatch):
    loopback = "lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST>\n\tinet 127.0.0.1\n"
    baseline = loopback + "en0: flags=8802<BROADCAST,SIMPLEX,MULTICAST>\n\tstatus: inactive\n"
    tool = SimpleNamespace(stdout=baseline)
    monkeypatch.setattr(pdf_e_runtime, "quiet_run", lambda *_: tool)
    pdf_e_runtime.require_disconnected_word_host()
    tool.stdout += "utun0: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST>\n"
    with pytest.raises(pdf_e_safety.IsolationError, match="disconnected Mac"):
        pdf_e_runtime.require_disconnected_word_host()
