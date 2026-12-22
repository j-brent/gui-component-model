"""Command line for the reference interpreter.

  python -m rcm check  SPEC.yaml                    validate and print the state tree
  python -m rcm run    SPEC.yaml SCRIPT.yaml        run a script, print the trace
  python -m rcm verify SPEC.yaml SCRIPT.yaml GOLDEN.jsonl [--update]
                                                    compare with (or rewrite) a golden trace
  python -m rcm all    [--update]                   verify every specs/*/scripts/*.yaml
  python -m rcm gen-qml SPEC.yaml VIEW OUT_DIR       generate a Python + QML app from a view
  python -m rcm gen-cpp SPEC.yaml VIEW OUT_DIR       generate a C++/QML app (CMake project)
  python -m rcm gen-egui SPEC.yaml VIEW OUT_DIR      generate a Rust + egui app (Cargo project)
      [--native MAP.json]                           (gen-qml) draw the named user-defined view components with
                                                    hand-written QML types instead of expanding them
      [--sim SIM.yaml]                              ... with a simulator component looped to the app's
                                                    ports in live mode, and its panel (rcm/loopback.py)
  python -m rcm live   SPEC.yaml SIM.yaml SCRIPT.yaml
                                                    play a live script against the simulator, print both traces
  python -m rcm preview SPEC.yaml SCRIPT.yaml OUT.json
                                                    record the view-model after every step
  python -m rcm contract SPEC.yaml [OUT_DIR]        write each component's view contract (JSON Schema)
  python -m rcm expand SPEC.yaml VIEW OUT.json      the view with user-defined view components expanded
  python -m rcm graph  SPEC.yaml [OUT.json]         every primitive of the spec and their links, as JSON
  python -m rcm viz    SPEC.yaml OUT.html [--scripts GLOB ...] [--title TEXT] [--json]
                                                    a self-contained page of model views: chart, sequence,
                                                    state x event, ports, data, region graph, interfaces
  python -m rcm viz-all [SPECS_DIR] [OUT_DIR] [--graphs DIR]
                                                    a page for every SPECS_DIR/<name>/<name>.yaml and an index
  python -m rcm compare SPEC.yaml MAP.yaml RECORDING.jsonl|FOLDER ... [--script OUT.yaml]
                                                    compare recordings of a real app with the model
                                                    (content/26-recordings.md; exit 1: a mismatch, 2: a
                                                    file that can't be used, 3: something not modelled yet)
  python -m rcm coverage SPEC.yaml MAP.yaml RECORDING.jsonl|FOLDER ... [--inventory INVENTORY.yaml] [--json OUT.json]
                                                    what the recordings do not cover: parts of the app that are
                                                    not modelled, transitions no recording reaches
  python -m rcm explore SPEC.yaml MAP.yaml EXPLORE.yaml --app "COMMAND" [--runs N] [--length N] [--seed N]
      [--recordings FOLDER] [--out FOLDER]          random inputs to a real app and the model: the first
                                                    differences, each cut down to a short recording
                                                    (content/28-exploring.md)
  python -m rcm nest   SPEC.yaml [--group NAME=A,B,...] [-o OUT.yaml] [--verify SCRIPT.yaml ...]
                                                    nest a flat statechart (content/22-flat-to-nested.md) and
                                                    check that every script gives the same trace
                                                    (exit 1: a trace differs; 3: no script, nothing checked)
  python -m rcm classify SPEC.yaml [SCRIPT.yaml ...] [--json]
                                                    modes, and the structure the behaviour forces
                                                    (content/23-structure.md)
  python -m rcm topology SPEC.yaml [--rest STATE] [--candidate "G=A,B;H=C,D" ...] [--json]
                                                    entry and exit structure of a flat statechart, and the
                                                    cost vector of candidate nestings (content/24-topology.md)
"""
import json
import sys
from pathlib import Path

from .runtime import ComponentDef, Runtime, load_yaml, start_clock


def tree(d, n=None, ind=""):
    n = n or d.root
    tag = {"xor": "", "and": " (parallel)", "atomic": ""}[n.kind]
    extra = f"  [component {n.component}]" if n.component else ""
    lines = [f"{ind}{n.name}{tag}{extra}"]
    for c in n.children:
        mark = "*" if n.kind == "xor" and c.name == n.initial else " "
        lines += tree(d, c, ind + "  " + mark)
    return lines


def run(spec, script):
    steps = load_yaml(Path(script).read_text()) or []
    rt = Runtime(spec, clock=start_clock(steps))
    fails = []
    for i, step in enumerate(steps):
        if "clock" in step:
            rt.set_clock(step["clock"])
        elif "view" in step:
            rt.send(step["view"], step.get("with"), "view", step.get("target"))
        elif "port" in step:
            rt.send(step["port"], step.get("with"), "port:" + step["port"].split(".")[0])
        elif "advance" in step:
            rt.advance(step["advance"])
        elif "expect" in step:
            e = step["expect"]
            for s in e.get("in", []):
                if not rt.is_in(rt.root, s):
                    fails.append(f"script step {i}: expected to be in {s}; config {rt.snapshot()}")
            for s in e.get("not_in", []):
                if rt.is_in(rt.root, s):
                    fails.append(f"script step {i}: expected not to be in {s}")
            for k, v in (e.get("data") or {}).items():
                path, _, field = k.rpartition("/")
                got = (rt.data(path) or {}).get(field)
                if got != v:
                    fails.append(f"script step {i}: data {k} = {got!r}, expected {v!r}")
    for s in rt.trace:
        if s.get("violations"):
            fails.append(f"trace step {s['step']}: invariant violated: {s['violations']}")
    return rt.trace, fails


def verify(spec, script, golden, update=False):
    trace, fails = run(spec, script)
    text = "".join(json.dumps(s, sort_keys=True) + "\n" for s in trace)
    g = Path(golden)
    if update or not g.exists():
        g.parent.mkdir(parents=True, exist_ok=True)
        g.write_text(text)
        status = "written"
    elif g.read_text() == text:
        status = "matches golden"
    else:
        old = g.read_text().splitlines()
        new = text.splitlines()
        k = next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), min(len(old), len(new)))
        fails.append(f"differs from golden at step {k}:\n    golden: {old[k] if k < len(old) else '<end>'}\n    run:    {new[k] if k < len(new) else '<end>'}")
        status = "DIFFERS"
    return status, fails, len(trace)


def main(argv):
    cmd, *args = argv or ["all"]
    if cmd == "compare":
        from .compare import main as compare_main
        return compare_main(args)
    if cmd == "coverage":
        from .coverage import main as coverage_main
        return coverage_main(args)
    if cmd == "explore":
        from .explore import main as explore_main
        return explore_main(args)
    if cmd == "classify":
        from .classify import main as classify_main
        return classify_main(args)
    if cmd == "topology":
        from .topology import main as topology_main
        return topology_main(args)
    if cmd == "nest":
        from .nest import main as nest_main
        return nest_main(args)
    update = "--update" in args
    args = [a for a in args if a != "--update"]
    sim = None
    native = None
    if "--native" in args:
        i = args.index("--native")
        native = args[i + 1]
        args = args[:i] + args[i + 2:]
    if "--sim" in args:
        i = args.index("--sim")
        sim = args[i + 1]
        args = args[:i] + args[i + 2:]
    if cmd == "check":
        d = ComponentDef(args[0])
        print("\n".join(tree(d)))
        print("\nfunctions (body used by every target: cel; per-language: native):")
        for name, kind, body in d.function_table():
            print(f"  {name:<14} {kind:<8} {body}")
        from .view import load_views, validate_view
        bad = 0
        xerrs = []
        views = load_views(d, xerrs)
        if xerrs:
            print("\nexpanding user-defined view components: " + f"{len(xerrs)} problem(s)")
            for e in xerrs:
                print("  " + e)
            bad += 1
        for vname, v in views.items():
            errs = validate_view(d, v)
            print(f"\nview '{vname}': " + ("ok" if not errs else f"{len(errs)} problem(s)"))
            for e in errs:
                print("  " + e)
            bad += bool(errs)
        return 1 if bad else 0
    if cmd == "graph":
        from .viz.graph import main as gmain
        return gmain(args)
    if cmd == "viz-all":
        from .viz import main_all
        return main_all(args)
    if cmd == "viz":
        from .viz import main as vmain
        return vmain(args)
    if cmd == "contract":
        from .contract import write
        for f in write(args[0], args[1] if len(args) > 1 else None):
            print(f"wrote {f}")
        return 0
    if cmd == "expand":
        from .view import load_views
        v = load_views(ComponentDef(args[0]))[args[1]]
        Path(args[2]).write_text(json.dumps(v, indent=1, ensure_ascii=False) + "\n")
        print(f"wrote {args[2]} ({len(v['components'])} built-in view components)")
        return 0
    if cmd == "gen-qml":
        from .gen_qml import generate
        out = generate(args[0], args[1], args[2], sim=sim, native=native)
        print(f"generated {out}/Main.qml, main.py, clickmap.json" + (", the simulator panel" if sim else "")
              + (", with native view components" if native else ""))
        return 0
    if cmd == "gen-cpp":
        from .gen_cpp import generate
        out, report, native = generate(args[0], args[1], args[2], sim=sim)
        print(f"generated {out}")
        for name, how in report:
            print(f"  {name:<14} {how}")
        if native:
            print("the implementer provides: " + ", ".join(native) + " (see generated/*_native.hpp)")
        return 0
    if cmd == "gen-egui":
        from .gen_egui import generate
        out, report, native, notes = generate(args[0], args[1], args[2], sim=sim)
        print(f"generated {out}")
        for name, how in report:
            print(f"  {name:<14} {how}")
        if native:
            print("the implementer provides: " + ", ".join(native) + " (see src/native.rs)")
        for n in notes:
            print("note: " + n)
        return 0
    if cmd == "preview":
        from .view import preview
        n = preview(args[0], args[1], args[2])
        print(f"{n} frames written to {args[2]}")
        return 0
    if cmd == "live":
        from .loopback import run_live
        app, simt, fails = run_live(args[0], args[1], args[2])
        for s in app:
            print("app " + json.dumps(s, sort_keys=True))
        for s in simt:
            print("sim " + json.dumps(s, sort_keys=True))
        print("\n".join(fails), file=sys.stderr)
        print(f"{'FAIL' if fails else 'ok'}: {len(app)} app steps, {len(simt)} simulator steps", file=sys.stderr)
        return 1 if fails else 0
    if cmd == "run":
        trace, fails = run(args[0], args[1])
        for s in trace:
            print(json.dumps(s, sort_keys=True))
        print("\n".join(fails), file=sys.stderr)
        return 1 if fails else 0
    if cmd == "verify":
        status, fails, n = verify(args[0], args[1], args[2], update)
        print(f"{status} ({n} steps)")
        print("\n".join(fails), file=sys.stderr)
        return 1 if fails else 0
    if cmd == "all":
        root = Path(__file__).resolve().parent.parent / "specs"
        bad = 0
        for spec_dir in sorted(p for p in root.iterdir() if p.is_dir()):
            spec = spec_dir / f"{spec_dir.name}.yaml"
            for script in sorted((spec_dir / "scripts").glob("*.yaml")):
                golden = spec_dir / "golden" / (script.stem + ".jsonl")
                status, fails, n = verify(spec, script, golden, update)
                ok = "ok  " if not fails else "FAIL"
                print(f"{ok} {spec_dir.name}/{script.stem}: {status}, {n} steps")
                for f in fails:
                    print("     " + f)
                bad += bool(fails)
        return 1 if bad else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
