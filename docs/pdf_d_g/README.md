# PDF-D G generated fixtures

Results apply to made-up documents. HeOCR’s born-digital route was developed using hdocsyngen-made and D-bench documents.

`pdf-d-g` builds the generated producer-and-fault matrix for PDF-D. Its Hebrew text, numbers and layouts are authored in code. The recipe creates a ruled RTL table with a merged cell, two columns of RTL prose, a footnote and Hebrew/Latin/numeric runs. The same source tree feeds each producer. Each producer chooses its own font rendering and emits its own PDF.

The authored fixtures and truth are CC0-1.0. Embedded font programs retain the licence recorded in the manifest.

## Build

Use a Mac with Word, LibreOffice, Chrome and the Swift command-line tools. Install the same open font into macOS for Word and LibreOffice, and pass that exact binary to the command. A regular Heebo TTF works and is licensed under OFL 1.1. Chrome loads the binary from the HTML. XeLaTeX or Tectonic can add the LaTeX lane. Tectonic runs offline and requires a warmed bundle for `article`, `fontspec`, `xcolor` and `geometry`.

```sh
python -m pip install -e '.[procurement,pdf]'
hdocsyngen pdf-d-g \
  --seed 29202801 --count 25 \
  --font "$HOME/Library/Fonts/Heebo-Regular.ttf" \
  --scratch "$HOME/temp/heocr/downloads/pdf-d-g" \
  --out "$PWD/pdf-d-g-v1"
(cd pdf-d-g-v1 && shasum -a 256 -c SHA256SUMS)
```

The default discovers installed producers. InDesign has no native driver. `--route` and `--fault` are repeatable options for small builds. Each clean lane uses Word and LibreOffice's native DOCX export, Chrome's native HTML printing, a CoreGraphics PDF context with CoreText glyphs, or a genuine XeTeX rendering. The Quartz and LaTeX adapters use a common positioned page plan. The Word/LibreOffice/Chrome layouts reuse hdocsyngen's writer styles. The layout and content recipe are versioned independently of earlier pilots. Seeds fix the authored material. Exported bytes can vary with application builds and metadata such as timestamps. Use the manifest to bind a particular export.

## Source, truth and render checks

- `manifest.json` identifies the seed, recipe hashes, font file and licence, software versions, unavailable producers and exact output hashes. Each clean PDF row records the native app version, PDF `/Producer` signature, source and truth hashes. Faulted rows identify the original producer and clean file, the variant's own PDF signature and its shared truth hash.
- Each document carries its `source.tree.json` and `source.gold.json` with ordered paragraphs, notes, table cells and spans. `plain.docx` and `plain.html` are editable inputs. The coloured proof inputs change glyph colours so the verifier can associate every rendered glyph with a source block. The verifier joins the proof PDF to the clean PDF by glyph and position and compares the resulting runs to the authored text. It checks for visible ink at each positioned glyph in a fresh 144-dpi render. It also checks that the open font covers Hebrew and digits, that physical ruler intersections match each authored table span, and that each source number has a unique printed position.
- Each producer's `truth.json` uses `hdoc_procurement_truth.v1`. The `pdf` path is relative to the truth file. `source` embeds the source gold. Each `pages[]` entry has `lines[]`, `tables[]`, `cells[]` and `numbers[]`. `table` is the page's single ruled table or null. Line order is the source's RTL reading order. `region: column` marks the two columns, `region: cell` joins through `cell_id` to the ruled table, and `region: footnote` joins to source gold through `block_id`. `source_layout_only_tables` identifies the unruled column structure in the tree. Its paragraphs are prose. Number rows store the exact `literal`, normalised `value`, `kind`, `line_id`, optional `cell_id`, and offsets in the authored block. Producer-generated footnote numbers are printed line marks. The authored-number ledger covers source tokens.
- Geometry uses PDF points in the clean page's lower-left MediaBox frame. Every box is `[x_min, y_min, x_max, y_max]`. `row` and `col` are zero-based with column 0 at the right. `rowspan`, `colspan` and `header_links` refer to source cell anchors. For the rotated variant, `truth_page_overrides` adds 90° to the second page's `/Rotate`. For that page only, a point `(x, y)` in the clean frame maps to `(y, x)` in the rotated top-left display frame. The other variants retain the clean frame and authored reference.

## Fault groups

| Fault | Planted change |
| --- | --- |
| `missing_tounicode` | Remove ToUnicode mappings from native PDF fonts. |
| `broken_tounicode` | Change Hebrew destinations inside the native ToUnicode CMaps. |
| `visual_order` | Reverse Hebrew glyph positions within words in the invisible layer. |
| `number_direction` | Reverse non-palindromic digit sequences at the authored numeric positions. |
| `subset_without_cmap` | Remove the `cmap` table from an actual embedded TrueType subset in the invisible layer. |
| `unembedded_font` | Remove font programs from the invisible layer's font descriptors. |
| `invisible_text` | Add extra text with PDF render mode 3. |
| `white_text` | Add extra white text in the blank upper margin. |
| `text_under_image` | Leave the native text in place and cover it with the verified page drawing as an image. |
| `inherited_boxes` | Put the MediaBox and CropBox on the Pages tree and verify their absence on child page dictionaries. |
| `rotated_page` | Set `/Rotate` to 90 on the second page. |
| `mixed_scanned` | Keep page one digital and replace page two with an image-only 144-dpi JPEG. |

The malformed invisible-layer cases preserve the visible page through a raster carrier. The verifier reopens the saved variants and checks the structural effect and the rendered page against the clean view. The manifest contains per-page fractions of pixels whose luminance changes by more than 64 levels at 144 dpi. Native variants must have zero such pixels, after undoing display rotation for that comparison. Raster-carrier variants have a small tolerance for renderer differences. The checked truth always comes from the source tree. No model output is used as a reference.
