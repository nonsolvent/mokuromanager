import shutil
import uuid
from pathlib import Path



def group_noparent_files(filelist, manga_dir):

    filelist = [f for f in filelist if not (f.is_dir() or f.suffix.lower() in ('.rar', '.zip'))]

    if not filelist:
        return
    
    mangavolumename = "unnamed_volume_" + uuid.uuid4().hex[:8]
    dest_path = manga_dir / mangavolumename

    if dest_path.exists():
         try:
             shutil.rmtree(dest_path)
         except Exception as e:
            print(f"Failed to delete existing folder {dest_path}: {e}")
            return
    
    try:
        dest_path.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        print(f"Failed to create folder {dest_path}: {e}")
        return
    
    for file in filelist:
            

        try:
            shutil.copy2(file, dest_path / file.name)
        except Exception as e:
            print(f"An error occurred: {e}")