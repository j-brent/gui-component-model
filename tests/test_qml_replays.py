"""Conformance of the generated Python + QML apps: replay every script through the QML buttons and
compare with its golden trace. Includes the Mastermind app whose pegs are drawn by a hand-written
QML type (gen-qml --native).
Run: QT_QPA_PLATFORM=offscreen python3 tests/test_qml_replays.py"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APPS = {"mastermind-qml": "mastermind", "mastermind-qml-native": "mastermind",
        "blackjack-qml": "blackjack", "hmi-qml": "hmi", "watch-qml": "watch",
        "kitchen-qml": "kitchen", "image-qml": "image", "editor-qml": "editor", "drawing-qml": "drawing", "mail-qml": "mail", "platformer-qml": "platformer"}
env = {**os.environ, "QT_QPA_PLATFORM": os.environ.get("QT_QPA_PLATFORM", "offscreen")}
ok = True
for app, spec in APPS.items():
    for script in sorted((ROOT / "specs" / spec / "scripts").glob("*.yaml")):
        golden = ROOT / "specs" / spec / "golden" / f"{script.stem}.jsonl"
        r = subprocess.run([sys.executable, str(ROOT / "apps" / app / "main.py"), "--replay", str(script),
                            "--golden", str(golden)], capture_output=True, text=True, env=env, timeout=300)
        good = r.returncode == 0 and "matches golden" in r.stdout
        print(("ok   " if good else "FAIL ") + f"{app}/{script.stem}" + ("" if good else f"\n{r.stdout}{r.stderr}"))
        ok &= good
sys.exit(0 if ok else 1)
