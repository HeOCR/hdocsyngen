---
language:
- he
license: cc0-1.0
tags:
- synthetic
- document-understanding
- hebrew
---

# Synthetic Hebrew problems regression suite

Draft for the HeOCR organization. This synthetic dataset is designed for repeatable regression checks on Hebrew document extraction. It includes invented PDF, DOCX, PPTX and XLSX files covering mixed writing direction, formatted values, document structure, revisions, and PDF text-layer faults.

Each file has an authored reference, a source tree and a manifest entry. The PDF reference also records the checks on the producer's drawing. The manifest identifies the generator, seed, producer, fonts, and SHA-256 hashes so users can identify the exact inputs used by a regression.

The invented documents and their references are offered under CC0 1.0. The generator code is Apache-2.0. David Libre Regular is available under the SIL Open Font License 1.1. The dataset records the font file's identity and hash. Source font binaries are distributed by the font project.

The documents share templates and contain invented material. Use the suite to reproduce extraction problems and check behavior on the supplied files. Use independent evaluations of real documents to estimate real-world extraction quality.
