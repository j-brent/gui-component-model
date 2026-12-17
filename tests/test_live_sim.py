"""Live mode against the simulator, on every target: play specs/hmi/live/*.yaml through the buttons
of the HMI and of the simulation panel, and compare both traces (the Machine's and the
simulator's) with the reference loopback (rcm/loopback.py, run by the Python interpreter).

Run: python3 tests/test_live_sim.py [--app hmi|watch|editor] [ref] [qml] [cpp BUILD_DIR] [rust]     (default: hmi, ref qml)
     cpp: after building apps/<app>-cpp into BUILD_DIR; rust: builds apps/<app>-egui (release).
     The watch plays specs/watch/live/*.yaml against its simulator (specs/watch/sim.yaml).
Screenshots of the live apps: add --shots (written to docs/screens/hmi-*-live-*.png; the Rust
ones need Xvfb and ImageMagick's `import`: the app plays the script up to the step with
--live-after, then opens its window, live).
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rcm.loopback import run_live  # noqa: E402
from rcm.runtime import load_yaml  # noqa: E402

NAME = sys.argv[sys.argv.index("--app") + 1] if "--app" in sys.argv else "hmi"
APP, SIM = ROOT / f"specs/{NAME}/{NAME}.yaml", ROOT / f"specs/{NAME}/sim.yaml"
# screenshots of play.yaml: before script step N
SHOTS = {"set": 13, "estop": 30, "offline": 38, "fault": 49}
SHOTS_OF = {"qml": ["set", "estop"], "cpp": ["fault"], "rust": ["set", "offline"]}
ENV = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}


def compare(label, want, got):
    d = next((i for i, (a, b) in enumerate(zip(want, got)) if a != b), None)
    if d is None and len(want) != len(got):
        d = min(len(want), len(got))
    if d is None:
        return True
    print(f"     {label}: first difference at step {d} ({len(got)} steps, reference {len(want)})")
    if d < len(want):
        print("       reference:", json.dumps(want[d], sort_keys=True)[:500])
    if d < len(got):
        print("       target:   ", json.dumps(got[d], sort_keys=True)[:500])
    return False


def read(p):
    return [json.loads(x) for x in Path(p).read_text().splitlines()] if Path(p).exists() else []


def run_target(name, script, tmp, shots):
    sj = Path(tmp) / "script.json"
    sj.write_text(json.dumps(load_yaml(script.read_text())))
    a, s = Path(tmp) / "app.jsonl", Path(tmp) / "sim.jsonl"
    shot_arg = ",".join(f"{SHOTS[k]}:{ROOT}/docs/screens/hmi-{name}-live-{k}.png" for k in SHOTS_OF[name]) if shots else ""
    if name == "qml":
        cmd = [sys.executable, str(ROOT / f"apps/{NAME}-qml/main.py"), "--live-script", str(script)]
    elif name == "cpp":
        proj = ROOT / f"apps/{NAME}-cpp"
        cmd = [str(Path(BUILD) / f"{NAME}_app"), "--live-script", str(sj), "--clickmap", str(proj / "clickmap.json"),
               "--sim-clickmap", str(proj / "sim-clickmap.json")]
    else:
        cmd = [str(ROOT / f"apps/{NAME}-egui/target/release/{NAME}-egui"), "--live-script", str(sj)]
    cmd += ["--trace-out", str(a), "--sim-trace-out", str(s)]
    if shot_arg and name != "rust":
        cmd += ["--shots", shot_arg]
    r = subprocess.run(cmd, env=ENV, capture_output=True, text=True, timeout=300)
    return r, read(a), read(s)


args = [x for i, x in enumerate(sys.argv[1:]) if x != "--app" and (i == 0 or sys.argv[i] != "--app")] or ["ref", "qml"]
shots = "--shots" in args and NAME == "hmi"
args = [x for x in args if x != "--shots"]
BUILD = args[args.index("cpp") + 1] if "cpp" in args else None
if "rust" in args:
    subprocess.run(["cargo", "build", "--release", "--quiet"], cwd=ROOT / f"apps/{NAME}-egui", check=True)
ok = True
for script in sorted((ROOT / f"specs/{NAME}/live").glob("*.yaml")):
    app, sim, fails = run_live(APP, SIM, script)
    if "ref" in args:
        good = not fails
        ok &= good
        print(("ok   " if good else "FAIL ") + f"reference {script.stem}: {len(app)} app steps, {len(sim)} simulator steps")
        for f in fails:
            print("     " + f)
    for name in ("qml", "cpp", "rust"):
        if name not in args:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            r, got_app, got_sim = run_target(name, script, tmp, shots and script.stem == "play")
            good = r.returncode == 0
            good = compare("app trace", app, got_app) and good
            good = compare("simulator trace", sim, got_sim) and good
            ok &= good
            print(("ok   " if good else "FAIL ") + f"{name} {script.stem}: {len(got_app)} app steps, {len(got_sim)} simulator steps"
                  + ("" if r.returncode == 0 else f", exit code {r.returncode}"))
            if not good:
                print((r.stdout + r.stderr)[-1500:])


def rust_shots(script):
    import time
    steps = load_yaml(script.read_text())
    xvfb = subprocess.Popen(["Xvfb", ":97", "-screen", "0", "800x680x24"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    try:
        for k in SHOTS_OF["rust"]:
            n = SHOTS[k]
            with tempfile.TemporaryDirectory() as tmp:
                sj = Path(tmp) / "upto.json"
                sj.write_text(json.dumps(steps[:n]))
                app = subprocess.Popen([str(ROOT / "apps/hmi-egui/target/release/hmi-egui"), "--live-after", str(sj)],
                                       env={**os.environ, "DISPLAY": ":97"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                time.sleep(2.5)
                out = ROOT / f"docs/screens/hmi-rust-live-{k}.png"
                subprocess.run(["import", "-display", ":97", "-window", "root", str(out)], check=True)
                app.kill()
                app.wait()
                print(f"     screenshot {out.relative_to(ROOT)}")
    finally:
        xvfb.kill()


if shots and "rust" in args:
    rust_shots(ROOT / "specs/hmi/live/play.yaml")
sys.exit(0 if ok else 1)
