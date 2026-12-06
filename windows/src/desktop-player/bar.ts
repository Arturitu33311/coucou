// Player bar at the bottom (#dp-bar).
// Shows media controls (prev/play/next), mini cover, track title & source,
// progress bar with time, and the lyrics button. The lyrics button shows or
// hides the line being sung (main.ts).

import { Bridge } from "../core/bridge";
import type { MusicInfo, MusicTrack } from "../core/state";
import { musicPosition } from "../island/music";
import { t } from "../i18n/i18n";
import { replay, songChanged, trackKey } from "./motion";

export interface PlayerBarView {
  root: HTMLElement;
  /** `source`: the friendly source name (main.ts `sourceLabel`); "" says nothing after the artist. */
  setTrack(track: MusicTrack | null, artData: string | null, source?: string): void;
  tick(): void;
  /** Whether the line being sung is shown (the lyrics button's state). */
  setLyrics(on: boolean): void;
  relabel(): void;
}

export function formatTime(ms: number): string {
  if (ms <= 0 || !Number.isFinite(ms)) return "0:00";
  const totalSec = Math.floor(ms / 1000);
  const m = Math.floor(totalSec / 60);
  const s = totalSec % 60;
  return `${m}:${s < 10 ? "0" : ""}${s}`;
}

/** The played part of the progress line as an SVG path in a 16-tall box: a wave of height `amp` (Mochy's
 *  "wavy" seek bar), straight when `amp` is 0. `phase` moves it along while the song plays. */
export function wavePath(width: number, amp: number, phase: number): string {
  if (width <= 0) return "";
  const y = (x: number) => (amp ? Number((8 + amp * Math.sin(x / 5 - phase)).toFixed(2)) : 8);
  if (!amp) return `M0 8 L${width} 8`;
  let path = `M0 ${y(0)}`;
  for (let x = 4; x < width; x += 4) path += ` L${x} ${y(x)}`;
  return `${path} L${width} ${y(width)}`;
}

/** The wave's height while playing, and how often it moves (WebKit paints it on the CPU: a small line, 15 a second). */
const WAVE_AMP = 3.2;
const WAVE_MS = 66;

export function buildPlayerBar(container: HTMLElement, onLyrics: () => void): PlayerBarView {
  container.className = "lg dp-player-bar";
  container.innerHTML = `
    <div class="dp-bar-controls">
      <button type="button" class="dp-bar-btn dp-btn-prev">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
          <path d="M19 5L9 12l10 7V5z"></path>
          <path d="M5 5v14"></path>
        </svg>
      </button>
      <button type="button" class="dp-bar-play-btn">
        <svg class="ic-play" width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
          <path d="M7 4l13 8-13 8z"></path>
        </svg>
        <svg class="ic-pause" width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
          <rect x="6" y="5" width="4" height="14" rx="1"></rect><rect x="14" y="5" width="4" height="14" rx="1"></rect>
        </svg>
      </button>
      <button type="button" class="dp-bar-btn dp-btn-next">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
          <path d="M5 5l10 7-10 7V5z"></path>
          <path d="M19 5v14"></path>
        </svg>
      </button>
    </div>
    <div class="cover dp-bar-cover"></div>
    <div class="dp-bar-middle">
      <div class="dp-bar-meta">
        <span class="dp-bar-title"></span>
        <span class="dp-bar-time">0:00 / 0:00</span>
      </div>
      <div class="dp-bar-track" role="progressbar" aria-valuenow="0" aria-valuemin="0" aria-valuemax="100">
        <svg class="dp-bar-wave" width="100%" height="16" aria-hidden="true">
          <line class="dp-bar-rest" x1="0" y1="8" x2="100%" y2="8"></line>
          <path class="dp-bar-played" d=""></path>
          <circle class="dp-bar-dot" cx="0" cy="8" r="4.5"></circle>
        </svg>
      </div>
      <span class="dp-bar-sub">Coucou</span>
    </div>
    <div class="dp-bar-actions">
      <button type="button" class="dp-bar-btn dp-btn-dj" aria-label="DJ Jinx" title="DJ Jinx">DJ</button>
      <button type="button" class="dp-bar-btn dp-btn-wallpaper">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <rect x="3" y="4" width="18" height="14" rx="2"></rect>
          <path d="M8 21h8M12 18v3"></path>
        </svg>
      </button>
      <button type="button" class="dp-bar-btn dp-btn-lyrics" aria-pressed="true">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
          <path d="M4 6h16M4 12h10M4 18h13"></path>
        </svg>
      </button>
    </div>
  `;

  // Jinx picks and talks; what is typed in the search box is what is asked of her
  const djBtn = container.querySelector<HTMLButtonElement>(".dp-btn-dj")!;
  djBtn.addEventListener("click", async () => {
    if (djBtn.disabled) return;
    djBtn.disabled = true;
    djBtn.textContent = "…";
    const asked = document.querySelector<HTMLInputElement>("#dp-search-input")?.value.trim() ?? "";
    const done = await Bridge.playerJinxDj(asked);
    djBtn.disabled = false;
    djBtn.textContent = done.ok ? "DJ" : "DJ !";
    djBtn.title = done.ok ? "DJ Jinx" : `DJ Jinx: ${done.error.message}`;
  });
  const prevBtn = container.querySelector<HTMLButtonElement>(".dp-btn-prev")!;
  const playBtn = container.querySelector<HTMLButtonElement>(".dp-bar-play-btn")!;
  const nextBtn = container.querySelector<HTMLButtonElement>(".dp-btn-next")!;
  const lyricsBtn = container.querySelector<HTMLButtonElement>(".dp-btn-lyrics")!;
  const wallpaperBtn = container.querySelector<HTMLButtonElement>(".dp-btn-wallpaper")!;
  const coverEl = container.querySelector<HTMLElement>(".dp-bar-cover")!;
  const titleEl = container.querySelector<HTMLElement>(".dp-bar-title")!;
  const timeEl = container.querySelector<HTMLElement>(".dp-bar-time")!;
  const playedEl = container.querySelector<SVGPathElement>(".dp-bar-played")!;
  const restEl = container.querySelector<SVGLineElement>(".dp-bar-rest")!;
  const dotEl = container.querySelector<SVGCircleElement>(".dp-bar-dot")!;
  const trackEl = container.querySelector<HTMLElement>(".dp-bar-track")!;
  const subEl = container.querySelector<HTMLElement>(".dp-bar-sub")!;

  let currentTrack: MusicTrack | null = null;
  let currentArt: string | null = null;
  let currentSource: string | undefined;
  let shownKey = "";

  prevBtn.addEventListener("click", () => void Bridge.musicControl("previous"));
  playBtn.addEventListener("click", () => void Bridge.musicControl("playpause"));
  nextBtn.addEventListener("click", () => void Bridge.musicControl("next"));
  lyricsBtn.addEventListener("click", () => onLyrics());
  // the video's frame on screen as the desktop background; with no video Rust logs why and nothing changes
  wallpaperBtn.addEventListener("click", () => {
    void Bridge.desktopWallpaperFromFrame().then((r) => {
      if (!r?.ok) void Bridge.log(`desktop player: wallpaper from the video: ${r?.reason ?? "no answer"}`);
    });
  });

  trackEl.addEventListener("click", (e) => {
    if (!currentTrack || currentTrack.lengthMs <= 0) return;
    const rect = trackEl.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const seekMs = Math.round(ratio * currentTrack.lengthMs);
    void Bridge.musicControl("seek", seekMs);
  });

  let ratio = 0;
  let phase = 0;
  let waveTimer: number | null = null;

  function drawWave(next: number) {
    ratio = next;
    const x = Math.round(trackEl.clientWidth * ratio);
    playedEl.setAttribute("d", wavePath(x, currentTrack?.status === "Playing" ? WAVE_AMP : 0, phase));
    restEl.setAttribute("x1", String(x));
    dotEl.setAttribute("cx", String(x));
  }

  /** The wave moves only while a song plays and the page is seen; else no timer. */
  function syncWave() {
    const want = currentTrack?.status === "Playing" && !document.hidden && trackEl.clientWidth > 0
      && !window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (want && waveTimer == null) {
      waveTimer = window.setInterval(() => {
        if (document.hidden || currentTrack?.status !== "Playing") return syncWave();
        phase += 0.45;
        drawWave(ratio);
      }, WAVE_MS);
    } else if (!want && waveTimer != null) {
      window.clearInterval(waveTimer);
      waveTimer = null;
    }
  }

  function updateProgress() {
    if (!currentTrack || currentTrack.lengthMs <= 0) {
      timeEl.textContent = "0:00 / 0:00";
      drawWave(0);
      syncWave();
      return;
    }
    const pos = musicPosition(currentTrack as MusicInfo);
    const len = currentTrack.lengthMs;
    const pct = Math.max(0, Math.min(100, (pos / len) * 100));
    timeEl.textContent = `${formatTime(pos)} / ${formatTime(len)}`;
    drawWave(pct / 100);
    syncWave();
    trackEl.setAttribute("aria-valuenow", String(Math.round(pct)));
  }

  function setTrack(tInfo: MusicTrack | null, artData: string | null, source?: string) {
    currentTrack = tInfo;
    currentArt = artData;
    currentSource = source;

    const isPlaying = tInfo?.status === "Playing";
    playBtn.setAttribute("aria-label", isPlaying ? t("Pause") : t("Play"));
    // both icons stay in the button: the state class cross-fades and turns them (desktop.css)
    playBtn.classList.toggle("playing", isPlaying);

    if (tInfo && tInfo.title) {
      titleEl.textContent = tInfo.title;
      titleEl.title = tInfo.title;
      const artist = tInfo.artists.join(", ") || t("Artist");
      const name = source ?? tInfo.player;
      const src = name ? `${artist} · ${name}` : artist;
      subEl.textContent = src;
      subEl.title = src;
    } else {
      titleEl.textContent = t("Nothing is playing");
      titleEl.title = "";
      subEl.textContent = "Coucou";
      subEl.title = "";
    }

    if (currentArt) {
      coverEl.style.background = `url('${currentArt}') center/cover`;
    } else {
      coverEl.style.background = "linear-gradient(135deg, rgba(255,255,255,0.15), rgba(255,255,255,0.05))";
    }

    // a new song: the title, the artist line and the cover fade in (once; never on the first song)
    const key = trackKey(tInfo);
    if (songChanged(shownKey, key)) {
      replay(titleEl, "dp-swap");
      replay(subEl, "dp-swap");
      replay(coverEl, "dp-swap");
    }
    shownKey = key;

    updateProgress();
  }

  function relabel() {
    prevBtn.setAttribute("aria-label", t("Previous"));
    nextBtn.setAttribute("aria-label", t("Next"));
    lyricsBtn.setAttribute("aria-label", t("Lyrics"));
    lyricsBtn.title = t("Lyrics");
    wallpaperBtn.setAttribute("aria-label", t("Video frame as wallpaper"));
    wallpaperBtn.title = t("Video frame as wallpaper");
    setTrack(currentTrack, currentArt, currentSource);
  }
  relabel();

  return {
    root: container,
    setTrack,
    tick: updateProgress,
    setLyrics(on: boolean) {
      lyricsBtn.setAttribute("aria-pressed", String(on));
      lyricsBtn.classList.toggle("off", !on);
    },
    relabel,
  };
}
