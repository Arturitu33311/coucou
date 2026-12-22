# The desktop player's video resolver: one long-lived process (`python3 -I -c <this>`), one JSON line per request
# on stdin and one per answer on stdout, so yt-dlp and ytmusicapi are imported once and every answer is cached.
#
#   → {"id": 7, "title": "Houdini", "artists": ["Dua Lipa"], "length": 186}
#   ← {"id": 7, "video": {"id": "suAR1PYFNYA", "url": "https://…", "offset": 0.0, "measured": false, "lyrics": false},
#      "reason": "ok"}   (or "video": null with "reason": "sin_resultados" | "sin_candidatos", or "error": "red: …")
#   → {"id": 8, "op": "refine", "title": …, "artists": […], "length": 186, "video": "suAR1PYFNYA"}
#   ← {"id": 8, "offset": 2.74}   (a "measured": false pick's real offset, null when it does not line up)
#
# "video" is the song's best-scored video (the artist's / VEVO's official one first; lyric, audio, cover and
# visualizer cuts only as a last resort, flagged "lyrics" when the title or channel says lyric; never a live or
# remix cut) and the direct URL of its ≤720p
# picture stream, which mpv plays without running yt-dlp again. `offset` is where the song starts inside the
# video, in seconds: 0 for a video as long as the song; for a longer one (an intro of its own) it is measured by
# lining up the two audio tracks, and a video that does not line up is not used.
import array, json, math, operator, os, re, socket, subprocess, sys, threading, time, unicodedata
import urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

_getaddrinfo = socket.getaddrinfo
socket.getaddrinfo = lambda *a, **k: sorted(_getaddrinfo(*a, **k), key=lambda i: i[0] != socket.AF_INET)

HOME = os.path.expanduser("~")
YTDLP_ZIP = os.path.join(HOME, ".local/bin/yt-dlp")
YTDLP_CONF = os.path.join(HOME, ".config/coucou/yt-dlp.conf")
CACHE_FILE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(HOME, ".cache"), "coucou", "videos.json")
ASK_GAP_S = 1.0  # seconds between two yt-dlp requests to YouTube
VIDEO_FORMAT = "bestvideo[height<=?720][vcodec^=avc1]/bestvideo[height<=?720]/best[height<=?720]"

# Words that mark another cut of the song: live takes, remixes... (excluded). A word in the song's own title (a
# "Remix" the user plays) does not count.
NOT_THE_VIDEO = [
    "karaoke", "live", "en vivo", "en directo", "tour", "concert", "concierto", "acapella", "a cappella", "8d",
    "slowed", "reverb", "sped up", "nightcore", "extended", "loop", "hour", "instrumental", "tutorial", "reaction",
    "mashup", "remix", "version", "mix", "edit", "fanmade", "amv", "clean", "bass boosted", "parody", "parodia",
    "teaser", "trailer", "behind the scenes", "performance", "session",
    # fans' recreations and gameplay are not the video
    "roblox", "minecraft", "fortnite", "gta", "sims", "gameplay", "recreation", "recreacion", "recreate", "recreated",
    "fan", "fans", "fan made", "animation", "animated", "dance", "dance cover", "tiktok", "shorts", "short", "edit audio",
]
# A lyric video already carries the words on screen (the page then hides its own lyrics): the channel's real video
# is preferred, a lyric one stands in when it is all there is.
LYRIC_WORDS = ["lyric", "lyrics", "letra", "letras", "con letra", "traducida", "subtitulado", "karaoke", "karaokecentral", "sing along",
              "instrumental con letra", "letra oficial", "sub espanol"]
# These say "the words are on the picture" even when the song's own title carries them (a played "X (Karaoke)"), and
# in the channel's NAME as a substring ("KaraokeCentral", "SingKing Karaoke", "LyricsHD").
BURNED_WORDS = ["karaoke", "sing along", "instrumental con letra"]
BURNED_CHANNEL = ("karaoke", "lyrics")
# Names of the official upload itself, not of another cut.
OFFICIAL_EDITS = ["radio edit", "official version", "version oficial"]
OFFICIAL = "MUSIC_VIDEO_TYPE_OMV"
# Audio-only stills, covers and visualizers: also last resort.
WEAK_WORDS = ["audio", "cover", "visualizer", "visualiser"]
PICKS_VERSION = "v7|"  # cache key prefix: a change of the scoring drops what older versions remembered
SAME_LENGTH_S = 5      # this close to the song's length: same timeline, offset 0
MAX_INTRO_S = 120      # a longer official video is lined up by its audio, up to this much extra
MIN_CORR = 0.40        # the alignment's band correlation must reach this (true pairs 0.59-0.99, other songs <= 0.25)
MIN_MARGIN = 0.18      # ... and beat the best start a second or more away by this much (true >= 0.25, others <= 0.14)
URL_MARGIN_S = 600     # a stream URL this close to its expiry is resolved again
AHEAD_SLACK_S = 4  # a song warmed ahead still counts when the player reads its length this much off

# ── matching ──────────────────────────────────────────────────────────────────


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def has_words(words, text):
    return bool(words) and re.search(r"(^| )" + re.escape(words) + r"( |$)", text) is not None


def views(r):
    """YouTube Music's view count ("13M", "15K", "3.4K", "1.2B"), 0 when missing."""
    m = re.match(r"([\d.,]+)\s*([KMB]?)", str(r.get("views") or "").strip(), re.I)
    if not m:
        return 0
    try:
        n = float(m.group(1).replace(",", ""))
    except ValueError:
        return 0
    return int(n * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[m.group(2).upper()])


def split_artists(artists):
    """Each artist on its own, then any joined text as it came. A song mirrored from the phone brings them all in
    one ("Tito Double P, Peso Pluma"), which matches no channel."""
    parts, whole = [], []
    for a in artists or []:
        pieces = [x.strip() for x in re.split(r"[,;]", a or "") if x.strip()]
        parts += pieces
        if len(pieces) > 1:
            whole.append(a.strip())
    return list(dict.fromkeys(parts + whole))


def artist_hit(r, wanted, loose=False):
    """The result's channel is one of the song's artists (or the artist's VEVO channel: "FuerzaRegidaVEVO")."""
    for a in r.get("artists") or []:
        ch = norm(a.get("name"))
        chs = ch.replace(" ", "")
        for w in wanted:
            if ch == w or (len(w) > 2 and w.replace(" ", "") in chs) or (loose and has_words(w, norm(r.get("title")))):
                return True
    return False


def is_lyric(r, own=""):
    """The title or the channel says it is a lyric video (the words are on the picture). Burned-in subtitles
    without that word cannot be told from the metadata."""
    chans = " ".join(norm(a.get("name")) for a in r.get("artists") or [])
    text = norm(r.get("title")) + " | " + chans
    if any(w in chans.replace(" ", "") for w in BURNED_CHANNEL) or any(has_words(w, text.replace("|", " ")) for w in BURNED_WORDS):
        return True
    return any(has_words(w, text.replace("|", " ")) and not has_words(w, own) for w in LYRIC_WORDS)


def score(r, extra, own, wanted):
    """Higher is better: the artist's own channel (or VEVO) and its official video type, how much it is watched,
    a length that fits the song; lyric / audio / cover / visualizer cuts are penalised, not dropped."""
    rt = norm(r.get("title"))
    chans = " ".join(norm(a.get("name")) for a in r.get("artists") or [])
    sc = min(math.log10(views(r) + 1), 9.0)
    sc += 6.0 if artist_hit(r, wanted) else 0.0
    sc += 3.0 if "vevo" in chans.replace(" ", "") else 0.0
    sc += 4.0 if r.get("videoType") == "MUSIC_VIDEO_TYPE_OMV" else 0.0
    sc += 3.0 if abs(extra) <= SAME_LENGTH_S else 0.0
    sc -= 5.0 if is_lyric(r, own) else 0.0
    # the artist's own "Official Visualizer" is a filmed piece, not a still: barely penalised, so how much it is
    # watched decides between it and another official upload
    if r.get("videoType") == OFFICIAL and has_words("official visualizer", rt):
        sc -= 1.0
    else:
        sc -= 8.0 if any(has_words(w, rt) and not has_words(w, own) for w in WEAK_WORDS) else 0.0
    return sc


def candidates(results, title, artists, length_s, loose=False):
    """Videos of the song, best first (see `score`), each with its extra length (s). `loose` (the second try):
    any video type, a wider length range, the artist in the title is enough."""
    bare = norm(re.sub(r"\(.*?\)|\[.*?\]| - .*$", "", title or "")) or norm(title)
    own = norm(title)
    wanted = {norm(a) for a in artists if norm(a)}
    short, long_ = (-3 * SAME_LENGTH_S, 2 * MAX_INTRO_S) if loose else (-SAME_LENGTH_S, MAX_INTRO_S)
    out = []
    for r in results:
        rt = norm(r.get("title"))
        if not r.get("videoId") or not has_words(bare, rt):
            continue
        if not loose and r.get("videoType") not in ("MUSIC_VIDEO_TYPE_OMV", "MUSIC_VIDEO_TYPE_UGC"):
            continue
        official = r.get("videoType") == OFFICIAL
        cut = rt
        for phrase in OFFICIAL_EDITS if official else []:
            cut = cut.replace(phrase, "")
        chan = norm(" ".join(a.get("name") or "" for a in r.get("artists") or []))
        if any((has_words(w, cut) or has_words(w, chan)) and not has_words(w, own) for w in NOT_THE_VIDEO):
            continue
        # someone else's upload (fanmade, "letra" channels) never stands in: only the artist named in an
        # official video's title counts on the loose pass
        if not artist_hit(r, wanted, loose and r.get("videoType") != "MUSIC_VIDEO_TYPE_UGC"):
            continue
        d = r.get("duration_seconds") or 0
        extra = d - length_s if (length_s and d) else 0
        if length_s and (not d or extra < short or extra > long_):
            continue
        out.append((score(r, extra, own, wanted), extra, r))
    if any(r.get("videoType") == OFFICIAL for _, _, r in out):
        out = [c for c in out if c[2].get("videoType") == OFFICIAL]
    out.sort(key=lambda c: -c[0])
    return [(extra, r) for _, extra, r in out]


def clean_query(title, artists):
    """The search without the title's suffixes ("(Official Video)", "- Remastered", "feat. ...") and the artist's first name."""
    t = re.sub(r"\(.*?\)|\[.*?\]| - .*$", "", title or "")
    t = re.sub(r"\b(feat|ft|featuring)\b\.?.*$", "", t, flags=re.I)
    t = re.sub(r"\b(official|music|video|audio|lyrics?|letra|oficial)\b", " ", t, flags=re.I)
    return " ".join(((artists[0] if artists else "") + " " + t).split())


# ── audio alignment ───────────────────────────────────────────────────────────
#
# Two recordings of one song (the music-video audio and the song's own audio) are lined up on their loudness
# contour in a few frequency bands: ffmpeg splits the audio into BANDS and hands back one s16 channel per band,
# each band's log energy is taken every 10 ms and its slow trend (a 2 s moving average) removed. The two feature
# sets are compared with a Pearson correlation per band, averaged over the bands: coarse at 20 frames/s over every
# possible start, then the best few candidates at 100 frames/s. The correlation of the winner is the confidence
# (0.9-1.0 for the same master, 0.6-0.7 for a remixed cut, ≤0.25 for another song), and the winner must also stand
# clear of the best candidate a second or more away (repetitive music correlates with itself).

RATE, HOP = 8000, 80  # decoded audio at 8 kHz; one feature frame every 10 ms
FPS = RATE // HOP
BANDS = ((100, 400), (400, 1000), (1000, 2000), (2000, 3800))
NB = len(BANDS)
TREND_FRAMES = 201     # moving-average length removed from each band's log energy
COARSE = 5             # first pass at FPS / COARSE frames/s
CANDIDATES = 4         # coarse peaks refined at full rate
MIN_OVERLAP = 0.75     # a start that leaves less than this share of the song inside the video is not tried
try:
    _dot = math.sumprod
except AttributeError:  # Python < 3.12
    _dot = lambda a, b: sum(map(operator.mul, a, b))

# (amerge refuses NB inputs that are all mono, join places each band on its own channel)
_FILTER = ("[0:a]aformat=sample_fmts=fltp:channel_layouts=mono,aresample=%d,asplit=%d%s;%s;%sjoin=inputs=%d:"
           "channel_layout=4.0:map=%s,aformat=sample_fmts=s16" % (
    RATE, NB, "".join(f"[a{i}]" for i in range(NB)),
    ";".join(f"[a{i}]highpass=f={lo},lowpass=f={hi}[b{i}]" for i, (lo, hi) in enumerate(BANDS)),
    "".join(f"[b{i}]" for i in range(NB)), NB, "|".join(f"{i}.0-{c}" for i, c in enumerate(("FL", "FR", "FC", "BC")))))


def decode(url, seconds, headers=None):
    """The first `seconds` of `url` as NB band-passed s16 channels (interleaved); raises when there is no audio."""
    hdr = "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items())
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-reconnect", "1", "-reconnect_streamed", "1",
           "-reconnect_delay_max", "2"] + (["-headers", hdr] if hdr else []) + [
        "-t", str(seconds), "-i", url, "-vn", "-filter_complex", _FILTER, "-f", "s16le", "-"]
    p = subprocess.run(cmd, capture_output=True, timeout=120)
    if len(p.stdout) < RATE * NB * 2 * 2:  # not even two seconds: ffmpeg says why (a 403 on an expired/refused URL...)
        raise RuntimeError("no audio: " + (p.stderr.decode("utf-8", "replace").strip()[-160:] or f"ffmpeg exit {p.returncode}"))
    return p.stdout


def _detrend(e, w):
    """`e` minus its centred moving average of w (odd) samples, the average over what exists at the ends."""
    n, h = len(e), w // 2
    pre = [0.0]
    for x in e:
        pre.append(pre[-1] + x)
    if n <= w:
        mean = pre[-1] / n if n else 0.0
        return [x - mean for x in e]
    mid = [(b - a) / w for a, b in zip(pre, pre[w:])]
    head = [pre[i + h + 1] / (i + h + 1) for i in range(h)]
    tail = [(pre[n] - pre[n - h - j]) / (h + j) for j in range(h, 0, -1)]
    return [x - m for x, m in zip(e, head + mid + tail)]


def features(raw):
    """Per band: log energy every 10 ms with its slow trend removed (a list of NB lists)."""
    pcm = array.array("h")
    pcm.frombytes(raw[: len(raw) // (2 * NB) * (2 * NB)])
    if sys.byteorder == "big":
        pcm.byteswap()
    out = []
    for b in range(NB):
        ch, e = pcm[b::NB], []
        for i in range(0, len(ch) - HOP + 1, HOP):
            f = ch[i:i + HOP]
            e.append(math.log(math.sqrt(_dot(f, f) / HOP) + 1.0))
        out.append(_detrend(e, TREND_FRAMES))
    return out


def envelope(url, seconds, headers=None):
    return features(decode(url, seconds, headers))


class _Bands:
    """The feature set with prefix sums, so a window's mean and variance cost nothing per lag."""

    def __init__(self, bands):
        self.x = [memoryview(array.array("d", b)) for b in bands]
        self.n = len(bands[0]) if bands else 0
        self.p1, self.p2 = [], []
        for b in bands:
            s1, s2, a, c = [0.0], [0.0], 0.0, 0.0
            for v in b:
                a += v
                c += v * v
                s1.append(a)
                s2.append(c)
            self.p1.append(s1)
            self.p2.append(s2)

    def coarse(self, k):
        return _Bands([[sum(b[i:i + k]) / k for i in range(0, len(b) - k + 1, k)] for b in (list(m) for m in self.x)])


def _ncc(v, s, lag):
    """Mean over the bands of the Pearson correlation of s[max(0,-lag):] against v[max(0,lag):], or -1."""
    s0, v0 = max(0, -lag), max(0, lag)
    n = min(s.n - s0, v.n - v0)
    if n < 2 or n < MIN_OVERLAP * s.n:
        return -1.0
    tot = 0.0
    for b in range(NB):
        sv, vv = v.p1[b][v0 + n] - v.p1[b][v0], v.p2[b][v0 + n] - v.p2[b][v0]
        ss, sq = s.p1[b][s0 + n] - s.p1[b][s0], s.p2[b][s0 + n] - s.p2[b][s0]
        cov = _dot(v.x[b][v0:v0 + n], s.x[b][s0:s0 + n]) - sv * ss / n
        den = math.sqrt(max(vv - sv * sv / n, 1e-9) * max(sq - ss * ss / n, 1e-9))
        tot += cov / den
    return tot / NB


def measure_lag(video_env, song_env, extra_s):
    """(start of the song in the video in s, correlation, margin over the best other candidate), or None."""
    v, s = _Bands(video_env), _Bands(song_env)
    if not v.n or not s.n:
        return None
    vc, sc = v.coarse(COARSE), s.coarse(COARSE)
    cps = FPS // COARSE
    lags = range(-2 * cps, int((extra_s + 8) * cps) + 1)
    curve = [(_ncc(vc, sc, l), l) for l in lags]
    curve = [c for c in curve if c[0] > -1.0]
    if not curve:
        return None
    peaks = []
    for val, l in sorted(curve, reverse=True):
        if all(abs(l - p) > cps for p in peaks):  # one candidate per second
            peaks.append(l)
        if len(peaks) == CANDIDATES:
            break
    found = []
    for l in peaks:
        c = l * COARSE
        found.append(max((_ncc(v, s, f), f) for f in range(c - COARSE - 2, c + COARSE + 3)))
    found.sort(reverse=True)
    best, lag = found[0]
    other = found[1][0] if len(found) > 1 else 0.0
    return lag / FPS, best, best - other


def align(video_env, song_env, extra_s):
    """Where the song starts in the video (s), or None when the two do not line up."""
    r = measure_lag(video_env, song_env, extra_s)
    if r and r[1] >= MIN_CORR and r[2] >= MIN_MARGIN:
        return r[0]
    return None


def selftest_ahead():
    r = Resolver.__new__(Resolver)
    r.lock = threading.Lock()
    r.ahead_picks = {"coqueta": ({"fuerza regida", "grupo frontera"}, 200.0, {"id": "v"})}
    assert r.warmed("COQUETA", ["Fuerza Regida"], 202) == {"id": "v"}
    assert r.warmed("COQUETA", ["Otro"], 200) is None and r.warmed("COQUETA", ["Fuerza Regida"], 260) is None
    assert r.warmed("otra", ["Fuerza Regida"], 200) is None


def selftest_pick():
    r = lambda vid, d, v, t="peliculiando", ch="Fuerza Regida", ty="MUSIC_VIDEO_TYPE_OMV": {
        "videoId": vid, "title": t, "duration_seconds": d, "views": v, "videoType": ty, "artists": [{"name": ch}]}
    res = [r("lyric", 209, "76K", "peliculiando (Lyric Video)"), r("mv", 210, "13M"), r("viz", 203, "3.4K"),
           r("long", 377, "17M"), r("letra", 209, "9M", "peliculiando (Letra)"), r("aud", 209, "50M", "peliculiando (Audio)"),
           r("live", 209, "90M", "peliculiando (Live)"), r("vevo", 209, "12M", ch="FuerzaRegidaVEVO"),
           r("other", 209, "99M", ch="Otro Canal")]
    got = [x["videoId"] for _, x in candidates(res, "peliculiando", ["Fuerza Regida"], 209)]
    # the official video first (the VEVO channel gets a bonus); lyric/letra/audio last, not dropped; 203 s is
    # 6 s short, 377 s too long, "Live" another cut, another channel not the artist's
    assert got == ["vevo", "mv", "letra", "lyric", "aud"], got
    assert is_lyric(res[0]) and is_lyric(res[4]) and not is_lyric(res[1]) and not is_lyric(res[0], "peliculiando lyric video")
    # burned-in karaoke: the title or the channel NAME (substring), even when the played title carries the word
    assert is_lyric({"title": "Houdini (Karaoke Version)", "artists": []}, "houdini karaoke version")
    assert is_lyric({"title": "Houdini", "artists": [{"name": "KaraokeCentral"}]}) and is_lyric({"title": "x", "artists": [{"name": "SingKing Karaoke"}]})
    assert is_lyric({"title": "Houdini", "artists": [{"name": "LyricsHD"}]}) and not is_lyric({"title": "Houdini", "artists": [{"name": "Dua Lipa"}]})
    assert [x["videoId"] for _, x in candidates(res, "peliculiando", ["Fuerza Regida"], 209)][:1] == ["vevo"]
    # loose: another type and a longer cut are tried only on the second pass
    odd = [r("odd", 360, "1M", ty="MUSIC_VIDEO_TYPE_ATV")]
    assert not candidates(odd, "peliculiando", ["Fuerza Regida"], 209) and candidates(odd, "peliculiando", ["Fuerza Regida"], 209, True)
    assert clean_query("Houdini (Official Video) - Remastered feat. Someone", ["Dua Lipa"]) == "Dua Lipa Houdini"
    assert views({"views": "1.2B"}) == 1_200_000_000 and views({}) == 0 and views({"views": "15K"}) == 15000
    # an official video beats any upload; "Radio Edit" is the official one (ELOVRGA lost to a re-upload)
    up = r("reupload", 195, "90M", "Grupo x Alex Favela - ELOVRGA", "LatinHype", "MUSIC_VIDEO_TYPE_UGC")
    edit = r("oficial", 203, "2M", "ELOVRGA (Radio Edit)", "Alex Favela")
    assert [x["videoId"] for _, x in candidates([up, edit], "ELOVRGA", ["Alex Favela"], 195, True)] == ["oficial"]
    # an upload by someone else never stands in, even on the loose pass; the artist's own upload does
    ajeno = r("ajeno", 111, "9M", "Crazy Point - 400K (Letra)", "Diverting", "MUSIC_VIDEO_TYPE_UGC")
    propio = r("propio", 111, "1K", "400K", "Crazy Point", "MUSIC_VIDEO_TYPE_UGC")
    assert not candidates([ajeno], "400K", ["Crazy Point"], 111, True)
    assert [x["videoId"] for _, x in candidates([ajeno, propio], "400K", ["Crazy Point"], 111, True)] == ["propio"]
    # the artist's upload loses to an official video, and the official one is looked for on both passes
    class Fake(Resolver):
        def __init__(self, results):
            self.lock, self.cache, self.results = threading.Lock(), {"picks": {}, "urls": {}}, results
        def search(self, query):
            return self.results
        def song_id(self, title, artists):
            return "song", 100
        def measure(self, song_id, longer):
            return None
    mine = r("mio", 100, "1M", "tema", "A", "MUSIC_VIDEO_TYPE_UGC")
    assert Fake([mine, r("omv", 92, "1K", "tema", "A")]).pick("tema", ["A"], 100)[0]["id"] == "omv"
    # an official video with a long intro that does not line up still shows (from its own start), as on the phone
    got = Fake([r("larga", 160, "1M", "tema", "A")]).pick("tema", ["A"], 100)[0]
    assert got == {"id": "larga", "offset": 0.0, "measured": True, "lyrics": False}, got
    # YouTube Music does not always bring the official video: the phone's word order ("title artist") is tried too
    class Flaky(Fake):
        def search(self, query):
            return self.results if query.startswith("tema") else [mine]
    assert Flaky([r("omv", 100, "1K", "tema", "A")]).pick("tema", ["A"], 100)[0]["id"] == "omv"
    assert Flaky([]).pick("tema", ["A"], 100)[0]["id"] == "mio"
    # words drawn on the picture: the sung line's own words, in three frames or more
    lrc = "".join(f"[00:{10 + 5 * i:02d}.00] ya saben que los jefes {i}\n" for i in range(8)) + "[00:55.00] corto\n"
    assert len(sample_lines(lrc)) == 8 and sample_lines("sin tiempos") == []
    assert line_seen("Ya saben que los jefes me estiman", "YASABENQUEL") and not line_seen("Ya saben que de repente", "SABEN")
    r2 = Fake([])
    r2.stream = lambda vid: "url"
    ask = {"video": "v", "title": "t", "artists": ["a"]}
    assert r2.burned(ask, lambda u, s: "YA SABEN QUE LOS", lambda t, a: lrc) is True and r2.cache["burned"] == {"v": True}
    assert r2.burned(dict(ask, video="limpio"), lambda u, s: "VEVO", lambda t, a: lrc) is False
    assert r2.burned(dict(ask, video="negado"), lambda u, s: "", lambda t, a: lrc) is False and "negado" not in r2.cache["burned"]
    assert r2.burned(dict(ask, video="sin"), lambda u, s: "x", lambda t, a: "") is None
    assert split_artists(["Tito Double P, Peso Pluma"]) == ["Tito Double P", "Peso Pluma", "Tito Double P, Peso Pluma"]
    assert split_artists(["Fuerza Regida"]) == ["Fuerza Regida"] and split_artists(None) == []
    joined = {"videoId": "x", "title": "7-3", "videoType": OFFICIAL, "duration_seconds": 190,
              "artists": [{"name": "Peso Pluma"}, {"name": "Tito Double P"}]}
    assert candidates([joined], "7-3", split_artists(["Tito Double P, Peso Pluma"]), 189)
    # "A TU NOMBRE": the artist's filmed "Official Visualizer" (48M) over a plain-titled lyric animation (3M),
    # but an official video watched nearly as much still beats a visualizer
    v = lambda vid, views_, t: r(vid, 248, views_, t, "Junior H")
    got = candidates([v("letra_animada", "3.3M", "A TU NOMBRE"), v("visualizer", "48M", "Junior H - A TU NOMBRE [Official Visualizer]")],
                     "A TU NOMBRE", ["Junior H"], 248)
    assert [x["videoId"] for _, x in got][0] == "visualizer", got
    got = candidates([v("video", "20M", "A TU NOMBRE"), v("visualizer", "48M", "A TU NOMBRE (Official Visualizer)")],
                     "A TU NOMBRE", ["Junior H"], 248)
    assert [x["videoId"] for _, x in got][0] == "video", got
    print("selftest: best official video first, lyric cuts last: ok")


def selftest_cache():
    """A stand-in chosen because a download failed is shown, but not remembered."""
    v = lambda vid, d, n, kind=OFFICIAL: {"videoId": vid, "title": "x", "duration_seconds": d, "views": n,
                                          "videoType": kind, "artists": [{"name": "a"}]}
    r = Resolver.__new__(Resolver)
    r.lock, r.cache = threading.Lock(), {"picks": {}}
    # the most watched official video is longer than the song (it must be lined up by its audio); a less
    # watched official one has the song's own length and stands in when the download fails
    r.ytm = type("Y", (), {"search": lambda self, *a, **k: [v("long", 260, "900M"), v("same", 200, "1K")]})()
    r.song_id = lambda title, artists: ("song", None)

    def fails(sid, longer):
        raise RuntimeError("403")

    r.measure = fails
    assert r.pick("x", ["a"], 200)[0]["id"] == "same" and not r.cache["picks"]
    r.measure = lambda sid, longer: {"id": "long", "offset": 22.6, "measured": True}
    assert r.pick("x", ["a"], 200)[0]["id"] == "long" and len(r.cache["picks"]) == 1
    print("selftest: a stand-in after a failed download is not remembered: ok")


def selftest():
    selftest_pick()
    selftest_ahead()
    selftest_cache()
    """No network: a smooth random feature set, and the same shifted by N frames with noise."""
    import random

    def smooth(rng, n):
        x, out = 0.0, []
        for _ in range(n + 40):
            x = 0.9 * x + rng.gauss(0, 1)
            out.append(x)
        return [sum(out[i:i + 30]) / 30 for i in range(n)]  # ≈ 0.3 s of memory, like a loudness contour

    rng = random.Random(7)
    video = [smooth(rng, 7000) for _ in range(NB)]
    t0 = time.time()
    for shift in (0, 610, 2250):
        song = [[x + rng.gauss(0, 0.1) for x in b[shift:shift + 4000]] for b in video]
        r = measure_lag(video, song, 40)
        assert r and abs(r[0] - shift / FPS) <= 0.011 and align(video, song, 40) is not None, (shift, r)
        print(f"selftest: shifted {shift / FPS:5.2f} s -> {r[0]:5.2f} s  corr {r[1]:.2f} margin {r[2]:.2f}")
    other = [smooth(rng, 4000) for _ in range(NB)]
    r = measure_lag(video, other, 40)
    assert align(video, other, 40) is None, r
    print(f"selftest: unrelated   -> rejected  corr {r[1]:.2f} margin {r[2]:.2f}")
    print(f"selftest: ok ({time.time() - t0:.1f} s)")


# ── words drawn on the picture ────────────────────────────────────────────────
#
# Many official videos animate the lyrics without saying so in their title: our overlay then doubles them. A few
# frames taken where known synced lines are sung are read with OCR; the video carries the lyrics when the line's
# own words show up in enough of them.

BURNED_FRAMES = 8      # lines sampled across the song
BURNED_HITS = 3        # frames that show their line's words: the video carries the lyrics
BURNED_AFTER_S = 1.8   # into the line: animated words have appeared by then


def sample_lines(lrc):
    """[(time, text)] of up to BURNED_FRAMES lines of at least three words, spread over the synced lyrics."""
    lines = [(int(m) * 60 + float(s), t.strip()) for m, s, t in re.findall(r"\[(\d+):(\d+(?:\.\d+)?)\]([^\n]*)", lrc or "")]
    lines = [(t, text) for t, text in lines if len(norm(text).split()) >= 3]
    if len(lines) <= BURNED_FRAMES:
        return lines
    return [lines[i * (len(lines) - 1) // (BURNED_FRAMES - 1)] for i in range(BURNED_FRAMES)]


def line_seen(line, seen):
    """At least two of the line's words (3+ letters) are in the text read off the frame; OCR glues words."""
    glued = norm(seen).replace(" ", "")
    return sum(1 for w in set(norm(line).split()) if len(w) > 2 and w in glued) >= 2


def synced_lyrics(title, artists):
    query = urllib.parse.urlencode({"track_name": title, "artist_name": artists[0] if artists else ""})
    req = urllib.request.Request("https://lrclib.net/api/search?" + query, headers={"User-Agent": "coucou"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return next((h["syncedLyrics"] for h in json.load(r) if h.get("syncedLyrics")), "")


_OCR, _OCR_LOCK = [], threading.Lock()  # the reader, loaded once; one frame read at a time


def frame_reader():
    """A function(url, seconds) -> the text on that frame, or None when the OCR packages are not installed.
    Safe to call from several threads: the frames download side by side and are read one at a time."""
    try:
        import cv2
        import numpy
        from rapidocr_onnxruntime import RapidOCR
    except ImportError:
        return None
    with _OCR_LOCK:
        if not _OCR:
            # lyrics are upright: skipping the angle classifier reads a quarter faster and finds the same
            _OCR.append(RapidOCR(use_angle_cls=False))

    def read(url, seconds):
        png = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{seconds:.2f}", "-i", url, "-frames:v", "1",
                              "-vf", "scale=640:-1", "-f", "image2pipe", "-vcodec", "png", "-"],
                             stdin=subprocess.DEVNULL, capture_output=True, timeout=60).stdout
        img = cv2.imdecode(numpy.frombuffer(png, numpy.uint8), cv2.IMREAD_COLOR) if png else None
        if img is None:
            return ""
        with _OCR_LOCK:
            found, _ = _OCR[0](img)
        return " ".join(item[1] for item in found or [])

    return read


# ── yt-dlp / ytmusicapi ───────────────────────────────────────────────────────


class Resolver:
    def __init__(self):
        if os.path.isfile(YTDLP_ZIP):
            sys.path.insert(0, YTDLP_ZIP)
        import yt_dlp
        from ytmusicapi import YTMusic

        self.yt_dlp = yt_dlp
        argv = ["--config-locations", YTDLP_CONF] if os.path.isfile(YTDLP_CONF) else []
        self.opts = dict(yt_dlp.parse_options(argv).ydl_opts, quiet=True, no_warnings=True, skip_download=True,
                         noprogress=True, logger=_Quiet())
        self.ytm = YTMusic()
        self.lock = threading.Lock()
        self.gate, self.last_ask = threading.Lock(), 0.0
        self.cache = {"picks": {}, "urls": {}}
        try:
            with open(CACHE_FILE) as f:
                self.cache.update(json.load(f))
        except Exception:
            pass

    def save(self):
        with self.lock:
            data = json.dumps(self.cache)
        try:
            os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
            tmp = CACHE_FILE + ".tmp"
            with open(tmp, "w") as f:
                f.write(data)
            os.replace(tmp, CACHE_FILE)
        except Exception:
            pass

    def extract(self, video_id, fmt):
        # YouTube answers "Sign in to confirm you are not a bot" in bursts, then lets the same request through a
        # moment later: yt-dlp prints the error and hands back None, so it is asked again a little later.
        for wait in (1.5, 3.0, 3.0, 4.0, 4.0, 5.0, None):  # each try gets through about 4 in 10: seven make it about 97 %
            # one request at a time, a little apart: the current video, the next one's and the offset check asked
            # together are what sets the bot check off
            with self.gate:
                time.sleep(max(0.0, self.last_ask + ASK_GAP_S - time.monotonic()))
                try:
                    with self.yt_dlp.YoutubeDL(dict(self.opts, format=fmt)) as y:
                        info = y.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
                finally:
                    self.last_ask = time.monotonic()
            if info:
                return info
            if wait:
                time.sleep(wait)
        raise RuntimeError("red: YouTube did not give the stream (bot check?)")

    def stream(self, video_id):
        """The picture stream's URL, from the cache while it has not expired."""
        with self.lock:
            hit = self.cache["urls"].get(video_id)
        if hit and hit["expires"] - time.time() > URL_MARGIN_S:
            return hit["url"]
        info = self.extract(video_id, VIDEO_FORMAT)
        url = info.get("url") or ""
        m = re.search(r"[?&]expire=(\d+)", url)
        with self.lock:
            self.cache["urls"][video_id] = {"url": url, "expires": int(m.group(1)) if m else time.time() + 3600}
        return url

    def audio(self, video_id):
        info = self.extract(video_id, "bestaudio/best")
        return info.get("url"), info.get("http_headers")

    def song_id(self, title, artists):
        for r in self.ytm.search(" ".join([artists[0] if artists else "", title]), filter="songs", limit=5):
            rt = norm(r.get("title"))
            if r.get("videoId") and (rt == norm(title) or has_words(norm(title), rt)):
                return r.get("videoId"), r.get("duration_seconds") or 0
        return None, 0

    def search(self, query):
        return self.ytm.search(query, filter="videos", limit=20)

    def warmed(self, title, artists, length):
        """The pick made ahead for this song, when the player names it a little differently than the queue did
        (an artist more or less, a length a second off)."""
        with self.lock:
            hit = getattr(self, "ahead_picks", {}).get(norm(title))
        if not hit:
            return None
        names, seconds, found = hit
        same = names & {norm(a) for a in artists} and (not length or abs(seconds - length) <= AHEAD_SLACK_S)
        return found if same else None

    def ahead(self, req):
        """The next song's video, found and its stream resolved before it is asked for."""
        title, artists = req.get("title") or "", req.get("artists") or []
        if req.get("video"):
            details = (self.ytm.get_song(req.get("video")) or {}).get("videoDetails") or {}
            title = title or details.get("title") or ""
            artists = artists or split_artists([details.get("author") or ""])
            length = float(details.get("lengthSeconds") or 0)
        else:
            # a song queued on the phone: known only by name
            length = float(self.song_id(title, artists)[1] or 0)
        if not title or not length:
            return False
        video, _ = self.answer({"title": title, "artists": artists, "length": length})
        if video:
            with self.lock:
                if not hasattr(self, "ahead_picks"):
                    self.ahead_picks = {}
                self.ahead_picks[norm(title)] = ({norm(a) for a in artists}, length,
                                                 {k: v for k, v in video.items() if k != "url"})
        return bool(video)

    def pick(self, title, artists, length):
        """(the video's pick or None, why not). Reasons: ok, sin_resultados (the search came back empty twice),
        sin_candidatos (results, but none fits the song). A network failure raises (and is not remembered)."""
        key = PICKS_VERSION + "\u001f".join([norm(title), ",".join(sorted(norm(a) for a in artists)), str(round(length or 0))])
        with self.lock:
            if self.cache["picks"].get(key):
                return self.cache["picks"][key], "ok"
        early = self.warmed(title, artists, length)
        if early:
            return early, "ok"
        found, reason, cands = None, "sin_resultados", []
        # the title as it is, then a clean query (no "(Official Video)" or other suffix), then the words the other
        # way round: YouTube Music does not always bring the official video the first time, and a song can have
        # several official uploads (the clip, a lyric cut), each query showing only some. All results are pooled
        # and scored together, so the most watched official video wins whichever query brought it.
        first = artists[0] if artists else ""
        pool = {}
        for query in (" ".join([first, title]), clean_query(title, artists), " ".join([title, first])):
            results = self.search(query)
            if results:
                reason = "sin_candidatos"
            for r in results:
                if r.get("videoId"):
                    pool.setdefault(r["videoId"], r)
        results = list(pool.values())
        cands = candidates(results, title, artists, length, False)
        if not any(r.get("videoType") == OFFICIAL for _, r in cands):
            # an upload found on the strict pass is kept only if the wider one brings no official video
            wide = candidates(results, title, artists, length, True)
            if wide and (any(r.get("videoType") == OFFICIAL for _, r in wide) or not cands):
                cands = wide
        if not cands:
            print(json.dumps({"log": f"pick {title}: {len(results)} results, none fits"}), file=sys.stderr, flush=True)
        if not cands:
            return None, reason
        remember = True  # a stand-in after a failed download is not remembered (below)
        # The best scored one is the music video. About as long as the song, it shows at once from the song's
        # own time (`refine` measures the few seconds it may still be off while it plays); longer, it is lined
        # up by its audio first, and if it does not line up the best same-length one stands in.
        own = norm(title)
        lyric_of = {r["videoId"]: is_lyric(r, own) for _, r in cands}
        same = [r for extra, r in cands if abs(extra) <= SAME_LENGTH_S]
        if abs(cands[0][0]) <= SAME_LENGTH_S:
            found = {"id": cands[0][1]["videoId"], "offset": 0.0, "measured": False}
        else:
            longer = [(extra, r) for extra, r in cands if extra > SAME_LENGTH_S][:2]
            sid, _ = self.song_id(title, artists)
            if sid and longer:
                try:
                    found = self.measure(sid, longer)
                except Exception as e:  # a failed download: no answer now, but not remembered either
                    print(json.dumps({"log": f"align {title}: {e}"}), file=sys.stderr, flush=True)
                    if not same:
                        raise
                    remember = False  # the stand-in plays now; the next time tries the better one again
            if not found and same:
                found = {"id": same[0]["videoId"], "offset": 0.0, "measured": False}
            elif not found and cands[0][1].get("videoType") == OFFICIAL:
                # the official video did not line up: shown from its own start rather than nothing
                found = {"id": cands[0][1]["videoId"], "offset": 0.0, "measured": True}
        if not found:
            return None, "sin_candidatos"
        found["lyrics"] = lyric_of.get(found["id"], False)
        if remember:
            with self.lock:
                self.cache["picks"][key] = found
        return found, "ok"

    def audio_features(self, video_id, seconds):
        """Band features of the first `seconds` of the video's audio. YouTube hands out the odd stream URL that
        answers 403 (ffmpeg then writes nothing), so a failed download is resolved again, up to three times."""
        err = None
        for _ in range(3):
            try:
                url, hdr = self.audio(video_id)
                if url:
                    return envelope(url, seconds, hdr)
                err = RuntimeError("no audio url")
            except Exception as e:
                err = e
        raise err

    def measure(self, song_id, longer):
        """The first longer official video whose audio lines up with the song's: its id and offset.
        Raises when a download failed and nothing matched, so a network hiccup is not cached as "no video"."""
        failed = None
        with ThreadPoolExecutor(1 + len(longer)) as pool:  # every resolve and download in parallel
            song_f = pool.submit(self.audio_features, song_id, 40)
            vids = [(extra, r, pool.submit(self.audio_features, r["videoId"], int(min(extra, MAX_INTRO_S) + 50)))
                    for extra, r in longer]
            song_env = song_f.result()
            for extra, r, f in vids:
                try:
                    off = align(f.result(), song_env, extra)
                except Exception as e:
                    failed, off = e, None
                if off is not None:
                    return {"id": r["videoId"], "offset": round(max(0.0, off), 2), "measured": True}
        if failed:
            raise failed
        return None

    def refine(self, req):
        """The measured offset of a video about as long as the song (the pick was shown with 0): stored in the
        pick, so the next time it starts right away. None when it does not line up (then 0 stays)."""
        title, artists, vid = req.get("title") or "", req.get("artists") or [], req.get("video") or ""
        key = PICKS_VERSION + "\u001f".join([norm(title), ",".join(sorted(norm(a) for a in artists)), str(round(req.get("length") or 0))])
        with self.lock:
            hit = self.cache["picks"].get(key)
        if hit and hit.get("measured"):
            return hit.get("offset")
        sid, _ = self.song_id(title, artists)
        if not sid or not vid:
            return None
        found = self.measure(sid, [(SAME_LENGTH_S, {"videoId": vid})])
        with self.lock:
            entry = self.cache["picks"].get(key)
            if entry and entry.get("id") == vid:
                entry["measured"] = True
                entry["offset"] = found["offset"] if found else 0.0
        return found["offset"] if found else None

    def burned(self, req, read=None, lyrics=None):
        """True or False: the video draws the song's lyrics on its picture; None when it cannot be told (no synced
        lyrics, no OCR). Remembered per video."""
        video, title, artists = req.get("video") or "", req.get("title") or "", req.get("artists") or []
        with self.lock:
            known = self.cache.setdefault("burned", {}).get(video)
        if known is not None:
            return known
        lines = sample_lines((lyrics or synced_lyrics)(title, artists)) if video else []
        if len(lines) < BURNED_HITS:
            return None
        read = read or frame_reader()
        if read is None:
            return None
        url, hits, tried, unread = self.stream(video), 0, 0, 0
        offset = float(req.get("offset") or 0.0) + BURNED_AFTER_S
        pool = ThreadPoolExecutor(4)
        frames = {pool.submit(read, url, at + offset): text for at, text in lines}
        try:
            for done in as_completed(frames):
                seen = done.result()
                tried += 1
                unread += not seen
                hits += line_seen(frames[done], seen)
                if hits >= BURNED_HITS or hits + len(lines) - tried < BURNED_HITS:
                    break
        finally:
            pool.shutdown(wait=False, cancel_futures=True)  # the verdict does not wait for frames it no longer needs
        found = hits >= BURNED_HITS
        # frames that gave nothing at all may be a refused stream: only a "yes" or a mostly read "no" is kept
        if found or unread < tried:
            with self.lock:
                self.cache["burned"][video] = found
        return found

    def answer(self, req):
        """(the video with its stream URL or None, why not)."""
        found, reason = self.pick(req.get("title") or "", req.get("artists") or [], req.get("length") or 0)
        if not found:
            return None, reason
        with self.lock:
            if self.cache.get("burned", {}).get(found["id"]):
                found = dict(found, lyrics=True)
        if req.get("fresh"):
            # the cached URL just failed in mpv (YouTube answers the odd stream URL with 403): a new one
            with self.lock:
                self.cache["urls"].pop(found["id"], None)
        return dict(found, url=self.stream(found["id"])), "ok"


class _Quiet:
    def debug(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        print(json.dumps({"log": str(msg)[:300]}), file=sys.stderr, flush=True)


def main():
    out_lock = threading.Lock()

    def reply(obj):
        with out_lock:
            sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
            sys.stdout.flush()

    try:
        r = Resolver()
    except Exception as e:
        reply({"id": 0, "error": f"resolver: {e}"})
        return
    reply({"id": 0, "ready": True})
    pool = ThreadPoolExecutor(3)

    def handle(req):
        try:
            req["artists"] = split_artists(req.get("artists"))
            if req.get("op") == "ahead":
                reply({"id": req.get("id"), "ready": r.ahead(req)})
            elif req.get("op") == "refine":
                reply({"id": req.get("id"), "offset": r.refine(req)})
            elif req.get("op") == "burned":
                reply({"id": req.get("id"), "burned": r.burned(req)})
            else:
                video, reason = r.answer(req)
                reply({"id": req.get("id"), "video": video, "reason": reason})
            r.save()
        except Exception as e:
            # "red:" a network failure (the search or the stream could not be reached), "error:" anything else
            net = isinstance(e, OSError) or any(n in type(e).__name__ for n in ("Connection", "Timeout", "URLError", "SSL"))
            reply({"id": req.get("id"), "error": ("red: " if net else "error: ") + (str(e) or e.__class__.__name__)})

    for line in sys.stdin:
        try:
            req = json.loads(line)
        except ValueError:
            continue
        pool.submit(handle, req)


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv[1:] else main()
