"""Closed package declarations and relationship targets for the PDF-D E screen."""

from dataclasses import dataclass
import posixpath
from pathlib import PurePosixPath
import re
from urllib.parse import unquote, urlsplit


class Rejected(ValueError):
    """Stable reason code. Never contains document bytes or names."""


CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml."
DOC = "application/vnd.openxmlformats-officedocument."
PKG = "application/vnd.openxmlformats-package."
ODF = "urn:oasis:names:tc:opendocument:xmlns:"
MANIFEST = "{" + ODF + "manifest:1.0}"
ODT_MIME = "application/vnd.oasis.opendocument.text"
WORD_NS = ("http://schemas.openxmlformats.org/wordprocessingml/2006/main",
           "http://purl.oclc.org/ooxml/wordprocessingml/main")
OWNER_REL = ("http://schemas.openxmlformats.org/officeDocument/2006/relationships",
             "http://purl.oclc.org/ooxml/officeDocument/relationships")


@dataclass(frozen=True)
class Kind:
    role: str
    extensions: tuple[str, ...]
    roots: tuple[str, ...] = ()
    signatures: tuple[bytes, ...] = ()


def _qnames(namespaces, name):
    return tuple(f"{{{namespace}}}{name}" for namespace in namespaces)


WORD = {
    MAIN + mime + "+xml": Kind(role, ("xml",), _qnames(WORD_NS, root))
    for mime, role, root in (
        ("document.main", "document", "document"), ("header", "header", "hdr"), ("footer", "footer", "ftr"),
        ("footnotes", "footnotes", "footnotes"), ("endnotes", "endnotes", "endnotes"),
        ("comments", "comments", "comments"), ("styles", "styles", "styles"),
        ("numbering", "numbering", "numbering"), ("settings", "settings", "settings"),
        ("fontTable", "fontTable", "fonts"), ("webSettings", "webSettings", "webSettings"),
    )
}
WORD.update({
    PKG + "relationships+xml": Kind("relationships", ("rels",), (REL + "Relationships",)),
    PKG + "core-properties+xml": Kind("core", ("xml",),
                                      ("{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}coreProperties",)),
    DOC + "extended-properties+xml": Kind("extended-properties", ("xml",),
                                           ("{http://schemas.openxmlformats.org/officeDocument/2006/extended-properties}Properties",)),
    DOC + "custom-properties+xml": Kind("custom-properties", ("xml",),
                                         ("{http://schemas.openxmlformats.org/officeDocument/2006/custom-properties}Properties",)),
    DOC + "theme+xml": Kind("theme", ("xml",), _qnames((
        "http://schemas.openxmlformats.org/drawingml/2006/main", "http://purl.oclc.org/ooxml/drawingml/main"), "theme")),
    "application/xml": Kind("generic", ("xml",)),
    "text/xml": Kind("generic", ("xml",)),
})
BINARY = {
    "image/png": Kind("image", ("png",), signatures=(b"\x89PNG\r\n\x1a\n",)),
    "image/jpeg": Kind("image", ("jpg", "jpeg"), signatures=(b"\xff\xd8\xff",)),
    "image/gif": Kind("image", ("gif",), signatures=(b"GIF87a", b"GIF89a")),
    "image/bmp": Kind("image", ("bmp",), signatures=(b"BM",)),
    "image/tiff": Kind("image", ("tif", "tiff"), signatures=(b"II*\0", b"MM\0*")),
    "font/ttf": Kind("font", ("ttf",), signatures=(b"\x00\x01\x00\x00", b"true")),
    "font/otf": Kind("font", ("otf",), signatures=(b"OTTO",)),
    "application/vnd.ms-opentype": Kind("font", ("otf", "ttf"), signatures=(b"OTTO", b"\x00\x01\x00\x00")),
}
SVG = Kind("image", ("svg",), ("{http://www.w3.org/2000/svg}svg",))
ODF_XML = {
    name + ".xml": "{" + ODF + "office:1.0}document-" + name
    for name in ("content", "styles", "meta", "settings")
}
ROOT_RELS = {"officeDocument": "document", "extended-properties": "extended-properties",
             "custom-properties": "custom-properties", "thumbnail": "image"}
PART_RELS = {name: name for name in ("header", "footer", "footnotes", "endnotes", "comments", "styles",
                                     "numbering", "settings", "fontTable", "webSettings", "theme", "font", "image")}
ACTIVE_RELS = frozenset(("attachedtemplate", "control", "oleobject", "package", "afchunk", "subdocument",
                         "vbaproject", "vbadata", "externaldata", "mailmerge", "frame"))
SPECIAL_REL = {
    "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties": "core",
    "http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail": "thumbnail",
}


def canonical_path(value):
    return (bool(value) and not any(c in value for c in "\\%?#:\x00")
            and not value.startswith("/") and all(p not in {"", ".", ".."} for p in value.split("/")))


def _types(root, names):
    if root.tag != CT + "Types" or root.attrib or (root.text or "").strip():
        raise Rejected("invalid_declarations")
    defaults, overrides = {}, {}
    for row in root:
        mime = row.get("ContentType")
        if row.tag == CT + "Default" and set(row.attrib) == {"Extension", "ContentType"}:
            ext = row.get("Extension", "").lower()
            if not re.fullmatch(r"[a-z0-9]+", ext) or ext in defaults:
                raise Rejected("duplicate_declaration" if ext in defaults else "invalid_declarations")
            defaults[ext] = mime
        elif row.tag == CT + "Override" and set(row.attrib) == {"PartName", "ContentType"}:
            target = row.get("PartName", "")
            name = unquote(target.removeprefix("/"))
            if not target.startswith("/") or not canonical_path(name) or name not in names:
                raise Rejected("invalid_declarations")
            if name in overrides:
                raise Rejected("duplicate_declaration")
            overrides[name] = mime
        else:
            raise Rejected("invalid_declarations")
        if list(row) or (row.text or "").strip() or (row.tail or "").strip():
            raise Rejected("invalid_declarations")
    return defaults, overrides


def _manifest(root, names):
    if (root.tag != MANIFEST + "manifest" or set(root.attrib) - {MANIFEST + "version"}
            or (root.text or "").strip()):
        raise Rejected("invalid_declarations")
    entries = {}
    for row in root:
        if (row.tag != MANIFEST + "file-entry" or list(row) or (row.text or "").strip()
                or (row.tail or "").strip()
                or set(row.attrib) - {MANIFEST + k for k in ("full-path", "media-type", "version")}):
            raise Rejected("invalid_declarations")
        name = row.get(MANIFEST + "full-path", "")
        mime = row.get(MANIFEST + "media-type")
        if not name or mime is None:
            raise Rejected("invalid_declarations")
        if name in entries:
            raise Rejected("duplicate_declaration")
        if name != "/" and not canonical_path(name.removesuffix("/")):
            raise Rejected("invalid_declarations")
        entries[name] = mime
    if entries.pop("/", None) != ODT_MIME:
        raise Rejected("invalid_declarations")
    if any(name not in names and not (name.endswith("/") and mime == "" and any(p.startswith(name) for p in names))
           for name, mime in entries.items()):
        raise Rejected("invalid_declarations")
    return entries


def _read_parts(archive, names, classify, parse_xml, scan_binary):
    roles, xml = {}, {}
    for name in sorted(names):
        ext = "rels" if name == "_rels/.rels" else PurePosixPath(name).suffix[1:].lower()
        kind = classify(name, ext)
        if kind is None:
            raise Rejected("unclassified_part")
        if ext not in kind.extensions:
            raise Rejected("part_type_mismatch")
        data = archive.read(name)
        if kind.signatures:
            if not data.startswith(kind.signatures):
                raise Rejected("part_magic_mismatch")
            scan_binary(data)
        else:
            node = parse_xml(data)
            if kind.roots and node.tag not in kind.roots:
                raise Rejected("part_type_mismatch")
            # A generic XML declaration cannot make a Word story or arbitrary
            # custom XML into an approved package payload.
            if kind.role == "generic":
                raise Rejected("unclassified_part")
            xml[name] = node
        roles[name] = kind.role
    return roles, xml


def read_docx(archive, names, parse_xml, scan_binary):
    if "[Content_Types].xml" not in names:
        raise Rejected("invalid_package")
    names = names - {"[Content_Types].xml"}
    defaults, overrides = _types(parse_xml(archive.read("[Content_Types].xml")), names)
    known = WORD | BINARY | {"image/svg+xml": SVG}
    if any(mime not in known for mime in (*defaults.values(), *overrides.values())):
        raise Rejected("unclassified_part")

    def classify(name, ext):
        mime = overrides.get(name, defaults.get(ext))
        return known.get(mime)

    return _read_parts(archive, names, classify, parse_xml, scan_binary)


def read_odt(archive, names, parse_xml, scan_binary):
    if not {"content.xml", "mimetype", "META-INF/manifest.xml"} <= names or archive.read("mimetype") != ODT_MIME.encode():
        raise Rejected("invalid_package")
    names = names - {"mimetype", "META-INF/manifest.xml"}
    entries = _manifest(parse_xml(archive.read("META-INF/manifest.xml")), names)

    def classify(name, ext):
        mime = entries.get(name)
        if mime in {"text/xml", "application/xml"}:
            if root := ODF_XML.get(name):
                return Kind("document", ("xml",), (root,))
            return None
        if name == "manifest.rdf" and mime == "application/rdf+xml":
            return Kind("metadata", ("rdf",), ("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF",))
        kind = (BINARY | {"image/svg+xml": SVG}).get(mime)
        if kind and name.startswith("Pictures/" if kind.role == "image" else "Fonts/"):
            return kind
        return None

    return _read_parts(archive, names, classify, parse_xml, scan_binary)


def _owner(name):
    path = PurePosixPath(name)
    if name == "_rels/.rels":
        return ""
    if path.parent.name != "_rels" or not path.name.endswith(".rels") or path.name == ".rels":
        raise Rejected("invalid_relationship")
    return str(path.parent.parent / path.name.removesuffix(".rels"))


def _target(owner, value):
    try:
        uri = urlsplit(value)
    except ValueError:
        raise Rejected("invalid_relationship") from None
    if not uri.path or uri.scheme or uri.netloc or uri.query or uri.fragment or value.startswith("//"):
        raise Rejected("invalid_relationship")
    decoded = unquote(uri.path)
    name = (decoded.removeprefix("/") if decoded.startswith("/")
            else posixpath.normpath(posixpath.join(posixpath.dirname(owner), decoded)))
    if not canonical_path(name):
        raise Rejected("invalid_relationship")
    return name


def relationships(roles, parts, passive_url, has_address):
    graphs, main = {}, []
    for name, root in parts.items():
        if roles[name] != "relationships":
            continue
        owner = _owner(name)
        if ((owner and (owner not in roles or roles[owner] == "relationships")) or owner in graphs
                or root.attrib or (root.text or "").strip()):
            raise Rejected("invalid_relationship")
        graph = graphs[owner] = {}
        for row in root:
            kind, target, ident = (row.get(key, "") for key in ("Type", "Target", "Id"))
            rel = SPECIAL_REL.get(kind)
            if rel is None:
                rel = next((kind[len(base) + 1:] for base in OWNER_REL if kind.startswith(base + "/")), "")
            if (row.tag != REL + "Relationship" or list(row) or (row.text or "").strip() or (row.tail or "").strip()
                    or set(row.attrib) - {"Type", "Id", "Target", "TargetMode"}
                    or not re.fullmatch(r"[A-Za-z_][\w.-]*", ident) or ident in graph):
                raise Rejected("invalid_relationship")
            mode = row.get("TargetMode", "Internal")
            if mode not in {"Internal", "External"}:
                raise Rejected("invalid_relationship")
            if mode == "External" or has_address(target):
                if owner and rel == "hyperlink" and mode == "External" and passive_url(target):
                    graph[ident] = rel
                    continue
                raise Rejected({"attachedTemplate": "fetch_template", "image": "fetch_image"}.get(rel, "fetch_link"))
            if rel.casefold() in ACTIVE_RELS:
                raise Rejected("active_content")
            if rel == "hyperlink" and owner and re.fullmatch(r"#[\w.-]+", target):
                graph[ident] = rel
                continue
            intended = (PART_RELS if owner else ROOT_RELS | {"core": "core"}).get(rel)
            if not intended:
                raise Rejected("unclassified_relationship")
            actual = _target(owner, target)
            if roles.get(actual) != intended:
                raise Rejected("relationship_type_mismatch")
            if rel == "officeDocument":
                main.append(actual)
            graph[ident] = rel
    if len(main) != 1 or {name for name, role in roles.items() if role == "document"} != set(main):
        raise Rejected("invalid_main_part")
    return graphs
