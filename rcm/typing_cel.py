"""Protobuf types and CEL function bodies for notation v0.2.

Data, event payloads and port messages are kept in their protobuf JSON form
(plain dicts, enum values as names), so traces stay language-neutral.
At each boundary a value is parsed into its message type, which checks it.
CEL bodies are compiled once, type-checked against the declared inputs.
"""
from __future__ import annotations

import importlib.util
import sys
import tempfile
from pathlib import Path

from google.protobuf import json_format, message as pbmessage, message_factory

try:
    from cel_expr_python import cel
except ImportError:          # CEL is optional: specs without `cel` bodies still run
    cel = None


_POOLS = {}      # one compiled module per .proto file, shared by every component that uses it


def _repeated(f):
    r = getattr(f, "is_repeated", None)
    return r if isinstance(r, bool) else f.label == 3


class Types:
    def __init__(self, spec_dir: Path, proto: str, package: str, record: str | None):
        self.package, self.record = package, record
        key = (spec_dir / proto).resolve()
        if key in _POOLS:
            self.pool = _POOLS[key]
            self._classes = {}
            return
        from grpc_tools import protoc
        import grpc_tools
        self.package, self.record = package, record
        out = Path(tempfile.mkdtemp(prefix="rcm-pb-"))
        inc = str(Path(grpc_tools.__file__).parent / "_proto")
        rc = protoc.main(["protoc", f"-I{spec_dir}", f"-I{inc}", f"--python_out={out}", str(spec_dir / proto)])
        if rc != 0:
            raise ValueError(f"protoc failed on {proto}")
        name = Path(proto).stem + "_pb2"
        sys.path.insert(0, str(out))
        spec = importlib.util.spec_from_file_location(f"{package}_{name}", out / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.pool = mod.DESCRIPTOR.pool
        _POOLS[key] = self.pool
        self._classes = {}

    def has(self, name):
        try:
            self.cls(name)
            return True
        except KeyError:
            return False

    def cls(self, name):
        if name not in self._classes:
            desc = self.pool.FindMessageTypeByName(f"{self.package}.{name}")
            self._classes[name] = message_factory.GetMessageClass(desc)
        return self._classes[name]

    def to_msg(self, value: dict, name: str):
        return json_format.ParseDict(value or {}, self.cls(name)())

    def canon(self, value: dict, name: str) -> dict:
        """Parse into the message type (this is the type check) and back to JSON form."""
        return self.to_dict(self.to_msg(value, name))

    @staticmethod
    def to_dict(m) -> dict:
        d = json_format.MessageToDict(m, always_print_fields_with_no_presence=True,
                                      preserving_proto_field_name=True)
        # an unset singular message field is written as null, so every field is always present
        for f in m.DESCRIPTOR.fields:
            if f.message_type is not None and f.name not in d and not _repeated(f):
                d[f.name] = None
        return d

    def to_py(self, v):
        if isinstance(v, pbmessage.Message):
            return self.to_dict(v)
        if isinstance(v, dict):
            return {k: self.to_py(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [self.to_py(x) for x in v]
        return v

    def compile(self, expr: str, inputs: dict):
        if cel is None:
            raise ValueError("cel-expr-python is not installed")
        env = cel.NewEnv(descriptor_pool=self.pool, container=self.package,
                         variables={k: self._cel_type(k, t) for k, t in inputs.items()},
                         functions=[cel.FunctionDecl("now", [cel.Overload("now_timestamp", cel.Type.TIMESTAMP, [])])])
        return env.compile(expr)

    def _cel_type(self, var, t):
        if var == "state":                       # which states are active, as in the view-model
            return cel.Type.Map(cel.Type.STRING, cel.Type.BOOL)
        if t == "string":                        # `key`: the instance key of a replicated child
            return cel.Type.STRING
        return cel.Type(f"{self.package}.{t}")

    def eval(self, compiled, inputs: dict, values: dict, now=None):
        """`now`: the step's wall-clock time (a UTC datetime), returned by the CEL function now()."""
        data = {k: (values[k] if k == "state" or t == "string" else self.to_msg(values[k], t)) for k, t in inputs.items()}
        fns = [cel.Function("now", [], False, lambda: now, cel.Type.TIMESTAMP)] if now is not None else []
        return self.to_py(compiled.eval(data=data, functions=fns).plain_value())
