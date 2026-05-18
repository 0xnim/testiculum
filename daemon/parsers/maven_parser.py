"""
parsers.maven_parser — Maven / JUnit / surefire output parser.

Parses Maven surefire summary lines and individual test results from
standard Maven verbose output.
"""

from __future__ import annotations

import re

from output_schema import IndividualTest, OutputSchema, derive_overall_status, now_iso
from parsers.base import OutputParser, extract_duration_sec


class MavenParser:
    """Parser for Java/Maven/JUnit test runner output.

    Handles both aggregate summary lines::

        Tests run: 5, Failures: 1, Errors: 0, Skipped: 0, Time elapsed: 0.234 s

    And individual test results from surefire verbose output::

        Running com.example.CalculatorTest
        Tests run: 1, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 0.112 s - in CalculatorTest

    Also handles Gradle test output when ``framework == "gradle-junit"``.
    """

    name = "java-maven-junit"

    def can_parse(self, stdout: str, stderr: str, language: str, framework: str) -> bool:
        return (language == "java" and ("junit" in framework.lower() or "maven" in framework.lower() or "gradle" in framework.lower())) or \
               "Tests run:" in stdout or \
               "surefire" in stdout.lower() or \
               "Gradle Test" in stdout

    def parse(
        self,
        stdout: str,
        stderr: str,
        exit_code: int,
        duration_ms: int,
        timed_out: bool,
    ) -> OutputSchema:
        now = now_iso()

        # 1. Parse individual test results from surefire lines
        tests: list[IndividualTest] = []
        current_suite: str | None = None
        seen_suites: set[str] = set()

        for line in stdout.splitlines():
            stripped = line.strip()

            # Track running suite: "Running com.example.CalculatorTest"
            running_match = re.match(r"Running\s+(.+)", stripped)
            if running_match:
                current_suite = running_match.group(1).strip()

            # Parse test result line:
            # "Tests run: 1, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 0.112 s - in CalculatorTest"
            test_result_match = re.match(
                r"Tests run:\s*(\d+),\s*Failures:\s*(\d+),\s*Errors:\s*(\d+),"
                r"\s*Skipped:\s*(\d+)(?:,.*\s+in\s+(.+))?",
                stripped,
            )
            if test_result_match:
                run_count = int(test_result_match.group(1))
                fail_count = int(test_result_match.group(2))
                error_count = int(test_result_match.group(3))
                skip_count = int(test_result_match.group(4))
                suite_name = test_result_match.group(5)
                if suite_name:
                    suite_name = suite_name.strip().removeprefix("in ").strip()
                # If no - in <name> suffix, this is a top-level summary, not a per-suite
                if not suite_name:
                    continue

                # Surefire reports per-suite/class aggregates, not per-test
                # Map them as single entries with the suite-level status
                if fail_count > 0 or error_count > 0:
                    status = "fail"
                elif run_count > 0:
                    status = "pass"
                else:
                    status = "skipped"

                # Dedup: skip if we already have this suite
                suite_key = suite_name
                if suite_key in seen_suites:
                    continue
                seen_suites.add(suite_key)

                tests.append(IndividualTest(
                    name=suite_name or f"TestSuite@{len(tests)}",
                    status=status,
                    suite=suite_name,
                    file=suite_name,
                ))

                # Also generate individual test entries when we can extract class names
                # Maven surefire reports at class level — that's the granularity we get

        # 2. Parse aggregate summary — use the LAST match (top-level summary)
        all_matches = list(re.finditer(
            r"Tests run:\s*(\d+),\s*Failures:\s*(\d+),\s*Errors:\s*(\d+),\s*Skipped:\s*(\d+)",
            stdout,
        ))
        summary_match = all_matches[-1] if all_matches else None

        if summary_match:
            total = int(summary_match.group(1))
            failures = int(summary_match.group(2))
            errors = int(summary_match.group(3))
            skipped = int(summary_match.group(4))
            passed = total - failures - errors - skipped
        else:
            # Derive from parsed tests
            passed = sum(1 for t in tests if t.status == "pass")
            failures = sum(1 for t in tests if t.status == "fail")
            errors = sum(1 for t in tests if t.status == "error")
            skipped = sum(1 for t in tests if t.status == "skipped")
            total = passed + failures + errors + skipped

        duration_s = extract_duration_sec(stdout) or (duration_ms / 1000.0)

        status = "error" if timed_out else derive_overall_status(passed, failures, errors, skipped)

        return OutputSchema(
            status=status,
            total=total, passed=passed, failed=failures,
            errors=errors, skipped=skipped,
            started_at=now, finished_at=now,
            duration_sec=duration_s,
            tests=tests,
        )
