"""AST -> Python 3 code generator and source-mapped execution helpers for Stak v1.0."""

from __future__ import annotations

from dataclasses import dataclass
import os
from typing import Any, Sequence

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
    VarRef,
    WordCall,
    WordDef,
)
from .errors import (
    Span,
    StakError,
    StakMutabilityError,
    StakNameError,
    StakRuntimeError,
    StakValueError,
)
from .parser import parse
from .runtime import (
    CORE_OP_FUNCTIONS,
    StakContext,
    StakModuleExports,
    StakQuotation,
    run_module_fn,
    undefined_name_hint,
)


@dataclass(frozen=True, slots=True)
class CompiledModule:
    """Result of transpiling a Stak AST into Python 3 source with a location table."""

    python_source: str
    locs: tuple[Span, ...]
    file: str
    source: str | None = None


@dataclass(frozen=True, slots=True)
class _LocalBinding:
    py_name: str
    mutable: bool


@dataclass(frozen=True, slots=True)
class _ConstBinding:
    py_name: str


@dataclass(frozen=True, slots=True)
class _WordBinding:
    py_cell: str | None  # None means module-level `_mod_words[name]`


@dataclass(frozen=True, slots=True)
class _RecordBinding:
    py_cell: str | None  # None means module-level `_mod_records[name]`


class _Scope:
    """Compile-time lexical scope frame."""

    def __init__(
        self,
        parent: _Scope | None = None,
        *,
        is_module_top: bool = False,
    ) -> None:
        self.parent = parent
        self.is_module_top = is_module_top
        self.locals: dict[str, _LocalBinding] = {}
        self.consts: dict[str, _ConstBinding] = {}
        self.words: dict[str, _WordBinding] = {}
        self.records: dict[str, _RecordBinding] = {}

    def lookup_local(self, name: str) -> _LocalBinding | None:
        cur: _Scope | None = self
        while cur is not None:
            if name in cur.locals:
                return cur.locals[name]
            cur = cur.parent
        return None

    def lookup_const(self, name: str) -> _ConstBinding | None:
        cur: _Scope | None = self
        while cur is not None:
            if name in cur.consts:
                return cur.consts[name]
            cur = cur.parent
        return None

    def lookup_word(self, name: str) -> _WordBinding | None:
        cur: _Scope | None = self
        while cur is not None:
            if name in cur.words:
                return cur.words[name]
            cur = cur.parent
        return None

    def lookup_record(self, name: str) -> _RecordBinding | None:
        cur: _Scope | None = self
        while cur is not None:
            if name in cur.records:
                return cur.records[name]
            cur = cur.parent
        return None


class CodeGenerator:
    """Transpiles a Stak `Program` AST into readable, source-mapped Python 3 code."""

    def __init__(self) -> None:
        self._counter: int = 0
        self._locs: list[Span] = []
        self._loc_index: dict[Span, int] = {}
        self._repl_mode: bool = False

    def _fresh(self, prefix: str) -> str:
        self._counter += 1
        return f"{prefix}_{self._counter}"

    def _loc_id(self, span: Span) -> int:
        idx = self._loc_index.get(span)
        if idx is None:
            idx = len(self._locs)
            self._locs.append(span)
            self._loc_index[span] = idx
        return idx

    def generate(
        self,
        program: Program,
        *,
        source: str | None = None,
        standalone: bool = False,
        check_contracts: bool = True,
        repl_locals: dict[str, tuple[list[Any], bool]] | None = None,
    ) -> CompiledModule:
        """Generate Python 3 source code for `program`."""
        self._counter = 0
        self._locs = []
        self._loc_index = {}
        self._repl_mode = repl_locals is not None

        top_scope = _Scope(parent=None, is_module_top=True)
        # Pre-register top-level word and record definitions for forward/mutual references.
        for item in program.items:
            if isinstance(item, WordDef):
                top_scope.words[item.name] = _WordBinding(py_cell=None)
            elif isinstance(item, RecordDef):
                top_scope.records[item.name] = _RecordBinding(py_cell=None)

        body_lines: list[str] = []
        if repl_locals is not None:
            for name, (_cell, is_mut) in repl_locals.items():
                if is_mut:
                    py_name = self._fresh(f"_m_{name}")
                    top_scope.locals[name] = _LocalBinding(py_name=py_name, mutable=True)
                    body_lines.append(f"    {py_name} = _mod_locals[{name!r}][0]")
                else:
                    py_name = self._fresh(f"_v_{name}")
                    top_scope.locals[name] = _LocalBinding(py_name=py_name, mutable=False)
                    body_lines.append(f"    {py_name} = _mod_locals[{name!r}][0][0]")

        self._emit_sequence(program.items, top_scope, body_lines, indent=1)

        file_name = program.span.file
        lines: list[str] = [
            f'"""Generated from {file_name} by Stak v1.0 transpiler."""',
            "from __future__ import annotations",
            "",
            "from stak import runtime as _rt",
            "from stak.errors import Span as _Span",
            "",
            f"__STAK_FILE__ = {file_name!r}",
            "__STAK_LOCS__ = (",
        ]
        for sp in self._locs:
            lines.append(
                f"    _Span({sp.file!r}, {sp.line!r}, {sp.col!r}, {sp.end_line!r}, {sp.end_col!r}),"
            )
        lines.extend(
            [
                ")",
                "_L = __STAK_LOCS__",
                "",
                "",
                "def _stak_module(_ctx, _mod_words=None, _mod_consts=None, _mod_records=None, _mod_locals=None):",
                "    if _mod_words is None:",
                "        _mod_words = {}",
                "    if _mod_consts is None:",
                "        _mod_consts = {}",
                "    if _mod_records is None:",
                "        _mod_records = {}",
                "    if _mod_locals is None:",
                "        _mod_locals = {}",
            ]
        )
        lines.extend(body_lines)
        lines.append(
            "    return _rt.StakModuleExports(words=_mod_words, consts=_mod_consts, records=_mod_records)"
        )

        if standalone:
            ctx_args = (
                "args=_sys.argv[1:]"
                if check_contracts
                else "args=_sys.argv[1:], check_contracts=False"
            )
            lines.extend(
                [
                    "",
                    "",
                    'if __name__ == "__main__":',
                    "    import sys as _sys",
                    "    from stak.errors import StakError as _StakError",
                    f"    _ctx = _rt.StakContext({ctx_args})",
                    "    try:",
                    "        _rt.run_module_fn(_stak_module, _ctx)",
                    "    except _StakError as _exc:",
                    "        _sys.stderr.write(str(_exc) + '\\n')",
                    "        _sys.exit(1)",
                ]
            )

        lines.append("")
        return CompiledModule(
            python_source="\n".join(lines),
            locs=tuple(self._locs),
            file=file_name,
            source=source,
        )

    def _emit_sequence(
        self,
        nodes: Sequence[Node],
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent
        # Pre-declare local word and record cells in non-module blocks for mutual/forward refs.
        if not scope.is_module_top:
            for node in nodes:
                if isinstance(node, WordDef) and node.name not in scope.words:
                    cell_name = self._fresh(f"_wc_{node.name}")
                    scope.words[node.name] = _WordBinding(py_cell=cell_name)
                    out.append(f"{pad}{cell_name} = [None]")
                elif isinstance(node, RecordDef) and node.name not in scope.records:
                    cell_name = self._fresh(f"_rc_{node.name}")
                    scope.records[node.name] = _RecordBinding(py_cell=cell_name)
                    out.append(f"{pad}{cell_name} = [None]")

        for node in nodes:
            self._emit_node(node, scope, out, indent)

    def _emit_node(
        self,
        node: Node,
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent

        if isinstance(node, Literal):
            out.append(f"{pad}_ctx.push({node.value!r})")
            return

        if isinstance(node, InterpString):
            self._emit_interp_string(node, scope, out, indent)
            return

        if isinstance(node, ListLit):
            self._emit_list_lit(node, scope, out, indent)
            return

        if isinstance(node, MapLit):
            self._emit_map_lit(node, scope, out, indent)
            return

        if isinstance(node, Quotation):
            self._emit_quotation(node, scope, out, indent)
            return

        if isinstance(node, WordDef):
            self._emit_word_def(node, scope, out, indent)
            return

        if isinstance(node, RecordDef):
            self._emit_record_def(node, scope, out, indent)
            return

        if isinstance(node, RecordOp):
            self._emit_record_op(node, scope, out, indent)
            return

        if isinstance(node, Bind):
            self._emit_bind(node, scope, out, indent)
            return

        if isinstance(node, DestructList):
            self._emit_destruct_list(node, scope, out, indent)
            return

        if isinstance(node, DestructMap):
            self._emit_destruct_map(node, scope, out, indent)
            return

        if isinstance(node, VarRef):
            self._emit_var_ref(node, scope, out, indent)
            return

        if isinstance(node, WordCall):
            loc_i = self._loc_id(node.span)
            expr = self._word_lookup_expr(node.name, scope, loc_i)
            out.append(f"{pad}{expr}.invoke(_ctx, _L[{loc_i}])")
            return

        if isinstance(node, QuoteRef):
            self._emit_quote_ref(node, scope, out, indent)
            return

        if isinstance(node, InvokeRef):
            self._emit_invoke_ref(node, scope, out, indent)
            return

        if isinstance(node, AttrOp):
            loc_i = self._loc_id(node.span)
            fn_name = {"get": "attr_get", "set": "attr_set", "mut": "attr_mut"}[node.mode]
            out.append(f"{pad}_rt.{fn_name}(_ctx, {node.name!r}, _L[{loc_i}])")
            return

        if isinstance(node, Op):
            self._emit_op(node, out, indent)
            return

        if isinstance(node, ImportStak):
            self._emit_import_stak(node, scope, out, indent)
            return

        if isinstance(node, ImportPy):
            self._emit_import_py(node, scope, out, indent)
            return

        if isinstance(node, MethodCall):
            loc_i = self._loc_id(node.span)
            fn_name = {"0": "method_call_0", "n": "method_call_n", "kw": "method_call_kw"}[
                node.arity
            ]
            out.append(f"{pad}_rt.{fn_name}(_ctx, {node.name!r}, _L[{loc_i}])")
            return

        if isinstance(node, QualOp):
            self._emit_qual_op(node, scope, out, indent)
            return

        raise TypeError(f"Unsupported AST node in codegen: {node!r}")

    def _emit_interp_string(
        self,
        node: InterpString,
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent
        if not node.parts:
            out.append(f"{pad}_ctx.push('')")
            return

        part_exprs: list[str] = []
        for part in node.parts:
            if isinstance(part, str):
                part_exprs.append(repr(part))
            else:
                sub_fn = self._fresh("_sub")
                expr_span = part[0].span if part else node.span
                loc_i = self._loc_id(expr_span)
                sub_scope = _Scope(parent=scope, is_module_top=False)
                out.append(f"{pad}def {sub_fn}(_ctx):")
                if part:
                    self._emit_sequence(part, sub_scope, out, indent + 1)
                else:
                    out.append(f"{pad}    pass")
                part_exprs.append(f"_ctx.eval_interp({sub_fn}, _L[{loc_i}])")

        if len(part_exprs) == 1:
            out.append(f"{pad}_ctx.push({part_exprs[0]})")
        else:
            joined = ", ".join(part_exprs)
            out.append(f"{pad}_ctx.push(''.join([{joined}]))")

    def _emit_list_lit(
        self,
        node: ListLit,
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent
        if not node.items:
            out.append(f"{pad}_ctx.push([])")
            return
        if all(isinstance(it, Literal) for it in node.items):
            vals = ", ".join(repr(it.value) for it in node.items if isinstance(it, Literal))
            out.append(f"{pad}_ctx.push([{vals}])")
            return

        sub_fn = self._fresh("_sub")
        sub_scope = _Scope(parent=scope, is_module_top=False)
        out.append(f"{pad}def {sub_fn}(_ctx):")
        self._emit_sequence(node.items, sub_scope, out, indent + 1)
        out.append(f"{pad}_ctx.push(_ctx.eval_list({sub_fn}))")

    def _emit_map_lit(
        self,
        node: MapLit,
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent
        if not node.items:
            out.append(f"{pad}_ctx.push({{}})")
            return

        loc_i = self._loc_id(node.span)
        sub_fn = self._fresh("_sub")
        sub_scope = _Scope(parent=scope, is_module_top=False)
        out.append(f"{pad}def {sub_fn}(_ctx):")
        self._emit_sequence(node.items, sub_scope, out, indent + 1)
        out.append(f"{pad}_ctx.push(_ctx.eval_map({sub_fn}, _L[{loc_i}]))")

    def _format_contract_expr(self, contract: Contract | None) -> str:
        if contract is None:
            return "None"

        def _fmt_slots(slots: tuple[Any, ...]) -> str:
            if not slots:
                return "()"
            items = ", ".join(
                f"_rt.SlotSpec({s.name!r}, {s.type_tag!r}, {s.variadic!r}, {s.bracketed!r})"
                for s in slots
            )
            return f"({items},)"

        return (
            f"_rt.ContractSpec(inputs={_fmt_slots(contract.inputs)}, "
            f"outputs={_fmt_slots(contract.outputs)})"
        )

    def _emit_quotation(
        self,
        node: Quotation,
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent
        q_fn = self._fresh("_q")
        loc_i = self._loc_id(node.span)
        q_scope = _Scope(parent=scope, is_module_top=False)
        out.append(f"{pad}def {q_fn}(_ctx):")
        if node.body:
            self._emit_sequence(node.body, q_scope, out, indent + 1)
        else:
            out.append(f"{pad}    pass")
        contract_expr = self._format_contract_expr(node.contract)
        out.append(
            f"{pad}_ctx.push(_rt.StakQuotation({q_fn}, name='<quot>', contract={contract_expr}, is_word=False, def_loc=_L[{loc_i}], ctx=_ctx))"
        )

    def _emit_word_def(
        self,
        node: WordDef,
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent
        w_fn = self._fresh(f"_w_{node.name}")
        loc_i = self._loc_id(node.span)
        w_scope = _Scope(parent=scope, is_module_top=False)
        out.append(f"{pad}def {w_fn}(_ctx):")
        if node.body:
            self._emit_sequence(node.body, w_scope, out, indent + 1)
        else:
            out.append(f"{pad}    pass")

        contract_expr = self._format_contract_expr(node.contract)
        quot_expr = (
            f"_rt.StakQuotation({w_fn}, name={node.name!r}, contract={contract_expr}, is_word=True, def_loc=_L[{loc_i}], ctx=_ctx)"
        )
        if scope.is_module_top:
            scope.words[node.name] = _WordBinding(py_cell=None)
            out.append(f"{pad}_mod_words[{node.name!r}] = {quot_expr}")
        else:
            wb = scope.words.get(node.name)
            if wb is None or wb.py_cell is None:
                cell_name = self._fresh(f"_wc_{node.name}")
                scope.words[node.name] = _WordBinding(py_cell=cell_name)
                out.append(f"{pad}{cell_name} = [{quot_expr}]")
            else:
                out.append(f"{pad}{wb.py_cell}[0] = {quot_expr}")

    def _emit_record_def(
        self,
        node: RecordDef,
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent
        loc_i = self._loc_id(node.span)
        rec_expr = f"_rt.make_record_type(_ctx, {node.name!r}, {node.fields!r}, _L[{loc_i}])"
        if scope.is_module_top:
            scope.records[node.name] = _RecordBinding(py_cell=None)
            out.append(f"{pad}_mod_records[{node.name!r}] = {rec_expr}")
        else:
            rb = scope.records.get(node.name)
            if rb is None or rb.py_cell is None:
                cell_name = self._fresh(f"_rc_{node.name}")
                scope.records[node.name] = _RecordBinding(py_cell=cell_name)
                out.append(f"{pad}{cell_name} = [{rec_expr}]")
            else:
                out.append(f"{pad}{rb.py_cell}[0] = {rec_expr}")

    def _record_lookup_expr(self, name: str, scope: _Scope, loc_i: int) -> str:
        rb = scope.lookup_record(name)
        if rb is not None and rb.py_cell is not None:
            return f"_rt.get_local_record(_ctx, {rb.py_cell}, {name!r}, _L[{loc_i}])"
        return f"_rt.get_record(_ctx, _mod_records, {name!r}, _L[{loc_i}])"

    def _emit_record_op(
        self,
        node: RecordOp,
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent
        loc_i = self._loc_id(node.span)
        rec_expr = self._record_lookup_expr(node.name, scope, loc_i)
        fn_name = "record_new" if node.mode == "new" else "record_is"
        out.append(f"{pad}_rt.{fn_name}(_ctx, {rec_expr}, _L[{loc_i}])")

    def _emit_bind(
        self,
        node: Bind,
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent
        loc_i = self._loc_id(node.span)

        if node.mode == "immut":
            if node.name == "_":
                out.append(f"{pad}_ctx.pop(_L[{loc_i}], ':_')")
                return
            py_name = self._fresh(f"_v_{node.name}")
            scope.locals[node.name] = _LocalBinding(py_name=py_name, mutable=False)
            out.append(f"{pad}{py_name} = _ctx.pop(_L[{loc_i}], {':' + node.name!r})")
            if self._repl_mode and scope.is_module_top:
                out.append(f"{pad}_mod_locals[{node.name!r}] = ([{py_name}], False)")
            return

        if node.mode == "mut":
            if node.name == "_":
                out.append(f"{pad}_ctx.pop(_L[{loc_i}], '::_')")
                return
            py_name = self._fresh(f"_m_{node.name}")
            scope.locals[node.name] = _LocalBinding(py_name=py_name, mutable=True)
            out.append(f"{pad}{py_name} = [_ctx.pop(_L[{loc_i}], {'::' + node.name!r})]")
            if self._repl_mode and scope.is_module_top:
                out.append(f"{pad}_mod_locals[{node.name!r}] = ({py_name}, True)")
            return

        if node.mode == "assign":
            binding = scope.lookup_local(node.name)
            if binding is None:
                out.append(
                    f"{pad}_rt.raise_name_error(_ctx, {node.name!r}, 'local', _L[{loc_i}])"
                )
                return
            if not binding.mutable:
                out.append(
                    f"{pad}_rt.raise_mutability_error(_ctx, {node.name!r}, _L[{loc_i}])"
                )
                return
            out.append(
                f"{pad}{binding.py_name}[0] = _ctx.pop(_L[{loc_i}], {':=' + node.name!r})"
            )
            return

        if node.mode == "const":
            if scope.is_module_top:
                out.append(
                    f"{pad}_mod_consts[{node.name!r}] = _ctx.pop(_L[{loc_i}], {':' + node.name!r})"
                )
            else:
                py_name = self._fresh(f"_c_{node.name}")
                scope.consts[node.name] = _ConstBinding(py_name=py_name)
                out.append(f"{pad}{py_name} = _ctx.pop(_L[{loc_i}], {':' + node.name!r})")
            return

        raise ValueError(f"Unknown bind mode: {node.mode!r}")

    def _emit_destruct_list(
        self,
        node: DestructList,
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent
        loc_i = self._loc_id(node.span)
        tmp = self._fresh("_dl")
        has_rest = node.rest is not None
        out.append(
            f"{pad}{tmp} = _rt.destruct_list(_ctx, {len(node.targets)}, {has_rest!r}, _L[{loc_i}])"
        )
        for idx, target in enumerate(node.targets):
            if target == "_":
                continue
            py_name = self._fresh(f"_v_{target}")
            scope.locals[target] = _LocalBinding(py_name=py_name, mutable=False)
            out.append(f"{pad}{py_name} = {tmp}[{idx}]")
            if self._repl_mode and scope.is_module_top:
                out.append(f"{pad}_mod_locals[{target!r}] = ([{py_name}], False)")
        if node.rest is not None and node.rest != "_":
            py_name = self._fresh(f"_v_{node.rest}")
            scope.locals[node.rest] = _LocalBinding(py_name=py_name, mutable=False)
            out.append(f"{pad}{py_name} = {tmp}[{len(node.targets)}]")
            if self._repl_mode and scope.is_module_top:
                out.append(f"{pad}_mod_locals[{node.rest!r}] = ([{py_name}], False)")

    def _emit_destruct_map(
        self,
        node: DestructMap,
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent
        loc_i = self._loc_id(node.span)
        tmp = self._fresh("_dm")
        out.append(f"{pad}{tmp} = _rt.destruct_map(_ctx, {node.keys!r}, _L[{loc_i}])")
        for idx, key in enumerate(node.keys):
            py_name = self._fresh(f"_v_{key}")
            scope.locals[key] = _LocalBinding(py_name=py_name, mutable=False)
            out.append(f"{pad}{py_name} = {tmp}[{idx}]")
            if self._repl_mode and scope.is_module_top:
                out.append(f"{pad}_mod_locals[{key!r}] = ([{py_name}], False)")

    def _const_lookup_expr(self, name: str, scope: _Scope, loc_i: int) -> str:
        cb = scope.lookup_const(name)
        if cb is not None:
            return cb.py_name
        return f"_rt.get_const(_ctx, _mod_consts, {name!r}, _L[{loc_i}])"

    def _emit_import_stak(
        self,
        node: ImportStak,
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent
        loc_i = self._loc_id(node.span)
        expr = f"_rt.import_stak(_ctx, {node.path!r}, __STAK_FILE__, _L[{loc_i}])"
        if scope.is_module_top:
            out.append(f"{pad}_mod_consts[{node.alias!r}] = {expr}")
        else:
            py_name = self._fresh(f"_c_{node.alias}")
            scope.consts[node.alias] = _ConstBinding(py_name=py_name)
            out.append(f"{pad}{py_name} = {expr}")

    def _emit_import_py(
        self,
        node: ImportPy,
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent
        loc_i = self._loc_id(node.span)
        expr = f"_rt.import_py(_ctx, {node.module!r}, _L[{loc_i}])"
        if scope.is_module_top:
            out.append(f"{pad}_mod_consts[{node.alias!r}] = {expr}")
        else:
            py_name = self._fresh(f"_c_{node.alias}")
            scope.consts[node.alias] = _ConstBinding(py_name=py_name)
            out.append(f"{pad}{py_name} = {expr}")

    def _emit_qual_op(
        self,
        node: QualOp,
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent
        loc_i = self._loc_id(node.span)
        mod_expr = self._const_lookup_expr(node.mod, scope, loc_i)
        fn_name = {
            "word": "qual_word",
            "const": "qual_const",
            "ref": "qual_ref",
            "rec_new": "qual_rec_new",
            "rec_is": "qual_rec_is",
        }[node.mode]
        out.append(
            f"{pad}_rt.{fn_name}(_ctx, {mod_expr}, {node.mod!r}, {node.member!r}, _L[{loc_i}])"
        )

    def _emit_var_ref(
        self,
        node: VarRef,
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent
        loc_i = self._loc_id(node.span)

        if node.kind == "local":
            binding = scope.lookup_local(node.name)
            if binding is None:
                out.append(
                    f"{pad}_rt.raise_name_error(_ctx, {node.name!r}, 'local', _L[{loc_i}])"
                )
                return
            expr = f"{binding.py_name}[0]" if binding.mutable else binding.py_name
            out.append(f"{pad}_ctx.push({expr})")
            return

        if node.kind == "const":
            out.append(f"{pad}_ctx.push({self._const_lookup_expr(node.name, scope, loc_i)})")
            return

        if node.kind == "implicit":
            # User may explicitly bind `_tmp` via `:_tmp` / `::_tmp`; check lexical locals first.
            binding = scope.lookup_local(node.name)
            if binding is not None:
                expr = f"{binding.py_name}[0]" if binding.mutable else binding.py_name
                out.append(f"{pad}_ctx.push({expr})")
                return
            out.append(f"{pad}_ctx.push(_ctx.get_implicit({node.name!r}, _L[{loc_i}]))")
            return

        raise ValueError(f"Unknown VarRef kind: {node.kind!r}")

    def _word_lookup_expr(self, name: str, scope: _Scope, loc_i: int) -> str:
        wb = scope.lookup_word(name)
        if wb is not None and wb.py_cell is not None:
            return f"_rt.get_local_word(_ctx, {wb.py_cell}, {name!r}, _L[{loc_i}])"
        return f"_rt.get_word(_ctx, _mod_words, {name!r}, _L[{loc_i}])"

    def _emit_quote_ref(
        self,
        node: QuoteRef,
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent
        loc_i = self._loc_id(node.span)
        if node.kind == "word":
            expr = self._word_lookup_expr(node.name, scope, loc_i)
            out.append(f"{pad}_ctx.push({expr})")
            return
        if node.kind == "local":
            binding = scope.lookup_local(node.name)
            if binding is None:
                out.append(
                    f"{pad}_rt.raise_name_error(_ctx, {node.name!r}, 'local', _L[{loc_i}])"
                )
                return
            expr = f"{binding.py_name}[0]" if binding.mutable else binding.py_name
            out.append(f"{pad}_ctx.push({expr})")
            return
        if node.kind == "implicit":
            binding = scope.lookup_local(node.name)
            if binding is not None:
                expr = f"{binding.py_name}[0]" if binding.mutable else binding.py_name
                out.append(f"{pad}_ctx.push({expr})")
                return
            out.append(f"{pad}_ctx.push(_ctx.get_implicit({node.name!r}, _L[{loc_i}]))")
            return
        raise ValueError(f"Unknown QuoteRef kind: {node.kind!r}")

    def _emit_invoke_ref(
        self,
        node: InvokeRef,
        scope: _Scope,
        out: list[str],
        indent: int,
    ) -> None:
        pad = "    " * indent
        loc_i = self._loc_id(node.span)
        label = "@" + node.name
        if node.kind == "word":
            expr = self._word_lookup_expr(node.name, scope, loc_i)
            out.append(f"{pad}{expr}.invoke(_ctx, _L[{loc_i}])")
            return
        if node.kind == "local":
            binding = scope.lookup_local(node.name)
            if binding is None:
                out.append(
                    f"{pad}_rt.raise_name_error(_ctx, {node.name!r}, 'local', _L[{loc_i}])"
                )
                return
            expr = f"{binding.py_name}[0]" if binding.mutable else binding.py_name
            out.append(f"{pad}_rt.invoke_value(_ctx, {expr}, _L[{loc_i}], {label!r})")
            return
        if node.kind == "implicit":
            binding = scope.lookup_local(node.name)
            if binding is not None:
                expr = f"{binding.py_name}[0]" if binding.mutable else binding.py_name
                out.append(f"{pad}_rt.invoke_value(_ctx, {expr}, _L[{loc_i}], {label!r})")
                return
            out.append(
                f"{pad}_rt.invoke_value(_ctx, _ctx.get_implicit({node.name!r}, _L[{loc_i}]), _L[{loc_i}], {label!r})"
            )
            return
        raise ValueError(f"Unknown InvokeRef kind: {node.kind!r}")

    def _emit_op(self, node: Op, out: list[str], indent: int) -> None:
        pad = "    " * indent
        loc_i = self._loc_id(node.span)
        fn_name = CORE_OP_FUNCTIONS.get(node.symbol)
        if fn_name is not None:
            out.append(f"{pad}_rt.{fn_name}(_ctx, _L[{loc_i}])")
            return
        out.append(f"{pad}_rt.not_implemented(_ctx, {f'Operator {node.symbol!r}'!r}, _L[{loc_i}])")


# ---------------------------------------------------------------------------
# Static Scoping & Mutability Checker (for `stak check`)
# ---------------------------------------------------------------------------

_BUILTIN_IMPLICITS = frozenset({"_args", "_env", "_cwd", "_i", "_err", "_self"})


class _CheckScope:
    """Static lexical scope frame used by `check_program`."""

    def __init__(
        self,
        parent: _CheckScope | None = None,
        *,
        is_module_top: bool = False,
        in_word: bool = False,
        in_quot: bool = False,
    ) -> None:
        self.parent = parent
        self.is_module_top = is_module_top
        self.in_word = in_word
        self.in_quot = in_quot
        self.locals: dict[str, bool] = {}  # name -> mutable
        self.consts: set[str] = set()
        self.words: set[str] = set()
        self.records: set[str] = set()

    def lookup_local(self, name: str) -> bool | None:
        cur: _CheckScope | None = self
        while cur is not None:
            if name in cur.locals:
                return cur.locals[name]
            cur = cur.parent
        return None

    def has_const(self, name: str) -> bool:
        cur: _CheckScope | None = self
        while cur is not None:
            if name in cur.consts:
                return True
            cur = cur.parent
        return False

    def has_word(self, name: str) -> bool:
        cur: _CheckScope | None = self
        while cur is not None:
            if name in cur.words:
                return True
            cur = cur.parent
        return False

    def has_record(self, name: str) -> bool:
        cur: _CheckScope | None = self
        while cur is not None:
            if name in cur.records:
                return True
            cur = cur.parent
        return False


def check_program(program: Program, *, source: str | None = None) -> list[StakError]:
    """Run static scoping, mutability, and sanity checks on a parsed `Program`."""
    errors: list[StakError] = []

    def _err(
        exc_cls: type[StakError],
        msg: str,
        span: Span,
        *,
        hint: str | None = None,
    ) -> None:
        errors.append(
            exc_cls(
                msg,
                file=span.file,
                line=span.line,
                col=span.col,
                hint=hint,
                source=source,
            )
        )

    def _check_seq(nodes: Sequence[Node], scope: _CheckScope) -> None:
        # Pre-declare words and records in the block (and top-level constants/imports).
        for node in nodes:
            if isinstance(node, WordDef):
                scope.words.add(node.name)
            elif isinstance(node, RecordDef):
                scope.records.add(node.name)
            elif scope.is_module_top:
                if isinstance(node, Bind) and node.mode == "const":
                    scope.consts.add(node.name)
                elif isinstance(node, (ImportStak, ImportPy)):
                    scope.consts.add(node.alias)

        for node in nodes:
            _check_node(node, scope)

    def _check_node(node: Node, scope: _CheckScope) -> None:
        if isinstance(node, Literal):
            return

        if isinstance(node, InterpString):
            for part in node.parts:
                if not isinstance(part, str) and part:
                    sub_scope = _CheckScope(
                        parent=scope,
                        in_word=scope.in_word,
                        in_quot=scope.in_quot,
                    )
                    _check_seq(part, sub_scope)
            return

        if isinstance(node, (ListLit, MapLit)):
            if node.items:
                sub_scope = _CheckScope(
                    parent=scope,
                    in_word=scope.in_word,
                    in_quot=scope.in_quot,
                )
                _check_seq(node.items, sub_scope)
            return

        if isinstance(node, Quotation):
            q_scope = _CheckScope(parent=scope, in_word=scope.in_word, in_quot=True)
            _check_seq(node.body, q_scope)
            return

        if isinstance(node, WordDef):
            scope.words.add(node.name)
            w_scope = _CheckScope(parent=scope, in_word=True, in_quot=True)
            _check_seq(node.body, w_scope)
            return

        if isinstance(node, RecordDef):
            scope.records.add(node.name)
            seen: set[str] = set()
            for f in node.fields:
                if f in seen:
                    _err(
                        StakValueError,
                        f"Duplicate record field name {f!r} in '{node.name}'.",
                        node.span,
                    )
                seen.add(f)
            return

        if isinstance(node, (ImportStak, ImportPy)):
            scope.consts.add(node.alias)
            return

        if isinstance(node, Bind):
            if node.mode == "immut":
                if node.name != "_":
                    scope.locals[node.name] = False
            elif node.mode == "mut":
                if node.name != "_":
                    scope.locals[node.name] = True
            elif node.mode == "assign":
                mut = scope.lookup_local(node.name)
                if mut is None:
                    _err(
                        StakNameError,
                        f"Undefined local '{node.name}'.",
                        node.span,
                        hint=undefined_name_hint(node.name, "local"),
                    )
                elif not mut:
                    _err(
                        StakMutabilityError,
                        f"Cannot reassign immutable binding '{node.name}' with ':={node.name}'.",
                        node.span,
                        hint=f"Declare mutable locals with '::{node.name}' to allow reassignment via ':={node.name}'.",
                    )
            elif node.mode == "const":
                scope.consts.add(node.name)
            return

        if isinstance(node, DestructList):
            for target in node.targets:
                if target != "_":
                    scope.locals[target] = False
            if node.rest is not None and node.rest != "_":
                scope.locals[node.rest] = False
            return

        if isinstance(node, DestructMap):
            for key in node.keys:
                scope.locals[key] = False
            return

        if isinstance(node, VarRef):
            if node.kind == "local":
                if scope.lookup_local(node.name) is None:
                    _err(
                        StakNameError,
                        f"Undefined local '{node.name}'.",
                        node.span,
                        hint=undefined_name_hint(node.name, "local"),
                    )
            elif node.kind == "const":
                if not scope.has_const(node.name):
                    _err(
                        StakNameError,
                        f"Undefined constant or module '{node.name}'.",
                        node.span,
                        hint=f"Bind '{node.name}' with ':{node.name}', '=> {node.name}', or '=% {node.name}'.",
                    )
            elif node.kind == "implicit":
                if scope.lookup_local(node.name) is None and node.name not in _BUILTIN_IMPLICITS:
                    _err(
                        StakNameError,
                        f"Undefined implicit variable '{node.name}'.",
                        node.span,
                        hint="Built-in implicits are '_args', '_env', '_cwd', '_i', '_err', and '_self'.",
                    )
            return

        if isinstance(node, WordCall):
            if not scope.has_word(node.name):
                _err(
                    StakNameError,
                    f"Undefined word '{node.name}'.",
                    node.span,
                    hint=undefined_name_hint(node.name, "word"),
                )
            return

        if isinstance(node, (QuoteRef, InvokeRef)):
            if node.kind == "word":
                if not scope.has_word(node.name):
                    _err(
                        StakNameError,
                        f"Undefined word '{node.name}'.",
                        node.span,
                        hint=undefined_name_hint(node.name, "word"),
                    )
            elif node.kind == "local":
                if scope.lookup_local(node.name) is None:
                    _err(
                        StakNameError,
                        f"Undefined local '{node.name}'.",
                        node.span,
                        hint=undefined_name_hint(node.name, "local"),
                    )
            elif node.kind == "implicit":
                if scope.lookup_local(node.name) is None and node.name not in _BUILTIN_IMPLICITS:
                    _err(
                        StakNameError,
                        f"Undefined implicit variable '{node.name}'.",
                        node.span,
                    )
            return

        if isinstance(node, RecordOp):
            if not scope.has_record(node.name):
                _err(
                    StakNameError,
                    f"Undefined record '{node.name}'.",
                    node.span,
                    hint=undefined_name_hint(node.name, "record"),
                )
            return

        if isinstance(node, QualOp):
            if not scope.has_const(node.mod):
                _err(
                    StakNameError,
                    f"Undefined module '{node.mod}' in '{node.mod}.{node.member}'.",
                    node.span,
                    hint=f"Import '{node.mod}' with '\"./path.sk\" => {node.mod}'.",
                )
            return

        if isinstance(node, Op):
            if node.symbol == "^!" and not scope.in_word and not scope.in_quot:
                _err(
                    StakRuntimeError,
                    "Early return '^!' cannot be executed outside a named word.",
                    node.span,
                    hint="Use '^!' only inside a word defined with '[ ... ] =: WordName'.",
                )
            return

    top_scope = _CheckScope(parent=None, is_module_top=True, in_word=False, in_quot=False)
    _check_seq(program.items, top_scope)
    return errors


def check_source(source: str, *, file: str = "<stdin>") -> list[StakError]:
    """Lex, parse, and statically validate Stak source text without executing it."""
    program = parse(source, file=file)
    return check_program(program, source=source)


# ---------------------------------------------------------------------------
# Public Compilation & Execution Entry Points
# ---------------------------------------------------------------------------


def compile_program(
    program: Program,
    *,
    source: str | None = None,
    standalone: bool = False,
    check_contracts: bool = True,
    repl_locals: dict[str, tuple[list[Any], bool]] | None = None,
) -> CompiledModule:
    """Compile a parsed `Program` AST into a `CompiledModule`."""
    return CodeGenerator().generate(
        program,
        source=source,
        standalone=standalone,
        check_contracts=check_contracts,
        repl_locals=repl_locals,
    )


def compile_source(
    source: str,
    *,
    file: str = "<stdin>",
    standalone: bool = False,
    check_contracts: bool = True,
    repl_locals: dict[str, tuple[list[Any], bool]] | None = None,
) -> CompiledModule:
    """Lex, parse, and compile Stak source text into Python 3 code."""
    program = parse(source, file=file)
    return compile_program(
        program,
        source=source,
        standalone=standalone,
        check_contracts=check_contracts,
        repl_locals=repl_locals,
    )


def exec_compiled(
    compiled: CompiledModule,
    ctx: StakContext | None = None,
    *,
    mod_words: dict[str, StakQuotation] | None = None,
    mod_consts: dict[str, Any] | None = None,
    mod_records: dict[str, Any] | None = None,
    mod_locals: dict[str, tuple[list[Any], bool]] | None = None,
) -> tuple[StakContext, StakModuleExports]:
    """Execute a `CompiledModule` in-process and return `(ctx, exports)`."""
    if ctx is None:
        ctx = StakContext()
    ctx.register_source(compiled.file, compiled.source)
    namespace: dict[str, Any] = {}
    code_obj = compile(compiled.python_source, f"<stak:{compiled.file}>", "exec")
    exec(code_obj, namespace)
    module_fn = namespace["_stak_module"]
    tracked_entry: str | None = None
    if compiled.file and not compiled.file.startswith("<") and os.path.isfile(compiled.file):
        canon = os.path.realpath(compiled.file)
        if canon not in ctx.loader.loading:
            ctx.loader.loading.append(canon)
            tracked_entry = canon
    try:
        exports = run_module_fn(
            module_fn,
            ctx,
            mod_words=mod_words,
            mod_consts=mod_consts,
            mod_records=mod_records,
            mod_locals=mod_locals,
        )
    finally:
        if tracked_entry is not None and tracked_entry in ctx.loader.loading:
            ctx.loader.loading.remove(tracked_entry)
    return ctx, exports


def run_source(
    source: str,
    *,
    file: str = "<stdin>",
    ctx: StakContext | None = None,
    mod_words: dict[str, StakQuotation] | None = None,
    mod_consts: dict[str, Any] | None = None,
    mod_records: dict[str, Any] | None = None,
    mod_locals: dict[str, tuple[list[Any], bool]] | None = None,
) -> tuple[StakContext, StakModuleExports]:
    """Lex, parse, transpile, and execute Stak source text in-process."""
    compiled = compile_source(source, file=file, repl_locals=mod_locals)
    return exec_compiled(
        compiled,
        ctx,
        mod_words=mod_words,
        mod_consts=mod_consts,
        mod_records=mod_records,
        mod_locals=mod_locals,
    )


__all__ = [
    "CodeGenerator",
    "CompiledModule",
    "check_program",
    "check_source",
    "compile_program",
    "compile_source",
    "exec_compiled",
    "run_source",
]
