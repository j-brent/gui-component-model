"""Compare two versions of a model.

    python3 -m rcm diff OLD.yaml NEW.yaml [options]           two spec files
    python3 -m rcm diff SPEC.yaml --from REV [--to REV] [...]  one spec at two git revisions
                                                              (--to left out: the working tree)
options:
    --html OUT.html       the compare page: every model view with the changes marked, plus the views
                          Changes (outline, changelog, correspondence map), Behaviour (the same scripts
                          replayed on both versions, lined up input by input) and Screens
    --json OUT.json       the same, as data: the change list, the union graph, the behaviour comparison
    --changelog OUT.md    the changes in sentences
    --scripts GLOB ...    the scripts to replay (default: every scripts/*.yaml of either version)
    --title TEXT
    --label-old TEXT, --label-new TEXT    names for the two versions on the page
    (no output option)    print the outline of the changes

Each version is loaded in a process of its own, so two versions of one .proto or one Python
implementation never meet. Matching rules and the change records: rcm/viz/diff.py.
"""
from __future__ import annotations

import glob
import inspect
import io
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from .diff import diff_graphs, outline, outline_entries, changelog

HERE = Path(__file__).resolve().parent
PKG_ROOT = HERE.parent.parent


# ---------------------------------------------------------------- one version, in its own process

def _ftype(f):
    from google.protobuf.descriptor import FieldDescriptor as FD
    if f.type == FD.TYPE_MESSAGE:
        t = f.message_type.name
    elif f.type == FD.TYPE_ENUM:
        t = f.enum_type.name
    else:
        t = {FD.TYPE_STRING: "string", FD.TYPE_BOOL: "bool", FD.TYPE_INT32: "int32", FD.TYPE_INT64: "int64",
             FD.TYPE_DOUBLE: "double", FD.TYPE_FLOAT: "float", FD.TYPE_UINT32: "uint32", FD.TYPE_UINT64: "uint64",
             FD.TYPE_BYTES: "bytes"}.get(f.type, str(f.type))
    repeated = getattr(f, "is_repeated", None)
    if repeated is None:
        repeated = f.label == FD.LABEL_REPEATED
    return f"repeated {t}" if repeated else t


def _describe(step):
    if "view" in step:
        w = step.get("with")
        return {"kind": "view", "text": step["view"] + (" " + json.dumps(w, ensure_ascii=False) if w else "")}
    if "port" in step:
        w = step.get("with")
        return {"kind": "port", "text": step["port"] + (" " + json.dumps(w, ensure_ascii=False) if w else "")}
    if "advance" in step:
        return {"kind": "advance", "text": f"advance {step['advance']} ms"}
    if "expect" in step:
        return {"kind": "expect", "text": "expect " + json.dumps(step["expect"], ensure_ascii=False)}
    return {"kind": "?", "text": json.dumps(step, ensure_ascii=False)}


def run_script(spec, script):
    """A script on one version: the detailed steps (each naming its input) and the view-model after
    every input (null where it did not change)."""
    from ..runtime import load_yaml
    from ..view import PreviewRuntime
    from .graph import detail
    lines = load_yaml(Path(script).read_text()) or []
    steps = [{k: v for k, v in s.items() if k not in ("active", "history")} for s in detail(spec, script, inputs=True)]
    frames, last = [], None
    try:
        rt = PreviewRuntime(spec)
        cur = json.dumps(rt.frames[-1]["vm"], sort_keys=True) if rt.frames else None
        frames.append(rt.frames[-1]["vm"] if rt.frames else None)
        last = cur
        for step in lines:
            try:
                if "view" in step:
                    rt.send(step["view"], step.get("with"), "view")
                elif "port" in step:
                    rt.send(step["port"], step.get("with"), "port:" + step["port"].split(".")[0])
                elif "advance" in step:
                    rt.advance(step["advance"])
            except Exception:
                frames.append(None)
                break
            vm = rt.frames[-1]["vm"] if rt.frames else None
            s = json.dumps(vm, sort_keys=True)
            frames.append(None if s == last else vm)
            last = s
    except Exception:
        pass
    return {"inputs": [_describe(x) for x in lines], "steps": steps, "frames": frames}


def collect(spec, scripts):
    """Everything about one version that the comparison needs, as JSON-ready data."""
    from ..runtime import ComponentDef
    from ..view import load_views
    from .graph import graph
    d = ComponentDef(spec)
    g = graph(spec, d)
    facts, todo, seen = {}, [d], set()
    while todo:
        c = todo.pop(0)
        if c.name in seen:
            continue
        seen.add(c.name)
        fields = {}
        if c.record:
            fields = {f.name: _ftype(f) for f in c.types.cls(c.record).DESCRIPTOR.fields}
        try:
            views = load_views(c, [])
        except Exception:
            views = {}
        native = {}
        for k, fn in c.fns.items():
            if not c.contracts.get(k, {}).get("cel"):
                try:
                    native[k] = inspect.getsource(fn)
                except (OSError, TypeError):
                    pass
        facts[c.name] = {"fields": fields, "views": views, "native": native}
        todo += list(c.children_defs.values())
    runs = {}
    for sc in scripts:
        try:
            runs[Path(sc).stem] = run_script(spec, sc)
        except Exception as e:
            runs[Path(sc).stem] = {"inputs": [], "steps": [], "frames": [], "error": f"{type(e).__name__}: {e}"}
    return {"graph": g, "facts": facts, "runs": runs}


def _collect_in_process(spec, scripts):
    r = subprocess.run([sys.executable, "-m", "rcm.viz.compare", "_collect", str(spec), *map(str, scripts)],
                       cwd=PKG_ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        last = (r.stderr.strip().splitlines() or ["?"])[-1]
        raise SystemExit(f"rcm diff: the reference interpreter cannot load {spec}: {last}\n"
                         "(a version written in an older form of the notation may need converting first)")
    return json.loads(r.stdout)


# ---------------------------------------------------------------- versions from git

def _git(repo, *args, text=True):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=text)
    if r.returncode != 0:
        raise SystemExit(f"git {' '.join(args)}: {r.stderr if text else r.stderr.decode()}")
    return r.stdout


def at_revision(spec, rev, into):
    """Check out the folder of SPEC as it was at REV into the folder INTO; return the spec's path there."""
    spec = Path(spec).resolve()
    top = Path(_git(spec.parent, "rev-parse", "--show-toplevel").strip())
    rel = spec.parent.relative_to(top)
    data = _git(top, "archive", "--format=tar", rev, "--", str(rel), text=False)
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        tf.extractall(into, filter="data") if hasattr(tarfile, "data_filter") else tf.extractall(into)
    out = Path(into) / rel / spec.name
    if not out.exists():
        raise SystemExit(f"{spec.name} does not exist at {rev}")
    return out


def rev_label(spec, rev):
    """'83722b2^ (8c91db8): the commit's subject', cut to a readable length."""
    try:
        top = Path(_git(Path(spec).resolve().parent, "rev-parse", "--show-toplevel").strip())
        sha = _git(top, "rev-parse", "--short", rev).strip()
        subj = _git(top, "log", "-1", "--format=%s", rev).strip()
        subj = subj if len(subj) <= 64 else subj[:63].rsplit(" ", 1)[0] + "…"
        return f"{rev} ({sha}): {subj}" if not sha.startswith(rev) else f"{sha}: {subj}"
    except SystemExit:
        return rev


# ---------------------------------------------------------------- behaviour, input by input

def _parents(u):
    return {cn: {s["name"]: s.get("parent") for s in c["states"]} for cn, c in u["components"].items()}


def _comp_at(u, path):
    cn = u["root"]
    if not path:
        return cn
    for seg in path.split("/"):
        seg = seg.split("[")[0]
        st = next((s for s in u["components"][cn]["states"] if s["name"] == seg), None)
        if not st:
            return None
        cn = st.get("component") or (st.get("replicate") or {}).get("component")
        if not cn:
            return None
    return cn


def _map_path(path, smap_root):
    return "/".join(smap_root.get(seg.split("[")[0], seg.split("[")[0]) + (seg[len(seg.split("[")[0]):]) for seg in path.split("/")) if path else path


def old_in_union_names(A, d):
    """The old graph with its states and transitions named as in the union, so that a part keeps one
    key in both versions (used by the morph, which draws the old version's own layout)."""
    g = json.loads(json.dumps(A))
    for cn, c in g["components"].items():
        sm, tm = d["smap"].get(cn, {}), d["tmap"].get(cn, {})
        m = lambda x: sm.get(x, x) if x else x
        for st in c["states"]:
            st["name"], st["parent"], st["initial"] = m(st["name"]), m(st.get("parent")), m(st.get("initial"))
            st["children"] = [m(k) for k in st["children"]]
            st["region"] = m(st.get("region"))
        c["root"] = m(c["root"])
        for t in c["transitions"]:
            t["id"] = tm.get(t["id"], t["id"])
            t["source"], t["target"] = m(t["source"]), m(t["target"])
            t["guard_states"] = [m(x) for x in t["guard_states"]]
        for w in c["wires"]:
            w["state"] = m(w["state"])
    return g


def remap_steps(steps, d, u):
    """An old version's detailed steps in the union's names (states, transition ids, paths)."""
    out = []
    for s in steps:
        if "error" in s:
            out.append(s)
            continue
        s = json.loads(json.dumps(s))
        root_sm = d["smap"].get(u["root"], {})
        cfg = {}
        for p, xs in (s.get("config") or {}).items():
            mp = _map_path(p, root_sm)
            cn = _comp_at(u, mp)
            sm = d["smap"].get(cn, {})
            cfg[mp] = [sm.get(x, x) for x in xs]
        s["config"] = cfg
        for m in s.get("msgs") or []:
            cn = m.get("comp")
            sm, tm = d["smap"].get(cn, {}), d["tmap"].get(cn, {})
            if "at" in m:
                m["at"] = _map_path(m["at"], root_sm)
            if m["k"] == "fire":
                m["t"] = tm.get(m["t"], m["t"])
                m["source"] = sm.get(m["source"], m["source"])
                if m.get("target"):
                    m["target"] = sm.get(m["target"], m["target"])
            if m["k"] == "enter":
                m["state"] = sm.get(m["state"], m["state"])
        out.append(s)
    return out


def compare_runs(ra, rb, d, u):
    """Line two runs of one script up by input. Each row: what each version did on that input and a
    verdict: same, mapped (the same once old states are named as new ones and refined states are read
    as the state they refine), differ, or error."""
    par = _parents(u)
    common = {}
    for cn, c in u["components"].items():
        common[cn] = {s["name"] for s in c["states"] if s.get("diff") not in ("add", "remove")}

    def project(cfg):
        out = set()
        for p, xs in cfg.items():
            cn = _comp_at(u, p)
            if cn is None:
                continue
            for x in xs:
                while x and x not in common.get(cn, set()):
                    x = par[cn].get(x)
                if x:
                    out.add(f"{p}/{x}" if p else x)
        return sorted(out)

    def by_input(steps):
        b, err = {}, None
        for s in steps:
            if "error" in s:
                err = (s["input"], s["error"])
                continue
            b.setdefault(s.get("input", -1), []).append(s)
        return b, err

    inputs = rb["inputs"] or ra["inputs"]
    sa, ea = by_input(ra["steps"])
    sb, eb = by_input(rb["steps"])
    cur = {"a": {}, "b": {}}
    first = (sa.get(-1) or [{}])[-1]
    cur["a"] = first.get("config", {})
    cur["b"] = (sb.get(-1) or [{}])[-1].get("config", {})
    rows, first_diff = [], None

    def side(steps, prev):
        cfg = steps[-1]["config"] if steps else prev
        fired = [f"{m['source']} → {m.get('target') or '↺'}" for s in steps for m in s.get("msgs") or [] if m["k"] == "fire"]
        cmds = [f"{c['port']}.{c['cmd']}" + (" " + json.dumps(c["payload"], sort_keys=True) if c.get("payload") else "")
                for s in steps for c in s.get("commands") or []]
        changed = {}
        for s in steps:
            for p, o in (s.get("changed") or {}).items():
                for k, v in o.items():
                    changed[f"{p}/{k}" if p else k] = v
        leaves = sorted(f"{p}/{x}" if p else x for p, xs in cfg.items() for x in xs)
        return cfg, {"steps": [s["step"] for s in steps], "fired": fired, "commands": cmds, "changed": changed, "config": leaves}

    for i, inp in enumerate(inputs):
        if inp["kind"] == "expect":
            continue
        row = {"input": i, "text": inp["text"], "kind": inp["kind"]}
        if (ea and ea[0] <= i) or (eb and eb[0] <= i):
            row["verdict"] = "error"
            row["error"] = {"old": ea[1] if ea and ea[0] <= i else None, "new": eb[1] if eb and eb[0] <= i else None}
            rows.append(row)
            if first_diff is None:
                first_diff = i
            break
        cur["a"], A = side(sa.get(i, []), cur["a"])
        cur["b"], B = side(sb.get(i, []), cur["b"])
        same_out = A["commands"] == B["commands"] and A["changed"] == B["changed"]
        if A["config"] == B["config"] and same_out:
            v = "same"
        elif project(cur["a"]) == project(cur["b"]) and same_out:
            v = "mapped"
        else:
            v = "differ"
        if v == "differ" and first_diff is None:
            first_diff = i
        row.update({"old": A, "new": B, "verdict": v, "projected": {"old": project(cur["a"]), "new": project(cur["b"])}})
        rows.append(row)
    n = {k: sum(1 for r in rows if r["verdict"] == k) for k in ("same", "mapped", "differ", "error")}
    return {"rows": rows, "first": first_diff, "counts": n}


# ---------------------------------------------------------------- the whole comparison

def compare(old_spec, new_spec, scripts=None, label_old=None, label_new=None, title=None):
    old_spec, new_spec = Path(old_spec), Path(new_spec)
    if scripts is None:
        names = {}
        for spec in (old_spec, new_spec):
            if spec.stem == spec.parent.name:
                for p in sorted((spec.parent / "scripts").glob("*.yaml")):
                    names[p.stem] = p                   # the newer version's script wins
        scripts = list(names.values())
    A = _collect_in_process(old_spec, scripts)
    B = _collect_in_process(new_spec, scripts)
    d = diff_graphs(A["graph"], B["graph"], A["facts"], B["facts"])
    u = d["union"]

    # evidence: scripts and golden traces
    for kind, sub, ext in (("script", "scripts", ".yaml"), ("golden", "golden", ".jsonl")):
        fa = {p.stem: p.read_text() for p in sorted((old_spec.parent / sub).glob("*" + ext))} if (old_spec.parent / sub).is_dir() else {}
        fb = {p.stem: p.read_text() for p in sorted((new_spec.parent / sub).glob("*" + ext))} if (new_spec.parent / sub).is_dir() else {}
        for n in sorted(set(fa) | set(fb)):
            if fa.get(n) == fb.get(n):
                continue
            op = "add" if n not in fa else "remove" if n not in fb else "change"
            word = {"add": "added", "remove": "removed", "change": "changed"}[op]
            d["changes"].append({"id": len(d["changes"]), "comp": u["root"], "kind": kind, "op": op, "name": n, "key": None,
                                 "attrs": [], "old": None, "new": None, "reach": "evidence", "verdict": None,
                                 "text": f"{'Script' if kind == 'script' else 'Golden trace'} {n} {word}."})

    d["summary"]["changes"] = len(d["changes"])
    behaviour, traces = {}, []
    for name in B["runs"]:
        ra, rb = A["runs"].get(name), B["runs"][name]
        if not ra:
            continue
        ra = {**ra, "steps": remap_steps(ra["steps"], d, u)}
        behaviour[name] = compare_runs(ra, rb, d, u)
        traces.append({"name": f"after · {name}", "script": name, "version": "new", "steps": rb["steps"]})
        traces.append({"name": f"before · {name}", "script": name, "version": "old", "steps": ra["steps"]})
    for t in traces:                                   # the viewer plays only complete steps
        t["steps"] = [s for s in t["steps"] if "error" not in s]

    nd = sum(1 for b in behaviour.values() if b["first"] is not None)
    bsum = (f"Replaying {len(behaviour)} script(s) on both versions: " +
            ("every input gives the same result." if not nd else
             f"{nd} script(s) behave differently: " + ", ".join(f"{n} (first at input {b['first']})" for n, b in behaviour.items() if b["first"] is not None) + "."))
    old_states = {cn: [{k: s.get(k) for k in ("name", "parent", "children", "kind")} for s in c["states"]]
                  for cn, c in A["graph"]["components"].items()}
    root = u["components"][u["root"]]
    return {
        "title": title or f"{u['root']}: what changed",
        "subtitle": f"{label_old or old_spec} → {label_new or new_spec}",
        "spec": str(new_spec), "graph": u, "traces": traces,
        "compare": {
            "old": {"label": label_old or str(old_spec), "short": _short(label_old, old_spec), "spec": str(old_spec)},
            "new": {"label": label_new or str(new_spec), "short": _short(label_new, new_spec), "spec": str(new_spec)},
            "changes": d["changes"], "status": d["status"], "cmap": d["cmap"], "smap": d["smap"],
            "summary": d["summary"], "old_states": old_states, "old_graph": old_in_union_names(A["graph"], d), "behaviour": behaviour, "behaviour_summary": bsum,
            "outline": outline(d), "outline_entries": outline_entries(d), "changelog": changelog(d, bsum),
            "screens": {"old": {cn: f["views"] for cn, f in A["facts"].items()},
                        "new": {cn: f["views"] for cn, f in B["facts"].items()},
                        "wires": {"old": {cn: c["wires"] for cn, c in A["graph"]["components"].items()},
                                  "new": {cn: c["wires"] for cn, c in B["graph"]["components"].items()}},
                        "runs": {n: {"inputs": B["runs"][n]["inputs"], "old": A["runs"][n]["frames"], "new": B["runs"][n]["frames"]}
                                 for n in behaviour}},
        },
        "_doc": root.get("doc"),
    }


def _short(label, spec):
    return (label.split(":")[0].split(" (")[0] if label else Path(spec).name)[:28]


def page(m):
    from . import page as base_page
    js = "\n".join((HERE / f).read_text() for f in ("a2ui.js", "compare.js"))
    return base_page(m, extra_js=js, extra_css=(HERE / "compare.css").read_text())


def main(args):
    def opt(name, n=1):
        nonlocal args
        if name not in args:
            return None
        i = args.index(name)
        v = args[i + 1:i + 1 + n]
        args = args[:i] + args[i + 1 + n:]
        return v[0] if n == 1 else v
    html, js, md = opt("--html"), opt("--json"), opt("--changelog")
    title, lo, ln = opt("--title"), opt("--label-old"), opt("--label-new")
    rev_from, rev_to = opt("--from"), opt("--to")
    scripts = None
    if "--scripts" in args:
        i = args.index("--scripts")
        scripts = sorted({p for g in args[i + 1:] for p in glob.glob(g)})
        args = args[:i]
    if not args:
        print(__doc__)
        return 2
    with tempfile.TemporaryDirectory(prefix="rcm-diff-") as tmp:
        if rev_from:
            spec = Path(args[0])
            old = at_revision(spec, rev_from, Path(tmp) / "old")
            new = at_revision(spec, rev_to, Path(tmp) / "new") if rev_to else spec
            lo = lo or rev_label(spec, rev_from)
            ln = ln or (rev_label(spec, rev_to) if rev_to else "working tree")
        else:
            if len(args) < 2:
                print(__doc__)
                return 2
            old, new = Path(args[0]), Path(args[1])
        m = compare(old, new, scripts, lo, ln, title)
        if rev_from:  # keep output stable: drop the temporary folder from every path
            m = json.loads(json.dumps(m, ensure_ascii=False).replace(str(tmp) + "/old/", "").replace(str(tmp) + "/new/", ""))
    # paths into a temporary folder mean nothing later: name the spec as the user gave it
    if rev_from:
        for side, lab in (("old", lo), ("new", ln)):
            m["compare"][side]["spec"] = f"{args[0]} @ {lab}"
        m["spec"] = str(args[0])
    s = m["compare"]["summary"]
    if html:
        Path(html).parent.mkdir(parents=True, exist_ok=True)
        Path(html).write_text(page(m))
        print(f"wrote {html}")
    if js:
        Path(js).parent.mkdir(parents=True, exist_ok=True)
        Path(js).write_text(json.dumps(m, ensure_ascii=False, indent=1) + "\n")
        print(f"wrote {js}")
    if md:
        Path(md).parent.mkdir(parents=True, exist_ok=True)
        Path(md).write_text(f"# {m['title']}\n\n{m['subtitle']}\n\n" + m["compare"]["changelog"])
        print(f"wrote {md}")
    if not (html or js or md):
        print(m["subtitle"])
        print(m["compare"]["outline"], end="")
        print(m["compare"]["behaviour_summary"])
    print(f"{s['changes']} change(s), {s['verdict']}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "_collect":
        print(json.dumps(collect(sys.argv[2], sys.argv[3:]), ensure_ascii=False))
        sys.exit(0)
    sys.exit(main(sys.argv[1:]))
