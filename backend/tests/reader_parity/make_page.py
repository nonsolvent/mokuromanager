"""A generated page with what broke before: big sound effects and a tilted column."""
import sys
from PIL import Image, ImageDraw, ImageFont

FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"


def column(text, size):
    """A vertical column on its own transparent image."""
    font = ImageFont.truetype(FONT, size, index=0)
    im = Image.new("L", (int(size * 1.3), int(size * 1.08 * len(text) + size * 0.4)), 0)
    d = ImageDraw.Draw(im)
    for i, ch in enumerate(text):
        d.text((size * 0.15, size * 0.2 + i * size * 1.08), ch, font=font, fill=255)
    return im


def paste(page, mask, x, y, angle=0):
    if angle:
        mask = mask.rotate(angle, expand=True, resample=Image.BICUBIC)
    page.paste(Image.new("RGB", mask.size, "black"), (x, y), mask)


page = Image.new("RGB", (1000, 1420), "white")
# Dialogue: three columns, 30 px.
for i, text in enumerate(["今日はとても", "いい天気だね", "散歩しよう"]):
    paste(page, column(text, 30), 820 - i * 44, 80)
# Big sound effects: 90 px and 130 px.
paste(page, column("ドドド", 90), 520, 60)
paste(page, column("バン", 130), 120, 100)
# A tilted column, 32 px, leaning 9 degrees.
paste(page, column("傾いた文字です", 32), 700, 700, angle=9)
# Horizontal line, 28 px.
font = ImageFont.truetype(FONT, 28, index=0)
ImageDraw.Draw(page).text((120, 1250), "横書きのテキストです", font=font, fill="black")
page.save(sys.argv[1])
