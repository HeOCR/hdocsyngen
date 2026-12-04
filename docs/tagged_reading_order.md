# Tagged reading-order pages

The generator places text and decoration with CSS independently of their order
in the HTML. Each printed line has its own text node, and Chrome exports one
tagged page per PDF. PDFium checks the tag of every text object and checks that
the tags of the printed lines follow their HTML order. The verifier checks
the PDF’s font names for substitutions. The same seed and pinned inputs reproduce the layout and text.
Chrome can add a creation timestamp to the PDF bytes.

## Inputs and pilot

Use a separate output folder for each run. Install the optional dependencies
with `python -m pip install -e '.[tagged,test]'`. Supply Chrome through
`HDOCSYNGEN_CHROME` or `--chrome`. The renderer uses its own temporary
profile and prints with Chrome in headless mode.

Download `pby_lines_il_plain_v3.txt` from the pinned htext revision in
`hdocsyngen.tagged_assets.CORPUS_URL`. The corresponding CC0 release credits
Project Ben-Yehuda volunteers. The generator checks the published SHA-256 and
gives each ordinal a distinct window into the source. Running Hebrew text
comes from this input. Form values and the parallel Hebrew and English
examples are invented.

Prepare the 25 open Hebrew font faces from the pinned Google Fonts revision.
Supply the project’s `fonts_guard.py` with its adjacent reservation file.
The preparer checks the Git blob pins and the OFL license files. The renderer
checks the file hashes and runs the same guard again.

```sh
python -m hdocsyngen.tagged_assets inputs/fonts --fonts-guard /path/to/fonts_guard.py
python -m hdocsyngen.tagged_pages pilot \
  --corpus inputs/pby_lines_il_plain_v3.txt \
  --font-manifest inputs/fonts/fonts.json \
  --fonts-guard /path/to/fonts_guard.py \
  --count 300
python -m hdocsyngen.tagged_contact_sheet pilot pilot/contact-sheet.png
```

The output contains PDFs and `pages.jsonl`. The manifest records each path,
family, seed, page and type parameters, HTML block bounds, ambiguous groups
with the chosen order, flow breaks, producer version, and PDF SHA-256. It also
records PDF checks and the split. Use `--first` and `--count` to shard by
ordinal or `--cases` for a short probe. `--keep-html` saves the composed
source for debugging and visual comparison.

## Families

| No. | Family | Layouts |
| --- | --- | --- |
| 1 | Margin notes | Right, left or bilateral, associated with the body paragraph |
| 2 | Two columns | One continuous story |
| 3 | Three or four columns | One story with varied widths and gutters |
| 4 | Spanning headlines | Full-width heading or a subtitle, byline and lead over two columns |
| 5 | Articles | Stacked, adjacent or wrapped around a corner |
| 6 | Middle heading | Columns above it, then the heading and the columns below |
| 7 | Insets | Pictures, boxes and pull quotes in one or two columns or in a gutter |
| 8 | Sidebar | Left or right with a light or dark panel |
| 9 | Footnotes | Separate column footnotes or one band across the page |
| 10 | Tables and lists | In one column or across a column pair |
| 11 | Forms and letters | Address and reference lines, paired fields and signatures |
| 12 | Programmes | Menu, price list, timetable or short programme lines |
| 13 | Dialogue and glossary | Questions and answers, interview, dialogue or headwords |
| 14 | Bilingual | Parallel Hebrew and English, alongside each other or stacked |
| 15 | Mixed | Two other families stacked on one sheet |

Articles, sidebars, and dialogue and glossary pages are written under
`unseen/`. The other families go under `train/`. Mixed pages draw only from
training families so the unseen layouts also stay separate there.

The scaled layout recipe uses actual A4, ISO B5, A5 and 11×17 inch tabloid
paper. It draws body type from 8 to 13 points. Some secondary text and mixed
regions use smaller type. About one fifth of pages have a table or form.
Tables vary their ruling, row and column counts and use multiline cells,
empty cells, two-line headings and sum rows. Forms vary their field layouts
and can include a checklist. Bilingual pages include at least eight parallel
passages per language, with a third mode that alternates languages.
Numbered sections can have margin notes. The short text beside prose can
be an address, contact block or list of fictional group names.
