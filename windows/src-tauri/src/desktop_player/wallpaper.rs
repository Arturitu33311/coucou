// The desktop player's "wallpaper from the video" action: the frame on screen is saved as a PNG and becomes
// GNOME's desktop background (`picture-uri`, `picture-uri-dark`, zoom).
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
    /// "ok", or why not: "no_video", "no_frame", "gsettings".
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

/// Saves the video's frame on screen and sets it as the desktop background.
pub async fn run() -> Outcome {
    #[cfg(target_os = "linux")]
    {
        use crate::desktop_player::video;
        use crate::player::mpv;
        if !video::is_active() {
            crate::log::line("desktop wallpaper: no frame, no video is playing (the background stays as it was)");
            return outcome(false, "no_video");
        }
        let dir = dir();
        if let Err(e) = std::fs::create_dir_all(&dir) {
            crate::log::line(format!("desktop wallpaper: no frame, {}: {e}", dir.display()));
            return outcome(false, "no_frame");
        }
        let ms = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_millis()).unwrap_or(0);
        let path = dir.join(frame_name(ms));
        if let Err(e) = mpv::video_screenshot(&path).await {
            crate::log::line(format!("desktop wallpaper: no frame, mpv: {e}"));
            return outcome(false, "no_frame");
        }
        if std::fs::metadata(&path).map(|m| m.len()).unwrap_or(0) == 0 {
            crate::log::line("desktop wallpaper: no frame, mpv wrote no picture");
            return outcome(false, "no_frame");
        }
        let uri = file_uri(&path);
        for args in gsettings_args(&uri) {
            if let Err(e) = gsettings(&args).await {
                crate::log::line(format!("desktop wallpaper: {e}"));
                return outcome(false, "gsettings");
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

#[tauri::command]
pub async fn desktop_wallpaper_from_frame() -> Outcome {
    run().await
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_capture_is_a_new_uri() {
        assert_ne!(frame_name(1), frame_name(2));
        assert_eq!(file_uri(Path::new("/home/a b/x/frame-5.png")), "file:///home/a%20b/x/frame-5.png");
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
    fn the_options_are_set_before_the_uris_and_both_uris_get_the_same_picture() {
        let calls = gsettings_args("file:///x.png");
        assert_eq!(calls[0][2..], ["picture-options".to_string(), "zoom".to_string()]);
        assert_eq!(calls[1][2], "picture-uri-dark");
        assert_eq!(calls[2][2], "picture-uri");
        assert_eq!(calls[1][3], calls[2][3]);
    }
}
