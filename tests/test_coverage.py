"""Checks of the coverage report of app recordings. Run: python3 tests/test_coverage.py"""
import contextlib
import importlib.util
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rcm.compare import InputError  # noqa: E402
from rcm.coverage import coverage, left, main, report  # noqa: E402
from rcm.runtime import Comp, load_yaml  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "recording"
REC, SPEC, MAP, INV = FIX / "recordings", FIX / "app.yaml", FIX / "map.yaml", FIX / "inventory.yaml"
TMP = Path(tempfile.mkdtemp(prefix="rcm-coverage-"))
UNDONE = "Notes/Due#always:#1"
ok = True


def check(name, cond, detail=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name + ("" if cond or not detail else f"\n     {detail}"))
    ok &= bool(cond)


def status(c, section):
    return {n: x["status"] for n, x in c["app"][section].items()}


def reached(c, comp="Notes"):
    return {k for k, t in c["model"][comp]["transitions"].items() if t["reached"]}


patched = Comp.execute, Comp.enter
c = coverage(SPEC, MAP, [REC], INV)
notes = c["model"]["Notes"]
check("the interpreter is as before afterwards", (Comp.execute, Comp.enter) == patched)

# 1. The app side
check("events: compared, or not modelled", status(c, "events") == {
    "autosave": "compared", "count.clicked": "not modelled", "http.reply": "compared", "retry": "compared",
    "save.clicked": "compared", "text.changed": "compared"}, status(c, "events"))
check("configuration: modelled or out of scope, with the values tried",
      status(c, "config") == {"max_retries": "compared", "read_only": "compared", "server": "out of scope", "theme": "out of scope"}
      and c["config_values"] == {"max_retries": [0, 2], "read_only": [False, True]}, c["config_values"])
check("a payload field that is out of scope is not listed as a name of its own", "http.put.url" not in c["app"]["commands"])
one = coverage(SPEC, MAP, [REC / "read-only.jsonl"])
check("a mapped name that no recording has is 'mapped only'",
      status(one, "events")["retry"] == "mapped only" and status(one, "commands") == {"http.put": "mapped only"})
check("without the inventory a part nobody recorded is missing, and the report says so",
      "count.clicked" not in one["app"]["events"] and "never recorded are not in this list" in report(one))
inv = TMP / "inv.yaml"
inv.write_text("events: [text.changed, print.clicked]\n")
two = coverage(SPEC, MAP, [REC / "read-only.jsonl"], inv)
check("the inventory adds a part nobody recorded, and is itself checked",
      two["app"]["events"]["print.clicked"] == {"status": "not modelled", "recorded": False, "note": ""}
      and two["app"]["events"]["save.clicked"].get("not_in_inventory") is True)

# 2. The model side
check("the one transition no recording reaches is found", set(notes["transitions"]) - reached(c) == {UNDONE})
check("a transition lists the recordings that reach it, and how often",
      notes["transitions"]["Notes/Waiting#timer:after 1 s#0"]["reached"] == {"retries": 2}
      and notes["transitions"]["Notes/Sending#port:Server.refused#1"]["reached"] == {"retries": 1, "retries-none": 1},
      notes["transitions"])
check("states passed through within a step count as entered", notes["states"]["Due"] and notes["states"]["Stored"])
check("commands sent are counted", notes["commands"] == {"Server.put": {"retries": 4, "retries-none": 2, "save": 2}},
      notes["commands"])
sp = importlib.util.spec_from_file_location("notes_app", FIX / "app.py")
app = importlib.util.module_from_spec(sp)
sp.loader.exec_module(app)


def undone(a):
    a.type("x")
    a.type("")
    a.wait(3000)


app.SCENARIOS["undone"] = (undone, {})
(TMP / "undone.jsonl").write_text(app.record("undone"), encoding="utf-8")
c2 = coverage(SPEC, MAP, [REC, TMP / "undone.jsonl"], INV)
check("a recording of the missing scenario covers it", not set(c2["model"]["Notes"]["transitions"]) - reached(c2)
      and c2["recordings"][str(TMP / "undone.jsonl")]["status"] == "match")

# 3. Only entries that match count
rows = (REC / "save.jsonl").read_text(encoding="utf-8").split("\n")
bent = TMP / "bent.jsonl"
bent.write_text("\n".join(rows).replace("Saving…", "Busy", 1), encoding="utf-8")
c3 = coverage(SPEC, MAP, [bent], INV)
check("the entry that mismatches, and all after it, cover nothing",
      reached(c3) == {"Notes/Idle#view:Edit#0"} and status(c3, "commands") == {"http.put": "mapped only"}
      and not c3["model"]["Notes"]["commands"]["Server.put"], reached(c3))

# 4. Out of scope, and the exit code
text = MAP.read_text(encoding="utf-8")
full = TMP / "map.yaml"
full.write_text(text + f"  transitions: {{\"{UNDONE}\": tested by hand}}\n  observe: {{words: later}}\n", encoding="utf-8")
matching = [REC / f"{n}.jsonl" for n in ("save", "retries", "retries-none", "read-only")]
doc = load_yaml(INV.read_text())
del doc["events"]["count.clicked"]
inv.write_text(json.dumps(doc))
c4 = coverage(SPEC, full, matching, inv)
check("nothing is left once the rest is out of scope", left(c4) == 0 and "nothing is left" in report(c4), report(c4))
wrong = TMP / "wrong.yaml"
wrong.write_text(text + "  transitions: {Notes/Nope: x}\n", encoding="utf-8")
try:
    coverage(SPEC, wrong, matching)
    msg = ""
except InputError as e:
    msg = str(e)
check("a transition that does not exist can't be out of scope", "Notes/Nope" in msg, msg)


def cli(*a):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return main([str(x) for x in a])


out = TMP / "c.json"
check("exit codes: 0 nothing left, 1 a mismatch, 2 unusable, 3 something left or no inventory",
      [cli(SPEC, full, *matching, "--inventory", inv), cli(SPEC, MAP, bent), cli(SPEC, wrong, REC),
       cli(SPEC, MAP, REC, "--inventory", MAP), cli(SPEC, MAP, REC, "--inventory", INV, "--json", out),
       cli(SPEC, full, *matching)] == [0, 1, 2, 2, 3, 3])
check("--json holds the same report", json.loads(out.read_text(encoding="utf-8"))["app"] == c["app"])

# 5. Parallel regions and replicated children
HEAD = {"recording": 1, "app": "k", "config": {}}
(TMP / "k.jsonl").write_text("".join(json.dumps(x) + "\n" for x in [
    HEAD, {"t": 0, "source": "start", "event": "launch", "seen": {"n": []}},
    {"t": 0, "source": "view", "event": "add", "payload": {"label": "A", "seconds": 5}, "seen": {"n": ["A"]}},
    {"t": 0, "source": "view", "event": "add", "payload": {"label": "B", "seconds": 5}, "seen": {"n": ["A", "B"]}},
    {"t": 0, "source": "view", "event": "start", "payload": {"id": 2}}]))
(TMP / "k.yaml").write_text("events: {add: Add, start: {event: Start, target: Board, key: $.id, with: {}}}\nobserve: {n: /data/timers/*/label}\n")
k = coverage(ROOT / "specs/kitchen/kitchen.yaml", TMP / "k.yaml", [TMP / "k.jsonl"])
check("the children of a replicated state are counted as one component",
      reached(k, "Timer") == {"Timer/Ready#view:Start#0"} and k["model"]["Timer"]["states"]["Ready"] == {"k": 2}, k["model"]["Timer"])

shutil.rmtree(TMP)
sys.exit(0 if ok else 1)
