# Jinx DJ and a Mochy-like player on both devices — design

Status: proposed (second version, phone first), not yet approved. Nothing built.

## Intent
Mochy (Android) already has what the owner values: no ads, spatial and other audio effects, deep customization
(a liquid-glass module). It lacks a DJ. Add a DJ in Jinx's voice there first, then make the desktop player
(Coucou) work almost like Mochy and join the two. No dependency on Spotify.

## Goals
- A DJ that picks music from taste, hour and activity, takes free-text requests, and introduces each block.
- The owner's existing likes, history and modules are there from the first day.
- Later the same library, DJ and session on the desktop.

## Non-goals (first stage)
Desktop changes, voice requests, jingles, anyone other than the owner.

## Anti-goals
- Losing anything from the installed Mochy.
- Ads, Spotify, API keys inside the apps, a DJ that talks too much, music stopping because the DJ failed.
- Window titles, messages or class content leaving a device.

## Approaches
| | How | For | Against |
|---|---|---|---|
| **A (picked)** | Small DJ service on the server; apps search and play | One brain, keys on the server, reused by the desktop | No DJ without the server |
| B | Each app calls model and voice itself | No server | Written twice, keys on the phone |

Order: **phone first (picked)** because Mochy only lacks the DJ and holds the likes. Desktop first was rejected:
it would have to rebuild library and effects before the DJ knew anything about the listener.

## Stages
### 1. Mochy fork installed with the owner's data
- Owner exports a backup from the installed Mochy 8.5.1 (not updated meanwhile) and restores it in the fork.
  A backup carries the database, settings, module preferences and the files folder.
- The fork installs next to the original under its own application id, as an optimized build (a debug build would
  make the glass effects sluggish), with the upstream self-updater off.
- Check on the device: likes, playlists, history, liquid-glass module, audio effects. Account logins may need redoing.

### 2. Jinx DJ in Mochy
**Server `jinx/dj/`** (Python standard library, own user unit, bearer token, private network only):
`POST /block` `{hour, weekday, activity, request?, taste, recent, skipped}` →
`{intro_text, audio_url, tracks:[{title, artist}]}`; `GET /audio/<hash>`.
- A small model via OpenRouter with Jinx's DJ persona returns strict JSON: 6–8 candidates and a 1–2 sentence intro
  (about 200 characters) that names at most the first song or the vibe.
- Voice: ElevenLabs `eleven_v4_turbo`, Jinx voice. Daily cap 6,000 characters; over it, blocks come without audio.
- Stores the last taste summary and the DJ's plays, skips and requests, so the desktop can share them later.

**App:** a DJ button and a request field.
- A `DjQueue` implementing the existing `playback/queues/Queue`: each page is the next block.
- Candidates are matched with the app's YouTube Music search; non-matches are dropped; 4–5 are queued; under 3,
  fill with the first match's radio.
- Taste summary built on the phone from top artists, a sample of likes and `listening_signals`;
  `not_recommended` is always respected. A skip within 30 s counts against.
- The intro plays on a second player when the block starts, with the music lowered, then restored. Calls and
  other audio-focus changes cancel the intro.
- Activity is one word: `class`, `study`, `code`, `game`, `free`; on the phone, `class` when the class calendar
  says so, otherwise `free` unless the request says more.
- Server unreachable: keep playing the song radio, show one line, retry at the next block.

### 3. Desktop player like Mochy (Coucou) — own design before building
No ads (mpv playback of YouTube Music, as today), Spotify removed, library/likes/playlists/queue/search,
audio effects and spatial sound over mpv (will not sound identical), a liquid-glass look redone for the desktop
(Android modules do not run there; the current player already has a rendering performance problem).

### 4. Join them — own design before building
Shared likes, playlists, history and DJ; see and control one from the other. The fork's unfinished commit already
holds untested session-sharing code (`pc-sync/`, `link/pcsession/`).

## Tests
Server: JSON contract, malformed model output, cost cap. App: matching, radio fallback, queue paging, request
replaces what follows, volume restored even if the voice fails. On device: one real listening session.

## Left to the builder
Model and prompt wording, matching thresholds, duck level and fades, UI placement, how the service is published
on the private network.
