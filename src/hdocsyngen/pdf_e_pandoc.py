"""The optional offline Pandoc reader and Tectonic LaTeX export chain."""

from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from .pdf_e import digest
from .producers import ProducerError
from .pdf_e_safety import IsolationError, quiet_run


DISCLOSURE = ("Pandoc reads the DOCX or ODT and converts it to LaTeX before Tectonic renders it. "
              "The conversion can omit or rearrange content and change formatting. "
              "This optional chain is reported separately on E documents it passes.")
HEADER = b"\\usepackage{bidi}\n"
PANDOC_FLAGS = ("--to=latex", "--standalone", "--sandbox", "--metadata=lang:he", "--metadata=dir:rtl",
                "--variable=mainfont:Heebo")
TECTONIC_FLAGS = ("--only-cached", "--untrusted")


def _tool(name):
    found = shutil.which(name)
    if found is None:
        raise IsolationError(f"Optional export tool is unavailable: {name}")
    return Path(found).resolve(strict=True)


def snapshot(cache: Path):
    if cache.is_symlink() or not cache.is_dir():
        raise IsolationError("Optional chain requires a checked local Tectonic cache")
    cache = cache.resolve()
    cached = {}
    for path in sorted(cache.rglob("*")):
        if path.is_symlink():
            raise IsolationError("Optional chain cache contains a symlink")
        if path.is_file():
            cached[str(path.relative_to(cache))] = digest(path)
    if not cached:
        raise IsolationError("Optional chain cache is empty")
    tools = {}
    for name in ("pandoc", "tectonic"):
        executable = _tool(name)
        version = quiet_run([str(executable), "--version"], 30).stdout.splitlines()[0].strip()
        tools[name] = {"path": str(executable), "version": version, "sha256": digest(executable)}
    return {"cache": str(cache), "cache_files": cached, "tools": tools,
            "pandoc_flags": PANDOC_FLAGS, "tectonic_flags": TECTONIC_FLAGS,
            "rtl_header": HEADER.decode(), "disclosure": DISCLOSURE}


def export(source, folder, pin, sandbox):
    steps = []
    with TemporaryDirectory(prefix=".offline-latex-", dir=folder) as work:
        work = Path(work)
        header = work / "rtl-header.tex"
        header.write_bytes(HEADER)
        latex = work / "document.tex"
        pandoc_args = [f"--from={source.suffix[1:]}", *PANDOC_FLAGS, f"--data-dir={work}",
                       f"--extract-media={work / 'assets'}", "-H", str(header), "-o", str(latex), str(source)]
        tool = pin["tools"]["pandoc"]
        sandbox.run([tool["path"], *pandoc_args], 90)
        if not latex.is_file():
            raise ProducerError("Optional chain produced no LaTeX intermediate")
        intermediate = digest(latex)
        assets = {str(p.relative_to(work)): digest(p) for p in sorted((work / "assets").rglob("*")) if p.is_file()}
        steps.append({"producer": "pandoc", "version": tool["version"], "input_sha256": digest(source),
                      "outputs": {"latex": {"sha256": intermediate, "assets": assets}}})
        tool = pin["tools"]["tectonic"]
        sandbox.run(["/usr/bin/env", f"TECTONIC_CACHE_DIR={pin['cache']}", f"XDG_CONFIG_HOME={work}",
                     tool["path"], *TECTONIC_FLAGS, "--outdir", str(work), str(latex)], 120)
        final = work / "document.pdf"
        if not final.is_file():
            raise ProducerError("Optional chain produced no PDF")
        output = folder / "document.pandoc-latex.pdf"
        final.replace(output)
    receipt = {"producer": "tectonic_latex", "version": tool["version"], "input_sha256": intermediate,
               "outputs": {"pdf": {"path": output.name, "sha256": digest(output)}},
               "network": {"mode": "seatbelt", "ipv4_denied": True, "ipv6_denied": True,
                           "bundle_mode": "cache-only", "shell_escape": "disabled"},
               "disclosure": DISCLOSURE}
    return receipt, steps
