# Fictional Hebrew procurement corpus

These documents are authored rehearsal fixtures for reference extraction,
number-omission checks, table scoring, and PDF rotation and box handling.
The default seed produces 60 documents of five A4 pages each. All terms,
figures, and layout samples are invented. The generated corpus is CC0-1.0.

## Generate and verify

Use a checkout of [hocrsyngen](https://github.com/HeOCR/hocrsyngen) with
`experiments/scanifier_v2/degradations.py`. The reference run uses commit
`b34c0e5390a3ae7df4548c42fd6da75d8959bc1d` and its open Heebo font. The
corpus manifest records the operator source digest, seed, all tool versions,
the font family, licence, font bytes and generator source digests. Use these
pins for byte-for-byte reproduction. The scan parameters are authored for
the fixture and use zero calibration captures.

```sh
python -m pip install -e '.[procurement]'
scanifier=/path/to/hocrsyngen
hdocsyngen procurement --seed 20261129 --count 60 \
  --scanifier "$scanifier" \
  --font "$scanifier/src/hocrsyngen/data/synthetic/fonts/Heebo-wght.ttf" \
  --out procurement-corpus
(cd procurement-corpus && shasum -a 256 -c SHA256SUMS)
```

The output directory must be new. A failed check stops generation before it
writes the top-level manifest and hash list. Generated documents live outside
this repository.

Each document has a born-digital `document.pdf`, `source.tree.json`, editable
`source.docx` and `source.xlsx`, `truth.json`, and two 300-dpi PNGs per page.
ReportLab paints the primary PDF from the generated plan. The DOCX uses the
hdocsyngen writer and shares the plan's table contents, merges, labels and
reading order. The XLSX has one RTL print sheet per page and stores numeric
strings as text so a spreadsheet app preserves formatting. The editable
companions paginate according to their office apps. Coordinate truth applies
to the primary PDF and its PNGs.

## Consumer contract

`manifest.json` uses `hdoc_procurement_corpus.v1`. It lists the seed, corpus
provenance, aggregate counts and document entries. Each document entry
includes the per-file byte count and SHA-256. `SHA256SUMS` also binds the
manifest.

The document `truth.json` uses `hdoc_procurement_truth.v1`. The primary keys
are `document_id`, `seed`, `pdf`, `provenance`, `frame` and `pages`.
Page numbers are 1-based and belong to one document. Cell, line, number and
checkbox IDs are joined within that document and page.

| Page field | Meaning |
| --- | --- |
| `page`, `rotation` | 1-based page number and effective clockwise PDF `/Rotate` in degrees. |
| `media_box`, `crop_box`, `box_storage` | Resolved bounds and placement of each key. `direct` means the page object owns the key. `inherited` means its `/Pages` parent owns it. |
| `raster`, `degraded_raster`, `raster_size`, `dpi` | Relative PNG paths, width and height in pixels, and DPI. Both PNGs have the same coordinate frame. |
| `pdf_to_raster` | Six affine coefficients `[a,b,c,d,e,f]` for `x_px = a*x + b*y + c`, `y_px = d*x + e*y + f`. Includes crop translation, page rotation, axis direction and the 300/72 scale. |
| `scan_seed` | Base for the scan operators. Tint uses this seed, noise uses seed + 1, recompression uses seed + 2. |
| `table` | Logical table ID, fragment ID, page neighbors, fragment dimensions and ruling style. Pages 1 and 2 are linked fragments of one table. |
| `cells`, `lines`, `numbers`, `checkboxes` | Exact structure and text. See below. |
| `verified` | Independently checked glyph, numeric token, outline and checkbox counts. |

All boxes are `[x_min, y_min, x_max, y_max]` in **absolute unrotated PDF
user space**. Coordinates are points, measured rightward and upward from the
MediaBox lower-left. Cell boxes follow the outside rule centerlines and
include the full span. Text boxes are unions of the native reader's positioned
glyph boxes. For raster boxes, transform the four corners and take component
minima and maxima. Raster coordinates have a top-left origin and use
continuous pixel edges. Round outward only for an array slice.

### Cells and checkboxes

One cell entry is emitted per anchor, including blank cells. Covered grid
positions are implicit in the span. Columns are logical RTL, with column 0
on the right. `row` is the 0-based logical table row. `fragment_row` is the
0-based physical row on this page. The continuation repeats logical row 0
and signals it with `repeat_header: true`. Its reprinted header occurrences
have their own IDs and retain the same `header_key` as the original headers.
Each body cell links to the header occurrence on its own page for every
covered column.

```json
{
  "id": "t-continued-p2-r3c4",
  "table_id": "t-continued",
  "fragment_id": "t-continued-p2",
  "row": 11,
  "fragment_row": 3,
  "col": 4,
  "rowspan": 1,
  "colspan": 1,
  "header": false,
  "repeat_header": false,
  "header_links": ["t-continued-p2-r0c4"],
  "header_key": null,
  "text": "",
  "box": [171, 604.89, 234, 631.89]
}
```

A checkbox has `id`, `box`, `state`, `label_line_id` and `printed_mark`.
States are `empty`, `ticked` and `ambiguous`. The ambiguous line crosses the
right edge of its box, and the label sits close to the left edge. `printed_mark`
lists the exact vertices of the mark in page coordinates.

### Text and number tokens

Each `lines` entry has `id`, logical Unicode `text`, `box`, `cell_id`
and `region`. The page stores the right prose column before the left, then
the footnotes. Coordinates reflect the painted glyphs. Logical text order
within each line is supplied by the ground truth.

Each `numbers` entry has `id`, `line_id`, `cell_id` (null outside a
table), `literal`, `value`, `kind`, `logical_span`, and `box`.
`logical_span` is a half-open Unicode character interval in the joined line.
For example, `"−14,752.50 ₪"` has `kind: "amount"` and
`value: "-14752.50"`. Percent values are in percentage points. Dates use
`YYYY-MM-DD` and clause values retain their dots. Compare literal strings to
test preservation of punctuation, spacing, currency and signs.

### Render checks

pypdf inspects the unflattened page dictionaries and their parent, including
box placement and rotation. PyMuPDF then checks the final PDF's native glyphs,
origins, ruled rectangles and checkbox marks against the authored plan.
It assigns token boxes from the independently read glyph positions and
checks that every token stays in the clean raster and covers ink at the
projected position. DOCX and XLSX cell values are read back independently.
The degraded image uses fixed-shape tint, noise and JPEG operators from the
pinned scanifier; its geometry is shared with the clean raster.

## Line truth for pipeline rehearsal

Use the `procurement-lines` command to produce verified sidecars while keeping
all original corpus bytes and hashes. The early slice and full run use the
same page and line IDs.

```sh
hdocsyngen procurement-lines --corpus procurement-corpus \
  --font "$scanifier/src/hocrsyngen/data/synthetic/fonts/Heebo-wght.ttf" \
  --out first-20 --limit 20
```

Remove `--limit` for all 300 pages. Both the page sidecars and their manifest
use `hdoc_procurement_lines.v1`. PDF, clean raster and degraded raster paths
are relative to the source corpus root. The sidecar manifest pins that root's
manifest, and every page entry pins its PDF, clean PNG and degraded PNG.
`box` is in displayed clean PNG pixels, with a top-left origin and continuous
edges. The scan is a separate view with the same parent page ID, seeded
photometry and an identity box transform. PDF rotation is already applied
in the clean PNG frame.

Every line has its logical text, a stable ID, a box, a zone, and a 1-based
`order` when there is a natural logical order. The right column precedes the
left, and headings precede their column contents. Independent form labels,
values, margin headings and stamps have `order: null`. Table zones identify
the owning table fragment, logical row and column, and spans. Blank cells
and vector-only marks have no text line.

The exporter checks the exact font bytes and its coverage of Hebrew letters
and Arabic digits. For every page it checks positioned native glyphs against
the source line, the PNG hash, exact pixels from a fresh PDF render, and the
ink in every exported box.

Use `procurement --line-layouts` in a separate output directory for a tagged
supplement. It rotates through dotted leaders, short captions, three columns,
two-column lists, right and left margin headings, unruled tables, contrasting
line spacing, and fictional stamp, logo and signature marks. Run the same
line exporter against that corpus. Its media and sidecar manifests name
their own IDs and provenance.
