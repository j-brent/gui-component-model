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

sys.exit(0 if ok else 1)
