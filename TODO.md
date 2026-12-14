# To do

## Test on a real Mac
- [ ] **Mokuro Reader, direct import:** make Chrome the default browser, use Open in Mokuro Reader and confirm the import. The volume should appear in the website's catalog and open. Repeat with Firefox. The browser may ask for access to this device. Both worked on Linux, but not yet tested on a Mac.
- [ ] **Mokuro Reader with Export ZIP:** in Safari, upload an exported ZIP at reader.mokuro.app. The pages and the text should both be there. The app tells Safari users to do this, so if it doesn't work, change the message in `open_link` (`reader.py`) and the README. The website's part can be tried on any computer.

## macOS walkthrough (test script)
- [x] **Fix the steps that click labels the Setup dialog no longer shows.** Solved: `close_setup()` clicks whichever button shows; the full walkthrough passed on `62e95da`. Run 9 (pictures from `66da525`) failed steps 22, 29, 37 and 39; the app was fine, the script looked for the wrong text. Pictures: `packaging/.cache/mac-walkthrough/slideshow-run9`.
  - Steps 22 (`walkthrough.py:477`) and 29 (`:547`) click `"Close"`. After enabling a part, `touched` is set and Setup's button reads `"Done"` (`SetupDialog.svelte:183`); `"Close"` only shows while nothing was touched.
  - Step 37 (`:647`, `:654`) expects step 36 to have left Setup open. With only steps 37-43 selected in `steps.txt`, `"Change"` is not on screen. Open Setup at the start of the step; its final button is `"Close"` when nothing was touched (the folder change doesn't set `touched`) or `"Done"` when step 36's Update ran.
  - Step 39 (`:684`) clicks `"Skip for now"`, which only appears on a first visit with nothing installed (`firstVisit && nothingYet && app.managed`). Its two Removes set `touched`, so the button is `"Done"`.
  - Fix: one helper that clicks whichever of `Continue in background` / `Done` / `Skip for now` / `Close` is showing, used by these steps; `recover()` already lists the same labels (`:748`). Leave `:387` alone (the Info dialog's `Close` still exists).
  - Then rerun 22, 29, 37-39 on `macos-test` (only what failed) and check the report; a full run before a release.
- [x] **Review the rest of `walkthrough.py` for label-based clicks.** Solved: every step passed in the full run on `62e95da`. The 0.4.0 dialog change (title/buttons pinned, only the middle scrolls) and `touched` may have made other `app.click`/`find` targets stale; compare them with the current components before the next full run.

## App
- [ ] **Legacy engine = the mokuro fork with CPT-flex: finish the switch.** Done locally (see AGENTS.md, "Legacy engine"). Fork pushed (github.com/nonsolvent/mokuro, `master`). Owner tested it locally and on Colab (T4): works. Left: the Mac OCR job and the Windows VM.
- [ ] **AMD GPU support.** In principle for Best, maybe for Fast. Today local OCR uses only the CPU or an NVIDIA GPU.
  - Best: PyTorch has ROCm builds for Linux (a third `local` variant beside CPU and CUDA). Check which Radeon cards and ROCm versions work, and whether the fork's CUDA-only paths fall back cleanly. For Windows, check whether AMD's ROCm builds of PyTorch are ready by then.
  - Fast: ONNX Runtime has an AMD (MIGraphX) build for Linux and DirectML for Windows (`onnxruntime-directml`, any DirectX 12 GPU). bokuno would need to pick that provider.
  - Testable here: the owner's Ryzen 5675U has an integrated Radeon (Barcelo, Vega, gfx90c). ROCm doesn't officially support it (people use `HSA_OVERRIDE_GFX_VERSION=9.0.0`), and it shares the 7 GB of memory, so check it is faster than the CPU at all. A dedicated Radeon is untested.
