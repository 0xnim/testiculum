"""
Python RNS node — spawns a subprocess running node_runner.py.

Communicates with the subprocess via JSON-line stdin/stdout protocol.
Also supports creating RNS config files for UDP interfaces with forwarding.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from pathlib import Path

from testiculum.nodes.base import BaseNode

logger = logging.getLogger(__name__)

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent.parent / "scripts"


class RnsNode(BaseNode):
    """A Python RNS node controlled via stdin/stdout JSON protocol."""

    def __init__(
        self,
        name: str,
        listen_port: int,
        forward_port: int | None = None,
        config_dir: str | None = None,
        interface_type: str = "udp",
    ):
        super().__init__(name)
        self.listen_port = listen_port
        self.forward_port = forward_port
        self._config_dir = config_dir
        self._process: asyncio.subprocess.Process | None = None
        self._dest_hash_val: str | None = None
        self._api_port: int | None = None
        self._interface_type = interface_type

    @property
    def endpoint(self) -> str:
        return f"127.0.0.1:{self.listen_port}"

    @property
    def dest_hash(self) -> str | None:
        return self._dest_hash_val

    def _write_rns_config(self, config_dir: str, interface_type: str = "udp") -> str:
        """Write RNS config with UDP or TCP interface."""
        py_dir = os.path.join(config_dir, "python")
        os.makedirs(py_dir, exist_ok=True)

        if interface_type == "tcp_server":
            config = (
                "[logging]\n"
                "loglevel = 3\n"
                "\n"
                "[reticulum]\n"
                "shared_instance = no\n"
                "enable_transport = Yes\n"
                "\n"
                "[interfaces]\n"
                "  [[TCPServerInterface]]\n"
                "    type = TCPServerInterface\n"
                "    enabled = yes\n"
                f"    listen_port = {self.listen_port}\n"
                "    listen_ip = 127.0.0.1\n"
            )
        elif interface_type == "tcp_client":
            assert self.forward_port, "TCP client needs forward_port (server port)"
            config = (
                "[logging]\n"
                "loglevel = 3\n"
                "\n"
                "[reticulum]\n"
                "shared_instance = no\n"
                "enable_transport = Yes\n"
                "\n"
                "[interfaces]\n"
                "  [[TCPClientInterface]]\n"
                "    type = TCPClientInterface\n"
                "    enabled = yes\n"
                f"    target_host = 127.0.0.1\n"
                f"    target_port = {self.forward_port}\n"
            )
        else:
            # UDP with forwarding
            forward = self.forward_port or self.listen_port
            config = (
                "[logging]\n"
                "loglevel = 3\n"
                "\n"
                "[reticulum]\n"
                "shared_instance = no\n"
                "enable_transport = Yes\n"
                "\n"
                "[interfaces]\n"
                "  [[UDPInterface]]\n"
                "    type = UDPInterface\n"
                "    enabled = yes\n"
                f"    listen_port = {self.listen_port}\n"
                "    listen_ip = 127.0.0.1\n"
                f"    forward_port = {forward}\n"
                "    forward_ip = 127.0.0.1\n"
            )

        config_path = os.path.join(py_dir, "config")
        with open(config_path, "w") as f:
            f.write(config)
        return py_dir

    async def start(self) -> None:
        # Create config dir if not provided
        if not self._config_dir:
            self._config_dir = tempfile.mkdtemp(prefix=f"testiculum-{self.name}-")
        py_dir = self._write_rns_config(self._config_dir, self._interface_type)

        # Find node_runner.py script
        runner = _SCRIPTS_DIR / "node_runner.py"
        if not runner.exists():
            # Fallback: maybe we're in the rsticulum repo
            fallback = Path(os.path.expanduser("~/new_internet/tests/testiculum/scripts/node_runner.py"))
            if fallback.exists():
                runner = fallback
            else:
                raise FileNotFoundError(
                    f"node_runner.py not found at {runner} or {fallback}"
                )

        # Spawn Python node with RSTICULUM_UDP_PORT env var for LRPROOF patching
        env = os.environ.copy()
        if self.forward_port:
            env["RSTICULUM_UDP_PORT"] = str(self.forward_port)

        self._process = await asyncio.create_subprocess_exec(
            "python3", str(runner), py_dir,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )

        # Wait for "ready" message
        line = await asyncio.wait_for(
            self._process.stdout.readline(), timeout=30.0
        )
        ready = json.loads(line.decode())
        assert ready.get("op") == "ready", f"Expected ready, got: {ready}"

        self._identity_hex = ready["hexhash"]
        self._identity_hash = ready["hash_hex"]
        self._pub_key = ready["identity_pub_key"]

        logger.info(
            "rnsd [%s] ready: identity=%s port=%d",
            self.name, self._identity_hex, self.listen_port,
        )

        # Drain stderr in background
        self._stderr_task = asyncio.create_task(self._drain_stderr())

    async def _drain_stderr(self) -> None:
        assert self._process and self._process.stderr
        try:
            while True:
                line = await self._process.stderr.readline()
                if not line:
                    break
                text = line.decode().strip()
                if text:
                    logger.debug("[rnsd:%s] %s", self.name, text)
        except Exception:
            pass

    async def _send_cmd(self, cmd: dict) -> dict:
        """Send a JSON command and read one response line."""
        assert self._process and self._process.stdin
        line = json.dumps(cmd) + "\n"
        self._process.stdin.write(line.encode())
        await self._process.stdin.drain()

        raw = await asyncio.wait_for(
            self._process.stdout.readline(), timeout=15.0
        )
        return json.loads(raw.decode())

    async def stop(self) -> None:
        if self._process:
            try:
                await self._send_cmd({"op": "stop"})
            except Exception:
                pass
            try:
                self._process.terminate()
            except ProcessLookupError:
                pass  # process already exited
            try:
                await asyncio.wait_for(self._process.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                try:
                    self._process.kill()
                except ProcessLookupError:
                    pass
                await self._process.wait()
            self._process = None

        if self._config_dir:
            import shutil
            shutil.rmtree(self._config_dir, ignore_errors=True)

        logger.info("rnsd [%s] stopped", self.name)

    # ── Operations ───────────────────────────────────────────────────────

    async def announce(self, app_name: str = "test") -> dict:
        resp = await self._send_cmd({"op": "announce", "app_name": app_name})
        self._dest_hash_val = resp.get("dest_hash")
        return resp

    async def seed_peer(self, peer: "BaseNode") -> dict:
        """Seed this node with a path to *peer* via node_runner's path table injection."""
        return await self._send_cmd({
            "op": "seed_peer",
            "target": peer.identity_hex,
            "endpoint": peer.endpoint,
        })

    async def peer_count(self) -> int:
        # Python node tracks announces; approximate via announce table size
        resp = await self._send_cmd({"op": "announce_table_size"})
        return resp.get("count", 0)

    async def link_count(self) -> int:
        # Return number of active links (approximate via len of links list)
        # We track links internally in node_runner.py
        return 0  # Simplified: node_runner doesn't expose link_count yet

    async def has_path(self, target_hex: str) -> bool:
        resp = await self._send_cmd({"op": "has_path", "target": target_hex})
        return resp.get("result", False)

    async def initiate_link(self, target_hex: str) -> dict:
        return await self._send_cmd({
            "op": "initiate_link",
            "target": target_hex,
        })

    async def send_over_link(self, data_hex: str) -> dict:
        """Send hex-encoded data over the most recent link."""
        return await self._send_cmd({
            "op": "send_over_link",
            "data_hex": data_hex,
        })

    async def recv_poll(self) -> list[str]:
        """Poll for received messages (hex-encoded strings)."""
        resp = await self._send_cmd({"op": "recv_poll"})
        return resp.get("messages", [])
