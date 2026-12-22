import os, subprocess, sys, time, re, threading, json
from pathlib import Path
sys.path.insert(0, "/src/linux-wallpaper")
import rotacion as r
from gi.repository import Gio, GLib

RUN = Path(os.environ["XDG_RUNTIME_DIR"])
r.RUN = RUN
env = dict(os.environ, WAYLAND_DISPLAY="wayland-kw", XDG_SESSION_TYPE="wayland", XDG_CURRENT_DESKTOP="KDE", QT_QPA_PLATFORM="offscreen")
kw = subprocess.Popen(["kwin_wayland", "--virtual", "--no-lockscreen", "--socket", "wayland-kw", "--width", "1280", "--height", "720"],
                      env=dict(env, KWIN_COMPOSE="Q"), stdout=open("/tmp/kw.log","w"), stderr=subprocess.STDOUT, text=True)
for _ in range(100):
    if (RUN / "wayland-kw").exists(): break
    time.sleep(0.2)
else:
    print("kwin no arrancó"); sys.exit(1)
time.sleep(2)
print("KWIN UP", kw.poll())

events = []
def own(name, xml, method_handler):
    info = Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0]
    def call(c, snd, path, iface, meth, params, inv):
        method_handler(meth, params.unpack()); inv.return_value(None)
    Gio.bus_own_name(Gio.BusType.SESSION, name, Gio.BusNameOwnerFlags.NONE,
                     lambda c, n: c.register_object("/", info, call, None, None), None, None)
own("probe.Test", '<node><interface name="probe.If"><method name="Dump"><arg type="s" direction="in" name="v"/></method></interface></node>',
    lambda m, a: events.append(("dump", a[0])))
own("fr.louisraille.CoucouTest", '<node><interface name="fr.louisraille.Coucou.Desktop"><method name="Visible"><arg type="b" direction="in" name="v"/></method></interface></node>',
    lambda m, a: events.append(("visible", a[0])))
threading.Thread(target=GLib.MainLoop().run, daemon=True).start()
r.escuchar_cubierta()
time.sleep(1)

def load(name, text):
    ok = r.cargar_kwin(name, text)
    print("load", name, ok); return ok

def dump():
    events[:] = [e for e in events if e[0] != "dump"]
    dump.n = getattr(dump, "n", 0) + 1
    load("probe%d" % dump.n, open("/src/probe.js").read())
    for _ in range(60):
        d = [e for e in events if e[0] == "dump"]
        if d: break
        time.sleep(0.2)
    return d[-1][1] if d else "(sin respuesta)"

def last(kind):
    v = [e[1] for e in events if e[0] == kind]; return v[-1] if v else None

# 1) script del reproductor/visibilidad (Rust) — responde a nuestro nombre de bus
txt = open("/dump/player.js").read().replace(':1.7', "fr.louisraille.CoucouTest")
# 'callDBus' acepta un nombre bien conocido
load("coucou-desktop", txt)
time.sleep(1)
print("visible sin ventanas:", last("visible"))

# 2) un cliente Wayland normal tapa el escritorio
shm = subprocess.Popen(["weston-simple-shm"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(3)
print("visible con ventana normal:", last("visible"))
print(dump())
shm.terminate(); shm.wait(); time.sleep(2)
print("visible tras cerrarla:", last("visible"))

# 3) video de Coucou (mpv con app-id) -> debajo, sin borde, geometría
vid = subprocess.Popen(["mpv", "--no-config", "--no-audio", "--vo=null" if False else "--vo=gpu", "--gpu-context=wayland", "--idle=yes", "--force-window=yes",
                        "--wayland-app-id=coucou-video", "--title=Coucou video", "--no-border", "--keep-open=yes"],
                       env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
time.sleep(4)
print("mpv vivo:", vid.poll() is None)
print(dump())
vid.terminate(); vid.wait()

# 4) fondo rotativo (rotacion.py): script_kwin por pid
bg = subprocess.Popen(["mpv", "--no-config", "--no-audio", "--idle=yes", "--force-window=yes", "--wayland-app-id=coucou-fondo", "--keep-open=yes"],
                      env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(3)
print("bg vivo:", bg.poll() is None)
load("coucou-fondo-t", r.script_kwin(bg.pid, 0, 0, 640, 360))
time.sleep(1.5)
print(dump())
print(dump())

# 5) cubierta: una ventana grande tapa >=85%
load("coucou-fondo-cubierta", r.script_cubierta(0, 0, 1280, 720))
time.sleep(1)
print("cubierto sin ventanas:", r._W["cubierto"])
shm = subprocess.Popen(["mpv", "--no-config", "--no-audio", "--idle=yes", "--force-window=yes", "--keep-open=yes", "--wayland-app-id=grande", "--title=grande"],
                       env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(3)
load("grande", """(function(){var l=workspace.windowList?workspace.windowList():workspace.clientList();for(var i=0;i<l.length;i++){var w=l[i];
 if(w.resourceClass==='grande'){w.frameGeometry={x:0,y:0,width:1280,height:720};}}})();""")
time.sleep(2)
print("cubierto con ventana grande:", r._W["cubierto"])
shm.terminate(); time.sleep(2)
print("cubierto tras cerrarla:", r._W["cubierto"])
bg.terminate(); kw.terminate()

print("---- kwin log"); print("\n".join(l for l in open("/tmp/kw.log").read().splitlines() if "kwin" in l.lower() and ("script" in l.lower() or "js" in l.lower() or "error" in l.lower() or "qml" in l.lower()))[-3000:])
