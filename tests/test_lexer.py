"""Comprehensive unit tests for the Stak v1.0 lexer, tokens, and diagnostics."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from stak.errors import (
    CallFrame,
    LexError,
    StakTypeError,
)
from stak.lexer import classify_ident, tokenize
from stak.tokens import (
    ALL_OPERATORS,
    ExprChunk,
    LiteralChunk,
    Token,
    TokenType,
)


def _kinds(src: str) -> list[TokenType]:
    return [t.kind for t in tokenize(src) if t.kind is not TokenType.EOF]


def _pairs(src: str) -> list[tuple[TokenType, object]]:
    return [(t.kind, t.value) for t in tokenize(src) if t.kind is not TokenType.EOF]


# ---------------------------------------------------------------------------
# 1. ASCII Guard & Comments
# ---------------------------------------------------------------------------


class TestAsciiAndComments:
    def test_empty_and_whitespace(self) -> None:
        toks = tokenize("   \t\r\n  \n")
        assert len(toks) == 1
        assert toks[0].kind is TokenType.EOF
        assert toks[0].line == 3
        assert toks[0].col == 1

    def test_non_ascii_rejected_in_code(self) -> None:
        with pytest.raises(LexError) as exc_info:
            tokenize("1 2 + ;; ok\nλ 3 +", file="bad.sk")
        err = exc_info.value
        assert err.line == 2
        assert err.col == 1
        assert "Non-ASCII" in err.msg
        assert "bad.sk:2:1" in str(err)

    def test_control_char_rejected_in_code(self) -> None:
        with pytest.raises(LexError, match="control character"):
            tokenize("1 \x07 2")

    def test_utf8_allowed_in_comments_and_strings(self) -> None:
        src = ';; café 🚀\n;[ block — 日本語 ;]\n"em-dash — emoji 🔥" \'αβγ\''
        toks = tokenize(src)
        assert [t.kind for t in toks] == [
            TokenType.STRING_INTERP,
            TokenType.STRING_RAW,
            TokenType.EOF,
        ]
        assert toks[0].plain_string_value() == "em-dash — emoji 🔥"
        assert toks[1].plain_string_value() == "αβγ"

    def test_line_and_nested_block_comments(self) -> None:
        src = """
        1 ;; line comment with ;[ fake open
        ;[ outer
           ;[ inner ;[ deep ;] still inner ;]
           back in outer
        ;]
        2 +
        """
        assert _pairs(src) == [
            (TokenType.INT_LIT, 1),
            (TokenType.INT_LIT, 2),
            (TokenType.OP, "+"),
        ]

    def test_unterminated_block_comment(self) -> None:
        with pytest.raises(LexError) as exc_info:
            tokenize("1 ;[ outer ;[ inner ;] missing close")
        assert exc_info.value.line == 1
        assert exc_info.value.col == 3
        assert "Unterminated block comment" in exc_info.value.msg

    def test_stray_block_comment_close_and_bare_semicolon(self) -> None:
        with pytest.raises(LexError, match="Unexpected ';]'"):
            tokenize("1 ;] 2")
        with pytest.raises(LexError, match="Unexpected ';'"):
            tokenize("1 ; 2")


# ---------------------------------------------------------------------------
# 2. Literals (Numbers, Hash Literals, Strings)
# ---------------------------------------------------------------------------


class TestNumericLiterals:
    def test_decimal_and_negative_disambiguation(self) -> None:
        assert _pairs("0 42 1_000_000 -7 -1_000") == [
            (TokenType.INT_LIT, 0),
            (TokenType.INT_LIT, 42),
            (TokenType.INT_LIT, 1_000_000),
            (TokenType.INT_LIT, -7),
            (TokenType.INT_LIT, -1_000),
        ]
        # Disambiguation: `5 -3 +` vs `5 3 -`
        assert _pairs("5 -3 +") == [
            (TokenType.INT_LIT, 5),
            (TokenType.INT_LIT, -3),
            (TokenType.OP, "+"),
        ]
        assert _pairs("5 3 -") == [
            (TokenType.INT_LIT, 5),
            (TokenType.INT_LIT, 3),
            (TokenType.OP, "-"),
        ]

    def test_hex_bin_oct(self) -> None:
        assert _pairs("0xFF 0xdead_beef -0x10 0b1010_0101 0o755") == [
            (TokenType.INT_LIT, 0xFF),
            (TokenType.INT_LIT, 0xDEADBEEF),
            (TokenType.INT_LIT, -16),
            (TokenType.INT_LIT, 0b10100101),
            (TokenType.INT_LIT, 0o755),
        ]

    def test_floats_and_scientific(self) -> None:
        assert _pairs("3.14 -0.5 1_000.25 1e-5 2.5E+3 -3e2") == [
            (TokenType.FLOAT_LIT, 3.14),
            (TokenType.FLOAT_LIT, -0.5),
            (TokenType.FLOAT_LIT, 1000.25),
            (TokenType.FLOAT_LIT, 1e-5),
            (TokenType.FLOAT_LIT, 2.5e3),
            (TokenType.FLOAT_LIT, -300.0),
        ]

    @pytest.mark.parametrize(
        "bad",
        [
            "100_",
            "1__0",
            "0x_1",
            "0xFF_",
            "0xF__F",
            "0x",
            "0XFF",
            "0B10",
            "0O77",
            "0b102",
            "0o78",
            "0x1G",
            "3.14_",
            "3._1",
            "3_.1",
            "3.1__4",
            "1e",
            "1e+",
            "1e_5",
            "1e5_",
            "123abc",
            "1.2.3",
            ".5",
        ],
    )
    def test_invalid_numbers(self, bad: str) -> None:
        with pytest.raises(LexError):
            tokenize(bad)


class TestHashLiterals:
    def test_booleans_null_and_hash_ops(self) -> None:
        assert _pairs("#1 #0 #_ # #? #:") == [
            (TokenType.BOOL_LIT, True),
            (TokenType.BOOL_LIT, False),
            (TokenType.NULL_LIT, None),
            (TokenType.OP, "#"),
            (TokenType.OP, "#?"),
            (TokenType.OP, "#:"),
        ]

    @pytest.mark.parametrize("bad", ["#12", "#0a", "#_foo", "#1_"])
    def test_invalid_hash_literals(self, bad: str) -> None:
        with pytest.raises(LexError):
            tokenize(bad)


class TestStringsAndInterpolation:
    def test_raw_strings(self) -> None:
        src = r"'' 'hello' '\s+\d+\.' 'it\'s \\ ok' '''multi\nline 'quote\'''' ''''''"
        toks = [t for t in tokenize(src) if t.kind is not TokenType.EOF]
        assert [t.kind for t in toks] == [TokenType.STRING_RAW] * 6
        assert [t.value for t in toks] == [
            "",
            "hello",
            r"\s+\d+\.",
            "it's \\ ok",
            "multi\\nline 'quote'",
            "",
        ]
        assert all(t.is_plain_string for t in toks)

    def test_plain_interpolated_strings_and_escapes(self) -> None:
        src = r'"" "a\nb\rc\td\\\"\{\}" """multi' + "\n" + r'line "q\"""" """"""'
        toks = [t for t in tokenize(src) if t.kind is not TokenType.EOF]
        assert [t.kind for t in toks] == [TokenType.STRING_INTERP] * 4
        assert all(t.is_plain_string for t in toks)
        assert [t.plain_string_value() for t in toks] == [
            "",
            'a\nb\rc\td\\"{}',
            'multi\nline "q"',
            "",
        ]

    def test_string_interpolation_simple_and_nested(self) -> None:
        src = '"Total: {price qty *} and { { 1 2 } # }"'
        toks = tokenize(src)
        assert toks[0].kind is TokenType.STRING_INTERP
        assert not toks[0].is_plain_string
        parts = toks[0].value
        assert len(parts) == 4
        assert parts[0] == LiteralChunk("Total: ")
        assert isinstance(parts[1], ExprChunk)
        assert [(t.kind, t.value) for t in parts[1].tokens] == [
            (TokenType.IDENT_LOCAL, "price"),
            (TokenType.IDENT_LOCAL, "qty"),
            (TokenType.OP, "*"),
        ]
        assert parts[2] == LiteralChunk(" and ")
        assert isinstance(parts[3], ExprChunk)
        assert [(t.kind, t.value) for t in parts[3].tokens] == [
            (TokenType.LBRACE, "{"),
            (TokenType.INT_LIT, 1),
            (TokenType.INT_LIT, 2),
            (TokenType.RBRACE, "}"),
            (TokenType.OP, "#"),
        ]

    def test_deeply_nested_interpolation_with_map_destruct_string_and_comment(self) -> None:
        src = (
            '"""res: { '
            '%{ "k" "inner {x}" } :%{ k } '
            ";; } comment does not close\n"
            "'}' k +"
            ' }"""'
        )
        toks = tokenize(src)
        assert toks[0].kind is TokenType.STRING_INTERP
        parts = toks[0].value
        assert parts[0] == LiteralChunk("res: ")
        expr_chunk = parts[1]
        assert isinstance(expr_chunk, ExprChunk)
        inner_kinds = [t.kind for t in expr_chunk.tokens]
        assert inner_kinds == [
            TokenType.MAP_OPEN,
            TokenType.STRING_INTERP,
            TokenType.STRING_INTERP,
            TokenType.RBRACE,
            TokenType.DESTRUCT_MAP_OPEN,
            TokenType.IDENT_LOCAL,
            TokenType.RBRACE,
            TokenType.STRING_RAW,
            TokenType.IDENT_LOCAL,
            TokenType.OP,
        ]
        # Verify nested interpolated string `"inner {x}"` was itself sub-lexed!
        nested_str = expr_chunk.tokens[2]
        assert not nested_str.is_plain_string
        assert nested_str.value[0] == LiteralChunk("inner ")
        assert isinstance(nested_str.value[1], ExprChunk)
        assert nested_str.value[1].tokens[0].value == "x"

    @pytest.mark.parametrize(
        "bad",
        [
            "'unterminated",
            "'line1\nline2'",
            "'''unterminated",
            '"unterminated',
            '"line1\nline2"',
            '"""unterminated',
            r'"bad \q escape"',
            '"stray } brace"',
            '"empty {}"',
            '"empty {   }"',
            '"unclosed { 1 2 +"',
        ],
    )
    def test_invalid_strings(self, bad: str) -> None:
        with pytest.raises(LexError):
            tokenize(bad)


# ---------------------------------------------------------------------------
# 3. Casing Rules & Identifiers
# ---------------------------------------------------------------------------


class TestIdentifiers:
    def test_four_disjoint_identifier_classes(self) -> None:
        assert classify_ident("x") is TokenType.IDENT_LOCAL
        assert classify_ident("total_sum") is TokenType.IDENT_LOCAL
        assert classify_ident("v2A") is TokenType.IDENT_LOCAL

        assert classify_ident("Double") is TokenType.IDENT_WORD
        assert classify_ident("FizzBuzz") is TokenType.IDENT_WORD
        assert classify_ident("A1b") is TokenType.IDENT_WORD
        assert classify_ident("Fn") is TokenType.IDENT_WORD

        assert classify_ident("PI") is TokenType.IDENT_CONST
        assert classify_ident("MAX_RETRY") is TokenType.IDENT_CONST
        assert classify_ident("X") is TokenType.IDENT_CONST
        assert classify_ident("A1_2") is TokenType.IDENT_CONST

        assert classify_ident("_") is TokenType.IDENT_IMPLICIT
        assert classify_ident("_i") is TokenType.IDENT_IMPLICIT
        assert classify_ident("_err") is TokenType.IDENT_IMPLICIT
        assert classify_ident("_SELF") is TokenType.IDENT_IMPLICIT

    def test_english_keywords_are_plain_identifiers(self) -> None:
        assert _pairs("true false null None if while def return") == [
            (TokenType.IDENT_LOCAL, "true"),
            (TokenType.IDENT_LOCAL, "false"),
            (TokenType.IDENT_LOCAL, "null"),
            (TokenType.IDENT_WORD, "None"),
            (TokenType.IDENT_LOCAL, "if"),
            (TokenType.IDENT_LOCAL, "while"),
            (TokenType.IDENT_LOCAL, "def"),
            (TokenType.IDENT_LOCAL, "return"),
        ]


# ---------------------------------------------------------------------------
# 4. Attached Sigils vs Spaced Operators & Qualified Module Access
# ---------------------------------------------------------------------------


class TestAttachedSigils:
    def test_binding_and_destructuring_sigils(self) -> None:
        src = ":x :_ ::count :=count :MAX_N :{ a b *rest } :%{ host port }"
        assert _pairs(src) == [
            (TokenType.BIND_IMMUT, "x"),
            (TokenType.BIND_IMMUT, "_"),
            (TokenType.BIND_MUT, "count"),
            (TokenType.ASSIGN_MUT, "count"),
            (TokenType.BIND_CONST, "MAX_N"),
            (TokenType.DESTRUCT_LIST_OPEN, ":{"),
            (TokenType.IDENT_LOCAL, "a"),
            (TokenType.IDENT_LOCAL, "b"),
            (TokenType.OP, "*"),
            (TokenType.IDENT_LOCAL, "rest"),
            (TokenType.RBRACE, "}"),
            (TokenType.DESTRUCT_MAP_OPEN, ":%{"),
            (TokenType.IDENT_LOCAL, "host"),
            (TokenType.IDENT_LOCAL, "port"),
            (TokenType.RBRACE, "}"),
        ]

    @pytest.mark.parametrize(
        "bad",
        [": x", ":: x", ":= x", ":Word", "::CONST", "::Word", ":=CONST", ":=Word"],
    )
    def test_invalid_binding_sigils(self, bad: str) -> None:
        with pytest.raises(LexError):
            tokenize(bad)

    def test_ref_and_invoke_sigils_vs_ops(self) -> None:
        src = "&Double &fn &_self && @fn @_self @Double @ @: @> @%>"
        assert _pairs(src) == [
            (TokenType.QUOTE_REF, "Double"),
            (TokenType.QUOTE_REF, "fn"),
            (TokenType.QUOTE_REF, "_self"),
            (TokenType.OP, "&&"),
            (TokenType.INVOKE_REF, "fn"),
            (TokenType.INVOKE_REF, "_self"),
            (TokenType.INVOKE_REF, "Double"),
            (TokenType.OP, "@"),
            (TokenType.OP, "@:"),
            (TokenType.OP, "@>"),
            (TokenType.OP, "@%>"),
        ]

    @pytest.mark.parametrize("bad", ["& x", "&PI", "@PI"])
    def test_invalid_ref_or_invoke_sigils(self, bad: str) -> None:
        with pytest.raises(LexError):
            tokenize(bad)

    def test_attr_and_method_sigils_vs_dot_ops(self) -> None:
        src = ".x .Counter .__dict__ .PI .=x .!y .now> .dumps>> .dumps%> .. ., .^ ..2 .,2 ..> ..="
        assert _pairs(src) == [
            (TokenType.ATTR_GET, "x"),
            (TokenType.ATTR_GET, "Counter"),
            (TokenType.ATTR_GET, "__dict__"),
            (TokenType.ATTR_GET, "PI"),
            (TokenType.ATTR_SET, "x"),
            (TokenType.ATTR_MUT, "y"),
            (TokenType.METHOD_CALL0, "now"),
            (TokenType.METHOD_CALLN, "dumps"),
            (TokenType.METHOD_CALLKW, "dumps"),
            (TokenType.OP, ".."),
            (TokenType.OP, ".,"),
            (TokenType.OP, ".^"),
            (TokenType.OP, "..2"),
            (TokenType.OP, ".,2"),
            (TokenType.OP, "..>"),
            (TokenType.OP, "..="),
        ]

    @pytest.mark.parametrize("bad", [". x", ".= x", ".! x"])
    def test_invalid_dot_sigils(self, bad: str) -> None:
        with pytest.raises(LexError):
            tokenize(bad)

    def test_record_sigils_vs_caret_and_question_ops(self) -> None:
        src = "^Vec ?Vec ^= ^! ^< ^> ?: ?. ?! ?~ ?? ??t ?> ?>p"
        assert _pairs(src) == [
            (TokenType.REC_NEW, "Vec"),
            (TokenType.REC_IS, "Vec"),
            (TokenType.OP, "^="),
            (TokenType.OP, "^!"),
            (TokenType.OP, "^<"),
            (TokenType.OP, "^>"),
            (TokenType.OP, "?:"),
            (TokenType.OP, "?."),
            (TokenType.OP, "?!"),
            (TokenType.OP, "?~"),
            (TokenType.OP, "??"),
            (TokenType.OP, "??t"),
            (TokenType.OP, "?>"),
            (TokenType.OP, "?>p"),
        ]

    @pytest.mark.parametrize("bad", ["^vec", "^VEC", "^_x", "?vec", "?VEC", "?_x", "^ 1", "? 1"])
    def test_invalid_record_sigils(self, bad: str) -> None:
        with pytest.raises(LexError):
            tokenize(bad)

    def test_qualified_stak_module_vs_spaced_python_ffi(self) -> None:
        src = "UTILS.Slugify UTILS.MAX_LEN UTILS.&Slugify UTILS.^Vec UTILS.?Vec JSON .dumps>> MATH .pi"
        assert _pairs(src) == [
            (TokenType.QUAL_WORD, ("UTILS", "Slugify")),
            (TokenType.QUAL_CONST, ("UTILS", "MAX_LEN")),
            (TokenType.QUAL_REF, ("UTILS", "Slugify")),
            (TokenType.QUAL_REC_NEW, ("UTILS", "Vec")),
            (TokenType.QUAL_REC_IS, ("UTILS", "Vec")),
            (TokenType.IDENT_CONST, "JSON"),
            (TokenType.METHOD_CALLN, "dumps"),
            (TokenType.IDENT_CONST, "MATH"),
            (TokenType.ATTR_GET, "pi"),
        ]

    @pytest.mark.parametrize(
        "bad",
        ["JSON.dumps>>", "MOD.local", "MOD._priv", "MOD.&local", "MOD.^VEC", "MOD.?low", "MOD. "],
    )
    def test_invalid_qualified_access(self, bad: str) -> None:
        with pytest.raises(LexError):
            tokenize(bad)


# ---------------------------------------------------------------------------
# 5. Stack-Effect Contracts
# ---------------------------------------------------------------------------


class TestContracts:
    def test_contract_tokens_and_type_tags(self) -> None:
        src = "[ + ] ( a:int b:Vec [fn]:quot *rest -- sum:num ) =: Add"
        assert _pairs(src) == [
            (TokenType.LBRACKET, "["),
            (TokenType.OP, "+"),
            (TokenType.RBRACKET, "]"),
            (TokenType.LPAREN, "("),
            (TokenType.IDENT_LOCAL, "a"),
            (TokenType.COLON, ":"),
            (TokenType.IDENT_LOCAL, "int"),
            (TokenType.IDENT_LOCAL, "b"),
            (TokenType.COLON, ":"),
            (TokenType.IDENT_WORD, "Vec"),
            (TokenType.LBRACKET, "["),
            (TokenType.IDENT_LOCAL, "fn"),
            (TokenType.RBRACKET, "]"),
            (TokenType.COLON, ":"),
            (TokenType.IDENT_LOCAL, "quot"),
            (TokenType.OP, "*"),
            (TokenType.IDENT_LOCAL, "rest"),
            (TokenType.CONTRACT_SEP, "--"),
            (TokenType.IDENT_LOCAL, "sum"),
            (TokenType.COLON, ":"),
            (TokenType.IDENT_LOCAL, "num"),
            (TokenType.RPAREN, ")"),
            (TokenType.OP, "=:"),
            (TokenType.IDENT_WORD, "Add"),
        ]

    def test_double_dash_rejected_outside_contract(self) -> None:
        with pytest.raises(LexError, match="Unexpected '--'"):
            tokenize("1 -- 2")


# ---------------------------------------------------------------------------
# 6. Complete Standalone Operator Catalog & Maximal Munch
# ---------------------------------------------------------------------------


class TestOperatorsAndMaximalMunch:
    def test_operator_count_and_every_operator_roundtrips(self) -> None:
        assert len(ALL_OPERATORS) == 103
        for op in sorted(ALL_OPERATORS):
            toks = tokenize(op)
            assert len(toks) == 2, f"Operator {op!r} produced {toks!r}"
            assert toks[0].kind is TokenType.OP, f"Operator {op!r} had kind {toks[0].kind}"
            assert toks[0].lexeme == op
            assert toks[0].value == op

    def test_maximal_munch_longest_match_priority(self) -> None:
        src = (
            "!<+ !<- !:= !$? !$ !- !: !? !! != !# !~ ! "
            "..> ..= ..2 .,2 .. ., .^ "
            "??t ?>p ?: ?. ?! ?~ ?? ?> "
            "@%> @> @: @ "
            "%>> %> %< %- %+ %: %{ % "
            "$>> $> $< $? $* $+ $- $/ $: $ "
            "// /? /$ /~ /| / "
            "** * "
            "<= << <. <! <+ <~ <> <| < "
            ">= >< >i >f >s >b >l >m > "
            "~- ~= ~: ~| ~^ ~_ ~/ ~> "
            "|> |: || "
            "== =: => =% "
            "^= ^! ^< ^> "
            "++ +> + "
            "&& ,."
        )
        expected = src.split()
        toks = [t for t in tokenize(src) if t.kind is not TokenType.EOF]
        assert [t.lexeme for t in toks] == expected
        for tok in toks:
            if tok.lexeme == "%{":
                assert tok.kind is TokenType.MAP_OPEN
            else:
                assert tok.kind is TokenType.OP

    def test_alnum_ending_operators_do_not_split_identifiers(self) -> None:
        # `>int` must NOT become `>i` + `nt`
        toks = [t for t in tokenize(">int") if t.kind is not TokenType.EOF]
        assert [(t.kind, t.lexeme) for t in toks] == [
            (TokenType.OP, ">"),
            (TokenType.IDENT_LOCAL, "int"),
        ]
        # `??type` must NOT become `??t` + `ype`
        toks2 = [t for t in tokenize("??type") if t.kind is not TokenType.EOF]
        assert [(t.kind, t.lexeme) for t in toks2] == [
            (TokenType.OP, "??"),
            (TokenType.IDENT_LOCAL, "type"),
        ]
        # `..23` must NOT become `..2` + `3`
        toks3 = [t for t in tokenize("..23") if t.kind is not TokenType.EOF]
        assert [(t.kind, t.lexeme) for t in toks3] == [
            (TokenType.OP, ".."),
            (TokenType.INT_LIT, "23"),
        ]

    @pytest.mark.parametrize(
        "bad,fragment",
        [
            ("1, 2", "whitespace, not commas"),
            ("1 = 2", "Unexpected '='"),
            ("1 | 2", "Unexpected '|'"),
            ("1 ~ 2", "Unexpected character '~'"),
            ("1 ` 2", "Unexpected character"),
            ("1 \\ 2", "Unexpected character"),
        ],
    )
    def test_helpful_common_trap_errors(self, bad: str, fragment: str) -> None:
        with pytest.raises(LexError) as exc_info:
            tokenize(bad)
        assert fragment in str(exc_info.value)


# ---------------------------------------------------------------------------
# 7. Diagnostics Formatting (`errors.py`)
# ---------------------------------------------------------------------------


class TestDiagnostics:
    def test_diagnostic_format_and_err_map(self) -> None:
        src = '1 2 +\n{ 1 2 3 } "x" +\n'
        err = StakTypeError(
            "Cannot apply '+' to <list> and <str>.",
            file="app.sk",
            line=2,
            col=15,
            hint="Use '>s' to convert values to string.",
            source=src,
            stack_snapshot=[("list", "[1, 2, 3]"), ("str", "'x'")],
            call_trace=[
                CallFrame("<module>", "app.sk", 22, 1),
                CallFrame("Process", "app.sk", 2, 15),
            ],
        )
        rendered = str(err)
        assert "[StakTypeError] app.sk:2:15" in rendered
        assert '  2 | { 1 2 3 } "x" +' in rendered
        assert "    |               ^" in rendered
        assert "Hint: Use '>s' to convert values to string." in rendered
        assert "[0] list : [1, 2, 3]" in rendered
        assert "[1] str  : 'x'" in rendered
        assert "at Process (app.sk:2:15)" in rendered
        assert "at <module> (app.sk:22:1)" in rendered
        assert err.to_err_map() == {
            "kind": "StakTypeError",
            "msg": "Cannot apply '+' to <list> and <str>.",
            "file": "app.sk",
            "line": 2,
            "col": 15,
        }


# ---------------------------------------------------------------------------
# 8. Real-World Cookbook Verification
# ---------------------------------------------------------------------------


class TestCookbookProgramsLexCleanly:
    def test_all_stak_blocks_in_cookbook_tokenize(self) -> None:
        cookbook = Path(__file__).resolve().parent.parent / "docs" / "05-examples-and-cookbook.md"
        text = cookbook.read_text(encoding="utf-8")
        blocks = re.findall(r"```stak\n(.*?)```", text, flags=re.DOTALL)
        assert len(blocks) == 8  # 7 programs, with #6 having 2 files
        for idx, code in enumerate(blocks, start=1):
            toks = tokenize(code, file=f"cookbook_{idx}.sk")
            assert toks[-1].kind is TokenType.EOF
            assert len(toks) > 5
