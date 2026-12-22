"""Tests for the interactive Stak v1.0 REPL (`stak.repl`)."""

from __future__ import annotations

import io

from stak.cli import main as cli_main
from stak.repl import (
    PROMPT_CONTINUATION,
    PROMPT_PRIMARY,
    ReplSession,
    is_incomplete_input,
    run_repl,
)


def _drive_repl(
    lines: list[str],
    *,
    check_contracts: bool = True,
    debug_py: bool = False,
    interactive: bool = False,
    banner: bool = False,
) -> tuple[int, str, str]:
    inp = io.StringIO("\n".join(lines) + ("\n" if lines else ""))
    out = io.StringIO()
    err = io.StringIO()
    code = run_repl(
        check_contracts=check_contracts,
        debug_py=debug_py,
        stdin=inp,
        stdout=out,
        stderr=err,
        banner=banner,
        interactive=interactive,
    )
    return code, out.getvalue(), err.getvalue()


class TestIncompleteInputDetection:
    def test_complete_expressions(self) -> None:
        assert not is_incomplete_input("")
        assert not is_incomplete_input("10 20 +")
        assert not is_incomplete_input("[ .. * ] ( n -- n2 ) =: Sq")
        assert not is_incomplete_input('%{ "a" { 1 2 } }')
        assert not is_incomplete_input(';; comment with [ unclosed bracket')
        assert not is_incomplete_input(';[ nested ;[ comment ;] ;] 42')
        assert not is_incomplete_input('"hello {1 2 +} world"')
        assert not is_incomplete_input("'raw [ string'")

    def test_unclosed_multiline_constructs(self) -> None:
        assert is_incomplete_input("[ 1 2")
        assert is_incomplete_input("{ 1 2")
        assert is_incomplete_input('%{ "a" 1')
        assert is_incomplete_input("[ 1 + ] ( a --")
        assert is_incomplete_input(";[ block comment")
        assert is_incomplete_input(";[ outer ;[ inner ;]")
        assert is_incomplete_input('"""triple\nline')
        assert is_incomplete_input("'''raw\ntriple")
        assert is_incomplete_input('"""val = {[ 1 2')

    def test_syntax_errors_do_not_hang_waiting(self) -> None:
        assert not is_incomplete_input("]")
        assert not is_incomplete_input("[ 1 }")
        assert not is_incomplete_input('"unclosed single line')
        assert not is_incomplete_input("'unclosed single raw")


class TestReplPersistenceAndSemantics:
    def test_stack_persistence_and_preview(self) -> None:
        code, out, err = _drive_repl(["10 20 +", ".. *", "\\q"])
        assert code == 0
        assert err == ""
        assert out.splitlines() == [
            "stack [1]: 30",
            "stack [1]: 900",
        ]

    def test_locals_mutability_closures_and_shadowing_persist(self) -> None:
        session = ReplSession(stdout=io.StringIO(), stderr=io.StringIO())
        assert session.eval_source("10 :x")
        assert session.eval_source("0 ::n")
        assert session.eval_source("[ x ] :get_x")
        assert session.eval_source("[ n 1 + .. :=n ] :tick")

        # Mutable local + closure share the exact same boxed cell across REPL lines
        assert session.eval_source("@tick")
        assert session.eval_source("100 :=n")
        assert session.eval_source("@tick")

        # Shadowing `:x` updates top-level `x` without changing old closure `get_x`
        assert session.eval_source("20 :x")
        assert session.eval_source("@get_x x")

        assert session.ctx.stack == [1, 101, 10, 20]

        # Reassigning immutable `:x` fails cleanly with StakMutabilityError
        assert not session.eval_source("99 :=x")
        assert "[StakMutabilityError]" in session.stderr.getvalue()

    def test_destruct_words_records_and_consts_persist(self) -> None:
        session = ReplSession(stdout=io.StringIO(), stderr=io.StringIO())
        assert session.eval_source('{ "x" "y" } ^= Vec')
        assert session.eval_source("10 :SCALE")
        assert session.eval_source("[ .x SCALE * ] =: ScaleX")
        assert session.eval_source("{ 3 4 } :{ a b }")
        assert session.eval_source('%{ "tag" "ok" } :%{ tag }')
        assert session.eval_source("a b ^Vec ScaleX tag")
        assert session.ctx.stack == [30, "ok"]

    def test_multiline_input_and_prompts(self) -> None:
        lines = [
            "[",
            "  .. *",
            "] ( n:int -- sq:int ) =: Sq",
            "9 Sq",
            "\\q",
        ]
        code, out, err = _drive_repl(lines, interactive=True, banner=False)
        assert code == 0
        assert err == ""
        assert f"{PROMPT_PRIMARY}{PROMPT_CONTINUATION}{PROMPT_CONTINUATION}" in out
        assert "stack [0]: <empty>" in out
        assert "stack [1]: 81" in out


class TestReplMetaCommandsAndRecovery:
    def test_meta_commands_s_c_w_p_h_q(self) -> None:
        code, out, err = _drive_repl(
            [
                '{ "x" } ^= Box',
                "7 :MAGIC",
                "1 ::cnt",
                "[ .. + ] ( n -- n2 ) =: Dbl",
                "5 Dbl",
                "\\s",
                "\\w",
                "\\p 1 2 +",
                "\\c",
                "\\s",
                "\\h",
                "\\q",
            ]
        )
        assert code == 0
        assert err == ""
        assert "[0] int    : 10" in out
        assert "Words:" in out
        assert "Dbl ( n -- n2 )" in out
        assert "Records:" in out
        assert "^Box(x)" in out
        assert "Constants / Modules:" in out
        assert "MAGIC : <int> = 7" in out
        assert "Locals:" in out
        assert "::cnt : <int> = 1" in out
        assert "def _stak_module(" in out
        assert "_rt.op_add" in out
        assert "Stack cleared." in out
        assert "Stack (depth 0):\n  <empty>" in out
        assert "REPL commands:" in out

    def test_error_recovery_and_unknown_meta_command(self) -> None:
        code, out, err = _drive_repl(
            [
                "42",
                "0 /",
                "\\p",
                "\\unknown",
                "1 +",
                "\\q",
            ]
        )
        assert code == 0
        assert "[StakValueError]" in err
        assert "Usage: \\p <stak expression>" in err
        assert "Unknown REPL command" in err
        # Stack survived the division-by-zero error cleanly (42 was popped by `/` before error? No,
        # `pop_n(2)` popped 42 and 0 — let's verify recovery works on subsequent expression!)
        # After `0 /` popped 42 and 0, `1 +` underflows; test explicit recovery right below:

        code2, out2, err2 = _drive_repl(
            [
                "10 20 +",
                "1 0 /",
                "5 +",
                "\\q",
            ]
        )
        assert code2 == 0
        assert "[StakValueError]" in err2
        assert "stack [1]: 30" in out2
        assert "stack [1]: 35" in out2

    def test_repl_via_cli_and_exit_op(self) -> None:
        inp = io.StringIO("2 3 +\n")
        out = io.StringIO()
        err = io.StringIO()
        code = cli_main(["repl"], stdin=inp, stdout=out, stderr=err)
        assert code == 0
        assert err.getvalue() == ""
        assert out.getvalue().strip() == "stack [1]: 5"

        # Explicit `!#` exits REPL with that code
        code2, _, _ = _drive_repl(["7 !#"])
        assert code2 == 7

    def test_deep_stack_truncation_no_contracts_and_debug_py(self) -> None:
        # Stack depth > 10 truncates compact preview cleanly
        code, out, err = _drive_repl(["1 2 3 4 5 6 7 8 9 10 11 12", "\\q"])
        assert code == 0
        assert err == ""
        assert "stack [12]: ... (2 more), 3, 4, 5, 6, 7, 8, 9, 10, 11, 12" in out

        # --no-contracts skips contract check in REPL
        code_nc, out_nc, err_nc = _drive_repl(
            ["[ 1 + ] ( n:int -- s:str ) =: Loose", "41 Loose", "\\q"],
            check_contracts=False,
        )
        assert code_nc == 0
        assert err_nc == ""
        assert "stack [1]: 42" in out_nc

        # --debug-py prints Python traceback on unhandled FFI exception in REPL
        code_dbg, _, err_dbg = _drive_repl(
            ['"math" =% MATH', "{ -1 } MATH .sqrt>>", "\\q"],
            debug_py=True,
        )
        assert code_dbg == 0
        assert "[ValueError]" in err_dbg
        assert "--- Python traceback (--debug-py) ---" in err_dbg

