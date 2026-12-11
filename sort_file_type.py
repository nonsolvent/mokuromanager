def sort_file_type(list_of_files, dir_list=None, rar_list=None, zip_list=None, single_volume_dir_list=None, depth=0):
    if dir_list is None:
        dir_list = []
    if rar_list is None:
        rar_list = []
    if zip_list is None:
        zip_list = []
    if single_volume_dir_list is None:
        single_volume_dir_list = []

    for file in list_of_files:
        if file.is_dir():
            if depth == 0:
                single_volume_dir_list.append(file)
            else:
                dir_list.append(file)
            sort_file_type([f for f in file.iterdir()], dir_list, rar_list, zip_list, single_volume_dir_list, depth+1)

        elif file.suffix.lower() == '.rar':
            rar_list.append(file)
        elif file.suffix.lower() == '.zip':
            zip_list.append(file)


    return dir_list, rar_list, zip_list, single_volume_dir_list


#note: depth is immutable so it's working as intended. Had it been it a list, depth would increment erroneusly. 