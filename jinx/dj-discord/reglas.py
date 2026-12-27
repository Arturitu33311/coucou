"""Lo que Jinx DJ puede decir, qué puede poner y cuándo hay silencio. Sin red ni Discord."""
import re
import unicodedata

INSULTOS = re.compile(r"\b(pendej|put[oa]s?\b|mierda|idiot|est[uú]pid|imb[eé]cil|joto|marica|gord[oa])", re.I)
GROSERIA = re.compile(r"\b(pinche|chinga|ching[oó]n|cabr[oó]n|verga|no mames)", re.I)
INVENTOS = re.compile(r"\b(rango|rank|nivel|partida|marcador|gan(an|ando|aron)|pierd|perdi|kill|muert|baja[s]? en el juego|"
                      r"mvp|clutch)", re.I)
MULETILLAS = re.compile(r"^\W*(confieso|a que\b|te apuesto|les apuesto|apuesto a)", re.I)
TENDENCIA = re.compile(r"\b(tendencia|trend|viral|estreno|reci[eé]n sali|nueva|nuevo)", re.I)
ANTICIPA = re.compile(r"no (vas|van) a (poder )?(dejar|aguantar|resistir)|prep[aá]r|ah[ií] viene|viene (una|un|la)|"
                      r"va a sonar|les voy a poner|lo que sigue", re.I)
ENTRE_GROSERIAS = 6
SIN_REPETIR_S = 7 * 86400
POR_ARTISTA_HORA = 2
VOZ_RTP = 120  # Discord solo manda este tipo mientras alguien habla


def plano(texto: str) -> str:
    sin = unicodedata.normalize("NFD", texto.lower())
    return re.sub(r"[^a-z0-9 ]+", " ", "".join(c for c in sin if unicodedata.category(c) != "Mn")).strip()


def sin_tags(frase: str) -> str:
    return re.sub(r"\[[a-z ,'-]{1,40}\]\s*", "", frase)


def arranque(frase: str) -> str:
    return (plano(sin_tags(frase)).split() or [""])[0]


def revisar(frase: str, tipo: str, datos: dict, previas: list, limpio: bool):
    """None si la frase se puede decir; si no, el motivo."""
    texto = sin_tags(frase).strip()
    if not 3 <= len(texto) <= 220:
        return "largo"
    # los nombres de canción y artista no son palabras de Jinx: se quitan antes de juzgar
    for nombre in (datos.get("cancion"), datos.get("artista"), datos.get("la_pidio")):
        if nombre:
            texto = re.sub(re.escape(nombre), " ", texto, flags=re.I)
    if INSULTOS.search(texto):
        return "insulto"
    if INVENTOS.search(texto):
        return "invento"
    if MULETILLAS.search(texto):
        return "muletilla"
    if TENDENCIA.search(texto) and not datos.get("tendencia"):
        return "no es tendencia"
    sabidos = {str(datos.get(k)) for k in ("saltos", "minutos_en_llamada", "hora")}
    if any(n not in sabidos for n in re.findall(r"\d+", texto)):
        return "número inventado"
    if tipo != "presenta" and ANTICIPA.search(texto):
        return "anticipa tarde"
    if arranque(frase) in {arranque(p) for p in previas[-8:]}:
        return "empieza igual"
    if GROSERIA.search(texto):
        if limpio:
            return "limpio"
        recientes = previas[-ENTRE_GROSERIAS:]
        if len(recientes) < ENTRE_GROSERIAS or any(GROSERIA.search(p) for p in recientes):
            return "grosería muy seguida"
    return None


def clave(t: dict):
    return plano(t["title"]), plano(t["artist"])


def variada(tracks: list, historial: list, ahora: float) -> list:
    """Sin canciones de los últimos 7 días y con máximo 2 del mismo artista por hora."""
    oidas = {clave(h) for h in historial if ahora - h["t"] < SIN_REPETIR_S}
    por_artista = {}
    for h in historial:
        if ahora - h["t"] < 3600:
            por_artista[plano(h["artist"])] = por_artista.get(plano(h["artist"]), 0) + 1
    salida = []
    for t in tracks:
        artista = plano(t["artist"])
        if clave(t) in oidas or por_artista.get(artista, 0) >= POR_ARTISTA_HORA:
            continue
        oidas.add(clave(t))
        por_artista[artista] = por_artista.get(artista, 0) + 1
        salida.append(t)
    return salida


def intercalar(gusto: list, nuevas: list, cada: int = 4) -> list:
    """Una de cada [cada] es de las nuevas, mientras haya."""
    salida, resto = [], list(nuevas)
    for t in gusto:
        salida.append(t)
        if resto and len(salida) % cada == cada - 1:
            salida.append(resto.pop(0))
    return salida


def votos_necesarios(oyentes: int) -> int:
    return max(1, (oyentes + 1) // 2)


HUECO_S = 2.0
VENTANA = {"comenta": (30.0, 60.0)}  # las demás presentan: solo al empezar


def turno(n: int):
    """Qué se dice en la canción número [n] de la llamada; en muchas, nada."""
    if n == 0:
        return "entrada"
    return {0: "presenta", 2: "comenta"}.get(n % 3)


def momento(tipo: str, transcurrido: float, callados: float) -> str:
    """"decir", "esperar" o "tarde" para una frase ya lista."""
    desde, hasta = VENTANA.get(tipo, (0.0, 15.0))
    if transcurrido > hasta:
        return "tarde"
    return "decir" if transcurrido >= desde and callados >= HUECO_S else "esperar"


class Oido:
    """Sabe cuánto llevan todos callados por los paquetes de voz que llegan; no descifra ni guarda nada."""

    def __init__(self):
        self.paquetes, self.ultimo = 0, None

    def paquete(self, datos: bytes, ahora: float) -> None:
        if len(datos) > 44 and datos[1] & 0x7F == VOZ_RTP:
            self.paquetes, self.ultimo = self.paquetes + 1, ahora

    def callados(self, ahora: float) -> float:
        return float("inf") if self.ultimo is None else ahora - self.ultimo
