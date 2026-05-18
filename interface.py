"""
testiculum.adapters.interface — Abstract test adapter protocol.

This is the language-agnostic interface for test execution. Every language-
specific test runner (pytest, Jest, JUnit, etc.) is wrapped in an adapter
that implements ``TestAdapter``. The daemon core never imports a specific
framework — it only talks to adapters through this protocol.

Usage:
    registry = AdapterRegistry()
    registry.register(PytestAdapter())

    adapter = registry.select(Path("/my/python/project"))
    if adapter:
        result = await adapter.run(TestConfig(command="pytest"))
        print(f"{result.passed}/{result.total} passed")
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess  # noqa: F401 — kept for reference import pattern
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Protocol, runtime_checkable


# ──────────────────────────────────────────────
# Data Structures (no language-specific fields)
# ──────────────────────────────────────────────


@dataclass
class TestConfig:
    """Everything needed to describe a test run.

    Fields are all language-agnostic primitives — no framework-specific concepts.
    """

    command: str
    """Shell command that invokes the test runner (e.g. ``pytest``, ``npx jest``)."""

    workdir: Optional[Path] = None
    """Working directory for the test run. Uses current directory if absent."""

    environment: dict[str, str] = field(default_factory=dict)
    """Extra environment variables merged over inherited env before the run."""

    runtime_paths: dict[str, str] = field(default_factory=dict)
    """Runtime binary paths by logical name (e.g. ``python3``, ``node``, ``mvn``)."""

    timeout_seconds: Optional[int] = None
    """Hard wall-clock timeout for this run. ``None`` = no timeout."""

    project_root: Optional[Path] = None
    """Project root. Defaults to ``workdir``. Used to detect adapter applicability."""

    extra_args: list[str] = field(default_factory=list)
    """Additional arguments appended to the test runner command."""


@dataclass
class TestFailure:
    """A single test failure with optional structured metadata."""

    name: str
    """Test name / nodeid / fullName / fully-qualified-name."""

    suite: Optional[str] = None
    """Test suite, class, or file name."""

    message: Optional[str] = None
    """Short failure message or assertion error."""

    traceback: Optional[str] = None
    """Full traceback or failure detail."""

    file: Optional[str] = None
    """Source file path (relative to project_root)."""

    line: Optional[int] = None
    """Source line number."""


@dataclass
class TestResult:
    """Structured result of a single test run.

    Language-agnostic — populated by adapters from each framework's output format.
    """

    passed: int = 0
    failed: int = 0
    skipped: int = 0
    errors: int = 0
    total: int = 0
    exit_code: int = -1
    duration_ms: int = 0
    stdout_log: str = ""
    stderr_log: str = ""
    failures: list[TestFailure] = field(default_factory=list)
    timed_out: bool = False
    error_message: Optional[str] = None

    @property
    def success(self) -> bool:
        """True if the run completed without failures or process-level errors."""
        return self.exit_code == 0 and self.failed == 0 and self.errors == 0


@dataclass
class AdapterInfo:
    """Static metadata about an adapter, used for discovery and reporting."""

    name: str
    """Unique adapter identifier (e.g. ``python-pytest``)."""

    languages: list[str]
    """Supported language tags (e.g. ``["python"]``, ``["javascript", "typescript"]``)."""

    version: str
    """Adapter version (semver)."""

    project_requirements: list[str]
    """Human-readable description of what a project needs for this adapter."""


# ──────────────────────────────────────────────
# Core Protocol (one method — the whole contract)
# ──────────────────────────────────────────────


@runtime_checkable
class TestAdapter(Protocol):
    """Protocol for all language-specific test adapters.

    Adapters are stateless — ``run()`` must be safe to call concurrently on
    the same instance. All errors are returned inside ``TestResult``; adapters
    never raise.
    """

    def info(self) -> AdapterInfo:
        """Return static metadata about this adapter."""
        ...

    def can_handle(self, project_root: Path) -> bool:
        """Detect whether this adapter applies to the given project.

        This is how the ``AdapterRegistry`` selects the right adapter: it
        calls ``can_handle`` on each registered adapter until one returns
        ``True``.
        """
        ...

    async def run(self, config: TestConfig) -> TestResult:
        """Execute tests according to *config* and return structured results.

        Implementations MUST:
        1. Resolve runner paths from ``config.runtime_paths`` (if provided).
        2. Append ``config.extra_args`` to the test command.
        3. Respect ``config.timeout_seconds``.
        4. Catch all exceptions — return a ``TestResult`` with ``error_message``.
        """
        ...


# ──────────────────────────────────────────────
# Adapter Registry
# ──────────────────────────────────────────────


class AdapterRegistry:
    """Discovers and selects ``TestAdapter`` implementations.

    Usage::

        registry = AdapterRegistry()
        registry.register(PytestAdapter())

        adapter = registry.select(Path("/my/project"))
        if adapter is not None:
            result = await adapter.run(TestConfig(command="pytest"))
    """

    def __init__(self) -> None:
        self._adapters: list[TestAdapter] = []

    def register(self, adapter: TestAdapter) -> None:
        """Register a new adapter (first match wins)."""
        self._adapters.append(adapter)

    def register_from_module(self, module_path: str) -> None:
        """Dynamically load a Python module and register adapters found inside.

        The module is imported from *module_path* (import-style, e.g.
        ``"testiculum.adapters.pytest"``). Every object that implements
        ``TestAdapter`` is automatically registered.
        """
        import importlib

        module = importlib.import_module(module_path)
        for name in dir(module):
            obj = getattr(module, name)
            if isinstance(obj, type) and issubclass(obj, TestAdapter):
                # Skip the Protocol base class itself
                if obj is not TestAdapter:
                    self.register(obj())

    def select(self, project_root: Path) -> Optional[TestAdapter]:
        """Return the first adapter whose ``can_handle`` returns ``True``.

        Returns ``None`` if no adapter matches.
        """
        for adapter in self._adapters:
            try:
                if adapter.can_handle(project_root):
                    return adapter
            except Exception:
                continue  # broken adapter doesn't break selection
        return None

    def list_available(self) -> list[AdapterInfo]:
        """List metadata for all registered adapters."""
        return [a.info() for a in self._adapters]
