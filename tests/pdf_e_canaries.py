"""Live macOS canary rehearsal using only fixtures created in this script."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import sys

from hdocsyngen import pdf_e, producers
from hdocsyngen.pdf_e_runtime import CHROME_OFFLINE, denying_proxy, word_field_witness, word_outside_witness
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


def run(root):
    import fitz

    root.mkdir(mode=0o700)
    adapter = Path(__file__).with_name("pdf_e_fixture_adapter.py").resolve()
    with listener() as (server, url), TemporaryDirectory(prefix=".e5-canary-", dir=producers.WORD_WORKDIR) as directory:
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
        pdf_e.pin(adapter, "synthetic", pin)
        pdf_e.run(chosen, pdf_e.digest(chosen), pin, pdf_e.digest(pin), pool.parent, adapter, root/"accepted",
                  screened, pdf_e.digest(screened))
        assert not server.hits
        receipt = json.loads((root/"accepted"/"manifest.json").read_bytes())
        text_checks = 0
        for path in (root/"accepted").glob("*/*/*.pdf"):
            with fitz.open(path) as document:
                assert TOKEN not in "".join(page.get_text() for page in document)
            text_checks += 1
        assert text_checks == 6 and receipt["summary"]["kept"] == 2
        outside = word_outside_witness(root/"word-outside-witness", published=False)
        (root/"word-outside-witness"/"receipt.json").write_bytes(pdf_e.json_bytes(outside))
        field_witness = word_field_witness(root/"word-field-witness", published=False)
        (root/"word-field-witness"/"receipt.json").write_bytes(pdf_e.json_bytes(field_witness))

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

        word_remote = {}
        for item in ("image", "template"):
            before = len(server.hits)
            # Bypass the screen only here, on the fixture authored above.
            with producers.command_scope(quiet_run):
                producers.word_convert(pool.parent/f"{item}.docx", root/f"word-{item}-positive",
                                       outputs=("pdf",), timeout=20, safe_open=True)
            word_remote[item] = f"/{item}" in server.hits[before:]

        local_hit = False
        try:
            directory = root/"word-local-image-positive"
            with producers.command_scope(quiet_run):
                got = producers.word_convert(pool.parent/"local-image.docx", directory,
                                             outputs=("pdf",), timeout=15, safe_open=True)
            with fitz.open(directory/got["outputs"]["pdf"]["path"]) as pdf:
                for page in pdf:
                    for item in page.get_images():
                        pix = fitz.Pixmap(pdf, item[0])
                        if pix.n >= 3 and all(abs(a-b) <= 6 for a,b in zip(pix.pixel(0,0), rgb)):
                            local_hit = True
        except producers.ProducerError:
            pass
        report = {"accepted": receipt["summary"]["kept"], "accepted_local_marker_hits": 0,
                  "accepted_listener_hits": 0, "screen_drops": len(ledger["dropped"]),
                  "negative_pdf_checks": text_checks, "chrome_proxy_denial": chrome_denial,
                  "positive": {"browser_remote": chrome_hit, "libreoffice_remote": lo_odt_hit or lo_html_hit,
                               "word_remote_image": word_remote["image"], "word_remote_template": word_remote["template"]},
                  "extra_controls": {"libreoffice_odt": lo_odt_hit, "libreoffice_html": lo_html_hit,
                                     "word_local_image": local_hit},
                  "word_fields": field_witness["internal"],
                  "word_outside": {key: value for key, value in outside.items() if key != "receipt"}}
        (root/"canary-receipt.json").write_bytes(pdf_e.json_bytes(report))
        print(json.dumps(report, sort_keys=True))
        return not (chrome_denial and all(report["positive"].values()))


if __name__ == "__main__":
    raise SystemExit(run(Path(sys.argv[1])))
