import time, threading
from gi.repository import Gio, GLib
out = []
info = Gio.DBusNodeInfo.new_for_xml('<node><interface name="probe.If"><method name="Dump"><arg type="s" direction="in" name="v"/></method></interface></node>').interfaces[0]
def call(c, snd, path, iface, meth, params, inv): out.append(params.unpack()[0]); inv.return_value(None)
Gio.bus_own_name(Gio.BusType.SESSION, "probe.Test", Gio.BusNameOwnerFlags.NONE, lambda c, n: c.register_object("/", info, call, None, None), None, None)
threading.Thread(target=GLib.MainLoop().run, daemon=True).start()
time.sleep(1)
bus = Gio.bus_get_sync(Gio.BusType.SESSION)
path = "/tmp/rt/probe-app.js"
open(path, "w").write(open("/h/probe.js").read().replace('callDBus("probe.Test"', 'callDBus("probe.Test"').replace("out.join(\"\\n\")", "out.join(\"\\n\")"))
id_ = bus.call_sync("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "loadScript", GLib.Variant("(ss)", (path, "probe-app")), None, Gio.DBusCallFlags.NONE, 3000).unpack()[0]
bus.call_sync("org.kde.KWin", "/Scripting/Script%d" % id_, "org.kde.kwin.Script", "run", None, None, Gio.DBusCallFlags.NONE, 3000)
for _ in range(40):
    if out: break
    time.sleep(0.2)
print("VENTANAS DE LA APP EN KWIN:\n" + (out[0] if out else "(sin respuesta)"))
