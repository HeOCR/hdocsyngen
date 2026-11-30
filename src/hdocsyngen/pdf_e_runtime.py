"""Route-specific controls for amendment 5. Only socket metadata leaves Word."""

from __future__ import annotations

from contextlib import contextmanager
import re
import socketserver
from threading import Event, Thread
import time
from urllib.parse import urlsplit

from . import producers
from .pdf_e_safety import FetchAttempt, IsolationError, quiet_run


CHROME_OFFLINE = (
    "--proxy-bypass-list=<-loopback>", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
    "--disable-quic", "--dns-prefetch-disable",
    "--disable-extensions", "--no-pings", "--disable-crash-reporter",
    "--disable-features=AutofillServerCommunication,MediaRouter,OptimizationHints,NetworkTimeServiceQuerying",
)
CHROME_SERVICE_HOSTS = frozenset({"accounts.google.com", "clients2.google.com", "www.google.com", "www.gstatic.com"})
WORD_DISCLOSURE = (
    "Word's network access wasn't blocked; the documents were screened so they can't ask "
    "for outside content. Word's own connections to its maker weren't prevented."
)


class _DeniedRequest(socketserver.BaseRequestHandler):
    def handle(self):
        self.server.attempts += 1
        self.request.settimeout(1)
        try:
            request = self.request.recv(4096).split(b"\r\n", 1)[0].decode("ascii", errors="replace").split()
            if len(request) >= 2:
                try:
                    host = urlsplit(("//" if request[0] == "CONNECT" else "") + request[1]).hostname
                except ValueError:
                    host = None
                if host in CHROME_SERVICE_HOSTS:
                    self.server.service_attempts += 1
            self.request.sendall(b"HTTP/1.1 502 Blocked\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        except OSError:
            pass


@contextmanager
def denying_proxy():
    # Dedicated endpoint for this export. It never resolves or forwards.
    with socketserver.TCPServer(("127.0.0.1", 0), _DeniedRequest) as server:
        server.attempts = 0
        server.service_attempts = 0
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def chrome_print(source, out):
    with denying_proxy() as proxy:
        address, port = proxy.server_address
        flags = (f"--proxy-server=http://{address}:{port}", *CHROME_OFFLINE)
        try:
            with producers.command_scope(quiet_run):
                result = producers.chrome_convert(source, out, network_flags=flags)
        finally:
            if proxy.attempts != proxy.service_attempts:
                raise FetchAttempt("fetch_attempt")
        result["network"] = {"mode": "chrome_only_denying_proxy", "requests_forwarded": 0,
                             "service_requests_denied": proxy.service_attempts,
                             "native_sandbox": True}
        return result


def _word_pids():
    rows = quiet_run(["/bin/ps", "-axo", "pid=,ppid=,comm="], 5).stdout.splitlines()
    children, word = [], set()
    for row in rows:
        pieces = row.split(None, 2)
        if len(pieces) != 3:
            continue
        pid, parent, path = pieces
        children.append((pid, parent))
        if path.startswith(str(producers.WORD_APP) + "/"):
            word.add(pid)
    while new := {pid for pid, parent in children if parent in word} - word:
        word |= new
    return sorted(word, key=int)


def _word_sockets():
    import subprocess

    pids = _word_pids()
    if not pids:
        return []
    result = subprocess.run(["/usr/sbin/lsof", "-nP", "-a", "-p", ",".join(pids), "-i", "-F", "pcPnT"],
                            timeout=5, capture_output=True, text=True, errors="replace")
    if result.returncode not in {0, 1} or result.stderr.strip():
        raise IsolationError("Word socket observation unavailable")
    pid = protocol = ""
    records = []
    for line in result.stdout.splitlines():
        if line.startswith("p"):
            pid = line[1:]
        elif line.startswith("P"):
            protocol = line[1:]
        elif line.startswith("n"):
            records.append((pid, protocol, line[1:]))
    return records


@contextmanager
def observe_word():
    observed = set()
    errors = []
    started = time.monotonic()
    stops = Event()
    observation = {"method": "ordinary-user lsof", "poll_interval_s": .15,
                   "disclosure": WORD_DISCLOSURE, "samples": 0}
    observed.update(_word_sockets())
    observation["samples"] += 1

    def sample():
        while not stops.is_set():
            try:
                observed.update(_word_sockets())
                observation["samples"] += 1
            except Exception:
                errors.append(True)
            stops.wait(.15)

    worker = Thread(target=sample, daemon=True)
    worker.start()
    try:
        yield observation
    finally:
        stops.set()
        worker.join()
        observed.update(_word_sockets())
        if errors:
            raise IsolationError("Word socket observation incomplete")
        observation["duration_s"] = round(time.monotonic() - started, 2)
        observation["endpoints"] = [list(r) for r in sorted(observed)]
        observation["samples"] += 1


def require_disconnected_word_host():
    """The Apple event has no printing-versus-online selector on this build."""
    interfaces = quiet_run(["/sbin/ifconfig", "-a"], 5).stdout
    name = ""
    has_loopback = False
    for line in interfaces.splitlines():
        if line and not line[0].isspace():
            name = line.split(":", 1)[0]
            has_loopback |= name == "lo0"
            if name != "lo0" and re.search(r"<[^>]*\b(?:UP|RUNNING),[^>]*\b(?:UP|RUNNING)\b", line):
                raise IsolationError("Published Word export requires a disconnected Mac")
        elif name != "lo0" and line.lstrip().startswith(("inet ", "inet6 ", "status: active")):
            raise IsolationError("Published Word export requires a disconnected Mac")
    if not has_loopback:
        raise IsolationError("Cannot verify disconnected Mac for published Word export")


def word_print(source, out, *, published):
    if published:
        require_disconnected_word_host()
    with observe_word() as observation, producers.command_scope(quiet_run):
        receipt = producers.word_convert(source, out, outputs=("pdf",), timeout=90, safe_open=True,
                                         verify_existing_options=published)
    if published:
        require_disconnected_word_host()

    import fitz

    with fitz.open(out / receipt["outputs"]["pdf"]["path"]) as pdf:
        signature = pdf.metadata.get("producer") or ""
    if not re.match(r"^macOS Version .* Quartz PDFContext$", signature):
        raise IsolationError("Word export lacks this Mac's Quartz PDF producer signature")
    receipt["local_pdf_witness"] = {"command": "AppleScript save as file format format PDF",
                                    "pdf_producer": signature,
                                    "disconnected_host_verified": published}
    receipt["network_observation"] = observation
    return receipt
