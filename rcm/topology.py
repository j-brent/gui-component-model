"""Topology of a flat statechart: which nestings the graph supports (content/24-topology.md).

  python3 -m rcm topology SPEC.yaml [--rest STATE] [--universal FRACTION] [--depth N]
                                    [--candidate "NAME=A,B;NAME2=C,D" ...] [--json]

The input is a flat statechart, as for `rcm nest`. The report has six parts:

  1. The graph: its states, edges and rest state, and the start-up and unreachable states.
  2. Universal branches (step 0): branches carried by nearly every leaf, and root-level branches. A
     universal branch is left out of the entry analysis only if every path out of its target reaches
     the rest state first.
  3. Entry structure: the dominator tree from the rest state (Cooper, Harvey and Kennedy), with chains
     collapsed. For each region it gives the size, the door, the functional exits and the start-up
     leaks.
  4. Cycles: strongly connected components without the rest state, whether each is irreducible, and
     the cycle among the top regions.
  5. Exit structure: carrier sets that cross, and whether shadowing lets one of the two widen to their
     union, so that both nest (X1, with O(b) syntactic: an unguarded branch for the event).
  6. Candidates: the flat chart, the groups `rcm nest` chooses, the dominator regions, and any given
     with --candidate. Each is built with rcm nest's lifting (L1-L4, so its behaviour is unchanged),
     and gets a cost vector: placements, entry leaks, start-up leaks, depth and groups. The report
     ends with the Pareto set. Lifting doesn't use shadowing, so placements are an upper bound.

What it doesn't do:
  - Timer costs (chapter 23): use `rcm classify`.
  - C2 view sharing: views are separate files.
  - Robustness to new edges.
  - The order condition of X1: lifting checks it for the groups it builds, but the crossing report
    ignores it.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

from .nest import Flat, NestError, _crosses, _k, count_branches, lift, nest
from .runtime import _branches, load_yaml

ROOT = "(root)"     # the source of a root-level branch


# --- the graph ---------------------------------------------------------------------------------------

class Graph:
    def __init__(self, flat: Flat):
        self.flat = flat
        self.leaves = flat.leaves
        # branches: (source, key, branch); source is a leaf or ROOT
        self.branches = []
        for n in self.leaves:
            for key, ls in flat.lists[n].items():
                for b in ls:
                    self.branches.append((n, key, b))
            for b in flat.whole[n].get("after", []):
                self.branches.append((n, ("after",), b))
        for e, bs in (flat.root.get("on") or {}).items():
            for b in _branches(bs):
                self.branches.append((ROOT, ("on", e), b))
        for b in _branches(flat.root.get("always")):
            self.branches.append((ROOT, ("always",), b))
        # carrier sets: (key, branch json) -> leaves
        self.carriers = defaultdict(set)
        for src, key, b in self.branches:
            if src != ROOT:
                self.carriers[(key, _k(b))].add(src)

    def edges(self, skip=frozenset()):
        """(source, target) pairs; a root-level branch counts as an edge from every leaf. `skip` holds
        carrier-set ids (key, branch json) and root-branch ids to leave out."""
        out = set()
        for src, key, b in self.branches:
            t = b.get("to")
            if t not in self.flat.raw or (key, _k(b)) in skip:
                continue
            if src == ROOT:
                out |= {(n, t) for n in self.leaves}
            else:
                out.add((src, t))
        return out

    def leak_edges(self, skip=frozenset()):
        """Like edges(), but a root-level branch is one edge from ROOT, as it is written once."""
        out = set()
        for src, key, b in self.branches:
            t = b.get("to")
            if t in self.flat.raw and (key, _k(b)) not in skip:
                out.add((src, t))
        return out


def successors(edges):
    succ = defaultdict(set)
    for a, b in edges:
        succ[a].add(b)
    return succ


def reach(succ, start):
    seen, todo = {start}, [start]
    while todo:
        for m in succ[todo.pop()]:
            if m not in seen:
                seen.add(m)
                todo.append(m)
    return seen


def dominators(succ, root):
    """Immediate dominators of the states reachable from root (Cooper, Harvey and Kennedy)."""
    order, seen = [], set()

    def dfs(n):                                   # iterative post-order
        stack = [(n, iter(sorted(succ[n])))]
        seen.add(n)
        while stack:
            x, it = stack[-1]
            nxt = next((m for m in it if m not in seen), None)
            if nxt is None:
                order.append(x)
                stack.pop()
            else:
                seen.add(nxt)
                stack.append((nxt, iter(sorted(succ[nxt]))))
    dfs(root)
    rpo = order[::-1]
    num = {n: i for i, n in enumerate(rpo)}
    pred = defaultdict(set)
    for a in rpo:
        for b in succ[a]:
            if b in num:
                pred[b].add(a)
    idom = {root: root}

    def meet(a, b):
        while a != b:
            while num[a] > num[b]:
                a = idom[a]
            while num[b] > num[a]:
                b = idom[b]
        return a
    changed = True
    while changed:
        changed = False
        for n in rpo[1:]:
            ps = [p for p in pred[n] if p in idom]
            new = ps[0]
            for p in ps[1:]:
                new = meet(p, new)
            if idom.get(n) != new:
                idom[n] = new
                changed = True
    return idom


def children_of(idom, root):
    kids = defaultdict(list)
    for n, p in idom.items():
        if n != root:
            kids[p].append(n)
    return kids


def subtree(kids, n):
    out, todo = {n}, [n]
    while todo:
        for c in kids[todo.pop()]:
            out.add(c)
            todo.append(c)
    return out


def sccs(nodes, succ):
    """Tarjan's strongly connected components, restricted to `nodes`."""
    index, low, stack, on, out, i = {}, {}, [], set(), [], [0]

    def visit(v):
        work = [(v, iter(sorted(succ[v] & nodes)))]
        index[v] = low[v] = i[0]
        i[0] += 1
        stack.append(v)
        on.add(v)
        while work:
            x, it = work[-1]
            w = next(it, None)
            if w is None:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[x])
                if low[x] == index[x]:
                    comp = set()
                    while True:
                        y = stack.pop()
                        on.discard(y)
                        comp.add(y)
                        if y == x:
                            break
                    out.append(comp)
            elif w not in index:
                index[w] = low[w] = i[0]
                i[0] += 1
                stack.append(w)
                on.add(w)
                work.append((w, iter(sorted(succ[w] & nodes))))
            elif w in on:
                low[x] = min(low[x], index[w])
    for v in sorted(nodes):
        if v not in index:
            visit(v)
    return out


# --- analysis ----------------------------------------------------------------------------------------

def universal(g: Graph, rest, reachable, fraction):
    """Branches carried by at least `fraction` of the reachable leaves (and by 3 or more), and every
    root-level branch. For each: does every path out of its target reach `rest` first?"""
    full = successors(g.edges())
    n = len(reachable)
    found = []
    for (key, bj), leaves in g.carriers.items():
        held = leaves & reachable
        if len(held) >= 3 and len(held) >= fraction * n:
            found.append({"key": key, "branch": json.loads(bj), "carriers": len(held), "root": False})
    for src, key, b in g.branches:
        if src == ROOT:
            found.append({"key": key, "branch": b, "carriers": n, "root": True})
    found = [u for u in found if u["branch"].get("to") in g.flat.raw]   # no target: no edge
    for u in found:
        t = u["branch"].get("to")
        u["target"] = t
        u["returns_to_rest"] = t == rest or (full[t] - {t}) <= {rest}
    return found


def analyse(spec, rest=None, fraction=0.75, depth=3, candidates=None):
    flat = Flat(spec)
    g = Graph(flat)
    rest = rest or flat.initial
    if rest not in flat.raw:
        raise NestError(f"the rest state {rest} is not a state of the flat root")
    full = successors(g.edges())
    from_rest = reach(full, rest)
    from_init = reach(full, flat.initial)
    startup = sorted((from_init - from_rest), key=flat.order.get)
    unreachable = sorted(set(flat.leaves) - from_init - from_rest, key=flat.order.get)

    uni = universal(g, rest, from_rest, fraction)
    skip = {(u["key"], _k(u["branch"])) for u in uni if u["returns_to_rest"]}
    uni_ids = {(u["key"], _k(u["branch"])) for u in uni}
    entry_edges = g.edges(skip)
    succ = successors(entry_edges)
    idom = dominators(succ, rest)
    kids = children_of(idom, rest)
    exit_edges = g.edges(uni_ids)
    startup_edges = {(a, b) for a, b in g.edges() if a in startup}

    def region(d, level):
        members = subtree(kids, d)
        # collapse chains: while d has exactly one child, the child is part of the same region
        chain, x = [d], d
        while len(kids[x]) == 1:
            x = kids[x][0]
            chain.append(x)
        exits = sorted({b for a, b in exit_edges if a in members and b not in members},
                       key=lambda s: flat.order.get(s, -1))
        leaks = sorted({(a, b) for a, b in startup_edges if b in members and b != d})
        r = {"door": d, "chain": chain, "size": len(members),
             "members": sorted(members, key=flat.order.get), "exits": exits,
             "startup_leaks": [list(e) for e in leaks], "regions": []}
        if level < depth and len(members) > len(chain):
            r["regions"] = [region(c, level + 1) for c in sorted(kids[x], key=lambda c: -len(subtree(kids, c)))]
        return r

    top = [region(c, 1) for c in sorted(kids[rest], key=lambda c: (-len(subtree(kids, c)), flat.order[c]))]

    # cycles: components without the rest state, and whether each has a member dominating the others
    def dominates(a, b):
        while b != rest and b != a:
            b = idom[b]
        return b == a
    comps = [c for c in sccs(from_rest - {rest}, succ) if len(c) > 1 or any((x, x) in entry_edges for x in c)]
    cycles = []
    for c in sorted(comps, key=len, reverse=True):
        head = next((h for h in sorted(c, key=flat.order.get) if all(dominates(h, m) for m in c)), None)
        cycles.append({"size": len(c), "header": head, "irreducible": head is None,
                       "members": sorted(c, key=flat.order.get)})
    # the cycle among the top regions
    owner = {}
    for r in top:
        for m in r["members"]:
            owner[m] = r["door"]
    q = defaultdict(set)
    for a, b in exit_edges:
        if a in owner and b in owner and owner[a] != owner[b]:
            q[owner[a]].add(owner[b])
    core = [sorted(c, key=flat.order.get) for c in sccs(set(owner.values()), q) if len(c) > 1]

    crossings = crossing_report(g, from_rest, uni_ids)
    cands = candidate_report(spec, flat, g, top, kids, skip, startup, from_rest | from_init, candidates or {})
    return {"component": spec.get("component"), "states": len(flat.leaves), "edges": len(g.edges()),
            "rest": rest, "startup": startup, "unreachable": unreachable,
            "universal": uni, "regions": top, "cycles": cycles, "region_core": core,
            "crossings": crossings, "candidates": cands}


def crossing_report(g: Graph, reachable, uni_ids, limit=12):
    """Pairs of carrier sets that cross, and whether shadowing resolves the crossing: X1 needs the two
    placements to nest, so one of them must widen to the union (S ⊆ N ⊆ S ∪ O, with O syntactic)."""
    flat = g.flat
    sets = [(cid, frozenset(ls & reachable)) for cid, ls in g.carriers.items()
            if cid not in uni_ids and len(ls & reachable) >= 2]

    def shadows(n, key):
        return any("if" not in b for b in flat.lists[n].get(key, []))

    def widen(cid, s, other):
        """Can branch cid be placed on s | other, the leaves of `other` not in s shadowing it?"""
        key = cid[0]
        return key != ("after",) and all(shadows(n, key) for n in other - s)
    out = []
    for i, (c1, s1) in enumerate(sets):
        for c2, s2 in sets[i + 1:]:
            if _crosses(s1, s2):
                # X1: the two placements must nest, so one of them widens to the union
                how = ("a" if widen(c1, s1, s2) else "b" if widen(c2, s2, s1) else None)
                out.append({"a": {"key": c1[0], "branch": json.loads(c1[1]), "leaves": sorted(s1, key=flat.order.get)},
                            "b": {"key": c2[0], "branch": json.loads(c2[1]), "leaves": sorted(s2, key=flat.order.get)},
                            "widen": how, "weight": (len(s1) - 1) + (len(s2) - 1)})
    out.sort(key=lambda c: -c["weight"])
    return {"count": len(out), "shown": out[:limit]}


# --- candidates and their costs -----------------------------------------------------------------------

def _groups_of(out_spec, leaves):
    """For a nested spec: group -> (member leaves, initial leaf, depth)."""
    res = {}

    def walk(name, s, depth):
        kids = s.get("states") or {}
        if not kids:
            return {name}, name
        ms, inits = set(), {}
        for c, cs in kids.items():
            m, i = walk(c, cs or {}, depth + 1)
            ms |= m
            inits[c] = i
        init = inits[s.get("initial") or next(iter(kids))]
        if name is not None:
            res[name] = (ms, init, depth)
        return ms, init
    walk(None, out_spec.get("root") or {}, 0)
    return res


def costs(spec_out, g: Graph, skip, startup, live):
    """The cost vector of a nested spec. A group's entry leaks are counted for its best initial leaf
    (the member most entered from outside), which a hierarchy is free to choose. rcm nest may pick
    another when it counts unreachable states. Edges from unreachable states never run, so they
    don't count."""
    groups = _groups_of(spec_out, g.leaves)
    leak_edges = [(a, b) for a, b in g.leak_edges(skip) if a == ROOT or a in live]
    st = set(startup)
    leaks = startup_leaks = 0
    for ms, _, _ in groups.values():
        into = [(a, b) for a, b in leak_edges if b in ms and a not in ms]
        normal = Counter(b for a, b in into if a not in st)
        init = max(sorted(ms), key=lambda m: normal[m])
        leaks += sum(1 for a, b in into if b != init and a not in st)
        startup_leaks += sum(1 for a, b in into if b != init and a in st)
    return {"placements": count_branches(spec_out), "entry_leaks": leaks, "startup_leaks": startup_leaks,
            "depth": max((d for _, _, d in groups.values()), default=0), "groups": len(groups)}


def dominator_groups(top, kids, flat):
    """Every dominator region of 2 or more states, with chains collapsed; it never contains the flat
    initial state, which lift requires to stay at the top."""
    out = {}

    def walk(r):
        ms = frozenset(r["members"])
        if 2 <= len(ms) < len(flat.leaves) and flat.initial not in ms:
            out[f"D_{r['door']}"] = ms
        for c in r["regions"]:
            walk(c)
    for r in top:
        walk(r)
    return out


def candidate_report(spec, flat, g, top, kids, skip, startup, live, given):
    cands = {"flat": {}}
    try:
        _, rec, _, _ = nest(spec)
        cands["rcm nest"] = {gname: frozenset(r["members"]) for gname, r in rec.items()}
    except NestError:
        pass
    cands["dominators"] = dominator_groups(top, kids, flat)
    for name, groups in given.items():
        cands[name] = {k: frozenset(v) for k, v in groups.items()}
    rows = []
    for name, groups in cands.items():
        row = {"name": name, "groups": {k: sorted(v, key=flat.order.get) for k, v in groups.items()}}
        try:
            if groups:
                bad = [(a, b) for a in groups for b in groups if a < b and _crosses(groups[a], groups[b])]
                if bad:
                    raise NestError(f"groups {bad[0][0]} and {bad[0][1]} cross")
                out, _ = lift(flat, groups)
            else:
                out = spec
            row["cost"] = costs(out, g, skip, startup, live)
        except NestError as e:
            row["error"] = str(e)
        rows.append(row)
    keys = ("placements", "entry_leaks", "startup_leaks", "depth", "groups")
    ok = [r for r in rows if "cost" in r]
    for r in ok:
        v = [r["cost"][k] for k in keys]
        r["pareto"] = not any(all(x <= y for x, y in zip([o["cost"][k] for k in keys], v))
                              and [o["cost"][k] for k in keys] != v for o in ok)
    return rows


# --- report --------------------------------------------------------------------------------------------

def _b(key, b):
    ev = key[1] if key[0] == "on" else key[0]
    guard = " [if ...]" if "if" in b else ""
    return f"{ev}{guard} -> {b.get('to', '(internal)')}"


def report(r, depth_shown=3):
    L = [f"{r['component']}: {r['states']} states, {r['edges']} edges; rest state {r['rest']}"]
    if r["startup"]:
        L.append(f"  start-up states (before rest): {', '.join(r['startup'])}")
    if r["unreachable"]:
        L.append(f"  unreachable: {', '.join(r['unreachable'])}")
    L.append("")
    L.append("Universal branches (step 0)")
    if not r["universal"]:
        L.append("  none")
    for u in r["universal"]:
        where = "on the root" if u["root"] else f"carried by {u['carriers']} leaves"
        verdict = "left out of the entry analysis (returns to rest)" if u["returns_to_rest"] \
            else "kept in the entry analysis (its target leads elsewhere)"
        L.append(f"  {_b(u['key'], u['branch'])}: {where}; {verdict}")
    L.append("")
    L.append(f"Entry structure: dominator regions below {r['rest']} (chains collapsed)")

    def show(reg, ind):
        chain = " > ".join(reg["chain"])
        ex = ", ".join(reg["exits"]) or "none"
        tail = f"; start-up leaks {len(reg['startup_leaks'])}" if reg["startup_leaks"] else ""
        L.append(f"{ind}{chain}: {reg['size']} state{'s' if reg['size'] != 1 else ''}; exits {ex}{tail}")
        for c in reg["regions"]:
            show(c, ind + "    ")
    for reg in r["regions"]:
        show(reg, "  ")
    L.append("")
    L.append("Cycles (without the rest state)")
    if not r["cycles"]:
        L.append("  none")
    for c in r["cycles"][:8]:
        kind = f"header {c['header']}" if c["header"] else "irreducible: no member dominates the others"
        L.append(f"  {c['size']} states ({kind}): {', '.join(c['members'][:8])}{' ...' if c['size'] > 8 else ''}")
    if len(r["cycles"]) > 8:
        L.append(f"  ... and {len(r['cycles']) - 8} more")
    for core in r["region_core"]:
        L.append(f"  regions that reach each other: {', '.join(core)}")
    L.append("")
    cr = r["crossings"]
    L.append(f"Exit structure: {cr['count']} pair{'s' if cr['count'] != 1 else ''} of carrier sets cross")
    for c in cr["shown"]:
        res = (f"both once: widen {c['widen']} to the union, the other leaves shadow it" if c["widen"]
               else "choose one, or Parallel")
        L.append(f"  {_b(c['a']['key'], c['a']['branch'])} on {{{', '.join(c['a']['leaves'])}}}")
        L.append(f"    x {_b(c['b']['key'], c['b']['branch'])} on {{{', '.join(c['b']['leaves'])}}}: {res}")
    L.append("")
    L.append("Candidates (placements, entry leaks, start-up leaks, depth, groups); * = Pareto")
    for row in r["candidates"]:
        if "error" in row:
            L.append(f"    {row['name']}: not buildable: {row['error']}")
            continue
        c = row["cost"]
        star = "*" if row["pareto"] else " "
        L.append(f"  {star} {row['name']}: {c['placements']}, {c['entry_leaks']}, {c['startup_leaks']}, "
                 f"{c['depth']}, {c['groups']}")
        for gname, ms in row["groups"].items():
            L.append(f"        --group {gname}={','.join(ms)}")
    L.append("")
    L.append("Placements are counted as rcm nest lifts them (L1-L4), without shadowing, so they are an upper bound.")
    L.append("Not computed: timer costs (rcm classify), shared views (C2), robustness to new edges.")
    return L


def parse_candidate(text):
    groups = {}
    for part in text.split(";"):
        name, _, ms = part.partition("=")
        if name.strip():
            groups[name.strip()] = [m.strip() for m in ms.split(",") if m.strip()]
    return groups


def main(args):
    rest, fraction, depth, as_json, given, paths = None, 0.75, 3, False, {}, []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--rest":
            rest, i = args[i + 1], i + 2
        elif a == "--universal":
            fraction, i = float(args[i + 1]), i + 2
        elif a == "--depth":
            depth, i = int(args[i + 1]), i + 2
        elif a == "--candidate":
            given[f"candidate {len(given) + 1}"] = parse_candidate(args[i + 1])
            i += 2
        elif a == "--json":
            as_json, i = True, i + 1
        else:
            paths.append(a)
            i += 1
    if len(paths) != 1:
        print(__doc__)
        return 2
    spec = load_yaml(Path(paths[0]).read_text())
    try:
        r = analyse(spec, rest, fraction, depth, given)
    except NestError as e:
        print(f"cannot analyse: {e}")
        return 1
    if as_json:
        print(json.dumps(r, indent=1, default=list))
    else:
        print("\n".join(report(r)))
    return 0
