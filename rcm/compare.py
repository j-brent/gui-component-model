"""Compare recordings of a real app with a model that may cover only part of it (content/26-recordings.md).

  python3 -m rcm compare SPEC.yaml MAP.yaml RECORDING.jsonl|FOLDER ... [--script OUT.yaml]

A recording (rcm/recording.schema.json) says what the app did, in the app's own names. The map says
what those names are in the model. Each recorded input is sent to the model, and what can be observed
in both (commands and what the user sees) is compared after every one. A recording ends as

  match             every entry was compared and agrees
  mismatch          the model did something else; the first difference is reported
  not modelled yet  everything agrees up to an input the map does not name; nothing after it is
                    compared, because the model may be in the wrong state by then

Exit code: 0 all match, 1 a mismatch, 2 a recording, map or spec that can't be used, 3 no mismatch
but something not modelled yet.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

from .runtime import ComponentDef, RunError, Runtime, SpecError, load_yaml
from .view import _resolve, _root_type, view_model

SCHEMA = Path(__file__).with_name("recording.schema.json")
MAP_KEYS = {"config", "events", "commands", "observe", "out_of_scope", "tolerance_ms"}
SECTIONS = ("config", "events", "commands", "observe")
MISSING = object()


class InputError(Exception):
    """A recording or map that can't be used."""


class Stop(Exception):
    """about: what differs, without the values, so that two findings can be told apart (rcm/explore.py)."""

    def __init__(self, status, why, about=""):
        super().__init__(why)
        self.status, self.why, self.about = status, why, about


def js(v):
    return json.dumps(v, ensure_ascii=False)


def mismatch(why, about=""):
    return Stop("mismatch", why, about)


# ------------------------------------------------------------------ recordings

def load_recording(path):
    return parse_recording(Path(path).read_text(encoding="utf-8"), path)


def parse_recording(text, path):
    """(header, entries); every entry gets its line number as `line`."""
    from jsonschema import Draft202012Validator
    schema = json.loads(SCHEMA.read_text())
    checks = {k: Draft202012Validator({"$ref": f"#/$defs/{k}", "$defs": schema["$defs"]}) for k in ("header", "entry")}
    rows = []
    for n, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as e:
            raise InputError(f"{path}:{n}: not JSON: {e}") from None
        for err in checks["entry" if rows else "header"].iter_errors(row):
            where = "/".join(map(str, err.absolute_path))
            raise InputError(f"{path}:{n}: {where + ': ' if where else ''}{err.message}")
        if rows:
            if (row["source"] == "start") != (len(rows) == 1):
                raise InputError(f"{path}:{n}: the first entry, and only that one, has source start")
            if rows[-1].get("source") == "end":
                raise InputError(f"{path}:{n}: nothing can follow the end entry")
            if len(rows) > 1 and row["t"] < rows[-1]["t"]:
                raise InputError(f"{path}:{n}: t goes back from {rows[-1]['t']} to {row['t']}")
            row["line"] = n
        rows.append(row)
    if len(rows) < 2:
        raise InputError(f"{path}: a recording needs a header and a start entry")
    return rows[0], rows[1:]


# ------------------------------------------------------------------ the map

def _table_key(v):
    return v if isinstance(v, str) else json.dumps(v)


def _is_path(s):
    return isinstance(s, str) and (s == "$" or s.startswith("$."))


def fetch(path, src):
    """`$.a.b.0` in an app payload; MISSING if it is not there."""
    v = src
    for part in path.split(".")[1:]:
        if isinstance(v, dict) and part in v:
            v = v[part]
        elif isinstance(v, list) and part.isdigit() and int(part) < len(v):
            v = v[int(part)]
        else:
            return MISSING
    return v


def lookup(spec, v, what):
    """Translate v with `values` (and `else`), if the map gives them."""
    if "values" not in spec:
        return v
    table = {_table_key(k): x for k, x in spec["values"].items()}
    if _table_key(v) in table:
        return table[_table_key(v)]
    if "else" in spec:
        return spec["else"]
    raise mismatch(f"the map has no value for {v!r} ({what})")


def fill(t, src, where):
    """A `with` template: "$.path" and {from: "$.path", values: {…}} read the app's payload; the rest is literal."""
    if _is_path(t) or (isinstance(t, dict) and "from" in t):
        path = t if isinstance(t, str) else t["from"]
        v = fetch(path, src)
        if v is MISSING:
            raise mismatch(f"{where}: the recorded payload {js(src)} has no {path}")
        return v if isinstance(t, str) else lookup(t, v, path)
    if isinstance(t, dict):
        return {k: fill(x, src, where) for k, x in t.items()}
    if isinstance(t, list):
        return [fill(x, src, where) for x in t]
    return t


def used_fields(t):
    """Top-level payload fields a template reads; None if it reads the whole payload."""
    if _is_path(t):
        return None if t == "$" else {t.split(".")[1]}
    if isinstance(t, dict) and "from" in t:
        return used_fields(t["from"])
    out = set()
    for x in (t.values() if isinstance(t, dict) else t if isinstance(t, list) else ()):
        u = used_fields(x)
        if u is None:
            return None
        out |= u
    return out


def _all_defs(d, seen=None):
    seen = {} if seen is None else seen
    if d.path.resolve() not in seen:
        seen[d.path.resolve()] = d
        for c in d.children_defs.values():
            _all_defs(c, seen)
    return list(seen.values())


class Map:
    """The checked map. Names it does not mention are 'not modelled yet'; names under out_of_scope
    are left out on purpose."""

    def __init__(self, path, d):
        try:
            m = load_yaml(Path(path).read_text(encoding="utf-8")) or {}
        except Exception as e:
            raise InputError(f"{path}: {e}") from None
        self.errs = []
        if not isinstance(m, dict):
            raise InputError(f"{path}: a map is a record with some of {sorted(MAP_KEYS)}")
        self._keys("map", m, MAP_KEYS)
        self.d, self.defs = d, _all_defs(d)
        self.tolerance = m.get("tolerance_ms", 1)
        if type(self.tolerance) is not int or self.tolerance < 0:
            self.errs.append("tolerance_ms is a whole number of milliseconds, 0 or more")
        scope = m.get("out_of_scope") or {}
        self._keys("out_of_scope", scope, {*SECTIONS, "transitions"})
        self.skip = {s: set((scope.get(s) or {})) for s in SECTIONS}
        self.skip_transitions = set(scope.get("transitions") or {})      # read by rcm/coverage.py
        self.config = m.get("config")
        if self.config is not None:
            self._event("config", self.config)
        self.events = {}
        for name, rules in (m.get("events") or {}).items():
            rules = [{"event": r} if isinstance(r, str) else r for r in (rules if isinstance(rules, list) else [rules])]
            self.events[name] = rules
            for r in rules:
                self._event(f"events: {name}", r)
        self.commands = {}
        for name, c in (m.get("commands") or {}).items():
            c = {"command": c} if isinstance(c, str) else c
            self.commands[name] = c
            if not self._record(f"commands: {name}", c, {"command", "with"}, "command"):
                continue
            if not any(c["command"] == f"{p}.{x}" for cd in self.defs for p, pd in cd.ports.items()
                       for x in (pd.get("commands") or {})):
                self.errs.append(f"commands: {name}: no component sends '{c['command']}'")
        self.mapped = {c.get("command") for c in self.commands.values() if isinstance(c, dict)}
        self.observe = {}
        for name, o in (m.get("observe") or {}).items():
            o = {"path": o} if isinstance(o, str) else o
            self.observe[name] = o
            self._observe(f"observe: {name}", o)
        for s, names in (("events", self.events), ("commands", self.commands), ("observe", self.observe)):
            for n in sorted(self.skip[s] & set(names)):
                self.errs.append(f"{s}: {n} is both mapped and out of scope")
        if self.errs:
            raise InputError(f"{path}:\n  " + "\n  ".join(self.errs))

    def _keys(self, where, x, allowed):
        for k in set(x) - allowed:
            self.errs.append(f"{where}: unknown key '{k}' (use {', '.join(sorted(allowed))})")

    def _record(self, where, x, allowed, need):
        if not isinstance(x, dict) or need not in x:
            self.errs.append(f"{where}: needs '{need}'")
            return False
        self._keys(where, x, allowed)
        return True

    def _event(self, where, r):
        if isinstance(r, dict) and "timer" in r:
            self._keys(where, r, {"timer", "when"})
            if not any(r["timer"] in cd.nodes and cd.nodes[r["timer"]].after for cd in self.defs):
                self.errs.append(f"{where}: no state '{r['timer']}' has a timer (after)")
        elif self._record(where, r, {"event", "with", "when", "target", "key"}, "event"):
            if not any(r["event"] in cd.events or r["event"] in cd.port_events for cd in self.defs):
                self.errs.append(f"{where}: no component declares the event '{r['event']}'")
            if "key" in r and "target" not in r:
                self.errs.append(f"{where}: key needs a target")
        if isinstance(r, dict):
            for p in r.get("when") or {}:
                if not _is_path(p):
                    self.errs.append(f"{where}: when: '{p}' is not a path such as $.id")

    def _state(self, ref):
        d = self.d
        *path, last = ref.split("/")
        for p in path:
            n = d.nodes.get(p.split("[")[0])          # Board[1]: one child of a replicated state
            d = d.children_defs.get(n.component) if n and n.component else None
            if d is None:
                return False
        return last in d.nodes

    def _observe(self, where, o):
        if isinstance(o, dict) and "in" in o:
            self._keys(where, o, {"in", "else"})
            for s in o["in"]:
                if not self._state(s):
                    self.errs.append(f"{where}: unknown state '{s}'")
        elif self._record(where, o, {"path", "values", "else"}, "path"):
            p = o["path"]
            if not str(p).startswith("/") or _resolve(str(p).replace("*", "0"), _root_type(self.d), None) is None:
                self.errs.append(f"{where}: '{p}' is not in the view-model")


def view_value(vm, path):
    """A path into the view-model; `*` takes the rest of the path from every item. None if it is not there."""
    def go(v, parts):
        if not parts:
            return v
        p, rest = parts[0], parts[1:]
        if p == "*":
            return [go(x, rest) for x in v] if isinstance(v, list) else None
        if isinstance(v, dict):
            return go(v.get(p), rest)
        if isinstance(v, list) and p.isdigit() and int(p) < len(v):
            return go(v[int(p)], rest)
        return None
    return go(vm, [p for p in path.split("/") if p])


def same(a, b):
    """JSON equality: 3 is 3.0, but true is not 1."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(same, a, b))
    return a == b


# ------------------------------------------------------------------ comparing

class Comparison:
    """One recording against the model. `status`, `why` and `at` (the entry it stopped at) hold the result."""

    def __init__(self, mp, path, recording=None):
        """recording: (header, entries), if it is already loaded."""
        self.map, self.path = mp, path
        self.header, self.entries = recording or load_recording(path)
        self.gaps = {}                   # what was left out of the comparison: kind -> names
        self.script = []
        self.compared = Counter()
        self.seen = {}
        self.offset = 0                  # model time - app time
        self.slack = 0                   # ms the model was held back to keep the app's order
        self.rt = None
        self.done = 0                    # entries that match
        self.steps = 0                   # trace steps up to the end of the last of them
        self.at = None
        self.status, self.why, self.about = "match", "", ""
        i = 0
        try:
            while i < len(self.entries):
                self.at = self.entries[i]
                i += self._entry(i)
                self.done, self.steps = i, len(self.rt.trace)
            self.at = None
            if not self.compared:
                raise Stop("not modelled yet", "no command or observation in this recording is mapped, so nothing was compared")
        except Stop as s:
            self.status, self.why, self.about = s.status, s.why, s.about
        except RunError as e:
            self.status, self.why, self.about = "mismatch", f"the model fails: {e}", "model fails"

    def gap(self, kind, name):
        self.gaps.setdefault(kind, set()).add(name)

    # -- one entry (or several timers of the same millisecond); returns how many entries were used
    def _entry(self, i):
        e = self.entries[i]
        if e["source"] == "start":
            return self._start(e)
        if e["source"] == "end":                 # a timer due just now may not have fired in the app yet
            self._run_until(e["t"] + self.offset - self.map.tolerance, i)
            return 1
        rule = self._rule(e)
        t = e["t"] + self.offset
        if rule and "timer" in rule:
            return self._timers(i, rule, t)
        self._run_until(t, i)
        first = len(self.rt.trace)
        if rule:
            self._send(rule, e.get("payload") or {}, f"event {e['event']}")
        self._check([e], first)
        return 1

    def _start(self, e):
        self.rt = Runtime(self.map.d, clock=self.header.get("clock"))
        if "clock" in self.header:
            self.script.append({"clock": self.header["clock"]})
        self.offset = -e["t"]
        cfg = self.header["config"]
        used = set()
        if self.map.config:
            self._send(self.map.config, cfg, "config")
            used = used_fields(self.map.config.get("with", "$"))
        if used is not None:
            for k in set(cfg) - used - self.map.skip["config"]:
                self.gap("configuration", k)
        self._check([e], 0)
        return 1

    def _rule(self, e):
        """How the map translates this event; None if it is out of scope."""
        name, payload = e["event"], e.get("payload") or {}
        if name in self.map.skip["events"]:
            return None
        for r in self.map.events.get(name, []):
            if all(same(fetch(p, payload), v) for p, v in (r.get("when") or {}).items()):
                return r
        raise Stop("not modelled yet", f"the event {name} is not in the map" if name not in self.map.events
                   else f"no `when` of the event {name} fits {js(payload)}")

    def _send(self, r, src, where):
        payload = fill(r["with"], src, where) if "with" in r else src
        used = used_fields(r["with"]) if "with" in r else None
        if used is not None and where != "config":
            name = where.split(" ", 1)[1]
            for k in src:
                if k not in used and f"{name}.{k}" not in self.map.skip["events"]:
                    self.gap("event payloads", f"{name}.{k}")
        target = r.get("target")
        if "key" in r:
            target = f"{target}[{fill(r['key'], src, where)}]"
        name = r["event"]
        port = any(name in cd.port_events for cd in self.map.defs)
        step = {("port" if port else "view"): name}
        if payload:
            step["with"] = payload
        if target:
            step["target"] = target
        self.script.append(step)
        try:
            self.rt.send(name, payload, "port:" + name.split(".")[0] if port else "view", target)
        except RunError:
            raise
        except Exception as x:           # e.g. a value the event's message type does not take
            raise mismatch(f"the model does not take {name} with {js(payload)}: {x}") from None

    # -- time
    def _due(self):
        """When the model's next timer fires, or None."""
        return min((due for due, _, c, s, _, gen in self.rt.timers
                    if c.alive and s in c.active and c.gen.get(s) == gen), default=None)

    def _advance(self, to):
        ms = to - self.rt.now
        if ms > 0:
            if self.script and "advance" in self.script[-1]:
                self.script[-1]["advance"] += ms
            else:
                self.script.append({"advance": ms})
        if ms >= 0:
            self.rt.advance(ms)

    def _run_until(self, t, i):
        """Bring the model to time t. A timer that fires on the way was not recorded, so it must not
        do anything that shows, unless the app's own timer is recorded just after this entry."""
        while (due := self._due()) is not None and due <= t:
            if due >= t - self.map.tolerance and self._timer_follows(i):
                self.slack += t - (due - 1)
                self.offset -= t - (due - 1)
                t = due - 1
                break
            self._unrecorded(due)
        self._advance(t)

    def _timer_follows(self, i):
        t = self.entries[i]["t"]
        for e in self.entries[i + 1:]:
            if e["t"] > t + self.map.tolerance:
                return False
            if any("timer" in r for r in self.map.events.get(e["event"], [])):
                return True
        return False

    def _unrecorded(self, due):
        first = len(self.rt.trace)
        self._advance(due)
        steps = self.rt.trace[first:]
        name = ", ".join(s["event"] for s in steps)
        try:
            self._check_steps(steps, [], "the app recorded nothing")
        except Stop as s:
            raise mismatch(f"the model's timer '{name}' fired at t={due - self.offset}, before this entry; {s.why}",
                           f"unrecorded {name}") from None

    def _timers(self, i, rule, t):
        """The app's timers of one millisecond, against the model's."""
        group, want = [], Counter()
        for e in self.entries[i:]:
            if e["t"] != self.entries[i]["t"]:
                break
            r = rule if not group else self._rule(e) if e["event"] in self.map.events else None
            if not (r and "timer" in r):
                break
            group.append(e)
            want[f"after {r['timer']}"] += 1
        near = self.map.tolerance + self.slack
        while (due := self._due()) is not None and due < t - near:
            self._unrecorded(due)
        first = len(self.rt.trace)
        while True:
            missing = want - Counter(s["event"] for s in self.rt.trace[first:])
            if not missing:
                break
            due = self._due()
            if due is None or due > t + near:
                names = ", ".join(missing)
                raise mismatch(f"the app's timer fired, but the model's '{names}' did not: " + (
                    "no timer is running" if due is None else f"its next timer is due at t={due - self.offset}"), f"missing {names}")
            self._advance(due)
        self.offset += self.rt.now - t
        self.slack = 0
        self._check(group, first)
        return len(group)

    # -- what shows
    def _check(self, entries, first):
        for e in entries:
            for k, v in (e.get("seen") or {}).items():
                self.seen[k] = v
        self._check_steps(self.rt.trace[first:], [c for e in entries for c in e.get("commands") or []], "the app shows")

    def _check_steps(self, steps, app_commands, app_says):
        for s in steps:
            if s.get("violations"):
                raise mismatch(f"the model's own invariant is violated: {', '.join(s['violations'])}")
        self._commands(steps, app_commands)
        self._observations(app_says)

    def _commands(self, steps, app_commands):
        """Per port, the same commands in the same order. The order between two ports is not compared."""
        app, model = {}, {}
        for c in app_commands:
            name, src = c["command"], c.get("payload") or {}
            if name in self.map.skip["commands"]:
                continue
            m = self.map.commands.get(name)
            if m is None:
                self.gap("commands of the app", name)
                continue
            payload = fill(m["with"], src, f"command {name}") if "with" in m else src
            used = used_fields(m["with"]) if "with" in m else None
            for k in src if used is not None else ():
                if k not in used and f"{name}.{k}" not in self.map.skip["commands"]:
                    self.gap("command payloads", f"{name}.{k}")
            cd = next(cd for cd in self.map.defs if m["command"].split(".")[0] in cd.ports
                      and m["command"].split(".")[1] in (cd.ports[m["command"].split(".")[0]].get("commands") or {}))
            try:
                payload = cd.canon_msg(m["command"], payload)
            except Exception as x:
                raise mismatch(f"the app's command {name} is not a {m['command']}: {x}") from None
            app.setdefault(m["command"].split(".")[0], []).append((m["command"], payload))
        for s in steps:
            for c in s["commands"]:
                name = f"{c['port']}.{c['cmd']}"
                if name in self.map.mapped:
                    model.setdefault(c["port"], []).append((name, c["payload"] or {}))
                elif name not in self.map.skip["commands"]:
                    self.gap("commands of the model", name)

        def text(cs):
            return ", ".join(f"{n} {js(p)}" for n, p in cs) or "nothing"
        for port in sorted(app.keys() | model.keys()):
            a, b = app.get(port, []), model.get(port, [])
            self.compared["commands"] += len(a)
            if len(a) != len(b) or not all(x[0] == y[0] and same(x[1], y[1]) for x, y in zip(a, b)):
                raise mismatch(f"commands on {port}: the app sent {text(a)}; the model sent {text(b)}", f"commands on {port}")

    def _observations(self, app_says):
        vm = json.loads(json.dumps(view_model(self.rt.root)))
        diffs, about = [], ""
        for name, want in self.seen.items():
            if name in self.map.skip["observe"]:
                continue
            o = self.map.observe.get(name)
            if o is None:
                self.gap("observations", name)
                continue
            if "in" in o:
                hit = [v for s, v in o["in"].items() if self.rt.is_in(self.rt.root, s)]
                if not hit and "else" not in o:
                    diffs.append(f"{name}: the app shows {js(want)}; the map gives no value for {self.config()}")
                    about = about or name
                    continue
                got = hit[0] if hit else o["else"]
            else:
                try:
                    got = lookup(o, view_value(vm, o["path"]), o["path"])
                except Stop as s:
                    diffs.append(f"{name}: {s.why}")
                    about = about or name
                    continue
            self.compared["observations"] += 1
            if not same(want, got):
                diffs.append(f"{name}: the app shows {js(want)}, the model {js(got)}")
                about = about or name
        if diffs:
            raise mismatch(("" if app_says == "the app shows" else app_says + ". ") + "; ".join(diffs), about)

    def config(self):
        return "; ".join((f"{k}: " if k else "") + ", ".join(v) for k, v in self.rt.snapshot().items() if v)

    # -- reporting
    def report(self):
        n = len(self.entries)
        head = {"match": "ok  ", "mismatch": "FAIL", "not modelled yet": "part"}[self.status]
        out = [f"{head} {self.path}: {self.status}, " + (
            f"{n} entries" if self.status == "match" else f"{self.done} of {n} entries match")
            + f" ({self.compared['observations']} observations, {self.compared['commands']} commands compared)"]
        if self.at:
            e = self.at
            out.append(f"     line {e['line']}, t={e['t']}: {e['event']}"
                       + (f" {js(e['payload'])}" if e.get("payload") else ""))
        if self.why:
            out.append(f"     {self.why}")
        if self.status == "mismatch" and self.rt:
            s = self.rt.trace[-1]
            out.append(f"     the model's last step: {s['event']}, {'; '.join(s['fired']) or 'no transition'}; now in {self.config()}")
        return "\n".join(out)

    def script_text(self):
        """The inputs sent to the model, as a script for `rcm run`, `rcm viz` and the rest."""
        head = f"# From {Path(self.path).name} by `rcm compare`: {self.status}, {self.done} of {len(self.entries)} entries.\n"
        return head + "".join(f"- {js(s)}\n" for s in self.script)


def compare_all(spec, map_path, paths):
    """(map, one Comparison per recording); a folder stands for the .jsonl files in it."""
    files = []
    for r in map(Path, paths):
        found = sorted(r.glob("*.jsonl")) if r.is_dir() else [r]
        if not found:
            raise InputError(f"{r}: no .jsonl files")
        files += found
    mp = Map(map_path, ComponentDef(spec))
    return mp, [Comparison(mp, f) for f in files]


UNUSABLE = (InputError, SpecError, OSError, UnicodeDecodeError)


def main(argv):
    args = list(argv)
    script = None
    if "--script" in args:
        i = args.index("--script")
        if i + 1 >= len(args):
            print("--script needs a file name", file=sys.stderr)
            return 2
        script = args[i + 1]
        del args[i:i + 2]
    if len(args) < 3 or any(a.startswith("--") for a in args):
        print(__doc__, file=sys.stderr)
        return 2
    spec, map_path, *rest = args
    try:
        _, results = compare_all(spec, map_path, rest)
        if script and len(results) != 1:
            raise InputError("--script takes one recording")
    except UNUSABLE as e:
        print(e, file=sys.stderr)
        return 2
    gaps = {}
    for r in results:
        print(r.report())
        for kind, names in r.gaps.items():
            gaps.setdefault(kind, set()).update(names)
    if gaps:
        print("\nnot compared, because the map does not mention them:")
        for kind in sorted(gaps):
            print(f"  {kind}: {', '.join(sorted(gaps[kind]))}")
    count = Counter(r.status for r in results)
    print("\n" + ", ".join(f"{count[s]} {s}" for s in ("match", "mismatch", "not modelled yet") if count[s]))
    if script:
        Path(script).write_text(results[0].script_text(), encoding="utf-8")
        print(f"wrote {script}")
    return 1 if count["mismatch"] else 3 if count["not modelled yet"] else 0
