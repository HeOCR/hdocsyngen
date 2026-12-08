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

Version **v0.1** is an open regression suite for Hebrew document extraction. Every document is invented. The files include PDF, DOCX, PPTX and XLSX and cover mixed writing direction, formatted numbers and dates, document structure, tracked changes and PDF text layer faults.

The frozen suite was built with **hdocsyngen 0.0.2**, generator commit `7530dc69417e8bd0f0ac04c572e5786f0beada91`. Each problem family uses integer seeds **0 through 49**. The seed modulo the length of the family's ordered format list selects the format. The manifest records the actual family, format, seed, producer and SHA-256 for each file. Additional runtime and font pins are in the same manifest.

Unpack `synthetic-hebrew-problems-v0.1.zip`. The `files/` directory holds the inputs. The `references/` directory holds the authored source trees, source gold and per-file problem plans. PDF plans record checks on the producer rendering. The archive contains the same `manifest.json` available at the repository root. Use `SHA256SUMS` to verify the archive, manifest and card, then use the manifest to verify the extracted files.

HeOCR dedicates the invented documents and references under [CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/). Generator code is Apache-2.0. David Libre Regular is under SIL Open Font License 1.1. The manifest records its identity, digest and embedded license statement. Source font binaries are distributed separately.

Use the suite to reproduce specific extraction problems and check changes in a document reader. The files share templates and invented material. Independent evaluations on real documents provide the basis for estimating extraction quality on real inputs.
