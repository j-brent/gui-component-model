"""Checks of the recording format and the comparer. Run: python3 tests/test_compare.py

tests/fixtures/recording/ holds a small app written without a model (app.py), its recordings, and the
model and map extracted from it. The checks plant differences and expect the comparer to find them."""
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
from rcm.__main__ import run  # noqa: E402
from rcm.compare import Comparison, InputError, Map, load_recording, main  # noqa: E402
from rcm.runtime import ComponentDef  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "recording"
REC = FIX / "recordings"
TMP = Path(tempfile.mkdtemp(prefix="rcm-compare-"))
ok = True


def check(name, cond, detail=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name + ("" if cond or not detail else f"\n     {detail}"))
    ok &= bool(cond)


sp = importlib.util.spec_from_file_location("notes_app", FIX / "app.py")
app = importlib.util.module_from_spec(sp)
sp.loader.exec_module(app)

# 1. The app and the recordings
check("the committed recordings are what app.py records",
      {p.stem: p.read_text(encoding="utf-8") for p in REC.glob("*.jsonl")} == {n: app.record(n) for n in app.SCENARIOS})


def compare(rec, spec=FIX / "app.yaml", mp=FIX / "map.yaml"):
    return Comparison(Map(mp, ComponentDef(spec)), rec)


res = {n: compare(REC / f"{n}.jsonl") for n in app.SCENARIOS}
check("the extracted model matches every scenario it covers, under three configurations",
      all(r.status == "match" for n, r in res.items() if n != "count-words"),
      "\n".join(r.report() for r in res.values()))
r = res["count-words"]
check("an event the map does not name stops the comparison: not modelled yet",
      r.status == "not modelled yet" and r.done == 2 and "count.clicked" in r.why, r.report())
check("an observation the map does not name is reported as not compared", r.gaps == {"observations": {"words"}}, r.gaps)
r = res["save"]
(TMP / "s.yaml").write_text(r.script_text(), encoding="utf-8")
trace, fails = run(FIX / "app.yaml", TMP / "s.yaml")
check("the script it writes gives the same trace in `rcm run`", trace == r.rt.trace and not fails)


# 2. Planted differences in the model
def broken(name, old, new, rec):
    d = TMP / "model"
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(FIX, d)
    f = d / "notes.yaml"
    text = f.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    f.write_text(text.replace(old, new), encoding="utf-8")
    r = compare(REC / f"{rec}.jsonl", d / "app.yaml")
    return r


for name, old, new, rec, line, says in [
    ("a wrong status text", '"Saving…"', '"Saving"', "save", 6, "status"),
    ("a timer that is too short", "after: {ms: 3000", "after: {ms: 2900", "save", 9, "before this entry"),
    ("a timer that is too long", "after: {ms: 3000", "after: {ms: 3100", "save", 9, "next timer is due"),
    ("a missing timer", "after: {ms: 3000, to: Due}", "doc: none", "save", None, "no state 'Edited' has a timer"),
    ("one retry too few", "d.failures < props.max_retries", "d.failures + 1 < props.max_retries", "retries", 7, "status"),
    ("a configuration value that is ignored", "d.failures < props.max_retries", "d.failures < 2", "retries-none", 5, "status"),
    ("a guard that forgets read-only", "{if: canEdit, do: setText, to: Edited}", "{do: setText, to: Edited}", "read-only", 3, "text"),
    ("a command that is not sent", "entry: [send, {emit: Server.put, with: putReq}]", "entry: send", "save", 6, "sent nothing"),
    ("a command with another payload", "contract: \"-> {sent}\", cel: '{\"text\": d.sent}'",
     "contract: \"-> {sent}\", cel: '{\"text\": d.saved}'", "save", 6, "commands on Server"),
]:
    try:
        r = broken(name, old, new, rec)
        check(f"finds {name}", r.status == "mismatch" and r.at["line"] == line and says in r.why, r.report())
    except InputError as e:
        check(f"finds {name}", line is None and says in str(e), e)

# 3. Time: hand-written recordings against tests/fixtures/recording/timers.yaml
HEAD = {"recording": 1, "app": "t", "config": {}}
START = {"t": 0, "source": "start", "event": "launch", "seen": {"a": False, "b": False}}


def timed(entries, tolerance=1, extra=""):
    f, m = TMP / "t.jsonl", TMP / "t-map.yaml"
    f.write_text("".join(json.dumps(x) + "\n" for x in [HEAD, START, *entries]))
    m.write_text(f"tolerance_ms: {tolerance}\n" + "events: {a: {timer: WaitA}, b: {timer: WaitB}, tick: {timer: Tick}, "
                 "poke: Poke, go: Go}\nobserve: {a: /state/DoneA, b: /state/DoneB, pokes: /data/pokes}\n" + extra)
    return compare(f, FIX / "timers.yaml", m)


def T(t, event, **seen):
    return {"t": t, "source": "timer", "event": event, "seen": seen}


A, B = T(1000, "a", a=True), T(1000, "b", b=True)
check("two timers in one millisecond match in either order",
      timed([A, B]).status == timed([B, A]).status == "match", timed([B, A]).report())
early = {"t": 1000, "source": "view", "event": "poke", "seen": {"pokes": 1}}
r = timed([early, A, B])
check("an input recorded just before a timer of the same millisecond comes first", r.status == "match", r.report())
quiet = [{"t": 1500, "source": "end", "event": "end"}]
r = timed(quiet)
check("an end entry catches a timer that fires in the model only", r.status == "mismatch" and r.at["event"] == "end", r.report())
check("... and matches if there is none", timed([A, B, *quiet]).status == "match")
r = timed([T(1000, "a", a=True, b=True), {"t": 1500, "source": "view", "event": "poke"}])
check("a model timer the app did not record is fine if nothing shows at that point", r.status == "match", r.report())
r = timed([{"t": 1500, "source": "view", "event": "poke", "seen": {"pokes": 1}}])
check("a model timer the app did not record is a mismatch if something shows",
      r.status == "mismatch" and "recorded nothing" in r.why, r.report())
jitter = [T(1004, "a", a=True, b=True), {"t": 1010, "source": "view", "event": "go"}]
check("timers may differ by tolerance_ms, not more",
      timed(jitter, 4).status == "match" and timed(jitter, 3).status == "mismatch", timed(jitter, 4).report())
late = [A, B, {"t": 1000, "source": "view", "event": "go"}] + [T(1000 + 503 * k, "tick") for k in range(1, 9)]
r = timed(late, 3)
check("small differences do not add up over a repeating timer", r.status == "match", r.report())
r = timed([A, B, {"t": 1200, "source": "view", "event": "theme", "seen": {"a": False}}], extra="out_of_scope: {events: {theme: looks}}")
check("an event declared out of scope must really change nothing that is compared",
      r.status == "mismatch" and "a: the app shows false" in r.why, r.report())
r = timed([], extra="")
bare = TMP / "bare.yaml"
bare.write_text("events: {a: {timer: WaitA}}\n")
r = compare(TMP / "t.jsonl", FIX / "timers.yaml", bare)
check("a recording with nothing to compare is not a match", r.status == "not modelled yet", r.report())


# The other forms of the map: one of a replicated state, values, active states, lists
kitchen = [HEAD, {"t": 0, "source": "start", "event": "launch", "seen": {"panel": "none", "left": None, "first": "off"}}]
for n, secs in ((1, 2), (2, 9)):
    kitchen.append({"t": 0, "source": "view", "event": "added", "payload": {"name": f"T{n}", "size": "short" if secs == 2 else "long"},
                    "seen": {"panel": "list", "left": [2, 9][:n], "names": ["T1", "T2"][:n]}})
kitchen += [{"t": 0, "source": "view", "event": "row.clicked", "payload": {"row": 1}, "seen": {"first": "on"}},
            T(1000, "second", left=[1, 9]), T(2000, "second", left=[0, 9], first="ringing")]
KMAP = """
events:
  added: {event: Add, with: {label: $.name, seconds: {from: $.size, values: {short: 2}, else: 9}}}
  row.clicked: {event: Start, target: Board, key: $.row, with: {}}
  second: {timer: Running}
observe:
  panel: {path: /state/Board, values: {true: list, false: none}}
  left: /children/Board/*/vm/data/left
  names: /data/timers/*/label
  first: {in: {"Board[1]/Ringing": ringing, "Board[1]/Running": "on"}, else: "off"}
"""


def kitchen_run(rows, mp=KMAP):
    (TMP / "k.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows))
    (TMP / "k.yaml").write_text(mp)
    k = ROOT / "specs" / "kitchen" / "kitchen.yaml"
    return compare(TMP / "k.jsonl", k, TMP / "k.yaml")


r = kitchen_run(kitchen)
check("maps: target with key, from/values/else, in/else and * all translate", r.status == "match", r.report())
r = kitchen_run(kitchen[:-1] + [T(2000, "second", left=[0, 9], first="off")])
check("... and a difference in one is found", r.status == "mismatch" and "first:" in r.why, r.report())
r = kitchen_run(kitchen, KMAP.replace(', else: "off"', ""))
check("a configuration the map gives no value for is a mismatch", r.status == "mismatch" and "no value for" in r.why, r.report())


# 4. Files that can't be used
def refused(f, *a):
    try:
        f(*a)
    except InputError as e:
        return str(e)
    return ""


def bad_rec(*rows):
    f = TMP / "bad.jsonl"
    f.write_text("".join((x if isinstance(x, str) else json.dumps(x)) + "\n" for x in rows))
    return refused(load_recording, f)


check("recordings: a missing header, start entry or config, time going back and unknown keys are refused with their line",
      ":1:" in bad_rec(START) and "start entry" in bad_rec(HEAD) and "config" in bad_rec({"recording": 1, "app": "t"}, START)
      and ":4: t goes back" in bad_rec(HEAD, START, A, T(900, "b")) and ":2:" in bad_rec(HEAD, {**START, "sceen": 1})
      and ":4: nothing can follow" in bad_rec(HEAD, START, {"t": 1, "source": "end", "event": "end"}, A)
      and ":2: the first entry" in bad_rec(HEAD, A) and ":3: not JSON" in bad_rec(HEAD, START, "{"))
bad = TMP / "bad-map.yaml"
bad.write_text("event: {}\nevents: {a: Edti, b: {timer: Busy}, c: {event: Save, when: {id: 1}}}\ncommands: {p: Server.putt}\n"
               "observe: {x: /children/Running/data/text, y: /data/nope, z: {in: {Running/Nope: 1}}}\n")
msg = refused(Map, bad, ComponentDef(FIX / "app.yaml"))
check("maps: every name that is not in the model is reported",
      all(w in msg for w in ("'event'", "'Edti'", "'Busy'", "'id'", "'Server.putt'", "'/data/nope'", "'Running/Nope'"))
      and "x:" not in msg, msg)


# 5. The command line
def cli(*a):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return main([str(x) for x in a])


S, M = FIX / "app.yaml", FIX / "map.yaml"
bent = TMP / "bent.jsonl"
bent.write_text((REC / "save.jsonl").read_text(encoding="utf-8").replace("Saving…", "Busy"), encoding="utf-8")
check("exit codes: 0 match, 1 mismatch, 2 unusable, 3 not modelled yet",
      [cli(S, M, REC / "save.jsonl"), cli(S, M, REC, bent), cli(S, bad, REC), cli(S, M, TMP / "none.jsonl"), cli(S, M, REC)]
      == [0, 1, 2, 2, 3])

shutil.rmtree(TMP)
sys.exit(0 if ok else 1)
