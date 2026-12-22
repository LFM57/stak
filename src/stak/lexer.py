"""Maximal-munch 7-bit ASCII lexer for Stak v1.0."""

from __future__ import annotations

from .errors import LexError
from .tokens import (
    ExprChunk,
    LiteralChunk,
    OPERATORS_BY_FIRST_CHAR,
    Token,
    TokenType,
)

_WHITESPACE = frozenset(" \t\r\n")
_INTERP_ESCAPES: dict[str, str] = {
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "\\": "\\",
    '"': '"',
    "{": "{",
    "}": "}",
}
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")
_BIN_DIGITS = frozenset("01")
_OCT_DIGITS = frozenset("01234567")


def _is_ascii_digit(ch: str) -> bool:
    return len(ch) == 1 and "0" <= ch <= "9"


def _is_ident_start(ch: str) -> bool:
    return len(ch) == 1 and (
        ("a" <= ch <= "z") or ("A" <= ch <= "Z") or ch == "_"
    )


def _is_ident_continue(ch: str) -> bool:
    return len(ch) == 1 and (
        ("a" <= ch <= "z")
        or ("A" <= ch <= "Z")
        or ("0" <= ch <= "9")
        or ch == "_"
    )


def classify_ident(name: str) -> TokenType:
    """Classify a valid identifier into one of Stak's 4 disjoint identifier roles."""
    first = name[0]
    if first == "_":
        return TokenType.IDENT_IMPLICIT
    if "a" <= first <= "z":
        return TokenType.IDENT_LOCAL
    if any("a" <= ch <= "z" for ch in name):
        return TokenType.IDENT_WORD
    return TokenType.IDENT_CONST


class Lexer:
    """Single-pass maximal-munch lexer for Stak `.sk` source code."""

    def __init__(self, source: str, file: str = "<stdin>") -> None:
        self.source = source
        self.file = file
        self.length = len(source)
        self.pos = 0
        self.line = 1
        self.col = 1
        self._contract_depth = 0

    def _error(
        self,
        msg: str,
        *,
        line: int | None = None,
        col: int | None = None,
        hint: str | None = None,
    ) -> LexError:
        return LexError(
            msg,
            file=self.file,
            line=self.line if line is None else line,
            col=self.col if col is None else col,
            hint=hint,
            source=self.source,
        )

    def _peek(self, offset: int = 0) -> str:
        idx = self.pos + offset
        if idx >= self.length:
            return ""
        return self.source[idx]

    def _startswith(self, text: str) -> bool:
        return self.source.startswith(text, self.pos)

    def _advance(self, count: int = 1) -> str:
        start = self.pos
        end = min(self.pos + count, self.length)
        chunk = self.source[start:end]
        for ch in chunk:
            if ch == "\n":
                self.line += 1
                self.col = 1
            else:
                self.col += 1
        self.pos = end
        return chunk

    def _skip_ws_and_comments(self) -> None:
        while self.pos < self.length:
            ch = self.source[self.pos]
            if ch in _WHITESPACE:
                self._advance(1)
                continue

            if ch == ";":
                if self._startswith(";;"):
                    self._advance(2)
                    while self.pos < self.length and self.source[self.pos] != "\n":
                        self._advance(1)
                    continue
                if self._startswith(";["):
                    self._skip_block_comment()
                    continue
                if self._startswith(";]"):
                    raise self._error(
                        "Unexpected ';]' without matching ';['",
                        hint="Block comments open with ';[' and close with ';]'.",
                    )
                raise self._error(
                    "Unexpected ';'",
                    hint="Use ';;' for line comments or ';[ ... ;]' for block comments.",
                )

            break

    def _skip_block_comment(self) -> None:
        start_line, start_col = self.line, self.col
        self._advance(2)  # consume ';['
        depth = 1
        while self.pos < self.length and depth > 0:
            if self._startswith(";["):
                depth += 1
                self._advance(2)
            elif self._startswith(";]"):
                depth -= 1
                self._advance(2)
            else:
                self._advance(1)
        if depth != 0:
            raise self._error(
                "Unterminated block comment ';['",
                line=start_line,
                col=start_col,
                hint="Close every ';[' block comment with a matching ';]'.",
            )

    def _scan_ident_chars(self) -> str:
        start = self.pos
        while self.pos < self.length and _is_ident_continue(self.source[self.pos]):
            self._advance(1)
        return self.source[start:self.pos]

    def _validate_underscores(
        self,
        digits: str,
        *,
        line: int,
        col: int,
        label: str = "numeric literal",
    ) -> None:
        if not digits:
            raise self._error(f"Expected digits in {label}", line=line, col=col)
        if digits[0] == "_":
            raise self._error(
                f"Leading underscore is not allowed in {label}",
                line=line,
                col=col,
            )
        if digits[-1] == "_":
            raise self._error(
                f"Trailing underscore is not allowed in {label}",
                line=line,
                col=col,
            )
        if "__" in digits:
            raise self._error(
                f"Consecutive underscores are not allowed in {label}",
                line=line,
                col=col,
            )

    def _scan_number(self) -> Token:
        start_line, start_col = self.line, self.col
        start_pos = self.pos

        if self._peek() == "-":
            self._advance(1)

        # Base-prefixed integer literals: 0x, 0b, 0o
        if self._peek() == "0" and self._peek(1) in ("x", "b", "o", "X", "B", "O"):
            prefix_ch = self._peek(1)
            if prefix_ch in ("X", "B", "O"):
                raise self._error(
                    f"Uppercase integer prefix '0{prefix_ch}' is not allowed",
                    line=start_line,
                    col=start_col,
                    hint=f"Use lowercase '0{prefix_ch.lower()}' instead.",
                )
            self._advance(2)
            if prefix_ch == "x":
                valid_digits, base, label = _HEX_DIGITS, 16, "hexadecimal literal"
            elif prefix_ch == "b":
                valid_digits, base, label = _BIN_DIGITS, 2, "binary literal"
            else:
                valid_digits, base, label = _OCT_DIGITS, 8, "octal literal"

            d_start = self.pos
            while self.pos < self.length and (
                self.source[self.pos] in valid_digits or self.source[self.pos] == "_"
            ):
                self._advance(1)
            digits = self.source[d_start:self.pos]
            self._validate_underscores(digits, line=start_line, col=start_col, label=label)

            if _is_ident_continue(self._peek()) or (
                self._peek() == "." and _is_ascii_digit(self._peek(1))
            ):
                bad = self._peek()
                raise self._error(
                    f"Invalid character {bad!r} in {label}",
                    line=self.line,
                    col=self.col,
                )

            lexeme = self.source[start_pos:self.pos]
            return Token(
                TokenType.INT_LIT,
                lexeme,
                start_line,
                start_col,
                int(lexeme.replace("_", ""), base),
            )

        # Decimal integer or float
        int_start = self.pos
        while self.pos < self.length and (
            _is_ascii_digit(self.source[self.pos]) or self.source[self.pos] == "_"
        ):
            self._advance(1)
        int_digits = self.source[int_start:self.pos]
        self._validate_underscores(
            int_digits, line=start_line, col=start_col, label="numeric literal"
        )

        is_float = False

        # Fractional part: '.' immediately followed by [0-9]
        if self._peek() == "." and _is_ascii_digit(self._peek(1)):
            is_float = True
            self._advance(1)  # consume '.'
            frac_start = self.pos
            while self.pos < self.length and (
                _is_ascii_digit(self.source[self.pos]) or self.source[self.pos] == "_"
            ):
                self._advance(1)
            frac_digits = self.source[frac_start:self.pos]
            self._validate_underscores(
                frac_digits, line=start_line, col=start_col, label="float literal"
            )
        elif self._peek() == "." and self._peek(1) == "_":
            raise self._error(
                "Leading underscore after decimal point in float literal",
                line=self.line,
                col=self.col,
            )

        # Scientific exponent part: [eE] [+-]? [0-9][0-9_]*
        if self._peek() in ("e", "E"):
            is_float = True
            self._advance(1)
            if self._peek() in ("+", "-"):
                self._advance(1)
            exp_start = self.pos
            while self.pos < self.length and (
                _is_ascii_digit(self.source[self.pos]) or self.source[self.pos] == "_"
            ):
                self._advance(1)
            exp_digits = self.source[exp_start:self.pos]
            self._validate_underscores(
                exp_digits, line=start_line, col=start_col, label="float exponent"
            )

        # Guard against trailing identifier chars or extra decimal points (e.g. 123abc, 1.2.3)
        if _is_ident_continue(self._peek()):
            bad = self._peek()
            raise self._error(
                f"Unexpected character {bad!r} immediately following numeric literal",
                line=self.line,
                col=self.col,
                hint="Separate numbers and identifiers with whitespace.",
            )
        if is_float and self._peek() == "." and _is_ascii_digit(self._peek(1)):
            raise self._error(
                "Invalid float literal with multiple decimal points",
                line=self.line,
                col=self.col,
            )

        lexeme = self.source[start_pos:self.pos]
        clean = lexeme.replace("_", "")
        if is_float:
            return Token(TokenType.FLOAT_LIT, lexeme, start_line, start_col, float(clean))
        return Token(TokenType.INT_LIT, lexeme, start_line, start_col, int(clean, 10))

    def _scan_raw_string(self) -> Token:
        start_line, start_col = self.line, self.col
        start_pos = self.pos
        is_triple = self._startswith("'''")
        delim = "'''" if is_triple else "'"
        self._advance(len(delim))

        buf: list[str] = []
        while self.pos < self.length:
            if self._startswith(delim):
                self._advance(len(delim))
                lexeme = self.source[start_pos:self.pos]
                return Token(
                    TokenType.STRING_RAW,
                    lexeme,
                    start_line,
                    start_col,
                    "".join(buf),
                )

            ch = self._peek()
            if ch == "\n" and not is_triple:
                raise self._error(
                    "Unterminated raw string literal",
                    line=start_line,
                    col=start_col,
                    hint="Use triple quotes '''...''' for multiline raw strings.",
                )

            if ch == "\\":
                nxt = self._peek(1)
                if nxt == "'":
                    buf.append("'")
                    self._advance(2)
                    continue
                if nxt == "\\":
                    buf.append("\\")
                    self._advance(2)
                    continue
                # All other backslashes are kept verbatim in raw strings (e.g. \s, \d, \.)
                buf.append("\\")
                self._advance(1)
                continue

            buf.append(ch)
            self._advance(1)

        raise self._error(
            "Unterminated raw string literal",
            line=start_line,
            col=start_col,
        )

    def _scan_interp_string(self) -> Token:
        start_line, start_col = self.line, self.col
        start_pos = self.pos
        is_triple = self._startswith('"""')
        delim = '"""' if is_triple else '"'
        self._advance(len(delim))

        parts: list[LiteralChunk | ExprChunk] = []
        buf: list[str] = []

        def flush_literal() -> None:
            if buf:
                parts.append(LiteralChunk("".join(buf)))
                buf.clear()

        while self.pos < self.length:
            if self._startswith(delim):
                self._advance(len(delim))
                flush_literal()
                lexeme = self.source[start_pos:self.pos]
                return Token(
                    TokenType.STRING_INTERP,
                    lexeme,
                    start_line,
                    start_col,
                    tuple(parts),
                )

            ch = self._peek()
            if ch == "\n" and not is_triple:
                raise self._error(
                    "Unterminated string literal",
                    line=start_line,
                    col=start_col,
                    hint='Use triple quotes """...""" for multiline strings.',
                )

            if ch == "\\":
                esc_line, esc_col = self.line, self.col
                nxt = self._peek(1)
                if nxt == "":
                    raise self._error(
                        "Unterminated escape sequence in string literal",
                        line=esc_line,
                        col=esc_col,
                    )
                if nxt in _INTERP_ESCAPES:
                    buf.append(_INTERP_ESCAPES[nxt])
                    self._advance(2)
                    continue
                raise self._error(
                    f"Invalid escape sequence '\\{nxt}' in string literal",
                    line=esc_line,
                    col=esc_col,
                    hint="Supported escapes are \\n, \\r, \\t, \\\\, \\\", \\{, \\}. Use raw strings '...' for backslashes/regexes.",
                )

            if ch == "{":
                flush_literal()
                expr_line, expr_col = self.line, self.col
                self._advance(1)  # consume '{'
                inner_tokens = self._tokenize_until_rbrace(expr_line, expr_col)
                if not inner_tokens:
                    raise self._error(
                        "Empty interpolation '{}' in string literal",
                        line=expr_line,
                        col=expr_col,
                        hint="Place an expression inside '{ ... }' or escape literal braces as '\\{' and '\\}'.",
                    )
                parts.append(ExprChunk(tuple(inner_tokens), expr_line, expr_col))
                continue

            if ch == "}":
                raise self._error(
                    "Unescaped '}' in interpolated string",
                    hint="Escape literal closing braces as '\\}'.",
                )

            buf.append(ch)
            self._advance(1)

        raise self._error(
            "Unterminated string literal",
            line=start_line,
            col=start_col,
        )

    def _tokenize_until_rbrace(self, open_line: int, open_col: int) -> list[Token]:
        """Sub-lex an interpolated expression `{ ... }` until its matching `}`."""
        saved_contract_depth = self._contract_depth
        self._contract_depth = 0
        brace_depth = 0
        tokens: list[Token] = []

        try:
            while True:
                self._skip_ws_and_comments()
                if self.pos >= self.length:
                    raise self._error(
                        "Unterminated string interpolation '{...}'",
                        line=open_line,
                        col=open_col,
                        hint="Close the interpolation expression with '}'.",
                    )

                if self._peek() == "}" and brace_depth == 0:
                    self._advance(1)
                    return tokens

                tok = self._next_token_after_skip()
                if tok.kind in (
                    TokenType.LBRACE,
                    TokenType.MAP_OPEN,
                    TokenType.DESTRUCT_LIST_OPEN,
                    TokenType.DESTRUCT_MAP_OPEN,
                ):
                    brace_depth += 1
                elif tok.kind is TokenType.RBRACE:
                    brace_depth -= 1
                tokens.append(tok)
        finally:
            self._contract_depth = saved_contract_depth

    def _scan_colon(self) -> Token:
        start_line, start_col = self.line, self.col

        # Inside stack-effect contract `( a:int -- b:Vec )`, `:` separates slot & type tag.
        if self._contract_depth > 0:
            self._advance(1)
            return Token(TokenType.COLON, ":", start_line, start_col, ":")

        if self._startswith(":{"):
            self._advance(2)
            return Token(TokenType.DESTRUCT_LIST_OPEN, ":{", start_line, start_col, ":{")
        if self._startswith(":%{"):
            self._advance(3)
            return Token(TokenType.DESTRUCT_MAP_OPEN, ":%{", start_line, start_col, ":%{")

        if self._startswith("::"):
            if not _is_ident_start(self._peek(2)):
                raise self._error(
                    "Expected variable name immediately after '::'",
                    line=start_line,
                    col=start_col,
                    hint="Mutable bindings must have no space (e.g. '::count').",
                )
            self._advance(2)
            name = self._scan_ident_chars()
            kind = classify_ident(name)
            if kind not in (TokenType.IDENT_LOCAL, TokenType.IDENT_IMPLICIT):
                raise self._error(
                    f"Cannot declare mutable binding '::{name}'",
                    line=start_line,
                    col=start_col,
                    hint="Mutable locals must start with a lowercase letter or '_' (e.g. '::count').",
                )
            return Token(TokenType.BIND_MUT, f"::{name}", start_line, start_col, name)

        if self._startswith(":="):
            if not _is_ident_start(self._peek(2)):
                raise self._error(
                    "Expected variable name immediately after ':='",
                    line=start_line,
                    col=start_col,
                    hint="Mutable reassignments must have no space (e.g. ':=count').",
                )
            self._advance(2)
            name = self._scan_ident_chars()
            kind = classify_ident(name)
            if kind not in (TokenType.IDENT_LOCAL, TokenType.IDENT_IMPLICIT):
                raise self._error(
                    f"Cannot reassign ':={name}'",
                    line=start_line,
                    col=start_col,
                    hint="Constants and words are immutable; only mutable locals ('::name') can be reassigned with ':=name'.",
                )
            return Token(TokenType.ASSIGN_MUT, f":={name}", start_line, start_col, name)

        if _is_ident_start(self._peek(1)):
            self._advance(1)
            name = self._scan_ident_chars()
            kind = classify_ident(name)
            if kind in (TokenType.IDENT_LOCAL, TokenType.IDENT_IMPLICIT):
                return Token(TokenType.BIND_IMMUT, f":{name}", start_line, start_col, name)
            if kind is TokenType.IDENT_CONST:
                return Token(TokenType.BIND_CONST, f":{name}", start_line, start_col, name)
            raise self._error(
                f"Cannot bind PascalCase identifier ':{name}'",
                line=start_line,
                col=start_col,
                hint="Use lowercase ':name' for locals, ALL_CAPS ':NAME' for constants, or '[ ... ] =: Name' to define a word.",
            )

        raise self._error(
            "Unexpected ':'",
            line=start_line,
            col=start_col,
            hint="Variable bindings like ':name' must have no space between ':' and the identifier.",
        )

    def _scan_dot(self) -> Token | None:
        start_line, start_col = self.line, self.col

        if self._startswith(".="):
            if not _is_ident_start(self._peek(2)):
                raise self._error(
                    "Expected attribute name immediately after '.='",
                    line=start_line,
                    col=start_col,
                    hint="Non-mutating field updates use '.=field' with no space.",
                )
            self._advance(2)
            name = self._scan_ident_chars()
            return Token(TokenType.ATTR_SET, f".={name}", start_line, start_col, name)

        if self._startswith(".!"):
            if not _is_ident_start(self._peek(2)):
                raise self._error(
                    "Expected attribute name immediately after '.!'",
                    line=start_line,
                    col=start_col,
                    hint="Mutating field updates use '.!field' with no space.",
                )
            self._advance(2)
            name = self._scan_ident_chars()
            return Token(TokenType.ATTR_MUT, f".!{name}", start_line, start_col, name)

        if _is_ident_start(self._peek(1)):
            self._advance(1)
            name = self._scan_ident_chars()
            if self._startswith("%>"):
                self._advance(2)
                return Token(
                    TokenType.METHOD_CALLKW, f".{name}%>", start_line, start_col, name
                )
            if self._startswith(">>"):
                self._advance(2)
                return Token(
                    TokenType.METHOD_CALLN, f".{name}>>", start_line, start_col, name
                )
            if self._peek() == ">":
                self._advance(1)
                return Token(
                    TokenType.METHOD_CALL0, f".{name}>", start_line, start_col, name
                )
            return Token(TokenType.ATTR_GET, f".{name}", start_line, start_col, name)

        if _is_ascii_digit(self._peek(1)):
            raise self._error(
                f"Leading-dot float '.{self._peek(1)}...' is not allowed",
                line=start_line,
                col=start_col,
                hint="Write a leading zero before the decimal point (e.g. '0.5').",
            )

        # Let standalone dot-prefixed operators (..>, ..=, ..2, .,2, .., .,, .^) match.
        return None

    def _scan_ident_or_qualified(self) -> Token:
        start_line, start_col = self.line, self.col
        name = self._scan_ident_chars()
        kind = classify_ident(name)

        # Qualified Stak module access: IDENT_CONST immediately followed by '.'
        if kind is TokenType.IDENT_CONST and self._peek() == ".":
            self._advance(1)  # consume '.'
            sigil = self._peek()

            if sigil in ("&", "^", "?"):
                if not _is_ident_start(self._peek(1)):
                    raise self._error(
                        f"Expected PascalCase member name after '{name}.{sigil}'",
                        line=start_line,
                        col=start_col,
                    )
                self._advance(1)
                member = self._scan_ident_chars()
                if classify_ident(member) is not TokenType.IDENT_WORD:
                    raise self._error(
                        f"Invalid qualified member '{name}.{sigil}{member}'",
                        line=start_line,
                        col=start_col,
                        hint=f"'{name}.{sigil}Name' requires a PascalCase word or record name.",
                    )
                tok_kind = {
                    "&": TokenType.QUAL_REF,
                    "^": TokenType.QUAL_REC_NEW,
                    "?": TokenType.QUAL_REC_IS,
                }[sigil]
                return Token(
                    tok_kind,
                    f"{name}.{sigil}{member}",
                    start_line,
                    start_col,
                    (name, member),
                )

            if _is_ident_start(sigil):
                member = self._scan_ident_chars()
                m_kind = classify_ident(member)
                if m_kind is TokenType.IDENT_WORD:
                    return Token(
                        TokenType.QUAL_WORD,
                        f"{name}.{member}",
                        start_line,
                        start_col,
                        (name, member),
                    )
                if m_kind is TokenType.IDENT_CONST:
                    return Token(
                        TokenType.QUAL_CONST,
                        f"{name}.{member}",
                        start_line,
                        start_col,
                        (name, member),
                    )
                raise self._error(
                    f"Invalid qualified member '{name}.{member}'",
                    line=start_line,
                    col=start_col,
                    hint=(
                        "Stak module exports use PascalCase or ALL_CAPS (e.g. 'MOD.Word', 'MOD.CONST'). "
                        f"For Python FFI attributes/methods, add a space before the dot (e.g. '{name} .{member}')."
                    ),
                )

            raise self._error(
                f"Invalid qualified access after '{name}.'",
                line=start_line,
                col=start_col,
                hint=(
                    "Stak module exports use 'MOD.Word', 'MOD.CONST', 'MOD.&Word', 'MOD.^Rec', or 'MOD.?Rec'. "
                    "For Python FFI attributes/methods, put a space before the dot."
                ),
            )

        return Token(kind, name, start_line, start_col, name)

    def _next_token_after_skip(self) -> Token:
        start_line, start_col = self.line, self.col
        ch = self._peek()
        code = ord(ch)

        # 1. Strict 7-bit printable ASCII guard
        if code > 127:
            raise self._error(
                f"Non-ASCII character {ch!r} (U+{code:04X}) is not allowed in code position",
                line=start_line,
                col=start_col,
                hint="Stak code must be pure 7-bit ASCII; UTF-8 is only permitted inside strings and comments.",
            )
        if code < 0x20 or code == 0x7F:
            raise self._error(
                f"Invalid ASCII control character 0x{code:02X} in code position",
                line=start_line,
                col=start_col,
            )

        # 2. String literals
        if ch == '"':
            return self._scan_interp_string()
        if ch == "'":
            return self._scan_raw_string()

        # 3. Numeric literals (including negative literals with no space)
        if _is_ascii_digit(ch) or (ch == "-" and _is_ascii_digit(self._peek(1))):
            return self._scan_number()

        # 4. Hash literals (#1, #0, #_) before standalone # / #? / #:
        if ch == "#" and self._peek(1) in ("1", "0", "_"):
            lit_ch = self._peek(1)
            if _is_ident_continue(self._peek(2)):
                raise self._error(
                    f"Invalid hash literal '#{lit_ch}{self._peek(2)}...'",
                    line=start_line,
                    col=start_col,
                    hint="Valid hash literals are '#1' (true), '#0' (false), and '#_' (null).",
                )
            self._advance(2)
            if lit_ch == "1":
                return Token(TokenType.BOOL_LIT, "#1", start_line, start_col, True)
            if lit_ch == "0":
                return Token(TokenType.BOOL_LIT, "#0", start_line, start_col, False)
            return Token(TokenType.NULL_LIT, "#_", start_line, start_col, None)

        # 5. Delimiters & contract separator
        if self._startswith("%{"):
            self._advance(2)
            return Token(TokenType.MAP_OPEN, "%{", start_line, start_col, "%{")
        if ch == "[":
            self._advance(1)
            return Token(TokenType.LBRACKET, "[", start_line, start_col, "[")
        if ch == "]":
            self._advance(1)
            return Token(TokenType.RBRACKET, "]", start_line, start_col, "]")
        if ch == "{":
            self._advance(1)
            return Token(TokenType.LBRACE, "{", start_line, start_col, "{")
        if ch == "}":
            self._advance(1)
            return Token(TokenType.RBRACE, "}", start_line, start_col, "}")
        if ch == "(":
            self._contract_depth += 1
            self._advance(1)
            return Token(TokenType.LPAREN, "(", start_line, start_col, "(")
        if ch == ")":
            if self._contract_depth > 0:
                self._contract_depth -= 1
            self._advance(1)
            return Token(TokenType.RPAREN, ")", start_line, start_col, ")")
        if self._startswith("--"):
            if self._contract_depth > 0:
                self._advance(2)
                return Token(TokenType.CONTRACT_SEP, "--", start_line, start_col, "--")
            raise self._error(
                "Unexpected '--' outside stack-effect contract",
                line=start_line,
                col=start_col,
                hint="Stack-effect contracts use '( in -- out )' parentheses.",
            )

        # 6. Attached sigils (whitespace-sensitive)
        if ch == ":":
            return self._scan_colon()

        if ch == "&":
            if _is_ident_start(self._peek(1)):
                self._advance(1)
                name = self._scan_ident_chars()
                if classify_ident(name) is TokenType.IDENT_CONST:
                    raise self._error(
                        f"Cannot take callable reference '&{name}' of constant",
                        line=start_line,
                        col=start_col,
                        hint="'&' applies to words ('&Word') or local/implicit variables ('&fn').",
                    )
                return Token(TokenType.QUOTE_REF, f"&{name}", start_line, start_col, name)
            if not self._startswith("&&"):
                raise self._error(
                    "Unexpected '&'",
                    line=start_line,
                    col=start_col,
                    hint="Use '&&' for logical AND, or '&Word'/'&var' with no space for a callable reference.",
                )

        if ch == "@" and _is_ident_start(self._peek(1)):
            self._advance(1)
            name = self._scan_ident_chars()
            if classify_ident(name) is TokenType.IDENT_CONST:
                raise self._error(
                    f"Cannot invoke constant '@{name}'",
                    line=start_line,
                    col=start_col,
                    hint="'@name' invokes a quotation stored in a local variable or a named word.",
                )
            return Token(TokenType.INVOKE_REF, f"@{name}", start_line, start_col, name)

        if ch == ".":
            dot_tok = self._scan_dot()
            if dot_tok is not None:
                return dot_tok

        if ch == "^" and _is_ident_start(self._peek(1)):
            self._advance(1)
            name = self._scan_ident_chars()
            if classify_ident(name) is not TokenType.IDENT_WORD:
                raise self._error(
                    f"Invalid record constructor '^{name}'",
                    line=start_line,
                    col=start_col,
                    hint="Record names must be PascalCase with at least one lowercase letter (e.g. '^Vec').",
                )
            return Token(TokenType.REC_NEW, f"^{name}", start_line, start_col, name)

        if ch == "?" and _is_ident_start(self._peek(1)):
            self._advance(1)
            name = self._scan_ident_chars()
            if classify_ident(name) is not TokenType.IDENT_WORD:
                raise self._error(
                    f"Invalid record predicate '?{name}'",
                    line=start_line,
                    col=start_col,
                    hint="Record names must be PascalCase with at least one lowercase letter (e.g. '?Vec').",
                )
            return Token(TokenType.REC_IS, f"?{name}", start_line, start_col, name)

        # 7. Identifiers & qualified Stak module access
        if _is_ident_start(ch):
            return self._scan_ident_or_qualified()

        # 8. Standalone operators (maximal munch, longest match first)
        for op in OPERATORS_BY_FIRST_CHAR.get(ch, ()):
            if self._startswith(op):
                if op[-1].isalnum() and _is_ident_continue(self._peek(len(op))):
                    continue
                self._advance(len(op))
                return Token(TokenType.OP, op, start_line, start_col, op)

        # 9. Helpful diagnostics for common traps & unrecognized punctuation
        if ch == ",":
            raise self._error(
                "Unexpected ','",
                line=start_line,
                col=start_col,
                hint="Stak separates items with whitespace, not commas (did you mean '.,' to drop or ',.' to nip?).",
            )
        if ch == "=":
            raise self._error(
                "Unexpected '='",
                line=start_line,
                col=start_col,
                hint="Use ':x' to bind locals, ':=x' to reassign, '=:' to define words, or '==' for equality.",
            )
        if ch == "|":
            raise self._error(
                "Unexpected '|'",
                line=start_line,
                col=start_col,
                hint="Use '||' for logical OR, '|>' for dip, or '|:' for bi.",
            )
        if ch == "^":
            raise self._error(
                "Unexpected '^'",
                line=start_line,
                col=start_col,
                hint="Use '^Word' to construct a record, '^=' to define one, '^!' to return early, or '^<' / '^>' to sort.",
            )
        if ch == "?":
            raise self._error(
                "Unexpected '?'",
                line=start_line,
                col=start_col,
                hint="Use '?Word' for record type checks, or combinators '?:' / '?.' / '?!' / '?~' / '??' / '?>'.",
            )
        if ch == ".":
            raise self._error(
                "Unexpected '.'",
                line=start_line,
                col=start_col,
                hint="Use '.name' for field access (no space), or stack ops '..' / '.,' / '.^'.",
            )
        raise self._error(
            f"Unexpected character {ch!r}",
            line=start_line,
            col=start_col,
        )

    def tokenize(self) -> list[Token]:
        """Scan the entire source string and return all tokens ending with EOF."""
        tokens: list[Token] = []
        while True:
            self._skip_ws_and_comments()
            if self.pos >= self.length:
                tokens.append(Token(TokenType.EOF, "", self.line, self.col, None))
                return tokens
            tokens.append(self._next_token_after_skip())


def tokenize(source: str, file: str = "<stdin>") -> list[Token]:
    """Convenience helper to lex Stak source into a list of Tokens."""
    return Lexer(source, file=file).tokenize()


__all__ = ["Lexer", "classify_ident", "tokenize"]
