#!/usr/bin/env python3
"""Package the verified synthetic regression release."""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import shutil
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from build_problems_suite import digest, verify_manifest
from hdocsyngen.input_reservation import verify_release
from hdocsyngen.problems import FAMILIES

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = "synthetic-hebrew-problems-v0.1.zip"


def package(candidate: Path, out: Path, expected_sha: str) -> None:
    manifest_path = candidate / "manifest.json"
    if digest(manifest_path) != expected_sha:
        raise ValueError("candidate manifest differs from the requested frozen SHA-256")
    verify_release([candidate])
    verify_manifest(candidate)
    manifest = json.loads(manifest_path.read_bytes())
    by_family = Counter(d["family"] for d in manifest["documents"])
    if by_family != Counter({family: 50 for family in FAMILIES}):
        raise ValueError("v0.1 requires 50 frozen files in every suite family")
    if (manifest["version"] != "0.1" or manifest["source"]["licence"] != "CC0-1.0"
            or manifest["generator"]["dirty_probe"]):
        raise ValueError("release requires the checked CC0 v0.1 build from committed sources")
    card = ROOT / "docs/problems_suite/DATASET-CARD.md"
    card_bytes = card.read_bytes()
    if manifest["generator"]["commit"].encode() not in card_bytes:
        raise ValueError("card and candidate disagree on the generator commit")
    roster = {name:sha for row in manifest["documents"] for name,sha in row["files"].items()}
    roster["manifest.json"] = expected_sha
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    shutil.copyfile(card, out / "README.md")
    shutil.copyfile(manifest_path, out / "manifest.json")
    with ZipFile(out / ARCHIVE, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(roster):
            item = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            item.external_attr = 0o100644 << 16
            archive.writestr(item, (candidate / name).read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(out / ARCHIVE) as archive:
        if set(archive.namelist()) != set(roster):
            raise ValueError("archive roster disagrees with candidate")
        for name, expected in roster.items():
            if sha256(archive.read(name)).hexdigest() != expected:
                raise ValueError(f"archive readback disagrees with candidate at {name}")
    with (out / "SHA256SUMS").open("x", encoding="ascii") as sums:
        for name in ("README.md", "manifest.json", ARCHIVE):
            sums.write(f"{digest(out / name)}  {name}\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("candidate", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--manifest-sha256", required=True)
    args = p.parse_args()
    package(args.candidate.resolve(), args.output.resolve(), args.manifest_sha256)
