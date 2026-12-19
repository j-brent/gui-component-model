"""The difference between two versions of a model, as typed changes and as one union graph.

    from rcm.viz.diff import diff_graphs
    d = diff_graphs(old_graph, new_graph, old_facts, new_facts)

Both graphs are `python3 -m rcm graph` documents (rcm-graph/1). The facts are what the graph does
not hold: field types, expanded views and the source of native functions (see compare.collect).

The result has:

  changes   one record per change: {id, comp, kind, op, name, key, attrs, old, new, reach, verdict, text}
            kind  component, state, transition, event, port, command, port-event, field, function,
                  invariant, derived, prop, output, wire, view-node
            op    add, remove, change, rename, move, retarget, reorder, refine, flatten, split, extract,
                  retype (a part that had no type gets one, as in notation v0 -> v0.2: quiet)
            key   the key of the part in the union graph, as the viewer names it (s:Comp:State, ...)
            reach interface (seen by a parent, a view or an adapter), behaviour, view, structure
            verdict compatible or breaking, for interface changes
  union     an rcm-graph/1 document holding the parts of both versions: every part of the new
            version, plus each removed part, plus the old form ("was:" ids) of each changed transition
  status    union key -> add, remove, change or was (the old form of a changed transition)
  smap      per component: old state name -> its name in the union
  tmap      per component: old transition id -> its id in the union
  cmap      per component: old state -> the new states that cover it (the correspondence map)

How parts are matched across versions: by name first. Parts left over are paired as renames when
what surrounds them is the same (for a state: its transitions, children and parent; for an event: who
handles it and who raises it; for a function: its body). Transitions have no names: they are grouped by
source state, trigger and event, and paired inside a group by content, then by position.
"""
from __future__ import annotations

import copy
import json

REACH_ORDER = ("interface", "behaviour", "view", "structure", "evidence")
TRIG_FIXED = ("entry", "exit", "always", "timer")


# ---------------------------------------------------------------- small helpers

def _jac(a, b):
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else 0.0


def _pair_by_score(olds, news, score, least=0.5):
    """Greedy best-first pairing of leftovers: [(old, new)] with score >= least."""
    cand = sorted(((score(o, n), i, j, o, n) for i, o in enumerate(olds) for j, n in enumerate(news)),
                  key=lambda x: (-x[0], x[1], x[2]))
    used_o, used_n, out = set(), set(), []
    for s, i, j, o, n in cand:
        if s < least or i in used_o or j in used_n:
            continue
        used_o.add(i)
        used_n.add(j)
        out.append((o, n))
    return out


def _words(xs):
    xs = list(xs)
    if len(xs) <= 1:
        return "".join(xs)
    return ", ".join(xs[:-1]) + " and " + xs[-1]


def _tdesc(t):
    """A transition as one line: Source on Event [guard] / actions -> Target."""
    trig = t["trigger"]
    ev = {"entry": "entry", "exit": "exit", "always": "always"}.get(trig) or t.get("label") or t.get("event") or ""
    s = f"{t['source']} {ev}"
    if t.get("guard"):
        s += f" [{t['guard']}]"
    if t.get("actions"):
        s += " / " + ", ".join(a["text"] for a in t["actions"])
    if t.get("target"):
        s += f" → {t['target']}"
    return s


class _Recs:
    def __init__(self):
        self.items = []
        self.status = {}

    def add(self, comp, kind, op, name, key, text, reach, attrs=(), old=None, new=None, verdict=None, extra=None):
        r = {"id": len(self.items), "comp": comp, "kind": kind, "op": op, "name": name, "key": key,
             "attrs": list(attrs), "old": old, "new": new, "reach": reach, "verdict": verdict, "text": text}
        if extra:
            r.update(extra)
        self.items.append(r)
        return r

    def mark(self, key, st):
        """add / remove beat change; was is kept apart."""
        if key is None:
            return
        cur = self.status.get(key)
        if cur in ("add", "remove", "was"):
            return
        self.status[key] = st


# ---------------------------------------------------------------- states

def _state_sig(c, name, smap=None):
    m = (lambda x: smap.get(x, x)) if smap else (lambda x: x)
    st = {s["name"]: s for s in c["states"]}[name]
    sig = {f"kind:{st['kind']}", f"par:{m(st['parent'])}"}
    sig |= {f"kid:{m(k)}" for k in st["children"]}
    for t in c["transitions"]:
        ev = None if t["trigger"] == "timer" else t["event"]      # a timer is the same timer at any length
        if t["source"] == name:
            sig.add(f"out:{t['trigger']}:{ev}:{m(t['target']) if t['target'] else '-'}")
        if t["target"] == name and t["source"] != name:
            sig.add(f"in:{m(t['source'])}:{ev}")
    return sig


def match_states(ca, cb):
    """old name -> new name for the states of one component in both versions, and the renames."""
    na = [s["name"] for s in ca["states"]]
    nb = {s["name"] for s in cb["states"]}
    smap = {n: n for n in na if n in nb}
    ua = [n for n in na if n not in nb]
    ub = [s["name"] for s in cb["states"] if s["name"] not in smap.values()]
    renames = []
    if ua and ub:
        for o, n in _pair_by_score(ua, ub, lambda o, n: _jac(_state_sig(ca, o, smap), _state_sig(cb, n)), 0.5):
            smap[o] = n
            renames.append((o, n))
    return smap, renames


# ---------------------------------------------------------------- the diff

def diff_graphs(A, B, fa=None, fb=None):
    fa, fb = fa or {}, fb or {}
    R = _Recs()
    CA, CB = A["components"], B["components"]
    union = {"format": "rcm-graph/1", "spec": B.get("spec"), "root": B["root"], "components": {}}
    smaps, tmaps, cmaps = {}, {}, {}

    order = list(CB) + [n for n in CA if n not in CB]
    for cn in order:
        ca, cb = CA.get(cn), CB.get(cn)
        if ca and cb:
            u, sm, tm, cm = _diff_component(cn, ca, cb, fa.get(cn, {}), fb.get(cn, {}), R)
        elif cb:
            u, sm, tm, cm = _whole(cn, cb, "add", R)
        else:
            u, sm, tm, cm = _whole(cn, ca, "remove", R)
        union["components"][cn] = u
        smaps[cn], tmaps[cn], cmaps[cn] = sm, tm, cm

    # extract / inline: a new component whose states were removed from another one
    for cn in CB:
        if cn in CA:
            continue
        names = {s["name"] for s in CB[cn]["states"]} - {CB[cn]["root"]}
        for pn in CA:
            gone = {r["name"] for r in R.items if r["comp"] == pn and r["kind"] == "state" and r["op"] == "remove"}
            if names and len(names & gone) >= max(2, len(names) // 2):
                R.add(pn, "component", "extract", cn, f"c:{cn}",
                      f"Component {cn} was extracted from {pn}: it takes over {_words(sorted(names & gone))}.", "structure")

    # a component that changed inside is marked changed; so is its view when a view node changed
    for r in R.items:
        if r["comp"] in union["components"]:
            R.mark(f"c:{r['comp']}", "change")

    counts = {}
    for r in R.items:
        counts[r["op"]] = counts.get(r["op"], 0) + 1
    breaking = [r["id"] for r in R.items if r["verdict"] == "breaking"]
    return {"format": "rcm-diff/1", "changes": R.items, "status": R.status, "union": union,
            "smap": smaps, "tmap": tmaps, "cmap": cmaps,
            "summary": {"changes": len(R.items), "ops": counts,
                        "verdict": "breaking" if breaking else "compatible", "breaking": breaking}}


def _whole(cn, c, op, R):
    """A component that exists in one version only: every part is added or removed."""
    u = copy.deepcopy(c)
    word = "added" if op == "add" else "removed"
    R.add(cn, "component", op, cn, f"c:{cn}", f"Component {cn} {word}.", "interface",
          verdict="compatible" if op == "add" else "breaking")
    R.mark(f"c:{cn}", op)
    for s in c["states"]:
        R.mark(f"s:{cn}:{s['name']}", op)
    tm = {}
    for t in c["transitions"]:
        R.mark(f"t:{cn}:{t['id']}", op)
        tm[t["id"]] = t["id"]
    for e in c["events"]:
        R.mark(f"e:{cn}:{e['name']}", op)
    for f in c["data"]:
        R.mark(f"f:{cn}:{f['name']}", op)
    for f in c["functions"]:
        R.mark(f"fn:{cn}:{f['name']}", op)
    for p in c["ports"]:
        R.mark(f"p:{p['name']}", "change")
    if any(e["kind"] == "view" for e in c["events"]):
        R.mark(f"v:{cn}", op)
    sm = {s["name"]: s["name"] for s in c["states"]} if op == "remove" else {}
    cm = {s["name"]: [] for s in c["states"]} if op == "remove" else {}
    for s in u["states"]:
        s["diff"] = op
    for t in u["transitions"]:
        t["diff"] = op
    return u, sm, tm, cm


def _diff_component(cn, ca, cb, fa, fb, R):
    sa = {s["name"]: s for s in ca["states"]}
    sb = {s["name"]: s for s in cb["states"]}
    smap, renames = match_states(ca, cb)
    m = lambda x: smap.get(x, x) if x else x
    inv = {v: k for k, v in smap.items()}
    u = copy.deepcopy(cb)

    # ------------------------------------------------ interface: props, outputs, view events, ports
    if ca.get("props") and not ca.get("props_type") and cb.get("props_type"):
        R.add(cn, "prop", "retype", "props", f"c:{cn}", f"{cn}'s props are typed now: {cb.get('props_type')}.", "structure",
              old=ca.get("props"), new=cb.get("props_type"))
    elif (ca.get("props_type"), ca.get("props")) != (cb.get("props_type"), cb.get("props")):
        R.add(cn, "prop", "change", "props", f"c:{cn}",
              f"{cn}'s props changed: {ca.get('props_type') or ca.get('props')} → {cb.get('props_type') or cb.get('props')}.",
              "interface", old=ca.get("props_type") or ca.get("props"), new=cb.get("props_type") or cb.get("props"),
              verdict="breaking")
    _named(cn, "output", ca["outputs"], cb["outputs"], lambda o: f"c:{cn}", R, u, "outputs", ("type",),
           verdict={"add": "compatible", "remove": "breaking", "change": "breaking"}, reach="interface",
           what="output")

    # events: matched by name; leftovers renamed when they are handled and raised in the same places
    def ev_sites(c, name, mm):
        h = {(mm(t["source"]), t["trigger"]) for t in c["transitions"] if t["event"] == name}
        r = {mm(t["source"]) for t in c["transitions"] if name in t["raises"]}
        return h, r
    ea = {e["name"]: e for e in ca["events"]}
    eb = {e["name"]: e for e in cb["events"]}
    emap = {n: n for n in ea if n in eb}
    ua = [n for n in ea if n not in eb]
    ub = [n for n in eb if n not in ea]
    ident = lambda x: x
    for o, n in _pair_by_score(ua, ub, lambda o, n: 1.0 if (ea[o]["kind"] == eb[n]["kind"] and ea[o].get("type") == eb[n].get("type")
                                                              and ev_sites(ca, o, m) == ev_sites(cb, n, ident)
                                                              and any(ev_sites(ca, o, m))) else 0.0, 1.0):
        emap[o] = n
    splits = {}
    for o in ua:
        if o in emap or ea[o]["kind"] not in ("internal",):
            continue
        _, ro = ev_sites(ca, o, m)
        parts = [n for n in ub if n not in emap.values() and eb[n]["kind"] == ea[o]["kind"]
                 and ev_sites(cb, n, ident)[1] and ev_sites(cb, n, ident)[1] <= ro]
        if len(parts) > 1 and set().union(*(ev_sites(cb, n, ident)[1] for n in parts)) == ro:
            splits[o] = parts
    for o, e in ea.items():
        if e["kind"] == "port":
            continue                                   # port events are reported with their port
        key_old = f"e:{cn}:{o}"
        if o in emap:
            n = emap[o]
            if o != n:
                R.add(cn, "event", "rename", n, f"e:{cn}:{n}", f"Event {o} renamed to {n}.",
                      "interface" if e["kind"] == "view" else "structure", old=o, new=n,
                      verdict="breaking" if e["kind"] == "view" else None)
                R.mark(f"e:{cn}:{n}", "change")
            if e.get("type") is None and eb[n].get("type"):
                R.add(cn, "event", "retype", n, f"e:{cn}:{n}", f"Event {n} is typed now: {eb[n].get('type')}.", "structure",
                      ["type"], None, eb[n].get("type"))
            elif e.get("type") != eb[n].get("type"):
                R.add(cn, "event", "change", n, f"e:{cn}:{n}", f"Event {n}: payload {e.get('type')} → {eb[n].get('type')}.",
                      "interface" if e["kind"] == "view" else "behaviour", ["type"], e.get("type"), eb[n].get("type"),
                      verdict="breaking" if e["kind"] == "view" else None)
                R.mark(f"e:{cn}:{n}", "change")
        else:
            if o in splits:
                R.add(cn, "event", "split", o, key_old, f"Event {o} split into {_words(splits[o])}.", "structure",
                      old=o, new=splits[o])
            else:
                R.add(cn, "event", "remove", o, key_old, f"{_evword(e)} {o} removed.",
                      "interface" if e["kind"] == "view" else "structure",
                      verdict="breaking" if e["kind"] == "view" else None)
            R.mark(key_old, "remove")
            u["events"].append({**e, "diff": "remove"})
    for n, e in eb.items():
        if e["kind"] == "port" or n in emap.values():
            continue
        src = next((o for o, p in splits.items() if n in p), None)
        R.add(cn, "event", "add", n, f"e:{cn}:{n}", f"{_evword(e)} {n} added" + (f" (from the split of {src})." if src else "."),
              "interface" if e["kind"] == "view" else "structure",
              verdict="compatible" if e["kind"] == "view" else None)
        R.mark(f"e:{cn}:{n}", "add")
    em = lambda x: emap.get(x, x) if x else x

    # ports: each command and event
    pa = {p["name"]: p for p in ca["ports"]}
    pb = {p["name"]: p for p in cb["ports"]}
    for pn in list(pb) + [x for x in pa if x not in pb]:
        p0, p1 = pa.get(pn), pb.get(pn)
        key = f"p:{pn}"
        if not p0 or not p1:
            op = "add" if p1 else "remove"
            R.add(cn, "port", op, pn, key, f"Port {pn} {'added: every platform needs an adapter for it' if p1 else 'no longer used by ' + cn}.",
                  "interface", verdict="breaking" if p1 else "compatible")
            R.mark(key, "change")
            if not p1:
                u["ports"].append({**p0, "diff": "remove"})
            continue
        for part, label in (("commands", "command"), ("events", "port-event")):
            xa = {x["name"]: x for x in p0[part]}
            xb = {x["name"]: x for x in p1[part]}
            uport = next(p for p in u["ports"] if p["name"] == pn)
            for x in list(xb) + [y for y in xa if y not in xb]:
                w = "command" if part == "commands" else "event"
                if x not in xa:
                    R.add(cn, label, "add", f"{pn}.{x}", key, f"Port {pn}: {w} {x} added (adapters need it).", "interface",
                          new=xb[x].get("type"), verdict="breaking" if part == "commands" else "compatible")
                    R.mark(key, "change")
                elif x not in xb:
                    R.add(cn, label, "remove", f"{pn}.{x}", key, f"Port {pn}: {w} {x} removed.", "interface",
                          old=xa[x].get("type"), verdict="compatible" if part == "commands" else "compatible")
                    R.mark(key, "change")
                    uport[part].append({**xa[x], "diff": "remove"})
                    if part == "events":
                        R.mark(f"e:{cn}:{pn}.{x}", "remove")
                        u["events"].append({"name": f"{pn}.{x}", "kind": "port", "port": pn, "type": xa[x].get("type"), "diff": "remove"})
                elif xa[x].get("type") is None and xb[x].get("type"):
                    R.add(cn, label, "retype", f"{pn}.{x}", key, f"Port {pn}: {w} {x} is typed now: {xb[x].get('type')}.",
                          "structure", ["type"], None, xb[x].get("type"))
                elif xa[x].get("type") != xb[x].get("type"):
                    R.add(cn, label, "change", f"{pn}.{x}", key, f"Port {pn}: {w} {x} type {xa[x].get('type')} → {xb[x].get('type')}.",
                          "interface", ["type"], xa[x].get("type"), xb[x].get("type"), verdict="breaking")
                    R.mark(key, "change")
            if part == "events":
                for x in xb:
                    if x not in xa:
                        R.mark(f"e:{cn}:{pn}.{x}", "add")

    # ------------------------------------------------ data
    ta, tb = fa.get("fields", {}), fb.get("fields", {})
    da = {f["name"]: f for f in ca["data"]}
    db = {f["name"]: f for f in cb["data"]}
    users = lambda c, f: {x["name"] for x in c["functions"] if f in x["reads"] or f in x["writes"]}
    fmap = {n: n for n in da if n in db}
    lo = [n for n in da if n not in db]
    ln = [n for n in db if n not in da]
    for o, n in _pair_by_score(lo, ln, lambda o, n: 1.0 if (ta.get(o) == tb.get(n) and da[o].get("init") == db[n].get("init")
                                                             and users(ca, o) == users(cb, n) and users(ca, o)) else 0.0, 1.0):
        fmap[o] = n
    for o, f in da.items():
        if o in fmap:
            n = fmap[o]
            key = f"f:{cn}:{n}"
            if o != n:
                R.add(cn, "field", "rename", n, key, f"Field {o} renamed to {n}.", "interface", old=o, new=n,
                      verdict="breaking")
                R.mark(key, "change")
            attrs = [a for a, x, y in (("type", ta.get(o), tb.get(n)), ("init", f.get("init"), db[n].get("init"))) if x != y]
            if attrs == ["type"] and ta.get(o) is None:
                R.add(cn, "field", "retype", n, key, f"Field {n} is typed now: {tb.get(n)}.", "structure", ["type"], None, tb.get(n))
            elif attrs:
                bits = []
                if "type" in attrs:
                    bits.append(f"type {ta.get(o)} → {tb.get(n)}")
                if "init" in attrs:
                    bits.append(f"initial value {json.dumps(f.get('init'))} → {json.dumps(db[n].get('init'))}")
                R.add(cn, "field", "change", n, key, f"Field {n}: {'; '.join(bits)}.",
                      "interface" if "type" in attrs else "behaviour", attrs,
                      {"type": ta.get(o), "init": f.get("init")}, {"type": tb.get(n), "init": db[n].get("init")},
                      verdict="breaking" if "type" in attrs else None)
                R.mark(key, "change")
        else:
            R.add(cn, "field", "remove", o, f"f:{cn}:{o}", f"Field {o} removed: a view that reads /data/{o} breaks.",
                  "interface", old={"type": ta.get(o), "init": f.get("init")}, verdict="breaking")
            R.mark(f"f:{cn}:{o}", "remove")
            u["data"].append({**f, "diff": "remove"})
    for n, f in db.items():
        if n not in fmap.values():
            R.add(cn, "field", "add", n, f"f:{cn}:{n}", f"Field {n} added ({tb.get(n) or 'untyped'}, starts as {json.dumps(f.get('init'))}).",
                  "interface", new={"type": tb.get(n), "init": f.get("init")}, verdict="compatible")
            R.mark(f"f:{cn}:{n}", "add")

    # ------------------------------------------------ functions
    xa = {f["name"]: f for f in ca["functions"]}
    xb = {f["name"]: f for f in cb["functions"]}
    na, nb = fa.get("native", {}), fb.get("native", {})
    fnmap = {n: n for n in xa if n in xb}
    body = lambda f: (f["kind"], f.get("cel") or f.get("contract"))
    lo = [n for n in xa if n not in xb]
    ln = [n for n in xb if n not in xa]
    for o, n in _pair_by_score(lo, ln, lambda o, n: 1.0 if body(xa[o]) == body(xb[n]) else 0.0, 1.0):
        fnmap[o] = n
    for o, f in xa.items():
        if o not in fnmap:
            R.add(cn, "function", "remove", o, f"fn:{cn}:{o}", f"{(f.get('kind') or '').capitalize() or 'A'} function {o} removed.".replace("A function", "Function"), "behaviour",
                  old=f.get("contract"))
            R.mark(f"fn:{cn}:{o}", "remove")
            u["functions"].append({**f, "diff": "remove"})
            continue
        n = fnmap[o]
        g = xb[n]
        key = f"fn:{cn}:{n}"
        if o != n:
            R.add(cn, "function", "rename", n, key, f"Function {o} renamed to {n}.", "structure", old=o, new=n)
            R.mark(key, "change")
        if f.get("kind") is None and g.get("kind"):
            R.add(cn, "function", "retype", n, key, f"Function {n} is typed now: a {g['kind']}"
                  + (" with a CEL body." if g.get("cel") else ", written natively."), "structure", ["kind"],
                  {"contract": f.get("contract")}, {"contract": g.get("contract"), "cel": g.get("cel")})
            continue
        attrs = [a for a in ("kind", "in", "out", "contract", "cel") if f.get(a) != g.get(a)]
        if not f.get("cel") and not g.get("cel") and na.get(o) != nb.get(n) and (na.get(o) or nb.get(n)):
            attrs.append("native")
        elif bool(f.get("cel")) != bool(g.get("cel")):
            attrs.append("body kind")
        if attrs:
            native = not g.get("cel")
            what = {"cel": "CEL body", "contract": "contract", "in": "inputs", "out": "output type", "kind": "kind",
                    "native": "native body", "body kind": "body (now " + ("CEL" if g.get("cel") else "native") + ")"}
            R.add(cn, "function", "change", n, key,
                  f"Function {n}: {_words([what[a] for a in attrs])} changed" + (" (native: rewrite on every target)." if native and attrs != ["contract"] else "."),
                  "behaviour" if set(attrs) - {"contract"} else "structure", attrs,
                  {"contract": f.get("contract"), "cel": f.get("cel"), "native": na.get(o)},
                  {"contract": g.get("contract"), "cel": g.get("cel"), "native": nb.get(n)},
                  extra={"native_work": bool(native and set(attrs) - {"contract"})})
            R.mark(key, "change")
    for n, g in xb.items():
        if n not in fnmap.values():
            R.add(cn, "function", "add", n, f"fn:{cn}:{n}",
                  f"{(g.get('kind') or 'function').capitalize()}{' function' if g.get('kind') else ''} {n} added" + ("" if g.get("cel") else " (native: write it on every target)") + ".",
                  "behaviour", new=g.get("contract"), extra={"native_work": not g.get("cel")})
            R.mark(f"fn:{cn}:{n}", "add")

    # ------------------------------------------------ invariants, derived, wires
    _named(cn, "invariant", ca["invariants"], cb["invariants"], lambda i: f"c:{cn}", R, u, "invariants", ("text",),
           reach="behaviour", what="invariant")
    dA = [{"name": k, "fn": v} for k, v in (ca.get("derived") or {}).items()]
    dB = [{"name": k, "fn": v} for k, v in (cb.get("derived") or {}).items()]
    _named(cn, "derived", dA, dB, lambda i: f"v:{cn}", R, None, None, ("fn",),
           verdict={"add": "compatible", "remove": "breaking", "change": None}, reach="interface", what="derived value")
    wA = [{**w, "name": w["state"]} for w in ca["wires"]]
    wB = [{**w, "name": w["state"]} for w in cb["wires"]]
    _named(cn, "wire", wA, wB, lambda w: f"s:{cn}:{w['state']}", R, None, None, ("component", "replicate", "over", "props_fn"),
           reach="structure", what="nested component in", namefn=lambda w: m(w["name"]))

    # ------------------------------------------------ states
    cmap = {}
    for o, n in renames:
        R.add(cn, "state", "rename", n, f"s:{cn}:{n}", f"State {o} renamed to {n}.", "structure", old=o, new=n)
        R.mark(f"s:{cn}:{n}", "change")
    for o, s in sa.items():
        if o not in smap:
            R.add(cn, "state", "remove", o, f"s:{cn}:{o}", f"State {o} removed (it was in {m(s['parent'])}).", "behaviour",
                  extra={"parent": m(s["parent"])})
            R.mark(f"s:{cn}:{o}", "remove")
            cmap[o] = []
            continue
        n = smap[o]
        t = sb[n]
        key = f"s:{cn}:{n}"
        cmap[o] = [n]
        if m(s["parent"]) != t["parent"]:
            R.add(cn, "state", "move", n, key, f"State {n} moved from {m(s['parent'])} into {t['parent']}.", "behaviour",
                  ["parent"], m(s["parent"]), t["parent"])
            R.mark(key, "change")
        if s["kind"] != t["kind"]:
            kids = [k for k in t["children"] if k not in inv]
            if s["kind"] == "atomic":
                cmap[o] = [n] + kids
                R.add(cn, "state", "refine", n, key, f"State {n} now holds {_words(t['children'])} (it was atomic).", "behaviour",
                      ["kind"], s["kind"], t["kind"], extra={"children": t["children"]})
            elif t["kind"] == "atomic":
                R.add(cn, "state", "flatten", n, key, f"State {n} is atomic now (it held {_words(s['children'])}).", "behaviour",
                      ["kind"], s["kind"], t["kind"])
            else:
                kw = {"xor": "exclusive", "and": "parallel"}
                R.add(cn, "state", "change", n, key, f"State {n}: {kw[s['kind']]} → {kw[t['kind']]}.", "behaviour",
                      ["kind"], s["kind"], t["kind"])
            R.mark(key, "change")
        for a, word in (("initial", "starts in"), ("history", "history")):
            if m(s.get(a)) != t.get(a) and not (s["kind"] == "atomic" and a == "initial"):
                R.add(cn, "state", "change", n, key, f"State {n} {word}: {m(s.get(a)) or 'none'} → {t.get(a) or 'none'}.", "behaviour",
                      [a], s.get(a), t.get(a))
                R.mark(key, "change")
        for a in ("component", "replicate"):
            if s.get(a) != t.get(a):
                R.add(cn, "state", "change", n, key, f"State {n}: {a} {json.dumps(s.get(a))} → {json.dumps(t.get(a))}.", "structure",
                      [a], s.get(a), t.get(a))
                R.mark(key, "change")
    for n, t in sb.items():
        if n not in inv:
            R.add(cn, "state", "add", n, f"s:{cn}:{n}", f"State {n} added in {t['parent']}.", "behaviour",
                  extra={"parent": t["parent"]})
            R.mark(f"s:{cn}:{n}", "add")

    # the view contract: one flag per state under /state
    vtext = json.dumps(fa.get("views", {})) + json.dumps(fb.get("views", {}))
    gone = [o for o in sa if o not in smap] + [o for o, n in renames]
    new = [n for n in sb if n not in inv] + [n for o, n in renames]
    if new:
        R.add(cn, "contract", "add", "state flags", f"v:{cn}",
              f"The view contract gains {_words(['/state/' + n for n in new])}.", "interface", new=new, verdict="compatible")
    if gone:
        read = [o for o in gone if f'"/state/{o}"' in vtext]
        R.add(cn, "contract", "remove", "state flags", f"v:{cn}",
              f"The view contract loses {_words(['/state/' + o for o in gone])}" +
              (f"; the view reads {_words(['/state/' + o for o in read])}." if read else "; no view of this spec reads them."),
              "interface", old=gone, verdict="breaking" if read or not fa.get("views") else "compatible")

    # ------------------------------------------------ transitions
    def group(t, mapped):
        src = m(t["source"]) if mapped else t["source"]
        if t["trigger"] in ("entry", "exit", "always", "timer"):
            return (src, t["trigger"], None)
        return (src, t["trigger"], em(t["event"]) if mapped else t["event"])

    def sig(t, mapped):
        acts = tuple(a["text"] for a in t["actions"])
        if mapped:
            acts = tuple(_map_action(a, em, m) for a in t["actions"])
        return (t.get("guard"), acts, (m(t["target"]) if mapped else t["target"]), t.get("history"),
                t["label"] if t["trigger"] == "timer" else None)

    ga, gb = {}, {}
    for t in ca["transitions"]:
        ga.setdefault(group(t, True), []).append(t)
    for t in cb["transitions"]:
        gb.setdefault(group(t, False), []).append(t)
    tmap = {}
    ghosts = []
    for gk in list(gb) + [k for k in ga if k not in gb]:
        lo, ln = ga.get(gk, []), gb.get(gk, [])
        pairs, used_o, used_n = [], set(), set()
        for i, t in enumerate(lo):                     # same content
            for j, x in enumerate(ln):
                if j not in used_n and sig(t, True) == sig(x, False):
                    pairs.append((i, j))
                    used_o.add(i)
                    used_n.add(j)
                    break
        ro = [i for i in range(len(lo)) if i not in used_o]
        rn = [j for j in range(len(ln)) if j not in used_n]
        for i, j in zip(ro, rn):                       # same place, other content
            pairs.append((i, j))
            used_o.add(i)
            used_n.add(j)
        reordered = [j for i, j in sorted(pairs)] != sorted(j for i, j in pairs)
        for i, j in sorted(pairs):
            t, x = lo[i], ln[j]
            key = f"t:{cn}:{x['id']}"
            tmap[t["id"]] = x["id"]
            if sig(t, True) == sig(x, False):
                continue
            attrs = [a for a, p, q in (("guard", t.get("guard"), x.get("guard")),
                                        ("actions", tuple(_map_action(a, em, m) for a in t["actions"]), tuple(a["text"] for a in x["actions"])),
                                        ("target", m(t["target"]), x["target"]), ("history", t.get("history"), x.get("history")),
                                        ("timer", t["label"] if t["trigger"] == "timer" else None, x["label"] if x["trigger"] == "timer" else None))
                     if p != q]
            op = "retarget" if attrs == ["target"] else "change"
            if op == "retarget":
                text = f"{_tdesc_short(x)} now goes to {x['target']} (it went to {m(t['target'])})."
            else:
                bits = []
                if "guard" in attrs:
                    bits.append(f"guard {t.get('guard') or 'none'} → {x.get('guard') or 'none'}")
                if "actions" in attrs:
                    bits.append(f"actions {', '.join(a['text'] for a in t['actions']) or 'none'} → {', '.join(a['text'] for a in x['actions']) or 'none'}")
                if "target" in attrs:
                    bits.append(f"target {m(t['target']) or 'none'} → {x['target'] or 'none'}")
                if "history" in attrs:
                    bits.append("enters through history" if x.get("history") else "no longer enters through history")
                if "timer" in attrs:
                    bits.append(f"{t['label']} → {x['label']}")
                text = f"{_tdesc_short(x)}: {'; '.join(bits)}."
            gid = "was:" + t["id"]
            tmap[t["id"]] = gid
            R.add(cn, "transition", op, _tdesc_short(x), key, text, "behaviour", attrs, _tdesc(_mapped_t(t, m, em)), _tdesc(x),
                  extra={"was": f"t:{cn}:{gid}", "source": x["source"]})
            R.mark(key, "change")
            ghosts.append((t, gid))
        if reordered and len(pairs) > 1:
            x = ln[min(j for i, j in pairs)]
            R.add(cn, "transition", "reorder", _tdesc_short(x), f"t:{cn}:{x['id']}",
                  f"{x['source']} {x['label']}: its branches are tried in a new order.", "behaviour", ["order"],
                  extra={"source": x["source"]})
            for i, j in pairs:
                R.mark(f"t:{cn}:{ln[j]['id']}", "change")
        for i in range(len(lo)):
            if i not in used_o:
                t = lo[i]
                gid = "was:" + t["id"]
                tmap[t["id"]] = gid
                R.add(cn, "transition", "remove", _tdesc_short(_mapped_t(t, m, em)), f"t:{cn}:{gid}",
                      f"Transition {_tdesc(_mapped_t(t, m, em))} removed.", "behaviour", old=_tdesc(_mapped_t(t, m, em)),
                      extra={"source": m(t["source"])})
                ghosts.append((t, gid))
        for j in range(len(ln)):
            if j not in used_n:
                x = ln[j]
                R.add(cn, "transition", "add", _tdesc_short(x), f"t:{cn}:{x['id']}", f"Transition {_tdesc(x)} added.", "behaviour",
                      new=_tdesc(x), extra={"source": x["source"]})
                R.mark(f"t:{cn}:{x['id']}", "add")

    # ------------------------------------------------ views (expanded, node by node)
    va, vb = fa.get("views", {}), fb.get("views", {})
    for vn in list(vb) + [v for v in va if v not in vb]:
        a, b = va.get(vn), vb.get(vn)
        if a is None or b is None:
            R.add(cn, "view-node", "add" if b else "remove", vn, f"v:{cn}", f"View {vn} {'added' if b else 'removed'}.", "view")
            R.mark(f"v:{cn}", "change")
            continue
        for rec in diff_view(a, b):
            R.add(cn, "view-node", rec["op"], rec["id"], f"v:{cn}", rec["text"], "view", rec.get("attrs", ()),
                  rec.get("old"), rec.get("new"), extra={"view": vn})
            R.mark(f"v:{cn}", "change")

    # ------------------------------------------------ the union component
    sm_union = dict(smap)
    for o in sa:
        if o not in smap:
            sm_union[o] = o
    mu = lambda x: sm_union.get(x, x) if x else x
    ust = {s["name"]: s for s in u["states"]}
    for s in ca["states"]:
        if s["name"] in smap:
            continue
        ns = {**copy.deepcopy(s), "diff": "remove", "parent": mu(s["parent"]),
              "children": [mu(k) for k in s["children"]], "initial": mu(s.get("initial"))}
        ust[s["name"]] = ns
    for s in ca["states"]:                         # hang removed states under their parent, near their old place
        if s["name"] in smap or not s["parent"]:
            continue
        par = ust.get(mu(s["parent"]))
        if par is None or s["name"] in par["children"]:
            continue
        sibs = [x for x in sa[s["parent"]]["children"]]
        k = sibs.index(s["name"])
        after = next((mu(x) for x in reversed(sibs[:k]) if mu(x) in par["children"]), None)
        pos = par["children"].index(after) + 1 if after else 0
        par["children"].insert(pos, s["name"])
        if par["kind"] == "atomic":
            par["kind"] = "xor"
    for s in u["states"]:
        if f"s:{cn}:{s['name']}" in R.status:
            s["diff"] = R.status[f"s:{cn}:{s['name']}"]
    out, depth = [], {}

    def walk(name, d, parent):
        st = ust[name]
        st["depth"] = d
        out.append(st)
        for k in st["children"]:
            walk(k, d + 1, name)
    walk(u["root"], 0, None)
    root = ust[u["root"]]
    for st in out:                                  # the region a state lives in
        if root["kind"] == "and":
            x = st
            while x["parent"] and x["parent"] != root["name"]:
                x = ust[x["parent"]]
            st["region"] = x["name"] if x is not root else root["name"]
        else:
            st["region"] = root["name"]
    u["states"] = out
    for t in u["transitions"]:
        st = R.status.get(f"t:{cn}:{t['id']}")
        if st:
            t["diff"] = st
    was_keys = {r["was"] for r in R.items if r.get("was")}
    for t, gid in ghosts:
        g = _mapped_t(copy.deepcopy(t), mu, em)
        g["id"] = gid
        g["diff"] = "was" if f"t:{cn}:{gid}" in was_keys else "remove"
        g["region"] = ust[g["source"]]["region"] if g["source"] in ust else g.get("region")
        g["guard_states"] = [mu(x) for x in t["guard_states"]]
        R.mark(f"t:{cn}:{gid}", g["diff"])
        u["transitions"].append(g)
    known_fn = {f["name"] for f in u["functions"]}
    for t in u["transitions"]:                      # links of the old forms must resolve in the union
        t["functions"] = [f for f in t["functions"] if f in known_fn]
    known_f = {f["name"] for f in u["data"]}
    for t in u["transitions"]:
        t["reads"] = [f for f in t["reads"] if f in known_f]
        t["writes"] = [f for f in t["writes"] if f in known_f]
    known_e = {e["name"] for e in u["events"]}
    for t in u["transitions"]:
        if t["event"] and t["trigger"] in ("view", "port", "internal", "child") and t["event"] not in known_e:
            u["events"].append({"name": t["event"], "kind": t["trigger"], "diff": "remove"})
            known_e.add(t["event"])
    for e in u["events"]:
        st = R.status.get(f"e:{cn}:{e['name']}")
        if st and "diff" not in e:
            e["diff"] = st
    return u, sm_union, tmap, cmap


def _ms(ts):
    return ", ".join((f"{x / 1000:g} s" if x >= 1000 else f"{x} ms") for x in ts) if ts else "none"


def _evword(e):
    return {"view": "View event", "internal": "Internal event", "child": "Child output", "port": "Port event"}.get(e["kind"], "Event")


def _tdesc_short(t):
    trig = t["trigger"]
    ev = {"entry": "entry", "exit": "exit", "always": "always"}.get(trig) or t.get("label") or t.get("event") or ""
    return f"{t['source']} {ev}" + (f" [{t['guard']}]" if t.get("guard") else "")


def _map_action(a, em, m):
    if a["kind"] == "raise":
        return f"raise {em(a['event'])}"
    if a["kind"] in ("tell", "clear"):
        return a["text"].replace(a["state"], m(a["state"]))
    return a["text"]


def _mapped_t(t, m, em):
    """An old transition in the new version's names."""
    t = dict(t)
    t["source"] = m(t["source"])
    t["target"] = m(t["target"])
    if t["event"] and t["trigger"] not in ("timer",):
        t["event"] = em(t["event"])
        if t["trigger"] not in TRIG_FIXED:
            t["label"] = em(t["label"])
    acts = []
    for a in t["actions"]:
        a = dict(a)
        a["text"] = _map_action(a, em, m)
        if a["kind"] == "raise":
            a["event"] = em(a["event"])
        acts.append(a)
    t["actions"] = acts
    t["raises"] = [em(x) for x in t["raises"]]
    return t


def _named(cn, kind, la, lb, keyf, R, u, ulist, attrs, verdict=None, reach="structure", what=None, namefn=None):
    """Lists of named parts: added, removed, or changed in one of `attrs`."""
    what = what or kind
    nf = namefn or (lambda x: x["name"])
    a = {nf(x): x for x in la}
    b = {x["name"]: x for x in lb}
    verdict = verdict or {}
    for n, x in b.items():
        if n not in a:
            R.add(cn, kind, "add", n, keyf(x), f"{what.capitalize()} {n} added.", reach, new=x, verdict=verdict.get("add"))
            R.mark(keyf(x), "change")
        else:
            ch = [k for k in attrs if a[n].get(k) != x.get(k)]
            if ch == ["type"] and a[n].get("type") is None:
                R.add(cn, kind, "retype", n, keyf(x), f"{what.capitalize()} {n} is typed now: {x.get('type')}.", "structure",
                      ["type"], None, x.get("type"))
            elif ch:
                R.add(cn, kind, "change", n, keyf(x),
                      f"{what.capitalize()} {n}: " + "; ".join(f"{k} {json.dumps(a[n].get(k))} → {json.dumps(x.get(k))}" for k in ch) + ".",
                      reach, ch, a[n], x, verdict=verdict.get("change"))
                R.mark(keyf(x), "change")
    for n, x in a.items():
        if n not in b:
            R.add(cn, kind, "remove", n, keyf(x), f"{what.capitalize()} {n} removed.", reach, old=x, verdict=verdict.get("remove"))
            R.mark(keyf(x), "change")
            if u is not None and ulist:
                u[ulist].append({**x, "diff": "remove"})


# ---------------------------------------------------------------- views

def diff_view(a, b):
    """Node by node: an A2UI view as {id: node}. Reports added, removed, moved and changed nodes."""
    na = {c["id"]: c for c in a.get("components", [])}
    nb = {c["id"]: c for c in b.get("components", [])}

    def parents(n):
        p = {}
        for c in n.values():
            ch = c.get("children")
            kids = ch if isinstance(ch, list) else ([ch["componentId"]] if isinstance(ch, dict) and "componentId" in ch else [])
            if c.get("child"):
                kids = kids + [c["child"]]
            for k in kids:
                p[k] = c["id"]
        return p
    pa, pb = parents(na), parents(nb)
    out = []
    for i, c in nb.items():
        if i not in na:
            out.append({"op": "add", "id": i, "text": f"View node {i} ({c.get('component')}) added in {pb.get(i, 'the root')}.", "new": c})
            continue
        o = na[i]
        if pa.get(i) != pb.get(i):
            out.append({"op": "move", "id": i, "text": f"View node {i} moved from {pa.get(i)} to {pb.get(i)}.", "attrs": ["parent"],
                        "old": pa.get(i), "new": pb.get(i)})
        keys = sorted((set(o) | set(c)) - {"id"})
        ch = [k for k in keys if o.get(k) != c.get(k)]
        if ch:
            def show(v):
                s = json.dumps(v, ensure_ascii=False)
                return s if len(s) < 60 else s[:57] + "…"
            out.append({"op": "change", "id": i, "attrs": ch,
                        "text": f"View node {i}: " + "; ".join(f"{k} {show(o.get(k))} → {show(c.get(k))}" for k in ch) + ".",
                        "old": {k: o.get(k) for k in ch}, "new": {k: c.get(k) for k in ch}})
    for i, o in na.items():
        if i not in nb:
            out.append({"op": "remove", "id": i, "text": f"View node {i} ({o.get('component')}) removed from {pa.get(i, 'the root')}.", "old": o})
    return out


# ---------------------------------------------------------------- text: outline and changelog

OPMARK = {"retype": "τ", "add": "+", "remove": "−", "change": "~", "rename": "↦", "move": "⇢", "retarget": "↪", "reorder": "⇅",
          "refine": "⊞", "flatten": "⊟", "split": "⑂", "extract": "⧉"}


def outline_entries(d):
    """The change list as an indented tree: component, then interface parts, then states (with the
    transitions that leave them), then functions, data and views. Entries: {d: depth, m: mark, t: text, k: key}."""
    U = d["union"]["components"]
    E = []
    add = lambda depth, mark, text, key=None: E.append({"d": depth, "m": mark, "t": text, "k": key})
    byc = {}
    for r in d["changes"]:
        byc.setdefault(r["comp"], []).append(r)
    for cn, rs in byc.items():
        c = U.get(cn)
        n = {op: sum(1 for r in rs if r["op"] == op) for op in ("add", "remove")}
        add(0, "~", f"{cn}  ({len(rs)} changes: +{n['add']} −{n['remove']} ~{len(rs) - n['add'] - n['remove']})", f"c:{cn}")
        groups = [("interface", ("prop", "output", "port", "command", "port-event", "component", "contract")),
                  ("events", ("event",)), ("data", ("field", "derived")), ("functions", ("function",)),
                  ("invariants", ("invariant",)), ("nesting", ("wire",)), ("view", ("view-node",)),
                  ("evidence", ("script", "golden"))]
        for label, kinds in groups[:3]:
            sub = [r for r in rs if r["kind"] in kinds]
            if sub:
                add(1, "", label)
                for r in sub:
                    add(2, OPMARK.get(r["op"], "~"), r["text"], r["key"])
        st = [r for r in rs if r["kind"] in ("state", "transition")]
        if st and c:
            par = {s["name"]: s.get("parent") for s in c["states"]}
            touched = set()
            for r in st:
                x = r.get("source") if r["kind"] == "transition" else r["name"]
                while x:
                    touched.add(x)
                    x = par.get(x)

            def walk(name, ind):
                mine = [r for r in st if (r["kind"] == "state" and r["name"] == name) or (r["kind"] == "transition" and r.get("source") == name)]
                states = [r for r in mine if r["kind"] == "state"]
                head = OPMARK.get(states[0]["op"], "~") if states else "·"
                add(ind, head, name + (f"  — {' '.join(r['text'] for r in states)}" if states else ""), f"s:{cn}:{name}")
                for r in mine:
                    if r["kind"] == "transition":
                        add(ind + 1, OPMARK.get(r["op"], "~"), r["text"], r["key"])
                for k in next((s["children"] for s in c["states"] if s["name"] == name), []):
                    if k in touched:
                        walk(k, ind + 1)
            add(1, "", "states and transitions")
            walk(c["root"], 2)
        for label, kinds in groups[3:]:
            sub = [r for r in rs if r["kind"] in kinds]
            if sub:
                add(1, "", label)
                for r in sub:
                    add(2, OPMARK.get(r["op"], "~"), r["text"], r["key"])
    return E


def outline(d):
    E = outline_entries(d)
    return "".join("  " * e["d"] + (e["m"] + " " if e["m"] else "") + e["t"] + "\n" for e in E) or "No changes.\n"


def changelog(d, behaviour=None):
    """The change list in sentences, Markdown, ordered by how far a change reaches."""
    out = []
    s = d["summary"]
    out.append(f"**Verdict: {s['verdict']}.** " + ("Nothing a parent, a view or an adapter relies on changed."
                                                    if s["verdict"] == "compatible" else
                                                    f"{len(s['breaking'])} change(s) break a parent, a view or an adapter."))
    if behaviour:
        out.append(behaviour)
    titles = {"interface": "Interface", "behaviour": "Behaviour", "view": "View", "structure": "Structure", "evidence": "Evidence"}
    byc = {}
    for r in d["changes"]:
        byc.setdefault(r["comp"], []).append(r)
    for cn, rs in byc.items():
        out.append(f"\n### {cn}")
        for reach in REACH_ORDER:
            sub = [r for r in rs if r["reach"] == reach]
            if not sub:
                continue
            out.append(f"\n**{titles[reach]}**\n")
            for r in sub:
                v = f" _({r['verdict']})_" if r.get("verdict") else ""
                out.append(f"- {r['text']}{v}")
    return "\n".join(out) + "\n"
