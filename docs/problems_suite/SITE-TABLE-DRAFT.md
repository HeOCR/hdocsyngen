# Site-x handoff for the synthetic Hebrew problems suite

The English and Hebrew components use the dedicated [synthetic measurement palette](synthetic-measurements.css). Insert the component in its own section outside the hero and apart from the evaluation tables. The section has its own heading, caption and keyboard-scrollable table. The light and dark palettes keep the distinction visible in both themes.

The figure-free preview is available with `python scripts/render_problems_site.py --preview --lang en --output box.html`. Use `--lang he` for Hebrew. The preview uses the same styles and table labels as the publication component.

After eval registers the frozen candidate and signs the exact readout and wording, render both languages with the signed readout:

```sh
python scripts/render_problems_site.py --lang en --output synthetic-en.html \
  --readout PRIVATE_READOUT --eval-approved-sha256 SIGNED_SHA256 \
  --eval-approval-url APPROVAL_URL
```

The approval link is for the private handoff. To include a link on the public page, use `--public-methods-url` with an approved public methods page. Use the eval-approved wording and preserve the dedicated section styling. Every row represents one synthetic problem and format. Reader cells show files passed / files tested or **Unsupported**.

The current proposal uses **HeOCR 0.4.7 candidate (389b0baf)** for PDF and native Office. The frozen wheel embeds package version `0.4.6` and has SHA-256 `389b0baf81f10f1b79f1a081925aa4fbd3e0f994bf462538015e4a640c87a595`. The separately pinned HeOCR 0.4.6 release remains a PDF-only lane.

Keep pooled scores and confidence intervals out of the component and keep all synthetic figures out of PyPI, README files, CHANGELOGs, release notes, dataset cards and model cards.
