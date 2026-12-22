"""Recursive-descent postfix parser for Stak v1.0."""

from __future__ import annotations

import re
from typing import Sequence

from .ast_nodes import (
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
    Node,
    Op,
    Program,
    QualOp,
    Quotation,
    QuoteRef,
    RecordDef,
    RecordOp,
    RefKind,
    Slot,
    VALID_BUILTIN_TYPE_TAGS,
    VarRef,
    WordCall,
    WordDef,
)
from .errors import ParseError, Span
from .lexer import classify_ident, tokenize
from .tokens import ExprChunk, LiteralChunk, Token, TokenType

_FIELD_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_POSTFIX_DEF_OPS = frozenset({"=:", "^=", "=>", "=%"})


def _token_end(tok: Token) -> tuple[int, int]:
    """Compute exclusive 1-based `(end_line, end_col)` for a token."""
    if not tok.lexeme:
        return tok.line, tok.col
    if "\n" not in tok.lexeme:
        return tok.line, tok.col + len(tok.lexeme)
    lines = tok.lexeme.split("\n")
    return tok.line + len(lines) - 1, len(lines[-1]) + 1


def _ref_kind(name: str) -> RefKind:
    tok_type = classify_ident(name)
    if tok_type is TokenType.IDENT_WORD:
        return "word"
    if tok_type is TokenType.IDENT_LOCAL:
        return "local"
    return "implicit"


class Parser:
    """Recursive-descent parser producing a Stak `Program` AST from a token stream."""

    def __init__(
        self,
        tokens: Sequence[Token],
        *,
        file: str = "<stdin>",
        source: str | None = None,
    ) -> None:
        toks = tuple(tokens)
        if not toks:
            toks = (Token(TokenType.EOF, "", 1, 1, None),)
        elif toks[-1].kind is not TokenType.EOF:
            end_line, end_col = _token_end(toks[-1])
            toks = (*toks, Token(TokenType.EOF, "", end_line, end_col, None))
        self.tokens: tuple[Token, ...] = toks
        self.file = file
        self.source = source
        self.pos = 0

    def _peek(self, offset: int = 0) -> Token:
        idx = self.pos + offset
        if idx >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[idx]

    def _advance(self) -> Token:
        tok = self._peek()
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return tok

    def _at_eof(self) -> bool:
        return self._peek().kind is TokenType.EOF

    def _span_of(self, tok: Token) -> Span:
        end_line, end_col = _token_end(tok)
        return Span(
            file=self.file,
            line=tok.line,
            col=tok.col,
            end_line=end_line,
            end_col=end_col,
        )

    def _span_between(self, start: Token | Span, end: Token | Span) -> Span:
        if isinstance(start, Token):
            s_line, s_col = start.line, start.col
        else:
            s_line, s_col = start.line, start.col

        if isinstance(end, Token):
            e_line, e_col = _token_end(end)
        else:
            e_line = end.end_line if end.end_line is not None else end.line
            e_col = end.end_col if end.end_col is not None else end.col

        return Span(
            file=self.file,
            line=s_line,
            col=s_col,
            end_line=e_line,
            end_col=e_col,
        )

    def _error(
        self,
        msg: str,
        tok: Token,
        *,
        hint: str | None = None,
    ) -> ParseError:
        return ParseError(
            msg,
            file=self.file,
            line=tok.line,
            col=tok.col,
            hint=hint,
            source=self.source,
        )

    def parse_program(self) -> Program:
        """Parse a full token stream into a `Program` node."""
        items: list[Node] = []
        while not self._at_eof():
            items.append(self.parse_item())
        eof = self._peek()
        if items:
            span = self._span_between(items[0].span, items[-1].span)
        else:
            span = Span(
                file=self.file,
                line=1,
                col=1,
                end_line=eof.line,
                end_col=eof.col,
            )
        return Program(tuple(items), span)

    def _parse_expr_sequence_until_eof(self) -> tuple[Node, ...]:
        """Parse a sequence of expressions (used for string interpolation chunks)."""
        nodes: list[Node] = []
        while not self._at_eof():
            nodes.append(self.parse_expr())
        return tuple(nodes)

    def parse_item(self) -> Node:
        """Parse a statement-level item: definition, import, or expression."""
        node = self.parse_expr()
        nxt = self._peek()
        if nxt.kind is TokenType.OP and nxt.value in _POSTFIX_DEF_OPS:
            op_tok = self._advance()
            op = op_tok.value

            if op == "=:":
                return self._finish_word_def(node, op_tok)
            if op == "^=":
                return self._finish_record_def(node, op_tok)
            if op == "=>":
                return self._finish_import_stak(node, op_tok)
            if op == "=%":
                return self._finish_import_py(node, op_tok)

        return node

    def _finish_word_def(self, node: Node, op_tok: Token) -> WordDef:
        if not isinstance(node, Quotation):
            raise self._error(
                "Word definition '=:' must immediately follow a quotation '[ ... ]'",
                op_tok,
                hint="Define words as '[ body ] =: WordName' or '[ body ] ( in -- out ) =: WordName'.",
            )
        target = self._peek()
        if target.kind is not TokenType.IDENT_WORD:
            got = "end of input" if target.kind is TokenType.EOF else repr(target.lexeme)
            raise self._error(
                f"Expected PascalCase word name after '=:', got {got}",
                target,
                hint="Word names must start with an uppercase letter and contain at least one lowercase letter (e.g. 'Double', 'FizzBuzz').",
            )
        self._advance()
        return WordDef(
            target.value,
            node.body,
            node.contract,
            self._span_between(node.span, target),
        )

    def _finish_record_def(self, node: Node, op_tok: Token) -> RecordDef:
        if not isinstance(node, ListLit):
            raise self._error(
                "Record definition '^=' must immediately follow a field-name list '{ ... }'",
                op_tok,
                hint='Define records as \'{ "x" "y" } ^= Vec\'.',
            )
        target = self._peek()
        if target.kind is not TokenType.IDENT_WORD:
            got = "end of input" if target.kind is TokenType.EOF else repr(target.lexeme)
            raise self._error(
                f"Expected PascalCase record name after '^=', got {got}",
                target,
                hint="Record names must be PascalCase with at least one lowercase letter (e.g. 'Vec', 'User').",
            )
        self._advance()

        fields: list[str] = []
        seen: set[str] = set()
        for item in node.items:
            if not isinstance(item, Literal) or not isinstance(item.value, str):
                raise ParseError(
                    f"Record '{target.value}' field names must be plain string literals",
                    file=self.file,
                    line=item.span.line,
                    col=item.span.col,
                    hint='List plain string field names like \'{ "x" "y" } ^= Vec\'.',
                    source=self.source,
                )
            field_name = item.value
            if not _FIELD_IDENT_RE.match(field_name):
                raise ParseError(
                    f"Invalid field name {field_name!r} in record '{target.value}'",
                    file=self.file,
                    line=item.span.line,
                    col=item.span.col,
                    hint="Record field names must be valid ASCII identifiers matching [a-zA-Z_][a-zA-Z0-9_]*.",
                    source=self.source,
                )
            if field_name in seen:
                raise ParseError(
                    f"Duplicate field name {field_name!r} in record '{target.value}'",
                    file=self.file,
                    line=item.span.line,
                    col=item.span.col,
                    source=self.source,
                )
            seen.add(field_name)
            fields.append(field_name)

        return RecordDef(
            target.value,
            tuple(fields),
            self._span_between(node.span, target),
        )

    def _finish_import_stak(self, node: Node, op_tok: Token) -> ImportStak:
        if not isinstance(node, Literal) or not isinstance(node.value, str):
            raise self._error(
                "Stak module import '=>' requires a plain (non-interpolated) string path",
                op_tok,
                hint='Import local Stak modules as \'"./utils.sk" => UTILS\'.',
            )
        if not node.value:
            raise ParseError(
                "Stak module import path cannot be empty",
                file=self.file,
                line=node.span.line,
                col=node.span.col,
                source=self.source,
            )
        target = self._peek()
        if target.kind is not TokenType.IDENT_CONST:
            got = "end of input" if target.kind is TokenType.EOF else repr(target.lexeme)
            raise self._error(
                f"Expected ALL_CAPS module alias after '=>', got {got}",
                target,
                hint='Module namespaces must be ALL_CAPS constants (e.g. \'"./utils.sk" => UTILS\').',
            )
        self._advance()
        return ImportStak(
            node.value,
            target.value,
            self._span_between(node.span, target),
        )

    def _finish_import_py(self, node: Node, op_tok: Token) -> ImportPy:
        if not isinstance(node, Literal) or not isinstance(node.value, str):
            raise self._error(
                "Python module import '=%' requires a plain (non-interpolated) string module name",
                op_tok,
                hint='Import Python modules as \'"json" =% JSON\'.',
            )
        if not node.value:
            raise ParseError(
                "Python module import name cannot be empty",
                file=self.file,
                line=node.span.line,
                col=node.span.col,
                source=self.source,
            )
        target = self._peek()
        if target.kind is not TokenType.IDENT_CONST:
            got = "end of input" if target.kind is TokenType.EOF else repr(target.lexeme)
            raise self._error(
                f"Expected ALL_CAPS module alias after '=%', got {got}",
                target,
                hint='Python module aliases must be ALL_CAPS constants (e.g. \'"math" =% MATH\').',
            )
        self._advance()
        return ImportPy(
            node.value,
            target.value,
            self._span_between(node.span, target),
        )

    def parse_expr(self) -> Node:
        """Parse a single postfix expression node."""
        tok = self._peek()
        kind = tok.kind

        # Literals
        if kind in (
            TokenType.INT_LIT,
            TokenType.FLOAT_LIT,
            TokenType.BOOL_LIT,
            TokenType.NULL_LIT,
            TokenType.STRING_RAW,
        ):
            self._advance()
            return Literal(tok.value, self._span_of(tok))

        if kind is TokenType.STRING_INTERP:
            self._advance()
            return self._build_string_node(tok)

        # Compound expressions
        if kind is TokenType.LBRACKET:
            return self._parse_quotation()

        if kind is TokenType.LBRACE:
            return self._parse_list_lit()

        if kind is TokenType.MAP_OPEN:
            return self._parse_map_lit()

        if kind is TokenType.DESTRUCT_LIST_OPEN:
            return self._parse_destruct_list()

        if kind is TokenType.DESTRUCT_MAP_OPEN:
            return self._parse_destruct_map()

        # Bindings
        if kind is TokenType.BIND_IMMUT:
            self._advance()
            return Bind(tok.value, "immut", self._span_of(tok))
        if kind is TokenType.BIND_MUT:
            self._advance()
            return Bind(tok.value, "mut", self._span_of(tok))
        if kind is TokenType.ASSIGN_MUT:
            self._advance()
            return Bind(tok.value, "assign", self._span_of(tok))
        if kind is TokenType.BIND_CONST:
            self._advance()
            return Bind(tok.value, "const", self._span_of(tok))

        # Callable references & invocation sigils
        if kind is TokenType.QUOTE_REF:
            self._advance()
            return QuoteRef(tok.value, _ref_kind(tok.value), self._span_of(tok))
        if kind is TokenType.INVOKE_REF:
            self._advance()
            return InvokeRef(tok.value, _ref_kind(tok.value), self._span_of(tok))

        # Attributes & Python methods
        if kind is TokenType.ATTR_GET:
            self._advance()
            return AttrOp(tok.value, "get", self._span_of(tok))
        if kind is TokenType.ATTR_SET:
            self._advance()
            return AttrOp(tok.value, "set", self._span_of(tok))
        if kind is TokenType.ATTR_MUT:
            self._advance()
            return AttrOp(tok.value, "mut", self._span_of(tok))
        if kind is TokenType.METHOD_CALL0:
            self._advance()
            return MethodCall(tok.value, "0", self._span_of(tok))
        if kind is TokenType.METHOD_CALLN:
            self._advance()
            return MethodCall(tok.value, "n", self._span_of(tok))
        if kind is TokenType.METHOD_CALLKW:
            self._advance()
            return MethodCall(tok.value, "kw", self._span_of(tok))

        # Record sigils
        if kind is TokenType.REC_NEW:
            self._advance()
            return RecordOp(tok.value, "new", self._span_of(tok))
        if kind is TokenType.REC_IS:
            self._advance()
            return RecordOp(tok.value, "is", self._span_of(tok))

        # Qualified Stak module members
        if kind is TokenType.QUAL_WORD:
            self._advance()
            mod, member = tok.value
            return QualOp(mod, member, "word", self._span_of(tok))
        if kind is TokenType.QUAL_CONST:
            self._advance()
            mod, member = tok.value
            return QualOp(mod, member, "const", self._span_of(tok))
        if kind is TokenType.QUAL_REF:
            self._advance()
            mod, member = tok.value
            return QualOp(mod, member, "ref", self._span_of(tok))
        if kind is TokenType.QUAL_REC_NEW:
            self._advance()
            mod, member = tok.value
            return QualOp(mod, member, "rec_new", self._span_of(tok))
        if kind is TokenType.QUAL_REC_IS:
            self._advance()
            mod, member = tok.value
            return QualOp(mod, member, "rec_is", self._span_of(tok))

        # Bare identifiers
        if kind is TokenType.IDENT_LOCAL:
            self._advance()
            return VarRef(tok.value, "local", self._span_of(tok))
        if kind is TokenType.IDENT_CONST:
            self._advance()
            return VarRef(tok.value, "const", self._span_of(tok))
        if kind is TokenType.IDENT_IMPLICIT:
            self._advance()
            return VarRef(tok.value, "implicit", self._span_of(tok))
        if kind is TokenType.IDENT_WORD:
            self._advance()
            return WordCall(tok.value, self._span_of(tok))

        # Standalone operators
        if kind is TokenType.OP:
            if tok.value in _POSTFIX_DEF_OPS:
                raise self._error(
                    f"Unexpected '{tok.value}' in expression position",
                    tok,
                    hint="Definitions ('=:', '^=') and imports ('=>', '=%') must appear at top-level or inside a quotation, immediately after their target literal/block.",
                )
            self._advance()
            return Op(tok.value, self._span_of(tok))

        # Stray delimiters & contract punctuation
        if kind is TokenType.LPAREN:
            raise self._error(
                "Unexpected '(' — Stak is strictly postfix and does not use parentheses for grouping",
                tok,
                hint="Parentheses '( in -- out )' are only valid as stack-effect contracts immediately after a quotation '[ ... ]'.",
            )
        if kind is TokenType.RPAREN:
            raise self._error("Unexpected ')' without matching '('", tok)
        if kind is TokenType.RBRACKET:
            raise self._error("Unexpected ']' without matching '['", tok)
        if kind is TokenType.RBRACE:
            raise self._error("Unexpected '}' without matching '{', '%{', ':{', or ':%{'", tok)
        if kind is TokenType.CONTRACT_SEP:
            raise self._error("Unexpected '--' outside stack-effect contract", tok)
        if kind is TokenType.COLON:
            raise self._error("Unexpected ':' outside stack-effect contract", tok)

        raise self._error("Unexpected end of input", tok)

    def _build_string_node(self, tok: Token) -> Literal | InterpString:
        span = self._span_of(tok)
        if tok.is_plain_string:
            return Literal(tok.plain_string_value(), span)

        parts: list[str | tuple[Node, ...]] = []
        raw_parts: tuple[LiteralChunk | ExprChunk, ...] = tok.value
        for chunk in raw_parts:
            if isinstance(chunk, LiteralChunk):
                parts.append(chunk.text)
            else:
                if chunk.tokens:
                    last_line, last_col = _token_end(chunk.tokens[-1])
                else:
                    last_line, last_col = chunk.line, chunk.col
                sub_eof = Token(TokenType.EOF, "", last_line, last_col, None)
                sub_parser = Parser(
                    (*chunk.tokens, sub_eof),
                    file=self.file,
                    source=self.source,
                )
                parts.append(sub_parser._parse_expr_sequence_until_eof())
        return InterpString(tuple(parts), span)

    def _parse_quotation(self) -> Quotation:
        open_tok = self._advance()  # consume '['
        body: list[Node] = []
        while not self._at_eof() and self._peek().kind is not TokenType.RBRACKET:
            body.append(self.parse_item())
        if self._at_eof():
            raise self._error(
                "Unterminated quotation '['",
                open_tok,
                hint="Close every '[' quotation with a matching ']'.",
            )
        close_tok = self._advance()  # consume ']'

        contract: Contract | None = None
        end_ref: Token | Span = close_tok
        if self._peek().kind is TokenType.LPAREN:
            contract = self._parse_contract()
            end_ref = contract.span

        return Quotation(tuple(body), contract, self._span_between(open_tok, end_ref))

    def _parse_list_lit(self) -> ListLit:
        open_tok = self._advance()  # consume '{'
        items: list[Node] = []
        while not self._at_eof() and self._peek().kind is not TokenType.RBRACE:
            items.append(self.parse_expr())
        if self._at_eof():
            raise self._error(
                "Unterminated list literal '{'",
                open_tok,
                hint="Close every '{' list literal with a matching '}'.",
            )
        close_tok = self._advance()  # consume '}'
        return ListLit(tuple(items), self._span_between(open_tok, close_tok))

    def _parse_map_lit(self) -> MapLit:
        open_tok = self._advance()  # consume '%{'
        items: list[Node] = []
        while not self._at_eof() and self._peek().kind is not TokenType.RBRACE:
            items.append(self.parse_expr())
        if self._at_eof():
            raise self._error(
                "Unterminated map literal '%{'",
                open_tok,
                hint="Close every '%{' map literal with a matching '}'.",
            )
        close_tok = self._advance()  # consume '}'
        return MapLit(tuple(items), self._span_between(open_tok, close_tok))

    def _parse_destruct_list(self) -> DestructList:
        open_tok = self._advance()  # consume ':{'
        targets: list[str] = []
        rest: str | None = None

        while not self._at_eof() and self._peek().kind is not TokenType.RBRACE:
            tok = self._peek()
            if rest is not None:
                raise self._error(
                    f"Unexpected {tok.lexeme!r} after rest target '*{rest}' in list destructuring",
                    tok,
                    hint="The rest target '*tail' must be the last item before '}'.",
                )

            if tok.kind is TokenType.OP and tok.value == "*":
                star_tok = self._advance()
                name_tok = self._peek()
                if name_tok.kind not in (TokenType.IDENT_LOCAL, TokenType.IDENT_IMPLICIT):
                    got = "end of input" if name_tok.kind is TokenType.EOF else repr(name_tok.lexeme)
                    raise self._error(
                        f"Expected local variable name after '*' in list destructuring, got {got}",
                        name_tok if name_tok.kind is not TokenType.EOF else star_tok,
                        hint="Use ':{ head *tail }' or ':{ head *_ }' with a lowercase local name.",
                    )
                self._advance()
                rest = name_tok.value
                continue

            if tok.kind in (TokenType.IDENT_LOCAL, TokenType.IDENT_IMPLICIT):
                self._advance()
                targets.append(tok.value)
                continue

            raise self._error(
                f"Invalid target {tok.lexeme!r} in list destructuring ':{{ ... }}'",
                tok,
                hint="List destructuring targets must be local names, '_', or a trailing '*rest'.",
            )

        if self._at_eof():
            raise self._error(
                "Unterminated list destructuring ':{'",
                open_tok,
                hint="Close ':{' with a matching '}'.",
            )
        close_tok = self._advance()  # consume '}'
        return DestructList(tuple(targets), rest, self._span_between(open_tok, close_tok))

    def _parse_destruct_map(self) -> DestructMap:
        open_tok = self._advance()  # consume ':%{'
        keys: list[str] = []

        while not self._at_eof() and self._peek().kind is not TokenType.RBRACE:
            tok = self._peek()
            if tok.kind is not TokenType.IDENT_LOCAL:
                raise self._error(
                    f"Invalid target {tok.lexeme!r} in map destructuring ':%{{ ... }}'",
                    tok,
                    hint="Map destructuring binds lowercase local names matching map keys (e.g. ':%{ host port }').",
                )
            self._advance()
            keys.append(tok.value)

        if self._at_eof():
            raise self._error(
                "Unterminated map destructuring ':%{'",
                open_tok,
                hint="Close ':%{' with a matching '}'.",
            )
        close_tok = self._advance()  # consume '}'
        return DestructMap(tuple(keys), self._span_between(open_tok, close_tok))

    def _parse_contract(self) -> Contract:
        open_tok = self._advance()  # consume '('
        inputs: list[Slot] = []
        outputs: list[Slot] = []

        # Parse input slots before '--'
        while not self._at_eof() and self._peek().kind not in (
            TokenType.CONTRACT_SEP,
            TokenType.RPAREN,
        ):
            inputs.append(self._parse_contract_slot())

        if self._at_eof():
            raise self._error(
                "Unterminated stack-effect contract '('",
                open_tok,
                hint="Stack-effect contracts must have the form '( in1 in2 -- out1 )'.",
            )
        if self._peek().kind is TokenType.RPAREN:
            raise self._error(
                "Missing '--' separator in stack-effect contract",
                self._peek(),
                hint="Separate input and output slots with '--' (e.g. '( -- )' or '( a b -- sum )').",
            )

        self._advance()  # consume '--'

        # Parse output slots after '--'
        while not self._at_eof() and self._peek().kind is not TokenType.RPAREN:
            if self._peek().kind is TokenType.CONTRACT_SEP:
                raise self._error(
                    "Duplicate '--' separator in stack-effect contract",
                    self._peek(),
                    hint="A stack-effect contract may contain only one '--' separator.",
                )
            outputs.append(self._parse_contract_slot())

        if self._at_eof():
            raise self._error(
                "Unterminated stack-effect contract '('",
                open_tok,
                hint="Close the stack-effect contract with ')'.",
            )
        close_tok = self._advance()  # consume ')'
        return Contract(
            tuple(inputs),
            tuple(outputs),
            self._span_between(open_tok, close_tok),
        )

    def _parse_contract_slot(self) -> Slot:
        start_tok = self._peek()
        variadic = False
        if start_tok.kind is TokenType.OP and start_tok.value == "*":
            variadic = True
            self._advance()

        tok = self._peek()
        bracketed = False
        name: str
        end_tok: Token

        if tok.kind is TokenType.LBRACKET:
            bracketed = True
            lbrack = self._advance()
            inner = self._peek()
            if inner.kind not in (TokenType.IDENT_LOCAL, TokenType.IDENT_IMPLICIT):
                got = "end of input" if inner.kind is TokenType.EOF else repr(inner.lexeme)
                raise self._error(
                    f"Expected local slot name inside '[...]' in stack-effect contract, got {got}",
                    inner if inner.kind is not TokenType.EOF else lbrack,
                    hint="Quotation slots in contracts use '[fn]' or '[q]'.",
                )
            self._advance()
            name = inner.value
            rbrack = self._peek()
            if rbrack.kind is not TokenType.RBRACKET:
                got = "end of input" if rbrack.kind is TokenType.EOF else repr(rbrack.lexeme)
                raise self._error(
                    f"Expected ']' to close quotation slot '[{name}' in contract, got {got}",
                    rbrack if rbrack.kind is not TokenType.EOF else lbrack,
                )
            end_tok = self._advance()
        elif tok.kind in (TokenType.IDENT_LOCAL, TokenType.IDENT_IMPLICIT):
            end_tok = self._advance()
            name = tok.value
        else:
            got = "end of input" if tok.kind is TokenType.EOF else repr(tok.lexeme)
            raise self._error(
                f"Expected slot name in stack-effect contract, got {got}",
                tok,
                hint="Contract slots are lowercase names ('a', 'n:int'), quotation slots ('[fn]'), or variadic ('*rest').",
            )

        type_tag: str | None = "quot" if bracketed else None
        if self._peek().kind is TokenType.COLON:
            colon_tok = self._advance()
            tag_tok = self._peek()
            if tag_tok.kind is TokenType.IDENT_LOCAL:
                if tag_tok.value not in VALID_BUILTIN_TYPE_TAGS:
                    valid_list = ", ".join(sorted(VALID_BUILTIN_TYPE_TAGS))
                    raise self._error(
                        f"Unknown built-in type tag ':{tag_tok.value}' in stack-effect contract",
                        tag_tok,
                        hint=f"Built-in type tags are: {valid_list}. Custom record types must be PascalCase (e.g. ':Vec').",
                    )
                self._advance()
                parsed_tag = tag_tok.value
                end_tok = tag_tok
            elif tag_tok.kind is TokenType.IDENT_WORD:
                self._advance()
                parsed_tag = tag_tok.value
                end_tok = tag_tok
            else:
                got = "end of input" if tag_tok.kind is TokenType.EOF else repr(tag_tok.lexeme)
                raise self._error(
                    f"Expected type tag after ':' in stack-effect contract, got {got}",
                    tag_tok if tag_tok.kind is not TokenType.EOF else colon_tok,
                    hint="Use a built-in type tag (int, float, num, str, bool, null, list, map, quot, any) or a PascalCase record name.",
                )

            if bracketed and parsed_tag != "quot":
                raise self._error(
                    f"Quotation slot '[{name}]' cannot have non-quot type tag ':{parsed_tag}'",
                    tag_tok,
                    hint="Bracketed slots '[fn]' implicitly have type 'quot'; remove the type tag or use ':quot'.",
                )
            type_tag = parsed_tag

        return Slot(
            name,
            type_tag,
            variadic,
            bracketed,
            self._span_between(start_tok, end_tok),
        )


def parse_tokens(
    tokens: Sequence[Token],
    *,
    file: str = "<stdin>",
    source: str | None = None,
) -> Program:
    """Parse a pre-tokenized stream into a `Program` AST."""
    return Parser(tokens, file=file, source=source).parse_program()


def parse(source: str, file: str = "<stdin>") -> Program:
    """Lex and parse Stak `.sk` source code into a `Program` AST."""
    tokens = tokenize(source, file=file)
    return parse_tokens(tokens, file=file, source=source)


__all__ = ["Parser", "parse", "parse_tokens"]
