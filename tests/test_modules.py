"""Tests for Stak v1.0 local module loader (`=>`) and qualified member access (Milestone 5)."""

from __future__ import annotations

import io
import os
import re
from pathlib import Path

import pytest

from stak.codegen import compile_source, run_source
from stak.errors import (
    StackContractError,
    StakImportError,
    StakNameError,
    StakRuntimeError,
    StakTypeError,
)
from stak.loader import ModuleLoader, run_file
from stak.runtime import StakContext


def _extract_cookbook_blocks() -> list[str]:
    doc_path = Path(__file__).resolve().parent.parent / "docs" / "05-examples-and-cookbook.md"
    text = doc_path.read_text(encoding="utf-8")
    return re.findall(r"```stak\n(.*?)```", text, flags=re.DOTALL)


def _run_disk(
    path: Path,
    *,
    args: list[str] | None = None,
    loader: ModuleLoader | None = None,
) -> tuple[list[object], str, str]:
    out = io.StringIO()
    err = io.StringIO()
    ctx = StakContext(args=args, stdout=out, stderr=err, loader=loader)
    run_file(path, ctx=ctx)
    return ctx.stack, out.getvalue(), err.getvalue()


class TestModuleExportsAndResolution:
    def test_relative_import_words_consts_refs_and_records(self, tmp_path: Path) -> None:
        lib = tmp_path / "geom.sk"
        lib.write_text(
            """
            ;; Private top-level local captured by exported word
            10 :offset
            3.14159 :PI
            { "x" "y" } ^= Vec

            [ :v v .x v .y + offset + ] ( v:Vec -- n:num ) =: Score
            [ 2 * ] ( n:int -- doubled:int ) =: Double
            """,
            encoding="utf-8",
        )
        main = tmp_path / "main.sk"
        main.write_text(
            """
            "./geom.sk" => GEOM
            GEOM.PI
            3 4 GEOM.^Vec :v
            v GEOM.?Vec
            42 GEOM.?Vec
            v GEOM.Score
            { 1 2 3 } GEOM.&Double ~:
            """,
            encoding="utf-8",
        )
        stack, _, _ = _run_disk(main)
        assert stack == [3.14159, True, False, 17, [2, 4, 6]]

    def test_parent_relative_and_extensionless_and_absolute_imports(self, tmp_path: Path) -> None:
        shared = tmp_path / "shared"
        shared.mkdir()
        (shared / "math.sk").write_text("[ 1 + ] =: Inc\n99 :VAL\n", encoding="utf-8")

        app = tmp_path / "app"
        app.mkdir()
        abs_path = str(shared / "math.sk").replace("\\", "\\\\")
        main = app / "main.sk"
        main.write_text(
            f"""
            "../shared/math" => M1
            "{abs_path}" => M2
            10 M1.Inc
            M2.VAL
            """,
            encoding="utf-8",
        )
        assert _run_disk(main)[0] == [11, 99]

    def test_stak_path_resolution_and_explicit_relative_isolation(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        pkg_dir = tmp_path / "packages"
        pkg_dir.mkdir()
        (pkg_dir / "util.sk").write_text('"from-stak-path" :TAG\n', encoding="utf-8")

        work_dir = tmp_path / "work"
        work_dir.mkdir()
        main = work_dir / "main.sk"
        main.write_text('"util.sk" => U\nU.TAG\n', encoding="utf-8")

        # Via STAK_PATH environment variable
        monkeypatch.setenv("STAK_PATH", str(pkg_dir))
        assert _run_disk(main)[0] == ["from-stak-path"]

        # Via explicit ModuleLoader(search_paths=...)
        monkeypatch.delenv("STAK_PATH", raising=False)
        loader = ModuleLoader(search_paths=[pkg_dir])
        assert _run_disk(main, loader=loader)[0] == ["from-stak-path"]

        # Explicit './util.sk' must NOT search STAK_PATH
        monkeypatch.setenv("STAK_PATH", str(pkg_dir))
        bad_rel = work_dir / "bad_rel.sk"
        bad_rel.write_text('"./util.sk" => U\n', encoding="utf-8")
        with pytest.raises(StakImportError, match="not found"):
            _run_disk(bad_rel)

    def test_module_cached_once_and_preserves_nominal_record_identity(self, tmp_path: Path) -> None:
        counter_mod = tmp_path / "state.sk"
        counter_mod.write_text(
            """
            "LOADED" <<
            0 ::calls
            { "v" } ^= Box
            [ calls 1 + .. :=calls ] =: Tick
            """,
            encoding="utf-8",
        )
        helper = tmp_path / "helper.sk"
        helper.write_text(
            """
            "./state.sk" => S
            [ S.^Box ] =: Wrap
            """,
            encoding="utf-8",
        )
        main = tmp_path / "main.sk"
        main.write_text(
            """
            "./state.sk" => S1
            "./helper.sk" => H
            "././state" => S2
            42 H.Wrap :b
            b S1.?Box
            b S2.?Box
            S1.Tick S2.Tick
            """,
            encoding="utf-8",
        )
        stack, stdout, _ = _run_disk(main)
        assert stdout == "LOADED\n"
        assert stack == [True, True, 1, 2]

    def test_module_import_isolates_caller_stack_and_word_depth(self, tmp_path: Path) -> None:
        noisy = tmp_path / "noisy.sk"
        noisy.write_text("1 2 3\n7 :ANSWER\n", encoding="utf-8")

        bad_ret = tmp_path / "bad_ret.sk"
        bad_ret.write_text("42 ^!\n", encoding="utf-8")

        main = tmp_path / "main.sk"
        main.write_text(
            """
            100 200
            "./noisy.sk" => N
            N.ANSWER
            """,
            encoding="utf-8",
        )
        assert _run_disk(main)[0] == [100, 200, 7]

        # Importing a module that executes top-level `^!` from INSIDE a word must still error!
        main_ret = tmp_path / "main_ret.sk"
        main_ret.write_text(
            """
            [ "./bad_ret.sk" => B ] =: TryLoad
            TryLoad
            """,
            encoding="utf-8",
        )
        with pytest.raises(StakRuntimeError, match="outside a named word"):
            _run_disk(main_ret)

    def test_local_scope_import_inside_word(self, tmp_path: Path) -> None:
        (tmp_path / "inc.sk").write_text("[ 10 + ] =: Add10\n", encoding="utf-8")
        main = tmp_path / "main.sk"
        main.write_text(
            """
            [
              "./inc.sk" => INC
              INC.Add10
            ] =: Run
            5 Run
            """,
            encoding="utf-8",
        )
        assert _run_disk(main)[0] == [15]


class TestModuleCyclesAndErrors:
    def test_direct_and_indirect_circular_imports(self, tmp_path: Path) -> None:
        self_mod = tmp_path / "self.sk"
        self_mod.write_text('"./self.sk" => SELF\n', encoding="utf-8")
        with pytest.raises(StakImportError, match="Circular Stak module import"):
            _run_disk(self_mod)

        a = tmp_path / "a.sk"
        b = tmp_path / "b.sk"
        a.write_text('"./b.sk" => B\n', encoding="utf-8")
        b.write_text('"./a.sk" => A\n', encoding="utf-8")
        with pytest.raises(StakImportError, match="Circular Stak module import"):
            _run_disk(a)

        # Also caught via run_source when given the real file path
        with pytest.raises(StakImportError, match="Circular Stak module import"):
            run_source(a.read_text(encoding="utf-8"), file=str(a))

    def test_missing_module_and_catchable_with_try_catch(self, tmp_path: Path) -> None:
        main = tmp_path / "main.sk"
        main.write_text(
            '[ "./nope.sk" => NOPE ] [ _err .kind ] !?',
            encoding="utf-8",
        )
        assert _run_disk(main)[0] == ["StakImportError"]

    def test_missing_export_and_wrong_access_style_errors(self, tmp_path: Path) -> None:
        mod = tmp_path / "m.sk"
        mod.write_text("1 :X\n[ 1 ] =: One\n", encoding="utf-8")

        def run_main(code: str) -> list[object]:
            p = tmp_path / "main.sk"
            p.write_text(code, encoding="utf-8")
            return _run_disk(p)[0]

        with pytest.raises(StakNameError, match="no exported word 'Missing'"):
            run_main('"./m.sk" => M\nM.Missing\n')
        with pytest.raises(StakNameError, match="no exported constant 'NOPE'"):
            run_main('"./m.sk" => M\nM.NOPE\n')
        with pytest.raises(StakNameError, match="no exported word 'Missing'"):
            run_main('"./m.sk" => M\nM.&Missing\n')
        with pytest.raises(StakNameError, match="no exported record 'Vec'"):
            run_main('"./m.sk" => M\nM.^Vec\n')
        with pytest.raises(StakNameError, match="no exported record 'Vec'"):
            run_main('"./m.sk" => M\n1 M.?Vec\n')

        # Helpful error when using Python-style spaced `.attr` or `.fn>` on a Stak module
        with pytest.raises(StakTypeError, match="without whitespace"):
            run_main('"./m.sk" => M\nM .X\n')
        with pytest.raises(StakTypeError, match="without space or '>'"):
            run_main('"./m.sk" => M\nM .One>\n')

        # Helpful error when using Stak-style `MOD.Word` on a Python module
        with pytest.raises(StakTypeError, match="Python module imported with '=%'"):
            run_main('"math" =% MATH\nMATH.Sqrt\n')

    def test_cross_module_error_diagnostic_includes_both_files(self, tmp_path: Path) -> None:
        lib = tmp_path / "lib.sk"
        lib.write_text('[ :x x 1 + ] ( x:int -- y:int ) =: IncInt\n', encoding="utf-8")
        main = tmp_path / "main.sk"
        main.write_text('"./lib.sk" => LIB\n"oops" LIB.IncInt\n', encoding="utf-8")

        with pytest.raises(StackContractError) as exc_info:
            _run_disk(main)
        diag = str(exc_info.value)
        assert str(main) in diag
        assert "IncInt" in diag

    def test_standalone_compiled_module_imports_stak_file(self, tmp_path: Path) -> None:
        (tmp_path / "helper.sk").write_text("[ 3 * ] =: Triple\n", encoding="utf-8")
        main_src = '"./helper.sk" => H\n7 H.Triple\n'
        main_path = tmp_path / "main.sk"
        main_path.write_text(main_src, encoding="utf-8")

        compiled = compile_source(main_src, file=str(main_path), standalone=True)
        ns: dict[str, object] = {}
        exec(compile(compiled.python_source, "main.py", "exec"), ns)
        ctx = StakContext()
        ns["_stak_module"](ctx)
        assert ctx.stack == [21]


class TestCookbookMultiFileScanner:
    def test_cookbook_6_text_and_scan_modules(self, tmp_path: Path) -> None:
        blocks = _extract_cookbook_blocks()
        text_src = blocks[5]
        scan_src = blocks[6]

        (tmp_path / "text.sk").write_text(text_src, encoding="utf-8")
        scan_file = tmp_path / "scan.sk"
        scan_file.write_text(scan_src, encoding="utf-8")

        target_dir = tmp_path / "project"
        target_dir.mkdir()
        (target_dir / "alpha.sk").write_text(
            ";; TODO: add tests\n1 2 +\n;; TODO: refactor loop\n",
            encoding="utf-8",
        )
        (target_dir / "clean.sk").write_text("1 2 +\n", encoding="utf-8")
        (target_dir / "notes.txt").write_text("TODO: ignored non-sk file\n", encoding="utf-8")

        stack, stdout, stderr = _run_disk(scan_file, args=[str(target_dir)])
        assert stack == []
        assert stderr == ""
        assert stdout.splitlines() == [
            "=== alpha.sk (2) ===",
            "  1: ;; TODO: add tests",
            "  3: ;; TODO: refactor loop",
        ]
