# Coucou en Wayland: qué ya va, qué falta y cómo portarlo

> 2026-12-22 · auditoría del código en `unify/monorepo` 0bd39cd9 + investigación web. **Nada de lo "Falta" está probado en un compositor real**: se escribió sin KDE ni COSMIC a mano. Contexto: Plasma 6.8 (14-oct-2026) ya no trae sesión X11 y COSMIC es solo Wayland; la PC nueva (CachyOS) correrá uno de los dos.

## Ya funciona en Wayland (no tocar)
| Pieza | Cómo |
|---|---|
| Atajos globales | `portal.rs`: portal `GlobalShortcuts` (KDE, GNOME 48+, COSMIC, Hyprland). Viene del PR upstream #367. |
| Dictado (`flow/wayland.rs`) | Atajo por el portal (Activated/Deactivated = mantener para hablar) + `RemoteDesktop` para pegar Ctrl+V. |
| Portapapeles | `arboard` con `wayland-data-control`. |
| Isla (notch) | `libgtk-layer-shell` (`platform/linux.rs`). Requiere compositor con `wlr-layer-shell`. En GNOME Wayland no hay, y se fuerza XWayland (`prefer_x11_on_gnome`). |
| «Abrir terminal» de una sesión | `platform/linux_focus.rs`: en KDE Wayland un script de KWin cargado por D-Bus. |

## Solo X11 hoy (lo que se rompe)
1. **Reproductor de escritorio** (`desktop_player/*`): apagado en Wayland salvo Plasma (ver cambios). Incluye:
   - ventana del reproductor con tipo *desktop* bajo las demás ventanas (`prepare_desktop_player`);
   - **escritorio a la vista** (`visibility.rs`): EWMH (`_NET_CLIENT_LIST_STACKING`, `_NET_CURRENT_DESKTOP`); arranca solo si `XDG_SESSION_TYPE != wayland`;
   - **video de fondo** (`video.rs`): segundo mpv en una ventana *desktop* bajo el reproductor, con el compositor mezclando la página (transparente) encima;
   - **fondos rotativos** (`linux-wallpaper/rotacion.py`): Xlib + `xprop` + `xdotool` + `mpv --x11-name`, escrito para «GNOME sobre X11».
2. **Tecla Super global** para fotografiar el fondo (`wallpaper.rs::watch_super`): XInput 2 sobre la raíz de X. En Wayland (XWayland incluido) ningún cliente ve teclas que van a otra ventana.
3. **Oyente de teclas por XInput** de `flow/os_linux.rs`: es la ruta X11 del dictado; en Wayland ya se usa `flow/wayland.rs`.
4. Utilidades de ventana: `xdotool` (`platform/linux.rs`, `spotify_device.rs`, `visibility.rs`), `wmctrl` (`island_cmd.rs`), `xprop`, 32 usos de `_NET_WM`. Degradan en silencio (sin esa herramienta no recuerdan/restauran el foco); solo ven ventanas X11/XWayland.

## Cambios de esta rama (`feat/wayland-port`)
- `wallpaper.rs`: **fondo de escritorio por escritorio**: GNOME → `gsettings`, KDE → `plasma-apply-wallpaperimage <ruta>`, otro → `unsupported`. `watch_super` no arranca en Wayland: **la tecla Super se sustituye por un atajo del escritorio que ejecute `coucou --wallpaper-frame`** (esa orden ya existía); Ajustes de KDE → Atajos → Añadir comando.
- `desktop_player/kwin.rs` (nuevo): **reproductor de escritorio en Plasma Wayland**. Un script de KWin cargado por D-Bus (patrón de `linux_focus.rs`) mantiene la ventana «Coucou desktop» debajo de todo, sin barra/selector, en todos los escritorios y en el monitor del reproductor; y avisa por D-Bus (`Visible(bool)`) cuando el escritorio queda a la vista. `visibility.rs::start` lo usa en vez de EWMH; `desktop_player_allowed` y `prepare_desktop_player` (linux.rs) ya no exigen X11 cuando es Plasma Wayland. Pruebas unitarias de la generación del script (no se puede ejecutar KWin en el servidor).
- `rotacion.py`: en sesión Wayland sale con un mensaje claro; `COUCOU_FONDOS_X11=1` lo prueba por XWayland.
- `bridge.ts`: documenta las razones nuevas (`plasma`, `unsupported`).

- **Video de fondo en Plasma Wayland** (`player/mpv.rs`, `video.rs`, `kwin.rs`): sin id de ventana (`window_xid` devuelve 0), mpv abre ventana propia con `--wayland-app-id=coucou-video --title="Coucou video" --no-border`; el mismo script de KWin la reconoce por `resourceClass`, la deja debajo, con la geometría del monitor, y vuelve a subir el reproductor encima (la página es transparente sobre el video). El orden video < reproductor < otras ventanas está verificado en KWin 6.3.6 (`docs/kwin-test/order.py`).
- **Fondos rotativos en Plasma Wayland** (`rotacion.py`): mpv con `--wayland-app-id=coucou-fondo` (el motor de Wallpaper Engine, por XWayland) y un script de KWin cargado con `gdbus` por proceso (`script_kwin`), que lo deja debajo/sin borde/en todos los escritorios. Límite conocido: no se puede saber qué tapa el fondo, así que **no se congela** cuando hay ventanas encima (gasta CPU/GPU), y Coucou no puede fotografiar la ventana del fondo (usa el fotograma del video).

- **Reproductor de escritorio en COSMIC/wlroots** (`platform/linux.rs::prepare_desktop_player`): si el compositor tiene layer-shell y no es Plasma, la ventana es una superficie de la capa **Background** anclada a los cuatro bordes (debajo de todo por construcción) y se muestra siempre (ningún cliente puede listar las ventanas de otros). Atajos de teclado: `KEYBOARD_ON_DEMAND` al buscar. Sin probar en un compositor real; `COUCOU_LAYER_SHELL=0` lo desactiva.
- **Congelar el fondo tapado en Plasma Wayland** (`rotacion.py`): un segundo script de KWin calcula si las ventanas de otros cubren >= 85 % del monitor (misma rejilla que `cubre`) y avisa por D-Bus a Python (`fr.louisraille.CoucouFondo.Cubierto`, con PyGObject/`Gio`). **El canal KWin→Python está probado de verdad** (bus de sesión real en las pruebas); el cálculo de KWin, no.

- **Fondos rotativos en COSMIC/wlroots** (`rotacion.py`): `con_capas()` detecta el compositor; `cmd_capa()` pasa mpv a `mpvpaper -o "<opciones>" <salida> <archivo>` y el motor de Wallpaper Engine a `--screen-root <salida>` (salida por `COUCOU_FONDOS_SALIDA`, `*` = todas). Requiere `mpvpaper` instalado; sin él lo dice en el log. Sin congelado al taparse. Probado solo el armado de comandos.

## Verificado contra un KWin real (sin pantalla)
`docs/kwin-test/` corre `kwin_wayland --virtual` (6.3.6) en Docker con clientes Wayland reales: **los tres scripts de KWin funcionan** (visibilidad del escritorio, colocación del video y del fondo, detección de cobertura). La visibilidad del escritorio respeta el monitor del reproductor (como `on_area` en X11), verificado con dos monitores virtuales. **La app completa también se probó** dentro de ese KWin (la ventana «Coucou desktop» real queda debajo, sin borde, en todos los escritorios). **También verificado en Plasma 5.27.5** (ramas de API antigua de los scripts). No cubre el shell de Plasma. La capa Background de layer-shell (COSMIC/wlroots) se verificó en sway headless (`docs/sway-test/`): el compositor la acepta y la estira a la pantalla; no se probó la app completa ni `mpvpaper` (no está en Debian).

## Sigue sin portar (y por qué)
- **Video de fondo en COSMIC/wlroots:** mpv no habla layer-shell; haría falta `mpvpaper` o un cliente Wayland propio.
- **Fondos rotativos en COSMIC/wlroots:** igual (mpvpaper / `linux-wallpaperengine --screen-root` con layer-shell).
- **GNOME Wayland:** no ofrece layer-shell ni API de ventanas; se sigue forzando XWayland (y `rotacion.py` se niega salvo `COUCOU_FONDOS_X11=1`).
- **Probar todo en un compositor real** (Plasma 6, COSMIC).

## Diseño propuesto para el reproductor de escritorio en Wayland
**Primero comprobar el compositor** (en la PC nueva, antes de escribir código): `wayland-info | grep -E "layer_shell|foreign_toplevel|ext_"`. Las fuentes se contradicen sobre si KWin acepta `wlr-layer-shell` para fondos de otras apps; COSMIC y wlroots sí.

**KDE Plasma (probable en la PC):** ventanas Wayland normales + **un script de KWin** (la misma técnica de `linux_focus.rs::kwin`: cargar por D-Bus, `callDBus` de vuelta):
- el script marca la ventana del reproductor y la del video (por `resourceClass`/`caption`) con `keepBelow = true`, `noBorder`, `skipTaskbar`, `skipPager`, `skipSwitcher`, todos los escritorios, y la coloca/estira sobre el monitor principal o la TV;
- el mismo script (persistente) vigila `windowAdded/windowRemoved/windowActivated`, `minimizedChanged`, `currentDesktopChanged` y avisa por D-Bus cuando cambia «hay alguna ventana normal visible en este monitor» → reemplaza `visibility.rs`;
- el video: mpv como ventana normal con `--wayland-app-id=coucou-fondo` + las mismas reglas de KWin (debajo, sin borde, a pantalla completa del monitor).
Límite conocido: el orden entre dos ventanas `keepBelow` (video bajo la página) no está garantizado; si falla, un solo mpv con la página como OSD, o dibujar la página y el video en el mismo mpv.

**COSMIC / wlroots:** `gtk-layer-shell` capa `Background` para la página (ya hay precedente: `tauri-plugin-widgets`), y el video con una capa propia (mpvpaper o equivalente), porque `mpv` no habla layer-shell solo. Escritorio a la vista: protocolo `ext-foreign-toplevel-list`/`wlr-foreign-toplevel-management`.

**Fondo rotativo:** reescribir `rotacion.py` con el mismo patrón (mpv/engine en ventana debajo + script de KWin) o delegarlo a un plugin de Plasma de video (Smart Video Wallpaper Reborn) y que Coucou solo cambie el archivo.
**Tecla Super:** convertirla en un atajo más del portal `GlobalShortcuts` (acción «fondo desde el fotograma») en vez de escuchar el teclado.

## Prueba al llegar la PC (CachyOS + KDE o COSMIC)
1. `echo $XDG_SESSION_TYPE $XDG_CURRENT_DESKTOP; wayland-info | grep -E "layer_shell|toplevel"`.
2. Arrancar Coucou tal cual: ¿isla visible y en su sitio? ¿atajos por el portal (diálogo del escritorio)? ¿dictado con pegado? ¿«abrir terminal»?
3. `coucou-fondos` sin y con `COUCOU_FONDOS_X11=1`; reproductor de escritorio (esperado: apagado).
4. Botón «fondo desde el video»: GNOME/KDE debe cambiar el fondo.
5. Anotar qué falla y abrir una tarea por pieza del apartado «Diseño propuesto».

## Fuentes
- Plasma 6.8 sin X11: blogs.kde.org/2025/11/26/going-all-in-on-a-wayland-future · linuxiac.com (Plasma 6.8 released, drops X11) · planet.kde.org (david edmundson, 2026-06-02).
- Portal GlobalShortcuts y app id: PR Louis-CFM/coucou #367; issues de rivet #209, NexQ #222, rune #2.
- Fondos de video: Fresco (README), Papyrus, `mpvpaper`, Smart Video Wallpaper Reborn. Layer-shell: `tauri-plugin-widgets` (docs.rs), wiki de niri (capas).
- KWin por script: `kdotool` (jinliu/kdotool), discusiones de discuss.kde.org (kdotool, ventana activa en Wayland).

## Video del escritorio en compositores de capas (COSMIC, sway, Hyprland)

`player/mpv.rs::video_launch` lanza el video con `mpvpaper -o "<opciones de mpv>" '*' av://lavfi:color=c=black` cuando la sesion es Wayland, no es KDE ni GNOME y `mpvpaper` esta en el PATH; el reproductor queda en la capa Bottom encima. `video.rs::window_xid` devuelve 0 en ese caso y `None` si falta `mpvpaper` (no se muestra video, nunca una ventana de mpv suelta). Cubierto por prueba unitaria de los argumentos. **Verificado en sway headless** (`docs/mpvpaper-test/`): `input-ipc-server` dentro de `-o` crea el socket, `loadfile` por el socket cambia el video y las opciones se aplican. Fallo encontrado y corregido: `#` en `-o` es comentario (colores como `r/g/b`, sin `background`). La captura de la salida con `grim` confirma que el video se dibuja (en gris). Falta solo verlo en COSMIC y una pantalla real. Limitacion conocida: una ruta del socket con espacios romperia el `-o`.
