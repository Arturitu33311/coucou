import unittest

import reglas as r

DATOS = {"cancion": "Tu Boda", "artista": "Oscar Maydon", "la_pidio": "Beto", "saltos": 2, "minutos_en_llamada": 40,
         "hora": 23, "tendencia": False}


def ok(frase, tipo="presenta", datos=DATOS, previas=(), limpio=False):
    return r.revisar(frase, tipo, datos, list(previas), limpio) is None


class Frases(unittest.TestCase):
    def test_no_inventa(self):
        for mala in ("Ya van perdiendo la partida", "Subieron de rango, eh", "Van 7 saltos", "Esta está en tendencia",
                     "Con esas kills, merecen música"):
            self.assertFalse(ok(mala), mala)
        self.assertTrue(ok("Esta la pidió Beto, anoten el nombre."))
        self.assertTrue(ok("Van 2 saltos, qué público tan exigente."))
        self.assertTrue(ok("Esta anda en tendencia.", datos={**DATOS, "tendencia": True}))

    def test_muletillas_del_dj_viejo(self):
        for mala in ("Confieso que me gusta esta.", "A que no la aguantan callados.", "Te apuesto a que la cantan."):
            self.assertFalse(ok(mala), mala)

    def test_anticipar_solo_al_presentar(self):
        frase = "No van a poder dejar de cantarla."
        self.assertTrue(ok(frase, "presenta"))
        self.assertFalse(ok(frase, "comenta"))

    def test_no_empieza_igual(self):
        self.assertFalse(ok("Esta la traigo para ustedes.", previas=["Esta la pidió Beto."]))
        self.assertTrue(ok("Ahí les va.", previas=["Esta la pidió Beto."]))

    def test_groseria_rara(self):
        frase = "Qué pinche rolón."
        self.assertFalse(ok(frase), "nunca en la primera")
        limpias = ["Uno %d." % i for i in range(6)]
        self.assertTrue(ok(frase, previas=limpias))
        self.assertFalse(ok(frase, previas=limpias + ["Pinche calor.", "Dos."]))
        self.assertFalse(ok(frase, previas=limpias, limpio=True))
        self.assertFalse(ok("Pon atención, pendejo.", previas=limpias), "insultos, nunca")


class Seleccion(unittest.TestCase):
    def test_no_repite_en_siete_dias_ni_satura_artista(self):
        ahora = 1_000_000.0
        historial = [{"title": "Tu Boda", "artist": "Oscar Maydon", "t": ahora - 6 * 86400},
                     {"title": "Vieja", "artist": "X", "t": ahora - 8 * 86400},
                     {"title": "a", "artist": "Delu", "t": ahora - 600}]
        tracks = [{"title": "TU BODA", "artist": "oscar maydon"}, {"title": "Vieja", "artist": "X"},
                  {"title": "b", "artist": "Delu"}, {"title": "c", "artist": "Delu"}]
        self.assertEqual([t["title"] for t in r.variada(tracks, historial, ahora)], ["Vieja", "b"])

    def test_una_de_cada_cuatro_es_nueva(self):
        gusto = [{"title": "g%d" % i, "artist": "a"} for i in range(6)]
        nuevas = [{"title": "n1", "artist": "b"}, {"title": "n2", "artist": "c"}]
        self.assertEqual([t["title"] for t in r.intercalar(gusto, nuevas)],
                         ["g0", "g1", "g2", "n1", "g3", "g4", "g5", "n2"])

    def test_votos(self):
        self.assertEqual([r.votos_necesarios(n) for n in (0, 1, 2, 3, 4, 5)], [1, 1, 1, 2, 2, 3])


class Momento(unittest.TestCase):
    def test_habla_solo_en_silencio_y_a_tiempo(self):
        self.assertEqual(r.momento("presenta", 3, 0.5), "esperar")
        self.assertEqual(r.momento("presenta", 5, 2.5), "decir")
        self.assertEqual(r.momento("presenta", 16, 9), "tarde")
        self.assertEqual(r.momento("comenta", 10, 9), "esperar")
        self.assertEqual(r.momento("comenta", 40, 9), "decir")

    def test_no_habla_en_todas(self):
        self.assertEqual([r.turno(n) for n in range(6)], ["entrada", None, "comenta", "presenta", None, "comenta"])


class Silencio(unittest.TestCase):
    def test_solo_cuenta_voz(self):
        o = r.Oido()
        voz = bytes([0x80, 0x78]) + bytes(60)
        rtcp = bytes([0x81, 0xC9]) + bytes(60)
        o.paquete(rtcp, 10.0)
        self.assertEqual(o.callados(20.0), float("inf"))
        o.paquete(voz, 20.0)
        self.assertEqual(o.callados(21.5), 1.5)
        self.assertEqual(o.paquetes, 1)


if __name__ == "__main__":
    unittest.main()
