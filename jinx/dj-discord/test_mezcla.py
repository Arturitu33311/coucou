import array
import unittest

import mezcla as m


class Fuente:
    def __init__(self, valor, cuadros):
        self.cuadro, self.quedan, self.cerrada = array.array("h", [valor] * 1920).tobytes(), cuadros, False

    def read(self):
        if self.quedan <= 0:
            return b""
        self.quedan -= 1
        return self.cuadro

    def cleanup(self):
        self.cerrada = True


def muestra(cuadro):
    return array.array("h", cuadro)[0]


class MezclaTest(unittest.TestCase):
    def test_la_musica_baja_mientras_habla_y_vuelve(self):
        mez = m.Mezcla(Fuente(10000, 200), volumen=1.0)
        self.assertEqual(muestra(mez.read()), 10000)
        voz = Fuente(1000, 40)
        mez.decir(voz)
        durante = [muestra(mez.read()) for _ in range(40)]
        self.assertEqual(durante[-1], 4500 + 900)  # música al 45 % más la voz al 90 %
        self.assertGreater(durante[0], durante[-1])  # baja en rampa, no de golpe
        despues = [muestra(mez.read()) for _ in range(40)]
        self.assertEqual(despues[-1], 10000)
        self.assertTrue(voz.cerrada)
        self.assertFalse(mez.ocupada)

    def test_termina_con_la_musica_y_cierra_todo(self):
        musica, voz = Fuente(1, 1), Fuente(1, 50)
        mez = m.Mezcla(musica)
        mez.decir(voz)
        self.assertEqual(len(mez.read()), 3840)
        self.assertEqual(mez.read(), b"")
        mez.cleanup()
        self.assertTrue(musica.cerrada and voz.cerrada)


if __name__ == "__main__":
    unittest.main()
