#!/bin/sh
# Builds release/mokuro-manager-arm64.dmg. Runs on an Apple Silicon Mac with Xcode's command line tools, Rust and Node.
# GitHub does this in .github/workflows/macos.yml. Build caches stay in packaging/.cache.
set -eu
cd "$(dirname "$0")/.."
SRC=$PWD
CACHE=$SRC/packaging/.cache
APP=$CACHE/app-macos
export UV_CACHE_DIR="$CACHE/uv" UV_PYTHON_INSTALL_DIR="$CACHE/uv-python" UV_NO_CONFIG=1 UV_LINK_MODE=copy
export CARGO_TARGET_DIR="$CACHE/target-macos" MACOSX_DEPLOYMENT_TARGET=13.0
rm -rf "$APP"
mkdir -p "$APP/src-tauri" "$APP/macos/backend" release
cp -R src index.html package.json package-lock.json svelte.config.js tsconfig.json vite.config.ts "$APP/"
(cd src-tauri && cp -R build.rs Cargo.toml Cargo.lock tauri.conf.json tauri.macos.conf.json capabilities icons src "$APP/src-tauri/")
cd "$APP"

curl -fsSL https://github.com/astral-sh/uv/releases/download/0.13.8/uv-aarch64-apple-darwin.tar.gz | tar -xz --strip-components 1 -C macos
rm -f macos/uvx

# Python with the packages the manager needs. OCR packages are installed later, by the app.
macos/uv python install --no-bin cpython-3.11.18-macos-aarch64-none
cp -R "$UV_PYTHON_INSTALL_DIR/cpython-3.11.18-macos-aarch64-none" macos/python
chmod -R u+w macos/python
P=macos/python
L=$P/lib/python3.11
find $P -type l -delete
rm -rf $P/include $P/share $P/lib/pkgconfig $P/lib/tcl* $P/lib/tk* $P/lib/itcl* $P/lib/thread* $P/lib/libtcl* $P/lib/libtk* \
    $L/test $L/idlelib $L/tkinter $L/turtledemo $L/ensurepip $L/config-3.11-darwin $L/lib-dynload/_tkinter* $L/site-packages
find $P/bin -type f ! -name python3.11 -delete
macos/uv pip install --target $L/site-packages --python-platform aarch64-apple-darwin --python-version 3.11 \
    --no-deps --only-binary :all: --no-binary yattag --no-binary bokuno --no-binary mokuro -r "$SRC/backend/requirements/base.txt"
rm -rf $L/site-packages/bin
cp -R "$SRC/backend/mokuro_backend" "$SRC/backend/requirements" macos/backend/
# Compiled here, so that the app writes nothing into its own folder, which would break its signature.
find macos -name __pycache__ -prune -exec rm -r {} +
# This Python must not cache the modules it loads itself: compileall would keep those files, and they get rewritten later.
PYTHONDONTWRITEBYTECODE=1 $P/bin/python3.11 -m compileall -q -j 0 --invalidation-mode unchecked-hash macos/backend $L || true
du -sh macos/python

npm ci --no-audit --no-fund
rm -rf "$CARGO_TARGET_DIR/release/bundle"
CI=true npx tauri build
B=$CARGO_TARGET_DIR/release/bundle
cp "$B"/dmg/*.dmg "$SRC/release/mokuro-manager-arm64.dmg"
ls -lh "$SRC/release/"
