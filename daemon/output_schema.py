"""
testiculum.results — Standardized test result output schema.

Defines the uniform JSON schema for test runner output across all
supported languages and frameworks. Every parser implementation
produces an ``OutputSchema`` instance, which serializes to JSON
and can be written to ``testiculum-results.json``.

The schema is designed to be:
- Language-agnostic (no framework-specific fields at the top level)
- Individual-test granular (each test name, status, duration, trace)
- Self-describing (timestamps everywhere, durations in ms)
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Optional


# ── Individual Test Result ───────────────────────────────────────────────────


@dataclass
class IndividualTest:
    """Result of a single test case within a suite.

    Fields mirror what every major framework provides: name, status,
    timing, log output, and stack trace on failure. Nullable fields
    are omitted from JSON when None.
    """

    name: str
    """Test name / nodeid / fullName / fully-qualified-name."""

    status: str
    """Outcome: ``"pass"``, ``"fail"``, ``"error"``, or ``"skipped"``."""

    duration_ms: int = 0
    """Wall-clock duration of this individual test in milliseconds."""

    log_output: str = ""
    """Stdout + stderr captured for this test, if available."""

    stack_trace: Optional[str] = None
    """Failure traceback / assertion detail. None if test passed or skipped."""

    suite: Optional[str] = None
    """Test suite, class, or file name (e.g. ``"tests/test_math.py"``)."""

    file: Optional[str] = None
    """Source file path relative to project root."""

    line: Optional[int] = None
    """Source line number of the test definition."""


# ── Standardized Output Schema ───────────────────────────────────────────────


@dataclass
class OutputSchema:
    """Uniform test result schema consumed by the daemon and returned to clients.

    Serialises to JSON via ``to_dict()`` / ``to_json()`` and can be
    reconstructed from JSON via ``from_dict()`` / ``from_json()``.

    Example JSON output::

        {
            "status": "fail",
            "total": 10,
            "passed": 8,
            "failed": 1,
            "errors": 0,
            "skipped": 1,
            "started_at": "2026-05-18T16:00:00.000000+00:00",
            "finished_at": "2026-05-18T16:00:05.234000+00:00",
            "duration_sec": 5.234,
            "tests": [
                {
                    "name": "test_add",
                    "status": "pass",
                    "duration_ms": 12,
                    "log_output": "",
                    "stack_trace": null,
                    "suite": "tests/test_math.py",
                    "file": "tests/test_math.py",
                    "line": 10
                }
            ]
        }
    """

    status: str
    """Overall status: ``"pass"`` (all passing), ``"fail"`` (any failure),
    ``"error"`` (process error, no results), ``"skipped"`` (all skipped)."""

    total: int = 0
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0

    started_at: str = ""
    """ISO-8601 datetime string for test run start (UTC)."""

    finished_at: str = ""
    """ISO-8601 datetime string for test run finish (UTC)."""

    duration_sec: float = 0.0
    """Wall-clock duration in seconds (float for sub-second precision)."""

    tests: list[IndividualTest] = field(default_factory=list)
    """Individual test results. Empty if granular parsing was not possible."""

    # ── computed helpers ────────────────────────────────────────────────────

    @property
    def summary_line(self) -> str:
        """Human-readable one-liner, e.g. ``"8 passed, 1 failed, 1 skipped"``."""
        parts = []
        if self.passed:
            parts.append(f"{self.passed} passed")
        if self.failed:
            parts.append(f"{self.failed} failed")
        if self.errors:
            parts.append(f"{self.errors} errors")
        if self.skipped:
            parts.append(f"{self.skipped} skipped")
        return ", ".join(parts) if parts else "no tests"

    # ── serialisation ───────────────────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        """Convert to a JSON-serialisable dict, omitting None fields on tests."""
        result: dict[str, Any] = {
            "status": self.status,
            "total": self.total,
            "passed": self.passed,
            "failed": self.failed,
            "errors": self.errors,
            "skipped": self.skipped,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_sec": self.duration_sec,
            "tests": [],
        }
        for t in self.tests:
            entry: dict[str, Any] = {
                "name": t.name,
                "status": t.status,
                "duration_ms": t.duration_ms,
                "log_output": t.log_output,
            }
            if t.stack_trace is not None:
                entry["stack_trace"] = t.stack_trace
            if t.suite is not None:
                entry["suite"] = t.suite
            if t.file is not None:
                entry["file"] = t.file
            if t.line is not None:
                entry["line"] = t.line
            result["tests"].append(entry)
        return result

    def to_json(self, indent: int = 2) -> str:
        """Serialize to pretty-printed JSON string."""
        return json.dumps(self.to_dict(), indent=indent)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> OutputSchema:
        """Reconstruct from a dict (e.g. loaded from JSON file)."""
        tests = []
        for t in data.get("tests", []):
            tests.append(IndividualTest(
                name=t["name"],
                status=t["status"],
                duration_ms=t.get("duration_ms", 0),
                log_output=t.get("log_output", ""),
                stack_trace=t.get("stack_trace"),
                suite=t.get("suite"),
                file=t.get("file"),
                line=t.get("line"),
            ))
        return cls(
            status=data.get("status", "error"),
            total=data.get("total", 0),
            passed=data.get("passed", 0),
            failed=data.get("failed", 0),
            errors=data.get("errors", 0),
            skipped=data.get("skipped", 0),
            started_at=data.get("started_at", ""),
            finished_at=data.get("finished_at", ""),
            duration_sec=float(data.get("duration_sec", 0.0)),
            tests=tests,
        )

    @classmethod
    def from_json(cls, text: str) -> OutputSchema:
        """Reconstruct from a JSON string."""
        return cls.from_dict(json.loads(text))


# ── Helpers ──────────────────────────────────────────────────────────────────


def now_iso() -> str:
    """Return current UTC time as ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat()


def derive_overall_status(passed: int, failed: int, errors: int, skipped: int) -> str:
    """Derive the overall ``status`` field from counts.

    Priority: error > fail > pass > skipped.
    """
    if errors > 0:
        return "error"
    if failed > 0:
        return "fail"
    if passed > 0:
        return "pass"
    return "skipped"
