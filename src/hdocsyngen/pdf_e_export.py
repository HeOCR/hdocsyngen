"""Amendment 8 exporter. The accepted preselection code stays in pdf_e."""

from collections import Counter
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform
import sys

from . import pdf_e as screened_inputs, pdf_e_pandoc, producers
from .pdf_e_runtime import WORD_DISCLOSURE
from .pdf_e_safety import FetchAttempt, IsolationError, LO_SEATBELT, LibreOfficeSandbox, Rejected, inspect_source, quiet_run
from .pdf_e import digest, json_bytes


REQUIRED = {"libreoffice": screened_inputs.CHAINS["libreoffice"], "browser": screened_inputs.CHAINS["browser"]}
OPTIONAL = "pandoc_latex"
OPTIONAL_NAME = "Pandoc import and LaTeX export, then Tectonic PDF"
LABEL = "our LibreOffice-based PDF exports of published Hebrew documents"
DEVELOPMENT_DISCLOSURE = (
    "HeOCR’s born-digital route was developed using hdocsyngen and D-bench documents "
    "from some of the same producers."
)
PIN_SCHEMA = "hdoc_pdf_d_e_chains.v2"
CANARY_SCHEMA = "hdoc_pdf_d_e_canary.v1"
PIN_FILES = (*screened_inputs.PIN_FILES, "pdf_e_export.py", "pdf_e_pandoc.py")


def snapshot(adapter, scope, tectonic_cache=None):
    chains = dict(REQUIRED)
    options = {chain: screened_inputs.OPTIONS[chain] for chain in REQUIRED}
    if tectonic_cache is not None:
        chains[OPTIONAL] = OPTIONAL_NAME
        options[OPTIONAL] = pdf_e_pandoc.snapshot(tectonic_cache)

    # Word's private bundle fonts do not participate in either required export.
    fonts = {name: sha for name, sha in screened_inputs._installed_fonts().items()
             if not Path(name).is_relative_to(producers.WORD_APP)}
    return {
        "schema": PIN_SCHEMA, "label": LABEL, "scope": scope, "chains": chains,
        "required_chains": list(REQUIRED), "page_count_chain": "libreoffice",
        "versions": {route: producers.version_snapshot(route) for route in ("lo", "chrome")},
        "os": platform.platform(), "python": sys.version, "options": options,
        "seatbelt_sha256": sha256(LO_SEATBELT).hexdigest(),
        "lo_profile_sha256": sha256(screened_inputs.LO_PROFILE).hexdigest(),
        "fonts": fonts, "verification": {"adapter_sha256": digest(adapter), "pymupdf": version("PyMuPDF")},
        "recipe_sha256": {name: digest(Path(__file__).with_name(name)) for name in PIN_FILES},
    }


def pin(adapter, scope, output, tectonic_cache=None):
    with producers.command_scope(quiet_run):
        value = snapshot(adapter, scope, tectonic_cache)
    screened_inputs._private_json(output, value)
    print(json.dumps({"scope": scope, "chains": len(value["chains"]), "pin_sha256": digest(output)}))


def chain_identity(pin):
    # A synthetic verifier can differ from the accepted T adapter. Everything
    # controlling the native exporters must match the published chain pin.
    recipe = {k: v for k, v in pin.items() if k not in {"scope", "verification"}}
    recipe["pymupdf"] = pin["verification"]["pymupdf"]
    return sha256(json_bytes(recipe)).hexdigest()


def _require_canary(path, expected, pinned):
    if path is None or not expected:
        raise IsolationError("Published export requires the hash-pinned invented-file canary receipt")
    canary = screened_inputs._pin_bytes(path, expected)
    checks = canary.get("positive", {})
    if (canary.get("schema") != CANARY_SCHEMA or canary.get("chain_identity") != chain_identity(pinned)
            or canary.get("scope") != "synthetic" or canary.get("accepted") != 2
            or canary.get("page_count_chain") != "libreoffice"
            or canary.get("negative_pdf_checks") != len(REQUIRED) * 2
            or canary.get("accepted_listener_hits") != 0 or canary.get("accepted_local_marker_hits") != 0
            or canary.get("chrome_proxy_denial") is not True
            or checks.get("browser_remote") is not True or checks.get("libreoffice_remote") is not True
            or (OPTIONAL in pinned["chains"] and canary.get("optional_passed_on_admitted") != 2)):
        raise IsolationError("Invented-file canary receipt does not clear the pinned export chains")


def _export(chain, source, path, pinned, sandbox):
    if chain == OPTIONAL:
        return pdf_e_pandoc.export(source, path, pinned["options"][OPTIONAL], sandbox)
    return screened_inputs._export(chain, source, path, pinned["versions"], sandbox, published=False)


def _run_chain(chain, record, source, folder, sandbox, pinned, adapter):
    try:
        receipt, steps = _export(chain, source, folder, pinned, sandbox)
        record["steps"] = steps + [receipt]
        output = receipt["outputs"]["pdf"]
        pdf = folder / output["path"]
        if digest(pdf) != output["sha256"]:
            raise Rejected("export_integrity")
        pages, fonts = screened_inputs._pdf_check(pdf)
        coverage = screened_inputs._coverage(adapter, source, pdf)
        record.update(passed=True, pages=pages, fonts=fonts, coverage=coverage)
    except (producers.VersionChanged, IsolationError):
        raise
    except FetchAttempt:
        record.update(passed=False, reason="fetch_attempt")
    except (Rejected, producers.ProducerError) as error:
        reason = str(error) if isinstance(error, Rejected) else (
            "export_timeout" if str(error) == "timeout" else "export_failed")
        record.update(passed=False, reason=reason)
    except (OSError, RuntimeError, UnicodeError):
        record.update(passed=False, reason="render_failed")


def _run_document(ident, source, source_sha, out, sandbox, pinned, pin_sha, adapter, reasons, methods):
    directory = out / ident
    directory.mkdir(mode=0o700)
    local = directory / f"source{source.suffix}"
    local.write_bytes(source.read_bytes())
    if digest(local) != source_sha:
        raise ValueError("source changed after preflight")
    try:
        inspect_source(local)
    except Rejected:
        raise ValueError("preselection screen no longer matches the source") from None

    chains = {}
    order = [*REQUIRED, *([OPTIONAL] if OPTIONAL in pinned["chains"] else [])]
    for chain in order:
        label = pinned["chains"][chain]
        folder = directory / chain
        folder.mkdir(mode=0o700)
        record = {"chain": label, "chain_pin_sha256": pin_sha}
        chains[chain] = record
        _run_chain(chain, record, local, folder, sandbox, pinned, adapter)
        if digest(local) != source_sha:
            raise ValueError("export changed the staged source")
        if record["passed"]:
            methods[f"{chain}/{record['coverage']['method']}"] += 1
        else:
            reasons[f"{chain}/{record['reason']}"] += 1
            if record["reason"] == "fetch_attempt":
                break
    kept = all(chains.get(chain, {}).get("passed") for chain in REQUIRED)
    return {"id": ident, "source_sha256": source_sha, "chains": chains, "kept": kept,
            "pages": chains["libreoffice"]["pages"] if kept else None}


def run(list_path, list_sha, pin_path, pin_sha, source_root, adapter, out, screen_path, screen_sha,
        canary_path=None, canary_sha=None):
    pinned = screened_inputs._pin_bytes(pin_path, pin_sha)
    scope = pinned.get("scope")
    if pinned.get("schema") != PIN_SCHEMA or scope not in {"synthetic", "published"}:
        raise ValueError("invalid amendment 8 pin")
    if scope == "published":
        _require_canary(canary_path, canary_sha, pinned)
    cache = pinned.get("options", {}).get(OPTIONAL, {}).get("cache")
    cache = Path(cache) if cache else None

    def readback_pin():
        with producers.command_scope(quiet_run):
            return json.loads(json_bytes(snapshot(adapter, scope, cache)))

    if pinned != readback_pin():
        raise ValueError("producer, verifier, or settings pin changed")
    screened = screened_inputs._pin_bytes(screen_path, screen_sha)
    listing = screened_inputs._pin_bytes(list_path, list_sha)
    if "word_go" in listing:
        raise ValueError("Word is outside this PDF-D E registration")
    selection = list(screened_inputs.inputs(listing, source_root.resolve(), scope, screened, screen_sha, pinned["chains"]))
    if not selection:
        raise ValueError("empty source list")
    out.mkdir(mode=0o700)
    sandbox = LibreOfficeSandbox(out / "offline.sb")
    reasons, methods = Counter(), Counter()
    records = [_run_document(*row, out, sandbox, pinned, pin_sha, adapter, reasons, methods) for row in selection]
    if pinned != readback_pin():
        raise producers.VersionChanged("batch pin changed")

    kept = [r for r in records if r["kept"]]
    summary = {"label": LABEL, "scope": scope, "selected": len(records), "kept": len(kept),
               "page_count_chain": pinned["page_count_chain"], "pages": sum(r["pages"] for r in kept),
               "required_chains": list(REQUIRED), "drops_by_reason": dict(reasons),
               "coverage_method": dict(methods), "disclosure": WORD_DISCLOSURE,
               "development_disclosure": DEVELOPMENT_DISCLOSURE}
    if OPTIONAL in pinned["chains"]:
        optional_rows = [r["chains"][OPTIONAL] for r in kept]
        optional_passes = sum(row["passed"] for row in optional_rows)
        summary["drops_by_reason"] = {key: count for key, count in reasons.items() if not key.startswith(OPTIONAL + "/")}
        summary["coverage_method"] = {key: count for key, count in methods.items() if not key.startswith(OPTIONAL + "/")}
        summary["optional"] = {"chain": OPTIONAL, "passed_on_admitted": optional_passes,
                               "not_passed_on_admitted": len(kept) - optional_passes,
                               "drops_by_reason": dict(Counter(row["reason"] for row in optional_rows if not row["passed"])),
                               "coverage_method": dict(Counter(row["coverage"]["method"] for row in optional_rows if row["passed"])),
                               "disclosure": pdf_e_pandoc.DISCLOSURE}
    screened_inputs._private_json(
        out / "manifest.json", {"summary": summary, "documents": records, "chains": pinned["chains"],
                                "chain_pin_sha256": pin_sha, "input_list_sha256": list_sha,
                                "screen_sha256": screen_sha, "canary_receipt_sha256": canary_sha})
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
