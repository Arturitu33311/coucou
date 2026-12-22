# Probar los scripts de KWin sin pantalla

Corre `kwin_wayland --virtual` (KWin 6.3 de Debian trixie) en Docker, abre clientes Wayland reales (`weston-simple-shm`, `mpv`) y ejecuta los scripts de Coucou contra él.

```sh
# 1. script del reproductor (Rust), volcado a un directorio
cd windows/src-tauri && mkdir -p /tmp/dump && touch ../target/release/coucou-hook
COUCOU_DUMP_KWIN=/tmp/dump cargo test --lib dump_kwin_script -- --ignored
# 2. imagen y prueba (desde la raíz del repo)
docker build -t coucou-kwin docs/kwin-test
docker run --rm --cap-add SYS_NICE -v "$PWD":/src2:ro -v "$PWD/docs/kwin-test":/h:ro -v /tmp/dump:/dump:ro coucou-kwin bash -c '
  mkdir -p /src && cp -r /src2/linux-wallpaper /src/ && cp /h/probe.js /h/run.py /src/
  export XDG_RUNTIME_DIR=/tmp/rt LANG=C.UTF-8; mkdir -m700 $XDG_RUNTIME_DIR
  dbus-run-session -- python3 /src/run.py'
```
`--cap-add SYS_NICE`: `kwin_wayland` trae esa capability en el binario y Docker la niega sin ella.

## Resultado (2026-12-22, KWin 6.3.6, pantalla virtual 1280x720)
- `desktop_player/kwin.rs`: `Visible(true)` sin ventanas, `false` con una ventana normal, `true` al cerrarla.
- Ventana de video (`coucou-video`): `keepBelow`, sin borde, fuera de la barra, en todos los escritorios, geometría 0,0,1280x720.
- `rotacion.py::script_kwin`: ventana `coucou-fondo` debajo, sin borde, en todos los escritorios, 640x360.
- `rotacion.py::script_cubierta` + `escuchar_cubierta`: `Cubierto` false → true (ventana a pantalla completa) → false.
- Dos monitores (`multi.py`, `--output-count 2`): solo cuentan las ventanas del monitor del reproductor y solo si al menos un cuarto de la ventana está dentro (misma regla que `visibility::on_area` en X11): ventana en el monitor 1 → oculta; movida al monitor 2 → visible; 12 % dentro → visible; 32 % dentro → oculta.
- Orden (`order.py`, un `mpv` titulado «Coucou desktop» hace de reproductor): `stackingOrder` = video < reproductor < otras ventanas, también tras relanzar el video.
- **App completa** (`app.sh` + `appcheck.py`, imagen `Dockerfile.full`: rust + Tauri + node + KWin): `npm ci && npx vite build`, `cargo build` (perfil debug, usa el devUrl `localhost:1420` servido con `python3 -m http.server` desde `windows/dist`) y se arranca `coucou` dentro del KWin virtual. El log de la app dice «desktop player: KWin script running (Plasma on Wayland)» y «window 1280x720 at 0,0», y la ventana real «Coucou desktop» queda `keepBelow`, sin borde, fuera de la barra, en todos los escritorios, 0,0 1280x720. La isla se crea como superficie layer-shell overlay (KWin la acepta). Sin portal de atajos (el contenedor no trae xdg-desktop-portal): cae a los comandos.
- **Plasma 5.27.5** (`Dockerfile.plasma5`, Debian bookworm; quita la capability del binario con `setcap -r` en vez de `--cap-add`): `run.py` da el mismo resultado que en Plasma 6: visibilidad true/false/true, video y fondo `keepBelow` + sin borde + todos los escritorios (`onAllDesktops`) + geometría, cobertura false/true/false. Eso ejercita las ramas `clientList`/`onAllDesktops`/`clientAdded` de los scripts.
Sin cubrir: el shell de Plasma (el KWin virtual no lo trae).
