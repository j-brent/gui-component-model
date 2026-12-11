"""Conformance of the generated Rust + egui app: replay each script headless through the view's
button table, compare its trace with the golden trace (as JSON values, so number formatting does
not matter). Run: python3 tests/test_rust_target.py [BINARY] [--shots]
(after `cargo build --release` in apps/mastermind-egui)

--shots also retakes docs/screens/mastermind-egui-*.png: the app plays a prefix of a script
(--show-after) and opens its window under Xvfb (needs xvfb-run and ImageMagick's `import`)."""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rcm.runtime import load_yaml  # noqa: E402

args = [a for a in sys.argv[1:] if a != "--shots"]
app = Path(args[0]) if args else ROOT / "apps/mastermind-egui/target/release/mastermind-egui"
spec = ROOT / "specs" / "mastermind"
ok = True
for script in sorted((spec / "scripts").glob("*.yaml")):
    with tempfile.TemporaryDirectory() as tmp:
        sj = Path(tmp) / "script.json"
        sj.write_text(json.dumps(load_yaml(script.read_text())))
        out = Path(tmp) / "trace.jsonl"
        r = subprocess.run([str(app), "--replay", str(sj), "--trace-out", str(out)], capture_output=True, text=True, timeout=120)
        got = [json.loads(line) for line in out.read_text().splitlines()] if out.exists() else []
        want = [json.loads(line) for line in (spec / "golden" / f"{script.stem}.jsonl").read_text().splitlines()]
        diff = next((i for i, (a, b) in enumerate(zip(want, got)) if a != b), None)
        if diff is None and len(got) != len(want):
            diff = min(len(got), len(want))
        good = r.returncode == 0 and diff is None
        ok &= good
        print(("ok   " if good else "FAIL ") + f"Rust {script.stem}: {len(got)} steps" + ("" if good else f", first difference at step {diff}"))
        if not good:
            print(r.stderr[-2000:])
            if diff is not None and diff < len(got):
                print("  golden:", json.dumps(want[diff], sort_keys=True)[:600])
                print("  rust:  ", json.dumps(got[diff], sort_keys=True)[:600])

# Screenshots: (name, script, number of script steps to play first)
SHOTS = [("complete", "win", 7), ("won", "win", 17), ("lost", "lose", None)]
if "--shots" in sys.argv and shutil.which("xvfb-run") and shutil.which("import"):
    for name, script, n in SHOTS:
        with tempfile.TemporaryDirectory() as tmp:
            sj = Path(tmp) / "script.json"
            sj.write_text(json.dumps(load_yaml((spec / "scripts" / f"{script}.yaml").read_text())[:n]))
            png = ROOT / "docs" / "screens" / f"mastermind-egui-{name}.png"
            sh = f"'{app}' --show-after '{sj}' & sleep 3; import -window root '{png}'; kill %1"
            subprocess.run(["xvfb-run", "-a", "-s", "-screen 0 420x680x24", "bash", "-c", sh], capture_output=True, timeout=60)
            print(f"shot {png.relative_to(ROOT)}")
sys.exit(0 if ok else 1)
