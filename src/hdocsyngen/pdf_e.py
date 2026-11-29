"""Run the PDF-D E chains with private paths and aggregate-only output."""

from __future__ import annotations

from collections import Counter
from hashlib import file_digest, sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import re
import sys

from . import producers
from .pdf_e_safety import FetchAttempt, HostFirewall, IsolationError, PF_RULE, Rejected, inspect_html, inspect_source


LABEL = "our PDF exports of published documents"
INPUT_SCHEMA = "hdoc_pdf_d_e_inputs.v1"
PIN_SCHEMA = "hdoc_pdf_d_e_chains.v1"
CHAINS = {
    "word": "Word native PDF export",
    "libreoffice": "LibreOffice Writer native PDF export",
    "browser": "LibreOffice Writer HTML export, then Chrome print",
}
PIN_FILES = ("pdf_e.py", "pdf_e_safety.py", "producers.py", "cli.py")
OPTIONS = {
    "word": {"read_only": True, "format": "save as PDF (Quartz)", "active_fields": "reject",
             "settings": producers.WORD_OFFLINE_OPTIONS},
    "libreoffice": {"filter": producers.LO_PDF, "profile": "separate per file"},
    "browser": {"html_filter": producers.LO_HTML, "chrome_flags": producers.CHROME_FLAGS,
                "html_policy": "local images and static markup"},
}
LO_PROFILE = b'''<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting">
<prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop>
<prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop>
</item>
<item oor:path="/org.openoffice.Office.Writer/Content/Update">
<prop oor:name="Link" oor:op="fuse"><value>2</value></prop>
<prop oor:name="Field" oor:op="fuse"><value>false</value></prop>
<prop oor:name="Chart" oor:op="fuse"><value>false</value></prop>
</item>
</oor:items>
'''


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def json_bytes(data):
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def _private_json(path, data):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(json_bytes(data))


def _pin_bytes(path, expected):
    data = path.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError("input pin mismatch")
    return json.loads(data)


def _installed_fonts():
    roots = [Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home() / "Library/Fonts",
             producers.WORD_APP / "Contents/Resources", Path(producers.SOFFICE).parent.parent / "Resources"]
    extensions = {".ttf", ".ttc", ".otf", ".otc", ".dfont"}
    result = {}
    for root in roots:
        if root.is_dir():
            for path in sorted(root.rglob("*")):
                if path.suffix.lower() in extensions and path.is_file():
                    result[str(path)] = digest(path)
    if not result:
        raise ValueError("no fonts to pin")
    return result


def snapshot(adapter, scope):
    return {"schema": PIN_SCHEMA, "label": LABEL, "scope": scope, "chains": CHAINS,
            "versions": {r: producers.version_snapshot(r) for r in ("word", "lo", "chrome")},
            "os": platform.platform(), "python": sys.version,
            "options": OPTIONS, "network": {"mode": "host_pf", "rule": PF_RULE},
            "lo_profile_sha256": sha256(LO_PROFILE).hexdigest(),
            "fonts": _installed_fonts(), "verification": {"adapter_sha256": digest(adapter),
               "pymupdf": version("PyMuPDF")},
            "recipe_sha256": {name: digest(Path(__file__).with_name(name)) for name in PIN_FILES}}


def pin(adapter, scope, output):
    value = snapshot(adapter, scope)
    _private_json(output, value)
    print(json.dumps({"chains": len(CHAINS), "scope": scope, "pin_sha256": digest(output)}))


def _owned_file(root, relative):
    if not isinstance(relative, str) or Path(relative).is_absolute():
        raise ValueError("invalid local path")
    absolute = root / relative
    path = absolute.resolve(strict=True)
    if not path.is_relative_to(root) or path != absolute or not path.is_file():
        raise ValueError("pinned file leaves local custody")
    return path


def inputs(listing, source_root, scope):
    if listing.get("schema") != INPUT_SCHEMA or listing.get("scope") != scope:
        raise ValueError("input list scope mismatch")
    if type(listing.get("seed")) is not int:
        raise ValueError("missing selection seed")
    if scope == "published" and not all(listing.get(k) for k in ("lead_go", "eval_acceptance")):
        raise ValueError("published run requires lead GO and eval acceptance")
    seen = set()
    for row in listing["documents"]:
        ident = row["id"]
        if not isinstance(ident, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", ident) or ident in seen:
            raise ValueError("invalid or duplicate id")
        seen.add(ident)
        source = _owned_file(source_root, row["file"])
        if source.suffix not in {".docx", ".odt"} or digest(source) != row["sha256"]:
            raise ValueError("source file pin mismatch")
        yield ident, source, row["sha256"]


def _pdf_check(pdf):
    import fitz

    fitz.TOOLS.mupdf_display_errors(False)
    fitz.TOOLS.mupdf_display_warnings(False)
    with fitz.open(pdf) as document:
        total = len(document)
        if not 1 <= total <= 40:
            raise Rejected("page_count")
        fonts = set()
        for page in document:
            if page.get_pixmap(dpi=72, alpha=False).width <= 0:
                raise Rejected("render_failed")
            for trace in page.get_texttrace():
                if trace["type"] == 3 or trace["opacity"] == 0:
                    continue
                fonts.add(trace["font"])
                for char, gid, *_ in trace["chars"]:
                    if char >= 0 and not chr(char).isspace() and (char == 0xFFFD or gid == 0):
                        raise Rejected("missing_glyph")
            fonts.update(resource[3] for resource in page.get_fonts())
    return total, sorted(fonts)


def _coverage(adapter, source, pdf, sandbox):
    # The adapter owns the accepted source-only extractor and T's verification OCR.
    try:
        result = sandbox.run([sys.executable, str(adapter), "--source", str(source), "--pdf", str(pdf)], 300)
    except FetchAttempt:
        raise
    except producers.ProducerError:
        raise Rejected("checker_failed") from None
    try:
        report = json.loads(result.stdout)
        keys = {"eligible_words", "matched_words", "method", "substituted_fonts"}
        if set(report) != keys:
            raise ValueError("invalid schema")
        total, matched = report["eligible_words"], report["matched_words"]
        fonts = report["substituted_fonts"]
        if (type(total) is not int or type(matched) is not int or not 0 <= matched <= total
                or report["method"] not in {"text_layer", "verification_ocr"}
                or not isinstance(fonts, list) or any(not isinstance(name, str) for name in fonts)):
            raise ValueError("invalid counts")
    except (KeyError, TypeError, ValueError):
        raise Rejected("checker_failed") from None
    if not total or 5 * matched < 3 * total:
        raise Rejected("low_word_coverage")
    return report


def _export(chain, source, folder, builds):
    if chain == "word":
        receipt = producers.word_convert(source, folder, outputs=("pdf",), safe_open=True)
        producers.require_receipt_version("word", receipt, builds["word"])
        return receipt, []
    if chain == "libreoffice":
        receipt = producers.lo_convert(source, folder, outputs=("pdf",), profile_settings=LO_PROFILE)
        producers.require_receipt_version("lo", receipt, builds["lo"])
        return receipt, []
    lo = producers.lo_convert(source, folder, outputs=("html",), profile_settings=LO_PROFILE)
    producers.require_receipt_version("lo", lo, builds["lo"])
    html_file = lo["outputs"]["html"]
    html_path = folder / html_file["path"]
    if digest(html_path) != html_file["sha256"] or any(
        digest(folder / name) != expected for name, expected in html_file["assets"].items()
    ):
        raise Rejected("export_integrity")
    inspect_html(html_path)
    chrome = producers.chrome_convert(html_path, folder)
    producers.require_receipt_version("chrome", chrome, builds["chrome"])
    return chrome, [lo]


def run(list_path, list_sha, pin_path, pin_sha, source_root, adapter, out):
    pinned = _pin_bytes(pin_path, pin_sha)
    scope = pinned.get("scope")
    if scope not in {"synthetic", "published"}:
        raise ValueError("invalid scope")
    # Confirm network isolation before even reading the selected input list.
    sandbox = HostFirewall()
    with producers.command_scope(sandbox.run):
        if pinned != json.loads(json_bytes(snapshot(adapter, scope))):
            raise ValueError("producer, verifier, or settings pin changed")
        listing = _pin_bytes(list_path, list_sha)
        selection = list(inputs(listing, source_root.resolve(), scope))
        if not selection:
            raise ValueError("empty source list")
        out.mkdir(mode=0o700)
        records, reasons, methods = [], Counter(), Counter()
        for ident, source, source_sha in selection:
            doc = {"id": ident, "source_sha256": source_sha, "chains": {}}
            records.append(doc)
            try:
                inspect_source(source)
            except Rejected as error:
                reasons[f"source/{error}"] += 1
                doc.update(kept=False, source_rejection=str(error))
                continue
            directory = out / ident
            directory.mkdir(mode=0o700)
            local = directory / f"source{source.suffix}"
            local.write_bytes(source.read_bytes())
            if digest(local) != source_sha:
                raise ValueError("source changed after preflight")
            failed = False
            for chain in CHAINS:
                folder = directory / chain
                folder.mkdir(mode=0o700)
                record = {"chain": CHAINS[chain], "chain_pin_sha256": pin_sha, "network": "host_pf"}
                doc["chains"][chain] = record
                try:
                    receipt, steps = _export(chain, local, folder, pinned["versions"])
                    record["steps"] = steps + [receipt]
                    pdf = folder / receipt["outputs"]["pdf"]["path"]
                    if digest(pdf) != receipt["outputs"]["pdf"]["sha256"]:
                        raise Rejected("export_integrity")
                    pages, fonts = _pdf_check(pdf)
                    coverage = _coverage(adapter, local, pdf, sandbox)
                    record.update(pages=pages, fonts=fonts, coverage=coverage, passed=True)
                    methods[f"{chain}/{coverage['method']}"] += 1
                except (producers.VersionChanged, IsolationError):
                    raise
                except FetchAttempt:
                    failed = True
                    record.update(passed=False, reason="fetch_attempt")
                    reasons[f"{chain}/fetch_attempt"] += 1
                    break
                except (Rejected, producers.ProducerError) as error:
                    failed = True
                    reason = str(error) if isinstance(error, Rejected) else (
                        "export_timeout" if str(error) == "timeout" else "export_failed")
                    record.update(passed=False, reason=reason)
                    reasons[f"{chain}/{reason}"] += 1
                except (OSError, RuntimeError, UnicodeError):
                    failed = True
                    record.update(passed=False, reason="render_failed")
                    reasons[f"{chain}/render_failed"] += 1
            doc["kept"] = not failed
        sandbox.check()
        if pinned != json.loads(json_bytes(snapshot(adapter, scope))):
            raise producers.VersionChanged("batch pin changed")
        summary = {"label": LABEL, "scope": scope, "selected": len(records),
                   "kept": sum(r["kept"] for r in records), "drops_by_reason": dict(reasons),
                   "coverage_method": dict(methods)}
        _private_json(out / "manifest.json", {"summary": summary, "documents": records, "chains": CHAINS,
                      "chain_pin_sha256": pin_sha, "input_list_sha256": list_sha})
        print(json.dumps(summary, sort_keys=True))
