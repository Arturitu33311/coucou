//! Jinx DJ on the desktop player: the same DJ as on the phone (a small server on the user's own home server picks
//! the songs and voices the intro). Here: find the songs on YouTube Music, play them, talk over the music, and ask
//! for the next block before this one ends.

use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::Duration;

use serde_json::{json, Value};

use super::{history, mpv, warm, ytmusic, Item, Kind};

/// The same address the PC reporter (jinx-juegos) uses; `DJ_URL` overrides it.
const URL: &str = "https://server.tail3dac6b.ts.net:8940";
const BLOCK_TIMEOUT: Duration = Duration::from_secs(45);
/// The music while she talks, in mpv's volume (percent).
const DUCKED: u8 = 35;

/// Read from the server's vault into memory, never written on this machine.
static TOKEN: Mutex<String> = Mutex::new(String::new());

fn url() -> String {
    std::env::var("DJ_URL").unwrap_or_else(|_| URL.into())
}

async fn token() -> Result<String, String> {
    let held = TOKEN.lock().map(|t| t.clone()).unwrap_or_default();
    if !held.is_empty() {
        return Ok(held);
    }
    let out = tokio::process::Command::new("ssh")
        .args(["-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "server", "~/.hermes/hermes-agent/venv/bin/hermes-secrets get JINX_DJ_TOKEN"])
        .stdin(std::process::Stdio::null())
        .output()
        .await
        .map_err(|e| e.to_string())?;
    let got = String::from_utf8_lossy(&out.stdout).trim().to_string();
    if !out.status.success() || got.is_empty() {
        return Err("the DJ's server did not answer".into());
    }
    if let Ok(mut t) = TOKEN.lock() {
        *t = got.clone();
    }
    Ok(got)
}

fn client() -> Result<reqwest::Client, String> {
    reqwest::Client::builder().timeout(BLOCK_TIMEOUT).build().map_err(|e| e.to_string())
}

/// What is sent to pick a block: the hour, what was asked and what was played here lately. The taste is the one
/// the phone told the server (the server fills it in).
pub fn request_body(hour: i32, weekday: i32, request: &str, recent: &[(String, String)], continuing: bool) -> Value {
    let recent: Vec<Value> = recent.iter().take(60).map(|(t, a)| json!({ "title": t, "artist": a })).collect();
    json!({ "hour": hour, "weekday": weekday, "activity": "free", "request": request, "recent": recent,
            "output": "speaker", "continuing": continuing })
}

struct Block {
    items: Vec<Item>,
    /// `/audio/<digest>`, when the intro was voiced.
    intro: Option<String>,
}

/// Lowercase letters and digits of a title without what is in brackets.
fn bare(s: &str) -> String {
    s.split(['(', '[']).next().unwrap_or("").chars().filter(|c| c.is_alphanumeric()).flat_map(char::to_lowercase).collect()
}

/// The search result that is the song asked for.
pub fn pick_result(results: Vec<Item>, title: &str) -> Option<Item> {
    let want = bare(title);
    results.into_iter().filter(|i| i.kind == Kind::Track).find(|i| {
        let got = bare(&i.title);
        !got.is_empty() && !want.is_empty() && (got.contains(&want) || want.contains(&got))
    })
}

async fn block(request: &str, continuing: bool, avoid: &[(String, String)]) -> Result<Block, String> {
    let now = gtk::glib::DateTime::now_local().map_err(|e| e.to_string())?;
    let body = request_body(now.hour(), now.day_of_week(), request, avoid, continuing);
    let r = client()?.post(format!("{}/block", url())).bearer_auth(token().await?).json(&body).send().await.map_err(|e| e.to_string())?;
    if !r.status().is_success() {
        return Err(format!("the DJ answered {}", r.status()));
    }
    let v: Value = r.json().await.map_err(|e| e.to_string())?;
    let mut searches = Vec::new();
    for t in v["tracks"].as_array().into_iter().flatten() {
        let (Some(title), Some(artist)) = (t["title"].as_str(), t["artist"].as_str()) else { continue };
        let (title, query) = (title.to_string(), format!("{title} {artist}"));
        searches.push(tauri::async_runtime::spawn(async move { pick_result(ytmusic::search(&query).await.ok()?, &title) }));
    }
    let mut items: Vec<Item> = Vec::new();
    for s in searches {
        if let Ok(Some(item)) = s.await {
            if !items.iter().any(|i| i.id == item.id) {
                items.push(item);
            }
        }
    }
    if items.is_empty() {
        return Err("none of the DJ's songs was found".into());
    }
    // the first one is looked up while her words are fetched
    warm::ahead(vec![items[0].id.clone()], || true);
    Ok(Block { items, intro: v["audio_url"].as_str().map(str::to_string) })
}

fn cache(name: &str) -> PathBuf {
    let base = std::env::var_os("XDG_CACHE_HOME").map(PathBuf::from).unwrap_or_else(|| {
        PathBuf::from(std::env::var_os("HOME").unwrap_or_default()).join(".cache")
    });
    base.join("coucou").join(name)
}

/// Downloads one of her voice files to `to`.
async fn fetch(path: &str, to: &Path) -> Result<(), String> {
    let r = client()?.get(format!("{}{path}", url())).bearer_auth(token().await?).send().await.map_err(|e| e.to_string())?;
    if !r.status().is_success() {
        return Err(format!("no voice: {}", r.status()));
    }
    let bytes = r.bytes().await.map_err(|e| e.to_string())?;
    if let Some(dir) = to.parent() {
        let _ = std::fs::create_dir_all(dir);
    }
    std::fs::write(to, &bytes).map_err(|e| e.to_string())
}

/// One voice at a time.
static VOICE: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());

/// Says a voice file over the music, which is lowered meanwhile.
async fn say(file: PathBuf) {
    let _one = VOICE.lock().await;
    mpv::set_volume(DUCKED).await;
    let _ = tokio::process::Command::new("mpv")
        .args(["--no-config", "--load-scripts=no", "--no-video", "--really-quiet", "--"])
        .arg(&file)
        .stdin(std::process::Stdio::null())
        .kill_on_drop(true)
        .status()
        .await;
    mpv::set_volume(100).await;
}

/// A short "give me a second" said at once while she picks; fetched once and kept.
async fn filler() {
    let n = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs() % 3).unwrap_or(0);
    let file = cache(&format!("dj-filler-{n}.mp3"));
    if !file.is_file() && fetch(&format!("/filler/{n}"), &file).await.is_err() {
        return;
    }
    say(file).await;
}

async fn voice(path: Option<String>) -> Option<PathBuf> {
    let file = cache("dj-intro.mp3");
    fetch(&path?, &file).await.ok().map(|_| file)
}

fn played() -> Vec<(String, String)> {
    history::load().into_iter().map(|e| (e.item.title, e.item.subtitle)).filter(|(t, a)| !t.is_empty() && !a.is_empty()).collect()
}

/// Starts the DJ: a block now, and one more each time the last song of the block comes up, until the user plays
/// something else.
pub async fn start(request: String) -> Result<(), String> {
    token().await?;
    tauri::async_runtime::spawn(filler());
    let first = block(&request, false, &played()).await?;
    let items = first.items.clone();
    let seq = super::play_list(first.items).await?;
    let intro = voice(first.intro).await;
    if let Some(file) = intro {
        tauri::async_runtime::spawn(say(file));
    }
    tauri::async_runtime::spawn(carry_on(seq, request, items));
    Ok(())
}

/// The next block is asked for when this many songs of the queue are left, the one playing included.
const ASK_WHEN_LEFT: usize = 2;

type Ahead = tauri::async_runtime::JoinHandle<Result<Block, String>>;

/// Asks for the next block, without the songs already queued; a failure is tried once more.
fn ask_next(request: &str, queued: &[(String, String)]) -> Ahead {
    let request = request.to_string();
    let avoid: Vec<(String, String)> = queued.iter().rev().cloned().chain(played()).collect();
    tauri::async_runtime::spawn(async move {
        match block(&request, true, &avoid).await {
            Ok(b) => Ok(b),
            Err(e) => {
                crate::log::line(format!("dj: next block failed, trying again: {e}"));
                tokio::time::sleep(Duration::from_secs(3)).await;
                block(&request, true, &avoid).await
            }
        }
    })
}

fn names(items: &[Item]) -> Vec<(String, String)> {
    items.iter().map(|i| (i.title.clone(), i.subtitle.clone())).collect()
}

async fn carry_on(seq: u64, request: String, first: Vec<Item>) {
    let mut count = first.len();
    let mut queued = names(&first);
    let mut ahead: Option<Ahead> = None;
    loop {
        // wait until the queue is running out
        let mut reached = false;
        mpv::watch_position(|pos| {
            if !super::still(seq) {
                return false;
            }
            reached = usize::try_from(pos).is_ok_and(|p| p + ASK_WHEN_LEFT >= count);
            !reached
        })
        .await;
        if !reached || !super::still(seq) {
            return;
        }
        let asked = ahead.take().unwrap_or_else(|| ask_next(&request, &queued));
        let next = match asked.await {
            Ok(Ok(b)) => b,
            Ok(Err(e)) => {
                crate::log::line(format!("dj: no next block: {e}"));
                return;
            }
            Err(e) => {
                crate::log::line(format!("dj: no next block: {e}"));
                return;
            }
        };
        let intro = voice(next.intro).await;
        let ids: Vec<String> = next.items.iter().map(|i| i.id.clone()).collect();
        if mpv::append_ytmusic(&ids, || super::still(seq)).await.is_err() || !super::still(seq) {
            return;
        }
        // her words come with the block's first song, and each of its songs goes into the history
        let (start, items) = (count, next.items);
        count += items.len();
        queued.extend(names(&items));
        let mut intro = intro;
        let mut last = 0;
        mpv::watch_position(|pos| {
            if !super::still(seq) {
                return false;
            }
            let Ok(p) = usize::try_from(pos) else { return true };
            // the two after the one playing: play and skip do not wait for their stream
            let coming = (p + 1).saturating_sub(start);
            warm::ahead(items.iter().skip(coming).take(2).map(|i| i.id.clone()).collect(), move || super::still(seq));
            if ahead.is_none() && p + ASK_WHEN_LEFT >= count {
                ahead = Some(ask_next(&request, &queued));
            }
            let Some(i) = p.checked_sub(start) else { return true };
            if let Some(item) = items.get(i) {
                super::remember(item.clone());
                last = i;
            }
            if let Some(file) = intro.take() {
                tauri::async_runtime::spawn(say(file));
            }
            last + 1 < items.len()
        })
        .await;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::player::Source;

    fn item(kind: Kind, title: &str) -> Item {
        Item { source: Source::Ytmusic, kind, id: title.into(), title: title.into(), subtitle: String::new(), art_url: String::new(), context: None }
    }

    #[test]
    fn the_song_asked_for_among_the_results() {
        let found = vec![item(Kind::Album, "Tu Boda"), item(Kind::Track, "Otra"), item(Kind::Track, "Tu Boda (Video Oficial)")];
        assert_eq!(pick_result(found, "Tu Boda").unwrap().title, "Tu Boda (Video Oficial)");
        assert!(pick_result(vec![item(Kind::Track, "Otra")], "Tu Boda").is_none());
    }

    #[test]
    fn the_request_says_when_it_carries_on() {
        let v = request_body(23, 6, "tristes", &[("A".into(), "B".into())], true);
        assert_eq!((v["continuing"].as_bool(), v["recent"][0]["title"].as_str(), v["activity"].as_str()), (Some(true), Some("A"), Some("free")));
    }
}
