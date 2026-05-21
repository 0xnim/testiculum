"""
Binary daemon node — spawn any binary that speaks the Reticulum Test Control Protocol.

Any daemon in any language that implements RTCP (13 opcodes over stdin/stdout JSON-line)
can be tested against Python RNS with zero adapter code. Just pass --daemon-binary.

Usage:
    uv run pytest --daemon-binary=./my-daemon --daemon-args="--port 5000" tests/test_interop_rnsd_vs_binary.py -v
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import tempfile
from pathlib import Path

from testiculum.nodes.base import BaseNode
from testiculum.nodes.daemon_node import DaemonNode
from testiculum.transport import stdinout_transport

logger = logging.getLogger(__name__)


class BinaryNode(BaseNode):
    """A generic daemon running any binary that speaks RTCP over stdin/stdout.

    Spawns the binary as a subprocess, wraps it with DaemonNode.
    Config dir is created automatically and passed as the first argument.
    """

    def __init__(
        self,
        name: str,
        binary: str,
        args: list[str] | None = None,
        udp_port: int = 0,
        interface: str = "udp",
        forward_port: int | None = None,
    ):
        super().__init__(name)
        self._binary = binary
        self._args = args or []
        self._udp_port = udp_port
        self._interface = interface
        self._forward_port = forward_port
        self._process: asyncio.subprocess.Process | None = None
        self._daemon: DaemonNode | None = None
        self._tmpdir: str | None = None
        self._stderr_task: asyncio.Task | None = None

    @property
    def endpoint(self) -> str:
        return f"127.0.0.1:{self._udp_port}"

    @property
    def dest_hash(self) -> str | None:
        return self._daemon.dest_hash if self._daemon else None

    async def start(self) -> None:
        # Create temp config dir
        self._tmpdir = tempfile.mkdtemp(prefix=f"binary-{self.name}-")

        # Write RNS config
        if self._interface == "udp":
            forward = self._forward_port or self._udp_port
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
                f"    listen_port = {self._udp_port}\n"
                "    listen_ip = 127.0.0.1\n"
                f"    forward_port = {forward}\n"
                "    forward_ip = 127.0.0.1\n"
            )
            os.makedirs(self._tmpdir, exist_ok=True)
            with open(os.path.join(self._tmpdir, "config"), "w") as f:
                f.write(config)
        elif self._interface == "tcp_client" and self._forward_port:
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
                f"    target_port = {self._forward_port}\n"
            )
            os.makedirs(self._tmpdir, exist_ok=True)
            with open(os.path.join(self._tmpdir, "config"), "w") as f:
                f.write(config)

        # Build command: binary [args] --config configdir
        # --test/-test flag should come from args (daemon-args CLI option),
        # but we add it automatically if not present
        has_test = any(a in self._args for a in ("--test", "-test"))
        cmd = [self._binary] + self._args
        if not has_test:
            cmd.append("--test")
        cmd += ["--config", self._tmpdir]

        # Spawn subprocess
        env = os.environ.copy()
        self._process = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )

        # Create DaemonNode over stdin/stdout transport
        transport = stdinout_transport(self._process, name=self.name)
        self._daemon = DaemonNode(name=self.name, transport=transport)

        # Read ready message
        ready = await self._daemon.transport.recv(timeout=30.0)
        assert ready.get("op") == "ready", f"Expected 'ready', got: {ready}"
        self._identity_hex = ready.get("hexhash") or ready["hash_hex"]
        self._identity_hash = ready["hash_hex"]
        self._pub_key = ready.get("identity_pub_key", "")
        self._full_pub_key = ready.get("full_pub_key", "")

        logger.info(
            "binary [%s] ready: binary=%s identity=%s",
            self.name, self._binary, self._identity_hex,
        )

        # Drain stderr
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
                    logger.debug("[binary:%s] %s", self.name, text)
        except Exception:
            pass

    async def stop(self) -> None:
        if self._daemon:
            try:
                await self._daemon.stop()
            except Exception:
                pass
            self._daemon = None

        if self._process:
            try:
                self._process.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(self._process.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                try:
                    self._process.kill()
                except ProcessLookupError:
                    pass
                await self._process.wait()
            self._process = None

        if self._tmpdir:
            import shutil
            shutil.rmtree(self._tmpdir, ignore_errors=True)
            self._tmpdir = None

        logger.info("binary [%s] stopped", self.name)

    # ── Operations delegated to DaemonNode ──

    async def announce(self, app_name: str = "test") -> dict:
        assert self._daemon, "Node not started"
        return await self._daemon.announce(app_name)

    async def seed_peer(self, peer: BaseNode) -> dict:
        assert self._daemon, "Node not started"
        return await self._daemon.seed_peer(peer)

    async def peer_count(self) -> int:
        assert self._daemon, "Node not started"
        return await self._daemon.peer_count()

    async def link_count(self) -> int:
        if self._daemon is None:
            return 0
        return await self._daemon.link_count()

    async def has_path(self, target_hex: str) -> bool:
        assert self._daemon, "Node not started"
        return await self._daemon.has_path(target_hex)

    async def initiate_link(self, target_hex: str, pub_key_hex: str = "", app_name: str = "", peer=None) -> dict:
        assert self._daemon, "Node not started"
        pk = pub_key_hex
        if not pk and peer:
            pk = getattr(peer, "full_pub_key", "") or getattr(peer, "pub_key", "") or ""
        pname = app_name or getattr(self._daemon, "_last_app_name", "test")
        return await self._daemon.initiate_link(target_hex, pub_key_hex=pk, app_name=pname)

    async def send_over_link(self, data_hex: str) -> dict:
        assert self._daemon, "Node not started"
        return await self._daemon.send_over_link(data_hex)

    async def recv_poll(self) -> list[str]:
        assert self._daemon, "Node not started"
        return await self._daemon.recv_poll()


# ── Plugin factory ──────────────────────────────────────────────────────


def create_binary_node(name: str, config, **kwargs) -> BinaryNode:
    """Factory for BinaryNode from a NodeConfig.

    Registered as ``impl: binary`` when --daemon-binary is set.
    Binary path and args come from testiculum._binary_config.
    """
    from testiculum import _binary_config

    binary_path = kwargs.get("binary", _binary_config.PATH)
    binary_args = kwargs.get("args", _binary_config.ARGS)
    udp_port = int(config.bind.rsplit(":", 1)[1]) if config.bind and ":" in config.bind else 0
    forward_port = None
    if config.forward:
        _, fwd_port = config.forward.rsplit(":", 1)
        forward_port = int(fwd_port)
    return BinaryNode(
        name=name or config.name,
        binary=binary_path,
        args=binary_args,
        udp_port=udp_port,
        interface=config.interface,
        forward_port=forward_port,
    )
