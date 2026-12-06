# Fondos de Wallpaper Engine cuando no suena nada

`rotacion.py` (GNOME sobre X11). Tras `idle_minutes` sin música pone un fondo detrás del reproductor de Coucou y lo
cambia cada `rotate_minutes`; al sonar algo lo quita.

Requisitos: Wallpaper Engine instalado en Steam, `linux-wallpaperengine` compilado en `~/dev/linux-wallpaperengine`,
`xdotool`, `xprop`, `playerctl`, `mpv`.

Config: `~/.config/coucou-wallpaper/rotacion.json`. Cada perfil (`/tmp/zorin-profile`; sin él, `daily`) lleva una lista
de ids de fondo (`rotacion.py list`) o patrones de archivos de video. Lista vacía = todos los instalados. Un perfil que
no está usa la de `daily`. Se relee solo.

Órdenes: `rotacion.py list`, `rotacion.py next`, `rotacion.py toggle`. Pruebas: `python3 -m unittest test_rotacion`.

Una escena que el motor no sabe leer se salta hasta el siguiente arranque del servicio.

Elegir viendo las vistas previas: `python3 elegir.py` abre una pagina local y guarda en rotacion.json.
