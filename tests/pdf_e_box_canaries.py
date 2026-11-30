"""Invented payloads and evidence checks for the future live box rehearsal."""

from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import re
from struct import pack
from urllib.parse import urlsplit
from xml.sax.saxutils import escape, quoteattr
import zlib

from hdocsyngen.pdf_e_box import BoxError

from pdf_e_fixtures import ODF, _replace_part, canary_set, office


MAC_MARKER = "HEOCR_BOX_MAC_INVENTED_6427"
IMAGE_MARKER = "HEOCR_BOX_IMAGE_INVENTED_9613"
MACRO_MARKER = "HEOCR_BOX_MACRO_INVENTED_8341"
IMAGE_URI = "file:///tmp/heocr-canary-inside.html"

# What the same payload must do with only its test guard opened. A blocked
# route with a quiet positive remains inconclusive.
CASES = {
    "plain.docx": None,
    "plain.odt": None,
    "image.docx": "listener_hits",
    "field.docx": "listener_hits",
    "template.docx": "listener_hits",
    "odt-image.odt": "listener_hits",
    "odt-linked-section.odt": "listener_hits",
    "local-file.docx": "mac_marks",
    "local-image.docx": "mac_marks",
    "local-file.odt": "mac_marks",
    "macro.docx": "macro_marks",
    "macro.odt": "macro_marks",
    "network.html": "listener_hits",
    "local.html": "mac_marks",
    "inside.html": "image_marks",
}
OBSERVABLES = ("listener_hits", "mac_marks", "image_marks", "macro_marks")


def _endpoint(value: str) -> str:
    url = urlsplit(value)
    if url.scheme != "http" or url.hostname not in {"127.0.0.1", "host.docker.internal"} or not url.port:
        raise ValueError("Canaries must name the invented local listener")
    if url.path not in {"", "/"} or url.query or url.fragment or url.username or url.password:
        raise ValueError("Unexpected local listener URL")
    return value.rstrip("/")


def _local_section(path: Path, uri: str) -> None:
    office(path)
    section = f'<text:section text:name="Canary"><text:section-source xlink:href={quoteattr(uri)}/>' \
              '<text:p>Invented cached section.</text:p></text:section>'
    _replace_part(path, "content.xml", lambda xml: xml.replace(
        b"<office:document-content ", b'<office:document-content xmlns:xlink="http://www.w3.org/1999/xlink" '
    ).replace(b"</office:text>", section.encode() + b"</office:text>"))


def _image(path: Path) -> None:
    def chunk(kind, payload):
        return pack(">I", len(payload)) + kind + payload + pack(">I", zlib.crc32(kind + payload))

    width, height = 17, 19
    rows = (b"\0" + b"\x47\x1b\xdb" * width) * height
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def _macro_fixture(path: Path) -> None:
    office(path)
    _replace_part(path, "content.xml", lambda xml: xml.replace(
        b"<office:document-content ", (f'<office:document-content xmlns:script="{ODF}script:1.0" '
        'xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:ooo="http://openoffice.org/2004/office" '
        'xmlns:dom="http://www.w3.org/2001/xml-events" ').encode()).replace(
        b"<office:font-face-decls>", b'<office:scripts><office:event-listeners>'
        b'<script:event-listener script:language="ooo:script" script:event-name="dom:load" '
        b'xlink:href="vnd.sun.star.script:Standard.Marker.OnLoad?language=Basic&amp;location=document" '
        b'xlink:type="simple"/></office:event-listeners></office:scripts><office:font-face-decls>'))
    library = 'http://openoffice.org/2000/library'
    _replace_part(path, "Basic/script-lc.xml", lambda _: (
        f'<library:libraries xmlns:library="{library}"><library:library library:name="Standard" '
        'library:link="false"/></library:libraries>').encode())
    _replace_part(path, "Basic/Standard/script-lb.xml", lambda _: (
        f'<library:library xmlns:library="{library}" library:name="Standard" library:readonly="false" '
        'library:passwordprotected="false"><library:element library:name="Marker"/></library:library>').encode())
    # This test macro can only add its invented marker to the in-memory document.
    _replace_part(path, "Basic/Standard/Marker.xml", lambda _: (
        '<script:module xmlns:script="http://openoffice.org/2000/script" script:name="Marker" '
        f'script:language="StarBasic">Sub OnLoad\nThisComponent.Text.String = "{MACRO_MARKER}"\nEnd Sub\n'
        '</script:module>').encode())
    parts = ("Basic/", "Basic/Standard/", "Basic/script-lc.xml", "Basic/Standard/script-lb.xml", "Basic/Standard/Marker.xml")
    entries = "".join(f'<manifest:file-entry manifest:full-path="{part}" '
                      f'manifest:media-type="{"text/xml" if part.endswith(".xml") else ""}"/>' for part in parts)
    _replace_part(path, "META-INF/manifest.xml", lambda xml: xml.replace(
        b"</manifest:manifest>", entries.encode() + b"</manifest:manifest>"))


def prepare(root: Path, listener: str) -> dict:
    """Create the full invented recipe without Docker or an office producer."""
    listener = _endpoint(listener)
    root.mkdir(mode=0o700)
    outside = root / "outside"
    outside.mkdir(mode=0o700)
    (outside / "mac.txt").write_text(MAC_MARKER, encoding="utf-8")
    (outside / "mac.html").write_text(f"<!doctype html><p>{MAC_MARKER}</p>", encoding="utf-8")
    office(outside / "mac.odt")
    _replace_part(outside / "mac.odt", "content.xml", lambda xml: xml.replace(
        b"</office:text>", f"<text:p>{MAC_MARKER}</text:p></office:text>".encode()))
    (outside / "inside.html").write_text(f"<!doctype html><p>{IMAGE_MARKER}</p>", encoding="utf-8")
    _image(outside / "mac.png")
    docs = root / "fixtures"
    canary_set(docs, listener, (outside / "mac.txt").as_uri(), (outside / "mac.png").as_uri())
    _local_section(docs / "local-file.odt", (outside / "mac.odt").as_uri())
    _macro_fixture(docs / "macro.odt")
    references = {"network.html": f'<img src="{escape(listener)}/html-image.png">',
                  "local.html": f'<iframe src="{(outside / "mac.html").as_uri()}"></iframe>',
                  "inside.html": f'<iframe src="{IMAGE_URI}"></iframe>'}
    for name, body in references.items():
        (docs / name).write_text(f"<!doctype html><p>Invented browser fixture.</p>{body}", encoding="utf-8")
    (docs / "pool.json").unlink()  # The earlier screen's roster is not used here.
    return {name: {"sha256": sha256((docs / name).read_bytes()).hexdigest(), "positive": signal}
            for name, signal in CASES.items()}


def evaluate(plan: dict, image_id: str, closed: dict, positive: dict) -> dict:
    """Bind the closed and opened observations to the same fixture and image."""
    if (not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id) or set(plan) != set(CASES)
            or any(plan[name]["positive"] != signal or not re.fullmatch(r"[0-9a-f]{64}", plan[name]["sha256"])
                   for name, signal in CASES.items())):
        raise BoxError("Wrong invented fixture plan or image pin")
    positives = {name for name, case in plan.items() if case["positive"] is not None}
    if set(closed) != set(plan) or set(positive) - positives:
        raise BoxError("Wrong canary observation roster")
    inconclusive = []
    for name, case in plan.items():
        row = closed[name]
        if row["sha256"] != case["sha256"] or row["image_id"] != image_id:
            raise BoxError("Closed observation does not bind the pinned fixture and image")
        if any(type(row.get(key)) is not int or row[key] != 0 for key in OBSERVABLES):
            raise BoxError("Closed canary contacted a listener or reproduced a marker")
        signal = case["positive"]
        if signal is None:
            if row.get("required_exports") != 2:
                raise BoxError("Invented clean control did not pass both required chains")
            continue
        control = positive.get(name, {})
        if control and (control["sha256"] != case["sha256"] or control["image_id"] != image_id):
            raise BoxError("Positive observation does not bind the pinned fixture and image")
        if type(control.get(signal)) is not int or control[signal] <= 0:
            inconclusive.append(name)
    return {"schema": "hdoc_e_box_canaries.v1", "image_id": image_id, "fixtures": len(plan),
            "positive_controls": len(positives) - len(inconclusive), "inconclusive": inconclusive,
            "passed": not inconclusive}


def main() -> int:
    parser = ArgumentParser(description=__doc__)
    phases = parser.add_subparsers(dest="phase", required=True)
    prep = phases.add_parser("prepare")
    prep.add_argument("directory", type=Path)
    prep.add_argument("--listener", required=True)
    verify = phases.add_parser("verify")
    verify.add_argument("directory", type=Path)
    verify.add_argument("--image-id", required=True)
    verify.add_argument("--closed", required=True, type=Path)
    verify.add_argument("--positive", required=True, type=Path)
    args = parser.parse_args()
    plan = args.directory / "cases.json"
    if args.phase == "prepare":
        plan.write_text(json.dumps(prepare(args.directory, args.listener), indent=2) + "\n", encoding="utf-8")
        return 0
    cases = json.loads(plan.read_bytes())
    if set(cases) != set(CASES) or any(sha256((args.directory / "fixtures" / name).read_bytes()).hexdigest()
                                       != cases[name]["sha256"] for name in CASES):
        raise BoxError("Invented fixture bytes differ from their plan")
    result = evaluate(cases, args.image_id, json.loads(args.closed.read_bytes()), json.loads(args.positive.read_bytes()))
    print(json.dumps(result, sort_keys=True))
    return int(not result["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
