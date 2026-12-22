"""Reference interpreter for notation v0 of the reactive component model.

One component = statechart + data record + named pure functions + ports.
The step rule follows content/02-formalism.md and content/02b-boundaries.md:
run to completion, inner-first selection, guards on the pre-step state,
exit deepest-first, enter outermost-first, eventless transitions until stable,
timers owned by states, region write conflicts are errors.
"""
from __future__ import annotations

import ast
import copy
import datetime as _dt
import heapq
import importlib.util
import json
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .typing_cel import Types


class _Loader(yaml.SafeLoader):
    """YAML 1.2-style booleans: only true/false, so `on:` and `off` stay strings."""


_Loader.yaml_implicit_resolvers = {
    k: [(tag, rx) for tag, rx in v if tag != "tag:yaml.org,2002:bool"]
    for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Loader.add_implicit_resolver("tag:yaml.org,2002:bool", __import__("re").compile(r"^(?:true|false)$"), list("tf"))


def load_yaml(text):
    return yaml.load(text, Loader=_Loader)


class SpecError(Exception):
    pass


class RunError(Exception):
    pass


# ---------------------------------------------------------------- spec model

@dataclass
class Node:
    name: str
    kind: str                       # atomic | xor | and
    parent: "Node | None"
    order: int
    depth: int
    children: list = field(default_factory=list)
    initial: str | None = None
    entry: list = field(default_factory=list)
    exit: list = field(default_factory=list)
    after: list = field(default_factory=list)
    on: dict = field(default_factory=dict)
    always: list = field(default_factory=list)
    component: str | None = None
    props: str | None = None
    history: str | None = None      # shallow | deep: remembered when left, used by `history: true` entries
    replicate: dict | None = None   # {component, over, key, props?}: one child per item of a list in data

    def ancestors(self):
        n = self.parent
        while n:
            yield n
            n = n.parent

    def is_desc_of(self, other):
        return any(a is other for a in self.ancestors())


def _branches(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _actions(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


# Guards, actions and payload functions are pure: their result depends only on their inputs (data, event
# payload, props, configuration). A native implementation module may not reach anything else: no clock, no
# randomness, no files, network or environment, no state kept between calls. Calling `time.time()` or
# `datetime.now()` inside an action is the most common slip; ask a port for the time instead. This scan is a
# static check of the module's source, so it catches the usual slips, not every possible one.
IMPURE_MODULES = {"time", "random", "secrets", "uuid", "os", "sys", "io", "socket", "subprocess",
                  "threading", "multiprocessing", "asyncio", "urllib", "http", "requests", "pathlib", "shutil",
                  "tempfile", "sqlite3", "signal", "locale", "builtins", "importlib"}
CLOCK_READS = {"now", "utcnow", "today"}           # datetime.now(), date.today(): use the context's now()
IMPURE_CALLS = {"open", "input", "exec", "eval", "compile", "__import__", "globals", "setattr", "delattr"}


def impurities(path: Path) -> list[str]:
    """What in a native implementation module could make a function impure, as 'line N: reason'."""
    out = []
    for node in ast.walk(ast.parse(Path(path).read_text(), str(path))):
        mods = ([a.name for a in node.names] if isinstance(node, ast.Import)
                else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
        for m in mods:
            if m.split(".")[0] in IMPURE_MODULES:
                out.append(f"line {node.lineno}: imports '{m}'")
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            out.append(f"line {node.lineno}: '{type(node).__name__.lower()}' keeps state between calls")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in IMPURE_CALLS:
            out.append(f"line {node.lineno}: calls '{node.func.id}'")
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in CLOCK_READS
                and ast.unparse(node.func.value).split(".")[-1] in ("datetime", "date", "dt")):
            out.append(f"line {node.lineno}: reads the wall clock ({ast.unparse(node.func)}); use c.now()")
    return out


# -- wall-clock time: Unix time in UTC, in whole milliseconds. Every step has one: the time its event
# arrived (a timer step: its due time), and `now()` returns it, the same for every function in the step.
def ms_to_dt(ms: int) -> _dt.datetime:
    return _dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc) + _dt.timedelta(milliseconds=ms)


def rfc3339(ms: int) -> str:
    """Protobuf's JSON form of a Timestamp: no fraction for whole seconds, else milliseconds."""
    t = ms_to_dt(ms)
    return t.strftime("%Y-%m-%dT%H:%M:%S") + (f".{ms % 1000:03d}" if ms % 1000 else "") + "Z"


def parse_time(v) -> int:
    """An RFC 3339 time (or a datetime) as Unix milliseconds."""
    t = v if isinstance(v, _dt.datetime) else _dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError(f"time {v!r} has no time zone; write it in UTC with a Z")
    d = t - _dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc)
    return (d.days * 86400 + d.seconds) * 1000 + d.microseconds // 1000


def start_clock(steps):
    """A script's start date: its first step, if that is `{clock: …}`."""
    return steps[0]["clock"] if steps and isinstance(steps[0], dict) and "clock" in steps[0] else None


def _times_to_json(v):
    """Datetimes a native function returns, as RFC 3339 strings: the JSON form every value is kept in."""
    if isinstance(v, _dt.datetime):
        return rfc3339(parse_time(v))
    if isinstance(v, dict):
        return {k: _times_to_json(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_times_to_json(x) for x in v]
    return v


class ComponentDef:
    def __init__(self, path: Path, cache: dict | None = None):
        self.path = Path(path)
        spec = load_yaml(self.path.read_text())
        self.spec = spec
        self.name = spec["component"]
        t = spec.get("types")
        self.types = Types(self.path.parent, t["proto"], t["package"], t.get("record")) if t else None
        self.record = t.get("record") if t else None
        self.data_init = {k: (v.get("init") if isinstance(v, dict) and "init" in v else v)
                          for k, v in (spec.get("data") or {}).items()}
        if self.record:
            self.data_init = self.types.canon(self.data_init, self.record)
        self.events = set((spec.get("events") or {}).keys())
        self.outputs = set((spec.get("outputs") or {}).keys())
        self.ports = spec.get("ports") or {}
        self.port_events = {f"{p}.{e}" for p, d in self.ports.items() for e in (d.get("events") or {})}
        self.port_commands = {f"{p}.{c}" for p, d in self.ports.items() for c in (d.get("commands") or {})}
        self.contracts = {k: (v if isinstance(v, dict) else {"contract": v})
                          for k, v in (spec.get("functions") or {}).items()}
        self.msg_types = {}
        if self.types:
            self.msg_types.update({e: v for e, v in (spec.get("events") or {}).items() if isinstance(v, str)})
            for pname, pd in self.ports.items():
                for kind in ("commands", "events"):
                    self.msg_types.update({f"{pname}.{x}": v for x, v in (pd.get(kind) or {}).items() if isinstance(v, str)})
        self.invariants = spec.get("invariants") or {}
        # view-model /derived/<name>: payload functions evaluated for the view after every step
        self.derived = spec.get("derived") or {}
        impl = (spec.get("implementation") or {}).get("python")
        self.fns = {}
        self._impure = []
        if impl:
            p = self.path.parent / impl
            self._impure = [f"{impl} {w}: functions must be pure" for w in impurities(p)]
            s = importlib.util.spec_from_file_location(f"fns_{self.name}", p)
            mod = importlib.util.module_from_spec(s)
            s.loader.exec_module(mod)
            self.fns = {k: getattr(mod, k) for k in self.contracts if hasattr(mod, k)}
        self.compiled, self._cel_errors = {}, []
        for k, f in self.contracts.items():
            if f.get("cel"):
                if not self.types:
                    self._cel_errors.append(f"function '{k}': a cel body needs `types`")
                    continue
                try:
                    self.compiled[k] = self.types.compile(f["cel"], f.get("in") or {})
                except Exception as e:      # compile and type-check errors
                    self._cel_errors.append(f"function '{k}': CEL does not compile: {e}")
        cache = cache if cache is not None else {}
        self.children_defs = {}
        for cname, cpath in (spec.get("components") or {}).items():
            full = (self.path.parent / cpath).resolve()
            if full not in cache:
                cache[full] = ComponentDef(full, cache)
            self.children_defs[cname] = cache[full]
        self.nodes: dict[str, Node] = {}
        self._order = 0
        self.root = self._build(self.name, spec["root"], None, 0)
        self._validate()

    # build the node tree; state names are unique within a component
    def _build(self, name, d, parent, depth):
        d = d or {}
        if name in self.nodes:
            raise SpecError(f"{self.name}: duplicate state name '{name}'")
        kids = d.get("states") or {}
        kind = "and" if d.get("parallel") else ("xor" if kids else "atomic")
        n = Node(name, kind, parent, self._order, depth)
        self._order += 1
        self.nodes[name] = n
        n.initial = d.get("initial")
        n.entry = _actions(d.get("entry"))
        n.exit = _actions(d.get("exit"))
        n.after = _branches(d.get("after"))
        n.on = {ev: _branches(b) for ev, b in (d.get("on") or {}).items()}
        n.always = _branches(d.get("always"))
        n.component = d.get("component")
        n.props = d.get("props")
        n.history = d.get("history")
        n.replicate = d.get("replicate")
        if n.replicate:
            n.component = n.replicate.get("component")
        for cname, cd in kids.items():
            n.children.append(self._build(cname, cd, n, depth + 1))
        if n.kind == "xor" and not n.initial:
            n.initial = n.children[0].name
        return n

    def _validate(self):
        errs = list(self._cel_errors) + self._impure
        child_outputs = set()
        for n in self.nodes.values():
            if n.kind == "xor" and n.initial not in [c.name for c in n.children]:
                errs.append(f"{n.name}: initial '{n.initial}' is not a child")
            if n.history is not None and (n.history not in ("shallow", "deep") or n.kind != "xor"):
                errs.append(f"{n.name}: history must be shallow or deep, on a state with exclusive children")
            if n.replicate:
                errs += self._check_replicate(n)
            if n.component:
                cd = self.children_defs.get(n.component)
                if not cd:
                    errs.append(f"{n.name}: unknown component '{n.component}'")
                else:
                    child_outputs |= {f"{n.name}.{o}" for o in cd.outputs}
        known_events = self.events | self.port_events | child_outputs | set(self.spec.get("internal") or [])
        for n in self.nodes.values():
            for ev, bs in n.on.items():
                if ev not in known_events:
                    errs.append(f"{n.name}: event '{ev}' is not declared")
                for b in bs:
                    errs += self._check_branch(n, b)
            for b in n.always + n.after:
                errs += self._check_branch(n, b)
            for b in n.after:
                # a duration is a literal in the spec, the same on every entry; computed durations would let a
                # leaf carry time across a move, which content/23-structure.md (Ports and time) rules out
                ms = b.get("ms")
                if not isinstance(ms, int) or isinstance(ms, bool) or ms <= 0:
                    errs.append(f"{n.name}: `after: ms` must be a positive whole number of milliseconds, got {ms!r}")
            for a in n.entry + n.exit:
                errs += self._check_action(n, a)
        for name, c in self.invariants.items():
            errs += self._check_cond(f"invariant {name}", c, allow_paths=True)
        for name, f in self.derived.items():
            errs += self._check_fn(f"derived {name}", f)
            if f in self.contracts and (self.contracts[f].get("kind") != "payload" or not self.contracts[f].get("out")):
                errs.append(f"derived {name}: '{f}' must be a payload function with `out`")
        if errs:
            raise SpecError(f"{self.name}:\n  " + "\n  ".join(errs))

    def _check_replicate(self, n):
        r, errs = n.replicate, []
        if not isinstance(r, dict) or not {"component", "over", "key"} <= set(r) or set(r) - {"component", "over", "key", "props"}:
            return [f"{n.name}: replicate takes component, over, key and optionally props"]
        if n.props or n.children:
            errs.append(f"{n.name}: a replicating state has no `props` of its own and no child states")
        if self.types and self.record:
            fld = self.types.cls(self.record).DESCRIPTOR.fields_by_name.get(r["over"])
            if fld is None or fld.type != fld.TYPE_MESSAGE or not fld.is_repeated:
                errs.append(f"{n.name}: replicate over '{r['over']}': not a repeated message field of {self.record}")
            elif r["key"] not in fld.message_type.fields_by_name:
                errs.append(f"{n.name}: replicate key '{r['key']}' is not a field of {fld.message_type.name}")
        if "props" in r:
            errs += self._check_fn(f"{n.name} props", r["props"])
        return errs

    def item_type(self, n):
        """The message type of the items a replicating state repeats over."""
        return self.types.cls(self.record).DESCRIPTOR.fields_by_name[n.replicate["over"]].message_type.name

    def _check_branch(self, n, b):
        errs = []
        if "to" in b and b["to"] not in self.nodes:
            errs.append(f"{n.name}: target '{b['to']}' does not exist")
        if b.get("history") and not ("to" in b and b["to"] in self.nodes and self.nodes[b["to"]].history):
            errs.append(f"{n.name}: `history: true` needs a target that declares history")
        if "if" in b:
            errs += self._check_cond(n.name, b["if"])
        for a in _actions(b.get("do")):
            errs += self._check_action(n, a)
        return errs

    def _check_fn(self, where, f):
        if f not in self.contracts:
            return [f"{where}: function '{f}' has no contract in 'functions'"]
        if f not in self.fns and not self.contracts[f].get("cel"):
            return [f"{where}: function '{f}' has no cel body and no native implementation"]
        return []

    # -- calling functions: a CEL body if there is one, else the native implementation
    def call(self, name, data, ctx, use):
        f = self.contracts[name]
        if name in self.compiled:
            ins = f.get("in") or {}
            vals = {}
            for var in ins:
                if var not in ("d", "ev", "props", "state", "item", "key"):
                    raise RunError(f"{self.name}.{name}: unknown input '{var}' (use d, ev, props, state, item or key)")
                vals[var] = (data if var == "d" else ctx.ev if var == "ev" else ctx.props if var == "props"
                             else ctx.item if var == "item" else ctx.key if var == "key"
                             else {n: n in ctx._c.active for n in self.nodes})
            r = self.types.eval(self.compiled[name], ins, vals, ctx.now())
        else:
            r = self.fns[name](copy.deepcopy(data), ctx)
        r = _times_to_json(r)
        if use == "guard":
            return bool(r)
        if use == "action":
            # an action returns the fields it changes (all of them is fine too)
            if not isinstance(r, dict) or not set(r) <= set(data):
                raise RunError(f"{self.name}.{name} must return a record of data fields, got {r!r}")
            new = {**data, **r}
            return self.types.canon(new, self.record) if self.record else new
        return r

    def canon_msg(self, name, payload):
        t = self.msg_types.get(name)
        return self.types.canon(payload, t) if t else payload

    def function_table(self):
        return [(k, f.get("kind", "?"), "cel" if f.get("cel") else ("native" if k in self.fns else "MISSING"))
                for k, f in self.contracts.items()]

    def _check_cond(self, where, c, allow_paths=False):
        if isinstance(c, str):
            return self._check_fn(where, c)
        (k, v), = c.items()
        if k == "in":
            if "/" in v and allow_paths:
                return []
            return [] if v in self.nodes else [f"{where}: In('{v}') names no state"]
        if k in ("all", "any", "implies"):
            return [e for x in v for e in self._check_cond(where, x, allow_paths)]
        if k == "not":
            return self._check_cond(where, v, allow_paths)
        return [f"{where}: unknown condition '{k}'"]

    def _check_action(self, n, a):
        if isinstance(a, str):
            return self._check_fn(n.name, a)
        errs = []
        if "emit" in a and a["emit"] not in self.port_commands:
            errs.append(f"{n.name}: emit '{a['emit']}' is not a declared port command")
        if "output" in a and a["output"] not in self.outputs:
            errs.append(f"{n.name}: output '{a['output']}' is not declared")
        if "clear" in a and a["clear"] not in self.nodes:
            errs.append(f"{n.name}: clear '{a['clear']}' names no state")
        if "key" in a and not ("tell" in a and a["tell"] in self.nodes and self.nodes[a["tell"]].replicate):
            errs.append(f"{n.name}: `key` belongs to a tell to a replicating state")
        if "key" in a:
            errs += self._check_fn(f"{n.name} tell key", a["key"])
        if "tell" in a and (a["tell"] not in self.nodes or not self.nodes[a["tell"]].component):
            errs.append(f"{n.name}: tell '{a['tell']}' is not a state holding a component")
        w = a.get("with")
        if isinstance(w, str):
            errs += self._check_fn(n.name, w)
        return errs


# ---------------------------------------------------------------- runtime

@dataclass
class Event:
    name: str
    payload: dict
    source: str
    timer: tuple | None = None      # (state, index, generation)
    key: str | None = None          # an output of a replicated child: the child's key


def _key(v):
    """The key of a replicated child, as text: "3", "e1", "true"."""
    return "true" if v is True else "false" if v is False else str(v)


class Ctx:
    def __init__(self, comp, ev, item=None):
        self.ev = ev.payload if ev else {}
        self.props = comp.props
        self.item = item
        # the key of the replicated child an event came from (`key` input of its handlers)
        self.key = ev.key if ev is not None and getattr(ev, "key", None) is not None else ""
        self._c = comp

    def now(self) -> _dt.datetime:
        """The wall-clock time of the current step (UTC). The same for every call in a step."""
        return ms_to_dt(self._c.rt.wall)

    def in_(self, state):
        return state in self._c.active


class Comp:
    def __init__(self, d: ComponentDef, rt, parent=None, at=None, props=None):
        self.d, self.rt, self.parent, self.at = d, rt, parent, at
        self.path = (parent.path + "/" if parent and parent.path else "") + (at or "")
        self.data = copy.deepcopy(d.data_init)
        self.props = props or {}
        self.active: set[str] = set()
        self.gen: dict[str, int] = {}
        self.children: dict[str, Comp] = {}
        self.queue: list[Event] = []
        self.alive = True
        self.hist: dict[str, list[str]] = {}    # state with history -> what was active in it when left
        self.rep = None                          # (state, key) for a child made by `replicate`

    # -- conditions and actions
    def cond(self, c, ev):
        if isinstance(c, str):
            return self.d.call(c, self.data, Ctx(self, ev), "guard")
        (k, v), = c.items()
        if k == "in":
            return self.rt.is_in(self, v)
        if k == "all":
            return all(self.cond(x, ev) for x in v)
        if k == "any":
            return any(self.cond(x, ev) for x in v)
        if k == "not":
            return not self.cond(v, ev)
        if k == "implies":
            return (not self.cond(v[0], ev)) or self.cond(v[1], ev)
        raise RunError(k)

    def payload(self, w, ev, item=None):
        if w is None:
            return {}
        if isinstance(w, str):
            return self.d.call(w, self.data, Ctx(self, ev, item), "payload")
        return copy.deepcopy(w)

    def act(self, a, ev, writes):
        rt = self.rt
        if isinstance(a, str):
            new = self.d.call(a, self.data, Ctx(self, ev), "action")
            for k in new:
                if new[k] != self.data[k]:
                    writes.add(k)
                    rt.changed.setdefault(self.path or "", {})[k] = new[k]
            self.data = new
        elif "emit" in a:
            port, cmd = a["emit"].split(".", 1)
            rt.step["commands"].append({"from": self.path or self.d.name, "port": port, "cmd": cmd,
                                        "payload": self.d.canon_msg(a["emit"], self.payload(a.get("with"), ev))})
        elif "raise" in a:
            self.queue.append(Event(a["raise"], self.payload(a.get("with"), ev), "internal"))
        elif "output" in a:
            p = self.payload(a.get("with"), ev)
            if self.parent and self.rep:          # a replicated child: "<State>.<output>", with its key
                self.parent.queue.append(Event(f"{self.rep[0]}.{a['output']}", p, f"child:{self.at}", key=self.rep[1]))
            elif self.parent:
                self.parent.queue.append(Event(f"{self.at}.{a['output']}", p, f"child:{self.at}"))
            else:
                rt.step["outputs"].append({"name": a["output"], "payload": p})
        elif "clear" in a:              # clear history: of that state and of every state inside it
            top = self.d.nodes[a["clear"]]
            for name in [k for k in self.hist if self.d.nodes[k] is top or self.d.nodes[k].is_desc_of(top)]:
                del self.hist[name]
        elif "tell" in a:
            msg = lambda: Event(a["event"], self.payload(a.get("with"), ev), f"parent:{self.path or self.d.name}")  # noqa: E731
            if self.d.nodes[a["tell"]].replicate:
                # one instance (`key`), or every instance in list order
                key = _key(self.d.call(a["key"], self.data, Ctx(self, ev), "payload")) if "key" in a else None
                for name, ch in self.children.items():
                    if ch.rep and ch.rep[0] == a["tell"] and (key is None or ch.rep[1] == key):
                        ch.queue.append(msg())
            else:
                ch = self.children.get(a["tell"])
                if ch:
                    ch.queue.append(msg())
        else:
            raise RunError(f"unknown action {a}")

    # -- entering and exiting
    def enter(self, n: Node, ev):
        self.active.add(n.name)
        self.gen[n.name] = self.gen.get(n.name, 0) + 1
        writes = set()
        for a in n.entry:
            self.act(a, ev, writes)
        for i, b in enumerate(n.after):
            self.rt.schedule(self, n.name, i, b["ms"], self.gen[n.name])
        if n.replicate:
            self.reconcile(n)
        elif n.component:
            props = self.payload(n.props, ev) if n.props else {}
            ch = Comp(self.d.children_defs[n.component], self.rt, self, n.name, props)
            self.children[n.name] = ch
            ch.start()

    def exit(self, n: Node, ev):
        if n.replicate:
            for name in [x for x, ch in self.children.items() if ch.rep and ch.rep[0] == n.name]:
                self.children.pop(name).stop()
        elif n.component and n.name in self.children:
            self.children.pop(n.name).stop()
        writes = set()
        for a in n.exit:
            self.act(a, ev, writes)
        self.active.discard(n.name)
        self.gen[n.name] = self.gen.get(n.name, 0) + 1     # invalidates its timers

    def reconcile(self, n: Node):
        """Replicate: one child per item of the list, keyed by the item's key field, in list order.
        A new key starts a child, a key that is gone stops one, the others get new props."""
        r = n.replicate
        want, seen = [], set()
        for it in self.data.get(r["over"]) or []:
            k = _key(it.get(r["key"]))
            if k in seen:
                raise RunError(f"{self.d.name}.{n.name}: two items with key {k!r} in {r['over']}")
            seen.add(k)
            want.append((k, it))
        mine = {ch.rep[1]: name for name, ch in self.children.items() if ch.rep and ch.rep[0] == n.name}
        for k, name in mine.items():
            if k not in seen:
                self.children.pop(name).stop()
        cd = self.d.children_defs[n.component]
        others = {name: ch for name, ch in self.children.items() if not (ch.rep and ch.rep[0] == n.name)}
        new, started = {}, []
        for k, it in want:
            props = self.payload(r["props"], None, item=it) if "props" in r else copy.deepcopy(it)
            name = f"{n.name}[{k}]"
            ch = self.children.get(name)
            if ch is None:
                ch = Comp(cd, self.rt, self, name, props)
                ch.rep = (n.name, k)
                started.append(ch)
            else:
                ch.props = props
            new[name] = ch
        self.children = {**others, **new}
        for ch in started:
            ch.start()

    def record_history(self, exits):
        """Before leaving: each state with history remembers its active child (shallow) or its
        active atomic states (deep), in document order."""
        for name in exits:
            n = self.d.nodes[name]
            if n.history == "shallow":
                self.hist[name] = [c.name for c in n.children if c.name in self.active]
            elif n.history == "deep":
                self.hist[name] = [x.name for x in sorted((self.d.nodes[a] for a in self.active), key=lambda x: x.order)
                                   if x.kind == "atomic" and x.is_desc_of(n)]

    def history_set(self, n: Node, keep: list, out: list):
        """Enter n so that the remembered states `keep` become active again; defaults elsewhere."""
        out.append(n)
        if n.kind == "xor":
            nxt = next((c for c in n.children if any(k is c or k.is_desc_of(c) for k in keep)), None)
            self.history_set(nxt or self.d.nodes[n.initial], [k for k in keep if nxt and k.is_desc_of(nxt)], out)
        elif n.kind == "and":
            for c in n.children:
                self.history_set(c, [k for k in keep if k.is_desc_of(c)], out)

    def default_set(self, n: Node, out: list):
        out.append(n)
        if n.kind == "xor":
            self.default_set(self.d.nodes[n.initial], out)
        elif n.kind == "and":
            for c in n.children:
                self.default_set(c, out)

    def start(self):
        nodes = []
        self.default_set(self.d.root, nodes)
        for n in nodes:
            self.enter(n, None)
        self.settle()

    def stop(self):
        for name in list(self.children):
            self.children.pop(name).stop()
        for n in sorted((self.d.nodes[s] for s in self.active), key=lambda n: (-n.depth, -n.order)):
            for a in n.exit:
                self.act(a, None, set())
        self.active.clear()
        self.alive = False

    # -- selection and execution
    def atomics(self):
        return sorted((self.d.nodes[s] for s in self.active if self.d.nodes[s].kind == "atomic"), key=lambda n: n.order)

    def domain(self, src: Node, tgt: Node):
        for a in src.ancestors():
            if a.kind == "xor" and tgt.is_desc_of(a):
                return a
        return None     # the component root

    def exit_set(self, src, b):
        if "to" not in b:
            return set()
        dom = self.domain(src, self.d.nodes[b["to"]])
        return {s for s in self.active if dom is None and self.d.nodes[s] is not self.d.root
                or dom is not None and self.d.nodes[s].is_desc_of(dom)}

    def select(self, ev):
        chosen, seen, exits = [], set(), set()
        for a in self.atomics():
            for s in [a, *a.ancestors()]:
                if ev is None:
                    bs = s.always
                elif ev.timer:
                    bs = [s.after[ev.timer[1]]] if s.name == ev.timer[0] else []
                else:
                    bs = s.on.get(ev.name, [])
                hit = next((b for b in bs if "if" not in b or self.cond(b["if"], ev)), None)
                if hit is not None:
                    key = (s.name, id(hit))
                    if key not in seen:
                        seen.add(key)
                        ex = self.exit_set(s, hit)
                        if not (ex & exits):
                            chosen.append((s, hit))
                            exits |= ex
                    break
        return chosen

    def execute(self, chosen, ev):
        exits = set()
        for s, b in chosen:
            exits |= self.exit_set(s, b)
        self.record_history(exits)
        for n in sorted((self.d.nodes[x] for x in exits), key=lambda n: (-n.depth, -n.order)):
            self.exit(n, ev)
        all_writes = set()
        for s, b in chosen:
            writes = set()
            for a in _actions(b.get("do")):
                self.act(a, ev, writes)
            clash = writes & all_writes
            if clash:
                raise RunError(f"{self.d.name}: two transitions in one step wrote {sorted(clash)}")
            all_writes |= writes
            tgt = b.get("to")
            self.rt.step["fired"].append(f"{(self.path + ': ') if self.path else ''}{s.name} -> {tgt or '(internal)'}")
        enter = []
        for s, b in chosen:
            if "to" not in b:
                continue
            tgt = self.d.nodes[b["to"]]
            dom = self.domain(s, tgt)
            path = [tgt]
            for a in tgt.ancestors():
                if a is dom:
                    break
                path.insert(0, a)
            if dom is None:
                path = [n for n in path if n is not self.d.root]
                if self.d.root.kind == "and":         # every region was left: the others start again
                    for c in self.d.root.children:
                        if c not in path:
                            self.default_set(c, enter)
            for n in path[:-1]:
                enter.append(n)
                if n.kind == "and":
                    for c in n.children:
                        if c not in path:
                            self.default_set(c, enter)
            if b.get("history") and b["to"] in self.hist:
                self.history_set(tgt, [self.d.nodes[x] for x in self.hist[b["to"]]], enter)
            else:
                self.default_set(tgt, enter)
        done = set()
        for n in sorted(enter, key=lambda n: (n.depth, n.order)):
            if n.name not in self.active and n.name not in done:
                done.add(n.name)
                self.enter(n, ev)

    def settle(self):
        for _ in range(100):
            ch = self.select(None)
            if not ch:
                return
            self.execute(ch, None)
        raise RunError(f"{self.d.name}: eventless transitions do not settle")

    def macrostep(self, ev):
        ch = self.select(ev)
        if ch:
            self.execute(ch, ev)
        self.settle()
        for name, child in list(self.children.items()):
            if child.rep is None:
                n = self.d.nodes[name]
                if n.props:
                    child.props = self.payload(n.props, None)
        for n in self.d.nodes.values():
            if n.replicate and n.name in self.active:
                self.reconcile(n)

    def accepts(self, name):
        return name in self.d.events or name in self.d.port_events

    def config(self):
        return [n.name for n in self.atomics()]


class Runtime:
    def _init_wall(self, clock=None):
        """Wall-clock time = wall_base + now, unless `wall_source` (a live host's clock) is set. Without a
        `clock` the wall clock starts at the Unix epoch, so it equals `t`, and traces omit it."""
        self.wall_base = parse_time(clock) if clock is not None else 0
        self.wall_set = clock is not None
        self.wall_source = None
        self.wall = self.wall_base

    def __init__(self, spec, clock=None):
        """spec: the path of a spec, or a ComponentDef that is already loaded."""
        self.d = spec if isinstance(spec, ComponentDef) else ComponentDef(spec)
        self.now = 0
        self._init_wall(clock)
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

    # -- clock
    def schedule(self, comp, state, idx, ms, gen):
        self.seq += 1
        heapq.heappush(self.timers, (self.now + ms, self.seq, comp, state, idx, gen))

    def advance(self, ms):
        target = self.now + ms
        while self.timers and self.timers[0][0] <= target:
            due, _, comp, state, idx, gen = heapq.heappop(self.timers)
            self.now = due
            if comp.alive and state in comp.active and comp.gen.get(state) == gen:
                self._begin(f"after {state}", {}, "timer")
                comp.macrostep(Event(f"after:{state}", {}, "timer", (state, idx, gen)))
                self._drain()
                self._end()
        self.now = target

    def set_clock(self, when):
        """Set the wall clock to `when` (RFC 3339) from now on: a script's start date, or a jump.
        Timers run on elapsed time and are not affected."""
        self.wall_base = parse_time(when) - self.now
        self.wall_set = True

    # -- external input
    def send(self, name, payload=None, source="view", target=None):
        """target: path of the component that owns the button (e.g. "Workout"); None delivers to
        every active component that accepts the event."""
        self._begin(name, payload or {}, source)
        ev = Event(name, payload or {}, source)
        hit = []
        if target is None:
            self._deliver(self.root, ev, hit)
        else:
            comp = next((c for c in self._all() if (c.path or "") == target), None)
            if comp is not None and comp.alive and comp.accepts(name):
                hit.append(comp.path)
                comp.macrostep(Event(name, comp.d.canon_msg(name, ev.payload), source))
        if not hit:
            self.step["ignored"] = True
        self._drain()
        self._end()

    def _deliver(self, comp, ev, hit):
        for ch in list(comp.children.values()):
            self._deliver(ch, ev, hit)
        if comp.alive and comp.accepts(ev.name):
            hit.append(comp.path)
            comp.macrostep(Event(ev.name, comp.d.canon_msg(ev.name, ev.payload), ev.source))

    def _all(self, comp=None):
        comp = comp or self.root
        yield comp
        for ch in list(comp.children.values()):
            yield from self._all(ch)

    def _drain(self):
        for _ in range(1000):
            pending = [c for c in self._all() if c.queue]
            if not pending:
                return
            c = pending[0]
            c.macrostep(c.queue.pop(0))
        raise RunError("internal events do not settle")

    # -- queries
    def is_in(self, comp, ref):
        if "/" not in ref:
            return ref in comp.active
        child, rest = ref.split("/", 1)
        ch = comp.children.get(child)
        return bool(ch) and self.is_in(ch, rest)

    def snapshot(self):
        return {c.path or "": c.config() for c in self._all()}

    def data(self, path=""):
        for c in self._all():
            if (c.path or "") == path:
                return c.data
        return None

    # -- trace
    def _begin(self, name, payload, source):
        self.wall = self.wall_source() if self.wall_source else self.wall_base + self.now
        self.step = {"step": len(self.trace), "t": self.now, "event": name, "source": source,
                     "payload": payload, "fired": [], "commands": [], "outputs": []}
        if self.wall_set or self.wall_source:
            self.step["wall"] = rfc3339(self.wall)
        self.changed = {}

    def _end(self):
        s = self.step
        s["changed"] = self.changed
        s["config"] = self.snapshot()
        hist = {c.path or "": dict(sorted(c.hist.items())) for c in self._all()
                if any(n.history for n in c.d.nodes.values())}
        if hist:                                   # only for specs that use history
            s["history"] = hist
        bad = [n for n, c in self.d.invariants.items() if not self.root.cond(c, None)]
        if bad:
            s["violations"] = bad
        self.trace.append(json.loads(json.dumps(s, sort_keys=True)))
