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
  - `colab.py`: sign-in, Colab machine lifecycle, uploads. `colab_worker.py`: runs on the Colab machine only.
  - `models.py`: model check and download, no torch. `protocol.py`: NDJSON channel.
- `backend/tests/`: pytest.
- Root `*.py` (`window.py`, `move_files.py`, ...): original Tk app. Reference for behaviour; not used by the new app.
- `mokurovenv/`: reused 7 GB venv (CUDA torch, runs on CPU when no GPU). `create/`: old, unused.

## Commands
- Python: `mokurovenv/bin/python` (uv CPython 3.11.18; bin/python3 is a symlink to it).
- Tests: `mokurovenv/bin/python -m pytest backend/tests -q -p no:cacheprovider`
- Types: `npx svelte-check --tsconfig ./tsconfig.json`
- App: `npm run tauri dev`. UI only: `npm run dev`, `?scenario=busy|empty|setup|conflict|colab`.
- Add Python deps: `uv pip install --python mokurovenv/bin/python <pkg>`. Do not recreate the venv.
- Shell is zsh: unquoted `$VAR` does not word-split.

## Invariants
- The manager must never import torch, transformers, or `mokuro` (its `__init__` pulls torch). `test_manager_stays_free_of_torch` enforces this.
- Do not edit site-packages. Extend mokuro by subclassing in `ocr_engine.py`.
- No quantized or ONNX models: owner rejected them. OCR text must match mokuro's original pipeline.
- Keep both outputs: `<vol>.mokuro` and `<vol>.html` (`as_one_file=True`), both written beside the volume folder. `Read` opens the html.
- `manga/` layout must match the original app. Any change to `file_import.py` rules needs owner approval.
- Protocol stdout: `Channel()` dups fd 1 and points fd 1 at stderr. Never write protocol data any other way. Worker stderr goes to a log file, never an undrained pipe.
- Cancel = kill worker. Resume relies on mokuro's per-page `_ocr/<vol>/*.json`.
- Only `temp/imports/` is ours to delete. Legacy dirs in `temp/` stay untouched.

## AppImage
- Build: `packaging/build.sh` → `release/`. Docker on Ubuntu 22.04 for old glibc. WebKitGTK is not bundled (owner's choice); `AppRun` checks for it and shows the install command.
- `layout.py` has the two modes: `--root` (project folder, as always) and installed (`managed`). `MOKUROMANAGER_LAUNCHER`, set by `AppRun`, makes the shell start `launch.sh`, which installs the `base` env and then execs the manager.
- Envs in `~/.local/share/mokuromanager/envs`: `base` (manager, `finish.py`; no torch), `local` (CPU or CUDA torch), `colab`. Built in `.new-*`, checked, then renamed. `.installed` holds a hash of the package lists; a mismatch offers Update.
- `backend/requirements/*.txt` mirror `mokurovenv` (opencv is the headless build). Regenerate after changing it; `test_installer.py` checks. Colab uses `cuda.txt`.
- `finish.py` writes `.mokuro`/`.html` after Colab with mokuro's code but stubbed torch modules. Output tested identical.
- Library path is in the config from first launch on. A missing library is reported, never recreated.
- JS `@tauri-apps/*` must stay on the same minor as the Rust crates, or `tauri build` fails. Crates are held back by Debian's Rust 1.85.
- Tested: full first launch, Colab tool and CPU setup, OCR output identical to `mokurovenv`. Untested: NVIDIA setup (no GPU here).

## Colab (`Processing: Local | Colab`)
- Status: the owner ran one volume on a real free T4 from the AppImage: it worked, with about 1.5 min for the package install. Keeping the machine for the session, the crash watcher and replacing a removed machine came later and are only tested with a fake CLI (`test_colab.py`). Don't run or upload anything to real Colab unasked.
- Uses Google's `google-colab-cli` 0.8.1 as a subprocess. It needs Python 3.12, so it lives in `.mokuromanager/colab-venv`. Reinstall: `uv venv --python 3.12 .mokuromanager/colab-venv && uv pip install --python .mokuromanager/colab-venv/bin/python google-colab-cli==0.8.1`. `colab.py` matches its output text, so re-read its source before upgrading.
- Google sign-in only, with a pasted code (the CLI has no redirect flow). The token is in the system keyring. The CLI runs with `HOME=.mokuromanager/colab-home`.
- Free tier only: always a T4. No SSH, which free Colab disallows.
- Flow: `new` → install the local package versions in a 3.11 venv → upload missing pages as ZIP parts → `exec` streams each page's JSON back → saved to `_ocr` → `finish.py` writes `.mokuro` and `.html`.
- The machine stays on until the app closes (owner's choice), so later volumes skip the install. It is also stopped on cancel, on failure, on sign-out and by the Shut down button. App exit stops it from a detached process, since the shell kills the manager after 200 ms. A second detached process waits for the manager's PID to vanish, which covers crashes. A machine Google removed while idle is noticed with `colab status` and replaced. No keep-alive pings: don't add any. Leftovers are stopped at next start. Never kill `colab new`: its machine would be orphaned.
- Live log (`colab.log` events, last 300 lines) plus `colab.alive` heartbeats every 5 s during install and OCR. `SILENCE_SECONDS` without either = connection lost; `STUCK_SECONDS` of heartbeats only = stuck. Starting a machine and uploading send no heartbeats and are limited by `COMMAND_SECONDS`.
- Unaccepted Colab terms can't be told apart from no free machine (same HTTP 502-504). `MaybeTermsError` says so and offers to open Colab.
- A Colab failure also pauses waiting Colab jobs. The user picks Retry on Colab or Finish locally; never fall back to the CPU automatically.

## Import rules (`file_import.py`, verified against the original)
- Top-level dir or archive stem → `manga/<name>`.
- Nested dir at any depth → `manga/<parent.name>/<name>` (deep trees flatten; `A/B/C` → `manga/B/C`).
- Only files directly in each dir are placed; `rmtree` on an existing dest first.
- Order: temp shallow, temp nested, dropped shallow, dropped nested.
- Loose non-archive files → one `manga/unnamed_volume_<8hex>/`.
- Archives inside dropped folders are also extracted, and also copied as files. `.cbz` is a loose file.
- Sources are copied; extracted files are moved.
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
Volume = dir directly holding an image (jpg/jpeg/png/gif/bmp/webp); mokuro only OCRs jpg/jpeg/png/webp. Generate is off if `.mokuro` exists. Read needs `.html`. Export needs `.mokuro`. Export contains the folder plus `.mokuro`, no html.

## Theme
`lib/theme.svelte.ts`: follows the system until toggled, choice kept in localStorage. The window theme is only set for an explicit choice. Logo is `src/assets/logo.svg`: a flat book (spine and cover, no label) on the left, 漫 over 経 on the right (outlines, Zen Kaku Gothic New 500, normal proportions); outer edges form an exact square. `src-tauri/icons/icon.png` is rendered from it.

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
