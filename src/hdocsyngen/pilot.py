"""The pilot run (design note §9): trees × Word for Mac, LibreOffice and Chrome, plus print-to-image and OCR layers.

`run(spec, out)` writes, per document, the tree, the gold, the DOCX and HTML (plain and colour twin), every producer
output, and a result record (producer records, DOCX checks, PDF checks, census, producer labels). `summary(out)`
aggregates the records for the pilot report. Word's version is checked before and after the run and per document;
a change aborts the run (`producers.VersionChanged`).

Spec (JSON): {"seed_base": int, "templates": {"tender": 24, "report": 24}, "pool": path, "require_licence":
"CC0-1.0", "fonts_dirs": [...], "producers": ["word", "lo", "chrome"], "image_sample": 12, "grain_sample": 12}
"""
from __future__ import annotations

import hashlib
import json
import random
import shutil
import traceback
from collections import Counter, defaultdict
from importlib.util import find_spec
from pathlib import Path

from . import __version__
from . import fonts as F
from . import imagepdf as I
from . import input_reservation
from . import pdfcheck as C
from . import producers as P
from .gold import gold
from .labels import producer_labels, read_export
from .numbering import model_labels
from .pilot_filter import PilotFilter
from .templates import build
from .templates import tender
from .textpool import TextPool
from .tree import dumps, loads, validate
from .verify import verify_docx
from .writers import docx as DOCX
from .writers import html as HTML


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


BULLETS = {"•", "–", "-", "*", "◦", "▪", "·"}


def _label_diffs(doc, producer: dict[str, str]) -> dict:
    model = model_labels(doc)
    out = Counter()
    for pid, m in model.items():
        if pid not in producer:
            out["unmatched"] += 1
        elif m.strip() != producer[pid].strip():
            # LibreOffice's text export writes every bullet as U+2022, whatever the PDF draws: bullets agree as a class.
            if m.strip() in BULLETS and producer[pid].strip() in BULLETS:
                out["same_bullet_class"] += 1
            else:
                out["differ"] += 1
        else:
            out["same"] += 1
    return dict(out)


def _lo_label_export(doc, source: Path, folder: Path, pin: dict[str, str], result: dict) -> dict | None:
    # A TXT filter hang must not discard the independently verified PDF/DOCX.
    try:
        receipt = P.lo_convert(source, folder, outputs=("txt",), timeout=45)
    except P.VersionChanged:
        raise
    except P.ProducerError as exc:
        result["label_export_error"] = str(exc)
        return None
    P.require_receipt_version("lo", receipt, pin)
    if receipt["input_sha256"] != result["plain"]["input_sha256"]:
        raise ValueError("LibreOffice label source differs from the PDF source")
    result["label_export"] = receipt
    label_file = folder / receipt["outputs"]["txt"]["path"]
    labels, _ = producer_labels(doc, read_export(label_file))
    return labels


def producer_gold(g: dict, producer: str, r: dict, pdf_name: str) -> dict:
    """The gold for one producer's PDF: the tree gold plus the observed layers (design note §3.2): `label_producer`
    (the scored reference, eval), the pages of every block, `not_rendered`, and the twin's geometry shift."""
    import copy
    out = copy.deepcopy(g)
    out["producer"] = {"name": producer, "pdf": pdf_name, "version": r["plain"]["version"],
                       "pdf_sha256": r["plain"]["outputs"]["pdf"]["sha256"]}
    labels = r.get("labels")
    out["label_basis"] = "producer" if labels is not None else "model"
    checks = r["pdf_check"]["blocks"]
    moved = r["pdf_check"].get("moved_blocks", {})
    for b in out["blocks"]:
        c = checks.get(b["id"])
        if c is not None:
            b["pages"] = c["pages"]
            if c.get("not_rendered"):
                b["not_rendered"] = True
            if c.get("partially_rendered"):
                b["partially_rendered"] = True
            b["geometry_ok"] = c.get("geometry_ok", True)
            if b["id"] in moved:
                b["twin_shift_pt"] = moved[b["id"]]
        if labels is not None and "label_model" in b:
            b["label_producer"] = labels.get(b["id"])
    pv = r["pdf_check"].get("page_values", {})
    for kind in ("header", "footer"):
        for f in out["furniture"][kind]:
            c = checks.get(f["id"])
            if c is not None:
                f["pages"] = c["pages"]
            if f.get("fields"):
                f["page_values"] = [{"page": v["page"], "field_offset": v["field_offset"], "text": v["text"]}
                                    for v in pv.get(f["id"], [])]
    out["checks"] = {"twin_geometry": {"match": "order-free, same page and character",
                                       "shift_recorded_over_pt": C.SHIFT_RECORD_PT,
                                       "geometry_ok_false_over_pt": C.GEOMETRY_OK_PT,
                                       "document_fails_when": "the glyph multiset per page differs"},
                     "partial_clipping": {"pixels_per_glyph_below_share_of_median": C.PARTIAL_CLIP_RATIO},
                     "label_comparison": "exact after stripping; bullet glyphs equal any bullet (a class)",
                     "fonts": "hard: every PDF font is a PostScript name of the requested open family"}
    return out


def run_doc(template: str, seed: int, pool: TextPool, reg: F.Registry, out: Path,
            version_pins: dict[str, dict[str, str]],
            image: bool, grain: bool, *, source=None, hold_lo_label: bool = False,
            source_bytes: bytes | None = None) -> dict:
    doc = source if source is not None else build(template, f"{template}-{seed}", seed, pool)
    doc_id = doc.doc_id
    if source is not None:
        raw = source_bytes if source_bytes is not None else dumps(doc).encode("utf-8")
        if source_bytes is not None and loads(raw.decode("utf-8")) != doc:
            raise ValueError("Pinned source bytes and input tree differ")
        reservation_check = input_reservation.check(input_reservation.tree_identities(raw, doc.meta.text_sources))
    else:
        if source_bytes is not None:
            raise ValueError("Pinned source bytes require the input tree")
        reservation_check = pool.reservation_check
        if input_reservation.required():
            input_reservation.require_checked(reservation_check)
    if source_bytes is None:
        font_files = F.fit_font(doc, reg, random.Random(seed))
        tj = dumps(doc)
    else:
        tj = source_bytes.decode("utf-8")
        font_files = reg.manifest(doc.meta.font)
        if (doc.meta.font in F.HELD_OUT_FAMILIES
                or any(face["sha256"] in F.HELD_OUT_SHA256 for face in font_files)):
            raise F.HeldOutFontError(f"{doc_id}: pinned source uses a held-out font")
        if not font_files or reg.missing(doc.meta.font, F.doc_chars(doc)):
            raise ValueError(f"{doc_id}: pinned open font does not cover the source")
    problems = validate(doc)
    if problems:
        return {"doc_id": doc_id, "error": f"invalid tree: {problems[:3]}"}
    d = out / doc_id
    d.mkdir(parents=True, exist_ok=True)
    allowed = reg.postscript_names(doc.meta.font)
    gold_doc = gold(doc, tj)
    files = {"tree.json": tj.encode(), "gold.json": json.dumps(gold_doc, ensure_ascii=False, indent=1).encode(),
             "docx": DOCX.write(doc), "twin.docx": DOCX.write(doc, twin=True),
             "html": HTML.write(doc, inline_note_marks=source is not None),
             "twin.html": HTML.write(doc, twin=True, inline_note_marks=source is not None)}
    for name, b in files.items():
        (d / f"{doc_id}.{name}").write_bytes(b)
    rec = {"doc_id": doc_id, "template": template, "seed": seed, "font": doc.meta.font, "font_files": font_files,
           input_reservation.FIELD: reservation_check,
           "sources": {n: _sha(b) for n, b in files.items()}, "docx_self_check": verify_docx(doc, files["docx"]),
           "producers": {}}
    plain_docx, twin_docx = d / f"{doc_id}.docx", d / f"{doc_id}.twin.docx"
    plain_html, twin_html = d / f"{doc_id}.html", d / f"{doc_id}.twin.html"
    for prod, version_pin in version_pins.items():
        r: dict = {}
        try:
            if prod == "word":
                r["plain"] = P.word_convert(plain_docx, d / "word")
                r["twin"] = P.word_convert(twin_docx, d / "word", outputs=("pdf",))
                plain_pdf, twin_pdf = d / "word" / f"{doc_id}.word.pdf", d / "word" / f"{doc_id}.twin.word.pdf"
                resaved = d / "word" / f"{doc_id}.word.docx"
                labels, unmatched = producer_labels(doc, read_export(d / "word" / f"{doc_id}.word.labels.tsv"))
            elif prod == "lo":
                r["plain"] = P.lo_convert(plain_docx, d / "lo", outputs=("pdf", "docx"))
                r["twin"] = P.lo_convert(twin_docx, d / "lo", outputs=("pdf",))
                plain_pdf, twin_pdf = d / "lo" / f"{doc_id}.lo.pdf", d / "lo" / f"{doc_id}.twin.lo.pdf"
                resaved = d / "lo" / f"{doc_id}.lo.docx"
                if hold_lo_label:
                    r["label_export_error"] = "Model basis retained by prior pilot hold"
                    labels = None
                else:
                    labels = _lo_label_export(doc, plain_docx, d / "lo", version_pin, r)
            elif prod == "chrome":
                r["plain"] = P.chrome_convert(plain_html, d / "chrome")
                r["twin"] = P.chrome_convert(twin_html, d / "chrome")
                plain_pdf, twin_pdf = d / "chrome" / f"{doc_id}.chrome.pdf", d / "chrome" / f"{doc_id}.twin.chrome.pdf"
                resaved, labels, unmatched = None, None, None
            else:
                raise ValueError(prod)
            for kind in ("plain", "twin"):
                P.require_receipt_version(prod, r[kind], version_pin)
            if resaved is not None:
                r["resaved_docx_check"] = verify_docx(doc, resaved.read_bytes())
            if labels is not None:
                r["labels"] = labels
                r["label_agreement"] = _label_diffs(doc, labels)
            r["pdf_check"] = C.verify_pdf(doc, plain_pdf, twin_pdf, allowed)
            r["text_readback"] = C.read_text_layer(plain_pdf, doc, twin_pdf)
            r["census"] = C.census(plain_pdf)
            pg = producer_gold(gold_doc, prod, r, plain_pdf.name)
            (d / f"{doc_id}.{prod}.gold.json").write_text(json.dumps(pg, ensure_ascii=False, indent=1))
            if image:
                for dpi in (200, 300):
                    ip = d / prod / f"{doc_id}.{prod}.img{dpi}.pdf"
                    pages = d / prod / f"pages{dpi}"
                    r[f"img{dpi}"] = I.rasterise(plain_pdf, ip, dpi, 85, 0.0, seed, keep_pages=pages)
                    r[f"img{dpi}"]["text_readback"] = C.read_text_layer(ip)
                    if dpi == 200:
                        jpgs = sorted(pages.glob("*.jpg"))
                        for lang in ("heb", "eng"):
                            op = d / prod / f"{doc_id}.{prod}.img200.ocr_{lang}.pdf"
                            r[f"ocr_{lang}"] = I.ocr_layer(jpgs, op, lang, 200)
                            r[f"ocr_{lang}"]["census"] = C.census(op)
                            r[f"ocr_{lang}"]["text_readback"] = C.read_text_layer(op)
            if grain:
                q = random.Random(seed).randint(40, 70)
                gp = d / prod / f"{doc_id}.{prod}.grain200q{q}.pdf"
                r["grain"] = I.rasterise(plain_pdf, gp, 200, q, 1.0, seed)
                r["grain"]["text_readback"] = C.read_text_layer(gp)
        except P.VersionChanged:
            raise
        except Exception as e:                                   # a producer failure is a result, not a crash
            for kind in ("plain", "twin"):
                if kind in r:
                    P.require_receipt_version(prod, r[kind], version_pin)
            r["error"] = f"{type(e).__name__}: {e}"
            r["traceback"] = traceback.format_exc(limit=3)
        rec["producers"][prod] = r
    (d / f"{doc_id}.result.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1))
    return rec


def run(spec: dict, out: Path) -> dict:
    pool = TextPool.load(spec["pool"], spec.get("require_licence"), expected_sha256=spec.get("pool_sha256"))
    if not shutil.which("pdftotext") or any(find_spec(module) is None for module in ("pymupdf", "bidi")):
        raise RuntimeError("pilot text read-back needs pdftotext (Poppler) and the readback extra")
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("Use an empty output directory for the producer pilot")
    filtering = spec.get("protected_projections")
    if filtering is not None and spec.get("intended_split") != "train":
        raise ValueError("Protected-projection pilot runs require an explicit TRAIN split")
    guard = PilotFilter(Path(filtering["manifest"]), filtering["sha256"]) if filtering is not None else None
    reg = F.Registry.scan([Path(p).expanduser() for p in spec["fonts_dirs"]])
    producers = spec.get("producers", ["word", "lo", "chrome"])
    if not producers or len(set(producers)) != len(producers):
        raise ValueError("Missing or repeated pilot producers")
    pins = {prod: P.version_snapshot(prod) for prod in producers}
    versions0 = {prod: pins[prod]["version"] if prod in pins else None for prod in ("word", "lo", "chrome")}
    manifest = {"schema": "hdocsyngen_pilot.v0", "hdocsyngen": __version__, "spec": spec,
                input_reservation.FIELD: input_reservation.NOT_RUN,
                "pool_sha256": pool.sha256, "versions": versions0, "producer_builds": pins,
                "fonts": [{"family": f.family, "file": Path(f.path).name, "postscript": f.postscript,
                           "sha256": f.sha256, "licence": F.OPEN_FAMILIES[f.family]} for f in reg.files],
                "docs": []}
    n = 0
    if guard:
        manifest["protected_projections"] = guard.pins
        manifest["rejected_source_trees"] = 0
    for template, count in spec["templates"].items():
        for i in range(count):
            seed = spec["seed_base"] + (0 if template == "tender" else 100_000) + i
            source = None
            hold_lo_label = f"{template}-{seed}" in spec.get("hold_lo_labels", ())
            if guard:
                source, rejected = _screened_source(guard, template, seed, pool)
                manifest["rejected_source_trees"] += rejected
                seed = source.meta.seed
            rec = run_doc(template, seed, pool, reg, out, pins, image=n < spec.get("image_sample", 0),
                          grain=n < spec.get("grain_sample", 0), source=source, hold_lo_label=hold_lo_label)
            result_path = f"{rec['doc_id']}/{rec['doc_id']}.result.json"
            manifest["docs"].append({"doc_id": rec["doc_id"], "result": result_path,
                                     "result_sha256": _sha((out / result_path).read_bytes())})
            n += 1
            (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    final_pins = {prod: P.version_snapshot(prod) for prod in pins}
    if final_pins != pins:
        raise P.VersionChanged(f"{pins} -> {final_pins}")
    manifest["versions_after"] = {prod: final_pins[prod]["version"] if prod in final_pins else None
                                  for prod in versions0}
    manifest["producer_builds_after"] = final_pins
    manifest[input_reservation.FIELD] = pool.reservation_check
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    return manifest


def _screened_source(guard: PilotFilter, template: str, seed: int, pool: TextPool):
    for attempt in range(256):
        trial_seed = seed + attempt * 1_000_000
        doc_id = f"{template}-{trial_seed}"
        if template == "tender":
            doc = tender.build(doc_id, trial_seed, pool, reject_cell=lambda value: bool(guard.hits(value)))
        else:
            doc = build(template, doc_id, trial_seed, pool)
        if guard.prepare(doc):
            return doc, attempt
    raise ValueError(f"No projection-disjoint source tree for {template}-{seed}")


def summary(out: Path) -> dict:
    man = json.loads((out / "manifest.json").read_text())
    agg: dict = defaultdict(lambda: defaultdict(Counter))
    for entry in man["docs"]:
        rec = json.loads((out / entry["result"]).read_text())
        for prod, r in rec.get("producers", {}).items():
            a = agg[prod]
            a["docs"]["n"] += 1
            if "error" in r:
                a["docs"]["error"] += 1
                continue
            pc = r["pdf_check"]
            a["docs"]["label_export_error"] += int("label_export_error" in r)
            a["docs"]["gold_ok"] += int(not pc["problems"])
            a["docs"]["font_fail"] += int(any("font" in p for p in pc["problems"]))
            a["docs"]["geometry_fail"] += int(any("geometry" in p for p in pc["problems"]))
            a["docs"]["text_fail"] += int(any("characters not in" in p for p in pc["problems"]))
            a["blocks"]["not_rendered"] += len(pc["not_rendered"])
            a["blocks"]["partially_rendered"] += len(pc.get("partially_rendered", []))
            a["blocks"]["geometry_not_ok"] += sum(1 for b in pc["blocks"].values() if not b.get("geometry_ok", True))
            a["docs"]["clipping_partial"] += int(bool(pc.get("partially_rendered")))
            a["docs"]["clipping_whole_block"] += int(bool(pc["not_rendered"]))
            if "resaved_docx_check" in r:
                a["docs"]["resaved_docx_ok"] += int(not r["resaved_docx_check"])
            for k, v in r.get("label_agreement", {}).items():
                a["labels"][k] += v
            for pg in r["census"]["pages"]:
                c = a["pages"]
                c["n"] += 1
                c["t2_signal_ge_0.5"] += int(pg["t2_signal"] >= 0.5)
                c["type3"] += int(pg["type3_fonts"] > 0)
                c["font_without_tounicode"] += int(pg["fonts_without_tounicode"] > 0)
                c["pua"] += int(pg["pua_share"] > 0)
                c["single_glyph_runs_majority"] += int(pg["single_glyph_runs_share"] > 0.5)
            a["census"][f"producer={r['census']['producer']}"] += 1
            a["census"][f"struct_tree={r['census']['struct_tree']}"] += 1
            for lang in ("heb", "eng"):
                if f"ocr_{lang}" in r:
                    for pg in r[f"ocr_{lang}"]["census"]["pages"]:
                        a[f"ocr_{lang}_pages"]["n"] += 1
                        a[f"ocr_{lang}_pages"]["t2_signal_ge_0.5"] += int(pg["t2_signal"] >= 0.5)
    return {"pilot": man["spec"], "versions": man["versions"], "by_producer": {p: {k: dict(v) for k, v in a.items()}
                                                                                for p, a in agg.items()}}
