"""python3 test_intros.py: a detail is told once, facts come only from the model that does not invent, intros survive."""
import json
import tempfile

import server as s

said = {}
req = {"hour": 12, "home": {"place_minutes": 300, "alarm_in_hours": 6}, "memory": {"days_in_a_row": 4}}
first, angle = s.drop_said(req, said, 100000)
assert angle == "que ya lleva mucho rato ahí" and "alarm_in_hours" not in first["home"]
second, angle = s.drop_said(req, said, 100600)
assert "place_minutes" not in second["home"] and angle == "que van varios días seguidos que te llama"
third, angle = s.drop_said(req, said, 101200)
assert angle == "" and not third["home"] and not third["memory"]

state = tempfile.mkdtemp()
asked = []


def model(name):
    def ask(req, system=""):
        asked.append(name)
        return json.dumps({"facts": [{"title": "B", "artist": "b", "fact": "Salió en el disco Ejemplo."}]})
    return name, ask


dj = s.Dj(state, [model("other"), model(s.FACTS_MODEL)], tts=lambda t: b"x" * 2000)
out = dj.facts({"songs": [{"title": "A", "artist": "a"}, {"title": "B", "artist": "b"}]})
assert asked == [s.FACTS_MODEL] and out["tracks"][0]["fact_audio"]
dj.trace("block", intro="[warmly] Una intro de antes.")
assert s.Dj(state, [model("x")], tts=None).intros == ["Una intro de antes."]
print("ok")

# a spare block leaves no memory behind
state = tempfile.mkdtemp()


def picker(req, system=""):
    assert "spare" not in req
    return json.dumps({"intro": "Hola.", "tracks": [{"title": "T%d" % i, "artist": "a"} for i in range(14)]})


dj = s.Dj(state, [("m", picker)], tts=lambda t: b"x" * 2000)
dj.block({"hour": 12, "weekday": 2, "activity": "free", "spare": True})
assert not any((dj.state / f).exists() for f in ("memory.json", "history.jsonl", "said.json"))
assert dj.recent_trace(1)[0]["spare"] is True
dj.block({"hour": 12, "weekday": 2, "activity": "free"})
assert (dj.state / "memory.json").exists()
print("spare ok")
