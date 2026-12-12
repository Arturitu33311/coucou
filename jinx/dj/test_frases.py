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
