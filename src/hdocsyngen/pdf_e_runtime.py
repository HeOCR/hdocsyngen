"""Chrome network controls for the PDF-D E exporter."""

from __future__ import annotations

from contextlib import contextmanager
import socketserver
from threading import Thread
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
# The accepted screening module retains these imports in its pinned bytes.
WORD_DISCLOSURE = "Word is not among our export chains. Both required chains use LibreOffice to read the source file."
WORD_FIELDS_DISCLOSURE = ""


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


def _word_retired(*_args, **_kwargs):
    raise IsolationError("Word is outside this PDF-D E registration")


require_disconnected_word_host = _word_retired
word_print = _word_retired
word_field_witness = _word_retired
word_outside_witness = _word_retired
