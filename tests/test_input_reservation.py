from hashlib import sha256
import json

import pytest

from hdocsyngen import input_reservation, native_pilot, pilot, pilot_readback
from hdocsyngen.cli import main
from hdocsyngen.textpool import TextPool
from hdocsyngen.tree import Document, Meta, Paragraph, Run, dumps


def _pool(path, **identity):
    row = {"id": "invented-1", "text": "הודעה מומצאת לבדיקת הבנייה.",
           "licence": "CC0-1.0", "source": "invented", **identity}
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    return path


@pytest.mark.parametrize("name,index", [("matcher", 0), ("list", 1)])
@pytest.mark.parametrize("missing", [True, False])
def test_pin_is_required(reservation_checkout, name, index, missing):
    path = reservation_checkout[index]
    if missing:
        path.unlink()
    else:
        path.write_text("changed pin")
    with pytest.raises(input_reservation.ReservationError, match=f"Reservation {name}"):
        input_reservation.check([{"sha256": "a" * 64}])


def test_real_pool_requires_setting_and_identity(tmp_path, monkeypatch, reservation_checkout):
    path = _pool(tmp_path / "pool.jsonl")
    with pytest.raises(input_reservation.ReservationError, match="Each source needs"):
        TextPool.load(path)
    monkeypatch.delenv(input_reservation.CONFIG_ENV)
    with pytest.raises(input_reservation.ReservationError, match=input_reservation.CONFIG_ENV):
        TextPool.load(_pool(path, source_sha256="b" * 64))


@pytest.mark.parametrize("flag", [input_reservation.ROOT_ENV, input_reservation.OFFICIAL_ENV,
                                 input_reservation.RELEASE_ENV, input_reservation.CONFIG_ENV])
def test_official_modes_fail_closed_without_settings(monkeypatch, flag):
    monkeypatch.setenv(flag, "" if flag == input_reservation.ROOT_ENV else "missing")
    with pytest.raises(input_reservation.ReservationError, match="settings"):
        input_reservation.check([{"source_sha256": "b" * 64}])


def test_absolute_settings_need_no_checkout_root(monkeypatch, reservation_checkout):
    matcher, reservation, config = reservation_checkout
    data = json.loads(config.read_bytes())
    data["matcher"]["path"] = str(matcher)
    data["list"]["path"] = str(reservation)
    config.write_text(json.dumps(data))
    monkeypatch.delenv(input_reservation.ROOT_ENV)
    assert input_reservation.check([{"source_url": "https://example.com/invented.docx"}]) == "checked"


def test_unchecked_build_marks_output_and_release_refuses_it(tmp_path):
    path = _pool(tmp_path / "pool.jsonl")
    out = tmp_path / "unchecked"
    assert main(["build", "--template", "report", "--seed", "40", "--pool", str(path), "--out", str(out)]) == 0
    manifest = out / "manifest.json"
    assert json.loads(manifest.read_bytes())["reservation_check"] == "not run"
    assert input_reservation.main(["verify", str(out)]) == 1
    assert input_reservation.main(["verify", str(manifest)]) == 1
    manifest.write_text("{}")
    assert input_reservation.main(["verify", str(out)]) == 1


@pytest.mark.parametrize("exit_code,source", [(1, "invented-reserved.docx"), (3, "checker-error.docx")])
def test_build_stops_before_output(reservation_checkout, tmp_path, capsys, exit_code, source):
    path = _pool(tmp_path / "pool.jsonl", source=f"https://example.com/{source}")
    out = tmp_path / "out"
    with pytest.raises(input_reservation.ReservationError, match=f"exit {exit_code}"):
        main(["build", "--template", "report", "--seed", "40", "--pool", str(path), "--out", str(out)])
    assert not out.exists()
    assert capsys.readouterr() == ("", "")


def test_build_retains_provenance(reservation_checkout, tmp_path):
    source_sha = "b" * 64
    path = _pool(tmp_path / "pool.jsonl", source_sha256=source_sha)
    out = tmp_path / "out"
    assert main(["build", "--template", "report", "--seed", "40", "--pool", str(path), "--out", str(out)]) == 0
    tree = json.loads((out / "report-40.tree.json").read_bytes())
    assert tree["meta"]["text_sources"][0]["source_sha256"] == source_sha
    assert json.loads((out / "manifest.json").read_bytes())["reservation_check"] == "checked"
    assert input_reservation.main(["verify", str(out)]) == 0


def test_pilot_pool_guard_precedes_outputs(reservation_checkout, tmp_path):
    path = _pool(tmp_path / "pool.jsonl", url="https://example.com/invented-reserved.docx")
    out = tmp_path / "out"
    with pytest.raises(input_reservation.ReservationError, match="exit 1"):
        pilot.run({"pool": path}, out)
    assert not out.exists()


def test_native_pilot_checks_whole_batch_before_rendering(reservation_checkout, tmp_path):
    root = tmp_path / "trees"
    root.mkdir()
    for i, label in enumerate(("invented-clean", "invented-reserved")):
        parent = {"source_url": f"https://example.com/{label}.docx"}
        tree = Document(f"invented-{i}", Meta("report", "report", i, text_sources=[parent]),
                        [Paragraph("p1", [Run("פסקה מומצאת")])])
        (root / f"{i}.json").write_text(dumps(tree), encoding="utf-8")
    out = tmp_path / "out"
    with pytest.raises(input_reservation.ReservationError, match="exit 1"):
        native_pilot.run(root, [], out)
    assert not out.exists()


def test_saved_pilot_checks_bound_pdf_hash(reservation_checkout, tmp_path):
    _, reservation, config = reservation_checkout
    pdf_sha = "c" * 64
    reservation.write_text(pdf_sha, encoding="utf-8")
    data = json.loads(config.read_bytes())
    data["list"]["sha256"] = sha256(reservation.read_bytes()).hexdigest()
    config.write_text(json.dumps(data))
    tree = Document("invented", Meta("report", "report", 1), [Paragraph("p1", [Run("פסקה מומצאת")])])
    raw = dumps(tree).encode("utf-8")
    (tmp_path / "invented.tree.json").write_bytes(raw)
    result = {"sources": {"tree.json": sha256(raw).hexdigest()},
              "producers": {"lo": {"plain": {"outputs": {"pdf": {"sha256": pdf_sha}}}}}}
    (tmp_path / "invented.result.json").write_text(json.dumps(result), encoding="utf-8")
    manifest = {"docs": [{"doc_id": "invented", "result": "invented.result.json"}],
                "reservation_check": "not run"}
    with pytest.raises(input_reservation.ReservationError, match="has not passed"):
        pilot_readback.check_saved_sources(tmp_path, manifest)
    manifest["reservation_check"] = "checked"
    with pytest.raises(input_reservation.ReservationError, match="exit 1"):
        pilot_readback.check_saved_sources(tmp_path, manifest)
