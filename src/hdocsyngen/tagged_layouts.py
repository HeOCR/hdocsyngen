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
PAPER = {"A4": (794, 1122), "B5": (665, 945), "A5": (559, 793), "tabloid_scaled": (731, 1016)}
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
        self.size = self.rng.uniform(12.9, 18.4)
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
        end = self.cursor + count
        if end > len(self.words):
            raise ValueError(f"page {self.ordinal} exhausted its unique prose window")
        text = " ".join(self.words[self.cursor:end])
        self.cursor = end
        return text

    def block(self, box, kind="line", *, text=None, story=None, scale=1, fill=None,
              color=None, direction="rtl", weight=400, decoration=None):
        if box.w <= 0 or box.h <= 0:
            raise ValueError(f"empty {kind} box on page {self.ordinal}")
        key = f"{kind}-{len(self.blocks) + 1}"
        self.blocks.append({"id": key, "kind": kind, **asdict(box), "text": text, "story": story,
                            "size": self.size * scale, "line": self.line * scale, "fill": fill,
                            "color": color, "dir": direction, "weight": weight, "decoration": decoration})
        return key

    def title(self, box, *, kind="headline", scale=1.42, words=4):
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
        globals()[self.family](self, content)
        if self.furniture:
            self.block(inner.band(inner.h - self.line, self.line), "footer",
                       text=f"{self.take(3).strip('.,')}    {self.ordinal + 1}", scale=.77)
        return self

    def parameters(self):
        return {"paper": self.paper, "size_px": [self.width, self.height], "type_px": round(self.size, 3),
                "leading": round(self.leading, 3), "gutter_in_lines": round(self.gutter, 3),
                "gutter_rule": self.ruling, "justify": self.justified, "paragraph_indent": self.indent,
                "try_hyphenation": self.hyphenate, "running_furniture": self.furniture,
                "choices": self.choices, "boxes": [{k: b[k] for k in ("id", "x", "y", "w", "h")}
                                                    for b in self.blocks]}


def margin_notes(p, area):
    side = p.draw("note_side", ("right", "left", "both"))
    note_width = area.w * p.rng.uniform(.14, .22)
    separation = p.line * p.rng.uniform(.65, 1.6)
    left = note_width + separation if side in ("left", "both") else 0
    right = note_width + separation if side in ("right", "both") else 0
    body = area.slice(left, area.w - left - right)
    p.title(body.band(0, 2.2 * p.line))
    y = 2.5 * p.line
    count = min(4, max(2, round((area.h - y) / (12 * p.line))))
    row = (area.h - y) / count
    for i in range(count):
        height = p.draw("note_lines", (1, 2, 3, 4)) * .8 * p.line + .12
        offset = p.rng.uniform(-.35, 1.1) * p.line
        right_id = None
        if right and (side != "both" or i != 1):
            right_id = p.story([area.slice(area.w - note_width, note_width).band(y + offset, height)],
                               kind="right_note", scale=.8)[0]
        body_id = p.story([body.band(y, row - p.line * .8)])[0]
        if right_id:
            p.note((right_id, body_id), "right note before paragraph")
        if left and (side != "both" or i != 0):
            left_id = p.story([area.slice(0, note_width).band(y + offset, height)], kind="left_note", scale=.8)[0]
            p.note((body_id, left_id), "left note after paragraph")
        y += row


def two_columns(p, area):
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
        for column in p.columns(area, count):
            p.heading_and_body(column, 1)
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


def tables_lists(p, area):
    mode = p.draw("table_or_list", ("span_table", "column_table", "span_list", "column_list"))
    top = area.h * .36
    middle = area.h * .29
    cols = p.columns(area, 2, rules=False)
    p.story([lane.band(0, top - .55 * p.line) for lane in cols])
    target = area if mode.startswith("span") else cols[0]
    strip = target.band(top, middle)
    if mode.endswith("table"):
        entries = p.draw("table_rows", (4, 5, 6))
        pitch = min(strip.h / entries, p.line * 1.67)
        for row_num in range(entries):
            row = strip.band(row_num * pitch, pitch)
            if p.ruling or row_num == 0:
                p.block(row, "row_background", fill=p.pale if row_num == 0 or row_num % 2 else "#f5f6f7")
            for j, cell in enumerate(p.columns(row.inset(p.line * .12), 3, rules=False, gutter=.62, equal=True)):
                text = p.take(1) if row_num == 0 or j == 0 else f"{p.rng.randrange(100, 9200):,}"
                p.block(cell, "table_cell", text=text, scale=.77, weight=700 if row_num == 0 else 400)
    else:
        n = p.draw("list_length", (4, 5, 6))
        for i in range(n):
            p.block(strip.band(i * strip.h / n, strip.h / n), "list_item",
                    text=f"{i + 1}. {p.take(p.pick((2, 3, 4)))}", scale=.9)
    if mode.startswith("column"):
        p.story([cols[1].band(top, middle)])
    y = top + middle + p.line * .65
    p.story([lane.band(y, lane.h - y) for lane in cols])


def forms_letters(p, area):
    mode = p.draw("form_or_letter", ("letter", "form"))
    right, left = p.columns(area.band(0, 2.3 * p.line), 2, rules=False)
    p.title(right, kind="letterhead", scale=1.06, words=3)
    p.block(left, "letterhead", text=f"סימוכין {p.ordinal + 1001}", scale=.9)
    p.block(area.band(2.7 * p.line, 3 * p.line), "address", text=f"לכבוד מחלקת רובע {p.ordinal + 10001} כיכר התיעוד {p.rng.randrange(12, 400)}",
            scale=.86)
    p.title(area.band(6 * p.line, 1.8 * p.line), kind="subject", scale=1.2)
    bottom = area.h - 3.4 * p.line
    start = 8.2 * p.line
    reserve = 3.1 * p.line if mode == "form" else p.line
    work = area.band(start, bottom - start - reserve)
    if mode == "letter":
        p.story([work])
    else:
        n = max(3, min(12, int(work.h / (1.55 * p.line))))
        for i in range(n):
            row = work.band(i * work.h / n, work.h / n)
            if i % 2 == 0:
                p.block(row, "form_fill", fill=p.pale)
            for j, cell in enumerate(p.columns(row.inset(.18 * p.line), 2, rules=False, equal=True)):
                p.block(cell, "form_field", text=f"{p.take(2)}: {100000 + p.seed % 10000 + 10 * i + j}", scale=.87)
        p.story([area.band(bottom - 2.7 * p.line, 2.35 * p.line)], kind="form_note", scale=.76)
    signers = p.draw("signers", (1, 2, 3))
    for i, lane in enumerate(p.columns(area.band(bottom, 3.2 * p.line), signers, rules=False)):
        p.block(lane, "signature", text=f"צוות רובע {100 + (p.ordinal + i) % 900}", scale=.91, weight=700)


def programmes(p, area):
    kind = p.draw("programme_kind", ("programme", "menu", "price_list", "timetable"))
    p.title(area.band(0, 2.3 * p.line))
    for j, lane in enumerate(p.columns(area.band(p.line * 2.6, area.h - p.line * 2.6), p.pick((2, 3)))):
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


# Each pair is an original translation of its partner. The numeric parameters
# mark a fictional field exercise, with no person, venue or live event.
def translations(p):
    pairs = [
        ("בתרגיל מספר {n} נפתח מסלול חדש לאורך שביל הדגמה.", "In exercise {n}, a new route opened along the demonstration trail."),
        ("ביום הראשון סימנו המשתתפים {a} נקודות על המפה.", "On the first day, the participants marked {a} points on the map."),
        ("בכל תחנה נקבע זמן המתנה של {b} דקות.", "Each stop had a waiting time of {b} minutes."),
        ("בסוף המסלול נבדקו השלטים, ונוספו {c} הערות קצרות.", "At the end of the route, the signs were checked and {c} brief notes were added."),
        ("תוצאות הבדיקה נאספו בחוברת מספר {n}.", "The results of the inspection were collected in booklet {n}."),
        ("הקבוצה תנסה את אותו מסלול שוב עם {a} תחנות במקום המסלול הארוך.", "The group will try an alternative to the long route with {a} stops."),
        ("למשתתפים הוקצו עוד {b} דקות לעיון בסיכום.", "The participants were given another {b} minutes to review the summary."),
    ]
    args = {"n": p.ordinal + 1010, "a": p.rng.randrange(3, 17), "b": p.rng.randrange(7, 45), "c": p.rng.randrange(2, 12)}
    p.rng.shuffle(pairs)
    return tuple(" ".join(pair[i].format(**args) for pair in pairs) for i in (0, 1))


def bilingual(p, area):
    mode = p.draw("translation_layout", ("adjacent", "stacked"))
    heb, eng = translations(p)
    p.title(area.band(0, 2.3 * p.line))
    work = area.band(2.65 * p.line, area.h - 2.65 * p.line)
    note_h = min(5 * p.line, work.h * .20)
    content = work.band(0, work.h - note_h - .5 * p.line)
    if mode == "adjacent":
        right, left = p.columns(content, 2)
    else:
        cut = content.h * p.rng.uniform(.44, .49)
        right, left = content.band(0, cut), content.band(cut + .6 * p.line, content.h - cut - .6 * p.line)
    p.story([right], words=heb, kind="hebrew_translation", scale=.83)
    p.story([left], words=eng, kind="english_translation", direction="ltr", scale=.83)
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
