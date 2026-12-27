"""Draw cli-map.svg from cli-map.yaml: ``python docs/cli-map/render.py``."""

from __future__ import annotations

import textwrap
from html import escape
from pathlib import Path

import yaml

HERE = Path(__file__).parent
SOURCE, IMAGE = HERE / "cli-map.yaml", HERE / "cli-map.svg"

EFFECTS = {  # effect: (label, color)
    "reads": ("reads", "#1d6fa5"),
    "writes-files": ("writes files", "#b3541e"),
    "writes-server": ("writes on the server", "#7b3fa0"),
    "runs": ("keeps running", "#2e7d4f"),
}
INK, MUTED, LINE = "#1f2933", "#52606d", "#b8c2cc"
WIDTH, TOP = 2010, 130
CARD_W, CARD_H, CARD_GAP, GROUP_GAP = 400, 46, 6, 24
GROUP_W, GROUP_H, AREA_W, AREA_H, ROOT_R = 210, 38, 190, 64, 52
MAX_DOES = 52  # characters that fit in a card


def text(x, y, value, size=14, color=INK, weight=400, anchor="start", mono=False) -> str:
    family = "ui-monospace, 'DejaVu Sans Mono', Consolas, monospace" if mono else "'DejaVu Sans', Verdana, sans-serif"
    return (f'<text x="{x:g}" y="{y:g}" font-size="{size}" fill="{color}" font-weight="{weight}" '
            f'text-anchor="{anchor}" font-family="{family}">{escape(value)}</text>')


def box(x, y, w, h, fill, stroke, radius=8) -> str:
    return (f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="{radius}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>')


def link(x1, y1, x2, y2) -> str:
    middle = (x1 + x2) / 2
    return (f'<path d="M{x1:g} {y1:g} C{middle:g} {y1:g} {middle:g} {y2:g} {x2:g} {y2:g}" '
            f'fill="none" stroke="{LINE}" stroke-width="2"/>')


def height(area) -> int:
    cards = sum(len(group["commands"]) for group in area["groups"])
    return cards * (CARD_H + CARD_GAP) + (len(area["groups"]) - 1) * GROUP_GAP - CARD_GAP * len(area["groups"])


def draw_area(area, side: int, top: float, center: float, root: float) -> tuple[list[str], list[str]]:
    """Lines and boxes of one area; ``side`` is -1 (left) or 1 (right) of the root, at height ``root``."""

    def left(offset, width):  # x of a box that starts ``offset`` away from the center
        return WIDTH / 2 + offset if side > 0 else WIDTH / 2 - offset - width

    lines, boxes = [], []
    area_at, group_at, card_at = 95, 330, 575
    lines.append(link(WIDTH / 2, root, WIDTH / 2 + side * area_at, center))
    x = left(area_at, AREA_W)
    boxes += [box(x, center - AREA_H / 2, AREA_W, AREA_H, INK, INK, 12),
              text(x + AREA_W / 2, center - 4, area["name"], 17, "#ffffff", 700, "middle"),
              text(x + AREA_W / 2, center + 16, area["about"], 10.5, "#dde3e9", 400, "middle")]
    y = top
    for group in area["groups"]:
        size = len(group["commands"]) * (CARD_H + CARD_GAP) - CARD_GAP
        middle, x = y + size / 2, left(group_at, GROUP_W)
        lines.append(link(WIDTH / 2 + side * (area_at + AREA_W), center, WIDTH / 2 + side * group_at, middle))
        boxes += [box(x, middle - GROUP_H / 2, GROUP_W, GROUP_H, "#eef2f6", "#8b98a5", 19),
                  text(x + GROUP_W / 2, middle + 5, group["name"], 14, INK, 700, "middle")]
        for item in group["commands"]:
            if len(item["does"]) > MAX_DOES:
                raise ValueError(f"text too long for the image: {item['does']!r}")
            label, color = EFFECTS[item["effect"]]
            x = left(card_at, CARD_W)
            lines.append(link(WIDTH / 2 + side * (group_at + GROUP_W), middle, WIDTH / 2 + side * card_at, y + CARD_H / 2))
            boxes += [box(x, y, CARD_W, CARD_H, "#ffffff", color),
                      text(x + 12, y + 19, f"mdb {item['command']}", 14, color, 700, mono=True),
                      text(x + CARD_W - 12, y + 18, label, 10.5, color, 400, "end"),
                      text(x + 12, y + 37, item["does"], 12.5)]
            y += CARD_H + CARD_GAP
        y += GROUP_GAP - CARD_GAP
    return lines, boxes


def render(data) -> str:
    files, server = data["areas"]
    tall = max(height(files), height(server))
    center = TOP + tall / 2
    lines, boxes = [], []
    for area, side in ((files, -1), (server, 1)):
        top = TOP if side < 0 else TOP + 10
        more = draw_area(area, side, top, center if side < 0 else TOP + 10 + height(server) / 2, center)
        lines += more[0]
        boxes += more[1]
    boxes += [f'<circle cx="{WIDTH / 2:g}" cy="{center:g}" r="{ROOT_R}" fill="{INK}"/>',
              text(WIDTH / 2, center + 9, data["title"], 27, "#ffffff", 700, "middle", mono=True)]

    head = [text(30, 48, "The mdb command line", 27, INK, 700), text(30, 76, data["subtitle"], 15, MUTED)]
    x = WIDTH / 2 + 330
    for label, color in EFFECTS.values():
        head += [box(x, 34, 16, 16, "#ffffff", color, 4), text(x + 24, 47, label, 13, color, 700)]
        x += 50 + 9.2 * len(label)

    notes, y = [], TOP + 10 + height(server) + 62
    column = WIDTH / 2 + 330
    notes.append(text(column, y, "Good to know", 17, INK, 700))
    y += 28
    for concept in data["concepts"]:
        for number, line in enumerate(textwrap.wrap(concept, 78)):
            notes.append(text(column if number == 0 else column + 14, y, ("• " if number == 0 else "") + line, 13, INK))
            y += 20
        y += 6
    bottom = max(TOP + tall, y) + 40
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {bottom:g}" width="{WIDTH}" height="{bottom:g}">',
        "<title>Mind map of the mdb command line</title>",
        "<!-- Generated from cli-map.yaml by render.py. Do not edit. -->",
        f'<rect width="{WIDTH}" height="{bottom:g}" fill="#ffffff"/>',
        *lines, *boxes, *head, *notes, "</svg>", "",
    ])


if __name__ == "__main__":
    IMAGE.write_text(render(yaml.safe_load(SOURCE.read_text(encoding="utf-8"))), encoding="utf-8")
    print(f"written: {IMAGE}")
