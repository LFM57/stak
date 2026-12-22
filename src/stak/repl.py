"""Interactive REPL for Stak v1.0 with live stack preview and multiline editing."""

from __future__ import annotations

import sys
import traceback
from typing import Any, TextIO

from . import __version__
from .codegen import compile_source, exec_compiled
from .errors import StakError
from .runtime import (
    StakContext,
    StakQuotation,
    StakRecordType,
    stak_repr,
    stak_type_tag,
)

PROMPT_PRIMARY = "sk> "
PROMPT_CONTINUATION = "... "


def is_incomplete_input(source: str) -> bool:
    """Return True if `source` has unclosed multiline constructs (`[`, `{`, `(`, `;[`, `\"\"\"`, `'''`).

    Returns False on mismatched closing delimiters or unterminated single-line strings so the
    lexer/parser immediately reports the error instead of hanging on continuation prompts.
    """
    n = len(source)
    i = 0
    brackets: list[str] = []
    # Stack of active interpolated strings: each entry is (is_triple, bracket_depth_at_interp_open)
    # When inside an interpolated string's `{ ... }`, a `}` at that saved bracket depth resumes the string.
    interp_resume: list[tuple[bool, int]] = []

    def _scan_raw(pos: int, is_triple: bool) -> tuple[int, str]:
        delim = "'''" if is_triple else "'"
        pos += len(delim)
        while pos < n:
            if source.startswith(delim, pos):
                return pos + len(delim), "closed"
            ch = source[pos]
            if ch == "\n" and not is_triple:
                return pos + 1, "error"
            if ch == "\\":
                nxt = source[pos + 1] if pos + 1 < n else ""
                if nxt in ("'", "\\"):
                    pos += 2
                    continue
            pos += 1
        return pos, ("eof_incomplete" if is_triple else "error")

    def _scan_interp(pos: int, is_triple: bool) -> tuple[int, str]:
        """Scan interpolated string from current pos.

        Returns `(new_pos, state)` where `state` is:
        - `"closed"`: string closed normally
        - `"interp"`: entered `{` interpolation expression
        - `"eof_incomplete"`: EOF inside triple-quoted string
        - `"error"`: syntax error (don't continue)
        """
        delim = '"""' if is_triple else '"'
        while pos < n:
            if source.startswith(delim, pos):
                return pos + len(delim), "closed"
            ch = source[pos]
            if ch == "\n" and not is_triple:
                return pos + 1, "error"
            if ch == "\\":
                pos += 2 if pos + 1 < n else 1
                continue
            if ch == "{":
                return pos + 1, "interp"
            pos += 1
        return pos, ("eof_incomplete" if is_triple else "error")

    while i < n:
        ch = source[i]

        # Line comment `;; ...`
        if source.startswith(";;", i):
            nl = source.find("\n", i + 2)
            if nl == -1:
                break
            i = nl + 1
            continue

        # Nested block comment `;[ ... ;]`
        if source.startswith(";[", i):
            depth = 1
            i += 2
            while i < n and depth > 0:
                if source.startswith(";[", i):
                    depth += 1
                    i += 2
                elif source.startswith(";]", i):
                    depth -= 1
                    i += 2
                else:
                    i += 1
            if depth > 0:
                return True
            continue

        # Raw string `'''...'''` or `'...'`
        if ch == "'":
            is_triple = source.startswith("'''", i)
            i, state = _scan_raw(i, is_triple)
            if state == "closed":
                continue
            if state == "eof_incomplete":
                return True
            return False

        # Interpolated string `"""..."""` or `"..."`
        if ch == '"':
            is_triple = source.startswith('"""', i)
            i += 3 if is_triple else 1
            i, state = _scan_interp(i, is_triple)
            if state == "closed":
                continue
            if state == "interp":
                interp_resume.append((is_triple, len(brackets)))
                continue
            if state == "eof_incomplete":
                return True
            return False

        # Opening delimiters
        if ch in ("[", "{", "("):
            brackets.append(ch)
            i += 1
            continue

        # Closing delimiter `}` may close an active string interpolation `{ ... }`
        if ch == "}":
            if interp_resume and len(brackets) == interp_resume[-1][1]:
                is_triple, _ = interp_resume.pop()
                i, state = _scan_interp(i + 1, is_triple)
                if state == "closed":
                    continue
                if state == "interp":
                    interp_resume.append((is_triple, len(brackets)))
                    continue
                if state == "eof_incomplete":
                    return True
                return False
            if not brackets or brackets[-1] != "{":
                return False
            brackets.pop()
            i += 1
            continue

        if ch == "]":
            if not brackets or brackets[-1] != "[":
                return False
            brackets.pop()
            i += 1
            continue

        if ch == ")":
            if not brackets or brackets[-1] != "(":
                return False
            brackets.pop()
            i += 1
            continue

        i += 1

    return bool(brackets) or bool(interp_resume)


class ReplSession:
    """Persistent state and command evaluator for a Stak REPL session."""

    def __init__(
        self,
        *,
        check_contracts: bool = True,
        debug_py: bool = False,
        stdin: TextIO | None = None,
        stdout: TextIO | None = None,
        stderr: TextIO | None = None,
    ) -> None:
        self.stdin: TextIO = sys.stdin if stdin is None else stdin
        self.stdout: TextIO = sys.stdout if stdout is None else stdout
        self.stderr: TextIO = sys.stderr if stderr is None else stderr
        self.debug_py = debug_py
        self.ctx = StakContext(
            check_contracts=check_contracts,
            stdin=self.stdin,
            stdout=self.stdout,
            stderr=self.stderr,
        )
        self.mod_words: dict[str, StakQuotation] = {}
        self.mod_consts: dict[str, Any] = {}
        self.mod_records: dict[str, StakRecordType] = {}
        self.mod_locals: dict[str, tuple[list[Any], bool]] = {}
        self._input_index: int = 0

    def format_stack_compact(self) -> str:
        """Render the live single-line stack preview printed after each evaluation."""
        depth = len(self.ctx.stack)
        if depth == 0:
            return "stack [0]: <empty>"
        if depth > 10:
            hidden = depth - 10
            shown = ", ".join(stak_repr(v) for v in self.ctx.stack[-10:])
            return f"stack [{depth}]: ... ({hidden} more), {shown}"
        shown = ", ".join(stak_repr(v) for v in self.ctx.stack)
        return f"stack [{depth}]: {shown}"

    def format_stack_detailed(self) -> str:
        """Render the full stack with indices and type tags (`\\s`)."""
        depth = len(self.ctx.stack)
        if depth == 0:
            return "Stack (depth 0):\n  <empty>"
        lines = [f"Stack (top last, depth {depth}):"]
        for idx, val in enumerate(self.ctx.stack):
            tag = stak_type_tag(val)
            lines.append(f"  [{idx}] {tag:<6} : {stak_repr(val)}")
        return "\n".join(lines)

    def format_definitions(self) -> str:
        """Render all currently defined words, records, constants, and locals (`\\w`)."""
        sections: list[str] = []

        if self.mod_words:
            lines = ["Words:"]
            for name in sorted(self.mod_words):
                q = self.mod_words[name]
                contract = f" {q.contract.format()}" if q.contract is not None else ""
                lines.append(f"  {name}{contract}")
            sections.append("\n".join(lines))

        if self.mod_records:
            lines = ["Records:"]
            for name in sorted(self.mod_records):
                rec = self.mod_records[name]
                fields = ", ".join(rec.fields)
                lines.append(f"  ^{name}({fields})")
            sections.append("\n".join(lines))

        if self.mod_consts:
            lines = ["Constants / Modules:"]
            for name in sorted(self.mod_consts):
                val = self.mod_consts[name]
                lines.append(f"  {name} : <{stak_type_tag(val)}> = {stak_repr(val)}")
            sections.append("\n".join(lines))

        if self.mod_locals:
            lines = ["Locals:"]
            for name in sorted(self.mod_locals):
                cell, is_mut = self.mod_locals[name]
                val = cell[0]
                sigil = "::" if is_mut else ":"
                lines.append(f"  {sigil}{name} : <{stak_type_tag(val)}> = {stak_repr(val)}")
            sections.append("\n".join(lines))

        if not sections:
            return "No words, records, constants, or locals defined yet."
        return "\n".join(sections)

    def format_help(self) -> str:
        return "\n".join(
            [
                "REPL commands:",
                "  \\s          Print full stack with type tags",
                "  \\c          Clear operand stack",
                "  \\w          List defined words, records, constants, and locals",
                "  \\p <expr>   Show transpiled Python 3 code for <expr>",
                "  \\h          Show this help message",
                "  \\q          Quit REPL",
            ]
        )

    def eval_source(self, source: str) -> bool:
        """Compile and execute a Stak snippet in this persistent session."""
        if not source.strip():
            return True
        self._input_index += 1
        chunk_name = f"<repl:{self._input_index}>"
        try:
            compiled = compile_source(
                source,
                file=chunk_name,
                repl_locals=self.mod_locals,
            )
            exec_compiled(
                compiled,
                self.ctx,
                mod_words=self.mod_words,
                mod_consts=self.mod_consts,
                mod_records=self.mod_records,
                mod_locals=self.mod_locals,
            )
            return True
        except StakError as exc:
            self.stderr.write(str(exc) + "\n")
            if self.debug_py and exc.__cause__ is not None:
                cause = exc.__cause__
                tb = "".join(traceback.format_exception(type(cause), cause, cause.__traceback__))
                self.stderr.write("--- Python traceback (--debug-py) ---\n" + tb)
            return False

    def handle_meta_command(self, line: str) -> tuple[bool, bool]:
        """Handle a `\\`-prefixed REPL meta-command.

        Returns `(should_continue, should_print_stack)`.
        """
        stripped = line.strip()
        cmd, _, rest = stripped.partition(" ")
        arg = rest.strip()

        if cmd == "\\q":
            return False, False
        if cmd == "\\s":
            self.stdout.write(self.format_stack_detailed() + "\n")
            return True, False
        if cmd == "\\c":
            self.ctx.stack.clear()
            self.stdout.write("Stack cleared.\n")
            return True, False
        if cmd == "\\w":
            self.stdout.write(self.format_definitions() + "\n")
            return True, False
        if cmd == "\\p":
            if not arg:
                self.stderr.write("Usage: \\p <stak expression>\n")
                return True, False
            try:
                compiled = compile_source(
                    arg,
                    file="<repl:preview>",
                    repl_locals=self.mod_locals,
                )
            except StakError as exc:
                self.stderr.write(str(exc) + "\n")
                return True, False
            self.stdout.write(compiled.python_source)
            if not compiled.python_source.endswith("\n"):
                self.stdout.write("\n")
            return True, False
        if cmd in ("\\h", "\\?"):
            self.stdout.write(self.format_help() + "\n")
            return True, False

        self.stderr.write(f"Unknown REPL command {cmd!r}. Type '\\h' for help.\n")
        return True, False

    def process_chunk(self, source: str) -> bool:
        """Process a complete user input chunk (meta-command or Stak code).

        Returns True to keep the REPL running, False to exit.
        """
        stripped = source.strip()
        if not stripped:
            return True
        if stripped.startswith("\\"):
            should_continue, _ = self.handle_meta_command(stripped)
            return should_continue
        ok = self.eval_source(source)
        if ok:
            self.stdout.write(self.format_stack_compact() + "\n")
        return True

    def run(self, *, banner: bool = True, interactive: bool | None = None) -> int:
        """Run the REPL loop until `\\q`, EOF, or `!#` exit."""
        if interactive is None:
            try:
                interactive = bool(self.stdin.isatty())
            except Exception:
                interactive = False

        if interactive:
            try:
                import readline  # noqa: F401
            except ImportError:
                pass

        if banner and interactive:
            self.stdout.write(
                f"Stak v{__version__} REPL — type '\\h' for commands, '\\q' or Ctrl-D to exit.\n"
            )
            self.stdout.flush()

        buf: list[str] = []
        while True:
            prompt = PROMPT_CONTINUATION if buf else PROMPT_PRIMARY
            try:
                if interactive and self.stdin is sys.stdin and self.stdout is sys.stdout:
                    line = input(prompt)
                else:
                    if interactive:
                        self.stdout.write(prompt)
                        self.stdout.flush()
                    raw = self.stdin.readline()
                    if raw == "":
                        raise EOFError
                    line = raw.rstrip("\r\n")
            except KeyboardInterrupt:
                self.stdout.write("\n")
                self.stdout.flush()
                buf.clear()
                continue
            except EOFError:
                if buf:
                    pending = "\n".join(buf)
                    buf.clear()
                    try:
                        self.process_chunk(pending)
                    except SystemExit as exc:
                        return _coerce_exit_code(exc.code)
                if interactive:
                    self.stdout.write("\n")
                    self.stdout.flush()
                return 0

            # Meta-commands are only recognized at the start of a fresh input.
            if not buf and line.lstrip().startswith("\\"):
                keep_going = self.process_chunk(line)
                self.stdout.flush()
                self.stderr.flush()
                if not keep_going:
                    return 0
                continue

            buf.append(line)
            candidate = "\n".join(buf)
            if is_incomplete_input(candidate):
                continue

            buf.clear()
            try:
                keep_going = self.process_chunk(candidate)
            except SystemExit as exc:
                return _coerce_exit_code(exc.code)
            self.stdout.flush()
            self.stderr.flush()
            if not keep_going:
                return 0


def _coerce_exit_code(code: Any) -> int:
    if code is None:
        return 0
    if isinstance(code, int):
        return code
    return 1


def run_repl(
    *,
    check_contracts: bool = True,
    debug_py: bool = False,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    banner: bool = True,
    interactive: bool | None = None,
) -> int:
    """Launch an interactive Stak REPL session and return its exit status."""
    session = ReplSession(
        check_contracts=check_contracts,
        debug_py=debug_py,
        stdin=stdin,
        stdout=stdout,
        stderr=stderr,
    )
    return session.run(banner=banner, interactive=interactive)


__all__ = [
    "PROMPT_CONTINUATION",
    "PROMPT_PRIMARY",
    "ReplSession",
    "is_incomplete_input",
    "run_repl",
]
