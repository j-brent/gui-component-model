"""Conformance of the generated Rust + egui apps: replay each script headless through the view's
button table, compare its trace with the golden trace (as JSON values, so number formatting does
not matter).

Run: python3 tests/test_rust_target.py [APP ...] [--binary PATH] [--shots]
  APP: mastermind (the default), hmi, blackjack, watch, kitchen, editor, or all. Each app is apps/<APP>-egui, built first with
  `cargo build --release` in that directory; --binary overrides the binary (one app only).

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

APPS = ["mastermind", "hmi", "blackjack", "watch", "kitchen", "image", "editor", "drawing", "mail"]

argv = sys.argv[1:]
binary = None
if "--binary" in argv:
    i = argv.index("--binary")
    binary = Path(argv[i + 1])
    del argv[i:i + 2]
names = [a for a in argv if not a.startswith("--")]
if not names:
    names = ["mastermind"]
if names == ["all"]:
    names = APPS
for n in names:
    if n not in APPS:
        sys.exit(f"unknown app '{n}' (one of {', '.join(APPS)}, or all)")
if binary and len(names) != 1:
    sys.exit("--binary needs exactly one app")


def check(name, app):
    spec = ROOT / "specs" / name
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
            print(("ok   " if good else "FAIL ") + f"Rust {name}/{script.stem}: {len(got)} steps"
                  + ("" if good else f", first difference at step {diff}"))
            if not good:
                print(r.stderr[-2000:])
                if diff is not None and diff < len(got):
                    print("  golden:", json.dumps(want[diff], sort_keys=True)[:900])
                    print("  rust:  ", json.dumps(got[diff], sort_keys=True)[:900])
    return ok


ok = True
for n in names:
    app = binary or ROOT / f"apps/{n}-egui/target/release/{n}-egui"
    if not app.exists():
        print(f"FAIL Rust {n}: {app} does not exist (cargo build --release in apps/{n}-egui)")
        ok = False
        continue
    ok &= check(n, app)

# Screenshots: (name, script, number of script steps to play first)
SHOTS = [("complete", "win", 7), ("won", "win", 17), ("lost", "lose", None)]
if "--shots" in sys.argv and "mastermind" in names and shutil.which("xvfb-run") and shutil.which("import"):
    app = binary or ROOT / "apps/mastermind-egui/target/release/mastermind-egui"
    spec = ROOT / "specs" / "mastermind"
    for name, script, n in SHOTS:
        with tempfile.TemporaryDirectory() as tmp:
            sj = Path(tmp) / "script.json"
            sj.write_text(json.dumps(load_yaml((spec / "scripts" / f"{script}.yaml").read_text())[:n]))
            png = ROOT / "docs" / "screens" / f"mastermind-egui-{name}.png"
            sh = f"'{app}' --show-after '{sj}' & sleep 3; import -window root '{png}'; kill %1"
            subprocess.run(["xvfb-run", "-a", "-s", "-screen 0 420x680x24", "bash", "-c", sh], capture_output=True, timeout=60)
            print(f"shot {png.relative_to(ROOT)}")
sys.exit(0 if ok else 1)
