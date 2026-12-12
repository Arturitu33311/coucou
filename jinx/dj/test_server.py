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
            return respuesta(canciones(4))
        def de_pago(p):
            usados.append(4)
        bloque = self.dj(caido, basura, bueno, de_pago).block(PEDIDO)
        self.assertEqual([x["title"] for x in bloque["tracks"]], ["T0", "T1", "T2", "T3"])
        self.assertEqual(usados, [1, 2, 3], "el de pago ni se llama")

    def test_la_cadena_solo_usa_proveedores_con_llave_y_en_orden(self):
        llaves = {"GEMINI_API_KEY": "k", "GROQ_API_KEY": ""}
        nombres = [n for n, _ in s.askers("gemini:a, groq:b,otro:c,gemini:d", lambda n: llaves[n])]
        self.assertEqual(nombres, ["a", "d"])
        self.assertNotIn("claude", s.CHAIN)

    def test_el_que_no_contesto_descansa_y_el_que_contesto_mal_no(self):
        usados = []
        def mudo(p):
            usados.append("mudo")
            raise TimeoutError("lento")
        def raro(p):
            usados.append("raro")
            return "pensando"
        def bueno(p):
            usados.append("bueno")
            return respuesta([{"title": "A", "artist": "B"}])
        dj = self.dj(mudo, raro, bueno)
        dj.block(PEDIDO)
        dj.block(PEDIDO)
        self.assertEqual(usados, ["mudo", "raro", "bueno", "raro", "bueno"])
        dj.resting["m0"] = 0
        dj.block(PEDIDO)
        self.assertEqual(usados[-3:], ["mudo", "raro", "bueno"])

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

    def test_quien_no_manda_gustos_recibe_los_del_celular(self):
        gustos = {"artists": ["X"], "liked": [{"title": "T", "artist": "A"}]}
        self.pedido(taste=gustos)
        self.assertEqual(self.pedido(taste={})["taste"], gustos)
        self.assertEqual(self.pedido(taste={})["taste"], gustos, "an empty request does not wipe them")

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

    def test_lo_que_hace_en_la_pc_y_el_auto(self):
        self.dj.set_context({"game": "", "doing": "class"})
        self.assertEqual(self.pedido()["activity"], "class")
        self.assertEqual(self.pedido(activity="study")["activity"], "study", "lo que pide manda")
        en_auto = self.pedido(output="car")
        self.assertEqual((en_auto["activity"], en_auto["style"]), ("free", s.DRIVE_STYLE))
        self.dj.set_context({"game": "", "doing": "titulo de mi evento"})
        self.assertEqual(self.pedido()["activity"], "free")

    def test_sesion_fecha_y_clima_llegan_acotados(self):
        cancion = {"title": "T", "artist": "A"}
        self.dj.today = lambda: "2026-12-05"
        r = self.pedido(now=cancion, finished=[cancion] * 99, top="basura", output="en casa de Juan")
        self.assertEqual((r["now"], len(r["finished"]), r["top"], r["output"]), ([cancion], 20, [], ""))
        self.assertEqual(r["date"], "5 de diciembre")
        self.assertEqual((r["continuing"], self.pedido(continuing=True)["continuing"], self.pedido(continuing="si")["continuing"]),
                         (False, True, False))
        self.assertNotIn("weather", r)
        self.dj.weather = s.Weather("x", fetch=lambda: "lluvia, 12 °C")
        self.dj.weather.refresh()
        self.assertEqual(self.pedido()["weather"], "lluvia, 12 °C")
        self.assertEqual(s.weather_words(b'{"current": {"weather_code": 61, "temperature_2m": 11.6}}'), "lluvia ligera, 12 °C")

    def test_contexto_basura(self):
        for malo in ([], {"game": 5}, None):
            with self.assertRaises(ValueError):
                self.dj.set_context(malo)


def canciones(n, datos=()):
    return [{"title": "T%d" % i, "artist": "A%d" % i, **({"fact": "dato %d" % i} if i in datos else {})} for i in range(n)]


class Camino(unittest.TestCase):
    def test_un_trayecto_pide_las_canciones_que_lo_llenan(self):
        c = lambda m: s.song_count(s.clean_request({**PEDIDO, "trip_minutes": m}))  # noqa: E731
        self.assertEqual(c(30), 8)
        self.assertEqual(c(60), 12, "con tope")
        self.assertEqual(c(5), 3, "con piso")
        self.assertEqual(s.song_count(s.clean_request(PEDIDO)), 8)
        for malo in (0, 3, 999, "30", True, None, 30.5):
            self.assertEqual(s.clean_request({**PEDIDO, "trip_minutes": malo})["trip_minutes"], 0, malo)

    def test_lo_aprendido_llega_acotado(self):
        p = s.clean_request({**PEDIDO, "learned": {"likes": ["A"] * 40, "dislikes": ["B", 5, "", "C" * 200]}})
        self.assertEqual(len(p["learned"]["likes"]), 15)
        self.assertEqual(p["learned"]["dislikes"], ["B", "C" * 80])
        self.assertEqual(s.clean_request({**PEDIDO, "learned": "x"})["learned"], {"likes": [], "dislikes": []})

    def test_los_datos_van_salteados_ni_primera_ni_ultima(self):
        req = s.clean_request({**PEDIDO, "facts": True, "recent": [], "skipped": []})
        _, tracks = s.parse_model(respuesta(canciones(8, datos={0, 1, 2, 4, 5, 7})), req)
        con = [i for i, t in enumerate(tracks) if "fact" in t]
        self.assertEqual(con, [1, 4], "la primera y la ultima no, y con dos canciones de por medio")
        sin = s.clean_request({**PEDIDO, "recent": [], "skipped": []})
        _, tracks = s.parse_model(respuesta(canciones(8, datos={2, 5})), sin)
        self.assertFalse(any("fact" in t for t in tracks), "sin pedirlos no hay datos")

    def test_se_descartan_los_datos_de_records_y_cifras(self):
        req = s.clean_request({**PEDIDO, "facts": True, "recent": [], "skipped": []})
        pistas = canciones(9)
        pistas[1]["fact"] = "Fue la primera canción regional en llegar al #1 global."
        pistas[4]["fact"] = "La grabaron de madrugada y dejaron la risa del final."
        pistas[7]["fact"] = "Un éxito masivo en redes."
        _, tracks = s.parse_model(respuesta(pistas), req)
        self.assertEqual([i for i, t in enumerate(tracks) if "fact" in t], [4])

    def test_el_dato_sale_con_su_voz_y_sin_voz_se_omite(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        dichas = []
        def tts(t):
            dichas.append(t)
            return b"mp3"
        dj = s.Dj(Path(d.name), lambda p: respuesta(canciones(6, datos={2})), tts, daily_cap=6000, today=lambda: "2026-12-05")
        bloque = dj.block({**PEDIDO, "facts": True, "recent": [], "skipped": []})
        self.assertEqual(len(bloque["tracks"]), 6)
        con = [t for t in bloque["tracks"] if "fact_text" in t]
        self.assertEqual([t["title"] for t in con], ["T2"])
        self.assertTrue(con[0]["fact_audio"].startswith("/audio/"))
        self.assertEqual(dichas, [], "la voz no se hace hasta que el cel la pide")
        dj.make_pending(con[0]["fact_audio"].rsplit("/", 1)[1])
        self.assertIn("[calm] dato 2", dichas)
        corto = s.Dj(Path(d.name) / "b", lambda p: respuesta(canciones(6, datos={2})), tts, daily_cap=5, today=lambda: "2026-12-05")
        self.assertFalse(any("fact_text" in t for t in corto.block({**PEDIDO, "facts": True, "recent": [], "skipped": []})["tracks"]))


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
        dj = self.dj(falla=True)
        bloque = dj.block(PEDIDO)
        digest = bloque["audio_url"].rsplit("/", 1)[1]
        dj.make_pending(digest)
        self.assertFalse(dj.audio_path(digest).exists())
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
