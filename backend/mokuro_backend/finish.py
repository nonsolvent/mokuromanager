"""Writes a volume's .mokuro and .html from finished _ocr pages, without torch.

mokuro's own code does the writing. Importing it normally pulls in torch through
the package's __init__ and the OCR module, so those two are replaced by stand-ins.
Run as its own process: `python -m mokuro_backend.finish <volume folder>`.
"""
from __future__ import annotations

import sys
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


def main() -> None:
    import_mokuro_without_torch()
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
