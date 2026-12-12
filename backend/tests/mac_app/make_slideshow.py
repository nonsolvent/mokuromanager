"""Copies the walkthrough's pictures to a folder for a picture viewer, numbered in order.

Usage: make_slideshow.py <folder with timeline.json> <new folder>. A square in the bottom right corner changes
between cyan, magenta and black with every picture and shows the current and total number. A red circle marks
the place of the click that follows, and an arrow a drag.
"""
import json
import math
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

COLORS = (("#00ffff", "black"), ("#ff00ff", "white"), ("#000000", "white"))

RED = "#ff0000"


def mark_click(draw: ImageDraw.ImageDraw, entry: dict, width: int) -> None:
    scale = width / entry["screen"][0]
    x, y = (v * scale for v in entry["click"])
    radius, line = 24 * scale, round(4 * scale)
    if entry["drag_end"]:
        end_x, end_y = (v * scale for v in entry["drag_end"])
        angle = math.atan2(end_y - y, end_x - x)
        draw.line((x + radius * math.cos(angle), y + radius * math.sin(angle), end_x, end_y), fill=RED, width=line)
        wings = [(end_x - 20 * scale * math.cos(angle + turn), end_y - 20 * scale * math.sin(angle + turn)) for turn in (0.45, -0.45)]
        draw.polygon([(end_x, end_y), *wings], fill=RED)
    # White outside, so that the circle also shows on the app's red buttons.
    draw.circle((x, y), radius + line / 2, outline="white", width=round(line * 2))
    draw.circle((x, y), radius, outline=RED, width=line)


source, target = Path(sys.argv[1]), Path(sys.argv[2])
timeline = json.loads((source / "timeline.json").read_text(encoding="utf-8"))
target.mkdir(parents=True)
for number, entry in enumerate(timeline, 1):
    image = Image.open(source / entry["file"]).convert("RGB")
    width, height = image.size
    side = height // 11
    # The bottom right corner: the app is at the top left and the Dock in the middle.
    left, top = width - side - 4, height - side - 4
    color, ink = COLORS[(number - 1) % 3]
    draw = ImageDraw.Draw(image)
    if entry.get("click"):
        mark_click(draw, entry, width)
    draw.rectangle((left, top, left + side, top + side), fill=color, outline="white", width=2)
    text = f"{number}/{len(timeline)}"
    size = side
    while draw.textlength(text, font=ImageFont.load_default(size)) > side - 10:
        size -= 1
    draw.text((left + side / 2, top + side / 2), text, fill=ink, font=ImageFont.load_default(size), anchor="mm")
    title = re.sub(r"[^\w .,'-]", "", f"{entry['title']} - {entry['caption']}" if entry.get("click") else entry["title"])
    image.save(target / f"{number:03} - step {entry['step']:02} - {title}.png")
print(len(timeline), "pictures in", target)
