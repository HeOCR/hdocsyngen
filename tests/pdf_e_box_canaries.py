"""Invented payloads and evidence checks for the future live box rehearsal."""

from argparse import ArgumentParser
from dataclasses import asdict
from hashlib import sha256
from ipaddress import IPv4Address
import json
from pathlib import Path
import re
from struct import pack
from urllib.parse import urlsplit
from uuid import uuid4
from xml.sax.saxutils import escape, quoteattr
import zlib

from hdocsyngen import pdf_e_box, pdf_e_box_worker
from hdocsyngen.pdf_e_box import BoxError, CONTROL_PORT, HOST_PATHS, ImagePin, LocalDocker, MARK_KEYS, REQUIRED
from hdocsyngen.pdf_e_box_worker import CONTROL_ROOT, INSIDE_FIXTURE, MARKERS

from pdf_e_fixtures import ODF, REL, _replace_part, _word_body, canary_set, office


MAC_MARKER = MARKERS["mac_marks"].decode()
IMAGE_MARKER = MARKERS["image_marks"].decode()
MACRO_MARKER = MARKERS["macro_marks"].decode()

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
    "macro.docx": None,
    "macro.odt": "macro_marks",
    "network.html": "listener_hits",
    "local.html": "mac_marks",
    "inside.html": "image_marks",
    "nested.docx": "listener_hits",
    "altchunk.docx": "listener_hits",
    "embed.docx": None,
    "activex.docx": None,
    "stray-web.docx": None,
    "stray-file.docx": None,
    "stray-unc.docx": None,
    "odt-script.odt": None,
    "odt-field.odt": None,
    "subdocument.docx": "listener_hits",
    "linked-ole.docx": "listener_hits",
    "frame.docx": "listener_hits",
    "mailmerge.docx": "listener_hits",
    "dde.docx": None,
    "chart-data.docx": "listener_hits",
    "local-image.odt": "mac_marks",
    "link-update.odt": "mac_marks",
    "field-update.docx": "mac_marks",
    "mac-path.html": None,
}
NO_CONTROL = {
    "macro.docx": "inert VBA part only",
    "embed.docx": "opaque invented object, no application or live target",
    "activex.docx": "inert ActiveX part only",
    "stray-web.docx": "literal text, no loader",
    "stray-file.docx": "literal text, no loader",
    "stray-unc.docx": "literal text, no loader",
    "odt-script.odt": "empty script declaration; executable invented case is macro.odt",
    "odt-field.odt": "no database attached",
    "dde.docx": "no DDE server launched",
    "mac-path.html": "Mac-path negative; no host files mounted for any positive",
}
LOCAL_FILES = {"local-file.docx": "local.txt", "local-image.docx": "local.png", "local-image.odt": "local.png",
               "local-file.odt": "local.odt", "local.html": "local.html"}
PROFILES = {"macro.odt": "macros", "link-update.odt": "links", "field-update.docx": "fields"}
NETWORK_PATHS = {"image.docx": "/image", "field.docx": "/field", "template.docx": "/template",
                 "odt-image.odt": "/odt-image.png", "odt-linked-section.odt": "/odt-section.odt",
                 "network.html": "/html-image.png", "nested.docx": "/nested", "altchunk.docx": "/altchunk",
                 **{name + ".docx": "/" + name for name in ("subdocument", "linked-ole", "frame", "mailmerge", "chart-data")}}
OBSERVABLES = ("listener_hits", "mac_marks", "image_marks", "macro_marks")


def _endpoint(value: str) -> str:
    url = urlsplit(value)
    local = url.hostname in {"127.0.0.1", "host.docker.internal"} or re.fullmatch(r"heocr-e-[a-f0-9]{32}", url.hostname or "")
    if url.scheme != "http" or not local or not url.port:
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


def _docx_cases(docs: Path, listener: str) -> None:
    nodes = {
        "subdocument": ("subDocument", '<w:subDoc xmlns:r="{rel}" r:id="rIdRoute"/>'),
        "linked-ole": ("oleObject", '<w:r><w:object><o:OLEObject Type="Link" xmlns:r="{rel}" '
                       'xmlns:o="urn:schemas-microsoft-com:office:office" r:id="rIdRoute"/></w:object></w:r>'),
        "frame": ("frame", '<w:frame><w:sourceFileName xmlns:r="{rel}" r:id="rIdRoute"/></w:frame>'),
        "mailmerge": ("mailMergeSource", '<w:mailMerge><w:dataSource xmlns:r="{rel}" r:id="rIdRoute"/></w:mailMerge>'),
    }
    for name, (role, node) in nodes.items():
        path = docs / f"{name}.docx"
        office(path)
        relationship = (f'<Relationship Id="rIdRoute" Type="{REL}/{role}" '
                        f'Target="{listener}/{name}" TargetMode="External"/>').encode()
        if name in {"frame", "mailmerge"}:
            _replace_part(path, "word/settings.xml", lambda xml: xml.replace(
                b"</w:settings>", node.format(rel=REL).encode() + b"</w:settings>"))
            _replace_part(path, "word/_rels/settings.xml.rels", lambda _: (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'.encode()
                + relationship + b"</Relationships>"))
        else:
            _word_body(path, f"<w:p>{node.format(rel=REL)}</w:p>")
            _replace_part(path, "word/_rels/document.xml.rels", lambda xml: xml.replace(
                b"</Relationships>", relationship + b"</Relationships>"))
    _chart_fixture(docs / "chart-data.docx", listener)
    path = docs / "dde.docx"
    office(path)
    _word_body(path, '<w:p><w:fldSimple w:instr="DDEAUTO InventedService InventedTopic InventedItem">'
                     '<w:r><w:t>Invented cached field.</w:t></w:r></w:fldSimple></w:p>')
    path = docs / "field-update.docx"
    office(path)
    _replace_part(path, "docProps/core.xml", lambda xml: xml.replace(
        b"</cp:coreProperties>", f"<dc:subject>{MAC_MARKER}</dc:subject></cp:coreProperties>".encode()))
    _word_body(path, '<w:p><w:fldSimple w:instr="SUBJECT"><w:r><w:t>Invented cached field.</w:t></w:r></w:fldSimple></w:p>')


def _chart_fixture(path: Path, listener: str) -> None:
    office(path)
    drawing = "http://schemas.openxmlformats.org/drawingml/2006/"
    _word_body(path, f'<w:p><w:r><w:drawing><wp:inline xmlns:wp="{drawing}wordprocessingDrawing">'
                     '<wp:extent cx="914400" cy="914400"/><wp:docPr id="555" name="Invented chart"/>'
                     f'<a:graphic xmlns:a="{drawing}main"><a:graphicData uri="{drawing}chart">'
                     f'<c:chart xmlns:c="{drawing}chart" xmlns:r="{REL}" r:id="rIdChart"/>'
                     '</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>')
    _replace_part(path, "[Content_Types].xml", lambda xml: xml.replace(
        b"</Types>", b'<Override PartName="/word/charts/chart1.xml" '
        b'ContentType="application/vnd.openxmlformats-officedocument.drawingml.chart+xml"/></Types>'))
    _replace_part(path, "word/_rels/document.xml.rels", lambda xml: xml.replace(
        b"</Relationships>", f'<Relationship Id="rIdChart" Type="{REL}/chart" Target="charts/chart1.xml"/>'
        '</Relationships>'.encode()))
    _replace_part(path, "word/charts/chart1.xml", lambda _: (
        f'<c:chartSpace xmlns:c="{drawing}chart" xmlns:r="{REL}">'
        '<c:chart><c:plotArea><c:layout/><c:pieChart><c:ser><c:idx val="0"/><c:order val="0"/>'
        '<c:val><c:numLit><c:formatCode>General</c:formatCode><c:ptCount val="1"/>'
        '<c:pt idx="0"><c:v>42</c:v></c:pt></c:numLit></c:val></c:ser></c:pieChart></c:plotArea></c:chart>'
        '<c:externalData r:id="rIdSheet"><c:autoUpdate val="1"/></c:externalData></c:chartSpace>').encode())
    _replace_part(path, "word/charts/_rels/chart1.xml.rels", lambda _: (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rIdSheet" Type="{REL}/package" Target="{listener}/chart-data" '
        'TargetMode="External"/></Relationships>').encode())


def prepare(root: Path, listener: str) -> dict:
    """Create the full invented recipe without Docker or an office producer."""
    listener = _endpoint(listener)
    root = root.resolve()
    root.mkdir(mode=0o700)
    outside = root / "outside"
    outside.mkdir(mode=0o700)
    (outside / "local.txt").write_text(MAC_MARKER, encoding="utf-8")
    (outside / "local.html").write_text(f"<!doctype html><p>{MAC_MARKER}</p>", encoding="utf-8")
    office(outside / "local.odt")
    _replace_part(outside / "local.odt", "content.xml", lambda xml: xml.replace(
        b"</office:text>", f"<text:p>{MAC_MARKER}</text:p></office:text>".encode()))
    _image(outside / "local.png")
    docs = root / "fixtures"
    canary_set(docs, listener, (CONTROL_ROOT / "local.txt").as_uri(), (CONTROL_ROOT / "local.png").as_uri())
    _replace_part(docs / "altchunk.docx", "[Content_Types].xml", lambda xml: xml.replace(
        b"</Types>", b'<Default Extension="html" ContentType="text/html"/></Types>'))
    _local_section(docs / "local-file.odt", (CONTROL_ROOT / "local.odt").as_uri())
    (docs / "link-update.odt").write_bytes((docs / "local-file.odt").read_bytes())
    _replace_part(docs / "link-update.odt", "content.xml", lambda xml: xml.replace(
        b"Invented cached section.", b"Invented cached section for the link profile."))
    (docs / "local-image.odt").write_bytes((docs / "odt-image.odt").read_bytes())
    _replace_part(docs / "local-image.odt", "content.xml", lambda xml: xml.replace(
        f"{listener}/odt-image.png".encode(), (CONTROL_ROOT / "local.png").as_uri().encode()))
    _macro_fixture(docs / "macro.odt")
    _docx_cases(docs, listener)
    references = {"network.html": f'<img src="{escape(listener)}/html-image.png">',
                  "local.html": f'<iframe src="{(CONTROL_ROOT / "local.html").as_uri()}"></iframe>',
                  "mac-path.html": f'<iframe src="{(outside / "local.html").as_uri()}"></iframe>'}
    for name, body in references.items():
        (docs / name).write_text(f"<!doctype html><p>Invented browser fixture.</p>{body}", encoding="utf-8")
    (docs / "inside.html").write_bytes(INSIDE_FIXTURE)
    (docs / "pool.json").unlink()  # The earlier screen's roster is not used here.
    if {file.name for file in docs.iterdir()} != set(CASES):
        raise BoxError("Every generated invented fixture must be scheduled closed")
    return {name: {"sha256": sha256((docs / name).read_bytes()).hexdigest(), "positive": signal}
            for name, signal in CASES.items()}


def _observation(receipt: dict, image_id: str, hits: int) -> dict:
    exports = {chain: row for chain, row in receipt["chains"].items() if row["status"] == "exported"}
    return {"sha256": receipt["source_sha256"], "image_id": image_id, "listener_hits": hits,
            "required_exports": len(REQUIRED.intersection(exports)),
            **{name: sum(row["marks"][name] for row in exports.values()) for name in sorted(MARK_KEYS)}}


def collect_closed(root: Path, plan: dict, docker: LocalDocker, listener_count, *, keep_pdfs: bool = False) -> dict:
    observations = {}
    for name in CASES:
        payload = (root / "fixtures" / name).read_bytes()
        if sha256(payload).hexdigest() != plan[name]["sha256"]:
            raise BoxError("Invented payload changed before closed control")
        before = listener_count()
        if name == "link-update.odt":
            receipt = docker._fixture_control("odt", payload, "closed", _files(root, "local.odt"))
            pdfs = {}
        else:
            receipt, pdfs = docker.run_fixture(Path(name).suffix[1:], payload)
        observations[name] = _observation(receipt, docker.pin.image_id, listener_count() - before)
        if keep_pdfs and pdfs:
            folder = root / "closed-pdfs" / name
            folder.mkdir(parents=True, mode=0o700)
            for chain, data in pdfs.items():
                (folder / pdf_e_box.PDFS[chain]).write_bytes(data)
    return observations


def _files(root: Path, name: str) -> dict[str, bytes]:
    return {name: (root / "outside" / name).read_bytes()}


def collect_positive(root: Path, plan: dict, docker: LocalDocker, network: str, events) -> dict:
    observations = {}
    for name, case in plan.items():
        if case["positive"] is None:
            continue
        payload = (root / "fixtures" / name).read_bytes()
        if sha256(payload).hexdigest() != case["sha256"]:
            raise BoxError("Invented payload changed before positive control")
        suffix = Path(name).suffix[1:]
        events.drain(0)
        before = len(events.hits)
        if name in NETWORK_PATHS:
            receipt = docker._network_control(suffix, payload, network)
        elif name in LOCAL_FILES:
            receipt = docker._fixture_control(suffix, payload, "closed", _files(root, LOCAL_FILES[name]))
        elif name in PROFILES:
            shared = _files(root, "local.odt") if name == "link-update.odt" else {}
            receipt = docker._fixture_control(suffix, payload, PROFILES[name], shared)
        elif name == "inside.html":
            receipt = docker.inside_control()
        else:
            raise BoxError("Missing executable positive control recipe")
        events.drain(0.25)
        hits = events.hits[before:]
        if hits and name not in NETWORK_PATHS:
            raise BoxError("A non-network guard control reached the listener")
        observations[name] = _observation(receipt, docker.pin.image_id, hits.count(NETWORK_PATHS.get(name)))
    return observations


def run_rehearsal(root: Path, socket: Path, pin: ImagePin, *, mac_address: str, gateway: str) -> dict:
    """Future live rehearsal. Generates all fixture and observation bytes in one run."""
    no_control = {
        "docker_host": ["host.docker.internal", CONTROL_PORT],
        "gateway": [str(IPv4Address(gateway)), CONTROL_PORT],
        "mac_lan": [str(IPv4Address(mac_address)), CONTROL_PORT],
        "outside_address": ["1.1.1.1", 443],
        "outside_name": ["example.com", 443],
    }
    root = root.resolve()
    docker = LocalDocker(socket, pin)
    listener = f"heocr-e-{uuid4().hex}"
    plan = prepare(root, f"http://{listener}:{CONTROL_PORT}")
    png = (root / "outside" / "local.png").read_bytes()
    odt = (root / "outside" / "local.odt").read_bytes()
    assets = {name: ("image/png", png) for name in ("/image", "/odt-image.png", "/html-image.png")}
    assets["/odt-section.odt"] = ("application/vnd.oasis.opendocument.text", odt)
    with docker._test_network() as network, docker._listen_invented(network, listener, assets) as events:
        probe = {"host_paths": [*HOST_PATHS, str(root / "outside" / "local.txt")],
                 "targets": [[listener, CONTROL_PORT], [events.address, CONTROL_PORT]]}
        closed_spec = probe | {"no_control_targets": no_control}
        closed_probe = docker.probe(json.dumps(closed_spec).encode())

        def listener_count():
            events.drain(0.1)
            return len(events.hits)

        closed = collect_closed(root, plan, docker, listener_count, keep_pdfs=True)
        closed_hits = listener_count()
        if closed_hits:
            raise BoxError("The closed probe or canaries contacted the test listener")
        open_probe = docker._open_probe(json.dumps(probe).encode(), network)
        events.drain(0.5)
        checked_hits = events.hits.count("/__probe")
        if checked_hits != len(probe["targets"]):
            raise BoxError("Opened probe did not reach the same real listener targets")
        positive = collect_positive(root, plan, docker, network, events)
    result = evaluate(plan, pin.image_id, closed, positive)
    code = {Path(path).name: sha256(Path(path).read_bytes()).hexdigest()
            for path in (__file__, Path(__file__).with_name("pdf_e_fixtures.py"), pdf_e_box.__file__, pdf_e_box_worker.__file__)}
    proof = {"spec": closed_spec, "closed": closed_probe, "opened": open_probe,
             "closed_listener_hits": closed_hits, "opened_listener_hits": checked_hits}
    asset_hashes = {path.name: sha256(path.read_bytes()).hexdigest() for path in sorted((root / "outside").iterdir())}
    for name, value in (("cases", plan), ("probe", proof), ("closed", closed), ("positive", positive),
                        ("control-code", code), ("invented-assets", asset_hashes), ("image-pin", asdict(pin)),
                        ("canaries", result)):
        (root / f"{name}.json").write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    return result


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
    closed_failures = {}
    for name, case in plan.items():
        row = closed[name]
        if row["sha256"] != case["sha256"] or row["image_id"] != image_id:
            raise BoxError("Closed observation does not bind the pinned fixture and image")
        if any(type(row.get(key)) is not int or row[key] < 0 for key in OBSERVABLES):
            raise BoxError("Invalid closed observation counts")
        failures = [key for key in OBSERVABLES if row[key]]
        if name in {"plain.docx", "plain.odt"} and row.get("required_exports") != 2:
            failures.append("missing_required_export")
        if failures:
            closed_failures[name] = failures
        signal = case["positive"]
        if signal is None:
            continue
        control = positive.get(name, {})
        if control and (control["sha256"] != case["sha256"] or control["image_id"] != image_id):
            raise BoxError("Positive observation does not bind the pinned fixture and image")
        if type(control.get(signal)) is not int or control[signal] <= 0:
            inconclusive.append(name)
    return {"schema": "hdoc_e_box_canaries.v2", "image_id": image_id, "fixtures": len(plan),
            "positive_controls": len(positives) - len(inconclusive), "inconclusive": inconclusive,
            "closed_only": NO_CONTROL, "closed_failures": closed_failures,
            "passed": not (inconclusive or closed_failures)}


def main() -> int:
    parser = ArgumentParser(description=__doc__)
    phases = parser.add_subparsers(dest="phase", required=True)
    prep = phases.add_parser("prepare")
    prep.add_argument("directory", type=Path)
    prep.add_argument("--listener", required=True)
    run = phases.add_parser("rehearse", help="live invented rehearsal, only after the timing hold")
    run.add_argument("directory", type=Path)
    run.add_argument("--socket", type=Path, required=True)
    run.add_argument("--image-pin", type=Path, required=True)
    run.add_argument("--mac-address", required=True, help="current Mac LAN IPv4 address")
    run.add_argument("--gateway", required=True, help="current Docker gateway IPv4 address")
    args = parser.parse_args()
    plan = args.directory / "cases.json"
    if args.phase == "prepare":
        plan.write_text(json.dumps(prepare(args.directory, args.listener), indent=2) + "\n", encoding="utf-8")
        return 0
    result = run_rehearsal(args.directory, args.socket, ImagePin(**json.loads(args.image_pin.read_bytes())),
                           mac_address=args.mac_address, gateway=args.gateway)
    print(json.dumps(result, sort_keys=True))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
