# AGENTS.md

Tauri 2 + Svelte 5 UI, Rust shell, Python 3.11 backend. Front end for mokuro (our fork, see "Legacy engine"). Personal use, not distributed.

## Map
- `src/`: UI. State in `lib/store.svelte.ts`, bridge in `lib/backend.ts`, dev-only fake backend in `lib/mock.ts`.
- `src-tauri/src/main.rs`: window, native drop, spawns manager, relays JSON lines. Keep logic out of it.
- `backend/mokuro_backend/`:
  - `manager.py`: stdio request loop, method table.
  - `file_import.py`: import rules. `library.py`: scan, covers, thumbs, export.
  - `ocr_service.py`: FIFO job queue, owns worker lifecycle.
  - `ocr_worker.py`: worker entry. `ocr_engine.py`: the fork's generator with progress callbacks.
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
- The manager must never import torch or `mokuro`. `test_manager_stays_free_of_torch` enforces this. (`finish.py` runs the fork's file code without torch, in its own process.)
- Do not edit site-packages. Change mokuro in our fork (`~/projects/mokuro-fork`), never in the app's copy.
- The Legacy engine reads with manga-ocr-base-CPT-flex (owner's choice, replacing manga-ocr-base): no quantized or converted copies of its models, and no fp16 on the CPU. Other engines may use ONNX.
- Keep both outputs: `<vol>.mokuro` and `<vol>.html` (`as_one_file=True`), both written beside the volume folder. `Read` opens the html.
- `manga/` layout must match the original app. Any change to `file_import.py` rules needs owner approval.
- Protocol stdout: `Channel()` dups fd 1 and points fd 1 at stderr. `claim_stdin()` does the same for fd 0: on Windows, a thread waiting on stdin made `import torch` hang while loading numpy's DLLs. Never read `sys.stdin` directly or write protocol data any other way. Worker stderr goes to a log file, never an undrained pipe.
- Cancel = kill worker (and the fork's helper processes, `kill_tree`). Resume relies on the fork's per-page `_ocr_cpt/<vol>/*.json`, stamped with the model revision.
- Only `temp/imports/` is ours to delete. Legacy dirs in `temp/` stay untouched.

## Releases
- The version is in `package.json`, `package-lock.json`, `tauri.conf.json`, `Cargo.toml` and `Cargo.lock`, and matches the GitHub release number.

## AppImage
- Build: `packaging/build.sh` → `release/`. Docker on Ubuntu 22.04 for old glibc. WebKitGTK is not bundled (owner's choice); `AppRun` checks for it and shows the install command.
- `layout.py` has the two modes: `--root` (project folder, as always) and installed (`managed`). `MOKUROMANAGER_LAUNCHER`, set by `AppRun`, makes the shell start `launch.sh`, which installs the `base` env and then execs the manager.
- Envs in `~/.local/share/mokuromanager/envs`: `base` (manager, `finish.py`; no torch), `local` (CPU or CUDA torch), `colab`. Built in `.new-*`, checked, then renamed. Cancelling has to stop uv's build processes too, and unfinished builds are deleted from its cache: uv would continue them and install cut-off files. `.installed` holds a hash of the package lists; a mismatch offers Update.
- `backend/requirements/*.txt` mirror `mokurovenv` (opencv is the headless build). Regenerate after changing it; `test_installer.py` checks. Colab uses `cuda.txt`.
- `finish.py` writes `.mokuro`/`.html` after Colab with the fork's code, which imports no torch for that. Output tested identical.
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
- OCR uses the CPU. The fork would pick the Mac GPU by itself, and mokuro users reported crashes; `MOKUROMANAGER_MPS=1` turns it on for testing (untested with the fork).
- `backend/tests/ocr_sample`: generated pages with the fork's own output from Linux (`make_expected.py`). The Mac job installs local processing with the app's code and compares. Not yet run with the fork on a Mac.
- `icon.icns` is the logo on a white rounded square.
- `backend/tests/mac_app/walkthrough.py` uses every feature of the installed app on GitHub's Mac, with pictures. They go to the branch `macos-test-pictures`. `make_slideshow.py` numbers them and marks the clicks. Colab after the sign-in page is `fake_colab.py`.
- RAR without other tools uses macOS's `bsdtar`, which can't read every RAR (`unpack_with_macos`).
- Safari blocks the Mokuro Reader import before it reaches our server. If it is the default browser, the app says so and opens nothing (`open_link`). Never open another browser than the user's (owner's rule).
- `backend/tests/mac_app/steps.txt` picks the walkthrough's steps. Only run what failed or whose code changed (owner's rule); everything before a release. `macos-ocr.yml` runs only when OCR or setup code changes.
- Tested on GitHub's virtual M1 with the walkthrough: imports (also compressed RAR and dragging from Finder), Read in Safari, export, setup, cancel and retry, local OCR, quitting and resuming, the Colab tool's setup and Google's sign-in page, and the other Colab screens with a fake CLI. OCR output is identical to Linux on CPU and GPU. Untested: the first-launch warning, a real Colab sign-in and machine, the Mokuro Reader import (`TODO.md`), a real Mac's GPU.

## Fast model (`Model: Legacy | Fast` in Setup)
- Legacy = our mokuro fork with CPT-flex (see below). Fast = bokuno: PP-OCRv6_manga (Kellenok, pinned commit, ~23 MB) on ONNX Runtime, no torch. Own text, not mokuro's; much faster on a CPU (sample pages ~0.5 s against ~5.4 s).
- bokuno is the owner's own package (MIT): github.com/nonsolvent/bokuno, not on PyPI. `base.txt`, `fast.txt` and `fast-cuda.txt` pin it to one commit as `bokuno @ https://github.com/nonsolvent/bokuno/archive/<commit>.tar.gz` (no git needed on the user's computer; uv builds it). To update: change the commit in all three, reinstall it in `mokurovenv` and the fast-venv. Windows and macOS builds need `--no-binary bokuno` for that (in their build scripts). `test_every_list_pins_the_same_bokuno_commit` and `test_the_apps_fast_model_pins_match_bokuno` (`models.FAST_REPO/FAST_REVISION`) check it.
- Choice in localStorage (`model`, default legacy), sent as `engine` with each job. Both models can be installed together; each is its own env: `local` (Legacy) and `fast` (parts `fast` / `fastNvidia`, variants `fast-cpu` / `fast-cuda`, lists `fast.txt` / `fast-cuda.txt` from `uv pip compile --universal --python-version 3.11`). The env check downloads the model, so an installed `fast` env has it.
- NVIDIA for Fast: `onnxruntime-gpu` with CUDA 13 and cuDNN 9 from pip (~1.5 GB download), driver 580+, Turing or newer. Untested (no GPU here). Removing a model deletes only its own model files (both live in the same HF cache).
- Pages are cached in `_ocr_bokuno/<vol>/`, apart from the fork's `_ocr_cpt/` and mokuro 0.2.2's old `_ocr/`, so a volume cancelled under one model and finished under the other never mixes both. Exclude deletes all three caches. When a job finishes, the other models' leftover pages of that volume are deleted (`library.drop_other_caches`, in `OcrService._run`); its own model's pages stay. bokuno stamps pages and `.mokuro` with `ocr_engine`; only pages of the same model revision are resumed.
- bokuno writes its own `.html` viewer (no About text, no mokuro code). Read on a bokuno `.mokuro` without `.html` builds bokuno's viewer in the manager (`library.write_bokuno_html`): bokuno is in the base env, and `bokuno.html`/`bokuno.volume` need only the standard library and natsort. Others get the fork's (`finish.py --html`), which is the same viewer.
- Fast `.mokuro` and `.html` show the same text (owner's rule; bokuno's `lines.py`). Best's `.html` is the same viewer (see Legacy engine). Mokuro Reader's default mode ignores `font_size` when lines have `lines_coords`: it sizes each line from its quad (character step, at most the quad's thickness, one size per balloon) and turns tilted quads. So bokuno writes each line upright (same centre, length, thickness) with its thickness capped at 40 px, and `font_size` capped at 40; small text is never enlarged (owner's choice; `font_size_raw` keeps the detected size for the viewer's white margin). bokuno's viewer lays lines out from the same rectangles by the same rules (`layout_block`, its own code: the reader is GPL). The page cache keeps the detected quads. `backend/tests/reader_parity/run.sh` imports a volume through the real reader's upload dialog (checkout in `~/projects/mokuro-reader`) and compares every character with the `.html`: same sizes, none rotated, within 2 px. Run it after changing bokuno's layout or viewer (`run.sh fast`; `run.sh best` for the fork, see Legacy engine).
- Viewers we control (bokuno's and the fork's): where boxes overlap, blocks with smaller letters lie on top (owner's rule), so dialogue stays over the sound effect around it. A block's largest letters decide (`largest_letters`: a balloon may mix sizes), measured on its lines before the cap; equal letters, the larger box below. Not by box size, as mokuro did.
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
- Flow: `new` → install the local package versions in a 3.11 venv → upload missing pages as ZIP parts → `exec` streams each page's JSON back → saved to `_ocr_cpt` → `finish.py` writes `.mokuro` and `.html`.
- Fast model on Colab (`colab_fast_worker.py` + `fast.txt` or `fast-cuda.txt`, which bring bokuno from GitHub): the user picks a GPU (T4) or CPU machine (localStorage `colab-machine`; `colab new` without `--gpu` is a CPU machine). Pages go to `_ocr_bokuno`; the manager's bokuno writes `.mokuro`/`.html` here (`library.finish_bokuno_volume`). Legacy always gets the GPU: mokuro on a free 2-core Colab CPU would be slower than local (owner left it to us). A machine is set up for one (engine, machine) kind; a job of another kind replaces it. Run on real Colab (owner's account, asked for): CPU and T4 both work, including the CUDA 13 build on the T4. 30 synthetic pages, one run each, seconds from first to last page: CPU machine (2 CPUs) 1 page at once 29.5, 2: 17.4, 3: 17.6; T4 1: 5.4, 2: 5.1, 3: 5.1. Model load on the machine adds ~7 s per job; a new CPU machine with install ~20 s, a T4 with the CUDA build ~50 s. So Colab's "one per CPU" (2) fits the CPU machine and costs nothing on the T4.
- The machine stays on until the app closes (owner's choice), so later volumes skip the install. It is also stopped on cancel, on failure, on sign-out and by the Shut down button. App exit stops it from a detached process, since the shell kills the manager after 200 ms. A second detached process per machine waits for the manager's PID to vanish, which covers crashes; it is ended when that machine is stopped (`watchers`). A machine Google removed while idle is noticed with `colab status` and replaced. No keep-alive pings: don't add any. Leftovers are stopped at next start. Never kill `colab new`: its machine would be orphaned.
- Live log (`colab.log` events, last 300 lines) plus `colab.alive` heartbeats every 5 s during install and OCR. `SILENCE_SECONDS` without either = connection lost: `_command` kills `exec` itself then (the CLI was seen to lose its connection and wait forever) and the machine is replaced; `STUCK_SECONDS` of heartbeats only = stuck. Starting a machine and uploading send no heartbeats and are limited by `COMMAND_SECONDS`.
- Unaccepted Colab terms can't be told apart from no free machine (same HTTP 502-504). `MaybeTermsError` says so and offers to open Colab.
- A Colab failure also pauses waiting Colab jobs. The user picks Retry on Colab or Finish locally (both with the job's model, which alone can resume its pages); never fall back to the CPU automatically.

## Open in Mokuro Reader (`reader.py`)
- Third-party site, source: github.com/Gnathonic/mokuro-reader (`html-download-provider.ts`). Link: `https://reader.mokuro.app/#/upload?cbz=<url>`. It fetches the `.cbz`, then `.mokuro` and an optional `.webp` cover at the same path. Series and volume names for its prompt come from the last two path parts. mokuro.moe's catalog uses the same link.
- `<url>` is a server on 127.0.0.1 in the manager, started on first use, with a random token per link and CORS for the reader only. Links die with the app.
- Standalone volumes get their own series in the served `.mokuro`: mokuro names the series after the parent folder, i.e. "manga". The file on disk is unchanged.
- The reader always asks to confirm and warns that the address is this device. Firefox and Chromium also ask for local network permission; until that is answered, the import sits at 5% (Firefox) or fails (Chromium, if denied). None of this can be skipped from our side.
- Importing a volume it already has (same `volume_uuid`) ends in "already exists"; progress is kept.
- Several selected volumes (any titles) go in one link (`link_many`, menu: Open in Mokuro Reader (N), only those with `.mokuro`): one archive, each volume a folder at its root named "<title> - <volume>" with its `.mokuro` beside it. The reader pairs folder and `.mokuro` only at the root (inside a title folder it imported nothing) and takes series and volume names from each `.mokuro`. One confirmation for all. Tested with the real reader (local checkout, v1.12.2) and the manager's own server: two titles with a volume of the same name plus a standalone one, every page and OCR stored.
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
- Prepare/apply split: overwrites need UI confirmation: Replace, Keep existing (owner's request: imports the rest and leaves the folders already in the library, `apply(keep_existing=True)`), or Cancel import.
- A dir is never overwritten by itself. Import refuses targets with active OCR jobs.
- Import list clears after processing. Errors are surfaced, not printed.
- Cover = natural-sort first image, not `iterdir` order.
- Generate queues jobs instead of being disabled while one runs. Added per-job cancel (a cancelled job leaves the Activity list at once; its pages stay for the next Generate, Remove OCR or Exclude deletes them), and Cancel all in Activity with more than one job (`ocr.cancelAll`: the queued ones first, so none starts, then the running one).
- Added Exclude (`library.exclude_volume`): after confirmation, deletes the volume, its `.mokuro`, `.html` and page caches (`_ocr`, `_ocr_cpt`, `_ocr_bokuno`) from `manga/`, then any emptied title folder. Keeps volumes nested inside it. Refused while OCR is active. Import sources are untouched.
- Added Rename… (`library.move_volume`, `library.move`, menu of one volume; owner's rule: no "move" wording anywhere): new name and/or title folder (empty title = single volume in `manga/`), so only the two existing shapes `manga/<T>/<V>` and `manga/<V>`. Moves the folder, `.mokuro`, the three page caches; rewrites `volume`, `title` (parent folder name, as mokuro) and `title_uuid` (taken from the target title's other volumes, else new), keeps `volume_uuid`; patches the new folder name into the `.html` (both viewers link images as `quote(folder)/image`; `_move_html`), or deletes a page it doesn't recognise so Read writes it again. Rebuilding the page took ~0.9 s per volume (its own Python process), which made renaming several slow. Refused while either place has an active job, for volumes holding other volumes, for a title that is itself a volume and for names Windows can't hold. A taken name returns a conflict first; Replace excludes that volume. Several selected: see Rename title…; its joining case uses `app.moveToTitle`, all in one `library.moveMany` request with one library refresh (one per volume made it slow); taken names are listed afterwards with Skip them / Replace. Moves only patch the `.mokuro` header (`_patch_mokuro`: title, title_uuid, volume sit before "pages" in mokuro's and bokuno's files), thumbnails are cached by file, not path, and the scan skips the page caches. Number volumes… (several of one title, `library.renameMany`): "<Title> - Volume N", "Volume N" or the user's own text before N (as typed, kept in localStorage `number-prefix`) from a chosen first number, in shelf order, with a preview; through temporary names so swaps work; refused before anything moves if a name is taken outside the batch.
- Added Rename title… (`RenameTitleDialog.svelte`, menu of a selection; a title heading selects its series): sets the title of every selected volume (owner's rule: one action, no separate Move). A name that exists: they join it and take its `title_uuid` (`library.moveMany`, taken names listed with Skip them / Replace); empty: single volumes. Every volume of one title to a new name: `library.rename_title`, which renames the title folder, which holds everything of its volumes (folders, `.mokuro`, `.html`, page caches). Each `.mokuro` gets the new `title` and keeps `title_uuid`, so Mokuro Reader keeps the series; the page's `<title>` ("<volume> – <title>", both models) is patched. There a taken name is refused (the dialog sends those to `moveMany`). Refused while OCR runs in it. Mokuro Reader doesn't matter here (owner): import there once the library is right.
- Show volume names (shelf bar, localStorage `show-names`, off by default): cards show only cover and pages; the heading names the title, hovering shows the name.
- Info shows which model made the text (`volume.ocrInfo`, `library.ocr_made_by`): read from the `.mokuro`'s `ocr_engine` stamp (fork: Best, bokuno: Fast; no stamp: older mokuro with manga-ocr-base). Only when the dialog opens, not in the library scan.
- Added Generate all (shelf, `app.generateAll`): queues every volume without `.mokuro` that isn't queued or running, with the current model and Local/Colab choice. Generate new imports automatically (Setup, localStorage `auto-generate`, off by default): `import.apply` returns the volumes it created or replaced, and those without `.mokuro` are queued.
- Added selection on the shelf (`App.svelte`), as in a file explorer: left click selects one and opens its menu (as before); Ctrl+click toggles, Shift+click selects a range from the last clicked, Ctrl+A all, Esc or a click on empty space clears; dragging on empty space draws a rectangle (alone replaces, Shift adds, Ctrl toggles; scrolls near the edges). Right click opens the menu for the selection, or for that volume alone if it isn't selected; with a menu open, a right click on another volume or heading opens its menu at once, a left click outside closes it and clears the selection, Esc only closes it. A series heading selects the whole series (Ctrl+click toggles it, Shift+click adds it; right click opens the menu for it). Several volumes: Generate (those without `.mokuro`, not queued), Remove OCR…, Exclude…; volumes with a running job are skipped and reported.
- Added Remove OCR (`library.remove_ocr`, `volume.removeOcr`, after confirmation): deletes `.mokuro`, `.html` and the page caches of every model; the images stay. `hasOcrPages` in the scan enables it also for a volume cancelled halfway.

## UI rules kept from the original
Volume = dir directly holding an image (jpg/jpeg/png/gif/bmp/webp); mokuro only OCRs jpg/jpeg/png/webp. Generate is off if `.mokuro` exists. Read needs `.html` or `.mokuro`: a missing `.html` is made from the `.mokuro` by `finish.py --html`, without torch. Open in Mokuro Reader (added) and Export need `.mokuro`. Export contains the folder plus `.mokuro`, no html.

## Header (owner's rules)
Wide: title, switch beside it, buttons at the right edge. Narrower: the switch drops to a second line. If the buttons don't fit beside the title, the title has its own line and the switch is never on it. Buttons always end at the right edge, nothing is hidden, and nothing moves when switching Local/Colab (status width and bold text are reserved). `App.svelte` measures this (`stacked`). When the switch has its own second line, Generate all sits on it at the buttons' right edge (`generateInHeader`), only if it fits with its longer Colab wording reserved, so Local/Colab never moves it; otherwise it stays at the top of the shelf. Check changes in WebKitGTK, with the Setup button shown.

## Theme
`lib/theme.svelte.ts`: System / Light / Dark / Custom in the Display menu (brush button, `DisplayMenu.svelte`), choice kept in localStorage. System follows the OS. The window theme is only set for an explicit choice. Custom: background, text and highlight from the app's own picker (`ColorPicker.svelte`: CSS-gradient square and hue bar, no packages; the OS picker of `<input type=color>` differed per system, opened slowly as a separate window and ignored the app's theme) or a hex field. While dragging, colours apply at most once per frame and are saved on release; the other shades are mixed in CSS (`color-mix`), and the built-in theme of the same brightness (WCAG luminance of the background) supplies the rest (Ready green, error red, shadows) and the window theme. Logo is `src/assets/logo.svg`: a flat book (spine and cover, no label) on the left, 漫 over 管 (漫画管理, owner's choice) on the right (outlines, Zen Kaku Gothic New 500, normal proportions); outer edges form an exact square. `src-tauri/icons/icon.png` and `icon.ico` (Windows) are rendered from it.

## Legacy engine (our mokuro fork)
- Fork of GolyBidoof's mokuro rewrite (github.com/GolyBidoof/mokuro, 0.4.0, GPLv3): same detector, line crops and output as mokuro, with a parallel page pipeline, lazy mask refinement and CPU shards. Local clone: `~/projects/mokuro-fork`, branch `master`, pushed to github.com/nonsolvent/mokuro (remote `mine`; `origin` is GolyBidoof's). Its git identity is nonsolvent, set in that clone.
- Recognizer: `muscgab/manga-ocr-base-CPT-flex` (manga-ocr-base retrained: same network, 6,817-character vocabulary, aspect-kept input, greedy decoding; weights CC BY-NC-SA 4.0), run with the author's `manga-ocr-cpt` code (Apache-2.0). Fork files: `mokuro/recognizer.py`, `mokuro/stamp.py`. GolyBidoof's beam search is removed. manga-ocr's own clean-up (`post_process`) is applied so the text looks like the rest of a mokuro library.
- Best `.mokuro` and `.html` show the same text, as for Fast (owner's rule). The fork caps big text in the `.mokuro` at 40 px (`mokuro/size_cap.py`: `font_size`, with `font_size_raw` kept, and each quad's thickness about its centre line, tilt kept; the page cache keeps what was detected). Its `.html` is bokuno's viewer (template copied into `mokuro/legacy/overlay_generator.py`, owner's choice: Best and Fast look and work the same; `test_viewers.py` checks the copies match, so change bokuno's first) and lays lines out like Mokuro Reader (`mokuro/legacy/line_layout.py`, after bokuno's rules): each line on its quad, sized from the character step, one size per balloon; tilted lines stay tilted, as the reader draws them (only Fast writes them upright). mokuro's old page flowed a balloon at one size clamped to 12–32 and ignored `lines_coords`. `backend/tests/reader_parity/run.sh best` (real OCR on the CPU; `FORK_SRC` for a checkout) checks it in the real reader: same sizes and tilt, within 2 px.
- Pins: `cpu.txt`, `cuda.txt` and `base.txt` name the fork and `manga-ocr-cpt` by commit archive URL (`test_every_list_pins_the_same_fork_and_recognizer_commits`). `models.LEGACY_REPO/LEGACY_REVISION` match `mokuro.stamp` (`test_the_apps_legacy_model_pins_match_the_fork`). To update: commit in the fork, push, change the URLs, reinstall in `mokurovenv` from the URL, regenerate `ocr_sample/expected.json`. Windows and macOS builds need `--no-binary mokuro`. The fork's `pyproject.toml` lists the viewer's files: GitHub archives have no `.git` for setuptools_scm to find them.
- Pages and `.mokuro` carry `ocr_engine` (`id: mokuro-cpt`, model revision). Only pages of the same revision are resumed (fork, `ocr_engine.py`, `colab.is_cached`). Old `_ocr/` pages from mokuro 0.2.2 are never reused or deleted, except by Exclude.
- Processes on the CPU: the fork picks them by RAM (`get_default_cpu_processes`: one model copy on a 7 GB machine, plus one helper for page preparation). Legacy has no Pages at once setting.
- Tested: the sample pages through the manager on the owner's CPU (same boxes as mokuro 0.2.2, all text right, ~20 s with model load). Untested: real volumes (owner tests), NVIDIA, Colab, Mac, Windows, CPT-flex's own CUDA graph path (not used: the fork prepares crops in its helper processes).

## Performance notes
- `HF_HUB_OFFLINE=1` is set when models are cached, skipping network checks.
- Owner's machine: Ryzen 5675U 6c/12t, 7 GB RAM, no NVIDIA GPU. Must work on CPU. Parallel workers are unlikely to fit in RAM.
- The old manga-ocr batching measurements (`CPU_BATCH_SIZE`, 82 s → 65 s on 12 pages) no longer apply: the fork batches by itself. The fork with CPT-flex is not timed against mokuro 0.2.2 yet.

## Conventions
- Not a git repo; don't init or commit unless asked.
- Owner handles final timing and acceptance testing.
- Test only with generated files (like `backend/tests/ocr_sample`). Never read, copy or run anything on the owner's library (`~/Documents/manga`) or other real manga (owner's rule).
- Logs: `.mokuromanager/manager.log`, `.mokuromanager/ocr-worker.log`, `.mokuromanager/colab.log`. Development builds only (project folder): `.mokuromanager/jobs.log`, one line per job asked for, never cleared: what started it (Generate, Generate all, Retry on Colab, …), its model, the model chosen in Setup then and its saved copy (localStorage), flagged DIFFERENT when they disagree. Added to trace a job that once ran with Best while Setup showed Fast (cause not found yet).
