"""Transport, policy and fixture tests which never invoke Docker or producers."""

from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
import sys
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from hdocsyngen import pdf_e_box as box, pdf_e_box_worker as worker
from pdf_e_box_canaries import CASES, MACRO_MARKER, OBSERVABLES, collect_closed, evaluate, prepare
from pdf_e_fixtures import office


@pytest.fixture
def pin():
    return box.ImagePin("sha256:" + "a"*64, "linux/arm64", "invented engine", "Docker Desktop invented",
                        {"libreoffice": "invented LO", "chromium": "invented Chromium"}, "b"*64)


def created(pin, command):
    return {"Id": "c"*64, "Image": pin.image_id, "State": {"Status": "created"}, "Mounts": [],
            "Config": {"User": box.USER, "WorkingDir": "/tmp", "AttachStdin": True, "AttachStdout": True,
                       "AttachStderr": False, "OpenStdin": True, "Tty": False, "Env": ["LANG=C.UTF-8"],
                       "Entrypoint": ["/usr/bin/python3"], "Cmd": command, "Healthcheck": {"Test": ["NONE"]}},
            "HostConfig": {"NetworkMode": "none", "ReadonlyRootfs": True, "CapDrop": ["ALL"],
                           "SecurityOpt": ["no-new-privileges:true"], "Privileged": False,
                           "IpcMode": "private", "CgroupnsMode": "private", "PidMode": "", "UTSMode": "",
                           "UsernsMode": "", "PublishAllPorts": False, "AutoRemove": True,
                           "Memory": box.MEMORY, "MemorySwap": box.MEMORY, "NanoCpus": box.CPU, "PidsLimit": box.PIDS,
                           "Tmpfs": {"/tmp": box.TMPFS}, "LogConfig": {"Type": "none"},
                           "RestartPolicy": {"Name": "no"},
                           "Ulimits": [{"Name": "fsize", "Soft": box.MAX_PDF, "Hard": box.MAX_PDF}]}}


def test_create_only_passes_fixed_flags(pin):
    args = box.create_args(pin, "invented", "export", "docx")
    for flag, value in {"--network": "none", "--pull": "never", "--cap-drop": "ALL", "--user": box.USER,
                        "--ipc": "private", "--log-driver": "none"}.items():
        assert args[args.index(flag) + 1] == value
    assert "--read-only" in args and "--rm" in args
    assert not {"--mount", "--volume", "--privileged", "--cap-add", "--env", "--device"} & set(args)
    assert args[-3:] == ["export", "docx", "required"]
    with pytest.raises(ValueError, match="fixture format"):
        box.create_args(pin, "invented", "export", "../../private")
    with pytest.raises(ValueError, match="pinned local"):
        box.ImagePin("latest", pin.platform, pin.engine, pin.desktop, pin.versions, pin.fonts_sha256)


@pytest.mark.parametrize("group,key,value", [
    ("HostConfig", "NetworkMode", "bridge"), ("HostConfig", "ReadonlyRootfs", False),
    ("HostConfig", "CapAdd", ["SYS_ADMIN"]), ("HostConfig", "Binds", ["/invented:/somewhere"]),
    ("HostConfig", "Devices", [{}]), ("HostConfig", "MemorySwap", 0),
    ("HostConfig", "SecurityOpt", ["seccomp=unconfined"]), ("HostConfig", "PidMode", "host"),
    ("Config", "User", "0"), ("Config", "Env", ["INVENTED_HOST_VALUE=1"]),
    ("Config", "AttachStderr", True),
])
def test_created_readback_fails_closed(pin, group, key, value):
    command = ["-I", "-B", "/opt/heocr/box_worker.py", "probe"]
    record = created(pin, command)
    box.verify_created(record, "c"*64, pin, ["LANG=C.UTF-8"], command)
    record[group][key] = value
    with pytest.raises(box.BoxError):
        box.verify_created(record, "c"*64, pin, ["LANG=C.UTF-8"], command)


@pytest.mark.parametrize("bad", [False, True])
def test_will_not_start_after_failed_inspect_and_always_removes(pin, monkeypatch, bad):
    docker = object.__new__(box.LocalDocker)
    docker.pin = pin
    monkeypatch.setattr(docker, "_preflight", lambda: ["LANG=C.UTF-8"])
    actions = []

    def call(args, **kwargs):
        actions.append(args[0] if args[0] == "create" else args[1])
        if args[0] == "create":
            return b"c"*64
        if args[1] == "inspect":
            record = created(pin, ["-I", "-B", "/opt/heocr/box_worker.py", "probe"])
            if bad:
                record["Mounts"] = [{"Type": "bind", "Destination": "/invented"}]
            return json.dumps([record]).encode()
        return b""

    def stream(*_):
        actions.append("start")
        raise box.BoxError("invented worker failure")

    monkeypatch.setattr(docker, "_call", call)
    monkeypatch.setattr(docker, "_stream", stream)
    with pytest.raises(box.BoxError):
        docker._run("probe", "", b"{}", 16)
    assert actions == (["create", "inspect", "rm"] if bad else ["create", "inspect", "start", "rm"])


def test_stream_bounds_bytes_and_time_without_docker(monkeypatch):
    docker = object.__new__(box.LocalDocker)
    docker.environment = {}
    docker.command = [sys.executable, "-c", "import sys;sys.stdout.buffer.write(sys.stdin.buffer.read())"]
    assert docker._stream("invented", b"sample", 10) == b"sample"
    with pytest.raises(box.BoxError, match="output limit"):
        docker._stream("invented", b"sample"*1000, 10)
    monkeypatch.setattr(box, "WALL_SECONDS", 0.1)
    docker.command = [sys.executable, "-c", "from time import sleep;sleep(5)"]
    with pytest.raises(box.BoxError, match="wall-clock"):
        docker._stream("invented", b"sample", 10)


@pytest.mark.parametrize("key,value", [("interfaces", ["eth0", "lo"]), ("cap_eff", 1), ("no_new_privs", 0),
                                        ("seccomp", 0), ("root_write_denied", False), ("unreachable", [False]),
                                        ("host_paths_absent", [False])])
def test_probe_needs_inside_box_isolation_evidence(key, value):
    spec = {"host_paths": ["/invented"], "targets": [["host.docker.internal", 39251]]}
    record = {"schema": "hdoc_e_box_probe.v1", "interfaces": ["lo"], "cap_eff": 0, "no_new_privs": 1,
              "seccomp": 2, "root_write_denied": True, "unreachable": [True], "host_paths_absent": [True]}
    assert box.validate_probe(record, spec) == record
    with pytest.raises(box.BoxError, match="isolation probe"):
        box.validate_probe(record | {key: value}, spec)


def test_untrusted_archive_never_accepts_paths_or_unpinned_bytes(pin):
    source = sha256(b"invented source").hexdigest()
    payload = b"%PDF-1.7\ninvented test marker"
    receipt = {"schema": "hdoc_e_box_export.v1", "source_sha256": source, "versions": pin.versions,
               "fonts_sha256": pin.fonts_sha256, "chains": {"libreoffice": {"status": "exported",
                   "sha256": sha256(payload).hexdigest(), "pages": 1, "text_sha256": "c"*64,
                   "marks": dict.fromkeys(box.MARK_KEYS, 0)},
                   "chromium": {"status": "failed"}}}
    for extra in (None, "../invented.pdf", "browser.pdf", "native.pdf"):
        output = BytesIO()
        if extra == "native.pdf":
            with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
                archive.writestr("receipt.json", json.dumps(receipt))
                archive.writestr("native.pdf", payload)
        else:
            with ZipFile(output, "w") as archive:
                archive.writestr("receipt.json", json.dumps(receipt))
                archive.writestr("native.pdf", payload)
                if extra:
                    archive.writestr(extra, payload)
        if extra:
            with pytest.raises(box.BoxError):
                box.decode_export(output.getvalue(), pin, source)
        else:
            assert box.decode_export(output.getvalue(), pin, source) == (receipt, {"libreoffice": payload})
            with pytest.raises(box.BoxError, match="export pin"):
                box.decode_export(output.getvalue(), pin, "d"*64)


def test_worker_executes_all_three_routes_without_a_host_producer(pin, tmp_path, monkeypatch):
    tools = {name: str(tmp_path / name) for name in worker.TOOLS}
    for tool in tools.values():
        (tmp_path / tool).touch()
    fonts = tmp_path / "fonts.sha256"
    fonts.write_bytes(b"invented font inventory")
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(worker, "TOOLS", tools)
    monkeypatch.setattr(worker, "FONT_MANIFEST", fonts)
    monkeypatch.setattr(worker, "TEX_CACHE", cache)
    versions = {**pin.versions, "pandoc": "invented Pandoc", "tectonic": "invented Tectonic"}
    pin = box.ImagePin(pin.image_id, pin.platform, pin.engine, pin.desktop, versions, sha256(fonts.read_bytes()).hexdigest())
    steps = []

    def call(args, home, timeout, *, capture=False):
        if args[0] == "/usr/bin/pdfinfo":
            return b"Creator: invented\nPages:           1\n"
        if args[0] == "/usr/bin/pdftotext":
            (home / "extracted.txt").write_bytes(b"invented text\x0c")
            return b""
        if args[0] == "/usr/bin/pdfimages":
            return b"page num type width height\n  1  0 image 17 19 rgb\n"
        tool, = (name for name, path in tools.items() if path == args[0])
        if capture:
            return versions[tool].encode()
        steps.append(tool)
        if tool == "libreoffice":
            ext = "pdf" if worker.PDF_FILTER in args else "html"
            profile = home / "profile" / "user" / "registrymodifications.xcu"
            assert b"DisableMacrosExecution" in profile.read_bytes()
            (home / f"source.{ext}").write_bytes(b"%PDF-1.7" if ext == "pdf" else b"<html></html>")
        if tool == "chromium":
            assert "--no-sandbox" in args and args[-1].endswith("source.html")
            (home / "browser.pdf").write_bytes(b"%PDF-1.7")
        if tool == "tectonic":
            assert {"--only-cached", "--untrusted"} <= set(args)
            (home / "document.pdf").write_bytes(b"%PDF-1.7")

    monkeypatch.setattr(worker, "_call", call)
    payload = b"invented source"
    receipt, pdfs = box.decode_export(worker.export(payload, "docx", True), pin, sha256(payload).hexdigest())
    assert steps == ["libreoffice", "libreoffice", "chromium", "pandoc", "tectonic"]
    assert set(receipt["chains"]) == set(pdfs) == set(box.PDFS)
    assert {row["pages"] for row in receipt["chains"].values()} == {1}
    assert {row["text_sha256"] for row in receipt["chains"].values()} == {sha256(b"invented text\x0c").hexdigest()}
    assert {row["marks"]["mac_marks"] for row in receipt["chains"].values()} == {1}


@pytest.mark.parametrize("change,status", [(None, "repeatable"), ("pages", "different_pages"),
                                           ("text_sha256", "different_text"), ("failed", "producer_failed")])
def test_two_fresh_exports_compare_text_and_pages(tmp_path, monkeypatch, change, status):
    path = tmp_path / "invented.docx"
    office(path)
    source = path.read_bytes()
    docker = object.__new__(box.LocalDocker)
    calls = []

    def export(suffix, payload):
        calls.append((suffix, payload))
        # PDF bytes can differ because of metadata. Native and browser page counts may also differ from each other.
        lane = {"status": "exported", "pages": 2, "text_sha256": "f"*64, "sha256": str(len(calls))*64}
        browser = lane | {"pages": 1}
        if len(calls) == 2 and change:
            if change == "failed":
                browser = {"status": "failed"}
            else:
                browser[change] = 3 if change == "pages" else "e"*64
        return {"chains": {"libreoffice": lane, "chromium": browser}}, {"libreoffice": b"LO", "chromium": b"Chrome"}

    monkeypatch.setattr(docker, "run_fixture", export)
    report, pdfs = docker.repeat_docx_fixture(source)
    assert calls == [("docx", source), ("docx", source)]
    assert report["chains"] == {"libreoffice": "repeatable", "chromium": status}
    assert report["repeat_passed"] is (change is None)
    assert report["pages"] == (2 if change is None else None)
    assert bool(pdfs) is (change is None)


def test_canaries_use_invented_payloads_and_need_matching_positive_controls(tmp_path, pin):
    folder = tmp_path / "run"
    plan = prepare(folder, "http://host.docker.internal:39251")
    assert set(plan) == set(CASES)
    with ZipFile(folder / "fixtures" / "macro.odt") as archive:
        assert MACRO_MARKER.encode() in archive.read("Basic/Standard/Marker.xml")
    assert (folder / "outside" / "mac.png").is_file()
    closed = {name: {"sha256": case["sha256"], "image_id": pin.image_id, "required_exports": 2,
                     **dict.fromkeys(OBSERVABLES, 0)} for name, case in plan.items()}
    assert not evaluate(plan, pin.image_id, closed, {})["passed"]
    positive = {name: {**closed[name], case["positive"]: 1} for name, case in plan.items() if case["positive"]}
    assert evaluate(plan, pin.image_id, closed, positive)["passed"]
    tampered = deepcopy(positive)
    tampered["network.html"]["sha256"] = "0"*64
    with pytest.raises(box.BoxError, match="Positive observation"):
        evaluate(plan, pin.image_id, closed, tampered)
    closed["network.html"]["listener_hits"] = 1
    with pytest.raises(box.BoxError, match="Closed canary"):
        evaluate(plan, pin.image_id, closed, positive)


def test_closed_collection_needs_no_host_pdf_reader_or_docker(tmp_path, pin):
    folder = tmp_path / "run"
    plan = prepare(folder, "http://host.docker.internal:39251")

    class FakeClosed:
        def __init__(self, pin):
            self.pin = pin

        def run_fixture(self, suffix, payload):
            routes = {"chromium"} if suffix == "html" else box.REQUIRED
            row = {"status": "exported", "marks": dict.fromkeys(box.MARK_KEYS, 0)}
            return {"source_sha256": sha256(payload).hexdigest(), "chains": dict.fromkeys(routes, row)}, {}

    observations = collect_closed(folder, plan, FakeClosed(pin), lambda: 0)
    assert set(observations) == set(CASES)
    assert observations["plain.docx"]["required_exports"] == 2
    assert observations["inside.html"]["required_exports"] == 1
    assert not evaluate(plan, pin.image_id, observations, {})["passed"]


def test_inside_control_is_an_explicit_fixture_only_worker_action(pin, monkeypatch):
    docker = object.__new__(box.LocalDocker)
    docker.pin = pin
    actions = []

    def run(action, suffix, payload, limit):
        actions.append((action, suffix, payload, limit))
        return b"invented archive"

    def decode(raw, image, digest, *, html=False):
        assert raw == b"invented archive" and image == pin and html
        assert digest == sha256(worker.INSIDE_FIXTURE).hexdigest()
        return {"source_sha256": digest}, {}

    monkeypatch.setattr(docker, "_run", run)
    monkeypatch.setattr(box, "decode_export", decode)
    docker.inside_control()
    assert actions == [("inside-control", "", worker.INSIDE_FIXTURE, box.MAX_STREAM)]
