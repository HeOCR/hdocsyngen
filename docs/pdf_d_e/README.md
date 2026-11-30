# PDF-D E · our PDF exports of published documents

E takes a source pool, screens its original DOCX and ODT bytes, and exports the seeded selection through native Word, native LibreOffice, and LibreOffice HTML followed by Chrome print. A document is admitted when all three chains pass. Keep sources, HTML, PDFs, reference data and detailed receipts on the Mac. Findings apply to our exports of published documents. HeOCR's born-digital route was developed using hdocsyngen and D-bench documents from some of the same producers.

## Screen the pool before selection

Use a SHA-256-pinned JSON pool with schema hdoc_pdf_d_e_pool.v1, scope synthetic or published, and ordered documents with opaque id, file relative to the local source root, and exact sha256.

    hdocsyngen pdf-d-e screen --pool pool.json --pool-sha256 POOL_SHA \
      --source-root /local/source/root --out screen.json

The screen reads the pool and leaves every source byte in place. It rejects macros and ActiveX, external relationships apart from ordinary hyperlinks, imported content and loadable embeds, unknown or external fields, active ODF equivalents and stray web, file or UNC addresses. It joins split Word instructions and validates each nested field. The internal allowlist covers page and section counters, cross-references, sequences, contents, notes, form text and ordinary hyperlinks. The ledger pins code, source hashes and the pool. Only its eligible rows enter the seeded selection. Screen stdout carries aggregate counts by reason.

The seeded selection uses schema hdoc_pdf_d_e_inputs.v1, the same scope, an integer seed, screen_sha256, and chosen documents copied from the keep ledger. For a published run, also bind eval_acceptance and lead_go record IDs. A published Word run requires a separate word_go record ID for the owner's explicit consent.

## Pin and run the chains

    python -m pip install -e '.[readback]'
    hdocsyngen pdf-d-e pin --scope synthetic --adapter tests/pdf_e_fixture_adapter.py --out chain-pin.json
    hdocsyngen pdf-d-e run --input-list selection.json --list-sha256 LIST_SHA \
      --screen-ledger screen.json --screen-sha256 SCREEN_SHA \
      --chain-pin chain-pin.json --chain-pin-sha256 PIN_SHA \
      --source-root /local/source/root --adapter tests/pdf_e_fixture_adapter.py --out receipt

Replace the three SHA placeholders with exact readbacks. Generate a separate published pin using the accepted T adapter before the first chosen export. The pin binds app versions, fonts, code and route controls. Repeat --chain libreoffice and --chain browser to stage those lanes independently while Word is held. A partial run carries chain-level receipts and admits zero E documents.

- **LibreOffice** uses a fresh profile with macros, field and link refresh disabled. Both the native PDF and HTML steps run inside a process sandbox that denies IPv4 and IPv6 and allows local Unix IPC. The runner probes both denied families.
- **Chrome** keeps its built-in sandbox. Its proxy setting points at a local endpoint that never forwards, including for loopback URLs. Resolver, DNS prefetch and QUIC settings deny other normal network paths used by the print session. Chrome's known startup service probes are counted and denied locally. An unexpected proxy request fails the export. The unchanged HTML intermediate must contain static markup, local emitted bitmap assets, and zero remote addresses. A source's ordinary hyperlink can therefore pass preselection and still cause the browser chain to drop it if LibreOffice emits the address.
- **Word** opens screened files read-only through the native AppleScript PDF save. It leaves account and security settings alone. Published Word requires explicit owner GO and readback of the existing macros-off and field/link-refresh-off settings before opening. The Apple event on this Mac lacks a local/online selector, so the published route also requires a disconnected host and checks the macOS Quartz PDF producer signature after saving. It also runs an invented cached REF witness with the same pinned call and stops before opening the chosen list in Word if the cached value changes. The invented online rehearsal verifies the signature and socket observation; that evidence does not establish the behavior of an online Word export of a chosen file. Each Word receipt records the exact call, observed socket endpoints from ordinary-user lsof, sample count, and whether disconnection was verified. Socket polling can miss brief connections.

Word's network access wasn't blocked; the documents were screened so they can't ask for outside content. Word's own connections to its maker weren't prevented.

## Acceptance rehearsal and scoring adapter

    scratch="$HOME/temp/heocr/downloads/pdf-d-e-acceptance"
    mkdir -p "$scratch"
    python tests/pdf_e_canaries.py "$scratch/amendment5"

The harness creates invented OOXML/ODF files, a loopback listener, and an invented local canary file. It screens the risk fixtures before selection, exports the two clean inputs, and checks zero listener hits and zero canary text in the six clean PDFs. It exercises positive controls with the guard off only on its own invented material and records which controls provoked a fetch. Treat a quiet positive as inconclusive. The separate REF witness is a run-readiness check. This Mac refreshed the cached REF in the invented witness, so real Word remains held even after the format and canary smoke.

The published adapter comes from the accepted T verifier. It uses the source-only extractor and T's identical 60% check, including the same verification OCR where the text layer fails. Invoke it via Python with --source SOURCE --pdf PDF. It returns one JSON object with eligible_words, matched_words, method (text_layer or verification_ocr), and substituted_fonts. The fixture-only adapter has a simple known-source check. Pin the published adapter and its OCR model, dependencies and settings together.

The runner checks rendered pages, missing-glyph evidence and 1–40 pages, then applies the adapter's word threshold. Per-document files and detailed socket metadata stay local. Stdout carries aggregate counts and stable drop reasons.
