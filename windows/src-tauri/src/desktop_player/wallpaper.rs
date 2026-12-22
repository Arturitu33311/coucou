// The desktop player's "wallpaper from the video" action: the frame on screen is saved as a PNG and becomes
// the desktop background: GNOME's (`picture-uri`, `picture-uri-dark`, zoom) or Plasma's
// (`plasma-apply-wallpaperimage`); any other desktop answers "unsupported".
//
// Each capture has a file name of its own (`frame-<ms>.png`): GNOME reloads the background only when the URI
// changes, so one fixed name (Hidamari's `static-<n>.png` is one) keeps showing the previous picture. Only the
// last few captures are kept. With no video playing there is no frame: the reason is logged and nothing changes.
use std::path::{Path, PathBuf};

/// Captures kept on disk (the current one and the one before, in case GNOME is still reading it).
const KEEP: usize = 3;

/// What `desktop_wallpaper_from_frame` tells the page.
#[derive(serde::Serialize, Clone, Debug, PartialEq)]
pub struct Outcome {
    pub ok: bool,
    /// "ok", or why not: "no_video", "no_frame", "gsettings", "plasma", "unsupported".
    pub reason: String,
}

fn outcome(ok: bool, reason: &str) -> Outcome {
    Outcome { ok, reason: reason.to_string() }
}

/// A capture's file name: unique per millisecond, so every new one is a new URI.
pub fn frame_name(ms: u128) -> String {
    format!("frame-{ms}.png")
}

/// `file://` URI of an absolute path (what `picture-uri` takes), with the characters a URI cannot carry escaped.
pub fn file_uri(path: &Path) -> String {
    let mut uri = String::from("file://");
    for b in path.to_string_lossy().bytes() {
        match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'/' | b'-' | b'_' | b'.' | b'~' => uri.push(b as char),
            _ => uri.push_str(&format!("%{b:02X}")),
        }
    }
    uri
}

/// The captures to delete: every `frame-<ms>.png` but the newest `keep`.
pub fn stale(names: &[String], keep: usize) -> Vec<String> {
    let mut frames: Vec<(u128, &String)> = names
        .iter()
        .filter_map(|n| n.strip_prefix("frame-")?.strip_suffix(".png")?.parse::<u128>().ok().map(|ms| (ms, n)))
        .collect();
    frames.sort_by(|a, b| b.0.cmp(&a.0));
    frames.into_iter().skip(keep).map(|(_, n)| n.clone()).collect()
}

fn dir() -> PathBuf {
    crate::settings::local_dir().join("wallpapers")
}

/// How the picture becomes the desktop background, by desktop.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Backend {
    Gnome,
    Plasma,
}

/// The backend for `XDG_CURRENT_DESKTOP` (a colon list: `ubuntu:GNOME`, `Zorin:GNOME`, `KDE`). None where there is no
/// way to set the background that we know (COSMIC keeps its own config, wlroots desktops use a wallpaper daemon).
pub fn backend_for(desktop: &str) -> Option<Backend> {
    let has = |name: &str| desktop.split(':').any(|d| d.trim().eq_ignore_ascii_case(name));
    if has("kde") {
        Some(Backend::Plasma)
    } else if has("gnome") {
        Some(Backend::Gnome)
    } else {
        None
    }
}

/// `plasma-apply-wallpaperimage` takes the picture's path (not a URI) and applies it to every screen.
fn plasma_args(path: &Path) -> Vec<String> {
    vec![path.to_string_lossy().into_owned()]
}

async fn plasma(path: &Path) -> Result<(), String> {
    let out = tokio::process::Command::new("plasma-apply-wallpaperimage")
        .args(plasma_args(path))
        .stdin(std::process::Stdio::null())
        .output()
        .await
        .map_err(|e| format!("plasma-apply-wallpaperimage: {e}"))?;
    if out.status.success() {
        Ok(())
    } else {
        Err(format!("plasma-apply-wallpaperimage: {}", String::from_utf8_lossy(&out.stderr).trim()))
    }
}

/// The gsettings calls, in the order they are made (the options first, so the new picture is never shown
/// with the previous mode).
fn gsettings_args(uri: &str) -> [[String; 4]; 3] {
    let set = |key: &str, value: &str| ["set".to_string(), "org.gnome.desktop.background".to_string(), key.to_string(), value.to_string()];
    [set("picture-options", "zoom"), set("picture-uri-dark", uri), set("picture-uri", uri)]
}

async fn gsettings(args: &[String]) -> Result<(), String> {
    let out = tokio::process::Command::new("gsettings")
        .args(args)
        .stdin(std::process::Stdio::null())
        .output()
        .await
        .map_err(|e| format!("gsettings: {e}"))?;
    if out.status.success() {
        Ok(())
    } else {
        Err(format!("gsettings {}: {}", args.get(2).map(String::as_str).unwrap_or(""), String::from_utf8_lossy(&out.stderr).trim()))
    }
}

/// The window id the wallpaper rotation (linux-wallpaper/rotacion.py) wrote down: its wallpaper covers the video,
/// so that is the picture on screen.
pub fn parse_window(text: &str) -> Option<u32> {
    text.trim().parse::<u32>().ok().filter(|w| *w != 0)
}

/// The rotation's wallpaper window as a PNG. False when there is none (or it just went away): the video is used.
#[cfg(target_os = "linux")]
async fn capture_rotation(path: &Path) -> bool {
    let Some(runtime) = std::env::var_os("XDG_RUNTIME_DIR") else { return false };
    let note = PathBuf::from(runtime).join("coucou-fondo-ventana");
    let Some(window) = std::fs::read_to_string(note).ok().and_then(|t| parse_window(&t)) else { return false };
    let display = std::env::var("DISPLAY").unwrap_or_else(|_| ":0".to_string());
    let done = tokio::process::Command::new("ffmpeg")
        .args(["-y", "-v", "error", "-f", "x11grab", "-draw_mouse", "0", "-window_id", &window.to_string()])
        .args(["-i", &display, "-frames:v", "1"])
        .arg(path)
        .stdin(std::process::Stdio::null())
        .kill_on_drop(true)
        .status();
    match tokio::time::timeout(std::time::Duration::from_secs(5), done).await {
        Ok(Ok(status)) => status.success() && std::fs::metadata(path).map(|m| m.len()).unwrap_or(0) > 0,
        _ => false,
    }
}

/// Saves the picture on screen (the rotating wallpaper, else the video's frame) and sets it as the desktop background.
pub async fn run() -> Outcome {
    #[cfg(target_os = "linux")]
    {
        use crate::desktop_player::video;
        use crate::player::mpv;
        let dir = dir();
        if let Err(e) = std::fs::create_dir_all(&dir) {
            crate::log::line(format!("desktop wallpaper: no frame, {}: {e}", dir.display()));
            return outcome(false, "no_frame");
        }
        let ms = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_millis()).unwrap_or(0);
        let path = dir.join(frame_name(ms));
        if !capture_rotation(&path).await {
            if !video::is_active() {
                crate::log::line("desktop wallpaper: no frame, no video is playing (the background stays as it was)");
                return outcome(false, "no_video");
            }
            if let Err(e) = mpv::video_screenshot(&path).await {
                crate::log::line(format!("desktop wallpaper: no frame, mpv: {e}"));
                return outcome(false, "no_frame");
            }
        }
        if std::fs::metadata(&path).map(|m| m.len()).unwrap_or(0) == 0 {
            crate::log::line("desktop wallpaper: no frame, mpv wrote no picture");
            return outcome(false, "no_frame");
        }
        let uri = file_uri(&path);
        match backend_for(&std::env::var("XDG_CURRENT_DESKTOP").unwrap_or_default()) {
            Some(Backend::Gnome) => {
                for args in gsettings_args(&uri) {
                    if let Err(e) = gsettings(&args).await {
                        crate::log::line(format!("desktop wallpaper: {e}"));
                        return outcome(false, "gsettings");
                    }
                }
            }
            Some(Backend::Plasma) => {
                if let Err(e) = plasma(&path).await {
                    crate::log::line(format!("desktop wallpaper: {e}"));
                    return outcome(false, "plasma");
                }
            }
            None => {
                crate::log::line("desktop wallpaper: this desktop has no way to set the background that Coucou knows");
                let _ = std::fs::remove_file(&path);
                return outcome(false, "unsupported");
            }
        }
        crate::log::line(format!("desktop wallpaper: {uri}"));
        if let Ok(rd) = std::fs::read_dir(&dir) {
            let names: Vec<String> = rd.filter_map(|e| e.ok()?.file_name().into_string().ok()).collect();
            for old in stale(&names, KEEP) {
                let _ = std::fs::remove_file(dir.join(old));
            }
        }
        outcome(true, "ok")
    }
    #[cfg(not(target_os = "linux"))]
    {
        outcome(false, "no_video")
    }
}

/// The page is in full screen, and when it last left it (the Super press itself takes it out of full screen,
/// maybe before the key is handled here).
static IMMERSIVE: std::sync::Mutex<(bool, Option<std::time::Instant>)> = std::sync::Mutex::new((false, None));
/// Full screen left this recently still counts for a Super press.
const JUST_LEFT: std::time::Duration = std::time::Duration::from_millis(800);

#[tauri::command]
pub fn desktop_immersive(on: bool) {
    if let Ok(mut g) = IMMERSIVE.lock() {
        let left = if g.0 && !on { Some(std::time::Instant::now()) } else { g.1 };
        *g = (on, left);
    }
}

/// Whether a Super press now is one made in full screen.
fn in_full_screen(on: bool, left_ago: Option<std::time::Duration>) -> bool {
    on || left_ago.is_some_and(|d| d < JUST_LEFT)
}

/// A Super press captures when the player is what is on screen: in full screen, or just shown on the desktop.
fn wanted(full_screen: bool, player_shown: bool) -> bool {
    full_screen || player_shown
}

/// X11: the Super (Windows) key, listened to system-wide through XInput 2 raw events (GNOME keeps the key for
/// its overview and no window gets it). Pressed while the desktop player is on screen, the picture behind it
/// becomes the desktop background; nothing is grabbed, so the overview still opens.
#[cfg(target_os = "linux")]
pub fn watch_super() {
    use x11rb::connection::Connection;
    use x11rb::protocol::xinput::{self, ConnectionExt as _};
    use x11rb::protocol::xproto::ConnectionExt as _;
    use x11rb::protocol::Event;
    std::thread::Builder::new()
        .name("coucou-super-key".into())
        .spawn(move || {
            // Wayland: no client sees keys that go to another window, XWayland included, so XInput would listen
            // to nothing. The capture stays one button (`desktop_wallpaper_from_frame`) there.
            if std::env::var("XDG_SESSION_TYPE").is_ok_and(|v| v.eq_ignore_ascii_case("wayland")) {
                crate::log::line("desktop wallpaper: Wayland session, the Super key is not watched (use the button, or bind a desktop shortcut to `coucou --wallpaper-frame`)");
                return;
            }
            let Ok((conn, screen)) = x11rb::connect(None) else { return };
            let root = conn.setup().roots[screen].root;
            let (min, max) = (conn.setup().min_keycode, conn.setup().max_keycode);
            let Some(map) = conn.get_keyboard_mapping(min, max - min + 1).ok().and_then(|c| c.reply().ok()) else { return };
            let per = (map.keysyms_per_keycode as usize).max(1);
            // Super_L 0xffeb, Super_R 0xffec: the keycodes that carry them
            let supers: Vec<u8> = (0..map.keysyms.len() / per)
                .filter(|k| map.keysyms[k * per..(k + 1) * per].iter().any(|s| *s == 0xffeb || *s == 0xffec))
                .map(|k| k as u8 + min)
                .collect();
            // the version must be asked first: below 2.1 raw events stop while another client holds a grab,
            // which is exactly what the overview does
            if conn.xinput_xi_query_version(2, 2).ok().and_then(|c| c.reply().ok()).is_none() {
                crate::log::line("desktop wallpaper: no XInput 2, the Super key is not watched");
                return;
            }
            let mask = xinput::EventMask { deviceid: xinput::Device::ALL_MASTER.into(), mask: vec![xinput::XIEventMask::RAW_KEY_PRESS] };
            let selected = conn.xinput_xi_select_events(root, &[mask]).ok().and_then(|c| c.check().ok());
            if selected.is_none() || supers.is_empty() {
                crate::log::line("desktop wallpaper: the Super key could not be watched");
                return;
            }
            crate::log::line("desktop wallpaper: watching the Super key");
            let mut last: Option<std::time::Instant> = None;
            while let Ok(ev) = conn.wait_for_event() {
                let Event::XinputRawKeyPress(e) = ev else { continue };
                if !supers.contains(&(e.detail as u8)) || last.is_some_and(|t| t.elapsed() < std::time::Duration::from_secs(1)) {
                    continue;
                }
                last = Some(std::time::Instant::now());
                let (on, left) = IMMERSIVE.lock().map(|g| *g).unwrap_or((false, None));
                let full = in_full_screen(on, left.map(|t| t.elapsed()));
                let shown = crate::desktop_player::window::is_shown();
                let video = crate::desktop_player::video::is_active();
                crate::log::line(format!("desktop wallpaper: Super pressed (full screen: {full}, player shown: {shown}, video: {video})"));
                if wanted(full, shown) {
                    tauri::async_runtime::spawn(run());
                }
            }
        })
        .ok();
}

#[tauri::command]
pub async fn desktop_wallpaper_from_frame() -> Outcome {
    run().await
}

#[cfg(test)]
mod tests {
    #[test]
    fn the_rotation_note_is_a_window_id() {
        assert_eq!(super::parse_window("106954761\n"), Some(106954761));
        assert_eq!(super::parse_window(""), None);
        assert_eq!(super::parse_window("0"), None);
        assert_eq!(super::parse_window("0x2a"), None);
    }

    #[test]
    fn super_captures_whenever_the_player_is_on_screen() {
        assert!(super::wanted(false, true));
        assert!(super::wanted(true, false));
        assert!(!super::wanted(false, false));
    }

    use super::*;

    #[test]
    fn every_capture_is_a_new_uri() {
        assert_ne!(frame_name(1), frame_name(2));
        assert_eq!(file_uri(Path::new("/home/a b/x/frame-5.png")), "file:///home/a%20b/x/frame-5.png");
    }

    #[test]
    fn super_counts_in_full_screen_or_just_after_it() {
        use std::time::Duration;
        assert!(in_full_screen(true, None));
        assert!(in_full_screen(false, Some(Duration::from_millis(100))), "the press itself left full screen");
        assert!(!in_full_screen(false, Some(Duration::from_secs(3))));
        assert!(!in_full_screen(false, None));
    }

    #[test]
    fn only_the_newest_captures_stay() {
        let names: Vec<String> = ["frame-100.png", "frame-300.png", "frame-200.png", "frame-400.png", "notes.txt", "frame-x.png"]
            .iter()
            .map(|s| s.to_string())
            .collect();
        assert_eq!(stale(&names, 2), vec!["frame-200.png", "frame-100.png"]);
        assert!(stale(&names, 9).is_empty());
    }

    #[test]
    fn the_background_backend_follows_the_desktop() {
        assert_eq!(backend_for("GNOME"), Some(Backend::Gnome));
        assert_eq!(backend_for("ubuntu:GNOME"), Some(Backend::Gnome));
        assert_eq!(backend_for("Zorin:GNOME"), Some(Backend::Gnome));
        assert_eq!(backend_for("KDE"), Some(Backend::Plasma));
        assert_eq!(backend_for("kde"), Some(Backend::Plasma));
        assert_eq!(backend_for("COSMIC"), None);
        assert_eq!(backend_for("sway"), None);
        assert_eq!(backend_for(""), None);
        assert_eq!(backend_for("X-Cinnamon"), None);
    }

    #[test]
    fn plasma_gets_the_path_not_a_uri() {
        assert_eq!(plasma_args(Path::new("/home/a b/frame-5.png")), vec!["/home/a b/frame-5.png".to_string()]);
    }

    #[test]
    fn the_options_are_set_before_the_uris_and_both_uris_get_the_same_picture() {
        let calls = gsettings_args("file:///x.png");
        assert_eq!(calls[0][2..], ["picture-options".to_string(), "zoom".to_string()]);
        assert_eq!(calls[1][2], "picture-uri-dark");
        assert_eq!(calls[2][2], "picture-uri");
        assert_eq!(calls[1][3], calls[2][3]);
    }
}
