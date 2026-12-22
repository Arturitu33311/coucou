#!/usr/bin/env python3
"""Fondos de Wallpaper Engine cuando no suena nada (GNOME sobre X11).

Tras `idle_minutes` sin música pone un fondo como ventana de escritorio y lo cambia cada
`rotate_minutes`; al sonar algo lo quita. Las listas son por perfil (/tmp/zorin-profile).
Escenas: linux-wallpaperengine. Archivos de video: mpv.

  rotacion.py            el servicio
  rotacion.py list       fondos disponibles, con su id
  rotacion.py next       pasa al siguiente
  rotacion.py toggle     lo pone o lo quita ya, sin esperar
"""
import ctypes
import fcntl
import glob
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
STEAM = HOME / ".steam/debian-installation/steamapps"
RAICES = [STEAM / "workshop/content/431960", STEAM / "common/wallpaper_engine/projects/defaultprojects"]
ASSETS = STEAM / "common/wallpaper_engine/assets"
MOTOR = HOME / "dev/linux-wallpaperengine/build/output/linux-wallpaperengine"
CONFIG = HOME / ".config/coucou-wallpaper/rotacion.json"
# nunca /tmp: otro usuario podría dejar ahí un enlace con nuestro nombre
RUN = Path(os.environ.get("XDG_RUNTIME_DIR") or HOME / ".cache/coucou-wallpaper")
PIDFILE = RUN / "coucou-rotacion.pid"
LOCKFILE = RUN / "coucou-rotacion.lock"
# Coucou lee esto al pulsar Super para fotografiar el fondo en vez del video que tapa
NOTA = RUN / "coucou-fondo-ventana"
POR_DEFECTO = {"idle_minutes": 5, "rotate_minutes": 10, "fps": 30,
               "profiles": {"daily": [], "work": [], "game": [], "school": []}}


class Estado:
    def __init__(self):
        self.desde = None      # desde cuándo no suena nada
        self.puesto = None     # cuándo se puso el fondo actual


def decide(s, hay_musica, ahora, espera, rotar):
    """"mostrar" (poner o cambiar), "quitar" o None."""
    if hay_musica:
        s.desde = None
        if s.puesto is None:
            return None
        s.puesto = None
        return "quitar"
    if s.desde is None:
        s.desde = ahora
    vence = ahora - s.desde >= espera if s.puesto is None else ahora - s.puesto >= rotar
    if not vence:
        return None
    s.puesto = ahora
    return "mostrar"


def suena(salida):
    """`playerctl -a status -f '{{playerName}}\\t{{status}}'`. Los espejos del celular no cuentan."""
    for linea in salida.splitlines():
        nombre, _, estado = linea.partition("\t")
        if estado.strip() == "Playing" and not nombre.startswith("kdeconnect"):
            return True
    return False


def catalogo(raices):
    """{id: (carpeta, tipo, título)} de las escenas y videos instalados."""
    salida = {}
    for raiz in raices:
        for archivo in sorted(Path(raiz).glob("*/project.json")):
            try:
                datos = json.loads(archivo.read_text(encoding="utf-8-sig"))
                tipo = str(datos.get("type", "")).lower()
            except (OSError, ValueError, AttributeError):
                continue
            if tipo in ("scene", "video"):
                salida[archivo.parent.name] = (str(archivo.parent), tipo, str(datos.get("title", "")))
    return salida


def lista(cfg, perfil, cat):
    perfiles = cfg.get("profiles", {})
    pedidos = perfiles[perfil] if perfil in perfiles else perfiles.get("daily", [])
    if not pedidos:
        return [carpeta for carpeta, _, _ in cat.values()]
    salida = []
    for p in pedidos:
        if p in cat:
            salida.append(cat[p][0])
        else:
            salida += sorted(f for f in glob.glob(os.path.expanduser(p)) if os.path.isfile(f))
    return salida


def siguiente(fondos, actual, rotos):
    inicio = fondos.index(actual) + 1 if actual in fondos else 0
    for i in range(len(fondos)):
        candidato = fondos[(inicio + i) % len(fondos)]
        if candidato not in rotos:
            return candidato
    return None


def mal_ordenado(pila, fondo, reproductor, video):
    """`pila` de abajo arriba. Bien: video de Coucou < fondo < reproductor."""
    if fondo not in pila:
        return False
    i = pila.index(fondo)
    return (reproductor in pila and pila.index(reproductor) < i) or (video in pila and pila.index(video) > i)


def tapado(pila, reproductor, video):
    return reproductor in pila and video in pila and pila.index(video) > pila.index(reproductor)


# ── lo que toca el escritorio ──────────────────────────────────────────────────

def sh(*args, timeout=5):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def log(texto):
    print(time.strftime("%F %T"), texto, flush=True)


def morir_con_el_padre():
    ctypes.CDLL("libc.so.6").prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG


class _WMHints(ctypes.Structure):
    _fields_ = [("flags", ctypes.c_long), ("input", ctypes.c_int), ("initial_state", ctypes.c_int),
                ("icon_pixmap", ctypes.c_ulong), ("icon_window", ctypes.c_ulong), ("icon_x", ctypes.c_int),
                ("icon_y", ctypes.c_int), ("icon_mask", ctypes.c_ulong), ("window_group", ctypes.c_ulong)]


def sin_foco(ventana):
    """El fondo nunca toma el teclado: GNOME no deja poner nada encima de la ventana con foco, y el reproductor
    de Coucou quedaba debajo cada vez que volvia a salir."""
    x = ctypes.CDLL("libX11.so.6")
    x.XOpenDisplay.restype = ctypes.c_void_p
    pantalla_x = x.XOpenDisplay(None)
    if not pantalla_x:
        return
    d, w = ctypes.c_void_p(pantalla_x), ctypes.c_ulong(ventana)
    x.XSetWMHints(d, w, ctypes.byref(_WMHints(flags=1, input=0)))  # InputHint, no
    x.XSetWMProtocols(d, w, None, 0)  # ni WM_TAKE_FOCUS
    x.XCloseDisplay(d)


def a_la_vista(ventana):
    """Si hay que devolverle el foco: activar una ventana minimizada la volveria a abrir."""
    return bool(ventana) and "_NET_WM_STATE_HIDDEN" not in sh("xprop", "-id", ventana, "_NET_WM_STATE")


def lanzar(fondo, fps):
    """Arranca el fondo y lo convierte en ventana de escritorio. Devuelve el proceso, o None si falló."""
    if os.path.isdir(fondo):
        cmd = [str(MOTOR), "--window", "%sx%sx%sx%s" % tuple(pantalla()[i] for i in (2, 3, 0, 1)), "--assets-dir", str(ASSETS),
               "--silent", "--no-audio-processing", "--fps", str(fps), fondo]
        cwd = str(MOTOR.parent)
    else:
        cmd = ["mpv", "--no-config", "--no-audio", "--loop-file=inf", "--hwdec=auto-safe", "--no-border",
               "--panscan=1", "--load-scripts=no", "--geometry=%sx%s+%s+%s" % pantalla(), "--", fondo]
        cwd = None
    activa = sh("xdotool", "getactivewindow")
    if not a_la_vista(activa):
        activa = ""
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         preexec_fn=morir_con_el_padre)
    ventana = ""
    limite = time.monotonic() + 20
    while not ventana and p.poll() is None and time.monotonic() < limite:
        # cuanto antes se la pille, menos se ve como ventana normal
        ventana = (sh("xdotool", "search", "--onlyvisible", "--pid", str(p.pid)).split() or [""])[-1]
        time.sleep(0.05)
    if not ventana:
        parar(p)
        return None
    sh("xdotool", "windowunmap", "--sync", ventana)
    sh("xprop", "-id", ventana, "-f", "_NET_WM_WINDOW_TYPE", "32a",
       "-set", "_NET_WM_WINDOW_TYPE", "_NET_WM_WINDOW_TYPE_DESKTOP")
    sin_foco(int(ventana))
    sh("xdotool", "windowmap", ventana)
    if activa:
        sh("xdotool", "windowactivate", activa)
    ordenar(int(ventana))  # ya en su sitio mientras se comprueba: ni tapa el reproductor ni se hace esperar
    time.sleep(1.5)  # las escenas que el motor no sabe leer mueren aquí
    if p.poll() is not None:
        return None
    p.ventana = int(ventana)
    return p


def de_coucou(nombre):
    ids = sh("xdotool", "search", "--onlyvisible", "--name", "^%s$" % nombre).split()
    return int(ids[-1]) if ids else None


def vigilar_orden(p):
    """Coucou puede volver a subir su video por encima: se repone el orden solo cuando está mal."""
    pila = pila_actual()
    reproductor, video = de_coucou("Coucou desktop"), de_coucou("Coucou video")
    if not mal_ordenado(pila, p.ventana, reproductor, video):
        return
    ordenar(p.ventana)
    # GNOME suele ignorar la orden de subir: volver a mapear el fondo y luego el reproductor si los ordena
    if reproductor and mal_ordenado(pila_actual(), p.ventana, reproductor, video):
        for ventana in (p.ventana, reproductor):
            sh("xdotool", "windowunmap", "--sync", str(ventana))
            sh("xdotool", "windowmap", "--sync", str(ventana))


def destapar_reproductor():
    """Sin fondo puesto: si el video de Coucou quedó sobre su reproductor, se vuelve a mapear el reproductor."""
    reproductor, video = de_coucou("Coucou desktop"), de_coucou("Coucou video")
    if reproductor and video and tapado(pila_actual(), reproductor, video):
        log("el video tapaba el reproductor: lo vuelvo a mapear")
        sh("xdotool", "windowunmap", "--sync", str(reproductor))
        sh("xdotool", "windowmap", "--sync", str(reproductor))


def pila_actual():
    return [int(x, 16) for x in re.findall(r"0x[0-9a-f]+", sh("xprop", "-root", "_NET_CLIENT_LIST_STACKING"))]


def ordenar(fondo):
    """De abajo arriba: video de Coucou, el fondo, el reproductor de Coucou."""
    sh("xdotool", "windowraise", str(fondo))
    for reproductor in sh("xdotool", "search", "--onlyvisible", "--name", "^Coucou desktop$").split():
        sh("xdotool", "windowraise", reproductor)


def monitor_reproductor(lineas):
    """(ancho, alto, x, y) del monitor del reproductor de Coucou, de `xrandr --listmonitors`: el mayor que no es el
    principal (una TV por HDMI); sin otro, el principal. Es la misma regla que `player_monitor_rect` de Coucou.
    None si no se pudo leer."""
    monitores = []
    for linea in lineas:
        m = re.match(r"\s*\d+:\s+\+(\*?)\S+\s+(\d+)/\d+x(\d+)/\d+\+(-?\d+)\+(-?\d+)", linea)
        if m:
            monitores.append((bool(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5))))
    if not monitores:
        return None
    principal = next((m for m in monitores if m[0]), monitores[0])
    otros = [m for m in monitores if m is not principal]
    elegido = max(otros, key=lambda m: m[1] * m[2]) if otros else principal
    return elegido[1:]


def pantalla():
    """(ancho, alto, x, y) como texto, para el motor y para mpv."""
    elegido = monitor_reproductor(sh("xrandr", "--listmonitors").splitlines()[1:])
    if elegido:
        return tuple(str(n) for n in elegido)
    ancho, _, alto = sh("xdotool", "getdisplaygeometry").partition(" ")
    return (ancho or "1920", alto or "1080", "0", "0")


def parar(p):
    if p is None or p.poll() is not None:
        return
    p.terminate()
    try:
        p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        p.kill()


def leer_config():
    if not CONFIG.exists():
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        CONFIG.write_text(json.dumps(POR_DEFECTO, indent=2) + "\n")
    try:
        return {**POR_DEFECTO, **json.loads(CONFIG.read_text())}
    except (OSError, ValueError) as e:
        log("config ilegible (%s): uso la de fábrica" % e)
        return POR_DEFECTO


def perfil(nota=Path("/tmp/zorin-profile"), entorno=os.environ):
    """El perfil de la sesion. La nota la borra apply-profile.sh al terminar de arrancar: queda el nombre de la sesion."""
    try:
        if texto := nota.read_text().strip():
            return texto
    except OSError:
        pass
    sesion = entorno.get("DESKTOP_SESSION", "")
    return sesion if sesion in POR_DEFECTO["profiles"] else "daily"


def modo(cfg, perfil_actual, hora):
    """El perfil que toca a esta hora: de noche, la lista "night" (si tiene fondos) en los perfiles que la admiten."""
    noche = {"from": 20, "to": 6, "over": ["daily", "game"], **cfg.get("night", {})}
    desde, hasta = noche["from"], noche["to"]
    es_de_noche = hora >= desde or hora < hasta if desde > hasta else desde <= hora < hasta
    if es_de_noche and cfg.get("profiles", {}).get("night") and perfil_actual in noche["over"]:
        return "night"
    return perfil_actual


def abrir_propio(ruta):
    """Abre para escribir sin seguir enlaces y sin vaciar lo que haya."""
    ruta.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    return os.fdopen(os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), "w")


def anotar(ventana, nota=NOTA):
    if ventana is None:
        nota.unlink(missing_ok=True)
        return
    with abrir_propio(nota) as f:
        f.truncate()
        f.write(str(ventana))


def servicio():
    candado = abrir_propio(LOCKFILE)
    try:
        fcntl.flock(candado, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("ya está corriendo")
    with abrir_propio(PIDFILE) as f:
        f.truncate()
        f.write(str(os.getpid()))
    orden = []
    signal.signal(signal.SIGUSR1, lambda *_: orden.append("next"))
    signal.signal(signal.SIGUSR2, lambda *_: orden.append("toggle"))
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    s, proceso, actual, rotos, forzado = Estado(), None, None, set(), False
    log("en marcha")
    try:
        while True:
            cfg = leer_config()
            ahora = time.monotonic()
            musica = suena(sh("playerctl", "-a", "status", "-f", "{{playerName}}\t{{status}}"))
            accion = None
            pedido = orden.pop() if orden else None
            if pedido == "toggle":
                forzado = proceso is None
                accion = "mostrar" if forzado else "quitar"
                s.puesto = ahora if forzado else None
                s.desde = None if not forzado else ahora
            elif pedido == "next" and proceso is not None:
                accion, s.puesto = "mostrar", ahora
            elif not (forzado and proceso is not None and not musica):
                accion = decide(s, musica, ahora, cfg["idle_minutes"] * 60, cfg["rotate_minutes"] * 60)
            elif ahora - s.puesto >= cfg["rotate_minutes"] * 60:
                accion, s.puesto = "mostrar", ahora
            if musica:
                forzado = False
            # se cayó solo (al apagarse la pantalla el motor se cierra): se vuelve a poner
            if accion is None and proceso is not None and proceso.poll() is not None:
                accion, proceso = "mostrar", None

            if accion == "quitar":
                parar(proceso)
                proceso = None
                anotar(None)
                log("quitado")
            elif accion == "mostrar":
                fondos = lista(cfg, modo(cfg, perfil(), time.localtime().tm_hour), catalogo(RAICES))
                while True:
                    elegido = siguiente(fondos, actual, rotos)
                    if elegido is None:
                        log("no hay fondos que funcionen para el perfil %s" % modo(cfg, perfil(), time.localtime().tm_hour))
                        break
                    nuevo = lanzar(elegido, cfg["fps"])
                    actual = elegido
                    if nuevo is not None:
                        parar(proceso)  # el anterior se va cuando el nuevo ya se ve
                        proceso = nuevo
                        anotar(proceso.ventana)
                        log("[%s] %s" % (modo(cfg, perfil(), time.localtime().tm_hour), elegido))
                        break
                    rotos.add(elegido)
                    log("no arranca, lo salto: %s" % elegido)
            elif proceso is not None:
                vigilar_orden(proceso)
            if proceso is None:
                destapar_reproductor()
            time.sleep(2)
    finally:
        anotar(None)
        parar(proceso)


def main(argv):
    if not argv:
        servicio()
    elif argv[0] == "list":
        for ident, (_, tipo, titulo) in catalogo(RAICES).items():
            print("%-24s %-6s %s" % (ident, tipo, titulo))
    elif argv[0] in ("next", "toggle"):
        try:
            pid = int(PIDFILE.read_text())
            os.kill(pid, signal.SIGUSR1 if argv[0] == "next" else signal.SIGUSR2)
        except (OSError, ValueError):
            sys.exit("el servicio no está corriendo")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
