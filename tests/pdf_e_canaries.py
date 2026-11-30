"""Live macOS canary rehearsal using only fixtures created in this script."""

from argparse import ArgumentParser
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from hdocsyngen import pdf_e, pdf_e_export, producers
from hdocsyngen.pdf_e_runtime import CHROME_OFFLINE, denying_proxy
from hdocsyngen.pdf_e_safety import quiet_run

from pdf_e_fixtures import canary_set


TOKEN = "CANARYINVENTEDHEOCR728"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aAN0AAAAASUVORK5CYII=")


@contextmanager
def listener():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.hits.append(self.path)
            content = PNG if self.path.endswith(".png") else TOKEN.encode()
            self.send_response(200)
            self.send_header("Content-Type", "image/png" if self.path.endswith(".png") else "text/plain")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.hits = []
        job = Thread(target=server.serve_forever, daemon=True)
        job.start()
        try:
            yield server, f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            job.join()


def run(root, tectonic_cache=None):
    import fitz

    root.mkdir(mode=0o700)
    adapter = Path(__file__).with_name("pdf_e_fixture_adapter.py").resolve()
    with listener() as (server, url), TemporaryDirectory(prefix=".a8-canary-", dir=root) as directory:
        bridge = Path(directory)
        local = bridge/"canary.txt"
        local.write_text(TOKEN, encoding="utf-8")
        image = bridge/"canary.png"
        rgb = bytes((71, 27, 219))
        fitz.Pixmap(fitz.csRGB, 8, 8, rgb * 64, False).save(image)
        pool = canary_set(root/"fixtures", url, local.as_uri(), image.as_uri())
        screened = root/"screen.json"
        pdf_e.screen(pool, pdf_e.digest(pool), pool.parent, screened)
        ledger = json.loads(screened.read_bytes())
        assert {row["file"] for row in ledger["kept"]} == {"plain.docx", "plain.odt"}
        assert len(ledger["dropped"]) == 17 and not server.hits
        chosen = root/"selected.json"
        chosen.write_bytes(pdf_e.json_bytes({"schema": pdf_e.INPUT_SCHEMA, "scope": "synthetic", "seed": 7,
                "screen_sha256": pdf_e.digest(screened), "documents": ledger["kept"]}))
        pin = root/"chain-pin.json"
        pdf_e_export.pin(adapter, "synthetic", pin, tectonic_cache)
        pdf_e_export.run(chosen, pdf_e.digest(chosen), pin, pdf_e.digest(pin), pool.parent, adapter,
                         root/"accepted", screened, pdf_e.digest(screened))
        assert not server.hits
        receipt = json.loads((root/"accepted"/"manifest.json").read_bytes())
        text_checks = required_checked = 0
        for item in receipt["documents"]:
            for chain, lane in item["chains"].items():
                if not lane["passed"]:
                    continue
                pin_pdf = lane["steps"][-1]["outputs"]["pdf"]
                path = root/"accepted"/item["id"]/chain/pin_pdf["path"]
                assert pdf_e.digest(path) == pin_pdf["sha256"]
                with fitz.open(path) as document:
                    assert TOKEN not in "".join(page.get_text() for page in document)
                text_checks += 1
                required_checked += chain in pdf_e_export.REQUIRED
        assert required_checked == 4 and receipt["summary"]["kept"] == 2

        # Positive fixtures exist only here and name only this loopback listener.
        def probe_browser(extra):
            with TemporaryDirectory(prefix="chrome-canary-") as home:
                quiet_run([str(producers.chrome_binary()), "--headless", "--disable-background-networking",
                           "--no-first-run", f"--user-data-dir={home}", "--dump-dom", *extra,
                           url + "/browser-positive"], 35)

        probe_browser(("--no-proxy-server",))
        chrome_hit = "/browser-positive" in server.hits
        before = len(server.hits)
        with denying_proxy() as proxy:
            _, port = proxy.server_address
            # Direct top-level navigation forces the same browser network stack
            # to exercise the deny proxy even on builds that block file-to-HTTP.
            try:
                probe_browser((f"--proxy-server=http://127.0.0.1:{port}", *CHROME_OFFLINE))
            except producers.ProducerError:
                pass
            chrome_denial = proxy.attempts > 0 and len(server.hits) == before
        with producers.command_scope(quiet_run):
            profile = pdf_e.LO_PROFILE.replace(b'name="Link" oor:op="fuse"><value>2',
                                               b'name="Link" oor:op="fuse"><value>0')
            producers.lo_convert(pool.parent/"odt-image.odt", root/"lo-positive", outputs=("pdf",),
                                 profile_settings=profile)
        lo_odt_hit = "/odt-image.png" in server.hits
        lo_html_hit = False
        if not lo_odt_hit:
            # Imported ODF can decline link updates by build. An unguarded
            # HTML import provides another actual positive for the LO process.
            positive = root/"unfiltered-lo.html"
            positive.write_text(f'<html><body><img src="{url}/lo-html-positive.png"></body></html>')
            with producers.command_scope(quiet_run):
                producers.lo_convert(positive, root/"lo-html-positive", outputs=("pdf",))
            lo_html_hit = "/lo-html-positive.png" in server.hits

        summary = receipt["summary"]
        report = {"schema": pdf_e_export.CANARY_SCHEMA, "scope": "synthetic",
                  "chain_identity": pdf_e_export.chain_identity(json.loads(pin.read_bytes())),
                  "accepted": summary["kept"], "pages": summary["pages"], "page_count_chain": summary["page_count_chain"],
                  "accepted_listener_hits": 0, "accepted_local_marker_hits": 0,
                  "screen_drops": len(ledger["dropped"]), "negative_pdf_checks": required_checked,
                  "all_pdf_checks": text_checks, "chrome_proxy_denial": chrome_denial,
                  "positive": {"browser_remote": chrome_hit, "libreoffice_remote": lo_odt_hit or lo_html_hit},
                  "extra_controls": {"libreoffice_odt": lo_odt_hit, "libreoffice_html": lo_html_hit},
                  "disclosure": summary["disclosure"]}
        if tectonic_cache is not None:
            report["optional_passed_on_admitted"] = summary["optional"]["passed_on_admitted"]
            report["optional_disclosure"] = summary["optional"]["disclosure"]
        (root/"canary-receipt.json").write_bytes(pdf_e.json_bytes(report))
        print(json.dumps(report, sort_keys=True))
        return not (chrome_denial and all(report["positive"].values())
                    and (tectonic_cache is None or report["optional_passed_on_admitted"] == 2))


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--tectonic-cache", type=Path)
    args = parser.parse_args()
    raise SystemExit(run(args.root, args.tectonic_cache))
