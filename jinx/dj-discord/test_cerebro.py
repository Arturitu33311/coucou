import json
import tempfile
import unittest
from pathlib import Path

import cerebro as c

DATOS = {"cancion": "Tu Boda", "artista": "Oscar Maydon", "la_pidio": "Beto", "saltos": 0, "minutos_en_llamada": 5,
         "hora": 23, "tendencia": False}


class Catalogo:
    def real(self, tracks, **_):
        return [t for t in tracks if t["title"] != "Inventada"]


class Ytm:
    def get_charts(self, pais):
        return {"videos": [{"title": "Trending 20 Mexico", "playlistId": "PL1"}]}

    def get_playlist(self, lista, limit=0):
        return {"tracks": [{"title": "Suzuki", "artists": [{"name": "Fuerza Regida"}]},
                           {"title": "Sol", "artists": [{"name": "Herencia"}]}]}

    def get_explore(self):
        return {"new_releases": [{"title": "Album", "browseId": "B1", "artists": [{"name": "Delu"}]},
                                 {"title": "Raro", "browseId": "B2", "artists": [{"name": "Nadie"}]}]}

    def get_album(self, ident):
        return {"tracks": [{"title": "Estreno de " + ident, "artists": [{"name": "Delu"}]}]}


def cerebro(estado, respuestas, voz=None, **kw):
    cola = iter(respuestas)

    def preguntar(req, sistema):
        r = next(cola)
        if isinstance(r, Exception):
            raise r
        return json.dumps(r)

    return c.Cerebro(Path(estado), [("m", preguntar)], Catalogo(), voz or (lambda t: b"x" * 2048), Ytm(), **kw)


class CerebroTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = d.name

    def test_tanda_mezcla_gusto_y_tendencias_y_quita_inventadas(self):
        lista = [{"title": t, "artist": t} for t in ("a", "Inventada", "b", "d", "e")]
        tanda = cerebro(self.d, [{"tracks": lista}]).tanda("", {"pedidas": [], "artistas": ["Delu"]})
        titulos = [t["title"] for t in tanda]
        self.assertNotIn("Inventada", titulos)
        self.assertEqual(titulos[:3], ["a", "b", "d"])
        self.assertTrue(tanda[3]["tendencia"])

    def test_sin_modelo_sigue_con_tendencias_y_estrenos_de_artistas_conocidos(self):
        tanda = cerebro(self.d, [OSError("caído")]).tanda("", {"pedidas": [], "artistas": ["Delu"]})
        self.assertEqual({t["title"] for t in tanda}, {"Suzuki", "Sol", "Estreno de B1"})

    def test_frase_rechazada_se_regenera_y_si_no_se_omite(self):
        b = cerebro(self.d, [{"frase": "Confieso que me gusta."}, {"frase": "Esta la pidió Beto."},
                             {"frase": "Subieron de rango."}, {"frase": "Van 9 saltos."}, {"frase": "Otra partida."}])
        ruta = b.frase("presenta", DATOS, limpio=False)
        self.assertEqual(ruta.read_bytes(), b"x" * 2048)
        self.assertIsNone(b.frase("presenta", DATOS, limpio=False))

    def test_al_modelo_caido_no_se_le_vuelve_a_preguntar_enseguida(self):
        llamadas = []

        def caido(req, sistema):
            llamadas.append(1)
            raise OSError("403")

        def bueno(req, sistema):
            self.assertIn("no_empieces_con", req)
            return json.dumps({"frase": "Esta la pidió Beto."})

        b = c.Cerebro(Path(self.d), [("a", caido), ("b", bueno)], Catalogo(), lambda t: b"x" * 2048, Ytm())
        b.frase("presenta", DATOS, limpio=False)
        b.frase("presenta", DATOS, limpio=False)
        self.assertEqual(len(llamadas), 1)

    def test_tope_de_voz(self):
        b = cerebro(self.d, [{"frase": "Esta la pidió Beto."}], tope_dia=5)
        self.assertIsNone(b.frase("presenta", DATOS, limpio=False))

    def test_lo_sonado_no_vuelve(self):
        b = cerebro(self.d, [{"tracks": [{"title": "a", "artist": "x"}, {"title": "b", "artist": "y"}]}])
        b.anotar({"title": "a", "artist": "x"})
        self.assertNotIn("a", [t["title"] for t in b.tanda("", {"pedidas": [], "artistas": []})])


if __name__ == "__main__":
    unittest.main()
