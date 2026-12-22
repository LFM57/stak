"""Immutable AST node definitions and pretty-printer for Stak v1.0."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal as TypingLiteral, TypeAlias

from .errors import Span

BindMode: TypeAlias = TypingLiteral["immut", "mut", "assign", "const"]
VarKind: TypeAlias = TypingLiteral["local", "const", "implicit"]
RefKind: TypeAlias = TypingLiteral["word", "local", "implicit"]
AttrMode: TypeAlias = TypingLiteral["get", "set", "mut"]
MethodArity: TypeAlias = TypingLiteral["0", "n", "kw"]
RecordMode: TypeAlias = TypingLiteral["new", "is"]
QualMode: TypeAlias = TypingLiteral["word", "const", "ref", "rec_new", "rec_is"]

VALID_BUILTIN_TYPE_TAGS: frozenset[str] = frozenset(
    {
        "int",
        "float",
        "num",
        "str",
        "bool",
        "null",
        "list",
        "map",
        "quot",
        "any",
    }
)


@dataclass(frozen=True, slots=True)
class Program:
    """Root AST node representing a complete Stak module or script."""

    items: tuple[Node, ...]
    span: Span


@dataclass(frozen=True, slots=True)
class Literal:
    """Primitive literal: int, float, bool, None (`#_`), or plain str."""

    value: int | float | bool | None | str
    span: Span


@dataclass(frozen=True, slots=True)
class InterpString:
    """Interpolated string literal containing plain text chunks and embedded expressions."""

    parts: tuple[str | tuple[Node, ...], ...]
    span: Span


@dataclass(frozen=True, slots=True)
class Slot:
    """Single input or output slot inside a stack-effect contract `( in -- out )`."""

    name: str
    type_tag: str | None
    variadic: bool
    bracketed: bool
    span: Span


@dataclass(frozen=True, slots=True)
class Contract:
    """Stack-effect contract `( i1 i2 -- o1 )` attached to a quotation or word."""

    inputs: tuple[Slot, ...]
    outputs: tuple[Slot, ...]
    span: Span


@dataclass(frozen=True, slots=True)
class Quotation:
    """Deferred executable code block `[ ... ]` with optional stack-effect contract."""

    body: tuple[Node, ...]
    contract: Contract | None
    span: Span


@dataclass(frozen=True, slots=True)
class ListLit:
    """List literal `{ expr ... }` evaluated on an isolated sub-stack."""

    items: tuple[Node, ...]
    span: Span


@dataclass(frozen=True, slots=True)
class MapLit:
    """Map literal `%{ k1 v1 ... }` evaluated on an isolated sub-stack."""

    items: tuple[Node, ...]
    span: Span


@dataclass(frozen=True, slots=True)
class WordDef:
    """Postfix named word definition `[ body ] [contract] =: WordName`."""

    name: str
    body: tuple[Node, ...]
    contract: Contract | None
    span: Span


@dataclass(frozen=True, slots=True)
class RecordDef:
    """Postfix named record declaration `{ "f1" "f2" } ^= RecordName`."""

    name: str
    fields: tuple[str, ...]
    span: Span


@dataclass(frozen=True, slots=True)
class ImportStak:
    """Local Stak module import `"./path.sk" => MOD`."""

    path: str
    alias: str
    span: Span


@dataclass(frozen=True, slots=True)
class ImportPy:
    """Python 3 module import `"pkg.mod" =% MOD`."""

    module: str
    alias: str
    span: Span


@dataclass(frozen=True, slots=True)
class Bind:
    """Variable/constant binding or reassignment (`:x`, `::x`, `:=x`, `:CONST`)."""

    name: str
    mode: BindMode
    span: Span


@dataclass(frozen=True, slots=True)
class DestructList:
    """List destructuring binding `:{ a b _ *rest }`."""

    targets: tuple[str, ...]
    rest: str | None
    span: Span


@dataclass(frozen=True, slots=True)
class DestructMap:
    """Map/record destructuring binding `:%{ host port }`."""

    keys: tuple[str, ...]
    span: Span


@dataclass(frozen=True, slots=True)
class VarRef:
    """Push value of a local, constant/module, or implicit variable."""

    name: str
    kind: VarKind
    span: Span


@dataclass(frozen=True, slots=True)
class WordCall:
    """Invoke a PascalCase named word."""

    name: str
    span: Span


@dataclass(frozen=True, slots=True)
class QuoteRef:
    """Push callable reference (`&Word`, `&local`, `&_self`) without invoking."""

    name: str
    kind: RefKind
    span: Span


@dataclass(frozen=True, slots=True)
class InvokeRef:
    """Invoke a callable stored in a local/implicit or named word (`@fn`, `@Word`)."""

    name: str
    kind: RefKind
    span: Span


@dataclass(frozen=True, slots=True)
class AttrOp:
    """Field, map-key, or Python attribute access (`.name`, `.=name`, `.!name`)."""

    name: str
    mode: AttrMode
    span: Span


@dataclass(frozen=True, slots=True)
class MethodCall:
    """Python method invocation (`.name>`, `.name>>`, `.name%>`)."""

    name: str
    arity: MethodArity
    span: Span


@dataclass(frozen=True, slots=True)
class RecordOp:
    """Record constructor (`^Word`) or type predicate (`?Word`)."""

    name: str
    mode: RecordMode
    span: Span


@dataclass(frozen=True, slots=True)
class QualOp:
    """Qualified Stak module member access (`MOD.Word`, `MOD.CONST`, `MOD.&Word`, etc.)."""

    mod: str
    member: str
    mode: QualMode
    span: Span


@dataclass(frozen=True, slots=True)
class Op:
    """Standalone built-in operator or stdlib digraph."""

    symbol: str
    span: Span


Node: TypeAlias = (
    Program
    | Literal
    | InterpString
    | Quotation
    | ListLit
    | MapLit
    | WordDef
    | RecordDef
    | ImportStak
    | ImportPy
    | Bind
    | DestructList
    | DestructMap
    | VarRef
    | WordCall
    | QuoteRef
    | InvokeRef
    | AttrOp
    | MethodCall
    | RecordOp
    | QualOp
    | Op
)


def _format_slot(slot: Slot) -> str:
    prefix = "*" if slot.variadic else ""
    core = f"[{slot.name}]" if slot.bracketed else slot.name
    if slot.type_tag is not None and not (slot.bracketed and slot.type_tag == "quot"):
        return f"{prefix}{core}:{slot.type_tag}"
    return f"{prefix}{core}"


def _format_contract(contract: Contract) -> str:
    ins = " ".join(_format_slot(s) for s in contract.inputs)
    outs = " ".join(_format_slot(s) for s in contract.outputs)
    parts = [p for p in (ins, "--", outs) if p]
    return f"( {' '.join(parts)} )"


def format_ast(node: Node, indent: int = 0) -> str:
    """Render an AST node as a readable indented tree (used by `stak fmt-ast`)."""
    pad = "  " * indent

    if isinstance(node, Program):
        if not node.items:
            return f"{pad}Program()"
        children = "\n".join(format_ast(item, indent + 1) for item in node.items)
        return f"{pad}Program(\n{children}\n{pad})"

    if isinstance(node, Literal):
        return f"{pad}Literal({node.value!r})"

    if isinstance(node, InterpString):
        lines = [f"{pad}InterpString("]
        for part in node.parts:
            if isinstance(part, str):
                lines.append(f"{pad}  Text({part!r})")
            else:
                lines.append(f"{pad}  Expr(")
                for expr_node in part:
                    lines.append(format_ast(expr_node, indent + 2))
                lines.append(f"{pad}  )")
        lines.append(f"{pad})")
        return "\n".join(lines)

    if isinstance(node, Quotation):
        header = f"Quotation {_format_contract(node.contract)}" if node.contract else "Quotation"
        if not node.body:
            return f"{pad}{header}()"
        children = "\n".join(format_ast(item, indent + 1) for item in node.body)
        return f"{pad}{header}(\n{children}\n{pad})"

    if isinstance(node, ListLit):
        if not node.items:
            return f"{pad}ListLit()"
        children = "\n".join(format_ast(item, indent + 1) for item in node.items)
        return f"{pad}ListLit(\n{children}\n{pad})"

    if isinstance(node, MapLit):
        if not node.items:
            return f"{pad}MapLit()"
        children = "\n".join(format_ast(item, indent + 1) for item in node.items)
        return f"{pad}MapLit(\n{children}\n{pad})"

    if isinstance(node, WordDef):
        c_str = f" {_format_contract(node.contract)}" if node.contract else ""
        if not node.body:
            return f"{pad}WordDef({node.name}{c_str})"
        children = "\n".join(format_ast(item, indent + 1) for item in node.body)
        return f"{pad}WordDef({node.name}{c_str},\n{children}\n{pad})"

    if isinstance(node, RecordDef):
        return f"{pad}RecordDef({node.name}, fields={list(node.fields)!r})"

    if isinstance(node, ImportStak):
        return f"{pad}ImportStak({node.path!r} => {node.alias})"

    if isinstance(node, ImportPy):
        return f"{pad}ImportPy({node.module!r} =% {node.alias})"

    if isinstance(node, Bind):
        return f"{pad}Bind({node.mode}, {node.name})"

    if isinstance(node, DestructList):
        rest_str = f", rest={node.rest}" if node.rest is not None else ""
        return f"{pad}DestructList({list(node.targets)!r}{rest_str})"

    if isinstance(node, DestructMap):
        return f"{pad}DestructMap({list(node.keys)!r})"

    if isinstance(node, VarRef):
        return f"{pad}VarRef({node.kind}, {node.name})"

    if isinstance(node, WordCall):
        return f"{pad}WordCall({node.name})"

    if isinstance(node, QuoteRef):
        return f"{pad}QuoteRef({node.kind}, {node.name})"

    if isinstance(node, InvokeRef):
        return f"{pad}InvokeRef({node.kind}, {node.name})"

    if isinstance(node, AttrOp):
        return f"{pad}AttrOp({node.mode}, {node.name})"

    if isinstance(node, MethodCall):
        return f"{pad}MethodCall({node.arity}, {node.name})"

    if isinstance(node, RecordOp):
        return f"{pad}RecordOp({node.mode}, {node.name})"

    if isinstance(node, QualOp):
        return f"{pad}QualOp({node.mode}, {node.mod}.{node.member})"

    if isinstance(node, Op):
        return f"{pad}Op({node.symbol!r})"

    raise TypeError(f"Unsupported AST node: {node!r}")


__all__ = [
    "AttrMode",
    "AttrOp",
    "Bind",
    "BindMode",
    "Contract",
    "DestructList",
    "DestructMap",
    "ImportPy",
    "ImportStak",
    "InterpString",
    "InvokeRef",
    "ListLit",
    "Literal",
    "MapLit",
    "MethodArity",
    "MethodCall",
    "Node",
    "Op",
    "Program",
    "QualMode",
    "QualOp",
    "Quotation",
    "QuoteRef",
    "RecordDef",
    "RecordMode",
    "RecordOp",
    "RefKind",
    "Slot",
    "VALID_BUILTIN_TYPE_TAGS",
    "VarKind",
    "VarRef",
    "WordCall",
    "WordDef",
    "format_ast",
]
