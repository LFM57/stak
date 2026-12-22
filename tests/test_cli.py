"""Tests for Stak v1.0 CLI (`stak run`, `build`, `check`, `fmt-ast`, `repl`, `python -m stak`)."""

from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

from stak import __version__
from stak.cli import main as cli_main

SRC_DIR = str(Path(__file__).resolve().parent.parent / "src")


def run_cli(
    argv: list[str],
    *,
    stdin_text: str = "",
) -> tuple[int, str, str]:
    inp = io.StringIO(stdin_text)
    out = io.StringIO()
    err = io.StringIO()
    code = cli_main(argv, stdin=inp, stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


def _subproc_env() -> dict[str, str]:
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC_DIR}{os.pathsep}{existing}" if existing else SRC_DIR
    return env


class TestCliGeneral:
    def test_no_args_prints_help(self) -> None:
        code, out, err = run_cli([])
        assert code == 0
        assert err == ""
        assert "usage: stak" in out
        for subcmd in ("run", "build", "check", "fmt-ast", "repl"):
            assert subcmd in out

    def test_version_flag_subprocess(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "stak", "--version"],
            capture_output=True,
            text=True,
            env=_subproc_env(),
        )
        assert proc.returncode == 0
        assert proc.stdout.strip() == f"stak {__version__}"


class TestCliRun:
    def test_run_script_and_args_direct_and_double_dash(self, tmp_path: Path) -> None:
        script = tmp_path / "echo_args.sk"
        script.write_text('_args ", " ++ <<\n', encoding="utf-8")

        code, out, err = run_cli(["run", str(script), "alpha", "beta"])
        assert code == 0
        assert err == ""
        assert out == "alpha, beta\n"

        code2, out2, err2 = run_cli(["run", str(script), "--", "--flag", "-v", "x"])
        assert code2 == 0
        assert err2 == ""
        assert out2 == "--flag, -v, x\n"

    def test_run_from_stdin(self) -> None:
        code, out, err = run_cli(["run", "-"], stdin_text="6 7 * <<\n")
        assert code == 0
        assert err == ""
        assert out == "42\n"

    def test_run_no_contracts_flag(self, tmp_path: Path) -> None:
        script = tmp_path / "bad_contract.sk"
        script.write_text(
            '[ 1 + ] ( n:int -- res:int ) =: Inc\n'
            '"not-an-int" Inc <<\n',
            encoding="utf-8",
        )

        # With contracts enabled (default), StackContractError fires on entry
        code1, _, err1 = run_cli(["run", str(script)])
        assert code1 == 1
        assert "[StackContractError]" in err1

        # With --no-contracts, contract check is skipped and runtime op_add reports StakTypeError
        code2, _, err2 = run_cli(["run", "--no-contracts", str(script)])
        assert code2 == 1
        assert "[StakTypeError]" in err2

        # A valid script that violates only a strict contract succeeds with --no-contracts
        script2 = tmp_path / "loose.sk"
        script2.write_text(
            "[ 1 + ] ( n:int -- res:str ) =: Loose\n"
            "41 Loose <<\n",
            encoding="utf-8",
        )
        assert run_cli(["run", str(script2)])[0] == 1
        code3, out3, err3 = run_cli(["run", "--no-contracts", str(script2)])
        assert code3 == 0
        assert out3 == "42\n"
        assert err3 == ""

    def test_run_debug_py_flag_on_unhandled_ffi_exception(self, tmp_path: Path) -> None:
        script = tmp_path / "ffi_fail.sk"
        script.write_text(
            '"math" =% MATH\n'
            "[ { -1 } MATH .sqrt>> ] =: Boom\n"
            "Boom\n",
            encoding="utf-8",
        )

        # Without --debug-py: clean Stak diagnostic pointing at .sk, NO Python traceback
        code1, out1, err1 = run_cli(["run", str(script)])
        assert code1 == 1
        assert out1 == ""
        assert "[ValueError]" in err1
        assert "ffi_fail.sk:2:" in err1
        assert "at Boom" in err1
        assert "Traceback (most recent call last):" not in err1

        # With --debug-py: clean Stak diagnostic PLUS raw Python traceback
        code2, out2, err2 = run_cli(["run", "--debug-py", str(script)])
        assert code2 == 1
        assert out2 == ""
        assert "[ValueError]" in err2
        assert "--- Python traceback (--debug-py) ---" in err2
        assert "ValueError:" in err2

    def test_run_exit_code_and_missing_file(self, tmp_path: Path) -> None:
        script = tmp_path / "exit42.sk"
        script.write_text("42 !#\n", encoding="utf-8")
        code, _, _ = run_cli(["run", str(script)])
        assert code == 42

        code_missing, _, err_missing = run_cli(["run", str(tmp_path / "missing.sk")])
        assert code_missing == 1
        assert "File not found" in err_missing

        code_dir, _, err_dir = run_cli(["run", str(tmp_path)])
        assert code_dir == 1
        assert "directory" in err_dir.lower()


class TestCliBuild:
    def test_build_default_output_and_execute_standalone(self, tmp_path: Path) -> None:
        sk = tmp_path / "greet.sk"
        sk.write_text(
            '[ :name "Hello, {name}!" << ] ( name:str -- ) =: Greet\n'
            '_args # 0 > [ _args 0 $ ] [ "World" ] ?: Greet\n',
            encoding="utf-8",
        )

        code, out, err = run_cli(["build", str(sk)])
        assert code == 0
        assert err == ""
        py_out = tmp_path / "greet.py"
        assert py_out.is_file()
        assert str(py_out) in out

        proc = subprocess.run(
            [sys.executable, str(py_out), "Stak"],
            capture_output=True,
            text=True,
            env=_subproc_env(),
        )
        assert proc.returncode == 0
        assert proc.stdout == "Hello, Stak!\n"
        assert proc.stderr == ""

    def test_build_explicit_output_stdout_and_no_contracts(self, tmp_path: Path) -> None:
        sk = tmp_path / "prog.sk"
        sk.write_text(
            "[ 1 + ] ( n:int -- s:str ) =: Loose\n41 Loose <<\n",
            encoding="utf-8",
        )

        # Output to stdout via `-o -`
        code_std, py_src, err_std = run_cli(["build", str(sk), "-o", "-"])
        assert code_std == 0
        assert err_std == ""
        assert "def _stak_module(" in py_src

        # Build with --no-contracts to explicit path and execute it
        out_py = tmp_path / "dist" / "out.py"
        code, _, err = run_cli(["build", "--no-contracts", str(sk), "-o", str(out_py)])
        assert code == 0
        assert err == ""
        assert out_py.is_file()

        proc = subprocess.run(
            [sys.executable, str(out_py)],
            capture_output=True,
            text=True,
            env=_subproc_env(),
        )
        assert proc.returncode == 0
        assert proc.stdout == "42\n"


class TestCliCheck:
    def test_check_valid_program(self, tmp_path: Path) -> None:
        sk = tmp_path / "valid.sk"
        sk.write_text(
            '{ "x" "y" } ^= Pt\n'
            "10 :TEN\n"
            "[ :p p .x TEN + ] ( p:Pt -- n:int ) =: Shift\n"
            "1 2 ^Pt Shift <<\n",
            encoding="utf-8",
        )
        code, out, err = run_cli(["check", str(sk)])
        assert code == 0
        assert err == ""
        assert "OK:" in out

    def test_check_reports_syntax_and_static_scoping_errors(self, tmp_path: Path) -> None:
        # Lex error
        bad_lex = tmp_path / "lex.sk"
        bad_lex.write_text("1, 2 +\n", encoding="utf-8")
        c1, _, e1 = run_cli(["check", str(bad_lex)])
        assert c1 == 1
        assert "[LexError]" in e1

        # Parse error
        bad_parse = tmp_path / "parse.sk"
        bad_parse.write_text("[ 1 2 +\n", encoding="utf-8")
        c2, _, e2 = run_cli(["check", str(bad_parse)])
        assert c2 == 1
        assert "[ParseError]" in e2

        # Undefined local with English boolean/keyword hints
        bad_local = tmp_path / "undef_local.sk"
        bad_local.write_text("true if\n", encoding="utf-8")
        c3, _, e3 = run_cli(["check", str(bad_local)])
        assert c3 == 1
        assert "[StakNameError]" in e3
        assert "#1" in e3
        assert "no English keywords" in e3

        # Mutating an immutable local
        bad_mut = tmp_path / "mut.sk"
        bad_mut.write_text("1 :x 2 :=x\n", encoding="utf-8")
        c4, _, e4 = run_cli(["check", str(bad_mut)])
        assert c4 == 1
        assert "[StakMutabilityError]" in e4

        # Undefined word, constant, record, and top-level ^!
        bad_refs = tmp_path / "refs.sk"
        bad_refs.write_text("MissingWord MISSING_CONST ^MissingRec ^!\n", encoding="utf-8")
        c5, _, e5 = run_cli(["check", str(bad_refs)])
        assert c5 == 1
        assert "Undefined word 'MissingWord'" in e5
        assert "Undefined constant or module 'MISSING_CONST'" in e5
        assert "Undefined record 'MissingRec'" in e5
        assert "Early return '^!'" in e5


class TestCliFmtAst:
    def test_fmt_ast_file_and_stdin(self, tmp_path: Path) -> None:
        sk = tmp_path / "expr.sk"
        sk.write_text("[ 1 + ] =: Inc\n5 Inc\n", encoding="utf-8")

        code, out, err = run_cli(["fmt-ast", str(sk)])
        assert code == 0
        assert err == ""
        assert "Program(" in out
        assert "WordDef(Inc," in out
        assert "WordCall(Inc)" in out

        code2, out2, err2 = run_cli(["fmt-ast", "-"], stdin_text="1 2 +\n")
        assert code2 == 0
        assert err2 == ""
        assert "Op('+')" in out2


class TestCliModuleSubprocess:
    def test_python_m_stak_run_end_to_end(self, tmp_path: Path) -> None:
        sk = tmp_path / "hi.sk"
        sk.write_text('"hi {_args 0 $}" <<\n', encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-m", "stak", "run", str(sk), "stak-cli"],
            capture_output=True,
            text=True,
            env=_subproc_env(),
        )
        assert proc.returncode == 0
        assert proc.stdout == "hi stak-cli\n"
        assert proc.stderr == ""
