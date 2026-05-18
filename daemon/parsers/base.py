"""
parsers.base — OutputParser protocol and base utilities.

All test-framework parsers implement ``OutputParser``.  The protocol
is minimal (one method) so custom parsers can be authored without
depending on any testiculum internals beyond ``output_schema``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional, Protocol, runtime_checkable

from output_schema import IndividualTest, OutputSchema


# ── Regex helpers shared across parsers ──────────────────────────────────────


def extract_duration_sec(output: str) -> float | None:
    """Extract a duration value from common test summary lines.

    Matches patterns like: ``in 0.15s``, ``in 2.34s``, ``Time elapsed: 0.234 s``
    Returns ``None`` if no duration is found.
    """
    patterns = [
        r"in\s+([\d.]+)\s*s",
        r"Time elapsed:\s*([\d.]+)\s*s",
        r"Duration:\s*([\d.]+)\s*ms",
    ]
    for pat in patterns:
        m = re.search(pat, output)
        if m:
            val = float(m.group(1))
            # If the match was "Duration: 150 ms", convert ms -> s
            if "ms" in pat or "ms" in m.group(0) if m.group(0) else False:
                val /= 1000.0
            return val
    return None


def extract_failure_details(output: str, error_marker: str = "FAILED") -> list[IndividualTest]:
    """Extract individual failure entries from summary text.

    Common patterns:
      - pytest: ``FAILED tests/test_math.py::test_failing - AssertionError: ...``
      - ``ERROR tests/test_foo.py::test_bar``
    """
    tests: list[IndividualTest] = []
    for line in output.splitlines():
        line_stripped = line.strip()
        if not line_stripped.startswith(error_marker):
            continue
        # Format: "FAILED path::name - message"
        parts = line_stripped.split(" - ", 1)
        test_path = parts[0].removeprefix(error_marker).strip()
        message = parts[1].strip() if len(parts) > 1 else None

        # Parse path::name
        file_part: str | None = None
        name: str = test_path
        if "::" in test_path:
            segments = test_path.split("::")
            if len(segments) >= 2:
                file_part = segments[0]
                # Use last segment as the test name (Class::test_name or just test_name)
                name = "::".join(segments[1:]) if len(segments) > 2 else segments[1]

        tests.append(IndividualTest(
            name=name,
            status="fail",
            log_output="",
            stack_trace=message,
            suite=file_part,
            file=file_part,
        ))
    return tests


# ── Parser Protocol ──────────────────────────────────────────────────────────


@runtime_checkable
class OutputParser(Protocol):
    """Protocol for test-framework output parsers.

    A parser reads the raw stdout/stderr from a test runner process and
    produces a structured :class:`~output_schema.OutputSchema`.

    Parsers are stateless — ``parse()`` must be safe to call concurrently.
    """

    name: str
    """Unique identifier for this parser (e.g. ``"python-pytest"``)."""

    def can_parse(self, stdout: str, stderr: str, language: str, framework: str) -> bool:
        """Return ``True`` if this parser can handle this output.

        The factory uses this as a secondary filter after language/framework
        lookup. Framework parsers typically check for framework-specific
        markers in the output (e.g. ``"FAILED"`` in pytest output).
        """
        ...

    def parse(
        self,
        stdout: str,
        stderr: str,
        exit_code: int,
        duration_ms: int,
        timed_out: bool,
    ) -> OutputSchema:
        """Parse raw test runner output into a structured :class:`OutputSchema`.

        Implementations MUST:
        - Never raise exceptions; catch them all and return an error-status schema.
        - Honour ``timed_out`` in the result.
        - Produce individual test entries when line-level parsing is possible.
        - Fall back to aggregate-only results (empty ``tests`` list) when
          individual test parsing is not possible.
        """
        ...
