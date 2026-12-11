from mokuro_runner import mokuro_runner
import tkinter as tk
from tkinterdnd2 import TkinterDnD, DND_FILES
from tkinter import ttk
from pathlib import Path
import threading
from file_importing_main import file_importing_main
from tkinter import filedialog
import tkinter.font as tkfont
from PIL import Image, ImageTk
from get_cover_images import get_cover_images
import threading

import webbrowser  # at the top if not already imported


mokuro_running = False

def show_info(folder: Path | None):
    if folder is None:
        return

    info_win = tk.Toplevel(root)
    info_win.title("Info")
    info_win.geometry("300x100")
    info_win.resizable(False, False)

    manga_label = tk.Label(info_win, text=f"Manga: {folder.parent.name}")
    manga_label.pack(pady=(15, 5))

    volume_label = tk.Label(info_win, text=f"Volume: {folder.name}")
    volume_label.pack(pady=(0, 15))

def open_html(folder: Path | None):
    if folder is None:
        return
    html_file = folder.parent / f"{folder.name}.html"
    if html_file.exists():
        webbrowser.open(html_file.as_uri())


import zipfile
from tkinter import filedialog

def export_zip():
    if current_cover_folder is None:
        return

    folder = current_cover_folder
    mokuro_file = folder.parent / f"{folder.name}.mokuro"

    if not mokuro_file.exists():
        return  # safety check

    # Ask user where to save
    save_path = filedialog.asksaveasfilename(
        defaultextension=".zip",
        filetypes=[("ZIP files", "*.zip")],
        initialfile=f"{folder.name}.zip"
    )
    if not save_path:
        return  # user cancelled

    # Create ZIP
    with zipfile.ZipFile(save_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        # Add all files in the folder
        for file in folder.rglob("*"):
            zf.write(file, arcname=file.relative_to(folder.parent))

        # Add the .mokuro file alongside
        zf.write(mokuro_file, arcname=mokuro_file.name)


# ----------------------------
# Data
# ----------------------------
dropped_items: list[Path] = []
cover_images = []   # keeps PhotoImage references alive
current_cover_folder: Path | None = None

# ----------------------------
# Drag & Drop logic
# ----------------------------
def drop(event):
    items = root.tk.splitlist(event.data)

    for item in items:
        path = Path(item)
        if path not in dropped_items:
            dropped_items.append(path)

    if dropped_items:
        hide_hint()
        show_listbox()


## functions for choosing files button 

# functions for picking files
def choose_files(event=None):
    paths = filedialog.askopenfilenames()
    for p in paths:
        path = Path(p)
        if path not in dropped_items:
            dropped_items.append(path)
    if paths:
        hide_hint()
        show_listbox()

def choose_folders(event=None):
    path = filedialog.askdirectory()
    if path:
        p = Path(path)
        if p not in dropped_items:
            dropped_items.append(p)
        hide_hint()
        show_listbox()

# ----------------------------
# UI show / hide
# ----------------------------
def show_listbox():
    if not bottom_frame.winfo_ismapped():
        bottom_frame.pack(side="bottom", fill="both")

    listbox.delete(0, tk.END)
    for p in dropped_items:
        listbox.insert(tk.END, str(p))

    button_frame.pack(side="bottom", pady=6)

def render_bookshelf():
    # clear old items
    for widget in bookshelf_frame.winfo_children():
        widget.destroy()
    cover_images.clear()

    paths = get_cover_images()  #

    for img_path in paths:
        try:
            img = Image.open(img_path)
            scale = root.tk.call("tk", "scaling")
            img.thumbnail((int(120 * scale), int(160 * scale)))
            photo = ImageTk.PhotoImage(img)
            cover_images.append(photo)

            lbl = tk.Label(
                bookshelf_frame,
                image=photo,
                cursor="hand2",
                relief="flat"
            )
            lbl.pack(side="left", padx=6)

            # click opens menu
            def on_cover_click(event, img_path=img_path):
                global current_cover_folder
                folder = img_path.parent
                current_cover_folder = folder

                mokuro_file = folder.parent / f"{folder.name}.mokuro"
                html_file = folder.parent / f"{folder.name}.html"

                # Export ZIP
                if mokuro_file.exists():
                    cover_menu.entryconfig(export_zip_index, state="normal")
                else:
                    cover_menu.entryconfig(export_zip_index, state="disabled")

                # Open HTML
                if html_file.exists():
                    cover_menu.entryconfig(open_html_index, state="normal")
                else:
                    cover_menu.entryconfig(open_html_index, state="disabled")

                # Generate Mokuro
                if mokuro_running or mokuro_file.exists():
                    cover_menu.entryconfig(generate_mokuro_index, state="disabled")
                else:
                    cover_menu.entryconfig(generate_mokuro_index, state="normal")

                # Bind command for this folder
                cover_menu.entryconfig(generate_mokuro_index, command=lambda f=folder: run_mokuro(f))

                cover_menu.tk_popup(event.x_root, event.y_root)

            lbl.bind("<Button-1>", on_cover_click)

        except Exception as e:
            print(f"Failed to load {img_path}: {e}")

def hide_hint():
    if hint.winfo_ismapped():
        hint.pack_forget()

def show_hint():
    if not hint.winfo_ismapped():
        hint.pack(side="bottom", fill="x", padx=0, pady=15)


def process_and_hide():
    bottom_frame.pack_forget()
    start_loading()

    thread = threading.Thread(
        target=run_import,
        args=(dropped_items,),
        daemon=True
    )
    thread.start()



def clear_list():
    dropped_items.clear()
    listbox.delete(0, tk.END)
    bottom_frame.pack_forget()
    show_hint()
# ----------------------------
# Background work
# ----------------------------
def run_import(paths):
    file_importing_main(paths)
    root.after(0, stop_loading)
    root.after(0, render_bookshelf)


def run_mokuro(folder: Path):
    global mokuro_running
    if folder is None:
        return

    mokuro_file = folder.parent / f"{folder.name}.mokuro"

    # Safety: do not run if already exists
    if mokuro_file.exists() or mokuro_running:
        return

    mokuro_running = True
    start_loading()

    # Disable menu globally while running
    cover_menu.entryconfig(generate_mokuro_index, state="disabled")

    def worker():
        global mokuro_running
        try:
            mokuro_runner(folder)
        finally:
            mokuro_running = False
            # After done, re-check if Mokuro file exists
            def update_menu():
                if mokuro_file.exists():
                    cover_menu.entryconfig(generate_mokuro_index, state="disabled")
                else:
                    cover_menu.entryconfig(generate_mokuro_index, state="normal")
                stop_loading()

            root.after(0, update_menu)

    threading.Thread(target=worker, daemon=True).start()
# ----------------------------
# Loading animation
# ----------------------------
def start_loading():
    global spinner_running, spinner_index
    spinner_running = True
    spinner_index = 0
    loading_frame.place(relx=0.5, rely=0.5, anchor="center")
    animate_spinner()

def animate_spinner():
    if not spinner_running:
        return

    global spinner_index
    spinner_label.config(text=spinner_frames[spinner_index])
    spinner_index = (spinner_index + 1) % len(spinner_frames)

    root.after(100, animate_spinner)

def stop_loading():
    global spinner_running
    spinner_running = False
    loading_frame.place_forget()

# ----------------------------
# Window setup
# ----------------------------
root = TkinterDnD.Tk()
root.title("mokuro manager by tsuyushirazu")
root.geometry("600x400")

root.drop_target_register(DND_FILES)
root.dnd_bind('<<Drop>>', drop)
# ----------------------------
# Cover context menu
# ----------------------------
cover_menu = tk.Menu(root, tearoff=0)

# Add Generate Mokuro menu item and store its index
cover_menu.add_command(
    label="Generate mokuro",
    command=lambda: run_mokuro(current_cover_folder)
)
generate_mokuro_index = cover_menu.index("end")  # store the index for disabling


cover_menu.add_separator()
cover_menu.add_command(label="Read", command=lambda: open_html(current_cover_folder))
open_html_index = cover_menu.index("end")
cover_menu.add_command(label="Export ZIP", command=export_zip)
export_zip_index = cover_menu.index("end")
cover_menu.add_command(
    label="Info",
    command=lambda f=None: show_info(current_cover_folder)
)

# ----------------------------
# Top area
# ----------------------------
top_frame = tk.Frame(root)
top_frame.pack(side="top", fill="both", expand=True)


# ----------------------------
# Bookshelf (horizontal scroll)
# ----------------------------
bookshelf_container = tk.Frame(top_frame)
bookshelf_container.pack(side="top", fill="x", padx=10, pady=10)

scale = root.tk.call("tk", "scaling")
bookshelf_canvas = tk.Canvas(
    bookshelf_container,
    height=int(160 * scale) + 20
)
bookshelf_canvas.pack(side="top", fill="x", expand=True)

bookshelf_scroll = tk.Scrollbar(
    bookshelf_container,
    orient="horizontal",
    command=bookshelf_canvas.xview
)
bookshelf_scroll.pack(side="bottom", fill="x")

bookshelf_canvas.configure(xscrollcommand=bookshelf_scroll.set)

bookshelf_frame = tk.Frame(bookshelf_canvas)
bookshelf_canvas.create_window((0, 0), window=bookshelf_frame, anchor="nw")

bookshelf_frame.bind(
    "<Configure>",
    lambda e: bookshelf_canvas.configure(
        scrollregion=bookshelf_canvas.bbox("all")
    )
)

default_font = tk.font.nametofont("TkDefaultFont")

hint = tk.Text(
    top_frame,
    height=1,
    borderwidth=0,
    highlightthickness=0,
    wrap="none",
    cursor="arrow",
    bg=top_frame.cget("bg"),
    font=default_font
)
hint.pack(side="bottom", fill="x", padx=15, pady=15)
hint.configure(padx=0)

hint.insert("end", "Drag files or folders / ")
hint.insert("end", "pick files", "choose_files")
hint.insert("end", " / ")
hint.insert("end", "pick folders", "choose_folders")

hint.configure(state="disabled")
####
system_highlight = root.option_get("highlightColor", ".")

hint.tag_config(
    "choose_files",
    foreground=system_highlight,
    underline=True
)

hint.tag_config(
    "choose_folders",
    foreground=system_highlight,
    underline=True
)

hint.tag_bind("choose_files", "<Button-1>", choose_files)
hint.tag_bind("choose_folders", "<Button-1>", choose_folders)

hint.tag_bind("choose_files", "<Enter>", lambda e: hint.config(cursor="hand2"))
hint.tag_bind("choose_files", "<Leave>", lambda e: hint.config(cursor="arrow"))

hint.tag_bind("choose_folders", "<Enter>", lambda e: hint.config(cursor="hand2"))
hint.tag_bind("choose_folders", "<Leave>", lambda e: hint.config(cursor="arrow"))
# ----------------------------
# Bottom area (hidden initially)
# ----------------------------
bottom_frame = tk.Frame(root)

listbox_frame = tk.Frame(bottom_frame)
listbox_frame.pack(side="top", fill="both", expand=True)

scrollbar = tk.Scrollbar(listbox_frame)
scrollbar.pack(side="right", fill="y")

listbox = tk.Listbox(
    listbox_frame,
    yscrollcommand=scrollbar.set
)
listbox.pack(side="left", fill="both", expand=True)

scrollbar.config(command=listbox.yview)

button_frame = tk.Frame(bottom_frame)

process_button = tk.Button(
    button_frame,
    text="Process Files",
    command=process_and_hide
)

clear_button = tk.Button(
    button_frame,
    text="Clear",
    command=clear_list
)

process_button.pack(side="left", padx=5)
clear_button.pack(side="left", padx=5)

# ----------------------------
# Spinner loading overlay
# ----------------------------
spinner_frames = ["|", "/", "—", "\\"]
spinner_index = 0
spinner_running = False

loading_frame = tk.Frame(root, bg="#f0f0f0")

spinner_label = tk.Label(
    loading_frame,
    text="|",
    font=("Consolas", 28),
    bg="#f0f0f0"
)
spinner_label.pack(padx=20, pady=(15, 5))

loading_text = tk.Label(
    loading_frame,
    text="Processing files...",
    bg="#f0f0f0"
)
loading_text.pack(padx=20, pady=(0, 15))






# ----------------------------
# Start app
# ----------------------------
render_bookshelf()


script_dir = Path(__file__).parent
icon_path = script_dir / "mokuromanager.png"

img = ImageTk.PhotoImage(file=icon_path)
root.iconphoto(True, img)

root.mainloop()



# testing
