import gi, sys
gi.require_version("Gtk", "3.0"); gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gtk, GtkLayerShell as L, GLib
print("soportado:", L.is_supported())
w = Gtk.Window()
L.init_for_window(w)
L.set_namespace(w, "coucou-desktop")
L.set_layer(w, L.Layer.BACKGROUND)
for e in (L.Edge.LEFT, L.Edge.RIGHT, L.Edge.TOP, L.Edge.BOTTOM): L.set_anchor(w, e, True)
L.set_exclusive_zone(w, -1)
L.set_keyboard_mode(w, L.KeyboardMode.NONE)
w.add(Gtk.Label(label="coucou"))
w.show_all()
def check():
    a = w.get_allocation()
    print("is_layer_window:", L.is_layer_window(w) if hasattr(L, "is_layer_window") else "n/a", "tamaño:", a.width, "x", a.height, "layer:", L.get_layer(w).value_nick)
    Gtk.main_quit(); return False
GLib.timeout_add(2500, check)
Gtk.main()
