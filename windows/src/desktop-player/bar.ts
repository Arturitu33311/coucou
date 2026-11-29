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
        <div class="dp-bar-fill" style="transform: scaleX(0);"></div>
      </div>
      <span class="dp-bar-sub">Coucou</span>
    </div>
    <div class="dp-bar-actions">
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

  const prevBtn = container.querySelector<HTMLButtonElement>(".dp-btn-prev")!;
  const playBtn = container.querySelector<HTMLButtonElement>(".dp-bar-play-btn")!;
  const nextBtn = container.querySelector<HTMLButtonElement>(".dp-btn-next")!;
  const lyricsBtn = container.querySelector<HTMLButtonElement>(".dp-btn-lyrics")!;
  const wallpaperBtn = container.querySelector<HTMLButtonElement>(".dp-btn-wallpaper")!;
  const coverEl = container.querySelector<HTMLElement>(".dp-bar-cover")!;
  const titleEl = container.querySelector<HTMLElement>(".dp-bar-title")!;
  const timeEl = container.querySelector<HTMLElement>(".dp-bar-time")!;
  const fillEl = container.querySelector<HTMLElement>(".dp-bar-fill")!;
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

  function updateProgress() {
    if (!currentTrack || currentTrack.lengthMs <= 0) {
      timeEl.textContent = "0:00 / 0:00";
      fillEl.style.transform = "scaleX(0)";
      return;
    }
    const pos = musicPosition(currentTrack as MusicInfo);
    const len = currentTrack.lengthMs;
    const pct = Math.max(0, Math.min(100, (pos / len) * 100));
    timeEl.textContent = `${formatTime(pos)} / ${formatTime(len)}`;
    // transform, not width: a small element's transform costs no layout
    fillEl.style.transform = `scaleX(${(pct / 100).toFixed(4)})`;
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
