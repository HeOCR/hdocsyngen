"""Fetch the pinned open-font files for the tagged reading-order fixture."""
from __future__ import annotations

import argparse
from hashlib import sha1, sha256
import json
from pathlib import Path
import subprocess
from urllib.parse import quote
from urllib.request import Request, urlopen

REVISION = "4662aa00aa3cbe69de11428b65ead922c2ab9683"
GOOGLE_FAMILIES = (
    "Alef", "Arimo", "Assistant", "Bellefair", "Bona Nova", "Cardo", "Cousine",
    "David Libre", "Frank Ruhl Libre", "Fredoka", "Heebo", "IBM Plex Sans Hebrew",
    "Karantina", "Libertinus Serif", "Lunasima", "Miriam Libre", "Noto Sans Hebrew",
    "Noto Serif Hebrew", "Open Sans", "Playpen Sans Hebrew", "Rubik", "Secular One",
    "Suez One", "Varela Round", "Amatic SC",
)
SERIFS = frozenset(("Bellefair", "Bona Nova", "Cardo", "David Libre", "Frank Ruhl Libre",
                    "Libertinus Serif", "Noto Serif Hebrew", "Suez One"))
CORPUS_URL = ("https://huggingface.co/datasets/HeOCR/htext-pby/resolve/"
              "aa1039d3b6d7f791c153c743458f02624bf2369a/data/pby_lines_il_plain_v3.txt")
CORPUS_SHA256 = "e2e84c9fc826acfaaa367aa704dedd6d30a0270dabd1077a6cfd7182139d2caf"
HEBREW_PRINT = set(map(ord, "אבגדהוזחטיכלמנסעפצקרשתךםןףץ0123456789.,?!:;-'\"()"))


def fetch(url):
    req = Request(url, headers={"User-Agent": "hdocsyngen-reading-order"})
    with urlopen(req, timeout=35) as response:
        return response.read()


def coverage(path):
    from fontTools.ttLib import TTFont

    with TTFont(path, lazy=True) as font:
        return frozenset(font.getBestCmap() or {})


def prepare_fonts(directory, guard):
    directory.mkdir(parents=True, exist_ok=True)
    manifest = directory / "fonts.json"
    if manifest.is_file():
        return
    catalog = []
    for family in GOOGLE_FAMILIES:
        slug = family.lower().replace(" ", "")
        guard.check(family)
        reference = f"ofl/{slug}"
        listing = json.loads(subprocess.check_output(
            ["gh", "api", f"repos/google/fonts/contents/{reference}?ref={REVISION}"], timeout=35))
        names = {item["name"] for item in listing}
        if "OFL.txt" not in names:
            raise ValueError(f"Open licence missing at the pinned revision for {family}")
        faces = [item["name"] for item in listing if item["name"].endswith((".ttf", ".otf"))
                 and "italic" not in item["name"].lower()]
        name = min(faces, key=lambda face: (not face.endswith("-Regular.ttf"), "[" not in face, face))
        url = f"https://raw.githubusercontent.com/google/fonts/{REVISION}/{reference}/{quote(name)}"
        path = directory / name
        git_sha = next(item["sha"] for item in listing if item["name"] == name)
        data = path.read_bytes() if path.is_file() else fetch(url)
        if sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != git_sha:
            raise ValueError(f"Pinned font has different bytes: {family}")
        if not path.is_file():
            path.write_bytes(data)
        guard.check(path)
        if not HEBREW_PRINT <= coverage(path):
            raise ValueError(f"Hebrew and punctuation coverage is incomplete in {family}")
        catalog.append({"family": family, "file": name, "sha256": sha256(path.read_bytes()).hexdigest(),
                        "licence": "OFL-1.1", "source": url, "serif": family in SERIFS})
        print(family, flush=True)
    manifest.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")


def main():
    import importlib.util

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fonts-guard", required=True, type=Path)
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("fonts_guard", args.fonts_guard)
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    prepare_fonts(args.output, guard)


if __name__ == "__main__":
    main()
