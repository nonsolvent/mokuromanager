"""Makes a video from the walkthrough's pictures, each shown for as long as it really lasted.

Usage: make_video.py <folder with timeline.json> <output.mp4>. A square changes between cyan, magenta and
black with every picture, so that changes are easy to notice. Needs ffmpeg.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

COLORS = ("#00ffff", "#ff00ff", "#000000")
LAST_SECONDS = 3

folder, output = Path(sys.argv[1]), Path(sys.argv[2])
timeline = json.loads((folder / "timeline.json").read_text(encoding="utf-8"))
with tempfile.TemporaryDirectory(dir=output.parent) as temp:
    lines = []
    for number, entry in enumerate(timeline):
        image = Image.open(folder / entry["file"]).convert("RGB")
        width, height = image.size
        side = height // 12
        edge = side // 8
        # The bottom right corner: the app is at the top left and the Dock in the middle.
        box = (width - side - edge, height - side - edge, width - edge, height - edge)
        ImageDraw.Draw(image).rectangle(box, fill=COLORS[number % 3], outline="white", width=max(2, side // 25))
        image = image.crop((0, 0, width - width % 2, height - height % 2))
        image.save(Path(temp) / f"{number:04}.png", compress_level=1)
        following = timeline[number + 1]["time"] if number + 1 < len(timeline) else entry["time"] + LAST_SECONDS
        lines += [f"file '{number:04}.png'", f"duration {following - entry['time']:.3f}"]
    lines.append(f"file '{len(timeline) - 1:04}.png'")
    listing = Path(temp) / "list.txt"
    listing.write_text("\n".join(lines))
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-i", str(listing), "-vf", "fps=10,format=yuv420p",
        "-t", f"{timeline[-1]['time'] - timeline[0]['time'] + LAST_SECONDS:.3f}",
        "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-tune", "stillimage", "-movflags", "+faststart", str(output),
    ], check=True)
