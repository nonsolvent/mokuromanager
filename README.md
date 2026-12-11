# mokuro manager

A desktop front end for [mokuro](https://github.com/kha-white/mokuro): import raw manga, generate OCR, and read it wherever you want.


Run from source, or run the AppImage on releases.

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
