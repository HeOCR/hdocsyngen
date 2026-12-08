#!/usr/bin/env python3
"""Build unchecked, synthetic DOCX development fixtures. Never a release package."""
import argparse
import hashlib
import json
from pathlib import Path

from hdocsyngen import problems
from hdocsyngen.gold import gold
from hdocsyngen.tree import dumps
from hdocsyngen.verify import verify_docx
from hdocsyngen.writers import docx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new directory; must not already exist")
    parser.add_argument("--count", type=int, default=50, help="documents per implemented family")
    args = parser.parse_args()
    if args.count < 1:
        parser.error("--count must be positive")
    args.out.mkdir(parents=True, exist_ok=False)
    manifest = {"schema": "synthetic_problems_dev.v1", "synthetic": True,
                "status": "development only; not registered or release-ready",
                "reservation_check": "not run", "source": "invented",
                "producer": "hdocsyngen DOCX writer; no external renderer",
                "documents": []}
    for family in ("bidi_runs", "rtl_numbers", "rtl_dates", "footnotes", "rtl_tables"):
        for seed in range(args.count):
            tree = problems.build(family, seed)
            data = docx.write(tree)
            errors = verify_docx(tree, data)
            if errors:
                raise ValueError(f"{tree.doc_id}: {errors}")
            tree_json = dumps(tree)
            files = {f"{tree.doc_id}.docx": data,
                     f"{tree.doc_id}.tree.json": tree_json.encode(),
                     f"{tree.doc_id}.gold.json": (json.dumps(gold(tree, tree_json), ensure_ascii=False,
                         sort_keys=True, indent=2) + "\n").encode()}
            hashes = {}
            for name, payload in files.items():
                (args.out / name).write_bytes(payload)
                hashes[name] = hashlib.sha256(payload).hexdigest()
            manifest["documents"].append({"id": tree.doc_id, "family": family, "seed": seed, "files": hashes})
    (args.out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(f"Built {len(manifest['documents'])} synthetic development DOCX documents; reservation check not run")


if __name__ == "__main__":
    main()
