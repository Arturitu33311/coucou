import asyncio
import tempfile
import unittest
from pathlib import Path

from sala import Sala


class Canal:
    def __init__(self):
        self.voice_states = {1: None, 2: None, 3: None}


class Vc:
    """Cada canción "dura" lo que diga dura_s; stop() la corta."""

    def __init__(self, dura_s=0.05):
        self.channel, self.dura_s, self.sonadas, self._fin = Canal(), dura_s, [], None

    def play(self, fuente, after):
        self.sonadas.append(fuente.musica)
        self._fin = asyncio.get_running_loop().call_later(self.dura_s, after, None)
        self._after = after

    def stop(self):
        self._fin.cancel()
        self._after(None)


class Mezcla:
    def __init__(self, musica, volumen):
        self.musica, self.volumen, self.dicho = musica, volumen, []

    def decir(self, voz):
        self.dicho.append(voz)


class Cerebro:
    def __init__(self):
        self.anotadas, self.frases = [], []

    def tanda(self, ambiente, gustos, solo_nuevas=False):
        n = len(self.anotadas)
        return [{"title": "auto%d" % (n + k), "artist": "x"} for k in range(3)]

    def frase(self, tipo, datos, limpio):
        self.frases.append(tipo)
        return Path("/voz-%s.mp3" % tipo)

    def anotar(self, pista):
        self.anotadas.append(pista["title"])


def bajar(pedido, carpeta):
    if "rota" in pedido:
        return None
    ruta = tempfile.mkstemp(dir=carpeta)[1]
    return {"ruta": ruta, "title": pedido, "artist": "yt"}


class SalaTest(unittest.IsolatedAsyncioTestCase):
    def crear(self, vc=None, **kw):
        self.avisos = []

        async def avisar(m):
            self.avisos.append(m)

        self.cerebro = Cerebro()
        return Sala(vc or Vc(), self.cerebro, bajar, lambda r: r, lambda r: r, Mezcla,
                    {"pedidas": [], "artistas": []}, avisar, **kw)

    async def correr(self, sala, segundos):
        tarea = asyncio.create_task(sala.correr())
        await asyncio.sleep(segundos)
        sala.cerrada = True
        await asyncio.wait_for(tarea, 3)

    async def test_lo_pedido_va_primero_y_una_descarga_rota_no_la_deja_muda(self):
        sala = self.crear()
        sala.pedir("cancion rota", "Beto", 1)
        sala.pedir("Tu Boda", "Beto", 1)
        await self.correr(sala, 2.6)
        self.assertEqual(self.cerebro.anotadas[0], "Tu Boda")
        self.assertGreater(len(self.cerebro.anotadas), 2)
        self.assertIn("cancion rota", self.avisos[0])
        self.assertFalse(Path(sala.carpeta).exists())

    async def test_quien_pidio_salta_solo_y_los_demas_votan(self):
        sala = self.crear(Vc(dura_s=30))
        sala.pedir("Tu Boda", "Beto", 1)
        tarea = asyncio.create_task(sala.correr())
        await asyncio.sleep(0.2)
        self.assertEqual(sala.votar(2)[0], True)  # dos oyentes: con un voto basta
        await asyncio.sleep(0.2)
        self.assertIn("salto", self.cerebro.frases)
        sala.cerrada = True
        sala.vc.stop()
        await asyncio.wait_for(tarea, 3)

    async def test_no_habla_mientras_hablan(self):
        sala = self.crear(Vc(dura_s=0.6))
        voz = bytes([0x80, 0x78]) + bytes(60)

        async def platica():
            for _ in range(20):
                sala.escucha(voz)
                await asyncio.sleep(0.05)

        charla = asyncio.create_task(platica())
        await self.correr(sala, 0.4)
        self.assertEqual(sala.mezcla.dicho, [])
        charla.cancel()

    async def test_se_va_si_se_queda_sola(self):
        sala = self.crear(Vc(dura_s=30), sola_s=0.1)
        sala.vc.channel.voice_states = {9: None}
        await asyncio.wait_for(sala.correr(), 3)
        self.assertIn("sola", self.avisos[-1])


if __name__ == "__main__":
    unittest.main()
