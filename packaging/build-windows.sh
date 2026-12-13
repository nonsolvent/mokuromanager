#!/bin/sh
# Builds release/mokuro-manager-x64-setup.exe in Docker, on Linux. Build caches stay in packaging/.cache.
set -eu
cd "$(dirname "$0")/.."
docker build -t mokuromanager-build - < packaging/Dockerfile
docker build -t mokuromanager-build-windows - < packaging/Dockerfile.windows
mkdir -p release packaging/.cache
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/cache/home -e CARGO_HOME=/cache/cargo -e CARGO_TARGET_DIR=/cache/target \
    -e UV_CACHE_DIR=/cache/uv -e UV_PYTHON_INSTALL_DIR=/cache/uv-python -e UV_NO_CONFIG=1 -e UV_LINK_MODE=copy \
    -v "$PWD:/src:ro" -v "$PWD/packaging/.cache:/cache" -v "$PWD/release:/out" mokuromanager-build-windows sh -euc '
    APP=/cache/app-windows
    rm -rf $APP/src $APP/src-tauri $APP/windows
    mkdir -p /cache/home $APP/src-tauri $APP/windows/backend
    cd $APP
    cp -r /src/src /src/index.html /src/package.json /src/package-lock.json /src/svelte.config.js /src/tsconfig.json /src/vite.config.ts .
    (cd /src/src-tauri && cp -r build.rs Cargo.toml Cargo.lock tauri.conf.json tauri.windows.conf.json capabilities icons src $APP/src-tauri/)

    # Python for Windows with the packages the manager needs. OCR packages are installed later, by the app.
    /opt/uv python install cpython-3.11.18-windows-x86_64-none cpython-3.11-linux-x86_64-gnu
    cp -r /cache/uv-python/cpython-3.11.18-windows-x86_64-none windows/python
    chmod -R u+w windows/python
    P=windows/python
    find $P -type l -delete  # uv adds a Linux-style link that leads nowhere
    rm -rf $P/tcl $P/include $P/libs $P/Scripts $P/Lib/test $P/Lib/idlelib $P/Lib/tkinter $P/Lib/turtledemo $P/Lib/ensurepip \
        $P/Lib/site-packages $P/DLLs/tcl*.dll $P/DLLs/tk*.dll $P/DLLs/_tkinter.pyd
    /opt/uv pip install --target $P/Lib/site-packages --python-platform x86_64-pc-windows-msvc --python-version 3.11 \
        --no-deps --only-binary :all: --no-binary yattag --no-binary bokuno --no-binary mokuro -r /src/backend/requirements/base.txt -r /src/backend/requirements/windows.txt
    rm -rf $P/Lib/site-packages/bin
    cp -r /src/backend/mokuro_backend /src/backend/requirements windows/backend/
    cp /opt/uv.exe windows/
    # Compiled here, so that the app writes nothing into its install folder and the uninstaller can empty it.
    find windows -name __pycache__ -prune -exec rm -r {} +
    PY=$(/opt/uv python find --managed-python cpython-3.11-linux-x86_64-gnu)
    "$PY" -m compileall -q -j 0 --invalidation-mode unchecked-hash windows/backend windows/python/Lib || true
    du -sh windows/python; find windows -type f | wc -l

    npm ci --no-audit --no-fund
    # tauri-build 2.6 looks for this DLL in the folder layout of older Cargo versions and fails
    # if that folder is missing, so create it and package the DLL as a resource instead.
    T=/cache/target/x86_64-pc-windows-gnu/release
    mkdir -p $T/build/build
    (cd src-tauri && cargo fetch --locked --target x86_64-pc-windows-gnu)
    V=$(sed -n "/^name = \"webview2-com-sys\"/{n;s/version = \"\(.*\)\"/\1/p}" src-tauri/Cargo.lock)
    cp /cache/cargo/registry/src/*/webview2-com-sys-$V/x64/WebView2Loader.dll windows/
    rm -rf $T/bundle
    npx tauri build --target x86_64-pc-windows-gnu
    cp /cache/target/x86_64-pc-windows-gnu/release/bundle/nsis/*-setup.exe /out/.new-setup.exe
    mv /out/.new-setup.exe /out/mokuro-manager-x64-setup.exe
'
ls -lh release/
