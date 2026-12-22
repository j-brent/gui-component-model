"""Checks of the random exploration. Run: python3 tests/test_explore.py

Faults are planted in the model or in the app of tests/fixtures/recording/; the explorer has to find
each one and cut it down to a few inputs."""
import contextlib
import io
import json
import multiprocessing
import os
import shutil
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rcm.compare import Comparison, InputError, Map  # noqa: E402
from rcm.explore import Explorer, Run, main, tidy  # noqa: E402
from rcm.runtime import ComponentDef  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "recording"
TMP = Path(tempfile.mkdtemp(prefix="rcm-explore-"))
ok = True


def check(name, cond, detail=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name + ("" if cond or not detail else f"\n     {detail}"))
    ok &= bool(cond)


def fixture(**edits):
    """A copy of the fixture with (old, new) replaced in the files given: notes=…, app=…, explore=…, map=…"""
    d = Path(tempfile.mkdtemp(dir=TMP))
    names = {"notes": "notes.yaml", "app": "app.py", "explore": "explore.yaml", "map": "map.yaml"}
    for f in ("app.yaml", "notes.proto", *names.values()):
        shutil.copy(FIX / f, d / f)
    for k, (old, new) in edits.items():
        text = (d / names[k]).read_text(encoding="utf-8")
        assert text.count(old) == 1, old
        (d / names[k]).write_text(text.replace(old, new), encoding="utf-8")
    return d


def explorer(d):
    return Explorer(d / "app.yaml", d / "map.yaml", d / "explore.yaml", [sys.executable, str(d / "app.py"), "--drive"])


def show(ex):
    return [(f, r.config, r.steps) for f, r in ex.findings.items()]


def names(run):
    return [s["event"] if "wait" not in s else s["wait"] for s in run.steps]


# 1. Nothing planted
good = fixture()
known = {f"Notes/{t}" for t in ("Idle#view:Edit#0", "Idle#view:Save#0")}
ex = explorer(good).explore(25, 30, 1, known=known)
check("the extracted model and the app agree on 25 random runs", not ex.findings and ex.statuses == {"match": 25}, show(ex))
check("every transition is reached, and each one new to the recordings is kept", ex.reached == ex.transitions
      and set().union(*(r.reached for r in ex.covering.values())) | known >= ex.transitions, ex.covering.keys())
again = explorer(good).explore(25, 30, 1, known=known)
check("the same seed does the same", [(k, r.steps) for k, r in again.covering.items()] == [(k, r.steps) for k, r in ex.covering.items()])

# 2. Faults in the model: found, and cut down to at most this many inputs
FAULTS = [
    ("a wrong status text", '"Saving…"', '"Saving"', "status", 2),
    ("a timer 100 ms too long", "after: {ms: 3000", "after: {ms: 3100", "missing after Edited", 2),
    ("a timer 100 ms too short", "after: {ms: 3000", "after: {ms: 2900", "unrecorded after Edited", 2),
    ("a retry too many", "d.failures < props.max_retries", "d.failures <= props.max_retries", "status", 3),
    ("a guard that forgets read-only", "{if: canEdit, do: setText, to: Edited}", "{do: setText, to: Edited}", "text", 1),
    ("an autosave forgotten after typing during a save", "[{if: dirty, to: Edited}, {to: Quiet}]", "[{to: Quiet}]",
     "missing after Edited", 5),
    ("a failure count that is not reset", '{"failures": 0, "error": ""}', '{"error": ""}', "status", 8),
]


def plant(fault):
    _, old, new, about, _ = fault
    ex = explorer(fixture(notes=(old, new))).explore(12, 30, 1)
    return min((len(r.steps) for f, r in ex.findings.items() if f[2] == about), default=None), show(ex)


with ProcessPoolExecutor(min(4, os.cpu_count() or 1), mp_context=multiprocessing.get_context("fork")) as pool:
    for (name, _, _, _, most), (n, detail) in zip(FAULTS, pool.map(plant, FAULTS)):
        check(f"finds {name}, in at most {most} inputs", n is not None and n <= most, detail)
check("a finding is cut down to the simplest configuration that shows it",
      explorer(fixture(notes=('"Saving…"', '"Saving"'))).explore(6, 30, 1).findings[("mismatch", "save.clicked", "status")].config
      == {"max_retries": 2, "read_only": False})

# 3. Faults in the app
ex = explorer(fixture(app=("        self.failures += 1\n", "        self.failures += 1\n        assert self.failures < 2, 'twice'\n"))
              ).explore(12, 30, 1)
f, r = next(((f, r) for f, r in ex.findings.items() if f[0] == "crash"), (None, None))
check("a crash of the app is a finding, with its last words", f and "AssertionError: twice" in r.crash
      and names(r) == ["text.changed", "save.clicked", "http.reply", 1000, "http.reply"], show(ex))


def unusable(d, runs=3):
    try:
        explorer(d).explore(runs, 20, 1)
    except InputError as e:
        return str(e)
    return ""


msg = unusable(fixture(app=("def on_count(self):", "def _(self):"), explore=("save.clicked:", "nope.clicked:")))
ex = explorer(fixture(explore=("save.clicked:", "nope.clicked:")))
check("an event the map does not name is not sent, and is reported", msg == "" and ex.voc.skipped == ["nope.clicked"], msg)
check("an app that is not repeatable is refused",
      "two different recordings" in unusable(fixture(app=('return {"text": self.text,', 'return {"text": self.text + str(id(object()) and __import__("random").random()),'))))
check("an app that records another input than it was sent is refused",
      "it recorded the inputs" in unusable(fixture(app=("            app.type(**x[\"payload\"])", "            app.type(x[\"payload\"][\"text\"] + \"!\")"))))
check("an app that ignores the configuration is refused",
      "configuration it was given" in unusable(fixture(app=('app = NotesApp("driven", **x["config"])', 'app = NotesApp("driven", max_retries=7)'))))
check("an app that can't start is refused", "can't be launched" in unusable(fixture(app=("DEFAULTS = {", "DEFAULTS = nope = {}[1], {"))))
bad = unusable(fixture(explore=("needs: {save.enabled: true}", "need: {}, payload: {x: {one_off: y}, z: []}")))
check("mistakes in the explore file are reported", "may have source, payload" in bad, bad)

# 4. Only valid inputs: a request is answered once, a disabled button is not clicked, rows come from the list
DRIVER = '''
import json, sys
rows, open_, n, t, out = [], [], 0, 0, lambda x: print(json.dumps(x))
for line in sys.stdin:
    x = json.loads(line)
    if "play" in x:
        out({"recording": 1, "app": "files", "config": {}})
        out({"t": 0, "source": "start", "event": "launch", "seen": {"rows": [], "busy": False}})
    elif "wait" in x:
        t += x["wait"]
    else:
        e, p = {"t": t, **x}, x.get("payload", {})
        if x["event"] == "open":
            n += 1
            open_.append(n)
            e["commands"] = [{"command": "fs.read", "payload": {"id": n}}]
        elif x["event"] == "read":
            assert p["id"] in open_, "answer to nothing"
            open_.remove(p["id"])
            rows.append(p["id"])
        elif x["event"] == "remove":
            assert p["row"] in rows, "no such row"
            rows.remove(p["row"])
        e["seen"] = {"rows": rows, "busy": bool(open_)}
        out(e)
    print(json.dumps({"ready": True}), flush=True)
'''
SPEC = '''
component: Files
data: {rows: [], open: 0, next: 0}
events: {Open: {}, Remove: {}}
ports: {Fs: {commands: {read: {}}, events: {done: {}}}}
implementation: {python: files.py}
functions: {ask: "next += 1; open += 1", asked: "-> {id: next}", add: "rows += id; open -= 1", drop: "rows -= row"}
root:
  initial: On
  states:
    On:
      on:
        Open: {do: [ask, {emit: Fs.read, with: asked}]}
        Fs.done: {do: add}
        Remove: {do: drop}
'''
IMPL = '''
def ask(d, c): return {"next": d["next"] + 1, "open": d["open"] + 1}
def asked(d, c): return {"id": d["next"]}
def add(d, c): return {"rows": d["rows"] + [c.ev["id"]], "open": d["open"] - 1}
def drop(d, c): return {"rows": [r for r in d["rows"] if r != c.ev["row"]]}
'''
d = TMP / "files"
d.mkdir()
for f, text in (("app.py", DRIVER), ("app.yaml", SPEC), ("files.py", IMPL),
                ("map.yaml", "events: {open: Open, read: Fs.done, remove: Remove}\ncommands: {fs.read: Fs.read}\nobserve: {rows: /data/rows}\nout_of_scope: {observe: {busy: x}}\n"),
                ("explore.yaml", "events:\n  open: {}\n  read: {answers: fs.read, payload: {id: {request: id}}}\n  remove: {needs: {busy: false}, payload: {row: {one_of: rows}}}\n")):
    (d / f).write_text(text)
ex = explorer(d).explore(15, 30, 1)
check("answers echo an open request, and rows come from what the app shows", not ex.findings and ex.reached == ex.transitions, show(ex))
OPEN, READ = {"source": "view", "event": "open"}, {"source": "port", "event": "read", "payload": {"id": 1}}
REMOVE = {"source": "view", "event": "remove", "payload": {"row": 1}}
check("a cut that makes an input impossible is not a valid run",
      [Run(ex, {}, s).valid for s in ([OPEN, READ, REMOVE], [READ], [OPEN, READ, READ], [OPEN, READ, OPEN, REMOVE], [OPEN, READ, REMOVE, REMOVE])]
      == [True, False, False, False, False])
check("waits next to each other become one", tidy([{"wait": 1}, {"wait": 2}, OPEN, {"wait": 3}]) == [{"wait": 3}, OPEN, {"wait": 3}])


# 5. The command line, and what it writes
def cli(d, *a, app=None, runs=6):
    with contextlib.redirect_stdout(io.StringIO()) as o, contextlib.redirect_stderr(io.StringIO()):
        code = main([str(d / f) for f in ("app.yaml", "map.yaml", "explore.yaml")]
                    + ["--app", app or f"{sys.executable} {d / 'app.py'} --drive", "--runs", str(runs), *map(str, a)])
    return code, o.getvalue()


broken = fixture(notes=('"Saving…"', '"Saving"'))
code, text = cli(broken, "--out", TMP / "out")
check("exit codes: 0 nothing found, 1 a difference, 2 unusable",
      [cli(good)[0], code, cli(good, app="no-such-program-here")[0], cli(good, "--out")[0]] == [0, 1, 2, 2], text)
rec = sorted((TMP / "out").glob("mismatch-save-clicked-status-*.jsonl"))
check("--out holds the finding as a recording: a mismatch with this model, a match once it is right",
      len(rec) == 1 and Comparison(Map(broken / "map.yaml", ComponentDef(broken / "app.yaml")), rec[0]).status == "mismatch"
      and Comparison(Map(good / "map.yaml", ComponentDef(good / "app.yaml")), rec[0]).status == "match", text)
code, text = cli(good, "--recordings", FIX / "recordings", "--out", TMP / "new", runs=20)
new = list((TMP / "new").glob("*.jsonl"))
check("--recordings: only what reaches a new transition is kept", code == 0 and len(new) == 1 and new[0].name.startswith("covers-notes-due-always-1"), text)

shutil.rmtree(TMP)
sys.exit(0 if ok else 1)
