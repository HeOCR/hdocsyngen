# PDF-D E local container rehearsal

This is a code-only implementation for invented fixtures. The original screen, export commands, and accepted pin stay intact. The [proposed measurement screen](measurement_screen.md) awaits eval's acceptance. Pool and chosen-file work require the registered reopening and lead approval.

## Boundary

Each attempt sends one document to a fresh local Docker Desktop container on stdin. Both required chains run there. Fixed-name PDF bytes and a small receipt return on stdout. The host reads individual entries with size and hash checks. Docker bind mounts are read-only or read-write, so stdin/stdout keeps the host output path inaccessible. [Docker bind mounts](https://docs.docker.com/engine/storage/bind-mounts/)

The runner sends `--pull never`, `--network none`, a read-only root with one bounded tmpfs, no host mounts or devices, a numeric non-root user, all capabilities dropped, no new privileges, private namespaces, and memory, swap, CPU, PID, file, and wall limits. It uses a local Unix socket, checks the Docker Desktop and Engine versions and built-in seccomp profile, and verifies the created container with `docker container inspect` before it attaches stdin or starts. The worker records observable Linux isolation facts. The host removes the container on completion or failure. The policy relies on Docker Desktop's VM and kernel. [Docker run](https://docs.docker.com/engine/containers/run/) · [Docker seccomp](https://docs.docker.com/engine/security/seccomp/)

LibreOffice uses a fresh profile with macros, links, and fields disabled. The required chains are LibreOffice native PDF and LibreOffice HTML printed by headless Chromium on Linux. Chromium runs without its own sandbox inside this box. The optional Pandoc → Tectonic chain uses the image's verified cache in temporary storage, with Pandoc's sandbox and Tectonic's untrusted, cache-only mode. Output and software versions are bound to the pinned local image ID. Browser and optional chain PDFs can look different from what the publisher sees.

Word is not among our export chains. Both required chains use LibreOffice to read the source file.

## Repeat exports

`LocalDocker.repeat_docx_fixture` screens an invented DOCX and exports the exact same bytes twice in separate fresh containers. Each attempt runs both required chains and the optional chain when pinned. In the box, Poppler records the PDF page count and the SHA-256 of `pdftotext` UTF-8 output with Unix line endings and page breaks. The text stays in the box. Each chain must match its own previous page count and text digest. The byte hashes may differ. One required failure or mismatch withholds both required outputs. The page denominator is the first LibreOffice native export. Optional failures or differences stay separate from the required comparison. Other render, glyph coverage, 60% source match, and release checks remain separate.

DOCX is the only input to this repeat lane. ODT and raw HTML remain invented isolation controls.

## Build inputs and runtime pin

The Containerfile and installer live at `docker/pdf_e/`. The recipe requires a Debian-compatible base by manifest digest and a private `vendor/` directory in the build context. The directory contains `debs/*.deb` for LibreOffice Writer, Chromium, Python 3, Poppler tools, Fontconfig, open fonts with Hebrew coverage, and their dependencies. The optional bundle adds the Pandoc package, a Tectonic executable for the selected architecture and `tectonic-cache/`. Include every file in `vendor/SHA256SUMS` and pass that manifest's exact SHA-256 as `BUNDLE_SHA256`. Preserve the package versions and hashes, including the base digest, with the recipe. The install stage has no network and records the installed package and font inventories in the image.

Before a rehearsal, freeze the Dockerfile, installer, worker, base digest and package/font receipts. `ImagePin` takes the locally loaded image ID (`sha256:…`), platform, Engine and Desktop versions, exact producer version strings, and image font-manifest SHA-256. A tag alone never selects the runtime. The code and commands in this PR have not been exercised against a Docker daemon. Build, pull and run only after the timing hold is lifted.

## Canary handoff

Fixture preparation and evidence validation require neither Docker nor an office producer. From a checkout with the package on `PYTHONPATH`, run:

```sh
python tests/pdf_e_box_canaries.py prepare /local/invented-canary-dir --listener http://host.docker.internal:39251
```

That writes an invented fixture roster, exact payload hashes, and separate invented local resources. The roster includes ordinary DOCX and ODT controls, network images and links, local-file includes, a field, macro-bearing fixtures, and raw Chromium HTML references. The local image has a distinct 17×19 pixel signature. The harmless ODT test macro changes only its own document text. The DOCX macro-part fixture is structural and cannot by itself witness DOCX macro execution.

After GO, `run-closed DIRECTORY --socket SOCKET --image-pin IMAGE_PIN.json --mac-address MAC_IPV4 --gateway GATEWAY_IPV4` starts the invented listener, generates hashed fixtures, and runs the box probe and closed canaries. The probe tests loopback, the Mac's LAN address, the gateway, the Docker host name, and an outside address and name. Poppler records marker counts in the box and the Mac listener records request counts. This writes `probe.json`, `closed.json`, and `positive-inside.json` beside the generated `cases.json`.

The inside positive opens only an invented tmpfs resource at `/tmp/heocr-canary-inside.html` and accepts exactly the matching hard-coded HTML fixture. Other opened-guard observations still need a reviewed fixture-only control execution using the same pinned image. The `verify` phase reads separate closed and combined positive observation JSON files. Each maps the fixture basename to `sha256`, `image_id`, `listener_hits`, `mac_marks`, `image_marks`, and `macro_marks`. Plain controls also record `required_exports`. A positive must bind the same payload and image and show the expected signal. Missing or quiet positives remain inconclusive. A successful `run-closed` collection is partial evidence until `verify` succeeds.
