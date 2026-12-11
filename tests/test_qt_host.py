"""Live-mode smoke test of the generated Mastermind QML app: real Random adapter, clicks through QML.
Run: QT_QPA_PLATFORM=offscreen python3 tests/test_qt_host.py"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QMetaObject, QObject  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402

from rcm.hosts.qt_host import Bridge  # noqa: E402
from rcm.runtime import Runtime  # noqa: E402

app = QGuiApplication(sys.argv[:1])
rt = Runtime(ROOT / "specs/mastermind/mastermind.yaml")
bridge = Bridge(rt, live_ports=True)
engine = QQmlApplicationEngine()
engine.rootContext().setContextProperty("bridge", bridge)
engine.load(str(ROOT / "apps/mastermind-qml/Main.qml"))
win = engine.rootObjects()[0]
bridge._after()
for _ in range(5):
    app.processEvents()

ok = True


def check(name, cond):
    global ok
    print(("ok   " if cond else "FAIL ") + name)
    ok &= bool(cond)


check("the Random adapter answered the draw: playing", rt.is_in(rt.root, "Composing"))
check("a secret of 4 colours was drawn", len(rt.data()["secret"]) == 4)
submit = win.findChild(QObject, "submit")
check("Submit starts disabled", submit.property("enabled") is False)
for _ in range(4):
    QMetaObject.invokeMethod(win.findChild(QObject, "pRed"), "click")
    app.processEvents()
check("four clicks fill the draft", rt.data()["draft"] == ["red"] * 4 and rt.is_in(rt.root, "Complete"))
check("Submit is now enabled", submit.property("enabled") is True)
check("colour buttons are now disabled", win.findChild(QObject, "pRed").property("enabled") is False)
QMetaObject.invokeMethod(submit, "click")
app.processEvents()
check("Submit records a scored guess", len(rt.data()["guesses"]) == 1)
sys.exit(0 if ok else 1)
