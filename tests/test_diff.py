"""Checks of rcm diff (rcm/viz/diff.py, rcm/viz/compare.py). Run: python3 tests/test_diff.py [--browser]

The door in tests/fixtures/diff/v1 and v2 makes every kind of change once. --browser also opens the
compare pages in Chromium (needs node and playwright), clicks through every view, flicks the versions
and plays the morph, failing on any script error."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rcm.viz.graph import graph  # noqa: E402
from rcm.viz.diff import diff_graphs, outline  # noqa: E402
from rcm.viz.compare import compare, page  # noqa: E402
from rcm.viz import find_specs  # noqa: E402

ok = True


def check(name, cond):
    global ok
    print(("ok   " if cond else "FAIL ") + name)
    ok &= bool(cond)


def has(changes, kind, op, name=None, text=None):
    return any(r["kind"] == kind and r["op"] == op and (name is None or r["name"] == name)
               and (text is None or text in r["text"]) for r in changes)


# 1. A version compared with itself has no changes, for every spec.
for spec in find_specs(ROOT / "specs"):
    g = graph(spec)
    d = diff_graphs(g, g)
    check(f"{spec.parent.name}: no changes against itself", not d["changes"] and outline(d) == "No changes.\n")

# 2. The door: every kind of change, named once.
V1, V2 = ROOT / "tests/fixtures/diff/v1/door/door.yaml", ROOT / "tests/fixtures/diff/v2/door/door.yaml"
m = compare(V1, V2, label_old="v1", label_new="v2")
C = m["compare"]["changes"]
for kind, op, name, text, what in [
        ("state", "rename", "Opened", "Ajar renamed to Opened", "a renamed state"),
        ("state", "move", "Locked", "from Door into Shut", "a moved state"),
        ("state", "refine", "Shut", "now holds Idle and Locked", "an atomic state given children"),
        ("state", "refine", "Moving", "now holds Fast and Slow", "a second refinement"),
        ("state", "remove", "Broken", None, "a removed state"),
        ("state", "add", "Fast", None, "an added state"),
        ("transition", "reorder", None, "tried in a new order", "branches in a new order"),
        ("transition", "retarget", None, "Locked Unlock now goes to Idle", "a retargeted transition"),
        ("transition", "change", None, "after 2 s → after 3 s", "a timer of another length"),
        ("transition", "change", None, "target Broken → Shut", "a branch with new actions and target"),
        ("event", "rename", "Bump", "Kick renamed to Bump", "a renamed view event"),
        ("event", "add", "Ring", None, "an added view event"),
        ("command", "add", "Motor.brake", None, "an added port command"),
        ("field", "add", "bumps", None, "an added field"),
        ("function", "change", "count", "native body", "a native function whose body changed"),
        ("function", "add", "bump", None, "an added function"),
        ("contract", "add", None, "/state/Idle", "new state flags in the view contract")]:
    check(f"door: {what}", has(C, kind, op, name, text))
check("door: renaming Ajar is not also a removal and an addition",
      not has(C, "state", "remove", "Ajar") and not has(C, "state", "add", "Opened"))
check("door: an added port command breaks adapters, so the verdict is breaking",
      m["compare"]["summary"]["verdict"] == "breaking"
      and any(C[i]["name"] == "Motor.brake" for i in m["compare"]["summary"]["breaking"]))
check("door: the old state map covers each refined state with its children",
      m["compare"]["cmap"]["Door"]["Moving"] == ["Moving", "Fast", "Slow"] and m["compare"]["cmap"]["Door"]["Broken"] == [])

# 3. The union graph holds both versions and every link in it resolves.
u = m["graph"]["components"]["Door"]
names = {s["name"] for s in u["states"]}
fns = {f["name"] for f in u["functions"]}
fields = {f["name"] for f in u["data"]}
evs = {e["name"] for e in u["events"]}
check("union: removed and added states are both present", {"Broken", "Fast", "Opened"} <= names and "Ajar" not in names)
check("union: every transition's states, functions, fields and events exist",
      all(t["source"] in names and (t["target"] is None or t["target"] in names) and set(t["functions"]) <= fns
          and set(t["reads"]) | set(t["writes"]) <= fields
          and (t["trigger"] not in ("view", "port", "internal", "child") or t["event"] in evs) for t in u["transitions"]))
check("union: the old form of a changed transition is kept as a was: transition",
      any(t["id"].startswith("was:") and t.get("diff") == "was" for t in u["transitions"]))
check("union: transition ids are unique", len({t["id"] for t in u["transitions"]}) == len(u["transitions"]))
st = m["compare"]["status"]
check("status: every key names something in the union",
      all(k.split(":")[0] in ("s", "t", "e", "p", "f", "fn", "c", "v") for k in st)
      and all(k.split(":", 2)[2] in names for k in st if k.startswith("s:"))
      and all(k.split(":", 2)[2] in {t["id"] for t in u["transitions"]} for k in st if k.startswith("t:")))

# 4. Behaviour: the old run is named as in the union, and the versions part where they should.
tids = {t["id"] for t in u["transitions"]}
old = next(t for t in m["traces"] if t["version"] == "old")
check("old trace: every firing names a transition of the union",
      all(x["t"] in tids for s in old["steps"] for x in s.get("msgs") or [] if x["k"] == "fire"))
b = m["compare"]["behaviour"]["open"]
check("door: the first input already differs (count counts twice)", b["first"] == 0 and b["rows"][0]["verdict"] == "differ")
check("door: the script stops in the new version where Kick no longer exists, or runs on",
      all(r["verdict"] in ("same", "mapped", "differ", "error") for r in b["rows"]))
html = page(m)
check("door page: self-contained, carries the comparison",
      '"compare":' in html and not re.search(r'<script[^>]+src=', html) and "RCM_EXT" in html)

# 5. A spec against itself through the whole comparison: every input the same.
mm = compare(ROOT / "specs/mastermind/mastermind.yaml", ROOT / "specs/mastermind/mastermind.yaml")
check("mastermind against itself: no changes and every input the same",
      not mm["compare"]["changes"] and all(r["verdict"] == "same" for b in mm["compare"]["behaviour"].values() for r in b["rows"]))

# 6. The committed example is current (needs the git history it was made from).
EX = ROOT / "viz/diff"
have_history = subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", "83722b2^"], capture_output=True).returncode == 0
with tempfile.TemporaryDirectory() as tmp:
    if have_history:
        subprocess.run(["sh", "tools/diff-examples.sh", tmp], cwd=ROOT, check=True, capture_output=True)
        stale = [f.name for f in Path(tmp).iterdir() if not (EX / f.name).exists() or (EX / f.name).read_text() != f.read_text()]
        check("viz/diff/ is up to date (sh tools/diff-examples.sh)", not stale)
    else:
        print("skip viz/diff/ freshness: the git history of 83722b2 is not here (a shallow clone)")

    # 7. Optional: the pages in a real browser.
    if "--browser" in sys.argv:
        if not shutil.which("node"):
            check("browser check: node is installed", False)
        else:
            door = Path(tmp, "door.html")
            door.write_text(html)
            js = Path(tmp, "views.js")
            js.write_text(r"""
const {chromium}=require('playwright');
(async()=>{const b=await chromium.launch();const p=await b.newPage({viewport:{width:1400,height:900}});const out={};
for(const f of process.argv.slice(2)){const errs=[];p.removeAllListeners('pageerror');p.on('pageerror',e=>errs.push(e.message));
 for(const v of ['chart','chart&mode=before','chart&mode=after','sequence&trace=1','table','ports','data','region','cards','changes','behaviour','screens','screens&sflick=old','chart&sel=kind:changed']){
  await p.goto('file://'+f+'#view='+v);await p.reload();await p.waitForTimeout(120);
  const els=await p.$$('#view [data-k], #view [data-sel]');for(let i=0;i<els.length;i+=Math.max(1,Math.floor(els.length/6)))await els[i].click({force:true}).catch(()=>{});}
 await p.goto('file://'+f+'#view=chart');await p.reload();await p.click('#morph');await p.waitForTimeout(3200);
 const moved=await p.evaluate(()=>document.querySelector('[data-mode=after]')!==null);
 if(!moved)errs.push('no mode buttons after the morph');
 out[f]=errs;}
console.log(JSON.stringify(out));await b.close()})()""")
            pages = [str(door)] + [str(x) for x in EX.glob("*.html")]
            r = subprocess.run(["node", str(js), *pages], capture_output=True, text=True)
            try:
                res = json.loads(r.stdout.strip().splitlines()[-1])
            except Exception:
                res = None
                print(r.stderr[-2000:])
            check("browser check ran", res is not None)
            for f, errs in (res or {}).items():
                check(f"{Path(f).name}: every view, the flick and the morph run without a script error", not errs)
                for e in errs[:3]:
                    print("     " + e)

sys.exit(0 if ok else 1)
