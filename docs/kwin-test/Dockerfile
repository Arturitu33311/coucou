FROM debian:trixie-slim
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends kwin-wayland dbus dbus-x11 weston libglib2.0-bin python3 python3-gi mpv qdbus-qt6 xwayland kde-cli-tools procps ca-certificates \
    && rm -rf /var/lib/apt/lists/*
