"""Core runtime VM, value semantics, built-in operators, and combinators for Stak v1.0."""

from __future__ import annotations

import math
import os
import sys
from dataclasses import dataclass, field
from typing import Any, Callable, TextIO

from .errors import (
    CallFrame,
    Span,
    StackContractError,
    StackUnderflowError,
    StakError,
    StakKeyError,
    StakMutabilityError,
    StakNameError,
    StakRuntimeError,
    StakTypeError,
    StakUserError,
    StakValueError,
)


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
    return "py"


def stak_truthy(v: Any) -> bool:
    """Evaluate Stak truthiness rules (`#0`, `#_`, `0`, `0.0`, `""`, `{}`, `%{}` are falsy)."""
    if v is None or v is False:
        return False
    if v is True:
        return True
    if isinstance(v, StakQuotation):
        return True
    return bool(v)


def stak_eq(a: Any, b: Any) -> bool:
    """Strict Stak value equality (`#1 == 1` is False; `1 == 1.0` is True; recursive)."""
    if type(a) is bool or type(b) is bool:
        return type(a) is bool and type(b) is bool and a is b
    if a is None or b is None:
        return a is None and b is None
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
    return stak_repr(v)


# ---------------------------------------------------------------------------
# Quotation & Module Export Objects
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StakModuleExports:
    """Exported bindings produced by executing a Stak module."""

    words: dict[str, StakQuotation] = field(default_factory=dict)
    consts: dict[str, Any] = field(default_factory=dict)
    records: dict[str, Any] = field(default_factory=dict)


class StakQuotation:
    """First-class executable quotation closure or named word."""

    __slots__ = ("fn", "name", "contract", "is_word", "def_loc")

    def __init__(
        self,
        fn: Callable[[StakContext], None],
        *,
        name: str = "<quot>",
        contract: Any = None,
        is_word: bool = False,
        def_loc: Span | None = None,
    ) -> None:
        self.fn = fn
        self.name = name
        self.contract = contract
        self.is_word = is_word
        self.def_loc = def_loc

    def __bool__(self) -> bool:
        return True

    def __repr__(self) -> str:
        return f"<quot {self.name}>"

    def invoke(self, ctx: StakContext, call_loc: Span, *, bind_self: bool = True) -> None:
        """Execute this quotation or named word against `ctx`."""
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
        try:
            self.fn(ctx)
        except _StakReturn:
            if not self.is_word:
                raise
        finally:
            if should_bind_self:
                ctx.self_stack.pop()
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
    ) -> None:
        self.stack: list[Any] = []
        self.call_stack: list[CallFrame] = []
        self.self_stack: list[StakQuotation] = []
        self.implicit_stack: list[dict[str, Any]] = []
        self.check_contracts: bool = check_contracts
        self.args: list[str] = list(args) if args is not None else []
        self.stdout: TextIO = sys.stdout if stdout is None else stdout
        self.stderr: TextIO = sys.stderr if stderr is None else stderr
        self.stdin: TextIO = sys.stdin if stdin is None else stdin
        self.sources: dict[str, str] = dict(sources) if sources is not None else {}

    def register_source(self, file: str, source: str | None) -> None:
        if source is not None:
            self.sources[file] = source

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
            source=self.sources.get(loc.file),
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


def raise_name_error(ctx: StakContext, name: str, kind: str, loc: Span) -> None:
    hint = None
    if name == "_self":
        hint = "'_self' is only available inside a word or quotation."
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
    """Pop a map from TOS and extract the requested keys in order."""
    val = ctx.pop(loc, ":%{ ... }")
    if not isinstance(val, dict):
        raise ctx.make_error(
            StakTypeError,
            f"Map destructuring ':%{{ ... }}' expected a <map>, got <{stak_type_tag(val)}>.",
            loc,
        )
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
    raise ctx.make_error(
        StakTypeError,
        f"Cannot apply '.={name}' to <{stak_type_tag(obj)}>.",
        loc,
    )


def attr_mut(ctx: StakContext, name: str, loc: Span) -> None:
    obj, val = ctx.pop_n(2, loc, f".!{name}")
    if isinstance(obj, dict):
        obj[name] = val
        return
    raise ctx.make_error(
        StakTypeError,
        f"Cannot apply '.!{name}' to <{stak_type_tag(obj)}>.",
        loc,
    )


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


def op_throw(ctx: StakContext, loc: Span) -> None:
    msg = ctx.pop(loc, "!!")
    raise ctx.make_error(StakUserError, stak_str(msg), loc)


def op_return(ctx: StakContext, loc: Span) -> None:
    raise _StakReturn(loc)


# ---------------------------------------------------------------------------
# 5. Non-Mutating Collections, Strings & Ranges
# ---------------------------------------------------------------------------


def op_len(ctx: StakContext, loc: Span) -> None:
    seq = ctx.pop(loc, "#")
    if isinstance(seq, (str, list, dict)):
        ctx.push(len(seq))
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
    raise ctx.make_error(
        StakTypeError,
        f"Keys '%-' expected a <map>, got <{stak_type_tag(m)}>.",
        loc,
    )


def op_map_vals(ctx: StakContext, loc: Span) -> None:
    m = ctx.pop(loc, "%+")
    if isinstance(m, dict):
        ctx.push(list(m.values()))
        return
    raise ctx.make_error(
        StakTypeError,
        f"Values '%+' expected a <map>, got <{stak_type_tag(m)}>.",
        loc,
    )


def op_map_entries(ctx: StakContext, loc: Span) -> None:
    m = ctx.pop(loc, "%:")
    if isinstance(m, dict):
        ctx.push([[k, v] for k, v in m.items()])
        return
    raise ctx.make_error(
        StakTypeError,
        f"Entries '%:' expected a <map>, got <{stak_type_tag(m)}>.",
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
}


def run_module_fn(
    module_fn: Callable[..., StakModuleExports],
    ctx: StakContext,
    *,
    mod_words: dict[str, StakQuotation] | None = None,
    mod_consts: dict[str, Any] | None = None,
    mod_records: dict[str, Any] | None = None,
) -> StakModuleExports:
    """Execute a compiled `_stak_module` function, converting top-level `^!` to `StakRuntimeError`."""
    try:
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
    "StakContext",
    "StakModuleExports",
    "StakQuotation",
    "_StakReturn",
    "attr_get",
    "attr_mut",
    "attr_set",
    "destruct_list",
    "destruct_map",
    "get_const",
    "get_local_word",
    "get_word",
    "invoke_value",
    "is_stak_float",
    "is_stak_int",
    "is_stak_num",
    "not_implemented",
    "raise_mutability_error",
    "raise_name_error",
    "run_module_fn",
    "stak_eq",
    "stak_repr",
    "stak_str",
    "stak_truthy",
    "stak_type_tag",
]
