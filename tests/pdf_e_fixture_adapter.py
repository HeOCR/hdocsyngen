"""Counts-only word check for the invented PDF-D E fixtures."""

from argparse import ArgumentParser
import json
import re
from xml.etree import ElementTree as XML
from zipfile import ZipFile

import fitz

from pdf_e_fixtures import ODF, WORD


def words(text):
    return {w for w in re.findall(r"\w+", text) if len(w) >= 4}


def main():
    parser = ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--pdf", required=True)
    args = parser.parse_args()
    with ZipFile(args.source) as source:
        if args.source.endswith(".docx"):
            root = XML.fromstring(source.read("word/document.xml"))
            units = (e.text or "" for e in root.iter(f"{{{WORD}}}t"))
        else:
            root = XML.fromstring(source.read("content.xml"))
            units = ("".join(e.itertext()) for e in root.iter(f"{{{ODF}text:1.0}}p"))
        eligible = words(" ".join(units))
    with fitz.open(args.pdf) as pdf:
        found = words(" ".join(p.get_text() for p in pdf))
        faces = {f[3].split("+")[-1] for page in pdf for f in page.get_fonts()}
    print(json.dumps({"eligible_words": len(eligible), "matched_words": len(eligible & found),
                      "method": "text_layer", "substituted_fonts": sorted(f for f in faces if "Heebo" not in f)}))


if __name__ == "__main__":
    main()
