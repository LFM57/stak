"""Local Stak module loader: path resolution, caching, and cycle detection (`=>`)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Sequence

from .errors import CallFrame, Span, StakImportError
from .runtime import StakContext, StakModuleExports


def _is_virtual_file(path: str) -> bool:
    """True for synthetic source names such as `<stdin>`, `<repl>`, or `<unknown>`."""
    return not path or path.startswith("<")


def _is_explicit_relative(import_path: str) -> bool:
    """True if `import_path` starts with `./` or `../` (or is `.`/`..`)."""
    return (
        import_path in (".", "..")
        or import_path.startswith("./")
        or import_path.startswith("../")
        or import_path.startswith(".\\")
        or import_path.startswith("..\\")
    )


def _try_candidate_file(candidate: str) -> str | None:
    """Return canonical realpath if `candidate` (or `candidate + '.sk'`) is an existing file."""
    if os.path.isfile(candidate):
        return os.path.realpath(candidate)
    if not candidate.endswith(".sk"):
        with_ext = candidate + ".sk"
        if os.path.isfile(with_ext):
            return os.path.realpath(with_ext)
    return None


class ModuleLoader:
    """Resolves, caches, and executes local `.sk` modules imported via `=>`."""

    def __init__(
        self,
        *,
        search_paths: Sequence[str | os.PathLike[str]] | None = None,
    ) -> None:
        self.cache: dict[str, StakModuleExports] = {}
        self.loading: list[str] = []
        self._explicit_search_paths: tuple[str, ...] | None = (
            tuple(os.fspath(p) for p in search_paths) if search_paths is not None else None
        )

    def get_search_paths(self) -> tuple[str, ...]:
        """Return configured `STAK_PATH` search directories."""
        if self._explicit_search_paths is not None:
            return self._explicit_search_paths
        raw = os.environ.get("STAK_PATH", "")
        if not raw:
            return ()
        return tuple(part for part in raw.split(os.pathsep) if part)

    def resolve_path(self, import_path: str, importer_file: str) -> str | None:
        """Resolve an import path to a canonical `.sk` file path, or `None` if not found."""
        if not import_path:
            return None

        if os.path.isabs(import_path):
            return _try_candidate_file(import_path)

        base_dir = (
            os.getcwd()
            if _is_virtual_file(importer_file)
            else os.path.dirname(os.path.abspath(importer_file))
        )

        if _is_explicit_relative(import_path):
            return _try_candidate_file(os.path.join(base_dir, import_path))

        # Bare relative path: check importing file's directory first, then STAK_PATH directories.
        found = _try_candidate_file(os.path.join(base_dir, import_path))
        if found is not None:
            return found

        for search_dir in self.get_search_paths():
            found = _try_candidate_file(os.path.join(search_dir, import_path))
            if found is not None:
                return found

        return None

    def load(
        self,
        ctx: StakContext,
        import_path: str,
        importer_file: str,
        loc: Span,
    ) -> StakModuleExports:
        """Load (or return cached) exports for `import_path`."""
        from .codegen import compile_source, exec_compiled

        resolved = self.resolve_path(import_path, importer_file)
        if resolved is None:
            searched: list[str] = []
            if not os.path.isabs(import_path):
                base_dir = (
                    os.getcwd()
                    if _is_virtual_file(importer_file)
                    else os.path.dirname(os.path.abspath(importer_file))
                )
                searched.append(base_dir)
                if not _is_explicit_relative(import_path):
                    searched.extend(self.get_search_paths())
            hint = (
                f"Searched in: {', '.join(searched)}."
                if searched
                else "Verify the absolute file path exists."
            )
            raise ctx.make_error(
                StakImportError,
                f"Stak module {import_path!r} not found (imported from {importer_file!r}).",
                loc,
                hint=hint,
            )

        if resolved in self.cache:
            return self.cache[resolved]

        if resolved in self.loading:
            cycle_start = self.loading.index(resolved)
            chain = " -> ".join([*self.loading[cycle_start:], resolved])
            raise ctx.make_error(
                StakImportError,
                f"Circular Stak module import detected: {chain}.",
                loc,
                hint="Break the dependency cycle by extracting shared definitions into a third module.",
            )

        try:
            source_text = Path(resolved).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise ctx.make_error(
                StakImportError,
                f"Failed to read Stak module {resolved!r}: {exc}",
                loc,
            ) from None

        compiled = compile_source(source_text, file=resolved)

        self.loading.append(resolved)
        ctx.call_stack.append(
            CallFrame(
                name=f"<import {os.path.basename(resolved)}>",
                file=loc.file,
                line=loc.line,
                col=loc.col,
            )
        )

        # Isolate top-level module execution from caller's operand stack, word_depth, _self, and implicits.
        saved_word_depth = ctx.word_depth
        saved_self_stack = ctx.self_stack
        saved_implicit_stack = ctx.implicit_stack
        ctx.word_depth = 0
        ctx.self_stack = []
        ctx.implicit_stack = []

        exports_box: list[StakModuleExports] = []
        try:
            def _run_in_substack(sub_ctx: StakContext) -> None:
                _, raw_exports = exec_compiled(compiled, sub_ctx)
                exports_box.append(
                    StakModuleExports(
                        words=raw_exports.words,
                        consts=raw_exports.consts,
                        records=raw_exports.records,
                        name=resolved,
                    )
                )

            ctx.eval_substack(_run_in_substack)
        finally:
            ctx.word_depth = saved_word_depth
            ctx.self_stack = saved_self_stack
            ctx.implicit_stack = saved_implicit_stack
            ctx.call_stack.pop()
            self.loading.pop()

        exports = exports_box[0]
        self.cache[resolved] = exports
        return exports


def run_file(
    path: str | os.PathLike[str],
    *,
    ctx: StakContext | None = None,
    args: list[str] | None = None,
    check_contracts: bool = True,
) -> tuple[StakContext, StakModuleExports]:
    """Read, compile, and execute a `.sk` file on disk."""
    from .codegen import compile_source, exec_compiled

    file_path = os.path.realpath(os.fspath(path))
    if ctx is None:
        ctx = StakContext(args=args, check_contracts=check_contracts)
    elif args is not None:
        ctx.args = list(args)

    try:
        source_text = Path(file_path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise StakImportError(
            f"Failed to read Stak file {file_path!r}: {exc}",
            file=file_path,
        ) from None

    compiled = compile_source(source_text, file=file_path)
    return exec_compiled(compiled, ctx)


__all__ = ["ModuleLoader", "run_file"]
