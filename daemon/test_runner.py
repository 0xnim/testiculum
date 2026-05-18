"""
Test Runner — Docker container spawning for individual test runs.

Each run gets:
1. A temporary project directory (cloned from git or copied from local path)
2. A Docker container with the project volume-mounted
3. Timeout-managed test execution
4. Structured result capture
5. Automatic cleanup
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import docker
import requests

from dulwich import porcelain

from language_detector import LanguageInfo, detect_language
from output_schema import OutputSchema, derive_overall_status, now_iso
from parsers.factory import ParserFactory
from project_config import ProjectConfig, format_command, load_project_config

logger = logging.getLogger(__name__)

# ── Constants ───────────────────────────────────────────────────────────────

RUNNER_IMAGE_DEFAULT = "testiculum-runner:latest"
DAEMON_IMAGE_DEFAULT = "testiculum-daemon:latest"
DEFAULT_TIMEOUT_SECONDS = 300  # 5 minutes
CLEANUP_GRACE_DAYS = 1  # how long to keep completed runs before GC

# ── Data Structures ─────────────────────────────────────────────────────────

RunStatus = str
STATUS_QUEUED: RunStatus = "queued"
STATUS_RUNNING: RunStatus = "running"
STATUS_COMPLETED: RunStatus = "completed"
STATUS_TIMEOUT: RunStatus = "timeout"
STATUS_ERROR: RunStatus = "error"
STATUS_CANCELLED: RunStatus = "cancelled"


@dataclass
class TestResult:
    """Structured test result — mirrors the SPEC.md schema."""
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    errors: int = 0
    total: int = 0
    exit_code: int = -1
    duration_ms: int = 0
    stdout_log: str = ""
    stderr_log: str = ""
    failures: list[dict[str, Any]] = field(default_factory=list)
    timed_out: bool = False
    error_message: str | None = None

    @property
    def success(self) -> bool:
        return self.exit_code == 0 and self.failed == 0 and self.errors == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "failed": self.failed,
            "skipped": self.skipped,
            "errors": self.errors,
            "total": self.total,
            "exit_code": self.exit_code,
            "duration_ms": self.duration_ms,
            "stdout_log": self.stdout_log,
            "stderr_log": self.stderr_log,
            "failures": self.failures,
            "timed_out": self.timed_out,
            "error_message": self.error_message,
            "success": self.success,
        }


@dataclass
class Run:
    """Single test run tracked by the daemon."""
    run_id: str
    status: RunStatus = STATUS_QUEUED
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    completed_at: float | None = None
    result: TestResult | None = None
    language_info: LanguageInfo | None = None
    project_source: str | None = None
    project_dir: str | None = None
    container_id: str | None = None
    error: str | None = None
    command: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "result": self.result.to_dict() if self.result else None,
            "language": self.language_info.__dict__ if self.language_info else None,
            "project_source": self.project_source,
            "error": self.error,
            "command": self.command,
        }


# ── Singleton Docker client ─────────────────────────────────────────────────

class DockerClientManager:
    """Lazy singleton Docker client."""
    _client: docker.DockerClient | None = None

    @classmethod
    def get(cls) -> docker.DockerClient:
        if cls._client is None:
            cls._client = docker.from_env()
        return cls._client

    @classmethod
    def reset(cls) -> None:
        cls._client = None


# ── Test Runner ─────────────────────────────────────────────────────────────

class TestRunner:
    """Orchestrates a single test run in a Docker container.

    Manages: project preparation, container lifecycle, timeout, cleanup.
    """

    def __init__(
        self,
        runner_image: str = RUNNER_IMAGE_DEFAULT,
        docker_socket: str | None = None,
    ):
        self.runner_image = runner_image
        self.docker_socket = docker_socket
        self._docker = DockerClientManager.get()
        self._parser_factory = ParserFactory()

    async def run(
        self,
        project_source: str,
        command: str | None = None,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        environment: dict[str, str] | None = None,
        run_id: str | None = None,
        working_directory: str | None = None,
    ) -> Run:
        """Execute a test run.

        Args:
            project_source: Local path or git URL to the project.
            command: Test command override. Auto-detected if None.
            timeout_seconds: Hard timeout per run.
            environment: Extra env vars for the container.
            run_id: Optional run ID (auto-generated if None).
            working_directory: Relative working dir inside the container.

        Returns:
            Run object with status and result.
        """
        run = Run(
            run_id=run_id or uuid.uuid4().hex[:12],
            project_source=project_source,
            command=command,
        )
        project_dir: str | None = None
        container = None

        try:
            # 1. Prepare project directory
            run.status = STATUS_RUNNING
            run.started_at = time.time()
            project_dir = await self._prepare_project(project_source)
            run.project_dir = project_dir

            if not project_dir:
                run.status = STATUS_ERROR
                run.error = f"Failed to prepare project: {project_source}"
                run.completed_at = time.time()
                return run

            # 2. Load per-project config (testiculum.yaml + env overrides)
            project_config = load_project_config(project_dir)
            logger.info(
                "Run %s: project config loaded: command=%s, workdir=%s, "
                "env_keys=%d, runtimes=%s",
                run.run_id,
                project_config.test_command,
                project_config.working_directory,
                len(project_config.environment),
                project_config.language_runtimes,
            )

            # 3. Detect language
            lang_info = detect_language(project_dir)
            run.language_info = lang_info
            logger.info(
                "Run %s: detected %s/%s (command: %s)",
                run.run_id, lang_info.language, lang_info.framework,
                command or lang_info.command,
            )

            # 4. Resolve test command:
            #    explicit > config file > auto-detected
            if command:
                cmd = command
            elif project_config.test_command:
                cmd = format_command(
                    project_config.test_command,
                    lang_info.command,
                    lang_info.language,
                    lang_info.framework,
                )
                logger.info(
                    "Run %s: using config command '%s' -> '%s'",
                    run.run_id, project_config.test_command, cmd,
                )
            else:
                cmd = lang_info.command
            run.command = cmd

            # 5. Resolve working directory:
            #    explicit > config file > default
            workdir = working_directory or project_config.working_directory

            # 6. Merge environment:
            #    request env > config file env > defaults
            env = dict(environment or {})
            for k, v in project_config.environment.items():
                env.setdefault(k, v)
            env.setdefault("TESTICULUM_RUN_ID", run.run_id)
            env.setdefault("CI", "true")

            # 7. Build and run Docker container
            container = await self._run_in_container(
                project_dir=project_dir,
                command=cmd,
                timeout_seconds=timeout_seconds,
                environment=env,
                working_directory=workdir,
            )
            run.container_id = container.id if container else None

            # 8. Wait for completion with timeout
            result = await self._await_container(
                container, timeout_seconds,
                language=lang_info.language,
                framework=lang_info.framework,
            )
            run.result = result
            run.status = STATUS_TIMEOUT if result.timed_out else STATUS_COMPLETED

        except Exception as e:
            logger.exception("Run %s failed", run.run_id)
            run.status = STATUS_ERROR
            run.error = f"{type(e).__name__}: {e}"
        finally:
            run.completed_at = time.time()
            # Ensure container cleanup
            if container:
                await self._cleanup_container(container)

        return run

    async def _prepare_project(self, source: str) -> str | None:
        """Prepare the project directory.

        If source is a local path, copy it to a temp dir.
        If source is a git URL, clone it.
        Returns the path to the prepared project dir, or None on failure.
        """
        source = os.path.expanduser(source)
        tmpdir = tempfile.mkdtemp(prefix=f"testiculum-run-")

        if os.path.isdir(source):
            # Local path — copy into temp dir
            dest = os.path.join(tmpdir, "project")
            try:
                await asyncio.get_event_loop().run_in_executor(
                    None, lambda: shutil.copytree(source, dest, symlinks=True)
                )
                logger.debug("Copied local project %s -> %s", source, dest)
                return dest
            except Exception as e:
                shutil.rmtree(tmpdir, ignore_errors=True)
                logger.error("Failed to copy project: %s", e)
                return None

        # If it doesn't look like a URL, it's an invalid path
        if "://" not in source and not source.startswith("git@"):
            logger.error("Source is not a valid path or URL: %s", source)
            shutil.rmtree(tmpdir, ignore_errors=True)
            return None

        # Assume git URL — clone using dulwich (pure Python, no system git needed)
        try:
            dest = os.path.join(tmpdir, "project")
            await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: porcelain.clone(source, dest, depth=1),
            )
            logger.debug("Cloned git repo %s", source)
            return dest
        except Exception as e:
            logger.error("Git clone failed: %s", e)
            shutil.rmtree(tmpdir, ignore_errors=True)
            return None

    async def _run_in_container(
        self,
        project_dir: str,
        command: str,
        timeout_seconds: int,
        environment: dict[str, str],
        working_directory: str | None = None,
    ) -> docker.models.containers.Container:
        """Run the test command in a Docker container with volume mounts.

        NOTE: When running the daemon inside Docker (Docker-in-Docker),
        volume mounts reference host paths, not daemon-container paths.
        For local project paths, mount the project into the daemon container
        AND provide the same host-accessible path, or use git URLs.
        """
        # Volume mount: project dir -> /workspace
        # Must be read-write for compiled languages (Java/Maven needs to write target/)
        volumes = {project_dir: {"bind": "/workspace", "mode": "rw"}}

        # Resolve working directory inside the container
        container_workdir = "/workspace"
        if working_directory:
            container_workdir = f"/workspace/{working_directory.lstrip('/')}"
            logger.info(
                "Using working directory: %s (resolved from '%s')",
                container_workdir, working_directory,
            )

        # Use bash -c so shell features (pipes, redirects) work
        shell_cmd = ["bash", "-c", command]

        logger.info(
            "Starting container: image=%s, cmd=%s, timeout=%ss, workdir=%s",
            self.runner_image, shell_cmd, timeout_seconds, container_workdir,
        )

        container = self._docker.containers.run(
            image=self.runner_image,
            command=shell_cmd,
            working_dir=container_workdir,
            volumes=volumes,
            environment=environment,
            detach=True,
            network_disabled=False,
            remove=False,  # We remove manually for log extraction
            mem_limit="2g",
            pids_limit=256,
            stdout=True,
            stderr=True,
        )
        return container

    async def _await_container(
        self,
        container: docker.models.containers.Container,
        timeout_seconds: int,
        language: str = "",
        framework: str = "",
    ) -> TestResult:
        """Wait for container to finish, capture output, parse result."""
        start = time.monotonic()
        timed_out = False

        # Wait with timeout
        try:
            exit_code = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: container.wait(timeout=timeout_seconds),
            )
            exit_code = exit_code.get("StatusCode", -1) if isinstance(exit_code, dict) else exit_code
        except (docker.errors.APIError, requests.exceptions.ReadTimeout, requests.exceptions.ConnectionError) as e:
            timed_out = True
            # Force kill
            try:
                container.kill()
            except Exception:
                pass
            exit_code = -1

        duration_ms = int((time.monotonic() - start) * 1000)

        # Capture logs
        stdout_log = ""
        stderr_log = ""
        try:
            stdout_log = container.logs(stdout=True, stderr=False).decode(errors="replace")
        except Exception:
            pass
        try:
            stderr_log = container.logs(stdout=False, stderr=True).decode(errors="replace")
        except Exception:
            pass

        # Parse structured output from stdout (if in JSON format)
        result = self._parse_test_output(
            stdout_log, stderr_log, exit_code, duration_ms, timed_out,
            language=language, framework=framework,
        )
        return result

    def _parse_test_output(
        self,
        stdout: str,
        stderr: str,
        exit_code: int,
        duration_ms: int,
        timed_out: bool,
        language: str = "",
        framework: str = "",
    ) -> TestResult:
        """Parse test output into structured TestResult.

        Tries structured parsers first (via ParserFactory), then falls back
        to inline regex-based parsing.  The ParserFactory produces richer
        OutputSchema-compatible results with individual test entries.
        """
        # 1. Try structured parsers (language/framework aware)
        parser = self._parser_factory.get_parser(
            language=language, framework=framework,
            stdout=stdout, stderr=stderr,
        )
        if parser:
            schema = parser.parse(
                stdout, stderr, exit_code, duration_ms, timed_out,
            )
            return TestResult(
                passed=schema.passed,
                failed=schema.failed,
                skipped=schema.skipped,
                errors=schema.errors,
                total=schema.total,
                exit_code=exit_code,
                duration_ms=duration_ms,
                stdout_log=stdout,
                stderr_log=stderr,
                timed_out=schema.status == "error" or timed_out,
                error_message=None if schema.status in ("pass", "fail", "skipped") else schema.status,
            )

        # 2. Try to find and parse JSON report block (framework-agnostic)
        # Combine for parsing purposes only (some runners output to stderr)
        combined = stdout + "\n" + stderr

        json_result = self._extract_json_report(stdout)
        if json_result:
            return json_result
        json_result = self._extract_json_report(stderr)
        if json_result:
            return json_result

        # Try pytest-style output
        result = self._parse_pytest_output(combined, stderr, exit_code, duration_ms)
        if result:
            return result

        # Try jest-style output
        result = self._parse_jest_output(combined, stderr, exit_code, duration_ms)
        if result:
            return result

        # Try Maven/JUnit output
        result = self._parse_maven_output(combined, stderr, exit_code, duration_ms)
        if result:
            return result

        # Fallback: return raw output with exit code
        return TestResult(
            exit_code=exit_code,
            duration_ms=duration_ms,
            stdout_log=stdout,
            stderr_log=stderr,
            timed_out=timed_out,
            error_message="Could not parse structured test output" if exit_code != 0 else None,
        )

    def _extract_json_report(self, stdout: str) -> TestResult | None:
        """Extract JSON test report embedded in stdout between markers."""
        # Try to find JSON between REPORT_START and REPORT_END markers
        start_marker = "===TESTICULUM_JSON_REPORT_START==="
        end_marker = "===TESTICULUM_JSON_REPORT_END==="
        if start_marker in stdout and end_marker in stdout:
            try:
                start = stdout.index(start_marker) + len(start_marker)
                end = stdout.index(end_marker, start)
                report = json.loads(stdout[start:end].strip())
                return TestResult(
                    passed=report.get("passed", 0),
                    failed=report.get("failed", 0),
                    skipped=report.get("skipped", 0),
                    errors=report.get("errors", 0),
                    total=report.get("total", 0),
                    exit_code=report.get("exit_code", 0),
                    duration_ms=report.get("duration_ms", 0),
                    stdout_log=stdout,
                    stderr_log=report.get("stderr_log", ""),
                    failures=report.get("failures", []),
                    timed_out=report.get("timed_out", False),
                    error_message=report.get("error_message"),
                )
            except (ValueError, json.JSONDecodeError):
                pass

        # Try raw JSON (entire stdout is JSON)
        # Useful for programmatic runners that output JSON directly
        if stdout.strip().startswith("{"):
            try:
                report = json.loads(stdout.strip())
                if "passed" in report or "total" in report:
                    return TestResult(
                        passed=report.get("passed", 0),
                        failed=report.get("failed", 0),
                        skipped=report.get("skipped", 0),
                        errors=report.get("errors", 0),
                        total=report.get("total", 0),
                        exit_code=report.get("exit_code", report.get("exitCode", 0)),
                        duration_ms=report.get("duration_ms", report.get("durationMs", 0)),
                        stdout_log=stdout,
                        stderr_log=report.get("stderr", report.get("stderr_log", "")),
                        failures=report.get("failures", []),
                        timed_out=report.get("timed_out", report.get("timedOut", False)),
                        error_message=report.get("error_message", report.get("errorMessage")),
                    )
            except (json.JSONDecodeError, AttributeError):
                pass
        return None

    def _parse_pytest_output(
        self, stdout: str, stderr: str,
        exit_code: int, duration_ms: int,
    ) -> TestResult | None:
        """Parse pytest summary line from output.

        Handles all summary formats:
          - "3 passed in 0.05s"
          - "1 failed, 6 passed, 1 skipped in 0.15s"
          - "6 passed, 1 failed, 1 skipped in 0.15s"
          - "2 errors in 1.00s"
        """
        import re
        if "in " not in stdout:
            return None

        # Extract all counts: X passed, Y failed, Z skipped, W errors
        def _extract(prefix: str) -> int:
            m = re.search(rf"(\d+)\s+{re.escape(prefix)}", stdout)
            return int(m.group(1)) if m else 0

        if "passed" in stdout or "failed" in stdout or "error" in stdout:
            # Check for summary line pattern first
            summary_line = re.search(
                r"==+\s+(.+?)\s+in\s+[\d.]+s\s*==+", stdout
            )
            if not summary_line:
                # Try without === markers
                summary_line = re.search(
                    r"(.+?)\s+in\s+[\d.]+s", stdout
                )
            if summary_line:
                passed = _extract("passed")
                failed = _extract("failed")
                skipped = _extract("skipped")
                errors = _extract("errors")
                total = passed + failed + skipped + errors
                if total > 0 or passed > 0 or failed > 0:
                    return TestResult(
                        passed=passed, failed=failed, skipped=skipped,
                        errors=errors, total=total,
                        exit_code=exit_code, duration_ms=duration_ms,
                        stdout_log=stdout, stderr_log=stderr,
                    )
        return None

    def _parse_jest_output(
        self, stdout: str, stderr: str,
        exit_code: int, duration_ms: int,
    ) -> TestResult | None:
        """Parse Jest summary line from output."""
        import re
        # Jest prints: "Tests: N failed, M passed, T total"
        pattern = r"Tests:\s+(?:\d+\s+failed,\s+)?(?:\d+\s+passed,\s+)?(\d+)\s+total"
        if "Tests:" in stdout:
            match = re.search(pattern, stdout)
            if match:
                total = int(match.group(1))
                # Extract failed count
                failed_match = re.search(r"(\d+)\s+failed", stdout)
                failed = int(failed_match.group(1)) if failed_match else 0
                # Extract passed count
                passed_match = re.search(r"(\d+)\s+passed", stdout)
                passed = int(passed_match.group(1)) if passed_match else 0
                # Extract skipped
                skipped_match = re.search(r"(\d+)\s+(?:skipped|pending)", stdout)
                skipped = int(skipped_match.group(1)) if skipped_match else 0
                return TestResult(
                    passed=passed, failed=failed, skipped=skipped,
                    errors=0, total=total,
                    exit_code=exit_code, duration_ms=duration_ms,
                    stdout_log=stdout, stderr_log=stderr,
                )
        return None

    def _parse_maven_output(
        self, stdout: str, stderr: str,
        exit_code: int, duration_ms: int,
    ) -> TestResult | None:
        """Parse Maven surefire summary line."""
        import re
        # "Tests run: N, Failures: M, Errors: E, Skipped: S"
        pattern = r"Tests run:\s*(\d+),\s*Failures:\s*(\d+),\s*Errors:\s*(\d+),\s*Skipped:\s*(\d+)"
        match = re.search(pattern, stdout)
        if match:
            total = int(match.group(1))
            failures = int(match.group(2))
            errors = int(match.group(3))
            skipped = int(match.group(4))
            passed = total - failures - errors - skipped
            return TestResult(
                passed=passed, failed=failures, skipped=skipped,
                errors=errors, total=total,
                exit_code=exit_code, duration_ms=duration_ms,
                stdout_log=stdout, stderr_log=stderr,
            )
        return None

    async def _cleanup_container(
        self, container: docker.models.containers.Container,
    ) -> None:
        """Stop and remove a container."""
        try:
            container.stop(timeout=3)
        except Exception:
            pass
        try:
            container.remove(force=True, v=True)
        except Exception:
            pass

    async def cleanup_project(self, project_dir: str) -> None:
        """Remove a temp project directory."""
        try:
            await asyncio.get_event_loop().run_in_executor(
                None, lambda: shutil.rmtree(project_dir, ignore_errors=True)
            )
        except Exception:
            pass


# ── Run Manager ─────────────────────────────────────────────────────────────

class RunManager:
    """Manages all test runs: queue, track, GC."""

    def __init__(self, runner: TestRunner | None = None):
        self.runner = runner or TestRunner()
        self._runs: dict[str, Run] = {}
        self._lock = asyncio.Lock()

    async def submit(
        self,
        project_source: str,
        command: str | None = None,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        environment: dict[str, str] | None = None,
        run_id: str | None = None,
        working_directory: str | None = None,
    ) -> Run:
        """Submit and immediately execute a test run."""
        run_id = run_id or uuid.uuid4().hex[:12]
        run = Run(run_id=run_id, status=STATUS_QUEUED)
        self._runs[run_id] = run

        # Execute (could be backgrounded — for now, synchronous within async)
        try:
            result = await self.runner.run(
                project_source=project_source,
                command=command,
                timeout_seconds=timeout_seconds,
                environment=environment,
                run_id=run_id,
                working_directory=working_directory,
            )
            # Merge result back into our tracking
            self._runs[run_id] = result
            return result
        except Exception as e:
            run.status = STATUS_ERROR
            run.error = f"{type(e).__name__}: {e}"
            run.completed_at = time.time()
            return run

    async def submit_async(
        self,
        project_source: str,
        command: str | None = None,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        environment: dict[str, str] | None = None,
        working_directory: str | None = None,
    ) -> str:
        """Submit a test run for async execution. Returns run_id immediately."""
        run_id = uuid.uuid4().hex[:12]

        async def _execute():
            try:
                result = await self.runner.run(
                    project_source=project_source,
                    command=command,
                    timeout_seconds=timeout_seconds,
                    environment=environment,
                    run_id=run_id,
                    working_directory=working_directory,
                )
                self._runs[run_id] = result
            except Exception as e:
                run = self._runs.get(run_id, Run(run_id=run_id))
                run.status = STATUS_ERROR
                run.error = f"{type(e).__name__}: {e}"
                run.completed_at = time.time()
                self._runs[run_id] = run

        run = Run(run_id=run_id, status=STATUS_QUEUED)
        self._runs[run_id] = run
        asyncio.create_task(_execute())
        return run_id

    def get_run(self, run_id: str) -> Run | None:
        return self._runs.get(run_id)

    def list_runs(
        self,
        limit: int = 50,
        status_filter: str | None = None,
    ) -> list[Run]:
        runs = list(self._runs.values())
        if status_filter:
            runs = [r for r in runs if r.status == status_filter]
        runs.sort(key=lambda r: r.created_at, reverse=True)
        return runs[:limit]

    async def cancel(self, run_id: str) -> bool:
        """Cancel a queued or running test run."""
        run = self._runs.get(run_id)
        if run is None:
            return False
        if run.status in (STATUS_QUEUED, STATUS_RUNNING):
            run.status = STATUS_CANCELLED
            run.completed_at = time.time()
            # Cleanup container if running
            if run.container_id:
                try:
                    client = DockerClientManager.get()
                    container = client.containers.get(run.container_id)
                    container.kill()
                    container.remove(force=True)
                except Exception:
                    pass
            # Cleanup project dir
            if run.project_dir and os.path.isdir(run.project_dir):
                await self.runner.cleanup_project(run.project_dir)
            return True
        return False

    async def gc(self, max_age_days: int = CLEANUP_GRACE_DAYS) -> int:
        """Garbage collect old completed runs and their temp dirs."""
        now = time.time()
        deadline = now - (max_age_days * 86400)
        to_remove: list[str] = []
        for run_id, run in self._runs.items():
            if run.completed_at and run.completed_at < deadline:
                to_remove.append(run_id)
                # Cleanup project dir
                if run.project_dir and os.path.isdir(run.project_dir):
                    await self.runner.cleanup_project(run.project_dir)

        for run_id in to_remove:
            del self._runs[run_id]
        return len(to_remove)
