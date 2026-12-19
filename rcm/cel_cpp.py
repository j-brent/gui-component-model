"""Translate CEL bodies into typed C++ over protobuf messages.

Input is the *checked* expression from the official CEL library (cel-expr-python), so
parsing and type-checking are Google's; this module only prints C++ for a subset:
identifiers d / ev / props, field selection, `state.<Name>` (is that state active),
integer, boolean, string and null literals, list literals, message construction
`Type{field: value, ...}`, size(), + - * on integers, + on strings, list concatenation (of integers or of
messages), indexing, comparisons, && || !, the conditional `c ? a : b`, and — for actions and
payload functions — a top-level map literal {"field": value, ...}: for an action "set these
fields of the record", for a payload function "the message of the declared `out` type with
these fields" (each key must be a field of `out`; `null` leaves a message field unset).
Anything else raises Unsupported, and that function must then be written natively.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from google.protobuf import any_pb2
from google.protobuf.descriptor import FieldDescriptor as FD


class Unsupported(Exception):
    pass


_checked_pb2 = None


def _checked():
    global _checked_pb2
    if _checked_pb2 is None:
        from grpc_tools import protoc
        import grpc_tools
        out = tempfile.mkdtemp(prefix="rcm-celpb-")
        here = Path(__file__).resolve().parent / "third_party"
        inc = str(Path(grpc_tools.__file__).parent / "_proto")
        protoc.main(["protoc", f"-I{here}", f"-I{inc}", f"--python_out={out}",
                     str(here / "cel/expr/syntax.proto"), str(here / "cel/expr/checked.proto")])
        sys.path.insert(0, out)
        from cel.expr import checked_pb2
        _checked_pb2 = checked_pb2
    return _checked_pb2


def checked_ast(compiled):
    a = any_pb2.Any()
    a.ParseFromString(compiled.serialize())
    ce = _checked().CheckedExpr()
    a.Unpack(ce)
    return ce.expr


def cpp_name(full_name: str) -> str:
    return "::" + full_name.replace(".", "::")


INT_TYPES = {FD.TYPE_INT32, FD.TYPE_INT64, FD.TYPE_UINT32, FD.TYPE_UINT64, FD.TYPE_SINT32, FD.TYPE_SINT64, FD.TYPE_ENUM}


def _repeated(f):
    r = getattr(f, "is_repeated", None)
    return r if isinstance(r, bool) else f.label == FD.LABEL_REPEATED


class Translator:
    """inputs: {"d": Descriptor, "ev": Descriptor, ...}; states: the component's state names (for `state`)."""
    def __init__(self, inputs, states=()):
        self.inputs = {k: v for k, v in inputs.items() if k not in ("state", "key")}
        self.has_state = "state" in inputs
        self.has_key = "key" in inputs        # the key of the replicated child an event came from
        self.scope = {}                        # comprehension variables: name -> (code, type)
        self.states = set(states)
        self.pool = next((v.file.pool for v in self.inputs.values()), None)
        self.n = 0

    def tmp(self, base):
        self.n += 1
        return f"{base}{self.n}"

    def expr(self, e):
        k = e.WhichOneof("expr_kind")
        if k == "ident_expr":
            n = e.ident_expr.name
            if n == "state" and self.has_state:
                return "c_", ("state",)
            if n == "key" and self.has_key:
                return "c_.key", ("string",)
            if n in self.scope:
                return self.scope[n]
            if n not in self.inputs:
                raise Unsupported(f"identifier {n}")
            return n, ("msg", self.inputs[n])
        if k == "const_expr":
            c = e.const_expr
            ck = c.WhichOneof("constant_kind")
            if ck == "int64_value":
                return f"int64_t({c.int64_value})", ("int",)
            if ck == "bool_value":
                return ("true" if c.bool_value else "false"), ("bool",)
            if ck == "string_value":
                return "std::string(" + json.dumps(c.string_value) + ")", ("string",)
            if ck == "null_value":
                return "nullptr", ("null",)
            raise Unsupported(f"constant {ck}")
        if k == "comprehension_expr":
            return self.comprehension(e.comprehension_expr)
        if k == "select_expr":
            code, t = self.expr(e.select_expr.operand)
            if e.select_expr.test_only:
                raise Unsupported("has()")
            if t[0] == "state":
                return self.state(e.select_expr.field)
            if t[0] != "msg":
                raise Unsupported("select on a non-message")
            f = t[1].fields_by_name[e.select_expr.field]
            acc = f"{code}.{f.name.lower()}()"
            if _repeated(f):
                if f.type == FD.TYPE_MESSAGE:
                    return acc, ("rep_msg", f.message_type)
                if f.type in INT_TYPES:
                    return acc, ("rep_int",)
                raise Unsupported("repeated non-integer field")
            if f.type == FD.TYPE_MESSAGE:
                return acc, ("msg", f.message_type)
            if f.type in INT_TYPES:
                return f"int64_t({acc})", ("int",)
            if f.type == FD.TYPE_BOOL:
                return acc, ("bool",)
            if f.type == FD.TYPE_STRING:
                return acc, ("string",)
            raise Unsupported(f"field type {f.type}")
        if k == "list_expr":
            els = [self.expr(x) for x in e.list_expr.elements]
            if not els:
                return "std::vector<int64_t>{}", ("empty",)
            if all(t[0] == "int" for _, t in els):
                return "std::vector<int64_t>{" + ", ".join(c for c, _ in els) + "}", ("vec_int",)
            if all(t[0] == "msg" for _, t in els) and len({t[1].full_name for _, t in els}) == 1:
                desc = els[0][1][1]
                return f"std::vector<{cpp_name(desc.full_name)}>{{" + ", ".join(c for c, _ in els) + "}", ("vec_msg", desc)
            raise Unsupported("list of mixed or unsupported elements")
        if k == "struct_expr":
            if not e.struct_expr.message_name:
                raise Unsupported("a map literal inside an expression")
            return self.construct(e.struct_expr)
        if k == "call_expr":
            return self.call(e.call_expr)
        raise Unsupported(k)

    def state(self, name):
        if name not in self.states:
            raise Unsupported(f"state.{name}: no such state")
        return f"c_.state({json.dumps(name)})", ("bool",)

    def construct(self, st):
        if self.pool is None:
            raise Unsupported("message construction without typed inputs")
        try:
            desc = self.pool.FindMessageTypeByName(st.message_name)
        except KeyError:
            raise Unsupported(f"unknown message {st.message_name}")
        var = self.tmp("m")
        lines = self.fill(var, desc, [(ent.field_key, ent.value) for ent in st.entries])
        body = " ".join(x.strip() for x in lines)
        return f"[&] {{ {cpp_name(desc.full_name)} {var}; {body} return {var}; }}()", ("msg", desc)

    def comprehension(self, c):
        """The list macros as loops: all, exists, exists_one (a bool or int accumulator) and
        map, filter (a list accumulator: `@result + [e]`, maybe under `p ? ... : @result`)."""
        rc, rt = self.expr(c.iter_range)
        if rt[0] in ("rep_msg", "vec_msg"):
            el = ("msg", rt[1])
        elif rt[0] in ("rep_int", "vec_int"):
            el = ("int",)
        else:
            raise Unsupported(f"comprehension over {rt[0]}")
        var, acc = self.tmp("x"), self.tmp("acc")
        it_code = var if el[0] == "msg" else f"int64_t({var})"
        saved = dict(self.scope)
        self.scope[c.iter_var] = (it_code, el)
        try:
            init = c.accu_init
            if init.WhichOneof("expr_kind") == "list_expr" and not init.list_expr.elements:
                step, cond = c.loop_step, None
                if step.WhichOneof("expr_kind") == "call_expr" and step.call_expr.function == "_?_:_":
                    cond, step = step.call_expr.args[0], step.call_expr.args[1]
                if not (step.WhichOneof("expr_kind") == "call_expr" and step.call_expr.function == "_+_"
                        and step.call_expr.args[1].WhichOneof("expr_kind") == "list_expr"
                        and len(step.call_expr.args[1].list_expr.elements) == 1):
                    raise Unsupported("a list comprehension other than map or filter")
                ec, et = self.expr(step.call_expr.args[1].list_expr.elements[0])
                if et[0] == "msg":
                    T, rtype = cpp_name(et[1].full_name), ("vec_msg", et[1])
                elif et[0] == "int":
                    T, rtype = "int64_t", ("vec_int",)
                else:
                    raise Unsupported(f"a list of {et[0]}")
                guard = ""
                if cond is not None:
                    cc, ct = self.expr(cond)
                    if ct[0] != "bool":
                        raise Unsupported("filter condition is not bool")
                    guard = f"if ({cc}) "
                return (f"[&] {{ std::vector<{T}> {acc}; for (const auto& {var} : {rc}) {{ {guard}{acc}.push_back({ec}); }} "
                        f"return {acc}; }}()"), rtype
            ic, itype = self.expr(init)
            if itype[0] not in ("bool", "int"):
                raise Unsupported(f"accumulator {itype[0]}")
            self.scope[c.accu_var] = (acc, itype)
            cc, _ = self.expr(c.loop_condition)
            sc, _ = self.expr(c.loop_step)
            res, rtype = self.expr(c.result)
            ctype = "bool" if itype[0] == "bool" else "int64_t"
            return (f"[&] {{ {ctype} {acc} = {ic}; for (const auto& {var} : {rc}) {{ if (!({cc})) break; {acc} = {sc}; }} "
                    f"return {res}; }}()"), rtype
        finally:
            self.scope = saved

    def call(self, c):
        fn = c.function
        if fn == "now":                        # content/07-notation.md: not in this target's Ctx yet
            raise Unsupported("now(): this target does not provide the step's wall-clock time yet")
        if fn == "@not_strictly_false":        # the loop condition of all / exists
            return self.expr(c.args[0])
        if c.HasField("target"):
            raise Unsupported(f"method call .{fn}()")
        if fn == "_[_]" and c.args[0].WhichOneof("expr_kind") == "ident_expr" and c.args[0].ident_expr.name == "state" \
                and self.has_state:
            key = c.args[1]
            if key.WhichOneof("expr_kind") == "const_expr" and key.const_expr.HasField("string_value"):
                return self.state(key.const_expr.string_value)
            raise Unsupported("state[...] with a computed key")
        args = [self.expr(a) for a in c.args]
        kinds = [t[0] for _, t in args]
        if fn == "size" and len(args) == 1:
            code, t = args[0]
            if t[0] in ("rep_int", "rep_msg", "vec_int", "vec_msg", "empty", "string"):
                return f"int64_t(({code}).size())", ("int",)
        if fn in ("_&&_", "_||_") and all(k == "bool" for k in kinds):
            op = "&&" if fn == "_&&_" else "||"
            return f"({args[0][0]} {op} {args[1][0]})", ("bool",)
        if fn == "!_":
            return f"(!{args[0][0]})", ("bool",)
        if fn == "_?_:_":
            (cc, ct), (ac, at), (bc, bt) = args
            if ct[0] == "bool" and at[0] == bt[0] and at[0] in ("int", "bool", "string"):
                return f"({cc} ? {ac} : {bc})", at
            if ct[0] == "bool" and at[0] == bt[0] == "msg" and at[1].full_name == bt[1].full_name:
                return f"({cc} ? {ac} : {bc})", at
            raise Unsupported(f"conditional over {at[0]} and {bt[0]}")
        cmp = {"_==_": "==", "_!=_": "!=", "_<_": "<", "_<=_": "<=", "_>_": ">", "_>=_": ">="}
        if fn in cmp and kinds[0] == kinds[1] and kinds[0] in ("int", "bool", "string"):
            return f"({args[0][0]} {cmp[fn]} {args[1][0]})", ("bool",)
        if fn in ("_+_", "_-_", "_*_") and all(k == "int" for k in kinds):
            return f"({args[0][0]} {fn[1]} {args[1][0]})", ("int",)
        if fn in ("_/_", "_%_") and all(k == "int" for k in kinds):
            return f"rcm::{'div' if fn == '_/_' else 'mod'}({args[0][0]}, {args[1][0]})", ("int",)
        if fn == "_+_" and kinds == ["string", "string"]:
            return f"(std::string({args[0][0]}) + {args[1][0]})", ("string",)
        if fn == "_+_" and all(k in ("rep_int", "vec_int", "empty") for k in kinds):
            return f"rcm::concat(rcm::vec({args[0][0]}), rcm::vec({args[1][0]}))", ("vec_int",)
        if fn == "_+_" and all(k in ("rep_msg", "vec_msg", "empty") for k in kinds):
            descs = {t[1].full_name: t[1] for _, t in args if t[0] != "empty"}
            if len(descs) != 1:
                raise Unsupported("concatenation of lists of different message types")
            desc = next(iter(descs.values()))
            T = cpp_name(desc.full_name)
            (a, at), (b, bt) = args
            if at[0] == "empty":
                return f"rcm::mvec<{T}>({b})", ("vec_msg", desc)
            if bt[0] == "empty":
                return f"rcm::mvec<{T}>({a})", ("vec_msg", desc)
            return f"rcm::mconcat<{T}>({a}, {b})", ("vec_msg", desc)
        if fn == "_[_]":
            (lc, lt), (ic, it) = args
            if it[0] != "int":
                raise Unsupported("non-integer index")
            if lt[0] in ("rep_msg", "vec_msg"):
                return f"rcm::at({lc}, {ic})", ("msg", lt[1])
            if lt[0] in ("rep_int", "vec_int"):
                return f"int64_t(rcm::at({lc}, {ic}))", ("int",)
        raise Unsupported(f"function {fn} on {kinds}")

    # ---- setting fields of a message variable
    def fill(self, var, desc, entries):
        """entries: [(field name, value Expr)] -> C++ statements that set those fields of `var`."""
        temps, sets = [], []
        for fname, value in entries:
            f = desc.fields_by_name.get(fname)
            if f is None:
                raise Unsupported(f"{desc.name} has no field {fname}")
            code, t = self.expr(value)
            v = self.tmp("v")
            n = f.name.lower()
            before = len(sets)
            msg_ok = lambda: f.message_type is not None and len(t) > 1 and t[1].full_name == f.message_type.full_name  # noqa: E731
            if _repeated(f) and f.type in INT_TYPES and t[0] in ("rep_int", "vec_int", "empty"):
                cast = cpp_name(f.enum_type.full_name) if f.type == FD.TYPE_ENUM else "int64_t"
                sets.append(f"    {var}.clear_{n}();\n    for (auto x : rcm::vec({v})) {var}.add_{n}(static_cast<{cast}>(x));")
            elif _repeated(f) and f.type == FD.TYPE_MESSAGE and t[0] == "empty":
                sets.append(f"    {var}.clear_{n}();")
            elif _repeated(f) and f.type == FD.TYPE_MESSAGE and t[0] == "rep_msg" and msg_ok():
                sets.append(f"    *{var}.mutable_{n}() = {v};")
            elif _repeated(f) and f.type == FD.TYPE_MESSAGE and t[0] == "vec_msg" and msg_ok():
                sets.append(f"    {var}.clear_{n}();\n    for (const auto& x : {v}) *{var}.add_{n}() = x;")
            elif not _repeated(f) and f.type in INT_TYPES and t[0] == "int":
                cast = cpp_name(f.enum_type.full_name) if f.type == FD.TYPE_ENUM else None
                sets.append(f"    {var}.set_{n}(static_cast<{cast}>({v}));" if cast else f"    {var}.set_{n}({v});")
            elif not _repeated(f) and ((f.type == FD.TYPE_BOOL and t[0] == "bool") or (f.type == FD.TYPE_STRING and t[0] == "string")):
                sets.append(f"    {var}.set_{n}({v});")
            elif not _repeated(f) and f.type == FD.TYPE_MESSAGE and t[0] == "msg" and msg_ok():
                sets.append(f"    *{var}.mutable_{n}() = {v};")
            elif not _repeated(f) and f.type == FD.TYPE_MESSAGE and t[0] == "null":
                sets.append(f"    {var}.clear_{n}();")
            else:
                raise Unsupported(f"cannot assign {t[0]} to field {fname}")
            if v in sets[before]:            # values first: every value reads the inputs before any field is set
                # a copy, not a reference: the value may be part of a temporary, as in
                # `list.filter(...)[0].text`, which is gone at the end of the statement
                temps.append(f"    const auto {v} = {code};")
        return temps + sets

    def map_entries(self, e, what):
        if e.WhichOneof("expr_kind") != "struct_expr" or e.struct_expr.message_name:
            raise Unsupported(f"{what} body must be a map literal {{\"field\": value, ...}}")
        out = []
        for ent in e.struct_expr.entries:
            key = ent.map_key
            if key.WhichOneof("expr_kind") != "const_expr" or not key.const_expr.HasField("string_value"):
                raise Unsupported("map keys must be string literals")
            out.append((key.const_expr.string_value, ent.value))
        return out

    # ---- whole functions
    def guard(self, e):
        code, t = self.expr(e)
        if t[0] != "bool":
            raise Unsupported("guard does not return bool")
        return f"    return {code};"

    def key(self, e):
        """A `key` function: the key of a replicated child, as text."""
        code, t = self.expr(e)
        if t[0] == "int":
            return f"    return std::to_string({code});"
        if t[0] == "string":
            return f"    return {code};"
        raise Unsupported("a key function returns an int or a string")

    def _branches(self, e, desc, what, ind="    "):
        """A map literal, or `c ? A : B` of map literals (nested): C++ that fills `out`."""
        if e.WhichOneof("expr_kind") == "call_expr" and e.call_expr.function == "_?_:_":
            c, a, b = e.call_expr.args
            cc, ct = self.expr(c)
            if ct[0] != "bool":
                raise Unsupported("condition is not bool")
            inner = lambda x: "\n".join(ind + l[4:] if l.startswith("    ") else l  # noqa: E731
                                         for l in self._branches(x, desc, what, ind + "    ").split("\n"))
            return (f"{ind}if ({cc}) {{\n{inner(a)}\n{ind}}} else {{\n{inner(b)}\n{ind}}}")
        return "\n".join(ind + l[4:] for l in self.fill("out", desc, self.map_entries(e, what)))

    def action(self, e, record):
        """Sets the named fields of `out` (a copy of the record)."""
        return self._branches(e, record, "an action")

    def payload(self, e, out_desc):
        """Fills `out`, a fresh message of the declared `out` type; the keys must be its fields."""
        return self._branches(e, out_desc, "a payload")
