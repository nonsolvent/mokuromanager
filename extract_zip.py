

import zipfile


def extract_zip(zip_list, temp_dir):
    for file in zip_list:
        with zipfile.ZipFile(file, 'r') as zip_ref:
                    mangavolumename = file.stem
                    extract_path = temp_dir / mangavolumename
                    try:
                        extract_path.mkdir(exist_ok=True)
                        zip_ref.extractall(extract_path)
                    except Exception as e:
                        print(f"An error occurred: {e}")