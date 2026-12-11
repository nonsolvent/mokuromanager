# Ubuntu 22.04, so the app runs on anything with glibc 2.35 or newer.
FROM ubuntu:22.04
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential ca-certificates curl file libssl-dev libwebkit2gtk-4.1-dev librsvg2-dev pkg-config xz-utils \
    && rm -rf /var/lib/apt/lists/*
ENV RUSTUP_HOME=/opt/rustup CARGO_HOME=/opt/cargo PATH=/opt/cargo/bin:/opt/node/bin:$PATH
RUN curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain stable && chmod -R a+rwX /opt/cargo /opt/rustup
RUN mkdir /opt/node && curl -fsSL https://nodejs.org/dist/v22.20.0/node-v22.20.0-linux-x64.tar.xz | tar -xJ -C /opt/node --strip-components=1
RUN curl -fsSL https://github.com/astral-sh/uv/releases/download/0.13.8/uv-x86_64-unknown-linux-musl.tar.gz | tar -xz -C /opt \
    && mv /opt/uv-x86_64-unknown-linux-musl/uv /opt/uv
RUN curl -fsSL -o /opt/appimagetool https://github.com/AppImage/appimagetool/releases/download/1.9.0/appimagetool-x86_64.AppImage \
    && curl -fsSL -o /opt/runtime https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64 \
    && chmod 755 /opt/appimagetool
RUN apt-get update && apt-get install -y --no-install-recommends desktop-file-utils binutils && rm -rf /var/lib/apt/lists/*
