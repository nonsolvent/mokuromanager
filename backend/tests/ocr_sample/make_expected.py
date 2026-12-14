"""Writes expected.json with the mokuro fork's own pipeline (CPT-flex) on the CPU. Run with mokurovenv."""
import json
import shutil
import tempfile
from pathlib import Path

from mokuro import MokuroGenerator
from mokuro.volume import VolumeCollection

HERE = Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as folder:
    volume = Path(folder) / "Sample" / "巻 1"
    shutil.copytree(HERE / "pages", volume)
    collection = VolumeCollection()
    collection.add_path_in(volume)
    for title in collection.titles.values():
        title.set_uuid()
    MokuroGenerator(force_cpu=True, num_workers=0).process_volume(next(iter(collection)))
    pages = json.loads(volume.with_name(volume.name + ".mokuro").read_text(encoding="utf-8"))["pages"]
(HERE / "expected.json").write_text(json.dumps(pages, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
