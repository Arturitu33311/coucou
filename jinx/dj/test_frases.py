import json, tempfile, server

assert not any("para manejar" in a for a in server.ANGLES), "literal example the model copies"
assert "solo si \"output\" es \"car\"" in server.PERSONA
assert "solo si \"output\" es \"car\"" in server.INTRO_SYSTEM

seen = []
def ask(req, system=""):
    seen.append(req)
    if "songs" in req:
        return json.dumps({"intro": "hola"})
    return json.dumps({"intro": "va", "tracks": [{"title": "T%d" % i, "artist": "A%d" % i} for i in range(10)]})

dj = server.Dj(tempfile.mkdtemp(), ask, lambda t: b"x" * 2000)
dj.block({"hour": 9, "weekday": 6, "activity": "game", "output": "bluetooth", "request": ""})
dj.reintro({"songs": [{"title": "T1", "artist": "A1"}]})
assert seen[-1].get("situation") == {"activity": "game", "hour": 9, "output": "bluetooth"}, seen[-1].get("situation")
print("ok")

# asked by artist: that artist's songs come back even if they sounded lately
old = [{"title": "Ausencia", "artist": "Delukelele"}, {"title": "Vieja", "artist": "Otro"}]
raw = json.dumps({"intro": "va", "tracks": [{"title": "Nueva", "artist": "Delukelele"}, *old]})
_, got = server.parse_model(raw, {"recent": old, "skipped": [], "request": "pon delukelele"})
assert [t["title"] for t in got] == ["Nueva", "Ausencia"], got
_, got = server.parse_model(raw, {"recent": old, "skipped": [], "request": ""})
assert [t["title"] for t in got] == ["Nueva"], got
print("artist ok")

# the first pick is exempt only when the request names its title, typos allowed; a mood does not bring back a skipped song
for request, kept in (("pon the one thet got away", True), ("algo tranqui", False)):
    raw = json.dumps({"intro": "va", "tracks": [{"title": "The One That Got Away", "artist": "Katy Perry"}, {"title": "Nueva", "artist": "Otro"}]})
    _, got = server.parse_model(raw, {"recent": [{"title": "The One That Got Away", "artist": "Katy Perry"}], "skipped": [], "request": request})
    assert (got[0]["title"] != "Nueva") is kept, (request, got)
print("title ok")
