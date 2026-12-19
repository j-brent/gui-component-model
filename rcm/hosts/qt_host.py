"""Python + Qt Quick host: written once, used by every generated app.

It owns the environment side of the model (content/02b-boundaries.md):
the event loop (Qt's), the step runner (the reference interpreter),
the renderer (the generated QML, bound to `vm`) and one adapter per port.

  python3 main.py                                   play
  python3 main.py --replay SCRIPT --golden TRACE    conformance test, driven through the QML buttons
           [--screenshot OUT.png] [--shots STEP:OUT.png,...]   screenshots at the end / before script steps
  python3 main.py --live-script SCRIPT [--trace-out APP.jsonl] [--sim-trace-out SIM.jsonl] [--shots ...]
                                                    live, against the simulator: press the HMI's and the
                                                    simulation panel's buttons, time from the script

Live apps generated with --sim run a simulator component next to the app, connected by the
loopback of rcm/loopback.py. Replays never use it: the script supplies the port events.
"""
from __future__ import annotations

import json
import re
import random
import sys
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QMetaObject, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow  # noqa: F401  (makes root objects QQuickWindow, for grabWindow)

from ..loopback import Loopback
from ..runtime import Runtime, load_yaml, rfc3339
from ..view import view_model


# ------------------------------------------------------------------ adapters
# An adapter receives a command and returns the port events it produces.
# Adapters are environment code: one per port, reusable across apps.

def random_adapter(cmd, payload):
    if cmd == "draw":
        return [("drawn", {"values": [random.randrange(payload["of"]) for _ in range(payload["n"])]})]
    if cmd == "shuffle":                  # shuffle{n} -> shuffled{order: a permutation of 0..n-1}
        order = list(range(payload["n"]))
        random.shuffle(order)
        return [("shuffled", {"order": order})]
    return []


ADAPTERS = {"Random": random_adapter}


class Bridge(QObject):
    """The view's handle on one component tree: its view-model and the events its buttons send.
    In live mode a Loopback (the wiring) delivers commands to adapters or to the simulator."""
    vmChanged = Signal()

    def __init__(self, rt: Runtime, live_ports=False):
        super().__init__()
        self.rt = rt
        self.wiring = None            # Loopback in live mode; None in replay
        self.auto = True              # live: deliver port events from the event loop
        self._vm = {}
        if live_ports:                # live with the adapters only (no simulator)
            self.wiring = Loopback(rt, None, ADAPTERS, on_change=self._refresh)
        self._refresh()

    @Property("QVariantMap", notify=vmChanged)
    def vm(self):
        return self._vm

    @staticmethod
    def _js(payload):
        """A payload from QML: JavaScript has only doubles, so a whole number (a Canvas position,
        Math.round(x)) arrives as 60.0; it is sent on as the int it is."""
        return {k: int(v) if isinstance(v, float) and v.is_integer() else v for k, v in dict(payload or {}).items()}

    @Slot(str, "QVariantMap")
    def send(self, name, payload):
        self.rt.send(name, self._js(payload), "view")
        self._after()

    @Slot(str, str, "QVariantMap")
    def sendTo(self, target, name, payload):
        """An event from a button in a nested component's view, delivered to that component only."""
        self.rt.send(name, self._js(payload), "view", target=target)
        self._after()

    def port_event(self, port, ev, payload):
        self.rt.send(f"{port}.{ev}", payload, f"port:{port}")
        self._after()

    def advance(self, ms):
        self.rt.advance(ms)
        self._after()

    def _after(self):
        self._refresh()
        if self.wiring is None:
            return
        self.wiring.collect()
        if self.auto:
            # deliver later, so the current step finishes first (run to completion)
            QTimer.singleShot(0, self.wiring.pump)

    def _refresh(self):
        self._vm = json.loads(json.dumps(view_model(self.rt.root)))
        self.vmChanged.emit()


def _find(root, name):
    """The object called name: a QObject child, or (items a Repeater made, whose QObject parent is
    not the window) an item anywhere in the visual tree."""
    hit = root.findChild(QObject, name)
    if hit is not None:
        return hit
    stack = [root.contentItem()] if hasattr(root, "contentItem") else []
    while stack:
        it = stack.pop()
        if it.objectName() == name:
            return it
        stack.extend(it.childItems())
    return None


def _hit(clickmap, ev, ctx, target=None):
    """The clickmap entry of the button that sends ev with ctx (to target), and its objectName.
    A button of a replicated child has the target pattern "Board[*]" ("Board[3]" at run time); one
    in a list template has context "bound" and the values it sends in its objectName."""
    for c in clickmap:
        if c["event"] != ev:
            continue
        t, name = c.get("target"), c["objectName"]
        if target is not None and t != target:
            if not (t and "[*]" in t and re.fullmatch(re.escape(t).replace(r"\[\*\]", r"\[[^\]]+\]"), target)):
                continue
            name = name.replace(t, target, 1)
        if c.get("input"):
            # a TextField: the step's context gives its new text in the field c["input"]
            f = c["input"]
            if f in ctx and {k: v for k, v in ctx.items() if k != f} == \
                    {k: v for k, v in c["context"].items() if k != f}:
                return c, name
            continue
        if c["context"] == "pointer":     # a Canvas: the step gives the pointer position
            return c, name
        if c["context"] == "bound":
            return c, name + json.dumps(ctx, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        if c["context"] == ctx:
            return c, name
    return None, None


def _activate(btn, hit, ctx=None):
    """Press a generated button: a click, or for a button held down (phase press / release) the
    signal its handler listens to. A TextField gets the step's text typed into it; a Canvas gets
    the pointer through its `poke` property."""
    if hit.get("input"):
        btn.setProperty("text", (ctx or {})[hit["input"]])
        return
    if "pointer" in hit:
        _activate.n += 1          # a new value every time, so the change is always seen
        btn.setProperty("poke", {"phase": hit["pointer"], "x": (ctx or {}).get("x", 0),
                                 "y": (ctx or {}).get("y", 0), "n": _activate.n})
        return
    phase = hit.get("phase", "click")
    QMetaObject.invokeMethod(btn, {"click": "click", "press": "pressed", "release": "released"}[phase])


_activate.n = 0


def replay(app, engine, bridge, script, clickmap, golden, shots=None):
    """Drive the app through its QML buttons; compare the trace with the golden one."""
    win = engine.rootObjects()[0]
    problems = []
    shots = shots or {}
    for i, step in enumerate(load_yaml(Path(script).read_text()) or []):
        app.processEvents()
        if i in shots:
            win.grabWindow().save(shots[i])
        if "view" in step:
            ctx = step.get("with") or {}
            hit, oname = _hit(clickmap, step["view"], ctx, step.get("target"))
            btn = _find(win, oname) if hit else None
            if btn is None:
                problems.append(f"script step {i}: no button sends {step['view']} {ctx}; sent directly")
                bridge.send(step["view"], ctx)
                continue
            elif btn.property("enabled"):
                _activate(btn, hit, ctx)
            else:
                # a disabled button must mean: the event would do nothing. Send it anyway to keep
                # the trace aligned, and check that nothing fired.
                if step.get("target") or hit.get("target"):
                    bridge.sendTo(step.get("target") or hit["target"], step["view"], ctx)
                else:
                    bridge.send(step["view"], ctx)
                if bridge.rt.trace[-1]["fired"]:
                    problems.append(f"script step {i}: button {oname} was disabled, but {step['view']} fired")
        elif "port" in step:
            port, ev = step["port"].split(".", 1)
            bridge.port_event(port, ev, step.get("with") or {})
        elif "clock" in step:
            bridge.rt.set_clock(step["clock"])
        elif "advance" in step:
            bridge.advance(step["advance"])
    app.processEvents()
    got = "".join(json.dumps(s, sort_keys=True) + "\n" for s in bridge.rt.trace)
    want = Path(golden).read_text()
    if got != want:
        a, b = want.splitlines(), got.splitlines()
        k = next((j for j, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        problems.append(f"trace differs from golden at step {k}")
    return problems


def _press(win, bridge, clickmap, ev, ctx, problems, i, target=None):
    """Live script: press the visible, enabled button that sends ev with ctx."""
    hit, oname = _hit(clickmap, ev, ctx, target)
    btn = _find(win, oname) if hit else None
    if btn is None:
        problems.append(f"script step {i}: no button sends {ev} {ctx}")
    elif not (btn.property("visible") and btn.property("enabled")):
        problems.append(f"script step {i}: button {oname} is hidden or disabled")
    else:
        _activate(btn, hit, ctx)


def live_script(app, engine, bridge, sim_bridge, wiring, script, clickmap, sim_clickmap, shots):
    """Play a live script through the buttons of the HMI and of the simulation panel; time comes
    from the script (in the loopback's slices), so the traces are reproducible."""
    win = engine.rootObjects()[0]
    problems = []
    for i, step in enumerate(load_yaml(Path(script).read_text()) or []):
        app.processEvents()
        if i in shots:
            win.grabWindow().save(shots[i])
        if "view" in step:
            _press(win, bridge, clickmap, step["view"], step.get("with") or {}, problems, i, step.get("target"))
        elif "sim" in step:
            _press(win, sim_bridge, sim_clickmap, step["sim"], step.get("with") or {}, problems, i)
        elif "clock" in step:
            for rt_ in wiring.rts:
                rt_.set_clock(step["clock"])
        elif "advance" in step:
            wiring.advance(step["advance"])
        wiring.collect()
        wiring.pump()
    app.processEvents()
    return problems


def main(spec, qml, clickmap, argv, sim=None, sim_clickmap=None):
    args = {argv[i]: argv[i + 1] for i in range(0, len(argv) - 1, 2) if argv[i].startswith("--")}
    replaying = "--replay" in args
    scripted = "--live-script" in args
    app = QGuiApplication(sys.argv[:1])
    if replaying or scripted:
        rt = Runtime(spec)
    else:                       # live: every step is stamped with the real wall-clock time
        rt = Runtime(spec, clock=rfc3339(int(time.time() * 1000)))
        rt.wall_source = lambda: int(time.time() * 1000)
    bridge = Bridge(rt)
    sim_bridge = Bridge(Runtime(sim)) if sim and not replaying else None
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("bridge", bridge)
    engine.rootContext().setContextProperty("simBridge", sim_bridge)
    engine.load(str(qml))
    if not engine.rootObjects():
        print("QML failed to load", file=sys.stderr)
        return 2
    shots = {int(k): v for k, v in (x.split(":", 1) for x in args.get("--shots", "").split(",") if x)}
    if not replaying:
        bridges = [bridge] + ([sim_bridge] if sim_bridge else [])

        def refresh():
            for b in bridges:
                b._refresh()
        wiring = Loopback(rt, sim_bridge.rt if sim_bridge else None, ADAPTERS, on_change=refresh)
        for b in bridges:
            b.wiring = wiring
            b.auto = not scripted
        if scripted:
            wiring.pump()
            problems = live_script(app, engine, bridge, sim_bridge, wiring, args["--live-script"],
                                   json.loads(Path(clickmap).read_text()),
                                   json.loads(Path(sim_clickmap).read_text()) if sim_clickmap else [], shots)
            if "--screenshot" in args:
                engine.rootObjects()[0].grabWindow().save(args["--screenshot"])
            for key, r in (("--trace-out", rt), ("--sim-trace-out", sim_bridge.rt if sim_bridge else None)):
                if key in args and r is not None:
                    Path(args[key]).write_text("".join(json.dumps(s, sort_keys=True) + "\n" for s in r.trace))
            if wiring.dropped:
                problems.append(f"commands without a simulator or adapter: {sorted(set(wiring.dropped))}")
            print("live script: " + ("played" if not problems else "FAILED"))
            for p in problems:
                print("  " + p)
            return 1 if problems else 0
        QTimer.singleShot(0, wiring.pump)      # the commands of the start step
        clock = time.monotonic()
        timer = QTimer()
        reported = [0]

        def tick():
            nonlocal clock
            now = time.monotonic()
            ms = int((now - clock) * 1000)
            if ms:
                clock += ms / 1000
                wiring.advance(ms)
                wiring.forget_old_steps(5000, 200)
            for name, port, cmd in wiring.dropped[reported[0]:]:
                print(f"[host] no adapter for port {port}; command {cmd} dropped", file=sys.stderr)
            reported[0] = len(wiring.dropped)
        timer.timeout.connect(tick)
        timer.start(50)
        if "--live-for" in args:          # smoke test: run live, then screenshot and quit
            def stop():
                if "--screenshot" in args:
                    engine.rootObjects()[0].grabWindow().save(args["--screenshot"])
                app.quit()
            QTimer.singleShot(int(args["--live-for"]), stop)
        return app.exec()
    problems = replay(app, engine, bridge, args["--replay"], json.loads(Path(clickmap).read_text()), args["--golden"], shots)
    if "--screenshot" in args:
        win = engine.rootObjects()[0]
        app.processEvents()
        win.grabWindow().save(args["--screenshot"])
    print("replay through QML: " + ("matches golden trace" if not problems else "FAILED"))
    for p in problems:
        print("  " + p)
    return 1 if any("FAILED" in p or "differs" in p or "fired" in p for p in problems) else 0
