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

## Number volumes: a square outline around the chosen round button
- **Where:** `NumberDialog.svelte`, the naming choices ("<Title> - Volume N", "Volume N", Before/After). The selected option's round button has a square focus outline drawn over it.

## Number volumes: the first-number field's right edge
- **Where:** `NumberDialog.svelte`, the "First number" field (`.start`). Its up/down arrows sit against the right edge, and the field's rounded border there looks doubled and squeezed. Possibly the same cause as the cropped field above.

## Setup in a small window: buttons cut off at the right edge
- **Where:** `SetupDialog.svelte`. The buttons on the right (Remove, Enable, Change, Done) run past the dialog's right edge, so their right side is cut off. Likely the same cause as the slider covering the text.
