"""Generator: neutral view (A2UI-shaped JSON) -> QML.

python3 -m rcm gen-qml SPEC.yaml VIEW_NAME OUT_DIR

Writes OUT_DIR/Main.qml, OUT_DIR/clickmap.json (which button sends which event,
used by the replay test) and OUT_DIR/main.py (starts the Python + Qt host).
The view-model arrives in QML as the property `vm`; events go out through
`bridge.send(name, payload)`.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .runtime import ComponentDef
from .view import is_value, load_views, validate_view

COLOURS = {"red": "#e5484d", "green": "#3dbb6b", "blue": "#3e7bfa",
           "yellow": "#f5c84c", "white": "#ffffff", "black": "#1a1a1a"}


def _js(v):
    return json.dumps(v)


class QmlGen:
    def __init__(self, view, d=None, target=None, bridge="bridge", prefix="", native=None):
        self.view = view
        self.native = native or {}    # user-defined view component -> QML type drawn instead
        self.d = d                    # ComponentDef, needed to resolve Embed elements
        self.target = target          # path of this component ("Workout"), None for the root
        self.bridge = bridge          # the object the buttons send through
        self.prefix = prefix          # objectName prefix of the buttons ("sim." for a simulator panel)
        self.comps = {c["id"]: c for c in view["components"]}
        self.clickmap = []
        self.embeds = []              # (type name, child QmlGen) for the child view files
        self.uses_paint = False       # Box and a Text colour need paint() below
        self.keys = []                # (key, phase, call) of the buttons with a `key`

    def send_call(self, ev, item):
        ctx = ev.get("context") or {}
        payload = "{" + ", ".join(f"{_js(key)}: {self.value(v, item)}" for key, v in ctx.items()) + "}"
        if self.target is None:
            return f"{self.bridge}.send({_js(ev['name'])}, {payload})"
        return f"{self.bridge}.sendTo({self.target_js()}, {_js(ev['name'])}, {payload})"

    def dynamic(self):
        """Inside a replicated child the path is known only at run time ("Board[3]"): the view file
        gets it in its `target` property, and its target here is the pattern "Board[*]"."""
        return self.target is not None and "[*]" in self.target

    def target_js(self):
        return "root.target" if self.dynamic() else _js(self.target)

    def keys_item(self, ind):
        """A focused item that turns key presses into the events of the buttons with a `key`
        (auto-repeat ignored, so a held key sends one press and one release)."""
        if not self.keys:
            return ""
        pad = "    " * ind
        def handler(phases):
            body = " ".join(f"if (e.key === Qt.Key_{k}) {{ {call}; e.accepted = true }}" for k, ph, call in self.keys if ph in phases)
            return f"(e) => {{ if (e.isAutoRepeat) return; {body} }}"
        return (f"\n{pad}Item {{\n{pad}    focus: true\n{pad}    Keys.onPressed: {handler(('press', 'click'))}\n"
                f"{pad}    Keys.onReleased: {handler(('release',))}\n{pad}}}")

    # path -> JS expression; `item` is the name of the current list item, or None
    def path(self, p, item):
        if p == "":
            return item
        base = "root.vm" if p.startswith("/") else item
        # optional chaining: a path through a null value (no user yet) yields undefined, not an error
        return base + "".join(f"?.[{_js(k)}]" for k in p.strip("/").split("/") if k)

    def value(self, x, item):
        if is_value(x):               # inside a TextField: its own text
            return "text"
        if isinstance(x, dict) and "@path" in x:
            v = self.path(x["@path"], item)
            if "map" in x:            # a lookup table: String(value) -> result, else "else" or the value
                fallback = _js(x["else"]) if "else" in x else "v"
                return f"((v) => {{ const r = ({_js(x['map'])})[String(v)]; return r !== undefined ? r : {fallback} }})({v})"
            return v
        return _js(x)

    def fmt(self, s, item):
        out, rest = [], s
        while "${" in rest:
            pre, _, tail = rest.partition("${")
            name, _, rest = tail.partition("}")
            name, _, pad = name.partition(":")          # ${path:02}: zero-padded to 2 digits
            v = f"String({self.path(name, item)} ?? \"\")"
            out += [_js(pre), f"{v}.padStart({int(pad)}, \"0\")" if pad else v]
        out.append(_js(rest))
        return " + ".join(x for x in out if x != '""') or '""'

    def node(self, cid, item, ind, layout=True, staged=False):
        """staged: a child of a Stage (or an item of a List in one): placed at its x, y, not laid out."""
        c = self.comps[cid]
        k = c["component"]
        pad = "    " * ind
        props = []
        if "visible" in c:
            props.append(f"visible: Boolean({self.value(c['visible'], item)})")
        if layout and not staged:
            props.append("Layout.alignment: Qt.AlignHCenter")
        for xy in ("x", "y"):         # counts in a Stage, and at the root of a view embedded in one
            if xy in c:
                props.append(f"{xy}: {self.value(c[xy], item)} ?? 0")
        body = []
        if k in self.native:
            # a user-defined view component drawn by a hand-written QML type: each input becomes a
            # property of the same name, each event a signal handler on<Event>
            spec = self.native[k]
            qtype = spec["type"]
            for key, v in c.items():
                if key in ("id", "component", "on", "visible"):
                    continue
                props.append(f"{key}: {self.value(v, item)}")
            for e, act in (c.get("on") or {}).items():
                ev = act["event"]
                ctx = ev.get("context") or {}
                payload = "{" + ", ".join(f"{_js(key)}: {self.value(v, item)}" for key, v in ctx.items()) + "}"
                call = (f"{self.bridge}.send({_js(ev['name'])}, {payload})" if self.target is None else
                        f"{self.bridge}.sendTo({self.target_js()}, {_js(ev['name'])}, {payload})")
                props.append(f"on{e[0].upper()}{e[1:]}: {call}")
        elif k == "Stage":
            # an area of fixed size: its children are placed at their own x, y (pixels)
            self.uses_paint = True
            fill = f"root.paint({self.value(c['fill'], item)})" if "fill" in c else '"transparent"'
            props += [f"color: {fill}", "clip: true",
                      f"implicitWidth: {self.value(c['width'], item)}", f"implicitHeight: {self.value(c['height'], item)}"]
            body = self.children(c, item, ind + 1, staged=True)
            qtype = "Rectangle"
        elif k == "List" and staged:
            # a layer of the Stage: each item placed at its own x, y
            qtype = "Item"
            body = self.children(c, item, ind + 1, staged=True)
        elif k in ("Column", "List", "Row"):
            qtype = "RowLayout" if k == "Row" else "ColumnLayout"
            props.append(f"spacing: {c.get('gap', 8 if k == 'Row' else 10)}")
            body = self.children(c, item, ind + 1)
        elif k == "Text":
            t = c.get("text", "")
            text = (self.fmt(c["formatString"], item) if "formatString" in c else
                    f"String({self.value(t, item)} ?? \"\")" if isinstance(t, dict) else self.value(t, item))
            size = {"h2": 28, "h3": 19, "caption": 13}.get(c.get("variant"), 15)
            props += [f"text: {text}", f"font.pixelSize: {size}",
                      f"font.bold: {str(c.get('variant') in ('h2', 'h3')).lower()}",
                      f'color: {_js("#6b5a74" if c.get("variant") == "caption" else "#22162a")}']
            if "color" in c:              # optional, bindable
                self.uses_paint = True
                props[-1] = f"color: root.paint({self.value(c['color'], item)})"
            qtype = "Text"
        elif k == "Embed":
            node = self.d.nodes[c["state"]]
            cd = self.d.children_defs[node.component]
            from .view import load_views
            tname = f"{cd.name}View"
            here = c["state"] + ("[*]" if node.replicate else "")
            path = here if self.target is None else f"{self.target}/{here}"
            child = QmlGen(load_views(cd)[c["view"]], cd, target=path)
            self.embeds.append((tname, child))
            if node.replicate and staged:
                # in a Stage: one view per instance, each placed where its root says
                qtype = "Item"
                body = [f"{pad}    Repeater {{",
                        f'{pad}        model: root.vm?.["children"]?.[{_js(c["state"])}] ?? []',
                        f"{pad}        delegate: {tname} {{ vm: modelData.vm; target: modelData.path }}",
                        f"{pad}    }}"]
            elif node.replicate:
                # one view per instance, in list order; each sends to its own instance
                qtype = "ColumnLayout"
                props.append("spacing: 8")
                body = [f"{pad}    Repeater {{",
                        f'{pad}        model: root.vm?.["children"]?.[{_js(c["state"])}] ?? []',
                        f"{pad}        delegate: {tname} {{ vm: modelData.vm; target: modelData.path; Layout.fillWidth: true }}",
                        f"{pad}    }}"]
            else:
                qtype = tname
                props.append(f'vm: root.vm?.["children"]?.[{_js(c["state"])}] ?? null')
                props.append(f"target: {('root.target + ' + _js('/' + c['state'])) if self.dynamic() else _js(path)}")
        elif k == "Box":
            # generic rectangle container: optional fill, border, radius, width, height (all
            # bindable); its children are laid out like a Column's
            self.uses_paint = True
            bid = "box_" + re.sub(r"\W", "_", cid)      # unique within a delegate: one id per element
            fill = f"root.paint({self.value(c['fill'], item)})" if "fill" in c else '"transparent"'
            border = f"root.paint({self.value(c['border'], item)})" if "border" in c else '"transparent"'
            props += [f"color: {fill}", f"border.color: {border}", f"border.width: {2 if 'border' in c else 0}",
                      f"radius: Math.min({self.value(c.get('radius', 0), item)}, width / 2, height / 2)",   # clamped: a radius of half the size makes a circle
                      f"implicitWidth: {self.value(c['width'], item) if 'width' in c else f'{bid}.implicitWidth + 24'}",
                      f"implicitHeight: {self.value(c['height'], item) if 'height' in c else f'{bid}.implicitHeight + 20'}"]
            body = [f"{pad}    ColumnLayout {{", f"{pad}        id: {bid}", f"{pad}        anchors.centerIn: parent",
                    f"{pad}        spacing: {2 if 'width' in c and 'height' in c else 10}"] + self.children(c, item, ind + 2) + [f"{pad}    }}"]
            qtype = "Rectangle"
        elif k == "TextField":
            # an opaque leaf: the toolkit's text input. It shows `model` (the binding) and sends
            # its action when the text differs from it, so a change that comes from the model
            # (a file loaded, an undo) is shown but never sent back.
            multi = c.get("textFieldType") == "longText"
            qtype = "TextArea" if multi else "TextField"
            if item is not None:
                raise ValueError(f"{cid}: a TextField inside a list template is not supported")
            oname = self.prefix + (cid if self.target is None else f"{self.target}.{cid}")
            ev = c["action"]["event"]
            field = next(key for key, v in (ev.get("context") or {}).items() if is_value(v))
            t = c.get("text", "")
            model = f"String({self.value(t, item)} ?? \"\")" if isinstance(t, dict) else _js(str(t))
            oexpr = f"root.target + {_js('.' + cid)}" if self.dynamic() else _js(oname)
            props += [f"objectName: {oexpr}",
                      f"property string model: {model}",
                      "Component.onCompleted: text = model",
                      "onModelChanged: if (text !== model) text = model",
                      f"onTextChanged: if (text !== model) {self.send_call(ev, item)}",
                      "selectByMouse: true", "font.pixelSize: 15",
                      'background: Rectangle { color: parent.enabled ? "#ffffff" : "#efe9f1"; border.color: parent.activeFocus ? "#7b4f9d" : "#c9bccf"; radius: 4 }']
            if "width" in c:
                props.append(f"Layout.preferredWidth: {self.value(c['width'], item)}")
            if multi:
                props += [f"Layout.preferredHeight: {self.value(c.get('height', 240), item)}", "wrapMode: TextEdit.Wrap"]
            if "label" in c:
                props.append(f"placeholderText: {self.value(c['label'], item)}")
            checks = [f"Boolean({self.value(x, item)})" for x in c.get("checks", [])]
            if checks:
                props.append("enabled: " + " && ".join(checks))
            self.clickmap.append({"objectName": oname, "event": ev["name"], "context": ev.get("context") or {},
                                  "target": self.target, "input": field})
        elif k == "Canvas":
            qtype, props, body = self.canvas(cid, c, item, ind, props)
        elif k == "Button":
            qtype = "Button"
            oname = self.prefix + (cid if self.target is None else f"{self.target}.{cid}")
            # a button of a replicated child: its objectName carries the instance ("Board[3].start");
            # a button in a list template: the values it sends, in key order ('removeRow{"id":3}'), so a
            # replay finds the one for an item
            ev0 = (c.get("action") or {}).get("event") or {}
            bound = item is not None and ev0.get("context")
            oexpr = f"root.target + {_js('.' + cid)}" if self.dynamic() else _js(oname)
            if bound:
                ctx = ev0["context"]
                oexpr += " + JSON.stringify({" + ", ".join(f"{_js(k)}: {self.value(ctx[k], item)}" for k in sorted(ctx)) + "})"
            props.append(f"objectName: {oexpr}")
            props.append("focusPolicy: Qt.NoFocus")       # keys stay with the window (see keys_item)
            checks = [f"Boolean({self.value(x, item)})" for x in c.get("checks", [])]
            if checks:
                props.append("enabled: " + " && ".join(checks))
            ev = (c.get("action") or {}).get("event")
            rel = (c.get("release") or {}).get("event")
            if ev:
                # with `release`: the button is held down (pressed / released, as on a watch)
                phases = [("press", ev, ["onPressed"]), ("release", rel, ["onReleased", "onCanceled"])] if rel \
                    else [("click", ev, ["onClicked"])]
                for phase, e, handlers in phases:
                    call = self.send_call(e, item)
                    props += [f"{h}: {call}" for h in handlers]
                    if item is None:
                        self.clickmap.append({"objectName": oname, "event": e["name"], "context": e.get("context") or {},
                                              "target": self.target, **({"phase": phase} if rel else {})})
                    elif bound and not rel:
                        self.clickmap.append({"objectName": oname, "event": e["name"], "context": "bound",
                                              "target": self.target})
                    if c.get("key") and item is None and self.target is None:
                        self.keys.append((c["key"].upper(), phase, call))
            if c.get("variant") == "primary":
                props.append("highlighted: true")
            if c.get("variant") == "borderless":
                props.append("flat: true")
            child = self.comps.get(c.get("child"))
            if child and child["component"] == "Text" and "text" in child and not isinstance(child["text"], dict):
                props.append(f"text: {_js(child['text'])}")
            elif child and child["component"] == "Text" and "color" not in child:
                # a bound or formatted label: the button's own text, so the button sizes to it
                t = child.get("text", "")
                props.append("text: " + (self.fmt(child["formatString"], item) if "formatString" in child
                                         else f"String({self.value(t, item)} ?? \"\")"))
            elif child:
                inner = self.node(c["child"], item, ind + 2, layout=False).replace(
                    "{", "{\n" + "    " * (ind + 3) + "anchors.centerIn: parent", 1)
                props += ["padding: 6", "implicitWidth: 46", "implicitHeight: 46", "opacity: enabled ? 1 : 0.35"]
                body = [f"{pad}    contentItem: Item {{",
                        f"{pad}        implicitWidth: 30",
                        f"{pad}        implicitHeight: 30",
                        inner, f"{pad}    }}"]
        else:
            raise ValueError(f"no QML mapping for component '{k}'")
        lines = [f"{pad}{qtype} {{"] + [f"{pad}    {p}" for p in props] + body + [f"{pad}}}"]
        return "\n".join(lines)

    def canvas(self, cid, c, item, ind, props):
        """Canvas: positioned rectangles and ellipses from a list, bottom to top, and the pointer as
        events. pointer(phase, x, y) sends press / move / release with {x, y}; the mouse calls it,
        and a replay calls it by setting `poke` (clickmap context "pointer")."""
        self.uses_paint = True
        pad = "    " * ind
        sh = c["shapes"]
        var = f"it{ind}"
        v = lambda key, dflt: self.value(sh[key], var) if key in sh else _js(dflt)  # noqa: E731
        oname = self.prefix + (cid if self.target is None else f"{self.target}.{cid}")
        oexpr = f"root.target + {_js('.' + cid)}" if self.dynamic() else _js(oname)
        calls = []
        for phase in ("press", "move", "release"):
            ev = (c.get(phase) or {}).get("event")
            if not ev:
                continue
            call = self.send_call({"name": ev["name"], "context": {}}, item).replace(
                "{}", '{"x": Math.round(x), "y": Math.round(y)}')
            calls.append(f'if (phase === {_js(phase)}) {call}')
            if item is None:
                self.clickmap.append({"objectName": oname, "event": ev["name"], "context": "pointer",
                                      "pointer": phase, "target": self.target})
        bg = f"root.paint({self.value(c['background'], item)})" if "background" in c else '"white"'
        props += [f"objectName: {oexpr}",
                  f"implicitWidth: {self.value(c.get('width', 400), item)}",
                  f"implicitHeight: {self.value(c.get('height', 300), item)}",
                  f"color: {bg}", 'border.color: "#d9cfe0"', "border.width: 1", "clip: true",
                  "property var poke: null        // set by a replay: {phase, x, y, n}",
                  "onPokeChanged: if (poke) pointer(poke.phase, poke.x, poke.y)",
                  "function pointer(phase, x, y) { " + "; else ".join(calls) + " }"]
        # each shape: an outer shape in the stroke colour and an inner one in the fill colour, inset
        # by the stroke width; an ellipse is a circle of the box's width, stretched to its height
        shape = lambda name, inset, colour: [  # noqa: E731
            f"{pad}            Rectangle {{  // {name}",
            f"{pad}                id: {name}_{re.sub(r'\W', '_', cid)}",
            f"{pad}                x: {inset}; y: {inset}",
            f"{pad}                width: Math.max(0, parent.width - 2 * {inset})",
            f"{pad}                readonly property real h: Math.max(0, parent.height - 2 * {inset})",
            f"{pad}                height: parent.round ? width : h",
            f"{pad}                radius: parent.round ? width / 2 : 0",
            f"{pad}                color: {colour}",
            f"{pad}                transform: Scale {{ yScale: {name}_{re.sub(r'\W', '_', cid)}.parent.round && "
            f"{name}_{re.sub(r'\W', '_', cid)}.width > 0 ? {name}_{re.sub(r'\W', '_', cid)}.h / {name}_{re.sub(r'\W', '_', cid)}.width : 1 }}",
            f"{pad}            }}"]
        body = [f"{pad}    Repeater {{",
                f"{pad}        model: {self.path(sh['path'], item)} || []",
                f"{pad}        delegate: Item {{",
                f"{pad}            required property var modelData",
                f"{pad}            readonly property var {var}: modelData",
                f"{pad}            readonly property bool round: String({v('kind', 'rect')}) === \"ellipse\"",
                f"{pad}            readonly property real line: Number({v('strokeWidth', 1)})",
                f"{pad}            x: {v('x', 0)}; y: {v('y', 0)}; width: {v('w', 0)}; height: {v('h', 0)}"]
        body += shape("stroke", "0", f"root.paint({v('stroke', '#1a1a1a')})")
        body += shape("fill", "parent.line", f"root.paint({v('fill', '#ffffff')})")
        body += [f"{pad}        }}", f"{pad}    }}",
                 f"{pad}    MouseArea {{",
                 f"{pad}        anchors.fill: parent",
                 f"{pad}        preventStealing: true          // a drag is the canvas's, not the scroll view's",
                 f"{pad}        onPressed: (m) => parent.pointer(\"press\", m.x, m.y)",
                 f"{pad}        onPositionChanged: (m) => parent.pointer(\"move\", m.x, m.y)   // only while pressed",
                 f"{pad}        onReleased: (m) => parent.pointer(\"release\", m.x, m.y)",
                 f"{pad}        onCanceled: parent.pointer(\"release\", mouseX, mouseY)   // a lost grab ends the gesture too",
                 f"{pad}    }}"]
        return "Rectangle", props, body

    def children(self, c, item, ind, staged=False):
        ch = c.get("children")
        pad = "    " * ind
        if isinstance(ch, list):
            return [self.node(x, item, ind, staged=staged) for x in ch]
        if isinstance(ch, dict):
            model = self.path(ch["path"], item)
            var = f"it{ind}"          # unique name per nesting level
            out = [f"{pad}Repeater {{", f"{pad}    model: {model} || []",
                   f"{pad}    delegate: " + self.node(ch["componentId"], var, ind + 1, staged=staged).lstrip()
                   .replace("{", f"{{\n{pad}        required property var modelData\n{pad}        readonly property var {var}: modelData", 1),
                   f"{pad}}}"]
            if c.get("placeholder"):
                out.append(f"{pad}Text {{ visible: ({model} || []).length === 0; text: {_js(c['placeholder'])}; "
                           f'color: "#8a7a92"; font.italic: true; Layout.alignment: Qt.AlignHCenter }}')
            return out
        return []

    def paint_fn(self):
        """paint(c): a colour value of Box or Text, "#rrggbb" or a palette name."""
        if not self.uses_paint:
            return ""
        cmap = ", ".join(f"{_js(k)}: {_js(v)}" for k, v in COLOURS.items())
        return ("\n    function paint(c) { return (typeof c === \"string\" && c.startsWith(\"#\")) ? c : "
                f"(({{{cmap}}})[c] || \"transparent\") }}")

    def component_file(self, own_bridge=False):
        """A child view as its own QML type: an Item with a `vm` property. own_bridge: the view
        of a separate component (a simulator panel), whose buttons send through its `bridge`."""
        body = self.node(self.view["root"], None, 1, layout=False).replace("{", "{\n        id: body", 1)
        extra = "    property QtObject bridge: null\n" if own_bridge else ""
        return f"""// Generated by rcm gen-qml from the neutral view of {self.d.name}. Do not edit; regenerate.
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {{
    id: root
    property var vm: null
    property string target: ""          // this component's path, for sendTo ("Workout", "Board[3]")
{extra}    implicitWidth: body.implicitWidth
    implicitHeight: body.implicitHeight{self.paint_fn()}
{body}
}}
"""

    def all_files(self):
        """(file name, text) for every child view, depth first; and the merged click map."""
        files, cmap = [], list(self.clickmap)
        for tname, child in self.embeds:
            files.append((f"{tname}.qml", child.component_file()))
            sub, subc = child.all_files()
            files += sub
            cmap += subc
        return files, cmap

    def window(self, title, sim=None):
        """sim: the type name of a simulator panel (live apps), shown at the right when the host
        sets `simBridge`; replays set it to null and see the plain HMI."""
        if sim:
            return self.window_with_sim(title, sim)
        root = self.node(self.view["root"], None, 3)
        return f"""// Generated by rcm gen-qml from the neutral view. Do not edit; regenerate.
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {{
    id: root
    width: 420
    height: 680
    visible: true
    title: {_js(title)}
    color: "#f6f1f7"
    property var vm: bridge ? bridge.vm : ({{}}){self.paint_fn()}{self.keys_item(1)}

    ScrollView {{
        anchors.fill: parent
        contentWidth: availableWidth
        ColumnLayout {{
            width: parent.width
            Item {{ implicitHeight: 16 }}
{root}
        }}
    }}
}}
"""

    def window_with_sim(self, title, sim):
        root = self.node(self.view["root"], None, 4)
        return f"""// Generated by rcm gen-qml from the neutral view, with a simulator panel. Do not edit; regenerate.
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {{
    id: root
    width: simBridge ? 800 : 420
    height: 680
    visible: true
    title: {_js(title)}
    color: "#f6f1f7"
    property var vm: bridge ? bridge.vm : ({{}}){self.paint_fn()}{self.keys_item(1)}

    RowLayout {{
        anchors.fill: parent
        spacing: 0
        ScrollView {{
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: availableWidth
            ColumnLayout {{
                width: parent.width
                Item {{ implicitHeight: 16 }}
{root}
            }}
        }}
        Rectangle {{                         // the simulated environment: not part of the HMI
            visible: !!simBridge
            Layout.preferredWidth: 380
            Layout.fillHeight: true
            color: "#e6eeeb"
            border.color: "#c5d3ce"
            ScrollView {{
                anchors.fill: parent
                contentWidth: availableWidth
                ColumnLayout {{
                    width: parent.width
                    Item {{ implicitHeight: 16 }}
                    {sim} {{
                        Layout.alignment: Qt.AlignHCenter
                        vm: simBridge ? simBridge.vm : null
                        bridge: simBridge
                    }}
                }}
            }}
        }}
    }}
}}
"""


MAIN_PY = '''"""Generated launcher. Run:  python3 main.py   (or --replay SCRIPT --golden TRACE for the conformance test)"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[{up}]))          # the repository root, for the rcm package

from rcm.hosts.qt_host import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(spec=HERE / {spec!r}, qml=HERE / "Main.qml", clickmap=HERE / "clickmap.json", argv=sys.argv[1:]{sim}))
'''


def sim_files(d, sim_path, view_name="neutral"):
    """The simulator of a live app: its definition, its panel (SimView.qml-like type) and click map."""
    from .loopback import check_mirror
    sd = ComponentDef(Path(sim_path).resolve())
    errs = check_mirror(d, sd)
    sview = load_views(sd)[view_name]
    errs += validate_view(sd, sview)
    if errs:
        raise SystemExit("simulator is not valid:\n  " + "\n  ".join(errs))
    g = QmlGen(sview, sd, bridge="root.bridge", prefix="sim.")
    tname = f"{sd.name}View"
    text = g.component_file(own_bridge=True)
    files, cmap = g.all_files()
    return sd, tname, [(f"{tname}.qml", text)] + files, cmap


def generate(spec_path, view_name, out_dir, sim=None, native=None):
    """native: a JSON file mapping user-defined view components to hand-written QML types,
    {"Peg": {"type": "Peg", "file": "Peg.qml"}} (file relative to the mapping); those are not
    expanded but drawn by the given type, which declares a property per input and a signal per event."""
    spec_path = Path(spec_path).resolve()
    d = ComponentDef(spec_path)
    view = load_views(d)[view_name]
    errs = validate_view(d, view)          # always on the fully expanded view
    if errs:
        raise SystemExit("view is not valid:\n  " + "\n  ".join(errs))
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    nmap = {}
    if native:
        import shutil
        from .view import expand, view_file
        npath = Path(native).resolve()
        nmap = {k: v for k, v in json.loads(npath.read_text()).items() if not k.startswith("$")}
        f = view_file(d, view_name)
        xerrs = []
        view = expand(json.loads(f.read_text()), f.parent, xerrs, keep=frozenset(nmap))
        if xerrs:
            raise SystemExit("view is not valid:\n  " + "\n  ".join(xerrs))
        from .view import load_definitions
        defs = load_definitions(json.loads(f.read_text()).get("imports"), f.parent, xerrs)
        for name, spec in nmap.items():
            src = (npath.parent / spec["file"]).read_text()
            dfn = defs.get(name)
            if dfn is None:
                raise SystemExit(f"--native: the view does not import a view component '{name}'")
            # the QML type's interface must be the definition's: a property per input, a signal per event
            missing = [i for i in (dfn.get("inputs") or {}) if not re.search(rf"\bproperty\s+\S+\s+{i}\b", src)]
            missing += [f"signal {e}" for e in (dfn.get("events") or []) if not re.search(rf"\bsignal\s+{e}\b", src)]
            if missing:
                raise SystemExit(f"--native: {spec['file']} lacks {', '.join(missing)} of {name}")
            shutil.copy(npath.parent / spec["file"], out / Path(spec["file"]).name)
    g = QmlGen(view, d, native=nmap)
    sim_t = None
    if sim:
        sd, sim_t, sfiles, scmap = sim_files(d, sim)
        for name, text in sfiles:
            (out / name).write_text(text)
        (out / "sim-clickmap.json").write_text(json.dumps(scmap, indent=1))
    (out / "Main.qml").write_text(g.window(d.name, sim_t))
    files, cmap = g.all_files()
    for name, text in files:
        (out / name).write_text(text)
    (out / "clickmap.json").write_text(json.dumps(cmap, indent=1))
    import os
    root = Path(__file__).resolve().parent.parent
    spec_rel = os.path.relpath(spec_path, out)
    up = len(out.relative_to(root).parts) - 1
    sim_arg = ""
    if sim:
        sim_arg = f", sim=HERE / {os.path.relpath(Path(sim).resolve(), out)!r}, sim_clickmap=HERE / \"sim-clickmap.json\""
    (out / "main.py").write_text(MAIN_PY.format(spec=spec_rel, up=up, sim=sim_arg))
    return out
