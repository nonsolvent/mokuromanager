#!/usr/bin/env bash
# A volume in the real Mokuro Reader and in its own .html: same lines, same size, same place.
# Imports through the reader's upload dialog, as a user would.
#
#   backend/tests/reader_parity/run.sh [fast|best]
#
# fast (default): bokuno's .mokuro and viewer; no line may be tilted. bokuno comes from the
#   fast-venv, or from a source checkout with BOKUNO_SRC.
# best: our mokuro fork's .mokuro and viewer; a line is tilted in both or in neither. The fork comes
#   from mokurovenv, or from a source checkout with FORK_SRC. Runs the real OCR on the CPU (~1 min).
#
# Needs a checkout of github.com/Gnathonic/mokuro-reader with `npm ci` done (default
# ~/projects/mokuro-reader, or MOKURO_READER) and Chromium (default /usr/bin/chromium, or
# CHROMIUM). Pages: the two OCR sample pages, plus a generated one with big sound effects, a tilted
# column and a horizontal line (make_page.py). Results and screenshots:
# .mokuromanager/reader-parity/<model>-out.
set -euo pipefail
model="${1:-fast}"
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../.." && pwd)"
reader="${MOKURO_READER:-$HOME/projects/mokuro-reader}"
chromium="${CHROMIUM:-/usr/bin/chromium}"
work="$root/.mokuromanager/reader-parity"
volume="$work/$model/Sample/巻 1"

rm -rf "$work/$model" "$work/$model-out"
mkdir -p "$volume"
cp "$root"/backend/tests/ocr_sample/pages/*.png "$volume/"
"$root/mokurovenv/bin/python" "$here/make_page.py" "$volume/003.png"
case "$model" in
  fast)
    PYTHONPATH="${BOKUNO_SRC:-}" "$root/.mokuromanager/fast-venv/bin/python" -c \
      'import sys; from bokuno import Bokuno; Bokuno().process_volume(sys.argv[1], html=True)' "$volume"
    kind=bokuno ;;
  best)
    HF_HUB_OFFLINE=1 PYTHONPATH="${FORK_SRC:-}" "$root/mokurovenv/bin/python" -m mokuro \
      --disable_confirmation=true --force_cpu=true "$volume" > "$work/best-ocr.log" 2>&1
    kind=mokuro ;;
  *) echo "usage: $0 [fast|best]" >&2; exit 2 ;;
esac
"$root/mokurovenv/bin/python" -c '
import sys, zipfile
from pathlib import Path
volume = Path(sys.argv[1])
with zipfile.ZipFile(volume.with_name(volume.name + ".cbz"), "w") as z:
    for page in sorted(volume.glob("*.png")):
        z.write(page, page.name)' "$volume"

cp "$here/bokuno-parity.spec.ts" "$reader/e2e/bokuno-parity.spec.ts"
trap 'rm -f "$reader/e2e/bokuno-parity.spec.ts"' EXIT
cd "$reader"
HTML_KIND="$kind" BOKUNO_VOLUME="$volume" BOKUNO_OUT="$work/$model-out" E2E_PORT="${E2E_PORT:-5198}" \
  E2E_CHROMIUM="$chromium" npx playwright test e2e/bokuno-parity.spec.ts --reporter=line --workers=1
