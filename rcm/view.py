"""Neutral views: the view-model a view may read, and a validator for view files.

A view reads one JSON document, the *view-model*, and sends only declared events:

  /data/<field>...    the component's record (protobuf JSON form)
  /props/<name>...    the props from the parent
  /state/<State>      true while that state is active
  /enabled/<Event>    true while that event would fire a transition
  /derived/<name>     a payload function of (data, state), computed for the view, never stored
                      (only when the spec declares `derived`)

Inside a list template, a path without a leading "/" is relative to the item,
and "" is the item itself (A2UI's relative-path rule, plus our "" convention).

A binding may carry a lookup table, for presentation that depends on a value:
  {"@path": "suit", "map": {"hearts": "#c62828", "diamonds": "#c62828"}, "else": "#1a1a1a"}
The value is turned into a string (enum names as in the JSON form, "true"/"false", numbers in
decimal) and looked up; without a match the result is "else", or the value itself without "else".

User-defined view components: a view file may import definitions,
  "imports": {"Peg": "components/peg.vc.json"}
and use them like built-in ones. A definition declares its inputs and its events and is built
from other view components; its body reads only {"@input": name} and sends only
{"emit": event}. `expand` replaces every use by the definition's body (see content/08b-view-components.md).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from google.protobuf.descriptor import FieldDescriptor

from .runtime import ComponentDef, Event, Runtime

# the built-in view components every renderer draws; user-defined ones expand into these
CATALOG = {"Text", "Row", "Column", "List", "Button", "Box", "Embed", "TextField", "Canvas", "Stage"}
# a Stage is an area of fixed size whose children are not laid out but placed at their own `x`, `y`
# (pixels from its top-left corner); a List in a Stage is a layer, its items placed the same way, and
# an Embed in a Stage draws each child view where the root of that view places itself
INPUT_TYPES = {"string", "number", "bool", "colour", "any"}
# a Button sends `action` when clicked; with `release` as well, `action` when pressed and `release`
# when let go (a button held down, as on a watch); `key` names a keyboard key that presses it too
ACTION_KEYS = ("action", "release")
# A TextField is an opaque leaf (content/17-editor.md): the toolkit's own text input. It shows its
# `text` binding and sends `action` whenever the user changes the text; in the action's context
# {"@value": true} stands for the field's whole new text. `textFieldType` "longText" is a
# multi-line area, "shortText" (the default) one line; `checks` make it read-only.
TEXT_FIELD_TYPES = ("shortText", "longText")


def is_value(v):
    """{"@value": true}: the text of the TextField that sends the event."""
    return isinstance(v, dict) and v.get("@value") is True


# a Canvas draws `shapes` (a list, with bindings relative to each item) and sends the pointer as
# `press`, `move` (only while down) and `release`, each with the payload {x, y} in canvas pixels
CANVAS_KEYS = ("press", "move", "release")
CANVAS_SHAPE = ("kind", "x", "y", "w", "h", "fill", "stroke", "strokeWidth")


def _children_vm(comp):
    """/children/<State>: the child's view-model, or for a replicating state the list of its
    children in list order, each {"key", "path" (the component path a view sends to), "vm"}."""
    out = {}
    for name, ch in comp.children.items():
        if ch.rep:
            out.setdefault(ch.rep[0], []).append({"key": ch.rep[1], "path": ch.path, "vm": view_model(ch)})
        else:
            out[name] = view_model(ch)
    for n in comp.d.nodes.values():                 # an active replicating state with no items: []
        if n.replicate and n.name in comp.active:
            out.setdefault(n.name, [])
    return out


def view_model(comp):
    enabled = {}
    for e in sorted(comp.d.events):
        try:
            payload = comp.d.canon_msg(e, {})
            enabled[e] = bool(comp.select(Event(e, payload, "view")))
        except Exception:
            enabled[e] = True          # guard needs payload fields: leave it to the transition
    vm = {"data": comp.data, "props": comp.props,
          "state": {n: n in comp.active for n in comp.d.nodes},
          "enabled": enabled,
          "children": _children_vm(comp)}
    if comp.d.derived:
        from .runtime import Ctx
        vm["derived"] = {n: comp.d.types.canon(comp.d.call(f, comp.data, Ctx(comp, None), "payload"),
                                               comp.d.contracts[f]["out"])
                         for n, f in comp.d.derived.items()}
    return vm


# ---------------------------------------------------------------- validation

class _T:
    """A static type for path checking: message, list of T, scalar, or opaque."""
    def __init__(self, kind, desc=None, elem=None, fields=None):
        self.kind, self.desc, self.elem, self.fields = kind, desc, elem, fields


def _from_field(f):
    if f.type == FieldDescriptor.TYPE_MESSAGE:
        base = _T("msg", f.message_type)
    elif f.type == FieldDescriptor.TYPE_ENUM:
        base = _T("enum", f.enum_type)
    else:
        base = _T("scalar")
    is_rep = getattr(f, "is_repeated", None)
    rep = is_rep if isinstance(is_rep, bool) else f.label == FieldDescriptor.LABEL_REPEATED
    return _T("list", elem=base) if rep else base


def _child(t, name):
    if t.kind == "obj":
        return t.fields.get(name)
    if t.kind == "msg":
        f = t.desc.fields_by_name.get(name)
        return _from_field(f) if f else None
    if t.kind == "any":
        return _T("any")
    return None


def _root_type(d: ComponentDef):
    if d.record:
        data = _T("msg", d.types.cls(d.record).DESCRIPTOR)
    else:
        data = _T("obj", fields={k: _T("any") for k in d.data_init})
    flags = lambda names: _T("obj", fields={n: _T("scalar") for n in names})  # noqa: E731
    fields = {"data": data, "props": _T("any"), "children": _T("any"),
              "state": flags(d.nodes), "enabled": flags(d.events)}
    if d.derived:
        fields["derived"] = _T("obj", fields={n: _T("msg", d.types.cls(d.contracts[f]["out"]).DESCRIPTOR)
                                              for n, f in d.derived.items()})
    return _T("obj", fields=fields)


def _resolve(path, root, scope):
    if path == "":
        return scope
    t = root if path.startswith("/") else scope
    for part in [p for p in path.strip("/").split("/") if p]:
        if t is None:
            return None
        if t.kind == "list" and part.isdigit():
            t = t.elem
            continue
        t = _child(t, part)
    return t


def validate_view(d: ComponentDef, view: dict) -> list[str]:
    errs = []
    comps = {c["id"]: c for c in view.get("components", [])}
    if len(comps) != len(view.get("components", [])):
        errs.append("duplicate component ids")
    root = _root_type(d)
    seen = set()

    def bindings(obj):
        if isinstance(obj, dict):
            if "@input" in obj:
                errs.append(f"{{'@input': {obj['@input']!r}}} outside a view component definition")
            if "@path" in obj:
                if "map" in obj and not (isinstance(obj["map"], dict) and all(isinstance(k, str) for k in obj["map"])):
                    errs.append(f"'{obj['@path']}': a map is an object from strings to values")
                yield obj["@path"]
            for k, v in obj.items():
                if k != "children":
                    yield from bindings(v)
        elif isinstance(obj, list):
            for x in obj:
                yield from bindings(x)

    def walk(cid, scope, where):
        if cid not in comps:
            errs.append(f"{where}: unknown component id '{cid}'")
            return
        seen.add(cid)
        c = comps[cid]
        kind = c.get("component")
        if kind not in CATALOG:
            errs.append(f"{cid}: '{kind}' is not in the catalog {sorted(CATALOG)}")
        if "gap" in c and not (kind in ("Row", "Column", "List") and isinstance(c["gap"], (int, float))):
            errs.append(f"{cid}: `gap` is a number of pixels on a Row, Column or List")
        if kind == "Stage" and not all(isinstance(c.get(k), (int, float)) for k in ("width", "height")):
            errs.append(f"{cid}: a Stage needs a `width` and a `height` in pixels")
        for k in ("x", "y"):
            if k in c and not (isinstance(c[k], (int, float)) and not isinstance(c[k], bool)
                               or isinstance(c[k], dict) and "@path" in c[k]):
                errs.append(f"{cid}: `{k}` is a number of pixels or a binding")
        if "release" in c and kind != "Canvas" and (kind != "Button" or "action" not in c):
            errs.append(f"{cid}: `release` belongs on a Button that also has an `action`")
        if kind == "TextField":
            ev = ((c.get("action") or {}).get("event") or {})
            if not any(is_value(v) for v in (ev.get("context") or {}).values()):
                errs.append(f"{cid}: a TextField's action passes its text as a context value {{'@value': true}}")
            if c.get("textFieldType", "shortText") not in TEXT_FIELD_TYPES:
                errs.append(f"{cid}: textFieldType is one of {', '.join(TEXT_FIELD_TYPES)}")
            if "release" in c or "child" in c or "children" in c:
                errs.append(f"{cid}: a TextField has no release, child or children")
        elif any(is_value(v) for k in ACTION_KEYS for v in (((c.get(k) or {}).get("event") or {}).get("context") or {}).values()):
            errs.append(f"{cid}: {{'@value': true}} belongs in the action of a TextField")
        if "key" in c and not (kind == "Button" and isinstance(c["key"], str) and re.fullmatch(r"[A-Za-z0-9]", c["key"])):
            errs.append(f"{cid}: `key` is one letter or digit on a Button")
        if kind == "Canvas":
            sh = c.get("shapes")
            lt = _resolve(sh.get("path", ""), root, scope) if isinstance(sh, dict) else None
            if lt is None or lt.kind not in ("list", "any"):
                errs.append(f"{cid}: Canvas `shapes` needs a `path` to a list")
            else:
                for key in sh:
                    if key != "path" and key not in CANVAS_SHAPE:
                        errs.append(f"{cid}: Canvas shapes have no '{key}' (one of {', '.join(CANVAS_SHAPE)})")
                for p in bindings({k: v for k, v in sh.items() if k != "path"}):
                    if _resolve(p, root, lt.elem if lt.kind == "list" else lt) is None:
                        errs.append(f"{cid}: shape path '{p}' does not exist in the items of '{sh['path']}'")
            for key in CANVAS_KEYS:
                ev = ((c.get(key) or {}).get("event") or {})
                if not ev:
                    continue
                if ev.get("name") not in d.events:
                    errs.append(f"{cid}: {key} sends '{ev.get('name')}', which the component does not accept")
                elif ev.get("context"):
                    errs.append(f"{cid}: a Canvas event has no context; its payload is the pointer {{x, y}}")
                else:
                    try:
                        d.canon_msg(ev["name"], {"x": 0, "y": 0})
                    except Exception as e:
                        errs.append(f"{cid}: {key}: the '{ev['name']}' payload has no int fields x and y: {e}")
        elif any(k in c for k in ("shapes", "press", "move")):
            errs.append(f"{cid}: `shapes`, `press` and `move` belong on a Canvas")
        for p in bindings({k: v for k, v in c.items() if k not in ACTION_KEYS + CANVAS_KEYS + ("shapes",)}):
            if _resolve(p, root, scope) is None:
                errs.append(f"{cid}: path '{p}' does not exist in the view-model")
        for name in re.findall(r"\$\{([^}]+)\}", c.get("formatString", "")):
            name, _, pad = name.partition(":")         # ${path:02}: zero-padded to 2 digits
            if pad and not re.fullmatch(r"0[1-9]", pad):
                errs.append(f"{cid}: '${{{name}:{pad}}}' pads only as :0N (N = 1..9)")
            if _resolve(name, root, scope) is None:
                errs.append(f"{cid}: '${{{name}}}' does not exist in the view-model")
        for ev in [((c.get(k) or {}).get("event") or {}) for k in ACTION_KEYS]:
            if not ev:
                continue
            if ev.get("name") not in d.events:
                errs.append(f"{cid}: action sends '{ev.get('name')}', which the component does not accept")
                continue
            try:
                ctx = {k: ("" if is_value(v) else v) for k, v in (ev.get("context") or {}).items()
                       if not (isinstance(v, dict) and "@path" in v)}
                d.canon_msg(ev["name"], ctx)
            except Exception as e:
                errs.append(f"{cid}: action context does not fit the '{ev['name']}' payload: {e}")
        if kind == "Embed":
            node = d.nodes.get(c.get("state"))
            if node is None or not node.component:
                errs.append(f"{cid}: Embed state '{c.get('state')}' does not hold a component")
            else:
                cd = d.children_defs[node.component]
                views = load_views(cd)
                if c.get("view") not in views:
                    errs.append(f"{cid}: component {cd.name} has no view '{c.get('view')}'")
                else:
                    errs.extend(f"{cid} → {cd.name}: {e}" for e in validate_view(cd, views[c["view"]]))
        if "child" in c:
            walk(c["child"], scope, cid)
        ch = c.get("children")
        if isinstance(ch, list):
            for x in ch:
                walk(x, scope, cid)
        elif isinstance(ch, dict):
            lt = _resolve(ch["path"], root, scope)
            if lt is None or lt.kind not in ("list", "any"):
                errs.append(f"{cid}: template path '{ch['path']}' is not a list")
                return
            walk(ch["componentId"], lt.elem if lt.kind == "list" else lt, cid)

    walk(view.get("root", "root"), root, "root")
    for cid in comps:
        if cid not in seen:
            errs.append(f"{cid}: defined but never used")
    return errs


def load_views(d: ComponentDef, errors: list | None = None, expanded: bool = True):
    """The component's views by name, with user-defined view components expanded.
    Expansion problems go to `errors` when given, else raise SystemExit."""
    out = {}
    for name, p in (d.spec.get("views") or {}).items():
        f = d.path.parent / p
        v = json.loads(f.read_text())
        if expanded:
            errs = []
            v = expand(v, f.parent, errs)
            if errs and errors is None:
                raise SystemExit(f"view '{name}' ({f}):\n  " + "\n  ".join(errs))
            if errors is not None:
                errors.extend(f"view '{name}': {e}" for e in errs)
        out[name] = v
    return out


# ---------------------------------------------------------------- user-defined view components

def _lookup(table, value, has_else, default):
    key = "true" if value is True else "false" if value is False else str(value)
    if key in table:
        return table[key]
    return default if has_else else value


def _subst(x, inputs, errs, where):
    """Replace every {"@input": n} by the use's value for n. A replaced value is not visited
    again, so a definition's inputs and those of the components it uses never mix."""
    if isinstance(x, list):
        return [_subst(v, inputs, errs, where) for v in x]
    if not isinstance(x, dict):
        return x
    if "@input" in x:
        n = x["@input"]
        if n not in inputs:
            errs.append(f"{where}: input '{n}' is not declared")
            return None
        v = inputs[n]
        if "map" not in x:
            return v
        if isinstance(v, dict) and "@path" in v:
            if "map" in v:
                errs.append(f"{where}: input '{n}' already carries a map")
                return v
            return {**v, "map": x["map"], **({"else": x["else"]} if "else" in x else {})}
        if isinstance(v, dict) and "@input" in v:       # inside a definition: map the outer input
            return {**v, "map": x["map"], **({"else": x["else"]} if "else" in x else {})}
        return _lookup(x["map"], v, "else" in x, x.get("else"))
    return {k: _subst(v, inputs, errs, where) for k, v in x.items()}


def _subst_format(fmt, values, errs, where):
    """${@input} or ${@input:0N} in a definition's formatString: a bound input becomes its path,
    a literal its text (padded with zeros to N)."""
    def one(m):
        name, pad = m.group(1), m.group(2) or ""
        if name not in values:
            errs.append(f"{where}: formatString names input '{name}', which is not declared")
            return ""
        v = values[name]
        if isinstance(v, dict) and "map" in v:
            errs.append(f"{where}: input '{name}' carries a map and cannot go into a formatString")
            return ""
        if isinstance(v, dict) and "@path" in v:
            return "${" + v["@path"] + pad + "}"
        if isinstance(v, dict) and "@input" in v:
            return "${@" + v["@input"] + pad + "}"
        text = "" if v is None else ("true" if v is True else "false" if v is False else str(v))
        return text.rjust(int(pad[2:]), "0") if pad else text
    return re.sub(r"\$\{@(\w+)(:0\d)?\}", one, fmt)


def _fits(t, v):
    if isinstance(v, dict) and ("@path" in v or "@input" in v):
        return True                                  # bound: the expanded view's check covers paths
    return {"string": isinstance(v, str), "colour": isinstance(v, str),
            "number": isinstance(v, (int, float)) and not isinstance(v, bool),
            "bool": isinstance(v, bool)}.get(t, True)


def load_definitions(imports, base: Path, errs, seen=None, keep=frozenset()):
    """name -> flattened definition (only built-in components left in its body)."""
    seen = seen or ()
    out = {}
    for name, rel in (imports or {}).items():
        f = (base / rel).resolve()
        if f in seen:
            errs.append(f"{name}: definitions import each other ({' -> '.join(x.name for x in seen + (f,))})")
            continue
        try:
            d = json.loads(f.read_text())
        except Exception as e:
            errs.append(f"{name}: cannot read {rel}: {e}")
            continue
        if d.get("name") != name:
            errs.append(f"{name}: {rel} defines '{d.get('name')}'")
        if name in CATALOG:
            errs.append(f"{name}: a user-defined view component may not take the name of a built-in one")
        for k, spec in (d.get("inputs") or {}).items():
            if k in ("id", "component", "on", "visible"):
                errs.append(f"{name}.{k}: an input may not be called id, component, on or visible")
            if spec.get("type", "any") not in INPUT_TYPES:
                errs.append(f"{name}.{k}: type '{spec.get('type')}' is not one of {sorted(INPUT_TYPES)}")
        inner = load_definitions(d.get("imports"), f.parent, errs, seen + (f,), keep)
        body = {"root": d.get("root", "root"), "components": d.get("components", [])}
        # a definition reads only its inputs: no view-model paths inside
        for c in body["components"]:
            refs = re.findall(r"\$\{([^}]*)\}", c.get("formatString", ""))
            if "@path" in json.dumps({k: v for k, v in c.items() if k != "children"}) or \
               isinstance(c.get("children"), dict) or any(not r.startswith("@") for r in refs):
                errs.append(f"{name}.{c.get('id')}: a definition reads only its inputs "
                            "(no @path, no list templates; a formatString names inputs as ${@input})")
            for key in ACTION_KEYS:
                em = ((c.get(key) or {}).get("emit"))
                if em is not None and em not in (d.get("events") or []):
                    errs.append(f"{name}.{c.get('id')}: emits '{em}', which {name} does not declare")
        flat_errs = []
        body = _expand_components(body, inner, flat_errs, inside=name, keep=keep)
        errs.extend(flat_errs)
        out[name] = {**d, **body}
    return out


def _instantiate(use, d, errs):
    """The components that replace one use of definition d; the root keeps the use's id."""
    uid, name = use["id"], d["name"]
    ins = d.get("inputs") or {}
    allowed = {"id", "component", "on", "visible"} | set(ins)
    for k in use:
        if k not in allowed:
            errs.append(f"{uid}: {name} has no input '{k}' (inputs: {', '.join(ins) or 'none'})")
    on = use.get("on") or {}
    for e in on:
        if e not in (d.get("events") or []):
            errs.append(f"{uid}: {name} does not emit '{e}' (events: {', '.join(d.get('events') or []) or 'none'})")
    values = {}
    for k, spec in ins.items():
        if k in use:
            values[k] = use[k]
            if not _fits(spec.get("type", "any"), use[k]):
                errs.append(f"{uid}: input '{k}' of {name} takes a {spec.get('type')}, got {json.dumps(use[k])}")
        elif "default" in spec:
            values[k] = spec["default"]
        else:
            errs.append(f"{uid}: {name} needs input '{k}'")
            values[k] = None
    rename = {c["id"]: (uid if c["id"] == d["root"] else f"{uid}_{c['id']}") for c in d["components"]}
    out = []
    for c in d["components"]:
        c2 = _subst(c, values, errs, f"{uid}")
        c2["id"] = rename[c["id"]]
        if "formatString" in c2:
            c2["formatString"] = _subst_format(c2["formatString"], values, errs, uid)
        if "child" in c2:
            c2["child"] = rename.get(c2["child"], c2["child"])
        if isinstance(c2.get("children"), list):
            c2["children"] = [rename.get(x, x) for x in c2["children"]]
        for key in ACTION_KEYS:
            act = c2.get(key)
            if isinstance(act, dict) and "emit" in act:
                if act["emit"] in on:
                    c2[key] = on[act["emit"]]
                else:
                    del c2[key]
                    errs.append(f"{uid}: {name} emits '{act['emit']}' but this use does not wire it (on: {{...}})")
        if c["id"] == d["root"] and "visible" in use:
            if "visible" in c2:
                c2["visible"] = use["visible"] if c2["visible"] is True else c2["visible"]
                if c2["visible"] is not use["visible"]:
                    errs.append(f"{uid}: both the use and {name}'s root set 'visible'")
            else:
                c2["visible"] = use["visible"]
        out.append(c2)
    return out


def _expand_components(view, defs, errs, inside=None, keep=frozenset()):
    comps = []
    for c in view.get("components", []):
        k = c.get("component")
        if k in keep:
            comps.append(c)                          # drawn natively by the target (gen-qml --native)
        elif k in defs:
            comps += _instantiate(c, defs[k], errs)
        else:
            if k not in CATALOG:
                errs.append(f"{(inside + '.') if inside else ''}{c.get('id')}: '{k}' is neither built in "
                            f"{sorted(CATALOG)} nor imported")
            comps.append(c)
    ids = [c["id"] for c in comps]
    for i in sorted({i for i in ids if ids.count(i) > 1}):
        errs.append(f"{(inside + ': ') if inside else ''}id '{i}' occurs twice after expansion")
    return {**{k: v for k, v in view.items() if k not in ("components", "imports")}, "components": comps}


def expand(view: dict, base: Path, errs: list, keep=frozenset()) -> dict:
    """The view with every user-defined view component replaced by built-in ones, except those
    named in `keep`, which a target draws with its own native component."""
    defs = load_definitions(view.get("imports"), Path(base), errs, keep=keep)
    return _expand_components(view, defs, errs, keep=keep)


def view_file(d: ComponentDef, name: str) -> Path:
    return d.path.parent / (d.spec.get("views") or {})[name]


# ---------------------------------------------------------------- previews

class PreviewRuntime(Runtime):
    """Runs a script and records the view-model after every step."""
    def __init__(self, spec, clock=None):
        self.frames = []
        super().__init__(spec, clock)

    def _end(self):
        super()._end()
        if getattr(self, "root", None) is not None:
            s = self.trace[-1]
            self.frames.append({"step": s["step"], "event": s["event"], "source": s["source"],
                                "payload": s["payload"], "vm": json.loads(json.dumps(view_model(self.root)))})


def preview(spec, script, out):
    from .runtime import load_yaml, start_clock
    steps = load_yaml(Path(script).read_text()) or []
    rt = PreviewRuntime(spec, start_clock(steps))
    for step in steps:
        if "clock" in step:
            rt.set_clock(step["clock"])
        elif "view" in step:
            rt.send(step["view"], step.get("with"), "view")
        elif "port" in step:
            rt.send(step["port"], step.get("with"), "port:" + step["port"].split(".")[0])
        elif "advance" in step:
            rt.advance(step["advance"])
    Path(out).write_text(json.dumps(rt.frames, indent=1))
    return len(rt.frames)
