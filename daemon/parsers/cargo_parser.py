"""
parsers.cargo_parser — Rust/cargo test output parser.

Parses ``cargo test`` output to produce individual test results.

Cargo's verbose output format::

    running 1 test
    test test_add ... ok
    test test_subtract ... FAILED
    test test_skip ... ignored

    failures:
    ---- test_subtract stdout ----
    thread 'test_subtract' panicked at src/lib.rs:10:5:
    assertion `left == right` failed
    note: run with ``RUST_BACKTRACE=1`` for a backtrace

    test result: FAILED. 3 passed; 1 failed; 1 ignored; 0 measured; 0 filtered out
"""

from __future__ import annotations

import re

from output_schema import IndividualTest, OutputSchema, derive_overall_status, now_iso
from parsers.base import OutputParser, extract_duration_sec


class CargoTestParser:
    """Parser for Rust ``cargo test`` output."""

    name = "rust-cargo-test"

    def can_parse(self, stdout: str, stderr: str, language: str, framework: str) -> bool:
        return (language == "rust" and "cargo" in framework.lower()) or \
               "running " in stdout and "test" in stdout.lower() or \
               "test result:" in stdout or \
               re.search(r"test\s+.+\.\.\.\s+(ok|FAILED|ignored)", stdout) is not None

    def parse(
        self,
        stdout: str,
        stderr: str,
        exit_code: int,
        duration_ms: int,
        timed_out: bool,
    ) -> OutputSchema:
        now = now_iso()
        tests: list[IndividualTest] = []

        # Track failure details: between "failures:" and "test result:"
        failure_section = False
        current_failure_name: str | None = None
        current_failure_lines: list[str] = []
        failure_map: dict[str, str] = {}  # test_name -> stack_trace

        for line in stdout.splitlines():
            stripped = line.strip()

            # Detect failure section
            if stripped == "failures:":
                failure_section = True
                continue

            # End of failure section
            if stripped.startswith("test result:"):
                failure_section = False
                # Store collected failure
                if current_failure_name and current_failure_lines:
                    failure_map[current_failure_name] = "\n".join(current_failure_lines)
                current_failure_name = None
                current_failure_lines = []
                continue

            # Inside failure section
            if failure_section:
                # "---- test_name stdout ----"
                stdout_header = re.match(r"----\s+(.+?)\s+stdout\s+----", stripped)
                if stdout_header:
                    if current_failure_name and current_failure_lines:
                        failure_map[current_failure_name] = "\n".join(current_failure_lines)
                    current_failure_name = stdout_header.group(1).strip()
                    current_failure_lines = []
                    continue
                # Collect failure lines
                if current_failure_name:
                    current_failure_lines.append(stripped)
                continue

            # Parse individual test line: "test test_name ... ok/FAILED/ignored"
            test_match = re.match(r"test\s+(.+?)\s+\.\.\.\s+(ok|FAILED|ignored)\s*$", stripped)
            if test_match:
                name = test_match.group(1).strip()
                status_word = test_match.group(2)
                status = "pass" if status_word == "ok" else (
                    "fail" if status_word == "FAILED" else "skipped"
                )

                tests.append(IndividualTest(
                    name=name,
                    status=status,
                ))

        # Attach failure details
        for t in tests:
            if t.name in failure_map:
                t.stack_trace = failure_map[t.name]
                # Also try to extract file:line from stack trace
                loc_match = re.search(
                    r"panicked at\s+([^:]+:\d+:\d+)",
                    failure_map[t.name],
                )
                if loc_match:
                    t.file = loc_match.group(1)

        # Aggregate counts
        total = len(tests)
        passed = sum(1 for t in tests if t.status == "pass")
        failed = sum(1 for t in tests if t.status == "fail")
        errors = sum(1 for t in tests if t.status == "error")
        skipped = sum(1 for t in tests if t.status == "skipped")

        # Merge with summary line for accurate counts
        summary_match = re.search(
            r"test result:\s*(\w+)\.\s*(\d+) passed;\s*(\d+) failed;"
            r"\s*(\d+) ignored;\s*(\d+) measured;",
            stdout,
        )
        if summary_match:
            summary_passed = int(summary_match.group(2))
            summary_failed = int(summary_match.group(3))
            summary_skipped = int(summary_match.group(4))
            summary_total = summary_passed + summary_failed + summary_skipped
            if summary_total >= total:
                passed = summary_passed
                failed = summary_failed
                skipped = summary_skipped
                total = summary_total

        duration_s = extract_duration_sec(stdout) or (duration_ms / 1000.0)

        status = "error" if timed_out else derive_overall_status(passed, failed, errors, skipped)

        return OutputSchema(
            status=status,
            total=total, passed=passed, failed=failed,
            errors=errors, skipped=skipped,
            started_at=now, finished_at=now,
            duration_sec=duration_s,
            tests=tests,
        )
