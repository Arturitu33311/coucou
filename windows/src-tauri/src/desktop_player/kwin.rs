// The desktop player on KDE Plasma's Wayland session.
//
// A Wayland client can neither put its window under the others nor see theirs, so a small KWin script does both,
// loaded over D-Bus (the way platform/linux_focus.rs brings a terminal forward) and left running:
//   * the player's window (caption `Coucou desktop`, our pid) is kept below, off the taskbar, pager and switcher,
//     on every desktop, and put on the player's monitor;
//   * whenever a window comes, goes, is minimized or moves desktop, or the desktop changes, it works out whether
//     any ordinary window of anyone else is on screen and calls `Visible(bool)` back, only when the answer flips.
//     That is what visibility.rs does with EWMH on X11: the player shows itself when the desktop is in view.
// Nothing user-written goes in the script: the numbers are ours and the one string is a constant.
// Untested on a real Plasma 6 (written without one): see docs/WAYLAND-PORT.md.

use std::io::Write;
use std::os::unix::fs::OpenOptionsExt;
use std::path::PathBuf;
use std::time::Duration;

use dbus::blocking::Connection;
use dbus::channel::MatchingReceiver;
use dbus::message::MatchRule;

/// The window the script watches for: what `window.rs` titles the player's window.
pub const CAPTION: &str = "Coucou desktop";
/// The video mpv's Wayland app id (player/mpv.rs launches it with it).
pub const VIDEO_CLASS: &str = "coucou-video";
const REPLY_INTERFACE: &str = "fr.louisraille.Coucou.Desktop";
const KWIN: &str = "org.kde.KWin";
/// One script, one name: loading again first unloads a stale copy left by a crashed run.
const SCRIPT_NAME: &str = "coucou-desktop";

/// A monitor's place: x, y, width, height in logical pixels.
pub type Rect = (i32, i32, u32, u32);

/// Whether this session is Plasma on Wayland, where this module is the way.
pub fn applies(session_type: &str, desktop: &str) -> bool {
    session_type.eq_ignore_ascii_case("wayland") && desktop.split(':').any(|d| d.trim().eq_ignore_ascii_case("kde"))
}

/// A bus unique name (`:1.42`), the only text from outside that reaches the script.
fn is_unique_name(name: &str) -> bool {
    let Some(rest) = name.strip_prefix(':') else { return false };
    let mut parts = rest.split('.');
    let ok = |p: Option<&str>| p.is_some_and(|p| !p.is_empty() && p.bytes().all(|b| b.is_ascii_digit()));
    ok(parts.next()) && ok(parts.next()) && parts.next().is_none()
}

/// The script. `geo` is the player monitor's (x, y, width, height) in logical pixels; None leaves the place alone.
/// Works on Plasma 6 (`windowList`, `desktops`) and Plasma 5 (`clientList`, `onAllDesktops`).
pub fn script(pid: u32, geo: Option<Rect>, vgeo: Option<Rect>, reply_to: &str) -> Option<String> {
    if !is_unique_name(reply_to) {
        return None;
    }
    let js = |r: Option<Rect>| match r {
        Some((x, y, w, h)) => format!("{{x: {x}, y: {y}, width: {w}, height: {h}}}"),
        None => "null".to_string(),
    };
    let (geo, vgeo) = (js(geo), js(vgeo));
    Some(format!(
        r#"(function () {{
    var PID = {pid};
    var GEO = {geo};
    var VGEO = {vgeo};
    var plasma6 = typeof workspace.windowList === "function";
    var last = null;
    function all() {{ return plasma6 ? workspace.windowList() : workspace.clientList(); }}
    function mine(w) {{ return w.pid === PID && w.caption === "{CAPTION}"; }}
    function video(w) {{ return w.resourceClass === "{VIDEO_CLASS}"; }}
    function under(w, g) {{
        try {{
            w.keepBelow = true;
            w.noBorder = true;
            w.skipTaskbar = true;
            w.skipPager = true;
            w.skipSwitcher = true;
            if (plasma6) w.desktops = []; else w.onAllDesktops = true;
            if (g) w.frameGeometry = g;
        }} catch (e) {{}}
    }}
    function player() {{
        var l = all();
        for (var i = 0; i < l.length; i++) if (mine(l[i])) return l[i];
        return null;
    }}
    // the video sits under the page (which is transparent over it): the player goes back above it
    function settle(w) {{
        under(w, VGEO);
        var p = player();
        try {{ if (p) {{ if (plasma6) workspace.raiseWindow(p); else workspace.raiseClient(p); }} }} catch (e) {{}}
    }}
    function place(w) {{
        try {{
            w.keepBelow = true;
            w.skipTaskbar = true;
            w.skipPager = true;
            w.skipSwitcher = true;
            w.noBorder = true;
            if (plasma6) w.desktops = []; else w.onAllDesktops = true;
            if (GEO) w.frameGeometry = GEO;
        }} catch (e) {{}}
    }}
    function here(w) {{
        if (plasma6) return w.desktops.length === 0 || w.desktops.indexOf(workspace.currentDesktop) >= 0;
        return w.onAllDesktops || w.desktop === workspace.currentDesktop;
    }}
    // as on X11 (visibility::on_area): a window counts for the player's monitor when a quarter of it is inside
    function onMonitor(w) {{
        if (!GEO) return true;
        var g = w.frameGeometry;
        var dx = Math.min(g.x + g.width, GEO.x + GEO.width) - Math.max(g.x, GEO.x);
        var dy = Math.min(g.y + g.height, GEO.y + GEO.height) - Math.max(g.y, GEO.y);
        return dx > 0 && dy > 0 && dx * dy * 4 >= g.width * g.height;
    }}
    function report() {{
        var list = all(), any = false;
        for (var i = 0; i < list.length && !any; i++) {{
            var w = list[i];
            if (w.pid !== PID && !video(w) && w.normalWindow && !w.minimized && !w.skipTaskbar && here(w) && onMonitor(w)) any = true;
        }}
        if (any !== last) {{
            last = any;
            callDBus("{reply_to}", "/", "{REPLY_INTERFACE}", "Visible", !any);
        }}
    }}
    function watch(w) {{
        if (mine(w)) place(w);
        if (video(w)) settle(w);
        try {{ w.minimizedChanged.connect(report); }} catch (e) {{}}
        try {{ w.frameGeometryChanged.connect(report); }} catch (e) {{}}
        try {{ (w.desktopsChanged || w.desktopChanged).connect(report); }} catch (e) {{}}
        try {{ w.captionChanged.connect(function () {{ if (mine(w)) place(w); if (video(w)) settle(w); report(); }}); }} catch (e) {{}}
    }}
    function on(names, fn) {{
        for (var i = 0; i < names.length; i++) {{
            if (workspace[names[i]]) {{ workspace[names[i]].connect(fn); return; }}
        }}
    }}
    var list = all();
    for (var i = 0; i < list.length; i++) watch(list[i]);
    on(["windowAdded", "clientAdded"], function (w) {{ watch(w); report(); }});
    on(["windowRemoved", "clientRemoved"], report);
    on(["windowActivated", "clientActivated"], report);
    on(["currentDesktopChanged"], report);
    report();
}})();
"#
    ))
}

fn script_path() -> Option<PathBuf> {
    let dir = PathBuf::from(std::env::var_os("XDG_RUNTIME_DIR")?);
    Some(dir.join(format!("{SCRIPT_NAME}.js")))
}

/// Loads the script into KWin and answers its `Visible` calls until the app exits: `on_visible(true)` means the
/// desktop is in view (no ordinary window of anyone else on screen). One thread, asleep between calls.
pub fn start(geo: Option<Rect>, vgeo: Option<Rect>, on_visible: impl Fn(bool) + Send + 'static) {
    let _ = std::thread::Builder::new().name("desktop-kwin".into()).spawn(move || {
        if let Err(e) = run(geo, vgeo, on_visible) {
            crate::log::line(format!("desktop player: the KWin script did not start: {e}"));
        }
    });
}

fn run(geo: Option<Rect>, vgeo: Option<Rect>, on_visible: impl Fn(bool) + Send + 'static) -> Result<(), String> {
    let conn = Connection::new_session().map_err(|e| e.to_string())?;
    let reply_to = conn.unique_name().to_string();
    let text = script(std::process::id(), geo, vgeo, &reply_to).ok_or("no bus name")?;
    let path = script_path().ok_or("no XDG_RUNTIME_DIR")?;
    let _ = std::fs::remove_file(&path);
    std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&path)
        .and_then(|mut f| f.write_all(text.as_bytes()))
        .map_err(|e| e.to_string())?;

    conn.start_receive(
        MatchRule::new_method_call(),
        Box::new(move |msg, c| {
            if msg.interface().as_deref() == Some(REPLY_INTERFACE) && msg.member().as_deref() == Some("Visible") {
                if let Ok(visible) = msg.read1::<bool>() {
                    on_visible(visible);
                }
                let _ = dbus::channel::Sender::send(c, msg.method_return());
            }
            true
        }),
    );

    let scripting = conn.with_proxy(KWIN, "/Scripting", Duration::from_secs(2));
    let _: Result<(bool,), _> = scripting.method_call("org.kde.kwin.Scripting", "unloadScript", (SCRIPT_NAME,));
    let path_str = path.to_str().ok_or("path")?;
    let (id,): (i32,) = scripting
        .method_call("org.kde.kwin.Scripting", "loadScript", (path_str, SCRIPT_NAME))
        .map_err(|e| format!("loadScript: {e}"))?;
    if id < 0 {
        return Err("KWin refused the script".into());
    }
    // Plasma 6 puts the script at /Scripting/Script<id>, Plasma 5 at /<id>.
    let run = |p: String| conn.with_proxy(KWIN, p, Duration::from_secs(2)).method_call::<(), _, _, _>("org.kde.kwin.Script", "run", ());
    if run(format!("/Scripting/Script{id}")).is_err() && run(format!("/{id}")).is_err() {
        return Err("could not run the script".into());
    }
    crate::log::line("desktop player: KWin script running (Plasma on Wayland)");
    loop {
        // ponytail: wakes every 30 s when nothing happens; a poll() on the bus fd would sleep outright
        let _ = conn.process(Duration::from_secs(30));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_plasma_on_wayland_uses_the_script() {
        assert!(applies("wayland", "KDE"));
        assert!(applies("Wayland", "KDE:Plasma"));
        assert!(!applies("x11", "KDE"));
        assert!(!applies("wayland", "GNOME"));
        assert!(!applies("wayland", "COSMIC"));
        assert!(!applies("", ""));
    }

    #[test]
    fn only_a_bus_unique_name_goes_into_the_script() {
        assert!(script(1, None, None, ":1.42").is_some());
        for bad in ["", ":1", "org.kde.KWin", ":1.42\"); x(\"", ":1.4a"] {
            assert!(script(1, None, None, bad).is_none(), "{bad}");
        }
    }

    #[test]
    fn the_script_holds_our_numbers_and_constants_only() {
        let text = script(4242, Some((-1920, 0, 1920, 1080)), Some((0, 0, 3840, 2160)), ":1.42").unwrap();
        assert!(text.contains("var PID = 4242;"));
        assert!(text.contains("var GEO = {x: -1920, y: 0, width: 1920, height: 1080};"));
        assert!(text.contains(r#"w.caption === "Coucou desktop""#));
        assert!(text.contains(r#"callDBus(":1.42", "/", "fr.louisraille.Coucou.Desktop", "Visible", !any)"#));
        for name in ["windowList", "clientList", "windowAdded", "clientAdded", "onAllDesktops", "desktops = []"] {
            assert!(text.contains(name), "{name}");
        }
        assert!(text.contains("var VGEO = {x: 0, y: 0, width: 3840, height: 2160};"));
        assert!(text.contains(r#"w.resourceClass === "coucou-video""#));
        // only windows on the player's monitor hide it (as visibility::on_area on X11)
        assert!(text.contains("onMonitor(w)") && text.contains("dx * dy * 4 >= g.width * g.height"));
        assert!(script(1, None, None, ":1.2").unwrap().contains("var GEO = null;"));
    }

    #[test]
    fn the_video_class_is_the_app_id_mpv_is_launched_with() {
        assert_eq!(VIDEO_CLASS, "coucou-video");
        assert!(include_str!("../player/mpv.rs").contains("--wayland-app-id=coucou-video"));
    }

    /// `COUCOU_DUMP_KWIN=<dir> cargo test dump_kwin_script -- --ignored`: writes the script for a real KWin to run.
    #[test]
    #[ignore]
    fn dump_kwin_script() {
        let Ok(dir) = std::env::var("COUCOU_DUMP_KWIN") else { return };
        let pid: u32 = std::env::var("COUCOU_DUMP_PID").ok().and_then(|v| v.parse().ok()).unwrap_or(1);
        let reply = std::env::var("COUCOU_DUMP_REPLY").unwrap_or_else(|_| ":1.7".into());
        let text = script(pid, Some((0, 0, 1280, 720)), Some((0, 0, 1280, 720)), &reply).unwrap();
        std::fs::write(std::path::Path::new(&dir).join("player.js"), text).unwrap();
    }

    #[test]
    fn the_caption_is_the_players_window_title() {
        assert_eq!(CAPTION, "Coucou desktop");
    }
}
