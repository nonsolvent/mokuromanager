# Known bugs

## A message can cover an open menu
- **Seen:** on GitHub's Mac. Error messages at the bottom left stay until dismissed and lie on top of a volume's menu.

## A damaged archive may be imported in part
- **Where:** `extract_zip` and `extract_rar` in `file_import.py`. If unpacking fails halfway, the pages unpacked so far are still imported, next to the error message. On a Mac, `unpack_with_macos` already avoids this.
- Changing this is a change to the import rules, so it needs the owner's approval.

## Number volumes: the first-number field looks cropped
- **Where:** `NumberDialog.svelte`, the "First number" field (`.start`). Its position cuts it off a little.

## Setup in a small window: the slider covers the text
- **Where:** `SetupDialog.svelte`. In a small window the slider sits on top of the text instead of making room for it.

## Dragging a selection downwards scrolls past the last volume
- **Where:** the drag rectangle's edge scrolling in `App.svelte`. The view goes below the last volume while dragging and jumps back when the mouse is released.
