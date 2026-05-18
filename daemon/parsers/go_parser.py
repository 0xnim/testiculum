"""
parsers.go_parser — Go test output parser.

Parses ``go test -v`` output to produce individual test results.
Go's verbose output format:

    === RUN   TestAdd
    --- PASS: TestAdd (0.00s)
    === RUN   TestSubtract
        math_test.go:23: assertion failed
    --- FAIL: TestSubtract (0.01s)
    === RUN   TestSkip
    --- SKIP: TestSkip (0.00s)
        math_test.go:31: skipped by user
    PASS
    ok  	math/example	0.234s
"""

from __future__ import annotations

import re

from output_schema import IndividualTest, OutputSchema, derive_overall_status, now_iso
from parsers.base import OutputParser, extract_duration_sec


class GoTestParser:
    """Parser for Go ``go test -v`` output."""

    name = "go-test"

    def can_parse(self, stdout: str, stderr: str, language: str, framework: str) -> bool:
        return (language == "go" and "test" in framework.lower()) or \
               "=== RUN" in stdout or \
               "--- PASS:" in stdout or \
               "--- FAIL:" in stdout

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

        # Track named subtests by collecting the most recent === RUN line
        current_test_name: str | None = None
        current_log: list[str] = []
        seen_tests: set[str] = set()

        for line in stdout.splitlines():
            stripped = line.strip()

            # === RUN   TestName/sub_test
            run_match = re.match(r"=== RUN\s+(.+)", stripped)
            if run_match:
                # Save previous test if we were collecting
                if current_test_name and current_test_name not in seen_tests:
                    seen_tests.add(current_test_name)
                current_test_name = run_match.group(1).strip()
                current_log = []
                continue

            # --- PASS: TestName (0.00s)
            pass_match = re.match(r"--- PASS:\s+(.+?)\s+\(([\d.]+)s\)", stripped)
            if pass_match:
                name = pass_match.group(1).strip()
                dur_s = float(pass_match.group(2))
                if name not in seen_tests:
                    tests.append(IndividualTest(
                        name=name,
                        status="pass",
                        duration_ms=int(dur_s * 1000),
                        log_output="\n".join(current_log),
                    ))
                    seen_tests.add(name)
                current_test_name = None
                current_log = []
                continue

            # --- FAIL: TestName (0.00s)
            fail_match = re.match(r"--- FAIL:\s+(.+?)\s+\(([\d.]+)s\)", stripped)
            if fail_match:
                name = fail_match.group(1).strip()
                dur_s = float(fail_match.group(2))
                if name not in seen_tests:
                    # Collect failure messages from lines between === RUN and --- FAIL
                    # Go test failure lines look like: "    file.go:42: message"
                    failure_lines = [
                        l for l in current_log
                        if l.strip().startswith("\t") or (":" in l and l.strip().startswith(l.strip()[0:5]))
                    ]
                    # More broadly: any line that looks like a test failure message
                    if not failure_lines:
                        failure_lines = [
                            l for l in current_log
                            if ":" in l and not l.startswith("=== ")
                        ]
                    tests.append(IndividualTest(
                        name=name,
                        status="fail",
                        duration_ms=int(dur_s * 1000),
                        log_output="\n".join(current_log),
                        stack_trace="\n".join(failure_lines) if failure_lines else None,
                    ))
                    seen_tests.add(name)
                current_test_name = None
                current_log = []
                continue

            # --- SKIP: TestName (0.00s)
            skip_match = re.match(r"--- SKIP:\s+(.+?)\s+\(([\d.]+)s\)", stripped)
            if skip_match:
                name = skip_match.group(1).strip()
                dur_s = float(skip_match.group(2))
                if name not in seen_tests:
                    skip_reason = "\n".join(
                        l for l in current_log if l.strip().startswith("\t")
                    )
                    tests.append(IndividualTest(
                        name=name,
                        status="skipped",
                        duration_ms=int(dur_s * 1000),
                        log_output="\n".join(current_log),
                        stack_trace=skip_reason or None,
                    ))
                    seen_tests.add(name)
                current_test_name = None
                current_log = []
                continue

            # Collect log lines between === RUN and result
            if current_test_name and stripped:
                current_log.append(stripped)

        # If we have a pending test that never resolved (crashed mid-run)
        if current_test_name and current_test_name not in seen_tests:
            tests.append(IndividualTest(
                name=current_test_name,
                status="error",
                log_output="\n".join(current_log),
                stack_trace="Test did not complete (possible crash or timeout)",
            ))

        # Derive aggregate counts
        total = len(tests)
        passed = sum(1 for t in tests if t.status == "pass")
        failed = sum(1 for t in tests if t.status == "fail")
        errors = sum(1 for t in tests if t.status == "error")
        skipped = sum(1 for t in tests if t.status == "skipped")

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
