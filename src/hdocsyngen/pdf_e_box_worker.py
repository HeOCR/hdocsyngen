"""Image-side stdin/stdout worker, with no host file dependencies."""

from hashlib import sha256
from io import BytesIO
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
PDF_FILTER = 'pdf:writer_pdf_Export:{"EmbedStandardFonts":{"type":"boolean","value":"true"}}'
HTML_FILTER = "html:HTML (StarWriter)"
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
</oor:items>
'''


def _call(args: list[str], home: Path, timeout: int, *, capture: bool = False) -> bytes:
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(home), "TMPDIR": "/tmp",
           "XDG_CONFIG_HOME": str(home / "config"), "XDG_CACHE_HOME": str(home / "cache"),
           "LANG": "C.UTF-8", "TECTONIC_CACHE_DIR": str(home / "tectonic-cache")}
    result = subprocess.run(args, cwd=home, env=env, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            stdout=subprocess.PIPE if capture else subprocess.DEVNULL, timeout=timeout, check=True)
    return result.stdout if capture else b""


def libreoffice(source: Path, folder: Path, kind: str) -> Path:
    folder.mkdir()
    profile = folder / "profile"
    (profile / "user").mkdir(parents=True)
    (profile / "user" / "registrymodifications.xcu").write_bytes(LO_PROFILE)
    output_filter = {"pdf": PDF_FILTER, "html": HTML_FILTER}[kind]
    _call([TOOLS["libreoffice"], f"-env:UserInstallation={profile.as_uri()}", "--headless", "--norestore",
           "--convert-to", output_filter, "--outdir", str(folder), str(source)], folder, 40)
    return folder / f"{source.stem}.{kind}"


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


def export(payload: bytes, suffix: str, optional: bool) -> bytes:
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
            routes = [("libreoffice", "native.pdf", lambda: libreoffice(source, root / "lo_pdf", "pdf")),
                      ("chromium", "browser.pdf", lambda: chromium(libreoffice(source, root / "lo_html", "html"),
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


def _unreachable(target: list) -> bool:
    host, port = target
    try:
        with socket.create_connection((host, port), timeout=1):
            return False
    except OSError:
        return True


def probe(spec: dict) -> dict:
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
    try:
        with Path("/opt/heocr/probe-root/write").open("xb"):
            pass
    except OSError as exc:
        root_write_denied = exc.errno == errno.EROFS
    else:
        root_write_denied = False
    return {"schema": "hdoc_e_box_probe.v1", "interfaces": sorted(name for _, name in socket.if_nameindex()),
            "cap_eff": int(status["CapEff"], 16), "no_new_privs": int(status["NoNewPrivs"]),
            "seccomp": int(status["Seccomp"]), "root_write_denied": root_write_denied,
            "host_paths_absent": [not os.path.lexists(path) for path in spec["host_paths"]],
            "unreachable": [_unreachable(target) for target in spec["targets"]]}


def main(argv: list[str]) -> int:
    try:
        if argv == ["probe"]:
            payload = sys.stdin.buffer.read(16 * 1024 + 1)
            if len(payload) > 16 * 1024:
                return 1
            result = json.dumps(probe(json.loads(payload)), sort_keys=True).encode()
        elif len(argv) == 3 and argv[0] == "export" and argv[2] in {"optional", "required"}:
            result = export(sys.stdin.buffer.read(MAX_SOURCE + 1), argv[1], argv[2] == "optional")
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
