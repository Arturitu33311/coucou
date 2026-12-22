# mpvpaper en sway headless

`Dockerfile` parte de `docs/sway-test` (imagen `coucou-sway`) y compila `mpvpaper` (GhostNaN/mpvpaper). `t.sh` (necesita `socat` y `ffmpeg` dentro) arranca sway headless, lanza `mpvpaper -o "<opciones de Coucou>" '*' av://lavfi:color=c=black` y comprueba por el socket IPC: `loadfile` cambia el video (`path`) y `saturation=-100` se aplica.

Hallazgo: `-o` se escribe en un archivo de configuracion de mpv donde `#` empieza un comentario, asi que `sub-color=#FFFFFF` y `background=#000000` llegaban vacios. `video_launch` (player/mpv.rs) ya usa `r/g/b` y omite `background`.

`cap.sh` (necesita ademas `grim` y `python3-pil`): captura la salida de sway con `grim` antes y despues de `loadfile`. Resultado: 1 color (vacio) -> 51 colores distintos, 100 % grises (`saturation=-100`), o sea que el video se dibuja de verdad en la capa Background.
