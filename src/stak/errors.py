"""Error hierarchy and plain-English diagnostic formatting for Stak."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class Span:
    """Source location span in a .sk file (1-based line and column)."""

    file: str
    line: int
    col: int
    end_line: int | None = None
    end_col: int | None = None


@dataclass(frozen=True, slots=True)
class CallFrame:
    """A single frame in the Stak runtime call trace."""

    name: str
    file: str
    line: int
    col: int


class StakError(Exception):
    """Base class for all compile-time and runtime errors in Stak."""

    def __init__(
        self,
        msg: str,
        *,
        file: str = "<unknown>",
        line: int = 0,
        col: int = 0,
        hint: str | None = None,
        source: str | None = None,
        stack_snapshot: list[tuple[str, str]] | None = None,
        call_trace: list[CallFrame] | None = None,
    ) -> None:
        self.msg = msg
        self.file = file
        self.line = line
        self.col = col
        self.hint = hint
        self.source = source
        self.stack_snapshot = stack_snapshot
        self.call_trace = call_trace
        super().__init__(self.format_diagnostic())

    @property
    def kind(self) -> str:
        return type(self).__name__

    def to_err_map(self) -> dict[str, Any]:
        """Return the Stak map representation exposed as `_err` in `!?` handlers."""
        return {
            "kind": self.kind,
            "msg": self.msg,
            "file": self.file,
            "line": self.line,
            "col": self.col,
        }

    def format_diagnostic(self, source: str | None = None) -> str:
        """Render a plain-English diagnostic with source line, caret, hint, stack, and trace."""
        src = source if source is not None else self.source
        loc = f"{self.file}:{self.line}:{self.col}" if self.line > 0 else self.file
        lines: list[str] = [f"[{self.kind}] {loc}"]

        if src is not None and self.line > 0:
            src_lines = src.splitlines()
            if 1 <= self.line <= len(src_lines):
                line_text = src_lines[self.line - 1]
                gutter = str(self.line)
                pad = " " * len(gutter)
                lines.append(f"  {gutter} | {line_text}")
                caret_offset = max(self.col - 1, 0)
                lines.append(f"  {pad} | {' ' * caret_offset}^")

        lines.append(f"  {self.msg}")
        if self.hint:
            lines.append(f"  Hint: {self.hint}")

        if self.stack_snapshot is not None:
            depth = len(self.stack_snapshot)
            lines.append(f"  Stack (top last, depth {depth}):")
            if depth == 0:
                lines.append("    <empty>")
            else:
                start = max(0, depth - 10)
                if start > 0:
                    lines.append(f"    ... ({start} more below)")
                for idx in range(start, depth):
                    tag, rendered = self.stack_snapshot[idx]
                    lines.append(f"    [{idx}] {tag:<4} : {rendered}")

        if self.call_trace:
            lines.append("  Trace:")
            for frame in reversed(self.call_trace):
                lines.append(f"    at {frame.name} ({frame.file}:{frame.line}:{frame.col})")

        return "\n".join(lines)

    def __str__(self) -> str:
        return self.format_diagnostic()


class LexError(StakError):
    """Non-ASCII code byte, unterminated string/comment, invalid token, or bad sigil."""


class ParseError(StakError):
    """Unmatched bracket, malformed stack-effect contract, or invalid definition target."""


class StackUnderflowError(StakError):
    """An operator or word attempted to pop more items than exist on the operand stack."""


class StackContractError(StakError):
    """A stack-effect contract depth or type check failed on entry or exit."""


class StakTypeError(StakError):
    """Invalid operand type for an operator or built-in."""


class StakValueError(StakError):
    """Invalid runtime value (e.g. division by zero, odd map literal, bad conversion)."""


class StakKeyError(StakError):
    """Missing map key, index out of range, or unknown record/Python attribute."""


class StakNameError(StakError):
    """Reference to an undefined local, word, constant, or module export."""


class StakMutabilityError(StakError):
    """Attempted to reassign an immutable local (`:x`) or constant (`:CONST`)."""


class StakIOError(StakError):
    """File I/O failure or non-zero exit status from shell command (`!$`)."""


class StakImportError(StakError):
    """Missing Stak/Python module or circular import."""


class StakUserError(StakError):
    """Explicit error raised by user code via `!!`."""


class StakRuntimeError(StakError):
    """General runtime error (e.g. early return `^!` executed outside a named word)."""


class StakPyError(StakRuntimeError):
    """Unhandled Python exception raised across the Python 3 FFI bridge."""

    def __init__(
        self,
        msg: str,
        *,
        py_kind: str = "Exception",
        file: str = "<unknown>",
        line: int = 0,
        col: int = 0,
        hint: str | None = None,
        source: str | None = None,
        stack_snapshot: list[tuple[str, str]] | None = None,
        call_trace: list[CallFrame] | None = None,
    ) -> None:
        self.py_kind = py_kind
        super().__init__(
            msg,
            file=file,
            line=line,
            col=col,
            hint=hint,
            source=source,
            stack_snapshot=stack_snapshot,
            call_trace=call_trace,
        )

    @property
    def kind(self) -> str:
        return self.py_kind


__all__ = [
    "CallFrame",
    "LexError",
    "ParseError",
    "Span",
    "StackContractError",
    "StackUnderflowError",
    "StakError",
    "StakIOError",
    "StakImportError",
    "StakKeyError",
    "StakMutabilityError",
    "StakNameError",
    "StakPyError",
    "StakRuntimeError",
    "StakTypeError",
    "StakUserError",
    "StakValueError",
]
