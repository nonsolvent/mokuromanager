"""Faster OCR built on the unmodified mokuro package.

Detection, cropping, and output format are mokuro's own. The one change is that
all text crops on a page go through manga-ocr in batches instead of one by one.
This module imports torch, so only the worker process may import it.
"""
from __future__ import annotations

from json import JSONDecodeError
from typing import Callable

import cv2
import torch
from manga_ocr.ocr import post_process
from mokuro import MokuroGenerator, __version__
from mokuro.manga_page_ocr import InvalidImage, MangaPageOcr
from mokuro.utils import dump_json, imread, load_json
from mokuro.volume import Volume
from PIL import Image

MAX_LENGTH = 300  # manga_ocr.MangaOcr.__call__ uses the same limit
CPU_BATCH_SIZE = 8
CUDA_BATCH_SIZE = 16


def default_batch_size() -> int:
    return CUDA_BATCH_SIZE if torch.cuda.is_available() else CPU_BATCH_SIZE


class BatchedPageOcr(MangaPageOcr):
    def __init__(self, *args, batch_size: int | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.batch_size = batch_size or default_batch_size()

    def recognize(self, crops: list[Image.Image]) -> list[str]:
        # Decoding runs until the longest text in a batch ends, so similar widths
        # are grouped to avoid short crops waiting on long ones.
        order = sorted(range(len(crops)), key=lambda i: crops[i].width)
        texts = [""] * len(crops)
        mocr = self.mocr
        for start in range(0, len(order), self.batch_size):
            indices = order[start : start + self.batch_size]
            pixels = torch.stack([mocr._preprocess(crops[i].convert("L").convert("RGB")) for i in indices])
            output = mocr.model.generate(pixels.to(mocr.model.device), max_length=MAX_LENGTH).cpu()
            for i, text in zip(indices, mocr.tokenizer.batch_decode(output, skip_special_tokens=True)):
                texts[i] = post_process(text)
        return texts

    def __call__(self, img_path):
        img = imread(img_path)
        if img is None:
            raise InvalidImage()
        H, W, *_ = img.shape
        result = {"version": __version__, "img_width": W, "img_height": H, "blocks": []}

        if self.disable_ocr:
            return result

        _, mask_refined, blk_list = self.text_detector(img, refine_mode=1, keep_undetected_mask=True)

        crops: list[Image.Image] = []
        line_slots: list[list[int]] = []
        for blk in blk_list:
            result_blk = {
                "box": list(blk.xyxy),
                "vertical": blk.vertical,
                "font_size": blk.font_size,
                "lines_coords": [],
                "lines": [],
            }
            max_ratio = self.max_ratio_vert if blk.vertical else self.max_ratio_hor

            for line_idx, line in enumerate(blk.lines_array()):
                line_crops, _ = self.split_into_chunks(
                    img,
                    mask_refined,
                    blk,
                    line_idx,
                    textheight=self.text_height,
                    max_ratio=max_ratio,
                    anchor_window=self.anchor_window,
                )
                slots = []
                for line_crop in line_crops:
                    if blk.vertical:
                        line_crop = cv2.rotate(line_crop, cv2.ROTATE_90_CLOCKWISE)
                    slots.append(len(crops))
                    crops.append(Image.fromarray(line_crop))
                line_slots.append(slots)
                result_blk["lines_coords"].append(line.tolist())
                result_blk["lines"].append("")
            result["blocks"].append(result_blk)

        texts = self.recognize(crops)

        slots_iter = iter(line_slots)
        for result_blk in result["blocks"]:
            for line_idx in range(len(result_blk["lines"])):
                result_blk["lines"][line_idx] = "".join(texts[i] for i in next(slots_iter))
        return result


class ProgressGenerator(MokuroGenerator):
    """MokuroGenerator with batched OCR and a per-page progress callback."""

    def __init__(self, on_status: Callable[[str], None], on_page: Callable[[int, int], None], **kwargs):
        super().__init__(**kwargs)
        self.on_status = on_status
        self.on_page = on_page

    def init_models(self):
        if self.mpocr is None:
            self.on_status("loading")
            self.mpocr = BatchedPageOcr(
                self.pretrained_model_name_or_path,
                force_cpu=self.force_cpu,
                disable_ocr=self.disable_ocr,
                **self.kwargs,
            )
            self.on_status("running")

    def process_volume(self, volume: Volume, ignore_errors=False, no_cache=False):
        volume.path_ocr_cache.mkdir(parents=True, exist_ok=True)

        if volume.mokuro_data is not None:
            for page in volume.mokuro_data["pages"]:
                json_path = (volume.path_ocr_cache / page["img_path"]).with_suffix(".json")
                if json_path.is_file():
                    continue
                json_path.parent.mkdir(parents=True, exist_ok=True)
                page = page.copy()
                page.pop("img_path")
                dump_json(page, json_path)

        img_paths = list(volume.get_img_paths().values())
        if self.mpocr is not None:
            self.on_status("running")
        self.on_page(0, len(img_paths))

        for done, img_path_rel in enumerate(img_paths, start=1):
            json_path = (volume.path_ocr_cache / img_path_rel).with_suffix(".json")
            try:
                load_json(json_path)
                already_processed = True
            except (FileNotFoundError, JSONDecodeError, UnicodeDecodeError):
                already_processed = False

            if no_cache or not already_processed:
                self.init_models()
                try:
                    result = self.mpocr(volume.path_in / img_path_rel)
                except InvalidImage as e:
                    raise InvalidImage(f"{img_path_rel}: {e}") from e
                json_path.parent.mkdir(parents=True, exist_ok=True)
                dump_json(result, json_path)
            self.on_page(done, len(img_paths))

        self.generate_mokuro_file(volume, ignore_errors=ignore_errors)
