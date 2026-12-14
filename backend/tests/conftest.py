import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest


@pytest.fixture(autouse=True)
def page_store(tmp_path):
    """Finished OCR pages are kept outside the library (pages.py). Tests use tmp_path/manga as theirs."""
    from mokuro_backend import pages

    pages.configure(tmp_path / "data", tmp_path / "manga")
    yield pages
    pages.configure(tmp_path / "data", None)
