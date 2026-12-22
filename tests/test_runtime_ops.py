"""Comprehensive tests for Stak v1.0 core runtime and Python 3 codegen (Milestone 3)."""

from __future__ import annotations

import io
import os
import re
from pathlib import Path

import pytest

from stak.codegen import compile_source, run_source
from stak.errors import (
    StackContractError,
    StackUnderflowError,
    StakKeyError,
    StakMutabilityError,
    StakNameError,
    StakRuntimeError,
    StakTypeError,
    StakUserError,
    StakValueError,
)
from stak.runtime import StakContext, StakQuotation, stak_eq, stak_repr, stak_str


def eval_stack(
    source: str,
    *,
    file: str = "test.sk",
    args: list[str] | None = None,
    stdin_text: str = "",
) -> tuple[list[object], str, str]:
    """Run Stak source and return `(stack, stdout, stderr)`."""
    out = io.StringIO()
    err = io.StringIO()
    inp = io.StringIO(stdin_text)
    ctx = StakContext(args=args, stdout=out, stderr=err, stdin=inp)
    run_source(source, file=file, ctx=ctx)
    return ctx.stack, out.getvalue(), err.getvalue()


# ---------------------------------------------------------------------------
# 1. Literals, Sub-Stacks & String Interpolation
# ---------------------------------------------------------------------------


class TestLiteralsAndSubStacks:
    def test_empty_and_primitive_literals(self) -> None:
        assert eval_stack("")[0] == []
        stack, _, _ = eval_stack('42 -3.5 #1 #0 #_ \'raw\\n\' "hi\\n"')
        assert stack == [42, -3.5, True, False, None, r"raw\n", "hi\n"]

    def test_list_and_map_literals_use_isolated_substacks(self) -> None:
        stack, _, _ = eval_stack('99 { 1 2 + 10 2 * } %{ "a" 1 2 + "b" { 3 4 } }')
        assert stack == [99, [3, 20], {"a": 3, "b": [3, 4]}]

    def test_empty_list_and_map_create_fresh_instances(self) -> None:
        stack, _, _ = eval_stack("{ } { } %{ } %{ }")
        assert stack == [[], [], {}, {}]
        assert stack[0] is not stack[1]
        assert stack[2] is not stack[3]

    def test_map_literal_odd_count_and_unhashable_key(self) -> None:
        with pytest.raises(StakValueError, match="even number"):
            eval_stack('%{ "a" 1 "b" }')
        with pytest.raises(StakTypeError, match="not hashable"):
            eval_stack('%{ { 1 2 } "val" }')

    def test_string_interpolation_and_left_to_right_order(self) -> None:
        src = '''
        3 :a
        4 :b
        "sum={a b +}, bool={#1}, null={#_}, raw={a}"
        '''
        assert eval_stack(src)[0] == ["sum=7, bool=#1, null=#_, raw=3"]

        # Left-to-right side-effect order inside interpolation
        src_order = '0 ::n "{n 1 + .. :=n}-{n 1 + .. :=n}-{n 1 + .. :=n}"'
        assert eval_stack(src_order)[0] == ["1-2-3"]

    def test_string_interpolation_arity_errors(self) -> None:
        with pytest.raises(StackContractError, match="exactly 1 value"):
            eval_stack('"{1 2}"')
        with pytest.raises(StackContractError, match="exactly 1 value"):
            eval_stack('"{1 .,}"')

    def test_nested_string_interpolation(self) -> None:
        src = '2 :x "outer={\"inner={x 3 *}\"}"'
        assert eval_stack(src)[0] == ["outer=inner=6"]


# ---------------------------------------------------------------------------
# 2. Stack Manipulation Operators
# ---------------------------------------------------------------------------


class TestStackOps:
    def test_all_stack_ops(self) -> None:
        assert eval_stack("5 ..")[0] == [5, 5]
        assert eval_stack("1 2 ..2")[0] == [1, 2, 1, 2]
        assert eval_stack("1 2 .,")[0] == [1]
        assert eval_stack("1 2 3 .,2")[0] == [1]
        assert eval_stack("1 2 ><")[0] == [2, 1]
        assert eval_stack("1 2 .^")[0] == [1, 2, 1]
        assert eval_stack("1 2 3 ~>")[0] == [2, 3, 1]
        assert eval_stack("1 2 3 <~")[0] == [3, 1, 2]
        assert eval_stack("1 2 ,.")[0] == [2]
        assert eval_stack("1 2 <>")[0] == [2, 1, 2]
        assert eval_stack("#? 10 20 #?")[0] == [0, 10, 20, 3]

    def test_stack_underflow_preserves_snapshot(self) -> None:
        with pytest.raises(StackUnderflowError) as exc_info:
            eval_stack("10 20 ~>", file="uf.sk")
        text = str(exc_info.value)
        assert "[StackUnderflowError] uf.sk:1:7" in text
        assert "depth 2" in text
        assert "[0] int  : 10" in text
        assert "[1] int  : 20" in text


# ---------------------------------------------------------------------------
# 3. Polymorphic Arithmetic & Fold
# ---------------------------------------------------------------------------


class TestArithmeticAndPolymorphism:
    def test_add_polymorphic(self) -> None:
        assert eval_stack("10 5 + 1.5 2 +")[0] == [15, 3.5]
        assert eval_stack('"foo" "bar" +')[0] == ["foobar"]
        assert eval_stack("{ 1 2 } { 3 4 } +")[0] == [[1, 2, 3, 4]]
        assert eval_stack('%{ "a" 1 "b" 2 } %{ "b" 9 "c" 3 } +')[0] == [
            {"a": 1, "b": 9, "c": 3}
        ]
        # Non-mutating check
        assert eval_stack('{ 1 } :a a { 2 } + a')[0] == [[1, 2], [1]]

    def test_add_strict_type_errors(self) -> None:
        with pytest.raises(StakTypeError, match="Booleans are strict"):
            eval_stack("#1 1 +")
        with pytest.raises(StakTypeError, match="Use '>s'"):
            eval_stack('"5" 1 +')

    def test_sub_polymorphic(self) -> None:
        assert eval_stack("10 3 -")[0] == [7]
        assert eval_stack('"banana" "an" -')[0] == ["ba"]
        assert eval_stack("{ 1 2 3 2 #1 } { 2 1 } -")[0] == [[3, True]]
        assert eval_stack('%{ "a" 1 "b" 2 } :m m "a" - m')[0] == [
            {"b": 2},
            {"a": 1, "b": 2},
        ]

    def test_mul_polymorphic(self) -> None:
        assert eval_stack("3 4 * 2.5 2 *")[0] == [12, 5.0]
        assert eval_stack('"ab" 3 * "ab" -2 *')[0] == ["ababab", ""]
        assert eval_stack("{ 1 2 } 2 * { 1 } 0 *")[0] == [[1, 2, 1, 2], []]
        with pytest.raises(StakTypeError):
            eval_stack('"ab" #1 *')
        with pytest.raises(StakTypeError):
            eval_stack('"ab" 2.0 *')

    def test_div_polymorphic_and_fold(self) -> None:
        assert eval_stack("7 2 /")[0] == [3.5]
        assert eval_stack('"a,b,c" "," / "hi" "" /')[0] == [["a", "b", "c"], ["h", "i"]]
        assert eval_stack("{ 1 2 3 4 5 } 2 /")[0] == [[[1, 2], [3, 4], [5]]]
        # Fold with / and _i
        assert eval_stack("{ 10 20 30 } 0 [ + ] /")[0] == [60]
        assert eval_stack("{ 10 20 30 } 0 [ _i * + ] /")[0] == [0 * 10 + 1 * 20 + 2 * 30]
        assert eval_stack("{ } 42 [ + ] /")[0] == [42]

        with pytest.raises(StakValueError, match="Division by zero"):
            eval_stack("10 0 /")
        with pytest.raises(StakValueError, match="positive integer"):
            eval_stack("{ 1 2 } 0 /")

    def test_floordiv_and_fold1(self) -> None:
        assert eval_stack("7 2 // 7.0 2 //")[0] == [3, 3.0]
        assert eval_stack("{ 1 2 3 4 } [ * ] //")[0] == [24]
        assert eval_stack("{ 99 } [ + ] //")[0] == [99]
        with pytest.raises(StakValueError, match="Floor division by zero"):
            eval_stack("5 0 //")
        with pytest.raises(StakValueError, match="empty sequence"):
            eval_stack("{ } [ + ] //")

    def test_mod_pow_and_neg_rev(self) -> None:
        assert eval_stack("10 3 % 2 10 **")[0] == [1, 1024]
        assert eval_stack('5 ~- -3.5 ~- "stak" ~- { 1 2 3 } ~-')[0] == [
            -5,
            3.5,
            "kats",
            [3, 2, 1],
        ]
        with pytest.raises(StakValueError, match="Modulo by zero"):
            eval_stack("10 0 %")
        with pytest.raises(StakValueError, match="complex"):
            eval_stack("-1 0.5 **")
        with pytest.raises(StakValueError):
            eval_stack("0 -1 **")


# ---------------------------------------------------------------------------
# 4. Comparison, Logic & Membership
# ---------------------------------------------------------------------------


class TestComparisonLogicMembership:
    def test_strict_equality(self) -> None:
        assert eval_stack("#1 1 == #0 0 == 1 1.0 == #1 #1 ==")[0] == [
            False,
            False,
            True,
            True,
        ]
        assert eval_stack("{ #1 } { 1 } == { 1 } { 1.0 } ==")[0] == [False, True]
        assert eval_stack('%{ #1 "a" } %{ 1 "a" } ==')[0] == [False]
        assert eval_stack("#_ #0 == #_ #_ == #1 1 !=")[0] == [False, True, True]

    def test_ordering_comparisons(self) -> None:
        assert eval_stack('1 2 < 2 2 <= 3 2 > 2 2 >= "a" "b" <')[0] == [
            True,
            True,
            True,
            True,
            True,
        ]
        with pytest.raises(StakTypeError):
            eval_stack('#1 2 <')
        with pytest.raises(StakTypeError):
            eval_stack('"1" 2 <')

    def test_logic_and_short_circuit_quotations(self) -> None:
        assert eval_stack('#1 ! #0 ! 0 ! "" ! { } ! %{ } ! #_ ! 1 !')[0] == [
            False,
            True,
            True,
            True,
            True,
            True,
            True,
            False,
        ]
        assert eval_stack("#1 #0 && #1 5 && #0 #1 || #0 0 ||")[0] == [
            False,
            True,
            True,
            False,
        ]
        # Short-circuit && skips second quotation when first is falsy
        src_and = '0 ::ran [ #0 ] [ 1 :=ran #1 ] && ran'
        assert eval_stack(src_and)[0] == [False, 0]
        # Short-circuit || skips second quotation when first is truthy
        src_or = '0 ::ran [ #1 ] [ 1 :=ran #0 ] || ran'
        assert eval_stack(src_or)[0] == [True, 0]
        # Non-short-circuiting branch executes second quotation
        src_or2 = '0 ::ran [ #0 ] [ 1 :=ran #1 ] || ran'
        assert eval_stack(src_or2)[0] == [True, 1]

    def test_null_coalesce_and_membership(self) -> None:
        assert eval_stack('#_ 42 ?? #0 42 ?? 0 42 ?? "" 42 ??')[0] == [
            42,
            False,
            0,
            "",
        ]
        assert eval_stack('"ak" "stak" ~= 2 { 1 2 3 } ~= #1 { 1 } ~=')[0] == [
            True,
            True,
            False,
        ]
        assert eval_stack('"a" %{ "a" 1 } ~= #1 %{ 1 "x" } ~=')[0] == [True, False]


# ---------------------------------------------------------------------------
# 5. Lexical Scoping, Closures, Shadowing & Destructuring
# ---------------------------------------------------------------------------


class TestScopingAndClosures:
    def test_shadowing_preserves_prior_closure_capture(self) -> None:
        src = """
        10 :x
        [ x ] :get_first
        20 :x
        @get_first x
        """
        assert eval_stack(src)[0] == [10, 20]

    def test_mutable_closure_independent_instances(self) -> None:
        src = """
        [ 0 ::n [ n 1 + .. :=n ] ] ( -- tick:quot ) =: MakeCounter
        MakeCounter :c1
        MakeCounter :c2
        @c1 @c1 @c2 @c1
        """
        assert eval_stack(src)[0] == [1, 2, 1, 3]

    def test_discard_and_constants(self) -> None:
        src = """
        10 20 :_
        3.14 :PI
        [ PI 2 * ] =: Tau
        Tau
        """
        assert eval_stack(src)[0] == [10, pytest.approx(6.28)]

    def test_block_scoped_const_shadowing_and_user_implicit_vars(self) -> None:
        src = """
        10 :LIMIT
        [ 99 :LIMIT LIMIT ] :inner
        @inner LIMIT
        5 :_tmp 1 ::_cnt _cnt _tmp + :=_cnt _cnt
        """
        assert eval_stack(src)[0] == [99, 10, 6]

    def test_invoke_non_callable_raises_type_error(self) -> None:
        with pytest.raises(StakTypeError, match="Cannot invoke <int>"):
            eval_stack("42 :x @x")
        with pytest.raises(StakTypeError, match="expected a <quot>"):
            eval_stack("42 @")

    def test_mutability_and_undefined_errors(self) -> None:
        with pytest.raises(StakMutabilityError, match="immutable binding 'x'"):
            eval_stack("10 :x 20 :=x")
        with pytest.raises(StakNameError, match="Undefined local 'missing'"):
            eval_stack("missing")
        with pytest.raises(StakNameError, match="Undefined local 'ghost'"):
            eval_stack("1 :=ghost")
        with pytest.raises(StakNameError, match="Undefined word 'NoSuchWord'"):
            eval_stack("NoSuchWord")
        with pytest.raises(StakNameError, match="Undefined constant 'NOPE'"):
            eval_stack("NOPE")

    def test_list_and_map_destructuring(self) -> None:
        src = """
        { 10 20 30 } :{ a _ c }
        { 1 2 3 4 } :{ head *tail }
        %{ "host" "localhost" "port" 8080 } :%{ host port }
        a c head tail host port
        """
        assert eval_stack(src)[0] == [10, 30, 1, [2, 3, 4], "localhost", 8080]

    def test_destructuring_errors(self) -> None:
        with pytest.raises(StakValueError, match="exactly 2"):
            eval_stack("{ 1 2 3 } :{ a b }")
        with pytest.raises(StakValueError, match="at least 2"):
            eval_stack("{ 1 } :{ a b *rest }")
        with pytest.raises(StakKeyError, match="'missing'"):
            eval_stack('%{ "a" 1 } :%{ missing }')
        with pytest.raises(StakMutabilityError):
            eval_stack("{ 1 2 } :{ a b } 9 :=a")


# ---------------------------------------------------------------------------
# 6. Words, Recursion, Early Return & Combinators
# ---------------------------------------------------------------------------


class TestWordsAndCombinators:
    def test_mutual_recursion_and_local_words(self) -> None:
        src = """
        [ .. 0 == [ ., #1 ] [ 1 - IsOdd ] ?: ] =: IsEven
        [ .. 0 == [ ., #0 ] [ 1 - IsEven ] ?: ] =: IsOdd
        [
          [ 2 * ] =: LocalDouble
          LocalDouble 1 +
        ] =: DoublePlusOne
        6 IsEven 7 IsEven 5 DoublePlusOne
        """
        assert eval_stack(src)[0] == [True, False, 11]

    def test_anonymous_recursion_with_self(self) -> None:
        # Exact example from docs/02-semantics-and-types.md §2.4
        src = """
        [ .. 1 <= [ ., 1 ] [ .. 1 - @_self * ] ?: ] :fact
        0 @fact 1 @fact 5 @fact 6 @fact
        """
        assert eval_stack(src)[0] == [1, 1, 120, 720]

    def test_named_word_self_and_quote_refs(self) -> None:
        src = """
        [ .. 1 <= [ ., 1 ] [ .. 1 - @_self * ] ?: ] =: Fact
        { 1 2 3 4 5 } &Fact ~:
        """
        assert eval_stack(src)[0] == [[1, 2, 6, 24, 120]]

    def test_early_return_inside_conditionals_and_loops(self) -> None:
        src = """
        [
          :xs
          xs [
            :item
            item 0 < [ item ^! ] ?.
          ] !:
          #_
        ] =: FirstNeg
        { 3 5 -7 -2 } FirstNeg
        { 1 2 3 } FirstNeg
        """
        assert eval_stack(src)[0] == [-7, None]

    def test_early_return_outside_word_raises_runtime_error(self) -> None:
        with pytest.raises(StakRuntimeError, match="outside a named word"):
            eval_stack("1 ^!")

    def test_throw_user_error(self) -> None:
        with pytest.raises(StakUserError, match="boom!"):
            eval_stack('"boom!" !!')

    def test_control_flow_and_stack_combinators(self) -> None:
        assert eval_stack("#1 [ 10 ] [ 20 ] ?: #0 [ 10 ] [ 20 ] ?:")[0] == [10, 20]
        assert eval_stack("1 #1 [ 10 + ] ?. #0 [ 100 + ] ?.")[0] == [11]
        assert eval_stack("1 #0 [ 10 + ] ?! #1 [ 100 + ] ?!")[0] == [11]
        # while (@:)
        assert eval_stack("0 ::s 1 ::k [ k 5 <= ] [ s k + :=s k 1 + :=k ] @: s")[0] == [15]
        # repeat (#:) with _i
        assert eval_stack("0 ::s 4 [ s _i + :=s ] #: s")[0] == [6]
        # dip (|>), keep (<|), bi (|:)
        assert eval_stack("10 20 [ 1 + ] |>")[0] == [11, 20]
        assert eval_stack("5 [ 2 * ] <|")[0] == [10, 5]
        assert eval_stack("5 [ 1 + ] [ 2 * ] |:")[0] == [6, 10]

    def test_map_filter_each_and_substack_contracts(self) -> None:
        assert eval_stack("{ 10 20 30 } [ _i + ] ~:")[0] == [[10, 21, 32]]
        assert eval_stack('"abc" [ ~^ ] ~:')[0] == [["A", "B", "C"]]
        assert eval_stack("{ 1 2 3 4 5 6 } [ 2 % 0 == ] ?~")[0] == [[2, 4, 6]]
        assert eval_stack("0 ::s { 2 4 6 } [ s + _i + :=s ] !: s")[0] == [15]

        with pytest.raises(StackContractError, match="Map '~:'"):
            eval_stack("{ 1 2 } [ .. ] ~:")
        with pytest.raises(StackContractError, match="Filter '\\?~'"):
            eval_stack("{ 1 2 } [ ., ] ?~")
        with pytest.raises(StakNameError, match="'_i'"):
            eval_stack("_i")


# ---------------------------------------------------------------------------
# 7. Collections, Strings, Ranges, Attributes & Conversions
# ---------------------------------------------------------------------------


class TestCollectionsConversionsAndIO:
    def test_collection_and_string_ops(self) -> None:
        assert eval_stack('"abc" # { 1 2 } # %{ "k" 1 } #')[0] == [3, 2, 1]
        assert eval_stack('{ 10 20 30 } -1 $ "stak" 1 $ %{ "x" 7 } "x" $')[0] == [
            30,
            "t",
            7,
        ]
        assert eval_stack('{ 0 1 2 3 4 } 1 4 $: { 0 1 2 3 } 2 #_ $: "abcdef" #_ 3 $:')[0] == [
            [1, 2, 3],
            [2, 3],
            "abc",
        ]
        assert eval_stack("1 5 ..> 1 5 ..=")[0] == [[1, 2, 3, 4], [1, 2, 3, 4, 5]]
        assert eval_stack("{ 1 2 } 3 <+ 0 { 1 2 } +>")[0] == [[1, 2, 3], [0, 1, 2]]
        assert eval_stack("{ 3 1 2 } ^< { 3 1 2 } ^>")[0] == [[1, 2, 3], [3, 2, 1]]
        assert eval_stack(
            '{ %{ "k" 2 } %{ "k" 1 } %{ "k" 3 } } [ .k ] ^<'
        )[0] == [[{"k": 1}, {"k": 2}, {"k": 3}]]
        assert eval_stack('%{ "a" 1 "b" 2 } :m m %- m %+ m %:')[0] == [
            ["a", "b"],
            [1, 2],
            [["a", 1], ["b", 2]],
        ]
        assert eval_stack('{ 1 #1 "x" } "-" ++')[0] == ["1-#1-x"]
        assert eval_stack('"  Hi  " ~| "ab" ~^ "AB" ~_ "foo bar foo" "foo" "baz" ~/')[0] == [
            "Hi",
            "AB",
            "ab",
            "baz bar baz",
        ]

    def test_map_attr_sigils(self) -> None:
        src = """
        %{ "x" 1 "y" 2 } :m
        m .x
        m 10 .=x :m2
        m .x m2 .x
        m 99 .!y
        m .y
        """
        assert eval_stack(src)[0] == [1, 1, 10, 99]

    def test_index_sort_and_cyclic_stringify_edge_cases(self) -> None:
        with pytest.raises(StakKeyError, match="out of range"):
            eval_stack("{ 1 2 } 5 $")
        with pytest.raises(StakKeyError, match="not found"):
            eval_stack('%{ 1 "one" } #1 $')
        with pytest.raises(StakTypeError, match="mix <bool>"):
            eval_stack("{ 1 #1 } ^<")
        with pytest.raises(StakTypeError, match="could not compare"):
            eval_stack('{ 1 "a" } ^<')

        # Cyclic map stringification terminates safely without RecursionError
        stack, _, _ = eval_stack('%{ } :m m m .!self m >s')
        assert stack == ["{'self': {...}}"]

        # Python object type tag
        ctx = StakContext()
        ctx.push(object())
        run_source("??t", ctx=ctx)
        assert ctx.stack == ["py"]

    def test_conversions_and_typeof(self) -> None:
        src = """
        "42" >i  3.9 >i  #1 >i  #0 >i
        "2.5" >f  7 >f
        #1 >s  #0 >s  #_ >s  123 >s
        0 >b  "" >b  { 1 } >b
        "ab" >l  { { "k" 1 } } >m
        """
        assert eval_stack(src)[0] == [
            42,
            3,
            1,
            0,
            2.5,
            7.0,
            "#1",
            "#0",
            "#_",
            "123",
            False,
            False,
            True,
            ["a", "b"],
            {"k": 1},
        ]

        tags_src = '1 ??t 1.5 ??t "a" ??t #1 ??t #_ ??t { } ??t %{ } ??t [ ] ??t'
        assert eval_stack(tags_src)[0] == [
            "int",
            "float",
            "str",
            "bool",
            "null",
            "list",
            "map",
            "quot",
        ]

        with pytest.raises(StakTypeError):
            eval_stack("#1 >f")
        with pytest.raises(StakValueError):
            eval_stack('"not_a_num" >i')

    def test_console_io_and_system_implicits(self) -> None:
        stack, stdout, stderr = eval_stack(
            '"hello" << "no-nl" <. "err!" <! ?> "name? " ?>p ?>',
            stdin_text="first line\nAlice\n",
        )
        assert stack == ["first line", "Alice", None]
        assert stdout == "hello\nno-nlname? "
        assert stderr == "err!\n"

        stack2, _, _ = eval_stack("_args _cwd _env", args=["a.sk", "--fast"])
        assert stack2[0] == ["a.sk", "--fast"]
        assert stack2[1] == os.getcwd()
        assert isinstance(stack2[2], dict)


# ---------------------------------------------------------------------------
# 8. Diagnostics, Tracebacks & Codegen Standalone Output
# ---------------------------------------------------------------------------


class TestDiagnosticsAndCodegen:
    def test_error_includes_source_caret_stack_and_call_trace(self) -> None:
        src = '[\n  "x" 1 +\n] =: BadAdd\n[\n  BadAdd\n] =: Outer\nOuter\n'
        with pytest.raises(StakTypeError) as exc_info:
            eval_stack(src, file="demo.sk")
        diag = str(exc_info.value)
        assert "[StakTypeError] demo.sk:2:9" in diag
        assert '2 |   "x" 1 +' in diag
        assert "at BadAdd (demo.sk:5:3)" in diag
        assert "at Outer (demo.sk:7:1)" in diag

    def test_standalone_codegen_is_valid_python(self) -> None:
        compiled = compile_source('1 2 + <<', file="add.sk", standalone=True)
        assert 'if __name__ == "__main__":' in compiled.python_source
        compile(compiled.python_source, "add.py", "exec")


# ---------------------------------------------------------------------------
# 9. End-to-End Programs (FizzBuzz, Factorial, Data Pipeline)
# ---------------------------------------------------------------------------


def _extract_cookbook_blocks() -> list[str]:
    doc_path = Path(__file__).resolve().parent.parent / "docs" / "05-examples-and-cookbook.md"
    text = doc_path.read_text(encoding="utf-8")
    return re.findall(r"```stak\n(.*?)```", text, flags=re.DOTALL)


class TestEndToEndPrograms:
    def test_cookbook_fizzbuzz(self) -> None:
        fizzbuzz_src = _extract_cookbook_blocks()[0]
        stack, stdout, stderr = eval_stack(fizzbuzz_src, file="fizzbuzz.sk")
        assert stack == []
        assert stderr == ""
        expected = [
            "FizzBuzz" if n % 15 == 0 else "Fizz" if n % 3 == 0 else "Buzz" if n % 5 == 0 else str(n)
            for n in range(1, 31)
        ]
        assert stdout.splitlines() == expected

    def test_factorial_all_styles(self) -> None:
        src = """
        ;; 1. Named recursive word
        [ :n n 1 <= [ 1 ] [ n n 1 - FactRec * ] ?: ] ( n:int -- f:int ) =: FactRec

        ;; 2. Anonymous recursion via _self
        [ .. 1 <= [ ., 1 ] [ .. 1 - @_self * ] ?: ] :fact_anon

        ;; 3. Iterative while loop
        [ :n 1 ::acc 1 ::k [ k n <= ] [ acc k * :=acc k 1 + :=k ] @: acc ] =: FactIter

        ;; 4. Functional range + fold
        [ 1 >< ..= 1 [ * ] / ] =: FactFold

        7 FactRec
        7 @fact_anon
        7 FactIter
        7 FactFold
        """
        assert eval_stack(src, file="factorial.sk")[0] == [5040, 5040, 5040, 5040]

    def test_cookbook_data_pipeline(self) -> None:
        pipeline_src = _extract_cookbook_blocks()[1]
        stack, stdout, stderr = eval_stack(pipeline_src, file="pipeline.sk")
        assert stack == []
        assert stderr == ""
        lines = stdout.splitlines()
        assert lines == [
            "Adults: Grace (42), Ada (36), Alan (29)",
            f"Average age: {(42 + 36 + 29) / 3}",
        ]
