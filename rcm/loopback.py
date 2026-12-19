"""Loopback: a live app's component and a simulator component, connected port to port.

A simulator is an ordinary component whose ports mirror the app's ports (specs/hmi/sim.yaml):
every command the app emits on a looped port is delivered to the simulator as the port event of
the same name, and every command the simulator emits is delivered to the app as a port event.
The looped ports are the simulator's ports; the app's other ports keep their adapters.

This module is the reference for the wiring that every host repeats (rcm/hosts/qt_host.py,
rcm/hosts/cpp/host.cpp, rcm/hosts/rust/src/host.rs). The order is part of the definition, so
that every target produces the same traces for the same live script:

  - after anything happens, collect the new commands: the app's first, then the simulator's,
    each in trace order, and append them to one first-in-first-out queue;
  - deliver the queue one event at a time, collecting after each delivery;
  - time advances in slices of at most 50 ms (the live clock's tick): the app's timers first,
    then the simulator's, then collect and deliver.

  python3 -m rcm live APP.yaml SIM.yaml SCRIPT.yaml     play a live script, print both traces
"""
from __future__ import annotations

from collections import deque
from pathlib import Path

from .runtime import ComponentDef, Runtime, load_yaml, start_clock

SLICE_MS = 50


def _tree(d, seen=None):
    seen = seen if seen is not None else {}
    if d.name not in seen:
        seen[d.name] = d
        for cd in d.children_defs.values():
            _tree(cd, seen)
    return list(seen.values())


def check_mirror(app: ComponentDef, sim: ComponentDef) -> list[str]:
    """The simulator must accept every command the app (or a nested component) sends on a looped
    port, with the same message type, and may only send what the app accepts on that port."""
    errs = []
    sends, accepts = {}, {}
    for d in _tree(app):
        for p, pd in d.ports.items():
            for c, t in (pd.get("commands") or {}).items():
                sends[f"{p}.{c}"] = t
            for e, t in (pd.get("events") or {}).items():
                accepts[f"{p}.{e}"] = t
    for p, pd in sim.ports.items():
        if p not in {k.split(".")[0] for k in list(sends) + list(accepts)}:
            errs.append(f"{sim.name}: port {p} is not a port of {app.name}")
        for e, t in (pd.get("events") or {}).items():
            if f"{p}.{e}" not in sends:
                errs.append(f"{sim.name}: event {p}.{e} is never sent by {app.name}")
            elif sends[f"{p}.{e}"] != t:
                errs.append(f"{sim.name}: {p}.{e} carries {t}, {app.name} sends {sends[f'{p}.{e}']}")
        for c, t in (pd.get("commands") or {}).items():
            if f"{p}.{c}" not in accepts:
                errs.append(f"{sim.name}: command {p}.{c} is not a port event of {app.name}")
            elif accepts[f"{p}.{c}"] != t:
                errs.append(f"{sim.name}: {p}.{c} carries {t}, {app.name} expects {accepts[f'{p}.{c}']}")
    for k in sends:
        p = k.split(".")[0]
        if p in sim.ports and k not in {f"{p}.{e}" for e in (sim.ports[p].get("events") or {})}:
            errs.append(f"{sim.name}: does not accept {k}, which {app.name} sends")
    return errs


class Loopback:
    """Two runtimes and the wiring between them. `adapters`: port -> fn(cmd, payload) -> [(ev, payload)]
    for the app's ports the simulator does not play. Without a simulator (sim=None) it is the
    plain live wiring: adapters only."""

    def __init__(self, app: Runtime, sim: Runtime | None, adapters=None, on_change=None):
        errs = check_mirror(app.d, sim.d) if sim else []
        if errs:
            raise ValueError("the simulator does not mirror the app's ports:\n  " + "\n  ".join(errs))
        self.app, self.sim = app, sim
        self.rts = [app] + ([sim] if sim else [])
        self.ports = set(sim.d.ports) if sim else set()
        self.adapters = adapters or {}
        self.on_change = on_change
        self.seen = {id(rt): 0 for rt in self.rts}
        self.pending = deque()
        self.dropped = []
        self.collect()

    def forget_old_steps(self, limit, keep):
        """An interactive session can run for hours: once a trace holds more than `limit` steps,
        keep the last `keep` (only steps already collected are dropped)."""
        for rt in self.rts:
            n = len(rt.trace)
            if n > limit and self.seen[id(rt)] == n:
                del rt.trace[:n - keep]
                self.seen[id(rt)] = keep

    def peer(self, rt):
        return self.sim if rt is self.app else self.app

    def collect(self):
        for rt in self.rts:
            new = rt.trace[self.seen[id(rt)]:]
            self.seen[id(rt)] = len(rt.trace)
            for step in new:
                for c in step["commands"]:
                    port, cmd, payload = c["port"], c["cmd"], c["payload"]
                    if port in self.ports:
                        self.pending.append((self.peer(rt), port, cmd, payload))
                    elif rt is self.app and port in self.adapters:
                        for ev, p in self.adapters[port](cmd, payload):
                            self.pending.append((rt, port, ev, p))
                    else:
                        self.dropped.append((rt.d.name, port, cmd))
        if self.on_change:
            self.on_change()

    def pump(self):
        for _ in range(10000):
            if not self.pending:
                return
            rt, port, ev, payload = self.pending.popleft()
            rt.send(f"{port}.{ev}", payload, f"port:{port}")
            self.collect()
        raise RuntimeError("loopback: port events do not settle")

    def advance(self, ms):
        while ms > 0:
            k = min(SLICE_MS, ms)
            for rt in self.rts:
                rt.advance(k)
            ms -= k
            self.collect()
            self.pump()


def run_live(app_spec, sim_spec, script):
    """Plays a live script: view steps go to the app, sim steps to the simulator, time in slices."""
    steps = load_yaml(Path(script).read_text()) or []
    app, sim = Runtime(app_spec, start_clock(steps)), Runtime(sim_spec, start_clock(steps))
    lb = Loopback(app, sim)
    lb.pump()
    fails = []
    for i, step in enumerate(steps):
        if "clock" in step:                  # one wall clock for the app and its simulated world
            app.set_clock(step["clock"])
            sim.set_clock(step["clock"])
            continue
        if "view" in step:
            app.send(step["view"], step.get("with") or {}, "view", target=step.get("target"))
            # a press that does nothing is usually a mistake in the script; `idle: true` marks one
            # that is meant to (letting go of a watch button, say)
            if app.trace[-1].get("ignored") or not (app.trace[-1]["fired"] or step.get("idle")):
                fails.append(f"script step {i}: {step['view']} fired nothing")
        elif "sim" in step:
            sim.send(step["sim"], step.get("with") or {}, "view")
            if not sim.trace[-1]["fired"]:
                fails.append(f"script step {i}: sim {step['sim']} fired nothing")
        elif "advance" in step:
            lb.advance(step["advance"])
            continue
        elif "expect" in step:
            e = step["expect"]
            for s in e.get("in", []):
                if not app.is_in(app.root, s):
                    fails.append(f"script step {i}: expected the app in {s}; config {app.snapshot()}")
            for s in e.get("sim_in", []):
                if not sim.is_in(sim.root, s):
                    fails.append(f"script step {i}: expected the simulator in {s}; config {sim.snapshot()}")
            for k, v in (e.get("data") or {}).items():
                path, _, field = k.rpartition("/")
                got = (app.data(path) or {}).get(field)
                if got != v:
                    fails.append(f"script step {i}: data {k} = {got!r}, expected {v!r}")
            for k, v in (e.get("sim_data") or {}).items():
                got = sim.data("").get(k)
                if got != v:
                    fails.append(f"script step {i}: sim data {k} = {got!r}, expected {v!r}")
            continue
        lb.collect()
        lb.pump()
    for s in app.trace:
        if s.get("violations"):
            fails.append(f"app trace step {s['step']}: invariant violated: {s['violations']}")
    if lb.dropped:
        fails.append(f"commands without a simulator or adapter: {sorted(set(lb.dropped))}")
    return app.trace, sim.trace, fails
