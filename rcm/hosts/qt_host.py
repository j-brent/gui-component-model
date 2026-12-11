"""Python + Qt Quick host: written once, used by every generated app.

It owns the environment side of the model (content/02b-boundaries.md):
the event loop (Qt's), the step runner (the reference interpreter),
the renderer (the generated QML, bound to `vm`) and one adapter per port.

  python3 main.py                                   play
  python3 main.py --replay SCRIPT --golden TRACE    conformance test, driven through the QML buttons
           [--screenshot OUT.png] [--shots STEP:OUT.png,...]   screenshots at the end / before script steps
"""
from __future__ import annotations

import json
import random
import sys
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QMetaObject, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow  # noqa: F401  (makes root objects QQuickWindow, for grabWindow)

from ..runtime import Runtime, load_yaml
from ..view import view_model


# ------------------------------------------------------------------ adapters
# An adapter receives a command and returns the port events it produces.
# Adapters are environment code: one per port, reusable across apps.

def random_adapter(cmd, payload):
    if cmd == "draw":
        return [("drawn", {"values": [random.randrange(payload["of"]) for _ in range(payload["n"])]})]
    return []


ADAPTERS = {"Random": random_adapter}


class Bridge(QObject):
    vmChanged = Signal()

    def __init__(self, rt: Runtime, live_ports=True):
        super().__init__()
        self.rt = rt
        self.live_ports = live_ports
        self._seen = 0
        self._vm = {}
        self._refresh()

    @Property("QVariantMap", notify=vmChanged)
    def vm(self):
        return self._vm

    @Slot(str, "QVariantMap")
    def send(self, name, payload):
        self.rt.send(name, dict(payload or {}), "view")
        self._after()

    @Slot(str, str, "QVariantMap")
    def sendTo(self, target, name, payload):
        """An event from a button in a nested component's view, delivered to that component only."""
        self.rt.send(name, dict(payload or {}), "view", target=target)
        self._after()

    def port_event(self, port, ev, payload):
        self.rt.send(f"{port}.{ev}", payload, f"port:{port}")
        self._after()

    def advance(self, ms):
        self.rt.advance(ms)
        self._after()

    def _after(self):
        new = self.rt.trace[self._seen:]
        self._seen = len(self.rt.trace)
        self._refresh()
        if not self.live_ports:
            return
        for step in new:
            for c in step["commands"]:
                adapter = ADAPTERS.get(c["port"])
                if adapter is None:
                    print(f"[host] no adapter for port {c['port']}; command {c['cmd']} dropped", file=sys.stderr)
                    continue
                for ev, payload in adapter(c["cmd"], c["payload"]):
                    # deliver later, so the current step finishes first (run to completion)
                    QTimer.singleShot(0, lambda p=c["port"], e=ev, pl=payload: self.port_event(p, e, pl))

    def _refresh(self):
        self._vm = json.loads(json.dumps(view_model(self.rt.root)))
        self.vmChanged.emit()


def _find(root, name):
    return root.findChild(QObject, name)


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
            hit = next((c for c in clickmap if c["event"] == step["view"] and c["context"] == ctx), None)
            btn = _find(win, hit["objectName"]) if hit else None
            if btn is None:
                problems.append(f"script step {i}: no button sends {step['view']} {ctx}; sent directly")
                bridge.send(step["view"], ctx)
                continue
            elif btn.property("enabled"):
                QMetaObject.invokeMethod(btn, "click")
            else:
                # a disabled button must mean: the event would do nothing. Send it anyway to keep
                # the trace aligned, and check that nothing fired.
                if hit.get("target"):
                    bridge.sendTo(hit["target"], step["view"], ctx)
                else:
                    bridge.send(step["view"], ctx)
                if bridge.rt.trace[-1]["fired"]:
                    problems.append(f"script step {i}: button {hit['objectName']} was disabled, but {step['view']} fired")
        elif "port" in step:
            port, ev = step["port"].split(".", 1)
            bridge.port_event(port, ev, step.get("with") or {})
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


def main(spec, qml, clickmap, argv):
    args = {argv[i]: argv[i + 1] for i in range(0, len(argv) - 1, 2) if argv[i].startswith("--")}
    replaying = "--replay" in args
    app = QGuiApplication(sys.argv[:1])
    rt = Runtime(spec)
    bridge = Bridge(rt, live_ports=not replaying)
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("bridge", bridge)
    engine.load(str(qml))
    if not engine.rootObjects():
        print("QML failed to load", file=sys.stderr)
        return 2
    bridge._after()                       # run the adapters for the commands of the start step
    if not replaying:
        clock = time.monotonic()
        timer = QTimer()

        def tick():
            nonlocal clock
            now = time.monotonic()
            ms = int((now - clock) * 1000)
            if ms:
                clock += ms / 1000
                bridge.advance(ms)
        timer.timeout.connect(tick)
        timer.start(50)
        return app.exec()
    shots = {int(k): v for k, v in (x.split(":", 1) for x in args.get("--shots", "").split(",") if x)}
    problems = replay(app, engine, bridge, args["--replay"], json.loads(Path(clickmap).read_text()), args["--golden"], shots)
    if "--screenshot" in args:
        win = engine.rootObjects()[0]
        app.processEvents()
        win.grabWindow().save(args["--screenshot"])
    print("replay through QML: " + ("matches golden trace" if not problems else "FAILED"))
    for p in problems:
        print("  " + p)
    return 1 if any("FAILED" in p or "differs" in p or "fired" in p for p in problems) else 0
