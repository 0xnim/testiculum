#!/usr/bin/env python3
"""
testiculum-daemon — Docker-based test execution daemon.

Listens for test run requests over HTTP, spawns Docker containers with
volume-mounted project code, and returns structured test results.

Usage:
    # Start daemon
    python daemon.py [--port 8080] [--socket /tmp/testiculum.sock]

    # Submit a test run
    curl -X POST http://localhost:8080/api/v1/test \\
        -H 'Content-Type: application/json' \\
        -d '{"project": "/path/to/project"}'

    # Check status
    curl http://localhost:8080/api/v1/test/<run_id>

    # Status check
    curl http://localhost:8080/api/v1/health
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import signal
import sys
from pathlib import Path

from aiohttp import web

from output_schema import OutputSchema, derive_overall_status, now_iso
from test_runner import (
    DEFAULT_TIMEOUT_SECONDS,
    RUNNER_IMAGE_DEFAULT,
    STATUS_COMPLETED,
    STATUS_ERROR,
    STATUS_TIMEOUT,
    DockerClientManager,
    RunManager,
    TestRunner,
)

logger = logging.getLogger("testiculum.daemon")


# ── HTTP Handlers ───────────────────────────────────────────────────────────

class DaemonHandler:
    """HTTP request handlers for the testiculum daemon."""

    def __init__(self, run_manager: RunManager, runner_image: str):
        self.manager = run_manager
        self.runner_image = runner_image

    async def handle_health(self, request: web.Request) -> web.Response:
        """Health check endpoint."""
        return web.json_response({
            "status": "ok",
            "service": "testiculum-daemon",
            "version": "1.0.0",
            "runner_image": self.runner_image,
            "active_runs": sum(
                1 for r in self.manager._runs.values()
                if r.status == "running"
            ),
        })

    async def handle_submit(self, request: web.Request) -> web.Response:
        """Submit a new test run.

        Request body (JSON):
        {
            "project": "/path/to/project" | "git://github.com/...",
            "command": "pytest -v",           # optional, auto-detected
            "timeout": 300,                    # optional, seconds
            "async": false,                    # default: synchronous wait
            "environment": {"KEY": "VALUE"},   # optional, extra env vars
            "workdir": "tests/",               # optional, relative workdir
            "config_discovery": true            # optional, default: true
        }
        """
        try:
            body = await request.json()
        except json.JSONDecodeError:
            return web.json_response(
                {"error": "Invalid JSON body"}, status=400
            )

        project_source = body.get("project")
        if not project_source:
            return web.json_response(
                {"error": "Missing required field: 'project'"},
                status=400,
            )

        command = body.get("command")
        timeout = body.get("timeout", DEFAULT_TIMEOUT_SECONDS)
        is_async = body.get("async", False)
        environment = body.get("environment") or {}
        working_directory = body.get("workdir")

        if is_async:
            # Async mode: return run_id immediately, result available on GET
            run_id = await self.manager.submit_async(
                project_source=project_source,
                command=command,
                timeout_seconds=timeout,
                environment=environment,
                working_directory=working_directory,
            )
            run = self.manager.get_run(run_id)
            return web.json_response({
                "status": "accepted",
                "run_id": run_id,
                "result_url": f"/api/v1/test/{run_id}",
            }, status=202)
        else:
            # Sync mode: wait for completion (daemon waits, not the client)
            run = await self.manager.submit(
                project_source=project_source,
                command=command,
                timeout_seconds=timeout,
                environment=environment,
                working_directory=working_directory,
            )
            return self._run_response(run)

    async def handle_status(self, request: web.Request) -> web.Response:
        """Get the status/result of a test run."""
        run_id = request.match_info.get("run_id")
        run = self.manager.get_run(run_id)
        if run is None:
            return web.json_response(
                {"error": f"Run '{run_id}' not found"}, status=404
            )
        return self._run_response(run)

    async def handle_list(self, request: web.Request) -> web.Response:
        """List recent test runs."""
        limit = int(request.query.get("limit", 50))
        status_filter = request.query.get("status")

        runs = self.manager.list_runs(
            limit=limit, status_filter=status_filter
        )
        return web.json_response({
            "runs": [
                {
                    "run_id": r.run_id,
                    "status": r.status,
                    "language": r.language_info.language if r.language_info else None,
                    "framework": r.language_info.framework if r.language_info else None,
                    "created_at": r.created_at,
                    "completed_at": r.completed_at,
                    "result_summary": {
                        "passed": r.result.passed if r.result else 0,
                        "failed": r.result.failed if r.result else 0,
                        "total": r.result.total if r.result else 0,
                        "duration_ms": r.result.duration_ms if r.result else 0,
                    } if r.result else None,
                    "error": r.error,
                }
                for r in runs
            ],
            "total": len(runs),
        })

    async def handle_cancel(self, request: web.Request) -> web.Response:
        """Cancel a queued or running test run."""
        run_id = request.match_info.get("run_id")
        cancelled = await self.manager.cancel(run_id)
        if cancelled:
            return web.json_response({
                "status": "cancelled",
                "run_id": run_id,
            })
        run = self.manager.get_run(run_id)
        if run is None:
            return web.json_response(
                {"error": f"Run '{run_id}' not found"}, status=404
            )
        return web.json_response({
            "status": "already_completed",
            "run_id": run_id,
            "current_status": run.status,
        })

    async def handle_gc(self, request: web.Request) -> web.Response:
        """Trigger garbage collection of old completed runs."""
        max_age_days = int(request.query.get("max_age_days", 1))
        removed = await self.manager.gc(max_age_days=max_age_days)
        return web.json_response({
            "status": "ok",
            "gc_removed": removed,
            "max_age_days": max_age_days,
        })

    def _run_response(self, run) -> web.Response:
        """Build JSON response for a run."""
        return web.json_response({
            "run_id": run.run_id,
            "status": run.status,
            "created_at": run.created_at,
            "started_at": run.started_at,
            "completed_at": run.completed_at,
            "project_source": run.project_source,
            "command": run.command,
            "language": {
                "language": run.language_info.language,
                "framework": run.language_info.framework,
                "adapter_name": run.language_info.adapter_name,
                "config_files": run.language_info.config_files,
                "detections": run.language_info.detections,
            } if run.language_info else None,
            "result": run.result.to_dict() if run.result else None,
            "error": run.error,
        })

    @staticmethod
    def _result_to_output_schema(run) -> dict | None:
        """Convert a run's result to OutputSchema format."""
        if not run.result:
            return None
        schema = OutputSchema(
            status=derive_overall_status(
                run.result.passed, run.result.failed,
                run.result.errors, run.result.skipped,
            ),
            total=run.result.total,
            passed=run.result.passed,
            failed=run.result.failed,
            errors=run.result.errors,
            skipped=run.result.skipped,
            started_at=now_iso(),
            finished_at=now_iso(),
            duration_sec=run.result.duration_ms / 1000.0 if run.result.duration_ms else 0.0,
        )
        return schema.to_dict()

    async def handle_results(self, request: web.Request) -> web.Response:
        """Return results in OutputSchema format."""
        run_id = request.match_info.get("run_id")
        run = self.manager.get_run(run_id)
        if run is None:
            return web.json_response(
                {"error": f"Run '{run_id}' not found"}, status=404
            )
        output = self._result_to_output_schema(run)
        if output is None:
            return web.json_response({
                "run_id": run_id,
                "status": run.status,
                "result": None,
            })
        return web.json_response({
            "run_id": run_id,
            "status": run.status,
            "output_schema": output,
        })


# ── Server ──────────────────────────────────────────────────────────────────

def create_app(
    runner_image: str = RUNNER_IMAGE_DEFAULT,
    run_manager: RunManager | None = None,
) -> web.Application:
    """Create and configure the aiohttp web application."""
    manager = run_manager or RunManager(
        TestRunner(runner_image=runner_image)
    )
    handler = DaemonHandler(manager, runner_image)

    app = web.Application()
    app["run_manager"] = manager

    # Routes
    app.router.add_get("/api/v1/health", handler.handle_health)
    app.router.add_post("/api/v1/test", handler.handle_submit)
    app.router.add_get("/api/v1/test", handler.handle_list)
    app.router.add_get("/api/v1/test/{run_id}", handler.handle_status)
    app.router.add_get("/api/v1/test/{run_id}/results", handler.handle_results)
    app.router.add_get("/api/v1/test/{run_id}/results.json", handler.handle_results)
    app.router.add_delete("/api/v1/test/{run_id}", handler.handle_cancel)
    app.router.add_post("/api/v1/gc", handler.handle_gc)

    return app


async def run_server(
    host: str = "0.0.0.0",
    port: int = 8080,
    unix_socket: str | None = None,
    runner_image: str = RUNNER_IMAGE_DEFAULT,
) -> None:
    """Start the aiohttp server."""
    app = create_app(runner_image=runner_image)

    # Check Docker availability
    try:
        client = DockerClientManager.get()
        client.ping()
        logger.info("Docker daemon reachable")
    except Exception as e:
        logger.error(
            "Cannot connect to Docker daemon: %s\n"
            "Make sure Docker is running and the socket is accessible. "
            "When running inside a container, mount /var/run/docker.sock.",
            e,
        )
        sys.exit(1)

    # Check runner image existence
    try:
        client.images.get(runner_image)
        logger.info("Runner image '%s' found locally", runner_image)
    except Exception:
        logger.warning(
            "Runner image '%s' not found locally. "
            "Build it first with: docker build -t %s -f Dockerfile.runner .",
            runner_image, runner_image,
        )

    runner = web.AppRunner(app)
    await runner.setup()

    sites = []

    # HTTP site
    tcp_site = web.TCPSite(runner, host, port)
    await tcp_site.start()
    sites.append(tcp_site)
    logger.info("HTTP server listening on http://%s:%s", host, port)

    # Unix socket site (optional)
    if unix_socket:
        socket_path = Path(unix_socket)
        # Remove stale socket
        if socket_path.exists():
            socket_path.unlink()
        unix_site = web.UnixSite(runner, str(socket_path))
        await unix_site.start()
        sites.append(unix_site)
        # Set permissions so non-root can connect
        socket_path.chmod(0o777)
        logger.info("Unix socket listening on %s", unix_socket)

    # Graceful shutdown
    async def shutdown():
        logger.info("Shutting down...")
        for site in sites:
            await site.stop()
        await runner.cleanup()

    # Handle signals
    loop = asyncio.get_event_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(
                sig,
                lambda: asyncio.create_task(shutdown()),
            )
        except NotImplementedError:
            # Windows
            pass

    # Keep running
    try:
        await asyncio.Event().wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        await shutdown()


# ── CLI ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="testiculum-daemon — Docker-based test execution server",
    )
    parser.add_argument(
        "--port", type=int, default=8080,
        help="HTTP listen port (default: 8080)",
    )
    parser.add_argument(
        "--host", type=str, default="0.0.0.0",
        help="HTTP listen host (default: 0.0.0.0)",
    )
    parser.add_argument(
        "--socket", type=str, default=None,
        help="Unix socket path (optional, in addition to HTTP)",
    )
    parser.add_argument(
        "--runner-image", type=str, default=RUNNER_IMAGE_DEFAULT,
        help=f"Multi-runtime test runner image (default: {RUNNER_IMAGE_DEFAULT})",
    )
    parser.add_argument(
        "--log-level", type=str, default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Log level (default: INFO)",
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    asyncio.run(run_server(
        host=args.host,
        port=args.port,
        unix_socket=args.socket,
        runner_image=args.runner_image,
    ))


if __name__ == "__main__":
    main()
