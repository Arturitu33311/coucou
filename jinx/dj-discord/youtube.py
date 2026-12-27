"""Baja una canción entera de YouTube (bloquea parte de los intentos, así que se reintenta)."""
import json
import re
import subprocess
from pathlib import Path

YTDLP = str(Path(__file__).parent / "venv/bin/yt-dlp")
INTENTOS = 7
MAX_SEGUNDOS, MAX_BYTES = 900, "40M"
ADORNOS = re.compile(r"\s*[\(\[][^)\]]*(official|oficial|video|audio|lyric|letra|visualizer|hd|4k)[^)\]]*[\)\]]", re.I)


def limpiar(titulo: str) -> str:
    return ADORNOS.sub("", titulo).strip() or titulo


def nombres(d: dict, pedido: str):
    """(título, artista). Si el título ya dice "A - B", quien lo subió no es de fiar como artista."""
    titulo = limpiar(d.get("track") or d.get("title") or pedido)
    subio = d.get("uploader") or ""
    artista = d.get("artist") or ""
    if not artista and (subio.endswith(" - Topic") or " - " not in titulo):
        artista = subio.removesuffix(" - Topic")
    return titulo, artista.split(",")[0]


def bajar(pedido: str, carpeta: str):
    """{"ruta", "title", "artist"} o None."""
    for _ in range(INTENTOS):
        try:
            r = subprocess.run([YTDLP, "-q", "--no-warnings", "--no-playlist", "--js-runtimes", "node",
                                "--max-filesize", MAX_BYTES, "--match-filters", "duration<%d & !is_live" % MAX_SEGUNDOS,
                                "-f", "bestaudio/best", "-o", carpeta + "/%(id)s.%(ext)s", "--no-simulate",
                                "--print", "after_move:%(.{filepath,title,track,artist,uploader})j",
                                "--", "ytsearch1:" + pedido],
                               capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            continue
        if r.returncode == 0:
            # sin salida: el filtro lo descartó (muy largo, en vivo o muy pesado); repetir no cambia nada
            if not r.stdout.strip():
                return None
            d = json.loads(r.stdout.strip().splitlines()[-1])
            titulo, artista = nombres(d, pedido)
            return {"ruta": d["filepath"], "title": titulo, "artist": artista}
    return None
