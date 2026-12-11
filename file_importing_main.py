#import mokuro
from pathlib import Path
import shutil
import rarfile
import zipfile
import os
import uuid


from extract_rar import extract_rar
from extract_zip import extract_zip
from move_files import move_files
from sort_file_type import sort_file_type
from group_noparent_files import group_noparent_files

def file_importing_main(dropped_files):

    current_dir = Path.cwd()
    manga_dir = current_dir / 'manga'
    manga_dir.mkdir(exist_ok=True)
    temp_dir = current_dir / 'temp'
    temp_dir.mkdir(exist_ok=True)


    group_noparent_files(dropped_files, manga_dir)

    dir_list, rar_list, zip_list, single_volume_dir_list = sort_file_type(dropped_files)

    extract_rar(rar_list, temp_dir)
    extract_zip(zip_list, temp_dir)

    dir_list_temp, rar_list_temp, zip_list_temp, single_volume_dir_list_temp = sort_file_type([f for f in temp_dir.iterdir()])




    move_files(dir_list, dir_list_temp, single_volume_dir_list, single_volume_dir_list_temp, manga_dir)



