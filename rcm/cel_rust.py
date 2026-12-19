"""Translate CEL bodies into typed Rust over the generated plain structs.

The same approach as cel_cpp.py: the input is the *checked* expression from the official CEL
library (cel-expr-python), so parsing and type-checking are Google's; this module only prints
Rust for a subset: identifiers d / ev / props, `state.Name` (is that state active), field
selection, integer, boolean, string and null literals, list literals (of integers or of
messages, and []), message construction `T{field: value}`, size(), + - * on integers (checked
for overflow), list concatenation, indexing, comparisons, && || !, the conditional `c ? a : b`,
and at the top a map literal {"field": value, ...}: for an action "set these fields of the
record", for a payload function "a message of the declared `out` type with these fields".
Anything else raises Unsupported, and the function must then be written natively.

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
_SIMPLE = __import__("re").compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")


def _par(code):
    return code if _SIMPLE.match(code) else f"({code})"


def _owned(code):
    """code already is an owned value (a struct literal, an if-expression, a defaulted clone)."""
    return f"{code}" if code.endswith(("}", "}})", ".unwrap_or_default()")) else f"{_par(code)}.clone()"


def _same(a, b):
    return a is not None and b is not None and a.full_name == b.full_name


class Translator:
    """inputs: {"d": Descriptor, "ev": Descriptor, "props": Descriptor, "state": None};
    `ty` maps a descriptor to its Rust type name, `find` a full message name to its descriptor."""

    def __init__(self, inputs, ty, find=None):
        self.inputs = inputs
        self.ty = ty
        self.find = find
        self.scope = {}          # comprehension variables: name -> (code, type)
        self.n = 0

    def tmp(self, base):
        self.n += 1
        return f"{base}{self.n}"

    # Every result is (code, type). Types:
    #   ("msg", desc)  a struct place, reference or value  ("int",)  an i64 value
    #   ("bool",)      a bool value                         ("string",) a String place or value
    #   ("rep_int",)   a Vec of integers or enums (place)    ("vec_int",) an owned Vec<i64>
    #   ("rep_msg", desc) a Vec of structs (place)           ("vec_msg", desc) an owned Vec of structs
    #   ("empty",)     the empty list literal                ("null",)  null (an unset message)
    #   ("states",)    the `state` input: map<string, bool>
    def expr(self, e):
        k = e.WhichOneof("expr_kind")
        if k == "comprehension_expr":
            return self.comprehension(e.comprehension_expr)
        if k == "ident_expr":
            n = e.ident_expr.name
            if n in self.scope:
                return self.scope[n]
            if n == "key" and "key" in self.inputs:
                return "String::from(cx.key)", ("string",)
            if n not in self.inputs:
                raise Unsupported(f"identifier {n}")
            if n == "state":
                return "state", ("states",)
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
            if ck == "null_value":
                return "None", ("null",)
            raise Unsupported(f"constant {ck}")
        if k == "select_expr":
            code, t = self.expr(e.select_expr.operand)
            if e.select_expr.test_only:
                raise Unsupported("has()")
            if t[0] == "states":
                return f"cx.state({rust_str(e.select_expr.field)})?", ("bool",)
            if t[0] != "msg":
                raise Unsupported("select on a non-message")
            f = t[1].fields_by_name[e.select_expr.field]
            acc = f"{_par(code)}.{rust_ident(f.name)}"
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
            if all(t[0] == "msg" and _same(t[1], els[0][1][1]) for _, t in els):
                return "vec![" + ", ".join(_owned(c) for c, _ in els) + "]", ("vec_msg", els[0][1][1])
            raise Unsupported("list of mixed or unsupported elements")
        if k == "struct_expr":
            if not e.struct_expr.message_name:
                raise Unsupported("a map literal inside an expression")
            return self.construct(e.struct_expr)
        if k == "call_expr":
            return self.call(e.call_expr)
        raise Unsupported(k)

    def construct(self, se):
        """T{field: value, ...} -> an owned struct with the other fields at their defaults."""
        desc = self.find(se.message_name) if self.find else None
        if desc is None:
            raise Unsupported(f"message {se.message_name}")
        parts = []
        for ent in se.entries:
            f = desc.fields_by_name.get(ent.field_key)
            if f is None:
                raise Unsupported(f"no field {ent.field_key} in {desc.full_name}")
            parts.append(f"{rust_ident(f.name)}: {self.conv(f, *self.expr(ent.value))}")
        return f"{self.ty(desc)} {{ {', '.join(parts + ['..Default::default()'])} }}", ("msg", desc)

    @staticmethod
    def ints(code, t):
        """Any integer list as an owned Vec<i64>."""
        if t[0] == "rep_int":
            return f"{C}::ints(&{code})"
        if t[0] in ("vec_int", "empty"):
            return code
        raise Unsupported(f"{t[0]} is not an integer list")

    @staticmethod
    def msgs(code, t):
        """Any message list as an owned Vec."""
        if t[0] == "rep_msg":
            return f"{code}.clone()"
        if t[0] == "vec_msg":
            return code
        if t[0] == "empty":
            return "Vec::new()"
        raise Unsupported(f"{t[0]} is not a message list")

    def comprehension(self, c):
        """The list macros as loops: all, exists, exists_one (a bool or int accumulator) and
        map, filter (a list accumulator: `@result + [e]`, maybe under `p ? ... : @result`)."""
        rc, rt = self.expr(c.iter_range)
        var, acc = self.tmp("x"), self.tmp("acc")
        if rt[0] in ("rep_msg", "vec_msg"):
            self_el = (var, ("msg", rt[1]))
        elif rt[0] == "rep_int":
            self_el = (f"{C}::CelInt::to_i64(*{var})", ("int",))
        elif rt[0] == "vec_int":
            self_el = (f"*{var}", ("int",))
        else:
            raise Unsupported(f"comprehension over {rt[0]}")
        saved = dict(self.scope)
        self.scope[c.iter_var] = self_el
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
                    T, rtype, push = self.ty(et[1]), ("vec_msg", et[1]), _owned(ec)
                elif et[0] == "int":
                    T, rtype, push = "i64", ("vec_int",), ec
                else:
                    raise Unsupported(f"a list of {et[0]}")
                body = f"{acc}.push({push});"
                if cond is not None:
                    cc, ct = self.expr(cond)
                    if ct[0] != "bool":
                        raise Unsupported("filter condition is not bool")
                    body = f"if {cc} {{ {body} }}"
                return (f"{{ let mut {acc}: Vec<{T}> = Vec::new(); for {var} in {_par(rc)}.iter() {{ {body} }} {acc} }}",
                        rtype)
            ic, itype = self.expr(init)
            if itype[0] not in ("bool", "int"):
                raise Unsupported(f"accumulator {itype[0]}")
            self.scope[c.accu_var] = (acc, itype)
            cc, _ = self.expr(c.loop_condition)
            sc, _ = self.expr(c.loop_step)
            res, rtype = self.expr(c.result)
            T = "bool" if itype[0] == "bool" else "i64"
            return (f"{{ let mut {acc}: {T} = {ic}; for {var} in {_par(rc)}.iter() {{ if !({cc}) {{ break; }} {acc} = {sc}; }} "
                    f"{res} }}"), rtype
        finally:
            self.scope = saved

    def key(self, e):
        """A `key` function: the key of a replicated child, as text."""
        code, t = self.expr(e)
        if t[0] == "int":
            return f"    Ok({code}.to_string())"
        if t[0] == "string":
            return f"    Ok({_par(code)}.clone())"
        raise Unsupported("a key function returns an int or a string")

    def call(self, c):
        fn = c.function
        if fn == "now":                        # content/07-notation.md: not in this target's Ctx yet
            raise Unsupported("now(): this target does not provide the step's wall-clock time yet")
        if fn == "@not_strictly_false":       # the loop condition of all / exists
            return self.expr(c.args[0])
        args = [self.expr(a) for a in c.args]
        if c.HasField("target"):
            raise Unsupported(f"method call .{fn}()")
        kinds = [t[0] for _, t in args]
        if fn == "size" and len(args) == 1:
            code, t = args[0]
            if t[0] in ("rep_int", "rep_msg", "vec_int", "vec_msg", "empty"):
                return f"{C}::size(&{code})", ("int",)
            if t[0] == "string":
                return f"{C}::str_size(&{code})", ("int",)
        if fn in ("_&&_", "_||_") and all(k == "bool" for k in kinds):
            op = "&&" if fn == "_&&_" else "||"
            return f"({args[0][0]} {op} {args[1][0]})", ("bool",)
        if fn == "!_" and kinds[0] == "bool":
            return f"(!{args[0][0]})", ("bool",)
        if fn == "_?_:_" and kinds[0] == "bool":
            (cc, _), (a, ta), (b, tb) = args
            if ta[0] == tb[0] and ta[0] in ("int", "bool"):
                return f"(if {cc} {{ {a} }} else {{ {b} }})", ta
            if ta[0] == tb[0] == "string":
                return f"(if {cc} {{ {_par(a)}.clone() }} else {{ {_par(b)}.clone() }})", ta
            if ta[0] == tb[0] == "msg" and _same(ta[1], tb[1]):
                return f"(if {cc} {{ {_par(a)}.clone() }} else {{ {_par(b)}.clone() }})", ta
            raise Unsupported(f"conditional over {ta[0]} and {tb[0]}")
        cmp = {"_==_": "==", "_!=_": "!=", "_<_": "<", "_<=_": "<=", "_>_": ">", "_>=_": ">="}
        if fn in cmp and kinds[0] == kinds[1] and kinds[0] in ("int", "bool", "string"):
            return f"({args[0][0]} {cmp[fn]} {args[1][0]})", ("bool",)
        ops = {"_+_": "add", "_-_": "sub", "_*_": "mul", "_/_": "div", "_%_": "rem"}
        if fn in ops and all(k == "int" for k in kinds):
            return f"{C}::{ops[fn]}({args[0][0]}, {args[1][0]})?", ("int",)
        if fn == "_+_" and kinds == ["string", "string"]:
            return f"format!(\"{{}}{{}}\", {args[0][0]}, {args[1][0]})", ("string",)
        if fn == "_+_" and all(k in ("rep_int", "vec_int", "empty") for k in kinds):
            return f"{C}::concat({self.ints(*args[0])}, {self.ints(*args[1])})", ("vec_int",)
        if fn == "_+_" and all(k in ("rep_msg", "vec_msg", "empty") for k in kinds):
            descs = [t[1] for _, t in args if t[0] != "empty"]
            if len(descs) == 2 and not _same(*descs):
                raise Unsupported("concatenation of different message lists")
            return f"{C}::concat({self.msgs(*args[0])}, {self.msgs(*args[1])})", ("vec_msg", descs[0])
        if fn == "_[_]":
            (lc, lt), (ic, it) = args
            if lt[0] == "states" and it[0] == "string" and c.args[1].WhichOneof("expr_kind") == "const_expr":
                return f"cx.state({rust_str(c.args[1].const_expr.string_value)})?", ("bool",)
            if it[0] != "int":
                raise Unsupported("non-integer index")
            if lt[0] in ("rep_msg", "vec_msg"):
                return f"{C}::at(&{lc}, {ic})?", ("msg", lt[1])
            if lt[0] == "rep_int":
                return f"{C}::CelInt::to_i64(*{C}::at(&{lc}, {ic})?)", ("int",)
            if lt[0] == "vec_int":
                return f"(*{C}::at(&{lc}, {ic})?)", ("int",)
        raise Unsupported(f"function {fn} on {kinds}")

    def conv(self, f, code, t):
        """A Rust expression of field f's type from a translated value (or Unsupported)."""
        if _repeated(f):
            if f.type in INT_TYPES and t[0] in ("rep_int", "vec_int", "empty"):
                return f"{C}::from_ints({self.ints(code, t)})?"
            if f.type == FD.TYPE_MESSAGE and (t[0] == "empty" or t[0] in ("rep_msg", "vec_msg") and _same(t[1], f.message_type)):
                return self.msgs(code, t)
        elif f.type == FD.TYPE_MESSAGE:
            if t[0] == "null":
                return "None"
            if t[0] == "msg" and _same(t[1], f.message_type):
                return f"Some({_owned(code)})"
        elif not _has_presence(f):
            if t[0] == "int" and f.type in INT_TYPES:
                return f"{C}::CelInt::from_i64({code})?"
            if t[0] == "bool" and f.type == FD.TYPE_BOOL:
                return code
            if t[0] == "string" and f.type == FD.TYPE_STRING:
                return f"{_par(code)}.clone()"
        raise Unsupported(f"cannot assign {t[0]} to field {f.name}")

    # ---- whole functions
    def guard(self, e):
        code, t = self.expr(e)
        if t[0] != "bool":
            raise Unsupported("guard does not return bool")
        return f"    Ok({code})"

    def _entries(self, e, desc):
        """The entries of a top-level map literal {"field": value} (or T{field: value}) of desc."""
        se = e.struct_expr
        out = []
        for ent in se.entries:
            if se.message_name:
                fname = ent.field_key
            else:
                key = ent.map_key
                if key.WhichOneof("expr_kind") != "const_expr" or not key.const_expr.HasField("string_value"):
                    raise Unsupported("map keys must be string literals")
                fname = key.const_expr.string_value
            f = desc.fields_by_name.get(fname)
            if f is None:
                raise Unsupported(f"no field {fname} in {desc.full_name}")
            out.append((f, self.conv(f, *self.expr(ent.value))))
        return out

    def _record(self, e, record, ind):
        """A block expression for the new record: a map literal, or `c ? A : B` of them (nested)."""
        if e.WhichOneof("expr_kind") == "call_expr" and e.call_expr.function == "_?_:_":
            c, a, b = e.call_expr.args
            cc, ct = self.expr(c)
            if ct[0] != "bool":
                raise Unsupported("condition is not bool")
            return (f"if {cc} {{\n{ind}    {self._record(a, record, ind + '    ')}\n{ind}}} else {{\n"
                    f"{ind}    {self._record(b, record, ind + '    ')}\n{ind}}}")
        if e.WhichOneof("expr_kind") != "struct_expr" or e.struct_expr.message_name:
            raise Unsupported("an action body must be a map literal {\"field\": value, ...}")
        # every new value is computed from the old record, then the fields are set
        ents = self._entries(e, record)
        lines = [f"let v{i} = {code};" for i, (_, code) in enumerate(ents)] + ["let mut out = d.clone();"]
        lines += [f"out.{rust_ident(f.name)} = v{i};" for i, (f, _) in enumerate(ents)] + ["out"]
        return "{\n" + "".join(f"{ind}    {l}\n" for l in lines) + f"{ind}}}"

    def action(self, e, record):
        return f"    let out = {self._record(e, record, '    ')};\n    Ok(out)"

    def payload(self, e, out_desc):
        """A map literal (or T{...} of the out type) -> the out message, other fields default."""
        if e.WhichOneof("expr_kind") != "struct_expr":
            raise Unsupported("a payload body must be a map literal {\"field\": value, ...}")
        se = e.struct_expr
        if se.message_name and not _same(self.find(se.message_name) if self.find else None, out_desc):
            raise Unsupported(f"payload builds {se.message_name}, not {out_desc.full_name}")
        ents = self._entries(e, out_desc)
        temps = [f"    let v{i} = {code};" for i, (_, code) in enumerate(ents)]
        sets = [f"    out.{rust_ident(f.name)} = v{i};" for i, (f, _) in enumerate(ents)]
        T = self.ty(out_desc)
        return "\n".join(temps + [f"    let mut out = {T}::default();"] + sets + [f"    Ok(Payload::{T}(out))"])
