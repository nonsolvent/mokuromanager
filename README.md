<p align="center">
  <img src="src/assets/logo.svg" alt="漫管" width="128">
</p>

<h1 align="center">mokuro manager (mankan)</h1>

<p align="center">
  A desktop app for raw manga: import it, add a Japanese text layer with OCR,<br>
  and read it in your browser or in <a href="https://reader.mokuro.app">Mokuro Reader</a>.
</p>

<p align="center">
  <a href="https://github.com/nonsolvent/mokuromanager/releases/latest"><b>Download</b></a>
  &nbsp;·&nbsp; Linux (AppImage) &nbsp;·&nbsp; Windows &nbsp;·&nbsp; macOS (Apple Silicon)
</p>

![Empty library, ready to import](photos/photo1.png)

## What it does

Point it at raw manga and it turns each volume into a book you can read with selectable text.

- **Import**: drop in images, folders, `.zip` or `.rar`. Volumes are filed into a `manga/` library with covers, with a progress bar for large imports. Volumes that already have OCR can be imported too, as a `.zip` with the images and the `.mokuro` file, and read without setting up OCR.
- **OCR**: generate it for one volume, a selection, or every volume without it (Generate all). Jobs queue, can be cancelled, and continue where they stopped. New imports can be processed automatically.
- **Read**: opens the volume in your browser: the original pages with selectable Japanese text over them. Works on a phone too (pinch to zoom).
- **Open in Mokuro Reader**: sends one volume, or several of any titles at once, to [reader.mokuro.app](https://reader.mokuro.app), which keeps its own library and reading progress. Confirm the import there, and allow access to this device if the browser asks. The volumes go directly from the app to your browser, so keep the app open until the import finishes.
- **Organize**: select volumes as in a file explorer (Ctrl/Shift+click, drag a rectangle). Rename volumes, give the selected volumes a title (an existing one joins that series), number a title's volumes, export a ZIP (several selected volumes go in one ZIP that another mokuro manager imports with the same titles), remove OCR, or remove a volume from the library. Large libraries open at once: the shelf from last time shows while the app checks the folder.

![Two volumes selected and their actions](photos/photo2.png)

![OCR jobs in the Activity panel](photos/activity.png)

## Two OCR models

Pick one in Setup. Both can be installed; each volume remembers which one made its text.

| | Best | Fast |
|---|---|---|
| What | [Mokuro fork](https://github.com/nonsolvent/mokuro) with manga-ocr-base-CPT-flex, a retrained manga-ocr | [bokuno](https://github.com/nonsolvent/bokuno) with PP-OCRv6_manga on ONNX Runtime |
| Speed on a CPU (Ryzen 5 5675U at 2301 MHz, low-power profile) | 2.5 s a page | 0.35 s a page |
| Size (CPU) | 1.7 GB | 360 MB |
| Character errors ([JMangaBench_Read](https://github.com/muscgab/JMangaBench_Read), lower is better) | 1.53% | 1.65% |

Both write the same files: a `.mokuro` beside the volume, for Mokuro Reader and other mokuro tools, and an `.html` page to read it in a browser. The page and Mokuro Reader show the text the same way: same lines, same sizes. Very large text (sound effects) is capped so it doesn't cover the page, and where boxes overlap the smaller letters (dialogue) stay on top.

## Local or Google Colab

OCR runs on your own CPU or NVIDIA GPU (Linux and Windows), offline after setup, or on a free Google Colab machine when you don't have the hardware: a T4 GPU, or for Fast also a CPU machine. The Colab machine stays on until you close the app, so the next volumes start right away. Setup is also where you pick the library folder.

| Setup with Best | Setup with Fast |
|:---:|:---:|
| <img src="photos/3.png" alt="Setup with the Best model" width="400"> | <img src="photos/setup-fast.png" alt="Setup with the Fast model: pages at once and the Colab machine" width="400"> |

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
- Optional, for an NVIDIA GPU: driver 525 or newer for Best, 580 or newer (Turing or newer card) for Fast

## Windows

Run the setup file. It needs Windows 10 or 11 (64-bit) and no admin rights. Windows may warn about an unknown publisher, because the file isn't signed. WebView2 is installed if it's missing.

To import `.rar` files, install 7-Zip or WinRAR.

## macOS

Needs an Apple Silicon Mac with macOS 13 or newer. Open the `.dmg` and drag the app to Applications. It isn't notarized by Apple, so the first launch is blocked: go to System Settings > Privacy & Security and choose Open Anyway.

To import `.rar` files, macOS's own tool is used. If it can't read one, the app tells you: install `unar` with Homebrew, or unpack the file yourself and import the folder.

Open in Mokuro Reader needs Chrome or Firefox as the default browser, because Safari blocks it. With Safari, use Export ZIP and upload the file there.

OCR runs on the CPU or on Google Colab. The library is `manga` in your home folder, everything else is in `~/Library/Application Support/mokuromanager`.

## Files on disk (AppImage)

| Path | Contents |
|---|---|
| `manga/` beside the AppImage | The library, created on first launch. Its location is then remembered, so the AppImage can be moved |
| `~/.config/mokuromanager/config.json` | The library location |
| `~/.local/share/mokuromanager/` | Python, packages, models, thumbnails and logs. About 450 MB, a few GB with local processing and Colab |

To uninstall, use Setup > Google Colab > Remove if you connected it, then delete the AppImage, the two folders above and `~/.local/share/com.tsuyushirazu.mokuromanager` (window data).

## How it fits together

```
Tauri window (Svelte, src/)
   ⇅ thin Rust shell (src-tauri/)
Manager (backend/mokuro_backend/manager.py): imports, library, thumbnails, export, job queue, Colab. No torch.
   ⇅ JSON lines
OCR worker, one at a time, started on the first job and stopped after 5 idle minutes:
   Best: ocr_worker.py, mokuro fork (torch)
   Fast: fast_worker.py, bokuno (ONNX Runtime)
```

Each model has its own Python environment, installed by Setup. Finished pages are saved as they come, in the app's data folder (not in your library), which is how a cancelled volume continues. They are deleted once the volume is done.

## Development

Needs Node 20.19+, Rust, the Tauri system libraries, Docker for the release builds, and a Python 3.11 environment in `mokurovenv/` (see `AGENTS.md`).

```sh
npm install
npm run tauri dev           # run the app from this folder
packaging/build.sh          # AppImage, in release/ (Docker)
packaging/build-windows.sh  # Windows installer, in release/ (built on Linux, Docker)
packaging/build-macos.sh    # Mac .dmg, in release/ (needs an Apple Silicon Mac; GitHub builds it on pushes to macos-test)
npm run test:backend        # backend tests
```

`npm run dev` opens the UI in a normal browser with a fake backend, for UI work. Add `?scenario=busy`, `empty`, `setup`, `conflict`, `colab`, `fast` or `installed` to the URL to see those states.

Run from this folder, the app keeps its library in `manga/` here and its logs, thumbnails and Python environments in `.mokuromanager/`. Models go to `~/.cache/huggingface`.

## Licenses

"Best" uses a [mokuro fork](https://github.com/nonsolvent/mokuro) (GPLv3, based on [GolyBidoof's rewrite](https://github.com/GolyBidoof/mokuro) of [kha-white's mokuro](https://github.com/kha-white/mokuro)) and the [manga-ocr-base-CPT-flex](https://huggingface.co/muscgab/manga-ocr-base-CPT-flex) weights (CC BY-NC-SA 4.0). "Fast" uses [bokuno](https://github.com/nonsolvent/bokuno) (MIT) and Kellenok's PP-OCRv6_manga model.
