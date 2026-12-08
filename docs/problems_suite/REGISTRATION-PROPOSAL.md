# Synthetic Hebrew problems regression suite v0.1

Eval accepted the family plan on December 8, 2026 in HeOCR/heocr-restricted-eval#3091. Registration is pending. The unit is one file. Format order below determines the format for each seed by taking its remainder modulo the number of formats. Every family uses seeds 0–49. The candidate manifest records the generator, dependencies, font, producer, SHA-256 for each input and reference, and the reservation check status. Keep the manifest and inputs private until release approval.

| Synthetic problem | Formats in seed rotation order | Per-file pass condition |
|---|---|---|
| bidi_runs | DOCX, PDF, PPTX | Exact authored mixed-script target span in logical order |
| bidi_punctuation | DOCX, PDF, PPTX | Exact target span, including the punctuation inside the Latin run |
| rtl_numbers | DOCX, PDF, XLSX | Exact formatted amounts and percentages in their RTL context or typed cell addresses |
| rtl_dates | DOCX, PDF, XLSX | Exact ISO date in the RTL span or typed date cell |
| hebrew_dates | DOCX, PDF | Exact Hebrew month date with its day and year |
| footnotes | DOCX, PDF | Exact note text, kind, anchor text, and attachment offset |
| endnotes | DOCX, PDF | Exact note text, kind, anchor text, and attachment offset |
| text_boxes | DOCX, PPTX, PDF | Both distinct text boxes with exact text, and authored order |
| text_box_order | DOCX, PDF | Exact box text and sequence between opening and trailing body |
| fields | DOCX, PDF | Both native fields and their cached values in DOCX, exact footer text for each rendered PDF page |
| tracked_insertions | DOCX | Accepted insertion appears, deleted text is absent |
| tracked_deletions | DOCX | Accepted text and move destination appear, deletion and move source are absent |
| rtl_tables | DOCX, PDF, XLSX | All target cells have exact text and logical coordinates |
| merged_cells | DOCX, PDF, XLSX | All target cells have exact spans, text and logical coordinates |
| numbered_lists | DOCX, PDF | Exact labels, levels, and list item text in order |
| columns | DOCX, PDF | Exact target blocks in authored column order |
| furniture | DOCX, PDF | Exact header, footer and target body text, with furniture excluded from body |
| broken_tounicode | PDF | Exact target text recovered on each correct page |
| mixed_scanned_pages | PDF | Exact target text on each page and correct digital/image-only page types |
| slide_shapes | PPTX, PDF | Exact text in distinct shapes and right-before-left reading order |

The primary pass rule in [problems_pass.py](../../src/hdocsyngen/problems_pass.py) collapses layout whitespace and removes bidi display controls. It preserves punctuation, signs, digits and case. Tool adapters supply text in logical order and any structure the reader reports. Missing target evidence fails the rule. Crashes, timeouts and empty output fail. An output that includes excluded revision text fails even if all accepted text is present. The tests in [test_problems_pass.py](../../tests/test_problems_pass.py) deliberately corrupt each family and format and include lifecycle failures. Eval reviews the adapter policy as well as the rule and canaries before benchmark reads.

Supplement the binary rule with `hdoc_measures_v1` where its approved version supports the output. Review text and reading order applicability on bidi, dates, boxes, columns, fields and PDF layer rows, cell applicability on tables and typed worksheets, and note/list/furniture applicability on corresponding rows. The adapter cannot infer missing structure from gold. Agree the exact adapter and measure commits and options with eval before running the comparison. Report synthetic passed / total by family and format. Pooled scores and confidence intervals are excluded.

## Reference verification

All text is invented. The `hdoc_tree.v1` source and `hdoc_gold.v1` model references keep their existing schemas. The per-file plan contains challenge properties and the proposed pass rule. For Office, native readback checks note anchors, table cells and spans, RTL and explicit column breaks, text boxes, shape positions, field codes and cached values, revision tags and pairing, or typed worksheet display values as appropriate.

For PDF, headless LibreOffice exports the native source. The verifier matches authored visual sequences to positioned visible glyphs, checks for ink and rejects clipping and unexpected font names. It checks physical table grids and merged spans, the two-column split, note anchors, text box and slide shape placement, and header/footer locations. PDF field values are checked at their actual page positions. Numbered-list labels must match the producer's positioned glyphs. Clean PDF drawing and structural audits are recorded before layer changes. Broken ToUnicode and image-only page faults then use hdocsyngen's PDF-D planting and rendering checks. Those families require exact page text recovery, with a page-type check for mixed scanned documents.

The dataset releases invented documents and their references under CC0. The PDF font is David Libre Regular under OFL-1.1, with exact file hash and embedded license evidence in the manifest. Source font binaries do not ship. Software and any embedded font keep their own licenses.

## Registration and release

Build the full candidate using a committed checkout, the named open font, the manifest's dependency versions, and the pinned LibreOffice build. Use the source check in required mode on the completed candidate with the configuration approved by eval:

```sh
PYTHONPATH=src python scripts/build_problems_suite.py build CANDIDATE --font DAVID_LIBRE_REGULAR
PYTHONPATH=src HDOCSYNGEN_OFFICIAL=1 HDOCSYNGEN_SOURCE_CHECK=PRIVATE_CONFIG \
  python scripts/build_problems_suite.py verify CANDIDATE --check-reservations
PYTHONPATH=src python -m hdocsyngen.input_reservation verify CANDIDATE
```

Confirm the final manifest hash after the required check and freeze the seeds, generator commit, font and producers at registration. Eval also records development exposure. HeOCR 0.4.6 is unsupported for the native Office comparison. A separate Office-capable release needs its own pin and result column.

Package the checked candidate using its frozen manifest hash:

```sh
PYTHONPATH=src python scripts/package_problems_suite.py CANDIDATE RELEASE_DIR \
  --manifest-sha256 FROZEN_MANIFEST_SHA256
```

The package includes the figure-free dataset card, the manifest, the release ZIP and `SHA256SUMS`. Verify the checksums after downloading the privately staged files. The manifest also verifies the individual ZIP members.

Eval registration and approval of the precise figures and wording precede publication. The dataset card carries zero measurements. Approved site figures belong exclusively in the separate, differently colored synthetic measurement section on heocr.org.
