# Probar la capa Background (layer-shell) sin pantalla

sway headless (wlroots) + `gtk-layer-shell` con las mismas llamadas que `prepare_desktop_player` (capa Background, cuatro anclajes, zona exclusiva -1, teclado ninguno).

```sh
docker build -t coucou-sway docs/sway-test
docker run --rm -v "$PWD/docs/sway-test":/t:ro coucou-sway bash -c '
  export XDG_RUNTIME_DIR=/tmp/rt LANG=C.UTF-8 WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman; mkdir -m700 $XDG_RUNTIME_DIR
  echo "output HEADLESS-1 resolution 1280x720" > /tmp/sway.conf; sway -c /tmp/sway.conf >/tmp/sway.log 2>&1 &
  sleep 3; export WAYLAND_DISPLAY=wayland-1; dbus-run-session -- python3 /t/layer.py'
```
Resultado (2026-12-22): `soportado: True`, `is_layer_window: True`, tamaño 1280x720 (el compositor configuró la superficie a pantalla completa), capa `background`. `mpvpaper` no está en Debian y no se probó.
