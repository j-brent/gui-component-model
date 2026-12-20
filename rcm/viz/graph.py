"""The model as a graph: every primitive of a spec, and the links between them, as one JSON document.

    python3 -m rcm graph SPEC.yaml [OUT.json]

The visualizations (python3 -m rcm viz) are drawn from this document and from detailed traces,
so they never drift from the spec. The document holds, for the spec's component and every
component it nests:

  states       the statechart: kind, initial, history, nested component, replicate, timers
  transitions  one entry per branch (on, after, always) and per entry and exit action list:
               source, trigger (kind + event), guard, actions, target, and what each one touches
  events       intents, port events, internal events and child outputs, each with its source kind
  ports        commands out and events in, with message types
  data         the record's fields, with their initial value where the spec gives one
  functions    guard, action and payload functions: contract, body, fields read and written

Fields read and written come from the CEL body when there is one (`d.field` reads, the keys of an
action's result map are writes) and otherwise from the contract text (`field :=`, `field +=`). The
`rw_from` of each function says which.

    python3 -m rcm.viz.graph detail SPEC SCRIPT       (used by viz) a trace with every delivery, firing, state
                                                  entered, command, raise, tell and output in order
"""
import json
import re
from pathlib import Path

from ..runtime import ComponentDef, Comp, Runtime, _actions, load_yaml

TRIGGERS = ("view", "port", "internal", "child", "timer", "always", "entry", "exit")


# ---------------------------------------------------------------- reads and writes

def _top_keys(cel):
    """Keys of the outermost map literal of an action body: the fields it writes."""
    s = cel.strip()
    if not s.startswith("{"):
        return set()
    keys, depth, i = set(), 0, 0
    while i < len(s):
        c = s[i]
        if c in "{[(":
            depth += 1
        elif c in "}])":
            depth -= 1
        elif c in "\"'" and depth == 1:
            j = s.index(c, i + 1)
            rest = s[j + 1:].lstrip()
            if rest.startswith(":"):
                keys.add(s[i + 1:j])
            i = j
        elif c in "\"'":
            i = s.index(c, i + 1)
        i += 1
    return keys


def _idents(text):
    return set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text or ""))


def reads_writes(f, fields):
    """(reads, writes, rw_from) of one function over the record's field names."""
    fields = set(fields)
    kind = f.get("kind")
    cel = f.get("cel")
    if cel:
        reads = set(re.findall(r"\bd\.([A-Za-z_][A-Za-z0-9_]*)", cel)) & fields
        writes = (_top_keys(cel) & fields) if kind == "action" else set()
        return sorted(reads), sorted(writes), "cel"
    text = f.get("contract") or ""
    writes = set()
    if kind == "action":
        for clause in re.split(r"[;\n]", text):
            m = re.match(r"\s*([A-Za-z_][\w\[\]\. ,]*?)\s*(:=|\+=|-=)", clause)
            if m:
                lhs = m.group(1)
                writes |= {re.match(r"[A-Za-z_]\w*", x.strip()).group(0) for x in lhs.split(",")
                           if re.match(r"\s*[A-Za-z_]", x)} & fields
    reads = _idents(re.sub(r"\b[A-Za-z_]\w*\s*:(?!=)", " ", text)) & fields     # `{results: ...}` names a key
    # `x := ...` alone does not read x; `x += ...` does
    pure = {w for w in writes if not re.search(rf"\b{w}\b\s*(\+=|-=)", text)
            and len(re.findall(rf"\b{w}\b", text)) == 1}
    return sorted(reads - pure), sorted(writes), "contract"


# ---------------------------------------------------------------- conditions and actions as text

def cond_text(c):
    if isinstance(c, str):
        return c
    (k, v), = c.items()
    if k == "in":
        return f"in {v}"
    if k == "not":
        return f"not {cond_text(v)}"
    if k == "implies":
        return f"{cond_text(v[0])} ⇒ {cond_text(v[1])}"
    j = " ∧ " if k == "all" else " ∨ "
    return "(" + j.join(cond_text(x) for x in v) + ")" if len(v) > 1 else cond_text(v[0])


def cond_refs(c, fns, states):
    if isinstance(c, str):
        fns.add(c)
        return
    (k, v), = c.items()
    if k == "in":
        states.add(v)
    elif k == "not":
        cond_refs(v, fns, states)
    else:
        for x in v:
            cond_refs(x, fns, states)


def action(a):
    if isinstance(a, str):
        return {"kind": "call", "fn": a, "text": a}
    if "emit" in a:
        port, cmd = a["emit"].split(".", 1)
        w = a.get("with")
        return {"kind": "emit", "port": port, "cmd": cmd, "with": w if isinstance(w, str) else None,
                "text": f"▸ {a['emit']}"}
    if "raise" in a:
        return {"kind": "raise", "event": a["raise"], "text": f"raise {a['raise']}"}
    if "output" in a:
        w = a.get("with")
        return {"kind": "output", "name": a["output"], "with": w if isinstance(w, str) else None,
                "text": f"output {a['output']}"}
    if "tell" in a:
        w = a.get("with")
        return {"kind": "tell", "state": a["tell"], "event": a["event"], "key": a.get("key"),
                "with": w if isinstance(w, str) else None, "text": f"tell {a['tell']} {a['event']}"}
    if "clear" in a:
        return {"kind": "clear", "state": a["clear"], "text": f"clear {a['clear']}"}
    return {"kind": "?", "text": json.dumps(a)}


# ---------------------------------------------------------------- one component

def _ms(ms):
    return f"{ms / 1000:g} s" if ms >= 1000 else f"{ms} ms"


def component_graph(d: ComponentDef, index: dict):
    """index: id(branch dict) -> transition id, filled for detail traces."""
    spec = d.spec
    if d.record:
        fields = [f.name for f in d.types.cls(d.record).DESCRIPTOR.fields]
    else:
        fields = list(d.data_init)
    data = [{"name": k, "init": d.data_init.get(k)} for k in fields]

    child_outputs = {}
    for n in d.nodes.values():
        if n.component and n.component in d.children_defs:
            for o in sorted(d.children_defs[n.component].outputs):
                child_outputs[f"{n.name}.{o}"] = {"state": n.name, "component": n.component, "output": o}
    internal = list(spec.get("internal") or [])

    def ev_kind(e):
        if e in d.events:
            return "view"
        if e in d.port_events:
            return "port"
        if e in child_outputs:
            return "child"
        return "internal"

    events = []
    for e, t in (spec.get("events") or {}).items():
        events.append({"name": e, "kind": "view", "type": t if isinstance(t, str) else None})
    for p, pd in d.ports.items():
        for e, t in (pd.get("events") or {}).items():
            events.append({"name": f"{p}.{e}", "kind": "port", "port": p, "type": t if isinstance(t, str) else None})
    for e in internal:
        events.append({"name": e, "kind": "internal"})
    for e, o in child_outputs.items():
        events.append({"name": e, "kind": "child", **o})

    ports = [{"name": p,
              "commands": [{"name": c, "type": t if isinstance(t, str) else None} for c, t in (pd.get("commands") or {}).items()],
              "events": [{"name": e, "type": t if isinstance(t, str) else None} for e, t in (pd.get("events") or {}).items()]}
             for p, pd in d.ports.items()]

    functions = []
    for k, f in d.contracts.items():
        r, w, src = reads_writes(f, fields)
        ins = f.get("in") or {}
        functions.append({"name": k, "kind": f.get("kind"), "contract": (f.get("contract") or "").strip(),
                          "cel": f.get("cel"), "native": k in d.fns, "in": ins, "out": f.get("out"),
                          "reads": r, "writes": w, "rw_from": src,
                          "reads_props": "props" in ins, "reads_state": "state" in ins})
    fn_by = {f["name"]: f for f in functions}

    def region_of(n):
        """The top-level region a state lives in: a child of a parallel root, else the root."""
        if d.root.kind != "and":
            return d.root.name
        while n.parent is not None and n.parent is not d.root:
            n = n.parent
        return n.name if n is not d.root else d.root.name

    states = []
    for n in sorted(d.nodes.values(), key=lambda n: n.order):
        states.append({"name": n.name, "kind": n.kind, "parent": n.parent.name if n.parent else None,
                       "depth": n.depth, "initial": n.initial, "history": n.history,
                       "children": [c.name for c in n.children],
                       "component": n.component if not n.replicate else None,
                       "props": n.props, "replicate": n.replicate, "region": region_of(n),
                       "timers": [b["ms"] for b in n.after]})

    transitions = []

    def add(n, trig, ev, b, i, label):
        acts = [action(a) for a in _actions(b.get("do"))]
        fns, ins = set(), set()
        if "if" in b:
            cond_refs(b["if"], fns, ins)
        calls = {a["fn"] for a in acts if a["kind"] == "call"} | {a["with"] for a in acts if a.get("with")}
        calls |= {a["key"] for a in acts if a.get("key")}
        reads, writes = set(), set()
        for f in fns | calls:
            if f in fn_by:
                reads |= set(fn_by[f]["reads"])
                writes |= set(fn_by[f]["writes"])
        tid = f"{n.name}#{trig}:{ev or ''}#{i}"
        t = {"id": tid, "source": n.name, "region": region_of(n), "trigger": trig, "event": ev, "label": label,
             "guard": cond_text(b["if"]) if "if" in b else None, "guard_fns": sorted(fns), "guard_states": sorted(ins),
             "actions": acts, "target": b.get("to"), "history": bool(b.get("history")),
             "functions": sorted(fns | calls), "reads": sorted(reads), "writes": sorted(writes),
             "ports": sorted({a["port"] for a in acts if a["kind"] == "emit"}
                             | ({ev.split(".")[0]} if trig == "port" else set())),
             "raises": [a["event"] for a in acts if a["kind"] == "raise"],
             "tells": [a["state"] for a in acts if a["kind"] == "tell"]}
        transitions.append(t)
        if b is not None:
            index[id(b)] = tid
        return t

    for n in sorted(d.nodes.values(), key=lambda n: n.order):
        if n.entry:
            add(n, "entry", None, {"do": n.entry}, 0, "entry")
        for ev, bs in n.on.items():
            for i, b in enumerate(bs):
                add(n, ev_kind(ev), ev, b, i, ev)
        for i, b in enumerate(n.after):
            add(n, "timer", f"after {_ms(b['ms'])}", b, i, f"after {_ms(b['ms'])}")
        for i, b in enumerate(n.always):
            add(n, "always", None, b, i, "always")
        if n.exit:
            add(n, "exit", None, {"do": n.exit}, 0, "exit")

    # wiring of each nested component: props in (read from this component's data), outputs out, tells
    wires = []
    for n in sorted(d.nodes.values(), key=lambda n: n.order):
        if not n.component:
            continue
        pf = n.props or (n.replicate or {}).get("props")
        wires.append({"state": n.name, "component": n.component, "replicate": bool(n.replicate),
                      "over": (n.replicate or {}).get("over"), "props_fn": pf,
                      "reads": fn_by[pf]["reads"] if pf in fn_by else ([n.replicate["over"]] if n.replicate else []),
                      "outputs": [e for e, o in child_outputs.items() if o["state"] == n.name],
                      "tells": sorted({a["event"] for t in transitions for a in t["actions"]
                                       if a["kind"] == "tell" and a["state"] == n.name})})
    invariants = [{"name": k, "text": cond_text(c)} for k, c in d.invariants.items()]
    return {"name": d.name, "file": d.path.name, "doc": spec.get("doc"), "root": d.root.name,
            "parallel": d.root.kind == "and", "props_type": spec.get("props") if isinstance(spec.get("props"), str) else None,
            "props": spec.get("props") if isinstance(spec.get("props"), dict) else None,
            "outputs": [{"name": o, "type": t if isinstance(t, str) else None} for o, t in (spec.get("outputs") or {}).items()],
            "events": events, "ports": ports, "data": data, "functions": functions,
            "derived": dict(d.derived), "states": states, "transitions": transitions,
            "invariants": invariants, "wires": wires,
            "views": list((spec.get("views") or {}))}


def graph(spec, d: ComponentDef | None = None, index: dict | None = None):
    d = d or ComponentDef(spec)
    index = {} if index is None else index
    comps, todo = {}, [d]
    while todo:
        c = todo.pop(0)
        if c.name in comps:
            continue
        comps[c.name] = component_graph(c, index)
        todo += list(c.children_defs.values())
    return {"format": "rcm-graph/1", "spec": str(Path(spec)), "root": d.name, "components": comps}


# ---------------------------------------------------------------- detailed traces

def detail(spec, script, inputs=False):
    """Run a script on the reference interpreter and record, per step, every message in order:
    deliveries of events to components, transitions fired (by graph id), commands, raises, tells,
    outputs and data writes. The golden trace format is not changed; this is a separate record.

    With inputs=True each step also names the script line that caused it ("input", -1 for the start),
    and a line the spec cannot take (an event another version of the spec does not declare) ends the
    run with a last entry {"input": i, "error": text} instead of raising (used by rcm diff)."""
    index = {}
    rec = {"msgs": None, "input": -1}
    orig_macro, orig_execute, orig_act, orig_enter = Comp.macrostep, Comp.execute, Comp.act, Comp.enter

    def where(c):
        return c.path or ""

    def macrostep(self, ev):
        if rec["msgs"] is not None:
            rec["msgs"].append({"k": "recv", "at": where(self), "comp": self.d.name, "event": ev.name,
                                "source": ev.source, **({"key": ev.key} if getattr(ev, "key", None) else {})})
        return orig_macro(self, ev)

    def execute(self, chosen, ev):
        if rec["msgs"] is not None:
            for s, b in chosen:
                rec["msgs"].append({"k": "fire", "at": where(self), "comp": self.d.name,
                                    "t": index.get(id(b)), "source": s.name, "target": b.get("to")})
        return orig_execute(self, chosen, ev)

    def act(self, a, ev, writes):
        before = set(writes)
        data_before = dict(self.data) if isinstance(a, str) else None
        r = orig_act(self, a, ev, writes)
        if rec["msgs"] is not None:
            m = {"at": where(self), "comp": self.d.name}
            if isinstance(a, str):
                ch = sorted(k for k in self.data if data_before.get(k) != self.data.get(k)) or sorted(set(writes) - before)
                rec["msgs"].append({"k": "call", "fn": a, "writes": ch, **m})
            elif "emit" in a:
                p, c = a["emit"].split(".", 1)
                rec["msgs"].append({"k": "emit", "port": p, "cmd": c, **m})
            elif "raise" in a:
                rec["msgs"].append({"k": "raise", "event": a["raise"], **m})
            elif "output" in a:
                rec["msgs"].append({"k": "output", "name": a["output"], **m})
            elif "tell" in a:
                rec["msgs"].append({"k": "tell", "state": a["tell"], "event": a["event"], **m})
        return r

    def enter(self, n, ev):
        if rec["msgs"] is not None:
            rec["msgs"].append({"k": "enter", "at": where(self), "comp": self.d.name, "state": n.name})
        return orig_enter(self, n, ev)

    Comp.macrostep, Comp.execute, Comp.act, Comp.enter = macrostep, execute, act, enter
    try:
        steps = []
        orig_begin, orig_end = Runtime._begin, Runtime._end

        def begin(self, name, payload, source):
            rec["msgs"] = []
            return orig_begin(self, name, payload, source)

        def end(self):
            orig_end(self)
            s = self.trace[-1]
            steps.append({**s, "msgs": rec["msgs"], "active": {c.path or "": sorted(c.active) for c in self._all()},
                          **({"input": rec["input"]} if inputs else {})})
            rec["msgs"] = None

        Runtime._begin, Runtime._end = begin, end
        try:
            d0 = ComponentDef(spec)
            _cache_graph(d0, index)
            rt = _Rt(d0)
            for i, step in enumerate(load_yaml(Path(script).read_text()) or []):
                rec["input"] = i
                try:
                    if "view" in step:
                        rt.send(step["view"], step.get("with"), "view", step.get("target"))
                    elif "port" in step:
                        rt.send(step["port"], step.get("with"), "port:" + step["port"].split(".")[0])
                    elif "advance" in step:
                        rt.advance(step["advance"])
                except Exception as e:
                    if not inputs:
                        raise
                    rec["msgs"] = None
                    steps.append({"input": i, "error": f"{type(e).__name__}: {e}"})
                    break
        finally:
            Runtime._begin, Runtime._end = orig_begin, orig_end
    finally:
        Comp.macrostep, Comp.execute, Comp.act, Comp.enter = orig_macro, orig_execute, orig_act, orig_enter
    return steps


def _cache_graph(d, index):
    graph(d.path, d, index)


class _Rt(Runtime):
    """A Runtime over an already loaded ComponentDef, so branch identities match the graph."""

    def __init__(self, d):
        self.d = d
        self.now = 0
        self._init_wall()
        self.timers = []
        self.seq = 0
        self.trace = []
        self.step = None
        self.changed = {}
        self._begin("start", {}, "init")
        self.root = Comp(self.d, self)
        self.root.start()
        self._drain()
        self._end()


def main(argv):
    if argv and argv[0] == "detail":
        for s in detail(argv[1], argv[2]):
            print(json.dumps(s, sort_keys=True))
        return 0
    g = graph(argv[0])
    text = json.dumps(g, indent=1, ensure_ascii=False) + "\n"
    if len(argv) > 1:
        Path(argv[1]).write_text(text)
        n = sum(len(c["transitions"]) for c in g["components"].values())
        print(f"wrote {argv[1]}: {len(g['components'])} component(s), {n} transitions")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
