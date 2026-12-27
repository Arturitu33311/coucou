// The desktop page's small rules, kept apart from the page (main.ts builds the
// DOM at load) so tests/desktop-player.test.mjs can check them.

import type { PlayerItem, PlayerSourceName } from "../core/player";

/** A source's name as the player shows it. */
export function sourceName(source: PlayerSourceName): string {
  return source === "spotify" ? "Spotify" : "YT Music";
}

function sameTitle(a: string, b: string): boolean {
  return a.trim().toLowerCase() === b.trim().toLowerCase();
}

/** The MPRIS bus name's first part, lower case ("spotifyd.instance42" → "spotifyd"). */
function busOf(player: string): string {
  return player.trim().toLowerCase().split(".")[0];
}

/** The source a known MPRIS player plays from: Spotify's app or spotifyd, and mpv (YT Music). */
export function playerSource(player: string): PlayerSourceName | null {
  const bus = busOf(player);
  if (bus === "spotify" || bus === "spotifyd") return "spotify";
  if (bus === "mpv") return "ytmusic";
  return null;
}

/**
 * The song the player itself started, when it is the one playing: the newest
 * track in the history (`player_recents`, newest first) with the same title and
 * a source that fits the player (mpv ↔ YT Music, Spotify ↔ Spotify), so a song
 * played on the other service before never lends its cover. Its cover and its
 * source stand in for what MPRIS lacks (mpv has neither).
 */
export function playedMatch(player: string, title: string | null | undefined, recents: PlayerItem[]): PlayerItem | null {
  const source = playerSource(player);
  if (!source || !title || !title.trim()) return null;
  return recents.find((r) => r.kind === "track" && r.source === source && sameTitle(r.title, title)) ?? null;
}

/**
 * The source shown beside the artist. Spotify's app or spotifyd → "Spotify";
 * mpv → "YT Music" when it plays a song the player started (`match`) or the
 * player's last play was on YT Music (that mpv is the player's own); anything
 * else as MPRIS names it ("" → "Coucou").
 */
export function sourceLabel(player: string, match: PlayerItem | null, recents: PlayerItem[]): string {
  const bus = busOf(player);
  if (bus === "spotify" || bus === "spotifyd") return "Spotify";
  if (bus === "mpv") {
    if (match) return sourceName(match.source);
    const last = recents.find((r) => r.kind === "track" || r.kind === "album");
    if (last?.source === "ytmusic") return "YT Music";
  }
  return player || "Coucou";
}

/**
 * Whether the history should be read once more for this song: the player may
 * write its entry only after the song started (mpv's settle), so the first read
 * can miss it. Once per song, only for a song with no cover of its own (mpv's)
 * that is not matched yet: a Spotify song from its app never asks again.
 */
export function rereadWanted(match: PlayerItem | null, alreadyRetried: boolean, missingArt: boolean): boolean {
  return missingArt && !match && !alreadyRetried;
}

/** The progress bar's timer runs only while a song plays and the page is seen. */
export function progressTimerWanted(status: string | null | undefined, hidden: boolean): boolean {
  return status === "Playing" && !hidden;
}

export type LyricsPos = "auto" | "top" | "bottom" | "off";

/** The setting as one of its values (anything else = auto). */
export function lyricsPosOf(v: unknown): LyricsPos {
  return v === "top" || v === "bottom" || v === "off" ? v : "auto";
}

/** The line being sung shows when there is one and the lyrics button is on. A video that already carries the
 *  lyrics (a lyric video, burned-in karaoke, a subtitle track, words animated into the picture) takes ours away,
 *  windowed or full screen; `off` always hides them, `top` shows them anyway. */
export function lyricShown(text: string, enabled: boolean, videoHasLyrics = false, _immersive = false, pos: LyricsPos = "auto"): boolean {
  if (!enabled || text === "" || pos === "off") return false;
  if (videoHasLyrics && pos !== "top") return false;
  return true;
}

/** No line over a rotation wallpaper with nothing playing: the line a paused song stopped on would stay there. */
export function lyricOverWallpaper(hasWallpaper: boolean, status: string | undefined): boolean {
  return hasWallpaper && status !== "Playing";
}

/** Where the line sits: "top" / "bottom" when forced; in a window over a video that carries its own lyrics it
 *  drops to the bottom edge (out of the way of the burned-in ones); otherwise the page's own place (""). */
export function lyricPlace(pos: LyricsPos, immersive: boolean, videoHasLyrics: boolean): "" | "top" | "bottom" {
  if (pos === "top" || pos === "bottom") return pos;
  return !immersive && videoHasLyrics ? "bottom" : "";
}

/**
 * The recents and the cover flow are read once per song, not on every `music`
 * event (play state, seek) or cover load: `changed` says whether `key` is a new
 * song ("" = nothing playing). The first call always is.
 */
export class SongLists {
  private key: string | null = null;
  changed(key: string): boolean {
    if (key === this.key) return false;
    this.key = key;
    return true;
  }
}

/** The song's video: being looked for, on screen, or there is none. */
export type VideoState = "pending" | "shown" | "none";

/** The animated cover stands in for the video: when the song has none, or the user switched videos off.
 *  Not while one is still being looked for, and never without a cover to animate. */
export function coverAnimShown(hasSong: boolean, hasArt: boolean, video: VideoState, videoEnabled: boolean): boolean {
  return hasSong && hasArt && (!videoEnabled || video === "none");
}

/** It moves (a timer runs) only while it is on screen, the song plays and the user did not ask for less motion. */
export function coverAnimMoving(shown: boolean, playing: boolean, hidden: boolean, reducedMotion: boolean): boolean {
  return shown && playing && !hidden && !reducedMotion;
}

/** The bar's "next" belongs to DJ mode when it has a queued song and it is its mpv that plays. */
export function nextIsDj(enabled: boolean, queued: number, player: string): boolean {
  return enabled && queued > 0 && playerSource(player) === "ytmusic";
}

/** The song a background video is asked for: its title and artists only, so a player switch or a length
 *  that arrives late does not ask (and restart) the same video again. "" = no song. */
export function videoKeyOf(t: { title: string; artists: string[] } | null): string {
  return t && t.title.trim() ? [t.title.trim().toLowerCase(), t.artists.join(",").toLowerCase()].join("\u001f") : "";
}

/** How long the pointer must be still before the resting desktop clears again. */
export const REST_AFTER_MS = 6000;

/** The desktop rests (only the clock and one thin line stay) while a rotation wallpaper is up, nothing plays
 *  and the pointer has been still. */
export function resting(hasWallpaper: boolean, status: string | undefined, movedAt: number, now: number): boolean {
  return hasWallpaper && status !== "Playing" && now - movedAt >= REST_AFTER_MS;
}

/** Where the lyrics are in the song. The phone's position reaches this computer late, so its song runs
 *  `leadMs` ahead of what it is told, the same lead its video has. */
export function lyricPosition(t: { player: string; status: string }, posMs: number, leadMs: number): number {
  return t.status === "Playing" && t.player.startsWith("coucou.phone") ? Math.max(0, posMs + leadMs) : posMs;
}
