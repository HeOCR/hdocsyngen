"""Read-only package screening and the LibreOffice process boundary for PDF-D E."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import re
import socket
import subprocess
from urllib.parse import unquote, urlsplit
from unicodedata import normalize
from xml.etree import ElementTree as XML
from zipfile import BadZipFile, ZipFile

from .producers import ProducerError
from .pdf_e_package import OWNER_REL, Rejected, canonical_path, read_docx, read_odt, relationships


class IsolationError(RuntimeError):
    pass


class FetchAttempt(ProducerError):
    pass


XLINK = "{http://www.w3.org/1999/xlink}"
ODT_TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
ODT_TABLE = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
WORD_FIELDS = frozenset(
    "PAGE NUMPAGES SECTION SECTIONPAGES REF PAGEREF NOTEREF SEQ TOC FORMTEXT HYPERLINK".split())
ODT_TEXT_ELEMENTS = frozenset("""
    p h span s tab line-break soft-page-break a list list-item list-header numbered-paragraph
    section bookmark bookmark-start bookmark-end reference-mark reference-mark-start reference-mark-end
    note note-citation note-body ruby ruby-base ruby-text alphabetical-index-mark
    alphabetical-index-mark-start alphabetical-index-mark-end
    toc-mark toc-mark-start toc-mark-end index-body index-title index-title-template
    table-of-content table-of-content-source table-of-content-entry-template
    index-entry-chapter index-entry-text index-entry-page-number index-entry-tab-stop
    index-entry-span index-entry-link-start index-entry-link-end index-source-style index-source-styles
    page-number page-count chapter sequence sequence-ref sequence-decl sequence-decls
    bookmark-ref reference-ref note-ref
""".split())
VBA_PART = re.compile(r"(^|/)(basic|scripts|embeddings|customui|object(?: ?\d+|replacements)?)(/|$)|"
                      r"vba(project|data)|macroenabled|activex|oleobject", re.I)
ADDRESS = re.compile(
    r"(?<![\w:/])(?:https?\s*:|ftps?\s*:|wss?\s*:|smb\s*:|file\s*:|www\.[a-z0-9]|"
    r"\\\\(?:[a-z0-9_.?\-]|\[)|//[a-z0-9_.\-]+(?:[/:]|\b)|[a-z]:[\\/])", re.I)
LOCAL_PATH = re.compile(r"(?<![\w/])(?:~[/\\]|\.\.?[/\\]|/(?!/)[^\s])")
ANCHOR = re.compile(r"#[\w.-]+\Z")
REL_ATTRIBUTES = {f"{{{ns}}}{name}" for ns in OWNER_REL for name in ("embed", "link", "id")}
REL_ATTRIBUTES.add("{urn:schemas-microsoft-com:office:office}relid")
LOADING = frozenset(("src href srcset data poster url codebase archive background source target "
                     "srcdoc action formaction althref lowsrc longdesc code file fileref").split())
REFERENCE_ROLES = {
    "blip": {"image"}, "imagedata": {"image"}, "image": {"image"}, "fill": {"image"},
    "headerReference": {"header"}, "footerReference": {"footer"}, "hyperlink": {"hyperlink"},
    "embedRegular": {"font"}, "embedBold": {"font"}, "embedItalic": {"font"}, "embedBoldItalic": {"font"},
}
FIELD = re.compile(r"^\s*([a-z][a-z0-9_]*)(?=\s|$)", re.I)
SVG_TAGS = frozenset(("svg g defs title desc metadata rect circle ellipse line polyline polygon path "
                      "text tspan clipPath mask linearGradient radialGradient stop").split())


def _local(key):
    return key.rsplit("}", 1)[-1]


def _xml(data):
    ascii_view = data.replace(b"\0", b"")
    if re.search(rb"<!\s*(?:DOCTYPE|ENTITY)|<\?xml-stylesheet", ascii_view, re.I):
        raise Rejected("fetch_xml")
    for metadata in re.findall(rb"<!--.*?-->|<\?(?!xml[?\s]).*?\?>", ascii_view, re.I | re.S):
        _address_check([metadata.decode("latin1")])
    try:
        return XML.fromstring(data)
    except XML.ParseError:
        raise Rejected("invalid_package") from None


def _has_address(text):
    return bool(ADDRESS.search(text) or ADDRESS.search(unquote(text)))


def _passive_url(value):
    if any(c.isspace() or ord(c) < 32 for c in value):
        return False
    try:
        parts = urlsplit(value)
        return ((parts.scheme.lower() in {"http", "https"} and bool(parts.hostname))
                or (parts.scheme.lower() == "mailto" and bool(parts.path)))
    except ValueError:
        return False


def _address_check(values):
    if any(_has_address(value) for value in values if value):
        raise Rejected("stray_address")


def _attribute_check(attrs, *, graph=None, tag=""):
    direct = graph if graph is not None else {}
    for name, value in attrs.items():
        local = _local(name).casefold()
        if name in REL_ATTRIBUTES:
            role = direct.get(value)
            if role not in REFERENCE_ROLES.get(tag, ()):
                raise Rejected("invalid_loading_reference")
        elif local in LOADING or name == "{http://www.w3.org/XML/1998/namespace}base":
            if local not in {"href", "src"} or not ANCHOR.fullmatch(value):
                raise Rejected("invalid_loading_reference")
        elif LOCAL_PATH.search(unquote(value)):
            raise Rejected("local_path")
        elif local == "style" and _CSS_FETCH.search(value):
            raise Rejected("invalid_loading_reference")
        elif _has_address(value):
            raise Rejected("stray_address")


def _field(code):
    type_match = FIELD.match(code)
    if not type_match or type_match[1].upper() not in WORD_FIELDS:
        raise Rejected("field_not_allowed")
    args = code[type_match.end():].lstrip()
    passive = False
    if type_match[1].upper() == "HYPERLINK":
        uri = re.match(r'(?:"([^"]+)"|([^\s"]+))', args)
        if uri and _passive_url(uri[1] or uri[2]):
            args = args[uri.end():]
            passive = True
        elif not re.fullmatch(r'\\l\s+(?:"[\w.-]+"|[\w.-]+)', args, re.I):
            raise Rejected("field_not_allowed")
    if LOCAL_PATH.search(unquote(args)):
        raise Rejected("local_path")
    _address_check([args])
    return passive


def _docx(parts, roles):
    graphs = relationships(roles, parts, _passive_url, _has_address)
    for name, root in parts.items():
        if roles[name] == "relationships":
            continue
        graph = graphs.get(name, {})
        fields = []
        paragraphs, hyperlinks = [], []
        for event, elem in _xml_events(root):
            tag = _local(elem.tag)
            attrs = {_local(k): v for k, v in elem.attrib.items()}
            values = dict(elem.attrib)
            if len(attrs) != len(values):
                raise Rejected("ambiguous_attributes")
            if event == "end":
                if hyperlinks and elem is hyperlinks[-1]:
                    hyperlinks.pop()
                if tag == "p":
                    text = "".join(paragraphs.pop())
                    _address_check([text])
                continue
            if VBA_PART.search(attrs.get("ContentType", "")) or tag in {
                    "altChunk", "object", "control", "subDoc", "movie", "contentPart", "mailMerge"}:
                raise Rejected("active_content")
            if tag == "updateFields" and attrs.get("val", "true").casefold() not in {"false", "0", "off"}:
                raise Rejected("field_update")
            if tag == "p":
                paragraphs.append([])
            if tag == "fldChar":
                marker = attrs.get("fldCharType")
                if marker == "begin":
                    if fields and not fields[-1][1]:
                        fields[-1][0].append(" [nested] ")
                    fields.append(([], False, False))
                elif marker in {"separate", "end"} and fields:
                    code, checked, passive = fields.pop()
                    if not checked:
                        passive = _field("".join(code))
                    if marker == "separate":
                        if checked:
                            raise Rejected("field_not_allowed")
                        fields.append((code, True, passive))
                else:
                    raise Rejected("field_not_allowed")
            if tag == "instrText" or tag == "delInstrText":
                if not fields or fields[-1][1] or tag == "delInstrText":
                    raise Rejected("field_not_allowed")
                fields[-1][0].append(elem.text or "")
            elif tag == "fldSimple":
                if _field(attrs.get("instr", "")):
                    hyperlinks.append(elem)
                values = {k: v for k, v in values.items() if _local(k) != "instr"}
            elif tag == "hyperlink" and any(graph.get(values.get(key)) == "hyperlink" for key in REL_ATTRIBUTES):
                hyperlinks.append(elem)
            elif tag == "t":
                if not hyperlinks and not (fields and fields[-1][1] and fields[-1][2]):
                    if paragraphs:
                        paragraphs[-1].append(elem.text or "")
                    else:
                        _address_check([elem.text])
            else:
                _address_check([elem.text])
            if tag == "compatSetting" and attrs.get("uri") == "http://schemas.microsoft.com/office/word":
                values = {k: v for k, v in values.items() if _local(k) != "uri"}
            _attribute_check(values, graph=graph, tag=tag)
            _address_check([elem.tail])
        if fields:
            raise Rejected("field_not_allowed")


def _xml_events(element):
    # A stack lets the field parser track nesting without recursing on input.
    stack = [("start", element)]
    while stack:
        event, node = stack.pop()
        yield event, node
        if event == "start":
            stack.append(("end", node))
            stack.extend(("start", child) for child in reversed(node))


def _odt(parts, roles):
    for root in parts.values():
        paragraphs, hyperlinks = [], []
        for event, elem in _xml_events(root):
            tag = _local(elem.tag)
            is_paragraph = elem.tag in {ODT_TEXT + "p", ODT_TEXT + "h"}
            if event == "end":
                if is_paragraph:
                    _address_check(["".join(paragraphs.pop())])
                if hyperlinks and elem is hyperlinks[-1]:
                    hyperlinks.pop()
                if paragraphs and not hyperlinks:
                    paragraphs[-1].append(elem.tail or "")
                continue
            if tag in {"scripts", "script", "event-listener", "event-listeners", "dde-source", "dde-connection",
                       "table-source", "section-source", "object", "object-ole", "applet", "plugin", "floating-frame"}:
                raise Rejected("active_content")
            if elem.tag.startswith(ODT_TEXT) and tag not in ODT_TEXT_ELEMENTS:
                raise Rejected("field_not_allowed")
            if elem.tag.startswith(ODT_TABLE) and f"{ODT_TABLE}formula" in elem.attrib:
                raise Rejected("field_not_allowed")
            attrs = dict(elem.attrib)
            link = attrs.pop(XLINK + "href", None)
            if elem.tag == ODT_TEXT + "a" and _passive_url(link or ""):
                hyperlinks.append(elem)
            elif link is not None and (not link.startswith("#") or tag != "a"):
                clean = unquote(link).removeprefix("./")
                allowed = ((tag == "image" and roles.get(clean) == "image")
                           or (tag == "font-face-uri" and roles.get(clean) == "font"))
                if not allowed or not canonical_path(clean):
                    raise Rejected("fetch_image" if tag == "image" else "fetch_link")
            if is_paragraph:
                paragraphs.append([])
            if not hyperlinks:
                if paragraphs:
                    paragraphs[-1].append(elem.text or "")
                else:
                    _address_check([elem.text])
            _attribute_check(attrs)
            _address_check([elem.tail])


def _binary(data):
    _address_check([data.decode("latin1")])
    for offset in (0, 1):
        for encoding in ("utf-16-le", "utf-16-be"):
            _address_check([data[offset:].decode(encoding, errors="ignore")])


def _static_svg(svg):
    for element in svg.iter():
        if _local(element.tag) not in SVG_TAGS or any(
                _local(key).lower().startswith("on") or _local(key) in {"href", "src"}
                for key in element.attrib):
            raise Rejected("active_content")


def inspect_source(source: Path):
    """Inspect unchanged OOXML/ODF bytes before any office app receives them."""
    try:
        with ZipFile(source) as archive:
            infos = archive.infolist()
            keys = {normalize("NFC", entry.filename).casefold().removesuffix("/") for entry in infos}
            if (len(keys) != len(infos) or len(infos) > 10000
                    or sum(entry.file_size for entry in infos) > 512 * 1024**2
                    or any(entry.flag_bits & 1 or entry.orig_filename != entry.filename
                           or not canonical_path(entry.filename.removesuffix("/"))
                           or (entry.is_dir() and entry.file_size)
                           or (entry.external_attr >> 16) & 0o170000 == 0o120000 for entry in infos)):
                raise Rejected("invalid_package")
            if any(VBA_PART.search(entry.filename) for entry in infos):
                raise Rejected("active_content")
            names = {entry.filename for entry in infos if not entry.is_dir()}
            _address_check(names)
            if source.suffix == ".docx":
                roles, parts = read_docx(archive, names, _xml, _binary)
                _docx(parts, roles)
            elif source.suffix == ".odt":
                roles, parts = read_odt(archive, names, _xml, _binary)
                _odt(parts, roles)
            else:
                raise Rejected("invalid_package")
            for part in parts.values():
                if _local(part.tag) == "svg":
                    _static_svg(part)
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
            if _has_address(value):
                raise Rejected("fetch_html")
            if name == "href" and (tag != "a" or not value.startswith("#")):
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
        if _has_address(data) or (self.styles and _CSS_FETCH.search(data)):
            raise Rejected("fetch_html")


def inspect_html(path: Path):
    parser = _LocalHTML(path)
    parser.feed(path.read_text(encoding="utf-8"))
    parser.close()


# Network boundary for LibreOffice. Unix IPC is used during startup.
LO_SEATBELT = b'''(version 1)
(allow default)
(deny network*)
(allow network* (local unix-socket) (remote unix-socket))
(deny mach-lookup (global-name "com.apple.nsurlsessiond") (global-name "com.apple.nsurlsessiond-privileged"))
'''


def quiet_run(command, timeout):
    try:
        result = subprocess.run(command, capture_output=True, timeout=timeout, text=True, errors="replace")
    except subprocess.TimeoutExpired:
        raise ProducerError("timeout") from None
    except OSError:
        raise ProducerError("launch_failed") from None
    if result.returncode:
        raise ProducerError("command_failed")
    return result


class LibreOfficeSandbox:
    def __init__(self, profile):
        import sys

        self.profile = profile
        self.profile.write_bytes(LO_SEATBELT)
        probe = """
import errno, socket
for family, address in ((socket.AF_INET, '127.0.0.1'), (socket.AF_INET6, '::1')):
    with socket.socket(family) as client:
        client.settimeout(1)
        if client.connect_ex((address, 9)) not in (errno.EPERM, errno.EACCES):
            raise SystemExit(1)
"""
        try:
            self.run([sys.executable, "-c", probe], 10)
        except ProducerError:
            raise IsolationError("LibreOffice network sandbox probe failed") from None

    def run(self, command, timeout):
        if self.profile.read_bytes() != LO_SEATBELT:
            raise IsolationError("LibreOffice sandbox profile changed")
        return quiet_run(["/usr/bin/sandbox-exec", "-f", str(self.profile), *command], timeout)
