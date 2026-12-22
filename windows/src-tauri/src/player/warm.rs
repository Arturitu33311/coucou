//! A song's stream looked up before it is asked for. yt-dlp takes ~6 s per song and mpv ran it when the song had to
//! sound, on every play and every skip. Here its answer is saved ahead, and a small script standing in for yt-dlp
//! prints the saved one (play and skip: ~0.35 s). Anything not saved goes to the real yt-dlp as before.

use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::time::Duration;

/// YouTube's stream URLs last about six hours; a saved answer is used for half that.
const FRESH_MINUTES: u64 = 180;
const RESOLVE_TIMEOUT: Duration = Duration::from_secs(30);

/// One lookup at a time: it is CPU work, and the laptop also plays games.
static ONE: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());

fn home() -> Option<PathBuf> {
    std::env::var_os("HOME").map(PathBuf::from)
}

fn dir() -> Option<PathBuf> {
    let base = std::env::var_os("XDG_CACHE_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .or_else(|| home().map(|h| h.join(".cache")))?;
    Some(base.join("coucou").join("audio"))
}

/// The video ids YouTube hands out; anything else never becomes a file name.
fn is_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 32 && id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
}

fn file_in(dir: &Path, id: &str) -> PathBuf {
    dir.join(format!("{id}.json"))
}

fn fresh_in(dir: &Path, id: &str) -> bool {
    std::fs::metadata(file_in(dir, id))
        .and_then(|m| m.modified())
        .ok()
        .and_then(|at| at.elapsed().ok())
        .is_some_and(|age| age.as_secs() < FRESH_MINUTES * 60)
}

/// Drops a saved answer that did not play (the network changed, the URL ran out). True when there was one.
pub fn forget(id: &str) -> bool {
    is_id(id) && dir().is_some_and(|d| std::fs::remove_file(file_in(&d, id)).is_ok())
}

fn quoted(path: &Path) -> String {
    format!("'{}'", path.display().to_string().replace('\'', "'\\''"))
}

/// What mpv runs instead of yt-dlp. The video is the `v=` of the last argument (the URL).
fn script(real: &Path, dir: &Path) -> String {
    format!(
        "#!/bin/sh\n\
         for last; do :; done\n\
         id=${{last##*v=}}\n\
         case $id in\n\
         \x20 ''|*[!A-Za-z0-9_-]*) ;;\n\
         \x20 *) f={dir}/$id.json\n\
         \x20    if [ -s \"$f\" ] && [ -n \"$(find \"$f\" -mmin -{FRESH_MINUTES})\" ]; then exec cat \"$f\"; fi ;;\n\
         esac\n\
         exec {real} \"$@\"\n",
        dir = quoted(dir),
        real = quoted(real),
    )
}

fn write_script(real: &Path, dir: &Path) -> std::io::Result<PathBuf> {
    use std::os::unix::fs::PermissionsExt;
    std::fs::create_dir_all(dir)?;
    let path = dir.join("yt-dlp-saved");
    std::fs::write(&path, script(real, dir))?;
    std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o755))?;
    Ok(path)
}

/// The stand-in for `real`, written where the saved answers are; None when it can't be written.
pub fn install_script(real: &Path) -> Option<PathBuf> {
    write_script(real, &dir()?).ok()
}

async fn resolve(ytdlp: &Path, conf: Option<&Path>, dir: &Path, id: &str) {
    let _one = ONE.lock().await;
    if fresh_in(dir, id) {
        return;
    }
    let mut cmd = tokio::process::Command::new("nice");
    cmd.args(["-n", "10"]).arg(ytdlp);
    if let Some(conf) = conf {
        cmd.arg("--config-locations").arg(conf);
    }
    cmd.args(["-J", "-f", "bestaudio", "--no-playlist", "--"])
        .arg(format!("https://music.youtube.com/watch?v={id}"))
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .kill_on_drop(true);
    let Ok(Ok(out)) = tokio::time::timeout(RESOLVE_TIMEOUT, cmd.output()).await else { return };
    if !out.status.success() || out.stdout.is_empty() {
        return;
    }
    // written aside and renamed: the script never reads half an answer
    let part = dir.join(format!("{id}.part"));
    if std::fs::create_dir_all(dir).and_then(|_| std::fs::write(&part, &out.stdout)).is_ok() {
        let _ = std::fs::rename(&part, file_in(dir, id));
    }
}

/// Old answers are of no use and weigh ~600 kB each.
fn prune(dir: &Path) {
    for entry in std::fs::read_dir(dir).into_iter().flatten().flatten() {
        let name = entry.file_name();
        let Some(id) = name.to_str().and_then(|n| n.strip_suffix(".json")) else { continue };
        if !fresh_in(dir, id) {
            let _ = std::fs::remove_file(entry.path());
        }
    }
}

/// Saves the stream of each of `ids`, in order. `still_wanted` is asked before each one: what was asked for a
/// search or a queue that is gone is not worth the CPU.
pub fn ahead(ids: Vec<String>, still_wanted: impl Fn() -> bool + Send + 'static) {
    let (Some(home), Some(dir)) = (home(), dir()) else { return };
    let ytdlp = home.join(".local/bin/yt-dlp");
    if !ytdlp.is_file() {
        return;
    }
    let conf = Some(home.join(".config/coucou/yt-dlp.conf")).filter(|c| c.is_file());
    tauri::async_runtime::spawn(async move {
        prune(&dir);
        for id in ids.iter().filter(|id| is_id(id)) {
            if !still_wanted() {
                return;
            }
            resolve(&ytdlp, conf.as_deref(), &dir, id).await;
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::PermissionsExt;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("coucou-warm-{}-{name}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    fn fake_ytdlp(dir: &Path) -> PathBuf {
        let p = dir.join("real yt-dlp");
        std::fs::write(&p, "#!/bin/sh\necho real \"$@\"\n").unwrap();
        std::fs::set_permissions(&p, std::fs::Permissions::from_mode(0o755)).unwrap();
        p
    }

    fn run(script: &Path, url: &str) -> String {
        let out = std::process::Command::new(script).args(["-J", "--", url]).output().unwrap();
        String::from_utf8_lossy(&out.stdout).trim().to_string()
    }

    #[test]
    fn the_saved_answer_is_printed_and_anything_else_goes_to_the_real_one() {
        let d = tmp("script");
        let script = write_script(&fake_ytdlp(&d), &d).unwrap();
        std::fs::write(file_in(&d, "abc-DEF_1"), "{\"saved\":true}").unwrap();
        assert_eq!(run(&script, "https://music.youtube.com/watch?v=abc-DEF_1"), "{\"saved\":true}");
        assert_eq!(run(&script, "https://music.youtube.com/watch?v=other"), "real -J -- https://music.youtube.com/watch?v=other");
        assert!(run(&script, "https://example.com/../../etc/passwd").starts_with("real "));
    }

    #[test]
    fn an_old_answer_is_not_used_and_is_pruned() {
        let d = tmp("old");
        let script = write_script(&fake_ytdlp(&d), &d).unwrap();
        let file = file_in(&d, "old1");
        std::fs::write(&file, "{}").unwrap();
        let then = std::time::SystemTime::now() - Duration::from_secs((FRESH_MINUTES + 5) * 60);
        std::fs::File::options().write(true).open(&file).unwrap().set_modified(then).unwrap();
        assert!(!fresh_in(&d, "old1"));
        assert!(run(&script, "https://music.youtube.com/watch?v=old1").starts_with("real "));
        prune(&d);
        assert!(!file.exists());
    }

    #[tokio::test]
    async fn resolving_saves_the_answer_and_a_failure_saves_nothing() {
        let d = tmp("resolve");
        resolve(&fake_ytdlp(&d), None, &d, "good").await;
        assert!(fresh_in(&d, "good"));
        resolve(Path::new("/bin/false"), None, &d, "bad").await;
        assert!(!file_in(&d, "bad").exists());
    }
}
