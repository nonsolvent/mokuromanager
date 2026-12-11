#!/bin/sh
# Builds release/mokuro-manager-x86_64.AppImage in Docker. Build caches stay in packaging/.cache.
set -eu
cd "$(dirname "$0")/.."
docker build -t mokuromanager-build - < packaging/Dockerfile
mkdir -p release packaging/.cache
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/cache/home -e CARGO_HOME=/cache/cargo -e CARGO_TARGET_DIR=/cache/target \
    -v "$PWD:/src:ro" -v "$PWD/packaging/.cache:/cache" -v "$PWD/release:/out" mokuromanager-build sh -euc '
    mkdir -p /cache/home /cache/app
    cd /cache/app
    rm -rf src src-tauri
    cp -r /src/src /src/index.html /src/package.json /src/package-lock.json /src/svelte.config.js /src/tsconfig.json /src/vite.config.ts .
    mkdir src-tauri
    (cd /src/src-tauri && cp -r build.rs Cargo.toml Cargo.lock tauri.conf.json capabilities icons src /cache/app/src-tauri/)
    npm ci --no-audit --no-fund
    npx tauri build --no-bundle
    D=/tmp/AppDir
    S=$D/usr/share/mokuromanager
    mkdir -p $D/usr/bin $S/backend
    cp /cache/target/release/mokuromanager $D/usr/bin/
    cp /src/packaging/AppRun $D/
    cp /src/packaging/launch.sh /opt/uv $S/
    cp -r /src/backend/mokuro_backend /src/backend/requirements $S/backend/
    find $S -name __pycache__ -prune -exec rm -r {} +
    cp /src/packaging/mokuromanager.desktop $D/
    cp /src/src-tauri/icons/icon.png $D/mokuromanager.png
    ln -s mokuromanager.png $D/.DirIcon
    chmod -R u+w,a+rX $D
    ARCH=x86_64 /opt/appimagetool --appimage-extract-and-run --no-appstream --runtime-file /opt/runtime $D /out/.new.AppImage
    # A rename also works while the old version is running.
    mv /out/.new.AppImage /out/mokuro-manager-x86_64.AppImage
'
ls -lh release/
