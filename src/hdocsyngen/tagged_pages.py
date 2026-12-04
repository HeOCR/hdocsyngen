"""Generate tagged, single-page Hebrew PDFs from independently placed HTML blocks."""
from __future__ import annotations

import argparse
from base64 import b64encode
from hashlib import file_digest, sha256
from html import escape
import importlib.util
import json
from math import gcd
from pathlib import Path
import shutil
import tempfile

from . import tagged_layouts as layouts
from .producers import chrome_binary
from .tagged_assets import CORPUS_SHA256, GOOGLE_FAMILIES, HEBREW_PRINT
from .tagged_pdf import verify_pdf

WINDOW = 450
CHROME_FLAGS = ("--disable-background-networking", "--disable-component-update", "--disable-sync",
                "--host-resolver-rules=MAP * ~NOTFOUND", "--disable-gpu",
                "--renderer-process-limit=1", "--num-raster-threads=1")


class Corpus:
    """Disjoint windows of a pinned release, indexed once for random access."""

    def __init__(self, source, digest, index=None):
        self.source = source
        if index is not None:
            data = json.loads(index.read_text(encoding="utf-8"))
            if (data["sha256"], data["size"], data["window"]) != (digest, source.stat().st_size, WINDOW):
                raise ValueError("Corpus index does not match the pinned input")
            self.offsets = data["offsets"]
        else:
            self.offsets = self._index(source, digest)
        if not self.offsets:
            raise ValueError(f"prose source must have more than {WINDOW} lines")
        self.stride = next(i for i in range(617, 900) if gcd(i, len(self.offsets)) == 1)

    @staticmethod
    def _index(source, digest):
        with source.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError("Corpus SHA-256 differs from the pinned text")
            stream.seek(0)
            offset = 0
            offsets = []
            for i, line in enumerate(stream):
                if i % WINDOW == 0:
                    offsets.append(offset)
                offset += len(line)
        return offsets[:-1]  # last window may be incomplete

    def write_index(self, path, digest):
        with path.open("x", encoding="utf-8") as out:
            json.dump({"sha256": digest, "size": self.source.stat().st_size,
                       "window": WINDOW, "offsets": self.offsets}, out)

    def words(self, ordinal):
        if not 0 <= ordinal < len(self.offsets):
            raise ValueError("requested more distinct prose windows than exist")
        window = (1112 + ordinal * self.stride) % len(self.offsets)
        with self.source.open("rb") as stream:
            stream.seek(self.offsets[window])
            text = " ".join(stream.readline().decode("utf-8").strip() for _ in range(WINDOW))
        return window, layouts.clean_words(text)


def _guard(path):
    spec = importlib.util.spec_from_file_location("fonts_guard", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fonts(path, guard):
    from fontTools.ttLib import TTFont

    items = json.loads(path.read_text(encoding="utf-8"))
    if (len({item["family"] for item in items}) < 25 or not
            all(item["family"] in GOOGLE_FAMILIES and item["licence"] in {"OFL-1.1", "Apache-2.0"} for item in items)):
        raise ValueError("expected a pinned manifest of 25 approved open Hebrew families")
    for item in items:
        name = item["file"]
        if Path(name).name != name:
            raise ValueError("font manifest paths must be file names")
        p = path.parent / name
        guard.check(item["family"])
        guard.check(p)
        data = p.read_bytes()
        if sha256(data).hexdigest() != item["sha256"]:
            raise ValueError(f"font bytes differ from manifest for {item['family']}")
        with TTFont(p, lazy=True) as font:
            names = font["name"]
            actual = names.getDebugName(16) or names.getDebugName(1)
            ps = names.getDebugName(6)
            guard.check(actual)
            guard.check(ps)
            if actual != item["family"] or not ps or not HEBREW_PRINT <= set(font.getBestCmap() or {}):
                raise ValueError(f"wrong font family or incomplete coverage in {name}")
            item["postscript"] = ps
        item["data"] = b64encode(data).decode("ascii")
    return items


CSS = """
*{box-sizing:border-box}
html,body{margin:0;padding:0;color:#20242a;background:white}
body{direction:ltr;font-family:Hebrew,Latin,sans-serif;-webkit-print-color-adjust:exact;print-color-adjust:exact}
main{position:relative}
section,.decoration{position:absolute}
p,h1,h2{margin:0;padding:0;white-space:nowrap;font:inherit}
.justified{text-align:justify;text-align-last:justify}
.picture{background-image:radial-gradient(circle at 21% 25%,rgba(251,238,191,.95) 0 8%,transparent 8.3%),
    linear-gradient(145deg,transparent 46%,rgba(45,95,86,.67) 46.4% 71%,transparent 71.5%),
    linear-gradient(35deg,rgba(66,112,123,.74) 0 42%,transparent 42.5%);}
"""

# Browser layout computes the widths. One actual DOM text node per printed
# line gives the PDF tag tree the granularity needed by the OCR reader.
COMPOSE = r"""
async ({blocks, stories, prose, justify, indent, hyphenate}) => {
  await document.fonts.load('400 16px Hebrew', 'אבגדה');
  await document.fonts.load('700 16px Hebrew', 'אבגדה');
  await document.fonts.load('400 16px Latin', 'English');
  const context = document.createElement('canvas').getContext('2d');
  const flows = stories.map(text => ({words: text === null ? prose : text.trim().split(/\s+/),
                                      at: 0, tail: '', paragraph: true, stops: 0}));
  let proseAt = 0;
  const weights = blocks.map(b => b.story !== null && stories[b.story] === null
                              ? Math.max(1, b.w * b.h / (b.line * b.size)) : 0);
  const fullWeight = weights.reduce((a, b) => a + b, 0);
  let proseWeight = fullWeight;
  let sharedSlots = weights.filter(x => x > 0).length;
  const breaks = [];
  const remaining = stories.map((_, i) => blocks.filter(block => block.story === i).length);
  const widths = {};
  function compose(block, flow, size, pitch, limit, continues, until) {
    context.font = block.weight + ' ' + size + 'px ' + (block.dir === 'ltr' ? 'Latin' : 'Hebrew');
    context.direction = block.dir;
    const measuring = text => context.measureText(text).width;
    const result = [];
    let y = 0;
    for (let n = 0; n < limit && (flow.tail || flow.at < until); n++) {
      const inFlow = block.story !== null;
      const gap = n && inFlow && flow.paragraph && !indent ? .27 * pitch : 0;
      if (y + pitch + gap > block.h + .04) break;
      y += pitch + gap;
      const pad = inFlow && indent && flow.paragraph ? size * .75 : 0;
      const width = block.w - pad - 1.7;
      const words = [];
      while (flow.tail || flow.at < until) {
        const word = flow.tail || flow.words[flow.at];
        let trial = [...words, word].join(' ');
        if (measuring(trial) <= width) {
          words.push(word);
          if (flow.tail) flow.tail = '';
          else flow.at++;
          if (inFlow && /[.!?]$/.test(word) && ++flow.stops % 3 === 0 && words.length >= 3) {
            flow.paragraph = true;
            break;
          }
          flow.paragraph = false;
          continue;
        }
        const splitAllowed = inFlow && (continues && n + 1 === limit && hyphenate || !words.length);
        if (splitAllowed && /^[א-ת]{5,}$/.test(word)) {
          for (let j = word.length - 2; j >= 2; j--) {
            const prefix = word.slice(0, j) + '-';
            trial = [...words, prefix].join(' ');
            if (measuring(trial) <= width) {
              words.push(prefix);
              if (!flow.tail) flow.at++;
              flow.tail = word.slice(j);
              flow.paragraph = false;
              break;
            }
          }
        }
        if (!words.length) return null;
        break;
      }
      result.push({text: words.join(' '), pad, gap, stretched: inFlow && justify && words.length > 2
                   && !flow.paragraph && (flow.tail || flow.at < until)});
    }
    if (continues && hyphenate && result.length && !flow.tail && !flow.paragraph) {
      const last = result.at(-1);
      const words = last.text.split(' ');
      // Start the next column inside a word near the end of this line.
      // words[0] could itself start with a tail from the previous column.
      const split = words.findLastIndex((word, index) => index > 0 && /^[א-ת]{5,}$/.test(word));
      const moved = words.slice(split + 1);
      if (split > 0 && moved.length <= 2 && !moved.some(word => /[.!?]$/.test(word))) {
        const word = words[split];
        const point = Math.min(word.length - 2, Math.ceil(word.length * .59));
        flow.at -= moved.length;
        flow.tail = word.slice(point);
        last.text = [...words.slice(0, split), word.slice(0, point) + '-'].join(' ');
      }
    }
    return result;
  }
  for (const [index, block] of blocks.entries()) {
    if (block.story === null && !block.text) continue;
    const parent = document.getElementById(block.id);
    const continues = block.story !== null && --remaining[block.story] > 0;
    const shared = block.story !== null && stories[block.story] === null;
    if (shared && !flows[block.story].last) flows[block.story].at = proseAt;
    let budget = null;
    if (shared) {
      sharedSlots--;
      const start = flows[block.story].at;
      const left = prose.length - start;
      if (sharedSlots && left * 3.0 < proseWeight * 1.25) {
        const tail = sharedSlots * 5;
        budget = start + Math.min(Math.max(7, Math.floor((left - tail) * weights[index] / proseWeight)), left - tail);
      } else if (sharedSlots) {
        budget = prose.length - sharedSlots * 5;
      }
      proseWeight -= weights[index];
    }
    let lines, scale = 1, flow;
    while (scale >= .64) {
      const limit = Math.max(1, Math.floor((block.h + .02) / (block.line * scale)));
      flow = block.story === null ? {words: block.text.trim().split(/\s+/), at: 0, tail: '', paragraph: true, stops: 0}
                                  : {...flows[block.story]};
      lines = compose(block, flow, block.size * scale, block.line * scale, limit, continues, budget ?? flow.words.length);
      if (lines && lines.length && (block.story !== null || flow.at === flow.words.length)) break;
      scale -= .07;
    }
    if (!lines || !lines.length || scale < .64) {
      // Keep an indivisible fixed label or passage in a shallow frame.
      // The measured run is narrowed below if it is wider than its box.
      if (block.story !== null) throw Error('text does not fit ' + block.id);
      scale = Math.min(1, block.h / block.line);
      lines = [{text: block.text, pad: 0, gap: 0, stretched: false}];
    }
    if (block.story !== null) {
      const before = flows[block.story];
      if (before.last) breaks.push({from: before.last, to: block.id,
        continuation: before.tail ? 'hyphen' : before.paragraph ? 'paragraph' : 'sentence'});
      flows[block.story] = {...flow, last: block.id};
      if (shared && !continues) {
        const end = prose.slice(flow.at, flow.at + 24).findIndex(word => /[.!?]$/.test(word));
        proseAt = Math.min(flow.at + (end < 0 ? 3 : end + 1), prose.length - sharedSlots * 5);
      }
    }
    parent.style.fontSize = (block.size * scale) + 'px';
    parent.style.lineHeight = (block.line * scale) + 'px';
    if (scale < .99) widths[block.id] = Number(scale.toFixed(2));
    for (const [i, row] of lines.entries()) {
      const heading = /heading|headline|subtitle|subject/.test(block.kind);
      const node = document.createElement(heading && !i ? (block.kind === 'headline' ? 'h1' : 'h2') : 'p');
      node.dataset.printLine = '1';
      node.textContent = row.text;
      if (row.gap) node.style.marginBlockStart = row.gap + 'px';
      if (row.pad) node.style.paddingInlineStart = row.pad + 'px';
      if (row.stretched) node.classList.add('justified');
      parent.append(node);
    }
  }
  for (const block of blocks) {
    if (!block.kind.endsWith('_translation') || block.story === null) continue;
    const flow = flows[block.story];
    if (flow.at !== flow.words.length || flow.tail) throw Error('translation truncated in ' + block.id);
  }
  let adjustedLines = 0;
  const boxes = [...document.querySelectorAll('[data-print-line]')].map(line => {
    const box = line.getBoundingClientRect();
    const range = document.createRange();
    range.selectNodeContents(line);
    let ink = range.getBoundingClientRect();
    const overflowing = () => ink.left < box.left - 1 || ink.right > box.right + 1;
    if (overflowing()) {
      adjustedLines++;
      line.classList.remove('justified');
      ink = range.getBoundingClientRect();
      if (overflowing()) {
        const style = getComputedStyle(line);
        const pad = parseFloat(style.paddingInlineStart);
        const available = box.width - pad - 1.5;
        const width = Math.min(ink.width, available);
        const scale = width / ink.width;
        const left = style.direction === 'rtl' ? box.right - pad - width : box.left + pad;
        // Scale the browser's measured run. Changing the font size can
        // change its metrics again, especially for a fallback glyph.
        line.style.transformOrigin = 'left center';
        line.style.transform = `translateX(${left - box.left - (ink.left - box.left) * scale}px) scaleX(${scale})`;
        ink = range.getBoundingClientRect();
      }
    }
    if (overflowing()) throw Error('horizontal overflow ' + line.parentElement.id + ' ' + [box.left, box.right, ink.left, ink.right]);
    if (box.bottom > line.parentElement.getBoundingClientRect().bottom + 1) throw Error('vertical overflow ' + line.parentElement.id);
    return [box.left, box.top, box.right, box.bottom];
  });
  return {boxes, breaks, font_scaling: widths, adjusted_lines: adjustedLines};
}
"""


def prepare_html(layout, font, latin):
    clubs = (f"@font-face{{font-family:{alias};src:url(data:font/ttf;base64,{face['data']})}}"
             for alias, face in (("Hebrew", font), ("Latin", latin)))
    paper = f"@page{{size:{layout.width}px {layout.height}px;margin:0}}"
    chunks = [f'<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8"><style>{paper}{CSS}',
              "".join(clubs), f'</style><main style="width:{layout.width}px;height:{layout.height - .5}px">']
    for block in layout.blocks:
        fields = (("left", "x"), ("top", "y"), ("width", "w"), ("height", "h"),
                  ("font-size", "size"), ("line-height", "line"))
        style = "".join(f"{dest}:{block[src]:.4f}px;" for dest, src in fields)
        style += f"font-weight:{block['weight']};"
        if block["fill"]:
            style += f"background-color:{block['fill']};"
        if block["color"]:
            style += f"color:{block['color']};"
        if block["story"] is None and not block["text"]:
            role = ' role="img" aria-label="איור"' if block["decoration"] == "illustration" else ' aria-hidden="true"'
            style_decoration = " picture" if block["decoration"] == "illustration" else ""
            chunks.append(f'<div id="{block["id"]}" class="decoration{style_decoration}" style="{style}"{role}></div>')
        else:
            if block["dir"] == "ltr":
                style += "font-family:Latin, sans-serif;"
            chunks.append(f'<section id="{escape(block["id"])}" dir="{block["dir"]}" style="{style}"></section>')
    return "".join(chunks) + "</main></html>"


def render_one(page, layout, font, latin, output, args, version, window):
    page.set_content(prepare_html(layout, font, latin), wait_until="load")
    data = page.evaluate(COMPOSE, {"blocks": layout.blocks, "stories": layout.stories,
                                  "prose": layout.words[layout.cursor:], "justify": layout.justified,
                                  "indent": layout.indent, "hyphenate": layout.hyphenate})
    folder = "unseen" if layout.family in layouts.UNSEEN else "train"
    path = Path(folder) / layout.family / f"{layout.ordinal:06d}.pdf"
    if any(box[0] < 0 or box[1] < 0 or box[2] > layout.width + .01 or box[3] > layout.height + .01
           for box in data["boxes"]):
        raise ValueError(f"DOM line fell outside the print page {layout.ordinal}: "
                         f"x={min(b[0] for b in data['boxes']):.2f}–{max(b[2] for b in data['boxes']):.2f}")
    pdf = page.pdf(prefer_css_page_size=True, print_background=True, tagged=True)
    verification = verify_pdf(pdf, data.pop("boxes"), {font["postscript"], latin["postscript"]},
                              (layout.width, layout.height))
    dest = output / path
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(pdf)
    if args.keep_html:
        dest.with_suffix(".html").write_text(page.content(), encoding="utf-8")
    return {"file": path.as_posix(), "family": layout.family, "seed": layout.seed,
            "parameters": {**layout.parameters(), **data, "font": {key: value for key, value in font.items() if key != "data"},
                           "prose": {"window": window, "sha256": args.corpus_sha256},
                           "producer": {"name": "chrome", "version": version}},
            "ambiguous": bool(layout.ambiguities), "ambiguous_blocks": layout.ambiguities, "split": folder,
            "sha256": sha256(pdf).hexdigest(), "verification": verification}


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--corpus", required=True, type=Path)
    parser.add_argument("--corpus-sha256", default=CORPUS_SHA256)
    parser.add_argument("--corpus-index", type=Path, help="shared index from an already verified corpus")
    parser.add_argument("--error-log", type=Path, help="continue a batch and report failed ordinals here")
    parser.add_argument("--font-manifest", required=True, type=Path)
    parser.add_argument("--fonts-guard", required=True, type=Path)
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--count", type=int, default=300)
    parser.add_argument("--first", type=int, default=0)
    parser.add_argument("--cases", type=int, nargs="+", help="only these ordinals, in the given order")
    parser.add_argument("--keep-html", action="store_true")
    args = parser.parse_args()
    if args.count < 1 or args.first < 0 or args.cases and len(set(args.cases)) != len(args.cases):
        parser.error("expected positive count, nonnegative first ordinal, and distinct cases")
    corpus = Corpus(args.corpus, args.corpus_sha256, args.corpus_index)
    bank = fonts(args.font_manifest, _guard(args.fonts_guard))
    latin = next(item for item in bank if item["family"] == "Arimo")
    args.output.mkdir(parents=True, exist_ok=True)
    cases = args.cases or range(args.first, args.first + args.count)
    executable = args.chrome or chrome_binary()
    with tempfile.TemporaryDirectory(prefix="tagged-chrome-", dir=args.output) as profile, sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            profile, executable_path=str(executable), headless=True, args=list(CHROME_FLAGS))
        try:
            context.route("**/*", lambda route: route.abort() if route.request.url.startswith(("http:", "https:")) else route.continue_())
            page = context.pages[0]
            session = context.new_cdp_session(page)
            version = session.send("Browser.getVersion")["product"]
            with (args.output / "pages.jsonl").open("x", encoding="utf-8") as manifest:
                for ordinal in cases:
                    family = layouts.FAMILIES[ordinal % len(layouts.FAMILIES)]
                    font = bank[ordinal % len(bank)]
                    try:
                        window, words = corpus.words(ordinal)
                        layout = layouts.Layout(ordinal, words).build()
                        row = render_one(page, layout, font, latin, args.output, args, version, window)
                    except Exception as error:
                        if args.error_log is None:
                            raise RuntimeError(f"render failed for {ordinal} ({family}, {font['family']})") from error
                        with args.error_log.open("a", encoding="utf-8") as failed:
                            failed.write(json.dumps({"ordinal": ordinal, "family": family,
                                                     "error": str(error)[:500]}, ensure_ascii=False) + "\n")
                        continue
                    manifest.write(json.dumps(row, ensure_ascii=False) + "\n")
                    manifest.flush()
            if session.send("Browser.getVersion")["product"] != version:
                raise RuntimeError("Chrome changed versions during the run")
        finally:
            context.close()


if __name__ == "__main__":
    main()
