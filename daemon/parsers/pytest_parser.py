"""
parsers.pytest_parser — Pytest output parser.

Parses pytest's verbose stdout to produce individual test results with
names, statuses, durations, and failure traces.

Handles two input paths:
1. Heuristic line-by-line parsing of ``pytest -v`` output
2. Structured JSON report embedded between TESTICULUM markers

Both paths produce identical :class:`~output_schema.OutputSchema` shapes.
"""

from __future__ import annotations

import json
import re
from typing import Any

from output_schema import IndividualTest, OutputSchema, derive_overall_status, now_iso
from parsers.base import OutputParser, extract_duration_sec, extract_failure_details


class PytestParser:
    """Parser for Python/pytest test runner output.

    Parses verbose pytest output (``pytest -v``) line by line. Each
    test line looks like::

        tests/test_math.py::test_add PASSED          [ 12%]
        tests/test_math.py::test_fail FAILED          [ 25%]
        tests/test_math.py::test_skip SKIPPED (reason)[ 37%]

    Also handles the pytest JSON report embedded between
    ``TESTICULUM_JSON_REPORT_START`` / ``END`` markers.
    """

    name = "python-pytest"

    def can_parse(self, stdout: str, stderr: str, language: str, framework: str) -> bool:
        return (language == "python" and framework in ("pytest", "")) or \
               "pytest" in stdout or \
               "test session starts" in stdout

    def parse(
        self,
        stdout: str,
        stderr: str,
        exit_code: int,
        duration_ms: int,
        timed_out: bool,
    ) -> OutputSchema:
        # 1. Try JSON report first (most accurate)
        json_result = self._parse_json_report(stdout)
        if json_result:
            return json_result

        # 2. Try heuristic line-by-line parsing
        return self._parse_heuristic(stdout, stderr, exit_code, duration_ms, timed_out)

    def _parse_json_report(self, stdout: str) -> OutputSchema | None:
        """Parse pytest JSON report from marker-delimited JSON block."""
        start_marker = "===TESTICULUM_JSON_REPORT_START==="
        end_marker = "===TESTICULUM_JSON_REPORT_END==="

        if start_marker not in stdout or end_marker not in stdout:
            return None

        try:
            start = stdout.index(start_marker) + len(start_marker)
            end = stdout.index(end_marker, start)
            report = json.loads(stdout[start:end].strip())

            started_at = report.get("started_at", now_iso())
            finished_at = report.get("finished_at", now_iso())
            duration_s = report.get("duration_sec",
                                    report.get("duration_ms", 0) / 1000.0)

            tests: list[IndividualTest] = []
            for t in report.get("tests", []):
                outcome = t.get("outcome", "passed")
                status = "pass" if outcome == "passed" else (
                    "fail" if outcome in ("failed", "error") else
                    "skipped" if outcome == "skipped" else outcome
                )
                nodeid = t.get("nodeid", t.get("name", "unknown"))
                call = t.get("call", {})

                trace = None
                log = ""
                if isinstance(call, dict):
                    log = call.get("stdout", call.get("stderr", ""))
                    longrepr = call.get("longrepr", "")
                    if longrepr:
                        trace = str(longrepr)

                file_part: str | None = None
                name: str = nodeid
                if "::" in nodeid:
                    parts = nodeid.split("::")
                    file_part = parts[0]
                    name = "::".join(parts[1:]) if len(parts) > 2 else parts[1]

                tests.append(IndividualTest(
                    name=name,
                    status=status,
                    duration_ms=int(t.get("duration", t.get("setup", {}).get("duration", 0)) or 0),
                    log_output=log,
                    stack_trace=trace,
                    suite=file_part,
                    file=file_part,
                ))

            total = report.get("total", len(tests))
            passed = report.get("passed", sum(1 for t in tests if t.status == "pass"))
            failed = report.get("failed", sum(1 for t in tests if t.status == "fail"))
            errors = report.get("errors", sum(1 for t in tests if t.status == "error"))
            skipped = report.get("skipped", sum(1 for t in tests if t.status == "skipped"))

            return OutputSchema(
                status=derive_overall_status(passed, failed, errors, skipped),
                total=total, passed=passed, failed=failed,
                errors=errors, skipped=skipped,
                started_at=started_at, finished_at=finished_at,
                duration_sec=duration_s,
                tests=tests,
            )
        except (ValueError, json.JSONDecodeError, KeyError):
            return None

    def _parse_heuristic(
        self,
        stdout: str,
        stderr: str,
        exit_code: int,
        duration_ms: int,
        timed_out: bool,
    ) -> OutputSchema:
        """Parse pytest verbose output line by line.

        Line pattern::

            <file>::<testname> <STATUS>[  XX%]
            <file>::<class>::<testname> <STATUS>[  XX%]
        """
        now = now_iso()

        # 1. Parse individual test lines
        tests: list[IndividualTest] = []
        test_line_pat = re.compile(
            r"^([\w./\\-]+(?:\:\:[\w./\\-]+)+)\s+(PASSED|FAILED|ERROR|SKIPPED|xfail|XPASS)\s*",
            re.MULTILINE,
        )

        # Alternative for pytest short output: collect test progress like "....F..s"
        # This is harder to parse individually so we focus on verbose mode.

        seen_lines = set()
        for m in test_line_pat.finditer(stdout):
            nodeid = m.group(1)
            status_word = m.group(2)

            if nodeid in seen_lines:
                continue
            seen_lines.add(nodeid)

            status: str
            if status_word == "PASSED" or status_word == "xp":
                status = "pass"
            elif status_word == "SKIPPED":
                status = "skipped"
            elif status_word == "FAILED":
                status = "fail"
            elif status_word == "ERROR":
                status = "error"
            elif status_word == "xfail":
                status = "pass"  # expected failure that occurred = pass
            elif status_word == "XPASS":
                status = "fail"  # unexpected pass = fail
            else:
                status = "error"

            file_part: str | None = None
            test_name: str = nodeid
            if "::" in nodeid:
                parts = nodeid.split("::")
                file_part = parts[0]
                test_name = "::".join(parts[1:]) if len(parts) > 2 else parts[1]

            tests.append(IndividualTest(
                name=test_name,
                status=status,
                suite=file_part,
                file=file_part,
            ))

        # 2. Extract failure details from summary
        failure_tests = extract_failure_details(stdout, error_marker="FAILED")
        for ft in failure_tests:
            # Merge stack traces into existing test entries
            for t in tests:
                if t.name == ft.name and t.stack_trace is None:
                    t.stack_trace = ft.stack_trace
                    break
            else:
                # Failure not captured in line parsing — add it
                tests.append(ft)

        # 3. Extract duration
        duration_s = extract_duration_sec(stdout) or (duration_ms / 1000.0)

        # 4. Derive counts — first check the summary line for accurate totals
        summary_passed = 0
        summary_failed = 0
        summary_errors = 0
        summary_skipped = 0
        summary_total = 0

        dur_sec_match = re.search(r"==+\s+(.+?)\s+in\s+([\d.]+)s\s*==+", stdout)
        if not dur_sec_match:
            dur_sec_match = re.search(r"(.+?)\s+in\s+([\d.]+)s", stdout)
        if dur_sec_match:
            summary_line = dur_sec_match.group(1)
            dur_s = float(dur_sec_match.group(2))
            def _ext(prefix):
                m = re.search(rf"(\d+)\s+{re.escape(prefix)}", stdout)
                return int(m.group(1)) if m else 0
            summary_passed = _ext("passed")
            summary_failed = _ext("failed")
            summary_errors = _ext("errors")
            summary_skipped = _ext("skipped")
            summary_total = summary_passed + summary_failed + summary_errors + summary_skipped

        # Merge: individual tests give us names and details; summary gives accurate counts
        parsed_total = len(tests)
        if summary_total >= parsed_total:
            # Summary is more complete — use it for aggregates
            total = summary_total
            passed = summary_passed
            failed = summary_failed
            errors = summary_errors
            skipped = summary_skipped
        else:
            total = parsed_total
            passed = sum(1 for t in tests if t.status == "pass")
            failed = sum(1 for t in tests if t.status == "fail")
            errors = sum(1 for t in tests if t.status == "error")
            skipped = sum(1 for t in tests if t.status == "skipped")

        # 5. Handle timeout
        if timed_out:
            status = "error"
        elif total == 0 and exit_code != 0:
            status = "error"
        else:
            status = derive_overall_status(passed, failed, errors, skipped)

        return OutputSchema(
            status=status,
            total=total or (passed + failed + errors + skipped),
            passed=passed, failed=failed, errors=errors, skipped=skipped,
            started_at=now, finished_at=now,
            duration_sec=duration_s,
            tests=tests,
        )
