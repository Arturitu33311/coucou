set -u
export XDG_RUNTIME_DIR=/tmp/rt LANG=C.UTF-8 HOME=/tmp/home; mkdir -m700 -p $XDG_RUNTIME_DIR $HOME
export XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=KDE WAYLAND_DISPLAY=wayland-kw QT_QPA_PLATFORM=offscreen
export WEBKIT_DISABLE_COMPOSITING_MODE=1 WEBKIT_DISABLE_DMABUF_RENDERER=1 GDK_BACKEND=wayland LIBGL_ALWAYS_SOFTWARE=1 NO_AT_BRIDGE=1
(cd /w/windows/dist && python3 -m http.server 1420 >/tmp/http.log 2>&1 &)
KWIN_COMPOSE=Q kwin_wayland --virtual --no-lockscreen --socket wayland-kw --width 1280 --height 720 >/tmp/kw.log 2>&1 &
for i in $(seq 50); do [ -e $XDG_RUNTIME_DIR/wayland-kw ] && break; sleep 0.2; done; sleep 2
mkdir -p /w/windows/target/release && touch /w/windows/target/release/coucou-hook
timeout 60 /tgt/debug/coucou >/tmp/app.log 2>&1 &
sleep 25
echo "--- app.log"; grep -v "^$" /tmp/app.log | tail -25
echo "--- coucou log files"; find $HOME -name "*.log" 2>/dev/null | head
for f in $(find $HOME -name "*.log" 2>/dev/null | head -3); do echo "== $f"; tail -25 $f; done
python3 /h/appcheck.py; echo "--- fin"
