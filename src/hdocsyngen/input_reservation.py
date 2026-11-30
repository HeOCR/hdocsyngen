"""Fail-closed PDF-D source identity check for external build inputs."""
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit


SETTING = "HDOCSYNGEN_RESTRICTED_EVAL"
MATCHER = Path("scripts/decontam/pdfd_reservation.py")
RESERVATION = Path("reservations/pdfd_t_reservation_v1.json")
MATCHER_SHA256 = "e50a0502f78657ba3efe5b2e800ed1872f78f9a24f9d7094702b3348cc4da21c"
RESERVATION_SHA256 = "a3ce85f502af799a5f4d5021cb8d920e359b3df9638a94d3084daad3baf774bc"
INVENTED_POOL_SHA256 = "40bd08d018a44f1815fb6f7edee7c8229855e8974eb717bd93fb92613e64def4"
FILE_KEYS = ("source_sha256", "file_sha256", "pdf_sha256", "sha256")
ADDRESS_KEYS = ("source_url", "pdf_url", "address", "url", "source")


class ReservationError(ValueError):
    """The input is reserved, unidentifiable, or could not be checked."""


def _address(value: str) -> bool:
    try:
        address = urlsplit(value)
        return address.scheme.lower() in {"http", "https"} and bool(address.hostname)
    except ValueError:
        return False


def source_identity(row: dict) -> dict[str, str]:
    """Collect declared file hashes and addresses without forwarding source text."""
    identity = {}
    for key in (*FILE_KEYS, *ADDRESS_KEYS):
        value = row.get(key)
        if not isinstance(value, str):
            continue
        value = value.strip()
        if key in (*FILE_KEYS, "source") and re.fullmatch(r"[a-fA-F0-9]{64}", value):
            identity[key] = value.lower()
        elif key in ADDRESS_KEYS and _address(value):
            identity[key] = value
    if not identity:
        raise ReservationError("Each source needs a file SHA-256 or an HTTP(S) address")
    return identity


def _verify(path: Path, expected: str, label: str) -> None:
    try:
        with path.open("rb") as stream:
            digest = file_digest(stream, "sha256").hexdigest()
    except OSError:
        raise ReservationError(f"PDF-D reservation {label} is missing or unreadable") from None
    if digest != expected:
        raise ReservationError(f"PDF-D reservation {label} SHA-256 mismatch")


def check(identities) -> None:
    """Pass an identity-only manifest to the pinned restricted-eval checker."""
    setting = os.environ.get(SETTING)
    if not setting:
        raise ReservationError(f"Set {SETTING} to the local restricted-eval checkout")
    root = Path(setting).expanduser().resolve()
    matcher, reservation = root / MATCHER, root / RESERVATION
    _verify(matcher, MATCHER_SHA256, "matcher")
    _verify(reservation, RESERVATION_SHA256, "list")
    try:
        with TemporaryDirectory(prefix="hdoc-reservation-") as scratch:
            manifest = Path(scratch) / "sources.jsonl"
            with manifest.open("w", encoding="utf-8") as stream:
                for identity in identities:
                    stream.write(json.dumps(identity, ensure_ascii=False) + "\n")
            result = subprocess.run([sys.executable, "-I", str(matcher), "check", str(reservation), str(manifest)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        raise ReservationError("PDF-D reservation matcher could not complete") from None
    if result.returncode:
        raise ReservationError(f"PDF-D reservation matcher blocked the build (exit {result.returncode})")
    _verify(matcher, MATCHER_SHA256, "matcher")
    _verify(reservation, RESERVATION_SHA256, "list")


def tree_identities(raw: bytes, sources: list[dict]) -> list[dict]:
    return [{"file_sha256": sha256(raw).hexdigest()}, *(source_identity(row) for row in sources)]
