"""Una llamada: la cola, lo que suena y cuándo habla Jinx. Discord llega desde fuera, así se prueba sin él."""
import asyncio
import os
import shutil
import tempfile
import time

import reglas

SOLA_S = 180
MAX_COLA = 25


class Sala:
    def __init__(self, vc, cerebro, bajar, fuente_musica, fuente_voz, mezcla, gustos: dict, avisar,
                 sola_s: float = SOLA_S):
        self.vc, self.cerebro, self.bajar, self.avisar, self.sola_s = vc, cerebro, bajar, avisar, sola_s
        self.fuente_musica, self.fuente_voz, self.Mezcla, self.gustos = fuente_musica, fuente_voz, mezcla, gustos
        self.pedidas, self.auto = [], []
        self.ambiente, self.solo_nuevas = "", False
        self.volumen, self.callado, self.limpio = 0.35, False, False
        self.actual, self.mezcla, self.votos = None, None, set()
        self.saltos, self.sonadas, self.saltada = 0, 0, False
        self.inicio, self.cerrada = time.monotonic(), False
        self.oido = reglas.Oido()
        self.siguiente = None  # tarea que ya baja la que sigue
        self.carpeta = tempfile.mkdtemp(prefix="jinxdj-")

    def escucha(self, datos: bytes) -> None:
        self.oido.paquete(datos, time.monotonic())

    def oyentes(self) -> int:
        return max(0, len(self.vc.channel.voice_states) - 1)

    # ── la cola ──────────────────────────────────────────────────────────

    def pedir(self, texto: str, quien: str, quien_id: int) -> bool:
        if len(self.pedidas) >= MAX_COLA:
            return False
        self.pedidas.append({"pedido": texto, "la_pidio": quien[:32], "quien_id": quien_id})
        # lo pedido va antes que lo que se había preparado por cuenta propia
        if self.siguiente and not getattr(self.siguiente, "pedida", False):
            tarea, self.siguiente = self.siguiente, None
            self.auto.insert(0, tarea.item)
            tarea.cancel()
        return True

    def cambiar(self, ambiente: str | None = None, solo_nuevas: bool | None = None) -> None:
        if ambiente is not None:
            self.ambiente, self.solo_nuevas = ambiente[:200], False
        if solo_nuevas is not None:
            self.solo_nuevas = solo_nuevas
        self.auto = []
        if self.siguiente and not getattr(self.siguiente, "pedida", False):
            self.siguiente.cancel()
            self.siguiente = None

    def votar(self, quien_id: int):
        """(saltada, votos, necesarios)."""
        if not self.actual:
            return False, 0, 0
        self.votos.add(quien_id)
        necesarios = reglas.votos_necesarios(self.oyentes())
        if quien_id == self.actual.get("quien_id") or len(self.votos) >= necesarios:
            self.saltos, self.saltada = self.saltos + 1, True
            self.vc.stop()
            return True, len(self.votos), necesarios
        return False, len(self.votos), necesarios

    def _tomar(self):
        if self.pedidas:
            return self.pedidas.pop(0)
        return self.auto.pop(0) if self.auto else None

    async def _rellenar(self) -> None:
        if not self.pedidas and len(self.auto) < 2:
            nuevas = await asyncio.to_thread(self.cerebro.tanda, self.ambiente, self.gustos, self.solo_nuevas)
            self.auto += nuevas

    def _preparar(self, numero: int):
        item = self._tomar()
        if item is None:
            return None

        async def tarea():
            buscar = item.get("pedido") or "%s %s audio" % (item["title"], item["artist"])
            bajada = await asyncio.to_thread(self.bajar, buscar, self.carpeta)
            if bajada is None:
                return None
            # de lo que eligió Jinx valen sus nombres; de lo pedido, los del video
            lista = {**bajada, **item}
            lista["frase"] = await self._frase(reglas.turno(numero), lista)
            return lista

        t = asyncio.create_task(tarea())
        t.item, t.pedida = item, "pedido" in item
        return t

    # ── la voz ───────────────────────────────────────────────────────────

    def _datos(self, pista: dict) -> dict:
        return {"cancion": pista["title"], "artista": pista["artist"], "la_pidio": pista.get("la_pidio"),
                "saltos": self.saltos, "minutos_en_llamada": int((time.monotonic() - self.inicio) // 60),
                "hora": time.localtime().tm_hour, "tendencia": bool(pista.get("tendencia"))}

    async def _frase(self, tipo, pista: dict):
        if tipo is None or self.callado:
            return None
        ruta = await asyncio.to_thread(self.cerebro.frase, tipo, self._datos(pista), self.limpio)
        return (tipo, ruta) if ruta else None

    async def _hablar(self, frase, empezo: float, fin: asyncio.Event) -> None:
        tipo, ruta = frase
        while not fin.is_set() and not self.callado:
            ahora = time.monotonic()
            que = reglas.momento(tipo, ahora - empezo, self.oido.callados(ahora))
            if que == "decir":
                print("dj: habla (%s), %d paquetes de voz oídos" % (tipo, self.oido.paquetes), flush=True)
                self.mezcla.decir(self.fuente_voz(str(ruta)))
                return
            if que == "tarde":
                print("dj: frase omitida, sin hueco (%s)" % tipo, flush=True)
                return
            await asyncio.sleep(0.2)

    # ── el reproductor ───────────────────────────────────────────────────

    async def _sonar(self, pista: dict) -> None:
        loop, fin = asyncio.get_running_loop(), asyncio.Event()
        saltada, self.saltada = self.saltada, False
        frase = pista.get("frase")
        if saltada:
            frase = asyncio.create_task(self._frase("salto", pista))
        self.actual, self.votos = pista, set()
        self.mezcla = self.Mezcla(self.fuente_musica(pista["ruta"]), self.volumen)
        self.vc.play(self.mezcla, after=lambda error: loop.call_soon_threadsafe(fin.set))
        empezo = time.monotonic()
        self.cerebro.anotar(pista)
        self.sonadas += 1
        await self._rellenar()
        self.siguiente = self.siguiente or self._preparar(self.sonadas)
        if isinstance(frase, asyncio.Task):
            frase = await frase
        if frase:
            await self._hablar(frase, empezo, fin)
        sola_desde = None
        while not fin.is_set() and not self.cerrada:
            sola_desde = (sola_desde or time.monotonic()) if self.oyentes() == 0 else None
            if sola_desde is not None and time.monotonic() - sola_desde >= self.sola_s:
                await self.avisar("Me quedé sola, me voy.")
                self.cerrada = True
                self.vc.stop()
                break
            try:
                await asyncio.wait_for(fin.wait(), min(1.0, self.sola_s))
            except asyncio.TimeoutError:
                pass

    async def correr(self) -> None:
        fallas = 0
        try:
            while not self.cerrada:
                try:
                    if self.siguiente is None:
                        await self._rellenar()
                        self.siguiente = self._preparar(self.sonadas)
                    tarea, self.siguiente = self.siguiente, None
                    if tarea is None:
                        raise RuntimeError("no hay canciones")
                    try:
                        pista = await tarea
                    except asyncio.CancelledError:
                        if not tarea.cancelled():
                            raise
                        continue
                    if pista is None:
                        if tarea.pedida:
                            await self.avisar("No pude bajar «%s», sigo con otra." % tarea.item["pedido"][:80])
                        raise RuntimeError("no se pudo bajar")
                    await self._sonar(pista)
                    os.unlink(pista["ruta"])
                    fallas = 0
                except Exception as e:  # noqa: BLE001
                    fallas += 1
                    print("dj: %s" % str(e)[:160], flush=True)
                    if fallas >= 5:
                        await self.avisar("No consigo poner música ahora. Me salgo; prueba en un rato.")
                        break
                    await asyncio.sleep(min(2 * fallas, 10))
        finally:
            self.cerrada = True
            if self.siguiente:
                self.siguiente.cancel()
            shutil.rmtree(self.carpeta, ignore_errors=True)
