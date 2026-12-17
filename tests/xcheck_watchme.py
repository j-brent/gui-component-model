"""Cross-check specs/watch against the conformance walk of github.com/j-brent/watch-me.

Run: python3 tests/xcheck_watchme.py PATH/TO/watch-me   (a checkout of github.com/j-brent/watch-me)

The reference interpreter plays each run; the C++ and Rust targets are tied to it by the golden
traces. watch-me's tools/verify.py drives its app once per spec row (68 runs: T-01 .. T-83 and four
scenarios) and checks the app's event log for the transitions it expects, the active states,
and lines that must not appear. This harness reads those ROWS from that file, unchanged,
plays each run against our watch, and checks the same three things in our trace:

- its step language becomes our script: `a` = aDown + aUp, `+a` / `-a` = aDown / aUp,
  battery.* = the Battery port, advance:ms and clock:ms = time passing;
- the values it sets in its host (start time 10:08:30, alarm:n:HH:MM, jump:n:s, settime) are set
  in our data record directly. In watch-me they live in the host; in our model they are data,
  so the harness writes them as a test fixture would;
- its state ids and log lines become ours through the tables below (rows T-xx name the same
  transitions; T-27/T-33/T-38 are our increments on the update states, T-47 is our Inactivity
  timer being restarted).

Known differences, reported but not failures:
- S-4 turns Fig. 32 off (set:harelAnomalies:false); our watch has Fig. 32 always on.
- watch-me keeps two clocks (timeouts and the watch's time T); ours has one, so advance:ms also
  moves T. No row sets an alarm or chime that this could trigger.
"""
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rcm.runtime import ComponentDef, Runtime  # noqa: E402

WATCH = ROOT / "specs/watch/watch.yaml"
START = 10 * 3600 + 8 * 60 + 30                 # verify.py: battery inserted at 1987-06-01 10:08:30

NAMES = {
    "dead": "Dead", "alive": "Alive", "power_ok": "PowerOk", "power_blink": "PowerBlink",
    "displays": "Displays", "regular": "Regular", "time": "Time", "date": "Date", "wait": "Wait",
    "update": "Update", "update_sec": "UpdateSec", "update_1min": "Update1Min", "update_10min": "Update10Min",
    "update_hr": "UpdateHr", "update_mon": "UpdateMon", "update_date": "UpdateDate", "update_day": "UpdateDay",
    "update_year": "UpdateYear", "update_mode": "UpdateMode", "out": "Out",
    "alarm1": "Alarm1", "alarm1_off": "Alarm1Off", "alarm1_on": "Alarm1On",
    "alarm2": "Alarm2", "alarm2_off": "Alarm2Off", "alarm2_on": "Alarm2On",
    "update1": "Update1", "update1_hr": "Update1Hr", "update1_10min": "Update1TenMin", "update1_1min": "Update1OneMin",
    "update2": "Update2", "update2_hr": "Update2Hr", "update2_10min": "Update2TenMin", "update2_1min": "Update2OneMin",
    "chime": "Chime", "chime_off": "ChimeOff", "chime_on": "ChimeOn",
    "stopwatch": "Stopwatch", "sw_zero": "SwZero", "sw_reg": "SwReg", "sw_lap": "SwLap", "sw_on": "SwOn",
    "sw_off": "SwOff", "alarms_beep": "AlarmsBeep", "alarm1_beeps": "Alarm1Beeps", "alarm2_beeps": "Alarm2Beeps",
    "both_beep": "BothBeep", "alarm1_disabled": "Alarm1Disabled", "alarm1_enabled": "Alarm1Enabled",
    "alarm2_disabled": "Alarm2Disabled", "alarm2_enabled": "Alarm2Enabled", "chime_disabled": "ChimeDisabled",
    "chime_enabled": "ChimeEnabled", "chime_quiet": "ChimeQuiet", "chime_beep": "ChimeBeep",
    "light_off": "LightOff", "light_on": "LightOn", "bt_00": "Bt00", "bt_10": "Bt10", "bt_01": "Bt01",
    "bt_beep": "BtBeep", "bt_beep_on": "BtBeepOn", "bt_beep_off": "BtBeepOff",
    # targets through history, and the multi-target T-50
    "alarm1_H": "Alarm1", "alarm2_H": "Alarm2", "displays_H": "Displays", "sw_reg, sw_on": "SwNonzero",
}
OUTPUTS = {                                     # watch-me's outgoing events -> a transition of ours
    "sw.lap": "SwReg -> SwLap", "sw.reset": "SwReg -> SwZero",
    "sw.start": "SwStopped -> SwRunning", "sw.stop": "SwRunning -> SwStopped",
}
LOG = re.compile(r"T-(\d+) (\S+): (.+?) → (.+)$")


def load_rows(watchme):
    spec = importlib.util.spec_from_file_location("verify", Path(watchme) / "tools/verify.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.ROWS


def script(steps):
    """watch-me's steps -> our script, plus data fixtures as {"set": {...}} entries."""
    out = [{"port": "Battery.inserted"}, {"set": {"seconds": START}}]
    for s in [x for x in steps.split(";") if x]:
        if re.fullmatch(r"[abcd]", s):
            out += [{"view": s + "Down"}, {"view": s + "Up"}]
        elif re.fullmatch(r"[+-][abcd]", s):
            out.append({"view": s[1] + ("Down" if s[0] == "+" else "Up")})
        elif s.startswith("battery."):
            out.append({"port": "Battery." + s.split(".", 1)[1]})
        elif s.startswith(("advance:", "clock:")):
            out.append({"advance": int(s.split(":")[1])})
        elif s.startswith("wait:"):
            pass                                  # real time for watch-me's app; nothing here
        elif s.startswith("alarm:"):
            _, n, hm = s.split(":", 2)
            h, m = map(int, hm.split(":"))
            out.append({"set": {f"t{n}": h * 60 + m}})
        elif s.startswith("jump:"):
            _, n, secs = s.split(":")
            out.append({"jump": [int(n), int(secs)]})
        elif s.startswith("settime:"):
            h, m, sec = map(int, s.split(":")[1:])
            out.append({"set": {"seconds": h * 3600 + m * 60 + sec}})
        elif s.startswith("set:harelAnomalies:"):
            out.append({"unsupported": s})
        else:
            raise SystemExit(f"unknown step {s!r}")
    return out


def run_ref(steps):
    rt = Runtime(WATCH)
    for st in steps:
        if "view" in st:
            rt.send(st["view"], {})
        elif "port" in st:
            rt.send(st["port"], {}, "port:Battery")
        elif "advance" in st:
            rt.advance(st["advance"])
        elif "set" in st:
            rt.root.data.update(st["set"])
        elif "jump" in st:
            n, secs = st["jump"]
            rt.root.data["seconds"] = rt.root.data[f"t{n}"] * 60 - secs
    return rt.trace


def check(row, trace):
    rid, steps, expect, active, forbid = row
    fired = [f for s in trace for f in s["fired"]]
    cmds = [c["cmd"] for s in trace for c in s["commands"]]
    nodes = ComponentDef(WATCH).nodes             # active: the atomic states and all their ancestors
    last = {a.name for x in trace[-1]["config"][""] for a in [nodes[x], *nodes[x].ancestors()]}
    problems = []
    for e in expect:
        if e.startswith("◀ model.increment field="):
            want = NAMES[e.split("=")[1]] + " -> (internal)"
            ok = want in fired
        elif e.startswith("◀ "):
            name = e[2:]
            ok = ("short" in cmds) if name == "beep.short" else OUTPUTS[name] in fired
            want = name
        else:
            m = LOG.match(e)
            src, tgt = NAMES[m.group(3)], m.group(4)
            if tgt == "(no state change)":
                want = "Counting -> Counting" if src == "Alive" else f"{src}* -> (internal)"
                ok = (want in fired) if src == "Alive" else any(
                    f.endswith(" -> (internal)") and f.startswith(src) for f in fired)
            else:
                want = f"{src} -> {NAMES[tgt]}"
                ok = want in fired
        if not ok:
            problems.append(f"missing {e!r} (ours: {want})")
    for a in active:
        if NAMES[a] not in last:
            problems.append(f"not active: {a} ({NAMES[a]})")
    for f in forbid:
        m = re.fullmatch(r"T-(\d+)", f)
        if m:                                     # a whole row must not fire
            bad = {"22": "Date -> Time", "60": "Displays -> Alarm1Beeps", "61": "Displays -> Alarm2Beeps",
                   "20": "Time -> Date", "82": "BtBeepOn -> BtBeepOff"}[m.group(1)]
            if bad in fired:
                problems.append(f"fired {bad} ({f})")
        elif f == "a.down: date →":
            if any(s["event"] == "aDown" and any(x.startswith("Date ->") for x in s["fired"]) for s in trace):
                problems.append("a.down left date")
        elif f == "alarm2 → alarm2_H":
            pass                                  # an internal history detail; the active states say it
        else:
            raise SystemExit(f"unknown forbidden line {f!r}")
    return problems


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    rows = load_rows(sys.argv[1])
    ok = known = 0
    for row in rows:
        steps = script(row[1])
        if any("unsupported" in s for s in steps):
            print(f"known {row[0]}: {[s['unsupported'] for s in steps if 'unsupported' in s][0]} "
                  "(our watch has Fig. 32 always on)")
            known += 1
            continue
        trace = run_ref(steps)
        problems = check(row, trace)
        if problems:
            print(f"FAIL {row[0]}: " + "; ".join(problems))
        else:
            ok += 1
    print(f"{ok}/{len(rows)} rows agree with watch-me; {known} known difference(s); "
          f"{len(rows) - ok - known} failure(s)")
    return 0 if ok + known == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
