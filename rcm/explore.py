"""Random inputs to a real app and its model: find where they differ (content/28-exploring.md).

  python3 -m rcm explore SPEC.yaml MAP.yaml EXPLORE.yaml --app "COMMAND"
      [--runs 100] [--length 30] [--seed 1] [--recordings FOLDER] [--out FOLDER]

Every run starts the app with COMMAND, sends it valid inputs chosen at random, and compares what it
recorded with the model (rcm/compare.py). Each new difference is cut down to a short recording that
still shows it. With --recordings (the recordings there are already), a run that matches and reaches
a transition none of them reaches is cut down and kept as well. --out is where the results go.

The app reads one JSON object per line and answers each with the entries it caused, in the format of
rcm/recording.schema.json, and then {"ready": true}:

  {"play": 1, "config": {…}}                          launch; the answer is the header and the start entry
  {"wait": 500}                                       let this many milliseconds pass
  {"source": "view", "event": "…", "payload": {…}}    an input

Exit code: 0 no difference found, 1 a difference, 2 a file or app that can't be used.
"""
from __future__ import annotations

import hashlib
import json
import queue
import random
import re
import shlex
import subprocess
import sys
import tempfile
import threading
from collections import Counter
from pathlib import Path

from .compare import UNUSABLE, Comparison, InputError, Map, compare_all, js, parse_recording, same
from .coverage import watching
from .runtime import ComponentDef, load_yaml
from .viz.graph import component_graph

ANSWER_S = 20          # how long the app may take to answer one input
SHRINK_RUNS = 300      # how many runs cutting down one finding may take


# ------------------------------------------------------------------ what may be sent

class Vocabulary:
    """The explore file: configuration choices, events with payload choices and conditions, waits."""

    def __init__(self, path, mp):
        try:
            x = load_yaml(Path(path).read_text(encoding="utf-8")) or {}
        except OSError:
            raise
        except Exception as e:
            raise InputError(f"{path}: {e}") from None
        errs = []
        if not isinstance(x, dict) or set(x) - {"config", "events", "waits"} or not x.get("events"):
            raise InputError(f"{path}: needs events, and may have config and waits; nothing else")
        self.config = x.get("config") or {}
        for k, v in self.config.items():
            errs += self._choices(f"config: {k}", v, set())
        self.events, self.skipped = {}, []
        for name, e in x["events"].items():
            e = e or {}
            if not isinstance(e, dict) or set(e) - {"source", "payload", "needs", "answers"}:
                errs.append(f"events: {name}: may have source, payload, needs and answers")
                continue
            e = {"source": "port" if "answers" in e else "view", "payload": {}, "needs": {}, **e}
            if e["source"] not in ("view", "port"):
                errs.append(f"events: {name}: source is view or port")
            for k, v in e["payload"].items():
                errs += self._choices(f"events: {name}: {k}", v, {"one_of"} | ({"request"} if "answers" in e else set()))
            if name in mp.events or name in mp.skip["events"]:
                self.events[name] = e
            else:
                self.skipped.append(name)
        # by default, wait for each delay the model knows, half of it, and one more than it
        delays = {b["ms"] for d in mp.defs for n in d.nodes.values() for b in n.after}
        self.waits = x.get("waits") or sorted({w for ms in delays for w in (ms // 2, ms, ms + 1) if w} or {100, 1000})
        if not all(type(w) is int and w > 0 for w in self.waits):
            errs.append("waits: a list of whole milliseconds, more than 0")
        if errs:
            raise InputError(f"{path}:\n  " + "\n  ".join(errs))
        if not self.events:
            raise InputError(f"{path}: the map names none of these events")

    @staticmethod
    def _choices(where, v, dynamic):
        """A list to choose from, {between: [low, high]}, or (in payloads) {one_of: …} or {request: …}."""
        if isinstance(v, dict):
            k = next(iter(v), None)
            ok = len(v) == 1 and (k in dynamic and isinstance(v[k], str) or k == "between" and isinstance(v[k], list)
                                  and len(v[k]) == 2 and all(type(n) is int for n in v[k]) and v[k][0] <= v[k][1])
            return [] if ok else [f"{where}: a list of choices, or one of {', '.join(sorted({'between'} | dynamic))}"]
        return [] if not isinstance(v, list) or v else [f"{where}: no choices"]


def pick(rng, v):
    if isinstance(v, dict):
        return rng.randint(*v["between"])
    return rng.choice(v) if isinstance(v, list) else v


class World:
    """What the app's own recording says is possible now: what it shows, and which requests wait for an answer."""

    def __init__(self, voc):
        self.voc, self.seen, self.open = voc, {}, {}

    def feed(self, entries):
        for e in entries:
            self.seen.update(e.get("seen") or {})
            for c in e.get("commands") or []:
                self.open.setdefault(c["command"], []).append(c.get("payload") or {})

    def possible(self, e):
        return (all(same(self.seen.get(k), v) for k, v in e["needs"].items())
                and ("answers" not in e or bool(self.open.get(e["answers"])))
                and all(self.seen.get(v["one_of"]) for v in e["payload"].values() if isinstance(v, dict) and "one_of" in v))

    def choose(self, rng, e):
        request = rng.choice(self.open[e["answers"]]) if "answers" in e else {}
        out = {}
        for k, v in e["payload"].items():
            if isinstance(v, dict) and "one_of" in v:
                out[k] = rng.choice(self.seen[v["one_of"]])
            elif isinstance(v, dict) and "request" in v:
                out[k] = request.get(v["request"])
            else:
                out[k] = pick(rng, v)
        return out

    def send(self, step):
        """Whether this input is possible now; if so, the request it answers is no longer open."""
        e = self.voc.events[step["event"]]
        payload = step.get("payload") or {}
        if not self.possible(e):
            return False
        for k, v in e["payload"].items():
            if isinstance(v, dict) and "one_of" in v and not any(same(payload[k], x) for x in self.seen[v["one_of"]]):
                return False
        if "answers" in e:
            echo = {k: v["request"] for k, v in e["payload"].items() if isinstance(v, dict) and "request" in v}
            waiting = self.open[e["answers"]]
            i = next((i for i, r in enumerate(waiting) if all(same(payload[k], r.get(f)) for k, f in echo.items())), None)
            if i is None:
                return False
            del waiting[i]
        return True


# ------------------------------------------------------------------ the app

class Crash(Exception):
    pass


class App:
    """One run of the app under test."""

    def __init__(self, command):
        self.err = tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace")
        try:
            self.p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.err,
                                      text=True, encoding="utf-8")
        except OSError as e:
            self.err.close()
            raise InputError(f"--app: {e}") from None
        self.lines = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for line in self.p.stdout:
                self.lines.put(line)
        except ValueError:                       # closed
            pass
        self.lines.put(None)

    def ask(self, step):
        """Send one line; the objects the app answers with."""
        try:
            self.p.stdin.write(json.dumps(step) + "\n")
            self.p.stdin.flush()
        except OSError:
            pass                                 # it ended; the reader sees that
        out = []
        while True:
            try:
                line = self.lines.get(timeout=ANSWER_S)
            except queue.Empty:
                raise Crash(f"the app gave no answer within {ANSWER_S} s") from None
            if line is None:
                self.p.wait()
                self.err.seek(0)
                last = [x for x in self.err.read().split("\n") if x.strip()][-1:]
                raise Crash(f"the app ended (exit code {self.p.returncode})" + "".join(": " + x.strip() for x in last))
            try:
                x = json.loads(line)
            except json.JSONDecodeError:
                raise InputError(f"--app: the app printed something that is not JSON: {line.strip()!r}") from None
            if isinstance(x, dict) and x.get("ready") is True:
                return out
            out.append(x)

    def close(self):
        self.p.kill()
        self.p.wait()
        self.p.stdin.close() if not self.p.stdin.closed else None
        self.err.close()


# ------------------------------------------------------------------ one run

class Run:
    """play: {config, steps}. After it: `rows` (the recording), `crash`, and `result` (a Comparison)."""

    def __init__(self, ex, config, steps=None, rng=None, length=0):
        """Play `steps`; or, with an rng, choose `length` of them. `valid` is false if a step was not possible."""
        self.ex, self.config, self.steps = ex, config, []
        self.rows, self.owner = [], []           # owner[i]: the step that caused entry i (-1: the launch)
        self.crash, self.valid, self.result, self.reached = None, True, None, set()
        world = World(ex.voc)
        app = App(ex.command)
        try:
            self._take(app.ask({"play": 1, "config": config}), -1, world)
            for i in range(length if rng else len(steps)):
                step = self._choose(rng, world) if rng else steps[i]
                if "wait" not in step and not world.send(step):
                    self.valid = False
                    return
                self.steps.append(step)
                self._take(app.ask(step), i, world, step)
        except Crash as e:
            self.crash = str(e)
        finally:
            app.close()
        self._compare()

    def _choose(self, rng, world):
        """Events and waits, those tried least in what the app shows now first."""
        voc, here = self.ex.voc, json.dumps(world.seen, sort_keys=True)
        names = [n for n, e in voc.events.items() if world.possible(e)] + ["(wait)"]
        name = rng.choices(names, [1 / (1 + self.ex.tried[here, n]) for n in names])[0]
        self.ex.tried[here, name] += 1
        if name == "(wait)":
            return {"wait": rng.choice(voc.waits)}
        e = voc.events[name]
        step = {"source": e["source"], "event": name}
        payload = world.choose(rng, e)
        return {**step, "payload": payload} if payload else step

    def _take(self, rows, i, world, step=None):
        """Check that the app answered what it was asked, and keep it."""
        def bad(why):
            raise InputError(f"--app: after {json.dumps(step or 'play')}: {why}")
        if step is None:
            if len(rows) < 2 or not isinstance(rows[0], dict) or "recording" not in rows[0]:
                bad("a launch must answer with the header and the start entry")
            got = rows[0].get("config") or {}
            for k, v in self.config.items():
                if k not in got or not same(got[k], v):
                    bad(f"the header does not have the configuration it was given ({k})")
            self.rows.append(rows[0])
            rows = rows[1:]
        inputs = [r for r in rows if isinstance(r, dict) and r.get("source") in ("view", "port")]
        want = [step] if step and "wait" not in step else []
        if len(inputs) != len(want) or any(a["source"] != b["source"] or a.get("event") != b["event"] or not same(
                a.get("payload") or {}, b.get("payload") or {}) for a, b in zip(inputs, want)):
            bad(f"it recorded the inputs {json.dumps(inputs)}")
        self.rows += rows
        self.owner += [i] * len(rows)
        world.feed(r for r in rows if isinstance(r, dict))

    def text(self, scenario=None):
        rows = list(self.rows)
        if rows and scenario:
            rows[0] = {**rows[0], "scenario": scenario}
        if len(rows) > 1 and not self.crash:     # nothing else happened until the last wait was over
            waited = rows[1]["t"] + sum(s.get("wait", 0) for s in self.steps)
            rows.append({"t": max(waited, rows[-1]["t"]), "source": "end", "event": "end"})
        return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)

    def _compare(self):
        if len(self.rows) < 2:
            return
        with watching() as seen:
            self.result = Comparison(self.ex.map, "the app's answer", parse_recording(self.text(), "--app"))
        r = self.result
        self.reached = {f"{comp}/{what}" for step, comp, kind, what in seen.get(id(r.rt), []) if kind == "t" and step < r.steps}

    def finding(self):
        """What is wrong, without the values: the same finding again has the same one. None if nothing is."""
        if self.result and self.result.status == "mismatch":
            return ("mismatch", self.result.at["event"], self.result.about)
        if self.crash:
            return ("crash", re.sub(r"\d+|'[^']*'|\"[^\"]*\"", "…", self.crash))
        return None

    def cut(self):
        """The steps up to the one that showed the finding."""
        if self.result and self.result.status == "mismatch":
            i = self.result.entries.index(self.result.at)
            return self.steps[:self.owner[i] + 1] if i < len(self.owner) else self.steps
        return self.steps


# ------------------------------------------------------------------ exploring

def tidy(steps):
    out = []
    for s in steps:
        if "wait" in s and out and "wait" in out[-1]:
            out[-1] = {"wait": out[-1]["wait"] + s["wait"]}
        else:
            out.append(s)
    return out


class Explorer:
    def __init__(self, spec, map_path, explore_path, command):
        self.map = Map(map_path, ComponentDef(spec))
        self.voc = Vocabulary(explore_path, self.map)
        self.command = shlex.split(command) if isinstance(command, str) else command
        self.tried = Counter()
        self.reached, self.statuses, self.inputs = set(), Counter(), 0
        self.findings, self.covering = {}, {}
        self.transitions = {f"{d.name}/{t['id']}" for d in self.map.defs for t in component_graph(d, {})["transitions"]
                            if t["trigger"] not in ("entry", "exit")}

    def simplest(self):
        return {k: v["between"][0] if isinstance(v, dict) else v[0] if isinstance(v, list) else v
                for k, v in self.voc.config.items()}

    def shrink(self, run, holds):
        """The shortest and simplest run found that still `holds`: drop steps, then simplify what is left."""
        best, budget = run, SHRINK_RUNS

        def attempt(config, steps):
            nonlocal best, budget
            steps = tidy(steps)
            if budget <= 0 or (config == best.config and steps == best.steps):
                return False
            budget -= 1
            r = Run(self, config, steps)
            if r.valid and holds(r):
                best = r
                return True
            return False

        attempt(best.config, best.cut())
        while True:
            before = (best.config, best.steps)
            size = max(1, len(best.steps) // 2)
            while size > 0:
                i = 0
                while i < len(best.steps):
                    if not attempt(best.config, best.steps[:i] + best.steps[i + size:]):
                        i += size
                # halve while there is much to drop; then every size, as a part such as "type, save,
                # answer" can often only go as a whole
                size = size // 2 if len(best.steps) > 12 else min(size, len(best.steps)) - 1
            for k, v in self.simplest().items():
                attempt({**best.config, k: v}, best.steps)
            for i in range(len(best.steps)):
                if i >= len(best.steps):
                    break
                s = best.steps[i]
                if "wait" in s:
                    for w in sorted(x for x in self.voc.waits if x < s["wait"]):
                        if attempt(best.config, best.steps[:i] + [{"wait": w}] + best.steps[i + 1:]):
                            break
                    continue
                for k, choices in self.voc.events[s["event"]]["payload"].items():
                    options = choices if isinstance(choices, list) else [choices["between"][0]] if (
                        isinstance(choices, dict) and "between" in choices) else []
                    for v in options:
                        if same(v, best.steps[i]["payload"][k]):
                            break
                        if attempt(best.config, best.steps[:i] + [{**s, "payload": {**s["payload"], k: v}}] + best.steps[i + 1:]):
                            break
                    s = best.steps[i]
            if (best.config, best.steps) == before or budget <= 0:
                return best

    def repeatable(self, run):
        again = Run(self, run.config, run.steps)
        if again.rows != run.rows or again.crash != run.crash:
            i = next((i for i, (a, b) in enumerate(zip(run.rows, again.rows)) if a != b), min(len(run.rows), len(again.rows)))
            a, b = (json.dumps(x.rows[i], ensure_ascii=False) if i < len(x.rows) else "nothing" for x in (run, again))
            raise InputError(f"--app: the same inputs gave two different recordings (line {i + 1}), so no finding can be trusted:\n  {a}\n  {b}")

    def explore(self, runs, length, seed, known=None, progress=lambda s: None):
        """known: the transitions other recordings reach already, or None not to look for new ones."""
        rng = random.Random(seed)
        first = Run(self, self.simplest(), [])
        if first.crash:
            raise InputError(f"--app: it can't be launched with {json.dumps(first.config)}: {first.crash}")
        known = None if known is None else set(known)
        for n in range(runs):
            run = Run(self, {k: pick(rng, v) for k, v in self.voc.config.items()}, rng=rng, length=length)
            if n == 0:
                self.repeatable(run)
            self.inputs += len(run.steps)
            self.reached |= run.reached
            f = run.finding()
            self.statuses[f[0] if f else run.result.status] += 1
            if f and f not in self.findings:
                self.repeatable(run)
                progress(f"run {n + 1}: {f[0]}; cutting down {len(run.steps)} inputs")
                self.findings[f] = self.shrink(run, lambda r: r.finding() == f)
            for t in sorted(run.reached - known) if known is not None else ():
                if t in known:                   # the last one kept reaches this one too
                    continue
                progress(f"run {n + 1}: reaches {t}; cutting it down")

                def covers(r):
                    return t in r.reached and r.result.status != "mismatch" and not r.crash
                start = run if covers(run) else Run(self, run.config, run.steps[:max(0, self._matching_steps(run))])
                if start.valid and covers(start):
                    kept = self.shrink(start, covers)
                    self.covering[t] = kept
                    known |= kept.reached
        return self

    @staticmethod
    def _matching_steps(run):
        """How many steps lie wholly before the entry a comparison stopped at."""
        i = run.result.done
        return run.owner[i] if i < len(run.owner) else len(run.steps)


def describe(run):
    out = [f"    launch {js(run.config)}"]
    for s in run.steps:
        out.append(f"    wait {s['wait']} ms" if "wait" in s else f"    {s['event']}" + (f" {js(s['payload'])}" if s.get("payload") else ""))
    return "\n".join(out)


def file_name(kind, what, text):
    slug = re.sub(r"[^a-z0-9]+", "-", what.lower()).strip("-")[:50]
    return f"{kind}-{slug}-{hashlib.sha256(text.encode()).hexdigest()[:6]}.jsonl"


def main(argv):
    args = list(argv)
    opts = {"--app": None, "--runs": "100", "--length": "30", "--seed": "1", "--recordings": None, "--out": None}
    for o in opts:
        if o in args:
            i = args.index(o)
            if i + 1 >= len(args):
                print(f"{o} needs a value", file=sys.stderr)
                return 2
            opts[o] = args[i + 1]
            del args[i:i + 2]
    numbers = [opts[o] for o in ("--runs", "--length", "--seed")]
    if len(args) != 3 or any(a.startswith("--") for a in args) or not opts["--app"] or not all(x.isdigit() for x in numbers) \
            or "0" in numbers[:2]:
        print(__doc__, file=sys.stderr)
        return 2
    runs, length, seed = map(int, numbers)
    try:
        known = None
        if opts["--recordings"]:
            with watching() as seen:
                _, results = compare_all(args[0], args[1], [opts["--recordings"]])
            known = {f"{comp}/{what}" for r in results for step, comp, kind, what in seen.get(id(r.rt), [])
                     if kind == "t" and step < r.steps}
        ex = Explorer(*args, opts["--app"])
        if ex.voc.skipped:
            print(f"not sent, because the map does not name them: {', '.join(ex.voc.skipped)}")
        ex.explore(runs, length, seed, known, progress=lambda s: print(s, file=sys.stderr, flush=True))
    except UNUSABLE as e:
        print(e, file=sys.stderr)
        return 2
    print(f"{runs} runs (seed {seed}), {ex.inputs} inputs: " + ", ".join(f"{v} {k}" for k, v in ex.statuses.items())
          + f"; {len(ex.reached)} of {len(ex.transitions)} transitions reached")
    files = []
    for f, r in ex.findings.items():
        why = r.result.why if f[0] == "mismatch" else r.crash
        print(f"\n{f[0].upper()} after {len(r.steps)} inputs\n{describe(r)}\n    {why}")
        files.append((file_name(f[0], " ".join(f[1:]), r.text()), r.text(f"found by rcm explore, seed {seed}: {why}")))
    for t, r in ex.covering.items():
        print(f"\nNEW: reaches {t}\n{describe(r)}")
        files.append((file_name("covers", t, r.text()), r.text(f"found by rcm explore, seed {seed}: reaches {t}")))
    if opts["--out"] and files:
        out = Path(opts["--out"])
        out.mkdir(parents=True, exist_ok=True)
        print()
        for name, text in files:
            (out / name).write_text(text, encoding="utf-8")
            print(f"wrote {out / name}")
    return 1 if ex.findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
