"""Token definitions and complete operator catalog for Stak v1.0."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import Any


class TokenType(Enum):
    # Literals
    INT_LIT = auto()
    FLOAT_LIT = auto()
    BOOL_LIT = auto()
    NULL_LIT = auto()
    STRING_RAW = auto()
    STRING_INTERP = auto()

    # Identifiers (4 disjoint case-based roles)
    IDENT_LOCAL = auto()
    IDENT_WORD = auto()
    IDENT_CONST = auto()
    IDENT_IMPLICIT = auto()

    # Attached sigils — variable, constant & destructuring
    BIND_IMMUT = auto()
    BIND_MUT = auto()
    ASSIGN_MUT = auto()
    BIND_CONST = auto()
    DESTRUCT_LIST_OPEN = auto()
    DESTRUCT_MAP_OPEN = auto()

    # Attached sigils — callable & reference
    QUOTE_REF = auto()
    INVOKE_REF = auto()

    # Attached sigils — attributes & Python methods
    ATTR_GET = auto()
    ATTR_SET = auto()
    ATTR_MUT = auto()
    METHOD_CALL0 = auto()
    METHOD_CALLN = auto()
    METHOD_CALLKW = auto()

    # Attached sigils — records
    REC_NEW = auto()
    REC_IS = auto()

    # Qualified Stak module member access (MOD.Member)
    QUAL_WORD = auto()
    QUAL_CONST = auto()
    QUAL_REF = auto()
    QUAL_REC_NEW = auto()
    QUAL_REC_IS = auto()

    # Delimiters & stack-effect contract punctuation
    LBRACKET = auto()      # [
    RBRACKET = auto()      # ]
    LBRACE = auto()        # {
    RBRACE = auto()        # }
    MAP_OPEN = auto()      # %{
    LPAREN = auto()        # (
    RPAREN = auto()        # )
    CONTRACT_SEP = auto()  # -- (inside contracts)
    COLON = auto()         # : (type tag separator inside contracts)

    # Standalone operators & stdlib digraphs
    OP = auto()

    # End of input
    EOF = auto()


@dataclass(frozen=True, slots=True)
class LiteralChunk:
    """Plain text chunk inside an interpolated string literal."""

    text: str


@dataclass(frozen=True, slots=True)
class ExprChunk:
    """Embedded Stak expression chunk (`{expr}`) inside an interpolated string."""

    tokens: tuple[Token, ...]
    line: int
    col: int


@dataclass(frozen=True, slots=True)
class Token:
    """A single lexical token with 1-based source coordinates."""

    kind: TokenType
    lexeme: str
    line: int
    col: int
    value: Any = None

    @property
    def is_plain_string(self) -> bool:
        """True if this token is a string literal with no `{expr}` interpolations."""
        if self.kind is TokenType.STRING_RAW:
            return True
        if self.kind is TokenType.STRING_INTERP:
            parts: tuple[LiteralChunk | ExprChunk, ...] = self.value
            return all(isinstance(p, LiteralChunk) for p in parts)
        return False

    def plain_string_value(self) -> str:
        """Extract the plain Python str from a non-interpolated string token."""
        if self.kind is TokenType.STRING_RAW:
            return str(self.value)
        if self.kind is TokenType.STRING_INTERP:
            parts: tuple[LiteralChunk | ExprChunk, ...] = self.value
            if all(isinstance(p, LiteralChunk) for p in parts):
                return "".join(p.text for p in parts if isinstance(p, LiteralChunk))
        raise ValueError(f"Token {self!r} is not a plain string")


# Complete catalog of all 103 standalone operators in Stak v1.0, grouped by domain.
OPERATOR_GROUPS: dict[str, tuple[str, ...]] = {
    "stack": (
        "..", "..2", ".,", ".,2", "><", ".^", "~>", "<~", ",.", "<>", "#?",
    ),
    "arith": (
        "+", "-", "*", "/", "//", "%", "**", "~-",
    ),
    "cmp_logic": (
        "==", "!=", "<", "<=", ">", ">=", "&&", "||", "!", "??", "~=",
    ),
    "control": (
        "@", "?:", "?.", "?!", "@:", "#:", "~:", "?~", "!:", "|>", "<|", "|:", "!?", "!!", "^!",
    ),
    "def_import_ffi": (
        "=:", "^=", "=>", "=%", "@>", "@%>",
    ),
    "collections": (
        "#", "$", "$:", "..>", "..=", "<+", "+>", "^<", "^>",
        "%-", "%+", "%:", "++", "~|", "~^", "~_", "~/",
    ),
    "mutating": (
        "!<+", "!<-", "!:=", "!-",
    ),
    "conversion": (
        ">i", ">f", ">s", ">b", ">l", ">m", "??t",
    ),
    "io": (
        "<<", "<.", "<!", "?>", "?>p",
    ),
    "fs": (
        "$<", "$>", "$>>", "$?", "$*", "$+", "$-", "$/",
    ),
    "json": (
        "%<", "%>", "%>>",
    ),
    "regex": (
        "/?", "/$", "/~", "/|",
    ),
    "shell": (
        "!$", "!$?", "!#", "!~",
    ),
}

# Flat frozenset of all valid standalone operators.
ALL_OPERATORS: frozenset[str] = frozenset(
    op for ops in OPERATOR_GROUPS.values() for op in ops
)

# Operators sorted by length descending for maximal-munch matching.
OPERATORS_BY_LENGTH: tuple[str, ...] = tuple(
    sorted(ALL_OPERATORS, key=lambda s: (-len(s), s))
)

# Operators grouped by first character (longest first) for fast O(1) prefix lookup.
OPERATORS_BY_FIRST_CHAR: dict[str, tuple[str, ...]] = {}
for _op in OPERATORS_BY_LENGTH:
    OPERATORS_BY_FIRST_CHAR.setdefault(_op[0], ())
    OPERATORS_BY_FIRST_CHAR[_op[0]] = (*OPERATORS_BY_FIRST_CHAR[_op[0]], _op)


__all__ = [
    "ALL_OPERATORS",
    "ExprChunk",
    "LiteralChunk",
    "OPERATORS_BY_FIRST_CHAR",
    "OPERATORS_BY_LENGTH",
    "OPERATOR_GROUPS",
    "Token",
    "TokenType",
]
