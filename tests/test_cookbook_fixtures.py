"""End-to-end integration tests for all cookbook fixtures from `docs/05-examples-and-cookbook.md`."""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from stak.cli import main as cli_main

ROOT = Path(__file__).resolve().parent.parent
FIXTURES_DIR = ROOT / "tests" / "fixtures"
COOKBOOK_DOC = ROOT / "docs" / "05-examples-and-cookbook.md"
SRC_DIR = str(ROOT / "src")

EXPECTED_FIXTURES = [
    "fizzbuzz.sk",
    "pipeline.sk",
    "geometry.sk",
    "calc.sk",
    "logs.sk",
    "text.sk",
    "scan.sk",
    "py_bridge.sk",
]


def _extract_cookbook_blocks() -> list[str]:
    text = COOKBOOK_DOC.read_text(encoding="utf-8")
    return re.findall(r"```stak\n(.*?)```", text, flags=re.DOTALL)


def _run_cli(argv: list[str], *, stdin_text: str = "") -> tuple[int, str, str]:
    inp = io.StringIO(stdin_text)
    out = io.StringIO()
    err = io.StringIO()
    code = cli_main(argv, stdin=inp, stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


def _subproc_env() -> dict[str, str]:
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC_DIR}{os.pathsep}{existing}" if existing else SRC_DIR
    return env


class TestCookbookFixtureSyncAndCheck:
    def test_fixtures_match_cookbook_doc_verbatim(self) -> None:
        blocks = _extract_cookbook_blocks()
        assert len(blocks) == len(EXPECTED_FIXTURES)
        for filename, doc_block in zip(EXPECTED_FIXTURES, blocks):
            fixture_path = FIXTURES_DIR / filename
            assert fixture_path.is_file(), f"Missing fixture: {fixture_path}"
            assert fixture_path.read_text(encoding="utf-8") == doc_block

    @pytest.mark.parametrize("filename", EXPECTED_FIXTURES)
    def test_stak_check_passes_on_every_fixture(self, filename: str) -> None:
        code, out, err = _run_cli(["check", str(FIXTURES_DIR / filename)])
        assert code == 0, err
        assert err == ""
        assert "OK:" in out


class TestCookbookEndToEndExecution:
    def test_1_fizzbuzz_run_and_build(self, tmp_path: Path) -> None:
        expected = []
        for n in range(1, 31):
            if n % 15 == 0:
                expected.append("FizzBuzz")
            elif n % 3 == 0:
                expected.append("Fizz")
            elif n % 5 == 0:
                expected.append("Buzz")
            else:
                expected.append(str(n))

        sk = FIXTURES_DIR / "fizzbuzz.sk"
        code, out, err = _run_cli(["run", str(sk)])
        assert code == 0
        assert err == ""
        assert out.splitlines() == expected

        built = tmp_path / "fizzbuzz.py"
        assert _run_cli(["build", str(sk), "-o", str(built)])[0] == 0
        proc = subprocess.run(
            [sys.executable, str(built)],
            capture_output=True,
            text=True,
            env=_subproc_env(),
        )
        assert proc.returncode == 0
        assert proc.stdout.splitlines() == expected

    def test_2_pipeline_run_and_build(self, tmp_path: Path) -> None:
        sk = FIXTURES_DIR / "pipeline.sk"
        expected = [
            "Adults: Grace (42), Ada (36), Alan (29)",
            f"Average age: {(42 + 36 + 29) / 3}",
        ]

        code, out, err = _run_cli(["run", str(sk)])
        assert code == 0
        assert err == ""
        assert out.splitlines() == expected

        built = tmp_path / "pipeline.py"
        assert _run_cli(["build", str(sk), "-o", str(built)])[0] == 0
        proc = subprocess.run(
            [sys.executable, str(built)],
            capture_output=True,
            text=True,
            env=_subproc_env(),
        )
        assert proc.returncode == 0
        assert proc.stdout.splitlines() == expected

    def test_3_geometry_run_and_build(self, tmp_path: Path) -> None:
        sk = FIXTURES_DIR / "geometry.sk"
        expected = [
            "p = ^Vec{x=3, y=4}, |p| = 5.0",
            "1",
            "2",
            "3",
        ]

        code, out, err = _run_cli(["run", str(sk)])
        assert code == 0
        assert err == ""
        assert out.splitlines() == expected

        built = tmp_path / "geometry.py"
        assert _run_cli(["build", str(sk), "-o", str(built)])[0] == 0
        proc = subprocess.run(
            [sys.executable, str(built)],
            capture_output=True,
            text=True,
            env=_subproc_env(),
        )
        assert proc.returncode == 0
        assert proc.stdout.splitlines() == expected

    def test_4_calc_interactive_session(self) -> None:
        sk = FIXTURES_DIR / "calc.sk"
        session_input = "10 5 +\n2 *\n0 /\n10 4 -\n1 2 ?\nq\n"
        code, out, err = _run_cli(["run", str(sk)], stdin_text=session_input)
        assert code == 0
        assert "RPN Calculator (type 'q' to quit)" in out
        assert "=> [15.0]" in out
        assert "=> [30.0]" in out
        assert "=> [6.0]" in out
        err_lines = err.splitlines()
        assert len(err_lines) == 2
        assert "Error:" in err_lines[0] and "zero" in err_lines[0].lower()
        assert "Error: Unknown operator: ?" in err_lines[1]

    def test_5_logs_run_build_and_error_branches(self, tmp_path: Path) -> None:
        sk = FIXTURES_DIR / "logs.sk"

        # Missing argument -> usage message + exit 1
        c_no_arg, _, e_no_arg = _run_cli(["run", str(sk)])
        assert c_no_arg == 1
        assert "Usage: stak run logs.sk <logfile.json>" in e_no_arg

        # Missing file -> file not found + exit 1
        missing = tmp_path / "nope.json"
        c_missing, _, e_missing = _run_cli(["run", str(sk), str(missing)])
        assert c_missing == 1
        assert f"File not found: {missing}" in e_missing

        # Valid JSON log file
        log_file = tmp_path / "app.json"
        entries = [
            {"level": "INFO", "ms": 12, "msg": "started"},
            {"level": "ERROR", "ms": 150, "msg": "db timeout"},
            {"level": "WARN", "ms": 40, "msg": "slow cache"},
            {"level": "ERROR", "ms": 420, "msg": "upstream 502"},
            {"level": "ERROR", "ms": 85, "msg": "auth retry"},
            {"level": "ERROR", "ms": 275, "msg": "disk full"},
        ]
        log_file.write_text(json.dumps(entries), encoding="utf-8")

        code, out, err = _run_cli(["run", str(sk), str(log_file)])
        assert code == 0
        assert err == ""
        assert "Loaded 6 log entries." in out
        assert '"ERROR": 4' in out
        assert "[1] 420ms — upstream 502" in out
        assert "[2] 275ms — disk full" in out
        assert "[3] 150ms — db timeout" in out
        assert "auth retry" not in out

        # Built standalone script also works with CLI arg
        built = tmp_path / "logs.py"
        assert _run_cli(["build", str(sk), "-o", str(built)])[0] == 0
        proc = subprocess.run(
            [sys.executable, str(built), str(log_file)],
            capture_output=True,
            text=True,
            env=_subproc_env(),
        )
        assert proc.returncode == 0
        assert proc.stdout == out

    def test_6_modules_text_and_scan_run_and_build(self, tmp_path: Path) -> None:
        target_dir = tmp_path / "project"
        target_dir.mkdir()
        (target_dir / "alpha.sk").write_text(
            ";; TODO: add caching\n1 2 +\n;; TODO: add metrics\n",
            encoding="utf-8",
        )
        (target_dir / "clean.sk").write_text("42 <<\n", encoding="utf-8")
        (target_dir / "notes.txt").write_text("TODO: ignored non-.sk file\n", encoding="utf-8")

        sk = FIXTURES_DIR / "scan.sk"
        code, out, err = _run_cli(["run", str(sk), str(target_dir)])
        assert code == 0
        assert err == ""
        assert out.splitlines() == [
            "=== alpha.sk (2) ===",
            "  1: ;; TODO: add caching",
            "  3: ;; TODO: add metrics",
        ]

        # Standalone build of scan.sk still resolves `"./text.sk" => TEXT` via `__STAK_FILE__`!
        built = tmp_path / "scan.py"
        assert _run_cli(["build", str(sk), "-o", str(built)])[0] == 0
        proc = subprocess.run(
            [sys.executable, str(built), str(target_dir)],
            capture_output=True,
            text=True,
            env=_subproc_env(),
        )
        assert proc.returncode == 0
        assert proc.stdout == out

    def test_7_py_bridge_run_and_build(self, tmp_path: Path) -> None:
        sk = FIXTURES_DIR / "py_bridge.sk"
        code, out, err = _run_cli(["run", str(sk)])
        assert code == 0
        assert err == ""
        lines = out.splitlines()
        assert len(lines) == 3
        assert lines[0].startswith("Timestamp: ") and "T" in lines[0]
        assert lines[1] == "[('the', 3), ('fox', 2), ('quick', 1)]"
        assert lines[2] == "HELLO STAK 123 WORLD"

        built = tmp_path / "py_bridge.py"
        assert _run_cli(["build", str(sk), "-o", str(built)])[0] == 0
        proc = subprocess.run(
            [sys.executable, str(built)],
            capture_output=True,
            text=True,
            env=_subproc_env(),
        )
        assert proc.returncode == 0
        b_lines = proc.stdout.splitlines()
        assert len(b_lines) == 3
        assert b_lines[0].startswith("Timestamp: ")
        assert b_lines[1] == "[('the', 3), ('fox', 2), ('quick', 1)]"
        assert b_lines[2] == "HELLO STAK 123 WORLD"
