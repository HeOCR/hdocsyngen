"""Check external build inputs with a privately configured source matcher."""
from argparse import ArgumentParser
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit


CONFIG_ENV = "HDOCSYNGEN_SOURCE_CHECK"
ROOT_ENV = "HDOCSYNGEN_RESTRICTED_EVAL"
OFFICIAL_ENV = "HDOCSYNGEN_OFFICIAL"
RELEASE_ENV = "HDOCSYNGEN_RELEASE"
CONFIG_SCHEMA = "hdocsyngen_source_check_config.v1"
FIELD = "reservation_check"
CHECKED, NOT_RUN = "checked", "not run"
FILE_KEYS = ("source_sha256", "file_sha256", "pdf_sha256", "sha256")
ADDRESS_KEYS = ("source_url", "pdf_url", "address", "url", "source")
_SHA256 = re.compile(r"[a-fA-F0-9]{64}")


class ReservationError(ValueError):
    """The input is reserved, unidentifiable, or could not be checked."""


def required() -> bool:
    return any(key in os.environ for key in (CONFIG_ENV, ROOT_ENV, OFFICIAL_ENV, RELEASE_ENV))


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
        if key in (*FILE_KEYS, "source") and _SHA256.fullmatch(value):
            identity[key] = value.lower()
        elif key in ADDRESS_KEYS and _address(value):
            identity[key] = value
    return identity


def _settings() -> dict[str, tuple[Path, str]]:
    config_path = os.environ.get(CONFIG_ENV)
    if not config_path:
        raise ReservationError(f"Set {CONFIG_ENV} to the private source-check settings file")
    try:
        config = json.loads(Path(config_path).expanduser().read_text(encoding="utf-8"))
        if config["schema"] != CONFIG_SCHEMA:
            raise ValueError("Unknown settings schema")
        files = {}
        for key in ("matcher", "list"):
            name, digest = config[key]["path"], config[key]["sha256"]
            if not name.strip() or not _SHA256.fullmatch(digest):
                raise ValueError("Invalid file or digest")
            path = Path(name).expanduser()
            if not path.is_absolute():
                root = os.environ.get(ROOT_ENV)
                if not root:
                    raise ValueError("Relative paths require a checkout root")
                path = Path(root).expanduser() / path
            files[key] = (path.resolve(), digest.lower())
    except (OSError, ValueError, AttributeError, KeyError, TypeError, RuntimeError):
        raise ReservationError("The private source-check settings are missing or invalid") from None
    return files


def _verify(path: Path, expected: str, label: str) -> None:
    try:
        with path.open("rb") as stream:
            digest = file_digest(stream, "sha256").hexdigest()
    except OSError:
        raise ReservationError(f"Reservation {label} is missing or unreadable") from None
    if digest != expected:
        raise ReservationError(f"Reservation {label} SHA-256 mismatch")


def check(identities) -> str:
    """Return the verdict for this build. Required mode passes only after a clean check."""
    if not required():
        return NOT_RUN
    settings = _settings()
    for label, (path, digest) in settings.items():
        _verify(path, digest, label)
    rows = list(identities)
    if not rows or any(not row for row in rows):
        raise ReservationError("Each source needs a file SHA-256 or an HTTP(S) address")
    try:
        with TemporaryDirectory(prefix="hdoc-reservation-") as scratch:
            manifest = Path(scratch) / "sources.jsonl"
            with manifest.open("w", encoding="utf-8") as stream:
                for identity in rows:
                    stream.write(json.dumps(identity, ensure_ascii=False) + "\n")
            matcher, reservation = (str(settings[key][0]) for key in ("matcher", "list"))
            result = subprocess.run([sys.executable, "-I", matcher, "check", reservation, str(manifest)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        raise ReservationError("Reservation matcher could not complete") from None
    if result.returncode:
        raise ReservationError(f"Reservation matcher blocked the build (exit {result.returncode})")
    for label, (path, digest) in settings.items():
        _verify(path, digest, label)
    return CHECKED


def tree_identities(raw: bytes, sources: list[dict]) -> list[dict]:
    return [{"file_sha256": sha256(raw).hexdigest()}, *(source_identity(row) for row in sources)]


def require_checked(status: str | None) -> None:
    if status != CHECKED:
        raise ReservationError("Source reservation check has not passed. Rebuild in required mode.")


def verify_release(outputs) -> None:
    """Release preflight for completed output directories or JSON manifests."""
    for output in map(Path, outputs):
        manifest = output / "manifest.json" if output.is_dir() else output
        try:
            record = json.loads(manifest.read_text(encoding="utf-8"))
            require_checked(record.get(FIELD))
        except (OSError, ValueError, AttributeError):
            raise ReservationError(f"Release blocked for {manifest}: missing checked manifest") from None


def main(argv=None) -> int:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("verify",))
    parser.add_argument("outputs", nargs="+")
    args = parser.parse_args(argv)
    try:
        verify_release(args.outputs)
    except ReservationError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
