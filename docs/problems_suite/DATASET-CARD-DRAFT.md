---
pretty_name: Synthetic Hebrew Problems Regression Suite
language:
- he
license: cc0-1.0
tags:
- synthetic
- document-understanding
- hebrew
---

# Synthetic Hebrew Problems Regression Suite

Release draft for the HeOCR organization. This open regression suite uses invented Hebrew documents to reproduce specific extraction problems. The files include PDF, DOCX, PPTX and XLSX. Cases cover mixed writing direction, formatted numbers and dates, document structure, tracked changes, and PDF text-layer faults.

The `files/` directory holds the inputs. The `references/` directory holds the authored source trees, source gold, and per-file problem plans. PDF plans include checks on the actual producer rendering. `manifest.json` identifies the files, generator revision, seeds, producers, dependencies, font, provenance and SHA-256 hashes. Use these hashes when reporting a regression on a particular revision of the suite.

HeOCR dedicates the invented documents and their references under **CC0 1.0 Universal**. The generator code is available separately under Apache-2.0. The David Libre font is licensed under the SIL Open Font License 1.1. Its identity, digest, and embedded license statement are recorded in the manifest. Source font binaries are distributed independently.

Use the suite to check changes in a document reader across specific writing and layout problems. Its documents share templates and contain invented material. Independent evaluations on real documents are the appropriate basis for estimating real-world extraction quality.
