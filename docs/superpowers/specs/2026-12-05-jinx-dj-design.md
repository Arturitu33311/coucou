# Jinx DJ — design

Status: proposed, not yet approved. Nothing built.

## Intent
A DJ in Jinx's voice that picks music from the listener's taste, the time of day and what they are doing,
takes free-text requests (a style, a mood, anything) and announces each block before it plays.

## Goals
- One button starts the DJ; a text field redirects it at any moment.
- Blocks of about 4–5 songs, each introduced in one or two spoken sentences (about 200 characters).
- The same DJ and the same taste memory for the desktop and, later, the phone.
- Music never stops because the DJ failed.

## Non-goals (first version)
Spotify playback, voice requests, beat-matched mixing, the phone app, anyone other than the owner.

## Anti-goals
- The DJ talks too much or repeats the same phrases.
- Window titles, file names, messages or class content leave the device.
- API keys inside the apps.

## Constraints
- ElevenLabs Creator plan, shared with Jinx's other voice uses. Voice model: `eleven_v4_turbo`, Jinx voice.
- Desktop playback is YouTube Music through mpv (`player/mpv.rs`, `player/ytmusic.py`).
- The server is reachable only over the private network.

## Approaches
| | How | For | Against |
|---|---|---|---|
| **A (picked)** | A small DJ service on the server; apps only search and play | One brain and memory, keys stay on the server, written once | No DJ without the server |
| B | Each app calls the model and the voice itself | No server needed | Written twice, keys on the phone, split memory |
| C | Brain in the desktop app, phone as client | Reuses Rust code | Phone has no DJ when the computer is off |

## Design
### Server: `jinx/dj/` (Python, standard library, own user unit, loopback, bearer token)
`POST /block` with `{hour, weekday, activity, request?, recent: [...], skipped: [...]}` returns
`{intro_text, audio_url, tracks: [{title, artist}]}`. `GET /audio/<hash>` returns the MP3.

- A language model (small, OpenRouter, configurable) gets Jinx's DJ persona, the context, the active request and a
  taste summary, and answers with strict JSON: 6–8 candidate songs and the intro.
- The intro names at most the first song or the general vibe, so a dropped candidate never makes it wrong.
- Taste memory: a local SQLite file of plays, skips and requests. A skip within 30 s counts against; a full play for.
  It starts from the desktop's recent history.
- Activity is one word: `class`, `study`, `code`, `game`, `free`.
- Cost guard: a configurable daily character cap (default 6,000). Over it, blocks come without audio.

### Desktop (Coucou)
- The existing DJ button starts Jinx's DJ. Spotify's DJ stays available as a second entry.
- Candidates are searched with `ytmusicapi`; ones that do not match title and artist are dropped; the first 4–5 are
  queued. If fewer than 3 match, the rest comes from YouTube Music's radio on the first match.
- Activity: pomodoro running or class in progress, else a running game, else an agent session, else `free`.
- Voice: when the block's first song starts, a second mpv plays the intro while the music is lowered, then restored.
- The next block is requested while the current block's last-but-one song plays, so there is no gap.
- A request typed in the player replaces the queued songs after the current one and stays active until changed.

### Failures
No server, model or voice: keep playing YouTube Music radio, show one line saying the DJ is off, retry next block.

## Phases
1. Server service with tests (model and voice faked).
2. Coucou: blocks, queue, intro with ducking, request field, skips.
3. Listening trial; tune persona, block length, talk frequency.
4. Mochy on the phone, importing its history and likes into the same memory.
5. Later: voice requests, Spotify, jingles made once with ElevenLabs Music/SFX.

## Tests
Server: JSON contract, malformed model output, cost cap, taste updates. Desktop: matching, fallback to radio,
queue replacement on request, volume restored after the intro even if the voice process fails.

## Left to the builder
Model choice and prompt wording, matching thresholds, duck level and fades, UI details within the current player style.
