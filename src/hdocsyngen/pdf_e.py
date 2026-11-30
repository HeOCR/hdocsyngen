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
from .pdf_e_runtime import (
    CHROME_OFFLINE, WORD_DISCLOSURE, WORD_FIELDS_DISCLOSURE, chrome_print, require_disconnected_word_host,
    word_field_witness, word_outside_witness, word_print,
)
from .pdf_e_safety import (
    FetchAttempt, IsolationError, LO_SEATBELT, LibreOfficeSandbox, Rejected, inspect_html, inspect_source, quiet_run,
)


LABEL = "our PDF exports of published documents"
INPUT_SCHEMA = "hdoc_pdf_d_e_inputs.v1"
POOL_SCHEMA = "hdoc_pdf_d_e_pool.v1"
SCREEN_SCHEMA = "hdoc_pdf_d_e_screen.v1"
PIN_SCHEMA = "hdoc_pdf_d_e_chains.v1"
CHAINS = {
    "word": "Word native PDF export",
    "libreoffice": "LibreOffice Writer native PDF export",
    "browser": "LibreOffice Writer HTML export, then Chrome print",
}
PIN_FILES = ("pdf_e.py", "pdf_e_safety.py", "pdf_e_package.py", "pdf_e_runtime.py", "producers.py", "cli.py")
OPTIONS = {
    "word": {"read_only": True, "format": "save as PDF (Quartz)", "fields": "screened allowlist",
             "settings_readback": producers.WORD_VERIFY_EXISTING_OPTIONS, "published_network": "disconnected host"},
    "libreoffice": {"filter": producers.LO_PDF, "profile": "separate per file"},
    "browser": {"html_filter": producers.LO_HTML, "chrome_flags": producers.CHROME_FLAGS,
                "html_policy": "local images and static markup", "network_flags": CHROME_OFFLINE},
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
            "options": OPTIONS, "lo_seatbelt_sha256": sha256(LO_SEATBELT).hexdigest(),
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


def _members(listing, source_root):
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


def screen_recipe():
    return {name: digest(Path(__file__).with_name(name)) for name in ("pdf_e.py", "pdf_e_safety.py", "pdf_e_package.py")}


def _acceptance(record, recipe):
    if (not isinstance(record, dict) or not isinstance(record.get("record"), str)
            or not record["record"].strip() or record.get("recipe_sha256") != recipe):
        raise ValueError("published source handling requires eval acceptance of this exact screen")


def screen(pool_path, pool_sha, source_root, out):
    recipe = screen_recipe()
    pool = _pin_bytes(pool_path, pool_sha)
    if pool.get("schema") != POOL_SCHEMA or pool.get("scope") not in {"synthetic", "published"}:
        raise ValueError("invalid pool")
    accepted = pool.get("screen_acceptance")
    if pool["scope"] == "published":
        _acceptance(accepted, recipe)
    kept, dropped, reasons = [], [], Counter()
    root = source_root.resolve()
    for ident, source, source_sha in _members(pool, root):
        row = {"id": ident, "file": str(source.relative_to(root)), "sha256": source_sha}
        try:
            inspect_source(source)
        except Rejected as error:
            dropped.append(row | {"reason": str(error)})
            reasons[str(error)] += 1
        else:
            kept.append(row)
        if digest(source) != source_sha:
            raise ValueError("source changed during screening")
    if screen_recipe() != recipe:
        raise ValueError("screening code changed")
    _private_json(out, {"schema": SCREEN_SCHEMA, "pool_sha256": pool_sha, "scope": pool["scope"],
                        "recipe_sha256": recipe, "screen_acceptance": accepted, "kept": kept, "dropped": dropped})
    print(json.dumps({"screen_sha256": digest(out), "eligible": len(kept), "drops_by_reason": reasons}, sort_keys=True))


def inputs(listing, source_root, scope, screened, screen_sha, requested):
    if listing.get("schema") != INPUT_SCHEMA or listing.get("scope") != scope:
        raise ValueError("input list scope mismatch")
    if type(listing.get("seed")) is not int:
        raise ValueError("missing selection seed")
    if (screened.get("schema") != SCREEN_SCHEMA or screened.get("scope") != scope
            or screened.get("recipe_sha256") != screen_recipe() or listing.get("screen_sha256") != screen_sha):
        raise ValueError("selection must bind the preselection screen")
    if scope == "published":
        _acceptance(screened.get("screen_acceptance"), screen_recipe())
        if not all(listing.get(k) for k in ("lead_go", "eval_acceptance")):
            raise ValueError("published run requires lead GO and eval acceptance")
        if "word" in requested and not listing.get("word_go"):
            raise IsolationError("Published Word export requires the explicit Word GO")
        if "word" in requested:
            require_disconnected_word_host()
    eligible = {(r["id"], r["file"], r["sha256"]) for r in screened["kept"]}
    for ident, source, source_sha in _members(listing, source_root):
        if (ident, str(source.relative_to(source_root)), source_sha) not in eligible:
            raise ValueError("selected source did not pass the preselection screen")
        yield ident, source, source_sha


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


def _coverage(adapter, source, pdf):
    # The adapter owns the accepted source-only extractor and T's verification OCR.
    try:
        result = quiet_run([sys.executable, str(adapter), "--source", str(source), "--pdf", str(pdf)], 300)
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


def _export(chain, source, folder, builds, sandbox, *, published):
    if chain == "word":
        receipt = word_print(source, folder, published=published)
        producers.require_receipt_version("word", receipt, builds["word"])
        return receipt, []
    output = "pdf" if chain == "libreoffice" else "html"
    with producers.command_scope(sandbox.run):
        lo = producers.lo_convert(source, folder, outputs=(output,), profile_settings=LO_PROFILE)
    producers.require_receipt_version("lo", lo, builds["lo"])
    lo["network"] = {"mode": "seatbelt", "profile_sha256": sha256(LO_SEATBELT).hexdigest(),
                     "ipv4_denied": True, "ipv6_denied": True}
    if output == "pdf":
        return lo, []
    html_file = lo["outputs"]["html"]
    html_path = folder / html_file["path"]
    if digest(html_path) != html_file["sha256"] or any(
        digest(folder / name) != expected for name, expected in html_file["assets"].items()
    ):
        raise Rejected("export_integrity")
    inspect_html(html_path)
    chrome = chrome_print(html_path, folder)
    producers.require_receipt_version("chrome", chrome, builds["chrome"])
    return chrome, [lo]


def run(list_path, list_sha, pin_path, pin_sha, source_root, adapter, out, screen_path, screen_sha, requested=None):
    pinned = _pin_bytes(pin_path, pin_sha)
    scope = pinned.get("scope")
    if scope not in {"synthetic", "published"}:
        raise ValueError("invalid scope")
    requested = tuple(requested or CHAINS)
    if len(set(requested)) != len(requested) or any(c not in CHAINS for c in requested):
        raise ValueError("invalid chain selection")
    with producers.command_scope(quiet_run):
        if pinned != json.loads(json_bytes(snapshot(adapter, scope))):
            raise ValueError("producer, verifier, or settings pin changed")
    screened = _pin_bytes(screen_path, screen_sha)
    listing = _pin_bytes(list_path, list_sha)
    selection = list(inputs(listing, source_root.resolve(), scope, screened, screen_sha, requested))
    if not selection:
        raise ValueError("empty source list")
    out.mkdir(mode=0o700)
    if scope == "published" and "word" in requested:
        outside = word_outside_witness(out / "word-outside-witness", published=True)
        _private_json(out / "word-outside-witness" / "receipt.json", outside)
        witness = word_field_witness(out / "word-field-witness", published=True)
        _private_json(out / "word-field-witness" / "receipt.json", witness)
        if not all(witness["internal"][key] for key in ("formtext_preserved", "hyperlink_preserved")):
            raise IsolationError("Word rewrote an invented FORMTEXT or HYPERLINK result")
    sandbox = LibreOfficeSandbox(out / "libreoffice.sb") if set(requested) & {"libreoffice", "browser"} else None
    records, reasons, methods = [], Counter(), Counter()
    complete = set(requested) == set(CHAINS)
    for ident, source, source_sha in selection:
        doc = {"id": ident, "source_sha256": source_sha, "chains": {}}
        records.append(doc)
        directory = out / ident
        directory.mkdir(mode=0o700)
        local = directory / f"source{source.suffix}"
        local.write_bytes(source.read_bytes())
        if digest(local) != source_sha:
            raise ValueError("source changed after preflight")
        try:
            inspect_source(local)
        except Rejected as error:
            raise ValueError("preselection screen no longer matches the source") from error
        failed = False
        for chain in requested:
            folder = directory / chain
            folder.mkdir(mode=0o700)
            record = {"chain": CHAINS[chain], "chain_pin_sha256": pin_sha}
            doc["chains"][chain] = record
            try:
                receipt, steps = _export(chain, local, folder, pinned["versions"], sandbox,
                                         published=scope == "published")
                record["steps"] = steps + [receipt]
                pdf = folder / receipt["outputs"]["pdf"]["path"]
                if digest(pdf) != receipt["outputs"]["pdf"]["sha256"]:
                    raise Rejected("export_integrity")
                pages, fonts = _pdf_check(pdf)
                coverage = _coverage(adapter, local, pdf)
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
            if digest(local) != source_sha:
                raise ValueError("export changed the staged source")
        doc["kept"] = complete and not failed
    with producers.command_scope(quiet_run):
        if pinned != json.loads(json_bytes(snapshot(adapter, scope))):
            raise producers.VersionChanged("batch pin changed")
    summary = {"label": LABEL, "scope": scope, "selected": len(records),
               "kept": sum(r["kept"] for r in records), "drops_by_reason": dict(reasons),
               "coverage_method": dict(methods), "admission_complete": complete}
    _private_json(out / "manifest.json", {"summary": summary, "documents": records,
                  "chains": {c: CHAINS[c] for c in requested}, "word_disclosure": WORD_DISCLOSURE,
                  "word_fields_disclosure": WORD_FIELDS_DISCLOSURE,
                  "chain_pin_sha256": pin_sha, "input_list_sha256": list_sha, "screen_sha256": screen_sha})
    print(json.dumps(summary, sort_keys=True))
