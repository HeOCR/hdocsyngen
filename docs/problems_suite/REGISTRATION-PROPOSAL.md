# Synthetic Hebrew problems suite v0.1 — proposal to eval

**Status: proposal, not registered or signed; development fixtures only.** Roadmap notation: 0.4.8, parent release 0.4.8, source `~/temp/heocr/lead/roadmap-born-digital.md`. The intended suite is synthetic and open for regression, not a representative sample of real documents or an independent held-out benchmark. Invent all content; no personal identifiers. Proposed release licence CC0-1.0 for generated content, subject to verified input and asset rights. Code remains Apache-2.0. Font files are not distributed. Do not use these fixtures for training without the applicable screening and approval.

## Proposed family matrix

The target is 50 distinct documents per family, 1,000 total, across the indicated native formats. PDF is a separate document derived from a native or independently authored source; count each file once, not each page. Per-row formats and measures are **proposals**, not evidence that fixtures exist. Primary measures below require eval to select definitions, matching and aggregation before scoring. All text measures use the agreed `line_fold_v1` and/or `hdoc_measures_v1` definitions, not an unspecified generic accuracy. Measure exact target spans and report counts and denominators alongside rates; score failures as failures under eval's declared policy.

| ID / synthetic problem | Proposed formats | Primary measure | Fixture status |
|---|---|---|---|
| bidi_runs: alternating Hebrew/Latin | DOCX, PDF, PPTX | mixed-direction run order and text | DOCX dev only |
| bidi_punctuation: brackets and punctuation | DOCX, PDF, PPTX | target span order and punctuation | planned |
| rtl_numbers: decimals, percentages, currency | DOCX, PDF, XLSX | value exact match / number token preservation | DOCX dev only |
| rtl_dates: numeric dates | DOCX, PDF, XLSX | date span exact match | DOCX dev only |
| hebrew_dates: Hebrew month names | DOCX, PDF | date span exact match | planned |
| footnotes: anchors and note content | DOCX, PDF | note text and attachment | DOCX dev only |
| endnotes: anchors and note content | DOCX, PDF | note text and attachment | planned |
| text_boxes: separate floating boxes | DOCX, PPTX, PDF | box content and placement/order | planned |
| text_box_order: interrupted body flow | DOCX, PDF | defined reading sequence | planned |
| fields: page and page count | DOCX, PDF | producer-verified field value and location | planned |
| tracked_insertions | DOCX | accepted-view text and revision semantics | planned; policy needed |
| tracked_deletions | DOCX | accepted-view text and revision semantics | planned; policy needed |
| rtl_tables: cells in logical order | DOCX, PDF, XLSX | cell text and row/column assignment | DOCX dev only |
| merged_cells | DOCX, PDF, XLSX | cell spans and text | planned |
| numbered_lists | DOCX, PDF | labels and list structure | planned |
| columns | DOCX, PDF | block reading order | planned |
| furniture | DOCX, PDF | header/footer text and body separation | planned |
| broken_tounicode | PDF | source text recovery and layer fault detection | planned |
| mixed_scanned_pages | PDF | page text and page type | planned |
| slide_shapes | PPTX, PDF | shape text and declared sequence | planned |

The five existing DOCX families have seeds 0–49 and a source-authored `hdoc_tree.v1` / `hdoc_gold.v1` reference. The independent DOCX verifier checks structure, text and note anchors; it does **not** establish correct visual order, page geometry, font embedding, or field values. Variants share templates and should not be interpreted as 250 independent content sources. The matrix is a coverage target, not a completed corpus. Enforce 50 per family only after all variants and formats are verified; report the actual family × format counts.

## Questions for eval before registration or scoring

1. Approve sampling and the 20-family taxonomy, file-count versus document-pair convention, seed ranges, producer and font pins, minimum independent visual and structural audits, and exact release artifact roster. Specify how correlations from template variants affect aggregation and uncertainty. Confirm whether this open synthetic set is admissible for the roadmap regression and how it appears alongside held-out scores.
2. Fix `hdoc_measures_v1` versions and applicability, exact normalization, segment alignment, order comparisons, weighting, confidence intervals and missing/failed outputs. Specify note matching, table cell spanning, field and furniture treatment, OCR page segmentation, and an explicit tracked-changes accepted/rejected view. Native source gold is insufficient to establish what a PDF actually displays. Require producer-specific page, field, geometry, font and clipping verification before reference acceptance.
3. Specify pre-registration, reservation/protected-text/lineage screening and required-mode source-check setup, provenance and release preflight. The present local development build is `reservation_check: not run`; it must not be staged as the dataset. Freeze source, seeds, generator commit and manifest hashes after checks and before evaluation.
4. Specify heocr 0.4.6 scope: #439 Office input arrived later, so 0.4.6 Office results must be recorded as unsupported, not zero accuracy or silently replaced by a later version. If comparison of native Office is desired, approve a separately pinned Office-capable version. Pin all tools, models, configurations, hardware, timeouts and exact output adapters. Fix per-format capability and failure rules before any read.
5. Approve a public synthetic per-family table only after eval signs the exact results, denominators, versions, provenance and wording. Until then no development figures are public. The suite is open and known to developers: do not describe its metrics as held-out or generalize them to production traffic.

## Release gates

Run checked source screening in required mode and `python -m hdocsyngen.input_reservation verify` on completed, checked manifests before staging or publication. Audit public rights for every font and input; no bundled font binaries. Produce hashed manifests, reproducible build/environment pins, independent native readback, per-family physical/visual audits and producer-specific gold. Obtain eval registration and sign-off and site-x's signed-data handoff before publishing. This proposal does not approve a dataset upload, certify CC0 for future third-party inputs, or authorize publication of dev scores.
