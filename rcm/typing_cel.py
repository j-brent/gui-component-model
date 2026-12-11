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


class Types:
    def __init__(self, spec_dir: Path, proto: str, package: str, record: str | None):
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
        return json_format.MessageToDict(m, always_print_fields_with_no_presence=True,
                                         preserving_proto_field_name=True)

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
                         variables={k: cel.Type(f"{self.package}.{t}") for k, t in inputs.items()})
        return env.compile(expr)

    def eval(self, compiled, inputs: dict, values: dict):
        data = {k: self.to_msg(values[k], t) for k, t in inputs.items()}
        return self.to_py(compiled.eval(data=data).plain_value())
