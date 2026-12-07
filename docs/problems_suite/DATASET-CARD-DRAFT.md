---
language:
- he
license: cc0-1.0
tags:
- synthetic
- document-understanding
- hebrew
---

# Synthetic Hebrew problems suite — draft, not released

**Status:** proposed HeOCR organization dataset. No dataset is registered, frozen or approved for publication. The synthetic development fixtures are not the final dataset; the full 20-family suite is incomplete.

## Intended contents

Invented Hebrew documents designed to exercise specific extraction problems, with authored source-tree text and structure, native Office files and independently verified producer-specific PDF references where applicable. Expected formats: PDF, DOCX, PPTX and XLSX. See [the registration proposal](REGISTRATION-PROPOSAL.md) for the proposed families, reference limits and measures. The dataset is synthetic in all splits and should be identified as synthetic wherever results appear. It is an open regression suite, not a statistically representative sample of real documents or a held-out estimate of real-world performance.

## Licence and provenance

Proposed: CC0-1.0 for invented generated documents and references, contingent on release review of all input and asset rights. Generator code is separately licensed Apache-2.0. Do not bundle font files; publish their identities and hashes with verified licence and producer details. Record source, generator commit, seed, producer, dependency versions, source checks and per-file SHA-256 in the final manifest.

## Uses and limitations

Diagnostic evaluation of text, reading order, structure and specific Hebrew document failure modes. Results cannot imply performance on natural or private documents. Synthetic templates share construction patterns and do not constitute independent random samples from the real world. Known-to-developers data is not a held-out benchmark. Field values, revisions, page geometry, reading order and broken text layers need producer-specific verification. Do not use for training without the applicable project screening and approval.

## Pending before release

Eval registration, accepted reference and measure policies, implementation and independent checks of remaining families, completed rights/source preflight, frozen artifact manifest, and explicit release approval. Do not upload this draft as an existing dataset.
