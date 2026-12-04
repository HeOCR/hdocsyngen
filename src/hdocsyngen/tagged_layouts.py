"""Seeded page geometry and DOM order for the tagged reading-order fixture."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import random
import re
import unicodedata

FAMILIES = (
    "margin_notes", "two_columns", "three_four_columns", "spanning_headlines", "articles",
    "middle_heading", "insets", "sidebar", "footnotes", "tables_lists", "forms_letters",
    "programmes", "dialogue_glossary", "bilingual", "mixed",
)
UNSEEN = frozenset(("articles", "sidebar", "dialogue_glossary"))
def _mm(w, h):
    return w * 96 / 25.4, h * 96 / 25.4


PAPER = {"A4": _mm(210, 297), "B5": _mm(176, 250), "A5": _mm(148, 210), "tabloid": (11 * 96, 17 * 96)}
EXTRA_GRID = ("two_columns", "three_four_columns", "spanning_headlines", "middle_heading", "footnotes", "programmes")


def supplemental_grid(ordinal, family):
    block = ordinal // len(FAMILIES)
    rng = random.Random(81129 + block)
    chosen = rng.sample(EXTRA_GRID, 1 + (block % 4 == 3))
    return ("table" if (block + chosen.index(family)) % 3 else "form") if family in chosen else None
PALETTES = (("#1c354c", "#d8e5e9"), ("#49335c", "#eaded6"), ("#2b483a", "#d1e7d9"), ("#5c3932", "#f3e7ce"))


@dataclass(frozen=True)
class Box:
    x: float
    y: float
    w: float
    h: float

    def band(self, y, h):
        return Box(self.x, self.y + y, self.w, h)

    def slice(self, x, w):
        return Box(self.x + x, self.y, w, self.h)

    def inset(self, padding):
        return Box(self.x + padding, self.y + padding, self.w - 2 * padding, self.h - 2 * padding)


class Layout:
    """Block order is insertion order. All coordinates are measured from the page top left."""

    def __init__(self, ordinal, words, family=None):
        self.seed = 4124461 + ordinal
        self.rng = random.Random(self.seed)
        self.ordinal = ordinal
        self.family = family or FAMILIES[ordinal % len(FAMILIES)]
        self.paper = self.pick(tuple(PAPER))
        self.width, self.height = PAPER[self.paper]
        self.size = self.rng.uniform(8, 13) * 4 / 3
        self.leading = self.rng.uniform(1.20, 1.52)
        self.line = self.leading * self.size
        self.gutter = self.rng.uniform(.60, 3)
        self.ruling = self.rng.random() < .40
        self.justified = self.rng.random() < .50
        self.indent = self.rng.random() < .5
        self.hyphenate = self.rng.random() < .66
        self.furniture = self.rng.random() < .53
        self.dark, self.pale = self.pick(PALETTES)
        self.blocks = []
        self.stories = []
        self.ambiguities = []
        self.choices = []
        self.features = set()
        self.words = words
        self.cursor = 0

    def pick(self, choices):
        return self.rng.choice(tuple(choices))

    def draw(self, name, choices):
        value = self.pick(choices)
        self.choices.append([name, value])
        return value

    def note(self, blocks, rule):
        self.ambiguities.append({"blocks": list(blocks), "rule": rule})

    def take(self, count):
        words = []
        while len(words) < count:
            if self.cursor == len(self.words):
                raise ValueError(f"page {self.ordinal} exhausted its unique prose window")
            word = self.words[self.cursor]
            self.cursor += 1
            if any(c.isalnum() for c in word):
                words.append(word)
        return " ".join(words)

    def block(self, box, kind="line", *, text=None, story=None, scale=1, fill=None,
              color=None, direction="rtl", weight=400, decoration=None):
        if box.w <= 0 or box.h <= 0:
            raise ValueError(f"empty {kind} box on page {self.ordinal}")
        key = f"{kind}-{len(self.blocks) + 1}"
        self.blocks.append({"id": key, "kind": kind, **asdict(box), "text": text, "story": story,
                            "size": self.size * scale, "line": self.line * scale, "fill": fill,
                            "color": color, "dir": direction, "weight": weight, "decoration": decoration})
        return key

    def rule(self, x, y, width, height=.85):
        self.block(Box(x, y, width, height), "rule", fill="#657178")

    def title(self, box, *, kind="headline", scale=1.55, words=4):
        return self.block(box, kind, text=self.take(words).strip(".,;:-"), scale=scale, weight=700)

    def story(self, frames, *, kind="body", scale=1, words=None, color=None, direction="rtl"):
        key = len(self.stories)
        self.stories.append(words)
        return [self.block(box, kind, story=key, scale=scale, color=color, direction=direction) for box in frames]

    def columns(self, box, count, *, rules=None, gutter=None, equal=False):
        if count == 1:
            return [box]
        gap = min(self.line * (self.gutter if gutter is None else gutter),
                  (box.w - count * 5.9 * self.size) / (count - 1))
        gap = max(.6 * self.line, gap)
        available = box.w - (count - 1) * gap
        portions = [1 if equal else self.rng.uniform(.82, 1.18) for _ in range(count)]
        widths = [available * part / sum(portions) for part in portions]
        self.choices.append(["columns", {"count": count, "widths": widths, "gutter": gap}])
        x = box.x + box.w
        frames = []
        for i, width in enumerate(widths):
            x -= width
            frames.append(Box(x, box.y, width, box.h))
            if i + 1 < count and (self.ruling if rules is None else rules):
                self.block(Box(x - gap / 2, box.y, 1.05, box.h), "rule", fill="#6d737d")
            x -= gap
        return frames

    def heading_and_body(self, box, count):
        self.title(box.band(0, self.line * 1.85))
        self.story(self.columns(box.band(self.line * 2.15, box.h - self.line * 2.15), count))

    def build(self):
        margin = self.rng.uniform(31, 62)
        furniture = self.line * 1.65 if self.furniture else 0
        inner = Box(margin, margin, self.width - 2 * margin, self.height - 2 * margin)
        if self.furniture:
            self.title(inner.band(0, self.line), kind="running_header", scale=.76)
        content = inner.band(furniture, inner.h - 2 * furniture)
        extra = supplemental_grid(self.ordinal, self.family)
        if extra:
            cut = content.h * self.rng.uniform(.49, .64)
            gap = self.line
            globals()[self.family](self, content.band(0, cut))
            supplement = content.band(cut + gap, content.h - cut - gap)
            (table_grid if extra == "table" else form_fields)(self, supplement)
        else:
            globals()[self.family](self, content)
        if self.furniture:
            self.block(inner.band(inner.h - self.line, self.line), "footer",
                       text=f"{self.take(3).strip('.,')}    {self.ordinal + 1}", scale=.77)
        return self

    def parameters(self):
        return {"paper": self.paper, "size_px": [self.width, self.height], "type_pt": round(self.size * .75, 3), "type_px": round(self.size, 3),
                "leading": round(self.leading, 3), "gutter_in_lines": round(self.gutter, 3),
                "gutter_rule": self.ruling, "justify": self.justified, "paragraph_indent": self.indent,
                "try_hyphenation": self.hyphenate, "running_furniture": self.furniture,
                "choices": self.choices, "features": sorted(self.features), "boxes": [{k: b[k] for k in ("id", "x", "y", "w", "h")}
                                                    for b in self.blocks]}


def margin_notes(p, area):
    side = p.draw("note_side", ("right", "left", "both"))
    note_width = area.w * p.rng.uniform(.14, .22)
    numbered = p.draw("numbered_sections", (True, False))
    separation = p.line * p.rng.uniform(.60, 1.6)
    left = note_width + separation if side in ("left", "both") else 0
    right = note_width + separation if side in ("right", "both") else 0
    body = area.slice(left, area.w - left - right)
    p.title(body.band(0, 2.2 * p.line))
    y = 2.5 * p.line
    count = min(7 if numbered else 4, max(2, round((area.h - y) / ((8 if numbered else 12) * p.line))))
    row = (area.h - y) / count
    for i in range(count):
        height = p.draw("note_lines", (1, 2, 3, 4)) * .8 * p.line + .12
        offset = p.rng.uniform(-.35, 1.1) * p.line
        right_id = None
        if right and (side != "both" or i != 1):
            right_id = p.story([area.slice(area.w - note_width, note_width).band(y + offset, height)],
                               kind="right_note", scale=.8)[0]
        if numbered:
            num_width = 1.9 * p.size
            p.block(body.slice(body.w - num_width, num_width).band(y, p.line), "section_number",
                    text=f"{i + 1}.", scale=.91, weight=700)
            content = body.slice(0, body.w - num_width - .24 * p.line)
        else:
            content = body
        body_id = p.story([content.band(y, row - p.line * .83)])[0]
        if right_id:
            p.note((right_id, body_id), "right note before paragraph")
        if left and (side != "both" or i != 0):
            left_id = p.story([area.slice(0, note_width).band(y + offset, height)], kind="left_note", scale=.8)[0]
            p.note((body_id, left_id), "left note after paragraph")
        y += row


def short_beside(p, area):
    """Give a plain block of short lines a place next to a much longer reading."""
    kind = p.draw("short_block", ("address_block", "contact_block", "name_list"))
    edge = p.draw("short_block_side", ("right", "left"))
    gap = p.line * p.rng.uniform(.6, 2.4)
    width = area.w * p.rng.uniform(.22, .34)
    short = area.slice(0 if edge == "left" else area.w - width, width)
    long = area.slice(width + gap if edge == "left" else 0, area.w - width - gap)
    body = p.story([long])
    y = min(area.h * p.rng.uniform(.05, .37), area.h - 5.5 * p.line)
    y = max(0, y)
    n = min(int((area.h - y) / p.line), p.rng.randint(4, 9))
    roles = ("צוות תיעוד", "קבוצת שדה", "צוות הדרכה", "ועדת מעקב", "קבוצת מדידה")
    if kind == "address_block":
        items = [f"רובע דוגמה {p.ordinal + 501}", f"דרך תיעוד {p.rng.randint(12, 86)}",
                 f"שער {p.rng.randint(2, 9)}", f"תא תרגיל {p.ordinal + 17}"]
    elif kind == "contact_block":
        items = [f"קו בירור {p.ordinal + 501}", f"שלוחה {p.rng.randint(111, 800)}",
                 "כתובת דוגמה", "example.com", f"שעות {p.rng.randint(8, 11)}:00"]
    else:
        # Fictional group names without personal names or addresses.
        items = [f"{p.pick(roles)} {p.rng.randint(12, 979)}" for _ in range(n)]
    title = p.title(short.band(y, p.line), kind=kind, words=2, scale=.81)
    follow = [p.block(short.band(y + (i + 1) * p.line, p.line), kind, text=line,
                      direction="ltr" if line == "example.com" else "rtl", scale=.78)
              for i, line in enumerate(items[:max(0, n - 1)])]
    p.note((*body, title, *follow), "short block after the main reading")


def two_columns(p, area):
    if p.rng.randrange(5) == 0:
        short_beside(p, area)
    else:
        p.story(p.columns(area, 2))


def three_four_columns(p, area):
    p.story(p.columns(area, p.draw("lanes", (3, 4))))


def spanning_headlines(p, area):
    count = p.draw("lanes", (2, 3, 4))
    header = p.line * 2.25
    p.title(area.band(0, header), scale=p.rng.uniform(1.3, 1.8))
    if count == 3 and p.draw("lead_over_two", (True, False)):
        lanes = p.columns(area.band(header, area.h - header), 3, rules=False)
        wide = Box(lanes[1].x, area.y + header, area.x + area.w - lanes[1].x, 5.6 * p.line)
        p.title(wide.band(0, 1.25 * p.line), kind="subtitle", scale=1.09)
        p.block(wide.band(1.33 * p.line, p.line), "byline", text=f"מדור {p.take(3)}", scale=.78)
        p.story([wide.band(2.55 * p.line, 3 * p.line)], kind="lead", scale=.94)
        p.story([lanes[0].band(6 * p.line, lanes[0].h - 6 * p.line),
                 lanes[1].band(6 * p.line, lanes[1].h - 6 * p.line), lanes[2]])
    else:
        p.story(p.columns(area.band(header, area.h - header), count))


def articles(p, area):
    arrangement = p.draw("articles", ("stacked", "adjacent", "corner"))
    count = p.draw("article_count", (2, 3))
    if arrangement == "stacked":
        height = (area.h - 1.1 * p.line * (count - 1)) / count
        for i in range(count):
            p.heading_and_body(area.band(i * (height + 1.1 * p.line), height), p.pick((1, 2)))
    elif arrangement == "adjacent":
        phase = p.draw("adjacent_baselines", (0, .5))
        for i, column in enumerate(p.columns(area, count)):
            offset = (i % 2) * phase * p.line
            p.heading_and_body(column.band(offset, column.h - offset), 1)
    else:
        upper = area.h * .43
        gap = p.line
        bottom = area.band(upper + gap, area.h - upper - gap)
        lane, corner = p.columns(bottom, 2, rules=False, gutter=1)
        p.title(area.band(0, 1.8 * p.line))
        p.story([area.band(2.0 * p.line, upper - 2 * p.line), lane])
        if count == 3:
            half = (corner.h - p.line) / 2
            p.heading_and_body(corner.band(0, half), 1)
            p.heading_and_body(corner.band(half + p.line, half), 1)
        else:
            p.heading_and_body(corner, 1)


def middle_heading(p, area):
    upper = area.h * p.rng.uniform(.38, .59)
    band = p.line * 2.6
    p.story(p.columns(area.band(0, upper), p.draw("upper_lanes", (2, 3))))
    p.title(area.band(upper + .4 * p.line, band - .4 * p.line), kind="middle_heading")
    p.story(p.columns(area.band(upper + band, area.h - upper - band), p.draw("lower_lanes", (2, 3))))


def insets(p, area):
    placement = p.draw("inset_placement", ("one_lane", "two_lanes", "gutter"))
    kind = p.draw("inset_kind", ("picture", "box", "pull_quote"))
    right, left = p.columns(area, 2, rules=False)
    head = area.h * .29
    art_h = area.h * p.rng.uniform(.19, .28)
    if placement == "two_lanes":
        art = area.band(head, art_h)
        first = [right.band(0, head - .5 * p.line), left.band(0, head - .5 * p.line)]
        second_y = head + art_h + (1.65 if kind == "picture" else .45) * p.line
        last = [right.band(second_y, area.h - second_y), left.band(second_y, area.h - second_y)]
    elif placement == "one_lane":
        art = right.band(head, art_h)
        first = [right.band(0, head - .5 * p.line)]
        second_y = head + art_h + (1.65 if kind == "picture" else .45) * p.line
        last = [right.band(second_y, area.h - second_y), left]
    else:
        art_w = area.w * p.rng.uniform(.24, .35)
        art = area.slice((area.w - art_w) * .5, art_w).band(head, art_h)
        right_edge = art.x + art.w + .63 * p.line
        left_width = art.x - .63 * p.line - left.x
        right_wrap = Box(right_edge, art.y, right.x + right.w - right_edge, art_h)
        left_wrap = Box(left.x, art.y, left_width, art_h)
        second_y = head + art_h + (1.65 if kind == "picture" else .52) * p.line
        first = [right.band(0, head - .52 * p.line), right_wrap,
                 right.band(second_y, area.h - second_y)]
        last = [left.band(0, head - .52 * p.line), left_wrap,
                left.band(second_y, area.h - second_y)]
    flow = len(p.stories)
    p.stories.append(None)
    body_first = [p.block(b, "body", story=flow) for b in first]
    picture = p.block(art, kind, fill=p.pale if kind == "picture" else p.dark,
                      decoration="illustration" if kind == "picture" else None)
    if kind == "picture":
        caption = p.block(Box(art.x, art.y + art.h + .35 * p.line, art.w, 1.18 * p.line), "caption",
                          text=p.take(3).strip(".,;:"), scale=.75)
        p.note((body_first[-1], picture, caption),
               "caption after the interrupted column" if placement == "gutter" else "caption after picture")
    body_last = [p.block(b, "body", story=flow) for b in last]
    if kind != "picture":
        quote_ids = p.story([art.inset(.65 * p.line)], kind="inset_text", scale=.9, color="white")
        p.note((*body_first, *body_last, picture, *quote_ids), "main text before box or pull quote")


def sidebar(p, area):
    side = p.draw("sidebar_edge", ("right", "left"))
    gap = .9 * p.line
    side_w = area.w * p.rng.uniform(.22, .32)
    main = area.slice(side_w + gap if side == "left" else 0, area.w - side_w - gap)
    inset = area.slice(0 if side == "left" else area.w - side_w, side_w)
    inset = inset.band(area.h * .17, area.h * p.rng.uniform(.43, .77))
    dark = p.draw("dark_sidebar", (True, False))
    p.title(main.band(0, p.line * 2.1))
    body = p.story([main.band(p.line * 2.3, main.h - p.line * 2.3)])
    panel = p.block(inset, "sidebar_background", fill=p.dark if dark else p.pale)
    note = p.story([inset.inset(.65 * p.line)], kind="sidebar", scale=.86, color="white" if dark else None)
    p.note((*body, panel, *note), "main text before sidebar")


def footnotes(p, area):
    full = p.draw("notes_belong_to_page", (True, False))
    height = p.line * p.rng.uniform(4.2, 6.1)
    columns = p.columns(area, p.draw("lanes", (2, 3)), rules=False)
    body = [lane.band(0, lane.h - height) for lane in columns]
    p.story(body)
    for i, lane in enumerate([area] if full else columns):
        notes = lane.band(lane.h - height, height)
        p.block(Box(notes.x, notes.y + .2 * p.line, notes.w * .64, 1), "rule", fill="#73737a")
        p.block(notes.band(.68 * p.line, notes.h - .7 * p.line), "footnote",
                text=f"{i + 1}. {p.take(p.pick((10, 17, 24)))}", scale=.73)


def table_grid(p, area):
    p.features.add("table")
    count = p.rng.randint(2, max(2, min(7, int(area.w / 48))))
    rows = p.rng.randint(3, max(3, min(15, int(area.h / 13) - 1)))
    ruling = p.pick(("grid", "horizontal", "none"))
    total_row = p.rng.random() < .62
    header_lines = p.pick((1, 2, 2))
    lengths = [[header_lines] * count]
    for i in range(1, rows):
        lines = [p.pick((0, 1, 1, 1, 2, 3, 4)) if i < rows - 1 or not total_row else 1
                 for _ in range(count)]
        lines[0] = max(1, lines[0])
        lengths.append(lines)
    # Reduce line counts in a short panel before reducing type size.
    budget = max(rows, int(area.h / 8.3 - .31 * rows))
    while sum(map(max, lengths)) > budget:
        i = max(range(rows), key=lambda j: max(lengths[j]))
        cap = max(lengths[i]) - 1
        lengths[i] = [min(n, cap) for n in lengths[i]]
    units = sum(map(max, lengths)) + .31 * rows
    pitch = min(p.line * .84, area.h / units)
    style = pitch / p.line
    gap = max(1.5, min(p.line * .42, area.w / (count * 8)))
    weights = [p.rng.uniform(.79, 1.22) for _ in range(count)]
    width = area.w - gap * (count - 1)
    lanes = []
    edge = area.x + area.w
    for weight in weights:
        cell = width * weight / sum(weights)
        edge -= cell
        lanes.append((edge, cell))
        edge -= gap
    y = 0.0
    sums = [0] * count
    numeric = [j > 0 and p.rng.random() < .8 for j in range(count)]
    numeric[-1] = True
    for i, line_counts in enumerate(lengths):
        height = (max(line_counts) + .31) * pitch
        row = area.band(y, height)
        is_total = total_row and i == rows - 1
        if i == 0 and p.pick((True, False)) or is_total:
            p.block(row, "table_shade", fill=p.pale)
        if ruling != "none":
            p.rule(area.x, row.y, area.w)
        for j, ((x, cell_width), line_count) in enumerate(zip(lanes, line_counts, strict=True)):
            for line in range(line_count):
                if is_total:
                    value = "סך הכול" if j == 0 else f"{sums[j]:,}" if numeric[j] else ""
                elif i and numeric[j]:
                    number = p.rng.randrange(7, 4800)
                    value = f"{number:,}"
                    sums[j] += number
                else:
                    value = p.take(p.pick((1, 1, 2))).strip(".,;:")
                if value:
                    p.block(Box(x + 1, row.y + (.14 + line) * pitch, cell_width - 2, pitch + .03),
                            "table_header" if not i else "table_total" if is_total else "table_cell",
                            text=value, scale=style, weight=700 if not i or is_total else 400)
        y += height
    if ruling != "none":
        p.rule(area.x, area.y + y, area.w)
    if ruling == "grid":
        for x in [area.x, area.x + area.w - .85, *(left - gap / 2 for left, _ in lanes[:-1])]:
            p.rule(x, area.y, .85, y)
    p.choices.append(["table", {"rows": rows, "columns": count, "rules": ruling, "cell_lines": lengths,
                                "header_lines": max(lengths[0]), "sum_row": total_row}])


def tables_lists(p, area):
    round_no = p.ordinal // len(FAMILIES)
    table = round_no % 4 != 3 or p.family == "mixed" and p.pick((True, False))
    span = p.draw("span_columns", (True, True, False))
    p.choices.append(["table_or_list", "table" if table else "list"])
    top = area.h * p.rng.uniform(.16, .29)
    middle = area.h * p.rng.uniform(.43, .53)
    cols = p.columns(area, 2, rules=False)
    p.story([lane.band(0, top - .55 * p.line) for lane in cols])
    strip = (area if span else cols[0]).band(top, middle)
    if table:
        table_grid(p, strip)
    else:
        n = p.draw("list_length", (4, 5, 6, 8, 10))
        for i in range(n):
            row = strip.band(i * strip.h / n, strip.h / n)
            p.block(row, "list_item", text=f"{i + 1}. {p.take(p.pick((2, 3, 4)))}", scale=min(.9, row.h / p.line))
    if not span:
        p.story([cols[1].band(top, middle)])
    y = top + middle + p.line * .65
    p.story([lane.band(y, lane.h - y) for lane in cols])


def form_fields(p, area):
    p.features.add("form")
    groups = p.draw("fields_per_row", (2, 3))
    alignment = p.draw("field_labels", ("above", "beside", "mixed"))
    use_boxes = p.draw("tick_list", (True, True, False))
    check_height = min(3.4 * p.line, area.h * .24) if use_boxes else 0
    work = area.band(0, area.h - check_height)
    n = max(3, min(p.rng.randint(6, 12), int(work.h / (p.line * 1.8))))
    height = work.h / n
    empties = 0
    for i in range(n):
        row = work.band(i * height, height)
        if i % 2 == 0 and p.ruling:
            p.block(row, "form_fill", fill=p.pale)
        for j, cell in enumerate(p.columns(row.inset(min(.12 * p.line, height * .08)), groups,
                                           rules=False, equal=True)):
            label = p.take(p.pick((1, 2, 2))).strip(".,;:")
            filled = p.rng.random() >= .19
            empties += not filled
            value = str(p.rng.randrange(102, 9900)) if p.rng.random() < .59 else p.take(2).strip(".,;:")
            above = alignment == "above" or alignment == "mixed" and (i + j) % 2 == 0
            if above:
                upper = cell.band(0, cell.h * .47)
                lower = cell.band(cell.h * .49, cell.h * .47)
            else:
                upper = cell.slice(cell.w * .48, cell.w * .52)
                lower = cell.slice(0, cell.w * .46)
            p.block(upper, "form_label", text=label, scale=min(.83, upper.h / p.line))
            if filled:
                p.block(lower, "form_value", text=value, scale=min(.83, lower.h / p.line))
            else:
                p.rule(lower.x, lower.y + lower.h - 1.7, lower.w)
    if use_boxes:
        y = work.h + .16 * p.line
        check_pitch = (check_height - .16 * p.line) / 3
        for i in range(3):
            width = .55 * check_pitch
            x = area.x + area.w - width
            top = area.y + y + i * check_pitch
            for left, upper, across, down in ((x, top, width, .9), (x, top + width, width, .9),
                                              (x, top, .9, width), (x + width, top, .9, width)):
                p.rule(left, upper, across, down)
            if p.rng.random() < .35:
                p.block(Box(x + 1.4, top + 1.4, width - 1.7, width - 1.7), "ticked", fill=p.dark)
            p.block(Box(area.x, top - .02, area.w - width - .51 * p.line, check_pitch),
                    "checkbox_label", text=p.take(p.pick((3, 4, 5))).strip(".,;:"),
                    scale=min(.79, check_pitch / p.line))
    p.choices.append(["form", {"empty_fields": empties, "rows": n}])


def forms_letters(p, area):
    mode = "form" if (p.ordinal // len(FAMILIES)) % 4 != 0 else "letter"
    p.choices.append(["form_or_letter", mode])
    right, left = p.columns(area.band(0, 2.3 * p.line), 2, rules=False)
    p.title(right, kind="letterhead", scale=1.06, words=3)
    p.block(left, "letterhead", text=f"סימוכין {p.ordinal + 1001}", scale=.9)
    p.block(area.band(2.7 * p.line, 1.85 * p.line), "address",
            text=f"לכבוד מחלקת רובע {p.ordinal + 10001} כיכר התיעוד {p.rng.randrange(12, 400)}", scale=.86)
    p.title(area.band(4.75 * p.line, 1.5 * p.line), kind="subject", scale=1.2)
    bottom = area.h - 2.45 * p.line
    start = 6.45 * p.line
    reserve = min(6.8 * p.line, (bottom - start) * .28) if mode == "form" else p.line
    work = area.band(start, bottom - start - reserve)
    if mode == "letter":
        if p.rng.randrange(3) == 0 and work.h >= 6 * p.line:
            short_beside(p, work)
        else:
            p.story([work])
    else:
        form_fields(p, work)
        p.story([area.band(bottom - reserve + .28 * p.line, reserve - .63 * p.line)],
                kind="form_note", scale=.77)
    signers = p.draw("signers", (1, 2, 3))
    for i, lane in enumerate(p.columns(area.band(bottom, 2.4 * p.line), signers, rules=False)):
        p.block(lane, "signature", text=f"צוות רובע {100 + (p.ordinal + i) % 900}", scale=.91, weight=700)

def programmes(p, area):
    kind = p.draw("programme_kind", ("programme", "menu", "price_list", "timetable"))
    p.title(area.band(0, 2.3 * p.line))
    note = min(4.7 * p.line, area.h * .23)
    blocks = area.band(2.6 * p.line, area.h - 3.05 * p.line - note)
    for j, lane in enumerate(p.columns(blocks, p.pick((2, 3)))):
        y = 0
        while y + p.line * 2 < lane.h:
            if y == 0 or int(y / (1.55 * p.line)) % 5 == 0:
                p.title(lane.band(y, p.line * 1.4), kind="section_label", scale=.90, words=2)
                y += 1.55 * p.line
                if y + p.line > lane.h:
                    break
            number = f"{(8 + j + int(y / p.line)) % 24:02d}:{p.pick(('00','30','45'))}" if kind in ("programme", "timetable") else str(p.rng.randrange(9, 380))
            p.block(lane.band(y, 1.36 * p.line), "programme_line",
                    text=f"{p.take(2).strip('.,')}    {number}", scale=.86)
            y += p.line * p.rng.uniform(1.40, 1.97)
    p.story([area.band(area.h - note, note)], kind="programme_note", scale=.80)


def dialogue_glossary(p, area):
    mode = p.draw("dialogue_kind", ("qa", "interview", "dialogue", "glossary"))
    p.title(area.band(0, 2.2 * p.line))
    for lane in p.columns(area.band(2.5 * p.line, area.h - 2.5 * p.line), 2):
        pitch = p.line * p.rng.uniform(3.8, 5.3)
        for i in range(int(lane.h / pitch)):
            y = i * pitch
            if mode == "glossary":
                p.title(lane.band(y, p.line * 1.1), kind="headword", scale=.84, words=2)
            else:
                label = {"qa": ("שאלה", "תשובה"), "interview": ("שואל", "משיבה"), "dialogue": ("דובר א", "דובר ב")}[mode][i % 2]
                p.block(lane.band(y, p.line), "speaker", text=f"{label}:", scale=.8, weight=700)
            p.story([lane.band(y + 1.13 * p.line, pitch - 1.48 * p.line)], scale=.88)


# The paired clauses describe invented reports. The eight to eleven pairs on
# each page vary in topic, order and facts as well as in physical placement.
TOPICS = (
    ("מפת השבילים", "the trail map"), ("רשימת התצוגה", "the display list"),
    ("תכנית החצר", "the courtyard plan"), ("סדנת המדידה", "the measuring workshop"),
    ("בדיקת התאורה", "the lighting inspection"), ("הדרכת המתנדבים", "the volunteer briefing"),
    ("מפת הצל", "the shade map"), ("ערב ההקראה", "the reading evening"),
    ("לוח ההפלגות", "the sailing schedule"), ("תכנית הגינה", "the garden plan"),
    ("משמרת התצפית", "the observation shift"), ("תצוגת האוסף", "the collection display"),
)
PAIR_TEXT = (
    ("בדוח {id} תיארנו את {he}. הדיון נמשך {b} דקות.", "Report {id} describes {en}. The discussion lasted {b} minutes."),
    ("בתחנה {a} קיבלו המשתתפים {c} כרטיסים והוסיפו להם הערות.", "At stop {a}, participants received {c} cards and added notes to them."),
    ("הלוח של יום {a} מציג {c} כניסות שונות, והכניסה הצפונית נשארה סגורה.", "The schedule for day {a} lists {c} separate entrances. The north entrance stayed closed."),
    ("במפגש הראשון הבאנו {b} דפים. הצוות בדק כל דף לפני תחילת העבודה.", "We brought {b} sheets to the first meeting. The team checked each one before work began."),
    ("הסיכום של {he} כולל {c} תפניות. אחת מהן תיבדק שוב.", "The summary of {en} lists {c} changes. One will be checked again."),
    ("הקבוצה חיכתה {a} דקות בפינה המוצלת, ואז התפצלה ל-{c} צוותים.", "The group waited {a} minutes in the shade and then split into {c} teams."),
    ("לשם השוואה, בצד המערבי נספרו {b} ארגזים ובצד המזרחי {c}.", "For comparison, we counted {b} crates on the western side and {c} on the eastern side."),
    ("כאשר נשמע הצליל בפעם השנייה, עברו {a} משתתפים אל החדר הסמוך.", "When the sound played for the second time, {a} participants moved into the next room."),
    ("החלק שעל {he} יופיע בעותק {id}. עותק נוסף יישאר אצל הצוות.", "The section on {en} will appear in copy {id}. The team will retain another copy."),
    ("במשך {b} דקות נרשמו התשובות על לוח נפרד. בסוף התרוקנו {c} תאים.", "The answers went on a separate board for {b} minutes. In the end, {c} compartments were emptied."),
    ("בחזרה השנייה נבחרו {c} דוגמאות מתוך {b}. לכולן נוסף תאריך הבדיקה.", "On the second pass, {c} of {b} examples were selected. The inspection date was added to each."),
    ("המדידה נעצרה אחרי {b} דקות, כדי להעביר את {c} הכלים למקום יבש.", "The measurement stopped after {b} minutes so the {c} tools could be moved somewhere dry."),
    ("השינויים שסומנו בעמוד {a} יחולו גם על {he}; נפרסם אותם בדוח {id}.", "The changes marked on page {a} also apply to {en}. We will publish them in report {id}."),
    ("בצד האחורי הדבקנו {a} תוויות. לא היה צורך להדפיסן שוב.", "We attached {a} labels to the reverse side. They did not have to be printed again."),
    ("נקודת המפגש הוזזה {a} מטרים. לאחר מכן הוצבו שם {c} כיסאות.", "The meeting point moved {a} metres. Afterward, {c} chairs were set up there."),
    ("חוברת {id} כוללת {b} עמודים, ובהם תצלומים והסברים קצרים על {he}.", "Booklet {id} has {b} pages, including photographs and brief explanations of {en}."),
    ("לקראת סיום נבדקו {a} פריטים מחדש. הממצאים הועברו אל {c} צוותים.", "Near the end, {a} items were checked again. The findings went to {c} teams."),
    ("ברשומה {id} נשמר גם התיקון, כדי שנוכל לשחזר את סדר העבודה בעוד {a} ימים.", "Record {id} also keeps the correction so we can reconstruct the work sequence in {a} days."),
)


def translations(p, count):
    pairs = []
    for hebrew, english in p.rng.sample(PAIR_TEXT, count):
        he, en = p.pick(TOPICS)
        values = {"id": p.rng.randrange(50_000, 950_000), "a": p.rng.randrange(3, 34),
                  "b": p.rng.randrange(35, 120), "c": p.rng.randrange(2, 28), "he": he, "en": en}
        pairs.append((hebrew.format(**values), english.format(**values)))
    return pairs


def bilingual(p, area):
    mode = p.draw("translation_layout", ("adjacent", "stacked", "alternating_paragraphs"))
    p.title(area.band(0, 1.95 * p.line))
    work = area.band(2.2 * p.line, area.h - 2.2 * p.line)
    note_h = min(3.6 * p.line, work.h * .16)
    content = work.band(0, work.h - note_h - .46 * p.line)
    count = p.rng.randint(8, min(11, max(8, int(content.h / (1.32 * p.line)))))
    pairs = translations(p, count)
    p.choices.append(["translated_pairs", count])

    def paragraph(frame, text, english):
        p.block(frame, "english_translation" if english else "hebrew_translation",
                text=text, direction="ltr" if english else "rtl", scale=min(.94, frame.h / p.line))

    if mode == "alternating_paragraphs":
        height = content.h / count
        for i, (hebrew, english) in enumerate(pairs):
            pair = content.band(i * height, height)
            paragraph(pair.band(0, height * .43), hebrew, False)
            paragraph(pair.band(height * .47, height * .43), english, True)
    else:
        if mode == "adjacent":
            right, left = p.columns(content, 2)
        else:
            cut = content.h * p.rng.uniform(.45, .51)
            gap = min(.61 * p.line, content.h * .07)
            right, left = content.band(0, cut), content.band(cut + gap, content.h - cut - gap)
        for i, frame in enumerate((right, left)):
            row = frame.h / count
            for j, pair in enumerate(pairs):
                paragraph(frame.band(j * row, row * .94), pair[i], bool(i))
    p.story([work.band(work.h - note_h, note_h)], kind="editorial_note", scale=.78)

def mixed(p, area):
    allowed = [family for family in FAMILIES if family not in UNSEEN | {"mixed"}]
    upper, lower = p.rng.sample(allowed, 2)
    p.choices.append(["mixed_families", [upper, lower]])
    old_size, old_line = p.size, p.line
    p.size *= .80
    p.line *= .80
    cut = area.h * p.rng.uniform(.43, .56)
    gap = .72 * old_line
    globals()[upper](p, area.band(0, cut))
    p.block(Box(area.x, area.y + cut + gap / 2, area.w, 1), "rule", fill="#6d737d")
    globals()[lower](p, area.band(cut + gap, area.h - cut - gap))
    p.size, p.line = old_size, old_line


def clean_words(text):
    """Retain running Hebrew, numbers and punctuation covered by all the selected faces."""
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"""[^א-ת0-9 .,:;!?()'"/\-]""", " ",
                  text.translate(str.maketrans("־–—״׳“”", "---\"'\"\""))).split()
