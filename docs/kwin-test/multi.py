import os, subprocess, sys, time, threading
from pathlib import Path
sys.path.insert(0, "/src/linux-wallpaper")
import rotacion as r
from gi.repository import Gio, GLib
RUN = Path(os.environ["XDG_RUNTIME_DIR"]); r.RUN = RUN
env = dict(os.environ, WAYLAND_DISPLAY="wayland-kw", XDG_SESSION_TYPE="wayland", XDG_CURRENT_DESKTOP="KDE", QT_QPA_PLATFORM="offscreen")
kw = subprocess.Popen(["kwin_wayland", "--virtual", "--no-lockscreen", "--socket", "wayland-kw", "--width", "1280", "--height", "720", "--output-count", "2"],
                      env=dict(env, KWIN_COMPOSE="Q"), stdout=open("/tmp/kw.log", "w"), stderr=subprocess.STDOUT)
for _ in range(100):
    if (RUN / "wayland-kw").exists(): break
    time.sleep(0.2)
time.sleep(2)
events = []
info = Gio.DBusNodeInfo.new_for_xml('<node><interface name="fr.louisraille.Coucou.Desktop"><method name="Visible"><arg type="b" direction="in" name="v"/></method></interface></node>').interfaces[0]
def call(c, snd, path, iface, meth, params, inv):
    events.append(params.unpack()[0]); inv.return_value(None)
Gio.bus_own_name(Gio.BusType.SESSION, "fr.louisraille.CoucouTest", Gio.BusNameOwnerFlags.NONE,
                 lambda c, n: c.register_object("/", info, call, None, None), None, None)
threading.Thread(target=GLib.MainLoop().run, daemon=True).start()
time.sleep(1)
txt = open("/dump/player.js").read().replace(":1.7", "fr.louisraille.CoucouTest")
print("cargado:", r.cargar_kwin("coucou-desktop", txt)); time.sleep(1.5)
print("sin ventanas:", events[-1:])
shm = subprocess.Popen(["weston-simple-shm"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(3)
print("ventana en el monitor 1 (mitad de ella dentro):", events[-1:])
r.cargar_kwin("mover", """(function(){var l=workspace.windowList?workspace.windowList():workspace.clientList();for(var i=0;i<l.length;i++){var w=l[i];
 if(w.resourceClass.indexOf('simple')>=0){w.frameGeometry={x:1400,y:100,width:250,height:250};}}})();""")
time.sleep(2)
print("ventana movida al monitor 2:", events[-1:])
r.cargar_kwin("mover2", """(function(){var l=workspace.windowList?workspace.windowList():workspace.clientList();for(var i=0;i<l.length;i++){var w=l[i];
 if(w.resourceClass.indexOf('simple')>=0){w.frameGeometry={x:1250,y:100,width:250,height:250};}}})();""")
time.sleep(2)
print("ventana a caballo (30 px dentro de 250 = 12 %, menos de un cuarto (debe quedar visible=True)):", events[-1:])
r.cargar_kwin("mover3", """(function(){var l=workspace.windowList?workspace.windowList():workspace.clientList();for(var i=0;i<l.length;i++){var w=l[i];
 if(w.resourceClass.indexOf('simple')>=0){w.frameGeometry={x:1200,y:100,width:250,height:250};}}})();""")
time.sleep(2)
print("ventana a caballo (80 px dentro de 250 = 32 %, mas de un cuarto (debe ocultar=False)):", events[-1:])
shm.terminate(); kw.terminate()
