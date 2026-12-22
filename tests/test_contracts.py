"""Tests for Stak v1.0 runtime stack-effect contracts (Milestone 4)."""

from __future__ import annotations

import io

import pytest

from stak.codegen import run_source
from stak.errors import StackContractError, StakValueError
from stak.runtime import StakContext


def eval_stack(
    source: str,
    *,
    file: str = "contracts.sk",
    check_contracts: bool = True,
) -> list[object]:
    out = io.StringIO()
    err = io.StringIO()
    ctx = StakContext(check_contracts=check_contracts, stdout=out, stderr=err)
    run_source(source, file=file, ctx=ctx)
    return ctx.stack


class TestStackDepthContracts:
    def test_untyped_depth_contract_passes_and_preserves_below_stack(self) -> None:
        src = """
        [ + 2 / ] ( a b -- avg ) =: Avg
        999 10 20 Avg
        """
        assert eval_stack(src) == [999, 15.0]

    def test_entry_underflow_raises_contract_error(self) -> None:
        src = """
        [ + ] ( a b -- sum ) =: Add
        10 Add
        """
        with pytest.raises(StackContractError) as exc_info:
            eval_stack(src, file="under.sk")
        diag = str(exc_info.value)
        assert "[StackContractError] under.sk:3:12" in diag
        assert "Add" in diag
        assert "expected at least 2 item(s)" in diag

    def test_exit_too_many_or_too_few_items_raises_contract_error(self) -> None:
        src_extra = """
        [ .. + 99 ] ( a -- res ) =: PushExtra
        5 PushExtra
        """
        with pytest.raises(StackContractError) as exc_info:
            eval_stack(src_extra, file="extra.sk")
        diag = str(exc_info.value)
        assert "PushExtra" in diag
        assert "expected stack depth 1 (delta +0), got depth 2 (delta +1)" in diag
        assert "at PushExtra (extra.sk:3:11)" in diag

        src_missing = """
        [ .,2 ] ( a b -- res ) =: DropBoth
        1 2 DropBoth
        """
        with pytest.raises(StackContractError, match=r"expected stack depth 1 \(delta -1\), got depth 0 \(delta -2\)"):
            eval_stack(src_missing)

    def test_zero_in_zero_out_contract(self) -> None:
        src = """
        [ 1 2 + ., ] ( -- ) =: Noop
        42 Noop
        """
        assert eval_stack(src) == [42]

    def test_anonymous_quotation_contract_checked_on_call(self) -> None:
        assert eval_stack("5 [ .. * ] ( n:int -- sq:int ) @") == [25]
        with pytest.raises(StackContractError, match="expected <int>, got <str>"):
            eval_stack('"hi" [ .. * ] ( n:int -- sq:int ) @')


class TestTypedContractSlots:
    def test_all_builtin_type_tags(self) -> None:
        src = """
        [ ] ( a:int -- a:int ) =: TInt
        [ ] ( a:float -- a:float ) =: TFloat
        [ ] ( a:num -- a:num ) =: TNum
        [ ] ( a:str -- a:str ) =: TStr
        [ ] ( a:bool -- a:bool ) =: TBool
        [ ] ( a:null -- a:null ) =: TNull
        [ ] ( a:list -- a:list ) =: TList
        [ ] ( a:map -- a:map ) =: TMap
        [ ] ( a:quot -- a:quot ) =: TQuot
        [ ] ( a:any -- a:any ) =: TAny
        [ @ ] ( x [fn] -- y ) =: Apply

        1 TInt
        1.5 TFloat
        2 TNum
        2.5 TNum
        "ok" TStr
        #1 TBool
        #_ TNull
        { 1 } TList
        %{ "k" 1 } TMap
        [ 1 ] TQuot .,
        #0 TAny
        5 [ 2 * ] Apply
        """
        assert eval_stack(src) == [1, 1.5, 2, 2.5, "ok", True, None, [1], {"k": 1}, False, 10]

    def test_strict_bool_rejected_by_int_and_num_contracts(self) -> None:
        with pytest.raises(StackContractError, match="expected <int>, got <bool>"):
            eval_stack("[ ] ( n:int -- n:int ) =: NeedInt  #1 NeedInt")
        with pytest.raises(StackContractError, match="expected <num>, got <bool>"):
            eval_stack("[ ] ( n:num -- n:num ) =: NeedNum  #0 NeedNum")
        with pytest.raises(StackContractError, match="expected <float>, got <int>"):
            eval_stack("[ ] ( x:float -- x:float ) =: NeedFloat  1 NeedFloat")

    def test_bracketed_quotation_slot_enforces_quot(self) -> None:
        src = """
        [ @ ] ( x [fn] -- y ) =: Apply
        10 42 Apply
        """
        with pytest.raises(StackContractError, match="input slot 'fn' expected <quot>, got <int>"):
            eval_stack(src)

    def test_exit_type_violation_raises_contract_error(self) -> None:
        src = """
        [ >s ] ( n:int -- doubled:int ) =: BadReturn
        7 BadReturn
        """
        with pytest.raises(StackContractError, match="output slot 'doubled' expected <int>, got <str>"):
            eval_stack(src)

    def test_record_typed_contract(self) -> None:
        src = """
        { "x" "y" } ^= Vec
        { "a" "b" } ^= Pair
        [ .. .x >< .y + ] ( v:Vec -- total:num ) =: Manhattan
        3 4 ^Vec Manhattan
        """
        assert eval_stack(src) == [7]

        src_wrong_rec = """
        { "x" "y" } ^= Vec
        { "x" "y" } ^= Other
        [ .x ] ( v:Vec -- x:num ) =: GetX
        1 2 ^Other GetX
        """
        with pytest.raises(StackContractError, match="expected <Vec>, got <rec:Other>"):
            eval_stack(src_wrong_rec)


class TestVariadicAndControlFlowContracts:
    def test_variadic_contract_checks_trailing_typed_slots(self) -> None:
        src = """
        [ @ ] ( *a [q] -- *b ) =: RunAny
        1 2 [ + ] RunAny
        10 20 30 [ + + ] RunAny
        """
        assert eval_stack(src) == [3, 60]

        with pytest.raises(StackContractError, match="input slot 'q' expected <quot>, got <int>"):
            eval_stack("[ @ ] ( *a [q] -- *b ) =: RunAny  1 2 RunAny")

    def test_variadic_input_with_fixed_typed_output(self) -> None:
        src = """
        [ .,2 42 ] ( *rest -- ans:int ) =: Collapse
        1 2 Collapse
        """
        assert eval_stack(src) == [42]

        with pytest.raises(StackContractError, match="output slot 'ans' expected <int>, got <str>"):
            eval_stack('[ "nope" ] ( *rest -- ans:int ) =: BadCollapse  BadCollapse')

    def test_early_return_still_runs_exit_contract_check(self) -> None:
        src_ok = """
        [
          :n
          n 0 < [ "neg" ^! ] ?.
          "non-neg"
        ] ( n:int -- label:str ) =: Sign
        -5 Sign  3 Sign
        """
        assert eval_stack(src_ok) == ["neg", "non-neg"]

        src_bad_type = """
        [
          :n
          n 0 < [ 999 ^! ] ?.
          "ok"
        ] ( n:int -- label:str ) =: BadEarly
        -1 BadEarly
        """
        with pytest.raises(StackContractError, match="output slot 'label' expected <str>, got <int>"):
            eval_stack(src_bad_type)

        src_bad_depth = """
        [
          :n
          n 0 < [ ^! ] ?.
          "ok"
        ] ( n:int -- label:str ) =: BadEarlyDepth
        -1 BadEarlyDepth
        """
        with pytest.raises(StackContractError, match="Contract exit violation"):
            eval_stack(src_bad_depth)

    def test_body_exception_is_not_masked_by_exit_contract(self) -> None:
        src = """
        [ 10 >< / ] ( d:int -- q:float ) =: Inv
        0 Inv
        """
        with pytest.raises(StakValueError, match="Division by zero"):
            eval_stack(src)

    def test_no_contracts_flag_disables_runtime_checks(self) -> None:
        src = """
        [ + ] ( a:int b:int -- sum:int ) =: Add
        "hello " "world" Add
        """
        with pytest.raises(StackContractError):
            eval_stack(src, check_contracts=True)
        assert eval_stack(src, check_contracts=False) == ["hello world"]

    def test_contract_error_caught_by_try_catch(self) -> None:
        src = """
        [ .. * ] ( n:int -- sq:int ) =: Square
        [ "oops" Square ] [ _err .kind ] !?
        """
        assert eval_stack(src) == ["StackContractError"]
