FROM debian:trixie-slim
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends sway mpv dbus python3 python3-gi gir1.2-gtk-3.0 gir1.2-gtklayershell-0.1 libgtk-layer-shell0 procps ca-certificates wayland-utils && (apt-get install -y --no-install-recommends mpvpaper || echo NOMPVPAPER) && rm -rf /var/lib/apt/lists/*
