"""Conformance of a generated C++/QML app: replay each script through the QML buttons,
compare its trace with the golden trace (as JSON values, so number formatting does not matter).
Run: python3 tests/test_cpp_target.py BUILD_DIR [mastermind|hmi|blackjack|watch|kitchen|image|editor|drawing|...]
     (after building apps/<app>-cpp into BUILD_DIR; the default app is mastermind)"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rcm.runtime import load_yaml  # noqa: E402

APPS = {
    # spec directory, executable, generated project, screenshots (script: "STEP:PNG,...")
    "mastermind": {"spec": "mastermind", "exe": "mastermind_app", "project": "apps/mastermind-cpp",
                   "shots": {"win": "7:docs/screens/mastermind-cpp-complete.png,17:docs/screens/mastermind-cpp-won.png"}},
    "hmi": {"spec": "hmi", "exe": "hmi_app", "project": "apps/hmi-cpp", "shots": {}},
    "blackjack": {"spec": "blackjack", "exe": "blackjack_app", "project": "apps/blackjack-cpp",
                  "shots": {"split": "4:docs/screens/blackjack-cpp-split.png",
                            "dealer-busts": "3:docs/screens/blackjack-cpp-dealer.png"}},
    "watch": {"spec": "watch", "exe": "watch_app", "project": "apps/watch-cpp", "shots": {}},
    "kitchen": {"spec": "kitchen", "exe": "kitchen_app", "project": "apps/kitchen-cpp", "shots": {}},
    "image": {"spec": "image", "exe": "image_app", "project": "apps/image-cpp", "shots": {}},
    "editor": {"spec": "editor", "exe": "editor_app", "project": "apps/editor-cpp", "shots": {}},
    "drawing": {"spec": "drawing", "exe": "drawing_app", "project": "apps/drawing-cpp", "shots": {}},
    "mail": {"spec": "mail", "exe": "mail_app", "project": "apps/mail-cpp", "shots": {}},
    "platformer": {"spec": "platformer", "exe": "platformer_app", "project": "apps/platformer-cpp", "shots": {}},
}

name = sys.argv[2] if len(sys.argv) > 2 else "mastermind"
if name not in APPS:
    sys.exit(f"unknown app '{name}'; one of: {', '.join(APPS)}")
cfg = APPS[name]
build = Path(sys.argv[1] if len(sys.argv) > 1 else f"/tmp/{name}-build")
app = build / cfg["exe"]
spec = ROOT / "specs" / cfg["spec"]
clickmap = ROOT / cfg["project"] / "clickmap.json"
ok = True
for script in sorted((spec / "scripts").glob("*.yaml")):
    with tempfile.TemporaryDirectory() as tmp:
        sj = Path(tmp) / "script.json"
        sj.write_text(json.dumps(load_yaml(script.read_text())))
        out = Path(tmp) / "trace.jsonl"
        cmd = [str(app), "--replay", str(sj), "--trace-out", str(out), "--clickmap", str(clickmap)]
        if script.stem in cfg["shots"]:
            cmd += ["--shots", ",".join(f"{s.split(':')[0]}:{ROOT / s.split(':')[1]}" for s in cfg["shots"][script.stem].split(","))]
        r = subprocess.run(cmd, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"}, capture_output=True, text=True, timeout=120)
        got = [json.loads(line) for line in out.read_text().splitlines()] if out.exists() else []
        want = [json.loads(line) for line in (spec / "golden" / f"{script.stem}.jsonl").read_text().splitlines()]
        diff = next((i for i, (a, b) in enumerate(zip(want, got)) if a != b), None)
        if diff is None and len(got) != len(want):
            diff = min(len(got), len(want))
        good = r.returncode == 0 and diff is None
        ok &= good
        print(("ok   " if good else "FAIL ") + f"C++ {name}/{script.stem}: {len(got)} steps"
              + ("" if good else f", exit code {r.returncode}" + (f", first difference at step {diff}" if diff is not None else "")))
        if not good:
            print(r.stderr[-2000:])
            if diff is not None and diff < len(got):
                print("  golden:", json.dumps(want[diff], sort_keys=True)[:600])
                print("  c++:   ", json.dumps(got[diff], sort_keys=True)[:600])
sys.exit(0 if ok else 1)
