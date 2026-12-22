export XDG_RUNTIME_DIR=/tmp/rt WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman LIBGL_ALWAYS_SOFTWARE=1; mkdir -m700 -p $XDG_RUNTIME_DIR
sway -c /dev/null >/tmp/sway.log 2>&1 &
for i in $(seq 50); do ls $XDG_RUNTIME_DIR/wayland-* >/dev/null 2>&1 && break; sleep 0.2; done
export WAYLAND_DISPLAY=$(basename $(ls $XDG_RUNTIME_DIR/wayland-[0-9] | head -1)); export SWAYSOCK=$(ls $XDG_RUNTIME_DIR/sway-ipc.* | head -1)
swaymsg -t get_outputs | grep -m1 '"name"'
ffmpeg -loglevel error -f lavfi -i testsrc=duration=5:size=320x240:rate=10 /tmp/t.mp4 2>/dev/null || echo "sin ffmpeg"
SOCK=/tmp/v.sock
OPTS="load-scripts=no ytdl=no no-audio idle=yes loop-file=inf hwdec=auto-safe panscan=1.0 saturation=-100 osc=no osd-level=0 sub-auto=no input-default-bindings=no input-vo-keyboard=no input-cursor=no cursor-autohide=no stop-screensaver=no sub-color=1/1/1 sub-border-color=0/0/0 input-ipc-server=$SOCK"
mpvpaper -o "$OPTS" '*' av://lavfi:color=c=black >/tmp/mp.log 2>&1 &
MP=$!; sleep 6
echo "mpvpaper vivo: $(kill -0 $MP 2>/dev/null && echo si || echo no)"; echo "socket: $(ls $SOCK 2>&1)"
echo "--- log"; head -15 /tmp/mp.log
if [ -S $SOCK ]; then
 echo '{"command":["loadfile","/tmp/t.mp4","replace"]}' | socat - $SOCK
 sleep 3; echo '{"command":["get_property","path"]}' | socat - $SOCK
 echo '{"command":["get_property","saturation"]}' | socat - $SOCK
fi
echo "--- capa"; swaymsg -t get_tree | grep -c 'mpvpaper' ; swaymsg -r -t get_outputs | head -0
kill $MP 2>/dev/null; pkill sway
