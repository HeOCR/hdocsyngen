"""Package preflight and an operator-provisioned network boundary for PDF-D E."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
import re
import socket
import subprocess
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as XML
from zipfile import BadZipFile, ZipFile

from .producers import ProducerError


class Rejected(ValueError):
    """Stable reason code. Never contains document bytes or names."""


class IsolationError(RuntimeError):
    pass


class FetchAttempt(ProducerError):
    pass


XLINK = "{http://www.w3.org/1999/xlink}"
ODT_TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
ODT_TABLE = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
DYNAMIC_FIELDS = {
    "DATABASE", "DDE", "DDEAUTO", "IMPORT", "INCLUDEPICTURE", "INCLUDETEXT", "LINK",
}
VBA_PART = re.compile(r"(^|/)(basic|scripts|activex|embeddings|customui)(/|$)|vba(project|data)|macroenabled", re.I)


def _local(key):
    return key.rsplit("}", 1)[-1]


def _xml(data):
    # DOCX/ODT package XML does not require DTDs. Reject before XML parsing.
    ascii_view = data.replace(b"\0", b"")
    if re.search(rb"<!\s*(?:DOCTYPE|ENTITY)|<\?xml-stylesheet", ascii_view, re.I):
        raise Rejected("fetch_xml")
    try:
        return XML.fromstring(data)
    except XML.ParseError:
        raise Rejected("invalid_package") from None


def _passive_url(value):
    return not any(c.isspace() for c in value) and urlsplit(value).scheme.lower() in {"http", "https", "mailto"}


def _docx(nodes):
    for root in nodes:
        instructions = []
        field_marker = False
        for elem in root.iter():
            tag = _local(elem.tag)
            attrs = {_local(k): v for k, v in elem.attrib.items()}
            if VBA_PART.search(attrs.get("ContentType", "")):
                raise Rejected("active_content")
            if tag == "Relationship":
                target = attrs.get("Target", "")
                kind = attrs.get("Type", "").rsplit("/", 1)[-1]
                external = (attrs.get("TargetMode", "").lower() == "external" or
                            re.match(r"(?i)(?:[a-z][a-z0-9+.-]*:|[/\\]{2})", unquote(target).strip()))
                if external and not (kind == "hyperlink" and _passive_url(target)):
                    raise Rejected({"attachedTemplate": "fetch_template", "image": "fetch_image"}.get(kind, "fetch_link"))
            if tag == "instrText":
                instructions.append(elem.text or "")
            if tag == "fldSimple":
                instructions.append(attrs.get("instr", ""))
            if tag == "fldChar":
                field_marker = True
            if tag in {"altChunk", "object", "control", "subDoc", "movie", "contentPart"}:
                raise Rejected("active_content")
            if tag == "updateFields" and attrs.get("val", "true").casefold() not in {"false", "0", "off"}:
                raise Rejected("field_update")
        if instructions or field_marker:
            # Accept no refreshable fields, including fields split across text runs.
            joined = " ".join(instructions) + " " + "".join(instructions)
            if set(re.findall(r"[A-Z][A-Z0-9_]*", joined.upper())) & DYNAMIC_FIELDS:
                raise Rejected("fetch_field")
            raise Rejected("field_update")


def _odt(nodes, names):
    for root in nodes:
        for elem in root.iter():
            tag = _local(elem.tag)
            if tag in {"scripts", "script", "event-listener", "dde-source", "table-source", "object", "object-ole"}:
                raise Rejected("active_content")
            if elem.tag.startswith(ODT_TEXT) and tag.startswith(("variable-", "database-", "sequence", "reference-",
                                                               "page-number", "page-count", "date", "time")):
                raise Rejected("field_update")
            if elem.tag.startswith(ODT_TABLE) and f"{ODT_TABLE}formula" in elem.attrib:
                raise Rejected("field_update")
            link = elem.get(XLINK + "href")
            if link is None or link.startswith("#"):
                continue
            if elem.tag == ODT_TEXT + "a" and _passive_url(link):
                continue
            clean = unquote(link).removeprefix("./")
            if not clean or clean not in names or ":" in clean or ".." in PurePosixPath(clean).parts:
                raise Rejected("fetch_image" if tag == "image" else "fetch_link")


def inspect_source(source: Path):
    """Inspect unchanged OOXML/ODF bytes before any office app receives them."""
    try:
        with ZipFile(source) as archive:
            infos = archive.infolist()
            names = {entry.filename for entry in infos}
            if (len(names) != len(infos) or len(infos) > 10000
                    or sum(entry.file_size for entry in infos) > 512 * 1024**2
                    or any(entry.flag_bits & 1 or entry.filename.startswith(("/", "\\"))
                           or "\\" in entry.filename or ".." in PurePosixPath(entry.filename).parts for entry in infos)):
                raise Rejected("invalid_package")
            if any(VBA_PART.search(name) for name in names):
                raise Rejected("active_content")
            nodes = (_xml(archive.read(i)) for i in infos if i.filename.endswith((".xml", ".rels")))
            if source.suffix == ".docx" and {"[Content_Types].xml", "word/document.xml"} <= names:
                _docx(nodes)
            elif (source.suffix == ".odt" and {"mimetype", "content.xml", "META-INF/manifest.xml"} <= names
                  and archive.read("mimetype") == b"application/vnd.oasis.opendocument.text"):
                _odt(nodes, names)
            else:
                raise Rejected("invalid_package")
    except (BadZipFile, NotImplementedError, OSError, RuntimeError):
        raise Rejected("invalid_package") from None


_CSS_FETCH = re.compile(r"\\|@import|url\s*\(|image-set\s*\(", re.I)
_ACTION_TAGS = {"script", "iframe", "frame", "object", "embed", "base", "link", "svg", "math", "form",
                "style-src", "applet", "video", "audio", "source"}
_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}


class _LocalHTML(HTMLParser):
    def __init__(self, page):
        super().__init__(convert_charrefs=True)
        self.folder = page.parent
        self.styles = False

    def handle_starttag(self, tag, attrs):
        if tag in _ACTION_TAGS:
            raise Rejected("fetch_html")
        self.styles = self.styles or tag == "style"
        for name, value in attrs:
            value = value or ""
            if name.startswith("on") or name in {"srcset", "ping", "action", "formaction", "background", "poster"}:
                raise Rejected("fetch_html")
            if name == "http-equiv" and value.casefold() != "content-type":
                raise Rejected("fetch_html")
            if name == "style" and _CSS_FETCH.search(value):
                raise Rejected("fetch_html")
            if name == "href" and (tag != "a" or not (value.startswith("#") or _passive_url(value))):
                raise Rejected("fetch_html")
            if name == "src":
                asset = self.folder / unquote(value)
                if (tag != "img" or asset.parent != self.folder or asset.is_symlink()
                        or asset.suffix.lower() not in _IMAGE_EXTENSIONS or not asset.is_file()):
                    raise Rejected("fetch_html")

    def handle_endtag(self, tag):
        if tag == "style":
            self.styles = False

    def handle_data(self, data):
        if self.styles and _CSS_FETCH.search(data):
            raise Rejected("fetch_html")


def inspect_html(path: Path):
    parser = _LocalHTML(path)
    parser.feed(path.read_text(encoding="utf-8"))
    parser.close()


PF = ("/usr/bin/sudo", "-n", "/sbin/pfctl")
PF_RULE = "block drop quick all"


def _pf(option, *, verbose=False):
    flags = ["-vv"] if verbose else []
    try:
        result = subprocess.run([*PF, *flags, "-s", option], check=True, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        raise IsolationError("Cannot verify the host PF firewall") from None
    return result.stdout.strip()


def _loopback_denied(family, address):
    # Positive listening endpoint prevents connection refusal from being mistaken for isolation.
    with socket.socket(family) as listener, socket.socket(family) as client:
        listener.bind((address, 0))
        listener.listen()
        client.settimeout(0.3)
        try:
            client.connect(listener.getsockname())
        except TimeoutError:
            return
        except PermissionError:
            return
    raise IsolationError("The PF boundary does not block loopback")


class HostFirewall:
    """Verify a dedicated OS network sandbox; never change the host firewall."""

    def __init__(self):
        self.check()
        for family, address in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
            try:
                _loopback_denied(family, address)
            except OSError:
                raise IsolationError("Cannot verify IPv4 and IPv6 network denial") from None

    def check(self):
        enabled = _pf("info").splitlines()
        if not enabled or not enabled[0].startswith("Status: Enabled") or _pf("rules") != PF_RULE or _pf("states"):
            raise IsolationError("A dedicated host with an active, sole block-all PF rule and no states is required")
        interfaces = _pf("Interfaces", verbose=True)
        if not re.search(r"^lo0\b", interfaces, re.M) or re.search(r"\bskip\b", interfaces, re.I):
            raise IsolationError("Cannot verify block-all enforcement on every interface")

    def blocked_packets(self):
        counters = re.findall(r"\bPackets:\s*(\d+)\b", _pf("rules", verbose=True))
        if len(counters) != 1:
            raise IsolationError("Cannot verify the sole PF rule's packet counter")
        return int(counters[0])

    def run(self, command, timeout):
        self.check()
        before = self.blocked_packets()
        try:
            result = subprocess.run(command, capture_output=True, timeout=timeout, text=True, errors="replace")
        except subprocess.TimeoutExpired:
            raise ProducerError("timeout") from None
        except OSError:
            raise ProducerError("launch_failed") from None
        finally:
            self.check()
            after = self.blocked_packets()
            if after < before:
                raise IsolationError("The PF packet counter reset during export")
            if after > before:
                raise FetchAttempt("fetch_attempt")
        if result.returncode:
            raise ProducerError("command_failed")
        return result
