# Known bugs

## "Your library folder wasn't found" may stay after the folder is back
- **Seen:** on GitHub's Mac, walkthrough step "The library folder is missing". Probably not specific to the Mac.
- **Steps:** close the app, rename the library folder, open the app. The message appears, as it should. Put the folder back and return to the window.
- **Expected:** the message goes away and the volumes return.
- **Actual:** the message stayed until the app was opened a second time. No files were affected.
- **Where:** the window's `focus` handler in `start()` in `src/lib/store.svelte.ts` is what looks for the folder again.
- **Not confirmed:** in every test so far, the script failed to bring the app back to the front, so its window never got the focus again. Try it by hand first.
- **Idea:** also check every few seconds while the folder is missing.

## A message can cover an open menu
- **Seen:** on GitHub's Mac. Error messages at the bottom left stay until dismissed and lie on top of a volume's menu.

## A damaged archive may be imported in part
- **Where:** `extract_zip` and `extract_rar` in `file_import.py`. If unpacking fails halfway, the pages unpacked so far are still imported, next to the error message. On a Mac, `unpack_with_macos` already avoids this.
- Changing this is a change to the import rules, so it needs the owner's approval.
