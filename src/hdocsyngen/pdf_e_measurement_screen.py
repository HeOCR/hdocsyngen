"""Proposed DOCX measurement rules, before eval accepts a pool screen."""

from dataclasses import dataclass
from io import BytesIO
import posixpath
import re
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from .pdf_e_box import MAX_SOURCE
from .pdf_e_package import CT, MAIN, OWNER_REL, PKG, REL, WORD_NS


MAX_PARTS = 4096
MAX_PART = 32 * 1024**2
MAX_EXPANDED = 128 * 1024**2
CFB = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
W = tuple("{" + ns + "}" for ns in WORD_NS)
REL_NAMESPACES = tuple(f"{{{ns}}}" for ns in OWNER_REL)
REL_IDS = frozenset(ns + "id" for ns in REL_NAMESPACES)
DRAWING = (
    "{http://schemas.openxmlformats.org/drawingml/2006/main}",
    "{http://purl.oclc.org/ooxml/drawingml/main}",
)
OFFICE = "{urn:schemas-microsoft-com:office:office}"
VML = "{urn:schemas-microsoft-com:vml}"
SVG = "{http://www.w3.org/2000/svg}"
XLINK = "{http://www.w3.org/1999/xlink}"
METADATA_REL = frozenset({"attachedtemplate", "hyperlink", "customxml", "customxmlprops"})
PASSIVE_EXTERNAL = frozenset(f"{ns}/{role}" for ns in OWNER_REL for role in ("hyperlink", "attachedTemplate"))
PASSIVE_ELEMENTS = {
    "hyperlink": frozenset(ns + "hyperlink" for ns in W) | frozenset(
        ns + name for ns in DRAWING for name in ("hlinkClick", "hlinkHover")
    ),
    "attachedtemplate": frozenset(ns + "attachedTemplate" for ns in W),
}
MACRO_PARTS = frozenset({"activex", "vbadata.xml", "vbaproject.bin", "vbaprojectsignature.bin"})
CSS_URL = re.compile(r"url\s*\(\s*(['\"]?)([^)]*?)\1\s*\)", re.I)
INTERNAL_FIELDS = frozenset("PAGE NUMPAGES SECTION SECTIONPAGES REF PAGEREF NOTEREF TOC TC SEQ LISTNUM AUTONUM "
                            "AUTONUMLGL AUTONUMOUT STYLEREF FORMTEXT FORMCHECKBOX FORMDROPDOWN HYPERLINK "
                            "TITLE SUBJECT AUTHOR KEYWORDS COMMENTS DOCPROPERTY NUMWORDS NUMCHARS".split())
OUTSIDE_FIELDS = frozenset("INCLUDETEXT INCLUDEPICTURE INCLUDE IMPORT LINK DDE DDEAUTO DATABASE RD MERGEFIELD "
                           "NEXT NEXTIF SKIPIF ASK FILLIN USERNAME USERINITIALS USERADDRESS DATE TIME PRINTDATE "
                           "SAVEDATE CREATEDATE FILESIZE FILENAME TEMPLATE".split())


class ScreenDrop(ValueError):
    """A stable reason code with no filename, field text, or document content."""


class _NoDtd(ET.TreeBuilder):
    def doctype(self, *_):
        raise ScreenDrop("malformed_package")


@dataclass(frozen=True)
class _Relationship:
    role: str
    target: str
    external: bool


def _xml(data: bytes) -> ET.Element:
    try:
        return ET.fromstring(data, parser=ET.XMLParser(target=_NoDtd()))
    except ET.ParseError:
        raise ScreenDrop("malformed_package") from None


def _member_name(name: str) -> bool:
    return bool(name) and not any(c in name for c in "\\\x00") and all(
        part not in {"", ".", ".."} for part in name.split("/")
    )


def _macro(value: str) -> bool:
    value = value.lower()
    return any(token in value for token in ("vbaproject", "vbadata", "macroenabled", "activex"))


def _contents(root: ET.Element, names: set[str]) -> dict[str, str]:
    if root.tag != CT + "Types":
        raise ScreenDrop("malformed_package")
    defaults, overrides = {}, {}
    for node in root:
        mime = node.get("ContentType", "").lower()
        if node.tag == CT + "Default":
            key, entries = node.get("Extension", "").lower(), defaults
        elif node.tag == CT + "Override":
            value = node.get("PartName", "")
            key, entries = unquote(value[1:]) if value.startswith("/") else "", overrides
            if key not in names:
                raise ScreenDrop("malformed_package")
        else:
            raise ScreenDrop("malformed_package")
        if not key or key in entries or "/" not in mime:
            raise ScreenDrop("malformed_package")
        if _macro(mime):
            raise ScreenDrop("macros_or_activex")
        entries[key] = mime
    types = {name: overrides.get(name, defaults.get(name.rpartition(".")[2].lower(), "")) for name in sorted(names)}
    if (not all(types.values()) or types.get("_rels/.rels") != PKG + "relationships+xml"
            or any(name.lower().endswith(".rels") and mime != PKG + "relationships+xml" for name, mime in types.items())):
        raise ScreenDrop("malformed_package")
    return types


def _parts(archive: ZipFile) -> tuple[dict[str, str], dict[str, ET.Element]]:
    entries = archive.infolist()
    if (len(entries) > MAX_PARTS or any(info.file_size > MAX_PART for info in entries)
            or sum(info.file_size for info in entries) > MAX_EXPANDED):
        raise ScreenDrop("oversize")
    if any(info.flag_bits & 1 for info in entries):
        raise ScreenDrop("encrypted")
    names = [info.filename for info in entries if not info.is_dir()]
    if (len({name.casefold() for name in names}) != len(names) or not all(map(_member_name, names))
            or "[Content_Types].xml" not in names):
        raise ScreenDrop("malformed_package")
    if any(MACRO_PARTS.intersection(name.lower().split("/")) for name in names):
        raise ScreenDrop("macros_or_activex")
    types = _contents(_xml(archive.read("[Content_Types].xml")), set(names) - {"[Content_Types].xml"})
    xml = {}
    for name, mime in types.items():
        data = archive.read(name)  # Validate ZIP data and CRC for unknown parts too.
        if mime.endswith(("+xml", "/xml")):
            xml[name] = _xml(data)
    return types, xml


def _part_target(owner: str, value: str) -> str:
    uri = urlsplit(value)
    if not uri.path or uri.scheme or uri.netloc or uri.query:
        raise ScreenDrop("malformed_package")
    path = unquote(uri.path)
    return posixpath.normpath(path[1:] if path.startswith("/") else posixpath.join(posixpath.dirname(owner), path))


def _relationships(types: dict[str, str], xml: dict[str, ET.Element]) -> dict[str, dict[str, _Relationship]]:
    graphs = {}
    for name, mime in types.items():
        if mime != PKG + "relationships+xml":
            continue
        folder, separator, part = ("/" + name).rpartition("/_rels/")
        owner = posixpath.join(folder.removeprefix("/"), part.removesuffix(".rels"))
        if (not separator or not part.endswith(".rels") or (owner and owner not in types)
                or owner in graphs or xml[name].tag != REL + "Relationships"):
            raise ScreenDrop("malformed_package")
        relationships = graphs[owner] = {}
        for node in xml[name]:
            kind, ident, value = (node.get(key, "") for key in ("Type", "Id", "Target"))
            mode = node.get("TargetMode", "Internal")
            if (node.tag != REL + "Relationship" or not kind or not ident or not value or ident in relationships
                    or mode not in {"External", "Internal"}):
                raise ScreenDrop("malformed_package")
            if _macro(kind):
                raise ScreenDrop("macros_or_activex")
            if mode == "External" and kind not in PASSIVE_EXTERNAL:
                raise ScreenDrop("outside_visible_content")
            target = value if mode == "External" else _part_target(owner, value)
            if mode == "Internal" and target not in types:
                raise ScreenDrop("malformed_package")
            role = kind.rsplit("/", 1)[-1].lower()
            if role == "officedocument" and kind not in {ns + "/officeDocument" for ns in OWNER_REL}:
                raise ScreenDrop("malformed_package")
            relationships[ident] = _Relationship(role, target, mode == "External")
    return graphs


def _field(instruction: str) -> None:
    word = instruction.strip().split(maxsplit=1)
    opcode = word[0].upper() if word else ""
    if opcode in OUTSIDE_FIELDS:
        raise ScreenDrop("outside_field")
    if opcode not in INTERNAL_FIELDS:
        raise ScreenDrop("unclassified_field")


def _passive_references(root: ET.Element, relationships: dict[str, _Relationship]) -> None:
    external = {ident: rel.role for ident, rel in relationships.items() if rel.external}
    if not external:
        return
    for node in root.iter():
        for attr, ident in node.attrib.items():
            if attr.startswith(REL_NAMESPACES) or attr == OFFICE + "relid":
                role = external.get(ident)
                if role is not None and (attr not in REL_IDS or node.tag not in PASSIVE_ELEMENTS[role]):
                    raise ScreenDrop("outside_visible_content")


def _visible(root: ET.Element, relationships: dict[str, _Relationship]) -> None:
    fields: list[list[str] | None] = []
    for node in root.iter():
        ns, _, name = node.tag.rpartition("}")
        ns += "}"
        if ns in W:
            if name in {"altChunk", "subDoc"}:
                raise ScreenDrop("outside_visible_content")
            if name == "fldSimple":
                _field(node.get(ns + "instr", ""))
            if (name == "linkStyles" and node.get(ns + "val", "true") not in {"false", "0", "off"}
                    and any(rel.external and rel.role == "attachedtemplate" for rel in relationships.values())):
                raise ScreenDrop("outside_visible_content")
            if name == "instrText" and fields and fields[-1] is not None:
                fields[-1].append(node.text or "")
            if name == "fldChar":
                kind = node.get(ns + "fldCharType")
                if kind == "begin":
                    fields.append([])
                elif kind in {"separate", "end"} and fields:
                    if fields[-1] is not None:
                        _field("".join(fields[-1]))
                    if kind == "end":
                        fields.pop()
                    else:
                        fields[-1] = None
                else:
                    raise ScreenDrop("malformed_field")

        if ((ns == VML and name in {"imagedata", "fill"}) or (ns == SVG and name in {"image", "use", "feImage"})):
            value = node.get("src") or node.get("href") or node.get(XLINK + "href") or node.get(OFFICE + "href") or ""
            if value.strip() and not value.strip().lower().startswith(("#", "data:")):
                raise ScreenDrop("outside_visible_content")
        if ns == OFFICE and name == "OLEObject" and node.get("Type", "").lower() == "link":
            raise ScreenDrop("outside_visible_content")
        if ns == SVG:
            css = (node.text or "") if name == "style" else node.get("style", "")
            if "@import" in css.lower() or any(not match[2].strip().lower().startswith(("#", "data:"))
                                                for match in CSS_URL.finditer(css)):
                raise ScreenDrop("outside_visible_content")
    if fields:
        raise ScreenDrop("malformed_field")


def _screen(payload: bytes) -> None:
    if not payload or len(payload) > MAX_SOURCE:
        raise ScreenDrop("oversize" if payload else "malformed_package")
    if payload.startswith(CFB):
        raise ScreenDrop("encrypted_or_legacy_package")
    with ZipFile(BytesIO(payload)) as archive:
        types, xml = _parts(archive)
    graphs = _relationships(types, xml)

    for owner, graph in graphs.items():
        if owner in xml:
            _passive_references(xml[owner], graph)
        if any(rel.external and rel.role == "attachedtemplate" for rel in graph.values()):
            if owner not in xml or not any(xml[owner].tag == ns + "settings" for ns in W):
                raise ScreenDrop("outside_visible_content")
            _visible(xml[owner], graph)

    main = [rel.target for rel in graphs.get("", {}).values() if rel.role == "officedocument" and not rel.external]
    if (len(main) != 1 or types.get(main[0]) != MAIN + "document.main+xml"
            or not any(xml[main[0]].tag == ns + "document" and xml[main[0]].find(ns + "body") is not None for ns in W)):
        raise ScreenDrop("malformed_package")
    todo, visited = main, set()
    while todo:
        name = todo.pop()
        if name in visited:
            continue
        visited.add(name)
        graph = graphs.get(name, {})
        if name in xml:
            _visible(xml[name], graph)
        todo.extend(rel.target for rel in graph.values() if not rel.external and rel.role not in METADATA_REL)


def screen_docx(payload: bytes) -> None:
    """Accept a byte string or raise a stable code without source details."""
    try:
        _screen(payload)
    except ScreenDrop:
        raise
    except Exception:
        raise ScreenDrop("malformed_package") from None
