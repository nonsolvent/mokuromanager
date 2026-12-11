"""Writes a volume's .mokuro and .html from finished _ocr pages, without torch.
With --html, writes only the .html, from an existing .mokuro.

mokuro's own code does the writing. Importing it normally pulls in torch through
the package's __init__ and the OCR module, so those two are replaced by stand-ins.
Run as its own process: `python -m mokuro_backend.finish [--html] <volume folder>`.
"""
from __future__ import annotations

import sys
import tempfile
from importlib.util import find_spec, module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType


def import_mokuro_without_torch() -> None:
    folder = Path(find_spec("mokuro").origin).parent
    package = ModuleType("mokuro")
    package.__path__ = [str(folder)]
    sys.modules["mokuro"] = package
    spec = spec_from_file_location("mokuro._version", folder / "_version.py")
    version = module_from_spec(spec)
    spec.loader.exec_module(version)
    package.__version__ = version.__version__
    ocr = ModuleType("mokuro.manga_page_ocr")
    ocr.MangaPageOcr = None
    sys.modules["mokuro.manga_page_ocr"] = ocr


def write_html(folder: Path) -> None:
    from mokuro.legacy.overlay_generator import generate_legacy_html
    from mokuro.utils import dump_json
    from mokuro.volume import Volume, VolumeCollection

    collection = VolumeCollection()
    collection.add_path_in(folder)
    volume = next(iter(collection))
    pages = {Path(page["img_path"]).with_suffix(""): page for page in volume.mokuro_data["pages"]}
    # mokuro builds the page from its _ocr files, which an imported volume doesn't have.
    with tempfile.TemporaryDirectory() as cache:
        Volume.path_ocr_cache = Path(cache)
        for key, image in volume.get_img_paths().items():
            if key not in pages:
                sys.exit(f"{volume.path_mokuro.name} has no text for {image}")
            target = (Path(cache) / image).with_suffix(".json")
            target.parent.mkdir(parents=True, exist_ok=True)
            dump_json({k: v for k, v in pages[key].items() if k != "img_path"}, target)
        generate_legacy_html(volume, as_one_file=True)


def main() -> None:
    import_mokuro_without_torch()
    if sys.argv[1] == "--html":
        write_html(Path(sys.argv[2]))
        return
    from mokuro.legacy.overlay_generator import generate_legacy_html
    from mokuro.mokuro_generator import MokuroGenerator
    from mokuro.volume import VolumeCollection

    collection = VolumeCollection()
    collection.add_path_in(Path(sys.argv[1]))
    for title in collection.titles.values():
        title.set_uuid()
    volume = next(iter(collection))
    MokuroGenerator.generate_mokuro_file(volume)
    generate_legacy_html(volume, as_one_file=True)


if __name__ == "__main__":
    main()
