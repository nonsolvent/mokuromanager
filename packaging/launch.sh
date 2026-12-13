#!/bin/sh
# Starts the backend of the installed app. The first time, and when an update needs
# other packages, it installs Python and the basics. Progress goes to the UI as JSON
# lines on stdout. Requests the UI sends meanwhile wait in stdin for the manager.
set -u
HERE=$(dirname "$(readlink -f "$0")")
DATA=$MOKUROMANAGER_DATA
UV="$HERE/uv"
PINS="$HERE/backend/requirements/base.txt"
BASE="$DATA/envs/base"
NEW="$DATA/envs/.new-base"

say() {
    printf '{"event": "prepare", "data": {"text": "%s"}}\n' "$(printf %s "$1" | tr -d '\000-\037"\\')"
}

uv_step() {
    # uv is stopped if the app closes, so it can't collide with the next launch.
    env -u PYTHONPATH -u VIRTUAL_ENV UV_CACHE_DIR="$DATA/uv-cache" UV_PYTHON_INSTALL_DIR="$DATA/python" \
        UV_NO_CONFIG=1 UV_HTTP_TIMEOUT=120 "$UV" "$@" </dev/null >"$DATA/prepare.out" 2>&1 &
    pid=$!
    ( while kill -0 $$ 2>/dev/null && kill -0 $pid 2>/dev/null; do sleep 1; done; kill $pid 2>/dev/null ) >/dev/null 2>&1 &
    shown=""
    while kill -0 $pid 2>/dev/null; do
        # The size keeps moving during one long download, when uv prints nothing.
        line="$(tail -n 1 "$DATA/prepare.out" | sed 's/^ *//') ($(du -sm "$DATA/uv-cache" 2>/dev/null | cut -f1) MB so far)"
        if [ "$line" != "$shown" ]; then say "$line"; shown=$line; fi
        sleep 1
    done
    wait $pid
    code=$?
    cat "$DATA/prepare.out" >&2
    [ $code -eq 0 ] && return
    say "FAILED $(tail -n 1 "$DATA/prepare.out")"
    exit 1
}

mkdir -p "$DATA/envs" && cd "$DATA" || exit 1
wanted=$(cksum < "$PINS")
if [ "$(cat "$BASE/.installed" 2>/dev/null)" != "$wanted" ]; then
    rm -rf "$NEW" "$DATA"/uv-cache/sdists-* "$DATA"/uv-cache/builds-*  # unfinished builds would be continued
    # An update starts from a copy of the current base, so only what changed is downloaded.
    # The copy is changed and only then replaces the old one, as a fresh install would.
    if "$BASE/bin/python" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))' 2>/dev/null &&
        cp -a "$BASE" "$NEW" 2>/dev/null; then
        say "Updating the basic packages"
    else
        rm -rf "$NEW"
        say "Installing Python"
        uv_step venv --relocatable --managed-python --python 3.11 "$NEW"
        say "Installing the basic packages"
    fi
    # sync: exactly the listed packages (no dependency resolution), and removes the ones no longer listed.
    uv_step pip sync --python "$NEW/bin/python" "$PINS"
    printf '%s' "$wanted" > "$NEW/.installed"
    rm -rf "$BASE"
    mv "$NEW" "$BASE"
    rm -rf "$DATA/uv-cache"
fi
rm -f "$DATA/prepare.out"

export PYTHONPATH="$HERE/backend" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
export MOKUROMANAGER_MODELS="$DATA/models" HF_HOME="$DATA/models/huggingface"
exec "$BASE/bin/python" -m mokuro_backend.manager --data "$DATA" \
    --config "${XDG_CONFIG_HOME:-$HOME/.config}/mokuromanager/config.json" \
    --default-library "$(dirname "${APPIMAGE:-$HOME/x}")/manga" --uv "$UV"
