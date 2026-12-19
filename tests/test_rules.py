"""Checks of the step rule that the golden traces do not cover. Run: python3 tests/test_rules.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rcm.runtime import Runtime, RunError, SpecError, ComponentDef  # noqa: E402

F = Path(__file__).parent / "fixtures"
ok = True


def check(name, cond):
    global ok
    print(("ok   " if cond else "FAIL ") + name)
    ok &= bool(cond)


# 1. A state's timer fires while the state is active ...
rt = Runtime(F / "rules.yaml")
rt.advance(1000)
check("timer owned by A1 fires after 1000 ms", rt.is_in(rt.root, "A2") and rt.data()["m"] == 1)

# 2. ... and is cancelled when the state is left early, even if re-entered before the old due time.
rt = Runtime(F / "rules.yaml")
rt.advance(600)
rt.send("Leave")
rt.send("Go")              # re-enter A1 at t=600: new timer due at 1600
rt.advance(500)            # t=1100: the old timer (due 1000) must not fire
check("stale timer is ignored after exit and re-entry", rt.is_in(rt.root, "A1") and rt.data()["m"] == 0)
rt.advance(500)
check("the new timer fires at its own time", rt.is_in(rt.root, "A2") and rt.data()["m"] == 1)

# 3. Two regions writing the same field in one step is an error.
rt = Runtime(F / "rules.yaml")
try:
    rt.send("Clash")
    check("write conflict between parallel regions is reported", False)
except RunError as e:
    check("write conflict between parallel regions is reported", "wrote ['n']" in str(e))

# 4. The validator rejects undeclared events and unknown targets.
try:
    ComponentDef(F / "bad.yaml")
    check("validator rejects bad spec", False)
except SpecError as e:
    msg = str(e)
    check("validator reports undeclared event", "'Typo' is not declared" in msg)
    check("validator reports unknown target", "'Nowhere' does not exist" in msg)

# 5. Typed specs: CEL bodies are type-checked when the spec loads ...
import shutil, tempfile  # noqa: E401,E402
ROOT = Path(__file__).resolve().parent.parent
MM = ROOT / "specs" / "mastermind"
tmp = Path(tempfile.mkdtemp())
for f in ("mastermind.yaml", "mastermind.proto", "mastermind.py"):
    shutil.copy(MM / f, tmp / f)
src = (tmp / "mastermind.yaml").read_text()
(tmp / "mastermind.yaml").write_text(src.replace("size(d.draft) == 4", 'size(d.draft) == "4"'))
try:
    ComponentDef(tmp / "mastermind.yaml")
    check("CEL type error is caught at load", False)
except SpecError as e:
    check("CEL type error is caught at load", "draftFull" in str(e))

# ... and payloads are checked against their protobuf message.
rt = Runtime(MM / "mastermind.yaml")
rt.send("Random.drawn", {"values": [0, 1, 2, 3]}, "port:Random")
try:
    rt.send("Place", {"colour": "purple"})
    check("payload with an unknown colour is rejected", False)
except Exception as e:
    check("payload with an unknown colour is rejected", "purple" in str(e))

# 6. Views are checked against the component's view-model and accepted events.
import json  # noqa: E402
from rcm.view import expand, validate_view  # noqa: E402
d = ComponentDef(MM / "mastermind.yaml")
src = json.loads((MM / "views" / "neutral.view.json").read_text())
xerrs = []
view = expand(src, MM / "views", xerrs)
check("the neutral view expands and is valid", xerrs == [] and validate_view(d, view) == [])
bad = json.loads(json.dumps(src))
for c in bad["components"]:
    if c["id"] == "guessScore":
        c["formatString"] = "black ${blak}"
    if c["id"] == "submit":
        c["action"]["event"]["name"] = "Send"
    if c["id"] == "pRed":
        c["on"]["press"]["event"]["context"]["colour"] = "purple"
xerrs = []
errs = "\n".join(validate_view(d, expand(bad, MM / "views", xerrs)) + xerrs)
check("view: misspelt field is reported", "${blak}" in errs)
check("view: undeclared event is reported", "'Send'" in errs)
check("view: payload of the wrong type is reported", "purple" in errs)

# 7. User-defined view components: inputs and events are checked at each use.
bad = json.loads(json.dumps(src))
for c in bad["components"]:
    if c["id"] == "pGreen":
        c["colur"] = "green"                       # misspelt input
    if c["id"] == "pBlue":
        del c["on"]                                # press not wired
    if c["id"] == "pYellow":
        c["on"]["tap"] = c["on"]["press"]          # an event ColourButton does not emit
    if c["id"] == "pWhite":
        c["enabled"] = "yes"                       # a string for a bool input
    if c["id"] == "draftPeg":
        c["size"] = {"@path": "/data/nope"}        # a binding to nothing
xerrs = []
errs = "\n".join(xerrs + validate_view(d, expand(bad, MM / "views", xerrs)))
check("view component: unknown input is reported", "no input 'colur'" in errs)
check("view component: unwired event is reported", "pBlue: ColourButton emits 'press' but this use does not wire it" in errs)
check("view component: undeclared event is reported", "does not emit 'tap'" in errs)
check("view component: literal of the wrong type is reported", "input 'enabled' of ColourButton takes a bool" in errs)
check("view component: a bound input is checked after expansion", "'/data/nope' does not exist" in errs)
bad = json.loads(json.dumps(src))
bad["components"][0]["visible"] = {"@path": "/state/Playing", "map": ["x"]}
check("view: a map that is not an object is reported", "a map is an object" in "\n".join(
    validate_view(d, expand(bad, MM / "views", []))))

# 7c. TextField (an opaque leaf): its action must pass its text, and only a TextField may.
ED = ROOT / "specs" / "editor"
d = ComponentDef(ED / "editor.yaml")
src = json.loads((ED / "views" / "neutral.view.json").read_text())
check("the editor's view is valid", validate_view(d, expand(src, ED / "views", [])) == [])
bad = json.loads(json.dumps(src))
for c in bad["components"]:
    if c["id"] == "area":
        c["action"]["event"]["context"] = {"text": "fixed"}          # does not pass its text
    if c["id"] == "query":
        c["textFieldType"] = "richText"
    if c["id"] == "bUndo":
        c["action"]["event"] = {"name": "Edit", "context": {"text": {"@value": True}}}
    if c["id"] == "fileName":
        c["action"]["event"]["name"] = "Choose"                     # Pick has no field `text`
errs = "\n".join(validate_view(d, expand(bad, ED / "views", [])))
check("TextField: an action without {'@value': true} is reported", "area: a TextField's action passes its text" in errs)
check("TextField: an unknown textFieldType is reported", "query: textFieldType" in errs)
check("TextField: {'@value': true} outside a TextField is reported", "bUndo: {'@value': true} belongs in the action of a TextField" in errs)
check("TextField: the text into a payload without that field is reported", "fileName: action context does not fit the 'Choose' payload" in errs)

# 7a. Canvas: its shape bindings are read from each item; its events carry the pointer {x, y}.
DR = ROOT / "specs" / "drawing"
dd = ComponentDef(DR / "drawing.yaml")
bad = json.loads((DR / "views" / "neutral.view.json").read_text())
for c in bad["components"]:
    if c["id"] == "canvas":
        c["shapes"]["w"] = {"@path": "width"}                       # not a field of the items
        c["shapes"]["colour"] = "red"                               # not a shape key
        c["move"]["event"]["name"] = "Delete"                       # its payload has no x, y
        c["press"]["event"]["context"] = {"x": 1}                   # the payload is the pointer
    if c["id"] == "delete":
        c["move"] = {"event": {"name": "Move"}}                     # only a Canvas has move
errs = "\n".join(validate_view(dd, bad))
check("canvas: a shape binding is resolved in the items", "shape path 'width' does not exist" in errs)
check("canvas: an unknown shape key is reported", "Canvas shapes have no 'colour'" in errs)
check("canvas: an event without x and y is reported", "the 'Delete' payload has no int fields x and y" in errs)
check("canvas: a context on a canvas event is reported", "a Canvas event has no context" in errs)
check("canvas: move outside a Canvas is reported", "delete: `shapes`, `press` and `move` belong on a Canvas" in errs)

# 7b. History: entering through it restores what was left; `clear` forgets it.
W = ROOT / "specs" / "watch" / "watch.yaml"
rt = Runtime(W)
rt.send("Battery.inserted", {}, "port:Battery")
for e in ["aDown", "aUp", "dDown", "dUp", "aDown", "aUp", "aDown", "aUp", "aDown", "aUp", "aDown", "aUp", "aDown", "aUp"]:
    rt.send(e)                                   # alarm 1 on, round the displays, back to alarm 1
check("shallow history restores alarm1.on", rt.is_in(rt.root, "Alarm1On"))
rt.send("Battery.weakens", {}, "port:Battery")
rt.send("Battery.dies", {}, "port:Battery")
rt.send("Battery.inserted", {}, "port:Battery")
rt.send("aDown")
check("clear (clh) forgets it: a new battery shows alarm1.off", rt.is_in(rt.root, "Alarm1Off"))
src = (W.parent / "watch.yaml").read_text().replace("aDown: {to: Alarm1, history: true}", "aDown: {to: Wait, history: true}")
tmp = W.parent / "_bad_history.yaml"
tmp.write_text(src)
try:
    ComponentDef(tmp)
    check("history: true on a target without history is rejected", False)
except SpecError as e:
    check("history: true on a target without history is rejected", "needs a target that declares history" in str(e))
finally:
    tmp.unlink()

# 8. Every view-model of every golden script fits the component's view contract.
from jsonschema import Draft202012Validator  # noqa: E402
from referencing import Registry, Resource  # noqa: E402
from rcm.contract import contract  # noqa: E402
from rcm.runtime import load_yaml  # noqa: E402
from rcm.view import PreviewRuntime  # noqa: E402


def contracts(cd, out):
    out[f"{cd.name}.view-contract.json"] = contract(cd)
    for ch in cd.children_defs.values():
        contracts(ch, out)
    return out


for spec in sorted((ROOT / "specs").glob("*/*.yaml")):
    if spec.stem != spec.parent.name:
        continue                                  # workouts and simulators are components, not apps with scripts
    cd = ComponentDef(spec)
    cs = contracts(cd, {})
    on_disk = {f.name: json.loads(f.read_text()) for f in (spec.parent / "contract").glob("*.json")}
    reg = Registry().with_resources([(k, Resource.from_contents(v)) for k, v in cs.items()])
    val = Draft202012Validator(cs[f"{cd.name}.view-contract.json"], registry=reg)
    n = bad_frames = 0
    for script in sorted((spec.parent / "scripts").glob("*.yaml")):
        rt = PreviewRuntime(spec)
        for step in load_yaml(script.read_text()) or []:
            if "view" in step:
                rt.send(step["view"], step.get("with"), "view")
            elif "port" in step:
                rt.send(step["port"], step.get("with"), "port:" + step["port"].split(".")[0])
            elif "advance" in step:
                rt.advance(step["advance"])
        n += len(rt.frames)
        bad_frames += sum(1 for f in rt.frames if not val.is_valid(f["vm"]))
    check(f"{cd.name}: the checked-in view contract is up to date", all(on_disk.get(k) == v for k, v in cs.items()))
    check(f"{cd.name}: all {n} view-models fit the view contract", n > 0 and bad_frames == 0)

# 9. Nesting a flat statechart (rcm/nest.py, content/22-flat-to-nested.md).
import copy  # noqa: E402
from rcm.nest import NestError, dump, nest, same_behaviour  # noqa: E402


def nested_file(src, spec, name):
    dst = src.with_name(f".{src.stem}.{name}.yaml")      # next to the flat spec: same implementation paths
    dst.write_text(dump(spec, src.read_text()))
    return dst


fw, fws = F / "flatwatch.yaml", F / "flatwatch-script.yaml"
fl, fls = F / "flatlift.yaml", F / "flatlift-script.yaml"
tmp = []
try:
    out, rec, rejected, _ = nest(load_yaml(fw.read_text()))
    groups = {frozenset(r["members"]) for r in rec.values()}
    check("nest: the flat watch gets Update, Alarm1, Update1 and Chime, and Date with Update (C1, C4)", groups == {
        frozenset(x.split()) for x in ["Date UpdateSec UpdateMin UpdateHr", "UpdateSec UpdateMin UpdateHr",
                                       "Alarm1Off Alarm1On", "Update1Hr Update1Min", "ChimeOff ChimeOn"]})
    check("nest: {Time, Date} is rejected because it crosses a higher-scoring group, so the result is not unique",
          [sorted(h) for h, _, _ in rejected] == [["Date", "Time"]])
    check("nest: no timer moves to a group whose members move between each other (L4)",
          all(not r["moved"] and r["refused"] for r in rec.values() if len(r["members"]) > 1 and r["lifted"]))
    tmp.append(nested_file(fw, out, "auto"))
    check("nest: the nested watch gives the same trace as the flat one", same_behaviour(fw, tmp[-1], fws)[1] is None)

    names = {"Regular": "Time Date", "Update": "UpdateSec UpdateMin UpdateHr",
             "Out": "Alarm1Off Alarm1On Update1Hr Update1Min ChimeOff ChimeOn", "Alarm1": "Alarm1Off Alarm1On",
             "Update1": "Update1Hr Update1Min", "Chime": "ChimeOff ChimeOn"}
    out, rec, _, _ = nest(load_yaml(fw.read_text()), {g: m.split() for g, m in names.items()})
    check("nest: groups given by hand are kept; Out is cosmetic, its timer stays on the leaves",
          not rec["Out"]["lifted"] and not rec["Out"]["moved"] and rec["Regular"]["guards"] == 1)
    tmp.append(nested_file(fw, out, "named"))
    check("nest: the watch nested by hand gives the same trace", same_behaviour(fw, tmp[-1], fws)[1] is None)

    try:
        nest(load_yaml(fw.read_text()), {"Regular": ["Time", "Date"], "Idle": ["Date", "UpdateSec"]})
        check("nest: crossing groups given by hand are refused", False)
    except NestError as e:
        check("nest: crossing groups given by hand are refused", "overlap" in str(e))
    try:
        nest(load_yaml((ROOT / "specs/watch/watch.yaml").read_text()))
        check("nest: a statechart that is already nested is refused", False)
    except NestError as e:
        check("nest: a statechart that is already nested is refused", "not flat" in str(e))

    out, rec, _, _ = nest(load_yaml(fl.read_text()))
    g = out["root"]["states"]["G1"]
    check("nest: the timer and the entry action move to {B, C}: nothing moves between them (L4)",
          g.get("after") == {"ms": 1000, "to": "A"} and g.get("entry") == "ping")
    check("nest: z is not lifted: the shared branch is not the last of B's list (L2)", "z" not in g.get("on", {}))
    tmp.append(nested_file(fl, out, "auto"))
    check("nest: the lifted timer and entry give the same trace", same_behaviour(fl, tmp[-1], fls)[1] is None)

    bad = copy.deepcopy(out)                              # break L2 by hand: lift B's first z branch anyway
    bad["root"]["states"]["G1"]["on"]["z"] = {"if": "hot", "to": "A"}
    bad["root"]["states"]["G1"]["states"]["B"]["on"]["z"] = {"do": "mark"}
    del bad["root"]["states"]["G1"]["states"]["C"]["on"]
    tmp.append(nested_file(fl, bad, "bad-l2"))
    check("nest: a lift against L2, made by hand, is caught by the trace comparison",
          same_behaviour(fl, tmp[-1], fls)[1] is not None)
    out, _, _, _ = nest(load_yaml(fw.read_text()))
    bad = copy.deepcopy(out)                              # break L4 by hand: move Alarm1's timers up to its group
    g3 = bad["root"]["states"]["G3"]
    g3["after"] = {"ms": 120000, "to": "Time"}
    for leaf in g3["states"].values():
        del leaf["after"]
    tmp.append(nested_file(fw, bad, "bad-l4"))
    check("nest: a timer moved against L4, made by hand, is caught by the trace comparison",
          same_behaviour(fw, tmp[-1], fws)[1] is not None)

    import contextlib, io  # noqa: E401,E402
    from rcm.nest import main as nest_main  # noqa: E402
    tmp.append(fl.with_name(f".{fl.stem}.unchecked.yaml"))
    with contextlib.redirect_stdout(io.StringIO()) as said:
        code = nest_main([str(fl), "-o", str(tmp[-1])])
    check("nest: with no script to replay, the tool says the nesting is unchecked and exits with status 3",
          code == 3 and "UNCHECKED" in said.getvalue())

    bj = ROOT / "specs/blackjack/blackjack.yaml"
    out, rec, _, _ = nest(load_yaml(bj.read_text()))
    tmp.append(nested_file(bj, out, "auto"))
    check("nest: flat Blackjack has nothing to nest, and its nine scripts give the same traces",
          not rec and all(same_behaviour(bj, tmp[-1], s)[1] is None
                          for s in sorted((bj.parent / "scripts").glob("*.yaml"))))
finally:
    for t in tmp:
        t.unlink(missing_ok=True)

# 10. Classifying a component (rcm/classify.py, content/23-structure.md).
from rcm.classify import classify  # noqa: E402

C = F / "classify"
r = classify(ROOT / "specs/blackjack/blackjack.yaml", sorted((ROOT / "specs/blackjack/scripts").glob("*.yaml")))
check("classify: Blackjack has 4 modes over 5 configurations; WaitingForDeal and RoundOver are one mode",
      (r["modes"], r["configurations"]) == (4, 5) and r["merges"][0][2] == ["RoundOver", "WaitingForDeal"])
check("classify: Blackjack shows no span and no cross", not r["spans"] and not r["crosses"])
r = classify(fw, [fws])
check("classify: in the flat watch every timer restarts with its leaf, so there is no span", not r["spans"])
tmp = []
try:
    out, _, _, _ = nest(load_yaml(fw.read_text()))
    tmp.append(nested_file(fw, out, "classify"))
    rn = classify(tmp[-1], [fws])
    check("classify: nesting changes neither the modes nor the witnesses",
          (rn["modes"], rn["configurations"], rn["spans"]) == (r["modes"], r["configurations"], r["spans"]))
finally:
    for t_ in tmp:
        t_.unlink(missing_ok=True)
r = classify(fl, [fls])
check("classify: a group timer with no moves between its members is no span", not r["spans"])
r = classify(ROOT / "specs/editor/editor.yaml", [C / "editor-span.yaml"])
check("classify: the editor's typing timer outlives opening the find bar: not flat",
      ("", "Typing", 0) in r["spans"] and not r["crosses"])
r = classify(ROOT / "specs/mail/mail.yaml", [C / "mail-cross.yaml"])
check("classify: Retry and Refresh cancel the mail client's two timers either way round: a cross",
      (("", "Failed", 0), ("", "Fresh", 0)) in r["crosses"])
r = classify(ROOT / "specs/hmi/hmi.yaml", sorted((ROOT / "specs/hmi/scripts").glob("*.yaml")))
check("classify: the HMI's login timer outlives signing in (a span), and its 22 configurations are 22 modes",
      ("", "Login", 0) in r["spans"] and r["modes"] == r["configurations"] == 22)

# 11. Functions are pure, and timer durations are literals (content/23-structure.md, Ports and time).
P = F / "purity"
try:
    ComponentDef(P / "impure.yaml")
    check("purity: an action module that reads the clock is rejected", False)
except SpecError as e:
    m = str(e)
    check("purity: an action module that reads the clock is rejected",
          "imports 'time'" in m and "'global' keeps state between calls" in m
          and "reads the wall clock (datetime.datetime.now)" in m and "imports 'datetime'" not in m)
try:
    ComponentDef(P / "computed-after.yaml")
    check("purity: a timer duration computed from data is rejected", False)
except SpecError as e:
    check("purity: a timer duration computed from data is rejected", "`after: ms` must be a positive whole" in str(e))
from rcm.runtime import impurities  # noqa: E402
clean = [q for q in sorted(ROOT.glob("specs/*/*.py")) + sorted(F.glob("*.py")) if impurities(q)]
check("purity: every function module in the repository passes the scan", not clean)

# 12. now(): the wall-clock time of the current step (content/07-notation.md).
from rcm.runtime import start_clock  # noqa: E402
K = F / "clock"


def play(spec, script):
    steps = load_yaml(script.read_text())
    rt = Runtime(spec, clock=start_clock(steps))
    for st in steps:
        if "clock" in st:
            rt.set_clock(st["clock"])
        elif "view" in st:
            rt.send(st["view"], st.get("with"), "view")
        elif "advance" in st:
            rt.advance(st["advance"])
    return rt


rt = play(K / "reminder.yaml", K / "reminder-script.yaml")
tr = rt.trace
check("now(): a script's first `clock` step sets the start date, and every step records its wall time",
      tr[0]["wall"] == "2026-12-19T09:30:00Z" and all("wall" in s_ for s_ in tr))
check("now(): every function in one step sees the same time (Create's action and Waiting's entry)",
      tr[1]["changed"][""] == {"created": "2026-12-19T09:30:00Z", "entered": "2026-12-19T09:30:00Z"})
check("now(): a guard compares a stored Timestamp with now(); not yet due, so Check does nothing",
      tr[3]["event"] == "Check" and tr[3]["config"][""] == ["Waiting"])
check("now(): a clock jump does not move timers: Waiting's timer fires 60 s after entry, at the new wall time",
      tr[4]["event"] == "after Waiting" and tr[4]["t"] == 60000
      and tr[4]["changed"][""]["ticked"] == "2027-01-01T08:00:30Z")
check("now(): after the jump the reminder is overdue", rt.is_in(rt.root, "Overdue"))
check("now(): replaying the script gives the same trace", play(K / "reminder.yaml", K / "reminder-script.yaml").trace == tr)
rt = Runtime(K / "stamp.yaml")
rt.send("Note")
rt.advance(86_400_000)
rt.send("Note")
check("now(): a Python function gets a UTC datetime; a stored one is kept as RFC 3339; without a clock, "
      "the wall clock starts at the Unix epoch and traces leave it out",
      rt.data()["log"] == ["1970-01-01T00:00:00Z", "1970-01-01", "1970-01-02T00:00:00Z", "1970-01-02"]
      and "wall" not in rt.trace[-1])

# 13. Topology: entry and exit structure of a flat statechart (rcm/topology.py, content/24-topology.md).
import random  # noqa: E402
from rcm import topology as topo  # noqa: E402

T = F / "topology"
r = topo.analyse(load_yaml((T / "form.yaml").read_text()), candidates={
    "H1": {"Work": ["A1", "A2", "B"], "Form": ["A1", "A2"]}, "H4": {"Work": ["A1", "A2", "B"]}})
check("topology: cancel is universal and returns to rest, so it is left out of the entry analysis",
      [(u["target"], u["returns_to_rest"]) for u in r["universal"]] == [("R", True)])
check("topology: the dominator regions below R are {A1, A2} (door A1) and {B}",
      [(g["door"], g["members"]) for g in r["regions"]] == [("A1", ["A1", "A2"]), ("B", ["B"])])
cost = {c["name"]: (tuple(c["cost"][k] for k in ("placements", "entry_leaks", "depth")), c["pareto"])
        for c in r["candidates"]}
check("topology: the worked example's costs (flat 9/0/0, H2 = dominators 8/0/1, H4 7/1/1, H1 7/1/2)",
      cost["flat"][0] == (9, 0, 0) and cost["dominators"][0] == (8, 0, 1)
      and cost["H4"][0] == (7, 1, 1) and cost["H1"][0] == (7, 1, 2))
check("topology: H4 beats H1 on every cost, so H1 is not in the Pareto set; flat, H2 and H4 are",
      not cost["H1"][1] and cost["H4"][1] and cost["dominators"][1] and cost["flat"][1])
r = topo.analyse(load_yaml((T / "cross.yaml").read_text()))
check("topology: crossing carrier sets that shadowing resolves (X1): e -> X widens over L3, whose e -> Y shadows it",
      r["crossings"]["count"] == 1 and r["crossings"]["shown"][0]["widen"] == "a")
r = topo.analyse(load_yaml(fw.read_text()))
cost = {c["name"]: c for c in r["candidates"]}
check("topology: in the flat watch, rcm nest's groups and the dominator regions are a trade-off "
      "(fewer placements against no entry leaks), and both are in the Pareto set",
      cost["rcm nest"]["cost"]["placements"] < cost["dominators"]["cost"]["placements"]
      and cost["dominators"]["cost"]["entry_leaks"] == 0 < cost["rcm nest"]["cost"]["entry_leaks"]
      and cost["rcm nest"]["pareto"] and cost["dominators"]["pareto"])


def brute_dominates(succ, root, d, m):
    """d dominates m: m can't be reached from root once d is removed."""
    if d == m or d == root:
        return True
    seen, todo = {root}, [root]
    while todo:
        for y in succ[todo.pop()]:
            if y != d and y not in seen:
                seen.add(y)
                todo.append(y)
    return m not in seen


rng = random.Random(7)
agree = e1 = lossless = True
for trial in range(150):
    n = rng.randint(2, 12)
    edges = {(rng.randrange(n), rng.randrange(n)) for _ in range(rng.randint(1, 3 * n))}
    succ = topo.successors(edges)
    idom = topo.dominators(succ, 0)
    kids = topo.children_of(idom, 0)
    for m in idom:
        anc, x = {m, 0}, m
        while x != 0:
            x = idom[x]
            anc.add(x)
        agree &= all((d in anc) == brute_dominates(succ, 0, d, m) for d in idom)
    for d in idom:
        sub = topo.subtree(kids, d)
        e1 &= all(b == d for a, b in edges if a in idom and a not in sub and b in sub)   # E1, part 1
        local = topo.successors({(a, b) for a, b in edges if a in sub and b in sub})
        li = topo.dominators(local, d)
        lossless &= set(li) == sub and all(li[x] == idom[x] for x in sub if x != d)       # recursion
check("topology: the dominator algorithm agrees with brute force on 150 random graphs", agree)
check("topology: every dominator subtree is entered only through its door (E1, part 1)", e1)
check("topology: the dominator tree of a subtree, rooted at its door, is the restriction of the whole tree", lossless)
succ = topo.successors({("r", "a"), ("r", "b"), ("a", "b"), ("b", "a")})
idom = topo.dominators(succ, "r")
check("topology: r->a, r->b, a<->b: no member of the cycle dominates the other (irreducible)",
      idom["a"] == "r" and idom["b"] == "r")


def random_flat(seed, n=30):
    rg = random.Random(seed)
    names = [f"S{i}" for i in range(n)]
    states = {}
    for i, nm in enumerate(names):
        on = {f"e{j}": {"to": rg.choice(names[max(0, i - 4):i + 8])} for j in range(rg.randint(1, 3))}
        if i > 2:
            on["quit"] = {"to": "S1"}
        states[nm] = {"on": on}
    return {"component": "Random", "data": {}, "events": {**{f"e{j}": {} for j in range(3)}, "quit": {}},
            "root": {"initial": "S0", "states": states}}


zero = True
for seed in range(12):
    rr = topo.analyse(random_flat(seed), rest="S1")
    dom = next(c for c in rr["candidates"] if c["name"] == "dominators")
    zero &= "cost" in dom and dom["cost"]["entry_leaks"] == 0
check("topology: dominator groups never leak (E1), even with unreachable states and start-up edges", zero)

sys.exit(0 if ok else 1)
