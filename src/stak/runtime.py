"""Core runtime VM, value semantics, built-in operators, and combinators for Stak v1.0."""

from __future__ import annotations

import importlib
import json
import math
import os
import re
import subprocess
import sys
import time
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, TextIO

from .errors import (
    CallFrame,
    Span,
    StackContractError,
    StackUnderflowError,
    StakError,
    StakIOError,
    StakImportError,
    StakKeyError,
    StakMutabilityError,
    StakNameError,
    StakPyError,
    StakRuntimeError,
    StakTypeError,
    StakUserError,
    StakValueError,
)

if TYPE_CHECKING:
    from .loader import ModuleLoader

_RECORD_FIELD_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


# ---------------------------------------------------------------------------
# Internal Control Flow Signal
# ---------------------------------------------------------------------------


class _StakReturn(Exception):
    """Internal unwind signal raised by `^!` and caught by the nearest named Word."""

    def __init__(self, loc: Span) -> None:
        self.loc = loc
        super().__init__("^!")


# ---------------------------------------------------------------------------
# Strict Type Guards, Equality & Formatting
# ---------------------------------------------------------------------------


def is_stak_int(v: Any) -> bool:
    """True iff `v` is a Stak integer (`int` excluding Python `bool`)."""
    return type(v) is int


def is_stak_float(v: Any) -> bool:
    """True iff `v` is a Stak float."""
    return type(v) is float


def is_stak_num(v: Any) -> bool:
    """True iff `v` is a Stak numeric value (`int` or `float`, excluding `bool`)."""
    return type(v) is int or type(v) is float


def stak_type_tag(v: Any) -> str:
    """Return the runtime Stak type tag string (`??t`) for a value."""
    if type(v) is bool:
        return "bool"
    if type(v) is int:
        return "int"
    if type(v) is float:
        return "float"
    if type(v) is str:
        return "str"
    if v is None:
        return "null"
    if isinstance(v, list):
        return "list"
    if isinstance(v, dict):
        return "map"
    if isinstance(v, StakQuotation):
        return "quot"
    if isinstance(v, StakRecord):
        return f"rec:{v._type.name}"
    return "py"


def stak_truthy(v: Any) -> bool:
    """Evaluate Stak truthiness rules (`#0`, `#_`, `0`, `0.0`, `""`, `{}`, `%{}` are falsy)."""
    if v is None or v is False:
        return False
    if v is True:
        return True
    if isinstance(v, (StakQuotation, StakRecord, StakModuleExports)):
        return True
    return bool(v)


def stak_eq(a: Any, b: Any) -> bool:
    """Strict Stak value equality (`#1 == 1` is False; `1 == 1.0` is True; recursive)."""
    if type(a) is bool or type(b) is bool:
        return type(a) is bool and type(b) is bool and a is b
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, StakModuleExports) or isinstance(b, StakModuleExports):
        return a is b
    if isinstance(a, StakRecord) or isinstance(b, StakRecord):
        if not (isinstance(a, StakRecord) and isinstance(b, StakRecord)):
            return False
        if a._type is not b._type:
            return False
        return all(stak_eq(a._values[f], b._values[f]) for f in a._type.fields)
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return False
        return all(stak_eq(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        if len(a) != len(b):
            return False
        for k, v in a.items():
            found, bv = _dict_get_strict(b, k)
            if not found or not stak_eq(v, bv):
                return False
        return True
    if isinstance(a, StakQuotation) or isinstance(b, StakQuotation):
        return a is b
    if is_stak_num(a) and is_stak_num(b):
        return bool(a == b)
    if type(a) is not type(b):
        # Allow Python objects that aren't conflicting core types to compare normally only if
        # neither is a distinct Stak primitive, otherwise False.
        if isinstance(a, (int, float, str, list, dict)) or isinstance(b, (int, float, str, list, dict)):
            return False
    return bool(a == b)


def _dict_get_strict(d: dict[Any, Any], key: Any) -> tuple[bool, Any]:
    """Look up `key` in `d` while keeping Python `bool` and `int` keys distinct."""
    if not isinstance(key, (bool, int)):
        try:
            if key in d:
                return True, d[key]
            return False, None
        except TypeError:
            return False, None
    key_is_bool = type(key) is bool
    for k, v in d.items():
        if (type(k) is bool) == key_is_bool and k == key:
            return True, v
    return False, None


def _dict_has_strict(d: dict[Any, Any], key: Any) -> bool:
    found, _ = _dict_get_strict(d, key)
    return found


def stak_repr(v: Any, _seen: set[int] | None = None) -> str:
    """Render a value for diagnostics, lists/maps, and stack snapshots."""
    if type(v) is bool:
        return "#1" if v else "#0"
    if v is None:
        return "#_"
    if type(v) is str:
        return repr(v)
    if type(v) is int or type(v) is float:
        return str(v)
    if isinstance(v, StakQuotation):
        return f"<quot {v.name}>"
    if isinstance(v, StakModuleExports):
        return f"<module {v.name}>"
    if isinstance(v, StakRecord):
        seen = set() if _seen is None else _seen
        obj_id = id(v)
        if obj_id in seen:
            return f"^{v._type.name}{{...}}"
        seen.add(obj_id)
        try:
            parts = ", ".join(
                f"{f}={stak_repr(v._values[f], seen)}" for f in v._type.fields
            )
            return f"^{v._type.name}{{{parts}}}"
        finally:
            seen.discard(obj_id)
    if isinstance(v, list):
        seen = set() if _seen is None else _seen
        obj_id = id(v)
        if obj_id in seen:
            return "[...]"
        seen.add(obj_id)
        try:
            return "[" + ", ".join(stak_repr(x, seen) for x in v) + "]"
        finally:
            seen.discard(obj_id)
    if isinstance(v, dict):
        seen = set() if _seen is None else _seen
        obj_id = id(v)
        if obj_id in seen:
            return "{...}"
        seen.add(obj_id)
        try:
            items = ", ".join(f"{stak_repr(k, seen)}: {stak_repr(val, seen)}" for k, val in v.items())
            return "{" + items + "}"
        finally:
            seen.discard(obj_id)
    return repr(v)


def stak_str(v: Any) -> str:
    """Human-readable Stak string representation (`>s`, interpolation, console I/O)."""
    if type(v) is str:
        return v
    if isinstance(v, (bool, int, float, list, dict, StakQuotation, StakRecord, StakModuleExports)) or v is None:
        return stak_repr(v)
    return str(v)


# ---------------------------------------------------------------------------
# Stack-Effect Contracts, Records, Quotations & Module Exports
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SlotSpec:
    """Runtime representation of a single stack-effect contract slot."""

    name: str
    type_tag: str | None = None
    variadic: bool = False
    bracketed: bool = False

    def format(self) -> str:
        prefix = "*" if self.variadic else ""
        core = f"[{self.name}]" if self.bracketed else self.name
        if self.type_tag is not None and not (self.bracketed and self.type_tag == "quot"):
            return f"{prefix}{core}:{self.type_tag}"
        return f"{prefix}{core}"


@dataclass(frozen=True, slots=True)
class ContractSpec:
    """Runtime stack-effect contract checked on quotation/word entry and exit."""

    inputs: tuple[SlotSpec, ...]
    outputs: tuple[SlotSpec, ...]

    def format(self) -> str:
        ins = " ".join(s.format() for s in self.inputs)
        outs = " ".join(s.format() for s in self.outputs)
        parts = [p for p in (ins, "--", outs) if p]
        return f"( {' '.join(parts)} )"


def _matches_type_tag(val: Any, tag: str | None) -> bool:
    """Check whether `val` satisfies a contract type tag."""
    if tag is None or tag == "any":
        return True
    if tag == "int":
        return is_stak_int(val)
    if tag == "float":
        return is_stak_float(val)
    if tag == "num":
        return is_stak_num(val)
    if tag == "str":
        return type(val) is str
    if tag == "bool":
        return type(val) is bool
    if tag == "null":
        return val is None
    if tag == "list":
        return isinstance(val, list)
    if tag == "map":
        return isinstance(val, dict)
    if tag == "quot":
        return isinstance(val, StakQuotation)
    # PascalCase record type name (e.g., "Vec")
    return isinstance(val, StakRecord) and val._type.name == tag


def _check_contract_entry(
    ctx: StakContext,
    quot: StakQuotation,
    contract: ContractSpec,
    call_loc: Span,
) -> int:
    """Validate stack depth and input slot types before executing `quot`."""
    inputs = contract.inputs
    has_var = any(s.variadic for s in inputs)
    depth = len(ctx.stack)

    if not has_var:
        required = len(inputs)
        if depth < required:
            raise ctx.make_error(
                StackContractError,
                f"Contract entry violation for '{quot.name}' {contract.format()}: "
                f"expected at least {required} item(s) on stack, got {depth}.",
                call_loc,
            )
        base = depth - required
        for idx, slot in enumerate(inputs):
            val = ctx.stack[base + idx]
            if not _matches_type_tag(val, slot.type_tag):
                raise ctx.make_error(
                    StackContractError,
                    f"Contract entry type violation for '{quot.name}' {contract.format()}: "
                    f"input slot '{slot.name}' expected <{slot.type_tag}>, got <{stak_type_tag(val)}>.",
                    call_loc,
                )
        return depth

    min_required = sum(1 for s in inputs if not s.variadic)
    if depth < min_required:
        raise ctx.make_error(
            StackContractError,
            f"Contract entry violation for '{quot.name}' {contract.format()}: "
            f"expected at least {min_required} item(s) on stack, got {depth}.",
            call_loc,
        )
    last_var_idx = max(i for i, s in enumerate(inputs) if s.variadic)
    trailing = inputs[last_var_idx + 1 :]
    base = depth - len(trailing)
    for idx, slot in enumerate(trailing):
        val = ctx.stack[base + idx]
        if not _matches_type_tag(val, slot.type_tag):
            raise ctx.make_error(
                StackContractError,
                f"Contract entry type violation for '{quot.name}' {contract.format()}: "
                f"input slot '{slot.name}' expected <{slot.type_tag}>, got <{stak_type_tag(val)}>.",
                call_loc,
            )
    return depth


def _check_contract_exit(
    ctx: StakContext,
    quot: StakQuotation,
    contract: ContractSpec,
    depth_before: int,
    call_loc: Span,
) -> None:
    """Validate stack depth delta and output slot types after executing `quot`."""
    inputs = contract.inputs
    outputs = contract.outputs
    has_in_var = any(s.variadic for s in inputs)
    has_out_var = any(s.variadic for s in outputs)
    depth_after = len(ctx.stack)
    err_loc = quot.def_loc if quot.def_loc is not None else call_loc

    if not has_in_var and not has_out_var:
        expected_depth = depth_before - len(inputs) + len(outputs)
        if depth_after != expected_depth:
            expected_delta = len(outputs) - len(inputs)
            actual_delta = depth_after - depth_before
            raise ctx.make_error(
                StackContractError,
                f"Contract exit violation for '{quot.name}' {contract.format()}: "
                f"expected stack depth {expected_depth} (delta {expected_delta:+d}), "
                f"got depth {depth_after} (delta {actual_delta:+d}).",
                err_loc,
            )
    else:
        min_out = sum(1 for s in outputs if not s.variadic)
        if depth_after < min_out:
            raise ctx.make_error(
                StackContractError,
                f"Contract exit violation for '{quot.name}' {contract.format()}: "
                f"expected at least {min_out} output item(s) on stack, got {depth_after}.",
                err_loc,
            )

    if not has_out_var:
        base = depth_after - len(outputs)
        for idx, slot in enumerate(outputs):
            val = ctx.stack[base + idx]
            if not _matches_type_tag(val, slot.type_tag):
                raise ctx.make_error(
                    StackContractError,
                    f"Contract exit type violation for '{quot.name}' {contract.format()}: "
                    f"output slot '{slot.name}' expected <{slot.type_tag}>, got <{stak_type_tag(val)}>.",
                    err_loc,
                )
    else:
        last_var_idx = max(i for i, s in enumerate(outputs) if s.variadic)
        trailing = outputs[last_var_idx + 1 :]
        base = depth_after - len(trailing)
        for idx, slot in enumerate(trailing):
            val = ctx.stack[base + idx]
            if not _matches_type_tag(val, slot.type_tag):
                raise ctx.make_error(
                    StackContractError,
                    f"Contract exit type violation for '{quot.name}' {contract.format()}: "
                    f"output slot '{slot.name}' expected <{slot.type_tag}>, got <{stak_type_tag(val)}>.",
                    err_loc,
                )


class StakRecordType:
    """Descriptor for a named Stak record type (`{ "x" "y" } ^= Vec`)."""

    __slots__ = ("name", "fields", "_field_set")

    def __init__(self, name: str, fields: tuple[str, ...]) -> None:
        seen: set[str] = set()
        for f in fields:
            if not isinstance(f, str) or not _RECORD_FIELD_RE.match(f):
                raise StakValueError(f"Invalid record field name {f!r} in '{name}'.")
            if f in seen:
                raise StakValueError(f"Duplicate record field name {f!r} in '{name}'.")
            seen.add(f)
        self.name = name
        self.fields = tuple(fields)
        self._field_set = frozenset(self.fields)

    def has_field(self, field_name: str) -> bool:
        return field_name in self._field_set

    def __repr__(self) -> str:
        return f"<record-type {self.name}({', '.join(self.fields)})>"


class StakRecord:
    """Runtime instance of a named Stak record (`^Vec`)."""

    __slots__ = ("_type", "_values")

    def __init__(self, rec_type: StakRecordType, values: dict[str, Any]) -> None:
        self._type = rec_type
        self._values = values

    def copy_with(self, field_name: str, val: Any) -> StakRecord:
        copied = dict(self._values)
        copied[field_name] = val
        return StakRecord(self._type, copied)

    def to_dict(self) -> dict[str, Any]:
        return dict(self._values)

    def __bool__(self) -> bool:
        return True

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, StakRecord):
            return False
        return stak_eq(self, other)

    def __repr__(self) -> str:
        return stak_repr(self)


@dataclass(frozen=True, slots=True)
class StakModuleExports:
    """Exported bindings produced by executing a Stak module."""

    words: dict[str, StakQuotation] = field(default_factory=dict)
    consts: dict[str, Any] = field(default_factory=dict)
    records: dict[str, StakRecordType] = field(default_factory=dict)
    name: str = "<module>"

    def __repr__(self) -> str:
        return f"<module {self.name}>"


class StakQuotation:
    """First-class executable quotation closure or named word."""

    __slots__ = ("fn", "name", "contract", "is_word", "def_loc", "ctx")

    def __init__(
        self,
        fn: Callable[[StakContext], None],
        *,
        name: str = "<quot>",
        contract: ContractSpec | None = None,
        is_word: bool = False,
        def_loc: Span | None = None,
        ctx: StakContext | None = None,
    ) -> None:
        self.fn = fn
        self.name = name
        self.contract = contract
        self.is_word = is_word
        self.def_loc = def_loc
        self.ctx = ctx

    def __bool__(self) -> bool:
        return True

    def __repr__(self) -> str:
        return f"<quot {self.name}>"

    def __call__(self, *args: Any) -> Any:
        """Python FFI callback adapter: run on a fresh sub-stack initialized with `args`."""
        cb_ctx = self.ctx if self.ctx is not None else StakContext()
        call_loc = self.def_loc if self.def_loc is not None else Span("<py-callback>", 0, 0)
        saved_word_depth = cb_ctx.word_depth
        cb_ctx.word_depth = 0
        try:
            sub = cb_ctx.eval_substack(
                lambda c: self.invoke(c, call_loc),
                initial=list(args),
            )
        finally:
            cb_ctx.word_depth = saved_word_depth
        if len(sub) == 0:
            return None
        if len(sub) == 1:
            return sub[0]
        return tuple(sub)

    def invoke(self, ctx: StakContext, call_loc: Span, *, bind_self: bool = True) -> None:
        """Execute this quotation or named word against `ctx`."""
        contract = self.contract if ctx.check_contracts else None
        depth_before = 0
        if contract is not None:
            depth_before = _check_contract_entry(ctx, self, contract, call_loc)

        ctx.call_stack.append(
            CallFrame(
                name=self.name,
                file=call_loc.file,
                line=call_loc.line,
                col=call_loc.col,
            )
        )
        should_bind_self = bind_self or self.is_word
        if should_bind_self:
            ctx.self_stack.append(self)
        if self.is_word:
            ctx.word_depth += 1
        returned_normally = False
        try:
            self.fn(ctx)
            returned_normally = True
        except _StakReturn:
            if not self.is_word:
                raise
            returned_normally = True
        finally:
            if self.is_word:
                ctx.word_depth -= 1
            if should_bind_self:
                ctx.self_stack.pop()
            if returned_normally and contract is not None:
                try:
                    _check_contract_exit(ctx, self, contract, depth_before, call_loc)
                finally:
                    ctx.call_stack.pop()
            else:
                ctx.call_stack.pop()


# ---------------------------------------------------------------------------
# Runtime Execution Context
# ---------------------------------------------------------------------------


class StakContext:
    """Execution state for a Stak program or REPL session."""

    def __init__(
        self,
        *,
        args: list[str] | None = None,
        check_contracts: bool = True,
        stdout: TextIO | None = None,
        stderr: TextIO | None = None,
        stdin: TextIO | None = None,
        sources: dict[str, str] | None = None,
        loader: ModuleLoader | None = None,
    ) -> None:
        self.stack: list[Any] = []
        self.call_stack: list[CallFrame] = []
        self.self_stack: list[StakQuotation] = []
        self.implicit_stack: list[dict[str, Any]] = []
        self.word_depth: int = 0
        self.check_contracts: bool = check_contracts
        self.args: list[str] = list(args) if args is not None else []
        self.stdout: TextIO = sys.stdout if stdout is None else stdout
        self.stderr: TextIO = sys.stderr if stderr is None else stderr
        self.stdin: TextIO = sys.stdin if stdin is None else stdin
        self.sources: dict[str, str] = dict(sources) if sources is not None else {}
        self._loader: ModuleLoader | None = loader

    @property
    def loader(self) -> ModuleLoader:
        if self._loader is None:
            from .loader import ModuleLoader

            self._loader = ModuleLoader()
        return self._loader

    @loader.setter
    def loader(self, value: ModuleLoader) -> None:
        self._loader = value

    def register_source(self, file: str, source: str | None) -> None:
        if source is not None:
            self.sources[file] = source

    def _get_source(self, file: str) -> str | None:
        if file in self.sources:
            return self.sources[file]
        if file and not file.startswith("<"):
            try:
                if os.path.isfile(file):
                    text = Path(file).read_text(encoding="utf-8")
                    self.sources[file] = text
                    return text
            except OSError:
                pass
        return None

    def snapshot_stack(self) -> list[tuple[str, str]]:
        return [(stak_type_tag(v), stak_repr(v)) for v in self.stack]

    def make_error(
        self,
        exc_cls: type[StakError],
        msg: str,
        loc: Span,
        *,
        hint: str | None = None,
    ) -> StakError:
        return exc_cls(
            msg,
            file=loc.file,
            line=loc.line,
            col=loc.col,
            hint=hint,
            source=self._get_source(loc.file),
            stack_snapshot=self.snapshot_stack(),
            call_trace=list(self.call_stack),
        )

    def push(self, value: Any) -> None:
        self.stack.append(value)

    def pop(self, loc: Span, op_name: str | None = None) -> Any:
        if not self.stack:
            label = f"'{op_name}'" if op_name else "operation"
            raise self.make_error(
                StackUnderflowError,
                f"Stack underflow in {label}: expected at least 1 item, but stack is empty.",
                loc,
            )
        return self.stack.pop()

    def pop_n(self, n: int, loc: Span, op_name: str | None = None) -> tuple[Any, ...]:
        if len(self.stack) < n:
            label = f"'{op_name}'" if op_name else "operation"
            raise self.make_error(
                StackUnderflowError,
                f"Stack underflow in {label}: expected {n} item(s), but stack depth is {len(self.stack)}.",
                loc,
            )
        if n == 0:
            return ()
        items = tuple(self.stack[-n:])
        del self.stack[-n:]
        return items

    def peek(self, loc: Span, op_name: str | None = None) -> Any:
        if not self.stack:
            label = f"'{op_name}'" if op_name else "operation"
            raise self.make_error(
                StackUnderflowError,
                f"Stack underflow in {label}: expected at least 1 item, but stack is empty.",
                loc,
            )
        return self.stack[-1]

    def get_implicit(self, name: str, loc: Span) -> Any:
        if name == "_args":
            return list(self.args)
        if name == "_env":
            return dict(os.environ)
        if name == "_cwd":
            return os.getcwd()
        if name == "_self":
            if self.self_stack:
                return self.self_stack[-1]
            raise self.make_error(
                StakNameError,
                "Implicit variable '_self' is not bound in this context.",
                loc,
                hint="'_self' is only available inside a word or quotation.",
            )
        for frame in reversed(self.implicit_stack):
            if name in frame:
                return frame[name]
        hint = None
        if name == "_i":
            hint = "'_i' is only available inside loop/iteration combinators ('#:', '!:', '~:', '?~', '/', '//')."
        elif name == "_err":
            hint = "'_err' is only available inside the handler quotation of '!?'"
        elif name == "_self":
            hint = "'_self' is only available inside a word or quotation."
        raise self.make_error(
            StakNameError,
            f"Implicit variable '{name}' is not bound in this context.",
            loc,
            hint=hint,
        )

    def eval_substack(
        self,
        fn: Callable[[StakContext], None],
        initial: list[Any] | None = None,
    ) -> list[Any]:
        """Run `fn(self)` on an isolated sub-stack, always restoring the outer stack."""
        outer = self.stack
        sub: list[Any] = [] if initial is None else list(initial)
        self.stack = sub
        try:
            fn(self)
        finally:
            self.stack = outer
        return sub

    def eval_list(self, fn: Callable[[StakContext], None]) -> list[Any]:
        return self.eval_substack(fn)

    def eval_map(self, fn: Callable[[StakContext], None], loc: Span) -> dict[Any, Any]:
        sub = self.eval_substack(fn)
        if len(sub) % 2 != 0:
            raise self.make_error(
                StakValueError,
                f"Map literal '%{{ ... }}' requires an even number of items (key-value pairs), got {len(sub)}.",
                loc,
            )
        result: dict[Any, Any] = {}
        for idx in range(0, len(sub), 2):
            key = sub[idx]
            val = sub[idx + 1]
            try:
                hash(key)
            except TypeError:
                raise self.make_error(
                    StakTypeError,
                    f"Map key of type <{stak_type_tag(key)}> is not hashable.",
                    loc,
                ) from None
            result[key] = val
        return result

    def eval_interp(self, fn: Callable[[StakContext], None], loc: Span) -> str:
        sub = self.eval_substack(fn)
        if len(sub) != 1:
            raise self.make_error(
                StackContractError,
                f"String interpolation '{{...}}' must produce exactly 1 value, got {len(sub)}.",
                loc,
            )
        return stak_str(sub[0])


# ---------------------------------------------------------------------------
# Codegen Support Helpers (Lookup, Destructuring, Attributes, Error Raising)
# ---------------------------------------------------------------------------


_ENGLISH_BOOL_NULL_HINTS = {"true", "false", "null", "none", "nil"}
_ENGLISH_KEYWORD_HINTS = {
    "if",
    "else",
    "elif",
    "def",
    "fn",
    "func",
    "function",
    "while",
    "for",
    "return",
    "let",
    "var",
    "const",
    "import",
    "try",
    "catch",
    "throw",
    "and",
    "or",
    "not",
    "print",
}


def undefined_name_hint(name: str, kind: str) -> str | None:
    """Return a helpful plain-English hint for common undefined names."""
    if name == "_self":
        return "'_self' is only available inside a word or quotation."
    if kind == "local":
        if name in _ENGLISH_BOOL_NULL_HINTS:
            return "Did you mean '#1' (true), '#0' (false), or '#_' (null)?"
        if name in _ENGLISH_KEYWORD_HINTS:
            return (
                "Stak has no English keywords — use '?:' (if/else), '=:' (define), "
                "'@:' (while), '!:' (each), '^!' (return), '<<' (print)."
            )
    if kind == "word":
        return f"Define '{name}' with '[ ... ] =: {name}' before calling it."
    if kind == "record":
        return f"Define record '{name}' with '{{ \"field\" ... }} ^= {name}' before using it."
    return None


def raise_name_error(ctx: StakContext, name: str, kind: str, loc: Span) -> None:
    hint = undefined_name_hint(name, kind)
    raise ctx.make_error(
        StakNameError,
        f"Undefined {kind} '{name}'.",
        loc,
        hint=hint,
    )


def raise_mutability_error(ctx: StakContext, name: str, loc: Span) -> None:
    raise ctx.make_error(
        StakMutabilityError,
        f"Cannot reassign immutable binding '{name}' with ':={name}'.",
        loc,
        hint=f"Declare mutable locals with '::{name}' to allow reassignment via ':={name}'.",
    )


def not_implemented(ctx: StakContext, feature: str, loc: Span) -> None:
    raise ctx.make_error(
        StakRuntimeError,
        f"{feature} is not yet implemented.",
        loc,
    )


def get_word(
    ctx: StakContext,
    mod_words: dict[str, StakQuotation],
    name: str,
    loc: Span,
) -> StakQuotation:
    q = mod_words.get(name)
    if q is None:
        raise ctx.make_error(
            StakNameError,
            f"Undefined word '{name}'.",
            loc,
            hint=f"Define '{name}' with '[ ... ] =: {name}' before calling it.",
        )
    return q


def get_local_word(
    ctx: StakContext,
    cell: list[StakQuotation | None],
    name: str,
    loc: Span,
) -> StakQuotation:
    q = cell[0]
    if q is None:
        raise ctx.make_error(
            StakNameError,
            f"Word '{name}' was referenced before its definition executed.",
            loc,
        )
    return q


def get_const(
    ctx: StakContext,
    mod_consts: dict[str, Any],
    name: str,
    loc: Span,
) -> Any:
    if name not in mod_consts:
        raise ctx.make_error(
            StakNameError,
            f"Undefined constant '{name}'.",
            loc,
        )
    return mod_consts[name]


def make_record_type(
    ctx: StakContext,
    name: str,
    fields: tuple[str, ...],
    loc: Span,
) -> StakRecordType:
    try:
        return StakRecordType(name, fields)
    except StakValueError as exc:
        raise ctx.make_error(StakValueError, exc.msg, loc) from None


def get_record(
    ctx: StakContext,
    mod_records: dict[str, StakRecordType],
    name: str,
    loc: Span,
) -> StakRecordType:
    rec_type = mod_records.get(name)
    if rec_type is None:
        raise ctx.make_error(
            StakNameError,
            f"Undefined record type '{name}'.",
            loc,
            hint=f"Declare '{name}' with '{{ \"field1\" ... }} ^= {name}' before using '^{name}' or '?{name}'.",
        )
    return rec_type


def get_local_record(
    ctx: StakContext,
    cell: list[StakRecordType | None],
    name: str,
    loc: Span,
) -> StakRecordType:
    rec_type = cell[0]
    if rec_type is None:
        raise ctx.make_error(
            StakNameError,
            f"Record type '{name}' was referenced before its definition executed.",
            loc,
        )
    return rec_type


def record_new(ctx: StakContext, rec_type: StakRecordType, loc: Span) -> None:
    vals = ctx.pop_n(len(rec_type.fields), loc, f"^{rec_type.name}")
    ctx.push(StakRecord(rec_type, dict(zip(rec_type.fields, vals))))


def record_is(ctx: StakContext, rec_type: StakRecordType, loc: Span) -> None:
    val = ctx.pop(loc, f"?{rec_type.name}")
    ctx.push(isinstance(val, StakRecord) and val._type is rec_type)


def invoke_value(ctx: StakContext, val: Any, loc: Span, label: str = "@") -> None:
    if not isinstance(val, StakQuotation):
        raise ctx.make_error(
            StakTypeError,
            f"Cannot invoke <{stak_type_tag(val)}> with '{label}'; expected a <quot>.",
            loc,
        )
    val.invoke(ctx, loc)


def destruct_list(
    ctx: StakContext,
    count: int,
    has_rest: bool,
    loc: Span,
) -> tuple[Any, ...]:
    """Pop a list from TOS and return unpacked target values (plus rest list if `has_rest`)."""
    val = ctx.pop(loc, ":{ ... }")
    if not isinstance(val, list):
        raise ctx.make_error(
            StakTypeError,
            f"List destructuring ':{{ ... }}' expected a <list>, got <{stak_type_tag(val)}>.",
            loc,
        )
    if has_rest:
        if len(val) < count:
            raise ctx.make_error(
                StakValueError,
                f"List destructuring expected at least {count} item(s), got {len(val)}.",
                loc,
            )
        return (*val[:count], list(val[count:]))
    if len(val) != count:
        raise ctx.make_error(
            StakValueError,
            f"List destructuring expected exactly {count} item(s), got {len(val)}.",
            loc,
        )
    return tuple(val)


def destruct_map(ctx: StakContext, keys: tuple[str, ...], loc: Span) -> tuple[Any, ...]:
    """Pop a map or record from TOS and extract the requested keys/fields in order."""
    val = ctx.pop(loc, ":%{ ... }")
    if isinstance(val, dict):
        out: list[Any] = []
        for k in keys:
            if k not in val:
                raise ctx.make_error(
                    StakKeyError,
                    f"Key {k!r} not found during map destructuring.",
                    loc,
                )
            out.append(val[k])
        return tuple(out)
    if isinstance(val, StakRecord):
        out = []
        for k in keys:
            if not val._type.has_field(k):
                raise ctx.make_error(
                    StakKeyError,
                    f"Record '{val._type.name}' has no field {k!r} during destructuring.",
                    loc,
                )
            out.append(val._values[k])
        return tuple(out)
    raise ctx.make_error(
        StakTypeError,
        f"Map destructuring ':%{{ ... }}' expected a <map> or <rec:...>, got <{stak_type_tag(val)}>.",
        loc,
    )


def attr_get(ctx: StakContext, name: str, loc: Span) -> None:
    obj = ctx.pop(loc, f".{name}")
    if isinstance(obj, dict):
        if name not in obj:
            raise ctx.make_error(
                StakKeyError,
                f"Map has no key {name!r} for '.{name}'.",
                loc,
            )
        ctx.push(obj[name])
        return
    if isinstance(obj, StakRecord):
        if not obj._type.has_field(name):
            raise ctx.make_error(
                StakKeyError,
                f"Record '{obj._type.name}' has no field {name!r} for '.{name}'.",
                loc,
            )
        ctx.push(obj._values[name])
        return
    if isinstance(obj, StakModuleExports):
        raise ctx.make_error(
            StakTypeError,
            f"Cannot use spaced '.{name}' on Stak module '{obj.name}'.",
            loc,
            hint=f"Access Stak module exports without whitespace: 'MOD.{name}'.",
        )
    if stak_type_tag(obj) == "py":
        try:
            ctx.push(getattr(obj, name))
        except AttributeError:
            raise ctx.make_error(
                StakKeyError,
                f"Python object of type '{type(obj).__name__}' has no attribute {name!r} for '.{name}'.",
                loc,
            ) from None
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot read '.{name}' from <{stak_type_tag(obj)}>.",
        loc,
    )


def attr_set(ctx: StakContext, name: str, loc: Span) -> None:
    obj, val = ctx.pop_n(2, loc, f".={name}")
    if isinstance(obj, dict):
        copied = dict(obj)
        copied[name] = val
        ctx.push(copied)
        return
    if isinstance(obj, StakRecord):
        if not obj._type.has_field(name):
            raise ctx.make_error(
                StakKeyError,
                f"Record '{obj._type.name}' has no field {name!r} for '.={name}'.",
                loc,
            )
        ctx.push(obj.copy_with(name, val))
        return
    hint = None
    if stak_type_tag(obj) == "py":
        hint = f"Use '.!{name}' to mutate an attribute on a Python object in place."
    raise ctx.make_error(
        StakTypeError,
        f"Cannot apply '.={name}' to <{stak_type_tag(obj)}>.",
        loc,
        hint=hint,
    )


def attr_mut(ctx: StakContext, name: str, loc: Span) -> None:
    obj, val = ctx.pop_n(2, loc, f".!{name}")
    if isinstance(obj, dict):
        obj[name] = val
        return
    if isinstance(obj, StakRecord):
        if not obj._type.has_field(name):
            raise ctx.make_error(
                StakKeyError,
                f"Record '{obj._type.name}' has no field {name!r} for '.!{name}'.",
                loc,
            )
        obj._values[name] = val
        return
    if isinstance(obj, StakModuleExports):
        raise ctx.make_error(
            StakTypeError,
            f"Cannot mutate attribute '.!{name}' on Stak module '{obj.name}'.",
            loc,
        )
    if stak_type_tag(obj) == "py":
        try:
            setattr(obj, name, val)
        except AttributeError as exc:
            raise ctx.make_error(
                StakKeyError,
                f"Cannot set attribute {name!r} on Python object of type '{type(obj).__name__}': {exc}",
                loc,
            ) from None
        except TypeError as exc:
            raise ctx.make_error(
                StakTypeError,
                f"Cannot set attribute {name!r} on Python object of type '{type(obj).__name__}': {exc}",
                loc,
            ) from None
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot apply '.!{name}' to <{stak_type_tag(obj)}>.",
        loc,
    )


# ---------------------------------------------------------------------------
# Module Imports (`=>`, `=%`), Qualified Access & Python 3 FFI Bridge
# ---------------------------------------------------------------------------


def import_stak(
    ctx: StakContext,
    path: str,
    importer_file: str,
    loc: Span,
) -> StakModuleExports:
    """Import a local Stak `.sk` module via `ctx.loader`."""
    return ctx.loader.load(ctx, path, importer_file, loc)


def import_py(ctx: StakContext, module_name: str, loc: Span) -> types.ModuleType:
    """Import a Python 3 module via `importlib.import_module`."""
    try:
        return importlib.import_module(module_name)
    except (ImportError, ValueError) as exc:
        raise ctx.make_error(
            StakImportError,
            f"Failed to import Python module {module_name!r}: {exc}",
            loc,
        ) from None


def _require_stak_module(
    ctx: StakContext,
    val: Any,
    alias: str,
    member: str,
    loc: Span,
) -> StakModuleExports:
    if isinstance(val, StakModuleExports):
        return val
    hint = None
    if isinstance(val, types.ModuleType):
        hint = (
            f"'{alias}' is a Python module imported with '=%'; access its members with "
            f"whitespace-separated '.attr' or '.fn>' / '.fn>>' (e.g. '{alias} .{member}')."
        )
    raise ctx.make_error(
        StakTypeError,
        f"Cannot access '{alias}.{member}': '{alias}' is <{stak_type_tag(val)}>, not a Stak module.",
        loc,
        hint=hint,
    )


def qual_word(ctx: StakContext, mod_val: Any, alias: str, member: str, loc: Span) -> None:
    mod = _require_stak_module(ctx, mod_val, alias, member, loc)
    word = mod.words.get(member)
    if word is None:
        raise ctx.make_error(
            StakNameError,
            f"Stak module '{alias}' has no exported word '{member}'.",
            loc,
        )
    word.invoke(ctx, loc)


def qual_const(ctx: StakContext, mod_val: Any, alias: str, member: str, loc: Span) -> None:
    mod = _require_stak_module(ctx, mod_val, alias, member, loc)
    if member not in mod.consts:
        raise ctx.make_error(
            StakNameError,
            f"Stak module '{alias}' has no exported constant '{member}'.",
            loc,
        )
    ctx.push(mod.consts[member])


def qual_ref(ctx: StakContext, mod_val: Any, alias: str, member: str, loc: Span) -> None:
    mod = _require_stak_module(ctx, mod_val, alias, member, loc)
    word = mod.words.get(member)
    if word is None:
        raise ctx.make_error(
            StakNameError,
            f"Stak module '{alias}' has no exported word '{member}' for '{alias}.&{member}'.",
            loc,
        )
    ctx.push(word)


def qual_rec_new(ctx: StakContext, mod_val: Any, alias: str, member: str, loc: Span) -> None:
    mod = _require_stak_module(ctx, mod_val, alias, member, loc)
    rec_type = mod.records.get(member)
    if rec_type is None:
        raise ctx.make_error(
            StakNameError,
            f"Stak module '{alias}' has no exported record '{member}' for '{alias}.^{member}'.",
            loc,
        )
    record_new(ctx, rec_type, loc)


def qual_rec_is(ctx: StakContext, mod_val: Any, alias: str, member: str, loc: Span) -> None:
    mod = _require_stak_module(ctx, mod_val, alias, member, loc)
    rec_type = mod.records.get(member)
    if rec_type is None:
        raise ctx.make_error(
            StakNameError,
            f"Stak module '{alias}' has no exported record '{member}' for '{alias}.?{member}'.",
            loc,
        )
    record_is(ctx, rec_type, loc)


def _resolve_py_method(
    ctx: StakContext,
    obj: Any,
    name: str,
    suffix: str,
    loc: Span,
) -> Callable[..., Any]:
    op_label = f".{name}{suffix}"
    if isinstance(obj, StakModuleExports):
        raise ctx.make_error(
            StakTypeError,
            f"Cannot call Python method '{op_label}' on Stak module '{obj.name}'.",
            loc,
            hint=f"Call exported Stak module words directly without space or '>': 'MOD.{name}'.",
        )
    try:
        attr = getattr(obj, name)
    except AttributeError:
        raise ctx.make_error(
            StakKeyError,
            f"Object of type '{type(obj).__name__}' has no attribute {name!r} for '{op_label}'.",
            loc,
        ) from None
    if not callable(attr):
        raise ctx.make_error(
            StakTypeError,
            f"Attribute {name!r} on '{type(obj).__name__}' is not callable for '{op_label}'.",
            loc,
            hint=f"Use '.{name}' without '{suffix}' to read a non-callable attribute.",
        )
    return attr


def _validate_py_args(ctx: StakContext, args: Any, op_label: str, loc: Span) -> list[Any]:
    if not isinstance(args, list):
        raise ctx.make_error(
            StakTypeError,
            f"Python call '{op_label}' expected a <list> of positional arguments, got <{stak_type_tag(args)}>.",
            loc,
        )
    return args


def _validate_py_kwargs(ctx: StakContext, kwargs: Any, op_label: str, loc: Span) -> dict[str, Any]:
    if not isinstance(kwargs, dict):
        raise ctx.make_error(
            StakTypeError,
            f"Python call '{op_label}' expected a <map> of keyword arguments, got <{stak_type_tag(kwargs)}>.",
            loc,
        )
    for k in kwargs:
        if type(k) is not str:
            raise ctx.make_error(
                StakTypeError,
                f"Python call '{op_label}' keyword argument keys must be <str>, got <{stak_type_tag(k)}>.",
                loc,
            )
    return kwargs


def _call_py_ffi(
    ctx: StakContext,
    fn: Callable[..., Any],
    args: list[Any],
    kwargs: dict[str, Any] | None,
    loc: Span,
) -> Any:
    """Invoke a Python callable across FFI, wrapping raw Python exceptions with Stak diagnostics."""
    try:
        if kwargs is None:
            return fn(*args)
        return fn(*args, **kwargs)
    except (StakError, _StakReturn):
        raise
    except Exception as exc:
        raise StakPyError(
            str(exc) or type(exc).__name__,
            py_kind=type(exc).__name__,
            file=loc.file,
            line=loc.line,
            col=loc.col,
            source=ctx._get_source(loc.file),
            stack_snapshot=ctx.snapshot_stack(),
            call_trace=list(ctx.call_stack),
        ) from exc


def method_call_0(ctx: StakContext, name: str, loc: Span) -> None:
    obj = ctx.pop(loc, f".{name}>")
    fn = _resolve_py_method(ctx, obj, name, ">", loc)
    ctx.push(_call_py_ffi(ctx, fn, [], None, loc))


def method_call_n(ctx: StakContext, name: str, loc: Span) -> None:
    op_label = f".{name}>>"
    args_val, obj = ctx.pop_n(2, loc, op_label)
    args = _validate_py_args(ctx, args_val, op_label, loc)
    fn = _resolve_py_method(ctx, obj, name, ">>", loc)
    ctx.push(_call_py_ffi(ctx, fn, args, None, loc))


def method_call_kw(ctx: StakContext, name: str, loc: Span) -> None:
    op_label = f".{name}%>"
    args_val, kwargs_val, obj = ctx.pop_n(3, loc, op_label)
    args = _validate_py_args(ctx, args_val, op_label, loc)
    kwargs = _validate_py_kwargs(ctx, kwargs_val, op_label, loc)
    fn = _resolve_py_method(ctx, obj, name, "%>", loc)
    ctx.push(_call_py_ffi(ctx, fn, args, kwargs, loc))


def op_py_call(ctx: StakContext, loc: Span) -> None:
    args_val, fn = ctx.pop_n(2, loc, "@>")
    args = _validate_py_args(ctx, args_val, "@>", loc)
    if not callable(fn):
        raise ctx.make_error(
            StakTypeError,
            f"Cannot call <{stak_type_tag(fn)}> with '@>'; expected a callable Python object.",
            loc,
        )
    ctx.push(_call_py_ffi(ctx, fn, args, None, loc))


def op_py_call_kw(ctx: StakContext, loc: Span) -> None:
    args_val, kwargs_val, fn = ctx.pop_n(3, loc, "@%>")
    args = _validate_py_args(ctx, args_val, "@%>", loc)
    kwargs = _validate_py_kwargs(ctx, kwargs_val, "@%>", loc)
    if not callable(fn):
        raise ctx.make_error(
            StakTypeError,
            f"Cannot call <{stak_type_tag(fn)}> with '@%>'; expected a callable Python object.",
            loc,
        )
    ctx.push(_call_py_ffi(ctx, fn, args, kwargs, loc))


# ---------------------------------------------------------------------------
# 1. Stack Manipulation Operators
# ---------------------------------------------------------------------------


def op_dup(ctx: StakContext, loc: Span) -> None:
    a = ctx.peek(loc, "..")
    ctx.push(a)


def op_2dup(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, "..2")
    ctx.stack.extend((a, b, a, b))


def op_drop(ctx: StakContext, loc: Span) -> None:
    ctx.pop(loc, ".,")


def op_2drop(ctx: StakContext, loc: Span) -> None:
    ctx.pop_n(2, loc, ".,2")


def op_swap(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, "><")
    ctx.stack.extend((b, a))


def op_over(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, ".^")
    ctx.stack.extend((a, b, a))


def op_rot(ctx: StakContext, loc: Span) -> None:
    a, b, c = ctx.pop_n(3, loc, "~>")
    ctx.stack.extend((b, c, a))


def op_unrot(ctx: StakContext, loc: Span) -> None:
    a, b, c = ctx.pop_n(3, loc, "<~")
    ctx.stack.extend((c, a, b))


def op_nip(ctx: StakContext, loc: Span) -> None:
    _, b = ctx.pop_n(2, loc, ",.")
    ctx.push(b)


def op_tuck(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, "<>")
    ctx.stack.extend((b, a, b))


def op_depth(ctx: StakContext, loc: Span) -> None:
    ctx.push(len(ctx.stack))


# ---------------------------------------------------------------------------
# 2. Arithmetic & Polymorphic Operators
# ---------------------------------------------------------------------------


def _run_fold_step(
    ctx: StakContext,
    fn: StakQuotation,
    acc: Any,
    item: Any,
    idx: int,
    loc: Span,
    op_label: str,
) -> Any:
    ctx.implicit_stack.append({"_i": idx})
    outer = ctx.stack
    sub: list[Any] = [acc, item]
    ctx.stack = sub
    try:
        fn.invoke(ctx, loc)
    finally:
        ctx.stack = outer
        ctx.implicit_stack.pop()
    if len(sub) != 1:
        raise ctx.make_error(
            StackContractError,
            f"Fold '{op_label}' quotation must produce exactly 1 accumulator value, got {len(sub)}.",
            loc,
        )
    return sub[0]


def op_add(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, "+")
    if is_stak_num(a) and is_stak_num(b):
        ctx.push(a + b)
        return
    if type(a) is str and type(b) is str:
        ctx.push(a + b)
        return
    if isinstance(a, list) and isinstance(b, list):
        ctx.push(a + b)
        return
    if isinstance(a, dict) and isinstance(b, dict):
        ctx.push({**a, **b})
        return
    ta, tb = stak_type_tag(a), stak_type_tag(b)
    hint = None
    if ta == "str" or tb == "str":
        hint = "Use '>s' to convert values to string before concatenating with '+'."
    elif ta == "bool" or tb == "bool":
        hint = "Booleans are strict in Stak; use '>i' to convert '#1'/'#0' to an integer."
    raise ctx.make_error(
        StakTypeError,
        f"Cannot apply '+' to <{ta}> and <{tb}>.",
        loc,
        hint=hint,
    )


def op_sub(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, "-")
    if is_stak_num(a) and is_stak_num(b):
        ctx.push(a - b)
        return
    if type(a) is str and type(b) is str:
        ctx.push(a.replace(b, "") if b else a)
        return
    if isinstance(a, list) and isinstance(b, list):
        ctx.push([x for x in a if not any(stak_eq(x, y) for y in b)])
        return
    if isinstance(a, dict):
        ctx.push({k: v for k, v in a.items() if not stak_eq(k, b)})
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot apply '-' to <{stak_type_tag(a)}> and <{stak_type_tag(b)}>.",
        loc,
    )


def op_mul(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, "*")
    if is_stak_num(a) and is_stak_num(b):
        ctx.push(a * b)
        return
    if type(a) is str and is_stak_int(b):
        ctx.push(a * max(b, 0))
        return
    if isinstance(a, list) and is_stak_int(b):
        ctx.push(a * max(b, 0))
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot apply '*' to <{stak_type_tag(a)}> and <{stak_type_tag(b)}>.",
        loc,
    )


def op_div(ctx: StakContext, loc: Span) -> None:
    tos = ctx.peek(loc, "/")
    if isinstance(tos, StakQuotation):
        seq, init, fn = ctx.pop_n(3, loc, "/")
        if not isinstance(seq, (list, str)):
            raise ctx.make_error(
                StakTypeError,
                f"Fold '/' expected a <list> or <str> sequence, got <{stak_type_tag(seq)}>.",
                loc,
            )
        acc = init
        for idx, item in enumerate(seq):
            acc = _run_fold_step(ctx, fn, acc, item, idx, loc, "/")
        ctx.push(acc)
        return

    a, b = ctx.pop_n(2, loc, "/")
    if is_stak_num(a) and is_stak_num(b):
        if b == 0:
            raise ctx.make_error(StakValueError, "Division by zero.", loc)
        ctx.push(a / b)
        return
    if type(a) is str and type(b) is str:
        ctx.push(list(a) if b == "" else a.split(b))
        return
    if isinstance(a, list) and is_stak_int(b):
        if b <= 0:
            raise ctx.make_error(
                StakValueError,
                f"Chunk size for '/' must be a positive integer, got {b}.",
                loc,
            )
        ctx.push([a[i : i + b] for i in range(0, len(a), b)])
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot apply '/' to <{stak_type_tag(a)}> and <{stak_type_tag(b)}>.",
        loc,
    )


def op_floordiv(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, "//")
    if isinstance(b, StakQuotation):
        if not isinstance(a, (list, str)):
            raise ctx.make_error(
                StakTypeError,
                f"Fold1 '//' expected a <list> or <str> sequence, got <{stak_type_tag(a)}>.",
                loc,
            )
        if len(a) == 0:
            raise ctx.make_error(
                StakValueError,
                "Cannot fold an empty sequence with '//'.",
                loc,
                hint="Use '/' with an explicit initial value for sequences that may be empty.",
            )
        acc = a[0]
        for idx, item in enumerate(a[1:], start=1):
            acc = _run_fold_step(ctx, b, acc, item, idx, loc, "//")
        ctx.push(acc)
        return

    if is_stak_num(a) and is_stak_num(b):
        if b == 0:
            raise ctx.make_error(StakValueError, "Floor division by zero.", loc)
        ctx.push(a // b)
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot apply '//' to <{stak_type_tag(a)}> and <{stak_type_tag(b)}>.",
        loc,
    )


def op_mod(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, "%")
    if is_stak_num(a) and is_stak_num(b):
        if b == 0:
            raise ctx.make_error(StakValueError, "Modulo by zero.", loc)
        ctx.push(a % b)
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot apply '%' to <{stak_type_tag(a)}> and <{stak_type_tag(b)}>.",
        loc,
    )


def op_pow(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, "**")
    if is_stak_num(a) and is_stak_num(b):
        try:
            res = a**b
        except (ZeroDivisionError, OverflowError) as exc:
            raise ctx.make_error(StakValueError, f"Exponentiation failed: {exc}.", loc) from None
        if isinstance(res, complex):
            raise ctx.make_error(
                StakValueError,
                "Exponentiation produced a complex number, which Stak does not support.",
                loc,
            )
        ctx.push(res)
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot apply '**' to <{stak_type_tag(a)}> and <{stak_type_tag(b)}>.",
        loc,
    )


def op_neg_rev(ctx: StakContext, loc: Span) -> None:
    a = ctx.pop(loc, "~-")
    if is_stak_num(a):
        ctx.push(-a)
        return
    if type(a) is str:
        ctx.push(a[::-1])
        return
    if isinstance(a, list):
        ctx.push(list(reversed(a)))
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot apply '~-' to <{stak_type_tag(a)}>.",
        loc,
    )


# ---------------------------------------------------------------------------
# 3. Comparison, Logic & Membership Operators
# ---------------------------------------------------------------------------


def op_eq(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, "==")
    ctx.push(stak_eq(a, b))


def op_ne(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, "!=")
    ctx.push(not stak_eq(a, b))


def _check_ordered(ctx: StakContext, a: Any, b: Any, op_name: str, loc: Span) -> None:
    if (is_stak_num(a) and is_stak_num(b)) or (type(a) is str and type(b) is str):
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot compare <{stak_type_tag(a)}> and <{stak_type_tag(b)}> with '{op_name}'.",
        loc,
    )


def op_lt(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, "<")
    _check_ordered(ctx, a, b, "<", loc)
    ctx.push(a < b)


def op_le(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, "<=")
    _check_ordered(ctx, a, b, "<=", loc)
    ctx.push(a <= b)


def op_gt(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, ">")
    _check_ordered(ctx, a, b, ">", loc)
    ctx.push(a > b)


def op_ge(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, ">=")
    _check_ordered(ctx, a, b, ">=", loc)
    ctx.push(a >= b)


def op_not(ctx: StakContext, loc: Span) -> None:
    a = ctx.pop(loc, "!")
    ctx.push(not stak_truthy(a))


def op_and(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, "&&")
    if isinstance(a, StakQuotation) and isinstance(b, StakQuotation):
        a.invoke(ctx, loc, bind_self=False)
        res_a = ctx.pop(loc, "&&")
        if not stak_truthy(res_a):
            ctx.push(False)
            return
        b.invoke(ctx, loc, bind_self=False)
        res_b = ctx.pop(loc, "&&")
        ctx.push(stak_truthy(res_b))
        return
    ctx.push(stak_truthy(a) and stak_truthy(b))


def op_or(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, "||")
    if isinstance(a, StakQuotation) and isinstance(b, StakQuotation):
        a.invoke(ctx, loc, bind_self=False)
        res_a = ctx.pop(loc, "||")
        if stak_truthy(res_a):
            ctx.push(True)
            return
        b.invoke(ctx, loc, bind_self=False)
        res_b = ctx.pop(loc, "||")
        ctx.push(stak_truthy(res_b))
        return
    ctx.push(stak_truthy(a) or stak_truthy(b))


def op_null_coalesce(ctx: StakContext, loc: Span) -> None:
    a, b = ctx.pop_n(2, loc, "??")
    ctx.push(b if a is None else a)


def op_member(ctx: StakContext, loc: Span) -> None:
    val, seq = ctx.pop_n(2, loc, "~=")
    if type(seq) is str:
        if type(val) is not str:
            raise ctx.make_error(
                StakTypeError,
                f"Membership '~=' on <str> requires a <str> needle, got <{stak_type_tag(val)}>.",
                loc,
            )
        ctx.push(val in seq)
        return
    if isinstance(seq, list):
        ctx.push(any(stak_eq(val, item) for item in seq))
        return
    if isinstance(seq, dict):
        ctx.push(_dict_has_strict(seq, val))
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot test membership '~=' against <{stak_type_tag(seq)}>.",
        loc,
    )


# ---------------------------------------------------------------------------
# 4. Control Flow & Higher-Order Combinators
# ---------------------------------------------------------------------------


def _require_quot(ctx: StakContext, val: Any, op_name: str, loc: Span) -> StakQuotation:
    if not isinstance(val, StakQuotation):
        raise ctx.make_error(
            StakTypeError,
            f"Combinator '{op_name}' expected a <quot>, got <{stak_type_tag(val)}>.",
            loc,
        )
    return val


def op_call(ctx: StakContext, loc: Span) -> None:
    q = _require_quot(ctx, ctx.pop(loc, "@"), "@", loc)
    q.invoke(ctx, loc)


def op_ifelse(ctx: StakContext, loc: Span) -> None:
    cond, t_val, f_val = ctx.pop_n(3, loc, "?:")
    t_q = _require_quot(ctx, t_val, "?:", loc)
    f_q = _require_quot(ctx, f_val, "?:", loc)
    if stak_truthy(cond):
        t_q.invoke(ctx, loc, bind_self=False)
    else:
        f_q.invoke(ctx, loc, bind_self=False)


def op_when(ctx: StakContext, loc: Span) -> None:
    cond, t_val = ctx.pop_n(2, loc, "?.")
    t_q = _require_quot(ctx, t_val, "?.", loc)
    if stak_truthy(cond):
        t_q.invoke(ctx, loc, bind_self=False)


def op_unless(ctx: StakContext, loc: Span) -> None:
    cond, f_val = ctx.pop_n(2, loc, "?!")
    f_q = _require_quot(ctx, f_val, "?!", loc)
    if not stak_truthy(cond):
        f_q.invoke(ctx, loc, bind_self=False)


def op_while(ctx: StakContext, loc: Span) -> None:
    c_val, b_val = ctx.pop_n(2, loc, "@:")
    cond_q = _require_quot(ctx, c_val, "@:", loc)
    body_q = _require_quot(ctx, b_val, "@:", loc)
    while True:
        cond_q.invoke(ctx, loc, bind_self=False)
        res = ctx.pop(loc, "@:")
        if not stak_truthy(res):
            break
        body_q.invoke(ctx, loc, bind_self=False)


def op_repeat(ctx: StakContext, loc: Span) -> None:
    n, b_val = ctx.pop_n(2, loc, "#:")
    if not is_stak_int(n):
        raise ctx.make_error(
            StakTypeError,
            f"Repeat '#:' expected an <int> count, got <{stak_type_tag(n)}>.",
            loc,
        )
    body_q = _require_quot(ctx, b_val, "#:", loc)
    for idx in range(max(n, 0)):
        ctx.implicit_stack.append({"_i": idx})
        try:
            body_q.invoke(ctx, loc, bind_self=False)
        finally:
            ctx.implicit_stack.pop()


def op_map(ctx: StakContext, loc: Span) -> None:
    seq, fn_val = ctx.pop_n(2, loc, "~:")
    if not isinstance(seq, (list, str)):
        raise ctx.make_error(
            StakTypeError,
            f"Map '~:' expected a <list> or <str>, got <{stak_type_tag(seq)}>.",
            loc,
        )
    fn_q = _require_quot(ctx, fn_val, "~:", loc)
    out: list[Any] = []
    for idx, item in enumerate(seq):
        ctx.implicit_stack.append({"_i": idx})
        outer = ctx.stack
        sub: list[Any] = [item]
        ctx.stack = sub
        try:
            fn_q.invoke(ctx, loc)
        finally:
            ctx.stack = outer
            ctx.implicit_stack.pop()
        if len(sub) != 1:
            raise ctx.make_error(
                StackContractError,
                f"Map '~:' quotation must produce exactly 1 value per element, got {len(sub)}.",
                loc,
            )
        out.append(sub[0])
    ctx.push(out)


def op_filter(ctx: StakContext, loc: Span) -> None:
    seq, pred_val = ctx.pop_n(2, loc, "?~")
    if not isinstance(seq, (list, str)):
        raise ctx.make_error(
            StakTypeError,
            f"Filter '?~' expected a <list> or <str>, got <{stak_type_tag(seq)}>.",
            loc,
        )
    pred_q = _require_quot(ctx, pred_val, "?~", loc)
    out: list[Any] = []
    for idx, item in enumerate(seq):
        ctx.implicit_stack.append({"_i": idx})
        outer = ctx.stack
        sub: list[Any] = [item]
        ctx.stack = sub
        try:
            pred_q.invoke(ctx, loc)
        finally:
            ctx.stack = outer
            ctx.implicit_stack.pop()
        if len(sub) != 1:
            raise ctx.make_error(
                StackContractError,
                f"Filter '?~' predicate must produce exactly 1 value per element, got {len(sub)}.",
                loc,
            )
        if stak_truthy(sub[0]):
            out.append(item)
    ctx.push(out)


def op_each(ctx: StakContext, loc: Span) -> None:
    seq, body_val = ctx.pop_n(2, loc, "!:")
    if not isinstance(seq, (list, str)):
        raise ctx.make_error(
            StakTypeError,
            f"Each '!:' expected a <list> or <str>, got <{stak_type_tag(seq)}>.",
            loc,
        )
    body_q = _require_quot(ctx, body_val, "!:", loc)
    for idx, item in enumerate(seq):
        ctx.implicit_stack.append({"_i": idx})
        try:
            ctx.push(item)
            body_q.invoke(ctx, loc, bind_self=False)
        finally:
            ctx.implicit_stack.pop()


def op_dip(ctx: StakContext, loc: Span) -> None:
    x, q_val = ctx.pop_n(2, loc, "|>")
    q = _require_quot(ctx, q_val, "|>", loc)
    q.invoke(ctx, loc, bind_self=False)
    ctx.push(x)


def op_keep(ctx: StakContext, loc: Span) -> None:
    x, q_val = ctx.pop_n(2, loc, "<|")
    q = _require_quot(ctx, q_val, "<|", loc)
    ctx.push(x)
    q.invoke(ctx, loc, bind_self=False)
    ctx.push(x)


def op_bi(ctx: StakContext, loc: Span) -> None:
    x, q1_val, q2_val = ctx.pop_n(3, loc, "|:")
    q1 = _require_quot(ctx, q1_val, "|:", loc)
    q2 = _require_quot(ctx, q2_val, "|:", loc)
    ctx.push(x)
    q1.invoke(ctx, loc, bind_self=False)
    ctx.push(x)
    q2.invoke(ctx, loc, bind_self=False)


def op_try_catch(ctx: StakContext, loc: Span) -> None:
    risky_val, handler_val = ctx.pop_n(2, loc, "!?")
    risky_q = _require_quot(ctx, risky_val, "!?", loc)
    handler_q = _require_quot(ctx, handler_val, "!?", loc)
    saved_depth = len(ctx.stack)
    err_map: dict[str, Any] | None = None
    try:
        risky_q.invoke(ctx, loc, bind_self=False)
    except _StakReturn:
        raise
    except StakError as exc:
        if len(ctx.stack) > saved_depth:
            del ctx.stack[saved_depth:]
        err_map = exc.to_err_map()
    except Exception as exc:
        if len(ctx.stack) > saved_depth:
            del ctx.stack[saved_depth:]
        err_map = {
            "kind": type(exc).__name__,
            "msg": str(exc),
            "file": loc.file,
            "line": loc.line,
            "col": loc.col,
        }

    if err_map is not None:
        ctx.implicit_stack.append({"_err": err_map})
        try:
            handler_q.invoke(ctx, loc, bind_self=False)
        finally:
            ctx.implicit_stack.pop()


def op_throw(ctx: StakContext, loc: Span) -> None:
    msg = ctx.pop(loc, "!!")
    raise ctx.make_error(StakUserError, stak_str(msg), loc)


def op_return(ctx: StakContext, loc: Span) -> None:
    if ctx.word_depth <= 0:
        raise ctx.make_error(
            StakRuntimeError,
            "Early return '^!' cannot be executed outside a named word.",
            loc,
            hint="Use '^!' only inside a word defined with '[ ... ] =: WordName'.",
        )
    raise _StakReturn(loc)


# ---------------------------------------------------------------------------
# 5. Non-Mutating Collections, Strings & Ranges
# ---------------------------------------------------------------------------


def op_len(ctx: StakContext, loc: Span) -> None:
    seq = ctx.pop(loc, "#")
    if isinstance(seq, (str, list, dict)):
        ctx.push(len(seq))
        return
    if isinstance(seq, StakRecord):
        ctx.push(len(seq._type.fields))
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot get length '#' of <{stak_type_tag(seq)}>.",
        loc,
    )


def op_index(ctx: StakContext, loc: Span) -> None:
    seq, key = ctx.pop_n(2, loc, "$")
    if isinstance(seq, (str, list)):
        if not is_stak_int(key):
            raise ctx.make_error(
                StakTypeError,
                f"Index '$' on <{stak_type_tag(seq)}> requires an <int> index, got <{stak_type_tag(key)}>.",
                loc,
            )
        if key < -len(seq) or key >= len(seq):
            raise ctx.make_error(
                StakKeyError,
                f"Index {key} out of range for <{stak_type_tag(seq)}> of length {len(seq)}.",
                loc,
            )
        ctx.push(seq[key])
        return
    if isinstance(seq, dict):
        try:
            hash(key)
        except TypeError:
            raise ctx.make_error(
                StakTypeError,
                f"Map key of type <{stak_type_tag(key)}> is not hashable.",
                loc,
            ) from None
        found, val = _dict_get_strict(seq, key)
        if not found:
            raise ctx.make_error(
                StakKeyError,
                f"Key {stak_repr(key)} not found in map.",
                loc,
            )
        ctx.push(val)
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot index '$' into <{stak_type_tag(seq)}>.",
        loc,
    )


def op_slice(ctx: StakContext, loc: Span) -> None:
    seq, start, end = ctx.pop_n(3, loc, "$:")
    if not isinstance(seq, (str, list)):
        raise ctx.make_error(
            StakTypeError,
            f"Slice '$:' expected a <list> or <str>, got <{stak_type_tag(seq)}>.",
            loc,
        )
    if start is not None and not is_stak_int(start):
        raise ctx.make_error(
            StakTypeError,
            f"Slice '$:' start must be an <int> or '#_', got <{stak_type_tag(start)}>.",
            loc,
        )
    if end is not None and not is_stak_int(end):
        raise ctx.make_error(
            StakTypeError,
            f"Slice '$:' end must be an <int> or '#_', got <{stak_type_tag(end)}>.",
            loc,
        )
    ctx.push(seq[start:end])


def op_range_excl(ctx: StakContext, loc: Span) -> None:
    start, end = ctx.pop_n(2, loc, "..>")
    if not (is_stak_int(start) and is_stak_int(end)):
        raise ctx.make_error(
            StakTypeError,
            f"Range '..>' requires two <int> bounds, got <{stak_type_tag(start)}> and <{stak_type_tag(end)}>.",
            loc,
        )
    ctx.push(list(range(start, end)))


def op_range_incl(ctx: StakContext, loc: Span) -> None:
    start, end = ctx.pop_n(2, loc, "..=")
    if not (is_stak_int(start) and is_stak_int(end)):
        raise ctx.make_error(
            StakTypeError,
            f"Range '..=' requires two <int> bounds, got <{stak_type_tag(start)}> and <{stak_type_tag(end)}>.",
            loc,
        )
    ctx.push(list(range(start, end + 1)))


def op_append_copy(ctx: StakContext, loc: Span) -> None:
    lst, val = ctx.pop_n(2, loc, "<+")
    if not isinstance(lst, list):
        raise ctx.make_error(
            StakTypeError,
            f"Append '<+' expected a <list>, got <{stak_type_tag(lst)}>.",
            loc,
        )
    ctx.push([*lst, val])


def op_prepend_copy(ctx: StakContext, loc: Span) -> None:
    val, lst = ctx.pop_n(2, loc, "+>")
    if not isinstance(lst, list):
        raise ctx.make_error(
            StakTypeError,
            f"Prepend '+>' expected a <list>, got <{stak_type_tag(lst)}>.",
            loc,
        )
    ctx.push([val, *lst])


def _do_sort(ctx: StakContext, loc: Span, *, reverse: bool, op_name: str) -> None:
    tos = ctx.peek(loc, op_name)
    if isinstance(tos, StakQuotation):
        lst, key_q = ctx.pop_n(2, loc, op_name)
        if not isinstance(lst, list):
            raise ctx.make_error(
                StakTypeError,
                f"Sort '{op_name}' expected a <list>, got <{stak_type_tag(lst)}>.",
                loc,
            )
        keyed: list[tuple[Any, int, Any]] = []
        for idx, item in enumerate(lst):
            ctx.implicit_stack.append({"_i": idx})
            outer = ctx.stack
            sub: list[Any] = [item]
            ctx.stack = sub
            try:
                key_q.invoke(ctx, loc)
            finally:
                ctx.stack = outer
                ctx.implicit_stack.pop()
            if len(sub) != 1:
                raise ctx.make_error(
                    StackContractError,
                    f"Sort '{op_name}' key quotation must produce exactly 1 value, got {len(sub)}.",
                    loc,
                )
            keyed.append((sub[0], idx, item))
        keys = [entry[0] for entry in keyed]
        if any(type(k) is bool for k in keys) and any(type(k) is not bool for k in keys):
            raise ctx.make_error(
                StakTypeError,
                f"Sort '{op_name}' cannot mix <bool> keys with non-boolean keys.",
                loc,
            )
        try:
            keyed.sort(key=lambda entry: entry[0], reverse=reverse)
        except TypeError as exc:
            raise ctx.make_error(
                StakTypeError,
                f"Sort '{op_name}' could not compare keys: {exc}.",
                loc,
            ) from None
        ctx.push([entry[2] for entry in keyed])
        return

    lst = ctx.pop(loc, op_name)
    if not isinstance(lst, list):
        raise ctx.make_error(
            StakTypeError,
            f"Sort '{op_name}' expected a <list>, got <{stak_type_tag(lst)}>.",
            loc,
        )
    if any(type(x) is bool for x in lst) and any(type(x) is not bool for x in lst):
        raise ctx.make_error(
            StakTypeError,
            f"Sort '{op_name}' cannot mix <bool> elements with non-boolean elements.",
            loc,
        )
    try:
        ctx.push(sorted(lst, reverse=reverse))
    except TypeError as exc:
        raise ctx.make_error(
            StakTypeError,
            f"Sort '{op_name}' could not compare elements: {exc}.",
            loc,
        ) from None


def op_sort_asc(ctx: StakContext, loc: Span) -> None:
    _do_sort(ctx, loc, reverse=False, op_name="^<")


def op_sort_desc(ctx: StakContext, loc: Span) -> None:
    _do_sort(ctx, loc, reverse=True, op_name="^>")


def op_map_keys(ctx: StakContext, loc: Span) -> None:
    m = ctx.pop(loc, "%-")
    if isinstance(m, dict):
        ctx.push(list(m.keys()))
        return
    if isinstance(m, StakRecord):
        ctx.push(list(m._type.fields))
        return
    raise ctx.make_error(
        StakTypeError,
        f"Keys '%-' expected a <map> or <rec:...>, got <{stak_type_tag(m)}>.",
        loc,
    )


def op_map_vals(ctx: StakContext, loc: Span) -> None:
    m = ctx.pop(loc, "%+")
    if isinstance(m, dict):
        ctx.push(list(m.values()))
        return
    if isinstance(m, StakRecord):
        ctx.push([m._values[f] for f in m._type.fields])
        return
    raise ctx.make_error(
        StakTypeError,
        f"Values '%+' expected a <map> or <rec:...>, got <{stak_type_tag(m)}>.",
        loc,
    )


def op_map_entries(ctx: StakContext, loc: Span) -> None:
    m = ctx.pop(loc, "%:")
    if isinstance(m, dict):
        ctx.push([[k, v] for k, v in m.items()])
        return
    if isinstance(m, StakRecord):
        ctx.push([[f, m._values[f]] for f in m._type.fields])
        return
    raise ctx.make_error(
        StakTypeError,
        f"Entries '%:' expected a <map> or <rec:...>, got <{stak_type_tag(m)}>.",
        loc,
    )


def op_join(ctx: StakContext, loc: Span) -> None:
    lst, sep = ctx.pop_n(2, loc, "++")
    if not isinstance(lst, list):
        raise ctx.make_error(
            StakTypeError,
            f"Join '++' expected a <list>, got <{stak_type_tag(lst)}>.",
            loc,
        )
    if type(sep) is not str:
        raise ctx.make_error(
            StakTypeError,
            f"Join '++' separator must be a <str>, got <{stak_type_tag(sep)}>.",
            loc,
        )
    ctx.push(sep.join(stak_str(x) for x in lst))


def op_trim(ctx: StakContext, loc: Span) -> None:
    s = ctx.pop(loc, "~|")
    if type(s) is not str:
        raise ctx.make_error(
            StakTypeError,
            f"Trim '~|' expected a <str>, got <{stak_type_tag(s)}>.",
            loc,
        )
    ctx.push(s.strip())


def op_upper(ctx: StakContext, loc: Span) -> None:
    s = ctx.pop(loc, "~^")
    if type(s) is not str:
        raise ctx.make_error(
            StakTypeError,
            f"Uppercase '~^' expected a <str>, got <{stak_type_tag(s)}>.",
            loc,
        )
    ctx.push(s.upper())


def op_lower(ctx: StakContext, loc: Span) -> None:
    s = ctx.pop(loc, "~_")
    if type(s) is not str:
        raise ctx.make_error(
            StakTypeError,
            f"Lowercase '~_' expected a <str>, got <{stak_type_tag(s)}>.",
            loc,
        )
    ctx.push(s.lower())


def op_replace(ctx: StakContext, loc: Span) -> None:
    s, old, new = ctx.pop_n(3, loc, "~/")
    if type(s) is not str or type(old) is not str or type(new) is not str:
        raise ctx.make_error(
            StakTypeError,
            f"Replace '~/' requires three <str> operands, got <{stak_type_tag(s)}>, <{stak_type_tag(old)}>, <{stak_type_tag(new)}>.",
            loc,
        )
    ctx.push(s.replace(old, new))


# ---------------------------------------------------------------------------
# 5.2 Explicit Mutating Operators (`!` Prefix)
# ---------------------------------------------------------------------------


def op_mut_append(ctx: StakContext, loc: Span) -> None:
    lst, val = ctx.pop_n(2, loc, "!<+")
    if not isinstance(lst, list):
        raise ctx.make_error(
            StakTypeError,
            f"Mutating append '!<+' expected a <list>, got <{stak_type_tag(lst)}>.",
            loc,
        )
    lst.append(val)


def op_mut_pop(ctx: StakContext, loc: Span) -> None:
    lst = ctx.pop(loc, "!<-")
    if not isinstance(lst, list):
        raise ctx.make_error(
            StakTypeError,
            f"Mutating pop '!<-' expected a <list>, got <{stak_type_tag(lst)}>.",
            loc,
        )
    if len(lst) == 0:
        raise ctx.make_error(
            StakValueError,
            "Cannot pop from an empty list with '!<-'.",
            loc,
        )
    ctx.push(lst.pop())


def op_mut_set(ctx: StakContext, loc: Span) -> None:
    seq, key, val = ctx.pop_n(3, loc, "!:=")
    if isinstance(seq, list):
        if not is_stak_int(key):
            raise ctx.make_error(
                StakTypeError,
                f"Mutating set '!:=' on <list> requires an <int> index, got <{stak_type_tag(key)}>.",
                loc,
            )
        if key < -len(seq) or key >= len(seq):
            raise ctx.make_error(
                StakKeyError,
                f"Index {key} out of range for <list> of length {len(seq)}.",
                loc,
            )
        seq[key] = val
        return
    if isinstance(seq, dict):
        try:
            hash(key)
        except TypeError:
            raise ctx.make_error(
                StakTypeError,
                f"Map key of type <{stak_type_tag(key)}> is not hashable.",
                loc,
            ) from None
        seq[key] = val
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot apply '!:=' to <{stak_type_tag(seq)}>; expected a <list> or <map>.",
        loc,
    )


def op_mut_del(ctx: StakContext, loc: Span) -> None:
    seq, key = ctx.pop_n(2, loc, "!-")
    if isinstance(seq, list):
        if not is_stak_int(key):
            raise ctx.make_error(
                StakTypeError,
                f"Mutating delete '!-' on <list> requires an <int> index, got <{stak_type_tag(key)}>.",
                loc,
            )
        if key < -len(seq) or key >= len(seq):
            raise ctx.make_error(
                StakKeyError,
                f"Index {key} out of range for <list> of length {len(seq)}.",
                loc,
            )
        del seq[key]
        return
    if isinstance(seq, dict):
        try:
            hash(key)
        except TypeError:
            raise ctx.make_error(
                StakTypeError,
                f"Map key of type <{stak_type_tag(key)}> is not hashable.",
                loc,
            ) from None
        if not _dict_has_strict(seq, key):
            raise ctx.make_error(
                StakKeyError,
                f"Key {stak_repr(key)} not found in map for '!-'.",
                loc,
            )
        del seq[key]
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot apply '!-' to <{stak_type_tag(seq)}>; expected a <list> or <map>.",
        loc,
    )


# ---------------------------------------------------------------------------
# 6. Type Conversions & Inspection
# ---------------------------------------------------------------------------


def op_to_int(ctx: StakContext, loc: Span) -> None:
    v = ctx.pop(loc, ">i")
    if type(v) is bool:
        ctx.push(1 if v else 0)
        return
    if type(v) is int:
        ctx.push(v)
        return
    if type(v) is float:
        if math.isnan(v) or math.isinf(v):
            raise ctx.make_error(
                StakValueError,
                f"Cannot convert non-finite float {v!r} to <int>.",
                loc,
            )
        ctx.push(int(v))
        return
    if type(v) is str:
        try:
            ctx.push(int(v.strip(), 10))
        except ValueError:
            raise ctx.make_error(
                StakValueError,
                f"Cannot parse string {v!r} as base-10 <int>.",
                loc,
            ) from None
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot convert <{stak_type_tag(v)}> to <int> with '>i'.",
        loc,
    )


def op_to_float(ctx: StakContext, loc: Span) -> None:
    v = ctx.pop(loc, ">f")
    if is_stak_num(v):
        ctx.push(float(v))
        return
    if type(v) is str:
        try:
            ctx.push(float(v.strip()))
        except ValueError:
            raise ctx.make_error(
                StakValueError,
                f"Cannot parse string {v!r} as <float>.",
                loc,
            ) from None
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot convert <{stak_type_tag(v)}> to <float> with '>f'.",
        loc,
    )


def op_to_str(ctx: StakContext, loc: Span) -> None:
    v = ctx.pop(loc, ">s")
    ctx.push(stak_str(v))


def op_to_bool(ctx: StakContext, loc: Span) -> None:
    v = ctx.pop(loc, ">b")
    ctx.push(stak_truthy(v))


def op_to_list(ctx: StakContext, loc: Span) -> None:
    v = ctx.pop(loc, ">l")
    if type(v) is str:
        ctx.push(list(v))
        return
    if isinstance(v, list):
        ctx.push(list(v))
        return
    if isinstance(v, dict):
        ctx.push([[k, val] for k, val in v.items()])
        return
    try:
        ctx.push(list(v))
    except TypeError:
        raise ctx.make_error(
            StakTypeError,
            f"Cannot convert <{stak_type_tag(v)}> to <list> with '>l'.",
            loc,
        ) from None


def op_to_map(ctx: StakContext, loc: Span) -> None:
    v = ctx.pop(loc, ">m")
    if isinstance(v, dict):
        ctx.push(dict(v))
        return
    if isinstance(v, StakRecord):
        ctx.push(v.to_dict())
        return
    if isinstance(v, list):
        out: dict[Any, Any] = {}
        for idx, pair in enumerate(v):
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise ctx.make_error(
                    StakValueError,
                    f"'>m' expects a list of 2-element [key, val] pairs; invalid item at index {idx}.",
                    loc,
                )
            k, val = pair
            try:
                hash(k)
            except TypeError:
                raise ctx.make_error(
                    StakTypeError,
                    f"Map key of type <{stak_type_tag(k)}> is not hashable.",
                    loc,
                ) from None
            out[k] = val
        ctx.push(out)
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot convert <{stak_type_tag(v)}> to <map> with '>m'.",
        loc,
    )


def op_typeof(ctx: StakContext, loc: Span) -> None:
    v = ctx.pop(loc, "??t")
    ctx.push(stak_type_tag(v))


# ---------------------------------------------------------------------------
# 7. Console I/O Operators
# ---------------------------------------------------------------------------


def _read_stdin_line(ctx: StakContext) -> str | None:
    line = ctx.stdin.readline()
    if line == "":
        return None
    if line.endswith("\r\n"):
        return line[:-2]
    if line.endswith("\n"):
        return line[:-1]
    return line


def op_println(ctx: StakContext, loc: Span) -> None:
    v = ctx.pop(loc, "<<")
    ctx.stdout.write(stak_str(v) + "\n")
    ctx.stdout.flush()


def op_print(ctx: StakContext, loc: Span) -> None:
    v = ctx.pop(loc, "<.")
    ctx.stdout.write(stak_str(v))
    ctx.stdout.flush()


def op_eprintln(ctx: StakContext, loc: Span) -> None:
    v = ctx.pop(loc, "<!")
    ctx.stderr.write(stak_str(v) + "\n")
    ctx.stderr.flush()


def op_readln(ctx: StakContext, loc: Span) -> None:
    ctx.push(_read_stdin_line(ctx))


def op_prompt(ctx: StakContext, loc: Span) -> None:
    prompt = ctx.pop(loc, "?>p")
    ctx.stdout.write(stak_str(prompt))
    ctx.stdout.flush()
    ctx.push(_read_stdin_line(ctx))


# ---------------------------------------------------------------------------
# 7.2 Filesystem Standard Library (`$` Domain)
# ---------------------------------------------------------------------------


def _require_str(ctx: StakContext, val: Any, op_name: str, role: str, loc: Span) -> str:
    if type(val) is not str:
        raise ctx.make_error(
            StakTypeError,
            f"Operator '{op_name}' expected a <str> {role}, got <{stak_type_tag(val)}>.",
            loc,
        )
    return val


def op_fs_read(ctx: StakContext, loc: Span) -> None:
    path = _require_str(ctx, ctx.pop(loc, "$<"), "$<", "path", loc)
    try:
        ctx.push(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise ctx.make_error(
            StakIOError,
            f"Failed to read file {path!r}: {exc}",
            loc,
        ) from None


def op_fs_write(ctx: StakContext, loc: Span) -> None:
    content_val, path_val = ctx.pop_n(2, loc, "$>")
    content = _require_str(ctx, content_val, "$>", "content", loc)
    path = _require_str(ctx, path_val, "$>", "path", loc)
    try:
        Path(path).write_text(content, encoding="utf-8")
    except OSError as exc:
        raise ctx.make_error(
            StakIOError,
            f"Failed to write file {path!r}: {exc}",
            loc,
        ) from None


def op_fs_append(ctx: StakContext, loc: Span) -> None:
    content_val, path_val = ctx.pop_n(2, loc, "$>>")
    content = _require_str(ctx, content_val, "$>>", "content", loc)
    path = _require_str(ctx, path_val, "$>>", "path", loc)
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(content)
    except OSError as exc:
        raise ctx.make_error(
            StakIOError,
            f"Failed to append to file {path!r}: {exc}",
            loc,
        ) from None


def op_fs_exists(ctx: StakContext, loc: Span) -> None:
    path = _require_str(ctx, ctx.pop(loc, "$?"), "$?", "path", loc)
    ctx.push(os.path.exists(path))


def op_fs_list(ctx: StakContext, loc: Span) -> None:
    dir_path = _require_str(ctx, ctx.pop(loc, "$*"), "$*", "directory path", loc)
    try:
        ctx.push(sorted(os.listdir(dir_path)))
    except OSError as exc:
        raise ctx.make_error(
            StakIOError,
            f"Failed to list directory {dir_path!r}: {exc}",
            loc,
        ) from None


def op_fs_mkdir(ctx: StakContext, loc: Span) -> None:
    dir_path = _require_str(ctx, ctx.pop(loc, "$+"), "$+", "directory path", loc)
    try:
        os.makedirs(dir_path, exist_ok=True)
    except OSError as exc:
        raise ctx.make_error(
            StakIOError,
            f"Failed to create directory {dir_path!r}: {exc}",
            loc,
        ) from None


def op_fs_delete(ctx: StakContext, loc: Span) -> None:
    path = _require_str(ctx, ctx.pop(loc, "$-"), "$-", "file path", loc)
    try:
        os.unlink(path)
    except OSError as exc:
        raise ctx.make_error(
            StakIOError,
            f"Failed to delete file {path!r}: {exc}",
            loc,
        ) from None


def op_fs_join(ctx: StakContext, loc: Span) -> None:
    base_val, part_val = ctx.pop_n(2, loc, "$/")
    base = _require_str(ctx, base_val, "$/", "base path", loc)
    part = _require_str(ctx, part_val, "$/", "path segment", loc)
    ctx.push(os.path.join(base, part))


# ---------------------------------------------------------------------------
# 7.3 JSON Standard Library (`%` Domain)
# ---------------------------------------------------------------------------


def _json_default(obj: Any) -> Any:
    if isinstance(obj, StakRecord):
        return obj.to_dict()
    raise TypeError(f"Object of type <{stak_type_tag(obj)}> is not JSON serializable")


def op_json_parse(ctx: StakContext, loc: Span) -> None:
    raw = _require_str(ctx, ctx.pop(loc, "%<"), "%<", "JSON string", loc)
    try:
        ctx.push(json.loads(raw))
    except json.JSONDecodeError as exc:
        raise ctx.make_error(
            StakValueError,
            f"Invalid JSON in '%<': {exc.msg} (line {exc.lineno}, col {exc.colno}).",
            loc,
        ) from None


def op_json_dump(ctx: StakContext, loc: Span) -> None:
    val = ctx.pop(loc, "%>")
    try:
        ctx.push(json.dumps(val, default=_json_default, separators=(",", ":"), ensure_ascii=False))
    except TypeError as exc:
        raise ctx.make_error(
            StakTypeError,
            f"Cannot serialize value to JSON with '%>': {exc}.",
            loc,
        ) from None
    except ValueError as exc:
        raise ctx.make_error(
            StakValueError,
            f"Cannot serialize value to JSON with '%>': {exc}.",
            loc,
        ) from None


def op_json_pretty(ctx: StakContext, loc: Span) -> None:
    val = ctx.pop(loc, "%>>")
    try:
        ctx.push(json.dumps(val, default=_json_default, indent=2, ensure_ascii=False))
    except TypeError as exc:
        raise ctx.make_error(
            StakTypeError,
            f"Cannot serialize value to JSON with '%>>': {exc}.",
            loc,
        ) from None
    except ValueError as exc:
        raise ctx.make_error(
            StakValueError,
            f"Cannot serialize value to JSON with '%>>': {exc}.",
            loc,
        ) from None


# ---------------------------------------------------------------------------
# 7.4 Regular Expression Standard Library (`/` Domain)
# ---------------------------------------------------------------------------


def op_re_match(ctx: StakContext, loc: Span) -> None:
    s_val, pat_val = ctx.pop_n(2, loc, "/?")
    s = _require_str(ctx, s_val, "/?", "text", loc)
    pat = _require_str(ctx, pat_val, "/?", "pattern", loc)
    try:
        ctx.push(re.search(pat, s) is not None)
    except re.error as exc:
        raise ctx.make_error(
            StakValueError,
            f"Invalid regular expression {pat!r} in '/?': {exc}.",
            loc,
        ) from None


def op_re_findall(ctx: StakContext, loc: Span) -> None:
    s_val, pat_val = ctx.pop_n(2, loc, "/$")
    s = _require_str(ctx, s_val, "/$", "text", loc)
    pat = _require_str(ctx, pat_val, "/$", "pattern", loc)
    try:
        matches = re.findall(pat, s)
    except re.error as exc:
        raise ctx.make_error(
            StakValueError,
            f"Invalid regular expression {pat!r} in '/$': {exc}.",
            loc,
        ) from None
    ctx.push([list(m) if isinstance(m, tuple) else m for m in matches])


def op_re_sub(ctx: StakContext, loc: Span) -> None:
    s_val, pat_val, repl_val = ctx.pop_n(3, loc, "/~")
    s = _require_str(ctx, s_val, "/~", "text", loc)
    pat = _require_str(ctx, pat_val, "/~", "pattern", loc)
    repl = _require_str(ctx, repl_val, "/~", "replacement", loc)
    try:
        ctx.push(re.sub(pat, repl, s))
    except re.error as exc:
        raise ctx.make_error(
            StakValueError,
            f"Invalid regular expression {pat!r} in '/~': {exc}.",
            loc,
        ) from None


def op_re_split(ctx: StakContext, loc: Span) -> None:
    s_val, pat_val = ctx.pop_n(2, loc, "/|")
    s = _require_str(ctx, s_val, "/|", "text", loc)
    pat = _require_str(ctx, pat_val, "/|", "pattern", loc)
    try:
        ctx.push(re.split(pat, s))
    except re.error as exc:
        raise ctx.make_error(
            StakValueError,
            f"Invalid regular expression {pat!r} in '/|': {exc}.",
            loc,
        ) from None


# ---------------------------------------------------------------------------
# 7.5 Shell & Process Standard Library (`!` Domain)
# ---------------------------------------------------------------------------


def op_sh_run(ctx: StakContext, loc: Span) -> None:
    cmd = _require_str(ctx, ctx.pop(loc, "!$"), "!$", "command", loc)
    try:
        proc = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    except OSError as exc:
        raise ctx.make_error(
            StakIOError,
            f"Failed to execute shell command {cmd!r}: {exc}",
            loc,
        ) from None
    if proc.returncode != 0:
        err_detail = proc.stderr.strip()
        suffix = f": {err_detail}" if err_detail else ""
        raise ctx.make_error(
            StakIOError,
            f"Shell command {cmd!r} exited with status {proc.returncode}{suffix}",
            loc,
        )
    ctx.push(proc.stdout.rstrip("\r\n"))


def op_sh_capture(ctx: StakContext, loc: Span) -> None:
    cmd = _require_str(ctx, ctx.pop(loc, "!$?"), "!$?", "command", loc)
    try:
        proc = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    except OSError as exc:
        raise ctx.make_error(
            StakIOError,
            f"Failed to execute shell command {cmd!r}: {exc}",
            loc,
        ) from None
    ctx.push({"code": proc.returncode, "out": proc.stdout, "err": proc.stderr})


def op_exit(ctx: StakContext, loc: Span) -> None:
    code = ctx.pop(loc, "!#")
    if not is_stak_int(code):
        raise ctx.make_error(
            StakTypeError,
            f"Exit '!#' expected an <int> status code, got <{stak_type_tag(code)}>.",
            loc,
        )
    sys.exit(code)


def op_sleep(ctx: StakContext, loc: Span) -> None:
    secs = ctx.pop(loc, "!~")
    if not is_stak_num(secs):
        raise ctx.make_error(
            StakTypeError,
            f"Sleep '!~' expected a numeric duration, got <{stak_type_tag(secs)}>.",
            loc,
        )
    if secs < 0:
        raise ctx.make_error(
            StakValueError,
            f"Sleep '!~' duration must be non-negative, got {secs}.",
            loc,
        )
    time.sleep(secs)


# ---------------------------------------------------------------------------
# Operator Dispatch Registry (symbol -> runtime helper name)
# ---------------------------------------------------------------------------

CORE_OP_FUNCTIONS: dict[str, str] = {
    # Stack
    "..": "op_dup",
    "..2": "op_2dup",
    ".,": "op_drop",
    ".,2": "op_2drop",
    "><": "op_swap",
    ".^": "op_over",
    "~>": "op_rot",
    "<~": "op_unrot",
    ",.": "op_nip",
    "<>": "op_tuck",
    "#?": "op_depth",
    # Arithmetic & polymorphic
    "+": "op_add",
    "-": "op_sub",
    "*": "op_mul",
    "/": "op_div",
    "//": "op_floordiv",
    "%": "op_mod",
    "**": "op_pow",
    "~-": "op_neg_rev",
    # Comparison, logic & membership
    "==": "op_eq",
    "!=": "op_ne",
    "<": "op_lt",
    "<=": "op_le",
    ">": "op_gt",
    ">=": "op_ge",
    "!": "op_not",
    "&&": "op_and",
    "||": "op_or",
    "??": "op_null_coalesce",
    "~=": "op_member",
    # Control flow & combinators
    "@": "op_call",
    "?:": "op_ifelse",
    "?.": "op_when",
    "?!": "op_unless",
    "@:": "op_while",
    "#:": "op_repeat",
    "~:": "op_map",
    "?~": "op_filter",
    "!:": "op_each",
    "|>": "op_dip",
    "<|": "op_keep",
    "|:": "op_bi",
    "!?": "op_try_catch",
    "!!": "op_throw",
    "^!": "op_return",
    # Non-mutating collections, strings & ranges
    "#": "op_len",
    "$": "op_index",
    "$:": "op_slice",
    "..>": "op_range_excl",
    "..=": "op_range_incl",
    "<+": "op_append_copy",
    "+>": "op_prepend_copy",
    "^<": "op_sort_asc",
    "^>": "op_sort_desc",
    "%-": "op_map_keys",
    "%+": "op_map_vals",
    "%:": "op_map_entries",
    "++": "op_join",
    "~|": "op_trim",
    "~^": "op_upper",
    "~_": "op_lower",
    "~/": "op_replace",
    # Explicit mutating operators
    "!<+": "op_mut_append",
    "!<-": "op_mut_pop",
    "!:=": "op_mut_set",
    "!-": "op_mut_del",
    # Type conversions & inspection
    ">i": "op_to_int",
    ">f": "op_to_float",
    ">s": "op_to_str",
    ">b": "op_to_bool",
    ">l": "op_to_list",
    ">m": "op_to_map",
    "??t": "op_typeof",
    # Console I/O
    "<<": "op_println",
    "<.": "op_print",
    "<!": "op_eprintln",
    "?>": "op_readln",
    "?>p": "op_prompt",
    # Filesystem ($ domain)
    "$<": "op_fs_read",
    "$>": "op_fs_write",
    "$>>": "op_fs_append",
    "$?": "op_fs_exists",
    "$*": "op_fs_list",
    "$+": "op_fs_mkdir",
    "$-": "op_fs_delete",
    "$/": "op_fs_join",
    # JSON (% domain)
    "%<": "op_json_parse",
    "%>": "op_json_dump",
    "%>>": "op_json_pretty",
    # Regex (/ domain)
    "/?": "op_re_match",
    "/$": "op_re_findall",
    "/~": "op_re_sub",
    "/|": "op_re_split",
    # Shell & process (! domain)
    "!$": "op_sh_run",
    "!$?": "op_sh_capture",
    "!#": "op_exit",
    "!~": "op_sleep",
    # Python 3 FFI bare callable invocation
    "@>": "op_py_call",
    "@%>": "op_py_call_kw",
}


def run_module_fn(
    module_fn: Callable[..., StakModuleExports],
    ctx: StakContext,
    *,
    mod_words: dict[str, StakQuotation] | None = None,
    mod_consts: dict[str, Any] | None = None,
    mod_records: dict[str, Any] | None = None,
    mod_locals: dict[str, tuple[list[Any], bool]] | None = None,
) -> StakModuleExports:
    """Execute a compiled `_stak_module` function, converting top-level `^!` to `StakRuntimeError`."""
    try:
        if mod_locals is not None:
            return module_fn(ctx, mod_words, mod_consts, mod_records, mod_locals)
        return module_fn(ctx, mod_words, mod_consts, mod_records)
    except _StakReturn as ret:
        raise ctx.make_error(
            StakRuntimeError,
            "Early return '^!' cannot be executed outside a named word.",
            ret.loc,
            hint="Use '^!' only inside a word defined with '[ ... ] =: WordName'.",
        ) from None


__all__ = [
    "CORE_OP_FUNCTIONS",
    "ContractSpec",
    "SlotSpec",
    "StakContext",
    "StakModuleExports",
    "StakQuotation",
    "StakRecord",
    "StakRecordType",
    "_StakReturn",
    "attr_get",
    "attr_mut",
    "attr_set",
    "destruct_list",
    "destruct_map",
    "get_const",
    "get_local_record",
    "get_local_word",
    "get_record",
    "get_word",
    "import_py",
    "import_stak",
    "invoke_value",
    "is_stak_float",
    "is_stak_int",
    "is_stak_num",
    "make_record_type",
    "method_call_0",
    "method_call_kw",
    "method_call_n",
    "not_implemented",
    "op_py_call",
    "op_py_call_kw",
    "qual_const",
    "qual_rec_is",
    "qual_rec_new",
    "qual_ref",
    "qual_word",
    "raise_mutability_error",
    "raise_name_error",
    "record_is",
    "record_new",
    "run_module_fn",
    "stak_eq",
    "stak_repr",
    "stak_str",
    "stak_truthy",
    "stak_type_tag",
    "undefined_name_hint",
]
