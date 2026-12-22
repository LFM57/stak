"""Tests for Stak v1.0 Python 3 FFI bridge (`=%`, `.m>`, `.m>>`, `.m%>`, `@>`, `@%>`, callbacks)."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from stak.codegen import compile_source, run_source
from stak.errors import (
    StackContractError,
    StakImportError,
    StakKeyError,
    StakRuntimeError,
    StakTypeError,
)
from stak.runtime import StakContext, StakQuotation


def _extract_cookbook_blocks() -> list[str]:
    doc_path = Path(__file__).resolve().parent.parent / "docs" / "05-examples-and-cookbook.md"
    text = doc_path.read_text(encoding="utf-8")
    return re.findall(r"```stak\n(.*?)```", text, flags=re.DOTALL)


def eval_ffi(
    source: str,
    *,
    file: str = "ffi.sk",
    check_contracts: bool = True,
) -> tuple[list[object], str, str]:
    out = io.StringIO()
    err = io.StringIO()
    ctx = StakContext(check_contracts=check_contracts, stdout=out, stderr=err)
    run_source(source, file=file, ctx=ctx)
    return ctx.stack, out.getvalue(), err.getvalue()


class TestPythonImportsAndAttributes:
    def test_import_stdlib_and_dotted_submodule(self) -> None:
        src = """
        "math" =% MATH
        "urllib.parse" =% URLPARSE
        MATH .pi
        { 16 } MATH .sqrt>>
        { "a=1&b=2" } URLPARSE .parse_qs>>
        """
        stack, _, _ = eval_ffi(src)
        assert stack[0] == pytest.approx(3.141592653589793)
        assert stack[1] == 4.0
        assert stack[2] == {"a": ["1"], "b": ["2"]}

    def test_local_scope_python_import(self) -> None:
        src = """
        [
          "math" =% M
          { 9 } M .sqrt>>
        ] =: Root9
        Root9
        """
        assert eval_ffi(src)[0] == [3.0]

    def test_missing_or_invalid_python_module_raises_import_error(self) -> None:
        with pytest.raises(StakImportError, match="Failed to import Python module"):
            eval_ffi('"definitely_nonexistent_stak_mod_xyz" =% NOPE')
        # Catchable via !?
        assert eval_ffi('[ "no_such_py_pkg_xyz" =% X ] [ _err .kind ] !?')[0] == [
            "StakImportError"
        ]

    def test_python_object_attr_get_and_mut_and_errors(self) -> None:
        ns = SimpleNamespace(x=10, y=20)
        ctx = StakContext()
        ctx.push(ns)
        run_source(
            """
            :obj
            obj .x
            obj 99 .!x
            obj .x
            obj "hello" .!extra
            obj .extra
            """,
            ctx=ctx,
        )
        assert ctx.stack == [10, 99, "hello"]
        assert ns.x == 99
        assert ns.extra == "hello"

        # Missing attribute -> StakKeyError
        ctx2 = StakContext()
        ctx2.push(SimpleNamespace(x=1))
        with pytest.raises(StakKeyError, match="no attribute 'missing'"):
            run_source(".missing", ctx=ctx2)

        # Non-mutating .=attr on Python object gives hint to use .!attr
        ctx3 = StakContext()
        ctx3.push(SimpleNamespace(x=1))
        with pytest.raises(StakTypeError, match="Use '.!x'"):
            run_source("2 .=x", ctx=ctx3)

        # Stak primitive rejects .attr
        with pytest.raises(StakTypeError, match="Cannot read '.real' from <int>"):
            eval_ffi("42 .real")


class TestPythonMethodAndCallableInvocation:
    def test_method_call_0_n_and_kw(self, tmp_path: Path) -> None:
        src = f"""
        "pathlib" =% PATHLIB
        "json" =% JSON

        {{ {json.dumps(str(tmp_path))} }} PATHLIB .Path>> :p
        p .resolve> >s

        {{ %{{ "b" 2 "a" 1 }} }} %{{ "indent" 2 "sort_keys" #1 }} JSON .dumps%>

        ;; Built-in Python methods on str / list / dict
        {{ "st" }} "stak" .startswith>>
        {{ "missing" 42 }} %{{ "a" 1 }} .get>>
        """
        stack, _, _ = eval_ffi(src)
        assert stack[0] == str(tmp_path.resolve())
        assert stack[1] == '{\n  "a": 1,\n  "b": 2\n}'
        assert stack[2] is True
        assert stack[3] == 42

    def test_bare_callable_at_gt_and_at_kw(self) -> None:
        src = """
        "math" =% MATH
        "builtins" =% PY

        MATH .pow :powfn
        { 2 10 } powfn @>

        PY .sorted :sortfn
        { { 3 1 4 2 } } %{ "reverse" #1 } sortfn @%>

        ;; 0-arg bare callable
        PY .dict :dictfn
        { } dictfn @>
        """
        assert eval_ffi(src)[0] == [1024.0, [4, 3, 2, 1], {}]

    def test_ffi_validation_and_python_exception_trapping(self) -> None:
        # Missing method
        with pytest.raises(StakKeyError, match="no attribute 'nope'"):
            eval_ffi('"math" =% M  M .nope>')
        # Non-callable attribute called as method
        with pytest.raises(StakTypeError, match="not callable"):
            eval_ffi('"math" =% M  M .pi>')
        # Non-list positional args
        with pytest.raises(StakTypeError, match="expected a <list>"):
            eval_ffi('"math" =% M  9 M .sqrt>>')
        # Non-map kwargs
        with pytest.raises(StakTypeError, match="expected a <map>"):
            eval_ffi('"json" =% J  { 1 } 99 J .dumps%>')
        # Non-str kwarg key
        with pytest.raises(StakTypeError, match="keyword argument keys must be <str>"):
            eval_ffi('"json" =% J  { 1 } %{ 1 2 } J .dumps%>')
        # Non-callable with @> and @%>
        with pytest.raises(StakTypeError, match="expected a callable"):
            eval_ffi("{ 1 } 42 @>")
        with pytest.raises(StakTypeError, match="expected a callable"):
            eval_ffi("{ 1 } %{ } 42 @%>")

        # Raw Python exception from FFI is cleanly caught by !?
        src_catch = """
        "math" =% MATH
        [ { -1 } MATH .sqrt>> ] [ _err .kind _err .msg ] !?
        """
        stack, _, _ = eval_ffi(src_catch)
        assert stack[0] == "ValueError"
        assert isinstance(stack[1], str) and len(stack[1]) > 0


class TestStakQuotationPythonCallbacks:
    def test_callback_return_arities_0_1_and_multi(self) -> None:
        src = """
        [ :x x << ] :zero_ret
        [ :a :b a b + ] :one_ret
        [ :x x 1 - x 1 + ] :two_ret
        zero_ret one_ret two_ret
        """
        out = io.StringIO()
        ctx = StakContext(stdout=out)
        run_source(src, ctx=ctx)
        zero_q, one_q, two_q = ctx.stack
        assert isinstance(zero_q, StakQuotation)
        assert isinstance(one_q, StakQuotation)
        assert isinstance(two_q, StakQuotation)

        assert zero_q("hi-cb") is None
        assert out.getvalue() == "hi-cb\n"
        assert one_q(10, 25) == 35
        assert two_q(10) == (9, 11)

    def test_callback_with_sorted_reduce_and_mutable_closure(self) -> None:
        src = """
        "builtins" =% PY
        "functools" =% FT
        "re" =% RE

        ;; sorted(..., key=quotation)
        { { "bb" "aaa" "c" } } %{ "key" [ # ] } PY .sorted%>

        ;; functools.reduce(2-arg quotation, list)
        { [ + ] { 1 2 3 4 5 } } FT .reduce>>

        ;; Callback capturing mutable local counter and preserving outer stack
        999
        0 ::n
        { '[a-z]+' [ ., n 1 + .. :=n >s ] "a b c" } RE .sub>>
        n
        """
        assert eval_ffi(src)[0] == [["c", "bb", "aaa"], 15, 999, "1 2 3", 3]

    def test_callback_word_with_contract_and_early_return(self) -> None:
        src = """
        "builtins" =% PY

        [
          :x
          x 0 < [ 0 ^! ] ?.
          x 2 *
        ] ( x:int -- y:int ) =: ClampDouble

        { &ClampDouble { -5 3 4 } } PY .map>> >l
        """
        assert eval_ffi(src)[0] == [[0, 6, 8]]

        # Contract violation inside callback propagates cleanly
        bad_src = """
        "builtins" =% PY
        [ 1 + ] ( x:int -- y:int ) =: IncInt
        { &IncInt { "bad" } } PY .map>> >l
        """
        with pytest.raises(StackContractError):
            eval_ffi(bad_src, check_contracts=True)

        # Anonymous callback using ^! raises StakRuntimeError instead of leaking _StakReturn
        bad_ret = """
        "builtins" =% PY
        [
          { [ ^! ] { 1 } } PY .map>> >l
        ] =: Outer
        Outer
        """
        with pytest.raises(StakRuntimeError, match="outside a named word"):
            eval_ffi(bad_ret)

    def test_standalone_compiled_python_ffi_code(self) -> None:
        compiled = compile_source('"math" =% M  { 25 } M .sqrt>>', file="m.sk", standalone=True)
        ns: dict[str, object] = {}
        exec(compile(compiled.python_source, "m.py", "exec"), ns)
        ctx = StakContext()
        ns["_stak_module"](ctx)
        assert ctx.stack == [5.0]


class TestCookbookFFIPrograms:
    def test_cookbook_3_geometry(self) -> None:
        geom_src = _extract_cookbook_blocks()[2]
        stack, stdout, stderr = eval_ffi(geom_src, file="geometry.sk")
        assert stack == []
        assert stderr == ""
        assert stdout.splitlines() == [
            "p = ^Vec{x=3, y=4}, |p| = 5.0",
            "1",
            "2",
            "3",
        ]

    def test_cookbook_7_py_bridge(self) -> None:
        bridge_src = _extract_cookbook_blocks()[7]
        stack, stdout, stderr = eval_ffi(bridge_src, file="py_bridge.sk")
        assert stack == []
        assert stderr == ""
        lines = stdout.splitlines()
        assert len(lines) == 3
        assert lines[0].startswith("Timestamp: ")
        assert "T" in lines[0]
        assert lines[1] == "[('the', 3), ('fox', 2), ('quick', 1)]"
        assert lines[2] == "HELLO STAK 123 WORLD"
