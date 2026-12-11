import shutil
from pathlib import Path


def move_files(dir_list, dir_list_temp, single_volume, single_volume_temp, manga_dir):

    all_dirs = [(d, True, True) for d in single_volume_temp] + \
           [(d, False, True) for d in dir_list_temp] + \
           [(d, True, False) for d in single_volume] + \
           [(d, False, False) for d in dir_list]

    for my_dir, is_shallow, is_temp in all_dirs:
        if is_shallow:
            dest_path = manga_dir / my_dir.name
        else:
            dest_path = manga_dir / my_dir.parent.name / my_dir.name
    
        if dest_path.exists():
            try:
                shutil.rmtree(dest_path)
            except Exception as e:
                print(f"Failed to delete existing folder {dest_path}: {e}")
                continue  # skip this folder if deletion fails
        try:
            dest_path.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            print(f"Failed to create folder {dest_path}: {e}")
            continue
        
        for file in my_dir.iterdir():
            if file.is_file():
                try:
                    if is_temp:
                        shutil.move(file, dest_path / file.name)
                    else:
                        shutil.copy2(file, dest_path / file.name)
                except Exception as e:
                    print(f"An error occurred: {e}")
