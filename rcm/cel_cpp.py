"""Translate CEL bodies into typed C++ over protobuf messages.

Input is the *checked* expression from the official CEL library (cel-expr-python), so
parsing and type-checking are Google's; this module only prints C++ for a subset:
identifiers d / ev / props, field selection, list and integer literals, size(), + - on
integers, list concatenation, indexing, comparisons, && || !, and — for actions — a
top-level map literal {"field": value, ...} meaning "set these fields".
Anything else raises Unsupported, and that function must then be written natively.
"""
from __future__ import annotations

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
    """inputs: {"d": Descriptor, "ev": Descriptor, ...}"""
    def __init__(self, inputs):
        self.inputs = inputs

    def expr(self, e):
        k = e.WhichOneof("expr_kind")
        if k == "ident_expr":
            n = e.ident_expr.name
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
                return f"std::string({c.string_value!r})".replace("'", '"'), ("string",)
            raise Unsupported(f"constant {ck}")
        if k == "select_expr":
            code, t = self.expr(e.select_expr.operand)
            if t[0] != "msg" or e.select_expr.test_only:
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
            raise Unsupported("list of non-integers")
        if k == "call_expr":
            return self.call(e.call_expr)
        raise Unsupported(k)

    def call(self, c):
        fn = c.function
        args = [self.expr(a) for a in c.args]
        if c.HasField("target"):
            raise Unsupported(f"method call .{fn}()")
        if fn == "size" and len(args) == 1:
            code, t = args[0]
            if t[0] in ("rep_int", "rep_msg", "vec_int", "empty", "string"):
                return f"int64_t(({code}).size())", ("int",)
        if fn in ("_&&_", "_||_") and all(t[0] == "bool" for _, t in args):
            op = "&&" if fn == "_&&_" else "||"
            return f"({args[0][0]} {op} {args[1][0]})", ("bool",)
        if fn == "!_":
            return f"(!{args[0][0]})", ("bool",)
        cmp = {"_==_": "==", "_!=_": "!=", "_<_": "<", "_<=_": "<=", "_>_": ">", "_>=_": ">="}
        if fn in cmp and args[0][1][0] == args[1][1][0] and args[0][1][0] in ("int", "bool", "string"):
            return f"({args[0][0]} {cmp[fn]} {args[1][0]})", ("bool",)
        if fn in ("_+_", "_-_", "_*_") and all(t[0] == "int" for _, t in args):
            return f"({args[0][0]} {fn[1]} {args[1][0]})", ("int",)
        if fn == "_+_" and all(t[0] in ("rep_int", "vec_int", "empty") for _, t in args):
            return f"rcm::concat(rcm::vec({args[0][0]}), rcm::vec({args[1][0]}))", ("vec_int",)
        if fn == "_[_]":
            (lc, lt), (ic, it) = args
            if it[0] != "int":
                raise Unsupported("non-integer index")
            if lt[0] == "rep_msg":
                return f"rcm::at({lc}, {ic})", ("msg", lt[1])
            if lt[0] in ("rep_int", "vec_int"):
                return f"int64_t(rcm::at({lc}, {ic}))", ("int",)
        raise Unsupported(f"function {fn} on {[t[0] for _, t in args]}")

    # ---- whole functions
    def guard(self, e):
        code, t = self.expr(e)
        if t[0] != "bool":
            raise Unsupported("guard does not return bool")
        return f"    return {code};"

    def action(self, e, record):
        if e.WhichOneof("expr_kind") != "struct_expr" or e.struct_expr.message_name:
            raise Unsupported("an action body must be a map literal {\"field\": value, ...}")
        temps, sets = [], []
        for i, ent in enumerate(e.struct_expr.entries):
            key = ent.map_key
            if key.WhichOneof("expr_kind") != "const_expr" or not key.const_expr.HasField("string_value"):
                raise Unsupported("map keys must be string literals")
            fname = key.const_expr.string_value
            f = record.fields_by_name.get(fname)
            if f is None:
                raise Unsupported(f"no field {fname}")
            code, t = self.expr(ent.value)
            temps.append(f"    const auto v{i} = {code};")
            n = f.name.lower()
            if _repeated(f) and f.type in INT_TYPES and t[0] in ("rep_int", "vec_int", "empty"):
                cast = cpp_name(f.enum_type.full_name) if f.type == FD.TYPE_ENUM else "int64_t"
                sets.append(f"    out.clear_{n}();\n    for (auto x : rcm::vec(v{i})) out.add_{n}(static_cast<{cast}>(x));")
            elif _repeated(f) and f.type == FD.TYPE_MESSAGE and t[0] == "empty":
                sets.append(f"    out.clear_{n}();")
            elif _repeated(f) and f.type == FD.TYPE_MESSAGE and t[0] == "rep_msg":
                sets.append(f"    *out.mutable_{n}() = v{i};")
            elif not _repeated(f) and t[0] in ("int", "bool", "string"):
                cast = cpp_name(f.enum_type.full_name) if f.type == FD.TYPE_ENUM else "auto"
                sets.append(f"    out.set_{n}(static_cast<{cast}>(v{i}));" if cast != "auto" else f"    out.set_{n}(v{i});")
            elif not _repeated(f) and t[0] == "msg":
                sets.append(f"    *out.mutable_{n}() = v{i};")
            else:
                raise Unsupported(f"cannot assign {t[0]} to field {fname}")
        return "\n".join(temps + sets)
