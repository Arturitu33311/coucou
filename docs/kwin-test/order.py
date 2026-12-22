import os, subprocess, sys, time, threading
from pathlib import Path
sys.path.insert(0, "/src/linux-wallpaper")
import rotacion as r
from gi.repository import Gio, GLib
RUN = Path(os.environ["XDG_RUNTIME_DIR"]); r.RUN = RUN
env = dict(os.environ, WAYLAND_DISPLAY="wayland-kw", XDG_SESSION_TYPE="wayland", XDG_CURRENT_DESKTOP="KDE", QT_QPA_PLATFORM="offscreen")
kw = subprocess.Popen(["kwin_wayland", "--virtual", "--no-lockscreen", "--socket", "wayland-kw", "--width", "1280", "--height", "720"],
                      env=dict(env, KWIN_COMPOSE="Q"), stdout=open("/tmp/kw.log", "w"), stderr=subprocess.STDOUT)
for _ in range(100):
    if (RUN / "wayland-kw").exists(): break
    time.sleep(0.2)
time.sleep(2)
out = []
def own(name, xml, fn):
    info = Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0]
    def call(c, snd, path, iface, meth, params, inv): fn(params.unpack()); inv.return_value(None)
    Gio.bus_own_name(Gio.BusType.SESSION, name, Gio.BusNameOwnerFlags.NONE, lambda c, n: c.register_object("/", info, call, None, None), None, None)
own("fr.louisraille.CoucouTest", '<node><interface name="fr.louisraille.Coucou.Desktop"><method name="Visible"><arg type="b" direction="in" name="v"/></method></interface></node>', lambda a: None)
own("probe.Test", '<node><interface name="probe.If"><method name="Dump"><arg type="s" direction="in" name="v"/></method></interface></node>', lambda a: out.append(a[0]))
threading.Thread(target=GLib.MainLoop().run, daemon=True).start()
time.sleep(1)
def mpv(title, appid):
    return subprocess.Popen(["mpv", "--no-config", "--no-audio", "--idle=yes", "--force-window=yes", "--keep-open=yes", "--title=" + title,
                             "--wayland-app-id=" + appid, "--no-border"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
n = [0]
def order():
    out.clear(); n[0] += 1
    r.cargar_kwin("ord%d" % n[0], """(function(){var l=workspace.stackingOrder, o=[];
      for (var i=0;i<l.length;i++) o.push(l[i].caption+"/"+l[i].resourceClass);
      callDBus("probe.Test","/","probe.If","Dump",o.join(" < "));})();""")
    for _ in range(40):
        if out: return out[0]
        time.sleep(0.2)
    return "(sin respuesta)"
player = mpv("Coucou desktop", "coucou-player"); time.sleep(3)
txt = open("/dump/player.js").read().replace(":1.7", "fr.louisraille.CoucouTest").replace("var PID = 1;", "var PID = %d;" % player.pid)
print("script:", r.cargar_kwin("coucou-desktop", txt)); time.sleep(2)
print("1) solo el reproductor:", order())
video = mpv("Coucou video", "coucou-video"); time.sleep(4)
print("2) con video (abajo -> arriba):", order())
video.terminate(); video.wait(); time.sleep(1)
video = mpv("Coucou video", "coucou-video"); time.sleep(4)
print("3) video relanzado:", order())
other = mpv("otra", "otra-app"); time.sleep(3)
print("4) con otra ventana normal:", order())
for p in (other, video, player): p.terminate()
kw.terminate()
