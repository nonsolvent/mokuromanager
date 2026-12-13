# AGENTS.md

Tauri 2 + Svelte 5 UI, Rust shell, Python 3.11 backend. Front end for mokuro 0.2.2. Personal use, not distributed.

## Map
- `src/`: UI. State in `lib/store.svelte.ts`, bridge in `lib/backend.ts`, dev-only fake backend in `lib/mock.ts`.
- `src-tauri/src/main.rs`: window, native drop, spawns manager, relays JSON lines. Keep logic out of it.
- `backend/mokuro_backend/`:
  - `manager.py`: stdio request loop, method table.
  - `file_import.py`: import rules. `library.py`: scan, covers, thumbs, export.
  - `ocr_service.py`: FIFO job queue, owns worker lifecycle.
  - `ocr_worker.py`: worker entry. `ocr_engine.py`: batched OCR, progress.
  - `fast_worker.py`: worker for the Fast model (bokuno), same protocol, runs in the `fast` env.
  - `colab.py`: sign-in, Colab machine lifecycle, uploads. `colab_worker.py`, `colab_fast_worker.py`: run on the Colab machine only.
  - `reader.py`: hands a volume to reader.mokuro.app.
  - `models.py`: model check and download, no torch. `protocol.py`: NDJSON channel.
- `backend/tests/`: pytest.
- Root `*.py` (`window.py`, `move_files.py`, ...): original Tk app. Reference for behaviour; not used by the new app.
- `mokurovenv/`: reused 7 GB venv (CUDA torch, runs on CPU when no GPU). `create/`: old, unused.

## Commands
- Python: `mokurovenv/bin/python` (uv CPython 3.11.18; bin/python3 is a symlink to it).
- Tests: `mokurovenv/bin/python -m pytest backend/tests -q -p no:cacheprovider`
- Types: `npx svelte-check --tsconfig ./tsconfig.json`
- App: `npm run tauri dev`. UI only: `npm run dev`, `?scenario=busy|empty|setup|conflict|colab|install|installed|installed-empty`.
- Add Python deps: `uv pip install --python mokurovenv/bin/python <pkg>`. Do not recreate the venv.
- Fast model in a project folder: `.mokuromanager/fast-venv`. Recreate: `uv venv --python 3.11 .mokuromanager/fast-venv && uv pip install --python .mokuromanager/fast-venv/bin/python --no-deps -r backend/requirements/fast.txt`. `mokurovenv` has bokuno itself (pure Python, for the manager, as in `base.txt`) but never onnxruntime or the other Fast packages (`test_package_lists_match_the_development_environment`).
- Shell is zsh: unquoted `$VAR` does not word-split.

## Invariants
- The manager must never import torch, transformers, or `mokuro` (its `__init__` pulls torch). `test_manager_stays_free_of_torch` enforces this.
- Do not edit site-packages. Extend mokuro by subclassing in `ocr_engine.py`.
- The mokuro engine must give the same text as mokuro's original pipeline: no quantized or converted copies of its models. Other engines may use ONNX.
- Keep both outputs: `<vol>.mokuro` and `<vol>.html` (`as_one_file=True`), both written beside the volume folder. `Read` opens the html.
- `manga/` layout must match the original app. Any change to `file_import.py` rules needs owner approval.
- Protocol stdout: `Channel()` dups fd 1 and points fd 1 at stderr. `claim_stdin()` does the same for fd 0: on Windows, a thread waiting on stdin made `import torch` hang while loading numpy's DLLs. Never read `sys.stdin` directly or write protocol data any other way. Worker stderr goes to a log file, never an undrained pipe.
- Cancel = kill worker. Resume relies on mokuro's per-page `_ocr/<vol>/*.json`.
- Only `temp/imports/` is ours to delete. Legacy dirs in `temp/` stay untouched.

## Releases
- The version is in `package.json`, `package-lock.json`, `tauri.conf.json`, `Cargo.toml` and `Cargo.lock`, and matches the GitHub release number.

## AppImage
- Build: `packaging/build.sh` → `release/`. Docker on Ubuntu 22.04 for old glibc. WebKitGTK is not bundled (owner's choice); `AppRun` checks for it and shows the install command.
- `layout.py` has the two modes: `--root` (project folder, as always) and installed (`managed`). `MOKUROMANAGER_LAUNCHER`, set by `AppRun`, makes the shell start `launch.sh`, which installs the `base` env and then execs the manager.
- Envs in `~/.local/share/mokuromanager/envs`: `base` (manager, `finish.py`; no torch), `local` (CPU or CUDA torch), `colab`. Built in `.new-*`, checked, then renamed. Cancelling has to stop uv's build processes too, and unfinished builds are deleted from its cache: uv would continue them and install cut-off files. `.installed` holds a hash of the package lists; a mismatch offers Update.
- `backend/requirements/*.txt` mirror `mokurovenv` (opencv is the headless build). Regenerate after changing it; `test_installer.py` checks. Colab uses `cuda.txt`.
- `finish.py` writes `.mokuro`/`.html` after Colab with mokuro's code but stubbed torch modules. Output tested identical.
- Library path is in the config from first launch on. A missing library is reported, never recreated.
- JS `@tauri-apps/*` must stay on the same minor as the Rust crates, or `tauri build` fails. Crates are held back by Debian's Rust 1.85.
- Tested: full first launch, Colab tool and CPU setup, OCR output identical to `mokurovenv`. Untested: NVIDIA setup (no GPU here).

## Windows
- Build: `packaging/build-windows.sh` → `release/mokuro-manager-x64-setup.exe`. Cross-built in Docker (mingw, NSIS 3.11), unsigned, per-user install. No portable version (owner's choice).
- Same UI and backend as Linux. Differences: `WINDOWS` in `layout.py`, `#[cfg(windows)]` in `main.rs`, `tauri.windows.conf.json`.
- The installer brings Python and the `base` packages, precompiled, so there is no `launch.sh` step. The `local` env is installed by the app as on Linux. WebView2 is downloaded if missing.
- Data in `%LOCALAPPDATA%\mokuromanager`, config in `%APPDATA%\mokuromanager`, default library `%USERPROFILE%\manga`.
- Extra lists: `windows.txt`, `windows-runtime.txt` (msvcp140 for torch, copied into `torch/lib`), `cuda-torch-windows.txt` (PyPI's torch is CPU-only there).
- `PYTHONUTF8=1` is required: mokuro reads its own files without naming an encoding.
- Colab runs natively, without WSL. Google says its CLI doesn't support Windows, but the commands used here work (0.8.1); re-test in the VM before upgrading it. Packages: `colab-cli-windows.txt`, same versions as `colab-cli.txt`.
- The CLI's home is set with `USERPROFILE`, as Windows ignores `HOME`. The sign-in goes to Credential Manager, which holds 1280 characters; about 950 are expected.
- `colab.exe` is a launcher that exits slightly after its output ends. Never kill a command just because it is still running then. When a command is killed (cancel, timeout, sign-in), `processes.kill_tree` kills the CLI behind the launcher too (untested on Windows).
- `_stop_detached` runs `STOP_SCRIPT_WINDOWS` with the app's Python. Using the `colab` env's would lock that folder against Update and Remove.
- Open local files with `open_page`: `webbrowser` with a `file://` link fails on Japanese names there and falls back to Internet Explorer.
- Tested in a Windows 10 22H2 VM (`virsh -c qemu:///session`, `win10-mokuro`, snapshot `clean-windows`): install, update, import, Mokuro Reader link, CPU setup, OCR, Read. Colab there: setup, sign-in page, removal with Google's CLI; uploads, cancel and crash cleanup with a fake one. Untested: a real sign-in and Colab machine on Windows, NVIDIA, RAR through Windows' `tar`, Windows 11.

## macOS
- Build: `packaging/build-macos.sh` → `release/mokuro-manager-arm64.dmg`. Needs a Mac, so `.github/workflows/macos.yml` runs it and the walkthrough on pushes to `macos-test`, with screenshots and the DMG as artifacts. Ad-hoc signed, not notarized.
- Apple Silicon only: PyTorch 2.10 has no Intel build. An Intel version could only offer Colab, with `cryptography` 48.x and macOS 14.
- Like Windows: Python and the `base` packages are inside the app (`bundled_command` in `main.rs`), precompiled so that nothing is written into the app.
- NVIDIA is hidden on every Mac: PyTorch has no CUDA build there. External NVIDIA GPUs only work through tinygrad.
- OCR uses the CPU. manga-ocr would pick the Mac GPU by itself, and mokuro users reported crashes; `MOKUROMANAGER_MPS=1` turns it on for testing.
- `backend/tests/ocr_sample`: generated pages with mokuro's own output from Linux. The Mac job installs local processing with the app's code and compares.
- `icon.icns` is the logo on a white rounded square.
- `backend/tests/mac_app/walkthrough.py` uses every feature of the installed app on GitHub's Mac, with pictures. They go to the branch `macos-test-pictures`. `make_slideshow.py` numbers them and marks the clicks. Colab after the sign-in page is `fake_colab.py`.
- RAR without other tools uses macOS's `bsdtar`, which can't read every RAR (`unpack_with_macos`).
- Safari blocks the Mokuro Reader import before it reaches our server. If it is the default browser, the app says so and opens nothing (`open_link`). Never open another browser than the user's (owner's rule).
- `backend/tests/mac_app/steps.txt` picks the walkthrough's steps. Only run what failed or whose code changed (owner's rule); everything before a release. `macos-ocr.yml` runs only when OCR or setup code changes.
- Tested on GitHub's virtual M1 with the walkthrough: imports (also compressed RAR and dragging from Finder), Read in Safari, export, setup, cancel and retry, local OCR, quitting and resuming, the Colab tool's setup and Google's sign-in page, and the other Colab screens with a fake CLI. OCR output is identical to Linux on CPU and GPU. Untested: the first-launch warning, a real Colab sign-in and machine, the Mokuro Reader import (`TODO.md`), a real Mac's GPU.

## Fast model (`Model: Legacy | Fast` in Setup)
- Legacy = mokuro (manga-ocr), unchanged. Fast = bokuno: PP-OCRv6_manga (Kellenok, pinned commit, ~23 MB) on ONNX Runtime, no torch. Own text, not mokuro's; much faster on a CPU (sample pages ~0.5 s against ~5.4 s).
- bokuno is the owner's own package (MIT): github.com/nonsolvent/bokuno, not on PyPI. `base.txt`, `fast.txt` and `fast-cuda.txt` pin it to one commit as `bokuno @ https://github.com/nonsolvent/bokuno/archive/<commit>.tar.gz` (no git needed on the user's computer; uv builds it). To update: change the commit in all three, reinstall it in `mokurovenv` and the fast-venv. Windows and macOS builds need `--no-binary bokuno` for that (in their build scripts). `test_every_list_pins_the_same_bokuno_commit` and `test_the_apps_fast_model_pins_match_bokuno` (`models.FAST_REPO/FAST_REVISION`) check it.
- Choice in localStorage (`model`, default legacy), sent as `engine` with each job. Both models can be installed together; each is its own env: `local` (Legacy) and `fast` (parts `fast` / `fastNvidia`, variants `fast-cpu` / `fast-cuda`, lists `fast.txt` / `fast-cuda.txt` from `uv pip compile --universal --python-version 3.11`). The env check downloads the model, so an installed `fast` env has it.
- NVIDIA for Fast: `onnxruntime-gpu` with CUDA 13 and cuDNN 9 from pip (~1.5 GB download), driver 580+, Turing or newer. Untested (no GPU here). Removing a model deletes only its own model files (both live in the same HF cache).
- Pages are cached in `_ocr_bokuno/<vol>/`, never in mokuro's `_ocr/`: mokuro reuses any page file there, so a volume cancelled under one model and finished under the other would mix both. Exclude deletes both caches. bokuno stamps pages and `.mokuro` with `ocr_engine`; only pages of the same model revision are resumed.
- bokuno writes its own `.html` viewer (no About text, no mokuro code). Read on a bokuno `.mokuro` without `.html` builds bokuno's viewer in the manager (`library.write_bokuno_html`): bokuno is in the base env, and `bokuno.html`/`bokuno.volume` need only the standard library and natsort. Others still get mokuro's.
- One OCR worker at a time; a job with the other model, or another Pages at once, replaces it.
- Workers run in a process group of their own and are stopped with `processes.kill_tree`: with Pages at once, bokuno's page workers are child processes, and they outlived a plain kill holding ~400 MB each (they block on a queue their siblings keep open). The Fast worker also kills them when the manager goes away, and bokuno's workers exit when their parent dies. `test_cancelling_a_fast_job_with_pages_at_once_stops_every_page_worker` checks the real process table.
- Pages at once (Setup, Fast only). Local: a checkbox (localStorage `fast-multi`, off = 1) and a number field (`fast-workers`; empty = half the physical cores, rounded up, owner's choice; shown greyed out). No upper limit: the app is for any computer. Physical cores come from the manager (`processes.physical_cores`: Linux sysfs, macOS `sysctl hw.physicalcpu`, Windows PowerShell CIM; only Linux tested), as browsers only report threads. Setup shows the memory (about 400 MB per page in progress, measured ~390 MB on the sample pages) and warns above the thread count. Sent with each job as `workers`, passed as `fast_worker --workers N`: on the CPU more cores work; with an NVIDIA GPU each worker loads the model into the GPU, so one prepares a page on the CPU while another reads on the GPU (untested). Colab: a separate checkbox (`colab-multi`); sent as `workers=0`, and the remote `colab_fast_worker.py` uses one page per CPU of the machine (usually 2). Legacy always reads one page at a time. Measured on the owner's Ryzen 5675U (6 cores, 12 threads), 24 sample pages, one run each: 1: 15.1 s, 2: 10.7, 3: 9.6, 4: 9.0, 6: 9.3.
- Setup: one install at a time, across both models. An install of the model not selected stays visible above the rows (`hiddenWork`) with its Cancel.
- Tested: install flow and Colab with fakes; a real Fast job through the manager in a project folder. Tested since: the AppImage with Fast (owner), Fast on real Colab CPU and T4. Untested: Windows (ONNX Runtime may need msvcp140, copied beside it like torch's), macOS, a local NVIDIA GPU.

## Colab (`Processing: Local | Colab`)
- Status: the owner ran one volume on a real free T4 from the AppImage: it worked, with about 1.5 min for the package install. Keeping the machine for the session, the crash watcher and replacing a removed machine came later and are only tested with a fake CLI (`test_colab.py`). Don't run or upload anything to real Colab unasked.
- Uses Google's `google-colab-cli` 0.8.1 as a subprocess. It needs Python 3.12, so it lives in `.mokuromanager/colab-venv`. Reinstall: `uv venv --python 3.12 .mokuromanager/colab-venv && uv pip install --python .mokuromanager/colab-venv/bin/python google-colab-cli==0.8.1`. `colab.py` matches its output text, so re-read its source before upgrading.
- Google sign-in only, with a pasted code (the CLI has no redirect flow). The token is in the system keyring. The CLI runs with `HOME=.mokuromanager/colab-home`.
- Free tier only: always a T4. No SSH, which free Colab disallows.
- Flow: `new` → install the local package versions in a 3.11 venv → upload missing pages as ZIP parts → `exec` streams each page's JSON back → saved to `_ocr` → `finish.py` writes `.mokuro` and `.html`.
- Fast model on Colab (`colab_fast_worker.py` + `fast.txt` or `fast-cuda.txt`, which bring bokuno from GitHub): the user picks a GPU (T4) or CPU machine (localStorage `colab-machine`; `colab new` without `--gpu` is a CPU machine). Pages go to `_ocr_bokuno`; the manager's bokuno writes `.mokuro`/`.html` here (`library.finish_bokuno_volume`). Legacy always gets the GPU: mokuro on a free 2-core Colab CPU would be slower than local (owner left it to us). A machine is set up for one (engine, machine) kind; a job of another kind replaces it. Run on real Colab (owner's account, asked for): CPU and T4 both work, including the CUDA 13 build on the T4. 30 synthetic pages, one run each, seconds from first to last page: CPU machine (2 CPUs) 1 page at once 29.5, 2: 17.4, 3: 17.6; T4 1: 5.4, 2: 5.1, 3: 5.1. Model load on the machine adds ~7 s per job; a new CPU machine with install ~20 s, a T4 with the CUDA build ~50 s. So Colab's "one per CPU" (2) fits the CPU machine and costs nothing on the T4.
- The machine stays on until the app closes (owner's choice), so later volumes skip the install. It is also stopped on cancel, on failure, on sign-out and by the Shut down button. App exit stops it from a detached process, since the shell kills the manager after 200 ms. A second detached process waits for the manager's PID to vanish, which covers crashes. A machine Google removed while idle is noticed with `colab status` and replaced. No keep-alive pings: don't add any. Leftovers are stopped at next start. Never kill `colab new`: its machine would be orphaned.
- Live log (`colab.log` events, last 300 lines) plus `colab.alive` heartbeats every 5 s during install and OCR. `SILENCE_SECONDS` without either = connection lost; `STUCK_SECONDS` of heartbeats only = stuck. Starting a machine and uploading send no heartbeats and are limited by `COMMAND_SECONDS`.
- Unaccepted Colab terms can't be told apart from no free machine (same HTTP 502-504). `MaybeTermsError` says so and offers to open Colab.
- A Colab failure also pauses waiting Colab jobs. The user picks Retry on Colab or Finish locally (both with the job's model, which alone can resume its pages); never fall back to the CPU automatically.

## Open in Mokuro Reader (`reader.py`)
- Third-party site, source: github.com/Gnathonic/mokuro-reader (`html-download-provider.ts`). Link: `https://reader.mokuro.app/#/upload?cbz=<url>`. It fetches the `.cbz`, then `.mokuro` and an optional `.webp` cover at the same path. Series and volume names for its prompt come from the last two path parts. mokuro.moe's catalog uses the same link.
- `<url>` is a server on 127.0.0.1 in the manager, started on first use, with a random token per link and CORS for the reader only. Links die with the app.
- Standalone volumes get their own series in the served `.mokuro`: mokuro names the series after the parent folder, i.e. "manga". The file on disk is unchanged.
- The reader always asks to confirm and warns that the address is this device. Firefox and Chromium also ask for local network permission; until that is answered, the import sits at 5% (Firefox) or fails (Chromium, if denied). None of this can be skipped from our side.
- Importing a volume it already has (same `volume_uuid`) ends in "already exists"; progress is kept.
- Tested against the live site with headless Firefox 153 and Chromium 156, permissions pre-granted.

## Import rules (`file_import.py`, verified against the original)
- Top-level dir or archive stem → `manga/<name>`.
- Nested dir at any depth → `manga/<parent.name>/<name>` (deep trees flatten; `A/B/C` → `manga/B/C`).
- Only files directly in each dir are placed; `rmtree` on an existing dest first.
- Order: temp shallow, temp nested, dropped shallow, dropped nested.
- Loose non-archive files → one `manga/unnamed_volume_<8hex>/`.
- Archives inside dropped folders are also extracted, and also copied as files. `.cbz` is a loose file.
- Sources are copied; extracted files are moved.
- `.mokuro` and `.html` are only imported from a `.zip` (owner's rule). From folders, loose files and RARs they are skipped with a message.
- From a ZIP they go beside their volume in any layout (`place_finished_output`). Such a volume must be fully usable with no OCR set up.
- A zip with a root folder gives `manga/S/S/...` for root-level files. Intended by parity; exported ZIPs rely on it to land next to their `.mokuro`.

## Deliberate differences from the original
- Per-import temp dir, deleted afterwards. The shared `temp/` deleted earlier volumes on later imports.
- Prepare/apply split: overwrites need UI confirmation.
- A dir is never overwritten by itself. Import refuses targets with active OCR jobs.
- Import list clears after processing. Errors are surfaced, not printed.
- Cover = natural-sort first image, not `iterdir` order.
- Generate queues jobs instead of being disabled while one runs. Added per-job cancel.
- Added Exclude (`library.exclude_volume`): after confirmation, deletes the volume, its `.mokuro`, `.html` and `_ocr` data from `manga/`, then any emptied title folder. Keeps volumes nested inside it. Refused while OCR is active. Import sources are untouched.

## UI rules kept from the original
Volume = dir directly holding an image (jpg/jpeg/png/gif/bmp/webp); mokuro only OCRs jpg/jpeg/png/webp. Generate is off if `.mokuro` exists. Read needs `.html` or `.mokuro`: a missing `.html` is made from the `.mokuro` by `finish.py --html`, without torch. Open in Mokuro Reader (added) and Export need `.mokuro`. Export contains the folder plus `.mokuro`, no html.

## Header (owner's rules)
Wide: title, switch beside it, buttons at the right edge. Narrower: the switch drops to a second line. If the buttons don't fit beside the title, the title has its own line and the switch is never on it. Buttons always end at the right edge, nothing is hidden, and nothing moves when switching Local/Colab (status width and bold text are reserved). `App.svelte` measures this (`stacked`). Check changes in WebKitGTK, with the Setup button shown.

## Theme
`lib/theme.svelte.ts`: follows the system until toggled, choice kept in localStorage. The window theme is only set for an explicit choice. Logo is `src/assets/logo.svg`: a flat book (spine and cover, no label) on the left, 漫 over 管 (漫画管理, owner's choice) on the right (outlines, Zen Kaku Gothic New 500, normal proportions); outer edges form an exact square. `src-tauri/icons/icon.png` and `icon.ico` (Windows) are rendered from it.

## Performance notes
- Batching: `CPU_BATCH_SIZE`, `CUDA_BATCH_SIZE` in `ocr_engine.py`. Crops are sorted by width within a page because decoding runs until the batch's longest text ends.
- Measured on owner's CPU, 12 pages, single run per setting, some runs had background load: original 82s; batch 8 at 6 threads 65s (best); batch 16 at 6 threads 83s; 12 threads and 4 threads were slower at every batch size. Text identical in all runs. Thread count is left at torch's default (physical cores). `CUDA_BATCH_SIZE` is untested: no GPU here.
- `HF_HUB_OFFLINE=1` is set when models are cached, skipping network checks.
- One full-backend comparison, 6 pages: CLI 69.3s with one model load; backend 57.1s across a cancel and resume with two model loads. `.mokuro` (excl. UUIDs) and `.html` were identical. The old Tk app was never timed.
- Owner's machine: Ryzen 5675U 6c/12t, 7 GB RAM, no NVIDIA GPU. Must work on CPU. Parallel workers are unlikely to fit in RAM.

## Conventions
- Not a git repo; don't init or commit unless asked.
- Owner handles final timing and acceptance testing.
- Logs: `.mokuromanager/manager.log`, `.mokuromanager/ocr-worker.log`, `.mokuromanager/colab.log`.
