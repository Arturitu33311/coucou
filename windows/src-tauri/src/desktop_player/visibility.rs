// "Desktop in view": true when the current workspace has no visible normal
// window of anyone else's, so the desktop player may show itself.
//
// X11 only, event-driven (EWMH): one blocking thread selects PropertyChange on
// the root and on each client, rereads _NET_CLIENT_LIST_STACKING,
// _NET_CURRENT_DESKTOP and each client's state when something changes, and
// shows or hides the player's window (window.rs) only when the answer flips.
// No polling. It also puts the player back over a wallpaper app's desktop
// window that comes up above it (the spike: Hidamari restarting).
//
// What the island routes on is not this answer but whether the window really is
// on screen (window.rs, `desktop-player-shown`): the window may not exist
// (Wayland under XWayland, no GTK window, no monitor yet) while this says true.
// Nothing is emitted from here: Desktop Mochi's window owns `desktop-visible`.

use std::sync::atomic::{AtomicBool, Ordering};

/// What matters of one top-level window.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Win {
    pub id: u32,
    /// `_NET_WM_DESKTOP`; 0xFFFFFFFF means every workspace; None = unknown (treated as sticky).
    pub desktop: Option<u32>,
    /// `_NET_WM_STATE_HIDDEN` (minimized).
    pub hidden: bool,
    /// An ordinary window (not a dock, desktop, notification, utility...).
    pub normal: bool,
    /// Belongs to this process (island, Mochi, the player itself).
    pub ours: bool,
    /// `_NET_WM_WINDOW_TYPE_DESKTOP`: a desktop-level window (the player, a wallpaper app's).
    pub desktop_type: bool,
    /// A desktop-type window whose WM_CLASS names Hidamari (the wallpaper app we stand in for).
    pub hidamari: bool,
    /// A wallpaper of the rotation (linux-wallpaper/rotacion.py): linux-wallpaperengine's or mpv's desktop window.
    pub wallpaper: bool,
    /// Where it is on the X screen (x, y, width, height), None when unknown (it then counts on every monitor).
    pub rect: Option<(i32, i32, u32, u32)>,
}

/// A place on the X screen: x, y, width, height.
pub type Area = (i32, i32, u32, u32);

/// Whether a window is on `area` for the player: at least a quarter of it is inside (a window dragged half onto the
/// TV covers the TV as much as the laptop; a sliver does not). Unknown place or no area: it counts.
pub fn on_area(rect: Option<Area>, area: Option<Area>) -> bool {
    let (Some((x, y, w, h)), Some((ax, ay, aw, ah))) = (rect, area) else { return true };
    let dx = (x + w as i32).min(ax + aw as i32) - x.max(ax);
    let dy = (y + h as i32).min(ay + ah as i32) - y.max(ay);
    dx > 0 && dy > 0 && (dx as i64 * dy as i64) * 4 >= w as i64 * h as i64
}

const ALL_DESKTOPS: u32 = 0xFFFF_FFFF;

/// True when no `normal && !hidden && !ours` window is on `current` (or on all workspaces).
pub fn desktop_visible(wins: &[Win], current: u32) -> bool {
    desktop_visible_on(wins, current, None)
}

/// The same, counting only the windows that are on `area` (the player's monitor): a window on the laptop screen
/// does not hide the player on the TV, nor the other way round.
pub fn desktop_visible_on(wins: &[Win], current: u32, area: Option<Area>) -> bool {
    !wins.iter().any(|w| {
        w.normal && !w.hidden && !w.ours && w.desktop.map_or(true, |d| d == current || d == ALL_DESKTOPS)
            && on_area(w.rect, area)
    })
}

/// True when someone else's desktop-type window sits above ours in `stacking`
/// (bottom to top, as `_NET_CLIENT_LIST_STACKING`). False while ours is not there.
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
pub fn foreign_desktop_above(stacking: &[Win]) -> bool {
    let Some(mine) = stacking.iter().rposition(|w| w.ours && w.desktop_type) else { return false };
    stacking[mine + 1..].iter().any(|w| w.desktop_type && !w.ours)
}

/// Whether a desktop-type window with this WM_CLASS is one of the rotation's wallpapers.
pub fn is_wallpaper(wm_class: &str) -> bool {
    let class = wm_class.to_ascii_lowercase();
    class.contains("wallpaperengine") || class.split_whitespace().any(|w| w == "mpv")
}

static WALLPAPER: AtomicBool = AtomicBool::new(false);

/// The page pulls this at startup, as `desktop_is_visible`.
#[tauri::command]
pub fn desktop_has_wallpaper() -> bool {
    WALLPAPER.load(Ordering::Relaxed)
}

/// Emitted when a rotation wallpaper comes up or goes away: the page lets it show through and rests.
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
pub const WALLPAPER_EVENT: &str = "desktop-has-wallpaper";

/// The background video's window (0 = not made yet), set by video.rs.
static VIDEO_XID: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);

#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
pub fn set_video_xid(xid: u32) {
    VIDEO_XID.store(xid, Ordering::Relaxed);
}

#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
pub(crate) fn video_xid() -> u32 {
    VIDEO_XID.load(Ordering::Relaxed)
}

/// Our process's windows count as ours, except the video window: it belongs under the player, so
/// for stacking it is like a wallpaper app's, and coming above the player raises the player back.
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
pub fn counts_as_ours(same_pid: bool, id: u32, video: u32) -> bool {
    same_pid && (video == 0 || id != video)
}

/// Raise only when a foreign desktop window has just come above ours: once per
/// time it happens, so a wallpaper app that raises itself back cannot make a loop,
/// and a raise that does nothing (no xdotool) is not retried on every event.
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
pub fn should_raise(was_above: bool, is_above: bool) -> bool {
    is_above && !was_above
}

/// Hidamari's X11 WM_CLASS (instance and class) contains "hidamari", any case.
pub fn is_hidamari(wm_class: &str) -> bool {
    wm_class.to_ascii_lowercase().contains("hidamari")
}

/// What to do about foreign desktop-type windows.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
pub enum Action {
    Raise,
    StopHidamari,
    None,
}

/// Decide, once per event. `shown`: our desktop window is really on screen (never
/// act otherwise: a player that cannot show must not remove the wallpaper).
/// `was_hidamari`: Hidamari was already present at the previous event (stop it
/// once per appearance, so a failed kill is not retried on every event).
/// `was_above`/`is_above`: as `should_raise`.
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
pub fn foreign_action(stacking: &[Win], shown: bool, was_hidamari: bool, was_above: bool) -> Action {
    if !shown {
        return Action::None;
    }
    let hidamari = stacking.iter().any(|w| w.hidamari && w.desktop_type && !w.ours);
    if hidamari && !was_hidamari {
        return Action::StopHidamari;
    }
    // Hidamari already had its one stop (or it is another wallpaper app): if it is
    // still above us (the kill failed, not flatpak...), raise like any foreign window.
    if should_raise(was_above, foreign_desktop_above(stacking)) {
        Action::Raise
    } else {
        Action::None
    }
}

/// A raise the window manager swallowed (live, the video window stayed over the player until the next restack)
/// is tried again, this many raises in all while something stays above, then left as it is: a wallpaper app that
/// raises itself back cannot make a loop.
pub const RAISE_TRIES: u8 = 3;

/// Whether the watcher should look again soon: something is still above after a raise of ours that did not stick.
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
pub fn retry_wanted(above: bool, raises: u8) -> bool {
    above && raises > 0 && raises < RAISE_TRIES
}

/// `was_above` as `foreign_action` takes it: a raise that has not stuck yet does not count as "already above".
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
pub fn was_above_for_action(above: bool, raises: u8) -> bool {
    above && raises >= RAISE_TRIES
}

/// What "something was above" is remembered as: only what an iteration really judged with the player on
/// screen. Live, the video window came above while the player was being shown (not judged yet); remembering
/// it as already above swallowed the raise, and the video covered the player until another restack (8 s).
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
pub fn next_above(judged: bool, is_above: bool) -> bool {
    judged && is_above
}

/// Whether Hidamari counts as handled after this event: only an actual
/// `StopHidamari` marks it, and only while its window is still present.
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
pub fn next_hidamari(present: bool, was_hidamari: bool, taken: Action) -> bool {
    present && (was_hidamari || taken == Action::StopHidamari)
}

static VISIBLE: AtomicBool = AtomicBool::new(false);

/// The last answer the watcher computed (false until it has run, or off X11).
/// Not whether the window is on screen: see `window::is_shown`.
pub fn current() -> bool {
    VISIBLE.load(Ordering::Relaxed)
}

/// The webview pulls this at startup: the first event fires before its listener exists.
#[tauri::command]
pub fn desktop_is_visible() -> bool {
    current()
}

/// Starts Hidamari (the laptop screen's wallpaper) if it is not running; nothing outside Linux.
pub fn ensure_hidamari() {
    #[cfg(target_os = "linux")]
    linux::ensure_hidamari();
}

/// Start the watcher on a Linux X11 session; nothing anywhere else.
pub fn start(app: tauri::AppHandle) {
    #[cfg(target_os = "linux")]
    {
        let wayland = std::env::var("XDG_SESSION_TYPE").map(|v| v.eq_ignore_ascii_case("wayland")).unwrap_or(false);
        if wayland || std::env::var_os("DISPLAY").is_none() {
            return;
        }
        let _ = std::thread::Builder::new().name("desktop-visible".into()).spawn(move || {
            if let Err(e) = linux::run(&app) {
                crate::log::line(format!("desktop-visible watcher stopped: {e}"));
            }
        });
    }
    #[cfg(not(target_os = "linux"))]
    let _ = app;
}

#[cfg(target_os = "linux")]
mod linux {
    use super::*;
    use crate::desktop_player::window;
    use std::collections::HashSet;
    use x11rb::connection::Connection;
    use x11rb::protocol::xproto::{AtomEnum, ChangeWindowAttributesAux, ConnectionExt, EventMask, Window};
    use x11rb::protocol::Event;
    use x11rb::rust_connection::RustConnection;

    type R<T> = Result<T, Box<dyn std::error::Error>>;

    pub struct Atoms {
        stacking: u32,
        current_desktop: u32,
        geometry: u32,
        wm_desktop: u32,
        wm_state: u32,
        hidden: u32,
        wtype: u32,
        t_normal: u32,
        t_dialog: u32,
        t_desktop: u32,
        pid: u32,
        wm_class: u32,
    }

    fn atom(c: &RustConnection, n: &str) -> R<u32> {
        Ok(c.intern_atom(false, n.as_bytes())?.reply()?.atom)
    }

    fn atoms(c: &RustConnection) -> R<Atoms> {
        Ok(Atoms {
            stacking: atom(c, "_NET_CLIENT_LIST_STACKING")?,
            current_desktop: atom(c, "_NET_CURRENT_DESKTOP")?,
            geometry: atom(c, "_NET_DESKTOP_GEOMETRY")?,
            wm_desktop: atom(c, "_NET_WM_DESKTOP")?,
            wm_state: atom(c, "_NET_WM_STATE")?,
            hidden: atom(c, "_NET_WM_STATE_HIDDEN")?,
            wtype: atom(c, "_NET_WM_WINDOW_TYPE")?,
            t_normal: atom(c, "_NET_WM_WINDOW_TYPE_NORMAL")?,
            t_dialog: atom(c, "_NET_WM_WINDOW_TYPE_DIALOG")?,
            t_desktop: atom(c, "_NET_WM_WINDOW_TYPE_DESKTOP")?,
            pid: atom(c, "_NET_WM_PID")?,
            wm_class: atom(c, "WM_CLASS")?,
        })
    }

    fn cards(c: &RustConnection, w: Window, prop: u32, kind: AtomEnum, max: u32) -> Vec<u32> {
        c.get_property(false, w, prop, kind, 0, max)
            .ok()
            .and_then(|r| r.reply().ok())
            .and_then(|r| r.value32().map(|v| v.collect()))
            .unwrap_or_default()
    }

    fn read_win(c: &RustConnection, a: &Atoms, root: Window, id: Window, me: u32) -> Win {
        let desktop = cards(c, id, a.wm_desktop, AtomEnum::CARDINAL, 1).first().copied();
        let hidden = cards(c, id, a.wm_state, AtomEnum::ATOM, 64).contains(&a.hidden);
        let types = cards(c, id, a.wtype, AtomEnum::ATOM, 16);
        let normal = types.is_empty() || types.iter().any(|t| *t == a.t_normal || *t == a.t_dialog);
        let ours = counts_as_ours(cards(c, id, a.pid, AtomEnum::CARDINAL, 1).first() == Some(&me), id, video_xid());
        let desktop_type = types.contains(&a.t_desktop);
        let hidamari = desktop_type && !ours && wm_class(c, a, id).map_or(false, |s| is_hidamari(&s));
        let wallpaper = desktop_type && !ours && id != video_xid() && wm_class(c, a, id).map_or(false, |s| is_wallpaper(&s));
        let rect = (|| {
            let g = c.get_geometry(id).ok()?.reply().ok()?;
            let t = c.translate_coordinates(id, root, 0, 0).ok()?.reply().ok()?;
            Some((t.dst_x as i32, t.dst_y as i32, g.width as u32, g.height as u32))
        })();
        Win { id, desktop, hidden, normal, ours, desktop_type, hidamari, wallpaper, rect }
    }

    /// WM_CLASS is two NUL-separated strings (instance, class); joined with a space.
    fn wm_class(c: &RustConnection, a: &Atoms, id: Window) -> Option<String> {
        let r = c.get_property(false, id, a.wm_class, AtomEnum::STRING, 0, 64).ok()?.reply().ok()?;
        Some(String::from_utf8_lossy(&r.value).replace('\0', " "))
    }

    /// (desktop in view, the stacking list read)
    fn compute(c: &RustConnection, a: &Atoms, root: Window, watched: &mut HashSet<Window>, area: Option<Area>) -> (bool, Vec<Win>) {
        let current = cards(c, root, a.current_desktop, AtomEnum::CARDINAL, 1).first().copied().unwrap_or(0);
        let me = std::process::id();
        let mut wins = Vec::new();
        for id in cards(c, root, a.stacking, AtomEnum::WINDOW, 4096) {
            if watched.insert(id) {
                // State changes (minimize, move to another workspace) arrive as PropertyNotify on the client, moves
                // and resizes (to the other monitor) as ConfigureNotify.
                let _ = c.change_window_attributes(
                    id,
                    &ChangeWindowAttributesAux::new().event_mask(EventMask::PROPERTY_CHANGE | EventMask::STRUCTURE_NOTIFY),
                );
            }
            wins.push(read_win(c, a, root, id, me));
        }
        (desktop_visible_on(&wins, current, area), wins)
    }

    /// Hidamari draws its wallpaper on every monitor, the TV too, over the player\'s own background. The window it
    /// has on the player\'s monitor is unmapped (once per window): the laptop screen keeps its wallpaper.
    fn park_hidamari(app: &tauri::AppHandle, c: &RustConnection, wins: &[Win], parked: &mut HashSet<Window>) {
        let live: HashSet<Window> = wins.iter().map(|w| w.id).collect();
        parked.retain(|id| live.contains(id));
        if !window::on_other_monitor(app) {
            return;
        }
        let area = window::player_rect(app);
        for w in wins.iter().filter(|w| w.hidamari && w.rect.is_some() && on_area(w.rect, area)) {
            if parked.insert(w.id) {
                let _ = c.unmap_window(w.id);
                let _ = c.flush();
                crate::log::line("desktop player: Hidamari\'s window on the player monitor hidden");
            }
        }
    }

    pub fn run(app: &tauri::AppHandle) -> R<()> {
        let (c, screen) = x11rb::connect(None)?;
        let root = c.setup().roots[screen].root;
        let a = atoms(&c)?;
        c.change_window_attributes(root, &ChangeWindowAttributesAux::new().event_mask(EventMask::PROPERTY_CHANGE))?;
        c.flush()?;

        let mut watched = HashSet::new();
        let (mut last, first) = compute(&c, &a, root, &mut watched, window::player_rect(app));
        let mut parked: HashSet<Window> = HashSet::new();
        park_hidamari(app, &c, &first, &mut parked);
        let mut above = foreign_desktop_above(&first);
        // true once we have dealt with the Hidamari window that is present (not before our window shows)
        let mut hidamari = false;
        // raises done since nothing was above (see RAISE_TRIES)
        let mut raises: u8 = 0;
        publish(app, last);
        publish_wallpaper(app, &first);
        loop {
            let retrying = retry_wanted(above, raises);
            let mut relevant = retrying;
            let mut refit = false; // a monitor was plugged in or out: the player moves to the right one
            let mut next = if retrying {
                // no event comes when a raise did not stick: look again soon
                std::thread::sleep(std::time::Duration::from_millis(400));
                c.poll_for_event()?
            } else {
                Some(c.wait_for_event()?)
            };
            // Drain what is already queued so a burst costs one recompute.
            while let Some(ev) = next {
                if let Event::ConfigureNotify(_) = ev {
                    relevant = true; // a window moved or was resized: maybe onto the other monitor
                }
                if let Event::PropertyNotify(p) = ev {
                    refit |= p.window == root && p.atom == a.geometry;
                    relevant |= if p.window == root {
                        p.atom == a.stacking || p.atom == a.current_desktop
                    } else {
                        p.atom == a.wm_state || p.atom == a.wm_desktop || p.atom == a.wtype
                    };
                }
                next = c.poll_for_event()?;
            }
            relevant |= refit; // the player's monitor changed: who is on it changed too
            if refit && window::is_shown() {
                window::show(app);
            }
            if !relevant {
                continue;
            }
            // Forget windows that left the list so the set doesn't grow forever.
            let live: HashSet<Window> = cards(&c, root, a.stacking, AtomEnum::WINDOW, 4096).into_iter().collect();
            watched.retain(|w| live.contains(w));
            let (now, wins) = compute(&c, &a, root, &mut watched, window::player_rect(app));
            park_hidamari(app, &c, &wins, &mut parked);
            publish_wallpaper(app, &wins);
            let now_above = foreign_desktop_above(&wins);
            let present = wins.iter().any(|w| w.hidamari);
            let mut taken = Action::None;
            let mut judged = false;
            if now != last {
                last = now;
                publish(app, now);
            } else if now {
                // One snapshot of "shown" per iteration: the action and the state both derive from it.
                let shown = window::is_shown();
                judged = shown;
                taken = foreign_action(&wins, shown, hidamari, was_above_for_action(above, raises));
                match taken {
                    Action::Raise => {
                        raises = raises.saturating_add(1);
                        if raises > 1 {
                            crate::log::line(format!("desktop player: still covered, raising again ({raises}/{RAISE_TRIES})"));
                        }
                        window::raise(app)
                    }
                    Action::StopHidamari if window::on_other_monitor(app) => {} // the laptop screen keeps it
                    Action::StopHidamari => stop_hidamari(),
                    Action::None => {}
                }
            }
            above = next_above(judged, now_above);
            if !now_above {
                raises = 0;
            }
            hidamari = next_hidamari(present, hidamari, taken);
        }
    }

    fn publish_wallpaper(app: &tauri::AppHandle, wins: &[Win]) {
        use tauri::Emitter;
        let present = wins.iter().any(|w| w.wallpaper);
        if WALLPAPER.swap(present, Ordering::Relaxed) != present {
            let _ = app.emit(WALLPAPER_EVENT, present);
        }
    }

    /// The desktop player stands in for Hidamari's wallpaper: stop it (the user's
    /// launcher restarts it when Coucou exits). Spawned, never waited on.
    /// With the player on a TV the laptop screen needs its wallpaper: Hidamari is started if it is not running.
    /// Spawned, never waited on (apart from reaping it in the background).
    pub fn ensure_hidamari() {
        let spawned = std::process::Command::new("sh")
            .args(["-c", "flatpak ps --columns=application | grep -q Hidamari || flatpak run io.github.jeffshee.Hidamari"])
            .stdin(std::process::Stdio::null())
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null())
            .spawn();
        if let Ok(mut child) = spawned {
            let _ = std::thread::Builder::new().name("hidamari-start".into()).spawn(move || {
                let _ = child.wait();
            });
        }
    }

    fn stop_hidamari() {
        match std::process::Command::new("flatpak")
            .args(["kill", "io.github.jeffshee.Hidamari"])
            .stdin(std::process::Stdio::null())
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null())
            .spawn()
        {
            Ok(mut child) => {
                crate::log::line("desktop player: stopping Hidamari (flatpak kill)");
                // Reap in the background so no zombie is left behind.
                let _ = std::thread::Builder::new().name("hidamari-kill".into()).spawn(move || {
                    let _ = child.wait();
                });
            }
            Err(e) => crate::log::line(format!("desktop player: could not stop Hidamari: {e}")),
        }
    }

    /// Records the answer and shows or hides the window to match (a show raises it too).
    fn publish(app: &tauri::AppHandle, v: bool) {
        VISIBLE.store(v, Ordering::Relaxed);
        if v {
            window::show(app);
        } else {
            window::hide(app);
        }
    }

    #[cfg(test)]
    mod live {
        /// Read-only look at the real session: `cargo test live_current -- --ignored --nocapture`.
        #[test]
        #[ignore]
        fn live_current() {
            let (c, screen) = x11rb::connect(None).unwrap();
            let root = c.setup().roots[screen].root;
            let a = super::atoms(&c).unwrap();
            let mut w = std::collections::HashSet::new();
            println!("(desktop_visible, foreign_desktop_above) = {:?}", super::compute(&c, &a, root, &mut w, None));
        }
        use x11rb::connection::Connection;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn w(id: u32, desktop: Option<u32>) -> Win {
        Win { id, desktop, hidden: false, normal: true, ours: false, desktop_type: false, hidamari: false, wallpaper: false, rect: None }
    }

    fn desk(id: u32, ours: bool) -> Win {
        Win { id, desktop: Some(ALL_DESKTOPS), hidden: false, normal: false, ours, desktop_type: true, hidamari: false, wallpaper: false, rect: None }
    }

    #[test]
    fn the_rotation_wallpapers_are_told_apart() {
        assert!(is_wallpaper("linux-wallpaperengine linux-wallpaperengine "));
        assert!(is_wallpaper("gl mpv "));
        assert!(!is_wallpaper("coucou Coucou "));
        assert!(!is_wallpaper("gnome-shell Gnome-shell "));
    }

    #[test]
    fn desktop_hidden_when_a_window_is_visible() {
        assert!(!desktop_visible(&[w(1, Some(0))], 0));
    }

    #[test]
    fn only_the_windows_on_the_players_monitor_hide_it() {
        let tv: Area = (0, 0, 3840, 2160);
        let laptop: Area = (222, 2160, 1920, 1080);
        let on = |r: Area| Win { rect: Some(r), ..w(1, Some(0)) };
        // a window on the laptop does not hide the player on the TV, and one on the TV does
        assert!(desktop_visible_on(&[on((300, 2200, 800, 600))], 0, Some(tv)));
        assert!(!desktop_visible_on(&[on((300, 2200, 800, 600))], 0, Some(laptop)));
        assert!(!desktop_visible_on(&[on((100, 100, 800, 600))], 0, Some(tv)));
        assert!(desktop_visible_on(&[on((100, 100, 800, 600))], 0, Some(laptop)));
        // half on each counts on both; a sliver of a quarter or less does not
        assert!(!desktop_visible_on(&[on((1000, 1700, 1000, 920))], 0, Some(laptop)));
        assert!(desktop_visible_on(&[on((1000, 2100, 1000, 800))], 0, Some(tv)));
        assert!(desktop_visible_on(&[on((0, 2100, 1000, 1000))], 0, Some(tv)));
        // unknown place or no area: counts everywhere, as before
        assert!(!desktop_visible_on(&[w(1, Some(0))], 0, Some(tv)));
        assert!(!desktop_visible_on(&[on((100, 100, 800, 600))], 0, None));
    }

    #[test]
    fn empty_workspace_shows_desktop() {
        assert!(desktop_visible(&[], 0));
        assert!(desktop_visible(&[w(1, Some(1))], 0));
    }

    #[test]
    fn minimized_windows_dont_count() {
        let mut x = w(1, Some(0));
        x.hidden = true;
        assert!(desktop_visible(&[x], 0));
    }

    #[test]
    fn sticky_windows_count() {
        assert!(!desktop_visible(&[w(1, Some(0xFFFF_FFFF))], 3));
    }

    #[test]
    fn our_own_windows_and_docks_dont_count() {
        let mut island = w(1, Some(0));
        island.ours = true;
        let mut plank = w(2, Some(0xFFFF_FFFF));
        plank.normal = false;
        assert!(desktop_visible(&[island, plank], 0));
    }

    #[test]
    fn a_wallpaper_window_above_ours_is_seen() {
        // bottom to top: our player, then Hidamari's window mapped again on top
        assert!(foreign_desktop_above(&[desk(1, true), desk(2, false)]));
        // raised back: ours on top
        assert!(!foreign_desktop_above(&[desk(2, false), desk(1, true)]));
    }

    #[test]
    fn nothing_to_raise_without_our_window_or_for_normal_windows() {
        assert!(!foreign_desktop_above(&[desk(2, false)]));
        assert!(!foreign_desktop_above(&[]));
        // a normal window above ours is meant to be there
        assert!(!foreign_desktop_above(&[desk(1, true), w(3, Some(0))]));
        // our other windows (island, Mochi) are not desktop windows of someone else
        let mut island = w(4, Some(0));
        island.ours = true;
        assert!(!foreign_desktop_above(&[desk(1, true), island]));
    }

    #[test]
    fn raise_only_when_a_wallpaper_window_has_just_come_above() {
        assert!(should_raise(false, true));
        // still above after our raise (it raised itself back, or no xdotool): no loop
        assert!(!should_raise(true, true));
        assert!(!should_raise(true, false));
        assert!(!should_raise(false, false));
    }

    #[test]
    fn a_video_that_came_above_while_the_player_was_being_shown_is_still_raised_over() {
        let (player, video) = (desk(7, true), desk(9, counts_as_ours(true, 9, 9)));
        // the iteration that showed the desktop: nothing judged, the video already listed above
        let above = next_above(false, foreign_desktop_above(&[player.clone(), video.clone()]));
        assert!(!above, "not remembered as already above");
        // the next restack, the player now on screen: the raise happens
        assert_eq!(foreign_action(&[player, video], true, false, above), Action::Raise);
    }

    #[test]
    fn a_raise_that_did_not_stick_is_retried_a_few_times_then_left() {
        assert!(!retry_wanted(false, 1), "nothing above: nothing to retry");
        assert!(!retry_wanted(true, 0), "not raised yet: the normal path");
        assert!(retry_wanted(true, 1) && retry_wanted(true, 2));
        assert!(!retry_wanted(true, RAISE_TRIES), "the last try was made: no loop");
        // while retrying, the action must not treat "above" as already seen
        assert!(!was_above_for_action(true, 1));
        assert!(was_above_for_action(true, RAISE_TRIES));
        let (player, video) = (desk(7, true), desk(9, counts_as_ours(true, 9, 9)));
        let stack = [player, video];
        assert_eq!(foreign_action(&stack, true, false, was_above_for_action(true, 1)), Action::Raise);
        assert_eq!(foreign_action(&stack, true, false, was_above_for_action(true, RAISE_TRIES)), Action::None);
    }

    #[test]
    fn the_video_window_is_not_ours_for_stacking() {
        assert!(counts_as_ours(true, 7, 0), "no video window yet: same pid is ours");
        assert!(counts_as_ours(true, 7, 9), "the player, with a video window elsewhere");
        assert!(!counts_as_ours(true, 9, 9), "the video window itself");
        assert!(!counts_as_ours(false, 9, 9));
        // The video window (ours by pid, but not for stacking) above the player: the player is raised.
        let video = desk(9, counts_as_ours(true, 9, 9));
        assert!(foreign_desktop_above(&[desk(7, true), video.clone()]));
        assert!(!foreign_desktop_above(&[video.clone(), desk(7, true)]), "video under the player: fine");
        assert_eq!(foreign_action(&[desk(7, true), video], true, false, false), Action::Raise);
    }

    fn hida(id: u32) -> Win {
        Win { hidamari: true, ..desk(id, false) }
    }

    #[test]
    fn hidamari_is_recognised_by_wm_class() {
        assert!(is_hidamari("hidamari Hidamari"));
        assert!(is_hidamari("io.github.jeffshee.Hidamari"));
        assert!(!is_hidamari("gnome-shell Gnome-shell"));
        assert!(!is_hidamari(""));
    }

    #[test]
    fn hidamari_is_stopped_once_while_our_window_shows() {
        let st = [hida(2), desk(1, true)];
        assert_eq!(foreign_action(&st, true, false, false), Action::StopHidamari);
        // already handled at the previous event: no second kill
        assert_eq!(foreign_action(&st, true, true, false), Action::None);
        // gone and back later: stopped again
        assert_eq!(foreign_action(&[hida(5), desk(1, true)], true, false, false), Action::StopHidamari);
    }

    #[test]
    fn nothing_is_stopped_while_our_window_is_not_shown() {
        assert_eq!(foreign_action(&[hida(2)], false, false, false), Action::None);
    }

    #[test]
    fn other_desktop_windows_keep_the_raise_behaviour() {
        let st = [desk(1, true), desk(2, false)];
        assert_eq!(foreign_action(&st, true, false, false), Action::Raise);
        assert_eq!(foreign_action(&st, true, false, true), Action::None);
        assert_eq!(foreign_action(&[desk(2, false), desk(1, true)], true, false, false), Action::None);
    }

    #[test]
    fn a_failed_stop_falls_back_to_raising() {
        // Hidamari still present after its one stop and now above us: raise, once
        let above = [desk(1, true), hida(2)];
        assert_eq!(foreign_action(&above, true, true, false), Action::Raise);
        assert_eq!(foreign_action(&above, true, true, true), Action::None);
        // first sight is still a stop, not a raise
        assert_eq!(foreign_action(&above, true, false, false), Action::StopHidamari);
    }

    #[test]
    fn hidamari_is_handled_only_by_an_actual_stop() {
        assert!(!next_hidamari(true, false, Action::None));
        assert!(!next_hidamari(true, false, Action::Raise));
        assert!(next_hidamari(true, false, Action::StopHidamari));
        assert!(next_hidamari(true, true, Action::None));
        // gone: forget it, so a later reappearance is stopped again
        assert!(!next_hidamari(false, true, Action::None));
    }
}
