"""The Legacy engine: the mokuro fork (GolyBidoof's faster rewrite, reading with manga-ocr-base-CPT-flex).

Detection, cropping, batching, the page pipeline and the output format are the fork's own. This only adds what the
app needs around it: a status and a per-page progress callback. Pages are cached in `_ocr_cpt/` and stamped with the
model; only pages of the same model revision are resumed (`mokuro.stamp`).
This module imports torch, so only the worker process may import it.
"""
from __future__ import annotations

from json import JSONDecodeError
from typing import Callable

from mokuro import MokuroGenerator
from mokuro.mokuro_generator import process_pages
from mokuro.stamp import is_current
from mokuro.utils import dump_json, load_json
from mokuro.volume import Volume


class ProgressGenerator(MokuroGenerator):
    """MokuroGenerator with a per-page progress callback instead of a progress bar."""

    def __init__(self, on_status: Callable[[str], None], on_page: Callable[[int, int], None], **kwargs):
        super().__init__(**kwargs)
        self.on_status = on_status
        self.on_page = on_page

    def init_models(self):
        if self.mpocr is None and self.shard_pool is None:
            self.on_status("loading")
        super().init_models()
        self.on_status("running")

    def process_volume(self, volume: Volume, ignore_errors=False, no_cache=False):
        volume.path_ocr_cache.mkdir(parents=True, exist_ok=True)

        if volume.mokuro_data is not None:
            for page in volume.mokuro_data["pages"]:
                json_path = volume.get_ocr_path(page["img_path"])
                if json_path.is_file():
                    continue
                json_path.parent.mkdir(parents=True, exist_ok=True)
                page = page.copy()
                page.pop("img_path")
                dump_json(page, json_path)

        img_paths = list(volume.get_img_paths().items())
        to_process = []
        for key, img_path_rel in img_paths:
            try:
                if not no_cache and is_current(load_json(volume.get_ocr_path(img_path_rel))):
                    continue
            except (FileNotFoundError, JSONDecodeError, UnicodeDecodeError):
                pass
            to_process.append((key, img_path_rel))

        done = [len(img_paths) - len(to_process)]
        total = len(img_paths)
        self.on_page(done[0], total)

        def page_done(count=1):
            done[0] += count
            self.on_page(done[0], total)

        if to_process:
            self.init_models()
            try:
                if self.shard_pool is not None:
                    self.shard_pool.run(
                        volume.path_in, volume.path_ocr_cache, to_process, self.cpu_chunk_pages, ignore_errors,
                        on_done=page_done,
                    )
                else:
                    process_pages(
                        self.mpocr, self.pool, volume.path_in, volume.path_ocr_cache, to_process,
                        self.ocr_batch_size, self.mpocr.generation_args(), ignore_errors=ignore_errors,
                        max_inflight=self.max_inflight, on_page_done=page_done,
                    )
            except BaseException:
                # In-flight worker results would leak into the next volume; init_models() rebuilds the pools.
                self.close()
                raise

        self.generate_mokuro_file(volume, ignore_errors=ignore_errors)
