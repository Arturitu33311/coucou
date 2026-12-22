import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import rotacion as r


class Sesion(unittest.TestCase):
    def test_wayland_salvo_que_se_fuerce_x11(self):
        self.assertTrue(r.en_wayland({"XDG_SESSION_TYPE": "wayland"}))
        self.assertTrue(r.en_wayland({"XDG_SESSION_TYPE": "Wayland"}))
        self.assertFalse(r.en_wayland({"XDG_SESSION_TYPE": "wayland", "COUCOU_FONDOS_X11": "1"}))
        self.assertFalse(r.en_wayland({"XDG_SESSION_TYPE": "x11"}))
        self.assertFalse(r.en_wayland({}))

    def test_el_script_de_kwin_solo_lleva_numeros(self):
        t = r.script_kwin(4242, -1920, 0, 1920, 1080)
        self.assertIn("var PID = 4242, GEO = {x: -1920, y: 0, width: 1920, height: 1080};", t)
        for nombre in ("keepBelow", "noBorder", "skipTaskbar", "windowList", "clientList", "windowAdded", "clientAdded"):
            self.assertIn(nombre, t)
        self.assertEqual(r.script_kwin("7", "1", "2", "3", "4").count("7"), 1)
        with self.assertRaises(ValueError):
            r.script_kwin("1; evil()", 0, 0, 1, 1)

    def test_el_script_de_cubierta_lleva_solo_numeros_y_nuestros_nombres(self):
        t = r.script_cubierta(-1920, 0, 1920, 1080)
        self.assertIn("var X = -1920, Y = 0, W = 1920, H = 1080, STEP = 40, LIMIT = 0.85;", t)
        self.assertIn('callDBus("fr.louisraille.CoucouFondo", "/", "fr.louisraille.CoucouFondo", "Cubierto", now)', t)
        with self.assertRaises(ValueError):
            r.script_cubierta("1; x()", 0, 1, 1)

    def test_kwin_avisa_por_dbus_y_python_lo_recoge(self):
        import shutil, subprocess, sys, textwrap
        if not shutil.which("dbus-run-session"):
            self.skipTest("sin dbus-run-session")
        try:
            import gi  # noqa: F401
        except ImportError:
            self.skipTest("sin PyGObject")
        prueba = textwrap.dedent("""
            import sys, time, subprocess
            sys.path.insert(0, %r)
            import rotacion as r
            assert r.escuchar_cubierta()
            time.sleep(1)
            from gi.repository import Gio, GLib
            bus = Gio.bus_get_sync(Gio.BusType.SESSION)
            for v in (True, False, True):
                bus.call_sync(r.BUS_CUBIERTA, "/", r.BUS_CUBIERTA, "Cubierto", GLib.Variant("(b)", (v,)),
                              None, Gio.DBusCallFlags.NONE, 2000)
                assert r._W["cubierto"] == v, (v, r._W)
            print("ok")
        """ % str(Path(r.__file__).parent))
        out = subprocess.run(["dbus-run-session", "--", sys.executable, "-c", prueba],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout.strip().splitlines()[-1:], ["ok"], out.stdout + out.stderr)

    def test_compositores_con_capas(self):
        self.assertTrue(r.con_capas({"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "COSMIC"}))
        self.assertTrue(r.con_capas({"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "sway"}))
        self.assertFalse(r.con_capas({"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "KDE"}))
        self.assertFalse(r.con_capas({"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "ubuntu:GNOME"}))
        self.assertFalse(r.con_capas({"XDG_SESSION_TYPE": "x11", "XDG_CURRENT_DESKTOP": "COSMIC"}))

    def test_el_comando_pasa_a_la_capa_background(self):
        mpv = ["mpv", "--no-config", "--no-audio", "--loop-file=inf", "--hwdec=auto-safe", "--no-border",
               "--panscan=1", "--x11-name=coucou-fondo", "--load-scripts=no", "--geometry=1920x1080+0+0", "--", "/f.mp4"]
        c = r.cmd_capa(mpv, "DP-1")
        self.assertEqual(c[:2], ["mpvpaper", "-o"])
        self.assertEqual(c[3:], ["DP-1", "/f.mp4"])
        for opcion in ("no-audio", "loop-file=inf", "hwdec=auto-safe", "panscan=1"):
            self.assertIn(opcion, c[2].split())
        for fuera in ("x11-name", "geometry", "no-config"):
            self.assertNotIn(fuera, c[2])
        motor = ["/m/engine", "--window", "1920x1080x0x0", "--assets-dir", "/a", "--silent", "--fps", "30", "/e"]
        self.assertEqual(r.cmd_capa(motor), ["/m/engine", "--screen-root", "*", "--assets-dir", "/a", "--silent", "--fps", "30", "/e"])

    def test_sin_wayland_nada_cambia_y_con_wayland_no_hay_rectangulos(self):
        with unittest.mock.patch.object(r, "en_wayland", return_value=True):
            self.assertEqual(r.rects_visibles(set()), [])
            r.vigilar_orden(unittest.mock.Mock(ventana=None))  # no toca xdotool
            r.destapar_reproductor()


class Decide(unittest.TestCase):
    def test_nada_hasta_cumplir_el_tiempo_sin_musica(self):
        s = r.Estado()
        self.assertEqual(r.decide(s, False, 0, 300, 600), None)
        self.assertEqual(r.decide(s, False, 299, 300, 600), None)
        self.assertEqual(r.decide(s, False, 300, 300, 600), "mostrar")

    def test_la_musica_quita_el_fondo_y_reinicia_la_cuenta(self):
        s = r.Estado()
        r.decide(s, False, 0, 300, 600)
        r.decide(s, False, 300, 300, 600)
        self.assertEqual(r.decide(s, True, 310, 300, 600), "quitar")
        self.assertEqual(r.decide(s, False, 320, 300, 600), None)
        self.assertEqual(r.decide(s, False, 619, 300, 600), None)
        self.assertEqual(r.decide(s, False, 620, 300, 600), "mostrar")

    def test_rota_cada_intervalo(self):
        s = r.Estado()
        r.decide(s, False, 0, 300, 600)
        r.decide(s, False, 300, 300, 600)
        self.assertEqual(r.decide(s, False, 899, 300, 600), None)
        self.assertEqual(r.decide(s, False, 900, 300, 600), "mostrar")

    def test_con_musica_sin_fondo_no_hace_nada(self):
        self.assertEqual(r.decide(r.Estado(), True, 1000, 300, 600), None)


class Musica(unittest.TestCase):
    def test_solo_cuenta_lo_que_suena_aqui(self):
        self.assertTrue(r.suena("mpv\tPlaying\nfirefox\tPaused"))
        self.assertFalse(r.suena("mpv\tPaused\nfirefox\tStopped"))
        self.assertFalse(r.suena("kdeconnect.mpris_1\tPlaying"))
        self.assertFalse(r.suena(""))


class Archivos(unittest.TestCase):
    def test_no_sigue_enlaces_ni_vacia_el_destino(self):
        with tempfile.TemporaryDirectory() as d:
            ajeno = Path(d) / "ajeno"
            ajeno.write_text("intacto")
            enlace = Path(d) / "coucou-rotacion.lock"
            enlace.symlink_to(ajeno)
            with self.assertRaises(OSError):
                r.abrir_propio(enlace)
            self.assertEqual(ajeno.read_text(), "intacto")


class Tapado(unittest.TestCase):
    def test_el_video_sobre_el_reproductor_sin_fondo_puesto(self):
        self.assertTrue(r.tapado(["repro", "video"], "repro", "video"))
        self.assertFalse(r.tapado(["video", "repro"], "repro", "video"))
        self.assertFalse(r.tapado(["video"], None, "video"))
        self.assertFalse(r.tapado(["repro"], "repro", None))


class Noche(unittest.TestCase):
    CFG = {"profiles": {"daily": ["1"], "night": ["2"]}}

    def test_de_noche_manda_en_diario_y_juego_no_en_trabajo_ni_escuela(self):
        for hora in (20, 23, 0, 5):
            self.assertEqual(r.modo(self.CFG, "daily", hora), "night")
        self.assertEqual(r.modo(self.CFG, "game", 22), "night")
        self.assertEqual(r.modo(self.CFG, "work", 22), "work")
        self.assertEqual(r.modo(self.CFG, "school", 22), "school")
        for hora in (6, 12, 19):
            self.assertEqual(r.modo(self.CFG, "daily", hora), "daily")

    def test_sin_fondos_de_noche_no_hay_noche_y_se_puede_ajustar(self):
        self.assertEqual(r.modo({"profiles": {"night": []}}, "daily", 23), "daily")
        cfg = {**self.CFG, "night": {"from": 22, "to": 7, "over": ["work"]}}
        self.assertEqual(r.modo(cfg, "work", 23), "night")
        self.assertEqual(r.modo(cfg, "work", 21), "work")
        self.assertEqual(r.modo(cfg, "daily", 23), "daily")


class DevolverFoco(unittest.TestCase):
    def test_no_se_reactiva_una_ventana_minimizada(self):
        with unittest.mock.patch.object(r, "sh", lambda *a, **k: "_NET_WM_STATE(ATOM) = _NET_WM_STATE_HIDDEN"):
            self.assertFalse(r.a_la_vista("7"))
        with unittest.mock.patch.object(r, "sh", lambda *a, **k: "_NET_WM_STATE(ATOM) = _NET_WM_STATE_FOCUSED"):
            self.assertTrue(r.a_la_vista("7"))
            self.assertFalse(r.a_la_vista(""))


class ReponerOrden(unittest.TestCase):
    def test_si_subir_no_basta_se_remapea_el_fondo_y_despues_el_reproductor(self):
        hechos = []
        proceso = unittest.mock.Mock(ventana=2)
        with unittest.mock.patch.multiple(
                r, pila_actual=lambda: [1, 3, 2], ordenar=lambda v: hechos.append(("subir", v)),
                de_coucou=lambda n: {"Coucou desktop": 3}[n], video_de_coucou=lambda: 1,
                sh=lambda *a, **k: hechos.append(a[1:2] + a[-1:]) or ""):
            r.vigilar_orden(proceso)
        self.assertEqual(hechos, [("subir", 2), ("windowunmap", "2"), ("windowmap", "2"),
                                  ("windowunmap", "3"), ("windowmap", "3")])


class Perfil(unittest.TestCase):
    def test_sin_nota_vale_el_nombre_de_la_sesion(self):
        sin = Path("/no/existe")
        self.assertEqual(r.perfil(sin, {"DESKTOP_SESSION": "work"}), "work")
        self.assertEqual(r.perfil(sin, {"DESKTOP_SESSION": "ubuntu"}), "daily")
        self.assertEqual(r.perfil(sin, {}), "daily")


class Nota(unittest.TestCase):
    def test_anota_la_ventana_y_la_borra(self):
        with tempfile.TemporaryDirectory() as d:
            nota = Path(d) / "coucou-fondo-ventana"
            r.anotar(106954761, nota)
            self.assertEqual(nota.read_text(), "106954761")
            r.anotar(7, nota)
            self.assertEqual(nota.read_text(), "7")
            r.anotar(None, nota)
            self.assertFalse(nota.exists())
            r.anotar(None, nota)


class Orden(unittest.TestCase):
    def test_correcto_entre_el_video_y_el_reproductor(self):
        self.assertFalse(r.mal_ordenado(["video", "fondo", "repro"], "fondo", "repro", "video"))
        self.assertFalse(r.mal_ordenado(["fondo"], "fondo", None, None))

    def test_tapado_por_el_video_o_encima_del_reproductor(self):
        self.assertTrue(r.mal_ordenado(["fondo", "video", "repro"], "fondo", "repro", "video"))
        self.assertTrue(r.mal_ordenado(["video", "repro", "fondo"], "fondo", "repro", "video"))


class Listas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def fondo(self, nombre, tipo, titulo="t"):
        d = self.raiz / nombre
        d.mkdir()
        (d / "project.json").write_text(json.dumps({"type": tipo, "title": titulo}), encoding="utf-8-sig")
        return d

    def test_catalogo_solo_escenas_y_videos_y_sin_los_rotos(self):
        self.fondo("111", "Scene")
        self.fondo("222", "video")
        self.fondo("333", "web")
        (self.raiz / "444").mkdir()
        self.assertEqual(sorted(r.catalogo([self.raiz])), ["111", "222"])

    def test_lista_del_perfil_acepta_ids_y_archivos(self):
        a = self.fondo("111", "scene")
        v = self.raiz / "mio.mp4"
        v.write_bytes(b"x")
        cat = r.catalogo([self.raiz])
        cfg = {"profiles": {"daily": ["111"], "game": [str(self.raiz / "*.mp4"), "no-existe"]}}
        self.assertEqual(r.lista(cfg, "daily", cat), [str(a)])
        self.assertEqual(r.lista(cfg, "game", cat), [str(v)])

    def test_perfil_sin_lista_usa_la_de_daily_y_vacia_usa_todo(self):
        a = self.fondo("111", "scene")
        cat = r.catalogo([self.raiz])
        self.assertEqual(r.lista({"profiles": {"daily": ["111"]}}, "work", cat), [str(a)])
        self.assertEqual(r.lista({"profiles": {"daily": []}}, "school", cat), [str(a)])

    def test_siguiente_recorre_todo_y_salta_los_que_fallaron(self):
        l = ["a", "b", "c"]
        self.assertEqual(r.siguiente(l, None, set()), "a")
        self.assertEqual(r.siguiente(l, "a", set()), "b")
        self.assertEqual(r.siguiente(l, "c", set()), "a")
        self.assertEqual(r.siguiente(l, "a", {"b"}), "c")
        self.assertEqual(r.siguiente(l, "a", {"a", "b", "c"}), None)


if __name__ == "__main__":
    unittest.main()


class MonitorReproductor(unittest.TestCase):
    def test_con_tv_el_reproductor_y_los_fondos_se_quedan_en_la_laptop(self):
        lineas = [" 0: +*eDP-1 1920/344x1080/193+222+2160  eDP-1", " 1: +HDMI-1 3840/1872x2160/1053+0+0  HDMI-1"]
        self.assertEqual(r.monitor_reproductor(lineas), (1920, 1080, 222, 2160))

    def test_con_un_solo_monitor_es_el_principal(self):
        self.assertEqual(r.monitor_reproductor([" 0: +*eDP-1 1920/344x1080/193+0+0  eDP-1"]), (1920, 1080, 0, 0))

    def test_sin_lectura_none(self):
        self.assertIsNone(r.monitor_reproductor([]))

