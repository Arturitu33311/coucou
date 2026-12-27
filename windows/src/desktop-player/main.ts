// The desktop player's page (desktop.html), shown by the `desktop-player` window
// at desktop level on the primary monitor. This part draws what is not touched:
// the scene tinted by the current cover (the hour's colours with no music), the
// wallpaper's clock with the date, the battery/network gauge as a glass pill,
// the edge light in the cover's colour and the line being sung. The touchable
// panels go into the empty slots #dp-recents, #dp-flow, #dp-search and #dp-bar.
//
// This window has its own JS context: it follows the same events the island
// does (`music`, `sysstate`, `settings-changed`) and derives the cover, its
// colour and the lyrics itself, with the island's own functions and commands
// (Rust caches the lyrics and enforces "fetch online", so nothing new goes out).
//
// Nothing loops. The clock wakes once a minute and the lyric line once per line,
// and both stop while the page is hidden.

import "./desktop.css";
import "./immersive.css";
import "./kinetic.css";
import "./mono.css";
import { Bridge, onEvent } from "../core/bridge";
import type { LyricLine, MusicInfo, MusicTrack, Settings, SysInfo } from "../core/state";
import { lyricIndex, musicPosition } from "../island/music";
import { language, onLanguageChange, resolveLanguage, setLanguage, systemLanguages } from "../i18n/i18n";
import { Clock, clockText, msToNextMinute } from "./clock";
import { buildGauge } from "./gauge";
import { css, mix, type RGB, type SceneColors } from "./scene";
import { buildRecents, type RecentsView } from "./recents";
import { buildSearch, QueryGate, type SearchView } from "./search";
import { buildPlayerBar, type PlayerBarView } from "./bar";
import { Feedback } from "./feedback";
import { lyricOverWallpaper, lyricPlace, lyricPosition, lyricShown, lyricsPosOf, playedMatch, playerSource, progressTimerWanted, REST_AFTER_MS, rereadWanted, resting, SongLists, sourceLabel, videoKeyOf } from "./logic";
import type { PlayerItem } from "../core/player";
import { has3d } from "./tilt";
import { buildImmersive, type ImmersiveView } from "./immersive";
import { buildKinetic, type Timed } from "./kinetic";
import { initMotion } from "./motion";

/** The mockup's stage; everything is laid out on it and it is scaled to the screen. */
const STAGE_W = 1920;
const STAGE_H = 1080;
/** How tall the clock's digits are on the stage (the mockup's slot, above "Continue listening"). */
const CLOCK_GLYPH_H = 230;
const BLACK: RGB = [0, 0, 0];

// ── DOM ───────────────────────────────────────────────────────────────────────

function div(cls: string, id = ""): HTMLDivElement {
  const e = document.createElement("div");
  if (cls) e.className = cls;
  if (id) e.id = id;
  return e;
}

const root = document.getElementById("dp")!;
const motion = initMotion(root);
const scene = div("dp-scene");
// The cover behind everything, blurred once per song into a small canvas the browser enlarges smoothly
// (bakeArt). A CSS blur(70px) was re-run over the whole screen on every repaint above it, with no
// compositing to keep the result: scrolling the column cost a whole core.
const art = document.createElement("canvas");
art.className = "dp-art";
const artImg = new Image();
artImg.decoding = "async";
artImg.addEventListener("load", () => bakeArt(artImg, art));
const wash = div("dp-wash");
const floor = div("dp-floor");
const stage = div("dp-stage");
const edge = div("dp-edge");
for (const e of [scene, art, wash, floor, edge]) e.setAttribute("aria-hidden", "true");

const halo = div("dp-halo");
halo.setAttribute("aria-hidden", "true");
/** With no video, the cover itself in the middle: the blurred one behind says nothing in black and white. */
const cover = document.createElement("img");
cover.className = "dp-cover";
cover.alt = "";
const time = div("dp-time");
const date = document.createElement("span");
date.className = "dp-date";
const clockCanvas = document.createElement("canvas");
clockCanvas.className = "dp-clock";
clockCanvas.setAttribute("role", "img");
time.append(date, clockCanvas);
const gauge = buildGauge();
const miniClock = div("dp-miniclock");
miniClock.setAttribute("aria-hidden", "true");
const lyric = div("dp-lyric");
lyric.setAttribute("aria-live", "off");
/** The same lyrics in full screen, word by word (kinetic.ts). */
const kinetic = buildKinetic();

// the slots the next panels fill, at the mockup's places
const slots = ["dp-recents", "dp-search", "dp-bar"].map((id) => div("", id));

// The panels are built in main(), once the interface language is set.
let recentsView: RecentsView | null = null;
let searchView: SearchView | null = null;
let barView: PlayerBarView | null = null;
let immersiveView: ImmersiveView | null = null;
/** Whether the line being sung is shown (the bar's lyrics button). */
let lyricsOn = true;
/** Settings → desktopLyricsPos: where (or whether) the player prints its own lyrics. */
let lyricsPos = lyricsPosOf(null);

function buildPanels() {
  const feedback = new Feedback();
  // Without compositing (the launcher's WEBKIT_DISABLE_COMPOSITING_MODE=1) WebKitGTK
  // flattens rotateY: the cards then take the 2D likeness (tilt.ts).
  const flat = !has3d(window);
  root.classList.toggle("flat3d", flat);
  void Bridge.log(`desktop player: cards turned ${flat ? "in 2D (no 3D compositing)" : "in 3D"}`);
  recentsView = buildRecents(slots[0], feedback, flat);
  searchView = buildSearch(slots[1], feedback);
  barView = buildPlayerBar(slots[2], () => {
    lyricsOn = !lyricsOn;
    barView?.setLyrics(lyricsOn);
    paintLyric();
  });
  barView.setLyrics(lyricsOn);
  // full screen (immersive.ts): its button joins the bar's actions
  immersiveView = buildImmersive({
    root,
    isPlaying: () => track?.status === "Playing",
    hasTrack: () => !!track,
    log: (m) => void Bridge.log(m),
    onChange: (on) => {
      void Bridge.desktopImmersive(on);
      paintLyric();
    },
  });
  barView.root.querySelector(".dp-bar-actions")?.prepend(immersiveView.button);
}

function relabelPanels() {
  recentsView?.relabel();
  searchView?.relabel();
  barView?.relabel();
  immersiveView?.relabel();
}

stage.append(halo, cover, time, gauge.root, ...slots, lyric, kinetic.root, miniClock);
root.append(scene, art, wash, floor, stage, edge);

const clock = new Clock(clockCanvas, CLOCK_GLYPH_H);
let stageScale = 1;

function layout() {
  const w = window.innerWidth;
  const h = window.innerHeight;
  stageScale = Math.min(w / STAGE_W, h / STAGE_H) || 1;
  const left = (w - STAGE_W * stageScale) / 2;
  const top = (h - STAGE_H * stageScale) / 2;
  stage.style.transform = `translate(${left}px, ${top}px) scale(${stageScale})`;
}

// ── Music: the same derivation as the island (src/island/music.ts) ────────────

let track: MusicTrack | null = null;
let trackKey = "";
let artUrl = "";
/**
 * The cover being shown or fetched: the player's own (MPRIS `artUrl`), else the
 * one of the song the glass player started (`played`), which mpv does not report.
 */
let artSrc = "";
let lyrics: LyricLine[] | null = null;
let musicOnline = false;
/** The cover on screen, as a data: URL; the bar and the "now" card show it too. */
let artData: string | null = null;
/** What was played lately (newest first), as last read. */
let recents: PlayerItem[] = [];
/** The history's entry for the song playing, when the glass player started it. */
let played: PlayerItem | null = null;
/** How far ahead the phone's song runs (~/.config/coucou/video-trim-ms), read once per song. */
let songLeadMs = 0;
/** The song the history was read a second time for (once per song). */
let rereadKey = "";
/** mpv writes the history once the song has started: read it again this much later. */
const REREAD_MS = 4000;

function keyOf(t: MusicTrack): string {
  return [t.player, t.title, t.artists.join(","), t.lengthMs].join("\u001f");
}

const songLists = new SongLists();
const listsGate = new QueryGate();

function updatePanels() {
  const source = track ? sourceLabel(track.player, played, recents) : "";
  barView?.setTrack(track, artData, source);
  recentsView?.setTrack(track, artData, source);
  syncProgress();
  syncVideoPlay();
  immersiveView?.sync();
  syncRest();
  // the play state, a seek or the cover arriving: the lists stay as they are
  if (songLists.changed(trackKey)) void refreshLists();
}

/** Once per song: what was played lately, for the recents and the cover flow's artist. */
async function refreshLists() {
  const seq = listsGate.next();
  void Bridge.desktopSongLead().then((ms) => {
    songLeadMs = ms ?? 0;
    paintLyric();
  });
  const rec = (await Bridge.playerRecents()) ?? [];
  if (!listsGate.isCurrent(seq)) return;
  recents = rec;
  recentsView?.setItems(rec);
  const t = track;
  if (!t) return;
  played = playedMatch(t.player, t.title, rec);
  if (!t.artUrl && played?.artUrl && artSrc !== played.artUrl) showWantedArt(trackKey);
  updatePanels();
  // only mpv's songs wait for their history entry (an mpv the player did not start reads once more, that is all)
  if (rereadWanted(played, rereadKey === trackKey, !t.artUrl && playerSource(t.player) === "ytmusic")) {
    rereadKey = trackKey;
    const key = trackKey;
    window.setTimeout(() => {
      if (trackKey === key) void refreshLists();
    }, REREAD_MS);
  }
}

/** Fetches the cover the song should show (its own, else the played item's). */
function showWantedArt(key: string) {
  const t = track;
  if (t?.artUrl) {
    artSrc = t.artUrl;
    void loadArt(key, artSrc, Bridge.musicArt);
  } else if (played?.artUrl) {
    artSrc = played.artUrl;
    void loadArt(key, artSrc, Bridge.playerArt);
  } else {
    artSrc = "";
    void loadArt(key, "", Bridge.musicArt);
  }
}

// ── Background video ──────────────────────────────────────────────────────────

const videoGate = new QueryGate();
let videoPaused: boolean | null = null;
/** The song the video was asked for: title and artists only (a player switch or a late length is the same song). */
let videoKey = "";
/** While a video shows and the song plays, the video is lined up with it this often. */
const VIDEO_SYNC_MS = 4000;
let videoSyncTimer: number | null = null;

/** Asks for the song's music video (once per song); the page's own scene stays until it plays. */
async function syncVideo(t: MusicTrack | null) {
  if (TV) return;
  const key = videoKeyOf(t);
  if (key === videoKey) return;
  videoKey = key;
  const seq = videoGate.next();
  videoPaused = null;
  setVideo(false);
  drawnLyricsFor = "";
  pickedLyrics = false;
  setVideoLyrics(false, "");
  if (!t) {
    void Bridge.desktopVideo("", [], 0, 0, false);
    return;
  }
  const playing = t.status === "Playing";
  const shown = await Bridge.desktopVideo(t.title, t.artists, t.lengthMs / 1000, musicPosition(t as MusicInfo) / 1000, playing);
  if (!videoGate.isCurrent(seq)) return;
  setVideo(!!shown?.shown, !!shown?.separate);
  pickedLyrics = !!shown?.shown && (!!shown.lyrics || drawnLyricsFor === key);
  setVideoLyrics(pickedLyrics, t.title);
  syncVideoPlay();
  syncVideoPosition();
}

/** Lines the video up with where the song is now. */
function syncVideoPosition() {
  if (TV) return;
  if (!track || !videoOn) return;
  void Bridge.desktopVideoSync(musicPosition(track as MusicInfo) / 1000);
}

/** The periodic line-up runs while a video shows, the song plays and the page is seen. */
function syncVideoTimer() {
  const want = videoOn && track?.status === "Playing" && pageSeen();
  if (want && videoSyncTimer == null) {
    videoSyncTimer = window.setInterval(syncVideoPosition, VIDEO_SYNC_MS);
  } else if (!want && videoSyncTimer != null) {
    window.clearInterval(videoSyncTimer);
    videoSyncTimer = null;
  }
}

/** The video on screen is a lyric video: its picture carries the words, so our overlay stays hidden. The lyrics
 *  button (`lyricsOn`) is the user's and is left alone. Without a video, or one without lyrics, the overlay stays. */
let videoHasLyrics = false;
/** What the resolver said about the picked video (kept while the stream is down: it comes back the same). */
let pickedLyrics = false;
/** The song whose video was read as drawing the words: the answer can arrive before the video is on screen. */
let drawnLyricsFor = "";
function setVideoLyrics(on: boolean, title: string) {
  if (on === videoHasLyrics) return;
  videoHasLyrics = on;
  if (title) void Bridge.log(`desktop player: ${on ? "the video carries the lyrics, ours are hidden" : "the video has no lyrics, ours show"}: ${title}`);
  paintLyric();
}

/** A video plays somewhere (this drives the line-up with the song), and whether that is on another monitor (a TV):
 *  then this page keeps its own background and the lyrics go to the video as subtitles, and the page being covered
 *  or hidden on this screen does not pause the video. `has-video` (the layout) is only for a video behind this page. */
let videoOn = false;
let videoSeparate = false;
const pageSeen = () => videoSeparate || !document.hidden;

function setVideo(on: boolean, separate = videoSeparate) {
  videoOn = on;
  videoSeparate = on && separate;
  const behind = on && !separate;
  root.classList.toggle("has-video", behind);
  document.documentElement.classList.toggle("has-video", behind);
  // the lyrics belong to the TV (its own window, TV above): not on this screen while the video plays there
  document.documentElement.classList.toggle("tv-lyrics", videoSeparate);
}

/** This page is the TV's lyrics window (label `desktop-tv`): only the animated lyrics, no controls, no video. */
const TV = (window as unknown as { __TAURI_INTERNALS__?: { metadata?: { currentWindow?: { label?: string } } } })
  .__TAURI_INTERNALS__?.metadata?.currentWindow?.label === "desktop-tv";

/** The video plays while the song plays and the page is seen; a seek or a resume lines it up again. */
function syncVideoPlay() {
  if (TV) return;
  syncVideoTimer();
  if (!videoOn) return;
  const paused = !(track?.status === "Playing" && pageSeen());
  const at = track ? musicPosition(track as MusicInfo) : 0;
  // a seek moves the song away from its own clock: the video follows at once
  const now = Date.now();
  const last = lastVideoAt;
  const expected = last ? last.pos + (last.playing ? now - last.when : 0) : at;
  const jumped = track != null && last != null && Math.abs(at - expected) > 1500;
  lastVideoAt = track ? { pos: at, when: now, playing: track.status === "Playing" } : null;
  if (jumped) syncVideoPosition();
  if (paused === videoPaused) return;
  videoPaused = paused;
  void Bridge.desktopVideoPause(paused).then(() => {
    if (!paused) syncVideoPosition();
  });
}

/** Where the song was at the last check, to tell a seek from time passing. */
let lastVideoAt: { pos: number; when: number; playing: boolean } | null = null;

function applyTrack(t: MusicTrack | null) {
  // a player with no title is idle: the hour's scene again
  if (!t || !t.title) {
    if (track) void syncVideo(null);
    track = null;
    trackKey = "";
    artUrl = "";
    artSrc = "";
    played = null;
    lyrics = null;
    showArt(null);
    paintScene();
    paintLyric();
    updatePanels();
    return;
  }
  const key = keyOf(t);
  const newSong = key !== trackKey;
  track = t;
  if (newSong) {
    trackKey = key;
    lyrics = null;
    // from the last read; the next one (once per song) may find it
    played = playedMatch(t.player, t.title, recents);
    void loadLyrics(key);
    void syncVideo(t);
  }
  if (newSong || t.artUrl !== artUrl) {
    artUrl = t.artUrl;
    // the old cover stays until the new one is there
    showWantedArt(key);
  }
  paintLyric();
  updatePanels();
}

/** Only ever lands on the song and the cover it was started for. */
async function loadArt(key: string, url: string, fetchArt: (url: string) => Promise<string>, retried = false) {
  const current = () => trackKey === key && artSrc === url;
  if (!url) {
    showArt(null);
    paintScene();
    updatePanels();
    return;
  }
  try {
    const data = await fetchArt(url);
    if (!current()) return;
    showArt(data);
    paintScene();
    updatePanels();
  } catch {
    if (!current()) return;
    // a cover that has only just been written may not be readable yet
    if (!retried) {
      window.setTimeout(() => void loadArt(key, url, fetchArt, true), 500);
      return;
    }
    showArt(null);
    paintScene();
    updatePanels();
  }
}

async function loadLyrics(key: string) {
  const t = track;
  if (!t || keyOf(t) !== key || t.lengthMs <= 0 || !musicOnline) return;
  try {
    const lines = await Bridge.musicLyrics(t.title, t.artists.join(", "), t.album, t.lengthMs);
    if (trackKey !== key) return;
    lyrics = lines && lines.length > 0 ? lines : null;
  } catch {
    // "fetch online" is off, or lrclib could not be reached: no line
    if (trackKey !== key) return;
    lyrics = null;
  }
  paintLyric();
}

function showArt(data: string | null) {
  artData = data;
  root.classList.toggle("has-art", !!data);
  if (data) artImg.src = cover.src = data;
}

/** Side of the shrunk cover, and the size of the baked scene (16:9) the browser enlarges to the screen. */
const ART_SMALL = 32;
const ART_W = 160;
const ART_H = 90;

/**
 * The scene's cover: shrunk to a few pixels, saturated by half again (the old CSS saturate(150%)),
 * enlarged 1.2x to cover the 16:9 scene as the CSS scale did, then box-blurred three times. Runs once
 * per cover on 14 400 pixels; the screen-sized result is the browser's smooth enlargement of it.
 */
function bakeArt(img: HTMLImageElement, out: HTMLCanvasElement) {
  const small = document.createElement("canvas");
  small.width = ART_SMALL;
  small.height = ART_SMALL;
  const sc = small.getContext("2d");
  if (!sc) return;
  sc.drawImage(img, 0, 0, ART_SMALL, ART_SMALL);
  out.width = ART_W;
  out.height = ART_H;
  const ctx = out.getContext("2d");
  if (!ctx) return;
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  const side = ART_W * 1.2;
  ctx.drawImage(small, (ART_W - side) / 2, (ART_H - side) / 2, side, side);
  const px = ctx.getImageData(0, 0, ART_W, ART_H);
  saturateAndBlur(px.data, ART_W, ART_H);
  ctx.putImageData(px, 0, 0);
}

function saturateAndBlur(d: Uint8ClampedArray, w: number, h: number) {
  for (let i = 0; i < d.length; i += 4) {
    const l = 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
    for (let c = 0; c < 3; c++) d[i + c] = l;
  }
  const tmp = new Float32Array(w * h * 3);
  for (let pass = 0; pass < 3; pass++) {
    boxBlur(d, tmp, w, h, 6, true);
    boxBlur(d, tmp, w, h, 6, false);
  }
}

/** One box-blur pass of radius `r` along rows (`horizontal`) or columns, edges clamped. */
function boxBlur(d: Uint8ClampedArray, tmp: Float32Array, w: number, h: number, r: number, horizontal: boolean) {
  const lines = horizontal ? h : w;
  const len = horizontal ? w : h;
  const at = (line: number, k: number) => (horizontal ? line * w + k : k * w + line) * 4;
  for (let line = 0; line < lines; line++) {
    for (let k = 0; k < len; k++) {
      let r0 = 0, g0 = 0, b0 = 0;
      for (let o = -r; o <= r; o++) {
        const i = at(line, Math.min(len - 1, Math.max(0, k + o)));
        r0 += d[i];
        g0 += d[i + 1];
        b0 += d[i + 2];
      }
      const n = 2 * r + 1;
      const t = (line * len + k) * 3;
      tmp[t] = r0 / n;
      tmp[t + 1] = g0 / n;
      tmp[t + 2] = b0 / n;
    }
    for (let k = 0; k < len; k++) {
      const i = at(line, k);
      const t = (line * len + k) * 3;
      d[i] = tmp[t];
      d[i + 1] = tmp[t + 1];
      d[i + 2] = tmp[t + 2];
    }
  }
}

// ── Scene, edge light and clock ───────────────────────────────────────────────

/** Black and white, like the wallpapers: the cover and the hour no longer tint the desktop. */
const MONO: SceneColors = {
  a: [58, 58, 58],
  b: [28, 28, 28],
  accent: "#f2f2f2",
  glow: "rgba(255, 255, 255, 0.28)",
  soft: "rgba(255, 255, 255, 0.07)",
  clock: [232, 232, 232],
  wash: null,
};
let colors: SceneColors = MONO;

function paintScene() {
  const now = new Date();
  colors = MONO;
  const s = root.style;
  s.setProperty("--accent", colors.accent);
  s.setProperty("--accent-glow", colors.glow);
  s.setProperty("--accent-soft", colors.soft);
  // the mockup's sky: dark at the top, a lit band two thirds down, dark at the foot
  s.setProperty("--scene-0", css(mix(colors.a, BLACK, 0.84)));
  s.setProperty("--scene-1", css(mix(colors.a, BLACK, 0.66)));
  s.setProperty("--scene-2", css(mix(colors.b, BLACK, 0.38)));
  s.setProperty("--scene-3", css(mix(colors.b, BLACK, 0.12)));
  s.setProperty("--scene-4", css(mix(colors.b, BLACK, 0.86)));
  wash.style.background = colors.wash ?? "transparent";
  paintClock(now);
}

function paintClock(now = new Date()) {
  miniClock.textContent = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
  const text = clockText(now);
  clock.draw(text, colors.clock, (window.devicePixelRatio || 1) * stageScale);
  clockCanvas.setAttribute("aria-label", text);
  date.textContent = dateText(now);
}

function dateText(d: Date): string {
  try {
    return new Intl.DateTimeFormat(language(), { weekday: "long", day: "numeric", month: "long" }).format(d);
  } catch {
    return d.toDateString();
  }
}

let minuteTimer: number | null = null;

/** Once a minute: the clock, the date and (with no music) the hour's colours. */
function armMinute() {
  if (minuteTimer != null) window.clearTimeout(minuteTimer);
  minuteTimer = null;
  if (document.hidden) return;
  minuteTimer = window.setTimeout(() => {
    minuteTimer = null;
    paintScene();
    armMinute();
  }, msToNextMinute(new Date()) + 50);
}

// ── The line being sung ───────────────────────────────────────────────────────

let lyricTimer: number | null = null;
let shownLine = "";

/** Shows the current line and wakes for the next one, while playing and seen. */
function paintLyric() {
  if (lyricTimer != null) window.clearTimeout(lyricTimer);
  lyricTimer = null;
  const t = track;
  const lines = lyrics;
  let text = "";
  let nextText = "";
  let lineMs = 4000;
  let timed: Timed | undefined;
  let at = 0;
  if (t && lines) {
    const pos = lyricPosition(t, musicPosition(t as MusicInfo), songLeadMs);
    const idx = lyricIndex(lines, pos);
    text = idx >= 0 ? lines[idx].text.trim() : "";
    const words = idx >= 0 ? lines[idx].words : undefined;
    if (words?.length) timed = { words, posMs: pos };
    at = idx >= 0 ? lines[idx].t : 0;
    const next = lines[idx + 1];
    nextText = next ? next.text.trim() : "";
    if (next) lineMs = next.t - Math.max(pos, idx >= 0 ? lines[idx].t : 0);
    if (t.status === "Playing" && !document.hidden && next) {
      lyricTimer = window.setTimeout(() => {
        lyricTimer = null;
        paintLyric();
      }, Math.max(30, next.t - pos + 30));
    }
  }
  if (text !== shownLine) {
    shownLine = text;
    if (text) lyric.textContent = text;
  }
  const full = root.classList.contains("immersive");
  const lyricsShown =
    lyricShown(text, lyricsOn, videoHasLyrics, full, lyricsPos) && !lyricOverWallpaper(hasWallpaper, t?.status);
  root.dataset.lyr = lyricPlace(lyricsPos, full, videoHasLyrics);
  lyric.classList.toggle("on", lyricsShown);
  kinetic.show(text, nextText, lineMs, timed, at);
  kinetic.setOn(lyricsShown);
  kinetic.setPlaying(t?.status === "Playing" && !document.hidden);
}

// ── Rest ──────────────────────────────────────────────────────────────────────

let hasWallpaper = false;
let movedAt = 0;
let restTimer: number | null = null;

/** Clears the desktop (mono.css `.resting`) or brings it back; wakes once when the pointer has been still. */
function syncRest() {
  if (restTimer != null) window.clearTimeout(restTimer);
  restTimer = null;
  const now = Date.now();
  const rest = resting(hasWallpaper, track?.status, movedAt, now) && !searchView?.root.contains(document.activeElement);
  root.classList.toggle("resting", rest);
  if (!rest && hasWallpaper && track?.status !== "Playing" && !document.hidden) {
    restTimer = window.setTimeout(syncRest, Math.max(500, movedAt + REST_AFTER_MS - now));
  }
}

function setWallpaper(on: boolean) {
  hasWallpaper = on && !TV;
  root.classList.toggle("has-wallpaper", on);
  document.documentElement.classList.toggle("has-wallpaper", on);
  syncRest();
  paintLyric();
}

// ── Gauge ─────────────────────────────────────────────────────────────────────

let sys: SysInfo | null = null;

function applySys(s: SysInfo | null) {
  sys = s;
  gauge.set(sys);
}

// ── Life cycle ────────────────────────────────────────────────────────────────

let progressTimer: number | null = null;

/** The progress bar moves twice a second while a song plays and the page is seen; else no timer. */
function syncProgress() {
  const want = progressTimerWanted(track?.status, document.hidden);
  if (want && progressTimer == null) {
    progressTimer = window.setInterval(() => barView?.tick(), 500);
  } else if (!want && progressTimer != null) {
    window.clearInterval(progressTimer);
    progressTimer = null;
  }
}

function wake() {
  syncProgress();
  syncVideoPlay();
  if (document.hidden) {
    if (minuteTimer != null) window.clearTimeout(minuteTimer);
    if (lyricTimer != null) window.clearTimeout(lyricTimer);
    minuteTimer = null;
    lyricTimer = null;
    return;
  }
  paintScene();
  paintLyric();
  armMinute();
  barView?.tick();
}

/** In the TV window everything but the animated lyrics goes: each ancestor of `kinetic` loses its other children. */
function onlyKinetic() {
  let n: HTMLElement = kinetic.root;
  while (n !== root && n.parentElement) {
    const p = n.parentElement;
    for (const c of Array.from(p.children)) if (c !== n) (c as HTMLElement).style.display = "none";
    n = p;
  }
}

async function main() {
  layout();
  paintScene();
  armMinute();
  wake();
  window.addEventListener("resize", () => {
    layout();
    paintClock();
  });
  document.addEventListener("visibilitychange", wake);
  const moved = () => {
    const wasResting = root.classList.contains("resting");
    movedAt = Date.now();
    if (wasResting || restTimer == null) syncRest();
  };
  window.addEventListener("pointermove", moved, { passive: true });
  window.addEventListener("keydown", moved);
  void onEvent<boolean>("desktop-has-wallpaper", setWallpaper);
  void Bridge.desktopHasWallpaper().then(setWallpaper);
  onLanguageChange(() => {
    gauge.set(sys);
    paintClock();
    relabelPanels();
  });
  // the clock's face is a system font: draw again once fonts are settled
  void document.fonts?.ready.then(() => {
    clock.invalidate();
    paintClock();
  });

  void onEvent("desktop-player-search", () => {
    searchView?.focusSearch();
  });

  // the video stream stopped on its own: the page's scene again, never a black window
  void onEvent("desktop-video-gone", () => {
    setVideo(false, false);
    setVideoLyrics(false, "");
    syncVideoTimer();
  });
  // read off the picture a few seconds in: this video draws the words itself
  // the TV's window learns from the other one whether the video draws the words itself
  void onEvent<boolean>("desktop-tv-drawn", (on) => {
    if (TV) setVideoLyrics(on, "");
  });
  void onEvent("desktop-video-lyrics", () => {
    if (TV) setVideoLyrics(true, "");
    if (!track) return;
    drawnLyricsFor = videoKey;
    if (!videoOn) return;
    pickedLyrics = true;
    setVideoLyrics(true, track.title);
  });
  // the dropped stream was resolved again and plays where the song is
  void onEvent("desktop-video-back", () => {
    if (!track) return;
    setVideo(true, videoSeparate);
    setVideoLyrics(pickedLyrics, track.title);
    videoPaused = null;
    syncVideoPlay();
    syncVideoPosition();
  });

  if (TV) {
    document.documentElement.classList.add("tv");
    root.classList.add("immersive");
    void Bridge.desktopVideoDrawn().then((on) => setVideoLyrics(on === true, ""));
  }
  const boot = await Bridge.boot();
  setLanguage(resolveLanguage(boot?.settings.language, systemLanguages()));
  musicOnline = !!boot?.settings.musicOnline;
  lyricsPos = lyricsPosOf(boot?.settings.desktopLyricsPos);
  // in the user's language from the start (the labels are relabelled on each change)
  buildPanels();
  updatePanels();
  motion.enter();
  if (TV) onlyKinetic();

  void onEvent<Settings>("settings-changed", (s) => {
    setLanguage(resolveLanguage(s.language, systemLanguages()));
    const wasOnline = musicOnline;
    musicOnline = !!s.musicOnline;
    lyricsPos = lyricsPosOf(s.desktopLyricsPos);
    paintLyric();
    if (!wasOnline && musicOnline && track && !lyrics) void loadLyrics(trackKey);
    if (wasOnline && !musicOnline) {
      lyrics = null;
      paintLyric();
    }
  });
  void onEvent<MusicTrack | null>("music", applyTrack);
  void Bridge.musicState().then(applyTrack);
  void onEvent<SysInfo>("sysstate", applySys);
  void Bridge.sysState().then((s) => s && applySys(s));
}

void main();
