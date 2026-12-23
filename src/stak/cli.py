"""Command-line interface for Stak v1.0 (`stak run`, `build`, `check`, `repl`, `fmt-ast`, `lsp`)."""

from __future__ import annotations

import argparse
import os
import sys
import traceback
from pathlib import Path
from typing import Sequence, TextIO

from . import __version__
from .ast_nodes import format_ast
from .codegen import check_source, compile_source, exec_compiled
from .errors import StakError
from .lsp import run_lsp_server
from .parser import parse
from .repl import run_repl
from .runtime import StakContext


def _read_input_source(
    file_arg: str,
    *,
    stdin: TextIO,
) -> tuple[str, str]:
    """Read Stak source from a file path or `-` (stdin), returning `(source, label)`."""
    if file_arg == "-":
        return stdin.read(), "<stdin>"
    path = Path(file_arg)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_arg}")
    if path.is_dir():
        raise IsADirectoryError(f"Path is a directory, not a .sk file: {file_arg}")
    resolved = os.path.realpath(str(path))
    return Path(resolved).read_text(encoding="utf-8"), resolved


def _write_error(
    exc: StakError,
    stderr: TextIO,
    *,
    debug_py: bool = False,
) -> None:
    stderr.write(str(exc) + "\n")
    if debug_py and exc.__cause__ is not None:
        cause = exc.__cause__
        tb = "".join(traceback.format_exception(type(cause), cause, cause.__traceback__))
        stderr.write("--- Python traceback (--debug-py) ---\n" + tb)


def _cmd_run(
    args: argparse.Namespace,
    *,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    script_args = list(args.script_args)
    if script_args and script_args[0] == "--":
        script_args = script_args[1:]

    try:
        source, file_label = _read_input_source(args.file, stdin=stdin)
    except (OSError, UnicodeDecodeError) as exc:
        stderr.write(f"stak run: {exc}\n")
        return 1

    ctx = StakContext(
        args=script_args,
        check_contracts=not args.no_contracts,
        stdin=stdin,
        stdout=stdout,
        stderr=stderr,
    )
    try:
        compiled = compile_source(source, file=file_label)
        exec_compiled(compiled, ctx)
    except StakError as exc:
        _write_error(exc, stderr, debug_py=args.debug_py)
        return 1
    except SystemExit as exc:
        if exc.code is None:
            return 0
        if isinstance(exc.code, int):
            return exc.code
        stderr.write(f"{exc.code}\n")
        return 1
    except Exception as exc:
        stderr.write(f"[InternalError] {type(exc).__name__}: {exc}\n")
        if args.debug_py:
            tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
            stderr.write("--- Python traceback (--debug-py) ---\n" + tb)
        return 1
    return 0


def _default_build_output(file_arg: str) -> Path:
    src = Path(file_arg)
    if src.suffix == ".py":
        return src.with_name(src.name + ".py")
    return src.with_suffix(".py")


def _cmd_build(
    args: argparse.Namespace,
    *,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    try:
        source, file_label = _read_input_source(args.file, stdin=stdin)
    except (OSError, UnicodeDecodeError) as exc:
        stderr.write(f"stak build: {exc}\n")
        return 1

    try:
        compiled = compile_source(
            source,
            file=file_label,
            standalone=True,
            check_contracts=not args.no_contracts,
        )
    except StakError as exc:
        _write_error(exc, stderr)
        return 1

    out_arg: str | None = args.output
    if out_arg == "-" or (out_arg is None and args.file == "-"):
        stdout.write(compiled.python_source)
        return 0

    out_path = Path(out_arg) if out_arg is not None else _default_build_output(args.file)
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(compiled.python_source, encoding="utf-8")
    except OSError as exc:
        stderr.write(f"stak build: failed to write {out_path}: {exc}\n")
        return 1

    stdout.write(f"Built {out_path}\n")
    return 0


def _cmd_check(
    args: argparse.Namespace,
    *,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    try:
        source, file_label = _read_input_source(args.file, stdin=stdin)
    except (OSError, UnicodeDecodeError) as exc:
        stderr.write(f"stak check: {exc}\n")
        return 1

    try:
        errors = check_source(source, file=file_label)
    except StakError as exc:
        _write_error(exc, stderr)
        return 1

    if errors:
        for err in errors:
            _write_error(err, stderr)
        return 1

    stdout.write(f"OK: {args.file}\n")
    return 0


def _cmd_fmt_ast(
    args: argparse.Namespace,
    *,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    try:
        source, file_label = _read_input_source(args.file, stdin=stdin)
    except (OSError, UnicodeDecodeError) as exc:
        stderr.write(f"stak fmt-ast: {exc}\n")
        return 1

    try:
        program = parse(source, file=file_label)
    except StakError as exc:
        _write_error(exc, stderr)
        return 1

    stdout.write(format_ast(program) + "\n")
    return 0


def _cmd_repl(
    args: argparse.Namespace,
    *,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    return run_repl(
        check_contracts=not args.no_contracts,
        debug_py=args.debug_py,
        stdin=stdin,
        stdout=stdout,
        stderr=stderr,
    )


def _cmd_lsp() -> int:
    return run_lsp_server()


def build_parser() -> argparse.ArgumentParser:
    """Construct the top-level `stak` argument parser."""
    parser = argparse.ArgumentParser(
        prog="stak",
        description="Stak (.sk) — ASCII-only, postfix, stack-based language transpiled to Python 3.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"stak {__version__}",
    )

    sub = parser.add_subparsers(dest="command")

    # stak run
    p_run = sub.add_parser(
        "run",
        help="Transpile and execute a .sk script in memory.",
    )
    p_run.add_argument(
        "--no-contracts",
        action="store_true",
        help="Disable runtime stack-effect contract checks.",
    )
    p_run.add_argument(
        "--debug-py",
        action="store_true",
        help="Also print raw Python tracebacks on unhandled FFI exceptions.",
    )
    p_run.add_argument(
        "file",
        help="Path to .sk script (or '-' to read from stdin).",
    )
    p_run.add_argument(
        "script_args",
        nargs=argparse.REMAINDER,
        help="Arguments passed to the script as `_args` (optionally preceded by `--`).",
    )

    # stak build
    p_build = sub.add_parser(
        "build",
        help="Transpile a .sk file into a standalone Python 3 source file.",
    )
    p_build.add_argument(
        "--no-contracts",
        action="store_true",
        help="Disable runtime stack-effect contract checks in the generated standalone script.",
    )
    p_build.add_argument(
        "file",
        help="Path to .sk script (or '-' to read from stdin).",
    )
    p_build.add_argument(
        "-o",
        "--output",
        default=None,
        help="Output .py path (or '-' for stdout; defaults to <file>.py).",
    )

    # stak check
    p_check = sub.add_parser(
        "check",
        help="Lex, parse, and statically validate a .sk file without executing it.",
    )
    p_check.add_argument(
        "file",
        help="Path to .sk script (or '-' to read from stdin).",
    )

    # stak fmt-ast
    p_ast = sub.add_parser(
        "fmt-ast",
        help="Parse a .sk file and print its formatted AST.",
    )
    p_ast.add_argument(
        "file",
        help="Path to .sk script (or '-' to read from stdin).",
    )

    # stak repl
    p_repl = sub.add_parser(
        "repl",
        help="Launch the interactive Stak REPL.",
    )
    p_repl.add_argument(
        "--no-contracts",
        action="store_true",
        help="Disable runtime stack-effect contract checks in the REPL.",
    )
    p_repl.add_argument(
        "--debug-py",
        action="store_true",
        help="Also print raw Python tracebacks on unhandled FFI exceptions.",
    )

    # stak lsp
    sub.add_parser(
        "lsp",
        help="Start the Stak Language Server Protocol (LSP) server over stdio.",
    )

    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """CLI entrypoint for `stak`."""
    in_stream = sys.stdin if stdin is None else stdin
    out_stream = sys.stdout if stdout is None else stdout
    err_stream = sys.stderr if stderr is None else stderr

    parser = build_parser()
    try:
        parsed = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 1

    if parsed.command is None:
        parser.print_help(file=out_stream)
        return 0

    try:
        if parsed.command == "run":
            return _cmd_run(parsed, stdin=in_stream, stdout=out_stream, stderr=err_stream)
        if parsed.command == "build":
            return _cmd_build(parsed, stdin=in_stream, stdout=out_stream, stderr=err_stream)
        if parsed.command == "check":
            return _cmd_check(parsed, stdin=in_stream, stdout=out_stream, stderr=err_stream)
        if parsed.command == "fmt-ast":
            return _cmd_fmt_ast(parsed, stdin=in_stream, stdout=out_stream, stderr=err_stream)
        if parsed.command == "repl":
            return _cmd_repl(parsed, stdin=in_stream, stdout=out_stream, stderr=err_stream)
        if parsed.command == "lsp":
            return _cmd_lsp()
    except KeyboardInterrupt:
        err_stream.write("\nInterrupted.\n")
        return 130

    parser.print_help(file=err_stream)
    return 2


__all__ = ["build_parser", "main"]
