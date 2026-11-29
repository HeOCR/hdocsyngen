# PDF-D E · our PDF exports of published documents

This chain takes an already selected, SHA-pinned DOCX/ODT list. It runs Word's native PDF export, LibreOffice Writer's native PDF export, and LibreOffice Writer HTML export followed by Chrome print. Each admitted document passes all three. The optional Pandoc-to-LaTeX chain is absent.

Keep sources, HTML, PDFs, references, detailed receipts and reader outputs on the export Mac. Only aggregate JSON leaves that session. E findings apply to our PDF exports of published documents. HeOCR's born-digital route was developed using hdocsyngen and D-bench documents from some of the same producers.

## Offline boundary

Use a dedicated macOS export session under a machine-wide PF network sandbox. The operator provisions PF independently. The runner queries it using non-interactive privileged pfctl read access. Its active filter must consist of the sole rule “block drop quick all”, with zero active states and working IPv4 and IPv6 loopback denial. Keep that policy in force for the whole session. A quiet isolated host avoids conflating unrelated traffic with a fetch.

The runner verifies isolation before opening the source list and again around every producer and verifier subprocess. A blocked packet during a command fails the document with no fallback. A firewall or producer-pin change aborts the batch. The machine-wide filter covers the native Word process and app helpers while leaving each application's own sandbox in place.

The package preflight refuses active content, macros, remote templates, linked images, fetching field codes and refreshable fields before opening the source. Word opens read-only with automation macros forced off and link updates on open disabled and read back. The runner requests print-update settings and independently excludes refreshable fields and active links from Word inputs. LibreOffice uses fresh profiles with macros, field and link refresh disabled. The browser step accepts static local HTML and its own emitted local bitmap assets. A refused source or browser intermediate has no alternative conversion path.

## First acceptance run on made-up files

Use the approved local app builds and lock the helper dependencies with the T adapter. This command uses the repository's synthetic-only adapter for the initial rehearsal.

    python -m pip install -e '.[readback]'
    scratch="$HOME/temp/heocr/downloads/pdf-d-e-acceptance"
    mkdir -p "$scratch"
    python tests/pdf_e_fixtures.py "$scratch/fixtures"
    hdocsyngen pdf-d-e pin --scope synthetic --adapter tests/pdf_e_fixture_adapter.py --out "$scratch/chain-pin.json"
    hdocsyngen pdf-d-e run --input-list "$scratch/fixtures/selection.json" --list-sha256 LIST_SHA \
      --chain-pin "$scratch/chain-pin.json" --chain-pin-sha256 PIN_SHA --source-root "$scratch/fixtures" \
      --adapter tests/pdf_e_fixture_adapter.py --out "$scratch/receipt"

Replace LIST_SHA and PIN_SHA with the printed SHA-256 values. Expected acceptance output is two admitted sources and one rejection each for external template, linked image, split fetch field and macro. Each admitted source produces all three native lane PDFs. Run this rehearsal on the actual isolated host that will handle the chosen list. The output directory must be new.

## Chosen source list and verification adapter

After eval accepts the made-up rehearsal and the lead gives GO, pass an hdoc_pdf_d_e_inputs.v1 object with scope “published”, integer seed, lead_go and eval_acceptance record IDs, and documents in preselected order. Entries are id (opaque), file (relative local path), and sha256 (exact source bytes). Bind the whole list by SHA-256. Generate a separate published-scope chain pin from the accepted T adapter and its pinned settings before exporting the first chosen file. The local receipts bind app versions, fonts, driver and adapter digests, safety policy and output digests.

The runner invokes the adapter with Python and the arguments --source SOURCE --pdf PDF under the same network sandbox. The adapter reports a single JSON object using T's accepted source-only extractor and exact pairing code, including the same verification OCR when the text layer fails its check.

- eligible_words and matched_words are counts from T's registered comparison. A match of exactly 60% passes.
- method is text_layer or verification_ocr.
- substituted_fonts lists substitutions for the private receipt.

Bind checker dependencies, OCR executable, model and T settings through the adapter's accepted revision. The fixture adapter uses a simple known-source check for the made-up rehearsal.

The runner independently renders every page for integrity, checks painted glyph IDs for missing-glyph artifacts, enforces 1–40 pages and applies the adapter's 60% count threshold. The private manifest records reasons by chain and retains source, step, asset and PDF digests. The published-scope runner prints aggregate counts and stable failure classes. A document with any chain failure is omitted from the admitted set.
