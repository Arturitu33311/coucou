// Drives one background mpv over its JSON IPC socket (YT Music audio for the glass player).
// mpv shows up on MPRIS through the system `mpv-mpris` plugin, so music.rs sees it unchanged.

use std::io;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::Duration;

use serde_json::Value;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::UnixStream;

use crate::i18n::{t, tf};

const REPLY_TIMEOUT: Duration = Duration::from_millis(1500);
const BOOT_POLL: Duration = Duration::from_millis(100);
const BOOT_MAX: Duration = Duration::from_secs(3);
/// After `loadfile`, how long to wait for the song to start (or fail) before calling it started.
const SETTLE: Duration = Duration::from_secs(3);

pub fn socket_path() -> PathBuf {
    let dir = std::env::var_os("XDG_RUNTIME_DIR")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(std::env::temp_dir);
    dir.join("coucou-mpv.sock")
}

pub fn command_json(args: &[&str]) -> String {
    format!("{}\n", serde_json::json!({ "command": args }))
}

/// One line from mpv: the reply to our command, the song starting, the song failing, or anything else.
#[derive(Debug, PartialEq)]
enum Line {
    Reply(Result<(), String>),
    Started,
    Failed,
    Other,
}

fn classify(v: &Value) -> Line {
    if let Some(err) = v.get("error") {
        return Line::Reply(match err.as_str() {
            Some("success") => Ok(()),
            other => Err(other.unwrap_or("unknown error").to_string()),
        });
    }
    match v["event"].as_str() {
        Some("playback-restart") => Line::Started,
        Some("end-file") if v["reason"].as_str() == Some("error") => Line::Failed,
        _ => Line::Other,
    }
}

/// Sends one command on an open connection and checks mpv's reply. With `settle`, once mpv
/// took it, waits up to that long on the same connection for the file to start playing
/// (`playback-restart`) or fail (`end-file` with an error); silence means it is on its way.
async fn send(stream: UnixStream, args: &[&str], settle: Option<Duration>) -> Result<(), String> {
    let (r, mut w) = stream.into_split();
    w.write_all(command_json(args).as_bytes())
        .await
        .map_err(|e| tf("Couldn't talk to mpv: {error}", &[("error", &e.to_string())]))?;
    let mut lines = BufReader::new(r).lines();
    let reply_by = tokio::time::Instant::now() + REPLY_TIMEOUT;
    // Set once mpv accepted the command and a start is waited for.
    let mut started_by: Option<tokio::time::Instant> = None;
    loop {
        let deadline = started_by.unwrap_or(reply_by);
        // mpv interleaves events ({"event":...}) with the reply to our command.
        let line = match tokio::time::timeout_at(deadline, lines.next_line()).await {
            Ok(Ok(Some(line))) => line,
            Err(_) if started_by.is_some() => return Ok(()),
            Err(_) => return Err(t("mpv didn't answer in time")),
            Ok(_) if started_by.is_some() => return Ok(()),
            Ok(_) => return Err(t("mpv closed the connection without answering")),
        };
        let Ok(v) = serde_json::from_str::<Value>(&line) else { continue };
        match classify(&v) {
            Line::Reply(Ok(())) if started_by.is_none() => match settle {
                None => return Ok(()),
                Some(s) => started_by = Some(tokio::time::Instant::now() + s),
            },
            Line::Reply(Err(e)) if started_by.is_none() => {
                return Err(tf("mpv refused the command: {error}", &[("error", &e)]))
            }
            Line::Started if started_by.is_some() => return Ok(()),
            Line::Failed if settle.is_some() => return Err(t("YT Music couldn't play this song")),
            _ => {}
        }
    }
}

async fn play_at(
    sock: &Path,
    launcher: impl Fn() -> io::Result<()>,
    video_id: &str,
    settle: Duration,
) -> Result<(), String> {
    let stream = connect_or_launch(sock, launcher).await?;
    let url = format!("https://music.youtube.com/watch?v={video_id}");
    send(stream, &["loadfile", &url, "replace"], Some(settle)).await?;
    refresh_mpris(sock).await;
    Ok(())
}

/// mpv-mpris keeps saying "Stopped" (no position, so the island, the player and the notch show nothing) when a song
/// starts from an idle mpv, until something changes `pause`. A pause and resume right after the start corrects it
/// (checked 3 of 3 against 0 of 7 without; waiting longer before loading does not help).
async fn refresh_mpris(sock: &Path) {
    for value in ["yes", "no"] {
        if let Ok(s) = UnixStream::connect(sock).await {
            let _ = send(s, &["set_property", "pause", value], None).await;
        }
    }
}

/// A connection to the mpv on `sock`, starting it with `launcher` when none answers.
async fn connect_or_launch(sock: &Path, launcher: impl Fn() -> io::Result<()>) -> Result<UnixStream, String> {
    Ok(match UnixStream::connect(sock).await {
        Ok(s) => s,
        Err(_) => {
            let _ = std::fs::remove_file(sock);
            launcher().map_err(|e| tf("Couldn't start mpv: {error}", &[("error", &e.to_string())]))?;
            let mut waited = Duration::ZERO;
            loop {
                tokio::time::sleep(BOOT_POLL).await;
                waited += BOOT_POLL;
                if let Ok(s) = UnixStream::connect(sock).await {
                    break s;
                }
                if waited >= BOOT_MAX {
                    return Err(t("mpv didn't start in time"));
                }
            }
        }
    })
}

// ── The desktop player's video ────────────────────────────────────────────────

/// The stream URL is already resolved (videod), so mpv only has to open it.
const VIDEO_SETTLE: Duration = Duration::from_secs(10);

pub fn video_socket_path() -> PathBuf {
    socket_path().with_file_name("coucou-video.sock")
}

/// One launch at a time: two requests that both found no video mpv would start two, in the same window.
static VIDEO_LAUNCH: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());

/// Plays the picture stream `url` without sound, looping, in the X window `wid` (the desktop player's video
/// window), from `start_s` seconds in. Returns once it shows (or failed).
pub async fn play_video(url: &str, wid: u64, start_s: f64) -> Result<(), String> {
    let sock = video_socket_path();
    let stream = {
        let _one = VIDEO_LAUNCH.lock().await;
        let s2 = sock.clone();
        connect_or_launch(&sock, move || launch_video_mpv(&s2, wid)).await?
    };
    let opts = format!("start={:.2}", start_s.max(0.0));
    let shown = send(stream, &["loadfile", url, "replace", &opts], Some(VIDEO_SETTLE)).await;
    super::awake::set(shown.is_ok());
    shown
}

/// Pauses or resumes the video (the song paused, the desktop covered). Nothing when no video mpv runs.
pub async fn video_pause(paused: bool) {
    super::awake::set(!paused);
    if let Ok(s) = UnixStream::connect(video_socket_path()).await {
        let _ = send(s, &["set_property", "pause", if paused { "yes" } else { "no" }], None).await;
    }
}

/// Puts the lyrics file on the video as its subtitles, `delay_s` after their own times (the video\'s intro); None takes
/// them off. Nothing when no video mpv runs.
pub async fn video_subtitles(file: Option<&Path>, delay_s: f64) {
    if let Ok(s) = UnixStream::connect(video_socket_path()).await {
        let _ = send(s, &["sub-remove"], None).await;
    }
    let Some(file) = file else { return };
    if let Ok(s) = UnixStream::connect(video_socket_path()).await {
        let d = format!("{delay_s:.3}");
        let _ = send(s, &["set_property", "sub-delay", &d], None).await;
    }
    if let Ok(s) = UnixStream::connect(video_socket_path()).await {
        let p = file.to_string_lossy().to_string();
        let _ = send(s, &["sub-add", &p, "select"], None).await;
    }
}

/// Stops the video (no song, or none found): the mpv stays, idle.
pub async fn video_stop() {
    super::awake::set(false);
    if let Ok(s) = UnixStream::connect(video_socket_path()).await {
        let _ = send(s, &["stop"], None).await;
    }
}

/// Where the video is (seconds), None while nothing plays.
pub async fn video_time() -> Option<f64> {
    let s = UnixStream::connect(video_socket_path()).await.ok()?;
    query(s, &["get_property", "time-pos"]).await.ok()?.as_f64()
}

/// The video carries a subtitle track of its own (the page then drops its lyrics in full screen).
pub async fn video_has_subs() -> bool {
    let Ok(s) = UnixStream::connect(video_socket_path()).await else { return false };
    match query(s, &["get_property", "track-list"]).await {
        Ok(v) => v.as_array().is_some_and(|a| a.iter().any(|t| t["type"] == "sub")),
        Err(_) => false,
    }
}

/// Plays the video at `speed` (1 = normal): small drifts are closed this way, without a visible jump.
pub async fn video_speed(speed: f64) {
    if let Ok(s) = UnixStream::connect(video_socket_path()).await {
        let v = format!("{speed:.3}");
        let _ = send(s, &["set_property", "speed", &v], None).await;
    }
}

/// Jumps the video to `t` seconds.
pub async fn video_seek(t: f64) {
    if let Ok(s) = UnixStream::connect(video_socket_path()).await {
        let to = format!("{:.3}", t.max(0.0));
        let _ = send(s, &["seek", &to, "absolute"], None).await;
    }
}

/// Saves the frame on screen (the picture only: no OSD, no subtitles) to `path` as it is named (PNG by its
/// extension). Err with the reason when no video mpv runs or it has no picture.
pub async fn video_screenshot(path: &Path) -> Result<(), String> {
    let s = UnixStream::connect(video_socket_path()).await.map_err(|e| format!("no video mpv: {e}"))?;
    let p = path.to_string_lossy().to_string();
    query(s, &["screenshot-to-file", &p, "video"]).await.map(|_| ())
}

/// Waits until the video mpv stops showing a picture on its own (the stream failed, or it fell idle), or
/// `still_wanted` says the video changed. True when it went away while still wanted.
pub async fn video_gone(still_wanted: impl Fn() -> bool) -> bool {
    let Ok(stream) = UnixStream::connect(video_socket_path()).await else { return still_wanted() };
    let (r, mut w) = stream.into_split();
    if w.write_all(command_json_observe("idle-active").as_bytes()).await.is_err() {
        return still_wanted();
    }
    let mut lines = BufReader::new(r).lines();
    loop {
        let line = match tokio::time::timeout(Duration::from_secs(5), lines.next_line()).await {
            Ok(Ok(Some(line))) => line,
            Ok(_) => return still_wanted(),
            Err(_) if still_wanted() => continue,
            Err(_) => return false,
        };
        if !still_wanted() {
            return false;
        }
        let Ok(v) = serde_json::from_str::<Value>(&line) else { continue };
        if video_went_away(&v) {
            return true;
        }
    }
}

/// An mpv event that leaves the video window without a picture.
fn video_went_away(v: &Value) -> bool {
    (v["event"].as_str() == Some("property-change") && v["name"].as_str() == Some("idle-active") && v["data"] == true)
        || (v["event"].as_str() == Some("end-file") && v["reason"].as_str() == Some("error"))
}

/// Sends one command and returns mpv's `data`.
async fn query(stream: UnixStream, args: &[&str]) -> Result<Value, String> {
    let (r, mut w) = stream.into_split();
    w.write_all(command_json(args).as_bytes()).await.map_err(|e| e.to_string())?;
    let mut lines = BufReader::new(r).lines();
    let by = tokio::time::Instant::now() + REPLY_TIMEOUT;
    loop {
        let line = match tokio::time::timeout_at(by, lines.next_line()).await {
            Ok(Ok(Some(l))) => l,
            _ => return Err(t("mpv didn't answer in time")),
        };
        let Ok(v) = serde_json::from_str::<Value>(&line) else { continue };
        if let Some(err) = v.get("error") {
            return if err.as_str() == Some("success") { Ok(v["data"].clone()) } else { Err(err.to_string()) };
        }
    }
}

/// A Wayland session on a compositor with layer-shell that is neither Plasma (KWin script) nor GNOME (none):
/// COSMIC, sway, Hyprland... There the video is painted by `mpvpaper` on the Background layer.
pub fn layer_session() -> bool {
    layer_compositor()
}

fn layer_compositor() -> bool {
    let wayland = std::env::var("XDG_SESSION_TYPE").is_ok_and(|v| v.eq_ignore_ascii_case("wayland"));
    let desktop = std::env::var("XDG_CURRENT_DESKTOP").unwrap_or_default().to_uppercase();
    wayland && !desktop.split(':').any(|d| d == "KDE" || d == "GNOME")
}

fn have_mpvpaper() -> bool {
    std::env::var_os("PATH").is_some_and(|p| std::env::split_paths(&p).any(|d| d.join("mpvpaper").is_file()))
}

/// Whether the desktop player's video can be shown on this layer-shell compositor: `mpvpaper` is installed.
pub fn video_on_layers() -> bool {
    layer_compositor() && have_mpvpaper()
}

/// The program and arguments of the video mpv. `wid` > 0 draws into that X11 window; 0 means no window to draw
/// into: on a layer-shell compositor with `mpvpaper` the picture goes on the Background layer (the player sits on the
/// Bottom layer above it); anywhere else (Plasma) mpv opens a window of its own that a KWin script keeps below.
fn video_launch(wid: u64, sock: &Path, layers: bool, mpvpaper: bool) -> (&'static str, Vec<String>) {
    // No user/system scripts: /etc/mpv/scripts/mpris.so (mpv-mpris) would put this silent copy on
    // MPRIS as a second "song", which the pill, the wallpaper and play/pause then took for the real one.
    let mut opts: Vec<String> = [
        "load-scripts=no", "ytdl=no", "no-audio", "idle=yes", "loop-file=inf", "hwdec=auto-safe", "panscan=1.0",
        // black and white, like the wallpapers and the rest of the desktop
        "saturation=-100", "osc=no", "osd-level=0",
        // the lyrics on a TV are the video's subtitles (desktop_video_lyrics): big, white, outlined, low on the picture
        "sub-auto=no", "sub-font-size=58", "sub-bold=yes", "sub-color=#FFFFFF", "sub-border-color=#000000",
        "sub-border-size=3.5", "sub-pos=90", "input-default-bindings=no", "input-vo-keyboard=no", "input-cursor=no",
        "cursor-autohide=no",
        // mpv keeps the screen on by faking activity every 10 s, which also made this computer look in use (and
        // take Mochi from the phone). The screen is kept on by `awake::set` instead.
        "stop-screensaver=no",
        // mpv 0.37 takes the colour itself (newer ones split it into --background=color + --background-color)
        "background=#000000",
    ]
    .iter()
    .map(|o| o.to_string())
    .collect();
    opts.push(format!("input-ipc-server={}", sock.display()));
    if wid == 0 && layers && mpvpaper {
        // mpvpaper needs a file to start with: a black frame, replaced by the first `loadfile`
        // mpvpaper writes `-o` into a config file where `#` starts a comment, so colours go as r/g/b and the
        // background (black by default, and its syntax differs between mpv versions) is left out
        let paper: Vec<String> = opts
            .iter()
            .filter(|o| !o.starts_with("background="))
            .map(|o| o.replace("#FFFFFF", "1/1/1").replace("#000000", "0/0/0"))
            .collect();
        return ("mpvpaper", vec!["-o".into(), paper.join(" "), "*".into(), "av://lavfi:color=c=black".into()]);
    }
    let mut args: Vec<String> = Vec::new();
    if wid == 0 {
        args.extend(["--wayland-app-id=coucou-video", "--title=Coucou video", "--no-border"].map(String::from));
    } else {
        args.push(format!("--wid={wid}"));
    }
    args.extend(opts.into_iter().map(|o| format!("--{o}")));
    ("mpv", args)
}

/// The video mpv: no sound, hardware decoding, filling the window (cropped, never letterboxed), no
/// on-screen controls, no input of its own. It plays URLs videod already resolved.
fn launch_video_mpv(sock: &Path, wid: u64) -> io::Result<()> {
    // An older video mpv whose socket went away would keep drawing into the same window.
    let _ = Command::new("pkill")
        .args(["-f", "--", &format!("--input-ipc-server={}", sock.display())])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status();
    let (program, args) = video_launch(wid, sock, layer_compositor(), have_mpvpaper());
    let mut cmd = Command::new(program);
    cmd.args(args);
    cmd.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    unsafe {
        cmd.pre_exec(|| {
            libc::setsid();
            Ok(())
        });
    }
    let mut child = cmd.spawn()?;
    std::thread::spawn(move || {
        let _ = child.wait();
    });
    Ok(())
}

/// The music's volume (percent): lowered while the DJ talks.
pub async fn set_volume(percent: u8) {
    if let Ok(s) = UnixStream::connect(socket_path()).await {
        let _ = send(s, &["set_property", "volume", &percent.to_string()], None).await;
    }
}

async fn pause_at(sock: &Path) -> Result<(), String> {
    match UnixStream::connect(sock).await {
        Ok(s) => send(s, &["set_property", "pause", "yes"], None).await,
        Err(_) => Ok(()),
    }
}

/// Queues songs after the one playing (`loadfile … append`), so mpv goes on to them instead of
/// falling silent. `still_wanted` is asked before each one: a newer play stops the queueing.
pub async fn append_ytmusic(video_ids: &[String], still_wanted: impl Fn() -> bool) -> Result<(), String> {
    let sock = socket_path();
    for id in video_ids {
        if !still_wanted() {
            break;
        }
        let stream = UnixStream::connect(&sock)
            .await
            .map_err(|e| tf("Couldn't talk to mpv: {error}", &[("error", &e.to_string())]))?;
        let url = format!("https://music.youtube.com/watch?v={id}");
        send(stream, &["loadfile", &url, "append"], None).await?;
    }
    Ok(())
}

/// Hands every change of mpv's playlist position to `on_pos` (-1 = nothing), until it returns false
/// or mpv goes away.
pub async fn watch_position(mut on_pos: impl FnMut(i64) -> bool) {
    let Ok(stream) = UnixStream::connect(socket_path()).await else { return };
    let (r, mut w) = stream.into_split();
    if w.write_all(command_json_observe("playlist-pos").as_bytes()).await.is_err() {
        return;
    }
    let mut lines = BufReader::new(r).lines();
    while let Ok(Some(line)) = lines.next_line().await {
        let Ok(v) = serde_json::from_str::<Value>(&line) else { continue };
        if v["event"].as_str() == Some("property-change") && v["name"].as_str() == Some("playlist-pos") {
            if !on_pos(v["data"].as_i64().unwrap_or(-1)) {
                return;
            }
        }
    }
}

fn command_json_observe(property: &str) -> String {
    format!("{}\n", serde_json::json!({ "command": ["observe_property", 1, property] }))
}

pub async fn play_ytmusic(video_id: &str) -> Result<(), String> {
    let sock = socket_path();
    let s2 = sock.clone();
    let first = play_at(&sock, move || launch_mpv(&s2), video_id, SETTLE).await;
    // a saved stream that no longer plays (the network changed): looked up again, once
    if first.is_err() && super::warm::forget(video_id) {
        let s2 = sock.clone();
        return play_at(&sock, move || launch_mpv(&s2), video_id, SETTLE).await;
    }
    first
}

pub async fn pause() -> Result<(), String> {
    pause_at(&socket_path()).await
}

/// `--script-opts` pointing mpv's ytdl hook at the yt-dlp scripts/setup-player.sh installs, when
/// it is there; otherwise none, and mpv finds yt-dlp on the PATH itself.
fn ytdl_opt(home: Option<&Path>) -> Option<String> {
    let ytdlp = home?.join(".local/bin/yt-dlp");
    ytdlp.is_file().then(|| format!("--script-opts=ytdl_hook-ytdl_path={}", ytdlp.display()))
}

/// yt-dlp options for Coucou only (written by scripts/setup-player.sh: IPv4 first, a JavaScript
/// runtime for YouTube), passed through mpv's ytdl hook when the file is there.
fn ytdl_config_opt(home: Option<&Path>) -> Option<String> {
    let conf = home?.join(".config/coucou/yt-dlp.conf");
    conf.is_file().then(|| format!("--ytdl-raw-options=config-locations={}", conf.display()))
}

fn launch_mpv(sock: &Path) -> io::Result<()> {
    let home = std::env::var_os("HOME").map(PathBuf::from);
    let mut cmd = Command::new("mpv");
    cmd.arg("--no-video")
        .arg("--idle=yes")
        .arg(format!("--input-ipc-server={}", sock.display()))
        // no --prefetch-playlist: mpv opens the page URL without yt-dlp and fails; warm.rs does that job
        .arg("--ytdl-format=bestaudio");
    let real = home.as_deref().map(|h| h.join(".local/bin/yt-dlp")).filter(|p| p.is_file());
    if let Some(saved) = real.as_deref().and_then(super::warm::install_script) {
        cmd.arg(format!("--script-opts=ytdl_hook-ytdl_path={}", saved.display()));
    } else if let Some(opt) = ytdl_opt(home.as_deref()) {
        cmd.arg(opt);
    }
    if let Some(opt) = ytdl_config_opt(home.as_deref()) {
        cmd.arg(opt);
    }
    cmd.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    // Own session: mpv must outlive the island and not get its terminal signals.
    unsafe {
        cmd.pre_exec(|| {
            libc::setsid();
            Ok(())
        });
    }
    let mut child = cmd.spawn()?;
    // Reap it when it exits so it never lingers as a zombie while the island runs.
    std::thread::spawn(move || {
        let _ = child.wait();
    });
    Ok(())
}

#[cfg(test)]
mod tests {
    #[test]
    fn video_goes_to_mpvpaper_only_on_layers_without_a_window() {
        let sock = Path::new("/run/v.sock");
        let (prog, args) = video_launch(0, sock, true, true);
        assert_eq!(prog, "mpvpaper");
        assert_eq!(args[0], "-o");
        assert!(args[1].contains("input-ipc-server=/run/v.sock") && args[1].contains("saturation=-100"));
        assert_eq!(args[2], "*");
        assert!(!args[1].contains('#') && !args[1].contains("background=") && args[1].contains("sub-color=1/1/1"));
        // Plasma: mpv with its own window, found by the KWin script through the app id
        let (prog, args) = video_launch(0, sock, false, true);
        assert_eq!(prog, "mpv");
        assert!(args.contains(&"--wayland-app-id=coucou-video".to_string()) && args.contains(&"--no-border".to_string()));
        // X11: drawn into the GTK window
        let (prog, args) = video_launch(77, sock, false, false);
        assert_eq!(prog, "mpv");
        assert_eq!(args[0], "--wid=77");
        assert!(args.contains(&"--input-ipc-server=/run/v.sock".to_string()));
    }

    use super::*;
    use std::sync::{Arc, Mutex};
    use std::time::Instant;
    use tokio::net::UnixListener;

    fn tmp_sock(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("coucou-mpv-test-{}-{}", name, std::process::id()));
        std::fs::create_dir_all(&d).unwrap();
        let p = d.join("s.sock");
        let _ = std::fs::remove_file(&p);
        p
    }

    const STARTED: &[&str] = &[r#"{"event":"start-file","playlist_entry_id":1}"#, r#"{"event":"playback-restart"}"#];

    /// Answers every command with success; after a `loadfile` it also sends `events`, as mpv would.
    fn fake_server(sock: &Path, events: &'static [&'static str]) -> Arc<Mutex<Vec<String>>> {
        let lines = Arc::new(Mutex::new(Vec::new()));
        let l = UnixListener::bind(sock).unwrap();
        let out = lines.clone();
        tokio::spawn(async move {
            loop {
                let Ok((st, _)) = l.accept().await else { break };
                let out = out.clone();
                tokio::spawn(async move {
                    let (r, mut w) = st.into_split();
                    let mut r = BufReader::new(r).lines();
                    while let Ok(Some(line)) = r.next_line().await {
                        let load = line.contains("loadfile");
                        out.lock().unwrap().push(line);
                        let _ = w.write_all(b"{\"error\":\"success\",\"data\":null,\"request_id\":0}\n").await;
                        if load {
                            for e in events {
                                let _ = w.write_all(format!("{e}\n").as_bytes()).await;
                            }
                        }
                    }
                });
            }
        });
        lines
    }

    #[test]
    fn command_json_format() {
        assert_eq!(
            command_json(&["set_property", "pause", "yes"]),
            "{\"command\":[\"set_property\",\"pause\",\"yes\"]}\n"
        );
    }

    #[test]
    fn ytdl_path_only_when_it_is_there() {
        let home = std::env::temp_dir().join(format!("coucou-mpv-home-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&home);
        assert_eq!(ytdl_opt(Some(&home)), None, "no yt-dlp there: mpv looks on the PATH");
        assert_eq!(ytdl_opt(None), None);
        std::fs::create_dir_all(home.join(".local/bin")).unwrap();
        std::fs::write(home.join(".local/bin/yt-dlp"), "").unwrap();
        assert_eq!(
            ytdl_opt(Some(&home)),
            Some(format!("--script-opts=ytdl_hook-ytdl_path={}", home.join(".local/bin/yt-dlp").display()))
        );
        let _ = std::fs::remove_dir_all(&home);
    }

    #[test]
    fn ytdl_config_only_when_it_is_there() {
        let home = std::env::temp_dir().join(format!("coucou-mpv-conf-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&home);
        assert_eq!(ytdl_config_opt(Some(&home)), None, "no config: yt-dlp's defaults");
        assert_eq!(ytdl_config_opt(None), None);
        std::fs::create_dir_all(home.join(".config/coucou")).unwrap();
        std::fs::write(home.join(".config/coucou/yt-dlp.conf"), "--force-ipv4\n").unwrap();
        assert_eq!(
            ytdl_config_opt(Some(&home)),
            Some(format!(
                "--ytdl-raw-options=config-locations={}",
                home.join(".config/coucou/yt-dlp.conf").display()
            ))
        );
        let _ = std::fs::remove_dir_all(&home);
    }

    #[tokio::test]
    async fn play_sends_loadfile_to_socket() {
        let sock = tmp_sock("play");
        let lines = fake_server(&sock, STARTED);
        let at = Instant::now();
        play_at(&sock, || panic!("must not launch: mpv is alive"), "abc123", SETTLE).await.unwrap();
        assert!(at.elapsed() < SETTLE, "playback-restart ends the wait");
        let got = lines.lock().unwrap().clone();
        // The load, then a pause and a resume: mpv-mpris keeps saying "Stopped" until `pause` changes.
        assert_eq!(
            got,
            vec![
                "{\"command\":[\"loadfile\",\"https://music.youtube.com/watch?v=abc123\",\"replace\"]}",
                "{\"command\":[\"set_property\",\"pause\",\"yes\"]}",
                "{\"command\":[\"set_property\",\"pause\",\"no\"]}",
            ]
        );
    }

    #[tokio::test]
    async fn play_reports_a_song_that_fails_to_load() {
        let sock = tmp_sock("fail");
        // The old song's end, unrelated events, then the new one failing (yt-dlp could not read it).
        const EVENTS: &[&str] = &[
            r#"{"event":"end-file","reason":"stop","playlist_entry_id":1}"#,
            r#"{"event":"start-file","playlist_entry_id":2}"#,
            r#"{"event":"property-change","id":1,"name":"pause","data":false}"#,
            "not json",
            r#"{"event":"end-file","reason":"error","playlist_entry_id":2,"file_error":"unrecognized file format"}"#,
        ];
        let _lines = fake_server(&sock, EVENTS);
        let r = play_at(&sock, || panic!("must not launch"), "bad", SETTLE).await;
        assert_eq!(r, Err(t("YT Music couldn't play this song")));
    }

    #[tokio::test]
    async fn play_with_no_news_is_ok_after_the_wait() {
        let sock = tmp_sock("quiet");
        let _lines = fake_server(&sock, &[r#"{"event":"start-file","playlist_entry_id":3}"#]);
        let settle = Duration::from_millis(200);
        let at = Instant::now();
        play_at(&sock, || panic!("must not launch"), "slow", settle).await.unwrap();
        assert!(at.elapsed() >= settle);
    }

    #[test]
    fn notices_the_video_going_away() {
        let j = |s: &str| serde_json::from_str::<Value>(s).unwrap();
        assert!(video_went_away(&j(r#"{"event":"property-change","id":1,"name":"idle-active","data":true}"#)));
        assert!(!video_went_away(&j(r#"{"event":"property-change","id":1,"name":"idle-active","data":false}"#)));
        assert!(video_went_away(&j(r#"{"event":"end-file","reason":"error"}"#)));
        assert!(!video_went_away(&j(r#"{"event":"end-file","reason":"stop"}"#)), "replaced by the next song");
    }

    #[test]
    fn classifies_replies_and_events() {
        let c = |s: &str| classify(&serde_json::from_str(s).unwrap());
        assert_eq!(c(r#"{"error":"success","data":null}"#), Line::Reply(Ok(())));
        assert_eq!(c(r#"{"error":"invalid parameter"}"#), Line::Reply(Err("invalid parameter".into())));
        assert_eq!(c(r#"{"event":"playback-restart"}"#), Line::Started);
        assert_eq!(c(r#"{"event":"end-file","reason":"error"}"#), Line::Failed);
        assert_eq!(c(r#"{"event":"end-file","reason":"eof"}"#), Line::Other);
        assert_eq!(c(r#"{"event":"idle"}"#), Line::Other);
    }

    #[tokio::test]
    async fn pause_sends_set_property() {
        let sock = tmp_sock("pause");
        let lines = fake_server(&sock, &[]);
        pause_at(&sock).await.unwrap();
        assert_eq!(
            lines.lock().unwrap().clone(),
            vec!["{\"command\":[\"set_property\",\"pause\",\"yes\"]}"]
        );
    }

    #[tokio::test]
    async fn pause_without_mpv_is_ok() {
        let sock = tmp_sock("none");
        assert!(pause_at(&sock).await.is_ok());
    }

    #[tokio::test]
    async fn play_launches_when_dead_then_sends() {
        let sock = tmp_sock("launch");
        let srv: Arc<Mutex<Option<Arc<Mutex<Vec<String>>>>>> = Arc::new(Mutex::new(None));
        let (s2, srv2) = (sock.clone(), srv.clone());
        // The "launcher" brings the fake server up, as a real mpv would.
        let launcher = move || {
            *srv2.lock().unwrap() = Some(fake_server(&s2, STARTED));
            Ok(())
        };
        play_at(&sock, launcher, "zzz", SETTLE).await.unwrap();
        let lines = srv.lock().unwrap().clone().unwrap();
        // the load, then the pause/resume that refreshes MPRIS
        assert_eq!(lines.lock().unwrap().len(), 3);
    }
}
