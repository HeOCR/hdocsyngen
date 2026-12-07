#!/usr/bin/env python3
"""Render the isolated synthetic section from the exact eval-approved readout."""
from __future__ import annotations

import argparse
from collections import defaultdict
from hashlib import sha256
from html import escape
import json
from pathlib import Path

TOOLS = {"heocr":"HeOCR","docling":"Docling","markitdown":"MarkItDown","pandoc":"Pandoc",
         "libreoffice":"LibreOffice","unstructured":"Unstructured"}
HE = dict(zip(
    ("bidi_runs bidi_punctuation rtl_numbers rtl_dates hebrew_dates footnotes endnotes text_boxes "
     "text_box_order fields tracked_insertions tracked_deletions rtl_tables merged_cells numbered_lists "
     "columns furniture broken_tounicode mixed_scanned_pages slide_shapes").split(),
    ("מקטעי כתב מעורב", "פיסוק בכתב מעורב", "מספרים מימין לשמאל", "תאריכים מספריים",
     "תאריכים עם שם חודש בעברית", "הערות שוליים", "הערות סיום", "תיבות טקסט",
     "סדר תיבות טקסט", "שדות", "הוספות במעקב שינויים", "מחיקות והעברות במעקב שינויים",
     "טבלאות מימין לשמאל", "תאים ממוזגים", "רשימות ממוספרות", "טורים",
     "כותרות עליונות ותחתונות", "מיפוי תווים שגוי", "שילוב עמודים סרוקים", "צורות בשקופית"),
    strict=True))
COPY = {
    "en": ("Synthetic measurements", "Open Hebrew document regression suite.",
           "Per problem and format. Files that passed / files tested.", "Synthetic problem", "Format",
           "Unsupported", "Awaiting approval", "Methods"),
    "he": ("מדידות סינתטיות", "ערכת רגרסיה פתוחה למסמכים בעברית.",
           "לפי בעיה וסוג קובץ. קבצים שעברו את הבדיקה / קבצים שנבדקו.",
           "בעיה סינתטית", "סוג קובץ", "לא נתמך", "ממתין לאישור", "שיטות"),
}


def render(language, payload=None, public_methods=None):
    title, lede, caption, problem, fmt, unsupported, pending, methods = COPY[language]
    direction = "rtl" if language=="he" else "ltr"
    readers = payload["readers"] if payload else {}
    columns = list(TOOLS) if payload is None else [r for r in TOOLS if r in readers]
    lines = [f'<section id="synthetic-measurements" class="synthetic-measurements" lang="{language}" dir="{direction}" aria-labelledby="synthetic-title">',
             f'<h2 id="synthetic-title">{title}</h2><p>{lede}</p>',
             '<div class="synthetic-measurements-scroll" tabindex="0" role="region" aria-labelledby="synthetic-title">',
             f'<table><caption>{caption}</caption><thead><tr><th scope="col">{problem}</th><th scope="col">{fmt}</th>']
    for reader in columns:
        version = readers.get(reader,{}).get("version","").removeprefix(TOOLS[reader]+" ").removeprefix(reader+" ")
        label = f"{TOOLS[reader]} {version}".strip()
        lines.append(f'<th scope="col"><bdi dir="ltr">{escape(label)}</bdi></th>')
    lines.append('</tr></thead><tbody>')
    if payload:
        by_family = defaultdict(dict)
        for row in payload["rows"]:
            key = (row["family"],row["format"])
            reader = row["reader"]
            if reader not in columns or reader in by_family[key] or row["pending"]:
                raise ValueError("Unexpected, duplicate or pending readout cell")
            if ((row["unsupported"] and row["total"]) or row["passed"] + row["failed"] != row["total"]
                    or row["unsupported"] + row["total"] == 0
                    or any(row[k] < 0 for k in ("passed","failed","unsupported","total"))):
                raise ValueError("Invalid denominator")
            by_family[key][reader] = row
        for (family, ext), values in sorted(by_family.items()):
            if set(values)!=set(columns):
                raise ValueError("Each row needs a status for every reader")
            label = HE[family] if language=="he" else family.replace("_"," ").capitalize()
            lines.append(f'<tr><th scope="row">{escape(label)}</th><td><bdi dir="ltr">{escape(ext.upper())}</bdi></td>')
            for reader in columns:
                row = values[reader]
                cell = (f'<bdi dir="ltr">{row["passed"]} / {row["total"]}</bdi>'
                        if row["total"] else unsupported)
                lines.append(f'<td>{cell}</td>')
            lines.append('</tr>')
    else:
        lines.append(f'<tr><td colspan="{2+len(columns)}">{pending}</td></tr>')
    lines.append('</tbody></table></div>')
    if public_methods:
        lines.append(f'<p><a href="{escape(public_methods, quote=True)}">{methods}</a></p>')
    lines.append('</section>')
    return "\n".join(lines)+"\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lang",choices=COPY,required=True)
    parser.add_argument("--output",type=Path,required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preview",action="store_true")
    mode.add_argument("--readout",type=Path)
    parser.add_argument("--eval-approved-sha256")
    parser.add_argument("--eval-approval-url")
    parser.add_argument("--public-methods-url")
    args = parser.parse_args()
    data = None
    if args.readout:
        raw = args.readout.read_bytes()
        if (not args.eval_approval_url or not args.eval_approval_url.startswith("https://")
                or sha256(raw).hexdigest() != args.eval_approved_sha256):
            parser.error("Use the exact readout SHA-256 and HTTPS approval link from eval's signed decision")
        data = json.loads(raw)
        if data.get("schema") != "synthetic_problems_private_readout.v1" or data.get("synthetic") is not True:
            parser.error("Expected a synthetic problems readout")
    if args.public_methods_url and not args.public_methods_url.startswith("https://"):
        parser.error("The public methods URL must use HTTPS")
    html = render(args.lang,data,args.public_methods_url if data else None)
    with args.output.open("x", encoding="utf-8") as output:
        output.write(html)


if __name__=="__main__":
    main()
