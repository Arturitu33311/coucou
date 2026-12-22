#!/usr/bin/env python3
"""Fondos de Wallpaper Engine cuando no suena nada (GNOME sobre X11; Plasma sobre Wayland con KWin).

Tras `idle_minutes` sin música pone un fondo como ventana de escritorio y lo cambia cada
`rotate_minutes`; al sonar algo lo quita. Las listas son por perfil (/tmp/zorin-profile).
Escenas: linux-wallpaperengine. Archivos de video: mpv.

  rotacion.py            el servicio
  rotacion.py list       fondos disponibles, con su id
  rotacion.py next       pasa al siguiente
  rotacion.py fijos      clasifica las escenas (animada/FIJA) y prepara las imágenes fijas
  rotacion.py toggle     lo pone o lo quita ya, sin esperar
"""
import ctypes
import fcntl
import glob
import shutil
import json
import os
import re
import signal
import struct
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


def cubre(rects, ancho, alto, umbral=0.85, paso=40, ox=0, oy=0):
    """True si los rectángulos (x, y, w, h) tapan al menos `umbral` de la pantalla (muestreo en rejilla) cuyo
    origen está en (ox, oy) del escritorio."""
    total = tapados = 0
    for y in range(oy + paso // 2, oy + alto, paso):
        for x in range(ox + paso // 2, ox + ancho, paso):
            total += 1
            if any(rx <= x < rx + rw and ry <= y < ry + rh for rx, ry, rw, rh in rects):
                tapados += 1
    return total > 0 and tapados / total >= umbral


# ── lo que toca el escritorio ──────────────────────────────────────────────────

def sh(*args, timeout=5):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def log(texto):
    print(time.strftime("%F %T"), texto, flush=True)


_X = {}


def reparar_xauth():
    """Pone el XAUTHORITY vigente de gnome-shell. Actúa si el heredado falta O si ya no es el de la sesión
    (la cookie vieja sigue existiendo pero X la rechaza: pasa al recrearse la sesión X)."""
    actual = os.environ.get("XAUTHORITY", "")
    for pid in sh("pgrep", "-u", str(os.getuid()), "-x", "gnome-shell").split():
        try:
            for var in Path("/proc/%s/environ" % pid).read_bytes().split(b"\0"):
                if var.startswith(b"XAUTHORITY="):
                    nuevo = var[11:].decode()
                    if nuevo != actual and os.path.exists(nuevo):
                        os.environ["XAUTHORITY"] = nuevo
                        log("XAUTHORITY repuesto: %s" % nuevo)
                        return True
                    return False
        except OSError:
            continue
    return False


def rects_visibles(propios):
    """Rectángulos de las ventanas normales a la vista en el escritorio actual (sin el fondo ni los de Coucou).
    En Wayland no hay forma de leerlos desde fuera: nunca se considera tapado (el fondo no se congela)."""
    if en_wayland():
        return []
    try:
        from Xlib import X, display
        if "d" not in _X:
            _X["d"] = display.Display()
        d = _X["d"]
        root = d.screen().root
        atom = lambda n: d.intern_atom(n)
        actual = root.get_full_property(atom("_NET_CURRENT_DESKTOP"), X.AnyPropertyType)
        actual = actual.value[0] if actual is not None else 0
        lista = root.get_full_property(atom("_NET_CLIENT_LIST"), X.AnyPropertyType)
        salida = []
        for wid in (lista.value if lista is not None else []):
            if wid in propios:
                continue
            w = d.create_resource_object("window", wid)
            try:
                tipo = w.get_full_property(atom("_NET_WM_WINDOW_TYPE"), X.AnyPropertyType)
                if tipo is not None and any(t != atom("_NET_WM_WINDOW_TYPE_NORMAL") and t != atom("_NET_WM_WINDOW_TYPE_DIALOG")
                                            for t in tipo.value):
                    continue
                estado = w.get_full_property(atom("_NET_WM_STATE"), X.AnyPropertyType)
                if estado is not None and atom("_NET_WM_STATE_HIDDEN") in estado.value:
                    continue
                esc = w.get_full_property(atom("_NET_WM_DESKTOP"), X.AnyPropertyType)
                if esc is not None and esc.value[0] not in (actual, 0xFFFFFFFF):
                    continue
                clase = w.get_wm_class() or ("", "")
                nombre = w.get_wm_name() or ""
                if clase[-1].lower() in ("linux-wallpaperengine", "coucou-fondo", "hidamari") or \
                        nombre in ("Coucou video", "Coucou desktop"):
                    continue
                g = w.get_geometry()
                pos = root.translate_coords(w, 0, 0)
                salida.append((pos.x, pos.y, g.width, g.height))
            except Exception:
                continue
        return salida
    except Exception as e:
        _X.clear()
        if reparar_xauth():
            return rects_visibles(propios)
        log("no pude leer las ventanas: %s" % e)
        return []


def congelar(p, congelado):
    """SIGSTOP al fondo mientras una ventana lo tapa: no gasta CPU/GPU en lo que nadie ve."""
    if p is None:
        return
    for e in getattr(p, "extras", []):
        congelar(e, congelado)
    if p.poll() is not None:
        return
    try:
        p.send_signal(signal.SIGSTOP if congelado else signal.SIGCONT)
    except OSError:
        pass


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


# ── escenas sin movimiento real: se muestran como imagen fija, no con el motor 24/7 ───────────
FIJOS = Path(os.environ.get("XDG_CACHE_HOME") or HOME / ".cache") / "coucou-wallpaper/fijos"
# efectos que no mueven la imagen por sí solos (el "dot matrix" solo desplaza puntitos de media tinta encima)
EFECTOS_QUIETOS = ("dot_matrix", "tint", "opacity", "colorblind", "fisheye", "chromatic", "vignette", "blend",
                   "color_grading", "gradient_color", "hue_shift", "bloom", "blur_precise", "blurprecise")
_ANIMADA = {}


def leer_pkg(ruta):
    b = Path(ruta).read_bytes()
    o = 0
    n = struct.unpack_from("<I", b, o)[0]
    o += 4 + n
    c = struct.unpack_from("<I", b, o)[0]
    o += 4
    ents = []
    for _ in range(c):
        n = struct.unpack_from("<I", b, o)[0]
        o += 4
        nombre = b[o:o + n].decode()
        o += n
        off, tam = struct.unpack_from("<II", b, o)
        o += 8
        ents.append((nombre, off, tam))
    return {n: b[o + off:o + off + t] for n, off, t in ents}


def es_animada(carpeta):
    """Una escena se mueve si tiene partículas, scripts, sonido, video/gif, animaciones o efectos de movimiento.
    Ante la duda (no se pudo leer) cuenta como animada."""
    if carpeta in _ANIMADA:
        return _ANIMADA[carpeta]
    r = True
    try:
        f = leer_pkg(Path(carpeta) / "scene.pkg")
        sj = json.loads(f["scene.json"].decode("utf-8-sig"))
        r = any(n.endswith((".mp4", ".webm", ".gif")) for n in f)
        if sj.get("general", {}).get("camerashake"):
            r = True
        for o in sj.get("objects", []):
            if any(k in o for k in ("particle", "sound")) or o.get("animationlayers"):
                r = True
            if any(isinstance(v, dict) and "script" in v for v in o.values()):
                r = True
            for e in o.get("effects", []):
                if e.get("visible") is False:
                    continue
                if not any(q in str(e.get("file", "")) for q in EFECTOS_QUIETOS):
                    r = True
    except (OSError, KeyError, ValueError, struct.error):
        r = True
    _ANIMADA[carpeta] = r
    return r


def imagen_fija(carpeta, tamano):
    """PNG del primer cuadro de la escena (lo saca el motor una vez y queda en caché), o None."""
    destino = FIJOS / ("%s-%sx%s.png" % (Path(carpeta).name, *tamano))
    if destino.exists():
        return str(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".tmp.png")
    try:
        m = subprocess.Popen([str(MOTOR), "--window", "0x0x%sx%s" % tamano, "--assets-dir", str(ASSETS), "--silent",
                              "--no-audio-processing", "--disable-mouse", "--screenshot", str(tmp),
                              "--screenshot-delay", "20", carpeta], cwd=str(MOTOR.parent),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, preexec_fn=morir_con_el_padre)
        limite = time.monotonic() + 30
        while m.poll() is None and time.monotonic() < limite:
            if tmp.exists() and tmp.stat().st_size > 5000:
                time.sleep(0.5)  # que termine de escribir
                break
            time.sleep(0.2)
        parar(m)
    except OSError:
        pass
    if tmp.exists() and tmp.stat().st_size > 5000:
        tmp.rename(destino)
        return str(destino)
    tmp.unlink(missing_ok=True)
    return None


def lanzar(fondo, fps, mon=None):
    """Arranca el fondo y lo convierte en ventana de escritorio. Devuelve el proceso, o None si falló.
    `mon` = (ancho, alto, x, y) de otro monitor; sin él, el del reproductor."""
    tam, pos = (tuple(str(n) for n in mon[:2]), tuple(str(n) for n in mon[2:])) if mon else (pantalla(), origen())
    fija = imagen_fija(fondo, tam) if os.path.isdir(fondo) and not es_animada(fondo) else None
    if fija:
        cmd = ["mpv", "--no-config", "--no-audio", "--image-display-duration=inf", "--keep-open=yes", "--hwdec=no",
               "--no-border", "--panscan=1", "--x11-name=coucou-fondo", "--load-scripts=no",
               "--geometry=%sx%s+%s+%s" % (tam + pos), "--", fija]
        cwd = None
    elif os.path.isdir(fondo):
        cmd = [str(MOTOR), "--window", "%sx%sx%sx%s" % (pos + tam), "--assets-dir", str(ASSETS),
               "--silent", "--no-audio-processing", "--fps", str(fps), fondo]
        cwd = str(MOTOR.parent)
    else:
        cmd = ["mpv", "--no-config", "--no-audio", "--loop-file=inf", "--hwdec=auto-safe", "--no-border",
               "--panscan=1", "--x11-name=coucou-fondo", "--load-scripts=no", "--geometry=%sx%s+%s+%s" % (tam + pos), "--", fondo]
        cwd = None
    if en_wayland():
        return lanzar_wayland(cmd, cwd, tam, pos)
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
    time.sleep(3)  # las escenas que el motor no sabe leer mueren aquí
    if p.poll() is not None:
        return None
    p.ventana = int(ventana)
    ordenar(p.ventana)
    return p


def lanzar_wayland(cmd, cwd, tam, pos):
    """Wayland (Plasma): mpv con app-id propio (el motor, por XWayland), y un script de KWin lo pone de fondo."""
    capas = con_capas()
    if capas:
        cmd = cmd_capa(cmd, os.environ.get("COUCOU_FONDOS_SALIDA", "*"))
        if cmd[0] == "mpvpaper" and not shutil.which("mpvpaper"):
            log("falta mpvpaper: sin él no hay fondos en este compositor")
            return None
    elif cmd[0] == "mpv":
        cmd = cmd[:1] + ["--wayland-app-id=coucou-fondo"] + cmd[1:]
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         preexec_fn=morir_con_el_padre)
    p.script = None
    if capas:  # la capa Background ya queda debajo de todo: no hay nada que colocar
        time.sleep(3)
        if p.poll() is not None:
            return None
        p.ventana = None
        return p
    p.script = "coucou-fondo-%d" % p.pid
    if not cargar_kwin(p.script, script_kwin(p.pid, *pos, *tam)):
        log("KWin no aceptó el script del fondo")
        parar(p)
        return None
    time.sleep(3)  # las escenas que el motor no sabe leer mueren aquí
    if p.poll() is not None:
        descargar_kwin(p.script)
        return None
    p.ventana = None  # sin id de X11: Coucou no puede fotografiar la ventana y usa el fotograma del video
    return p


def de_coucou(nombre):
    ids = sh("xdotool", "search", "--onlyvisible", "--name", "^%s$" % nombre).split()
    return int(ids[-1]) if ids else None


def vigilar_orden(p):
    """Coucou puede volver a subir su video por encima: se repone el orden solo cuando está mal."""
    if en_wayland():
        return  # KWin ya lo mantiene debajo (keepBelow)
    pila = pila_actual()
    reproductor, video = de_coucou("Coucou desktop"), video_de_coucou()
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
    if en_wayland():
        return
    reproductor, video = de_coucou("Coucou desktop"), video_de_coucou()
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


def todos_los_monitores(lineas):
    """[(ancho, alto, x, y)] de `xrandr --listmonitors`."""
    out = []
    for linea in lineas:
        m = re.match(r"\s*\d+:\s+\+\*?\S+\s+(\d+)/\d+x(\d+)/\d+\+(-?\d+)\+(-?\d+)", linea)
        if m:
            out.append(tuple(int(m.group(i)) for i in (1, 2, 3, 4)))
    return out


def con_tv():
    """Hay más de un monitor: el video de Coucou va al mayor que no es el principal (una TV) y el reproductor con los
    fondos se queda en el principal."""
    return len(todos_los_monitores(sh("xrandr", "--listmonitors").splitlines()[1:])) > 1


def video_de_coucou():
    """La ventana del video de Coucou, salvo que esté en la otra pantalla (no tiene que ver con el orden de aquí)."""
    return None if con_tv() else de_coucou("Coucou video")


def monitor_reproductor(lineas):
    """(ancho, alto, x, y) del monitor principal, de `xrandr --listmonitors`: ahí van el reproductor de Coucou y los
    fondos (el video, si hay una TV, va a la otra pantalla). Misma regla que `primary_monitor_rect` de Coucou."""
    monitores = []
    for linea in lineas:
        m = re.match(r"\s*\d+:\s+\+(\*?)\S+\s+(\d+)/\d+x(\d+)/\d+\+(-?\d+)\+(-?\d+)", linea)
        if m:
            monitores.append((bool(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5))))
    if not monitores:
        return None
    return next((m for m in monitores if m[0]), monitores[0])[1:]


def _monitor():
    return monitor_reproductor(sh("xrandr", "--listmonitors").splitlines()[1:])


def pantalla():
    """(ancho, alto) del monitor del reproductor."""
    m = _monitor()
    if m:
        return (str(m[0]), str(m[1]))
    ancho, _, alto = sh("xdotool", "getdisplaygeometry").partition(" ")
    return (ancho or "1920", alto or "1080")


def origen():
    """(x, y) de ese monitor."""
    m = _monitor()
    return (str(m[2]), str(m[3])) if m else ("0", "0")


def parar(p):
    for e in getattr(p, "extras", []):
        parar(e)
    if p is not None and getattr(p, "script", None):
        descargar_kwin(p.script)
    if p is None or p.poll() is not None:
        return
    try:
        p.send_signal(signal.SIGCONT)  # si estaba congelado, no atiende SIGTERM
    except OSError:
        pass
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


def en_wayland(entorno=os.environ):
    """Sesión Wayland (y no se pidió COUCOU_FONDOS_X11=1, que fuerza el camino X11 por XWayland). Ahí no hay
    xdotool/xprop/EWMH: el fondo se coloca con un script de KWin (Plasma) y no se mide qué lo tapa."""
    return entorno.get("XDG_SESSION_TYPE", "").lower() == "wayland" and entorno.get("COUCOU_FONDOS_X11") != "1"


def desktops(entorno=os.environ):
    return [d.strip().upper() for d in entorno.get("XDG_CURRENT_DESKTOP", "").split(":") if d.strip()]


def con_capas(entorno=os.environ):
    """Wayland con un compositor que ofrece layer-shell (COSMIC, sway, Hyprland...): ni Plasma (KWin) ni GNOME."""
    return en_wayland(entorno) and not ({"KDE", "GNOME"} & set(desktops(entorno)))


def cmd_capa(cmd, salida="*"):
    """El comando de `lanzar` pasado a lo que pinta en la capa Background: mpv -> mpvpaper (imágenes y videos), el
    motor de Wallpaper Engine -> su `--screen-root`. `salida` es el nombre de la pantalla ('*' = todas)."""
    if cmd[0] == "mpv":
        fondo, opciones = cmd[-1], [a[2:] for a in cmd[1:-2] if a.startswith("--") and "=" in a and not a.startswith(("--x11", "--geometry", "--no-config", "--load-scripts"))]
        return ["mpvpaper", "-o", " ".join(["no-audio", "load-scripts=no"] + opciones), salida, fondo]
    if "--window" in cmd:
        i = cmd.index("--window")
        return cmd[:i] + ["--screen-root", salida] + cmd[i + 2:]
    return cmd


def script_kwin(pid, x, y, ancho, alto):
    """Script de KWin que, al aparecer la ventana del proceso `pid` (o si ya está), la deja como fondo: debajo de todo,
    sin borde, fuera de barra/selector, en todos los escritorios y sobre el monitor dado. Solo números nuestros."""
    pid, x, y, ancho, alto = (int(v) for v in (pid, x, y, ancho, alto))
    return """(function () {
    var PID = %d, GEO = {x: %d, y: %d, width: %d, height: %d};
    var plasma6 = typeof workspace.windowList === "function";
    function place(w) {
        if (w.pid !== PID) return;
        try {
            w.keepBelow = true; w.noBorder = true; w.skipTaskbar = true; w.skipPager = true; w.skipSwitcher = true;
            if (plasma6) w.desktops = []; else w.onAllDesktops = true;
            w.frameGeometry = GEO;
        } catch (e) {}
    }
    var list = plasma6 ? workspace.windowList() : workspace.clientList();
    for (var i = 0; i < list.length; i++) place(list[i]);
    var added = workspace.windowAdded || workspace.clientAdded;
    if (added) added.connect(place);
})();
""" % (pid, x, y, ancho, alto)


BUS_CUBIERTA = "fr.louisraille.CoucouFondo"
_W = {"cubierto": False}


def script_cubierta(x, y, ancho, alto, umbral=0.85, paso=40):
    """Script de KWin que avisa (`Cubierto(bool)`) cuando las ventanas normales de otros tapan >= `umbral` del monitor,
    con el mismo muestreo en rejilla que `cubre`. Solo números nuestros."""
    x, y, ancho, alto, paso = (int(v) for v in (x, y, ancho, alto, paso))
    umbral = float(umbral)
    return """(function () {
    var X = %d, Y = %d, W = %d, H = %d, STEP = %d, LIMIT = %r;
    var plasma6 = typeof workspace.windowList === "function";
    var last = null;
    function all() { return plasma6 ? workspace.windowList() : workspace.clientList(); }
    function here(w) {
        if (plasma6) return w.desktops.length === 0 || w.desktops.indexOf(workspace.currentDesktop) >= 0;
        return w.onAllDesktops || w.desktop === workspace.currentDesktop;
    }
    function ours(w) {
        return w.resourceClass === "coucou-fondo" || w.resourceClass === "coucou-video" ||
               w.resourceClass === "linux-wallpaperengine" || w.caption === "Coucou desktop";
    }
    function report() {
        var rects = [], l = all();
        for (var i = 0; i < l.length; i++) {
            var w = l[i];
            if (w.normalWindow && !w.minimized && !w.skipTaskbar && !ours(w) && here(w)) rects.push(w.frameGeometry);
        }
        var total = 0, covered = 0;
        for (var y = Y + STEP / 2; y < Y + H; y += STEP) {
            for (var x = X + STEP / 2; x < X + W; x += STEP) {
                total++;
                for (var j = 0; j < rects.length; j++) {
                    var r = rects[j];
                    if (x >= r.x && x < r.x + r.width && y >= r.y && y < r.y + r.height) { covered++; break; }
                }
            }
        }
        var now = total > 0 && covered / total >= LIMIT;
        if (now !== last) { last = now; callDBus("%s", "/", "%s", "Cubierto", now); }
    }
    function watch(w) {
        try { w.minimizedChanged.connect(report); } catch (e) {}
        try { w.frameGeometryChanged.connect(report); } catch (e) {}
        try { (w.desktopsChanged || w.desktopChanged).connect(report); } catch (e) {}
    }
    var l = all();
    for (var i = 0; i < l.length; i++) watch(l[i]);
    function on(names, fn) {
        for (var i = 0; i < names.length; i++) if (workspace[names[i]]) { workspace[names[i]].connect(fn); return; }
    }
    on(["windowAdded", "clientAdded"], function (w) { watch(w); report(); });
    on(["windowRemoved", "clientRemoved", "windowActivated", "clientActivated", "currentDesktopChanged"], report);
    report();
})();
""" % (x, y, ancho, alto, paso, umbral, BUS_CUBIERTA, BUS_CUBIERTA)


def escuchar_cubierta():
    """Dueño de BUS_CUBIERTA en el bus de sesión: guarda lo que KWin avisa en `_W["cubierto"]`. Necesita PyGObject
    (python3-gi); sin él devuelve False y el fondo no se congela. Hilo propio con su GLib.MainLoop."""
    try:
        import threading
        from gi.repository import Gio, GLib
    except Exception as e:
        log("sin PyGObject, el fondo no se congela al taparse: %s" % e)
        return False
    xml = ('<node><interface name="%s"><method name="Cubierto"><arg type="b" direction="in" name="v"/>'
           '</method></interface></node>' % BUS_CUBIERTA)
    info = Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0]

    def llamada(conexion, remitente, ruta, interfaz, metodo, params, invocacion):
        _W["cubierto"] = bool(params.unpack()[0])
        invocacion.return_value(None)

    def al_bus(conexion, nombre):
        conexion.register_object("/", info, llamada, None, None)

    Gio.bus_own_name(Gio.BusType.SESSION, BUS_CUBIERTA, Gio.BusNameOwnerFlags.NONE, al_bus, None, None)
    threading.Thread(target=GLib.MainLoop().run, daemon=True).start()
    return True


def cargar_kwin(nombre, texto):
    """Carga y ejecuta un script en KWin por D-Bus (gdbus). Devuelve True si KWin lo aceptó."""
    ruta = RUN / ("%s.js" % nombre)
    with abrir_propio(ruta) as f:
        f.truncate()
        f.write(texto)
    sh("gdbus", "call", "--session", "--dest", "org.kde.KWin", "--object-path", "/Scripting",
       "--method", "org.kde.kwin.Scripting.unloadScript", nombre)
    salida = sh("gdbus", "call", "--session", "--dest", "org.kde.KWin", "--object-path", "/Scripting",
                "--method", "org.kde.kwin.Scripting.loadScript", str(ruta), nombre)
    m = re.search(r"\((-?\d+),\)", salida)
    if not m or int(m.group(1)) < 0:
        return False
    for objeto in ("/Scripting/Script%s" % m.group(1), "/%s" % m.group(1)):  # Plasma 6, Plasma 5
        if sh("gdbus", "call", "--session", "--dest", "org.kde.KWin", "--object-path", objeto,
              "--method", "org.kde.kwin.Script.run") != "":
            return True
    return False


def descargar_kwin(nombre):
    sh("gdbus", "call", "--session", "--dest", "org.kde.KWin", "--object-path", "/Scripting",
       "--method", "org.kde.kwin.Scripting.unloadScript", nombre)
    (RUN / ("%s.js" % nombre)).unlink(missing_ok=True)


def servicio():
    if en_wayland() and "GNOME" in desktops():
        sys.exit("GNOME en Wayland no tiene layer-shell ni API de ventanas: la rotación de fondos necesita "
                 "COUCOU_FONDOS_X11=1 (XWayland) o Plasma/COSMIC; ver docs/WAYLAND-PORT.md")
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
    congelado, tapa_seguidas = False, 0
    log("en marcha")
    cubierta = False
    if en_wayland() and not con_capas():
        ancho, alto = (int(v) for v in pantalla())
        ox, oy = (int(v) for v in origen())
        cubierta = escuchar_cubierta() and cargar_kwin("coucou-fondo-cubierta", script_cubierta(ox, oy, ancho, alto))
    try:
        while True:
            cfg = leer_config()
            if not en_wayland():
                reparar_xauth()
            ahora = time.monotonic()
            # con una TV el video suena allá y el reproductor con sus fondos sigue en la laptop: la música no los quita
            musica = suena(sh("playerctl", "-a", "status", "-f", "{{playerName}}\t{{status}}")) and not con_tv()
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
            # perfil sin fondo (game por defecto): nada de motor de fondos mientras se juega
            if pedido is None and perfil() in cfg.get("sin_fondo", ["game"]):
                if proceso is not None:
                    parar(proceso)
                    proceso = None
                    anotar(None)
                    log("quitado: el perfil %s no lleva fondo" % perfil())
                forzado = False
                time.sleep(2)
                continue
            # se cayó solo (al apagarse la pantalla el motor se cierra): se vuelve a poner
            if accion is None and proceso is not None and proceso.poll() is not None:
                accion, proceso = "mostrar", None

            # cubierto = ventanas normales tapan casi toda la pantalla: se congela y no se rota (rotar crea una
            # ventana nueva que Pop Shell intentaba teselar: las ventanas "saltaban")
            tapa = False
            if proceso is not None and proceso.poll() is None:
                ancho, alto = (int(v) for v in pantalla())
                ox, oy = (int(v) for v in origen())
                tapa = _W["cubierto"] if cubierta else cubre(
                    rects_visibles({getattr(proceso, "ventana", 0)}), ancho, alto, ox=ox, oy=oy)
            if accion == "mostrar" and proceso is not None and pedido is None and tapa:
                accion, s.puesto = None, ahora - cfg["rotate_minutes"] * 60
            tapa_seguidas = tapa_seguidas + 1 if tapa else 0
            if accion is not None:
                congelado = False
            elif proceso is not None and (tapa_seguidas >= 2) != congelado:
                congelado = tapa_seguidas >= 2
                congelar(proceso, congelado)
                log("congelado" if congelado else "reanudado")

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
        if cubierta:
            descargar_kwin("coucou-fondo-cubierta")


def main(argv):
    if not argv:
        servicio()
    elif argv[0] == "list":
        for ident, (_, tipo, titulo) in catalogo(RAICES).items():
            print("%-24s %-6s %s" % (ident, tipo, titulo))
    elif argv[0] == "fijos":
        # clasifica el catálogo y prepara las imágenes fijas
        for ident, (carpeta, tipo, titulo) in catalogo(RAICES).items():
            if tipo == "scene":
                anim = es_animada(carpeta)
                if not anim:
                    imagen_fija(carpeta, pantalla())
                print("%-24s %s  %s" % (ident, "animada" if anim else "FIJA", titulo))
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
