"""Stak v1.0 Language Server Protocol (LSP) server over stdio (stdlib JSON-RPC 2.0)."""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO, Sequence
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from . import __version__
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
    MapLit,
    Node,
    Program,
    QualOp,
    Quotation,
    QuoteRef,
    RecordDef,
    RecordOp,
    VarRef,
    WordCall,
    WordDef,
    _format_contract,
)
from .codegen import check_program
from .docs_catalog import (
    IMPLICIT_DOCS,
    LITERAL_DOCS,
    OPERATOR_DOCS,
    format_implicit_hover,
    format_literal_hover,
    format_operator_hover,
    format_sigil_hover,
    get_implicit_doc,
    get_literal_doc,
    get_operator_doc,
    get_sigil_doc,
)
from .errors import LexError, ParseError, Span, StakError, StakImportError, StakNameError
from .lexer import tokenize
from .loader import ModuleLoader
from .parser import _token_end, parse_tokens
from .tokens import ExprChunk, Token, TokenType

# ---------------------------------------------------------------------------
# LSP Constants
# ---------------------------------------------------------------------------

DIAG_SEVERITY_ERROR = 1
DIAG_SEVERITY_WARNING = 2

SYMBOL_KIND_MODULE = 2
SYMBOL_KIND_FIELD = 8
SYMBOL_KIND_FUNCTION = 12
SYMBOL_KIND_VARIABLE = 13
SYMBOL_KIND_CONSTANT = 14
SYMBOL_KIND_STRUCT = 23

COMPLETION_KIND_METHOD = 2
COMPLETION_KIND_FUNCTION = 3
COMPLETION_KIND_FIELD = 5
COMPLETION_KIND_VARIABLE = 6
COMPLETION_KIND_MODULE = 9
COMPLETION_KIND_VALUE = 12
COMPLETION_KIND_KEYWORD = 14
COMPLETION_KIND_CONSTANT = 21
COMPLETION_KIND_STRUCT = 22
COMPLETION_KIND_OPERATOR = 24

_TRIGGER_CHARS = [".", ":", "&", "@", "^", "?", "$", "%", "/", "!", "<", ">", "~", "|", "#"]

_IMPORT_STAK_FALLBACK_RE = re.compile(r'"([^"\n]+)"\s*=>\s*([A-Z][A-Z0-9_]*)\b')
_IMPORT_PY_FALLBACK_RE = re.compile(r'"([^"\n]+)"\s*=%\s*([A-Z][A-Z0-9_]*)\b')
_RECORD_DEF_FALLBACK_RE = re.compile(r'\{([^}\n]*)\}\s*\^=\s*([A-Z][a-zA-Z0-9_]*[a-z][a-zA-Z0-9_]*)\b')
_WORD_DEF_FALLBACK_RE = re.compile(r'=:\s*([A-Z][a-zA-Z0-9_]*[a-z][a-zA-Z0-9_]*)\b')
_LOCAL_BIND_FALLBACK_RE = re.compile(r'(?:^|[\s\[\{\(])(::|:)([a-z][a-zA-Z0-9_]*)\b')
_CONST_BIND_FALLBACK_RE = re.compile(r'(?:^|[\s\[\{\(]):([A-Z][A-Z0-9_]*)\b')
_STRING_LIT_RE = re.compile(r'"([^"\\]*)"|\'([^\'\\]*)\'')


# ---------------------------------------------------------------------------
# URI & Position Helpers
# ---------------------------------------------------------------------------


def uri_to_path(uri: str) -> str:
    """Convert a `file://` URI to a normalized filesystem path (or return `uri` as-is)."""
    parsed = urlparse(uri)
    if parsed.scheme != "file":
        return uri
    raw_path = url2pathname(unquote(parsed.path))
    if parsed.netloc and parsed.netloc not in ("", "localhost"):
        raw_path = f"//{parsed.netloc}{raw_path}"
    return os.path.normpath(raw_path)


def path_to_uri(path: str) -> str:
    """Convert a filesystem path to a `file://` URI."""
    return Path(os.path.abspath(path)).as_uri()


def _span_to_lsp_range(span: Span, source: str | None = None) -> dict[str, Any]:
    """Convert a 1-based Stak `Span` to a 0-based LSP `Range`."""
    start_line = max(span.line - 1, 0)
    start_char = max(span.col - 1, 0)
    if span.end_line is not None and span.end_col is not None:
        end_line = max(span.end_line - 1, start_line)
        end_char = max(span.end_col - 1, 0)
    else:
        end_line = start_line
        end_char = start_char + 1
        if source is not None:
            lines = source.splitlines()
            if 0 <= start_line < len(lines):
                line_len = len(lines[start_line])
                if start_char < line_len:
                    # Highlight up to next whitespace/delimiter for single-point errors.
                    i = start_char
                    while i < line_len and lines[start_line][i] not in " \t\r\n[]{}()":
                        i += 1
                    end_char = max(i, start_char + 1)
                else:
                    end_char = line_len
    if end_line == start_line and end_char < start_char:
        end_char = start_char
    return {
        "start": {"line": start_line, "character": start_char},
        "end": {"line": end_line, "character": end_char},
    }


def _name_tail_span(full_span: Span, name: str) -> Span:
    """Compute the span of a trailing identifier `name` at the end of `full_span`."""
    end_line = full_span.end_line if full_span.end_line is not None else full_span.line
    end_col = full_span.end_col if full_span.end_col is not None else (full_span.col + len(name))
    start_col = max(1, end_col - len(name))
    return Span(
        file=full_span.file,
        line=end_line,
        col=start_col,
        end_line=end_line,
        end_col=end_col,
    )


def _pos_in_span(line1: int, col1: int, span: Span) -> bool:
    """Return True if 1-based `(line1, col1)` falls within `span` (end-exclusive)."""
    if (line1, col1) < (span.line, span.col):
        return False
    end_line = span.end_line if span.end_line is not None else span.line
    end_col = span.end_col if span.end_col is not None else (span.col + 1)
    return (line1, col1) < (end_line, end_col)


def _pos_le(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a <= b


# ---------------------------------------------------------------------------
# Symbol & Document Index Data Structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SymbolEntry:
    """Indexed declaration inside a Stak file."""

    name: str
    kind: str  # "word" | "record" | "const" | "local" | "import_stak" | "import_py"
    file: str
    span: Span
    name_span: Span
    scope_span: Span
    doc: str = ""
    contract: str | None = None
    fields: tuple[str, ...] = ()
    mutable: bool = False
    import_target: str | None = None
    resolved_path: str | None = None
    is_top_level: bool = True


@dataclass(slots=True)
class DocumentIndex:
    """Analysis result for a single Stak source document."""

    file: str
    source: str
    tokens: tuple[Token, ...] = ()
    program: Program | None = None
    diagnostics: list[dict[str, Any]] = field(default_factory=list)
    symbols: list[SymbolEntry] = field(default_factory=list)
    # Top-level exports for cross-file `=>` queries
    words: dict[str, SymbolEntry] = field(default_factory=dict)
    records: dict[str, SymbolEntry] = field(default_factory=dict)
    consts: dict[str, SymbolEntry] = field(default_factory=dict)
    imports_stak: dict[str, SymbolEntry] = field(default_factory=dict)
    imports_py: dict[str, SymbolEntry] = field(default_factory=dict)
    # Map of resolved imported module alias -> DocumentIndex
    imported_modules: dict[str, DocumentIndex] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Doc Comment Extraction
# ---------------------------------------------------------------------------


def extract_doc_comment(source: str, def_line: int) -> str:
    """Extract contiguous `;;` comment lines immediately preceding 1-based `def_line`."""
    lines = source.splitlines()
    idx = def_line - 2  # 0-based index of line immediately above `def_line`
    collected: list[str] = []
    while idx >= 0:
        stripped = lines[idx].strip()
        if not stripped.startswith(";;"):
            break
        text = stripped[2:]
        if text.startswith(" "):
            text = text[1:]
        collected.append(text)
        idx -= 1
    if not collected:
        return ""
    collected.reverse()
    return "\n".join(collected).strip()


# ---------------------------------------------------------------------------
# Static Analyzer for LSP
# ---------------------------------------------------------------------------


def _make_diagnostic(
    message: str,
    span: Span,
    *,
    source: str | None = None,
    severity: int = DIAG_SEVERITY_ERROR,
    code: str | None = None,
    hint: str | None = None,
) -> dict[str, Any]:
    full_msg = f"{message}\nHint: {hint}" if hint else message
    diag: dict[str, Any] = {
        "range": _span_to_lsp_range(span, source),
        "severity": severity,
        "source": "stak",
        "message": full_msg,
    }
    if code:
        diag["code"] = code
    return diag


def _error_to_diagnostic(exc: StakError, source: str) -> dict[str, Any]:
    span = Span(
        file=exc.file,
        line=max(exc.line, 1),
        col=max(exc.col, 1),
    )
    return _make_diagnostic(
        exc.msg,
        span,
        source=source,
        severity=DIAG_SEVERITY_ERROR,
        code=exc.kind,
        hint=exc.hint,
    )


def _has_real_filesystem_anchor(file_path: str) -> bool:
    if not file_path or file_path.startswith("<"):
        return False
    if os.path.isfile(file_path):
        return True
    parent = os.path.dirname(os.path.abspath(file_path))
    return bool(parent and os.path.isdir(parent))


def analyze_document(
    source: str,
    file: str,
    *,
    open_docs: dict[str, str] | None = None,
    loader: ModuleLoader | None = None,
    _visited: set[str] | None = None,
) -> DocumentIndex:
    """Lex, parse, statically check, and index symbols for a Stak document."""
    index = DocumentIndex(file=file, source=source)
    mod_loader = loader or ModuleLoader()
    visited = set(_visited) if _visited is not None else set()
    canon_self = os.path.realpath(file) if _has_real_filesystem_anchor(file) else file
    visited.add(canon_self)

    # 1. Lex
    try:
        tokens = tuple(tokenize(source, file=file))
        index.tokens = tokens
    except LexError as exc:
        index.diagnostics.append(_error_to_diagnostic(exc, source))
        _populate_fallback_imports_and_records(index, open_docs=open_docs, loader=mod_loader, visited=visited)
        return index

    # 2. Parse
    try:
        program = parse_tokens(tokens, file=file, source=source)
        index.program = program
    except ParseError as exc:
        index.diagnostics.append(_error_to_diagnostic(exc, source))
        _populate_fallback_imports_and_records(index, open_docs=open_docs, loader=mod_loader, visited=visited)
        return index

    # 3. Static scoping / mutability / sanity checks
    for err in check_program(program, source=source):
        index.diagnostics.append(_error_to_diagnostic(err, source))

    # 4. Index symbols across AST & resolve imported Stak modules
    lines = source.splitlines() or [""]
    top_span = Span(
        file=file,
        line=1,
        col=1,
        end_line=max(len(lines) + 1, (program.span.end_line or 1) + 1),
        end_col=1,
    )

    def _index_seq(nodes: Sequence[Node], scope_span: Span, *, is_top: bool) -> None:
        for node in nodes:
            _index_node(node, scope_span, is_top=is_top)

    def _index_node(node: Node, scope_span: Span, *, is_top: bool) -> None:
        if isinstance(node, WordDef):
            contract_str = _format_contract(node.contract) if node.contract is not None else None
            doc = extract_doc_comment(source, node.span.line)
            entry = SymbolEntry(
                name=node.name,
                kind="word",
                file=file,
                span=node.span,
                name_span=_name_tail_span(node.span, node.name),
                scope_span=scope_span,
                doc=doc,
                contract=contract_str,
                is_top_level=is_top,
            )
            index.symbols.append(entry)
            if is_top:
                index.words[node.name] = entry
            _index_seq(node.body, node.span, is_top=False)
            return

        if isinstance(node, RecordDef):
            doc = extract_doc_comment(source, node.span.line)
            entry = SymbolEntry(
                name=node.name,
                kind="record",
                file=file,
                span=node.span,
                name_span=_name_tail_span(node.span, node.name),
                scope_span=scope_span,
                doc=doc,
                fields=node.fields,
                is_top_level=is_top,
            )
            index.symbols.append(entry)
            if is_top:
                index.records[node.name] = entry
            return

        if isinstance(node, ImportStak):
            doc = extract_doc_comment(source, node.span.line)
            resolved: str | None = None
            if _has_real_filesystem_anchor(file):
                resolved = mod_loader.resolve_path(node.path, file)
                if resolved is None:
                    index.diagnostics.append(
                        _make_diagnostic(
                            f"Stak module {node.path!r} not found.",
                            node.span,
                            source=source,
                            code=StakImportError.__name__,
                            hint="Check the relative path or STAK_PATH environment variable.",
                        )
                    )
            entry = SymbolEntry(
                name=node.alias,
                kind="import_stak",
                file=file,
                span=node.span,
                name_span=_name_tail_span(node.span, node.alias),
                scope_span=scope_span,
                doc=doc,
                import_target=node.path,
                resolved_path=resolved,
                is_top_level=is_top,
            )
            index.symbols.append(entry)
            if is_top:
                index.imports_stak[node.alias] = entry
            if resolved is not None and resolved not in visited:
                sub_index = _load_imported_index(
                    resolved,
                    open_docs=open_docs,
                    loader=mod_loader,
                    visited=visited,
                )
                if sub_index is not None:
                    index.imported_modules[node.alias] = sub_index
            return

        if isinstance(node, ImportPy):
            doc = extract_doc_comment(source, node.span.line)
            entry = SymbolEntry(
                name=node.alias,
                kind="import_py",
                file=file,
                span=node.span,
                name_span=_name_tail_span(node.span, node.alias),
                scope_span=scope_span,
                doc=doc,
                import_target=node.module,
                is_top_level=is_top,
            )
            index.symbols.append(entry)
            if is_top:
                index.imports_py[node.alias] = entry
            return

        if isinstance(node, Bind):
            if node.mode == "const":
                doc = extract_doc_comment(source, node.span.line)
                entry = SymbolEntry(
                    name=node.name,
                    kind="const",
                    file=file,
                    span=node.span,
                    name_span=node.span,
                    scope_span=scope_span,
                    doc=doc,
                    is_top_level=is_top,
                )
                index.symbols.append(entry)
                if is_top:
                    index.consts[node.name] = entry
            elif node.mode in ("immut", "mut") and node.name != "_":
                entry = SymbolEntry(
                    name=node.name,
                    kind="local",
                    file=file,
                    span=node.span,
                    name_span=node.span,
                    scope_span=scope_span,
                    mutable=(node.mode == "mut"),
                    is_top_level=is_top,
                )
                index.symbols.append(entry)
            return

        if isinstance(node, DestructList):
            for target in node.targets:
                if target != "_":
                    index.symbols.append(
                        SymbolEntry(
                            name=target,
                            kind="local",
                            file=file,
                            span=node.span,
                            name_span=node.span,
                            scope_span=scope_span,
                            mutable=False,
                            is_top_level=is_top,
                        )
                    )
            if node.rest is not None and node.rest != "_":
                index.symbols.append(
                    SymbolEntry(
                        name=node.rest,
                        kind="local",
                        file=file,
                        span=node.span,
                        name_span=node.span,
                        scope_span=scope_span,
                        mutable=False,
                        is_top_level=is_top,
                    )
                )
            return

        if isinstance(node, DestructMap):
            for key in node.keys:
                index.symbols.append(
                    SymbolEntry(
                        name=key,
                        kind="local",
                        file=file,
                        span=node.span,
                        name_span=node.span,
                        scope_span=scope_span,
                        mutable=False,
                        is_top_level=is_top,
                    )
                )
            return

        if isinstance(node, Quotation):
            _index_seq(node.body, node.span, is_top=False)
            return

        if isinstance(node, (ListLit, MapLit)):
            _index_seq(node.items, node.span, is_top=False)
            return

        if isinstance(node, InterpString):
            for part in node.parts:
                if not isinstance(part, str):
                    _index_seq(part, node.span, is_top=False)
            return

    _index_seq(program.items, top_span, is_top=True)

    # 5. Cross-module `QualOp` export validation
    _validate_qualified_ops(program.items, index)

    return index


def _load_imported_index(
    resolved_path: str,
    *,
    open_docs: dict[str, str] | None,
    loader: ModuleLoader,
    visited: set[str],
) -> DocumentIndex | None:
    src: str | None = None
    if open_docs:
        for uri, text in open_docs.items():
            if os.path.realpath(uri_to_path(uri)) == resolved_path:
                src = text
                break
    if src is None:
        try:
            src = Path(resolved_path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
    return analyze_document(
        src,
        resolved_path,
        open_docs=open_docs,
        loader=loader,
        _visited=visited,
    )


def _populate_fallback_imports_and_records(
    index: DocumentIndex,
    *,
    open_docs: dict[str, str] | None,
    loader: ModuleLoader,
    visited: set[str],
) -> None:
    """Best-effort regex scan for imports & records when a buffer currently fails to parse."""
    lines = index.source.splitlines() or [""]
    full_span = Span(file=index.file, line=1, col=1, end_line=len(lines) + 1, end_col=1)

    for m in _IMPORT_STAK_FALLBACK_RE.finditer(index.source):
        rel_path, alias = m.group(1), m.group(2)
        if alias in index.imports_stak:
            continue
        resolved = loader.resolve_path(rel_path, index.file) if _has_real_filesystem_anchor(index.file) else None
        entry = SymbolEntry(
            name=alias,
            kind="import_stak",
            file=index.file,
            span=full_span,
            name_span=full_span,
            scope_span=full_span,
            import_target=rel_path,
            resolved_path=resolved,
        )
        index.imports_stak[alias] = entry
        index.symbols.append(entry)
        if resolved is not None and resolved not in visited:
            sub = _load_imported_index(resolved, open_docs=open_docs, loader=loader, visited=visited)
            if sub is not None:
                index.imported_modules[alias] = sub

    for m in _RECORD_DEF_FALLBACK_RE.finditer(index.source):
        fields_raw, rec_name = m.group(1), m.group(2)
        if rec_name in index.records:
            continue
        fields = tuple(g1 or g2 for g1, g2 in _STRING_LIT_RE.findall(fields_raw))
        entry = SymbolEntry(
            name=rec_name,
            kind="record",
            file=index.file,
            span=full_span,
            name_span=full_span,
            scope_span=full_span,
            fields=fields,
        )
        index.records[rec_name] = entry
        index.symbols.append(entry)

    for m in _IMPORT_PY_FALLBACK_RE.finditer(index.source):
        mod_name, alias = m.group(1), m.group(2)
        if alias in index.imports_py:
            continue
        entry = SymbolEntry(
            name=alias,
            kind="import_py",
            file=index.file,
            span=full_span,
            name_span=full_span,
            scope_span=full_span,
            import_target=mod_name,
        )
        index.imports_py[alias] = entry
        index.symbols.append(entry)

    for m in _WORD_DEF_FALLBACK_RE.finditer(index.source):
        word_name = m.group(1)
        if word_name in index.words:
            continue
        entry = SymbolEntry(
            name=word_name,
            kind="word",
            file=index.file,
            span=full_span,
            name_span=full_span,
            scope_span=full_span,
        )
        index.words[word_name] = entry
        index.symbols.append(entry)

    seen_locals: set[str] = set()
    for m in _LOCAL_BIND_FALLBACK_RE.finditer(index.source):
        sigil, local_name = m.group(1), m.group(2)
        if local_name in seen_locals:
            continue
        seen_locals.add(local_name)
        index.symbols.append(
            SymbolEntry(
                name=local_name,
                kind="local",
                file=index.file,
                span=Span(file=index.file, line=1, col=1, end_line=1, end_col=1),
                name_span=full_span,
                scope_span=full_span,
                mutable=(sigil == "::"),
            )
        )

    for m in _CONST_BIND_FALLBACK_RE.finditer(index.source):
        const_name = m.group(1)
        if const_name in index.consts:
            continue
        entry = SymbolEntry(
            name=const_name,
            kind="const",
            file=index.file,
            span=full_span,
            name_span=full_span,
            scope_span=full_span,
        )
        index.consts[const_name] = entry
        index.symbols.append(entry)


def _validate_qualified_ops(nodes: Sequence[Node], index: DocumentIndex) -> None:
    """Validate `MOD.Member` references against resolved local Stak module exports."""
    for node in nodes:
        if isinstance(node, QualOp):
            mod_index = index.imported_modules.get(node.mod)
            if mod_index is None:
                continue
            if node.mode in ("word", "ref") and node.member not in mod_index.words:
                index.diagnostics.append(
                    _make_diagnostic(
                        f"Module '{node.mod}' does not export word '{node.member}'.",
                        node.span,
                        source=index.source,
                        code=StakNameError.__name__,
                    )
                )
            elif node.mode == "const" and node.member not in mod_index.consts:
                index.diagnostics.append(
                    _make_diagnostic(
                        f"Module '{node.mod}' does not export constant '{node.member}'.",
                        node.span,
                        source=index.source,
                        code=StakNameError.__name__,
                    )
                )
            elif node.mode in ("rec_new", "rec_is") and node.member not in mod_index.records:
                index.diagnostics.append(
                    _make_diagnostic(
                        f"Module '{node.mod}' does not export record '{node.member}'.",
                        node.span,
                        source=index.source,
                        code=StakNameError.__name__,
                    )
                )
        elif isinstance(node, (WordDef, Quotation)):
            _validate_qualified_ops(node.body, index)
        elif isinstance(node, (ListLit, MapLit)):
            _validate_qualified_ops(node.items, index)
        elif isinstance(node, InterpString):
            for part in node.parts:
                if not isinstance(part, str):
                    _validate_qualified_ops(part, index)


# ---------------------------------------------------------------------------
# Token Lookup & Scope Queries
# ---------------------------------------------------------------------------


def _token_span(tok: Token, file: str) -> Span:
    end_line, end_col = _token_end(tok)
    return Span(
        file=file,
        line=tok.line,
        col=tok.col,
        end_line=end_line,
        end_col=end_col,
    )


def find_token_at(tokens: Sequence[Token], line1: int, col1: int, file: str) -> Token | None:
    """Find the innermost token covering 1-based `(line1, col1)` (including string interpolations)."""
    for tok in tokens:
        if tok.kind is TokenType.EOF:
            continue
        span = _token_span(tok, file)
        if not _pos_in_span(line1, col1, span):
            continue
        if tok.kind is TokenType.STRING_INTERP:
            for chunk in tok.value:
                if isinstance(chunk, ExprChunk):
                    inner = find_token_at(chunk.tokens, line1, col1, file)
                    if inner is not None:
                        return inner
        return tok
    return None


def _pos_in_scope(line1: int, col1: int, span: Span) -> bool:
    """Return True if 1-based `(line1, col1)` falls within `span` (end-inclusive for cursor-at-EOL)."""
    if (line1, col1) < (span.line, span.col):
        return False
    end_line = span.end_line if span.end_line is not None else span.line
    end_col = span.end_col if span.end_col is not None else (span.col + 1)
    return (line1, col1) <= (end_line, end_col)


def _visible_symbols_at(index: DocumentIndex, line1: int, col1: int) -> list[SymbolEntry]:
    """Return symbols visible at 1-based `(line1, col1)`, ordered innermost-first."""
    visible: list[SymbolEntry] = []
    pos = (line1, col1)
    for sym in index.symbols:
        if not _pos_in_scope(line1, col1, sym.scope_span):
            continue
        # Words, records, and top-level consts/imports are hoisted within their scope.
        if sym.kind == "local":
            if not _pos_le((sym.span.line, sym.span.col), pos):
                continue
        visible.append(sym)

    # Sort innermost scope first (largest start position / smallest end position), then latest declaration.
    visible.sort(
        key=lambda s: (
            (s.scope_span.line, s.scope_span.col),
            -(s.scope_span.end_line or 10**9),
            (s.span.line, s.span.col),
        ),
        reverse=True,
    )
    return visible


def _resolve_symbol_at(
    index: DocumentIndex,
    name: str,
    kinds: tuple[str, ...],
    line1: int,
    col1: int,
) -> SymbolEntry | None:
    for sym in _visible_symbols_at(index, line1, col1):
        if sym.name == name and sym.kind in kinds:
            return sym
    return None


def _all_record_fields(index: DocumentIndex) -> dict[str, list[str]]:
    """Map `field_name -> [record_label, ...]` across the current document and imported modules."""
    fields: dict[str, list[str]] = {}
    for sym in index.symbols:
        if sym.kind == "record":
            for f in sym.fields:
                fields.setdefault(f, [])
                if sym.name not in fields[f]:
                    fields[f].append(sym.name)
    for alias, mod_idx in index.imported_modules.items():
        for rec_name, rec_sym in mod_idx.records.items():
            label = f"{alias}.{rec_name}"
            for f in rec_sym.fields:
                fields.setdefault(f, [])
                if label not in fields[f]:
                    fields[f].append(label)
    return fields


# ---------------------------------------------------------------------------
# Hover Formatting
# ---------------------------------------------------------------------------


def _format_symbol_hover(sym: SymbolEntry, *, mod_index: DocumentIndex | None = None) -> str:
    if sym.kind == "word":
        sig = sym.contract or "( ... -- ... )"
        lines = [f"### `{sym.name}` — *word*", f"```stak\n{sig}\n```"]
        if sym.doc:
            lines.append(sym.doc)
        return "\n".join(lines)

    if sym.kind == "record":
        field_list = " ".join(f'"{f}"' for f in sym.fields)
        lines = [
            f"### `{sym.name}` — *record*",
            f"```stak\n{{ {field_list} }} ^= {sym.name}\n```",
            f"Construct with `^{sym.name}`, type-test with `?{sym.name}`.",
        ]
        if sym.doc:
            lines.append("")
            lines.append(sym.doc)
        return "\n".join(lines)

    if sym.kind == "const":
        lines = [f"### `{sym.name}` — *constant*"]
        if sym.doc:
            lines.append(sym.doc)
        return "\n".join(lines)

    if sym.kind == "local":
        mut_label = "mutable local (`::`)" if sym.mutable else "immutable local (`:`)"
        return f"### `{sym.name}` — *{mut_label}*\nDeclared at line {sym.span.line}, column {sym.span.col}."

    if sym.kind == "import_stak":
        lines = [f'### `{sym.name}` — *Stak module* (`"{sym.import_target}"`)']
        if mod_index is not None:
            parts: list[str] = []
            if mod_index.words:
                parts.append("**Words:** " + ", ".join(f"`{w}`" for w in sorted(mod_index.words)))
            if mod_index.records:
                parts.append("**Records:** " + ", ".join(f"`{r}`" for r in sorted(mod_index.records)))
            if mod_index.consts:
                parts.append("**Constants:** " + ", ".join(f"`{c}`" for c in sorted(mod_index.consts)))
            if parts:
                lines.append("")
                lines.extend(parts)
        if sym.doc:
            lines.append("")
            lines.append(sym.doc)
        return "\n".join(lines)

    if sym.kind == "import_py":
        lines = [f'### `{sym.name}` — *Python 3 module* (`"{sym.import_target}"`)']
        if sym.doc:
            lines.append(sym.doc)
        return "\n".join(lines)

    return f"### `{sym.name}`"


def get_hover(index: DocumentIndex, line0: int, char0: int) -> dict[str, Any] | None:
    """Compute LSP `Hover` payload for 0-based `(line0, char0)`."""
    line1 = line0 + 1
    col1 = char0 + 1
    tok = find_token_at(index.tokens, line1, col1, index.file)
    if tok is None:
        return None

    span = _token_span(tok, index.file)
    md: str | None = None

    if tok.kind is TokenType.OP:
        op_doc = get_operator_doc(tok.value)
        if op_doc is not None:
            md = format_operator_hover(op_doc)

    elif tok.kind in (TokenType.BOOL_LIT, TokenType.NULL_LIT):
        lit_doc = get_literal_doc(tok.lexeme)
        if lit_doc is not None:
            md = format_literal_hover(lit_doc)

    elif tok.kind is TokenType.IDENT_IMPLICIT:
        imp_doc = get_implicit_doc(tok.value)
        if imp_doc is not None:
            md = format_implicit_hover(imp_doc)

    elif tok.kind is TokenType.IDENT_WORD:
        sym = _resolve_symbol_at(index, tok.value, ("word", "record"), line1, col1)
        if sym is not None:
            md = _format_symbol_hover(sym)

    elif tok.kind is TokenType.IDENT_CONST:
        sym = _resolve_symbol_at(index, tok.value, ("const", "import_stak", "import_py"), line1, col1)
        if sym is not None:
            md = _format_symbol_hover(sym, mod_index=index.imported_modules.get(sym.name))

    elif tok.kind is TokenType.IDENT_LOCAL:
        sym = _resolve_symbol_at(index, tok.value, ("local",), line1, col1)
        if sym is not None:
            md = _format_symbol_hover(sym)

    elif tok.kind in (TokenType.BIND_IMMUT, TokenType.BIND_MUT, TokenType.ASSIGN_MUT, TokenType.BIND_CONST):
        sigil_key = {
            TokenType.BIND_IMMUT: ":",
            TokenType.BIND_MUT: "::",
            TokenType.ASSIGN_MUT: ":=",
            TokenType.BIND_CONST: ":",
        }[tok.kind]
        sig_doc = get_sigil_doc(sigil_key)
        if sig_doc is not None:
            md = format_sigil_hover(sig_doc, label=tok.lexeme)

    elif tok.kind is TokenType.DESTRUCT_LIST_OPEN:
        sig_doc = get_sigil_doc(":{")
        if sig_doc is not None:
            md = format_sigil_hover(sig_doc)

    elif tok.kind is TokenType.DESTRUCT_MAP_OPEN:
        sig_doc = get_sigil_doc(":%{")
        if sig_doc is not None:
            md = format_sigil_hover(sig_doc)

    elif tok.kind in (TokenType.QUOTE_REF, TokenType.INVOKE_REF):
        sym = _resolve_symbol_at(index, tok.value, ("word", "local"), line1, col1)
        sig_key = "&" if tok.kind is TokenType.QUOTE_REF else "@"
        sig_doc = get_sigil_doc(sig_key)
        parts: list[str] = []
        if sym is not None:
            parts.append(_format_symbol_hover(sym))
        if sig_doc is not None:
            parts.append(format_sigil_hover(sig_doc, label=tok.lexeme))
        md = "\n\n---\n\n".join(parts) if parts else None

    elif tok.kind in (TokenType.REC_NEW, TokenType.REC_IS):
        sym = _resolve_symbol_at(index, tok.value, ("record",), line1, col1)
        sig_key = "^" if tok.kind is TokenType.REC_NEW else "?"
        sig_doc = get_sigil_doc(sig_key)
        parts = []
        if sym is not None:
            parts.append(_format_symbol_hover(sym))
        if sig_doc is not None:
            parts.append(format_sigil_hover(sig_doc, label=tok.lexeme))
        md = "\n\n---\n\n".join(parts) if parts else None

    elif tok.kind in (TokenType.ATTR_GET, TokenType.ATTR_SET, TokenType.ATTR_MUT):
        sig_key = {
            TokenType.ATTR_GET: ".",
            TokenType.ATTR_SET: ".=",
            TokenType.ATTR_MUT: ".!",
        }[tok.kind]
        sig_doc = get_sigil_doc(sig_key)
        parts = []
        if sig_doc is not None:
            parts.append(format_sigil_hover(sig_doc, label=tok.lexeme))
        field_owners = _all_record_fields(index).get(tok.value)
        if field_owners:
            owners_str = ", ".join(f"`{r}`" for r in field_owners)
            parts.append(f"**Record field on:** {owners_str}")
        md = "\n\n".join(parts) if parts else None

    elif tok.kind in (TokenType.METHOD_CALL0, TokenType.METHOD_CALLN, TokenType.METHOD_CALLKW):
        sig_key = {
            TokenType.METHOD_CALL0: ".>",
            TokenType.METHOD_CALLN: ".>>",
            TokenType.METHOD_CALLKW: ".%>",
        }[tok.kind]
        sig_doc = get_sigil_doc(sig_key)
        if sig_doc is not None:
            md = format_sigil_hover(sig_doc, label=tok.lexeme)

    elif tok.kind in (
        TokenType.QUAL_WORD,
        TokenType.QUAL_CONST,
        TokenType.QUAL_REF,
        TokenType.QUAL_REC_NEW,
        TokenType.QUAL_REC_IS,
    ):
        mod_alias, member = tok.value
        mod_idx = index.imported_modules.get(mod_alias)
        if mod_idx is not None:
            target_sym: SymbolEntry | None = None
            if tok.kind in (TokenType.QUAL_WORD, TokenType.QUAL_REF):
                target_sym = mod_idx.words.get(member)
            elif tok.kind is TokenType.QUAL_CONST:
                target_sym = mod_idx.consts.get(member)
            elif tok.kind in (TokenType.QUAL_REC_NEW, TokenType.QUAL_REC_IS):
                target_sym = mod_idx.records.get(member)
            if target_sym is not None:
                md = _format_symbol_hover(target_sym)
                md += f"\n\n*Exported from `{mod_alias}` (`{os.path.basename(mod_idx.file)}`)*"

    if md is None:
        return None
    return {
        "contents": {"kind": "markdown", "value": md},
        "range": _span_to_lsp_range(span, index.source),
    }


# ---------------------------------------------------------------------------
# Go to Definition
# ---------------------------------------------------------------------------


def _sym_to_location(sym: SymbolEntry) -> dict[str, Any]:
    return {
        "uri": path_to_uri(sym.file),
        "range": _span_to_lsp_range(sym.name_span),
    }


def get_definition(index: DocumentIndex, line0: int, char0: int) -> dict[str, Any] | None:
    """Resolve LSP `Location` for Go to Definition at 0-based `(line0, char0)`."""
    line1 = line0 + 1
    col1 = char0 + 1
    tok = find_token_at(index.tokens, line1, col1, index.file)
    if tok is None:
        return None

    # Check if cursor is inside an ImportStak path literal
    if tok.kind in (TokenType.STRING_RAW, TokenType.STRING_INTERP) and index.program is not None:
        for sym in index.symbols:
            if sym.kind == "import_stak" and sym.resolved_path and _pos_in_span(line1, col1, sym.span):
                return {
                    "uri": path_to_uri(sym.resolved_path),
                    "range": {
                        "start": {"line": 0, "character": 0},
                        "end": {"line": 0, "character": 0},
                    },
                }

    if tok.kind is TokenType.IDENT_WORD:
        sym = _resolve_symbol_at(index, tok.value, ("word", "record"), line1, col1)
        return _sym_to_location(sym) if sym is not None else None

    if tok.kind is TokenType.IDENT_CONST:
        sym = _resolve_symbol_at(index, tok.value, ("const", "import_stak", "import_py"), line1, col1)
        return _sym_to_location(sym) if sym is not None else None

    if tok.kind in (TokenType.IDENT_LOCAL, TokenType.ASSIGN_MUT):
        sym = _resolve_symbol_at(index, tok.value, ("local",), line1, col1)
        return _sym_to_location(sym) if sym is not None else None

    if tok.kind in (TokenType.QUOTE_REF, TokenType.INVOKE_REF):
        sym = _resolve_symbol_at(index, tok.value, ("word", "local"), line1, col1)
        return _sym_to_location(sym) if sym is not None else None

    if tok.kind in (TokenType.REC_NEW, TokenType.REC_IS):
        sym = _resolve_symbol_at(index, tok.value, ("record",), line1, col1)
        return _sym_to_location(sym) if sym is not None else None

    if tok.kind in (
        TokenType.QUAL_WORD,
        TokenType.QUAL_CONST,
        TokenType.QUAL_REF,
        TokenType.QUAL_REC_NEW,
        TokenType.QUAL_REC_IS,
    ):
        mod_alias, member = tok.value
        mod_idx = index.imported_modules.get(mod_alias)
        if mod_idx is None:
            return None
        target: SymbolEntry | None = None
        if tok.kind in (TokenType.QUAL_WORD, TokenType.QUAL_REF):
            target = mod_idx.words.get(member)
        elif tok.kind is TokenType.QUAL_CONST:
            target = mod_idx.consts.get(member)
        elif tok.kind in (TokenType.QUAL_REC_NEW, TokenType.QUAL_REC_IS):
            target = mod_idx.records.get(member)
        return _sym_to_location(target) if target is not None else None

    return None


# ---------------------------------------------------------------------------
# Document Outline (`textDocument/documentSymbol`)
# ---------------------------------------------------------------------------


def get_document_symbols(index: DocumentIndex) -> list[dict[str, Any]]:
    """Build hierarchical LSP `DocumentSymbol[]` for the outline view."""
    if index.program is None:
        return []

    def _build_from_nodes(nodes: Sequence[Node]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for node in nodes:
            if isinstance(node, WordDef):
                detail = _format_contract(node.contract) if node.contract is not None else ""
                children = _build_from_nodes(node.body)
                out.append(
                    {
                        "name": node.name,
                        "detail": detail,
                        "kind": SYMBOL_KIND_FUNCTION,
                        "range": _span_to_lsp_range(node.span, index.source),
                        "selectionRange": _span_to_lsp_range(_name_tail_span(node.span, node.name), index.source),
                        "children": children,
                    }
                )
            elif isinstance(node, RecordDef):
                field_detail = "{ " + " ".join(f'"{f}"' for f in node.fields) + " }"
                rec_range = _span_to_lsp_range(node.span, index.source)
                sel_range = _span_to_lsp_range(_name_tail_span(node.span, node.name), index.source)
                field_children = [
                    {
                        "name": f,
                        "detail": "field",
                        "kind": SYMBOL_KIND_FIELD,
                        "range": rec_range,
                        "selectionRange": sel_range,
                        "children": [],
                    }
                    for f in node.fields
                ]
                out.append(
                    {
                        "name": node.name,
                        "detail": field_detail,
                        "kind": SYMBOL_KIND_STRUCT,
                        "range": rec_range,
                        "selectionRange": sel_range,
                        "children": field_children,
                    }
                )
            elif isinstance(node, ImportStak):
                out.append(
                    {
                        "name": node.alias,
                        "detail": f'=> "{node.path}"',
                        "kind": SYMBOL_KIND_MODULE,
                        "range": _span_to_lsp_range(node.span, index.source),
                        "selectionRange": _span_to_lsp_range(_name_tail_span(node.span, node.alias), index.source),
                        "children": [],
                    }
                )
            elif isinstance(node, ImportPy):
                out.append(
                    {
                        "name": node.alias,
                        "detail": f'=% "{node.module}"',
                        "kind": SYMBOL_KIND_MODULE,
                        "range": _span_to_lsp_range(node.span, index.source),
                        "selectionRange": _span_to_lsp_range(_name_tail_span(node.span, node.alias), index.source),
                        "children": [],
                    }
                )
            elif isinstance(node, Bind):
                if node.mode == "const":
                    r = _span_to_lsp_range(node.span, index.source)
                    out.append(
                        {
                            "name": node.name,
                            "detail": "const",
                            "kind": SYMBOL_KIND_CONSTANT,
                            "range": r,
                            "selectionRange": r,
                            "children": [],
                        }
                    )
                elif node.mode in ("immut", "mut") and node.name != "_":
                    r = _span_to_lsp_range(node.span, index.source)
                    out.append(
                        {
                            "name": node.name,
                            "detail": "mut local" if node.mode == "mut" else "local",
                            "kind": SYMBOL_KIND_VARIABLE,
                            "range": r,
                            "selectionRange": r,
                            "children": [],
                        }
                    )
        return out

    return _build_from_nodes(index.program.items)


# ---------------------------------------------------------------------------
# Autocomplete (`textDocument/completion`)
# ---------------------------------------------------------------------------

_DELIM_STOP = frozenset(" \t\r\n[]{}()\"'")


def _extract_prefix(source: str, line0: int, char0: int) -> tuple[str, int]:
    """Extract the contiguous non-delimiter token fragment immediately preceding `(line0, char0)`."""
    lines = source.splitlines()
    if line0 < 0 or line0 >= len(lines):
        return "", char0
    line_text = lines[line0]
    col = min(max(char0, 0), len(line_text))
    start = col
    while start > 0 and line_text[start - 1] not in _DELIM_STOP:
        start -= 1
    return line_text[start:col], start


def _make_replace_range(line0: int, start_char: int, end_char: int) -> dict[str, Any]:
    return {
        "start": {"line": line0, "character": start_char},
        "end": {"line": line0, "character": end_char},
    }


def _completion_item(
    label: str,
    *,
    kind: int,
    insert_text: str,
    replace_range: dict[str, Any],
    detail: str = "",
    documentation: str = "",
    filter_text: str | None = None,
    sort_text: str | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "label": label,
        "kind": kind,
        "textEdit": {
            "range": replace_range,
            "newText": insert_text,
        },
    }
    if detail:
        item["detail"] = detail
    if documentation:
        item["documentation"] = {"kind": "markdown", "value": documentation}
    if filter_text:
        item["filterText"] = filter_text
    if sort_text:
        item["sortText"] = sort_text
    return item


_QUAL_PREFIX_RE = re.compile(r"^([A-Z][A-Z0-9_]*)\.([&^?]?)([a-zA-Z0-9_]*)$")
_ATTR_PREFIX_RE = re.compile(r"^(\.!|\.=|\.)([a-zA-Z0-9_]*)$")


def get_completions(index: DocumentIndex, line0: int, char0: int) -> list[dict[str, Any]]:
    """Compute LSP `CompletionItem[]` for 0-based `(line0, char0)`."""
    prefix, start_char = _extract_prefix(index.source, line0, char0)
    replace_range = _make_replace_range(line0, start_char, char0)
    line1 = line0 + 1
    col1 = char0 + 1

    # 1. Qualified Stak module member completion: `MOD.` / `MOD.&` / `MOD.^` / `MOD.?`
    qual_m = _QUAL_PREFIX_RE.match(prefix)
    if qual_m is not None:
        mod_alias, sigil, member_prefix = qual_m.group(1), qual_m.group(2), qual_m.group(3)
        mod_idx = index.imported_modules.get(mod_alias)
        if mod_idx is not None:
            items: list[dict[str, Any]] = []
            member_start = start_char + len(mod_alias) + 1  # right after `MOD.`
            member_range = _make_replace_range(line0, member_start, char0)
            low = member_prefix.lower()

            if sigil in ("", "&"):
                for w_name, w_sym in sorted(mod_idx.words.items()):
                    if low and not w_name.lower().startswith(low):
                        continue
                    insert = f"{sigil}{w_name}"
                    items.append(
                        _completion_item(
                            f"{mod_alias}.{insert}",
                            kind=COMPLETION_KIND_FUNCTION,
                            insert_text=insert,
                            replace_range=member_range,
                            detail=w_sym.contract or "word",
                            documentation=_format_symbol_hover(w_sym),
                            filter_text=f"{sigil}{w_name}",
                            sort_text=f"0_{w_name}",
                        )
                    )
            if sigil == "":
                for c_name, c_sym in sorted(mod_idx.consts.items()):
                    if low and not c_name.lower().startswith(low):
                        continue
                    items.append(
                        _completion_item(
                            f"{mod_alias}.{c_name}",
                            kind=COMPLETION_KIND_CONSTANT,
                            insert_text=c_name,
                            replace_range=member_range,
                            detail="const",
                            documentation=_format_symbol_hover(c_sym),
                            filter_text=c_name,
                            sort_text=f"1_{c_name}",
                        )
                    )
            if sigil in ("", "^", "?"):
                for r_name, r_sym in sorted(mod_idx.records.items()):
                    if low and not r_name.lower().startswith(low):
                        continue
                    rec_sigil = sigil if sigil in ("^", "?") else "^"
                    insert = f"{rec_sigil}{r_name}"
                    fields_str = ", ".join(r_sym.fields)
                    items.append(
                        _completion_item(
                            f"{mod_alias}.{insert}",
                            kind=COMPLETION_KIND_STRUCT,
                            insert_text=insert,
                            replace_range=member_range,
                            detail=f"record {{ {fields_str} }}",
                            documentation=_format_symbol_hover(r_sym),
                            filter_text=f"{rec_sigil}{r_name}",
                            sort_text=f"2_{r_name}",
                        )
                    )
            return items

    # 2. Record / Map field completion: `.`, `.=`, `.!`
    attr_m = _ATTR_PREFIX_RE.match(prefix)
    if attr_m is not None:
        sigil, field_prefix = attr_m.group(1), attr_m.group(2)
        low = field_prefix.lower()
        items = []
        for field_name, owners in sorted(_all_record_fields(index).items()):
            if low and not field_name.lower().startswith(low):
                continue
            full_text = f"{sigil}{field_name}"
            items.append(
                _completion_item(
                    full_text,
                    kind=COMPLETION_KIND_FIELD,
                    insert_text=full_text,
                    replace_range=replace_range,
                    detail="field of " + ", ".join(owners),
                    filter_text=f"{full_text} {field_name}",
                    sort_text=f"0_{field_name}",
                )
            )
        # Also include `.`-prefixed operators (`..`, `.,`, `.^`, `..>`, `..=`) when sigil is `.`
        if sigil == "." and not field_prefix:
            for sym, op_doc in OPERATOR_DOCS.items():
                if sym.startswith("."):
                    items.append(
                        _completion_item(
                            f"{sym}  ({op_doc.name})",
                            kind=COMPLETION_KIND_OPERATOR,
                            insert_text=sym,
                            replace_range=replace_range,
                            detail=op_doc.effect,
                            documentation=format_operator_hover(op_doc),
                            filter_text=f"{sym} {op_doc.name} {' '.join(op_doc.mnemonics)}",
                            sort_text=f"1_{sym}",
                        )
                    )
        return items

    visible = _visible_symbols_at(index, line1, col1)
    seen_names: set[tuple[str, str]] = set()
    items = []

    # 3. Sigil-specific completions (`:=`, `&`, `@`, `^`, `?`)
    if prefix.startswith(":="):
        sub = prefix[2:].lower()
        for sym in visible:
            if sym.kind == "local" and sym.mutable and (sym.kind, sym.name) not in seen_names:
                seen_names.add((sym.kind, sym.name))
                if sub and not sym.name.lower().startswith(sub):
                    continue
                items.append(
                    _completion_item(
                        f":={sym.name}",
                        kind=COMPLETION_KIND_VARIABLE,
                        insert_text=f":={sym.name}",
                        replace_range=replace_range,
                        detail="reassign mutable local",
                        filter_text=f":={sym.name} {sym.name}",
                        sort_text=f"0_{sym.name}",
                    )
                )
        return items

    if prefix.startswith("&"):
        sub = prefix[1:].lower()
        for sym in visible:
            if sym.kind in ("word", "local") and (sym.kind, sym.name) not in seen_names:
                seen_names.add((sym.kind, sym.name))
                if sub and not sym.name.lower().startswith(sub):
                    continue
                items.append(
                    _completion_item(
                        f"&{sym.name}",
                        kind=COMPLETION_KIND_FUNCTION if sym.kind == "word" else COMPLETION_KIND_VARIABLE,
                        insert_text=f"&{sym.name}",
                        replace_range=replace_range,
                        detail=sym.contract or f"ref to {sym.kind}",
                        documentation=_format_symbol_hover(sym),
                        filter_text=f"&{sym.name} {sym.name}",
                        sort_text=f"0_{sym.name}",
                    )
                )
        return items

    if prefix.startswith("^") or prefix.startswith("?"):
        sigil = prefix[0]
        sub = prefix[1:].lower()
        for sym in visible:
            if sym.kind == "record" and (sym.kind, sym.name) not in seen_names:
                seen_names.add((sym.kind, sym.name))
                if sub and not sym.name.lower().startswith(sub):
                    continue
                items.append(
                    _completion_item(
                        f"{sigil}{sym.name}",
                        kind=COMPLETION_KIND_STRUCT,
                        insert_text=f"{sigil}{sym.name}",
                        replace_range=replace_range,
                        detail="construct record" if sigil == "^" else "record type check",
                        documentation=_format_symbol_hover(sym),
                        filter_text=f"{sigil}{sym.name} {sym.name}",
                        sort_text=f"0_{sym.name}",
                    )
                )
        # Fall through to also include operators starting with `^` or `?`

    # 4. General completion: in-scope symbols + implicits + hash literals + mnemonic operators
    low = prefix.lower()

    if not prefix.startswith(("^", "?")):
        for sym in visible:
            key = (sym.kind, sym.name)
            if key in seen_names:
                continue
            seen_names.add(key)
            if low and low not in sym.name.lower():
                continue
            if sym.kind == "word":
                items.append(
                    _completion_item(
                        sym.name,
                        kind=COMPLETION_KIND_FUNCTION,
                        insert_text=sym.name,
                        replace_range=replace_range,
                        detail=sym.contract or "word",
                        documentation=_format_symbol_hover(sym),
                        sort_text=f"1_{sym.name}",
                    )
                )
            elif sym.kind == "local":
                items.append(
                    _completion_item(
                        sym.name,
                        kind=COMPLETION_KIND_VARIABLE,
                        insert_text=sym.name,
                        replace_range=replace_range,
                        detail="mutable local" if sym.mutable else "local",
                        documentation=_format_symbol_hover(sym),
                        sort_text=f"0_{sym.name}",
                    )
                )
            elif sym.kind == "record":
                items.append(
                    _completion_item(
                        f"^{sym.name}",
                        kind=COMPLETION_KIND_STRUCT,
                        insert_text=f"^{sym.name}",
                        replace_range=replace_range,
                        detail="record constructor",
                        documentation=_format_symbol_hover(sym),
                        filter_text=f"^{sym.name} {sym.name}",
                        sort_text=f"1_{sym.name}",
                    )
                )
            elif sym.kind in ("const", "import_stak", "import_py"):
                kind = COMPLETION_KIND_CONSTANT if sym.kind == "const" else COMPLETION_KIND_MODULE
                detail = (
                    f'Stak module "{sym.import_target}"'
                    if sym.kind == "import_stak"
                    else f'Python module "{sym.import_target}"'
                    if sym.kind == "import_py"
                    else "constant"
                )
                items.append(
                    _completion_item(
                        sym.name,
                        kind=kind,
                        insert_text=sym.name,
                        replace_range=replace_range,
                        detail=detail,
                        documentation=_format_symbol_hover(sym, mod_index=index.imported_modules.get(sym.name)),
                        sort_text=f"1_{sym.name}",
                    )
                )

        # Implicits (`_args`, `_env`, `_cwd`, `_i`, `_err`, `_self`)
        for imp_name, imp_doc in IMPLICIT_DOCS.items():
            if imp_name == "_":
                continue
            if low and low not in imp_name.lower():
                continue
            items.append(
                _completion_item(
                    imp_name,
                    kind=COMPLETION_KIND_VARIABLE,
                    insert_text=imp_name,
                    replace_range=replace_range,
                    detail=f"implicit ({imp_doc.type_tag})",
                    documentation=format_implicit_hover(imp_doc),
                    sort_text=f"2_{imp_name}",
                )
            )

        # Hash literals (`#1`, `#0`, `#_`) searchable by `true`/`false`/`null`
        for lex, lit_doc in LITERAL_DOCS.items():
            filter_str = f"{lex} {lit_doc.name} {' '.join(lit_doc.mnemonics)}"
            if low and not any(t.startswith(low) or low in t for t in (lex, lit_doc.name, *lit_doc.mnemonics)):
                continue
            items.append(
                _completion_item(
                    f"{lex}  ({lit_doc.name})",
                    kind=COMPLETION_KIND_VALUE,
                    insert_text=lex,
                    replace_range=replace_range,
                    detail=f"{lit_doc.type_tag} literal",
                    documentation=format_literal_hover(lit_doc),
                    filter_text=filter_str,
                    sort_text=f"3_{lit_doc.name}",
                )
            )

    # All 103 standalone operators searchable by symbol, name, and English mnemonics
    for op_sym, op_doc in OPERATOR_DOCS.items():
        search_terms = (op_sym.lower(), op_doc.name.lower(), *(m.lower() for m in op_doc.mnemonics))
        if low and not any(low in term for term in search_terms):
            continue
        is_exact_or_prefix = bool(low) and any(term.startswith(low) for term in search_terms)
        sort_bucket = "2" if is_exact_or_prefix else "4"
        filter_str = f"{op_sym} {op_doc.name} {' '.join(op_doc.mnemonics)}"
        items.append(
            _completion_item(
                f"{op_sym}  ({op_doc.name})",
                kind=COMPLETION_KIND_OPERATOR,
                insert_text=op_sym,
                replace_range=replace_range,
                detail=f"{op_doc.effect} — {op_doc.summary}",
                documentation=format_operator_hover(op_doc),
                filter_text=filter_str,
                sort_text=f"{sort_bucket}_{op_doc.name}_{op_sym}",
            )
        )

    return items


# ---------------------------------------------------------------------------
# JSON-RPC 2.0 / LSP Stdio Server
# ---------------------------------------------------------------------------


def read_lsp_message(stream: BinaryIO) -> dict[str, Any] | None:
    """Read one `Content-Length`-framed JSON-RPC message from `stream`, or `None` on EOF."""
    headers: dict[str, str] = {}
    while True:
        raw_line = stream.readline()
        if not raw_line:
            return None
        line = raw_line.decode("ascii", errors="replace").strip()
        if line == "":
            if headers:
                break
            continue
        if ":" in line:
            key, val = line.split(":", 1)
            headers[key.strip().lower()] = val.strip()

    length_str = headers.get("content-length")
    if length_str is None:
        return None
    length = int(length_str)
    body = stream.read(length)
    if len(body) < length:
        return None
    return json.loads(body.decode("utf-8"))


def write_lsp_message(stream: BinaryIO, payload: dict[str, Any]) -> None:
    """Write one `Content-Length`-framed JSON-RPC message to `stream` and flush."""
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    header = f"Content-Length: {len(body)}\r\n\r\n".encode("ascii")
    stream.write(header)
    stream.write(body)
    stream.flush()


class LspServer:
    """Stateful Stak Language Server speaking LSP over binary stdin/stdout streams."""

    def __init__(
        self,
        *,
        in_stream: BinaryIO | None = None,
        out_stream: BinaryIO | None = None,
        loader: ModuleLoader | None = None,
    ) -> None:
        self.in_stream: BinaryIO = in_stream if in_stream is not None else sys.stdin.buffer
        self.out_stream: BinaryIO = out_stream if out_stream is not None else sys.stdout.buffer
        self.loader = loader or ModuleLoader()
        self.documents: dict[str, str] = {}  # uri -> text
        self.indices: dict[str, DocumentIndex] = {}  # uri -> DocumentIndex
        self.shutdown_requested = False
        self.running = True

    def _send(self, payload: dict[str, Any]) -> None:
        write_lsp_message(self.out_stream, payload)

    def _send_response(self, req_id: Any, result: Any) -> None:
        self._send({"jsonrpc": "2.0", "id": req_id, "result": result})

    def _send_error(self, req_id: Any, code: int, message: str) -> None:
        self._send(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": code, "message": message},
            }
        )

    def _send_notification(self, method: str, params: dict[str, Any]) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def _analyze_and_publish(self, uri: str) -> DocumentIndex:
        text = self.documents.get(uri, "")
        file_path = uri_to_path(uri)
        idx = analyze_document(
            text,
            file_path,
            open_docs=self.documents,
            loader=self.loader,
        )
        self.indices[uri] = idx
        self._send_notification(
            "textDocument/publishDiagnostics",
            {
                "uri": uri,
                "diagnostics": idx.diagnostics,
            },
        )
        return idx

    def _get_index(self, uri: str) -> DocumentIndex | None:
        idx = self.indices.get(uri)
        if idx is not None:
            return idx
        if uri in self.documents:
            return self._analyze_and_publish(uri)
        file_path = uri_to_path(uri)
        if os.path.isfile(file_path):
            try:
                text = Path(file_path).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                return None
            idx = analyze_document(text, file_path, open_docs=self.documents, loader=self.loader)
            self.indices[uri] = idx
            return idx
        return None

    def handle_message(self, msg: dict[str, Any]) -> None:
        """Process a single decoded JSON-RPC message."""
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params") or {}

        if method == "initialize":
            self._send_response(
                req_id,
                {
                    "capabilities": {
                        "textDocumentSync": {
                            "openClose": True,
                            "change": 1,  # Full document sync
                            "save": {"includeText": True},
                        },
                        "hoverProvider": True,
                        "completionProvider": {
                            "resolveProvider": False,
                            "triggerCharacters": list(_TRIGGER_CHARS),
                        },
                        "definitionProvider": True,
                        "documentSymbolProvider": True,
                    },
                    "serverInfo": {
                        "name": "stak-lsp",
                        "version": __version__,
                    },
                },
            )
            return

        if method == "initialized":
            return

        if method == "shutdown":
            self.shutdown_requested = True
            self._send_response(req_id, None)
            return

        if method == "exit":
            self.running = False
            return

        if method == "textDocument/didOpen":
            td = params.get("textDocument") or {}
            uri = td.get("uri", "")
            self.documents[uri] = td.get("text", "")
            self._analyze_and_publish(uri)
            return

        if method == "textDocument/didChange":
            td = params.get("textDocument") or {}
            uri = td.get("uri", "")
            changes = params.get("contentChanges") or []
            if changes:
                self.documents[uri] = changes[-1].get("text", "")
                self._analyze_and_publish(uri)
            return

        if method == "textDocument/didSave":
            td = params.get("textDocument") or {}
            uri = td.get("uri", "")
            if "text" in params and params["text"] is not None:
                self.documents[uri] = params["text"]
            if uri in self.documents:
                self._analyze_and_publish(uri)
            # Re-analyze any other open documents that might import this saved file
            for other_uri in list(self.documents):
                if other_uri != uri:
                    self._analyze_and_publish(other_uri)
            return

        if method == "textDocument/didClose":
            td = params.get("textDocument") or {}
            uri = td.get("uri", "")
            self.documents.pop(uri, None)
            self.indices.pop(uri, None)
            self._send_notification(
                "textDocument/publishDiagnostics",
                {"uri": uri, "diagnostics": []},
            )
            return

        if method == "textDocument/hover":
            td = params.get("textDocument") or {}
            pos = params.get("position") or {}
            idx = self._get_index(td.get("uri", ""))
            result = get_hover(idx, int(pos.get("line", 0)), int(pos.get("character", 0))) if idx else None
            self._send_response(req_id, result)
            return

        if method == "textDocument/completion":
            td = params.get("textDocument") or {}
            pos = params.get("position") or {}
            idx = self._get_index(td.get("uri", ""))
            items = get_completions(idx, int(pos.get("line", 0)), int(pos.get("character", 0))) if idx else []
            self._send_response(req_id, {"isIncomplete": False, "items": items})
            return

        if method == "textDocument/definition":
            td = params.get("textDocument") or {}
            pos = params.get("position") or {}
            idx = self._get_index(td.get("uri", ""))
            loc = get_definition(idx, int(pos.get("line", 0)), int(pos.get("character", 0))) if idx else None
            self._send_response(req_id, loc)
            return

        if method == "textDocument/documentSymbol":
            td = params.get("textDocument") or {}
            idx = self._get_index(td.get("uri", ""))
            symbols = get_document_symbols(idx) if idx else []
            self._send_response(req_id, symbols)
            return

        if req_id is not None:
            self._send_error(req_id, -32601, f"Method not found: {method}")

    def serve_forever(self) -> int:
        """Main blocking stdio loop until `exit` notification or EOF."""
        while self.running:
            msg = read_lsp_message(self.in_stream)
            if msg is None:
                break
            try:
                self.handle_message(msg)
            except Exception as exc:  # pragma: no cover
                if msg.get("id") is not None:
                    self._send_error(msg["id"], -32603, f"Internal error: {exc}")
        return 0 if self.shutdown_requested else 0


def run_lsp_server(
    *,
    in_stream: BinaryIO | None = None,
    out_stream: BinaryIO | None = None,
) -> int:
    """Start the Stak LSP stdio server."""
    server = LspServer(in_stream=in_stream, out_stream=out_stream)
    return server.serve_forever()


__all__ = [
    "DocumentIndex",
    "LspServer",
    "SymbolEntry",
    "analyze_document",
    "extract_doc_comment",
    "find_token_at",
    "get_completions",
    "get_definition",
    "get_document_symbols",
    "get_hover",
    "path_to_uri",
    "read_lsp_message",
    "run_lsp_server",
    "uri_to_path",
    "write_lsp_message",
]
