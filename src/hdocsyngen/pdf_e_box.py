"""Local container transport for invented PDF-D E rehearsals."""

from base64 import b64encode
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
import selectors
import stat
import subprocess
import sys
from tempfile import TemporaryFile
from time import monotonic
from uuid import uuid4
from zipfile import BadZipFile, ZIP_STORED, ZipFile


USER = "65532:65532"
TMPFS = "rw,nosuid,nodev,noexec,size=384m,mode=1777"
MEMORY = 1536 * 1024**2
# The cgroup counts Chromium's threads as well as processes.
PIDS = 256
CPU = 1_000_000_000
MAX_SOURCE = 32 * 1024**2
MAX_PDF = 32 * 1024**2
MAX_RECEIPT = 16 * 1024
MAX_STREAM = 3 * MAX_PDF + MAX_RECEIPT + 4096
# Covers all route and inspection subprocess ceilings, including the optional lane.
WALL_SECONDS = 360
PDFS = {"libreoffice": "native.pdf", "chromium": "browser.pdf", "pandoc_latex": "pandoc.pdf"}
REQUIRED = frozenset({"libreoffice", "chromium"})
MARK_KEYS = frozenset({"mac_marks", "image_marks", "macro_marks"})
HOST_PATHS = ("/Users", "/host_mnt", "/run/desktop", "/var/run/docker.sock", "/run/docker.sock")
CONTROL_PORT = 8765
NO_CONTROL_TARGETS = frozenset({"docker_host", "gateway", "mac_lan", "outside_address", "outside_name"})
_ID = re.compile(r"[0-9a-f]{64}")
_IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")
_TEST_NETWORK = re.compile(r"heocr-e-test-[0-9a-f]{32}")


class BoxError(RuntimeError):
    """The container, its policy readback or an output failed verification."""


@dataclass(frozen=True)
class ImagePin:
    image_id: str
    platform: str
    engine: str
    desktop: str
    versions: dict[str, str]
    fonts_sha256: str

    def __post_init__(self):
        if (not _IMAGE_ID.fullmatch(self.image_id) or self.platform not in {"linux/arm64", "linux/amd64"}
                or not self.engine or not self.desktop.startswith("Docker Desktop")
                or not _ID.fullmatch(self.fonts_sha256)):
            raise ValueError("Expected a pinned local Docker Desktop image and environment")
        expected = {"libreoffice", "chromium"}
        if set(self.versions) & {"pandoc", "tectonic"}:
            expected |= {"pandoc", "tectonic"}
        if set(self.versions) != expected or not all(isinstance(v, str) and v for v in self.versions.values()):
            raise ValueError("Expected a complete tool-version pin")

    @property
    def optional(self) -> bool:
        return "tectonic" in self.versions


class _ListenerEvents:
    def __init__(self, stream):
        self.stream = stream
        self.buffer = b""
        self.address = None
        self.hits = []

    def drain(self, timeout: float) -> None:
        deadline = monotonic() + timeout
        with selectors.DefaultSelector() as ready:
            ready.register(self.stream, selectors.EVENT_READ)
            while True:
                while b"\n" in self.buffer:
                    line, self.buffer = self.buffer.split(b"\n", 1)
                    event = json.loads(line)
                    if set(event) == {"ready"} and self.address is None:
                        address = IPv4Address(event["ready"])
                        if address.is_loopback or address.is_unspecified or not address.is_private:
                            raise BoxError("Invented listener reported an invalid bridge IP")
                        self.address = str(address)
                        return
                    if (set(event) != {"hit"} or self.address is None or len(self.hits) >= 1024
                            or not isinstance(event["hit"], str) or len(event["hit"]) > 256):
                        raise BoxError("Invented listener emitted an invalid event")
                    self.hits.append(event["hit"])
                if len(self.buffer) > 4096:
                    raise BoxError("Invented listener event exceeds its limit")
                if not ready.select(max(0, deadline - monotonic())):
                    return
                block = os.read(self.stream.fileno(), 4096)
                if not block:
                    raise BoxError("Invented listener ended early")
                self.buffer += block


def create_args(pin: ImagePin, name: str, action: str, suffix: str = "", *, network: str = "none") -> list[str]:
    if network != "none" and (not _TEST_NETWORK.fullmatch(network) or action not in {"probe", "export", "listener"}):
        raise ValueError("Only the invented bridge may be opened, with other guards closed")
    if action == "listener" and network == "none":
        raise ValueError("The listener belongs on the invented bridge")
    if action == "export" and suffix in {"docx", "odt", "html"}:
        task = [action, suffix, "optional" if pin.optional and suffix != "html" else "required"]
    elif action in {"probe", "listener", "inside-control"} and not suffix:
        task = [action]
    elif action == "fixture-control" and suffix in {"docx", "odt", "html"}:
        task = [action, suffix, "optional" if pin.optional and suffix != "html" else "required"]
    else:
        raise ValueError("Unknown box action or invented fixture format")
    return ["create", "--name", name, "--rm", "--pull", "never", "--platform", pin.platform,
            "--network", network, "--runtime", "runc", "--read-only", "--tmpfs", f"/tmp:{TMPFS}",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
            "--user", USER, "--ipc", "private", "--cgroupns", "private",
            "--memory", str(MEMORY), "--memory-swap", str(MEMORY), "--cpus", "1",
            "--pids-limit", str(PIDS), "--ulimit", f"fsize={MAX_PDF}:{MAX_PDF}",
            "--log-driver", "none", "--restart", "no", "--no-healthcheck",
            "--interactive", "--attach", "stdin", "--attach", "stdout", "--workdir", "/tmp",
            "--entrypoint", "/usr/bin/python3", pin.image_id,
            "-I", "-B", "/opt/heocr/box_worker.py", *task]


def verify_created(record: dict, ident: str, pin: ImagePin, env: list[str], command: list[str],
                   *, network: str = "none") -> None:
    """Verify the daemon's created-container state before attaching or starting it."""
    host, config = record["HostConfig"], record["Config"]
    pins = {
        "NetworkMode": network, "ReadonlyRootfs": True, "CapDrop": ["ALL"],
        "SecurityOpt": ["no-new-privileges:true"], "Privileged": False,
        "IpcMode": "private", "CgroupnsMode": "private", "PidMode": "",
        "UTSMode": "", "UsernsMode": "", "PublishAllPorts": False, "AutoRemove": True,
        "Memory": MEMORY, "MemorySwap": MEMORY, "NanoCpus": CPU, "PidsLimit": PIDS,
        "Tmpfs": {"/tmp": TMPFS},
        "Runtime": "runc", "CgroupParent": "",
    }
    for key, expected in pins.items():
        if host.get(key) != expected:
            raise BoxError(f"Created container differs from policy: {key}")
    for field in ("Binds", "Mounts", "VolumesFrom", "CapAdd", "Devices", "DeviceRequests",
                  "DeviceCgroupRules", "Links", "ExtraHosts", "PortBindings", "GroupAdd", "Sysctls"):
        if host.get(field):
            raise BoxError(f"Created container has an unexpected setting: {field}")
    if any(mount.get("Type") != "tmpfs" or mount.get("Destination") != "/tmp" for mount in record["Mounts"]):
        raise BoxError("Created container has an unexpected mount")
    if (record.get("Id") != ident or record.get("Image") != pin.image_id
            or record.get("State", {}).get("Status") != "created"
            or config.get("User") != USER or config.get("Volumes") or config.get("Tty") is not False
            or config.get("WorkingDir") != "/tmp" or config.get("OpenStdin") is not True
            or config.get("AttachStdin") is not True
            or config.get("AttachStdout") is not True or config.get("AttachStderr") is not False
            or sorted(config.get("Env") or []) != sorted(env)
            or config.get("Entrypoint") != ["/usr/bin/python3"] or config.get("Cmd") != command
            or (config.get("Healthcheck") or {}).get("Test") != ["NONE"]
            or host.get("LogConfig", {}).get("Type") != "none"
            or host.get("RestartPolicy", {}).get("Name") != "no"
            or host.get("Ulimits") != [{"Name": "fsize", "Soft": MAX_PDF, "Hard": MAX_PDF}]):
        raise BoxError("Created container failed its execution, environment or limit readback")


class LocalDocker:
    """Docker Desktop only, using an explicit local Unix socket."""

    def __init__(self, socket: Path, pin: ImagePin):
        if sys.platform != "darwin":
            raise BoxError("This rehearsal is restricted to the Mac")
        socket = socket.resolve(strict=True)
        if not stat.S_ISSOCK(socket.stat().st_mode):
            raise BoxError("Expected a local Docker Unix socket")
        self.command = ["docker", "--host", f"unix://{socket}"]
        self.environment = {key: value for key, value in os.environ.items() if not key.startswith("DOCKER_")}
        self.pin = pin

    def _call(self, args: list[str], *, missing_ok: bool = False) -> bytes:
        try:
            result = subprocess.run([*self.command, *args], env=self.environment, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise BoxError("Docker control command did not complete") from None
        if result.returncode and not (missing_ok and b"No such container" in result.stderr):
            raise BoxError(f"Docker control command failed: {args[0]}")
        return result.stdout

    def _preflight(self) -> list[str]:
        server = json.loads(self._call(["version", "--format", "{{json .Server}}\n"]))
        security = json.loads(self._call(["info", "--format", "{{json .SecurityOptions}}\n"]))
        if (server.get("Version") != self.pin.engine or server.get("Platform", {}).get("Name") != self.pin.desktop
                or "name=seccomp,profile=builtin" not in security):
            raise BoxError("Docker Desktop, Engine or the default seccomp profile differs from the pin")
        image, = json.loads(self._call(["image", "inspect", self.pin.image_id]))
        if (image.get("Id") != self.pin.image_id or f"{image.get('Os')}/{image.get('Architecture')}" != self.pin.platform
                or image["Config"].get("Volumes")):
            raise BoxError("Pinned local image has the wrong identity, platform or volumes")
        return image["Config"].get("Env") or []

    def _stream(self, ident: str, payload: bytes, limit: int) -> bytes:
        # Disk-backed stdin needs no writer thread and is never mounted in the box.
        with TemporaryFile() as source:
            source.write(payload)
            source.seek(0)
            command = [*self.command, "start", "--attach", "--interactive", ident]
            with subprocess.Popen(command, env=self.environment, stdin=source, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL) as job, selectors.DefaultSelector() as ready:
                ready.register(job.stdout, selectors.EVENT_READ)
                deadline = monotonic() + WALL_SECONDS
                data = bytearray()
                try:
                    while True:
                        remaining = deadline - monotonic()
                        if remaining <= 0 or not ready.select(remaining):
                            raise BoxError("Container exceeded its wall-clock limit")
                        block = os.read(job.stdout.fileno(), min(65536, limit + 1 - len(data)))
                        if not block:
                            break
                        data.extend(block)
                        if len(data) > limit:
                            raise BoxError("Container exceeded its output limit")
                    if job.wait(timeout=max(0, deadline - monotonic())):
                        raise BoxError("Container worker did not complete")
                except (OSError, subprocess.TimeoutExpired):
                    raise BoxError("Container stream did not complete") from None
                finally:
                    if job.poll() is None:
                        job.kill()
                return bytes(data)

    @contextmanager
    def _created(self, action: str, suffix: str, *, network: str = "none", name: str | None = None):
        env = self._preflight()
        name = name or f"heocr-e-{uuid4().hex}"
        args = create_args(self.pin, name, action, suffix, network=network)
        try:
            ident = self._call(args).decode("ascii").strip()
            if not _ID.fullmatch(ident):
                raise BoxError("Docker returned an invalid container ID")
            record, = json.loads(self._call(["container", "inspect", ident]))
            verify_created(record, ident, self.pin, env, args[args.index(self.pin.image_id) + 1:], network=network)
            yield ident
        finally:
            self._call(["container", "rm", "--force", name], missing_ok=True)

    def _run(self, action: str, suffix: str, payload: bytes, limit: int, *, network: str = "none") -> bytes:
        with self._created(action, suffix, network=network) as ident:
            return self._stream(ident, payload, limit)

    @contextmanager
    def _test_network(self):
        name = f"heocr-e-test-{uuid4().hex}"
        ident = self._call(["network", "create", "--driver", "bridge", "--internal", name]).decode("ascii").strip()
        try:
            record, = json.loads(self._call(["network", "inspect", name]))
            if (not _ID.fullmatch(ident) or record.get("Id") != ident or record.get("Name") != name
                    or record.get("Internal") is not True or record.get("Driver") != "bridge"
                    or record.get("Containers")):
                raise BoxError("Invented listener network did not match its isolated bridge policy")
            yield name
        finally:
            self._call(["network", "rm", name])

    @contextmanager
    def _listen_invented(self, network: str, name: str, assets: dict):
        packet = json.dumps({path: [mime, b64encode(data).decode()] for path, (mime, data) in assets.items()}).encode()
        with self._created("listener", "", network=network, name=name) as ident, TemporaryFile() as source:
            source.write(packet)
            source.seek(0)
            with subprocess.Popen([*self.command, "start", "--attach", "--interactive", ident], env=self.environment,
                                  stdin=source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as job:
                try:
                    events = _ListenerEvents(job.stdout)
                    events.drain(20)
                    if events.address is None:
                        raise BoxError("Invented listener did not become ready")
                    yield events
                finally:
                    if job.poll() is None:
                        job.kill()

    def run_fixture(self, suffix: str, payload: bytes) -> tuple[dict, dict[str, bytes]]:
        """For invented canaries only. Production source admission is separate."""
        if not payload or len(payload) > MAX_SOURCE:
            raise BoxError("Invalid invented source size")
        stream = self._run("export", suffix, payload, MAX_STREAM)
        receipt, pdfs = decode_export(stream, self.pin, sha256(payload).hexdigest(), html=suffix == "html")
        receipt["box"] = {"image_id": self.pin.image_id, "platform": self.pin.platform,
                          "desktop": self.pin.desktop, "engine": self.pin.engine}
        return receipt, pdfs

    def _network_control(self, suffix: str, payload: bytes, network: str) -> dict:
        stream = self._run("export", suffix, payload, MAX_STREAM, network=network)
        receipt, _ = decode_export(stream, self.pin, sha256(payload).hexdigest(), html=suffix == "html")
        return receipt

    def _fixture_control(self, suffix: str, payload: bytes, guard: str, files: dict[str, bytes]) -> dict:
        if len(payload) > 128 * 1024 or any(len(data) > 128 * 1024 for data in files.values()) or len(files) > 1:
            raise BoxError("Invented control exceeds its staging limits")
        packet = {"fixture": b64encode(payload).decode(), "guard": guard,
                  "files": {name: b64encode(data).decode() for name, data in files.items()}}
        stream = self._run("fixture-control", suffix, json.dumps(packet).encode(), MAX_STREAM)
        receipt, _ = decode_export(stream, self.pin, sha256(payload).hexdigest(), html=suffix == "html")
        return receipt

    def repeat_docx_fixture(self, payload: bytes) -> tuple[dict, dict[str, bytes]]:
        """Compare two fresh-box exports of an invented DOCX."""
        from .pdf_e_measurement_screen import screen_docx

        screen_docx(payload)
        first, pdfs = self.run_fixture("docx", payload)
        second, _ = self.run_fixture("docx", payload)
        comparison = {}
        for chain, a in first["chains"].items():
            b = second["chains"][chain]
            if a["status"] != "exported" or b["status"] != "exported":
                status = "producer_failed"
            elif a["pages"] != b["pages"]:
                status = "different_pages"
            elif a["text_sha256"] != b["text_sha256"]:
                status = "different_text"
            else:
                status = "repeatable"
            comparison[chain] = status
        repeat_passed = all(comparison[chain] == "repeatable" for chain in REQUIRED)
        receipt = {"schema": "hdoc_e_box_repeat.v1", "repeat_passed": repeat_passed, "chains": comparison,
                   "pages": first["chains"]["libreoffice"]["pages"] if repeat_passed else None,
                   "attempts": [first, second]}
        return receipt, {chain: pdf for chain, pdf in pdfs.items() if repeat_passed and comparison[chain] == "repeatable"}

    def inside_control(self) -> dict:
        """Expose only the hard-coded invented resource in an otherwise closed box."""
        from .pdf_e_box_worker import INSIDE_FIXTURE

        digest = sha256(INSIDE_FIXTURE).hexdigest()
        result = self._run("inside-control", "", INSIDE_FIXTURE, MAX_STREAM)
        receipt, _ = decode_export(result, self.pin, digest, html=True)
        return receipt

    def probe(self, spec: bytes) -> dict:
        if len(spec) > MAX_RECEIPT:
            raise BoxError("Invalid probe specification size")
        payload = json.loads(spec)
        if not payload.get("host_paths") or not payload.get("targets"):
            raise BoxError("Probe needs invented host paths and listener targets")
        if not set(HOST_PATHS) <= set(payload["host_paths"]):
            raise BoxError("Probe does not check the required Mac and Docker paths")
        if set(payload.get("no_control_targets", {})) != NO_CONTROL_TARGETS:
            raise BoxError("Probe does not include the five closed-only targets")
        return validate_probe(json.loads(self._run("probe", "", spec, MAX_RECEIPT)), payload)

    def _open_probe(self, spec: bytes, network: str) -> dict:
        payload = json.loads(spec)
        if payload.get("no_control_targets"):
            raise BoxError("The opened probe can only reach paired test targets")
        record = json.loads(self._run("probe", "", spec, MAX_RECEIPT, network=network))
        return validate_probe(record, payload, opened=True)


def decode_export(raw: bytes, pin: ImagePin, source_sha256: str, *, html: bool = False) -> tuple[dict, dict[str, bytes]]:
    if len(raw) > MAX_STREAM:
        raise BoxError("Untrusted export stream is too large")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            names = {entry.filename for entry in entries}
            if (len(entries) != len(names) or not names <= {"receipt.json", *PDFS.values()}
                    or "receipt.json" not in names):
                raise BoxError("Unexpected names in container output")
            for entry in entries:
                limit = MAX_RECEIPT if entry.filename == "receipt.json" else MAX_PDF
                if (entry.flag_bits & 1 or entry.compress_type != ZIP_STORED or entry.file_size != entry.compress_size
                        or not 0 < entry.file_size <= limit):
                    raise BoxError("Invalid entry in container output")
            receipt = json.loads(archive.read("receipt.json"))
            chains = {"chromium"} if html else set(REQUIRED)
            if pin.optional and not html:
                chains.add("pandoc_latex")
            if (receipt["schema"] != "hdoc_e_box_export.v1" or receipt["source_sha256"] != source_sha256
                    or receipt["versions"] != pin.versions or receipt["fonts_sha256"] != pin.fonts_sha256
                    or set(receipt["chains"]) != chains):
                raise BoxError("Container output does not match the export pin")
            pdfs = {}
            for chain, info in receipt["chains"].items():
                if info == {"status": "failed"}:
                    continue
                path = PDFS[chain]
                payload = archive.read(path)
                if (not payload.startswith(b"%PDF-")
                        or set(info) != {"status", "sha256", "pages", "text_sha256", "marks"}
                        or info["status"] != "exported" or info["sha256"] != sha256(payload).hexdigest()
                        or type(info["pages"]) is not int or not 1 <= info["pages"] <= 40
                        or not _ID.fullmatch(info["text_sha256"])
                        or set(info["marks"]) != MARK_KEYS
                        or any(type(count) is not int or count < 0 for count in info["marks"].values())):
                    raise BoxError("Container output PDF failed its integrity check")
                pdfs[chain] = payload
            if names != {"receipt.json", *(PDFS[chain] for chain in pdfs)}:
                raise BoxError("Undeclared PDF in container output")
            return receipt, pdfs
    except (BadZipFile, KeyError, TypeError, ValueError, AttributeError):
        raise BoxError("Invalid container output stream") from None


def validate_probe(record: dict, spec: dict, *, opened: bool = False) -> dict:
    no_control = record.get("no_control_unreachable", {})
    if (not isinstance(no_control, dict) or no_control.keys() != spec.get("no_control_targets", {}).keys()
            or any(result is not True for result in no_control.values())):
        raise BoxError("Closed-only isolation probe failed")
    interfaces = record.get("interfaces", [])
    up_interfaces = record.get("up_interfaces", [])
    interface_ok = ("lo" in up_interfaces and len(up_interfaces) > 1) if opened else up_interfaces == ["lo"]
    if (record.get("schema") != "hdoc_e_box_probe.v2" or not interface_ok
            or not set(up_interfaces) <= set(interfaces)
            or record.get("cap_eff") != 0 or record.get("no_new_privs") != 1 or record.get("seccomp") != 2
            or record.get("root_write_denied") is not True
            or record.get("host_paths_absent") != [True] * len(spec["host_paths"])
            or record.get("unreachable") != [not opened] * len(spec["targets"])):
        raise BoxError("Inside-box isolation probe failed")
    return record
