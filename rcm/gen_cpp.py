"""Generator: spec + neutral view -> C++/QML app (CMake project).

python3 -m rcm gen-cpp SPEC.yaml VIEW OUT_DIR

Per app it writes:
  Main.qml, clickmap.json         the same QML generator as the Python target
  generated/<comp>_spec.cpp       statechart tables + CEL bodies translated to C++
  generated/<comp>_native.hpp     declarations the implementer must provide (functions without a C++ body)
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
    def __init__(self, d: ComponentDef):
        if not d.types:
            raise SystemExit("the C++ target needs a typed spec (types: proto ...)")
        self.d = d
        self.pkg = d.types.package
        self.idx = {}
        order = sorted(d.nodes.values(), key=lambda n: n.order)
        for i, n in enumerate(order):
            self.idx[n.name] = i
        self.order = order
        self.native, self.bodies, self.report = [], [], []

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
            descs = {k: self.msg(v) for k, v in ins.items()}
            body, why = None, None
            if name in self.d.compiled:
                try:
                    ast = checked_ast(self.d.compiled[name])
                    tr = Translator(descs)
                    body = tr.guard(ast) if kind == "guard" else tr.action(ast, rec) if kind == "action" else None
                    if body is None:
                        why = f"kind {kind} not translated"
                except Unsupported as e:
                    why = str(e)
            else:
                why = "no cel body"
            unpack = "".join(
                f"    const auto& {k} = static_cast<const {self.cpp_t(v)}&>({'d_' if k == 'd' else '*' + k + '_'});\n"
                for k, v in ins.items())
            if kind == "guard":
                sig = f"bool {name}(const rcm::Msg& d_, const rcm::Msg* ev_)"
            elif kind == "action":
                sig = f"void {name}(rcm::Msg& out_, const rcm::Msg& d_, const rcm::Msg* ev_)"
            else:
                raise SystemExit(f"function {name}: kind '{kind}' not supported by the C++ target yet")
            typed = [f"const {self.cpp_t(v)}& {k}" for k, v in ins.items()]
            if body is not None:
                pre = f"    auto& out = static_cast<{self.cpp_t(self.d.record)}&>(out_);\n" if kind == "action" else ""
                self.bodies.append(f"{sig} {{\n{pre}{unpack}{body}\n}}")
                self.report.append((name, "cel → C++"))
            else:
                # forward to a typed native function the implementer writes
                tsig = (f"bool {name}({', '.join(typed)})" if kind == "guard"
                        else f"void {name}({', '.join([f'{self.cpp_t(self.d.record)}& out'] + typed)})")
                self.native.append((name, tsig, f.get("contract", "").strip()))
                call = ", ".join((["out"] if kind == "action" else []) + list(ins))
                pre = f"    auto& out = static_cast<{self.cpp_t(self.d.record)}&>(out_);\n" if kind == "action" else ""
                ret = "return " if kind == "guard" else ""
                self.bodies.append(f"{sig} {{\n{pre}{unpack}    {ret}native::{name}({call});\n}}")
                self.report.append((name, f"native C++ ({why})"))
        if "ev_" not in "".join(self.bodies):
            pass

    # ---- statechart tables
    def cond(self, c):
        if isinstance(c, str):
            return f"rcm::Cond{{rcm::Cond::Fn, fn::{c}, -1, {{}}}}"
        (k, v), = c.items()
        if k == "in":
            if "/" in v:
                raise SystemExit("invariants into child components are not supported by the C++ target yet")
            return f"rcm::Cond{{rcm::Cond::In, {{}}, {self.idx[v]}, {{}}}}"
        kids = v if isinstance(v, list) else [v]
        kk = {"all": "All", "any": "Any", "not": "Not", "implies": "Implies"}[k]
        return f"rcm::Cond{{rcm::Cond::{kk}, {{}}, -1, {{{', '.join(self.cond(x) for x in kids)}}}}}"

    def action(self, a):
        if isinstance(a, str):
            return f"[]{{ rcm::Action x; x.kind = rcm::Action::Fn; x.fn = fn::{a}; return x; }}()"
        if "emit" in a:
            port, cmd = a["emit"].split(".", 1)
            w = a.get("with")
            if isinstance(w, str):
                raise SystemExit("emit with a payload function is not supported by the C++ target yet")
            return (f"[]{{ rcm::Action x; x.kind = rcm::Action::Emit; x.port = {_q(port)}; x.cmd = {_q(cmd)}; "
                    f"x.literal = {_json_obj(w or {})}; return x; }}()")
        if "raise" in a:
            return f"[]{{ rcm::Action x; x.kind = rcm::Action::Raise; x.event = {_q(a['raise'])}; return x; }}()"
        raise SystemExit(f"action {a} is not supported by the C++ target yet (output/tell need Nest)")

    def branch(self, b, ms=0):
        acts = b.get("do")
        acts = acts if isinstance(acts, list) else ([acts] if acts else [])
        cond = self.cond(b["if"]) if "if" in b else "rcm::Cond{}"
        tgt = self.idx[b["to"]] if "to" in b else -1
        return f"rcm::Branch{{{cond}, {{{', '.join(self.action(x) for x in acts)}}}, {tgt}, {ms}}}"

    def tables(self):
        out = []
        for i, n in enumerate(self.order):
            kind = {"atomic": "Atomic", "xor": "Xor", "and": "And"}[n.kind]
            par = self.idx[n.parent.name] if n.parent else -1
            ini = self.idx[n.initial] if n.initial else -1
            kids = ", ".join(str(self.idx[c.name]) for c in n.children)
            lines = [f"    {{ rcm::State s; s.name = {_q(n.name)}; s.parent = {par}; s.depth = {n.depth}; s.order = {n.order};",
                     f"      s.kind = rcm::State::{kind}; s.initial = {ini}; s.children = {{{kids}}};"]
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
            lines.append("      spec.states.push_back(std::move(s)); }")
            out += lines
        return "\n".join(out)

    def spec_cpp(self, proto_header):
        d = self.d
        types = dict(d.msg_types)
        mt = "\n".join(f"    spec.messageTypes[{_q(k)}] = &{self.cpp_t(v)}::default_instance();" for k, v in sorted(types.items()))
        accepted = sorted(d.events | d.port_events)
        inv = "\n".join(f"    spec.invariants.push_back({{{_q(k)}, {self.cond(v)}}});" for k, v in d.invariants.items())
        return f"""// Generated by rcm gen-cpp from {d.path.name}. Do not edit; regenerate.
#include <QJsonDocument>
#include "engine.hpp"
#include "support.hpp"
#include "{proto_header}"
#include "{d.name.lower()}_native.hpp"

namespace {d.name.lower()}::fn {{
{chr(10).join(self.bodies)}
}}  // namespace {d.name.lower()}::fn

namespace {d.name.lower()} {{
rcm::Spec build_spec() {{
    using namespace {d.name.lower()};
    rcm::Spec spec;
    spec.component = {_q(d.name)};
    spec.record = &{self.cpp_t(d.record)}::default_instance();
    spec.dataInit = {_json_obj(d.data_init)};
{mt}
    spec.viewEvents = {{{', '.join(_q(e) for e in sorted(d.events))}}};
    spec.accepted = {{{', '.join(_q(e) for e in accepted)}}};
{self.tables()}
{inv}
    return spec;
}}
}}  // namespace {d.name.lower()}
"""

    def native_hpp(self, proto_header):
        decls = "\n\n".join(f"// {c.replace(chr(10), chr(10) + '// ')}\n{sig};" for _, sig, c in self.native)
        return f"""// Generated by rcm gen-cpp. The implementer provides these in specs/<name>/native/*.cpp:
// they are the functions of {self.d.name} that have no CEL body the generator could translate.
#pragma once
#include "{proto_header}"

namespace {self.d.name.lower()}::native {{
{decls}
}}  // namespace {self.d.name.lower()}::native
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
    generated/{comp}_spec.cpp
    {natives}
    ${{RCM_HOST}}/engine.cpp
    ${{RCM_HOST}}/host.cpp
    ${{RCM_HOST}}/host.hpp
    ${{PROTO_SRCS}})
# The view is compiled in as a resource (WebAssembly has no file system): loaded as qrc:/Main.qml.
qt_add_resources({target} view PREFIX / FILES Main.qml)
target_include_directories({target} PRIVATE ${{RCM_HOST}} ${{CMAKE_CURRENT_BINARY_DIR}} generated)
target_link_libraries({target} PRIVATE Qt6::Quick Qt6::Gui Qt6::Qml protobuf::libprotobuf)
"""

MAIN = """// Generated by rcm gen-cpp. Do not edit; regenerate.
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
        return out;
    }};
    return rcm::runApp(argc, argv, {comp}::build_spec(), adapters, "qrc:/Main.qml");
}}
"""


def generate(spec_path, view_name, out_dir):
    spec_path = Path(spec_path).resolve()
    d = ComponentDef(spec_path)
    view = load_views(d)[view_name]
    errs = validate_view(d, view)
    if errs:
        raise SystemExit("view is not valid:\n  " + "\n  ".join(errs))
    out = Path(out_dir).resolve()
    (out / "generated").mkdir(parents=True, exist_ok=True)
    q = QmlGen(view)
    (out / "Main.qml").write_text(q.window(d.name))
    (out / "clickmap.json").write_text(json.dumps(q.clickmap, indent=1))
    g = CppGen(d)
    g.functions()
    proto = (spec_path.parent / d.spec["types"]["proto"]).resolve()
    proto_header = proto.stem + ".pb.h"
    comp = d.name.lower()
    (out / "generated" / f"{comp}_spec.cpp").write_text(g.spec_cpp(proto_header))
    (out / "generated" / f"{comp}_native.hpp").write_text(g.native_hpp(proto_header))
    natives = sorted((spec_path.parent / "native").glob("*.cpp")) if g.native else []
    rel = lambda p: os.path.relpath(p, out)  # noqa: E731
    (out / "CMakeLists.txt").write_text(CMAKE.format(
        target=f"{comp}_app", comp=comp, host="${CMAKE_CURRENT_SOURCE_DIR}/" + rel(ROOT / "rcm/hosts/cpp"),
        proto="${CMAKE_CURRENT_SOURCE_DIR}/" + rel(proto),
        natives="\n    ".join("${CMAKE_CURRENT_SOURCE_DIR}/" + rel(p) for p in natives)))
    (out / "main.cpp").write_text(MAIN.format(comp=comp))
    return out, g.report, [n for n, _, _ in g.native]
