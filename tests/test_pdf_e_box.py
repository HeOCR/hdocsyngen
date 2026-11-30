"""Transport, policy and fixture tests which never invoke Docker or producers."""

from base64 import b64encode
from copy import deepcopy
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from hdocsyngen import pdf_e_box as box, pdf_e_box_worker as worker
import pdf_e_box_canaries as canaries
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
                           "Runtime": "runc", "CgroupParent": "", "Sysctls": None,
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
    with pytest.raises(ValueError, match="invented bridge"):
        box.create_args(pin, "invented", "export", "docx", network="host")
    with pytest.raises(ValueError, match="other guards closed"):
        box.create_args(pin, "invented", "fixture-control", "docx", network="heocr-e-test-" + "a"*32)
    with pytest.raises(ValueError, match="pinned local"):
        box.ImagePin("latest", pin.platform, pin.engine, pin.desktop, pin.versions, pin.fonts_sha256)


def test_real_constructor_checks_local_socket_without_docker(pin, monkeypatch):
    monkeypatch.setattr(box.sys, "platform", "darwin")
    monkeypatch.setenv("DOCKER_HOST", "invented-nonlocal-endpoint")
    with TemporaryDirectory(prefix="heocr-socket-", dir="/tmp") as scratch, socket.socket(socket.AF_UNIX) as listener:
        path = Path(scratch) / "box.sock"
        listener.bind(str(path))
        docker = box.LocalDocker(path, pin)
        assert docker.command == ["docker", "--host", f"unix://{path.resolve()}"]
        assert "DOCKER_HOST" not in docker.environment
        path = Path(scratch) / "not-a-socket"
        path.touch()
        with pytest.raises(box.BoxError, match="local Docker Unix socket"):
            box.LocalDocker(path, pin)


@pytest.mark.parametrize("group,key,value", [
    ("HostConfig", "NetworkMode", "bridge"), ("HostConfig", "ReadonlyRootfs", False),
    ("HostConfig", "CapAdd", ["SYS_ADMIN"]), ("HostConfig", "Binds", ["/invented:/somewhere"]),
    ("HostConfig", "Devices", [{}]), ("HostConfig", "MemorySwap", 0), ("HostConfig", "PidsLimit", 0),
    ("HostConfig", "SecurityOpt", ["seccomp=unconfined"]), ("HostConfig", "PidMode", "host"),
    ("Config", "User", "0"), ("Config", "Env", ["INVENTED_HOST_VALUE=1"]),
    ("Config", "AttachStderr", True),
    ("HostConfig", "Runtime", "invented runtime"), ("HostConfig", "CgroupParent", "another cgroup"),
    ("HostConfig", "Sysctls", {"invented.sysctl": "1"}),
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


@pytest.mark.parametrize("key,value", [("up_interfaces", ["eth0", "lo"]), ("interfaces", ["gre0"]),
                                        ("cap_eff", 1), ("no_new_privs", 0),
                                        ("seccomp", 0), ("root_write_denied", False), ("unreachable", [False]),
                                        ("host_paths_absent", [False])])
def test_probe_needs_inside_box_isolation_evidence(key, value):
    spec = {"host_paths": ["/invented"], "targets": [["host.docker.internal", 39251]]}
    record = {"schema": "hdoc_e_box_probe.v2", "interfaces": ["gre0", "lo"], "up_interfaces": ["lo"],
              "cap_eff": 0, "no_new_privs": 1,
              "seccomp": 2, "root_write_denied": True, "unreachable": [True], "host_paths_absent": [True]}
    assert box.validate_probe(record, spec) == record
    with pytest.raises(box.BoxError, match="isolation probe"):
        box.validate_probe(record | {key: value}, spec)


@pytest.mark.parametrize("result", [{}, {"gateway": False}, {"gateway": 1}])
def test_probe_requires_every_closed_only_result_to_be_true(result):
    spec = {"host_paths": [], "targets": [], "no_control_targets": {"gateway": ["192.0.2.1", 8765]}}
    record = {"schema": "hdoc_e_box_probe.v2", "interfaces": ["lo"], "up_interfaces": ["lo"],
              "cap_eff": 0, "no_new_privs": 1,
              "seccomp": 2, "root_write_denied": True, "unreachable": [], "host_paths_absent": []}
    assert box.validate_probe(record | {"no_control_unreachable": {"gateway": True}}, spec)
    with pytest.raises(box.BoxError, match="Closed-only isolation probe"):
        box.validate_probe(record | {"no_control_unreachable": result}, spec)


def test_opened_probe_rejects_unpaired_targets_before_launch():
    docker = object.__new__(box.LocalDocker)
    spec = {"no_control_targets": {"gateway": ["192.0.2.1", 8765]}}
    with pytest.raises(box.BoxError, match="paired test targets"):
        docker._open_probe(json.dumps(spec).encode(), "invented")


def test_closed_only_probe_sends_no_payload(monkeypatch):
    @contextmanager
    def connect(address, *, timeout):
        assert address == ("192.0.2.1", 8765) and timeout == 1
        yield

    monkeypatch.setattr(worker.socket, "create_connection", connect)
    assert worker._unreachable(["192.0.2.1", 8765], record_hit=False) is False


def test_bridge_events_keep_ready_and_hits_from_the_same_stream_chunk():
    reader, writer = os.pipe()
    with os.fdopen(reader, "rb") as stream, os.fdopen(writer, "wb", buffering=0) as sender:
        sender.write(b'{"ready":"172.19.0.2"}\n{"hit":"/__probe"}\n{"hit":"/__probe"}\n')
        events = box._ListenerEvents(stream)
        events.drain(0.1)
        assert events.address == "172.19.0.2"
        events.drain(0)
        assert events.hits == ["/__probe", "/__probe"]


def test_listener_binds_its_private_test_address_only(monkeypatch, capsys):
    monkeypatch.setattr(worker.socket, "gethostbyname", lambda _: "172.19.0.2")

    class Server:
        def __init__(self, address, handler):
            assert address == ("172.19.0.2", box.CONTROL_PORT)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def serve_forever(self, poll_interval):
            pass

    monkeypatch.setattr(worker, "HTTPServer", Server)
    worker.listener({})
    assert json.loads(capsys.readouterr().out) == {"ready": "172.19.0.2"}
    monkeypatch.setattr(worker.socket, "gethostbyname", lambda _: "0.0.0.0")
    with pytest.raises(ValueError, match="private test network"):
        worker.listener({})


def test_single_file_control_preserves_bytes_and_never_stages_an_unreferenced_path(monkeypatch, tmp_path):
    root = tmp_path / "in-box"
    monkeypatch.setattr(worker, "CONTROL_ROOT", root)
    source = f'<iframe src="{(root / "local.html").as_uri()}"></iframe>'.encode()
    asset = b"Invented resource content."

    def export(payload, suffix, optional, *, guard):
        assert payload == source and suffix == "html" and not optional and guard == "closed"
        assert {file.name for file in root.iterdir()} == {"local.html"}
        assert (root / "local.html").read_bytes() == asset
        return b"invented PDF envelope"

    monkeypatch.setattr(worker, "export", export)
    packet = {"fixture": b64encode(source).decode(), "guard": "closed",
              "files": {"local.html": b64encode(asset).decode()}}
    assert worker.fixture_control(packet, "html", False) == b"invented PDF envelope"
    monkeypatch.setattr(worker, "CONTROL_ROOT", tmp_path / "different-in-box")
    with pytest.raises(ValueError, match="only the referenced invented file"):
        worker.fixture_control(packet, "html", False)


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


@pytest.mark.parametrize("guard, generic", [("closed", b"true"), ("fields", b"false"), ("links", b"true"),
                                           ("macros", b"true")])
def test_writer_keeps_cached_field_results_in_browser_input(tmp_path, monkeypatch, guard, generic):
    source = tmp_path / "source.docx"
    source.write_bytes(b"invented source")

    def call(args, home, timeout):
        profile = (home / "profile/user/registrymodifications.xcu").read_bytes()
        assert (b'name="ForceImportWWFieldsAsGenericFields" oor:op="fuse"><value>'
                + generic + b"</value>") in profile
        (home / "source.html").write_bytes(b"<p>before \x07SUBJECT\x03cached value\x08 after</p>")

    monkeypatch.setattr(worker, "_call", call)
    result = worker.libreoffice(source, tmp_path / "out", "html", guard)
    assert result.read_bytes() == b"<p>before cached value after</p>"
    assert source.read_bytes() == b"invented source"


@pytest.mark.parametrize("fields", [b"\x07SUBJECT\x03no end", b"\x07SUBJECT\x03<span>styled</span>\x08"])
def test_writer_refuses_unhandled_generic_field_markup(tmp_path, monkeypatch, fields):
    source = tmp_path / "source.docx"

    def call(args, home, timeout):
        (home / "source.html").write_bytes(b"<p>" + fields + b"</p>")

    monkeypatch.setattr(worker, "_call", call)
    with pytest.raises(ValueError, match="Unsupported generic field markup"):
        worker.libreoffice(source, tmp_path / "out", "html")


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
    assert (folder / "outside" / "local.png").is_file()
    assert {file.name for file in (folder / "fixtures").iterdir()} == set(plan)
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
    failed = evaluate(plan, pin.image_id, closed, {})
    assert not failed["passed"]
    assert failed["closed_failures"] == {"network.html": ["listener_hits"]}
    assert "network.html" in failed["inconclusive"]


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

        def _fixture_control(self, suffix, payload, guard, files):
            assert guard == "closed" and set(files) == {"local.odt"}
            return self.run_fixture(suffix, payload)[0]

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


def test_rehearsal_generates_closed_and_opened_observations(pin, monkeypatch, tmp_path):
    root = tmp_path / "run"
    calls = []

    class Events:
        address = "172.19.0.2"

        def __init__(self):
            self.hits = []

        def drain(self, timeout):
            pass

    class FakeDocker:
        def __init__(self, socket_path, image):
            self.pin = image
            self.events = Events()

        @contextmanager
        def _test_network(self):
            yield "invented-bridge"

        @contextmanager
        def _listen_invented(self, network, name, assets):
            assert network == "invented-bridge" and set(assets) >= {"/image", "/odt-section.odt"}
            self.by_hash = {sha256(file.read_bytes()).hexdigest(): file.name for file in (root / "fixtures").iterdir()}
            yield self.events

        def probe(self, spec):
            self.spec = json.loads(spec)
            assert set(box.HOST_PATHS) <= set(self.spec["host_paths"])
            assert self.spec["no_control_targets"] == {
                "docker_host": ["host.docker.internal", box.CONTROL_PORT],
                "gateway": ["192.0.2.1", box.CONTROL_PORT],
                "mac_lan": ["192.0.2.2", box.CONTROL_PORT],
                "outside_address": ["1.1.1.1", 443],
                "outside_name": ["example.com", 443],
            }
            return {"unreachable": [True, True], "no_control_unreachable": dict.fromkeys(box.NO_CONTROL_TARGETS, True)}

        def _open_probe(self, spec, network):
            assert json.loads(spec) == {key: self.spec[key] for key in ("host_paths", "targets")}
            assert network == "invented-bridge"
            self.events.hits.extend(["/__probe", "/__probe"])
            return {"unreachable": [False, False]}

        def _receipt(self, suffix, payload, guard):
            digest = sha256(payload).hexdigest()
            name = self.by_hash[digest]
            calls.append((guard, name))
            marks = dict.fromkeys(box.MARK_KEYS, 0)
            if guard != "closed" and CASES[name] in marks:
                marks[CASES[name]] = 1
            routes = {"chromium"} if suffix == "html" else box.REQUIRED
            return {"source_sha256": digest, "chains": dict.fromkeys(routes, {"status": "exported", "marks": marks})}

        def run_fixture(self, suffix, payload):
            return self._receipt(suffix, payload, "closed"), {}

        def _network_control(self, suffix, payload, network):
            assert network == "invented-bridge"
            name = self.by_hash[sha256(payload).hexdigest()]
            self.events.hits.append(canaries.NETWORK_PATHS[name])
            return self._receipt(suffix, payload, "network")

        def _fixture_control(self, suffix, payload, guard, files):
            name = self.by_hash[sha256(payload).hexdigest()]
            if name in canaries.LOCAL_FILES:
                assert guard == "closed" and set(files) == {canaries.LOCAL_FILES[name]}
                return self._receipt(suffix, payload, "file")
            assert set(files) == ({"local.odt"} if name == "link-update.odt" else set())
            return self._receipt(suffix, payload, guard)

        def inside_control(self):
            return self._receipt("html", worker.INSIDE_FIXTURE, "inside")

    monkeypatch.setattr(canaries, "LocalDocker", FakeDocker)
    summary = canaries.run_rehearsal(root, tmp_path / "invented.sock", pin,
                                    mac_address="192.0.2.2", gateway="192.0.2.1")
    assert summary["passed"]
    assert {name for guard, name in calls if guard == "closed"} == set(CASES)
    proof = json.loads((root / "probe.json").read_bytes())
    assert proof["closed_listener_hits"] == 0
    assert proof["opened_listener_hits"] == 2
    assert set(proof["spec"]["no_control_targets"]) == box.NO_CONTROL_TARGETS
    assert proof["closed"]["no_control_unreachable"] == dict.fromkeys(box.NO_CONTROL_TARGETS, True)
    assert "no_control_unreachable" not in proof["opened"]
    assert (root / "positive.json").is_file() and (root / "control-code.json").is_file()
