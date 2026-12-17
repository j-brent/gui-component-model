"""Generator: spec + neutral view -> C++/QML app (CMake project).

python3 -m rcm gen-cpp SPEC.yaml VIEW OUT_DIR

Per app it writes:
  Main.qml, <Child>View.qml, clickmap.json   the same QML generator as the Python target
  generated/<comp>_spec.cpp       per component of the tree: statechart tables + CEL bodies translated to C++
  generated/<comp>_native.hpp     per component: declarations the implementer must provide (functions without a C++ body)
  main.cpp, CMakeLists.txt
Shared, written once: rcm/hosts/cpp/{engine,host}.{hpp,cpp}, support.hpp.
Native bodies live next to the spec: specs/<name>/native/<name>.cpp.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .cel_cpp import Translator, Unsupported, checked_ast, cpp_name
from .gen_qml import QmlGen
from .runtime import ComponentDef
from .view import load_views, validate_view

ROOT = Path(__file__).resolve().parent.parent


def _q(s):
    return json.dumps(s)


def _json_obj(v):
    return f'QJsonDocument::fromJson(R"json({json.dumps(v)})json").object()'


class CppGen:
    """Tables and function bodies for one component (namespace <component name, lower case>)."""
    def __init__(self, d: ComponentDef):
        if not d.types:
            raise SystemExit(f"{d.name}: the C++ target needs a typed spec (types: proto ...)")
        self.d = d
        self.ns = d.name.lower()
        self.pkg = d.types.package
        self.idx = {}
        order = sorted(d.nodes.values(), key=lambda n: n.order)
        for i, n in enumerate(order):
            self.idx[n.name] = i
        self.order = order
        self.native, self.bodies, self.report = [], [], []
        self.props_type = d.spec.get("props") if isinstance(d.spec.get("props"), str) else None

    def msg(self, name):
        return self.d.types.cls(name).DESCRIPTOR

    def cpp_t(self, name):
        return cpp_name(self.msg(name).full_name)

    # ---- functions
    def functions(self):
        rec = self.msg(self.d.record)
        for name, f in self.d.contracts.items():
            ins = f.get("in") or {}
            kind = f.get("kind")
            if kind not in ("guard", "action", "payload", "key"):
                raise SystemExit(f"{self.d.name}.{name}: kind '{kind}' not supported by the C++ target")
            out_t = f.get("out")
            if kind == "payload" and not out_t:
                raise SystemExit(f"{self.d.name}.{name}: a payload function needs `out` (its message type) for the C++ target")
            for k in ins:
                if k not in ("d", "ev", "props", "state", "item", "key"):
                    raise SystemExit(f"{self.d.name}.{name}: unknown input '{k}' (use d, ev, props, state, item or key)")
            msgs = {k: v for k, v in ins.items() if k not in ("state", "key")}
            descs = {k: self.msg(v) for k, v in msgs.items()}
            for k in ("state", "key"):
                if k in ins:
                    descs[k] = None
            body, why = None, None
            if name in self.d.compiled:
                try:
                    ast = checked_ast(self.d.compiled[name])
                    tr = Translator(descs, self.d.nodes)
                    body = (tr.guard(ast) if kind == "guard" else tr.action(ast, rec) if kind == "action"
                            else tr.key(ast) if kind == "key" else tr.payload(ast, self.msg(out_t)))
                except Unsupported as e:
                    why = str(e)
            else:
                why = "no cel body"
            unpack = "".join(f"    [[maybe_unused]] const auto& {k} = rcm::as<{self.cpp_t(v)}>(c_.{k});\n" for k, v in msgs.items())
            if "key" in ins:
                unpack += "    [[maybe_unused]] const std::string& key = c_.key;\n"
            if kind == "guard":
                sig, pre, post = f"bool {name}(const rcm::Ctx& c_)", "", ""
            elif kind == "key":
                sig, pre, post = f"std::string {name}(const rcm::Ctx& c_)", "", ""
            elif kind == "action":
                sig = f"void {name}(rcm::Msg& out_, const rcm::Ctx& c_)"
                pre, post = f"    auto& out = static_cast<{self.cpp_t(self.d.record)}&>(out_);\n", ""
            else:
                sig = f"QJsonObject {name}(const rcm::Ctx& c_)"
                pre, post = f"    {self.cpp_t(out_t)} out;\n", "\n    return rcm::toJson(out);"
            if body is not None:
                self.bodies.append(f"{sig} {{\n{pre}{unpack}{body}{post}\n}}")
                self.report.append((name, "cel → C++"))
                continue
            # forward to a typed native function the implementer writes
            typed = [f"const {self.cpp_t(v)}& {k}" if k not in ("state", "key") else
                     "const rcm::Ctx& state" if k == "state" else "const std::string& key" for k, v in ins.items()]
            args = [k if k != "state" else "c_" for k in ins]
            if kind in ("guard", "key"):
                tsig = f"{'bool' if kind == 'guard' else 'std::string'} {name}({', '.join(typed)})"
                call = f"    return native::{name}({', '.join(args)});"
            else:
                out_cpp = self.cpp_t(self.d.record if kind == "action" else out_t)
                tsig = f"void {name}({', '.join([f'{out_cpp}& out'] + typed)})"
                call = f"    native::{name}({', '.join(['out'] + args)});"
            contract = f.get("contract", "").strip()
            if kind == "payload":
                contract += f"\n(payload: fill `out`, a fresh {out_t})"
            self.native.append((name, tsig, contract))
            self.bodies.append(f"{sig} {{\n{pre}{unpack}{call}{post}\n}}")
            self.report.append((name, f"native C++ ({why})"))

    # ---- statechart tables
    def cond(self, c):
        if isinstance(c, str):
            return f"rcm::Cond{{rcm::Cond::Fn, fn::{c}, -1, {{}}, {{}}}}"
        (k, v), = c.items()
        if k == "in":
            if "/" in v:
                return f"rcm::Cond{{rcm::Cond::In, {{}}, -1, {{}}, {_q(v)}}}"
            return f"rcm::Cond{{rcm::Cond::In, {{}}, {self.idx[v]}, {{}}, {{}}}}"
        kids = v if isinstance(v, list) else [v]
        kk = {"all": "All", "any": "Any", "not": "Not", "implies": "Implies"}[k]
        return f"rcm::Cond{{rcm::Cond::{kk}, {{}}, -1, {{{', '.join(self.cond(x) for x in kids)}}}, {{}}}}"

    def _with(self, a):
        w = a.get("with")
        if isinstance(w, str):
            return f" x.payload = fn::{w};"
        return f" x.literal = {_json_obj(w)};" if w else ""

    def action(self, a):
        pre = "[]{ rcm::Action x;"
        if isinstance(a, str):
            return f"{pre} x.kind = rcm::Action::Fn; x.fn = fn::{a}; return x; }}()"
        if "emit" in a:
            port, cmd = a["emit"].split(".", 1)
            return f"{pre} x.kind = rcm::Action::Emit; x.port = {_q(port)}; x.cmd = {_q(cmd)};{self._with(a)} return x; }}()"
        if "raise" in a:
            return f"{pre} x.kind = rcm::Action::Raise; x.event = {_q(a['raise'])};{self._with(a)} return x; }}()"
        if "output" in a:
            return f"{pre} x.kind = rcm::Action::Output; x.event = {_q(a['output'])};{self._with(a)} return x; }}()"
        if "tell" in a:
            key = f" x.key = fn::{a['key']};" if "key" in a else ""
            return (f"{pre} x.kind = rcm::Action::Tell; x.state = {self.idx[a['tell']]}; x.event = {_q(a['event'])};"
                    f"{key}{self._with(a)} return x; }}()")
        if "clear" in a:
            return f"{pre} x.kind = rcm::Action::Clear; x.state = {self.idx[a['clear']]}; return x; }}()"
        raise SystemExit(f"action {a} is not supported by the C++ target")

    def branch(self, b, ms=0):
        acts = b.get("do")
        acts = acts if isinstance(acts, list) else ([acts] if acts else [])
        cond = self.cond(b["if"]) if "if" in b else "rcm::Cond{}"
        tgt = self.idx[b["to"]] if "to" in b else -1
        hist = ", true" if b.get("history") else ""
        return f"rcm::Branch{{{cond}, {{{', '.join(self.action(x) for x in acts)}}}, {tgt}, {ms}{hist}}}"

    def tables(self):
        out = []
        for i, n in enumerate(self.order):
            kind = {"atomic": "Atomic", "xor": "Xor", "and": "And"}[n.kind]
            par = self.idx[n.parent.name] if n.parent else -1
            ini = self.idx[n.initial] if n.initial else -1
            kids = ", ".join(str(self.idx[c.name]) for c in n.children)
            lines = [f"    {{ rcm::State s; s.name = {_q(n.name)}; s.parent = {par}; s.depth = {n.depth}; s.order = {n.order};",
                     f"      s.kind = rcm::State::{kind}; s.initial = {ini}; s.children = {{{kids}}};"]
            if n.history:
                lines.append(f"      s.history = rcm::State::{n.history.capitalize()};")
            if n.entry:
                lines.append(f"      s.entry = {{{', '.join(self.action(a) for a in n.entry)}}};")
            if n.exit:
                lines.append(f"      s.exit = {{{', '.join(self.action(a) for a in n.exit)}}};")
            if n.after:
                lines.append(f"      s.after = {{{', '.join(self.branch(b, b['ms']) for b in n.after)}}};")
            if n.always:
                lines.append(f"      s.always = {{{', '.join(self.branch(b) for b in n.always)}}};")
            for ev, bs in n.on.items():
                lines.append(f"      s.on[{_q(ev)}] = {{{', '.join(self.branch(b) for b in bs)}}};")
            if n.component:
                child = self.d.children_defs[n.component].name.lower()
                lines.append(f"      s.component = std::make_shared<rcm::Spec>({child}::build_spec());")
                if n.props:
                    lines.append(f"      s.props = fn::{n.props};")
                if n.replicate:
                    r = n.replicate
                    lines.append(f"      s.replicate = true; s.over = {_q(r['over'])}; s.keyField = {_q(r['key'])};"
                                 + (f" s.itemProps = fn::{r['props']};" if "props" in r else ""))
            lines.append("      spec.states.push_back(std::move(s)); }")
            out += lines
        return "\n".join(out)

    def message_types(self):
        d = self.d
        types = {k: self.cpp_t(v) for k, v in d.msg_types.items()}
        # an output of a nested component arrives here as the event "<State>.<output>"
        for n in d.nodes.values():
            if n.component:
                cd = d.children_defs[n.component]
                for o, t in (cd.spec.get("outputs") or {}).items():
                    if isinstance(t, str):
                        types[f"{n.name}.{o}"] = cpp_name(cd.types.cls(t).DESCRIPTOR.full_name)
        return "\n".join(f"    spec.messageTypes[{_q(k)}] = &{v}::default_instance();" for k, v in sorted(types.items()))

    def spec_cpp(self, proto_header):
        d = self.d
        accepted = sorted(d.events | d.port_events)
        inv = "\n".join(f"    spec.invariants.push_back({{{_q(k)}, {self.cond(v)}}});" for k, v in d.invariants.items())
        inv += "".join(f"\n    spec.derived.push_back({{{_q(k)}, fn::{v}}});" for k, v in d.derived.items())
        if any(n.history for n in d.nodes.values()):
            inv += "\n    spec.usesHistory = true;"
        kids = sorted({cd.name.lower() for cd in d.children_defs.values()})
        fwd = "".join(f"namespace {k} {{ rcm::Spec build_spec(); }}\n" for k in kids)
        props = f"\n    spec.props = &{self.cpp_t(self.props_type)}::default_instance();" if self.props_type else ""
        return f"""// Generated by rcm gen-cpp from {d.path.name}. Do not edit; regenerate.
#include <QJsonDocument>
#include "engine.hpp"
#include "support.hpp"
#include "{proto_header}"
#include "{self.ns}_native.hpp"

{fwd}namespace {self.ns}::fn {{
{chr(10).join(self.bodies)}
}}  // namespace {self.ns}::fn

namespace {self.ns} {{
rcm::Spec build_spec() {{
    using namespace {self.ns};
    rcm::Spec spec;
    spec.component = {_q(d.name)};
    spec.record = &{self.cpp_t(d.record)}::default_instance();{props}
    spec.dataInit = {_json_obj(d.data_init)};
{self.message_types()}
    spec.viewEvents = {{{', '.join(_q(e) for e in sorted(d.events))}}};
    spec.accepted = {{{', '.join(_q(e) for e in accepted)}}};
{self.tables()}
{inv}
    return spec;
}}
}}  // namespace {self.ns}
"""

    def native_hpp(self, proto_header):
        decls = "\n\n".join(f"// {c.replace(chr(10), chr(10) + '// ')}\n{sig};" for _, sig, c in self.native)
        return f"""// Generated by rcm gen-cpp. The implementer provides these in specs/<name>/native/*.cpp:
// they are the functions of {self.d.name} that have no CEL body the generator could translate.
#pragma once
#include "engine.hpp"
#include "{proto_header}"

namespace {self.ns}::native {{
{decls}
}}  // namespace {self.ns}::native
"""


CMAKE = """# Generated by rcm gen-cpp. Do not edit; regenerate.
cmake_minimum_required(VERSION 3.21)
project({target} LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_AUTOMOC ON)
find_package(Qt6 REQUIRED COMPONENTS Quick Gui Qml)

# Protobuf: libprotobuf for the target, protoc (3.21) for the host.
if(EMSCRIPTEN)
    # WebAssembly: no system libprotobuf, so build it from source, matching the host protoc.
    include(FetchContent)
    set(protobuf_BUILD_TESTS OFF CACHE BOOL "" FORCE)
    set(protobuf_BUILD_PROTOC_BINARIES OFF CACHE BOOL "" FORCE)
    set(protobuf_WITH_ZLIB OFF CACHE BOOL "" FORCE)
    set(protobuf_INSTALL OFF CACHE BOOL "" FORCE)
    FetchContent_Declare(protobuf
        URL https://github.com/protocolbuffers/protobuf/releases/download/v21.12/protobuf-cpp-3.21.12.tar.gz)
    FetchContent_MakeAvailable(protobuf)
    find_program(PROTOC protoc REQUIRED)
else()
    find_package(Protobuf REQUIRED)
    set(PROTOC protobuf::protoc)
endif()

set(RCM_HOST {host})
set(PROTO {proto})
get_filename_component(PROTO_DIR ${{PROTO}} DIRECTORY)
get_filename_component(PROTO_NAME ${{PROTO}} NAME_WE)
set(PROTO_SRCS ${{CMAKE_CURRENT_BINARY_DIR}}/${{PROTO_NAME}}.pb.cc ${{CMAKE_CURRENT_BINARY_DIR}}/${{PROTO_NAME}}.pb.h)
add_custom_command(OUTPUT ${{PROTO_SRCS}}
    COMMAND ${{PROTOC}} --cpp_out=${{CMAKE_CURRENT_BINARY_DIR}} -I ${{PROTO_DIR}} ${{PROTO}}
    DEPENDS ${{PROTO}})

qt_add_executable({target}
    main.cpp
    {specs}
    {natives}
    ${{RCM_HOST}}/engine.cpp
    ${{RCM_HOST}}/host.cpp
    ${{RCM_HOST}}/host.hpp
    ${{PROTO_SRCS}})
# The views are compiled in as resources (WebAssembly has no file system): loaded as qrc:/Main.qml;
# the views of nested components sit next to it, so Main.qml finds them as types.
qt_add_resources({target} view PREFIX / FILES {qml})
target_include_directories({target} PRIVATE ${{RCM_HOST}} ${{CMAKE_CURRENT_BINARY_DIR}} generated)
target_link_libraries({target} PRIVATE Qt6::Quick Qt6::Gui Qt6::Qml protobuf::libprotobuf)
"""

MAIN = """// Generated by rcm gen-cpp. Do not edit; regenerate.
#include <algorithm>
#include <random>
#include "host.hpp"

namespace {comp} {{ rcm::Spec build_spec(); }}

int main(int argc, char** argv) {{
    std::map<std::string, rcm::Adapter> adapters;
    // Random port: one adapter, the same for every app that declares it.
    adapters["Random"] = [](const std::string& cmd, const QJsonObject& p) {{
        static std::mt19937 rng{{std::random_device{{}}()}};
        std::vector<std::pair<std::string, QJsonObject>> out;
        if (cmd == "draw") {{
            QJsonArray v;
            std::uniform_int_distribution<int> pick(0, p.value("of").toInt() - 1);
            for (int i = 0; i < p.value("n").toInt(); ++i) v.append(pick(rng));
            out.push_back({{"drawn", QJsonObject{{{{"values", v}}}}}});
        }}
        if (cmd == "shuffle") {{     // shuffle{{n}} -> shuffled{{order: a permutation of 0..n-1}}
            std::vector<int> order(p.value("n").toInt());
            for (size_t i = 0; i < order.size(); ++i) order[i] = int(i);
            std::shuffle(order.begin(), order.end(), rng);
            QJsonArray v;
            for (int x : order) v.append(x);
            out.push_back({{"shuffled", QJsonObject{{{{"order", v}}}}}});
        }}
        return out;
    }};
    return rcm::runApp(argc, argv, {comp}::build_spec(), adapters, "qrc:/Main.qml");
}}
"""


def _tree(d, seen=None):
    """Every component definition of the tree, the top one first, each once."""
    seen = seen if seen is not None else {}
    if d.name not in seen:
        seen[d.name] = d
        for cd in d.children_defs.values():
            _tree(cd, seen)
    return list(seen.values())


def generate(spec_path, view_name, out_dir, sim=None):
    """sim: path of a simulator component (live mode: looped to the app's ports, with its panel)."""
    spec_path = Path(spec_path).resolve()
    d = ComponentDef(spec_path)
    view = load_views(d)[view_name]
    errs = validate_view(d, view)
    if errs:
        raise SystemExit("view is not valid:\n  " + "\n  ".join(errs))
    out = Path(out_dir).resolve()
    (out / "generated").mkdir(parents=True, exist_ok=True)
    q = QmlGen(view, d)
    sd, sim_t, sim_qml = None, None, []
    if sim:
        from .gen_qml import sim_files
        sd, sim_t, sim_qml, scmap = sim_files(d, sim)
        (out / "sim-clickmap.json").write_text(json.dumps(scmap, indent=1))
    (out / "Main.qml").write_text(q.window(d.name, sim_t))
    qml_files, cmap = q.all_files()
    qml_files = qml_files + sim_qml
    for name, text in qml_files:
        (out / name).write_text(text)
    (out / "clickmap.json").write_text(json.dumps(cmap, indent=1))
    comps = _tree(d) + ([sd] if sd else [])
    protos = {(cd.path.parent / cd.spec["types"]["proto"]).resolve() for cd in comps if cd.types}
    if len(protos) != 1:
        raise SystemExit("the C++ target needs all components of the tree (and the simulator) to share one .proto file")
    proto = protos.pop()
    proto_header = proto.stem + ".pb.h"
    report, native, native_dirs, specs = [], [], [], []
    for cd in comps:
        g = CppGen(cd)
        g.functions()
        (out / "generated" / f"{g.ns}_spec.cpp").write_text(g.spec_cpp(proto_header))
        (out / "generated" / f"{g.ns}_native.hpp").write_text(g.native_hpp(proto_header))
        specs.append(f"generated/{g.ns}_spec.cpp")
        prefix = f"{cd.name}." if cd is not d else ""
        if cd is sd and cd.name.lower() in {c.name.lower() for c in comps if c is not sd}:
            raise SystemExit(f"the simulator's name {cd.name} is also a component of the app")
        report += [(prefix + n, how) for n, how in g.report]
        native += [prefix + n for n, _, _ in g.native]
        if g.native and cd.path.parent / "native" not in native_dirs:
            native_dirs.append(cd.path.parent / "native")
    natives = [p for nd in native_dirs for p in sorted(nd.glob("*.cpp"))]
    rel = lambda p: os.path.relpath(p, out)  # noqa: E731
    comp = d.name.lower()
    (out / "CMakeLists.txt").write_text(CMAKE.format(
        target=f"{spec_path.stem}_app", host="${CMAKE_CURRENT_SOURCE_DIR}/" + rel(ROOT / "rcm/hosts/cpp"),
        proto="${CMAKE_CURRENT_SOURCE_DIR}/" + rel(proto),
        specs="\n    ".join(specs),
        natives="\n    ".join("${CMAKE_CURRENT_SOURCE_DIR}/" + rel(p) for p in natives),
        qml=" ".join(["Main.qml"] + [n for n, _ in qml_files])))
    main = MAIN.format(comp=comp)
    if sd:
        ports = ", ".join(_q(p) for p in sorted(sd.ports))
        sns = sd.name.lower()
        main = main.replace(f"namespace {comp} {{ rcm::Spec build_spec(); }}\n",
                            f"namespace {comp} {{ rcm::Spec build_spec(); }}\nnamespace {sns} {{ rcm::Spec build_spec(); }}\n")
        main = main.replace(f'    return rcm::runApp(argc, argv, {comp}::build_spec(), adapters, "qrc:/Main.qml");',
                            f"    // Live mode: the simulator {sd.name} ({sd.path.name}) plays these ports, through the loopback.\n"
                            f"    rcm::Simulator simulator{{{sns}::build_spec(), {{{ports}}}}};\n"
                            f'    return rcm::runApp(argc, argv, {comp}::build_spec(), adapters, "qrc:/Main.qml", std::move(simulator));')
    (out / "main.cpp").write_text(main)
    return out, report, native
