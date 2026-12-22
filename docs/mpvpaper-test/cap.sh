export XDG_RUNTIME_DIR=/tmp/rt WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman LIBGL_ALWAYS_SOFTWARE=1; mkdir -m700 -p $XDG_RUNTIME_DIR
sway -c /dev/null >/tmp/sway.log 2>&1 &
for i in $(seq 50); do ls $XDG_RUNTIME_DIR/wayland-[0-9] >/dev/null 2>&1 && break; sleep 0.2; done
export WAYLAND_DISPLAY=$(basename $(ls $XDG_RUNTIME_DIR/wayland-[0-9] | head -1)); export SWAYSOCK=$(ls $XDG_RUNTIME_DIR/sway-ipc.* | head -1)
ffmpeg -loglevel error -f lavfi -i testsrc=duration=30:size=640x360:rate=10 /tmp/t.mp4
grim /tmp/antes.png
mpvpaper -o "no-audio idle=yes loop-file=inf panscan=1.0 saturation=-100 osc=no input-ipc-server=/tmp/v.sock" '*' av://lavfi:color=c=black >/tmp/mp.log 2>&1 &
sleep 4; echo '{"command":["loadfile","/tmp/t.mp4","replace"]}' | socat - /tmp/v.sock >/dev/null; sleep 4
grim /tmp/despues.png
python3 - <<'PY'
from PIL import Image
for n in ("antes","despues"):
    im=Image.open(f"/tmp/{n}.png").convert("RGB"); px=list(im.getdata())
    colores=len(set(px)); gris=sum(1 for r,g,b in px if abs(r-g)<4 and abs(g-b)<4)/len(px)
    print(n, im.size, "colores distintos:", colores, "fraccion en gris: %.2f"%gris)
PY
pkill sway
