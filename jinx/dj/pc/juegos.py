#!/usr/bin/env python3
"""Tells the DJ which game is open on this PC and, in one word, whether its owner is in class or programming, so
its music fits. Only the game's name, the wanted mood and that word leave the machine: command lines (Minecraft's
carries the account token) and calendar titles are never logged or sent.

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


CLASE = re.compile(r"\b(clase|laboratorio|lab|taller|curso|seminario)\b")
NO_CLASE = re.compile(r"\b(gym|gimnasio|entreno|entrenamiento|comida|trabajo|cita)\b")
AGENTES = [Path.home() / ".claude/projects", Path.home() / ".local/share/opencode"]
ACTIVO_S = 3 * 60  # keyboard or mouse used this recently: someone is at the screen


def en_clase(eventos, ahora):
    """Whether a class is on now. `eventos` are (title, start, end, repeats) from the calendar."""
    for titulo, ini, fin, repite in eventos:
        nombre = norma(titulo)
        if ini <= ahora < fin and fin - ini <= 8 * 3600 and not NO_CLASE.search(nombre) and (CLASE.search(nombre) or repite):
            return True
    return False


def calendario():
    """Today's events from GNOME's calendar service (the one Coucou reads), or none if it is not there."""
    try:
        from gi.repository import Gio, GLib
        bus, vistos = Gio.bus_get_sync(Gio.BusType.SESSION), {}
        nombre = "org.gnome.Shell.CalendarServer"

        def senal(_c, _s, _p, _i, cual, datos):
            if cual == "EventsAddedOrUpdated":
                for e in datos.unpack()[0]:
                    vistos[e[0]] = (e[1], e[2], e[3], e[0].count("\n") > 1 and bool(e[0].split("\n")[2]))

        ruta = "/org/gnome/Shell/CalendarServer"
        sub = bus.signal_subscribe(nombre, nombre, None, ruta, None, 0, senal)
        ahora = int(time.time())
        # wide on purpose: the service keeps one range for everyone, and this one holds any month on screen
        bus.call_sync(nombre, ruta, nombre, "SetTimeRange",
                      GLib.Variant("(xxb)", (ahora - 45 * 86400, ahora + 45 * 86400, False)), None, 0, 10000)
        espera = GLib.MainLoop()
        GLib.timeout_add_seconds(4, espera.quit)
        espera.run()
        bus.signal_unsubscribe(sub)
        return list(vistos.values())
    except Exception as e:  # noqa: BLE001
        log(f"sin calendario: {type(e).__name__}")
        return []


def quieto_s():
    """Seconds since the last key or pointer move; a big number when it can't be known."""
    try:
        r = subprocess.run(["busctl", "--user", "call", "org.gnome.Mutter.IdleMonitor",
                            "/org/gnome/Mutter/IdleMonitor/Core", "org.gnome.Mutter.IdleMonitor", "GetIdletime"],
                           capture_output=True, text=True, timeout=10)
        return int(r.stdout.split()[1]) / 1000
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return 1e9


def agentes_activos(carpetas, ahora):
    """A coding agent wrote to its session in the last minutes."""
    for base in carpetas:
        for patron in ("*/*.jsonl", "*.db*"):
            for f in base.glob(patron):
                try:
                    if ahora - f.stat().st_mtime < ACTIVO_S:
                        return True
                except OSError:
                    continue
    return False


def haciendo(eventos, ahora, quieto, programando):
    if en_clase(eventos, ahora):
        return "class"
    return "code" if programando and quieto < ACTIVO_S else ""


def clave():
    """The DJ's token, read from the server's vault into memory; never written on this machine."""
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "server",
                        "~/.hermes/hermes-agent/venv/bin/hermes-secrets get JINX_DJ_TOKEN"],
                       capture_output=True, text=True, timeout=30)
    return r.stdout.strip() if r.returncode == 0 else ""


def avisar(token, juego, mood, doing):
    req = urllib.request.Request(URL + "/context",
                                 data=json.dumps({"game": juego, "style": mood, "doing": doing}).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10):
        pass


def log(msg):
    print(f"{time.strftime('%F %T')} {msg}", flush=True)


def main():
    token, avisado, cuando = "", ("", ""), 0.0
    eventos, leidos = [], -1e9
    log("en marcha")
    while True:
        juego = juego_abierto(procesos(), bibliotecas()) or ""
        if time.monotonic() - leidos >= 15 * 60:
            eventos, leidos = calendario(), time.monotonic()
        ahora = time.time()
        estado = (juego, haciendo(eventos, ahora, quieto_s(), agentes_activos(AGENTES, ahora)))
        if estado != avisado or (any(estado) and time.monotonic() - cuando >= REPETIR_S):
            try:
                token = token or clave()
                if token:
                    avisar(token, juego, estilo(juego, reglas()) if juego else "", estado[1])
                    if estado != avisado:
                        log(f"jugando: {juego or '-'}; haciendo: {estado[1] or '-'}")
                    avisado, cuando = estado, time.monotonic()
            except (OSError, subprocess.SubprocessError) as e:
                log(f"no pude avisar al DJ: {e}")
                token = ""
        time.sleep(CADA_S)


if __name__ == "__main__":
    sys.exit(main())
