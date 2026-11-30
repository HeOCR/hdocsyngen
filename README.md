# hdocsyngen

Synthetic Hebrew documents with exact gold, rendered by **real producers** (Word, LibreOffice, Chrome, and later
Ghostscript, print-to-image and OCR layers). Part of [HeOCR](https://github.com/HeOCR).

**The idea:** generate a source tree, write it as DOCX (and later HTML, XLSX, PPTX), let real programs make the PDFs,
and prove that the gold survived each program. The gold is exact because we wrote the source. The design is
[hocrsyngen docs/document_generator_design.md](https://github.com/HeOCR/hocrsyngen/blob/main/docs/document_generator_design.md).

**Status:** pilot build. The producers, checks and pilot runner are in [docs/producers.md](docs/producers.md). This release contains:
- the source tree and its gold (`hdoc_tree.v1` and `hdoc_gold.v1`, owned and signed off by heocr-eval, see [docs/hdoc_tree_v1.md](docs/hdoc_tree_v1.md));
- Hebrew counting and the `model` numbering labels;
- generated values;
- the `tender`, `report` and `tables` templates (`tables`: see [docs/tables_forms_design.md](docs/tables_forms_design.md));
- the [fictional procurement corpus](docs/procurement/README.md) for rotation, page-box, number and table regression tests;
- the [PDF-D generated matrix](docs/pdf_d_g/README.md) for native producer exports and planted PDF faults;
- the [PDF-D export chains](docs/pdf_d_e/README.md) for offline exports of published DOCX and ODT sources;
- the `layouts` template: one printed page with margin headings, unruled tables, two-column lists, dotted fill-in
  lines with captions, two-column running prose, dense pages of separate nearby text, signature rows, a split running foot and footnotes. Its layout hints are drawn by the HTML
  writer only (Chrome), and the tree order is the reading order;
- a byte-reproducible DOCX writer;
- an independent DOCX reader;
- a DOCX gold check that also accepts producer-re-saved DOCX (numIds may be renumbered).

```bash
python -m pip install -e ".[test]"
python -m pytest
hdocsyngen build --template tender --seed 7 --count 3 --pool pool.jsonl --require-licence CC0-1.0 --out out/
hdocsyngen verify-docx out/tender-7.tree.json resaved/tender-7.docx
```

The [native producer pilot](docs/native_pilot.md) checks literal page text from Word, LibreOffice and Chrome.

**Page fill:** generated pages should use about 85% or more of the printable height. Blank paper is wasted text once
a page is printed and scanned. The `layouts` defaults aim at this. Face, size and plan vary, so the defaults alone do
not reach it on every page: a renderer calls `hdocsyngen.page_fill.fit_page`, which changes the amount of text
(`build(..., scale=s)`) until one rendered page reaches the target, and holds the page if none does. The other
templates do not have this yet.

**Text:**
- The pool is JSONL with `id`, `text`, `licence`, and `source` on each row. Give each source its original file SHA-256 (`source_sha256`) or its HTTP(S) address (`source_url`). The loader checks both when supplied. A literal file hash or address in `source` also works. Every document records the provenance of the entries it uses.
- Set `HDOCSYNGEN_RESTRICTED_EVAL` to a local HeOCR restricted-eval checkout before using external pools, source trees, or saved-pilot inputs. hdocsyngen verifies the recorded SHA-256 of the private matcher and reservation list, then invokes the matcher in isolated Python before building. Any nonzero exit stops the build. Neither private file ships with hdocsyngen.
- Keep the original source identity when repacking text into a pool or tree. The matcher checks file hashes and addresses. The caller still runs the normal protected-text and lineage checks for copied text, derivatives, and other reservations.
- The byte-pinned invented fixture `tests/data/invented_pool.jsonl` and builds that generate all content internally can run without the private checkout.

**Licence:** the code is Apache-2.0. Generated output is CC0 only where all of its inputs are CC0.
