#!/usr/bin/env python3
"""Build and verify the synthetic problems candidate for eval."""
from __future__ import annotations

import argparse
from hashlib import file_digest
from importlib.metadata import version
import json
from pathlib import Path
import platform
import subprocess
from tempfile import TemporaryDirectory

from hdocsyngen import input_reservation, problems
from hdocsyngen.fonts import Registry, doc_chars
from hdocsyngen.gold import gold
from hdocsyngen.pdf_d_faults import plant
from hdocsyngen.problems_office import slide, word, workbook
from hdocsyngen.problems_pass import criteria
from hdocsyngen.problems_verify import check_pdf, check_slide, check_word, check_workbook
from hdocsyngen.producers import SOFFICE, lo_version
from hdocsyngen.tree import dumps

NATIVE = {"docx": (word, check_word), "pptx": (slide, check_slide), "xlsx": (workbook, check_workbook)}
SOURCE = "invented generator text and structures"
PACKAGES = ("fonttools", "openpyxl", "pypdf", "PyMuPDF", "python-bidi", "python-pptx", "numpy")


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def dump(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


def git(*args):
    repo = Path(__file__).resolve().parents[1]
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def build(root, font_path, count):
    from fontTools.ttLib import TTFont

    if not 1 <= count <= 50:
        raise ValueError("count must be between 1 and 50")
    font = next((face for face in Registry.scan([font_path.parent]).files
                 if Path(face.path) == font_path and face.family == "David Libre"), None)
    if font is None or font.postscript != "DavidLibre-Regular":
        raise ValueError("Expected the installed open David Libre Regular face")
    with TTFont(font_path) as ttfont:
        license_text = ttfont["name"].getDebugName(13)
        if not license_text or "SIL Open Font License, Version 1.1" not in license_text:
            raise ValueError("David Libre file does not record the expected OFL rights")
    revision = git("rev-parse", "HEAD")
    dirty = bool(git("status", "--porcelain"))
    if count == 50 and dirty:
        raise ValueError("Commit the generator before building the full candidate")
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    (root / "files").mkdir()
    (root / "references").mkdir()
    producer_version = lo_version()
    manifest = {
        "schema": "synthetic_problems_candidate.v1", "synthetic": True, "version": "0.1",
        "generator": {"commit": revision, "dirty_probe": dirty, "python": platform.python_version(),
                      "platform": platform.platform(), "packages": {p: version(p) for p in PACKAGES}},
        "source": {"description": SOURCE, "licence": "CC0-1.0"},
        "font": {"file": font_path.name, "sha256": font.sha256, "family": font.family,
                 "postscript": font.postscript, "licence": "OFL-1.1", "embedded_licence": license_text},
        "producer": producer_version, "reservation_check": input_reservation.NOT_RUN,
        "documents": [],
    }
    with TemporaryDirectory(dir=root, prefix="build-") as work:
        scratch = Path(work)
        inputs = scratch / "inputs"
        rendered = scratch / "rendered"
        inputs.mkdir()
        rendered.mkdir()
        pdfs = []
        for family, formats in problems.FORMATS.items():
            # Exactly 50 files per family. Rotating formats assigns disjoint seeds.
            for seed in range(count):
                fmt = formats[seed % len(formats)]
                problem = problems.plan(family, seed, fmt, font.family)
                if missing := {c for c in doc_chars(problem.tree) if not c.isspace() and ord(c) not in font.cmap}:
                    raise ValueError(f"{problem.id}: missing font glyphs {sorted(missing)}")
                if fmt == "pdf":
                    native = "pptx" if family == "slide_shapes" else "docx"
                    path = inputs / f"{problem.id}.{native}"
                    _write_native(problem, native, path)
                    pdfs.append((problem, path))
                else:
                    path = root / "files" / f"{problem.id}.{fmt}"
                    _write_native(problem, fmt, path)
                    _reference(root, manifest, problem, path, f"hdocsyngen/{revision}")
        for native in ("docx", "pptx"):
            sources = sorted(inputs.glob(f"*.{native}"))
            if not sources:
                continue
            filter_name = "writer_pdf_Export" if native == "docx" else "impress_pdf_Export"
            # Separate user profile keeps all LibreOffice work headless and isolated.
            command = [SOFFICE, f"-env:UserInstallation={(scratch / 'profile').as_uri()}",
                       "--headless", "--norestore", "--convert-to", f"pdf:{filter_name}",
                       "--outdir", str(rendered)]
            for start in range(0, len(sources), 64):
                chunk = sources[start:start+64]
                result = subprocess.run(command + [str(s) for s in chunk], capture_output=True, timeout=180)
                if result.returncode or any(not (rendered / f"{s.stem}.pdf").is_file() for s in chunk):
                    raise ValueError("LibreOffice did not produce all expected PDFs")
        for problem, native_source in pdfs:
            original = rendered / f"{problem.id}.pdf"
            output = root / "files" / original.name
            try:
                audit = {"source_sha256": digest(native_source), "clean_pdf_sha256": digest(original),
                         "pages": check_pdf(original, problem, font.postscript)}
                if fault := problem.targets.get("fault"):
                    audit["fault"] = plant(original, output, font_path, fault, {}, scratch)
                else:
                    original.replace(output)
                _reference(root, manifest, problem, output, producer_version, audit)
            except Exception as e:
                raise ValueError(f"{problem.id}: {e}") from e
    if lo_version() != producer_version:
        raise ValueError("LibreOffice version changed during the build")
    if font.sha256 != digest(font_path):
        raise ValueError("Font file changed during the build")
    manifest["documents"].sort(key=lambda row: (row["family"], row["seed"]))
    dump(root / "manifest.json", manifest)
    print(f"Verified {len(manifest['documents'])} synthetic input files and wrote candidate manifest")


def _write_native(problem, fmt, path):
    writer, verifier = NATIVE[fmt]
    data = writer(problem)
    verifier(problem, data)
    path.write_bytes(data)


def _reference(root, manifest, problem, file, producer, audit=None):
    refs = root / "references"
    tree_path = refs / f"{problem.id}.tree.json"
    gold_path = refs / f"{problem.id}.gold.json"
    plan_path = refs / f"{problem.id}.plan.json"
    tree_json = dumps(problem.tree)
    tree_path.write_text(tree_json, encoding="utf-8")
    model_gold = gold(problem.tree, tree_json)
    model_gold["lineage"]["hdocsyngen_commit"] = manifest["generator"]["commit"]
    dump(gold_path, model_gold)
    dump(plan_path, {"synthetic": True, "format": problem.format, "targets": problem.targets,
                     "producer_audit": audit, "pass_rule": criteria(problem)})
    manifest["documents"].append({
        "id": problem.id, "family": problem.family, "format": problem.format,
        "seed": problem.tree.meta.seed, "producer": producer,
        "files": {str(p.relative_to(root)): digest(p) for p in (file, tree_path, gold_path, plan_path)},
    })


def verify_manifest(root, *, check_reservations=False):
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest["schema"] != "synthetic_problems_candidate.v1" or not manifest["synthetic"]:
        raise ValueError("Unexpected manifest")
    identities = []
    files = set()
    seen = set()
    for row in manifest["documents"]:
        family, seed, fmt = row["family"], row["seed"], row["format"]
        formats = problems.FORMATS[family]
        ident = f"synthetic-{family.replace('_', '-')}-{seed:04d}"
        expected = {f"files/{ident}.{fmt}", f"references/{ident}.tree.json",
                    f"references/{ident}.gold.json", f"references/{ident}.plan.json"}
        if ((family, seed) in seen or row["id"] != ident or fmt != formats[seed % len(formats)]
                or row["files"].keys() != expected):
            raise ValueError("Unexpected family, seed, format or file roster")
        seen.add((family, seed))
        for rel, expected_digest in row["files"].items():
            path = root / rel
            if path.is_symlink() or digest(path) != expected_digest:
                raise ValueError(f"Hash or symlink check failed for {rel}")
            files.add(rel)
            if rel.startswith("files/") or rel.endswith(".tree.json"):
                identities.append({"file_sha256": expected_digest})
        if fmt == "pdf":
            audit = json.loads((root / f"references/{ident}.plan.json").read_text())["producer_audit"]
            identities.extend({"file_sha256": audit[key]} for key in ("source_sha256", "clean_pdf_sha256"))
    observed = {str(p.relative_to(root)) for name in ("files", "references")
                for p in (root / name).iterdir()}
    if observed != files:
        raise ValueError("Candidate has unexpected files")
    if check_reservations:
        expected = {(family, seed) for family in problems.FAMILIES for seed in range(50)}
        if seen != expected or manifest["generator"]["dirty_probe"]:
            raise ValueError("Only a complete candidate built from committed sources can be checked")
        if not input_reservation.required():
            raise ValueError("Configure the reservation matcher in required mode")
        manifest["reservation_check"] = input_reservation.check(identities)
        input_reservation.require_checked(manifest["reservation_check"])
        temporary = root / "manifest.checked.tmp"
        with temporary.open("x", encoding="utf-8") as out:
            json.dump(manifest, out, indent=2, ensure_ascii=False, sort_keys=True)
            out.write("\n")
        temporary.replace(manifest_path)
        input_reservation.verify_release([root])
    print(f"Verified {len(files)} file hashes in {len(seen)} synthetic inputs")
    print(f"Manifest SHA-256 {digest(manifest_path)}, reservation check {manifest['reservation_check']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    builder = sub.add_parser("build")
    builder.add_argument("output", type=Path)
    builder.add_argument("--font", type=Path, required=True)
    builder.add_argument("--count", type=int, default=50, help="files per family, maximum 50")
    verifier = sub.add_parser("verify")
    verifier.add_argument("output", type=Path)
    verifier.add_argument("--check-reservations", action="store_true")
    args = parser.parse_args()
    if args.action == "build":
        build(args.output.resolve(), args.font.resolve(), args.count)
    else:
        verify_manifest(args.output, check_reservations=args.check_reservations)


if __name__ == "__main__":
    main()
