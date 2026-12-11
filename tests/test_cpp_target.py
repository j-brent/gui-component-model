"""Conformance of the generated C++/QML app: replay each script through the QML buttons,
compare its trace with the golden trace (as JSON values, so number formatting does not matter).
Run: python3 tests/test_cpp_target.py BUILD_DIR   (after building apps/mastermind-cpp)"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rcm.runtime import load_yaml  # noqa: E402

build = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/mm-build")
app = build / "mastermind_app"
spec = ROOT / "specs" / "mastermind"
shots = {"win": "7:docs/screens/mastermind-cpp-complete.png,17:docs/screens/mastermind-cpp-won.png"}
ok = True
for script in sorted((spec / "scripts").glob("*.yaml")):
    with tempfile.TemporaryDirectory() as tmp:
        sj = Path(tmp) / "script.json"
        sj.write_text(json.dumps(load_yaml(script.read_text())))
        out = Path(tmp) / "trace.jsonl"
        cmd = [str(app), "--replay", str(sj), "--trace-out", str(out), "--clickmap", str(ROOT / "apps/mastermind-cpp/clickmap.json")]
        if script.stem in shots:
            cmd += ["--shots", ",".join(f"{s.split(':')[0]}:{ROOT / s.split(':')[1]}" for s in shots[script.stem].split(","))]
        r = subprocess.run(cmd, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"}, capture_output=True, text=True, timeout=120)
        got = [json.loads(line) for line in out.read_text().splitlines()]
        want = [json.loads(line) for line in (spec / "golden" / f"{script.stem}.jsonl").read_text().splitlines()]
        diff = next((i for i, (a, b) in enumerate(zip(want, got)) if a != b), None)
        if diff is None and len(got) != len(want):
            diff = min(len(got), len(want))
        good = r.returncode == 0 and diff is None
        ok &= good
        print(("ok   " if good else "FAIL ") + f"C++ {script.stem}: {len(got)} steps" + ("" if good else f", first difference at step {diff}"))
        if not good:
            print(r.stderr[-2000:])
            if diff is not None and diff < len(got):
                print("  golden:", json.dumps(want[diff], sort_keys=True)[:600])
                print("  c++:   ", json.dumps(got[diff], sort_keys=True)[:600])
sys.exit(0 if ok else 1)
