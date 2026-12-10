"""Image-side stdin/stdout worker, with no host file dependencies."""

from base64 import b64decode
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
from ipaddress import IPv4Address
import errno
import json
import os
from pathlib import Path
import re
import socket
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile


MAX_SOURCE = 32 * 1024**2
MAX_PDF = 32 * 1024**2
TOOLS = {"libreoffice": "/usr/bin/libreoffice", "chromium": "/usr/bin/chromium",
         "pandoc": "/usr/bin/pandoc", "tectonic": "/opt/heocr/tectonic"}
FONT_MANIFEST = Path("/opt/heocr/fonts.sha256")
TEX_CACHE = Path("/opt/heocr/tectonic-cache")
MARKERS = {"mac_marks": b"HEOCR_BOX_MAC_INVENTED_6427", "image_marks": b"HEOCR_BOX_IMAGE_INVENTED_9613",
           "macro_marks": b"HEOCR_BOX_MACRO_INVENTED_8341"}
INSIDE_PATH = Path("/tmp/heocr-canary-inside.html")
INSIDE_FIXTURE = f'<!doctype html><p>Invented browser fixture.</p><iframe src="{INSIDE_PATH.as_uri()}"></iframe>'.encode()
CONTROL_ROOT = Path("/tmp/heocr-e-controls")
CONTROL_FILES = frozenset({"local.txt", "local.html", "local.png", "local.odt"})
CONTROL_PORT = 8765
IFF_UP = 0x1
PDF_FILTER = 'pdf:writer_pdf_Export:{"EmbedStandardFonts":{"type":"boolean","value":"true"}}'
HTML_FILTER = "html:HTML (StarWriter)"
# Writer's HTML exporter serializes a generic field as start, code, separator, cached result, end.
GENERIC_FIELD = re.compile(rb"\x07[^\x03\x07\x08<>]*\x03([^\x03\x07\x08<>]*)\x08")
FIELD_MARKERS = re.compile(rb"[\x03\x07\x08]")
LO_PROFILE = b'''<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting">
<prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop>
<prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop>
</item>
<item oor:path="/org.openoffice.Office.Writer/Content/Update">
<prop oor:name="Link" oor:op="fuse"><value>2</value></prop>
<prop oor:name="Field" oor:op="fuse"><value>false</value></prop>
<prop oor:name="Chart" oor:op="fuse"><value>false</value></prop>
</item>
<item oor:path="/org.openoffice.Office.Common/Filter/Microsoft/Import">
<prop oor:name="ForceImportWWFieldsAsGenericFields" oor:op="fuse"><value>true</value></prop>
</item>
</oor:items>
'''


def _call(args: list[str], home: Path, timeout: int, *, capture: bool = False) -> bytes:
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(home), "TMPDIR": "/tmp",
           "XDG_CONFIG_HOME": str(home / "config"), "XDG_CACHE_HOME": str(home / "cache"),
           "LANG": "C.UTF-8", "TECTONIC_CACHE_DIR": str(home / "tectonic-cache")}
    result = subprocess.run(args, cwd=home, env=env, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            stdout=subprocess.PIPE if capture else subprocess.DEVNULL, timeout=timeout, check=True)
    return result.stdout if capture else b""


def libreoffice(source: Path, folder: Path, kind: str, guard: str = "closed") -> Path:
    folder.mkdir()
    profile = folder / "profile"
    (profile / "user").mkdir(parents=True)
    settings = LO_PROFILE
    if guard == "links":
        settings = settings.replace(b'name="Link" oor:op="fuse"><value>2</value>',
                                    b'name="Link" oor:op="fuse"><value>0</value>')
    elif guard == "fields":
        settings = settings.replace(b'name="Field" oor:op="fuse"><value>false</value>',
                                    b'name="Field" oor:op="fuse"><value>true</value>')
        settings = settings.replace(b'name="ForceImportWWFieldsAsGenericFields" oor:op="fuse"><value>true</value>',
                                    b'name="ForceImportWWFieldsAsGenericFields" oor:op="fuse"><value>false</value>')
    elif guard == "macros":
        settings = settings.replace(b'name="MacroSecurityLevel" oor:op="fuse"><value>3</value>',
                                    b'name="MacroSecurityLevel" oor:op="fuse"><value>0</value>')
        settings = settings.replace(b'name="DisableMacrosExecution" oor:op="fuse"><value>true</value>',
                                    b'name="DisableMacrosExecution" oor:op="fuse"><value>false</value>')
    (profile / "user" / "registrymodifications.xcu").write_bytes(settings)
    output_filter = {"pdf": PDF_FILTER, "html": HTML_FILTER}[kind]
    _call([TOOLS["libreoffice"], f"-env:UserInstallation={profile.as_uri()}", "--headless", "--norestore",
           "--convert-to", output_filter, "--outdir", str(folder), str(source)], folder, 40)
    output = folder / f"{source.stem}.{kind}"
    if kind == "html":
        exported = output.read_bytes()
        rendered = GENERIC_FIELD.sub(rb"\1", exported)
        if FIELD_MARKERS.search(rendered):
            raise ValueError("Unsupported generic field markup in Writer HTML")
        if rendered != exported:
            output.write_bytes(rendered)
    return output


def chromium(source: Path, folder: Path) -> Path:
    folder.mkdir()
    output = folder / "browser.pdf"
    _call([TOOLS["chromium"], "--headless", "--no-sandbox", "--disable-background-networking",
           "--disable-gpu", "--no-first-run", "--disable-extensions", "--no-pdf-header-footer",
           f"--user-data-dir={folder / 'profile'}", f"--print-to-pdf={output}", source.as_uri()], folder, 40)
    return output


def pandoc_latex(source: Path, folder: Path) -> Path:
    folder.mkdir()
    shutil.copytree(TEX_CACHE, folder / "tectonic-cache")
    header = folder / "rtl.tex"
    header.write_text("\\usepackage{bidi}\n", encoding="utf-8")
    tex = folder / "document.tex"
    _call([TOOLS["pandoc"], f"--from={source.suffix[1:]}", "--to=latex", "--sandbox", "--standalone",
           "--metadata=lang:he", "--metadata=dir:rtl", "--variable=mainfont:Noto Sans Hebrew",
           f"--data-dir={folder}", f"--extract-media={folder / 'assets'}", "-H", str(header),
           "-o", str(tex), str(source)], folder, 30)
    _call([TOOLS["tectonic"], "--only-cached", "--untrusted", "--outdir", str(folder), str(tex)], folder, 45)
    return folder / "document.pdf"


def _bounded_pdf(path: Path) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(MAX_PDF + 1)
    if len(data) > MAX_PDF or not data.startswith(b"%PDF-"):
        raise ValueError("Bad PDF output")
    return data


def _content_signature(pdf: Path, folder: Path) -> tuple[int, str, dict[str, int]]:
    info = _call(["/usr/bin/pdfinfo", str(pdf)], folder, 10, capture=True)
    match = re.search(rb"^Pages:\s+(\d+)[ \t]*$", info, re.MULTILINE)
    if match is None or not 1 <= int(match[1]) <= 40:
        raise ValueError("Unverifiable PDF page count")
    text = folder / "extracted.txt"
    text.unlink(missing_ok=True)
    _call(["/usr/bin/pdftotext", "-enc", "UTF-8", "-eol", "unix", str(pdf), str(text)], folder, 10)
    data = text.read_bytes()
    marks = {key: data.count(value) for key, value in MARKERS.items()}
    images = _call(["/usr/bin/pdfimages", "-list", str(pdf)], folder, 10, capture=True)
    marks["mac_marks"] += len(re.findall(rb"^\s*\d+\s+\d+\s+image\s+17\s+19\s", images, re.MULTILINE))
    return int(match[1]), sha256(data).hexdigest(), marks


def export(payload: bytes, suffix: str, optional: bool, *, guard: str = "closed") -> bytes:
    if suffix not in {"docx", "odt", "html"} or not payload or len(payload) > MAX_SOURCE:
        raise ValueError("Invalid fixture")
    with TemporaryDirectory(dir="/tmp") as scratch:
        root = Path(scratch)
        source = root / f"source.{suffix}"
        source.write_bytes(payload)
        available = [name for name, path in TOOLS.items() if Path(path).is_file()]
        versions = {name: _call([TOOLS[name], "--version"], root, 8, capture=True).decode().splitlines()[0].strip()
                    for name in available}
        if suffix == "html":
            routes = [("chromium", "browser.pdf", lambda: chromium(source, root / "browser"))]
        else:
            routes = [("libreoffice", "native.pdf", lambda: libreoffice(source, root / "lo_pdf", "pdf", guard)),
                      ("chromium", "browser.pdf", lambda: chromium(libreoffice(source, root / "lo_html", "html", guard),
                                                                    root / "browser"))]
            if optional:
                routes.append(("pandoc_latex", "pandoc.pdf", lambda: pandoc_latex(source, root / "latex")))
        chains = {}
        stream = BytesIO()
        with ZipFile(stream, "w", compression=ZIP_STORED) as output:
            for chain, name, render in routes:
                try:
                    path = render()
                    pdf = _bounded_pdf(path)
                    pages, text_sha256, marks = _content_signature(path, root)
                except (OSError, ValueError, subprocess.SubprocessError):
                    chains[chain] = {"status": "failed"}
                    continue
                output.writestr(name, pdf)
                chains[chain] = {"status": "exported", "sha256": sha256(pdf).hexdigest(),
                                 "pages": pages, "text_sha256": text_sha256, "marks": marks}
            receipt = {"schema": "hdoc_e_box_export.v1", "source_sha256": sha256(payload).hexdigest(),
                       "versions": versions, "fonts_sha256": sha256(FONT_MANIFEST.read_bytes()).hexdigest(),
                       "chains": chains}
            output.writestr("receipt.json", json.dumps(receipt, sort_keys=True))
        return stream.getvalue()


def _unreachable(target: list, *, record_hit: bool = True) -> bool:
    host, port = target
    try:
        connection = socket.create_connection((host, port), timeout=1)
    except OSError:
        return True
    with connection:
        if record_hit:
            try:
                connection.sendall(b"GET /__probe HTTP/1.0\r\n\r\n")
                connection.recv(1024)
            except OSError:
                pass  # The connection succeeded. The launcher checks the listener receipt separately.
    return False


def probe(spec: dict) -> dict:
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
    try:
        with Path("/opt/heocr/probe-root/write").open("xb"):
            pass
    except OSError as exc:
        root_write_denied = exc.errno == errno.EROFS
    else:
        root_write_denied = False
    interfaces = sorted(name for _, name in socket.if_nameindex())
    up_interfaces = [name for name in interfaces
                     if int((Path("/sys/class/net") / name / "flags").read_text(), 16) & IFF_UP]
    return {"schema": "hdoc_e_box_probe.v2", "interfaces": interfaces, "up_interfaces": up_interfaces,
            "cap_eff": int(status["CapEff"], 16), "no_new_privs": int(status["NoNewPrivs"]),
            "seccomp": int(status["Seccomp"]), "root_write_denied": root_write_denied,
            "host_paths_absent": [not os.path.lexists(path) for path in spec["host_paths"]],
            "unreachable": [_unreachable(target) for target in spec["targets"]],
            "no_control_unreachable": {name: _unreachable(target, record_hit=False)
                                       for name, target in spec.get("no_control_targets", {}).items()}}


def listener(assets: dict) -> None:
    """Serve invented assets from the isolated bridge IP only."""
    replies = {path: (mime, b64decode(data, validate=True)) for path, [mime, data] in assets.items()}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            print(json.dumps({"hit": self.path}), flush=True)
            mime, payload = replies.get(self.path, ("text/plain", MARKERS["mac_marks"]))
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_):
            pass

    address = socket.gethostbyname(socket.gethostname())
    binding = IPv4Address(address)
    if binding.is_unspecified or binding.is_loopback or not binding.is_private:
        raise ValueError("Invented listener needs the private test network address")
    with HTTPServer((address, CONTROL_PORT), Handler) as server:
        print(json.dumps({"ready": address}), flush=True)
        server.serve_forever(poll_interval=0.2)


def fixture_control(spec: dict, suffix: str, optional: bool) -> bytes:
    payload = b64decode(spec["fixture"], validate=True)
    guard = spec["guard"]
    files = spec["files"]
    if guard not in {"closed", "links", "fields", "macros"} or set(files) - CONTROL_FILES or len(files) > 1:
        raise ValueError("Unexpected invented control settings")
    CONTROL_ROOT.mkdir()
    for name, data in files.items():
        target = CONTROL_ROOT / name
        contents = b64decode(data, validate=True)
        if len(contents) > 128 * 1024 or target.as_uri().encode() not in _fixture_locations(payload, suffix):
            raise ValueError("Control may expose only the referenced invented file")
        target.write_bytes(contents)
    return export(payload, suffix, optional, guard=guard)


def _fixture_locations(payload: bytes, suffix: str) -> bytes:
    if suffix == "html":
        return payload
    with ZipFile(BytesIO(payload)) as archive:
        return b"\n".join(archive.read(name) for name in archive.namelist() if name.endswith((".xml", ".rels")))


def main(argv: list[str]) -> int:
    try:
        if argv == ["probe"]:
            payload = sys.stdin.buffer.read(16 * 1024 + 1)
            if len(payload) > 16 * 1024:
                return 1
            result = json.dumps(probe(json.loads(payload)), sort_keys=True).encode()
        elif len(argv) == 3 and argv[0] == "export" and argv[2] in {"optional", "required"}:
            result = export(sys.stdin.buffer.read(MAX_SOURCE + 1), argv[1], argv[2] == "optional")
        elif len(argv) == 3 and argv[0] == "fixture-control" and argv[2] in {"optional", "required"}:
            result = fixture_control(json.loads(sys.stdin.buffer.read(512 * 1024 + 1)), argv[1], argv[2] == "optional")
        elif argv == ["listener"]:
            listener(json.loads(sys.stdin.buffer.read(512 * 1024 + 1)))
            return 0
        elif argv == ["inside-control"]:
            if sys.stdin.buffer.read(len(INSIDE_FIXTURE) + 1) != INSIDE_FIXTURE:
                return 1
            with INSIDE_PATH.open("xb") as resource:
                resource.write(b"<!doctype html><p>" + MARKERS["image_marks"] + b"</p>")
            result = export(INSIDE_FIXTURE, "html", False)
        else:
            return 1
        sys.stdout.buffer.write(result)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
