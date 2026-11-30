# PDF-D E · our LibreOffice-based PDF exports of published Hebrew documents

E takes a source pool, screens its original DOCX and ODT bytes, and exports the seeded selection through LibreOffice native PDF and LibreOffice HTML followed by Chrome print. A document is admitted when both required chains pass. Count its pages from the LibreOffice native PDF. Keep sources, intermediates, PDFs, reference data and detailed receipts on the Mac.

Word is not among our export chains. Both required chains use LibreOffice to read the source file.

Use the claim wording “on our LibreOffice-based PDF exports of published Hebrew documents (chains: LibreOffice native PDF and LibreOffice HTML → Chrome print).” The E figure covers the two required chains. If T is below its registered minimum, no claim-bearing part covers Word-made PDFs. HeOCR's born-digital route was developed using hdocsyngen and D-bench documents from some of the same producers.

## Screen the pool before selection

Use a SHA-256-pinned JSON pool with schema hdoc_pdf_d_e_pool.v1, scope synthetic or published, and ordered documents with opaque id, file relative to the local source root, and exact sha256.

    hdocsyngen pdf-d-e screen --pool pool.json --pool-sha256 POOL_SHA \
      --source-root /local/source/root --out screen.json

For published pools, include screen_acceptance with eval's record ID in record and the exact screening recipe hash map in recipe_sha256. The screen checks this before resolving or reading a published source. The selection is bound to the same accepted ledger.

The screen leaves every source byte in place. For DOCX it reads the package content-type defaults and overrides, parses each allowed XML role, and follows the root relationship to the actual Word main story. Internal relationship targets must resolve to a declared part of the required kind. For ODT it binds the standard document parts and allowed resources through the package manifest. A second declaration, unknown part, unexpected extension or XML root, undeclared target, or binary signature mismatch drops the source. Binary content is restricted to the listed raster and unobfuscated font types. Only declared relationship IDs, verified ODF package assets and fragment anchors can back loading attributes. Bare absolute, home-relative and parent-relative paths are rejected outside package declarations and validated internal targets. [Microsoft OPC overview](https://learn.microsoft.com/en-us/previous-versions/windows/desktop/opc/packages-overview) · [OASIS OpenDocument packages](https://docs.oasis-open.org/office/OpenDocument/v1.3/OpenDocument-v1.3-part2-packages.html)

The package screen rejects macros and ActiveX, external relationships apart from ordinary hyperlinks, imported content and loadable embeds, unknown or external fields, active ODF equivalents and stray web, file or UNC addresses. It joins split Word instructions and validates each nested field. The internal allowlist covers page and section counters, cross-references, sequences, contents, notes, form text and ordinary hyperlinks. The ledger pins code, source hashes and the pool. Only its eligible rows enter the seeded selection. Screen stdout carries aggregate counts by reason.

The seeded selection uses schema hdoc_pdf_d_e_inputs.v1, the same scope, an integer seed, screen_sha256, and chosen documents copied from the keep ledger. For a published run, also bind eval_acceptance and lead_go record IDs. Leave word_go unset. The accepted screen stays in pdf_e.py, pdf_e_safety.py and pdf_e_package.py. The CLI uses pdf_e_export.py for chain pinning and export.

## Pin and run the chains

    python -m pip install -e '.[readback]'
    hdocsyngen pdf-d-e pin --scope synthetic --adapter tests/pdf_e_fixture_adapter.py --out chain-pin.json
    hdocsyngen pdf-d-e run --input-list selection.json --list-sha256 LIST_SHA \
      --screen-ledger screen.json --screen-sha256 SCREEN_SHA \
      --chain-pin chain-pin.json --chain-pin-sha256 PIN_SHA \
      --source-root /local/source/root --adapter tests/pdf_e_fixture_adapter.py --out receipt

Replace the three SHA placeholders with exact readbacks. Before any chosen export, publish a `--scope published` pin using the accepted T adapter. The pin binds app versions, fonts, code and route controls. Supply `--canary-receipt PATH --canary-sha256 SHA` for the successful invented rehearsal on the same pinned chains. The runner checks the pin and the rehearsal before resolving the selection. It runs both required chains on each document unless it stops that document on an outside fetch attempt.

- **LibreOffice** uses a fresh profile with macros, field and link refresh disabled. Both the native PDF and HTML steps run inside a process sandbox that denies IPv4 and IPv6 and allows local Unix IPC. The runner probes both denied families.
- **Chrome** keeps its built-in sandbox. Its proxy setting points at a local endpoint that never forwards, including for loopback URLs. Resolver, DNS prefetch and QUIC settings deny other normal network paths used by the print session. Chrome's known startup service probes are counted and denied locally. An unexpected proxy request fails the export. The unchanged HTML intermediate must contain static markup, local emitted bitmap assets, and zero remote addresses. A source's ordinary hyperlink can therefore pass preselection and still cause the browser chain to drop it if LibreOffice emits the address.
- **Optional Pandoc → Tectonic** is enabled by `--tectonic-cache PATH` when creating the chain pin. Pandoc reads DOCX or ODT directly, with its sandbox enabled. Both steps run inside the same network-denying process sandbox as LibreOffice. Tectonic uses only the pinned local cache, with shell escape disabled. Receipts pin both executables, the cache and the output dependencies. Pandoc's conversion to LaTeX can omit or rearrange content and change formatting. Report this chain's coverage and performance separately on E documents it passes. Its output and failures leave E admission and page counts unchanged.

## Acceptance rehearsal and scoring adapter

    scratch="$HOME/temp/heocr/downloads/pdf-d-e-acceptance"
    mkdir -p "$scratch"
    python tests/pdf_e_canaries.py "$scratch/amendment8"
    python tests/pdf_e_canaries.py "$scratch/amendment8-optional" --tectonic-cache /local/tex-cache
    python tests/pdf_e_loading_controls.py "$scratch/local-loading"

The harness creates invented OOXML/ODF files, a loopback listener, and an invented local canary file. It screens the risk fixtures before selection, exports the two clean inputs, and checks zero listener hits and zero canary text in the four required PDFs. The optional rehearsal checks both additional PDFs. It exercises positive controls with the guard off only on its own invented material and records which controls provoked a fetch. Treat a quiet positive as inconclusive. The local-loading harness tries absolute, home-relative and parent-relative forms with the guards on, then in separate, deliberately unguarded invented controls. It records canary loads, quiet runs and failed exports separately.

The published adapter comes from the accepted T verifier. It uses the source-only extractor and T's identical 60% check, including the same verification OCR where the text layer fails. Invoke it via Python with --source SOURCE --pdf PDF. It returns one JSON object with eligible_words, matched_words, method (text_layer or verification_ocr), and substituted_fonts. The fixture-only adapter has a simple known-source check. Pin the published adapter and its OCR model, dependencies and settings together.

The runner checks rendered pages, missing-glyph evidence and 1–40 pages per export, then applies the adapter's word threshold. Per-document files and detailed network receipts stay local. Stdout carries aggregate counts and stable drop reasons.
