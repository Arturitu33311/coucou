"""Qué poner y qué decir. El modelo, el catálogo, la voz y YouTube Music llegan desde fuera."""
import hashlib
import json
import sys
import threading
import time
from pathlib import Path

import reglas

PERSONA = """Eres Jinx, DJ de una llamada de Discord entre amigos que juegan. Hablas español de México.
Das UNA frase corta (máximo 25 palabras) de carrilla ligera y graciosa, sin molestar.
Usa SOLO los datos del JSON. No sabes nada del juego (ni rangos, partidas, marcadores, quién va ganando) ni de su vida.
No te burles del físico, la familia, el dinero ni temas personales. Puedes dar el nombre de quien pidió la canción.
Una palabra como "pinche" se permite muy de vez en cuando; insultos, nunca.
La primera palabra de tu frase NO puede ser ninguna de "no_empieces_con". No digas "confieso", "a que no" ni "te apuesto".
Tipos: "entrada" (acabas de llegar), "presenta" (la canción está empezando), "comenta" (ya va a la mitad: no la
anuncies ni digas lo que va a pasar), "salto" (acaban de saltar una canción).
"tendencia": true es lo único que permite decir que es nueva o está en tendencia.
Responde SOLO JSON: {"frase": "..."}"""

SELECCION = """Eres la DJ de una llamada de amigos en México. Elige canciones que existan de verdad.
Usa "ambiente" (lo que pidieron), "pedidas" y "artistas" (lo que le gusta al grupo). Artistas variados,
nada de repetir las de "recientes". Responde SOLO JSON: {"tracks": [{"title": "...", "artist": "..."}]}"""

TENDENCIAS_S = 6 * 3600
DESCANSO_S = 15 * 60  # a un modelo que falló no se le vuelve a preguntar enseguida


def _pista(t: dict, **extra):
    artistas = t.get("artists") or [{}]
    titulo, artista = t.get("title"), artistas[0].get("name")
    return {"title": titulo, "artist": artista, **extra} if titulo and artista else None


class Cerebro:
    def __init__(self, estado: Path, preguntar: list, catalogo, tts, ytm, tope_dia: int = 4000,
                 tope_mes: int = 20000, ahora=time.time):
        self.estado, self.preguntar, self.catalogo, self.tts, self.ytm = Path(estado), preguntar, catalogo, tts, ytm
        self.tope_dia, self.tope_mes, self.ahora = tope_dia, tope_mes, ahora
        (self.estado / "audio").mkdir(parents=True, exist_ok=True, mode=0o700)
        self.candado = threading.Lock()
        self.previas = self._leer("frases.json", [])
        self.descansa = {}  # modelo -> hasta cuándo
        self._moda = (0.0, [], [])  # (cuándo, tendencias, estrenos)

    def _leer(self, nombre: str, vacio):
        try:
            return json.loads((self.estado / nombre).read_text())
        except (OSError, ValueError):
            return vacio

    def _guardar(self, nombre: str, valor) -> None:
        tmp = self.estado / (nombre + ".tmp")
        tmp.write_text(json.dumps(valor, ensure_ascii=False))
        tmp.replace(self.estado / nombre)

    def _modelo(self, req: dict, sistema: str) -> dict:
        ultimo = None
        libres = [p for p in self.preguntar if self.ahora() >= self.descansa.get(p[0], 0)] or self.preguntar
        for nombre, preguntar in libres:
            try:
                crudo = preguntar(req, sistema) or ""
                datos = json.loads(crudo[crudo.find("{"):crudo.rfind("}") + 1])
                if isinstance(datos, dict):
                    return datos
            except Exception as e:  # noqa: BLE001
                ultimo = e
                self.descansa[nombre] = self.ahora() + DESCANSO_S
                print("dj: %s no respondió: %s" % (nombre, str(e)[:100]), file=sys.stderr, flush=True)
        raise RuntimeError("ningún modelo respondió: %s" % ultimo)

    def anotar(self, pista: dict) -> None:
        with self.candado:
            historial = self._leer("historial.json", [])
            historial.append({"title": pista["title"], "artist": pista["artist"], "t": self.ahora()})
            self._guardar("historial.json", historial[-600:])

    def tendencias(self):
        """(tendencias, estrenos como (artista, álbum)); se guarda unas horas."""
        cuando, moda, discos = self._moda
        if moda and self.ahora() - cuando < TENDENCIAS_S:
            return moda, discos
        try:
            listas = self.ytm.get_charts("MX").get("videos") or []
            top = self.ytm.get_playlist(listas[0]["playlistId"], limit=20)["tracks"]
            moda = [p for p in (_pista(t, tendencia=True) for t in top) if p]
            discos = self.ytm.get_explore().get("new_releases") or []
            self._moda = (self.ahora(), moda, discos)
        except Exception as e:  # noqa: BLE001
            print("dj: sin tendencias: %s" % str(e)[:100], file=sys.stderr, flush=True)
        return moda, discos

    def _nuevas(self, artistas: list) -> list:
        moda, discos = self.tendencias()
        conocidos = {reglas.plano(a) for a in artistas}
        estrenos = []
        for d in discos:
            if reglas.plano((d.get("artists") or [{}])[0].get("name") or "") in conocidos and len(estrenos) < 3:
                try:
                    pista = _pista(self.ytm.get_album(d["browseId"])["tracks"][0], tendencia=True)
                    estrenos += [pista] if pista else []
                except Exception:  # noqa: BLE001
                    continue
        return estrenos + moda

    def tanda(self, ambiente: str, gustos: dict, solo_nuevas: bool = False) -> list:
        historial = self._leer("historial.json", [])
        ahora = self.ahora()
        nuevas = reglas.variada(self._nuevas(gustos["artistas"]), historial, ahora)
        if solo_nuevas:
            return nuevas[:8]
        gusto = []
        try:
            req = {"ambiente": ambiente or "variado y con energía", **gustos,
                   "recientes": [[h["title"], h["artist"]] for h in historial[-60:]], "cuantas": 12}
            crudas = [{"title": str(t["title"])[:120], "artist": str(t["artist"])[:120]}
                      for t in self._modelo(req, SELECCION).get("tracks", [])[:14]
                      if isinstance(t, dict) and t.get("title") and t.get("artist")]
            gusto = reglas.variada(self.catalogo.real(crudas), historial, ahora)[:6]
        except Exception as e:  # noqa: BLE001
            print("dj: tanda sin modelo: %s" % str(e)[:100], file=sys.stderr, flush=True)
        if not gusto:
            return nuevas[:6]
        return reglas.intercalar(gusto, nuevas)

    def _caben(self, letras: int) -> bool:
        """Cuenta la voz antes de pedirla: un intento que falla también puede cobrarse."""
        hoy = time.strftime("%Y-%m-%d", time.localtime(self.ahora()))
        with self.candado:
            gastado = self._leer("gastado.json", {})
            mes = {k: v for k, v in gastado.items() if k[:7] == hoy[:7]}
            if mes.get(hoy, 0) + letras > self.tope_dia or sum(mes.values()) + letras > self.tope_mes:
                return False
            self._guardar("gastado.json", {**mes, hoy: mes.get(hoy, 0) + letras})
        return True

    def frase(self, tipo: str, datos: dict, limpio: bool):
        """El mp3 de una frase nueva que cumpla las reglas, o None: la música sigue sin ella."""
        usados = sorted({reglas.arranque(p) for p in self.previas[-8:]})
        for _ in range(3):
            try:
                req = {"tipo": tipo, **datos, "frases_anteriores": self.previas[-8:], "no_empieces_con": usados}
                texto = str(self._modelo(req, PERSONA).get("frase", "")).strip()
            except RuntimeError:
                return None
            motivo = reglas.revisar(texto, tipo, datos, self.previas, limpio)
            if motivo:
                print("dj: frase descartada (%s)" % motivo, flush=True)
                usados = sorted({*usados, reglas.arranque(texto)})
                continue
            ruta = self.estado / "audio" / (hashlib.sha256(texto.encode()).hexdigest() + ".mp3")
            if not ruta.exists():
                if not self._caben(len(texto)):
                    return None
                try:
                    ruta.write_bytes(self.tts(texto))
                except Exception as e:  # noqa: BLE001
                    print("dj: falló la voz: %s" % str(e)[:100], file=sys.stderr, flush=True)
                    return None
            with self.candado:
                self.previas = (self.previas + [texto])[-20:]
                self._guardar("frases.json", self.previas)
            return ruta
        return None
