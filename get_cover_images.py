from pathlib import Path
from tkinter import image_names

def get_cover_images():
    
    manga_dir = Path.cwd() / 'manga'

    folders = [p for p in manga_dir.rglob('*') if p.is_dir()]
    
    image_exts = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"}
    
    image_names = []

    for folder in folders:
        for item in folder.iterdir():
            if item.is_file() and item.suffix.lower() in image_exts:
                image_names.append(item)
                break  # stop after first image in this folder           

    return image_names