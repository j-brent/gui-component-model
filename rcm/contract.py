"""The view contract of a component: the only thing about views the model defines.

python3 -m rcm contract SPEC.yaml [OUT_DIR]

Writes one JSON Schema (draft 2020-12) per component: the view-model any view may read, and,
under "x-events", the events a view may send with the schema of each payload. A view in any
format or toolkit (the neutral A2UI-shaped views, a hand-written QML file, a design-system
mapping) is correct with respect to the model when it reads only what this schema describes
and sends only these events.
"""
from __future__ import annotations

import json
from pathlib import Path

from google.protobuf.descriptor import FieldDescriptor as F

from .runtime import ComponentDef

_SCALAR = {F.TYPE_BOOL: {"type": "boolean"}, F.TYPE_STRING: {"type": "string"},
           F.TYPE_BYTES: {"type": "string", "contentEncoding": "base64"},
           F.TYPE_DOUBLE: {"type": "number"}, F.TYPE_FLOAT: {"type": "number"},
           F.TYPE_INT32: {"type": "integer"}, F.TYPE_SINT32: {"type": "integer"},
           F.TYPE_UINT32: {"type": "integer"}, F.TYPE_FIXED32: {"type": "integer"},
           F.TYPE_SFIXED32: {"type": "integer"},
           # protobuf's JSON form writes 64-bit integers as strings
           F.TYPE_INT64: {"type": "string"}, F.TYPE_SINT64: {"type": "string"},
           F.TYPE_UINT64: {"type": "string"}, F.TYPE_FIXED64: {"type": "string"},
           F.TYPE_SFIXED64: {"type": "string"}}


def _repeated(f):
    r = getattr(f, "is_repeated", None)
    return r if isinstance(r, bool) else f.label == F.LABEL_REPEATED


class _Schemas:
    def __init__(self):
        self.defs = {}

    def message(self, desc):
        name = desc.full_name
        if name not in self.defs:
            self.defs[name] = {}            # placeholder against recursion
            props = {f.name: self.field(f) for f in desc.fields}
            self.defs[name] = {"type": "object", "properties": props,
                               "required": list(props), "additionalProperties": False}
        return {"$ref": f"#/$defs/{name}"}

    def single(self, f):
        if f.type == F.TYPE_MESSAGE:
            # an unset message field is null in our JSON form
            return {"anyOf": [self.message(f.message_type), {"type": "null"}]}
        if f.type == F.TYPE_ENUM:
            return {"enum": [v.name for v in f.enum_type.values]}
        return dict(_SCALAR[f.type])

    def field(self, f):
        if f.type == F.TYPE_MESSAGE and f.message_type.GetOptions().map_entry:
            v = f.message_type.fields_by_name["value"]
            return {"type": "object", "additionalProperties": self.single(v)}
        if _repeated(f):
            item = self.single(f)
            if f.type == F.TYPE_MESSAGE:
                item = self.message(f.message_type)
            return {"type": "array", "items": item}
        return self.single(f)


def _flags(names, what):
    names = sorted(names)
    return {"type": "object", "description": what,
            "properties": {n: {"type": "boolean"} for n in names},
            "required": names, "additionalProperties": False}


def contract(d: ComponentDef) -> dict:
    s = _Schemas()
    if d.record:
        data = s.message(d.types.cls(d.record).DESCRIPTOR)
    else:
        data = {"type": "object", "properties": {k: {} for k in d.data_init}}
    props_t = d.spec.get("props")
    props = s.message(d.types.cls(props_t).DESCRIPTOR) if props_t else {"type": "object", "maxProperties": 0}
    # a nested component: its view-model; a replicating state: the list of its children's, in list
    # order, each {key, path (the component path a view sends to), vm}
    children = {n.name: ({"type": "array", "items": {
                             "type": "object", "required": ["key", "path", "vm"], "additionalProperties": False,
                             "properties": {"key": {"type": "string"}, "path": {"type": "string"},
                                            "vm": {"$ref": f"{n.component}.view-contract.json"}}}}
                         if n.replicate else {"$ref": f"{n.component}.view-contract.json"})
                for n in d.nodes.values() if n.component}
    vm = {"data": data, "props": props,
          "state": _flags(d.nodes, "true while that state is active"),
          "enabled": _flags(d.events, "true while that event would fire a transition"),
          "children": {"type": "object", "description": "the view-model of the component held by that state, "
                       "present while the state is active",
                       "properties": children, "additionalProperties": False}}
    if d.derived:
        vm["derived"] = {"type": "object", "description": "computed from data and state for the view, never stored",
                         "properties": {n: s.message(d.types.cls(d.contracts[f]["out"]).DESCRIPTOR)
                                        for n, f in d.derived.items()},
                         "required": sorted(d.derived), "additionalProperties": False}
    events = {}
    for e in sorted(d.events):
        t = d.msg_types.get(e)
        events[e] = {"payload": s.message(d.types.cls(t).DESCRIPTOR) if t else {"type": "object", "maxProperties": 0}}
    return {"$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": f"{d.name}.view-contract.json",
            "title": f"View contract of {d.name}",
            "description": "Generated by `python3 -m rcm contract` from the spec. A view may read this "
                           "view-model and send the events under x-events; nothing else.",
            "type": "object", "properties": vm, "required": sorted(vm), "additionalProperties": False,
            "x-events": events, "$defs": s.defs}


def write(spec, out_dir=None):
    d = ComponentDef(spec)
    out = Path(out_dir) if out_dir else d.path.parent / "contract"
    out.mkdir(parents=True, exist_ok=True)
    written = []

    def one(cd):
        f = out / f"{cd.name}.view-contract.json"
        f.write_text(json.dumps(contract(cd), indent=1, ensure_ascii=False) + "\n")
        written.append(f)
        for ch in cd.children_defs.values():
            one(ch)
    one(d)
    return written
