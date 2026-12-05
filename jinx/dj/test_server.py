import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import server as s

PEDIDO = {"hour": 22, "weekday": 6, "activity": "code", "request": "algo tranqui",
          "taste": {"artists": ["Fuerza Regida"], "liked": [{"title": "Por Esos Ojos", "artist": "Fuerza Regida"}]},
          "recent": [{"title": "Coqueta", "artist": "Grupo Frontera"}],
          "skipped": [{"title": "IMU", "artist": "Jorge Cuellar"}]}


def respuesta(tracks, intro="Va algo tranqui."):
    return json.dumps({"intro": intro, "tracks": tracks})


class Entrada(unittest.TestCase):
    def test_recorta_y_rechaza(self):
        p = s.clean_request({**PEDIDO, "request": "x" * 999, "recent": [{"title": "t", "artist": "a"}] * 500})
        self.assertEqual(len(p["request"]), 200)
        self.assertEqual(len(p["recent"]), 120)
        for malo in ([], {"hour": 99}, {**PEDIDO, "activity": "Clase de calculo con Juan"}):
            with self.assertRaises(ValueError):
                s.clean_request(malo)


class Modelo(unittest.TestCase):
    def test_acepta_json_con_cercas_y_filtra_repetidas_y_saltadas(self):
        crudo = "```json\n" + respuesta([
            {"title": "IMU", "artist": "Jorge Cuellar"}, {"title": "coqueta", "artist": "grupo frontera"},
            {"title": "Nueva", "artist": "Alguien"}, {"title": "Nueva", "artist": "Alguien"},
            {"title": "", "artist": "x"}, "basura"]) + "\n```"
        intro, tracks = s.parse_model(crudo, s.clean_request(PEDIDO))
        self.assertEqual(intro, "Va algo tranqui.")
        self.assertEqual(tracks, [{"title": "Nueva", "artist": "Alguien"}])

    def test_basura_es_error(self):
        for crudo in ("no soy json", "{}", respuesta([]), "[1]"):
            with self.assertRaises(ValueError):
                s.parse_model(crudo, s.clean_request(PEDIDO))


class Cadena(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)

    def dj(self, *asks):
        return s.Dj(Path(self.d.name), [("m%d" % i, a) for i, a in enumerate(asks)], lambda t: b"x", daily_cap=0)

    def test_pasa_al_siguiente_si_uno_falla_o_contesta_basura(self):
        usados = []
        def caido(p):
            usados.append(1)
            raise OSError("429")
        def basura(p):
            usados.append(2)
            return "pensando..."
        def bueno(p):
            usados.append(3)
            return respuesta([{"title": "A", "artist": "B"}])
        def de_pago(p):
            usados.append(4)
        bloque = self.dj(caido, basura, bueno, de_pago).block(PEDIDO)
        self.assertEqual(bloque["tracks"], [{"title": "A", "artist": "B"}])
        self.assertEqual(usados, [1, 2, 3], "el de pago ni se llama")

    def test_los_gratis_comparten_un_plazo_y_luego_no_se_esperan(self):
        suelta = threading.Event()
        self.addCleanup(suelta.set)
        usados = []
        def lento(p):
            usados.append("lento")
            suelta.wait(5)
        def otro_gratis(p):
            usados.append("otro gratis")
        def claude(p):
            usados.append("claude")
            return respuesta([{"title": "A", "artist": "B"}])
        dj = self.dj(lento, otro_gratis, claude)
        dj.free, dj.budget = {"m0", "m1"}, 0.2
        self.assertEqual(dj.block(PEDIDO)["tracks"], [{"title": "A", "artist": "B"}])
        self.assertEqual(usados, ["lento", "claude"], "sin plazo ya no se prueba otro gratis")

    def test_un_gratis_que_fallo_se_deja_descansar(self):
        usados = []
        def caido(p):
            usados.append("gratis")
            raise OSError("429")
        def claude(p):
            usados.append("claude")
            return respuesta([{"title": "A", "artist": "B"}])
        dj = self.dj(caido, claude)
        dj.free = {"m0"}
        dj.block(PEDIDO)
        dj.block(PEDIDO)
        self.assertEqual(usados, ["gratis", "claude", "claude"])
        dj.resting["m0"] = 0  # pasado el descanso se vuelve a probar
        dj.block(PEDIDO)
        self.assertEqual(usados[-2:], ["gratis", "claude"])

    def test_si_todos_fallan_es_error(self):
        with self.assertRaises(ValueError):
            self.dj(lambda p: "x", lambda p: "y").block(PEDIDO)


class Ambiente(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.vistos = []
        def ask(req):
            self.vistos.append(req)
            return respuesta([{"title": "A", "artist": "B"}])
        self.dj = s.Dj(Path(self.d.name), ask, lambda t: b"x", daily_cap=0)

    def pedido(self, **cambios):
        self.dj.block({**PEDIDO, "request": "", "activity": "free", "hour": 15, **cambios})
        return self.vistos[-1]

    def test_el_juego_de_la_pc_manda_actividad_y_estilo(self):
        self.dj.set_context({"game": "Late Night Drive", "style": "tristes"})
        r = self.pedido()
        self.assertEqual((r["activity"], r["playing"], r["style"]), ("game", "Late Night Drive", "tristes"))

    def test_juego_sin_estilo_lo_deduce_el_modelo_y_no_le_pone_el_de_noche(self):
        self.dj.set_context({"game": "Algo Raro"})
        r = self.pedido(hour=23)
        self.assertEqual(r["playing"], "Algo Raro")
        self.assertNotIn("style", r)

    def test_de_noche_sin_juego_van_las_tristes(self):
        self.assertEqual(self.pedido(hour=23)["style"], s.NIGHT_STYLE)
        self.assertEqual(self.pedido(hour=3)["style"], s.NIGHT_STYLE)
        self.assertNotIn("style", self.pedido(hour=15))

    def test_se_borra_al_cerrar_el_juego_y_caduca_solo(self):
        self.dj.set_context({"game": "Minecraft", "style": "x"})
        self.dj.set_context({"game": ""})
        self.assertNotIn("playing", self.pedido())
        self.dj.set_context({"game": "Minecraft", "style": "x"})
        self.dj.context_until = 0
        self.assertNotIn("playing", self.pedido())

    def test_contexto_basura(self):
        for malo in ([], {"game": 5}, None):
            with self.assertRaises(ValueError):
                self.dj.set_context(malo)


class Voz(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.dichas = []

    def dj(self, tope=30, falla=False):
        def tts(texto):
            if falla:
                raise OSError("sin red")
            self.dichas.append(texto)
            return b"mp3" * 10
        return s.Dj(Path(self.d.name), lambda p: respuesta([{"title": "A", "artist": "B"}]), tts,
                    daily_cap=tope, today=lambda: "2026-12-05")

    def test_cache_y_tope_diario(self):
        dj = self.dj()
        uno = dj.speak("a" * 20)
        self.assertEqual(dj.speak("a" * 20), uno)
        self.assertEqual(len(self.dichas), 1)
        self.assertIsNone(dj.speak("b" * 20))
        self.assertIsNone(self.dj().speak("c" * 20), "el gasto sobrevive a un reinicio")

    def test_si_la_voz_falla_el_bloque_sale_igual(self):
        bloque = self.dj(falla=True).block(PEDIDO)
        self.assertIsNone(bloque["audio_url"])
        self.assertEqual(bloque["tracks"], [{"title": "A", "artist": "B"}])


class Http(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        dj = s.Dj(Path(self.d.name), lambda p: respuesta([{"title": "A", "artist": "B"}]), lambda t: b"ID3xx",
                  daily_cap=6000)
        self.srv = s.make_server(("127.0.0.1", 0), dj, "secreto")
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def pedir(self, ruta, cuerpo=None, token="secreto"):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.srv.server_address[1], ruta),
                                     data=cuerpo, headers={"Authorization": "Bearer " + token})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_bloque_y_audio(self):
        codigo, cuerpo = self.pedir("/block", json.dumps(PEDIDO).encode())
        self.assertEqual(codigo, 200)
        bloque = json.loads(cuerpo)
        self.assertEqual(self.pedir(bloque["audio_url"]), (200, b"ID3xx"))

    def test_contexto(self):
        self.assertEqual(self.pedir("/context", b'{"game": "Minecraft"}')[0], 200)
        self.assertEqual(self.pedir("/context", b"[]")[0], 400)
        self.assertEqual(self.pedir("/context", b"{}", token="mal")[0], 401)

    def test_errores(self):
        self.assertEqual(self.pedir("/block", b"{}", token="mal")[0], 401)
        self.assertEqual(self.pedir("/block", b"no json")[0], 400)
        self.assertEqual(self.pedir("/audio/../../etc/passwd")[0], 404)
        self.assertEqual(self.pedir("/block", b"x" * 200_000)[0], 400)


if __name__ == "__main__":
    unittest.main()
