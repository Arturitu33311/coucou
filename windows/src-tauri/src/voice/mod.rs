// « OK Coucou » on Windows and Linux: say it, then ask anything. Port of the
// Mac's Voice/ (VoiceEngine.swift and its friends).
//
// While it is on, the microphone is open and a cheap energy detector cuts what
// you say into stretches; only a stretch of speech goes to Parakeet, on this
// computer, and only a stretch that starts with « OK Coucou » goes further:
// what you said after it goes to Claude with your own key (brain.rs), never
// the audio. Mochi shows it all in the pill at the bottom of the screen —
// listening, thinking, then the answer, said out loud by the system's voice
// (the pill's speechSynthesis) or ElevenLabs with your key.
//
// It stops listening while you dictate, while a call is recorded and while it
// speaks itself.

pub mod brain;
pub mod home;
pub mod wake;

use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant};

use serde::Serialize;
use serde_json::{json, Value};
use tauri::{AppHandle, Emitter};

use crate::flow::pill;
use crate::speech::{self, audio};

/// What the pill shows of a conversation.
#[derive(Debug, Clone, Serialize, PartialEq, Default)]
#[serde(rename_all = "camelCase")]
pub struct VoiceView {
    /// "listening", "thinking", "speaking".
    pub phase: String,
    /// What you said (after « OK Coucou »).
    pub heard: String,
    /// Coucou's answer.
    pub answer: String,
}

struct Running {
    stop: Arc<AtomicBool>,
}

static RUNNING: Mutex<Option<Running>> = Mutex::new(None);

/// Rust waits on these for the island's answers and the end of speech.
fn pending() -> &'static Mutex<HashMap<u64, mpsc::Sender<String>>> {
    static P: OnceLock<Mutex<HashMap<u64, mpsc::Sender<String>>>> = OnceLock::new();
    P.get_or_init(|| Mutex::new(HashMap::new()))
}
static NEXT_ID: AtomicU64 = AtomicU64::new(1);

/// Silence that closes a stretch of speech, in 30 ms frames. Everything after it waits for it, so it is the part of the
/// delay that is pure waiting: short for the wake phrase (two short words, and the order may follow in the same breath
/// or in the next stretch), a little longer for the order itself (a question may have pauses in it).
const WAKE_HANGOVER: usize = 16; // about 0.5 s (it was 0.75 s)
const COMMAND_HANGOVER: usize = 28; // about 0.85 s (it was 1.2 s)

/// Whether « OK Coucou » can run: the voice model and a language-model key (OpenRouter or Claude).
pub fn requirements_met() -> bool {
    speech::is_ready() && (crate::or_brain::present() || crate::secrets::present(crate::claude::KEY))
}

/// Starts or stops listening to follow the preference.
pub fn sync(app: &AppHandle) {
    let wanted = crate::flow::get(app).is_some_and(|f| f.store.lock().unwrap().prefs.voice);
    let mut running = RUNNING.lock().unwrap();
    match (wanted && requirements_met(), running.is_some()) {
        (true, false) => {
            let stop = Arc::new(AtomicBool::new(false));
            let app2 = app.clone();
            let stop2 = stop.clone();
            std::thread::Builder::new().name("coucou-voice".into()).spawn(move || run(app2, stop2)).ok();
            *running = Some(Running { stop });
            speech::preload();
            crate::log::line("voice: « OK Coucou » listening");
        }
        (false, true) => {
            if let Some(r) = running.take() {
                r.stop.store(true, Ordering::Relaxed);
            }
            let dictation = crate::flow::get(app).is_some_and(|f| f.store.lock().unwrap().prefs.enabled);
            if !dictation && !crate::notes::is_recording(app) {
                speech::unload();
            }
            crate::log::line("voice: « OK Coucou » off");
        }
        _ => {}
    }
}

/// « OK Coucou » is listening (the voice model stays loaded).
pub fn is_listening() -> bool {
    RUNNING.lock().unwrap().is_some()
}

/// Starts again on another microphone.
pub fn restart(app: &AppHandle) {
    if let Some(r) = RUNNING.lock().unwrap().take() {
        r.stop.store(true, Ordering::Relaxed);
    }
    sync(app);
}

fn show(app: &AppHandle, view: Option<VoiceView>) {
    pill::update(app, |s| s.voice = view);
}

enum Mode {
    /// Waiting for « OK Coucou ».
    Wake,
    /// Heard « OK Coucou » alone: what comes next is the question.
    Command { text: String, until: Instant },
    /// Coucou asked something back: an answer comes without « OK Coucou ».
    FollowUp { until: Instant },
}

fn run(app: AppHandle, stop: Arc<AtomicBool>) {
    let mic = crate::flow::get(&app).map(|f| f.store.lock().unwrap().prefs.mic.clone()).unwrap_or_default();
    let (tx, rx) = mpsc::channel::<Vec<f32>>();
    let capture = audio::Capture::start(audio::Source::Mic(if mic.is_empty() { None } else { Some(mic) }), move |s| {
        let _ = tx.send(s.to_vec());
    });
    let mut capture = match capture {
        Ok(c) => c,
        Err(err) => {
            crate::log::line(format!("voice: microphone: {err}"));
            *RUNNING.lock().unwrap() = None;
            return;
        }
    };
    let mut vad = wake::Vad::default();
    let mut mode = Mode::Wake;
    let mut brain = brain::Brain::default();
    let mut hide_at: Option<Instant> = None;
    while !stop.load(Ordering::Relaxed) {
        let chunk = match rx.recv_timeout(Duration::from_millis(300)) {
            Ok(c) => Some(c),
            Err(mpsc::RecvTimeoutError::Timeout) => None,
            Err(mpsc::RecvTimeoutError::Disconnected) => break,
        };
        let now = Instant::now();
        // The pill's last answer goes away after a while.
        if hide_at.is_some_and(|t| now > t) {
            hide_at = None;
            show(&app, None);
        }
        match &mode {
            Mode::Command { until, .. } | Mode::FollowUp { until } if now > *until => {
                mode = Mode::Wake;
                vad.hangover = WAKE_HANGOVER;
                show(&app, None);
            }
            _ => {}
        }
        // Dictation and calls have the microphone: Coucou doesn't listen meanwhile.
        if pill::dictating(&app) || crate::notes::is_recording(&app) {
            vad.reset();
            continue;
        }
        let Some(chunk) = chunk else { continue };
        for mut segment in vad.feed(&chunk) {
            if segment.len() < speech::SAMPLE_RATE as usize * 35 / 100 {
                continue;
            }
            let seg_ms = segment.len() as u64 * 1000 / speech::SAMPLE_RATE as u64;
            wake::level_up(&mut segment); // a quiet microphone must not cost the transcription its accuracy
            let t_stt = Instant::now();
            let Some(heard) = speech::transcribe(&segment).map(|t| t.text.trim().to_string()) else { continue };
            let stt_ms = t_stt.elapsed().as_millis();
            if heard.is_empty() {
                continue;
            }
            // Off unless asked for (COUCOU_VOICE_DEBUG=1): what was said near the microphone is never written down otherwise.
            if std::env::var_os("COUCOU_VOICE_DEBUG").is_some() {
                crate::log::line(format!("voice debug: heard {heard:?}"));
            }
            let question = match &mut mode {
                Mode::Wake => match wake::after_wake(&heard) {
                    Some(rest) => {
                        crate::log::line(format!("voice: « OK Coucou » heard (speech to text {stt_ms} ms for {seg_ms} ms of audio)"));
                        hide_at = None;
                        if crate::flow::text::word_count(&rest) >= 2 {
                            Some(rest)
                        } else {
                            show(&app, Some(VoiceView { phase: "listening".into(), heard: rest.clone(), answer: String::new() }));
                            mode = Mode::Command { text: rest, until: now + Duration::from_secs(7) };
                            // A question may come with pauses in it.
                            vad.hangover = COMMAND_HANGOVER;
                            None
                        }
                    }
                    None => None,
                },
                Mode::Command { text, .. } => {
                    let full = format!("{text} {heard}").trim().to_string();
                    Some(full)
                }
                Mode::FollowUp { .. } => Some(heard),
            };
            let Some(question) = question else { continue };
            mode = Mode::Wake;
            vad.hangover = WAKE_HANGOVER;
            show(&app, Some(VoiceView { phase: "thinking".into(), heard: question.clone(), answer: String::new() }));
            let t_brain = Instant::now();
            let reply = brain.respond(&app, &question);
            crate::log::line(format!("voice: answered in {} ms", t_brain.elapsed().as_millis()));
            let answer = reply.as_ref().map(|r| r.text.clone()).unwrap_or_default();
            if answer.is_empty() {
                let done = reply.is_some_and(|r| r.acted);
                show(&app, Some(VoiceView {
                    phase: "speaking".into(),
                    heard: question,
                    answer: if done { "✓".into() } else { crate::i18n::t("Coucou couldn't answer: check your Claude key in Notch → Chat.") },
                }));
                hide_at = Some(Instant::now() + Duration::from_secs(5));
                continue;
            }
            show(&app, Some(VoiceView { phase: "speaking".into(), heard: question.clone(), answer: answer.clone() }));
            speak(&app, &answer);
            vad.reset();
            // Drop what the microphone heard of Coucou's own voice.
            while rx.try_recv().is_ok() {}
            if answer.trim_end().ends_with('?') {
                mode = Mode::FollowUp { until: Instant::now() + Duration::from_secs(8) };
                vad.hangover = COMMAND_HANGOVER;
                show(&app, Some(VoiceView { phase: "listening".into(), heard: String::new(), answer }));
            } else {
                hide_at = Some(Instant::now() + Duration::from_secs(6));
            }
        }
    }
    capture.stop();
    show(&app, None);
}

// ── Speaking ──────────────────────────────────────────────────────────────────

#[derive(Serialize, Clone)]
#[serde(rename_all = "camelCase")]
struct Say {
    id: u64,
    text: String,
    lang: Option<&'static str>,
    /// ElevenLabs' MP3, base64.
    audio: Option<String>,
    gender: String,
}

/// Says `text` and returns once it is said (or after a sensible time).
fn speak(app: &AppHandle, text: &str) {
    let (output, gender, voice_id, voice_model) = crate::flow::get(app)
        .map(|f| {
            let p = &f.store.lock().unwrap().prefs;
            (p.voice_output.clone(), p.voice_gender.clone(), p.voice_id.clone(), p.voice_model.clone())
        })
        .unwrap_or_else(|| ("system".into(), "female".into(), String::new(), String::new()));
    if output == "off" {
        std::thread::sleep(Duration::from_millis(1500));
        return;
    }
    // ElevenLabs on Linux: the audio goes to the player as it is generated, so the voice starts after the first
    // fragment instead of after the whole answer. Any failure before it starts falls through to the buffered path.
    #[cfg(target_os = "linux")]
    if output == "elevenlabs" && std::env::var_os("COUCOU_VOICE_NO_STREAM").is_none() {
        crate::audiolink::own_sound(1_000 + crate::flow::text::word_count(text) as u64 * 450);
        let t = Instant::now();
        if speak_streaming(text, &voice_id, &voice_model) {
            crate::audiolink::own_sound(600); // the relay delays the tail a little
            crate::log::line(format!("voice: streamed answer said in {} ms", t.elapsed().as_millis()));
            return;
        }
    }
    let t_tts = Instant::now();
    let mp3 = if output == "elevenlabs" { elevenlabs(text, &gender, &voice_id, &voice_model) } else { None };
    let tts_ms = t_tts.elapsed().as_millis();
    let id = NEXT_ID.fetch_add(1, Ordering::Relaxed);
    if output == "elevenlabs" {
        crate::log::line(match &mp3 {
            Some(bytes) => format!("voice: ElevenLabs answer, {} bytes in {tts_ms} ms", bytes.len()),
            None => "voice: ElevenLabs gave no audio, the system voice speaks".to_string(),
        });
    }
    if let Some(bytes) = &mp3 {
        *last_audio().lock().unwrap() = Some((id, bytes.clone()));
    }
    // The answer is Coucou's own sound: the audio relay must not take it for the computer's music (and pause the phone's).
    crate::audiolink::own_sound(match &mp3 {
        Some(bytes) => bytes.len() as u64 / 16, // 128 kbps: 16 bytes per millisecond
        None => 1_000 + crate::flow::text::word_count(text) as u64 * 450,
    });
    let audio = mp3.map(|bytes| base64(&bytes));
    let (tx, rx) = mpsc::channel();
    pending().lock().unwrap().insert(id, tx);
    let _ = app.emit_to(pill::LABEL, "voice-say", Say { id, text: text.into(), lang: wake::speech_lang(text), audio, gender });
    let words = crate::flow::text::word_count(text) as u64;
    let _ = rx.recv_timeout(Duration::from_millis(4000 + words * 600));
    pending().lock().unwrap().remove(&id);
}

/// The last ElevenLabs answer, kept so a native player can say it if the webview will not.
fn last_audio() -> &'static Mutex<Option<(u64, Vec<u8>)>> {
    static A: OnceLock<Mutex<Option<(u64, Vec<u8>)>>> = OnceLock::new();
    A.get_or_init(|| Mutex::new(None))
}

/// Says answer `id` (its ElevenLabs MP3) with a player of this system, when the webview could not play it.
/// False when there is none or it failed, and the system voice then takes over.
#[tauri::command]
pub async fn voice_play_mp3_native(id: u64) -> bool {
    tauri::async_runtime::spawn_blocking(move || {
        let Some(bytes) = last_audio().lock().unwrap().as_ref().filter(|(i, _)| *i == id).map(|(_, b)| b.clone()) else {
            return false;
        };
        #[cfg(target_os = "linux")]
        {
            use std::io::Write;
            // The MP3 goes to the player's standard input: no file, so nothing in a shared directory to swap or read.
            // mpv's own PipeWire output is silent on this kind of setup (the stream plays, nothing comes out), so the
            // PulseAudio output is asked for by name. It is aimed at the current default sink by name as well: a
            // sound-server filter (EasyEffects) moves any stream that just follows the default.
            let pulse = |a: &[&str]| -> Vec<String> { a.iter().map(|s| s.to_string()).collect() };
            let headroom = format!("--af={MPV_HEADROOM}");
            let mut players: Vec<(&str, Vec<String>)> = Vec::new();
            if let Some(sink) = default_sink() {
                let mut args = pulse(&["--no-video", "--really-quiet", "--ao=pulse"]);
                args.push(headroom.clone());
                args.push(format!("--audio-device=pulse/{sink}"));
                args.push("-".to_string());
                players.push(("mpv", args));
            }
            let mut plain = pulse(&["--no-video", "--really-quiet", "--ao=pulse"]);
            plain.push(headroom);
            plain.push("-".to_string());
            players.push(("mpv", plain));
            players.push(("ffplay", pulse(&["-nodisp", "-autoexit", "-loglevel", "quiet", "-i", "pipe:0"])));
            for (name, args) in players {
                let Some(bin) = crate::platform::find_on_path(name) else { continue };
                let Ok(mut child) = std::process::Command::new(bin)
                    .args(args)
                    .stdin(std::process::Stdio::piped())
                    .stdout(std::process::Stdio::null())
                    .stderr(std::process::Stdio::null())
                    .spawn()
                else {
                    continue;
                };
                if let Some(mut stdin) = child.stdin.take() {
                    let _ = stdin.write_all(&bytes);
                }
                if child.wait().is_ok_and(|s| s.success()) {
                    crate::log::line(format!("voice: the webview would not play the MP3, {name} did"));
                    return true;
                }
            }
            false
        }
        #[cfg(not(target_os = "linux"))]
        {
            let _ = bytes;
            false
        }
    })
    .await
    .unwrap_or(false)
}

/// The name of the sound server's default output, when it can be read and is a plain name.
#[cfg(target_os = "linux")]
fn default_sink() -> Option<String> {
    let out = std::process::Command::new("pactl").arg("get-default-sink").env("LC_ALL", "C").output().ok()?;
    let name = String::from_utf8_lossy(&out.stdout).trim().to_string();
    (out.status.success() && !name.is_empty() && name.len() < 200 && name.chars().all(|c| c.is_ascii_alphanumeric() || "._-".contains(c)))
        .then_some(name)
}

/// The pill says it has finished speaking (`id`), or the island answers a question.
#[tauri::command]
pub fn voice_done(id: u64, text: Option<String>) {
    if let Some(tx) = pending().lock().unwrap().remove(&id) {
        let _ = tx.send(text.unwrap_or_default());
    }
}

/// Where the webview has no voice (WebKitGTK often): speech-dispatcher or
/// espeak-ng, when installed.
#[tauri::command]
pub async fn voice_say_native(text: String, lang: Option<String>) -> bool {
    tauri::async_runtime::spawn_blocking(move || {
        #[cfg(target_os = "linux")]
        {
            let lang = lang.unwrap_or_default();
            let short = lang.split('-').next().unwrap_or("").to_string();
            if let Some(spd) = crate::platform::find_on_path("spd-say") {
                let mut cmd = std::process::Command::new(spd);
                cmd.arg("-w");
                if !short.is_empty() {
                    cmd.args(["-l", &short]);
                }
                return cmd.arg(&text).status().is_ok_and(|s| s.success());
            }
            if let Some(espeak) = crate::platform::find_on_path("espeak-ng") {
                let mut cmd = std::process::Command::new(espeak);
                if !short.is_empty() {
                    cmd.args(["-v", &short]);
                }
                return cmd.arg(&text).status().is_ok_and(|s| s.success());
            }
            false
        }
        #[cfg(windows)]
        {
            let _ = (text, lang);
            false
        }
    })
    .await
    .unwrap_or(false)
}

/// ElevenLabs' voice is generated at about -0.4 to -1.5 dBFS peak: any gain after it (sound-server effects, the audio
/// relay, the phone) clips. 6 dB of headroom before it leaves the player.
#[cfg(target_os = "linux")]
const MPV_HEADROOM: &str = "lavfi=[volume=-6dB]";

/// Says `text` through ElevenLabs' streaming endpoint, piping the MP3 into mpv as it arrives.
/// False when nothing was said (no key, no voice id, no mpv, request refused): the caller then uses the buffered path.
/// True once audio started, even if the stream broke later, so the answer is never said twice.
#[cfg(target_os = "linux")]
fn speak_streaming(text: &str, voice_id: &str, model: &str) -> bool {
    use std::io::Write;
    let Some(voice) = valid_voice_id(voice_id) else { return false };
    let Some(key) = crate::secrets::get("elevenlabs-api-key") else { return false };
    let Some(mpv) = crate::platform::find_on_path("mpv") else { return false };
    let model = if model.trim().is_empty() { crate::flow::store::DEFAULT_VOICE_MODEL } else { model.trim() }.to_string();
    let t0 = Instant::now();
    // The player starts while the request is on its way: its start-up hides behind the first fragment.
    let mut args: Vec<String> = ["--no-video", "--really-quiet", "--ao=pulse", "--cache=no", "--demuxer-readahead-secs=0"]
        .iter()
        .map(|s| s.to_string())
        .collect();
    args.push(format!("--af={MPV_HEADROOM}"));
    args.push("--audio-buffer=0.15".into());
    args.push("--demuxer-lavf-probesize=8192".into());
    args.push("--demuxer-lavf-analyzeduration=0.05".into());
    if let Some(sink) = default_sink() {
        args.push(format!("--audio-device=pulse/{sink}"));
    }
    args.push("-".into());
    let Ok(mut child) = std::process::Command::new(mpv)
        .args(args)
        .stdin(std::process::Stdio::piped())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .spawn()
    else {
        return false;
    };
    let Some(mut stdin) = child.stdin.take() else {
        let _ = child.kill();
        return false;
    };
    let started = tauri::async_runtime::block_on(async {
        let client = reqwest::Client::builder().timeout(Duration::from_secs(30)).build().ok()?;
        let mut response = match client
            .post(format!("https://api.elevenlabs.io/v1/text-to-speech/{voice}/stream?output_format=mp3_44100_128"))
            .header("xi-api-key", &key)
            .header("accept", "audio/mpeg")
            .json(&json!({ "text": text, "model_id": model }))
            .send()
            .await
        {
            Ok(r) => r,
            Err(e) => {
                crate::log::line(format!("voice: ElevenLabs stream request failed: {e}"));
                return None;
            }
        };
        if !response.status().is_success() {
            crate::log::line(format!("voice: ElevenLabs stream {} (model {model})", response.status()));
            return None;
        }
        let first = response.chunk().await.ok().flatten()?;
        crate::log::line(format!("voice: ElevenLabs first fragment, {} bytes in {} ms (model {model})", first.len(), t0.elapsed().as_millis()));
        let mut total = first.len();
        if stdin.write_all(&first).is_err() {
            return None;
        }
        loop {
            match response.chunk().await {
                Ok(Some(c)) => {
                    total += c.len();
                    if stdin.write_all(&c).is_err() {
                        break;
                    }
                }
                Ok(None) => break,
                Err(e) => {
                    crate::log::line(format!("voice: ElevenLabs stream broke: {e}"));
                    break;
                }
            }
        }
        crate::log::line(format!("voice: ElevenLabs stream complete, {total} bytes in {} ms", t0.elapsed().as_millis()));
        Some(())
    });
    drop(stdin);
    if started.is_none() {
        let _ = child.kill();
        let _ = child.wait();
        return false;
    }
    let _ = child.wait();
    true
}

/// ElevenLabs' MP3 for `text`, with the user's key; None and the system voice speaks.
fn elevenlabs(text: &str, gender: &str, voice_id: &str, model: &str) -> Option<Vec<u8>> {
    let key = crate::secrets::get("elevenlabs-api-key")?;
    tauri::async_runtime::block_on(async {
        let client = reqwest::Client::builder().timeout(Duration::from_secs(10)).build().ok()?;
        // A voice chosen by id is used as is; otherwise one is picked by gender from the account's list.
        let voice = match valid_voice_id(voice_id) {
            Some(id) => id,
            None => {
                let voices: Value = client.get("https://api.elevenlabs.io/v1/voices").header("xi-api-key", &key).send().await.ok()?.json().await.ok()?;
                pick_voice(voices["voices"].as_array()?, gender)?
            }
        };
        let model = if model.trim().is_empty() { crate::flow::store::DEFAULT_VOICE_MODEL } else { model.trim() };
        let response = match client
            .post(format!("https://api.elevenlabs.io/v1/text-to-speech/{voice}?output_format=mp3_44100_128"))
            .header("xi-api-key", &key)
            .header("accept", "audio/mpeg")
            .json(&json!({ "text": text, "model_id": model }))
            .send()
            .await
        {
            Ok(r) => r,
            Err(e) => {
                crate::log::line(format!("voice: ElevenLabs request failed: {e}"));
                return None;
            }
        };
        if !response.status().is_success() {
            crate::log::line(format!("voice: ElevenLabs {} (model {model})", response.status()));
            return None;
        }
        Some(response.bytes().await.ok()?.to_vec())
    })
}

/// A voice id as ElevenLabs writes them (letters and digits), or None for "pick one for me".
fn valid_voice_id(id: &str) -> Option<String> {
    let id = id.trim();
    (!id.is_empty() && id.len() <= 40 && id.chars().all(|c| c.is_ascii_alphanumeric())).then(|| id.to_string())
}

/// First English voice of the gender (a young one first for a man); else any
/// voice of the gender; else the first one. Same choice as the Mac.
pub fn pick_voice(voices: &[Value], gender: &str) -> Option<String> {
    let label = |v: &Value, k: &str| v["labels"][k].as_str().unwrap_or("").to_lowercase();
    let english = |v: &Value| {
        let lang = label(v, "language");
        if !lang.is_empty() {
            return lang.starts_with("en");
        }
        let accent = label(v, "accent");
        accent.is_empty() || ["american", "british", "australian", "irish", "english", "us", "uk"].iter().any(|a| accent.contains(a))
    };
    let of_gender: Vec<&Value> = voices.iter().filter(|v| label(v, "gender") == gender).collect();
    let english_ones: Vec<&&Value> = of_gender.iter().filter(|v| english(v)).collect();
    let young = if gender == "male" { english_ones.iter().find(|v| label(v, "age").contains("young")).copied() } else { None };
    let v = young.or_else(|| english_ones.first().copied()).copied().or_else(|| of_gender.first().copied()).or_else(|| voices.first())?;
    v["voice_id"].as_str().map(String::from)
}

fn base64(bytes: &[u8]) -> String {
    const T: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(bytes.len().div_ceil(3) * 4);
    for chunk in bytes.chunks(3) {
        let b = [chunk[0], *chunk.get(1).unwrap_or(&0), *chunk.get(2).unwrap_or(&0)];
        let n = (b[0] as u32) << 16 | (b[1] as u32) << 8 | b[2] as u32;
        out.push(T[(n >> 18) as usize & 63] as char);
        out.push(T[(n >> 12) as usize & 63] as char);
        out.push(if chunk.len() > 1 { T[(n >> 6) as usize & 63] as char } else { '=' });
        out.push(if chunk.len() > 2 { T[n as usize & 63] as char } else { '=' });
    }
    out
}

// ── The tools ─────────────────────────────────────────────────────────────────

/// Asks the island (it knows the pills and the services' data) and waits for its answer.
pub fn ask_island(app: &AppHandle, kind: &str, input: Value) -> Option<String> {
    let id = NEXT_ID.fetch_add(1, Ordering::Relaxed);
    let (tx, rx) = mpsc::channel();
    pending().lock().unwrap().insert(id, tx);
    let _ = app.emit_to(crate::island::WINDOW_LABEL, "voice-ask", json!({ "id": id, "kind": kind, "input": input }));
    let answer = rx.recv_timeout(Duration::from_secs(5)).ok();
    pending().lock().unwrap().remove(&id);
    answer
}

/// Runs one of Claude's tools: what goes back to Claude, and whether something changed.
pub fn run_tool(app: &AppHandle, name: &str, input: &Value) -> (String, bool) {
    match name {
        "pills" => {
            let answer = ask_island(app, "pills", input.clone()).unwrap_or_else(|| "the island did not answer".into());
            let acted = input["action"].as_str() != Some("list") && !answer.contains("unknown");
            (answer, acted)
        }
        "service_info" => (ask_island(app, "info", json!({})).unwrap_or_else(|| "no data".into()), false),
        "casa" => home::ask_home(input["request"].as_str().unwrap_or("")),
        "jinx" => home::pass_to_jinx(app, input["request"].as_str().unwrap_or("")),
        "music" => music(app, input),
        "dj" => dj(input["request"].as_str().unwrap_or("")),
        "open_app" => open_app(input["name"].as_str().unwrap_or("")),
        "prepare_email" => {
            let to = input["recipient"].as_str().unwrap_or("").trim().to_string();
            if !to.contains('@') {
                return ("No email address: ask the user to spell it.".into(), false);
            }
            let enc = |s: &str| -> String {
                s.bytes()
                    .map(|b| match b {
                        b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => (b as char).to_string(),
                        _ => format!("%{b:02X}"),
                    })
                    .collect()
            };
            let url = format!(
                "mailto:{}?subject={}&body={}",
                enc(&to).replace("%40", "@"),
                enc(input["subject"].as_str().unwrap_or("")),
                enc(input["body"].as_str().unwrap_or(""))
            );
            crate::platform::open_url(&url);
            (format!("The mail app opened with the email to {to}. Nothing is sent until the user sends it."), true)
        }
        _ => (format!("unknown tool {name}"), false),
    }
}

/// Jinx as DJ: she picks, plays and talks on her own (player/jinx_dj.rs), so this only starts her, without waiting.
fn dj(request: &str) -> (String, bool) {
    #[cfg(target_os = "linux")]
    {
        let request: String = request.trim().chars().take(200).collect();
        tauri::async_runtime::spawn(async move {
            if let Err(err) = crate::player::player_jinx_dj(request).await {
                crate::log::line(format!("voice: the DJ could not start: {err}"));
            }
        });
        ("The DJ is putting a block together; she will speak and start it herself. Say only a few words.".into(), true)
    }
    #[cfg(not(target_os = "linux"))]
    {
        let _ = request;
        ("The DJ only works on Linux here; use the music tool instead.".into(), false)
    }
}

fn music(app: &AppHandle, input: &Value) -> (String, bool) {
    let action = input["action"].as_str().unwrap_or("");
    let (control, value) = match action {
        "play_pause" => ("playPause", None),
        "next" => ("next", None),
        "previous" => ("previous", None),
        "set_volume" => ("volume", Some(input["volume"].as_f64().unwrap_or(50.0).clamp(0.0, 100.0))),
        "search" => {
            let q = input["query"].as_str().unwrap_or("").trim();
            if q.is_empty() {
                return ("missing query".into(), false);
            }
            let encoded: String = q.chars().map(|c| if c.is_alphanumeric() { c.to_string() } else { "%20".into() }).collect();
            crate::platform::open_url(&format!("spotify:search:{encoded}"));
            return (format!("Spotify opened on a search for {q}: the user picks what to play."), true);
        }
        _ => return ("unknown action".into(), false),
    };
    let app2 = app.clone();
    let done = tauri::async_runtime::block_on(crate::spotify::spotify_control(app2, control.into(), value));
    if done {
        ("done".into(), true)
    } else {
        ("Spotify is not running or not playing: tell the user to open it.".into(), false)
    }
}

/// Opens an app whose name matches: a Start menu shortcut on Windows, a
/// .desktop entry on Linux. Nothing else is ever run.
fn open_app(name: &str) -> (String, bool) {
    let wanted = wake::normalize(name);
    if wanted.is_empty() {
        return ("no name".into(), false);
    }
    match find_app(&wanted) {
        Some((label, launch)) => {
            launch();
            (format!("{label} opened"), true)
        }
        None => (format!("No app named {name} on this computer."), false),
    }
}

#[cfg(windows)]
fn find_app(wanted: &str) -> Option<(String, Box<dyn FnOnce()>)> {
    let mut roots = Vec::new();
    if let Some(p) = std::env::var_os("APPDATA") {
        roots.push(std::path::PathBuf::from(p).join("Microsoft\\Windows\\Start Menu\\Programs"));
    }
    if let Some(p) = std::env::var_os("ProgramData") {
        roots.push(std::path::PathBuf::from(p).join("Microsoft\\Windows\\Start Menu\\Programs"));
    }
    let mut best: Option<(usize, std::path::PathBuf)> = None;
    let mut stack = roots;
    while let Some(dir) = stack.pop() {
        let Ok(entries) = std::fs::read_dir(&dir) else { continue };
        for e in entries.flatten() {
            let path = e.path();
            if path.is_dir() {
                stack.push(path);
            } else if path.extension().is_some_and(|x| x.eq_ignore_ascii_case("lnk")) {
                let stem = wake::normalize(&path.file_stem().unwrap_or_default().to_string_lossy());
                let score = if stem == wanted { 0 } else if stem.starts_with(wanted) { 1 } else if stem.contains(wanted) { 2 } else { continue };
                if best.as_ref().is_none_or(|(s, p)| score < *s || (score == *s && path.as_os_str().len() < p.as_os_str().len())) {
                    best = Some((score, path));
                }
            }
        }
    }
    let (_, path) = best?;
    let label = path.file_stem()?.to_string_lossy().to_string();
    Some((label, Box::new(move || crate::platform::reveal_folder(&path.to_string_lossy()))))
}

#[cfg(target_os = "linux")]
fn find_app(wanted: &str) -> Option<(String, Box<dyn FnOnce()>)> {
    let mut dirs = vec![std::path::PathBuf::from("/usr/share/applications"), std::path::PathBuf::from("/var/lib/flatpak/exports/share/applications")];
    dirs.push(crate::platform::home_dir().join(".local/share/applications"));
    dirs.push(crate::platform::home_dir().join(".local/share/flatpak/exports/share/applications"));
    let mut best: Option<(usize, String, String)> = None;
    for dir in dirs {
        let Ok(entries) = std::fs::read_dir(&dir) else { continue };
        for e in entries.flatten() {
            let path = e.path();
            if path.extension().is_none_or(|x| x != "desktop") {
                continue;
            }
            let Ok(text) = std::fs::read_to_string(&path) else { continue };
            if text.lines().any(|l| l.trim() == "NoDisplay=true") {
                continue;
            }
            let Some(app_name) = text.lines().find_map(|l| l.strip_prefix("Name=")).map(str::trim) else { continue };
            let n = wake::normalize(app_name);
            let score = if n == wanted { 0 } else if n.starts_with(wanted) { 1 } else if n.contains(wanted) { 2 } else { continue };
            let id = path.file_stem().unwrap_or_default().to_string_lossy().to_string();
            if best.as_ref().is_none_or(|(s, _, _)| score < *s) {
                best = Some((score, app_name.to_string(), id));
            }
        }
    }
    let (_, label, id) = best?;
    Some((label, Box::new(move || {
        let _ = std::process::Command::new("gtk-launch").arg(&id).spawn();
    })))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn base64_matches_the_standard() {
        assert_eq!(base64(b"Man"), "TWFu");
        assert_eq!(base64(b"Ma"), "TWE=");
        assert_eq!(base64(b"M"), "TQ==");
        assert_eq!(base64(b""), "");
    }

    #[test]
    fn a_voice_id_is_letters_and_digits_only() {
        assert_eq!(valid_voice_id(" smfxcYtxs2hlvFrxbKIg ").as_deref(), Some("smfxcYtxs2hlvFrxbKIg"));
        assert_eq!(valid_voice_id(""), None);
        assert_eq!(valid_voice_id("a/../b"), None);
        assert_eq!(valid_voice_id(&"x".repeat(41)), None);
    }

    #[test]
    fn the_voice_is_picked_like_on_the_mac() {
        let voices: Vec<Value> = serde_json::from_str(r#"[
            {"voice_id":"a","labels":{"gender":"male","accent":"american","age":"middle aged"}},
            {"voice_id":"b","labels":{"gender":"male","accent":"british","age":"young"}},
            {"voice_id":"c","labels":{"gender":"female","accent":"american"}},
            {"voice_id":"d","labels":{"gender":"female","language":"fr"}}
        ]"#).unwrap();
        assert_eq!(pick_voice(&voices, "male").as_deref(), Some("b"));
        assert_eq!(pick_voice(&voices, "female").as_deref(), Some("c"));
        assert_eq!(pick_voice(&[], "female"), None);
    }
}

/// With the models downloaded: `COUCOU_TEST_WAKE_WAV=… cargo test -- --ignored wake_in`.
#[cfg(test)]
mod with_models {
    #[test]
    #[ignore]
    fn hears_the_wake_phrase_in_a_recording() {
        let path = std::env::var("COUCOU_TEST_WAKE_WAV").expect("COUCOU_TEST_WAKE_WAV");
        let bytes = std::fs::read(&path).unwrap();
        let rate = u32::from_le_bytes([bytes[24], bytes[25], bytes[26], bytes[27]]);
        let pcm: Vec<f32> = bytes[44..].chunks_exact(2).map(|b| i16::from_le_bytes([b[0], b[1]]) as f32 / 32768.0).collect();
        let mut r = crate::speech::audio::Resampler::new(rate);
        let mut samples = Vec::new();
        r.process(&pcm, &mut samples);
        let mut vad = super::wake::Vad::default();
        let mut heard = Vec::new();
        for chunk in samples.chunks(1600) {
            for segment in vad.feed(chunk) {
                let text = crate::speech::transcribe(&segment).expect("models").text;
                println!("segment {:.2} s: {text}", segment.len() as f32 / 16_000.0);
                heard.push(super::wake::after_wake(&text));
            }
        }
        println!("{heard:?}");
        assert!(heard.iter().any(|h| h.as_deref().is_some_and(|q| !q.is_empty())));
    }
}
