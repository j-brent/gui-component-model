"""From a flat statechart to a nested one. The rules and the criteria are in content/22-flat-to-nested.md.

A flat component has a root with exclusive children only, and none of them has children of its own.
`nest` puts groups of those leaves into new compound states and moves what the members share up to
the group, without changing any observable step: `config`, `changed`, `commands`, `outputs` and
`history` stay the same in every trace. Only the owner of a transition may be named differently:
`fired`, and the event `after STATE` of a timer, name the group where a branch or timer now lives.

Which groups (the criteria, C1-C4):
  C1  a branch can be lifted to the group (the rules L1-L3 below)
  C2  the members share a view fragment              (not detected here: views are separate files)
  C3  the members share entry, exit or timers, and nothing moves between two members (L4)
  C4  an `any` of `in:` conditions names exactly the members (it becomes `{in: Group}`)
A group with none of these is cosmetic: given with --group it is kept, found automatically it is dropped.

How to lift (the rules):
  L1  every member has the branch, with the same event, guard, actions and target
  L2  in each member's ordered list for the event, the lifted branches are the last ones:
      a parent's branches are only tried when no leaf branch is enabled
  L3  a target outside the group exits and enters the same states as before; a target equal to the
      group's initial may name the group itself
  L4  entry, exit and timers move as whole lists, and only when no branch of a member targets a member:
      a leaf's timer restarts on every move between siblings, the group's would not

Choosing among overlapping groups (the exclusive tree needs every two groups nested or disjoint):
  score = branches saved, (|G| - 1) x (lifted branches + moved entry/exit/timer items + rewritten guards);
  accept in order of score, then larger group, then fewer entry points, then document order, and
  reject a group that crosses one already accepted. The result is unique when nothing was rejected.
"""
from __future__ import annotations

import copy
import json
import re
from collections import Counter
from pathlib import Path

import yaml

from .runtime import Runtime, _actions, _branches, load_yaml, start_clock

WHOLE = ("entry", "exit", "after")      # moved as one list (L4)


class NestError(Exception):
    pass


def _k(x):
    return json.dumps(x, sort_keys=True)


class _Dumper(yaml.SafeDumper):
    """Writes `on` and `off` unquoted, matching the loader's YAML 1.2 booleans."""


_Dumper.yaml_implicit_resolvers = {
    k: [(tag, rx) for tag, rx in v if tag != "tag:yaml.org,2002:bool"]
    for k, v in yaml.SafeDumper.yaml_implicit_resolvers.items()
}
_Dumper.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile(r"^(?:true|false)$"), list("tf"))


class Flat:
    def __init__(self, spec: dict):
        self.spec = spec
        root = spec.get("root") or {}
        if root.get("parallel"):
            raise NestError("the root is parallel: only an exclusive root with atomic children is flat")
        kids = root.get("states") or {}
        if len(kids) < 2:
            raise NestError("the root needs at least two states")
        for n, s in kids.items():
            if (s or {}).get("states"):
                raise NestError(f"state {n} has children: the statechart is not flat")
        self.root = root
        self.leaves = list(kids)
        self.order = {n: i for i, n in enumerate(self.leaves)}
        self.raw = {n: dict(kids[n] or {}) for n in self.leaves}
        self.initial = root.get("initial") or self.leaves[0]
        # ordered branch lists per key: ("on", event) or ("always",)
        self.lists = {}
        self.whole = {}
        for n, s in self.raw.items():
            ls = {("on", e): _branches(b) for e, b in (s.get("on") or {}).items() if _branches(b)}
            if _branches(s.get("always")):
                ls[("always",)] = _branches(s.get("always"))
            self.lists[n] = ls
            self.whole[n] = {kind: (_branches if kind == "after" else _actions)(s.get(kind))
                             for kind in WHOLE if s.get(kind)}
        self.targets = {n: {b["to"] for ls in [*self.lists[n].values(), self.whole[n].get("after", [])]
                            for b in ls if "to" in b} for n in self.leaves}
        self.anyin = Counter(_anyin_sets(spec, set(self.leaves)))

    # -- facts about a set of leaves
    def intra(self, members):
        """A branch of a member that targets a member (itself included), or None (L4)."""
        for n in sorted(members, key=self.order.get):
            for t in sorted(self.targets[n] & members, key=self.order.get):
                return n, t
        return None

    def entry_points(self, members):
        pts = {t for n in self.leaves if n not in members for t in self.targets[n] if t in members}
        root_ls = [*map(_branches, (self.root.get("on") or {}).values()), _branches(self.root.get("always"))]
        pts |= {b["to"] for ls in root_ls for b in ls if b.get("to") in members}
        if self.initial in members:
            pts.add(self.initial)
        return pts

    def score(self, members):
        ms = sorted(members, key=self.order.get)
        s = 0
        for k in set().union(*(self.lists[m] for m in ms)):
            if all(k in self.lists[m] for m in ms):
                s += _lcs([self.lists[m][k] for m in ms])
        if not self.intra(members):
            for kind in WHOLE:
                vals = [self.whole[m].get(kind) for m in ms]
                if vals[0] and all(_k(v) == _k(vals[0]) for v in vals):
                    s += len(vals[0])
        s += self.anyin[frozenset(members)]
        return (len(ms) - 1) * s

    def candidates(self):
        holders = {}
        for n in self.leaves:
            for k, ls in self.lists[n].items():
                for j in range(1, len(ls) + 1):
                    holders.setdefault((k, _k(ls[-j:])), set()).add(n)
            for kind, v in self.whole[n].items():
                holders.setdefault((kind, _k(v)), set()).add(n)
        sets = {frozenset(h) for h in holders.values()} | set(self.anyin)
        return [h for h in sets if 2 <= len(h) < len(self.leaves)]


def _lcs(lists):
    j = 0
    while all(len(ls) > j for ls in lists) and len({_k(ls[-1 - j]) for ls in lists}) == 1:
        j += 1
    return j


def _anyin_sets(x, leaves):
    if isinstance(x, dict):
        if set(x) == {"any"} and isinstance(x["any"], list) and x["any"] and all(
                isinstance(c, dict) and set(c) == {"in"} and c["in"] in leaves for c in x["any"]):
            yield frozenset(c["in"] for c in x["any"])
        for v in x.values():
            yield from _anyin_sets(v, leaves)
    elif isinstance(x, list):
        for v in x:
            yield from _anyin_sets(v, leaves)


def _crosses(a, b):
    return bool(a & b) and not (a <= b or b <= a)


def choose(flat: Flat, exclude=()):
    """Greedy choice of non-crossing groups. Returns (accepted, rejected): rejected = [(set, crossed set)]."""
    cands = [(flat.score(h), h) for h in flat.candidates() if h not in exclude]
    cands = [(s, h) for s, h in cands if s > 0]
    cands.sort(key=lambda sh: (-sh[0], -len(sh[1]), len(flat.entry_points(sh[1])),
                               min(flat.order[m] for m in sh[1])))
    accepted, rejected = [], []
    for s, h in cands:
        hit = next((a for a in accepted if _crosses(a, h)), None)
        if hit is None:
            accepted.append(h)
        else:
            rejected.append((h, hit, s))
    return accepted, rejected


def _one(ls):
    return ls[0] if len(ls) == 1 else ls


def lift(flat: Flat, groups: dict):
    """groups: name -> frozenset of leaves (laminar). Returns (nested spec, per-group record)."""
    names = sorted(groups, key=lambda g: (-len(groups[g]), min(flat.order[m] for m in groups[g])))
    work = copy.deepcopy(flat.lists)
    whole = copy.deepcopy(flat.whole)
    rec = {g: {"members": sorted(groups[g], key=flat.order.get), "lifted": {}, "moved": [],
               "refused": [], "guards": 0} for g in groups}
    out = {g: {"on": {}, "always": [], **{k: [] for k in WHOLE}} for g in groups}
    root = copy.deepcopy({k: v for k, v in flat.root.items() if k not in ("states", "initial")})
    holders = [None, *names]                     # the root first, then outer groups before inner ones
    for g in holders:
        ms = flat.leaves if g is None else rec[g]["members"]
        for k in sorted(set().union(*(work[m] for m in ms)), key=str):
            if not all(work[m].get(k) for m in ms):
                continue
            j = _lcs([work[m][k] for m in ms])
            if not j:
                continue
            tail = copy.deepcopy(work[ms[0]][k][-j:])
            for m in ms:
                work[m][k] = work[m][k][:-j]
            if g is None:
                if k == ("always",):
                    root["always"] = tail + _branches(root.get("always"))
                else:
                    root.setdefault("on", {})
                    root["on"][k[1]] = _one(tail + _branches(root["on"].get(k[1])))
            else:
                (out[g]["always"] if k == ("always",) else out[g]["on"].setdefault(k[1], [])).extend(tail)
                rec[g]["lifted"][k] = len(tail)
        if g is None:
            continue
        ex = flat.intra(set(ms))
        for kind in WHOLE:
            vals = [whole[m].get(kind) for m in ms]
            if vals[0] and all(_k(v) == _k(vals[0]) for v in vals):
                if ex:
                    rec[g]["refused"].append((kind, ex))
                else:
                    out[g][kind] = copy.deepcopy(vals[0])
                    for m in ms:
                        del whole[m][kind]
                    rec[g]["moved"].append((kind, len(vals[0])))

    parent = {}
    for g in names:
        ups = [h for h in names if h != g and groups[g] < groups[h]]
        parent[g] = min(ups, key=lambda h: len(groups[h])) if ups else None
    for n in flat.leaves:
        ups = [h for h in names if n in groups[h]]
        parent[n] = min(ups, key=lambda h: len(groups[h])) if ups else None
    kids = {x: [] for x in [None, *names]}
    first = {**{n: flat.order[n] for n in flat.leaves}, **{g: min(flat.order[m] for m in groups[g]) for g in names}}
    for x, p in parent.items():
        kids[p].append(x)
    for p in kids:
        kids[p].sort(key=first.get)

    # initials, bottom-up: the member most targeted from outside (C4); the flat initial is forced
    incoming = Counter()
    root_ls = [*map(_branches, (flat.root.get("on") or {}).values()), _branches(flat.root.get("always"))]
    for g in names:
        for n in flat.leaves:
            if n not in groups[g]:
                incoming.update((g, t) for t in flat.targets[n] if t in groups[g])
        incoming.update((g, b["to"]) for ls in root_ls for b in ls if b.get("to") in groups[g])
    init_leaf, init_child = {}, {}
    for g in sorted(names, key=lambda g: len(groups[g])):
        opts = [(c if c in flat.raw else init_leaf[c], c) for c in kids[g]]
        if flat.initial in groups[g]:
            leaf = flat.initial               # the component starts there, so every group around it does too
            child = next(c for _, c in opts if c == leaf or leaf in groups.get(c, ()))
        else:
            leaf, child = max(opts, key=lambda o: (incoming[(g, o[0])], -first[o[1]]))
        init_leaf[g], init_child[g] = leaf, child

    def inside(x, g):
        while x is not None:
            if x == g:
                return True
            x = parent.get(x)
        return False

    def retarget(ls, holder):
        for b in ls:
            t = b.get("to")
            if t in flat.raw:
                gs = [g for g in names if init_leaf[g] == t and not inside(holder, g)]
                if gs:
                    b["to"] = max(gs, key=lambda g: len(groups[g]))

    for n in flat.leaves:
        for ls in [*work[n].values(), whole[n].get("after", [])]:
            retarget(ls, n)
    for g in names:
        for ls in [*out[g]["on"].values(), out[g]["always"], out[g]["after"]]:
            retarget(ls, g)
    for ls in [*(_branches(v) for v in (root.get("on") or {}).values()), _branches(root.get("always"))]:
        retarget(ls, None)
    if "on" in root:
        root["on"] = {e: _one(_branches(v)) for e, v in root["on"].items()}

    def build(x):
        if x in flat.raw:
            d = {k: v for k, v in flat.raw[x].items() if k not in ("on", "always", *WHOLE)}
            for kind in WHOLE:
                if whole[x].get(kind):
                    d[kind] = _one(whole[x][kind])
            on = {k[1]: _one(ls) for k, ls in work[x].items() if k[0] == "on" and ls}
            if on:
                d["on"] = on
            if work[x].get(("always",)):
                d["always"] = work[x][("always",)]
            return d
        o = out[x]
        d = {"initial": init_child[x]}
        for kind in WHOLE:
            if o[kind]:
                d[kind] = _one(o[kind])
        if o["on"]:
            d["on"] = {e: _one(ls) for e, ls in o["on"].items()}
        if o["always"]:
            d["always"] = o["always"]
        d["states"] = {c: build(c) for c in kids[x]}
        return d

    top = kids[None]
    root = {"initial": next(c for c in top if c == flat.initial or flat.initial in groups.get(c, ())),
            **root, "states": {c: build(c) for c in top}}
    spec = {k: v for k, v in flat.spec.items() if k != "root"}
    spec = copy.deepcopy(spec)
    spec["root"] = root
    _rewrite_anyin(spec, {groups[g]: g for g in names}, rec)
    return spec, rec


def _rewrite_anyin(x, by_set, rec):
    """`{any: [{in: a}, {in: b}]}` naming exactly a group's members becomes `{in: Group}` (C4)."""
    def sub(v):
        if isinstance(v, dict) and list(v) == ["any"] and isinstance(v["any"], list) and all(
                isinstance(c, dict) and list(c) == ["in"] for c in v["any"]):
            s = frozenset(c["in"] for c in v["any"])
            if s in by_set and len(s) == len(v["any"]):
                rec[by_set[s]]["guards"] += 1
                return {"in": by_set[s]}
        return None
    items = x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else []
    for k, v in list(items):
        r = sub(v)
        if r is not None:
            x[k] = r
        else:
            _rewrite_anyin(v, by_set, rec)


def justified(r):
    return bool(r["lifted"] or r["moved"] or r["guards"])


def saved(r):
    k = len(r["members"]) - 1
    return k * (sum(r["lifted"].values()) + sum(n for _, n in r["moved"]) + r["guards"])


def nest(spec: dict, forced: dict | None = None):
    """Returns (nested spec, records, rejected, dropped). forced: name -> list of leaves (no search)."""
    flat = Flat(spec)
    if forced:
        groups = {}
        for g, ms in forced.items():
            bad = [m for m in ms if m not in flat.raw]
            if bad:
                raise NestError(f"group {g}: {', '.join(bad)} is not a state of the flat root")
            if g in flat.raw or g in groups:
                raise NestError(f"group name {g} is already taken")
            groups[g] = frozenset(ms)
        for a in groups:
            for b in groups:
                if a < b and _crosses(groups[a], groups[b]):
                    raise NestError(f"groups {a} and {b} overlap without one containing the other")
        out, rec = lift(flat, groups)
        return out, rec, [], []
    dropped, exclude = [], set()
    while True:
        accepted, rejected = choose(flat, exclude)
        ordered = sorted(accepted, key=lambda h: (min(flat.order[m] for m in h), -len(h)))
        taken = set(flat.leaves)
        names, i = {}, 1
        for h in ordered:
            while f"G{i}" in taken:
                i += 1
            names[f"G{i}"] = h
            taken.add(f"G{i}")
            i += 1
        out, rec = lift(flat, names)
        empty = [g for g in names if not justified(rec[g])]
        if not empty:
            return out, rec, rejected, dropped
        for g in empty:
            exclude.add(names[g])
            dropped.append(names[g])


def count_branches(spec):
    n = 0

    def walk(s):
        nonlocal n
        n += sum(len(_branches(b)) for b in (s.get("on") or {}).values())
        n += len(_branches(s.get("always"))) + len(_branches(s.get("after")))
        n += len(_actions(s.get("entry"))) + len(_actions(s.get("exit")))
        for c in (s.get("states") or {}).values():
            walk(c or {})
    walk(spec.get("root") or {})
    return n


class _Flow(dict):
    pass


class _FlowSeq(list):
    pass


_Dumper.add_representer(_Flow, lambda d, v: d.represent_mapping("tag:yaml.org,2002:map", v.items(), flow_style=True))
_Dumper.add_representer(_FlowSeq, lambda d, v: d.represent_sequence("tag:yaml.org,2002:seq", v, flow_style=True))


def _flow(v):
    if isinstance(v, dict):
        return _Flow({k: _flow(x) for k, x in v.items()})
    if isinstance(v, list):
        return _FlowSeq(_flow(x) for x in v)
    return v


def _styled(state):
    """A state in block style, everything inside a branch, action or condition in flow style."""
    out = {}
    for k, v in state.items():
        if k == "states":
            out[k] = {c: _styled(cv or {}) for c, cv in v.items()}
        elif k == "on":
            out[k] = {e: _flow(b) for e, b in v.items()}
        else:
            out[k] = _flow(v)
    return out


def _section(text, key):
    """(start, end) of a top-level `key:` section in the YAML text, or None."""
    lines = text.splitlines(keepends=True)
    start = next((i for i, ln in enumerate(lines) if re.match(rf"{key}\s*:", ln)), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"[A-Za-z_]", lines[i])), len(lines))
    while end > start + 1 and (not lines[end - 1].strip() or lines[end - 1].startswith("#")):
        end -= 1
    pos = [0]
    for ln in lines:
        pos.append(pos[-1] + len(ln))
    return pos[start], pos[end]


def dump(spec, source_text, header=""):
    """The source text with its `root:` (and `invariants:`, if a guard was rewritten) replaced."""
    text = source_text
    flat = load_yaml(source_text)
    for key in ("invariants", "root"):
        if key not in spec or spec[key] == flat.get(key):
            continue
        body = _styled(spec[key]) if key == "root" else {k: _flow(v) for k, v in spec[key].items()}
        new = yaml.dump({key: body}, Dumper=_Dumper, sort_keys=False, width=120, allow_unicode=True)
        a, b = _section(text, key)
        text = text[:a] + new + text[b:]
    return header + text


# ------------------------------------------------------------------ checking with traces

def trace(spec_path, script_path):
    steps = load_yaml(Path(script_path).read_text()) or []
    rt = Runtime(spec_path, clock=start_clock(steps))
    for st in steps:
        if "clock" in st:
            rt.set_clock(st["clock"])
        elif "view" in st:
            rt.send(st["view"], st.get("with"), "view")
        elif "port" in st:
            rt.send(st["port"], st.get("with"), "port:" + st["port"].split(".")[0])
        elif "advance" in st:
            rt.advance(st["advance"])
    return rt.trace


def same_behaviour(flat_path, nested_path, script):
    """Compares two traces step by step. Only the names of the states that own a transition may differ:
    `fired`, and the `after STATE` event of a timer step. Returns (steps, first difference or None)."""
    a, b = trace(flat_path, script), trace(nested_path, script)

    def strip(s):
        s = {k: v for k, v in s.items() if k != "fired"}
        if s.get("source") == "timer":
            s["event"] = "after"
        return s
    for i, (x, y) in enumerate(zip(a, b)):
        if strip(x) != strip(y):
            return len(a), (i, strip(x), strip(y))
    if len(a) != len(b):
        return len(a), (min(len(a), len(b)), "<end>", "<end>")
    return len(a), None


def report(flat_spec, out, rec, rejected, dropped, order):
    lines = []
    name = lambda h: ",".join(sorted(h, key=order.get))  # noqa: E731
    if not rec:
        lines.append("no group is justified: nothing to nest (the flat statechart is already minimal)")
    for g, r in rec.items():
        why = []
        for k, n in r["lifted"].items():
            why.append(f"C1 {n} branch{'es' if n > 1 else ''} on {'always' if k == ('always',) else k[1]}")
        for kind, n in r["moved"]:
            why.append(f"C3 {kind} ({n})")
        if r["guards"]:
            why.append(f"C4 {r['guards']} any-of-in guard{'s' if r['guards'] > 1 else ''}")
        lines.append(f"{g} = {{{', '.join(r['members'])}}}: " + ("; ".join(why) if why else "cosmetic (no criterion)")
                     + f"; saves {saved(r)}")
        for kind, (src, tgt) in r["refused"]:
            lines.append(f"    {kind} not moved (L4): {src} -> {tgt} moves inside the group, "
                         f"so the leaves' {kind} runs again where the group's would not")
    for h, hit, s in rejected:
        lines.append(f"rejected {{{name(h)}}} (would save {s}): it crosses {{{name(hit)}}}")
    for h in dropped:
        lines.append(f"dropped {{{name(h)}}}: nothing left to lift once the outer groups took theirs")
    lines.append(f"unique: {'yes' if not rejected else 'no, a choice was made (see rejected)'}")
    lines.append(f"branches, entry/exit actions and timers: {count_branches(flat_spec)} flat, {count_branches(out)} nested")
    if rec:
        lines.append("to rename or change the groups, pass them back: "
                     + " ".join(f"--group {g}={','.join(r['members'])}" for g, r in rec.items()))
    return lines


def main(args):
    forced, verify, out_path = {}, [], None
    rest = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--group":
            g, _, ms = args[i + 1].partition("=")
            forced[g] = [m for m in ms.split(",") if m]
            i += 2
        elif a == "--verify":
            verify.append(args[i + 1])
            i += 2
        elif a == "-o":
            out_path = args[i + 1]
            i += 2
        else:
            rest.append(a)
            i += 1
    src = Path(rest[0])
    spec = load_yaml(src.read_text())
    try:
        out, rec, rejected, dropped = nest(spec, forced or None)
    except NestError as e:
        print(f"cannot nest: {e}")
        return 1
    flat = Flat(spec)
    lines = report(spec, out, rec, rejected, dropped, flat.order)
    header = (f"# Nested from {src.name} by `python3 -m rcm nest` (content/22-flat-to-nested.md).\n"
              + "".join(f"#   {ln}\n" for ln in lines))
    dst = Path(out_path) if out_path else src.with_name(src.stem + ".nested.yaml")
    dst.write_text(dump(out, src.read_text(), header))
    print("\n".join(lines))
    print(f"wrote {dst}")
    scripts = verify or sorted(str(p) for p in (src.parent / "scripts").glob("*.yaml"))
    if not scripts:
        print(f"UNCHECKED: no script to replay (no {src.parent / 'scripts'} folder and no --verify), so no trace "
              "was compared. The nesting follows L1-L4 but has not been checked. Pass --verify SCRIPT.yaml.")
        return 3
    check = dst if dst.parent.resolve() == src.parent.resolve() else src.with_name(f".{src.stem}.nest-check.yaml")
    if check != dst:
        check.write_text(dst.read_text())
    bad = 0
    try:
        for s in scripts:
            n, diff = same_behaviour(src, check, s)
            if diff:
                bad += 1
                i, x, y = diff
                print(f"DIFFERS {Path(s).name}: step {i}\n    flat:   {x}\n    nested: {y}")
            else:
                print(f"same    {Path(s).name}: {n} steps (equal but for the names of transition owners)")
    finally:
        if check != dst:
            check.unlink()
    return 1 if bad else 0
