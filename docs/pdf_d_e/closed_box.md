# PDF-D E local container rehearsal

This is a code-only implementation for invented fixtures. The original screen, export commands, and accepted pin stay intact. The [proposed measurement screen](measurement_screen.md) awaits eval's acceptance. Pool and chosen-file work require the registered reopening and lead approval.

## Boundary

Each attempt sends one document to a fresh local Docker Desktop container on stdin. Both required chains run there. Fixed-name PDF bytes and a small receipt return on stdout. The host reads individual entries with size and hash checks. Docker bind mounts are read-only or read-write, so stdin/stdout keeps the host output path inaccessible. [Docker bind mounts](https://docs.docker.com/engine/storage/bind-mounts/)

The runner sends `--pull never`, `--network none`, a read-only root with one bounded tmpfs, no host mounts or devices, a numeric non-root user, all capabilities dropped, no new privileges, private namespaces, and memory, swap, CPU, PID, file, and wall limits. It uses a local Unix socket, checks the Docker Desktop and Engine versions and built-in seccomp profile, and verifies the created container with `docker container inspect` before it attaches stdin or starts. Readback requires `runc`, no custom cgroup parent, and no sysctls. The worker records observable Linux isolation facts. The host removes the container on completion or failure. The policy relies on Docker Desktop's VM and kernel. [Docker run](https://docs.docker.com/engine/containers/run/) · [Docker seccomp](https://docs.docker.com/engine/security/seccomp/)

The PID cap is 256 Linux tasks, including threads. The rehearsal's Chromium build hit the earlier 128-task cap on a plain invented page.

LibreOffice uses a fresh profile with macros, links, and fields disabled. The required chains are LibreOffice native PDF and LibreOffice HTML printed by headless Chromium on Linux. Chromium runs without its own sandbox inside this box. The optional Pandoc → Tectonic chain uses the image's verified cache in temporary storage, with Pandoc's sandbox and Tectonic's untrusted, cache-only mode. Output and software versions are bound to the pinned local image ID. Browser and optional chain PDFs can look different from what the publisher sees.

Writer also imports DOCX fields as generic fields to preserve the stored result during import. Its regular HTML export can emit a generic field's instruction and internal delimiters alongside that result. Before Chromium prints, the worker keeps the stored value of a flat, delimited field and drops its instruction and delimiters from the intermediate HTML. If delimiters remain, for example in a nested or split field, the browser export fails. The source DOCX stays byte-identical. The invented field-open control disables generic import so the same input still shows a recomputation when that one guard is opened. [LibreOffice import configuration](https://github.com/LibreOffice/core/blob/libreoffice-7.4.7.2/officecfg/registry/schema/org/openoffice/Office/Common.xcs)

Word is not among our export chains. Both required chains use LibreOffice to read the source file.

## Repeat exports

`LocalDocker.repeat_docx_fixture` screens an invented DOCX and exports the exact same bytes twice in separate fresh containers. Each attempt runs both required chains and the optional chain when pinned. In the box, Poppler records the PDF page count and the SHA-256 of `pdftotext` UTF-8 output with Unix line endings and page breaks. The text stays in the box. Each chain must match its own previous page count and text digest. The byte hashes may differ. One required failure or mismatch withholds both required outputs. The page denominator is the first LibreOffice native export. Optional failures or differences stay separate from the required comparison. Other render, glyph coverage, 60% source match, and release checks remain separate.

DOCX is the only input to this repeat lane. ODT and raw HTML remain invented isolation controls.

## Build inputs and runtime pin

The Containerfile and installer live at `docker/pdf_e/`. The recipe requires a Debian-compatible base by manifest digest and a private `vendor/` directory in the build context. The directory contains `debs/*.deb` for LibreOffice Writer, Chromium, Python 3, Poppler tools, Fontconfig, open fonts with Hebrew coverage, and their dependencies. The optional bundle adds the Pandoc package, a Tectonic executable for the selected architecture and `tectonic-cache/`. Include every file in `vendor/SHA256SUMS` and pass that manifest's exact SHA-256 as `BUNDLE_SHA256`. Preserve the package versions and hashes, including the base digest, with the recipe. The install stage has no network and records the installed package and font inventories in the image.

Before a rehearsal, freeze the Dockerfile, installer, worker, base digest and package/font receipts. `ImagePin` takes the locally loaded image ID (`sha256:…`), platform, Engine and Desktop versions, exact producer version strings, and image font-manifest SHA-256. A tag alone never selects the runtime. Keep the rehearsal receipts with the exact image and source pins.

## Canary handoff

Fixture preparation and evidence validation require neither Docker nor an office producer. From a checkout with the package on `PYTHONPATH`, run:

```sh
python tests/pdf_e_box_canaries.py prepare /local/invented-canary-dir --listener http://host.docker.internal:39251
```

That writes an invented fixture roster, exact payload hashes, and separate invented local resources. Every generated case is scheduled closed. The roster also includes subdocuments, linked OLE, frames, mail merge, DDE, chart data, and an ODT local image. The local fixture references use fixed paths in the container's tmpfs. An additional HTML case references an invented Mac path and runs closed only. The local image has a distinct 17×19 pixel signature. The harmless ODT test macro changes only its own document text.

After GO, `rehearse DIRECTORY --socket SOCKET --image-pin IMAGE_PIN.json --mac-address MAC_LAN_IPV4 --gateway DOCKER_GATEWAY_IPV4` generates hashed fixtures and runs the probes and paired controls. Supply the current Mac LAN and Docker gateway IPv4 addresses. The launcher creates a fresh internal bridge and an image-pinned listener that binds only its private bridge address. The exact same DNS name and IP are probed from the closed box and the opened test bridge. The opened probe must produce one listener request per target. Both arms check `/Users`, `/host_mnt`, `/run/desktop`, the Docker socket paths, and an invented Mac path. Neither arm mounts anything from the host.

The closed probe also attempts TCP connections to `host.docker.internal`, the supplied gateway and Mac LAN addresses on port 8765, and an outside IP and name on port 443. The receipt records these five destinations and their results as closed-only targets with no positive control. The opened probe tests only the internal listener by name and IP.

Probe receipts list all interfaces and separately list those whose Linux `IFF_UP` flag is set. Some Docker Desktop kernels list dormant tunnel interfaces even under `--network none`. The closed check requires loopback to be the only active interface and all seven TCP attempts to fail. The opened check requires an active non-loopback interface and the same two internal listener requests.

The same-image controls open one guard per trial. Network controls join the internal bridge, file controls expose one invented referenced tmpfs file, and profile controls enable link updates, field updates or macros independently. The link-profile pair stages the same file in both arms. The inside positive opens only the hard-coded invented resource and accepts exactly the matching HTML fixture. The launcher records test listener counts and Poppler's in-box marker counts and writes `probe.json`, `closed.json`, `positive.json`, `control-code.json`, and the summary. Quiet paired controls are inconclusive. The summary lists them alongside any failed closed checks. A completed rehearsal with either returns nonzero and keeps its receipts. It also accounts for closed-only fixtures such as inert VBA/ActiveX parts, an unserved DDE field, literal addresses and the Mac-path negative. Made-up closed PDFs are available for independent inspection after the rehearsal.
