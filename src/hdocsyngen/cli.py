"""hdocsyngen command line.

  hdocsyngen build --template tender --seed 7 --pool pool.jsonl --out out/   # tree, gold and DOCX for one or more seeds (templates: tender, report, tables, forms)
  hdocsyngen verify-docx tree.json file.docx                               # check a (producer-saved) DOCX against a tree
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from . import __version__
from .gold import gold
from .input_reservation import FIELD, NOT_RUN
from .templates import TEMPLATES, build
from .textpool import TextPool
from .tree import dumps, loads, validate
from .verify import verify_docx
from .writers import docx


def cmd_build(a) -> int:
    pool = TextPool.load(a.pool, a.require_licence)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    manifest_path = out / "manifest.json"
    manifest = {"schema": "hdocsyngen_build.v0", "hdocsyngen": __version__, "template": a.template,
                "require_licence": a.require_licence,
                "pool_sha256": pool.sha256, FIELD: NOT_RUN, "docs": []}
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    for i in range(a.count):
        seed = a.seed + i
        doc_id = f"{a.template}-{seed}"
        doc = build(a.template, doc_id, seed, pool)
        problems = validate(doc)
        if problems:
            print(f"{doc_id}: invalid tree: {problems[:3]}", file=sys.stderr)
            return 1
        data = docx.write(doc)
        vp = verify_docx(doc, data)
        if vp:
            print(f"{doc_id}: DOCX does not carry the gold: {vp[:3]}", file=sys.stderr)
            return 1
        tj = dumps(doc)
        files = {f"{doc_id}.tree.json": tj.encode(),
                 f"{doc_id}.gold.json": json.dumps(gold(doc, tj), ensure_ascii=False, indent=1).encode(),
                 f"{doc_id}.docx": data}
        for name, b in files.items():
            (out / name).write_bytes(b)
        manifest["docs"].append({"doc_id": doc_id, "seed": seed,
                                 "files": {n: hashlib.sha256(b).hexdigest() for n, b in files.items()}})
    manifest[FIELD] = pool.reservation_check
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    print(f"{a.count} documents in {out}")
    return 0


def cmd_verify_docx(a) -> int:
    doc = loads(Path(a.tree).read_text(encoding="utf-8"))
    problems = verify_docx(doc, Path(a.docx).read_bytes(), check_numbering=not a.no_numbering)
    for p in problems:
        print(p)
    print("ok" if not problems else f"{len(problems)} problems")
    return 0 if not problems else 1


def cmd_pdf_readback(a) -> int:
    from .pdfcheck import read_text_layer

    doc = loads(a.tree.read_text(encoding="utf-8")) if a.tree else None
    print(json.dumps(read_text_layer(a.pdf, doc, a.twin), indent=1))
    return 0


def cmd_pilot(a) -> int:
    from . import pilot
    spec = json.loads(Path(a.spec).read_text())
    man = pilot.run(spec, Path(a.out))
    print(f"{len(man['docs'])} documents in {a.out}")
    return 0


def cmd_pilot_summary(a) -> int:
    from . import pilot
    print(json.dumps(pilot.summary(Path(a.out)), ensure_ascii=False, indent=1))
    return 0


def cmd_pilot_readback(a) -> int:
    from .pilot_readback import run

    print(json.dumps(run(a.run), ensure_ascii=False, indent=1))
    return 0


def cmd_pilot_physical_lines(a) -> int:
    from .pilot_lines import audit

    print(json.dumps(audit(a.run, a.out), ensure_ascii=True, indent=1))
    return 0


def cmd_pilot_structured_readback(a) -> int:
    from .structured_readback import run

    result = run(a.run, a.out)
    print(json.dumps({key: result[key] for key in ("expected_slots", "verified_slots")}))
    return int(result["expected_slots"] != result["verified_slots"])


def cmd_pilot_matrix(a) -> int:
    from .pilot_matrix import run

    print(json.dumps(run(a.run, a.native_audit, a.out, a.tessdata, a.limit), sort_keys=True,
                     separators=(",", ":")))
    return 0


def cmd_pdf_d_e(a) -> int:
    from . import pdf_e, pdf_e_export
    from .pdf_e_safety import IsolationError

    try:
        if a.phase == "pin":
            pdf_e_export.pin(a.adapter, a.scope, a.out, a.tectonic_cache)
        elif a.phase == "screen":
            pdf_e.screen(a.pool, a.pool_sha256, a.source_root, a.out)
        else:
            pdf_e_export.run(a.input_list, a.list_sha256, a.chain_pin, a.chain_pin_sha256,
                             a.source_root, a.adapter, a.out, a.screen_ledger, a.screen_sha256,
                             a.canary_receipt, a.canary_sha256)
    except IsolationError as error:
        print(f"PDF-D E blocked: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        # Producer or parser diagnostics can include local paths or source text.
        print(f"PDF-D E aborted ({type(error).__name__})", file=sys.stderr)
        return 1
    return 0


def cmd_pdf_d_g(a) -> int:
    from .pdf_d import run
    from .pdf_d_faults import FAULTS

    manifest = run(a.seed, a.count, a.font, a.out, a.route, a.fault or FAULTS, a.scratch)
    print(json.dumps(manifest["counts"], sort_keys=True))
    return 0


def cmd_native_pilot(a) -> int:
    from .native_pilot import run

    result = run(a.trees, a.font_dir, a.out, a.layout_plan)
    print(json.dumps({key: result[key] for key in ("trees", "expected_slots", "verified_slots", "pages")}))
    return 1 if result["failures"] else 0


def cmd_procurement(a) -> int:
    from .procurement import generate

    result = generate(a.seed, a.count, a.out, a.font, a.scanifier, line_layouts=a.line_layouts)
    print(json.dumps(result["counts"], sort_keys=True))
    return 0


def cmd_procurement_lines(a) -> int:
    from .procurement_lines import export

    result = export(a.corpus, a.font, a.out, a.limit)
    print(json.dumps({key: result[key] for key in ("page_count", "line_count")}))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="hdocsyngen")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--template", choices=TEMPLATES, required=True)
    b.add_argument("--seed", type=int, required=True)
    b.add_argument("--count", type=int, default=1)
    b.add_argument("--pool", required=True)
    b.add_argument("--require-licence", default=None, help="keep only pool entries with this licence, e.g. CC0-1.0")
    b.add_argument("--out", required=True)
    b.set_defaults(func=cmd_build)
    v = sub.add_parser("verify-docx")
    v.add_argument("tree")
    v.add_argument("docx")
    v.add_argument("--no-numbering", action="store_true", help="skip numPr checks (producers may restructure lists)")
    v.set_defaults(func=cmd_verify_docx)
    r = sub.add_parser("pdf-readback", help="audit a synthetic PDF text layer (needs the pdf and readback extras)")
    r.add_argument("pdf", type=Path)
    r.add_argument("--tree", type=Path, help="source tree for the LTR check (requires --twin)")
    r.add_argument("--twin", type=Path, help="colour twin for the LTR check (requires --tree)")
    r.set_defaults(func=cmd_pdf_readback)
    pl = sub.add_parser("pilot", help="run the pilot (needs the pdf, fonts and readback extras and the producers)")
    pl.add_argument("--spec", required=True)
    pl.add_argument("--out", required=True)
    pl.set_defaults(func=cmd_pilot)
    ps = sub.add_parser("pilot-summary")
    ps.add_argument("out")
    ps.set_defaults(func=cmd_pilot_summary)
    pr = sub.add_parser("pilot-readback", help="audit saved synthetic pilot PDFs without rerunning producers")
    pr.add_argument("run", type=Path, help="saved pilot directory")
    pr.set_defaults(func=cmd_pilot_readback)
    lines = sub.add_parser("pilot-physical-lines", help="verify wrapped TRAIN reference lines")
    lines.add_argument("run", type=Path, help="saved projection-screened pilot directory")
    lines.add_argument("--out", type=Path, required=True, help="new private directory for exact line sidecars")
    lines.set_defaults(func=cmd_pilot_physical_lines)
    sr = sub.add_parser("pilot-structured-readback", help="verify native PDF text, tables and forms")
    sr.add_argument("run", type=Path, help="saved pilot directory")
    sr.add_argument("--out", type=Path, required=True, help="new private directory for exact line and structure sidecars")
    sr.set_defaults(func=cmd_pilot_structured_readback)
    pm = sub.add_parser("pilot-matrix", help="run the implemented downstream routes on audited native PDFs")
    pm.add_argument("run", type=Path, help="saved pilot directory")
    pm.add_argument("--native-audit", type=Path, required=True, help="pilot-readback JSON for this pilot")
    pm.add_argument("--out", type=Path, required=True, help="local matrix artifacts and resumable slot receipts")
    pm.add_argument("--tessdata", type=Path, required=True, help="same directory as TESSDATA_PREFIX")
    pm.add_argument("--limit", type=int, help="only the first N native slots, for timing or smoke tests")
    pm.set_defaults(func=cmd_pilot_matrix)
    part_e = sub.add_parser("pdf-d-e", help="pin or run the offline PDF-D E chains")
    steps = part_e.add_subparsers(dest="phase", required=True)
    pin = steps.add_parser("pin", help="freeze app, options, font and adapter identities")
    pin.add_argument("--adapter", type=Path, required=True)
    pin.add_argument("--scope", choices=("synthetic", "published"), required=True)
    pin.add_argument("--out", type=Path, required=True)
    pin.add_argument("--tectonic-cache", type=Path, help="include the optional offline Pandoc/LaTeX chain")
    pin.set_defaults(func=cmd_pdf_d_e)
    screening = steps.add_parser("screen", help="screen a pinned pool before seeded selection")
    for name in ("pool", "source-root", "out"):
        screening.add_argument("--" + name, type=Path, required=True)
    screening.add_argument("--pool-sha256", required=True)
    screening.set_defaults(func=cmd_pdf_d_e)
    part_e_run = steps.add_parser("run", help="run a pinned, screened list with per-chain controls")
    part_e_run.add_argument("--canary-receipt", type=Path, help="required for a published export")
    part_e_run.add_argument("--canary-sha256", help="SHA-256 of the invented-file canary receipt")
    for name in ("input-list", "chain-pin", "screen-ledger", "source-root", "adapter", "out"):
        part_e_run.add_argument("--" + name, type=Path, required=True)
    for name in ("list-sha256", "chain-pin-sha256", "screen-sha256"):
        part_e_run.add_argument("--" + name, required=True)
    part_e_run.set_defaults(func=cmd_pdf_d_e)
    generated = sub.add_parser("pdf-d-g", help="build a source-verified PDF-D G matrix of invented PDFs")
    generated.add_argument("--seed", type=int, default=29202801)
    generated.add_argument("--count", type=int, default=25)
    generated.add_argument("--font", type=Path, required=True)
    generated.add_argument("--out", type=Path, required=True)
    generated.add_argument("--scratch", type=Path, required=True)
    generated.add_argument("--route", action="append", choices=("word", "lo", "chrome", "quartz", "latex"))
    from .pdf_d_faults import FAULTS
    generated.add_argument("--fault", action="append", choices=FAULTS)
    generated.set_defaults(func=cmd_pdf_d_g)
    native = sub.add_parser("native-pilot", help="run Word, LibreOffice and Chrome with literal per-page GT")
    native.add_argument("--trees", type=Path, required=True, help="directory of approved source tree JSON files")
    native.add_argument("--font-dir", type=Path, action="append", required=True, help="open declared fonts")
    native.add_argument("--out", type=Path, required=True, help="new local output directory")
    native.add_argument("--layout-plan", type=Path,
                        help="JSON object mapping one-page tree IDs to the first left-column block ID or null")
    native.set_defaults(func=cmd_native_pilot)
    fixture = sub.add_parser("procurement", help="build verified fictional procurement fixtures")
    fixture.add_argument("--seed", type=int, default=20261129)
    fixture.add_argument("--count", type=int, default=60)
    fixture.add_argument("--font", type=Path, required=True, help="open Hebrew TrueType font")
    fixture.add_argument("--scanifier", type=Path, required=True, help="checkout of HeOCR/hocrsyngen")
    fixture.add_argument("--out", type=Path, required=True, help="new output directory")
    fixture.add_argument("--line-layouts", action="store_true", help="add targeted line-detection layouts")
    fixture.set_defaults(func=cmd_procurement)
    lines = sub.add_parser("procurement-lines", help="verify and export per-line truth from a frozen corpus")
    lines.add_argument("--corpus", type=Path, required=True)
    lines.add_argument("--font", type=Path, required=True)
    lines.add_argument("--out", type=Path, required=True)
    lines.add_argument("--limit", type=int)
    lines.set_defaults(func=cmd_procurement_lines)
    a = ap.parse_args(argv)
    if a.cmd == "pdf-readback" and (a.tree is None) != (a.twin is None):
        r.error("--tree and --twin must be supplied together")
    return a.func(a)


if __name__ == "__main__":
    raise SystemExit(main())
