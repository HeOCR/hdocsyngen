from hashlib import sha256
import json

import pytest

from hdocsyngen import input_reservation


@pytest.fixture(autouse=True)
def isolate_source_settings(monkeypatch):
    for name in (input_reservation.CONFIG_ENV, input_reservation.ROOT_ENV,
                 input_reservation.OFFICIAL_ENV, input_reservation.RELEASE_ENV):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def reservation_checkout(tmp_path, monkeypatch):
    root = tmp_path / "restricted-eval"
    matcher = root / "fixture" / "matcher.py"
    matcher.parent.mkdir(parents=True)
    matcher.write_text(
        "import pathlib, sys\n"
        "assert sys.flags.isolated and sys.argv[1] == 'check'\n"
        "assert len(sys.argv) == 4\n"
        "reservation = pathlib.Path(sys.argv[2]).read_text()\n"
        "data = pathlib.Path(sys.argv[3]).read_text()\n"
        "assert 'text' not in data\n"
        "print('invented private output')\n"
        "sys.exit(3 if 'checker-error' in data else int(reservation.strip() in data))\n",
        encoding="utf-8",
    )
    reservation = root / "fixture" / "list.json"
    reservation.write_text("https://example.com/invented-reserved.docx\n", encoding="utf-8")
    monkeypatch.setenv(input_reservation.ROOT_ENV, str(root))
    config = tmp_path / "settings.json"
    config.write_text(json.dumps({
        "schema": input_reservation.CONFIG_SCHEMA,
        "matcher": {"path": str(matcher.relative_to(root)), "sha256": sha256(matcher.read_bytes()).hexdigest()},
        "list": {"path": str(reservation.relative_to(root)), "sha256": sha256(reservation.read_bytes()).hexdigest()},
    }))
    monkeypatch.setenv(input_reservation.CONFIG_ENV, str(config))
    return matcher, reservation, config
