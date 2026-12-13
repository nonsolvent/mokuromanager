# To do

## Test on a real Mac
- [ ] **Mokuro Reader, direct import:** make Chrome the default browser, use Open in Mokuro Reader and confirm the import. The volume should appear in the website's catalog and open. Repeat with Firefox. The browser may ask for access to this device. Both worked on Linux, but not yet tested on a Mac.
- [ ] **Mokuro Reader with Export ZIP:** in Safari, upload an exported ZIP at reader.mokuro.app. The pages and the text should both be there. The app tells Safari users to do this, so if it doesn't work, change the message in `open_link` (`reader.py`) and the README. The website's part can be tried on any computer.

## App
- [ ] **Legacy engine = our mokuro fork with CPT-flex: finish the switch.** Done locally (see AGENTS.md, "Legacy engine"). Fork pushed (github.com/nonsolvent/mokuro, `master`). Owner tested it locally and on Colab (T4): works. Left: the Mac OCR job and the Windows VM.
