from hashlib import sha256

import pytest

from hdocsyngen import input_reservation


@pytest.fixture
def reservation_checkout(tmp_path, monkeypatch):
    root = tmp_path / "restricted-eval"
    matcher = root / input_reservation.MATCHER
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
    reservation = root / input_reservation.RESERVATION
    reservation.parent.mkdir()
    reservation.write_text("https://example.com/invented-reserved.docx\n", encoding="utf-8")
    monkeypatch.setenv(input_reservation.SETTING, str(root))
    monkeypatch.setattr(input_reservation, "MATCHER_SHA256", sha256(matcher.read_bytes()).hexdigest())
    monkeypatch.setattr(input_reservation, "RESERVATION_SHA256", sha256(reservation.read_bytes()).hexdigest())
    return matcher, reservation
