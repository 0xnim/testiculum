"""
parsers.jest_parser — Jest output parser.

Parses Jest's ``--verbose`` output or ``--json`` report to produce
individual test results.  Handles the standard Jest output format:

    PASS  __tests__/math.test.js
      ✓ adds 1 + 2 to equal 3 (2 ms)
      ✓ subtracts 5 - 3 = 2 (1 ms)
      ✕ failing test (1 ms)

    Tests: 1 failed, 5 passed, 6 total
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from output_schema import IndividualTest, OutputSchema, derive_overall_status, now_iso
from parsers.base import OutputParser


class JestParser:
    """Parser for JavaScript/Jest test runner output."""

    name = "node-jest"

    # Status markers in verbose Jest output line
    _PASS_MARKER = "✓"
    _FAIL_MARKER = "✕"
    _SKIP_MARKER = "✎"  # Not always used; "skipped" in text is common
    _TODO_MARKER = "◌"  # Not always used

    def can_parse(self, stdout: str, stderr: str, language: str, framework: str) -> bool:
        combined = stdout + "\n" + stderr
        return (language == "javascript" and framework and "jest" in framework.lower()) or \
               "Tests:" in combined or \
               "PASS " in combined or \
               "FAIL " in combined

    def parse(
        self,
        stdout: str,
        stderr: str,
        exit_code: int,
        duration_ms: int,
        timed_out: bool,
    ) -> OutputSchema:
        # Combine both streams — Jest outputs everything to stderr
        combined = stdout + "\n" + stderr

        # 1. Try JSON embedded report first
        json_result = self._parse_json_report(combined)
        if json_result:
            return json_result

        # 2. Try Jest JSON output file (if it was written)
        json_result = self._parse_embedded_json(combined)
        if json_result:
            return json_result

        # 3. Try heuristic verbose output
        result = self._parse_heuristic(combined, stderr, exit_code, duration_ms)
        if result.total > 0:
            return result

        # 4. Fallback: try regex on output
        result = self._parse_regex_fallback(combined, stderr, exit_code, duration_ms)
        if result.total > 0:
            return result

        # 5. Last resort: raw output
        now = now_iso()
        duration_s = duration_ms / 1000.0 if not timed_out else duration_ms / 1000.0
        return OutputSchema(
            status="error" if timed_out else "fail" if exit_code != 0 else "pass",
            duration_sec=duration_s,
            started_at=now, finished_at=now,
        )

    def _parse_json_report(self, stdout: str) -> OutputSchema | None:
        """Parse JSON embedded between TESTICULUM markers."""
        start_marker = "===TESTICULUM_JSON_REPORT_START==="
        end_marker = "===TESTICULUM_JSON_REPORT_END==="

        if start_marker not in stdout or end_marker not in stdout:
            return None

        try:
            start = stdout.index(start_marker) + len(start_marker)
            end = stdout.index(end_marker, start)
            report = json.loads(stdout[start:end].strip())

            tests: list[IndividualTest] = []
            for t in report.get("tests", []):
                tests.append(IndividualTest(
                    name=t.get("name", "unknown"),
                    status=t.get("status", "pass"),
                    duration_ms=t.get("duration_ms", 0),
                    log_output=t.get("log_output", ""),
                    stack_trace=t.get("stack_trace"),
                    suite=t.get("suite"),
                    file=t.get("file"),
                    line=t.get("line"),
                ))

            total = report.get("total", len(tests))
            passed = sum(1 for t in tests if t.status == "pass")
            failed = sum(1 for t in tests if t.status == "fail")
            errors = sum(1 for t in tests if t.status == "error")
            skipped = sum(1 for t in tests if t.status == "skipped")

            return OutputSchema(
                status=derive_overall_status(passed, failed, errors, skipped),
                total=total, passed=passed, failed=failed,
                errors=errors, skipped=skipped,
                started_at=report.get("started_at", now_iso()),
                finished_at=report.get("finished_at", now_iso()),
                duration_sec=report.get("duration_sec", 0.0),
                tests=tests,
            )
        except (ValueError, json.JSONDecodeError):
            return None

    def _parse_embedded_json(self, stdout: str) -> OutputSchema | None:
        """Parse Jest's native --json output (entire stdout is JSON)."""
        # Jest JSON output starts with {"numTotalTestSuites": ...}
        if not stdout.strip().startswith("{"):
            return None
        try:
            report = json.loads(stdout.strip())
            # Check for Jest-specific fields
            if "numTotalTests" not in report and "testResults" not in report:
                return None

            tests: list[IndividualTest] = []
            for suite_result in report.get("testResults", []):
                suite_file = suite_result.get("name", "")
                for assertion in suite_result.get("assertionResults", []):
                    status_map = {
                        "passed": "pass",
                        "failed": "fail",
                        "pending": "skipped",
                        "skipped": "skipped",
                        "todo": "skipped",
                    }
                    status = status_map.get(assertion.get("status", ""), "error")
                    failure_messages = assertion.get("failureMessages", [])
                    stack = "\n".join(failure_messages) if failure_messages else None

                    tests.append(IndividualTest(
                        name=assertion.get("fullName", assertion.get("title", "unknown")),
                        status=status,
                        duration_ms=assertion.get("duration", suite_result.get("duration", 0)),
                        stack_trace=stack,
                        suite=suite_file,
                        file=suite_file,
                        line=assertion.get("location", {}).get("line") if isinstance(assertion.get("location"), dict) else None,
                    ))

            total = len(tests)
            passed = sum(1 for t in tests if t.status == "pass")
            failed = sum(1 for t in tests if t.status == "fail")
            errors = sum(1 for t in tests if t.status == "error")
            skipped = sum(1 for t in tests if t.status == "skipped")

            return OutputSchema(
                status=derive_overall_status(passed, failed, errors, skipped),
                total=report.get("numTotalTests", total),
                passed=passed, failed=failed,
                errors=errors, skipped=skipped,
                started_at=now_iso(),
                finished_at=now_iso(),
                duration_sec=report.get("duration",
                                        sum(t.duration_ms for t in tests)) / 1000.0,
                tests=tests,
            )
        except (json.JSONDecodeError, KeyError, AttributeError):
            return None

    def _parse_heuristic(
        self,
        stdout: str,
        stderr: str,
        exit_code: int,
        duration_ms: int,
    ) -> OutputSchema:
        """Parse Jest's verbose output line by line."""
        now = now_iso()
        tests: list[IndividualTest] = []
        current_suite: str | None = None

        for line in stdout.splitlines():
            stripped = line.strip()

            # Track suite (file) context: "PASS  path/to/test.js"
            suite_match = re.match(r"^(PASS|FAIL)\s+(.+)", stripped)
            if suite_match:
                current_suite = suite_match.group(2).strip()

            # Parse individual test lines
            # Pattern: <symbol> <name> (<duration> ms)   or just <symbol> <name>
            test_match = re.match(
                r"([✓✕✎])\s+(.+?)(?:\s+\((\d+)\s*ms\))?\s*$",
                stripped,
            )
            if not test_match:
                continue

            symbol = test_match.group(1)
            name = test_match.group(2).strip()
            dur_str = test_match.group(3)

            status = "pass" if symbol == "✓" else (
                "fail" if symbol == "✕" else "skipped"
            )
            dur = int(dur_str) if dur_str else 0

            tests.append(IndividualTest(
                name=name,
                status=status,
                duration_ms=dur,
                suite=current_suite,
                file=current_suite,
            ))

        if not tests:
            return OutputSchema(
                status="error", total=0,
                started_at=now, finished_at=now,
                duration_sec=duration_ms / 1000.0,
            )

        # Merge: look for summary line for accurate counts
        total_m = re.search(r"(\d+)\s+total", stdout)
        failed_m = re.search(r"(\d+)\s+failed", stdout)
        passed_m = re.search(r"(\d+)\s+passed", stdout)
        skipped_m = re.search(r"(\d+)\s+(?:skipped|pending)", stdout)

        summary_total = int(total_m.group(1)) if total_m else len(tests)
        summary_failed = int(failed_m.group(1)) if failed_m else 0
        summary_passed = int(passed_m.group(1)) if passed_m else 0
        summary_skipped = int(skipped_m.group(1)) if skipped_m else 0

        # Use summary counts if they cover more than parsed tests
        parsed_total = len(tests)
        if summary_total >= parsed_total:
            total = summary_total
            passed = summary_passed
            failed = summary_failed
            skipped = summary_skipped
        else:
            total = parsed_total
            passed = sum(1 for t in tests if t.status == "pass")
            failed = sum(1 for t in tests if t.status == "fail")
            skipped = sum(1 for t in tests if t.status == "skipped")

        return OutputSchema(
            status=derive_overall_status(passed, failed, 0, skipped),
            total=total, passed=passed, failed=failed,
            errors=0, skipped=skipped,
            started_at=now, finished_at=now,
            duration_sec=duration_ms / 1000.0,
            tests=tests,
        )

    def _parse_regex_fallback(
        self,
        stdout: str,
        stderr: str,
        exit_code: int,
        duration_ms: int,
    ) -> OutputSchema:
        """Fallback: extract aggregate counts from Jest summary."""
        now = now_iso()
        m = re.search(r"Tests:\s+(.+?)(?:\s+in\s+[\d.]+s)?", stdout)
        if not m:
            return OutputSchema(
                status="error", total=0,
                started_at=now, finished_at=now,
                duration_sec=duration_ms / 1000.0,
            )

        total_m = re.search(r"(\d+)\s+total", stdout)
        failed_m = re.search(r"(\d+)\s+failed", stdout)
        passed_m = re.search(r"(\d+)\s+passed", stdout)
        skipped_m = re.search(r"(\d+)\s+(?:skipped|pending)", stdout)

        total = int(total_m.group(1)) if total_m else 0
        failed = int(failed_m.group(1)) if failed_m else 0
        passed = int(passed_m.group(1)) if passed_m else 0
        skipped = int(skipped_m.group(1)) if skipped_m else 0

        if total == 0:
            total = passed + failed + skipped

        return OutputSchema(
            status=derive_overall_status(passed, failed, 0, skipped),
            total=total, passed=passed, failed=failed,
            errors=0, skipped=skipped,
            started_at=now, finished_at=now,
            duration_sec=duration_ms / 1000.0,
        )
