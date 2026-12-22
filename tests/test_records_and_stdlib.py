"""Tests for Stak v1.0 records, mutating ops, stdlib domains, and `!?` error trapping (Milestone 4)."""

from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path

import pytest

from stak.codegen import compile_source, exec_compiled, run_source
from stak.errors import (
    StackUnderflowError,
    StakIOError,
    StakKeyError,
    StakNameError,
    StakRuntimeError,
    StakTypeError,
    StakValueError,
)
from stak.runtime import StakContext, StakRecord


def eval_run(
    source: str,
    *,
    file: str = "test.sk",
    args: list[str] | None = None,
    stdin_text: str = "",
) -> tuple[list[object], str, str]:
    out = io.StringIO()
    err = io.StringIO()
    inp = io.StringIO(stdin_text)
    ctx = StakContext(args=args, stdout=out, stderr=err, stdin=inp)
    run_source(source, file=file, ctx=ctx)
    return ctx.stack, out.getvalue(), err.getvalue()


# ---------------------------------------------------------------------------
# 1. Lightweight Named Records (`^=`, `^Rec`, `?Rec`)
# ---------------------------------------------------------------------------


class TestRecords:
    def test_record_construct_read_copy_mutate_predicate_and_stringify(self) -> None:
        src = """
        { "x" "y" } ^= Vec
        3 4 ^Vec :v
        v .x
        v 10 .=x :v2
        v .x v2 .x
        v 99 .!y
        v .y
        v ?Vec
        42 ?Vec
        v ??t
        v >s
        v2 >s
        """
        stack, _, _ = eval_run(src)
        assert stack == [
            3,
            3,
            10,
            99,
            True,
            False,
            "rec:Vec",
            "^Vec{x=3, y=99}",
            "^Vec{x=10, y=4}",
        ]

    def test_record_equality_is_nominal_and_strict(self) -> None:
        src = """
        { "x" "y" } ^= Vec
        { "x" "y" } ^= Point
        1 2 ^Vec  1.0 2 ^Vec  ==
        #1 2 ^Vec 1 2 ^Vec    ==
        1 2 ^Vec  1 2 ^Point  ==
        1 2 ^Vec  1 3 ^Vec    !=
        """
        assert eval_run(src)[0] == [True, False, False, True]

    def test_record_map_interop_destructuring_len_and_truthiness(self) -> None:
        src = """
        { "host" "port" } ^= Addr
        { } ^= Empty
        "localhost" 8080 ^Addr :a
        ^Empty :e
        a #
        e #
        e >b
        a %-
        a %+
        a %:
        a >m
        a :%{ host port }
        host port
        """
        assert eval_run(src)[0] == [
            2,
            0,
            True,
            ["host", "port"],
            ["localhost", 8080],
            [["host", "localhost"], ["port", 8080]],
            {"host": "localhost", "port": 8080},
            "localhost",
            8080,
        ]

    def test_record_local_scope_shadowing_and_forward_ref(self) -> None:
        src = """
        [ 1 2 ^Vec ] =: MakeGlobalVec
        { "x" "y" } ^= Vec

        [
          { "a" "b" "c" } ^= Vec
          10 20 30 ^Vec
        ] =: MakeLocalVec

        MakeGlobalVec :g
        MakeLocalVec :l
        g ?Vec
        l ?Vec
        g #
        l #
        """
        assert eval_run(src)[0] == [True, False, 2, 3]

    def test_record_cyclic_stringify_and_exports(self) -> None:
        src = """
        { "val" "next" } ^= Node
        1 #_ ^Node :n
        n n .!next
        n >s
        """
        ctx = StakContext()
        _, exports = run_source(src, ctx=ctx)
        assert ctx.stack == ["^Node{val=1, next=^Node{...}}"]
        assert "Node" in exports.records
        assert exports.records["Node"].fields == ("val", "next")

    def test_record_errors(self) -> None:
        with pytest.raises(StakNameError, match="Undefined record type 'Ghost'"):
            eval_run("^Ghost")
        with pytest.raises(StakNameError, match="Undefined record type 'Ghost'"):
            eval_run("1 ?Ghost")
        with pytest.raises(StackUnderflowError):
            eval_run('{ "x" "y" } ^= Vec  1 ^Vec')
        with pytest.raises(StakKeyError, match="no field 'z'"):
            eval_run('{ "x" "y" } ^= Vec  1 2 ^Vec .z')
        with pytest.raises(StakKeyError, match="no field 'z'"):
            eval_run('{ "x" "y" } ^= Vec  1 2 ^Vec 9 .=z')
        with pytest.raises(StakKeyError, match="no field 'z'"):
            eval_run('{ "x" "y" } ^= Vec  1 2 ^Vec 9 .!z')
        with pytest.raises(StakKeyError, match="no field 'z'"):
            eval_run('{ "x" "y" } ^= Vec  1 2 ^Vec :%{ z }')


# ---------------------------------------------------------------------------
# 2. Explicit Mutating Collection Operators (`!<+`, `!<-`, `!:=`, `!-`)
# ---------------------------------------------------------------------------


class TestMutatingOps:
    def test_list_mutating_ops_in_place(self) -> None:
        src = """
        { 10 20 } :xs
        xs :alias
        xs 30 !<+
        xs !<- :popped
        xs 0 99 !:=
        xs 1 !-
        alias popped
        """
        stack, _, _ = eval_run(src)
        assert stack == [[99], 30]

    def test_map_mutating_ops_in_place(self) -> None:
        src = """
        %{ "a" 1 } :m
        m :alias
        m "b" 2 !:=
        m "a" 10 !:=
        m "b" !-
        alias
        """
        assert eval_run(src)[0] == [{"a": 10}]

    def test_mutating_ops_negative_index_and_errors(self) -> None:
        assert eval_run("{ 1 2 3 } :xs xs -1 99 !:= xs -2 !- xs")[0] == [[1, 99]]

        with pytest.raises(StakValueError, match="empty list"):
            eval_run("{ } !<-")
        with pytest.raises(StakKeyError, match="out of range"):
            eval_run("{ 1 2 } 5 9 !:=")
        with pytest.raises(StakKeyError, match="out of range"):
            eval_run("{ 1 2 } 5 !-")
        with pytest.raises(StakKeyError, match="not found"):
            eval_run('%{ "a" 1 } "missing" !-')
        with pytest.raises(StakKeyError, match="not found"):
            eval_run('%{ 1 "one" } #1 !-')
        with pytest.raises(StakTypeError, match="<int>"):
            eval_run("{ 1 2 } #1 9 !:=")
        with pytest.raises(StakTypeError, match="<list>"):
            eval_run('"abc" 1 !<+')
        with pytest.raises(StakTypeError, match="not hashable"):
            eval_run('%{ } { 1 } 2 !:=')


# ---------------------------------------------------------------------------
# 3. Filesystem (`$` Domain)
# ---------------------------------------------------------------------------


class TestFilesystemStdlib:
    def test_fs_roundtrip_dir_list_append_join_exists_delete(self, tmp_path: Path) -> None:
        base = str(tmp_path)
        src = f"""
        {json.dumps(base)} :root
        root "sub" $/ "nested" $/ :dir
        dir $+
        dir $? :dir_exists

        dir "b.txt" $/ :fb
        dir "a.txt" $/ :fa
        "hello" fa $>
        " world" fa $>>
        "beta" fb $>

        fa $< :content
        dir $* :listing
        fa $-
        fa $? :after_del
        dir_exists content listing after_del
        """
        assert eval_run(src)[0] == [True, "hello world", ["a.txt", "b.txt"], False]

    def test_fs_errors(self, tmp_path: Path) -> None:
        missing = json.dumps(str(tmp_path / "does_not_exist.txt"))
        with pytest.raises(StakIOError, match="Failed to read"):
            eval_run(f"{missing} $<")
        with pytest.raises(StakIOError, match="Failed to delete"):
            eval_run(f"{missing} $-")
        with pytest.raises(StakIOError, match="Failed to list"):
            eval_run(f"{missing} $*")
        with pytest.raises(StakTypeError, match="<str>"):
            eval_run("123 $<")


# ---------------------------------------------------------------------------
# 4. JSON (`%` Domain)
# ---------------------------------------------------------------------------


class TestJsonStdlib:
    def test_json_parse_compact_pretty_and_records(self) -> None:
        src = """
        { "x" "y" } ^= Vec
        '{"nums": [1, 2], "ok": true, "nil": null}' %< :parsed
        parsed .nums
        parsed .ok
        parsed .nil

        %{ "v" 3 4 ^Vec "tag" "pt" } %> :compact
        %{ "a" 1 } %>> :pretty
        compact pretty
        """
        stack, _, _ = eval_run(src)
        assert stack[0] == [1, 2]
        assert stack[1] is True
        assert stack[2] is None
        assert stack[3] == '{"v":{"x":3,"y":4},"tag":"pt"}'
        assert stack[4] == '{\n  "a": 1\n}'

    def test_json_errors(self) -> None:
        with pytest.raises(StakValueError, match="Invalid JSON"):
            eval_run("'{bad json' %<")
        with pytest.raises(StakTypeError, match="not JSON serializable"):
            eval_run("[ 1 2 + ] %>")
        with pytest.raises(StakValueError, match="Circular reference"):
            eval_run("%{ } :m m m .!self m %>")
        with pytest.raises(StakTypeError, match="<str>"):
            eval_run("42 %<")


# ---------------------------------------------------------------------------
# 5. Regular Expressions (`/` Domain)
# ---------------------------------------------------------------------------


class TestRegexStdlib:
    def test_regex_match_findall_sub_split(self) -> None:
        src = """
        "order-42-ok" '[0-9]+' /?
        "order-xx-ok" '[0-9]+' /?
        "a1 b22 c333" '[0-9]+' /$
        "k1=10 k2=20" '([a-z0-9]+)=([0-9]+)' /$
        "foo  bar\tbaz" '\\s+' "-" /~
        "one, two; three" '[,;]\\s*' /|
        """
        assert eval_run(src)[0] == [
            True,
            False,
            ["1", "22", "333"],
            [["k1", "10"], ["k2", "20"]],
            "foo-bar-baz",
            ["one", "two", "three"],
        ]

    def test_regex_errors(self) -> None:
        with pytest.raises(StakValueError, match="Invalid regular expression"):
            eval_run('"abc" \'[unclosed\' /?')
        with pytest.raises(StakValueError, match="Invalid regular expression"):
            eval_run('"abc" \'[unclosed\' /$')
        with pytest.raises(StakValueError, match="Invalid regular expression"):
            eval_run('"abc" \'[unclosed\' "x" /~')
        with pytest.raises(StakValueError, match="Invalid regular expression"):
            eval_run('"abc" \'[unclosed\' /|')
        with pytest.raises(StakTypeError, match="<str>"):
            eval_run("123 '[0-9]+' /?")


# ---------------------------------------------------------------------------
# 6. Shell & Process (`!` Domain)
# ---------------------------------------------------------------------------


class TestShellStdlib:
    def test_shell_run_and_capture(self) -> None:
        py = sys.executable
        cmd_ok = f'{py} -c "print(\'hello stak\')"'
        cmd_fail = f'{py} -c "import sys; sys.stdout.write(\'out\'); sys.stderr.write(\'boom\'); sys.exit(7)"'
        src = f"""
        {json.dumps(cmd_ok)} !$
        {json.dumps(cmd_fail)} !$?
        """
        stack, _, _ = eval_run(src)
        assert stack[0] == "hello stak"
        assert stack[1] == {"code": 7, "out": "out", "err": "boom"}

    def test_shell_run_nonzero_raises_io_error(self) -> None:
        py = sys.executable
        cmd_fail = f'{py} -c "import sys; sys.stderr.write(\'badness\'); sys.exit(3)"'
        with pytest.raises(StakIOError, match="exited with status 3: badness"):
            eval_run(f"{json.dumps(cmd_fail)} !$")

    def test_exit_raises_system_exit_and_is_not_caught_by_try_catch(self) -> None:
        with pytest.raises(SystemExit) as exc_info:
            eval_run('[ 42 !# ] [ "caught" ] !?')
        assert exc_info.value.code == 42

        with pytest.raises(StakTypeError, match="<int>"):
            eval_run('"0" !#')

    def test_sleep_valid_and_invalid(self) -> None:
        assert eval_run("0 !~ 0.001 !~ 7")[0] == [7]
        with pytest.raises(StakValueError, match="non-negative"):
            eval_run("-1 !~")
        with pytest.raises(StakTypeError, match="numeric"):
            eval_run("#1 !~")


# ---------------------------------------------------------------------------
# 7. Error Trapping (`!?`) & Source-Mapped Diagnostics
# ---------------------------------------------------------------------------


class TestErrorTrappingAndDiagnostics:
    def test_try_catch_skips_handler_on_success(self) -> None:
        src = '[ 10 20 + ] [ "failed" ] !?'
        assert eval_run(src)[0] == [30]

    def test_try_catch_unwinds_partial_pushes_and_populates_err_map(self) -> None:
        src = """
        99
        [ 1 2 3 10 0 / ] [
          _err .kind
          _err .msg
          _err .file
          _err .line
          _err .col
        ] !?
        """
        stack, _, _ = eval_run(src, file="trap.sk")
        assert stack == [99, "StakValueError", "Division by zero.", "trap.sk", 3, 22]

    def test_err_implicit_not_bound_outside_handler(self) -> None:
        with pytest.raises(StakNameError, match="'_err'"):
            eval_run('[ "x" !! ] [ _err ., ] !? _err')

    def test_nested_try_catch_restores_outer_err(self) -> None:
        src = """
        [ "outer" !! ] [
          _err .msg :m1
          [ "inner" !! ] [ _err .msg ] !? :m2
          _err .msg :m3
          m1 m2 m3
        ] !?
        """
        assert eval_run(src)[0] == ["outer", "inner", "outer"]

    def test_early_return_inside_try_catch_unwinds_word(self) -> None:
        src = """
        [
          [ 42 ^! ] [ "should not catch return" ] !?
          999
        ] =: EarlyInTry
        EarlyInTry
        """
        assert eval_run(src)[0] == [42]

    def test_top_level_early_return_inside_try_catch_is_runtime_error(self) -> None:
        src = "[ ^! ] [ _err .kind ] !?"
        assert eval_run(src)[0] == ["StakRuntimeError"]

    def test_try_catch_traps_raw_python_exception(self) -> None:
        from stak.runtime import StakQuotation

        def boom(_ctx: StakContext) -> None:
            _ctx.push("partial-garbage")
            raise RuntimeError("python boom")

        ctx = StakContext()
        ctx.push(77)
        ctx.push(StakQuotation(boom, name="Boom"))
        run_source(':boom [ @boom ] [ _err .kind _err .msg ] !?', file="pyexc.sk", ctx=ctx)
        assert ctx.stack == [77, "RuntimeError", "python boom"]

    def test_lazy_source_file_loading_for_diagnostics(self, tmp_path: Path) -> None:
        sk_file = tmp_path / "broken.sk"
        sk_text = '10\n"bad" 1 +\n'
        sk_file.write_text(sk_text, encoding="utf-8")

        compiled = compile_source(sk_text, file=str(sk_file))
        # Simulate standalone execution where compiled.source wasn't embedded in memory
        compiled_no_src = type(compiled)(
            python_source=compiled.python_source,
            locs=compiled.locs,
            file=compiled.file,
            source=None,
        )
        with pytest.raises(StakTypeError) as exc_info:
            exec_compiled(compiled_no_src)
        diag = str(exc_info.value)
        assert f"[StakTypeError] {sk_file}:2:9" in diag
        assert '2 | "bad" 1 +' in diag


# ---------------------------------------------------------------------------
# 8. End-to-End Cookbook Programs (#4 RPN Calculator, #5 JSON Log Analyzer)
# ---------------------------------------------------------------------------


def _extract_cookbook_blocks() -> list[str]:
    doc_path = Path(__file__).resolve().parent.parent / "docs" / "05-examples-and-cookbook.md"
    text = doc_path.read_text(encoding="utf-8")
    return re.findall(r"```stak\n(.*?)```", text, flags=re.DOTALL)


class TestMilestone4CookbookPrograms:
    def test_cookbook_rpn_calculator(self) -> None:
        calc_src = _extract_cookbook_blocks()[3]
        script_input = "3 4 +\n2 *\n0 /\n1 2 foo\n5 -\nq\n"
        stack, stdout, stderr = eval_run(calc_src, file="calc.sk", stdin_text=script_input)
        assert stack == []
        assert "RPN Calculator (type 'q' to quit)" in stdout
        assert "  => [7.0]" in stdout
        assert "  => [14.0]" in stdout
        assert "Error: Division by zero." in stderr
        assert "Error: Unknown operator: foo" in stderr
        assert "Error: Not enough operands for '-'" in stderr

    def test_cookbook_json_log_analyzer(self, tmp_path: Path) -> None:
        logs_src = _extract_cookbook_blocks()[4]
        log_file = tmp_path / "sample.json"
        entries = [
            {"level": "INFO", "ms": 12, "msg": "started"},
            {"level": "ERROR", "ms": 450, "msg": "db timeout"},
            {"level": "WARN", "ms": 80, "msg": "slow cache"},
            {"level": "ERROR", "ms": 920, "msg": "upstream 502"},
            {"level": "ERROR", "ms": 120, "msg": "auth failed"},
            {"level": "ERROR", "ms": 610, "msg": "disk full"},
            {"level": "INFO", "ms": 5, "msg": "health ok"},
        ]
        log_file.write_text(json.dumps(entries), encoding="utf-8")

        stack, stdout, stderr = eval_run(logs_src, file="logs.sk", args=[str(log_file)])
        assert stack == []
        assert stderr == ""
        assert "Loaded 7 log entries." in stdout
        assert '"ERROR": 4' in stdout
        assert '"INFO": 2' in stdout
        assert '"WARN": 1' in stdout
        assert "[1] 920ms — upstream 502" in stdout
        assert "[2] 610ms — disk full" in stdout
        assert "[3] 450ms — db timeout" in stdout
        assert "auth failed" not in stdout

    def test_cookbook_log_analyzer_missing_arg_and_missing_file(self, tmp_path: Path) -> None:
        logs_src = _extract_cookbook_blocks()[4]
        with pytest.raises(SystemExit) as exc1:
            eval_run(logs_src, file="logs.sk", args=[])
        assert exc1.value.code == 1

        missing = str(tmp_path / "nope.json")
        with pytest.raises(SystemExit) as exc2:
            eval_run(logs_src, file="logs.sk", args=[missing])
        assert exc2.value.code == 1
