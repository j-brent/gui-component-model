"""Classify a component: its modes, and which structure its behaviour forces (content/23-structure.md).

Modes. A mode is what the program offers its environment at a settled moment: the events it can
handle (a branch on an active state, guards ignored; view events and port events) and the timers it
has running (by duration). Two configurations that offer the same are one mode. The spec is
mode-minimal when no two reachable configurations offer the same.

Forced structure. The program's scripts are run with the reference interpreter, recording after every
step the configuration, the mode and every pending timer. Three kinds of witness are searched for and
each one is confirmed by replaying from the same point:

  span   (not flat)          an external step changes the mode while a timer owned by a non-root state
                             stays pending without restart, and that timer later fires with an effect
                             at a time the step's own time does not decide (checked by delaying it)
  cross  (not a tree)        from one configuration, one input cancels timer A (leaves its owner without
                             it firing) and keeps timer B, and another input cancels B and keeps A.
                             Proven only for the step-level equivalence; a conjecture for the effect-level
                             one (content/23-structure.md, T3)
Replicate is forced only by an unbounded number of pending timers, which no script can show: the tool
reports the largest number it saw.

A witness proves its class (under the theorem's assumptions: dense time, the same data record, no
clock port). Finding none proves nothing: the scripts may not reach the behaviour.
"""
from __future__ import annotations

import heapq
import json
from collections import Counter, defaultdict
from pathlib import Path

from .runtime import Event, Runtime, load_yaml, start_clock


# ------------------------------------------------------------------ a runtime that records

class Probe(Runtime):
    """The reference runtime, recording a snapshot after every step and able to stop after step k."""

    def __init__(self, spec_path, stop_after=None, clock=None):
        self.snaps = []
        self.stop_after = stop_after
        self.stopped = False
        self._fired = None
        self._action = None
        super().__init__(spec_path, clock)

    def _end(self):
        super()._end()
        s = self.trace[-1]
        snap = {"t": s["t"], "event": s["event"], "source": s["source"], "payload": s.get("payload") or {},
                "action": self._action, "fired_timer": self._fired,
                "config": {p: tuple(c) for p, c in s["config"].items()},
                "offer": offer(self), "pending": pending(self)}
        prev = self.snaps[-1] if self.snaps else None
        snap["effect"] = bool(s["changed"] or s["commands"] or s["outputs"]
                              or (prev is not None and prev["offer"] != snap["offer"]))
        self.snaps.append(snap)
        self._fired = None
        if self.stop_after is not None and len(self.trace) - 1 >= self.stop_after:
            self.stopped = True

    def advance(self, ms, until=None):
        """As Runtime.advance; stops early after the step `stop_after`, or after the timer `until` fired."""
        target = self.now + ms
        while self.timers and self.timers[0][0] <= target and not self.stopped:
            due, _, comp, state, idx, gen = heapq.heappop(self.timers)
            self.now = due
            if comp.alive and state in comp.active and comp.gen.get(state) == gen:
                self._fired = (comp.path or "", state, idx, gen)
                fired = self._fired
                self._begin(f"after {state}", {}, "timer")
                comp.macrostep(Event(f"after:{state}", {}, "timer", (state, idx, gen)))
                self._drain()
                self._end()
                if until is not None and fired[:3] == until:
                    return True
        if not self.stopped:
            self.now = target
        return False


def pending(rt):
    """Every timer that will still fire: {(component path, state, index, generation): due}."""
    out = {}
    for due, _, comp, state, idx, gen in rt.timers:
        if comp.alive and state in comp.active and comp.gen.get(state) == gen:
            out[(comp.path or "", state, idx, gen)] = due
    return out


def offer(rt):
    """The mode: events each active component can handle (guards ignored) and the timers it runs."""
    events, timers = set(), Counter()
    for comp in rt._all():
        if not comp.alive:
            continue
        accepted = comp.d.events | comp.d.port_events
        for s in comp.active:
            n = comp.d.nodes[s]
            events |= {(comp.d.name, e) for e in n.on if e in accepted}
            timers.update((comp.d.name, b["ms"]) for b in n.after)
    return frozenset(events), tuple(sorted(timers.items()))


def actions(script):
    return [a for a in (load_yaml(Path(script).read_text()) or []) if "expect" not in a]


def apply(rt, a, i):
    rt._action = i
    if "clock" in a:
        rt.set_clock(a["clock"])
    elif "view" in a:
        rt.send(a["view"], a.get("with"), "view", a.get("target"))
    elif "port" in a:
        rt.send(a["port"], a.get("with"), "port:" + a["port"].split(".")[0])
    elif "advance" in a:
        rt.advance(a["advance"])


def run(spec, acts, stop_after=None):
    rt = Probe(spec, stop_after, start_clock(acts))
    for i, a in enumerate(acts):
        if rt.stopped:
            break
        apply(rt, a, i)
    return rt


def wait_for(rt, tid, limit=10_000_000):
    """From where rt stands, add no input and let time pass until timer tid (path, state, index) fires."""
    rt.stopped, rt.stop_after = False, None
    n = len(rt.snaps)
    hit = rt.advance(limit, until=tid)
    return hit, rt.snaps[n:]


def _owner_is_root(rt, tid):
    path, state, _, _ = tid
    return path == "" and state == rt.d.root.name


# ------------------------------------------------------------------ witnesses

def find_spans(spec, scripts):
    """One confirmed span per owning timer: {(path, state, index): witness}."""
    found, tried = {}, set()
    for script, acts, rt in scripts:
        snaps = rt.snaps
        for k in range(1, len(snaps)):
            s, before = snaps[k], snaps[k - 1]
            if s["source"] in ("timer", "init") or before["offer"] == s["offer"]:
                continue
            for tid in sorted(set(before["pending"]) & set(s["pending"])):
                key = tid[:3]
                if key in found or (key, script) in tried or _owner_is_root(rt, tid):
                    continue
                tried.add((key, script))
                w = _confirm_span(spec, acts, k, s, tid, before["pending"][tid])
                if w:
                    w.update(script=Path(script).name, step=k, t=s["t"], event=s["event"], timer=key)
                    found[key] = w
    return found


def _confirm_span(spec, acts, k, s, tid, due):
    rt = run(spec, acts, stop_after=k)
    hit, steps = wait_for(rt, tid[:3])
    if not hit or not steps[-1]["effect"] or steps[-1]["t"] != due:
        return None
    i = s["action"]                                    # the same input one millisecond later
    shifted = acts[:i] + [{"advance": 1}] + acts[i:]
    rt2 = run(spec, shifted, stop_after=k)
    s2 = rt2.snaps[k] if len(rt2.snaps) > k else None
    if not s2 or s2["event"] != s["event"] or s2["t"] != s["t"] + 1 or s2["offer"] != s["offer"]:
        return None
    if not any(t[:3] == tid[:3] for t in s2["pending"]):
        return None
    hit2, steps2 = wait_for(rt2, tid[:3])
    if not hit2 or steps2[-1]["t"] != due or not steps2[-1]["effect"]:
        return None
    return {"fires": due, "fires_event": steps[-1]["event"]}


def find_crosses(spec, scripts):
    """Confirmed crosses: two timers, each of which some input ends while keeping the other."""
    ends = defaultdict(list)          # (x, kept, ended) -> [(script, acts, k)]
    for script, acts, rt in scripts:
        snaps = rt.snaps
        for k in range(1, len(snaps)):
            before, after = snaps[k - 1], snaps[k]
            if after["source"] == "init":
                continue
            x = (tuple(sorted(before["config"].items())), frozenset(t[:3] for t in before["pending"]))
            kept = [t for t in before["pending"] if t in after["pending"]]
            ended = [t for t in before["pending"]                 # cancelled, not fired: its owner was left
                     if t not in after["pending"] and t != after["fired_timer"]]
            for a in kept:
                for b in ended:
                    if a[:3] != b[:3]:
                        ends[(x, a[:3], b[:3])].append((script, acts, k, after))
    found, tried = {}, set()
    for (x, a, b), sites in ends.items():
        pair = tuple(sorted([a, b]))
        if pair in found or (x, pair) in tried or (x, b, a) not in ends:
            continue
        tried.add((x, pair))
        for script, acts, k, after in sites:
            other = ends[(x, b, a)][0]
            ok = _confirm_cross(spec, acts, k, other, a, b)
            if ok:
                found[pair] = {"script": Path(script).name, "step": k, "keeps": a, "ends": b,
                               "by": after["event"], "other": ok}
                break
    return found


def _confirm_cross(spec, acts, k, other, a, b):
    """From the state before step k of this run, the other input must keep b and end a."""
    _, oacts, ok, oafter = other
    rt = run(spec, acts, stop_after=k - 1)
    before = rt.snaps[-1]["pending"]
    ta = next((t for t in before if t[:3] == a), None)
    tb = next((t for t in before if t[:3] == b), None)
    if ta is None or tb is None:
        return None
    if oafter["source"] == "timer":                  # the other input is waiting: the next step must be that timer
        rt.stopped, rt.stop_after = False, len(rt.trace)
        rt.advance(10_000_000)
        got = rt.snaps[-1]
        if got["fired_timer"] is None or got["fired_timer"][:3] != oafter["fired_timer"][:3]:
            return None
    else:
        rt.stopped, rt.stop_after = False, None
        oa = oacts[oafter["action"]]
        apply(rt, oa, None)
        got = rt.snaps[-1]
        if got["event"] != oafter["event"]:
            return None
    if tb in got["pending"] and ta not in got["pending"]:
        return got["event"]
    return None


def static_timer_bound(d, seen=frozenset()):
    """The most timers the spec can have pending at once if every nested or replicated component had
    one instance: the maximum over exclusive children, the sum over parallel ones."""
    def node(n):
        k = len(n.after)
        if n.component and n.component not in seen:
            k += static_timer_bound(d.children_defs[n.component], seen | {n.component})
        if n.children:
            sub = [node(c) for c in n.children]
            k += sum(sub) if n.kind == "and" else max(sub)
        return k
    return node(d.root)


def uses_replicate(d):
    return any(n.replicate for n in d.nodes.values()) or any(uses_replicate(c) for c in d.children_defs.values())


# ------------------------------------------------------------------ modes

def modes(scripts):
    by_offer = defaultdict(set)
    for _, _, rt in scripts:
        for s in rt.snaps[1:]:
            by_offer[s["offer"]].add(tuple(sorted(s["config"].items())))
    configs = set().union(*by_offer.values()) if by_offer else set()
    merges = []
    for off, cs in by_offer.items():
        if len(cs) > 1:
            leaves = [set((p, x) for p, c in cfg for x in c) for cfg in cs]
            varying = set().union(*leaves) - set.intersection(*leaves)
            merges.append((off, len(cs), sorted(f"{p + '/' if p else ''}{x}" for p, x in varying)))
    return len(configs), len(by_offer), sorted(merges, key=lambda m: -m[1])


# ------------------------------------------------------------------ the report

def classify(spec, script_paths):
    scripts = []
    for p in script_paths:
        acts = actions(p)
        scripts.append((str(p), acts, run(spec, acts)))
    d = scripts[0][2].d if scripts else Probe(spec).d
    spans = find_spans(spec, scripts)
    crosses = find_crosses(spec, scripts)
    most = max((len(s["pending"]) for _, _, rt in scripts for s in rt.snaps), default=0)
    bound = static_timer_bound(d)
    n_cfg, n_modes, merges = modes(scripts)
    cls = ("not a tree (needs Parallel)" if crosses
           else "not flat (needs Nest or Parallel)" if spans else "no witness: may be flat")
    return {"component": d.name, "scripts": len(scripts), "steps": sum(len(rt.snaps) for _, _, rt in scripts),
            "class": cls, "spans": spans, "crosses": crosses, "pending_max": most, "pending_bound": bound,
            "replicate": uses_replicate(d), "configurations": n_cfg, "modes": n_modes, "merges": merges}


def report(r):
    out = [f"{r['component']}: {r['scripts']} scripts, {r['steps']} steps"]
    out.append(f"modes: {r['modes']} modes over {r['configurations']} reachable configurations"
               + ("  (mode-minimal)" if not r["merges"] else ""))
    for off, n, varying in r["merges"]:
        ev = ", ".join(sorted(e for _, e in off[0])) or "-"
        tm = ", ".join(f"{ms} ms" + (f" x{c}" if c > 1 else "") for (_, ms), c in off[1]) or "-"
        out.append(f"  one mode, {n} configurations, differing in {', '.join(varying)}")
        out.append(f"      offers {ev}; runs {tm}")
    out.append(f"structure: {r['class']}   (a witness proves it; finding none proves nothing)")
    if r["spans"]:
        out.append("not flat: a timer outlives a change of mode (span)")
        for (p, st, i), w in r["spans"].items():
            out.append(f"  timer {i} of {p + '/' if p else ''}{st} survives `{w['event']}` at {w['t']} ms "
                       f"({w['script']}, step {w['step']}), the mode changes, and it fires at {w['fires']} ms "
                       f"whether the step comes then or 1 ms later")
    if r["crosses"]:
        out.append("not a tree: two timers, each cancelled while the other runs on (cross)")
        for pair, w in r["crosses"].items():
            a, b = w["keeps"], w["ends"]
            name = lambda t: f"{t[0] + '/' if t[0] else ''}{t[1]}"  # noqa: E731
            out.append(f"  {name(a)} and {name(b)}: `{w["by"]}` cancels {name(b)} and keeps {name(a)}; "
                       f"from the same point `{w['other']}` ends {name(a)} and keeps {name(b)} "
                       f"({w['script']}, step {w['step']})")
    if r["replicate"]:
        out.append(f"Replicate: up to {r['pending_max']} timers pending at once in these scripts (this spec "
                   f"with one instance of each child: {r['pending_bound']}). Replicate is forced only if the "
                   "number has no limit, which no script can show")
    if not (r["spans"] or r["crosses"]):
        out.append("no witness for Nest or Parallel in these scripts")
    return out


def main(args):
    spec = Path(args[0])
    scripts = [Path(a) for a in args[1:] if not a.startswith("--")]
    if not scripts:
        scripts = sorted((spec.parent / "scripts").glob("*.yaml"))
    r = classify(spec, scripts)
    if "--json" in args:
        r = {**r, "spans": {"/".join(map(str, k)): v for k, v in r["spans"].items()},
             "crosses": [{"pair": [list(x) for x in k], **v} for k, v in r["crosses"].items()],
             "merges": [{"configurations": n, "varying": v} for _, n, v in r["merges"]]}
        print(json.dumps(r, indent=1, default=list))
    else:
        print("\n".join(report(r)))
    return 0
