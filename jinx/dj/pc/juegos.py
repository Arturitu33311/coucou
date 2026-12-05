#!/usr/bin/env python3
"""Tells the DJ which game is open on this PC, so its music fits it. Only the game's name and the wanted mood
leave the machine; command lines (Minecraft's carries the account token) are never logged or sent.

Styles are editable in ~/.config/jinx-dj/juegos.json (written with the defaults the first time).
"""
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import urllib.request
from pathlib import Path

URL = os.environ.get("DJ_URL", "https://server.tail3dac6b.ts.net:8940")
CONFIG = Path.home() / ".config/jinx-dj/juegos.json"
CADA_S = 30
REPETIR_S = 60  # the server forgets a game it has not heard about for 3 minutes
NO_SON_JUEGOS = {"431960"}  # Wallpaper Engine
HERRAMIENTAS = ("proton", "steam linux runtime", "steamworks")
BIBLIOTECAS = [Path.home() / ".steam/steam/steamapps", Path.home() / ".steam/debian-installation/steamapps"]

TRISTES = ("canciones tristes o nostálgicas, del ambiente de The One That Got Away, Love Me Not o Tu Boda")
TRANQUILO = "tranquilo y relajado: lo-fi, acústico, corridos suaves"
ENERGIA = "mucha energía: corridos bélicos, rap, ritmos fuertes"
REGLAS = [
    {"si": ["drive", "driving", "truck", "forza", "assetto", "beamng", "need for speed", "gran turismo", "racing",
            "carreras"], "estilo": TRISTES},
    {"si": ["minecraft", "sims", "stardew", "animal crossing"], "estilo": TRANQUILO},
    {"si": ["call of duty", "cod", "counter strike", "valorant", "apex", "fortnite", "overwatch", "doom",
            "battlefield"], "estilo": ENERGIA},
]


def norma(texto):
    plano = unicodedata.normalize("NFKD", re.sub("[™®©]", " ", texto or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", plano).strip()


def estilo(juego, reglas):
    """The mood of the first rule whose word is in the game's name; "" lets the model guess from the name."""
    nombre = " %s " % norma(juego)
    for regla in reglas:
        if any(" %s " % norma(p) in nombre for p in regla.get("si", [])):
            return regla.get("estilo", "")
    return ""


def nombre_steam(appid, bibliotecas):
    for lib in bibliotecas:
        try:
            m = re.search(r'"name"\s+"([^"]+)"', (lib / f"appmanifest_{appid}.acf").read_text(errors="replace"))
        except OSError:
            continue
        if m and not m.group(1).lower().startswith(HERRAMIENTAS):
            return m.group(1)
    return None


def juego_abierto(procesos, bibliotecas):
    """The game among the running command lines, or None."""
    for args in procesos:
        linea = " ".join(args)
        if "SteamLaunch" in args:
            appid = next((a[6:] for a in args if a.startswith("AppId=")), "")
            if appid and appid not in NO_SON_JUEGOS and (nombre := nombre_steam(appid, bibliotecas)):
                return nombre
        if "--accessToken" in args and "minecraft" in linea.lower():
            return "Minecraft"
        if args and os.path.basename(args[0]) == "sober":
            return "Roblox"
        m = re.search(r"[/\\]Games[/\\]Heroic[/\\]([^/\\]+)[/\\].*\.exe", linea, re.I)
        if m:
            return m.group(1)
    return None


def procesos():
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                crudo = (d / "cmdline").read_bytes()
            except OSError:
                continue
            if crudo:
                yield [a.decode("utf-8", "replace") for a in crudo.rstrip(b"\0").split(b"\0")]


def bibliotecas():
    libs = list(BIBLIOTECAS)
    for base in BIBLIOTECAS:  # games kept on other disks
        try:
            vdf = (base / "libraryfolders.vdf").read_text(errors="replace")
        except OSError:
            continue
        libs += [Path(p) / "steamapps" for p in re.findall(r'"path"\s+"([^"]+)"', vdf)]
    return list(dict.fromkeys(libs))


def reglas():
    try:
        return json.loads(CONFIG.read_text())
    except FileNotFoundError:
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        CONFIG.write_text(json.dumps(REGLAS, ensure_ascii=False, indent=2) + "\n")
    except (OSError, ValueError) as e:
        log(f"no se pudo leer {CONFIG}: {e}; uso las reglas de fábrica")
    return REGLAS


def clave():
    """The DJ's token, read from the server's vault into memory; never written on this machine."""
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "server",
                        "~/.hermes/hermes-agent/venv/bin/hermes-secrets get JINX_DJ_TOKEN"],
                       capture_output=True, text=True, timeout=30)
    return r.stdout.strip() if r.returncode == 0 else ""


def avisar(token, juego, mood):
    req = urllib.request.Request(URL + "/context", data=json.dumps({"game": juego, "style": mood}).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10):
        pass


def log(msg):
    print(f"{time.strftime('%F %T')} {msg}", flush=True)


def main():
    token, avisado, cuando = "", "", 0.0
    log("en marcha")
    while True:
        juego = juego_abierto(procesos(), bibliotecas()) or ""
        if juego != avisado or (juego and time.monotonic() - cuando >= REPETIR_S):
            try:
                token = token or clave()
                if token:
                    avisar(token, juego, estilo(juego, reglas()) if juego else "")
                    if juego != avisado:
                        log(f"jugando: {juego}" if juego else "juego cerrado")
                    avisado, cuando = juego, time.monotonic()
            except (OSError, subprocess.SubprocessError) as e:
                log(f"no pude avisar al DJ: {e}")
                token = ""
        time.sleep(CADA_S)


if __name__ == "__main__":
    sys.exit(main())
