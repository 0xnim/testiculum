"""
Integration tests for testiculum daemon.

These tests require:
1. Docker daemon running
2. testiculum-runner image built

Marked with @pytest.mark.integration to allow filtering.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import socket
import subprocess
import time
from pathlib import Path

import aiohttp
import docker
import pytest
import pytest_asyncio

from test_runner import TestResult, TestRunner, RunManager
from daemon import create_app, run_server

# Test that can run without Docker (language detection, output parsing)
# is in test_unit.py

# ── Helpers ─────────────────────────────────────────────────────────────────

PROJECTS_DIR = Path(__file__).resolve().parent.parent / "sample_projects"
HERE = Path(__file__).resolve().parent


def docker_available() -> bool:
    """Check if Docker daemon is reachable."""
    try:
        client = docker.from_env()
        client.ping()
        return True
    except Exception:
        return False


async def wait_for_http(url: str, timeout: int = 10) -> bool:
    """Wait for an HTTP endpoint to respond."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=2)):
                    return True
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            await asyncio.sleep(0.3)
    return False


# ── Docker-based Integration Tests ──────────────────────────────────────────

@pytest.mark.skipif(not docker_available(), reason="Docker not available")
class TestConfigAwareExecution:
    """Verify per-project config (testiculum.yaml) is loaded and applied."""

    @pytest.mark.asyncio
    async def test_config_overrides_command(self):
        """Config file's test_command should override auto-detection."""
        import tempfile
        import shutil
        tmpdir = tempfile.mkdtemp(prefix="testiculum-config-")
        try:
            # Create a basic Python project
            (Path(tmpdir) / "pytest.ini").write_text("[pytest]\n")
            (Path(tmpdir) / "test_math.py").write_text(
                "def test_add(): assert 1 + 1 == 2\n"
                "def test_sub(): assert 2 - 1 == 1\n"
            )
            # Add config with a custom marker that proves it was used
            (Path(tmpdir) / "testiculum.yaml").write_text(
                "test_command: echo 'CONFIG_WAS_LOADED' && python3 -m pytest -v\n"
            )
            runner = TestRunner(runner_image="testiculum-runner:latest")
            run = await runner.run(
                project_source=tmpdir,
                timeout_seconds=30,
            )
            assert run.result is not None
            assert "CONFIG_WAS_LOADED" in run.result.stdout_log, \
                f"Config command was not used. stdout: {run.result.stdout_log[:500]}"
            assert run.result.total > 0
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_config_working_directory(self):
        """Config's working_directory should limit scope."""
        import tempfile
        import shutil
        tmpdir = tempfile.mkdtemp(prefix="testiculum-workdir-")
        try:
            # Root-level test (should NOT run due to workdir)
            (Path(tmpdir) / "test_root.py").write_text(
                "def test_root_only(): pass\n"
            )
            # Subdir with tests
            subdir = Path(tmpdir) / "tests"
            subdir.mkdir()
            (subdir / "test_sub.py").write_text(
                "def test_sub_only(): assert True\n"
            )
            (Path(tmpdir) / "pytest.ini").write_text("[pytest]\n")
            (Path(tmpdir) / "testiculum.yaml").write_text(
                "working_directory: tests/\n"
            )

            runner = TestRunner(runner_image="testiculum-runner:latest")
            run = await runner.run(
                project_source=tmpdir,
                timeout_seconds=30,
            )
            assert run.result is not None
            assert run.result.total == 1, \
                f"Expected 1 test (subdir only), got {run.result.total}. " \
                f"stdout: {run.result.stdout_log[:500]}"
            assert run.result.passed == 1
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_config_environment_vars(self):
        """Config file environment vars should be passed to container."""
        import tempfile
        import shutil
        tmpdir = tempfile.mkdtemp(prefix="testiculum-envcfg-")
        try:
            (Path(tmpdir) / "test_env_cfg.py").write_text(
                "import os\n"
                "def test_env_cfg():\n"
                '    assert os.environ.get("CONFIG_VAR") == "from_config"\n'
            )
            (Path(tmpdir) / "pytest.ini").write_text("[pytest]\n")
            (Path(tmpdir) / "testiculum.yaml").write_text(
                "environment:\n"
                "  CONFIG_VAR: from_config\n"
            )

            runner = TestRunner(runner_image="testiculum-runner:latest")
            run = await runner.run(
                project_source=tmpdir,
                timeout_seconds=30,
            )
            assert run.result is not None
            assert run.result.success, \
                f"Config env test failed: {run.result.stderr_log[:500]}"
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_env_override_takes_precedence(self):
        """Env var should override config file's test_command."""
        import tempfile
        import shutil
        import os
        tmpdir = tempfile.mkdtemp(prefix="testiculum-override-")
        try:
            (Path(tmpdir) / "test_override.py").write_text(
                "def test_override(): assert True\n"
            )
            (Path(tmpdir) / "pytest.ini").write_text("[pytest]\n")
            (Path(tmpdir) / "testiculum.yaml").write_text(
                "test_command: echo 'FROM_CONFIG' && python3 -m pytest -v\n"
            )
            os.environ["TESTICULUM_TEST_COMMAND"] = "echo 'FROM_ENV' && python3 -m pytest test_override.py -v"
            try:
                runner = TestRunner(runner_image="testiculum-runner:latest")
                run = await runner.run(
                    project_source=tmpdir,
                    timeout_seconds=30,
                )
                assert run.result is not None
                assert "FROM_ENV" in run.result.stdout_log, \
                    f"Expected env override, got: {run.result.stdout_log[:500]}"
                assert "FROM_CONFIG" not in run.result.stdout_log
            finally:
                del os.environ["TESTICULUM_TEST_COMMAND"]
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_placeholder_substitution(self):
        """Config command with {language} placeholder should work."""
        import tempfile
        import shutil
        tmpdir = tempfile.mkdtemp(prefix="testiculum-placeholder-")
        try:
            (Path(tmpdir) / "test_pl.py").write_text(
                "def test_placeholder(): assert True\n"
            )
            (Path(tmpdir) / "pytest.ini").write_text("[pytest]\n")
            # Use {language} placeholder in the command to prove substitution
            (Path(tmpdir) / "testiculum.yaml").write_text(
                "test_command: echo 'LANG={language}' && python3 -m pytest -v\n"
            )

            runner = TestRunner(runner_image="testiculum-runner:latest")
            run = await runner.run(
                project_source=tmpdir,
                timeout_seconds=30,
            )
            assert run.result is not None
            assert "LANG=python" in run.result.stdout_log, \
                f"Expected 'LANG=python' in stdout: {run.result.stdout_log[:500]}"
            assert run.result.passed > 0
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_no_config_falls_back_to_auto_detection(self):
        """Without a config file, auto-detection should work as before."""
        import tempfile
        import shutil
        tmpdir = tempfile.mkdtemp(prefix="testiculum-noconfig-")
        try:
            (Path(tmpdir) / "test_auto.py").write_text(
                "def test_auto(): assert 1 + 1 == 2\n"
                "def test_auto2(): assert 2 * 3 == 6\n"
            )
            (Path(tmpdir) / "pytest.ini").write_text("[pytest]\n")

            runner = TestRunner(runner_image="testiculum-runner:latest")
            run = await runner.run(
                project_source=tmpdir,
                timeout_seconds=30,
            )
            assert run.result is not None
            assert run.result.total == 2
            assert run.result.passed == 2
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


@pytest.mark.skipif(not docker_available(), reason="Docker not available")
class TestDockerExecution:
    """Verify actual Docker container spawning."""

    @pytest.mark.asyncio
    async def test_run_python_sample(self):
        runner = TestRunner(runner_image="testiculum-runner:latest")
        project_path = str(PROJECTS_DIR / "python-sample")
        run = await runner.run(
            project_source=project_path,
            timeout_seconds=120,
        )
        assert run.result is not None
        assert run.result.total > 0, "Should have found and run tests"
        assert run.status in ("completed", "timeout")
        assert run.result.exit_code == 1  # 1 failure by design

    @pytest.mark.asyncio
    async def test_run_javascript_sample(self):
        runner = TestRunner(runner_image="testiculum-runner:latest")
        project_path = str(PROJECTS_DIR / "javascript-sample")
        run = await runner.run(
            project_source=project_path,
            timeout_seconds=120,
        )
        assert run.result is not None
        assert run.result.total > 0, "Should have found and run tests"
        assert run.result.exit_code == 1  # 1 failure by design

    @pytest.mark.asyncio
    async def test_run_java_sample(self):
        runner = TestRunner(runner_image="testiculum-runner:latest")
        project_path = str(PROJECTS_DIR / "java-sample")
        run = await runner.run(
            project_source=project_path,
            timeout_seconds=180,  # Maven needs more time
        )
        assert run.result is not None
        assert run.result.total > 0, "Should have found and run tests"

    @pytest.mark.asyncio
    async def test_run_timeout(self):
        """Verify timeout handling with a deliberately slow test."""
        import tempfile
        tmpdir = tempfile.mkdtemp(prefix="testiculum-timeout-")
        try:
            (Path(tmpdir) / "test_slow.py").write_text(
                "import time\ndef test_slow():\n    time.sleep(30)\n"
            )
            (Path(tmpdir) / "pytest.ini").write_text("[pytest]\n")
            runner = TestRunner(runner_image="testiculum-runner:latest")
            run = await runner.run(
                project_source=tmpdir,
                command="python3 -m pytest test_slow.py -v",
                timeout_seconds=5,  # Much shorter than the test sleep
            )
            assert run.result is not None
            assert run.result.timed_out, f"Expected timed_out, got {run.status}: {run.result.error_message}"
        finally:
            import shutil
            shutil.rmtree(tmpdir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_run_with_env_overrides(self):
        """Verify environment variable passthrough."""
        import tempfile
        tmpdir = tempfile.mkdtemp(prefix="testiculum-env-")
        try:
            (Path(tmpdir) / "test_env.py").write_text(
                "import os\n"
                "def test_env():\n"
                '    assert os.environ.get("MY_CUSTOM_VAR") == "hello_world"\n'
            )
            (Path(tmpdir) / "pytest.ini").write_text("[pytest]\n")
            runner = TestRunner(runner_image="testiculum-runner:latest")
            run = await runner.run(
                project_source=tmpdir,
                command="python3 -m pytest test_env.py -v",
                timeout_seconds=30,
                environment={"MY_CUSTOM_VAR": "hello_world"},
            )
            assert run.result is not None
            assert run.result.success, f"Env test failed: {run.result.stderr_log[:500]}"
        finally:
            import shutil
            shutil.rmtree(tmpdir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_git_repo_clone_fails_gracefully(self):
        """Verify handling of invalid git URLs."""
        runner = TestRunner(runner_image="testiculum-runner:latest")
        run = await runner.run(
            project_source="https://github.com/this-repo-does-not-exist-12345/test",
            timeout_seconds=30,
        )
        assert run.status in ("error", "timeout")
        assert run.error is not None

    @pytest.mark.asyncio
    async def test_run_with_custom_command(self):
        """Verify custom command override."""
        import tempfile
        tmpdir = tempfile.mkdtemp(prefix="testiculum-custom-")
        try:
            (Path(tmpdir) / "run_tests.sh").write_text(
                "#!/bin/bash\necho 'CUSTOM RUNNER: OK'\nexit 0\n"
            )
            os.chmod(Path(tmpdir) / "run_tests.sh", 0o755)
            runner = TestRunner(runner_image="testiculum-runner:latest")
            run = await runner.run(
                project_source=tmpdir,
                command="bash run_tests.sh",
                timeout_seconds=30,
            )
            assert run.result is not None
            assert "CUSTOM RUNNER" in run.result.stdout_log
        finally:
            import shutil
            shutil.rmtree(tmpdir, ignore_errors=True)


# ── HTTP API Tests ──────────────────────────────────────────────────────────

@pytest.mark.skipif(not docker_available(), reason="Docker not available")
class TestHTTPAPI:
    """Verify the daemon's HTTP API."""

    @pytest_asyncio.fixture(autouse=True)
    async def setup_teardown(self):
        """Start a local daemon instance for testing."""
        self.manager = RunManager(
            TestRunner(runner_image="testiculum-runner:latest")
        )
        app = create_app(run_manager=self.manager)
        self.runner_inst = aiohttp.web.AppRunner(app)
        await self.runner_inst.setup()

        # Find a free port
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("", 0))
            self.port = s.getsockname()[1]

        self.site = aiohttp.web.TCPSite(self.runner_inst, "127.0.0.1", self.port)
        await self.site.start()
        self.base_url = f"http://127.0.0.1:{self.port}"

        yield

        await self.site.stop()
        await self.runner_inst.cleanup()

    async def _post(self, path: str, data: dict) -> dict:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{self.base_url}{path}",
                json=data,
            ) as resp:
                return await resp.json()

    async def _get(self, path: str) -> dict:
        async with aiohttp.ClientSession() as session:
            async with session.get(f"{self.base_url}{path}") as resp:
                return await resp.json()

    @pytest.mark.asyncio
    async def test_health_endpoint(self):
        resp = await self._get("/api/v1/health")
        assert resp["status"] == "ok"
        assert resp["service"] == "testiculum-daemon"

    @pytest.mark.asyncio
    async def test_submit_missing_project(self):
        resp = await self._post("/api/v1/test", {})
        assert "error" in resp
        assert "Missing" in resp["error"]

    @pytest.mark.asyncio
    async def test_submit_invalid_json(self):
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{self.base_url}/api/v1/test",
                data=b"not-json",
                headers={"Content-Type": "application/json"},
            ) as resp:
                assert resp.status == 400
                body = await resp.json()
                assert "error" in body

    @pytest.mark.asyncio
    async def test_submit_and_run_python(self):
        """Full end-to-end: submit Python project, get results."""
        resp = await self._post("/api/v1/test", {
            "project": str(PROJECTS_DIR / "python-sample"),
        })
        assert resp["status"] in ("completed", "timeout", "error")
        if resp["status"] == "completed":
            assert resp["result"]["total"] > 0
            assert resp["result"]["failed"] > 0  # there's an intentional failure
            assert resp["result"]["passed"] > 0

    @pytest.mark.asyncio
    async def test_submit_async(self):
        """Submit async, then poll for result."""
        resp = await self._post("/api/v1/test", {
            "project": str(PROJECTS_DIR / "python-sample"),
            "async": True,
        })
        assert resp["status"] == "accepted"
        assert "run_id" in resp

        # Poll for completion
        run_id = resp["run_id"]
        deadline = time.time() + 60
        while time.time() < deadline:
            status_resp = await self._get(f"/api/v1/test/{run_id}")
            if status_resp["status"] in ("completed", "timeout", "error"):
                break
            await asyncio.sleep(1)

        assert status_resp["status"] in ("completed", "timeout", "error")
        if status_resp["status"] == "completed":
            assert status_resp["result"]["total"] > 0

    @pytest.mark.asyncio
    async def test_list_runs(self):
        resp = await self._get("/api/v1/test")
        assert "runs" in resp
        assert isinstance(resp["runs"], list)

    @pytest.mark.asyncio
    async def test_cancel_nonexistent(self):
        async with aiohttp.ClientSession() as session:
            async with session.delete(
                f"{self.base_url}/api/v1/test/nonexistent"
            ) as resp:
                assert resp.status == 404

    @pytest.mark.asyncio
    async def test_gc(self):
        resp = await self._post("/api/v1/gc", {})
        assert resp["status"] == "ok"
        assert isinstance(resp["gc_removed"], int)

    @pytest.mark.asyncio
    async def test_run_status_not_found(self):
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{self.base_url}/api/v1/test/does_not_exist"
            ) as resp:
                assert resp.status == 404


# ── RunManager Tests ────────────────────────────────────────────────────────

class TestRunManager:
    """Verify RunManager behavior (no Docker needed)."""

    @pytest.mark.asyncio
    async def test_submit_and_get(self):
        """Basic submit + retrieve, using the mock runner."""
        manager = RunManager()
        run = await manager.submit(
            project_source="/nonexistent",
            timeout_seconds=5,
        )
        assert run.run_id is not None
        assert len(run.run_id) == 12

        # Retrieve
        retrieved = manager.get_run(run.run_id)
        assert retrieved is not None
        assert retrieved.run_id == run.run_id

    @pytest.mark.asyncio
    async def test_list_empty(self):
        manager = RunManager()
        runs = manager.list_runs()
        assert isinstance(runs, list)

    @pytest.mark.asyncio
    async def test_cancel_nonexistent(self):
        manager = RunManager()
        result = await manager.cancel("nonexistent")
        assert result is False

    @pytest.mark.asyncio
    async def test_gc_empty(self):
        manager = RunManager()
        count = await manager.gc(max_age_days=0)
        assert count == 0
