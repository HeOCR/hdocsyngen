"""Make a contact sheet with one row per reading-order family."""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path

from .tagged_layouts import FAMILIES


def contact_sheet(directory, output):
    from PIL import Image, ImageDraw
    import pypdfium2 as pdfium

    families = defaultdict(list)
    for line in (directory / "pages.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        families[row["family"]].append(row)
    label_width, thumb_width, thumb_height, gap = 190, 125, 182, 6
    count = max(map(len, families.values()))
    sheet = Image.new("RGB", (label_width + (thumb_width + gap) * count + gap,
                             (thumb_height + gap) * len(FAMILIES) + gap), "#e7edf0")
    draw = ImageDraw.Draw(sheet)
    for i, family in enumerate(FAMILIES):
        y = i * (thumb_height + gap) + gap
        split = families[family][0]["split"] if families[family] else ""
        draw.text((9, y + 14), f"{i + 1:02d}  {family}\n     {split}", fill="#25323a")
        for j, row in enumerate(families[family]):
            document = pdfium.PdfDocument(directory / row["file"])
            page = document[0]
            scale = min(thumb_width / page.get_width(), (thumb_height - 14) / page.get_height())
            bitmap = page.render(scale=scale)
            thumbnail = bitmap.to_pil().convert("RGB")
            x = label_width + j * (thumb_width + gap)
            sheet.paste(thumbnail, (x + (thumb_width - thumbnail.width) // 2, y))
            draw.text((x + 3, y + thumb_height - 13), Path(row["file"]).stem, fill="#25323a")
            bitmap.close()
            page.close()
            document.close()
    sheet.save(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    contact_sheet(args.directory, args.output)


if __name__ == "__main__":
    main()
