"""Checks of the graph export and the model views. Run: python3 tests/test_viz.py [--browser]

--browser also opens every generated page in Chromium (needs node and playwright) and clicks
through every view, failing on any script error."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rcm.viz.graph import graph, detail, reads_writes  # noqa: E402
from rcm.runtime import ComponentDef  # noqa: E402
from rcm.viz import find_specs, model, page  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ok = True


def check(name, cond):
    global ok
    print(("ok   " if cond else "FAIL ") + name)
    ok &= bool(cond)


# 1. Reads and writes, from a CEL body and from contract text.
F = ["draft", "guesses", "secret", "outbox", "results", "reps"]
r, w, src = reads_writes({"kind": "action", "cel": '{"draft": d.draft + [ev.colour]}'}, F)
check("cel action: reads draft, writes draft", (r, w, src) == (["draft"], ["draft"], "cel"))
r, w, _ = reads_writes({"kind": "action", "cel": '{"outbox": d.outbox + [Batch{sets: d.results}]}'}, F)
check("cel action: a nested map's keys are not writes", (r, w) == (["outbox", "results"], ["outbox"]))
r, w, _ = reads_writes({"kind": "guard", "cel": "d.reps >= props.program.reps"}, F)
check("cel guard: reads only, props are not data", (r, w) == (["reps"], []))
r, w, src = reads_writes({"kind": "action", "contract": "draft := draft without its last element"}, F)
check("contract action: draft := draft ... reads and writes draft", (r, w, src) == (["draft"], ["draft"], "contract"))
r, w, _ = reads_writes({"kind": "action", "contract": "results := ev.log"}, F)
check("contract action: x := ev.y writes x and does not read it", (r, w) == ([], ["results"]))
r, w, _ = reads_writes({"kind": "payload", "contract": "-> {results: the sets of every batch in the outbox}"}, F)
check("contract payload: a key name is not a read", (r, w) == (["outbox"], []))

# 2. The graph holds every branch of every spec, and every link points at something that exists.
for spec in sorted(ROOT.glob("specs/*/*.yaml")):
    d = ComponentDef(spec)
    g = graph(spec, d)
    c = g["components"][d.name]
    n = sum(sum(len(bs) for bs in s.on.values()) + len(s.after) + len(s.always) + bool(s.entry) + bool(s.exit)
            for s in d.nodes.values())
    names = {s["name"] for s in c["states"]}
    evs = {e["name"] for e in c["events"]}
    fns = {f["name"] for f in c["functions"]}
    fields = {f["name"] for f in c["data"]}
    good = (len(c["transitions"]) == n
            and all(t["source"] in names and (t["target"] is None or t["target"] in names) for t in c["transitions"])
            and all(t["event"] in evs for t in c["transitions"] if t["trigger"] in ("view", "port", "internal", "child"))
            and all(set(t["functions"]) <= fns and set(t["reads"]) | set(t["writes"]) <= fields for t in c["transitions"])
            and len({t["id"] for t in c["transitions"]}) == len(c["transitions"]))
    check(f"{spec.relative_to(ROOT)}: {n} transitions, all links resolve", good)

# 3. Detailed traces replay every golden trace exactly and name the transition behind every firing.
for spec in find_specs(ROOT / "specs"):
    bad, steps = [], 0
    for script in sorted((spec.parent / "scripts").glob("*.yaml")):
        got = detail(spec, script)
        gold = [json.loads(x) for x in (spec.parent / "golden" / f"{script.stem}.jsonl").read_text().splitlines()]
        if [{k: v for k, v in s.items() if k not in ("msgs", "active")} for s in got] != gold:
            bad.append(script.stem)
        if any(m["k"] == "fire" and not m["t"] for s in got for m in s["msgs"]):
            bad.append(script.stem + " (unnamed firing)")
        steps += len(got)
    check(f"{spec.parent.name}: detailed traces match the golden traces ({steps} steps)", not bad and steps > 0)

# 4. A page is self-contained and carries the model.
m = model(ROOT / "specs/hmi/hmi.yaml")
html = page(m)
data = json.loads(re.search(r'<script id="model" type="application/json">(.*?)</script>', html, re.S).group(1).replace("<\\/", "</"))
check("hmi page: carries the graph of both components and six traces",
      set(data["graph"]["components"]) == {"Machine", "Workout"} and len(data["traces"]) == 6)
check("hmi page: loads nothing but fonts", not re.search(r'<script[^>]+src=|<link[^>]+stylesheet[^>]+href="(?!https://fonts)', html))

# 5. The generated pages and graphs in the repository are up to date.
with tempfile.TemporaryDirectory() as tmp:
    subprocess.run([sys.executable, "-m", "rcm", "viz-all", "specs", f"{tmp}/viz", "--graphs", f"{tmp}/graphs"],
                   cwd=ROOT, check=True, capture_output=True)
    for sub, there in (("viz", ROOT / "viz"), ("graphs", ROOT / "content/graphs")):
        stale = [f.name for f in Path(tmp, sub).iterdir() if not (there / f.name).exists() or (there / f.name).read_text() != f.read_text()]
        check(f"{there.relative_to(ROOT)}/ is up to date (python3 -m rcm viz-all specs viz --graphs content/graphs)", not stale)

    # 6. Optional: every page in a real browser, every view, no script errors.
    if "--browser" in sys.argv:
        if not shutil.which("node"):
            check("browser check: node is installed", False)
        else:
            js = Path(tmp, "views.js")
            js.write_text(r"""
const {chromium}=require('playwright');
(async()=>{const b=await chromium.launch();const p=await b.newPage({viewport:{width:1400,height:900}});const out={};
for(const f of process.argv.slice(2)){const errs=[];p.removeAllListeners('pageerror');p.on('pageerror',e=>errs.push(e.message));
 for(const v of ['chart','sequence','table','ports','data','region','cards','chart&trace=0&step=3','chart&sel=kind:p','table&sel=kind:e']){
  await p.goto('file://'+f+'#view='+v);await p.reload();await p.waitForTimeout(100);
  const els=await p.$$('#view [data-k]');for(let i=0;i<els.length;i+=Math.max(1,Math.floor(els.length/8)))await els[i].click({force:true}).catch(()=>{});}
 out[f]=errs;}
console.log(JSON.stringify(out));await b.close()})()""")
            pages = [str(p) for p in Path(tmp, "viz").glob("*.html") if p.name != "index.html"]
            r = subprocess.run(["node", str(js), *pages], capture_output=True, text=True)
            try:
                res = json.loads(r.stdout.strip().splitlines()[-1])
            except Exception:
                res = None
                print(r.stderr[-2000:])
            check("browser check ran", res is not None)
            for f, errs in (res or {}).items():
                check(f"{Path(f).name}: every view draws and reacts to clicks without a script error", not errs)
                for e in errs[:3]:
                    print("     " + e)

sys.exit(0 if ok else 1)
