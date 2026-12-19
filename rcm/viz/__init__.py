"""Model visualizations: one self-contained HTML page per spec, drawn from the graph export.

    python3 -m rcm viz SPEC.yaml OUT.html [--scripts GLOB ...] [--title TEXT]
    python3 -m rcm viz SPEC.yaml OUT.json --json       the same model, as data, for another page
    python3 -m rcm viz-all [SPECS_DIR] [OUT_DIR] [--graphs DIR]
                                                     one page per specs/<name>/<name>.yaml, an index page,
                                                     and (with --graphs) each spec's graph as <name>.json

By default the page carries a detailed trace of every script in the spec's scripts/ folder
(SPEC_DIR/scripts/*.yaml) when SPEC is the main spec of its folder (specs/<name>/<name>.yaml).
The page needs no server and no libraries: open it from disk or publish it as it is.
"""
import glob
import json
from pathlib import Path

from .graph import graph, detail

HERE = Path(__file__).resolve().parent


def default_scripts(spec):
    spec = Path(spec)
    if spec.stem != spec.parent.name:
        return []
    return sorted(str(p) for p in (spec.parent / "scripts").glob("*.yaml"))


def model(spec, scripts=None, title=None):
    g = graph(spec)
    scripts = default_scripts(spec) if scripts is None else scripts
    traces = []
    for sc in scripts:
        doc = (Path(sc).read_text().splitlines() or [""])[0].lstrip("# ").strip()
        steps = [{k: v for k, v in st.items() if k not in ("active", "history")} for st in detail(spec, sc)]
        traces.append({"name": Path(sc).stem + (f": {doc}" if doc else ""), "script": str(sc), "steps": steps})
    root = g["components"][g["root"]]
    sub = root.get("doc") or ""
    return {"title": title or f"{g['root']}: the model", "subtitle": sub, "spec": str(spec), "graph": g, "traces": traces}


def page(m, extra_js="", extra_css=""):
    """The page. extra_js runs before the viewer and may set window.RCM_EXT (see viewer.js), as the
    compare page does (rcm/viz/compare.py)."""
    data = json.dumps(m, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    t = (HERE / "template.html").read_text()
    js = (extra_js + "\n" if extra_js else "") + (HERE / "viewer.js").read_text()
    css = (HERE / "viewer.css").read_text() + ("\n" + extra_css if extra_css else "")
    return (t.replace("__TITLE__", m["title"].replace("&", "&amp;").replace("<", "&lt;"))
             .replace("__CSS__", css)
             .replace("__JS__", js)
             .replace("__MODEL__", data))


def main(args):
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]
    scripts, title = None, None
    if "--title" in args:
        i = args.index("--title")
        title = args[i + 1]
        args = args[:i] + args[i + 2:]
    if "--scripts" in args:
        i = args.index("--scripts")
        rest = args[i + 1:]
        args = args[:i]
        scripts = sorted({p for g in rest for p in glob.glob(g)})
    spec, out = args[0], Path(args[1])
    m = model(spec, scripts, title)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(m, ensure_ascii=False, indent=None) + "\n" if as_json else page(m))
    n = sum(len(c["transitions"]) for c in m["graph"]["components"].values())
    print(f"wrote {out}: {len(m['graph']['components'])} component(s), {n} transitions, {len(m['traces'])} trace(s)")
    return 0


def find_specs(specs_dir):
    """Every main spec: SPECS_DIR/<name>/<name>.yaml. Simulators and nested components are drawn
    inside the spec that uses them, so they get no page of their own."""
    return sorted(p / f"{p.name}.yaml" for p in Path(specs_dir).iterdir() if (p / f"{p.name}.yaml").exists())


def main_all(args):
    graphs = None
    if "--graphs" in args:
        i = args.index("--graphs")
        graphs = Path(args[i + 1])
        args = args[:i] + args[i + 2:]
    specs_dir = Path(args[0]) if args else Path("specs")
    out = Path(args[1]) if len(args) > 1 else Path("viz")
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for spec in find_specs(specs_dir):
        m = model(spec)
        name = spec.stem
        (out / f"{name}.html").write_text(page(m))
        if graphs:
            graphs.mkdir(parents=True, exist_ok=True)
            (graphs / f"{name}.json").write_text(json.dumps(m["graph"], indent=1, ensure_ascii=False) + "\n")
        comps = m["graph"]["components"]
        rows.append((name, m["graph"]["root"], m["subtitle"], len(comps),
                     sum(len(c["states"]) - 1 for c in comps.values()), sum(len(c["transitions"]) for c in comps.values()),
                     len({p["name"] for c in comps.values() for p in c["ports"]}), len(m["traces"])))
        print(f"wrote {out / (name + '.html')}")
    esc = lambda t: str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    items = "".join(f'<tr><td><a href="{esc(n)}.html">{esc(r)}</a></td><td>{esc(d)}</td><td>{c}</td><td>{s}</td><td>{t}</td><td>{p}</td><td>{tr}</td></tr>'
                    for n, r, d, c, s, t, p, tr in rows)
    css = (HERE / "viewer.css").read_text()
    (out / "index.html").write_text(f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Model views</title><style>{css}
table{{border-collapse:collapse;width:100%;font-size:14.5px}}th,td{{text-align:left;vertical-align:top;padding:8px 10px;border-bottom:1px solid var(--line)}}th{{color:var(--mute)}}</style></head>
<body><header class="top"><h1>Model views</h1><p>One page per spec, generated by <code>python3 -m rcm viz-all</code>. Each page draws every primitive of the model: the statechart with its transitions, ports, data and nested components, and the golden traces as sequence diagrams.</p></header>
<main class="view"><div style="overflow:auto"><table><thead><tr><th>Model</th><th>What it is</th><th>Components</th><th>States</th><th>Transitions</th><th>Ports</th><th>Traces</th></tr></thead><tbody>{items}</tbody></table></div></main></body></html>
""")
    print(f"wrote {out / 'index.html'} ({len(rows)} models)")
    return 0
