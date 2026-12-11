import rarfile

def extract_rar(rar_list, temp_dir):
    for file in rar_list:
        with rarfile.RarFile(file, 'r') as rar_ref:
                    mangavolumename = file.stem
                    extract_path = temp_dir / mangavolumename
                    try:
                        extract_path.mkdir(exist_ok=True)
                        rar_ref.extractall(extract_path)
                    except Exception as e:
                        print(f"An error occurred: {e}")