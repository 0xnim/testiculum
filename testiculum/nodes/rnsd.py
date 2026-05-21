"""
Python RNS node — spawns a subprocess running node_runner.py.

Communicates with the subprocess via JSON-line stdin/stdout protocol
(the standard testiculum protocol).

This is a reference implementation of a daemon plugin:
  - write_config(): creates RNS config files
  - start(): spawns subprocess, reads identity, creates DaemonNode
  - (all protocol methods delegated to DaemonNode)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from pathlib import Path

from testiculum.nodes.base import BaseNode
from testiculum.nodes.daemon_node import DaemonNode
from testiculum.transport import stdinout_transport

logger = logging.getLogger(__name__)

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent.parent / "scripts"


class RnsNode(BaseNode):
    """A Python RNS node — delegates protocol to DaemonNode.

    Kept for backward compatibility. New code should use create_rnsd_node()
    or register via ``testiculum.plugin_registry``.
    """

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
        self._interface_type = interface_type

        # Underlying daemon node (created on start)
        self._daemon: DaemonNode | None = None
        self._process: asyncio.subprocess.Process | None = None
        self._stderr_task: asyncio.Task | None = None
        self._dest_hash_val: str | None = None
        self._api_port: int | None = None

    @property
    def endpoint(self) -> str:
        return f"127.0.0.1:{self.listen_port}"

    @property
    def dest_hash(self) -> str | None:
        if self._daemon and self._daemon.dest_hash:
            return self._daemon.dest_hash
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
        elif interface_type == "tcp_client+tcp_server":
            """Compound interface: TCP client + TCP server.
            Required for intermediate nodes in multi-hop line topologies.
            Connects to upstream server via forward_port and listens
            on listen_port for downstream clients.
            """
            assert self.forward_port, "TCP client+server needs forward_port"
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
                "\n"
                "  [[TCPServerInterface]]\n"
                "    type = TCPServerInterface\n"
                "    enabled = yes\n"
                f"    listen_port = {self.listen_port}\n"
                "    listen_ip = 127.0.0.1\n"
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
        # Create config dir
        if not self._config_dir:
            self._config_dir = tempfile.mkdtemp(prefix=f"testiculum-{self.name}-")
        py_dir = self._write_rns_config(self._config_dir, self._interface_type)

        # Find node_runner.py
        runner = _SCRIPTS_DIR / "node_runner.py"
        if not runner.exists():
            fallback = Path(
                os.path.expanduser("~/new_internet/tests/testiculum/scripts/node_runner.py")
            )
            if fallback.exists():
                runner = fallback
            else:
                raise FileNotFoundError(
                    f"node_runner.py not found at {runner} or {fallback}"
                )

        # Spawn subprocess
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

        # Create DaemonNode with stdin/stdout transport
        transport = stdinout_transport(self._process, name=self.name)
        self._daemon = DaemonNode(
            name=self.name,
            transport=transport,
        )

        # Read ready message (DaemonNode.start() reads it)
        ready = await self._daemon.transport.recv(timeout=30.0)
        assert ready.get("op") == "ready", f"Expected ready, got: {ready}"

        # Pass identity to DaemonNode so its identity_hex/full_pub_key work
        self._daemon._identity_hex = ready["hexhash"]
        self._daemon._identity_hash = ready["hash_hex"]
        self._daemon._pub_key = ready.get("identity_pub_key", "")
        self._daemon._full_pub_key = ready.get("full_pub_key", "")

        self._identity_hex = ready["hexhash"]
        self._identity_hash = ready["hash_hex"]
        self._pub_key = ready["identity_pub_key"]
        self._full_pub_key = ready.get("full_pub_key", "")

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

        if self._config_dir:
            import shutil
            shutil.rmtree(self._config_dir, ignore_errors=True)

        logger.info("rnsd [%s] stopped", self.name)

    # ── Operations delegated to DaemonNode ─────────────────────────────────

    async def announce(self, app_name: str = "test") -> dict:
        assert self._daemon, "Node not started"
        return await self._daemon.announce(app_name)

    async def seed_peer(self, peer: "BaseNode") -> dict:
        assert self._daemon, "Node not started"
        return await self._daemon.seed_peer(peer)

    async def peer_count(self) -> int:
        assert self._daemon, "Node not started"
        return await self._daemon.peer_count()

    async def link_count(self) -> int:
        if self._daemon is None:
            return 0  # stub: unstarted node has no links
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


# ── Plugin factory ─────────────────────────────────────────────────────────


def create_rnsd_node(name: str, config, **kwargs) -> RnsNode:
    """Factory for creating an RnsNode from a NodeConfig.

    Registered as ``impl: rnsd`` in the plugin registry.
    """
    bind_host, bind_port_str = config.bind.rsplit(":", 1)
    bind_port = int(bind_port_str)
    forward_port = None
    if config.forward:
        _, fwd_port = config.forward.rsplit(":", 1)
        forward_port = int(fwd_port)
    return RnsNode(
        name=name or config.name,
        listen_port=bind_port,
        forward_port=forward_port,
        interface_type=config.interface,
    )
