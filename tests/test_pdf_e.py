from collections import Counter
from types import SimpleNamespace
import json
import socket

import pytest

from hdocsyngen import pdf_e, pdf_e_safety, producers
from pdf_e_fixtures import office


@pytest.mark.parametrize("extension", ["docx", "odt"])
def test_clean_package(tmp_path, extension):
    source = tmp_path / f"clean.{extension}"
    office(source)
    pdf_e_safety.inspect_source(source)


@pytest.mark.parametrize(("fault", "reason"), [
    ("template", "fetch_template"), ("image", "fetch_image"), ("field", "fetch_field"),
    ("macro", "active_content"),
])
def test_active_package_never_enters_a_producer(tmp_path, monkeypatch, capsys, fault, reason):
    source = tmp_path / "source.docx"
    office(source, fault)
    pin = tmp_path / "pin.json"
    listing = tmp_path / "list.json"
    chain_settings = {"scope": "synthetic", "versions": {}}
    pin.write_text(json.dumps(chain_settings))
    listing.write_text(json.dumps({"schema": pdf_e.INPUT_SCHEMA, "scope": "synthetic", "seed": 7,
        "documents": [{"id": "fixture", "file": source.name, "sha256": pdf_e.digest(source)}]}))
    monkeypatch.setattr(pdf_e, "HostFirewall", lambda: SimpleNamespace(check=lambda: None, run=lambda *_: None))
    monkeypatch.setattr(pdf_e, "snapshot", lambda *_: chain_settings)
    monkeypatch.setattr(pdf_e, "_export", lambda *_: pytest.fail("a producer was invoked"))
    out = tmp_path / "out"
    pdf_e.run(listing, pdf_e.digest(listing), pin, pdf_e.digest(pin), tmp_path, tmp_path/"adapter", out)
    summary = json.loads(capsys.readouterr().out)
    assert summary["kept"] == 0
    assert summary["drops_by_reason"] == {f"source/{reason}": 1}
    assert [p.name for p in out.iterdir()] == ["manifest.json"]


@pytest.mark.parametrize("html", [
    '<meta http-equiv="refresh" content="0;url=https://example.com">',
    '<img src="https://example.com/a.png">',
    '<img src="../secret.png">',
    '<style>p { background: url(https://example.com/t.png); }</style>',
    '<script>fetch("http://127.0.0.1/file")</script>',
])
def test_browser_intermediate_rejects_active_markup(tmp_path, html):
    page = tmp_path / "main.html"
    page.write_text(html, encoding="utf-8")
    with pytest.raises(pdf_e_safety.Rejected, match="fetch_html"):
        pdf_e_safety.inspect_html(page)


def test_coverage_threshold_and_pinned_adapter_contract(tmp_path):
    state = {"eligible_words": 5, "matched_words": 3, "method": "verification_ocr", "substituted_fonts": []}
    adapter = SimpleNamespace(run=lambda *_: SimpleNamespace(stdout=json.dumps(state)))
    source, pdf = tmp_path/"source.docx", tmp_path/"source.pdf"
    assert pdf_e._coverage(tmp_path/"adapter", source, pdf, adapter)["matched_words"] == 3
    state["matched_words"] = 2
    with pytest.raises(pdf_e_safety.Rejected, match="low_word_coverage"):
        pdf_e._coverage(tmp_path/"adapter", source, pdf, adapter)


def test_host_filter_rejects_firewall_exceptions_and_states(monkeypatch):
    records = {"info": "Status: Enabled", "rules": pdf_e_safety.PF_RULE, "states": "", "Interfaces": "lo0\nen0"}
    monkeypatch.setattr(pdf_e_safety, "_pf", lambda k, **_: records[k])
    monkeypatch.setattr(pdf_e_safety, "_loopback_denied", lambda *_: None)
    guard = pdf_e_safety.HostFirewall()
    records["states"] = "existing session"
    with pytest.raises(pdf_e_safety.IsolationError):
        guard.check()
    records["states"] = ""
    records["rules"] += "\npass out quick all"
    with pytest.raises(pdf_e_safety.IsolationError):
        guard.check()
    records["rules"] = pdf_e_safety.PF_RULE
    records["Interfaces"] = "lo0\nen0 (skip)"
    with pytest.raises(pdf_e_safety.IsolationError):
        guard.check()


def test_blocked_packet_fails_command(monkeypatch):
    counters = iter((42, 43))
    firewall = pdf_e_safety.HostFirewall.__new__(pdf_e_safety.HostFirewall)
    monkeypatch.setattr(firewall, "check", lambda: None)
    monkeypatch.setattr(firewall, "blocked_packets", lambda: next(counters))
    monkeypatch.setattr(pdf_e_safety.subprocess, "run", lambda *_, **__: SimpleNamespace(returncode=0))
    with pytest.raises(pdf_e_safety.FetchAttempt):
        firewall.run(["test"], 1)


def test_unfiltered_loopback_is_not_a_pass():
    with pytest.raises(pdf_e_safety.IsolationError, match="loopback"):
        pdf_e_safety._loopback_denied(socket.AF_INET, "127.0.0.1")


@pytest.mark.parametrize("blocked_fetch", [False, True])
def test_batch_drops_on_one_failed_chain(tmp_path, monkeypatch, blocked_fetch):
    source = tmp_path/"fixture.odt"
    office(source)
    spec = {"scope":"synthetic", "versions":{}}
    pin, listing = tmp_path/"pin.json", tmp_path/"selection.json"
    pin.write_text(json.dumps(spec))
    listing.write_text(json.dumps({"schema":pdf_e.INPUT_SCHEMA, "scope":"synthetic", "seed":2,
         "documents":[{"id":"case", "file":source.name, "sha256":pdf_e.digest(source)}]}))
    monkeypatch.setattr(pdf_e, "HostFirewall", lambda: SimpleNamespace(check=lambda: None, run=lambda *_: None))
    monkeypatch.setattr(pdf_e, "snapshot", lambda *_: spec)
    monkeypatch.setattr(pdf_e, "_pdf_check", lambda _: (1, ["Heebo"]))
    monkeypatch.setattr(pdf_e, "_coverage", lambda *_: {"method":"text_layer"})
    calls = Counter()
    def exporter(chain, local, where, _):
        calls[chain] += 1
        assert local.suffix == ".odt"
        if chain == "libreoffice":
            if blocked_fetch:
                raise pdf_e_safety.FetchAttempt("fetch_attempt")
            raise producers.ProducerError("private diagnostic")
        saved = where/"p.pdf"
        saved.write_bytes(b"test")
        return {"outputs":{"pdf":{"path":"p.pdf", "sha256":pdf_e.digest(saved)}}}, []
    monkeypatch.setattr(pdf_e, "_export", exporter)
    out = tmp_path/"output"
    pdf_e.run(listing, pdf_e.digest(listing), pin, pdf_e.digest(pin), tmp_path, tmp_path/"adapter", out)
    summary = json.loads((out/"manifest.json").read_text())["summary"]
    assert summary["kept"] == 0
    expected = {"word": 1, "libreoffice": 1}
    if not blocked_fetch:
        expected["browser"] = 1
    assert calls == expected
    reason = "fetch_attempt" if blocked_fetch else "export_failed"
    assert summary["drops_by_reason"] == {f"libreoffice/{reason}": 1}
