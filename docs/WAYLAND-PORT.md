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

## Sigue sin portar (y por qué)
- **Video de fondo** (`video.rs`): mpv se incrusta con `--wid` en una ventana GTK X11; en Wayland no hay id y el reproductor cae a la escena de la página («no window for the video»). Portarlo: mpv con ventana propia (`--wayland-app-id=coucou-video --no-border`) y el mismo script de KWin con `keepBelow` y la geometría del monitor; el orden vídeo-bajo-página no está garantizado.
- **Fondos rotativos** (`rotacion.py`): Xlib/xdotool/xprop. Portar = reemplazar «qué ventanas hay» por el script de KWin y la ventana del fondo por mpv/linux-wallpaperengine con app-id + `keepBelow`.
- **COSMIC/wlroots**: el reproductor necesita layer-shell (capa Background) y `ext-foreign-toplevel-list`; sin código.
- **GNOME Wayland**: sin layer-shell ni API de ventanas; se sigue forzando XWayland.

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
