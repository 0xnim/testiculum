"""
Unit tests for language_detector and test_runner output parsing.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from language_detector import detect_language, LanguageInfo


# ── Language Detection Tests ────────────────────────────────────────────────

class TestLanguageDetector:
    """Verify language detection against sample projects."""

    def test_detect_python_pytest(self, python_sample):
        info = detect_language(python_sample)
        assert info.language == "python"
        assert info.framework == "pytest"
        assert info.adapter_name == "python-pytest"
        assert "pytest" in info.command

    def test_detect_javascript_jest(self, js_sample):
        info = detect_language(js_sample)
        assert info.language == "javascript"
        assert info.framework == "jest"
        assert info.adapter_name == "node-jest"

    def test_detect_java_maven(self, java_sample):
        info = detect_language(java_sample)
        assert info.language == "java"
        assert info.framework == "maven-junit"
        assert "maven-junit" in info.adapter_name

    def test_detect_empty_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            info = detect_language(tmp)
        assert info.language == "unknown"
        assert info.framework == "unknown"

    def test_detect_python_with_pyproject(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text(
                "[project]\nname = 'test'\n[tool.pytest.ini_options]\n"
            )
            info = detect_language(root)
            assert info.language == "python"
            assert info.framework == "pytest"

    def test_detect_go_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "go.mod").write_text("module test\n")
            info = detect_language(root)
            assert info.language == "go"
            assert "go test" in info.command

    def test_detect_rust_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Cargo.toml").write_text("[package]\nname = 'test'\n")
            info = detect_language(root)
            assert info.language == "rust"
            assert "cargo test" in info.command

    def test_detect_gradle_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "build.gradle").write_text("dependencies {\n}\n")
            info = detect_language(root)
            assert info.language == "java"
            assert info.framework == "gradle-junit"

    def test_detect_fallback_python(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.py").write_text("print('hello')\n")
            info = detect_language(root)
            # Should fall back to python/pytest
            assert info.language == "python"


# ── Output Parsing Tests ────────────────────────────────────────────────────

class TestOutputParser:
    """Verify test output parsing logic."""

    @pytest.fixture
    def parser(self):
        from test_runner import TestRunner
        runner = TestRunner()
        # We only need _parse_test_output, not the Docker parts
        return runner

    def test_parse_pytest_pass_fail(self, parser):
        stdout = """
============================= test session starts =============================
collected 8 items

tests/test_math.py ....F..s                                          [100%]

=========================== short test summary info ============================
FAILED tests/test_math.py::test_failing - AssertionError: assert 1 == 2
=============== 1 failed, 6 passed, 1 skipped in 0.15s ========================
"""
        result = parser._parse_test_output(stdout, "", 1, 150, False)
        assert result.passed == 6
        assert result.failed == 1
        assert result.skipped == 1
        assert result.total == 8
        assert result.exit_code == 1
        assert result.duration_ms == 150

    def test_parse_pytest_all_pass(self, parser):
        stdout = """
collected 3 items

tests/test_math.py ...                                                [100%]

====================== 3 passed in 0.05s ======================================
"""
        result = parser._parse_test_output(stdout, "", 0, 50, False)
        assert result.passed == 3
        assert result.failed == 0
        assert result.total == 3
        assert result.exit_code == 0

    def test_parse_jest_output(self, parser):
        stdout = """PASS __tests__/math.test.js
  ✓ adds 1 + 2 to equal 3 (2 ms)
  ✓ subtracts 5 - 3 = 2 (1 ms)
  ✕ failing test (1 ms)

Tests: 1 failed, 5 passed, 6 total
"""
        result = parser._parse_test_output(stdout, "", 1, 120, False)
        assert result.passed == 5
        assert result.failed == 1
        assert result.skipped == 0
        assert result.total == 6

    def test_parse_maven_output(self, parser):
        stdout = """
[INFO] --- surefire:3.2.3:test (default-test) @ sample-tests ---
[INFO] Tests run: 5, Failures: 1, Errors: 0, Skipped: 0, Time elapsed: 0.234 s
"""
        result = parser._parse_test_output(stdout, "", 1, 234, False)
        assert result.passed == 4
        assert result.failed == 1
        assert result.errors == 0
        assert result.skipped == 0
        assert result.total == 5

    def test_parse_json_report_markers(self, parser):
        stdout = """Some normal output
===TESTICULUM_JSON_REPORT_START===
{"passed": 10, "failed": 2, "skipped": 1, "errors": 0, "total": 13, "exit_code": 1}
===TESTICULUM_JSON_REPORT_END===
Trailing output
"""
        result = parser._parse_test_output(stdout, "", 1, 500, False)
        assert result.passed == 10
        assert result.failed == 2
        assert result.total == 13
        assert result.exit_code == 1

    def test_parse_timed_out(self, parser):
        """Verify timeout flag is passed through."""
        result = parser._parse_test_output("", "", -1, 300000, True)
        assert result.timed_out is True
        assert result.duration_ms == 300000

    def test_parse_no_match_fallback(self, parser):
        """Verify fallback when no pattern matches."""
        stdout = "some random output that doesn't match any test pattern"
        result = parser._parse_test_output(stdout, "stderr stuff", 0, 100, False)
        assert result.exit_code == 0
        assert result.stdout_log == stdout
        assert result.stderr_log == "stderr stuff"
        assert result.timed_out is False


# ── TestResult Model Tests ──────────────────────────────────────────────────

class TestTestResultModel:
    """Verify TestResult dataclass behavior."""

    def test_success_property(self):
        from test_runner import TestResult
        r = TestResult(exit_code=0, failed=0)
        assert r.success is True

    def test_success_with_failures(self):
        from test_runner import TestResult
        r = TestResult(exit_code=1, failed=1)
        assert r.success is False

    def test_success_with_errors(self):
        from test_runner import TestResult
        r = TestResult(exit_code=1, errors=1)
        assert r.success is False

    def test_to_dict(self):
        from test_runner import TestResult
        r = TestResult(passed=5, failed=1, total=6, exit_code=1, duration_ms=200)
        d = r.to_dict()
        assert d["passed"] == 5
        assert d["failed"] == 1
        assert d["total"] == 6
        assert d["success"] is False
        assert d["duration_ms"] == 200

    def test_to_dict_roundtrip(self):
        from test_runner import TestResult
        r = TestResult(passed=3, failed=0, total=3, exit_code=0, duration_ms=50)
        d = r.to_dict()
        assert d["success"] is True
        assert json.dumps(d)  # ensure serializable
