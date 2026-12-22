FROM coucou-sway
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates meson ninja-build pkg-config gcc libmpv-dev libwayland-dev wayland-protocols libegl-dev libgles-dev libglvnd-dev mpv && rm -rf /var/lib/apt/lists/*
RUN git clone --depth 1 https://github.com/GhostNaN/mpvpaper /src && cd /src && meson setup build --prefix=/usr 2>&1 | tail -5 && ninja -C build 2>&1 | tail -5 && ninja -C build install && which mpvpaper
