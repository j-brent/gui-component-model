"""Translate CEL bodies into typed Rust over the generated plain structs.

The same approach as cel_cpp.py: the input is the *checked* expression from the official CEL
library (cel-expr-python), so parsing and type-checking are Google's; this module only prints
Rust for the same subset: identifiers d / ev, field selection, integer, boolean and string
literals, integer list literals, size(), + - * on integers (checked for overflow), list
concatenation, indexing, comparisons, && || !, and, for actions, a top-level map literal
{"field": value, ...} meaning "set these fields". Anything else raises Unsupported, and the
function must then be written natively.

Generated code returns Result<_, String>: a CEL run-time error (index out of range, integer
overflow, a value that is not a defined enum value) is an Err, not a panic.
"""
from __future__ import annotations

from google.protobuf.descriptor import FieldDescriptor as FD

from .cel_cpp import INT_TYPES, Unsupported, _repeated, checked_ast  # noqa: F401  (re-exported)

RUST_KEYWORDS = set("""as break const continue crate else enum extern false fn for if impl in let loop match mod move
mut pub ref return self Self static struct super trait true type unsafe use where while async await dyn abstract
become box do final macro override priv typeof unsized virtual yield try gen""".split())


def rust_ident(name: str) -> str:
    return f"r#{name}" if name in RUST_KEYWORDS else name


def rust_str(s: str) -> str:
    out = []
    for ch in s:
        if ch in '"\\':
            out.append("\\" + ch)
        elif 32 <= ord(ch) < 127:
            out.append(ch)
        else:
            out.append(f"\\u{{{ord(ch):x}}}")
    return '"' + "".join(out) + '"'


def _has_presence(f):
    """Singular message fields and proto3 `optional` scalars: omitted from JSON when unset."""
    if _repeated(f):
        return False
    if f.type == FD.TYPE_MESSAGE:
        return True
    hp = getattr(f, "has_presence", None)
    return bool(hp) and not _repeated(f)


C = "rcm_engine::cel"


class Translator:
    """inputs: {"d": Descriptor, "ev": Descriptor, ...}; `ty` maps a descriptor to its Rust type name."""

    def __init__(self, inputs, ty):
        self.inputs = inputs
        self.ty = ty

    # Every result is (code, type). Types:
    #   ("msg", desc)  a struct place or reference      ("int",)  an i64 value
    #   ("bool",)      a bool value                      ("string",) a String place or value
    #   ("rep_int",)   a Vec of integers or enums (place) ("vec_int",) an owned Vec<i64>
    #   ("rep_msg", desc) a Vec of structs (place)        ("empty",) the empty list literal
    def expr(self, e):
        k = e.WhichOneof("expr_kind")
        if k == "ident_expr":
            n = e.ident_expr.name
            if n not in self.inputs or n == "props":
                raise Unsupported(f"identifier {n}")
            return n, ("msg", self.inputs[n])
        if k == "const_expr":
            c = e.const_expr
            ck = c.WhichOneof("constant_kind")
            if ck == "int64_value":
                return f"{c.int64_value}i64", ("int",)
            if ck == "bool_value":
                return ("true" if c.bool_value else "false"), ("bool",)
            if ck == "string_value":
                return f"String::from({rust_str(c.string_value)})", ("string",)
            raise Unsupported(f"constant {ck}")
        if k == "select_expr":
            code, t = self.expr(e.select_expr.operand)
            if t[0] != "msg" or e.select_expr.test_only:
                raise Unsupported("select on a non-message")
            f = t[1].fields_by_name[e.select_expr.field]
            acc = f"{code}.{rust_ident(f.name)}"
            if _repeated(f):
                if f.type == FD.TYPE_MESSAGE:
                    return acc, ("rep_msg", f.message_type)
                if f.type in INT_TYPES:
                    return acc, ("rep_int",)
                raise Unsupported("repeated non-integer field")
            if _has_presence(f):
                if f.type == FD.TYPE_MESSAGE:     # CEL reads an unset message as its default
                    return f"{acc}.clone().unwrap_or_default()", ("msg", f.message_type)
                raise Unsupported("optional scalar field")
            if f.type in INT_TYPES:
                return f"{C}::CelInt::to_i64({acc})", ("int",)
            if f.type == FD.TYPE_BOOL:
                return acc, ("bool",)
            if f.type == FD.TYPE_STRING:
                return acc, ("string",)
            raise Unsupported(f"field type {f.type}")
        if k == "list_expr":
            els = [self.expr(x) for x in e.list_expr.elements]
            if not els:
                return "Vec::<i64>::new()", ("empty",)
            if all(t[0] == "int" for _, t in els):
                return "vec![" + ", ".join(c for c, _ in els) + "]", ("vec_int",)
            raise Unsupported("list of non-integers")
        if k == "call_expr":
            return self.call(e.call_expr)
        raise Unsupported(k)

    @staticmethod
    def ints(code, t):
        """Any integer list as an owned Vec<i64>."""
        if t[0] == "rep_int":
            return f"{C}::ints(&{code})"
        if t[0] in ("vec_int", "empty"):
            return code
        raise Unsupported(f"{t[0]} is not an integer list")

    def call(self, c):
        fn = c.function
        args = [self.expr(a) for a in c.args]
        if c.HasField("target"):
            raise Unsupported(f"method call .{fn}()")
        if fn == "size" and len(args) == 1:
            code, t = args[0]
            if t[0] in ("rep_int", "rep_msg", "vec_int", "empty"):
                return f"{C}::size(&{code})", ("int",)
            if t[0] == "string":
                return f"{C}::str_size(&{code})", ("int",)
        if fn in ("_&&_", "_||_") and all(t[0] == "bool" for _, t in args):
            op = "&&" if fn == "_&&_" else "||"
            return f"({args[0][0]} {op} {args[1][0]})", ("bool",)
        if fn == "!_" and args[0][1][0] == "bool":
            return f"(!{args[0][0]})", ("bool",)
        cmp = {"_==_": "==", "_!=_": "!=", "_<_": "<", "_<=_": "<=", "_>_": ">", "_>=_": ">="}
        if fn in cmp and args[0][1][0] == args[1][1][0] and args[0][1][0] in ("int", "bool", "string"):
            return f"({args[0][0]} {cmp[fn]} {args[1][0]})", ("bool",)
        ops = {"_+_": "add", "_-_": "sub", "_*_": "mul"}
        if fn in ops and all(t[0] == "int" for _, t in args):
            return f"{C}::{ops[fn]}({args[0][0]}, {args[1][0]})?", ("int",)
        if fn == "_+_" and all(t[0] in ("rep_int", "vec_int", "empty") for _, t in args):
            return f"{C}::concat({self.ints(*args[0])}, {self.ints(*args[1])})", ("vec_int",)
        if fn == "_[_]":
            (lc, lt), (ic, it) = args
            if it[0] != "int":
                raise Unsupported("non-integer index")
            if lt[0] == "rep_msg":
                return f"{C}::at(&{lc}, {ic})?", ("msg", lt[1])
            if lt[0] == "rep_int":
                return f"{C}::CelInt::to_i64(*{C}::at(&{lc}, {ic})?)", ("int",)
            if lt[0] == "vec_int":
                return f"(*{C}::at(&{lc}, {ic})?)", ("int",)
        raise Unsupported(f"function {fn} on {[t[0] for _, t in args]}")

    # ---- whole functions
    def guard(self, e):
        code, t = self.expr(e)
        if t[0] != "bool":
            raise Unsupported("guard does not return bool")
        return f"    Ok({code})"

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
            n = f"out.{rust_ident(f.name)}"
            v = f"v{i}"
            if _repeated(f) and f.type in INT_TYPES and t[0] in ("rep_int", "vec_int", "empty"):
                temps.append(f"    let {v}: Vec<i64> = {self.ints(code, t)};")
                sets.append(f"    {n} = {C}::from_ints({v})?;")
            elif _repeated(f) and f.type == FD.TYPE_MESSAGE and t[0] == "empty":
                sets.append(f"    {n} = Vec::new();")
            elif _repeated(f) and f.type == FD.TYPE_MESSAGE and t[0] == "rep_msg" and t[1] is f.message_type:
                temps.append(f"    let {v} = {code}.clone();")
                sets.append(f"    {n} = {v};")
            elif not _repeated(f) and not _has_presence(f) and t[0] == "int" and f.type in INT_TYPES:
                temps.append(f"    let {v}: i64 = {code};")
                sets.append(f"    {n} = {C}::CelInt::from_i64({v})?;")
            elif not _repeated(f) and not _has_presence(f) and t[0] == "bool" and f.type == FD.TYPE_BOOL:
                temps.append(f"    let {v}: bool = {code};")
                sets.append(f"    {n} = {v};")
            elif not _repeated(f) and not _has_presence(f) and t[0] == "string" and f.type == FD.TYPE_STRING:
                temps.append(f"    let {v}: String = {code}.clone();")
                sets.append(f"    {n} = {v};")
            elif f.type == FD.TYPE_MESSAGE and not _repeated(f) and t[0] == "msg" and t[1] is f.message_type:
                temps.append(f"    let {v} = {code}.clone();")
                sets.append(f"    {n} = Some({v});")
            else:
                raise Unsupported(f"cannot assign {t[0]} to field {fname}")
        return "\n".join(temps + ["    let mut out = d.clone();"] + sets + ["    Ok(out)"])
