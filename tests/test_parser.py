"""Comprehensive unit tests for the Stak v1.0 AST and recursive-descent parser."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from stak.ast_nodes import (
    AttrOp,
    Bind,
    Contract,
    DestructList,
    DestructMap,
    ImportPy,
    ImportStak,
    InterpString,
    InvokeRef,
    ListLit,
    Literal,
    MapLit,
    MethodCall,
    Op,
    Program,
    QualOp,
    Quotation,
    QuoteRef,
    RecordDef,
    RecordOp,
    Slot,
    VALID_BUILTIN_TYPE_TAGS,
    VarRef,
    WordCall,
    WordDef,
    format_ast,
)
from stak.errors import ParseError, Span
from stak.lexer import tokenize
from stak.parser import parse, parse_tokens


# ---------------------------------------------------------------------------
# 1. Primitives, Identifiers, Sigils & Spans
# ---------------------------------------------------------------------------


class TestPrimitivesAndExpressions:
    def test_empty_program(self) -> None:
        prog = parse(";; just a comment\n")
        assert isinstance(prog, Program)
        assert prog.items == ()
        assert prog.span.line == 1
        assert prog.span.col == 1

    def test_parse_tokens_without_explicit_eof(self) -> None:
        toks = [t for t in tokenize("1 2 +") if t.lexeme]
        prog = parse_tokens(toks, file="raw.sk")
        assert len(prog.items) == 3
        assert isinstance(prog.items[0], Literal) and prog.items[0].value == 1
        assert isinstance(prog.items[1], Literal) and prog.items[1].value == 2
        assert isinstance(prog.items[2], Op) and prog.items[2].symbol == "+"

    def test_literals_and_plain_strings(self) -> None:
        prog = parse('42 -3.5 #1 #0 #_ \'raw\\d+\' "plain\\nstr"')
        vals = [n.value for n in prog.items]
        assert all(isinstance(n, Literal) for n in prog.items)
        assert vals == [42, -3.5, True, False, None, r"raw\d+", "plain\nstr"]
        # Verify exact spans
        assert prog.items[0].span == Span("<stdin>", 1, 1, 1, 3)
        assert prog.items[1].span == Span("<stdin>", 1, 4, 1, 8)
        assert prog.items[2].span == Span("<stdin>", 1, 9, 1, 11)

    def test_identifiers_and_bindings(self) -> None:
        prog = parse("x PI _i Foo :a :_ ::cnt :=cnt :MAX")
        assert len(prog.items) == 9
        assert isinstance(prog.items[0], VarRef) and (prog.items[0].name, prog.items[0].kind) == ("x", "local")
        assert isinstance(prog.items[1], VarRef) and (prog.items[1].name, prog.items[1].kind) == ("PI", "const")
        assert isinstance(prog.items[2], VarRef) and (prog.items[2].name, prog.items[2].kind) == ("_i", "implicit")
        assert isinstance(prog.items[3], WordCall) and prog.items[3].name == "Foo"
        assert isinstance(prog.items[4], Bind) and (prog.items[4].name, prog.items[4].mode) == ("a", "immut")
        assert isinstance(prog.items[5], Bind) and (prog.items[5].name, prog.items[5].mode) == ("_", "immut")
        assert isinstance(prog.items[6], Bind) and (prog.items[6].name, prog.items[6].mode) == ("cnt", "mut")
        assert isinstance(prog.items[7], Bind) and (prog.items[7].name, prog.items[7].mode) == ("cnt", "assign")
        assert isinstance(prog.items[8], Bind) and (prog.items[8].name, prog.items[8].mode) == ("MAX", "const")

    def test_refs_invokes_attrs_methods_records_and_qualified(self) -> None:
        src = (
            "&Double &fn &_self @fn @_self @Double "
            ".x .=x .!y .now> .dumps>> .dumps%> "
            "^Vec ?Vec "
            "MOD.Run MOD.PI MOD.&Run MOD.^Vec MOD.?Vec"
        )
        prog = parse(src)
        items = prog.items
        assert len(items) == 19

        assert isinstance(items[0], QuoteRef) and (items[0].name, items[0].kind) == ("Double", "word")
        assert isinstance(items[1], QuoteRef) and (items[1].name, items[1].kind) == ("fn", "local")
        assert isinstance(items[2], QuoteRef) and (items[2].name, items[2].kind) == ("_self", "implicit")
        assert isinstance(items[3], InvokeRef) and (items[3].name, items[3].kind) == ("fn", "local")
        assert isinstance(items[4], InvokeRef) and (items[4].name, items[4].kind) == ("_self", "implicit")
        assert isinstance(items[5], InvokeRef) and (items[5].name, items[5].kind) == ("Double", "word")

        assert isinstance(items[6], AttrOp) and (items[6].name, items[6].mode) == ("x", "get")
        assert isinstance(items[7], AttrOp) and (items[7].name, items[7].mode) == ("x", "set")
        assert isinstance(items[8], AttrOp) and (items[8].name, items[8].mode) == ("y", "mut")
        assert isinstance(items[9], MethodCall) and (items[9].name, items[9].arity) == ("now", "0")
        assert isinstance(items[10], MethodCall) and (items[10].name, items[10].arity) == ("dumps", "n")
        assert isinstance(items[11], MethodCall) and (items[11].name, items[11].arity) == ("dumps", "kw")

        assert isinstance(items[12], RecordOp) and (items[12].name, items[12].mode) == ("Vec", "new")
        assert isinstance(items[13], RecordOp) and (items[13].name, items[13].mode) == ("Vec", "is")

        assert isinstance(items[14], QualOp) and (items[14].mod, items[14].member, items[14].mode) == ("MOD", "Run", "word")
        assert isinstance(items[15], QualOp) and (items[15].mod, items[15].member, items[15].mode) == ("MOD", "PI", "const")
        assert isinstance(items[16], QualOp) and (items[16].mod, items[16].member, items[16].mode) == ("MOD", "Run", "ref")
        assert isinstance(items[17], QualOp) and (items[17].mod, items[17].member, items[17].mode) == ("MOD", "Vec", "rec_new")
        assert isinstance(items[18], QualOp) and (items[18].mod, items[18].member, items[18].mode) == ("MOD", "Vec", "rec_is")


# ---------------------------------------------------------------------------
# 2. Compound Literals & Interpolated Strings
# ---------------------------------------------------------------------------


class TestCompoundLiteralsAndStrings:
    def test_nested_list_and_map_literals(self) -> None:
        prog = parse('{ 1 { 2 3 + } %{ "k" { } "m" %{ } } }')
        assert len(prog.items) == 1
        outer = prog.items[0]
        assert isinstance(outer, ListLit)
        assert len(outer.items) == 3
        assert isinstance(outer.items[0], Literal) and outer.items[0].value == 1

        inner_list = outer.items[1]
        assert isinstance(inner_list, ListLit)
        assert len(inner_list.items) == 3
        assert isinstance(inner_list.items[2], Op) and inner_list.items[2].symbol == "+"

        inner_map = outer.items[2]
        assert isinstance(inner_map, MapLit)
        assert len(inner_map.items) == 4
        assert isinstance(inner_map.items[0], Literal) and inner_map.items[0].value == "k"
        assert isinstance(inner_map.items[1], ListLit) and inner_map.items[1].items == ()
        assert isinstance(inner_map.items[3], MapLit) and inner_map.items[3].items == ()

    def test_interpolated_string_nested_expressions(self) -> None:
        prog = parse('"Sum: {a b +}, nested: { "hi {name}" ~^ }"')
        assert len(prog.items) == 1
        node = prog.items[0]
        assert isinstance(node, InterpString)
        assert len(node.parts) == 4
        assert node.parts[0] == "Sum: "
        expr1 = node.parts[1]
        assert isinstance(expr1, tuple)
        assert [type(n) for n in expr1] == [VarRef, VarRef, Op]

        assert node.parts[2] == ", nested: "
        expr2 = node.parts[3]
        assert isinstance(expr2, tuple)
        assert len(expr2) == 2
        inner_interp = expr2[0]
        assert isinstance(inner_interp, InterpString)
        assert inner_interp.parts[0] == "hi "
        assert isinstance(inner_interp.parts[1], tuple)
        assert isinstance(inner_interp.parts[1][0], VarRef) and inner_interp.parts[1][0].name == "name"
        assert isinstance(expr2[1], Op) and expr2[1].symbol == "~^"

    def test_interpolation_with_nested_word_def_inside_quotation(self) -> None:
        prog = parse('"{ [ [ 1 + ] =: Inc 41 Inc ] @ }"')
        node = prog.items[0]
        assert isinstance(node, InterpString)
        expr_nodes = node.parts[0]
        assert isinstance(expr_nodes, tuple)
        assert isinstance(expr_nodes[0], Quotation)
        assert isinstance(expr_nodes[0].body[0], WordDef)
        assert expr_nodes[0].body[0].name == "Inc"

    def test_parse_error_inside_string_interpolation_preserves_location(self) -> None:
        src = '1 2 +\n"bad: { [ 1 2 }"'
        with pytest.raises(ParseError) as exc_info:
            parse(src, file="interp.sk")
        err = exc_info.value
        assert err.file == "interp.sk"
        assert err.line == 2
        assert "Unterminated quotation" in err.msg


# ---------------------------------------------------------------------------
# 3. Quotations & Stack-Effect Contracts
# ---------------------------------------------------------------------------


class TestQuotationsAndContracts:
    def test_nested_quotations_without_and_with_contracts(self) -> None:
        src = "[ [ .. * ] ( n:int -- sq:int ) @ ] ( x:int -- res:int )"
        prog = parse(src)
        assert len(prog.items) == 1
        q = prog.items[0]
        assert isinstance(q, Quotation)
        assert q.contract is not None
        assert [(s.name, s.type_tag, s.variadic, s.bracketed) for s in q.contract.inputs] == [
            ("x", "int", False, False)
        ]
        assert [(s.name, s.type_tag, s.variadic, s.bracketed) for s in q.contract.outputs] == [
            ("res", "int", False, False)
        ]

        inner = q.body[0]
        assert isinstance(inner, Quotation)
        assert inner.contract is not None
        assert inner.contract.inputs[0].name == "n"
        assert inner.contract.outputs[0].name == "sq"

    def test_contract_all_slot_forms_and_builtin_type_tags(self) -> None:
        tags_str = " ".join(f"v{i}:{t}" for i, t in enumerate(sorted(VALID_BUILTIN_TYPE_TAGS)))
        src = f"[ ] ( *a _i [fn] [cb]:quot r:Vec {tags_str} -- *b [_]:quot )"
        prog = parse(src)
        q = prog.items[0]
        assert isinstance(q, Quotation)
        assert q.contract is not None
        ins = q.contract.inputs
        outs = q.contract.outputs

        assert (ins[0].name, ins[0].type_tag, ins[0].variadic, ins[0].bracketed) == ("a", None, True, False)
        assert (ins[1].name, ins[1].type_tag, ins[1].variadic, ins[1].bracketed) == ("_i", None, False, False)
        assert (ins[2].name, ins[2].type_tag, ins[2].variadic, ins[2].bracketed) == ("fn", "quot", False, True)
        assert (ins[3].name, ins[3].type_tag, ins[3].variadic, ins[3].bracketed) == ("cb", "quot", False, True)
        assert (ins[4].name, ins[4].type_tag, ins[4].variadic, ins[4].bracketed) == ("r", "Vec", False, False)
        assert len(ins) == 5 + len(VALID_BUILTIN_TYPE_TAGS)

        assert (outs[0].name, outs[0].type_tag, outs[0].variadic, outs[0].bracketed) == ("b", None, True, False)
        assert (outs[1].name, outs[1].type_tag, outs[1].variadic, outs[1].bracketed) == ("_", "quot", False, True)

    def test_empty_contract(self) -> None:
        prog = parse("[ ] ( -- )")
        q = prog.items[0]
        assert isinstance(q, Quotation)
        assert q.contract == Contract((), (), q.contract.span)

    def test_checked_quotation_inside_list_literal(self) -> None:
        prog = parse("{ [ 1 + ] ( n:int -- m:int ) }")
        lst = prog.items[0]
        assert isinstance(lst, ListLit)
        assert isinstance(lst.items[0], Quotation)
        assert lst.items[0].contract is not None

    @pytest.mark.parametrize(
        "bad,fragment",
        [
            ("( a -- b )", "Unexpected '('"),
            ("[ 1 ] ( a -- b ) ( c -- d )", "Unexpected '('"),
            ("[ 1 ] ( a b )", "Missing '--'"),
            ("[ 1 ] ( a -- b -- c )", "Duplicate '--'"),
            ("[ 1 ] ( a -- b", "Unterminated stack-effect contract"),
            ("[ 1 ] ( a", "Unterminated stack-effect contract"),
            ("[ 1 ] ( a:bogus -- )", "Unknown built-in type tag"),
            ("[ 1 ] ( a:INT -- )", "Expected type tag"),
            ("[ 1 ] ( a: -- )", "Expected type tag"),
            ("[ 1 ] ( [fn]:int -- )", "cannot have non-quot type tag"),
            ("[ 1 ] ( [Word] -- )", "Expected local slot name"),
            ("[ 1 ] ( [fn -- )", "Expected ']'"),
            ("[ 1 ] ( 42 -- )", "Expected slot name"),
            ("[ 1 ] ( * -- )", "Expected slot name"),
        ],
    )
    def test_invalid_contracts(self, bad: str, fragment: str) -> None:
        with pytest.raises(ParseError) as exc_info:
            parse(bad)
        assert fragment in exc_info.value.msg


# ---------------------------------------------------------------------------
# 4. Destructuring Forms
# ---------------------------------------------------------------------------


class TestDestructuring:
    def test_list_destructuring_variants(self) -> None:
        prog = parse(":{ } :{ a b _ } :{ head *tail } :{ *all } :{ first *_ }")
        assert len(prog.items) == 5
        assert isinstance(prog.items[0], DestructList) and (prog.items[0].targets, prog.items[0].rest) == ((), None)
        assert isinstance(prog.items[1], DestructList) and (prog.items[1].targets, prog.items[1].rest) == (("a", "b", "_"), None)
        assert isinstance(prog.items[2], DestructList) and (prog.items[2].targets, prog.items[2].rest) == (("head",), "tail")
        assert isinstance(prog.items[3], DestructList) and (prog.items[3].targets, prog.items[3].rest) == ((), "all")
        assert isinstance(prog.items[4], DestructList) and (prog.items[4].targets, prog.items[4].rest) == (("first",), "_")

    def test_map_destructuring_variants(self) -> None:
        prog = parse(":%{ } :%{ host port }")
        assert len(prog.items) == 2
        assert isinstance(prog.items[0], DestructMap) and prog.items[0].keys == ()
        assert isinstance(prog.items[1], DestructMap) and prog.items[1].keys == ("host", "port")

    @pytest.mark.parametrize(
        "bad,fragment",
        [
            (":{ a b", "Unterminated list destructuring"),
            (":{ *a b }", "after rest target"),
            (":{ *a *b }", "after rest target"),
            (":{ * }", "Expected local variable name after '*'"),
            (":{ *Word }", "Expected local variable name after '*'"),
            (":{ Word }", "Invalid target"),
            (":{ 123 }", "Invalid target"),
            (":%{ host", "Unterminated map destructuring"),
            (":%{ Host }", "Invalid target"),
            (":%{ _x }", "Invalid target"),
            (":%{ *rest }", "Invalid target"),
            (':%{ "host" }', "Invalid target"),
        ],
    )
    def test_invalid_destructuring(self, bad: str, fragment: str) -> None:
        with pytest.raises(ParseError) as exc_info:
            parse(bad)
        assert fragment in exc_info.value.msg


# ---------------------------------------------------------------------------
# 5. Postfix Definitions & Imports (=:, ^=, =>, =%)
# ---------------------------------------------------------------------------


class TestPostfixDefsAndImports:
    def test_word_def_with_and_without_contract_and_nested(self) -> None:
        src = """
        [ 2 * ] =: Double
        [
          [ 1 + ] ( x -- y ) =: Helper
          Helper Double
        ] ( n:int -- out:int ) =: BumpAndDouble
        """
        prog = parse(src)
        assert len(prog.items) == 2

        w1 = prog.items[0]
        assert isinstance(w1, WordDef)
        assert w1.name == "Double"
        assert w1.contract is None
        assert len(w1.body) == 2

        w2 = prog.items[1]
        assert isinstance(w2, WordDef)
        assert w2.name == "BumpAndDouble"
        assert w2.contract is not None
        assert len(w2.body) == 3
        nested = w2.body[0]
        assert isinstance(nested, WordDef)
        assert nested.name == "Helper"
        assert nested.contract is not None

    def test_record_def_double_raw_and_empty(self) -> None:
        prog = parse('{ "x" "y" } ^= Vec { \'a\' \'b_2\' } ^= Pair { } ^= Unit')
        assert len(prog.items) == 3
        r0, r1, r2 = prog.items
        assert isinstance(r0, RecordDef) and r0.name == "Vec" and r0.fields == ("x", "y")
        assert isinstance(r1, RecordDef) and r1.name == "Pair" and r1.fields == ("a", "b_2")
        assert isinstance(r2, RecordDef) and r2.name == "Unit" and r2.fields == ()

    def test_stak_and_python_imports(self) -> None:
        prog = parse('"./utils.sk" => UTILS \'urllib.request\' =% URLLIB')
        assert len(prog.items) == 2
        i0, i1 = prog.items
        assert isinstance(i0, ImportStak) and (i0.path, i0.alias) == ("./utils.sk", "UTILS")
        assert isinstance(i1, ImportPy) and (i1.module, i1.alias) == ("urllib.request", "URLLIB")

    def test_scoped_record_and_imports_inside_quotation(self) -> None:
        prog = parse('[ { "v" } ^= Box "math" =% MATH "./u.sk" => U ]')
        q = prog.items[0]
        assert isinstance(q, Quotation)
        assert [type(n) for n in q.body] == [RecordDef, ImportPy, ImportStak]

    @pytest.mark.parametrize(
        "bad,fragment",
        [
            ("=: Foo", "Unexpected '=:'"),
            ("42 =: Foo", "must immediately follow a quotation"),
            ("[ 1 ] =: foo", "Expected PascalCase word name"),
            ("[ 1 ] =: CONST", "Expected PascalCase word name"),
            ("[ 1 ] =:", "Expected PascalCase word name"),
            ("{ [ 1 ] =: Foo }", "Unexpected '=:'"),
            ("^= Vec", "Unexpected '^='"),
            ("42 ^= Vec", "must immediately follow a field-name list"),
            ('{ "x" } ^= vec', "Expected PascalCase record name"),
            ('{ "x" } ^= VEC', "Expected PascalCase record name"),
            ('{ "x" } ^=', "Expected PascalCase record name"),
            ('{ 42 } ^= Bad', "field names must be plain string literals"),
            ('{ "x" "{y}" } ^= Bad', "field names must be plain string literals"),
            ('{ "not-valid" } ^= Bad', "Invalid field name"),
            ('{ "123" } ^= Bad', "Invalid field name"),
            ('{ "x" "x" } ^= Dup', "Duplicate field name"),
            ("=> MOD", "Unexpected '=>'"),
            ("42 => MOD", "requires a plain (non-interpolated) string path"),
            ('"./{x}.sk" => MOD', "requires a plain (non-interpolated) string path"),
            ('"" => MOD', "path cannot be empty"),
            ('"./u.sk" => Mod', "Expected ALL_CAPS module alias"),
            ('"./u.sk" => mod', "Expected ALL_CAPS module alias"),
            ('"./u.sk" =>', "Expected ALL_CAPS module alias"),
            ("=% PY", "Unexpected '=%'"),
            ("42 =% PY", "requires a plain (non-interpolated) string module name"),
            ('"{m}" =% PY', "requires a plain (non-interpolated) string module name"),
            ('"" =% PY', "name cannot be empty"),
            ('"math" =% Math', "Expected ALL_CAPS module alias"),
            ('"math" =%', "Expected ALL_CAPS module alias"),
            ('{ "./u.sk" => U }', "Unexpected '=>'"),
            ('%{ "k" "math" =% M }', "Unexpected '=%'"),
        ],
    )
    def test_invalid_defs_and_imports(self, bad: str, fragment: str) -> None:
        with pytest.raises(ParseError) as exc_info:
            parse(bad)
        assert fragment in exc_info.value.msg


# ---------------------------------------------------------------------------
# 6. Unmatched Delimiters & AST Pretty-Printer
# ---------------------------------------------------------------------------


class TestDelimiterErrorsAndFormatAst:
    @pytest.mark.parametrize(
        "bad,fragment",
        [
            ("[ 1 2", "Unterminated quotation"),
            ("{ 1 2", "Unterminated list literal"),
            ('%{ "a" 1', "Unterminated map literal"),
            ("]", "Unexpected ']'"),
            ("}", "Unexpected '}'"),
            (")", "Unexpected ')'"),
            ("[ 1 }", "Unexpected '}'"),
            ("{ 1 ]", "Unexpected ']'"),
        ],
    )
    def test_unmatched_delimiters(self, bad: str, fragment: str) -> None:
        with pytest.raises(ParseError) as exc_info:
            parse(bad)
        assert fragment in exc_info.value.msg

    def test_format_ast_covers_all_node_types(self) -> None:
        src = """
        "./u.sk" => U
        "math" =% M
        { "x" "y" } ^= Vec
        [
          :v
          { 1 2 } :{ a *rest }
          %{ "k" v } :%{ k }
          [ .. * ] ( n:int -- r:int ) @
          "v={v .x}"
          &Vec @_self
          v 1 .=x v 2 .!y
          v .str> { 1 } M .sin>> { 1 } %{ "a" 2 } M .f%>
          1 2 ^Vec ?Vec
          U.Fn U.C U.&Fn U.^Vec U.?Vec
          PI _i +
        ] ( v:Vec -- out:str ) =: Demo
        Demo
        """
        prog = parse(src)
        rendered = format_ast(prog)
        for expected in (
            "Program(",
            "ImportStak('./u.sk' => U)",
            "ImportPy('math' =% M)",
            "RecordDef(Vec, fields=['x', 'y'])",
            "WordDef(Demo ( v:Vec -- out:str ),",
            "DestructList(['a'], rest=rest)",
            "DestructMap(['k'])",
            "Quotation ( n:int -- r:int )(",
            "InterpString(",
            "QuoteRef(word, Vec)",
            "InvokeRef(implicit, _self)",
            "AttrOp(set, x)",
            "AttrOp(mut, y)",
            "MethodCall(0, str)",
            "MethodCall(n, sin)",
            "MethodCall(kw, f)",
            "RecordOp(new, Vec)",
            "RecordOp(is, Vec)",
            "QualOp(word, U.Fn)",
            "QualOp(rec_is, U.Vec)",
            "WordCall(Demo)",
        ):
            assert expected in rendered


# ---------------------------------------------------------------------------
# 7. Real-World Cookbook End-to-End Parsing Verification
# ---------------------------------------------------------------------------


class TestCookbookProgramsParseCleanly:
    def test_all_stak_blocks_in_cookbook_parse(self) -> None:
        cookbook = Path(__file__).resolve().parent.parent / "docs" / "05-examples-and-cookbook.md"
        text = cookbook.read_text(encoding="utf-8")
        blocks = re.findall(r"```stak\n(.*?)```", text, flags=re.DOTALL)
        assert len(blocks) == 8

        programs = [parse(code, file=f"cookbook_{idx}.sk") for idx, code in enumerate(blocks, start=1)]

        # 1. FizzBuzz: WordDef FizzLabel + range loop
        assert isinstance(programs[0].items[0], WordDef)
        assert programs[0].items[0].name == "FizzLabel"
        assert programs[0].items[0].contract is not None

        # 2. Data Pipeline: ListLit of MapLit users
        assert isinstance(programs[1].items[0], ListLit)
        assert len(programs[1].items[0].items) == 4
        assert all(isinstance(m, MapLit) for m in programs[1].items[0].items)

        # 3. Geometry: RecordDef Vec, ImportPy MATH, WordDefs VecAdd, Norm, MakeCounter
        assert isinstance(programs[2].items[0], RecordDef)
        assert programs[2].items[0].name == "Vec"
        assert programs[2].items[0].fields == ("x", "y")
        assert isinstance(programs[2].items[1], ImportPy)
        assert programs[2].items[1].alias == "MATH"
        word_names = [n.name for n in programs[2].items if isinstance(n, WordDef)]
        assert word_names == ["VecAdd", "Norm", "MakeCounter"]

        # 4. RPN Calculator: WordDef EvalTok
        assert any(isinstance(n, WordDef) and n.name == "EvalTok" for n in programs[3].items)

        # 5. CLI JSON Log Analyzer: parses cleanly with _args, MapLit, InterpString
        assert isinstance(programs[4].items[0], VarRef) and programs[4].items[0].name == "_args"

        # 6a. Helper module text.sk: WordDef FindTodos
        assert any(isinstance(n, WordDef) and n.name == "FindTodos" for n in programs[5].items)

        # 6b. Main script scan.sk: ImportStak TEXT + QualOp TEXT.FindTodos
        assert isinstance(programs[6].items[0], ImportStak)
        assert (programs[6].items[0].path, programs[6].items[0].alias) == ("./text.sk", "TEXT")

        # 7. Python FFI bridge: 3 ImportPy nodes
        py_imports = [n for n in programs[7].items if isinstance(n, ImportPy)]
        assert [(i.module, i.alias) for i in py_imports] == [
            ("datetime", "DT"),
            ("collections", "COLL"),
            ("re", "RE"),
        ]

        # Every parsed cookbook AST renders cleanly with format_ast
        for prog in programs:
            assert format_ast(prog).startswith("Program(")
