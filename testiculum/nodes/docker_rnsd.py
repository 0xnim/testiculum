"""
RNS node running inside a Docker container.

Uses testiculum-rnsd image. Communication via `container.attach()`:
JSON commands written to stdin, responses read from stdout via a bg thread.
Announces propagate naturally via AutoInterface over Docker bridge network.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import threading
import uuid
from pathlib import Path

import docker

logger = logging.getLogger(__name__)


class DockerRnsdNode:
    """rnsd node in a Docker container, driven via attach()."""

    def __init__(self, name: str, image: str = "testiculum-rnsd"):
        self.name = name
        self.image = image
        self._container = None
        self._network_name: str | None = None
        self._config_dir: str | None = None
        self._client = docker.from_env()

        # Identity (populated on start)
        self._identity_hex: str | None = None
        self._identity_hash: str | None = None
        self._pub_key: str | None = None
        self._dest_hash_val: str | None = None

        # Attach socket
        self._socket = None
        self._response_queue: list[str] = []
        self._lock = threading.Lock()
        self._reader_thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    @property
    def identity_hex(self) -> str:
        assert self._identity_hex, f"Node '{self.name}' not started"
        return self._identity_hex

    @property
    def identity_hash(self) -> bytes:
        return bytes.fromhex(self.identity_hex)

    @property
    def pub_key(self) -> str:
        assert self._pub_key, f"Node '{self.name}' not started"
        return self._pub_key

    @property
    def dest_hash(self) -> str | None:
        return self._dest_hash_val

    @property
    def endpoint(self) -> str:
        return self.name  # Container name = hostname on Docker network

    # ── Lifecycle ───────────────────────────────────────────────────────

    def _write_config(self, config_dir: str) -> str:
        """Write RNS config with AutoInterface (works over Docker bridge)."""
        config_path = os.path.join(config_dir, "config")
        with open(config_path, "w") as f:
            f.write(
                "[logging]\n"
                "loglevel = 3\n"
                "\n"
                "[reticulum]\n"
                "shared_instance = no\n"
                "enable_transport = Yes\n"
                "\n"
                "[interfaces]\n"
                "  [[AutoInterface]]\n"
                "    type = AutoInterface\n"
                "    enabled = yes\n"
            )
        return config_dir

    async def start(self) -> None:
        """Start the container, exec_run node_runner, wait for ready.

        Uses exec_run with socket=True (docker-py >=7 compatible) instead of
        the removed attach(stdin=True) kwarg pattern.
        """
        # Create per-test network
        self._network_name = f"testiculum-{uuid.uuid4().hex[:8]}"
        try:
            self._client.networks.create(self._network_name, driver="bridge")
        except docker.errors.APIError as e:
            if "already exists" not in str(e):
                raise

        # Create config dir
        self._config_dir = tempfile.mkdtemp(prefix=f"test-{self.name}-")
        self._write_config(self._config_dir)

        # Start container with a no-op command so it stays alive but does not
        # run node_runner as PID 1 (we'll start it via exec_run below).
        self._container = self._client.containers.run(
            image=self.image,
            command=["tail", "-f", "/dev/null"],
            name=f"tst-{self.name}",
            network=self._network_name,
            volumes={self._config_dir: {"bind": "/config", "mode": "rw"}},
            detach=True,
            stdin_open=True,
            remove=True,
        )

        # Use exec_run to start node_runner with stdin=True, socket=True.
        # This works in docker-py >=7 (where attach(stdin=True) was removed)
        # and docker-py <7 alike.
        exec_result = self._container.exec_run(
            cmd="python3 /usr/local/bin/node_runner.py /config",
            stdin=True,
            socket=True,
        )
        self._socket = exec_result.output
        self._stop_event = threading.Event()

        # Start background reader thread
        self._reader_thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._reader_thread.start()

        # Wait for "ready" JSON line
        ready = await self._wait_for_ready(timeout=30)
        self._identity_hex = ready["hexhash"]
        self._identity_hash = ready.get("hash_hex", ready["hexhash"])
        self._pub_key = ready.get("identity_pub_key", "")

        logger.info(
            "Docker rnsd [%s] ready: identity=%s",
            self.name, self._identity_hex,
        )

    def _reader_loop(self) -> None:
        """Read lines from the exec_run socket into a thread-safe queue.

        Uses os.read() on the raw file descriptor for non-blocking reads,
        compatible with the raw socket returned by exec_run(socket=True).
        """
        import os as _os
        import select as _select

        if not self._socket:
            return
        try:
            fd = self._socket.fileno()
            poll = _select.poll()
            poll.register(fd, _select.POLLIN)
            buf = b""
            while not self._stop_event.is_set():
                events = poll.poll(100)  # 100ms timeout for responsiveness
                for ev_fd, _ev in events:
                    if ev_fd != fd:
                        continue
                    chunk = _os.read(fd, 4096)
                    if not chunk:
                        return  # EOF
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        text = line.decode(errors="replace").strip()
                        if text:
                            with self._lock:
                                self._response_queue.append(text)
        except Exception as e:
            logger.debug("[%s] reader stopped: %s", self.name, e)

    async def _wait_for_ready(self, timeout: float = 30.0) -> dict:
        """Poll the response queue for a JSON 'ready' message."""
        import time
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                for i, text in enumerate(self._response_queue):
                    try:
                        data = json.loads(text)
                        if data.get("op") == "ready" or data.get("hexhash"):
                            self._response_queue.pop(i)
                            return data
                    except json.JSONDecodeError:
                        continue
            await asyncio.sleep(0.2)

        # Timeout — dump logs for debug
        stderr = self._container.logs(stdout=False, stderr=True).decode()
        stdout = self._container.logs(stdout=True, stderr=False).decode()
        raise TimeoutError(
            f"Container {self.name} not ready in {timeout}s.\n"
            f"stdout: {stdout[:500]}\nstderr: {stderr[:500]}"
        )

    async def _send_cmd(self, cmd: dict, timeout: float = 30.0) -> dict:
        """Write JSON command via exec socket, wait for next JSON response."""
        if not self._socket:
            raise RuntimeError("Container not started")

        import os as _os
        payload = json.dumps(cmd) + "\n"
        _os.write(self._socket.fileno(), payload.encode())

        # Wait for next JSON line in response queue
        import time
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                for i, text in enumerate(self._response_queue):
                    try:
                        data = json.loads(text)
                        self._response_queue.pop(i)
                        return data
                    except json.JSONDecodeError:
                        continue
            await asyncio.sleep(0.1)

        raise TimeoutError(f"No response from {self.name} in {timeout}s")

    async def stop(self) -> None:
        """Stop and remove the container."""
        self._stop_event.set()
        if self._socket:
            try:
                self._socket.close()
            except Exception:
                pass
            self._socket = None

        if self._container:
            try:
                self._container.stop(timeout=5)
            except Exception:
                try:
                    self._container.kill()
                except Exception:
                    pass
            try:
                self._container.remove()
            except Exception:
                pass
            self._container = None

        # Clean up network
        if self._network_name:
            try:
                net = self._client.networks.get(self._network_name)
                net.remove()
            except Exception:
                pass

        # Clean up temp dir
        if self._config_dir:
            import shutil
            shutil.rmtree(self._config_dir, ignore_errors=True)
            self._config_dir = None

        logger.info("Docker rnsd [%s] stopped", self.name)

    # ── Operations ───────────────────────────────────────────────────────

    async def announce(self, app_name: str = "test") -> dict:
        resp = await self._send_cmd({"op": "announce", "app_name": app_name})
        self._dest_hash_val = resp.get("dest_hash")
        return resp

    async def peer_count(self) -> int:
        resp = await self._send_cmd({"op": "announce_table_size"})
        return resp.get("count", 0)

    async def link_count(self) -> int:
        return 0

    async def has_path(self, target_hex: str) -> bool:
        resp = await self._send_cmd({"op": "has_path", "target": target_hex})
        return resp.get("result", False)

    async def initiate_link(self, target_hex: str) -> dict:
        return await self._send_cmd({
            "op": "initiate_link",
            "target": target_hex,
        })

    async def send_over_link(self, data_hex: str) -> dict:
        return await self._send_cmd({
            "op": "send_over_link",
            "data_hex": data_hex,
        })

    async def recv_poll(self) -> list[str]:
        resp = await self._send_cmd({"op": "recv_poll"})
        return resp.get("messages", [])


# ── Plugin factory ─────────────────────────────────────────────────────────


def create_docker_rnsd_node(name: str, config, **kwargs) -> DockerRnsdNode:
    """Factory for creating a DockerRnsdNode from a NodeConfig.

    Registered as ``impl: docker-rnsd`` in the plugin registry.
    """
    image = kwargs.get("image", "testiculum-rnsd")
    return DockerRnsdNode(name=name or config.name, image=image)
