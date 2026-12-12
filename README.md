# mokuro manager (mankan)

A desktop front end for [mokuro](https://github.com/kha-white/mokuro): import raw manga, generate OCR, and read it wherever you want.

Run from source, or download it from releases: an AppImage for Linux, an installer for Windows, or a `.dmg` for Apple Silicon Macs.

![Empty library, ready to import](photos/photo1.png)

## What it does

Point it at raw manga and it turns each volume into a book you can read with selectable text.

- **Import** — drop in images, folders, `.zip` or `.rar`. Volumes are filed into a `manga/` library with covers and thumbnails, in the same layout mokuro expects. Volumes that already have OCR can be imported too, as a `.zip` with the images and the `.mokuro` file, and read without setting up OCR.
- **OCR** — generate OCR for one volume or queue several. Jobs can be cancelled and resumed, and finished volumes are marked ready to read.
- **Read** — opens the generated HTML in your browser: the original pages with a selectable Japanese text layer.
- **Open in Mokuro Reader** — sends the volume to [reader.mokuro.app](https://reader.mokuro.app), which keeps its own library and reading progress. Confirm the import there, and allow access to this device if the browser asks. The volume goes directly from the app to your browser, so keep the app open until the import finishes.
- **Manage** — export a volume as ZIP, inspect it, or remove it from the library.

![A volume in the library and its actions](photos/photo2.png)


## Local or Google Colab

OCR runs on your own CPU or NVIDIA GPU (Linux and Windows), offline after setup, or on a free Google Colab T4 when you don't have the hardware. Setup is also where you pick the library folder.

![Setup: processing mode and library folder](photos/3.png)

## Why use it

mokuro is powerful but command-line only. This keeps the same output and adds a normal desktop workflow: drag and drop, a queue you can follow, and no Python or terminal setup — on your machine or on free Colab hardware.

## Requirements for the AppImage

- 64-bit Intel/AMD PC, with a distro from about 2022 or newer (glibc 2.35+)
- WebKitGTK 4.1. Many desktops already have it. If not:

| Distro | Command |
|---|---|
| Debian, Ubuntu, Mint | `sudo apt install libwebkit2gtk-4.1-0` |
| Fedora | `sudo dnf install webkit2gtk4.1` |
| Arch, Manjaro | `sudo pacman -S webkit2gtk-4.1` |
| openSUSE | `sudo zypper install libwebkit2gtk-4_1-0` |

- Internet for the first launch and for setup
- Optional: `unrar`, `unar` or 7zip to import `.rar` files
- Optional: an NVIDIA driver, version 525 or newer, for NVIDIA support

## Windows

Run the setup file. It needs Windows 10 or 11 (64-bit) and no admin rights. Windows may warn about an unknown publisher, because the file isn't signed. WebView2 is installed if it's missing.

To import `.rar` files, install 7-Zip or WinRAR.

## macOS

Needs an Apple Silicon Mac with macOS 13 or newer. Open the `.dmg` and drag the app to Applications. It isn't notarized by Apple, so the first launch is blocked: go to System Settings > Privacy & Security and choose Open Anyway.

To import `.rar` files, macOS's own tool is used. If it can't read one, the app tells you: install `unar` with Homebrew, or unpack the file yourself and import the folder.

Open in Mokuro Reader needs Chrome or Firefox as the default browser, because Safari blocks it. With Safari, use Export ZIP and upload the file there.

OCR runs on the CPU or on Google Colab. The library is `manga` in your home folder, everything else is in `~/Library/Application Support/mokuromanager`.

## How it fits together

```
Tauri window (Svelte, src/)
   ⇅ thin Rust shell (src-tauri/)
Manager process (backend/mokuro_backend/manager.py): imports, library, thumbnails, export, job queue. Never imports torch.
   ⇅ JSON lines
OCR worker process (backend/mokuro_backend/ocr_worker.py): torch and the models. Started on the first job, stopped after 5 idle minutes.
```

The mokuro package is not modified. `ocr_engine.py` subclasses it to batch text crops and report progress per page.

## Running from this folder

Needs `mokurovenv/` (Python 3.11), Node 20.19+, Rust, and the Tauri system libraries.

```sh
npm install
npm run tauri dev       # run the app
npm run tauri build     # release binary for this PC only, in src-tauri/target/release
packaging/build.sh      # AppImage for other PCs, in release/ (needs Docker)
packaging/build-windows.sh  # Windows installer, in release/ (built on Linux, needs Docker)
packaging/build-macos.sh    # Mac .dmg, in release/ (needs an Apple Silicon Mac)
npm run test:backend    # backend tests
```

`npm run dev` opens the UI in a normal browser with a fake backend, for UI work. Add `?scenario=busy`, `empty`, `setup` or `conflict` to the URL to see those states.

## Files on disk (AppImage)

| Path | Contents |
|---|---|
| `manga/` beside the AppImage | The library, created on first launch. Its location is then remembered, so the AppImage can be moved |
| `~/.config/mokuromanager/config.json` | The library location |
| `~/.local/share/mokuromanager/` | Python, packages, models, thumbnails and logs. About 450 MB, 2.5 GB with local processing and Colab |

To uninstall, use Setup > Google Colab > Remove if you connected it, then delete the AppImage, the two hidden folders above and `~/.local/share/com.tsuyushirazu.mokuromanager` (window data).

## Files on disk (project folder)

| Path | Contents |
|---|---|
| `manga/` | The library, with the same layout as the original app |
| `temp/imports/` | One folder per import in progress, deleted afterwards |
| `.mokuromanager/` | Thumbnail cache and logs (`manager.log`, `ocr-worker.log`) |
| `~/.cache/manga-ocr`, `~/.cache/huggingface` | OCR models |
