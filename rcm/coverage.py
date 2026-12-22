"""What a set of app recordings does not cover, on both sides (content/27-coverage.md).

  python3 -m rcm coverage SPEC.yaml MAP.yaml RECORDING.jsonl|FOLDER ... [--inventory INVENTORY.yaml] [--json OUT.json]

App side: which of the app's events, commands, observations and configuration values are compared,
mapped but never compared, not modelled, or out of scope. The names come from the recordings and the
map, and from the inventory: a list made by reading the app's source, without which a part of the app
that nobody recorded stays invisible.
Model side: which transitions, states and commands no recording reaches.

Only entries that match count (rcm/compare.py): nothing after a mismatch or a gap, and not the entry itself.

Exit code: 0 nothing is left, 1 a recording does not match, 2 a file that can't be used, 3 something is
left (also when there is no inventory, since then nobody can tell).
"""
from __future__ import annotations

import contextlib
import json
import sys
from collections import Counter
from pathlib import Path

from .compare import SECTIONS, UNUSABLE, InputError, compare_all, js, used_fields
from .runtime import Comp, load_yaml
from .viz.graph import component_graph

STATUSES = ("compared", "mapped only", "not modelled", "out of scope")
TITLES = {"config": "configuration", "events": "events", "commands": "commands", "observe": "observations"}


@contextlib.contextmanager
def watching():
    """Yields {id(runtime): [(trace step, component, 't' or 's', transition id or state)]}."""
    seen, index, defs = {}, {}, {}
    orig_execute, orig_enter = Comp.execute, Comp.enter

    def note(comp, kind, what):
        seen.setdefault(id(comp.rt), []).append((len(comp.rt.trace), comp.d.name, kind, what))

    def execute(self, chosen, ev):
        if id(self.d) not in defs:
            defs[id(self.d)] = self.d            # kept, so that ids stay unique
            component_graph(self.d, index)
        for _, b in chosen:
            note(self, "t", index[id(b)])
        return orig_execute(self, chosen, ev)

    def enter(self, n, ev):
        note(self, "s", n.name)
        return orig_enter(self, n, ev)

    Comp.execute, Comp.enter = execute, enter
    try:
        yield seen
    finally:
        Comp.execute, Comp.enter = orig_execute, orig_enter


def load_inventory(path):
    """{section: {name: note}}; a section is a list of names, or a record name: note."""
    try:
        inv = load_yaml(Path(path).read_text(encoding="utf-8")) or {}
    except OSError:
        raise
    except Exception as e:
        raise InputError(f"{path}: {e}") from None
    if not isinstance(inv, dict) or set(inv) - set(SECTIONS):
        raise InputError(f"{path}: an inventory has the keys {', '.join(SECTIONS)}")
    out = {}
    for s in SECTIONS:
        x = inv.get(s) or {}
        if not isinstance(x, (dict, list)) or not all(isinstance(n, str) for n in x):
            raise InputError(f"{path}: {s} is a list of names, or a record name: note")
        out[s] = dict(x) if isinstance(x, dict) else dict.fromkeys(x, "")
    return out


def _recorded(entries):
    """The app's names in these entries, by section."""
    return {"events": {e["event"] for e in entries if e["source"] not in ("start", "end")},
            "commands": {c["command"] for e in entries for c in e.get("commands") or []},
            "observe": {k for e in entries for k in e.get("seen") or {}}}


def app_side(mp, results, inventory):
    """{section: {name: {status, recorded, note}}} and the values tried of every modelled configuration value."""
    recorded = {s: set() for s in SECTIONS}
    matched = {s: set() for s in SECTIONS}
    for r in results:
        for s, names in _recorded(r.entries).items():
            recorded[s] |= names
        for s, names in _recorded(r.entries[:r.done]).items():
            matched[s] |= names
        recorded["config"] |= set(r.header["config"])
        if r.done:
            matched["config"] |= set(r.header["config"])
    used = used_fields(mp.config.get("with", "$")) if mp.config else set()
    mapped = {"config": recorded["config"] if used is None else used, "events": set(mp.events),
              "commands": set(mp.commands), "observe": set(mp.observe)}
    out = {}
    for s in SECTIONS:
        inv = inventory[s] if inventory else {}
        # a skipped payload field ("event.field") is no name of its own
        skipped = {n for n in mp.skip[s] if n in recorded[s] or n in inv
                   or not any(n.startswith(x + ".") for x in recorded[s] | mapped[s] | set(inv))}
        out[s] = {}
        for n in sorted(recorded[s] | mapped[s] | skipped | set(inv)):
            status = ("out of scope" if n in skipped else "not modelled" if n not in mapped[s]
                      else "compared" if n in matched[s] else "mapped only")
            out[s][n] = {"status": status, "recorded": n in recorded[s], "note": inv.get(n) or ""}
            if inventory and n not in inv:
                out[s][n]["not_in_inventory"] = True
    tried = {}
    for n in sorted(mapped["config"]):
        vals = {js(r.header["config"][n]) for r in results if r.done and n in r.header["config"]}
        tried[n] = [json.loads(v) for v in sorted(vals)]
    return out, tried


def model_side(mp, results, seen):
    """Per component: every transition and state with the recordings that reach it, and every command."""
    hits, sent = {}, {}
    for r in results:
        name = Path(r.path).stem
        for step, comp, kind, what in seen.get(id(r.rt), []):
            if step < r.steps:
                hits.setdefault((comp, kind, what), Counter())[name] += 1
        for s in r.rt.trace[:r.steps] if r.rt else []:
            for c in s["commands"]:
                sent.setdefault(f"{c['port']}.{c['cmd']}", Counter())[name] += 1
    out, known = {}, set()
    for d in mp.defs:
        g = component_graph(d, {})
        ts = {}
        for t in g["transitions"]:
            if t["trigger"] in ("entry", "exit"):
                continue                         # these go with the states
            key = f"{d.name}/{t['id']}"
            known.add(key)
            text = f"{t['source']}: {t['label']}" + (f" [{t['guard']}]" if t["guard"] else "") + f" -> {t['target'] or '(internal)'}"
            ts[key] = {"text": text, "reached": dict(hits.get((d.name, "t", t["id"]), {})),
                       "out_of_scope": key in mp.skip_transitions}
        out[d.name] = {
            "transitions": ts,
            "states": {n: dict(hits.get((d.name, "s", n), {})) for n in d.nodes if n != d.root.name},
            "commands": {f"{p}.{c}": dict(sent.get(f"{p}.{c}", {})) for p, pd in d.ports.items() for c in pd.get("commands") or {}}}
    wrong = mp.skip_transitions - known
    if wrong:
        raise InputError(f"out_of_scope: transitions: not in the model: {', '.join(sorted(wrong))}\n"
                         "  (the names are those `rcm coverage` prints in brackets)")
    return out


def coverage(spec, map_path, paths, inventory=None):
    inv = load_inventory(inventory) if inventory else None
    with watching() as seen:
        mp, results = compare_all(spec, map_path, paths)
    app, tried = app_side(mp, results, inv)
    return {"spec": str(spec), "inventory": str(inventory) if inventory else None,
            "recordings": {str(r.path): {"status": r.status, "entries": len(r.entries), "matching": r.done} for r in results},
            "app": app, "config_values": tried, "model": model_side(mp, results, seen)}


def left(c):
    """How many parts are neither covered nor out of scope."""
    n = sum(x["status"] in ("not modelled", "mapped only") for s in c["app"].values() for x in s.values())
    for m in c["model"].values():
        n += sum(not t["reached"] and not t["out_of_scope"] for t in m["transitions"].values())
        n += sum(not v for v in m["commands"].values())
    return n


def report(c):
    out = []
    n = Counter(r["status"] for r in c["recordings"].values())
    out.append(f"{len(c['recordings'])} recordings: " + ", ".join(f"{v} {k}" for k, v in n.items()))
    for p, r in c["recordings"].items():
        if r["status"] != "match":
            out.append(f"  {p}: {r['status']}; only its first {r['matching']} of {r['entries']} entries count")

    out += ["", "THE APP " + (f"(names from {c['inventory']}, the recordings and the map)" if c["inventory"] else
                              "(names from the recordings and the map only)")]
    out.append(f"  {'':<14}" + "".join(f"{s:>14}" for s in STATUSES))
    for s in SECTIONS:
        k = Counter(x["status"] for x in c["app"][s].values())
        out.append(f"  {TITLES[s]:<14}" + "".join(f"{k[st]:>14}" for st in STATUSES))

    def names(title, want):
        rows = []
        for s in SECTIONS:
            for name, x in c["app"][s].items():
                if want(x):
                    rows.append(f"    {TITLES[s]}: {name}" + (f"  ({x['note']})" if x["note"] else "")
                                + ("" if x["recorded"] else "  - never recorded"))
        if rows:
            out.extend([f"  {title}:", *rows])
    names("not modelled", lambda x: x["status"] == "not modelled")
    names("mapped, but in no entry that matches", lambda x: x["status"] == "mapped only")
    names("missing from the inventory", lambda x: x.get("not_in_inventory"))
    if c["config_values"]:
        out.append("  configuration values tried:")
        for name, vals in c["config_values"].items():
            out.append(f"    {name}: {', '.join(map(js, vals)) or 'none'}" + ("  - only one value" if len(vals) == 1 else ""))
    if not c["inventory"]:
        out.append("  Without --inventory, parts of the app that were never recorded are not in this list.")

    out += ["", "THE MODEL"]
    for name, m in c["model"].items():
        ts, states, cmds = m["transitions"], m["states"], m["commands"]
        skipped = sum(t["out_of_scope"] and not t["reached"] for t in ts.values())
        out.append(f"  {name}: {sum(bool(t['reached']) for t in ts.values())} of {len(ts)} transitions reached"
                   + (f" ({skipped} out of scope)" if skipped else "")
                   + f", {sum(map(bool, states.values()))} of {len(states)} states"
                   + (f", {sum(map(bool, cmds.values()))} of {len(cmds)} commands" if cmds else ""))
        for key, t in ts.items():
            if not t["reached"] and not t["out_of_scope"]:
                out.append(f"    not reached: {t['text']}  [{key}]")
        for x in (s for s, hit in states.items() if not hit):
            out.append(f"    never entered: {x}")
        for x in (s for s, hit in cmds.items() if not hit):
            out.append(f"    never sent: {x}")
        for key, t in ts.items():
            if t["reached"] and t["out_of_scope"]:
                out.append(f"    out of scope, but reached: {t['text']}  [{key}]")
    k = left(c)
    out += ["", "nothing is left" if not k and c["inventory"] else f"{k} left to cover or put out of scope"
            + ("" if c["inventory"] else ", as far as the recordings show")]
    return "\n".join(out)


def main(argv):
    args, opts = list(argv), {"--inventory": None, "--json": None}
    for o in opts:
        if o in args:
            i = args.index(o)
            if i + 1 >= len(args):
                print(f"{o} needs a file name", file=sys.stderr)
                return 2
            opts[o] = args[i + 1]
            del args[i:i + 2]
    if len(args) < 3 or any(a.startswith("--") for a in args):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        c = coverage(args[0], args[1], args[2:], opts["--inventory"])
    except UNUSABLE as e:
        print(e, file=sys.stderr)
        return 2
    print(report(c))
    if opts["--json"]:
        Path(opts["--json"]).write_text(json.dumps(c, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {opts['--json']}")
    if any(r["status"] == "mismatch" for r in c["recordings"].values()):
        return 1
    return 3 if left(c) or not c["inventory"] else 0
