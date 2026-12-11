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
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from google.protobuf.descriptor import FieldDescriptor

from .runtime import ComponentDef, Event, Runtime

CATALOG = {"Text", "Row", "Column", "List", "Button", "Swatch", "Card", "Divider", "Embed", "Box"}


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
          "children": {name: view_model(ch) for name, ch in comp.children.items()}}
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
            if "@path" in obj:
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
        for p in bindings({k: v for k, v in c.items() if k != "action"}):
            if _resolve(p, root, scope) is None:
                errs.append(f"{cid}: path '{p}' does not exist in the view-model")
        for name in re.findall(r"\$\{([^}]+)\}", c.get("formatString", "")):
            if _resolve(name, root, scope) is None:
                errs.append(f"{cid}: '${{{name}}}' does not exist in the view-model")
        ev = ((c.get("action") or {}).get("event") or {})
        if ev:
            if ev.get("name") not in d.events:
                errs.append(f"{cid}: action sends '{ev.get('name')}', which the component does not accept")
            else:
                try:
                    ctx = {k: v for k, v in (ev.get("context") or {}).items()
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


def load_views(d: ComponentDef):
    return {name: json.loads((d.path.parent / p).read_text())
            for name, p in (d.spec.get("views") or {}).items()}


# ---------------------------------------------------------------- previews

class PreviewRuntime(Runtime):
    """Runs a script and records the view-model after every step."""
    def __init__(self, spec):
        self.frames = []
        super().__init__(spec)

    def _end(self):
        super()._end()
        if getattr(self, "root", None) is not None:
            s = self.trace[-1]
            self.frames.append({"step": s["step"], "event": s["event"], "source": s["source"],
                                "payload": s["payload"], "vm": json.loads(json.dumps(view_model(self.root)))})


def preview(spec, script, out):
    from .runtime import load_yaml
    rt = PreviewRuntime(spec)
    for step in load_yaml(Path(script).read_text()) or []:
        if "view" in step:
            rt.send(step["view"], step.get("with"), "view")
        elif "port" in step:
            rt.send(step["port"], step.get("with"), "port:" + step["port"].split(".")[0])
        elif "advance" in step:
            rt.advance(step["advance"])
    Path(out).write_text(json.dumps(rt.frames, indent=1))
    return len(rt.frames)
