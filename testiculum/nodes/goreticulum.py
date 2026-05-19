"""
Go-reticulum Docker node for testiculum.

Go-reticulum's ``rnsd`` does not implement the JSON-line control protocol
natively. This node wraps it in a Docker container and communicates via:

1. **Identity extraction**: Parses startup log output for the identity hash
2. **Network testing**: Traffic is forwarded to/from this node via UDP
   from a JSON-line-capable peer (rnsd, rsticulumd)
3. **Lifecycle**: Docker start/stop only — no programmatic announce/link/data

Usage from YAML:
    nodes:
      - name: alice
        impl: goreticulum
        bind: "127.0.0.1:50000"
        forward: "127.0.0.1:50001"

Registered as ``impl: goreticulum`` in the plugin registry.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import tempfile
import uuid
from pathlib import Path

import docker

logger = logging.getLogger(__name__)


class GoReticulumNode:
    """go-reticulum rnsd running in a Docker container.

    Provides a subset of the BaseNode interface (start, stop, identity)
    that does not require the JSON-line control protocol.
    """

    def __init__(
        self,
        name: str,
        image: str = "testiculum-goreticulum:latest",
    ):
        self.name = name
        self.image = image
        self._container = None
        self._network_name: str | None = None
        self._config_dir: str | None = None
        self._client = docker.from_env()

        # Parsed from startup logs
        self._identity_hex: str | None = None
        self._identity_hash: str | None = None
        self._pub_key: str | None = None

        self._bind_ip: str = "127.0.0.1"
        self._bind_port: int = 50000
        self._forward_ip: str | None = None
        self._forward_port: int | None = None

    # ── Identity ─────────────────────────────────────────────────────────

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
        return None  # go-reticulum doesn't expose destination via control protocol

    @property
    def endpoint(self) -> str:
        return f"{self._bind_ip}:{self._bind_port}"

    # ── Config writer ────────────────────────────────────────────────────

    def write_config(self, config_dir: str) -> str:
        """Write go-reticulum TOML config.

        Uses UDPInterface with optional forwarding to pair with another node.
        """
        config_path = os.path.join(config_dir, "config")
        lines = [
            "[reticulum]",
            "  share_instance = Yes",
            "  instance_name = %s" % self.name,
            "  shared_instance_type = tcp",
            "  shared_instance_port = %d" % (self._bind_port + 1000),
            "  instance_control_port = %d" % (self._bind_port + 1001),
            "  enable_transport = Yes",
            "  respond_to_probes = Yes",
            "",
            "[logging]",
            "  loglevel = 4",
            "",
            "[interfaces]",
        ]
        iface_name = f"UDP {self.name}"
        lines.append(f"  [[{iface_name}]]")
        lines.append("    type = UDPInterface")
        lines.append("    enabled = yes")
        lines.append(f"    listen_ip = {self._bind_ip}")
        lines.append(f"    listen_port = {self._bind_port}")
        if self._forward_ip and self._forward_port:
            lines.append(f"    forward_ip = {self._forward_ip}")
            lines.append(f"    forward_port = {self._forward_port}")
        lines.append("")

        with open(config_path, "w") as f:
            f.write("\n".join(lines))
        return config_dir

    # ── Lifecycle ────────────────────────────────────────────────────────

    async def start(self) -> None:
        """Start the go-reticulum Docker container and extract identity."""
        # Create per-test network
        self._network_name = f"testiculum-{uuid.uuid4().hex[:8]}"
        try:
            self._client.networks.create(self._network_name, driver="bridge")
        except docker.errors.APIError as e:
            if "already exists" not in str(e):
                raise

        # Create config dir
        self._config_dir = tempfile.mkdtemp(prefix=f"go-{self.name}-")
        self.write_config(self._config_dir)

        # Start container
        self._container = self._client.containers.run(
            image=self.image,
            name=f"tst-go-{self.name}",
            network=self._network_name,
            command=["-config", "/config", "-v"],
            volumes={self._config_dir: {"bind": "/config", "mode": "ro"}},
            detach=True,
        )

        # Wait for startup and extract identity from logs
        await asyncio.sleep(3)  # Wait for rnsd to start
        identity = self._extract_identity()
        if not identity:
            # Try waiting longer
            await asyncio.sleep(5)
            identity = self._extract_identity()

        if identity:
            self._identity_hex = identity["hexhash"]
            self._identity_hash = identity["hash_hex"]
            self._pub_key = identity.get("pub_key", "")
            logger.info(
                "Go-reticulum [%s] ready: identity=%s endpoint=%s",
                self.name, self._identity_hex, self.endpoint,
            )
        else:
            logger.warning(
                "Go-reticulum [%s] started but identity not extracted. "
                "Node can still route traffic but identity-based tests will fail.",
                self.name,
            )

    def _extract_identity(self) -> dict | None:
        """Parse go-reticulum startup logs for identity info.

        go-reticulum prints the identity hash as a hex hash in its startup log.
        Format: "Transport Identity <hexhash>" or log line with "Identity is".
        Falls back to extracting hexhash-like patterns from logs.
        """
        if not self._container:
            return None

        # Get container logs — go-reticulum outputs to stdout
        stdout = self._container.logs(stdout=True, stderr=False).decode(
            errors="replace"
        )
        stderr = self._container.logs(stdout=False, stderr=True).decode(
            errors="replace"
        )
        combined = stdout + "\n" + stderr

        # Try to find identity in log lines
        hexhash = None

        # Pattern 1: "Transport Identity <hexhash>" or "Identity keys created for <hexhash>"
        m = re.search(
            r"Identity\s+(?:keys created for\s+)?[<]?([0-9a-f]{32})[>]?",
            combined,
            re.IGNORECASE,
        )
        if m:
            hexhash = m.group(1).lower()

        # Pattern 2: "identity": "<hexhash>" (JSON-like log)
        if not hexhash:
            m = re.search(r"identity[:\\s]+([0-9a-f]{32})", combined, re.IGNORECASE)
            if m:
                hexhash = m.group(1).lower()

        # Pattern 3: Any 32-char hex string (RNS identity hash)
        if not hexhash:
            m = re.search(
                r"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])",
                combined,
                re.IGNORECASE,
            )
            if m:
                hexhash = m.group(0).lower()

        if hexhash:
            return {
                "hexhash": hexhash,
                "hash_hex": hexhash,
            }

        logger.debug("Could not extract identity from logs: %s", stderr[:500])
        return None

    async def stop(self) -> None:
        """Stop and remove the container."""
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

        if self._network_name:
            try:
                net = self._client.networks.get(self._network_name)
                net.remove()
            except Exception:
                pass

        if self._config_dir:
            import shutil

            shutil.rmtree(self._config_dir, ignore_errors=True)
            self._config_dir = None

        logger.info("Go-reticulum [%s] stopped", self.name)

    # ── Limited operations ───────────────────────────────────────────────

    async def announce(self, app_name: str = "test") -> dict:
        """Not supported — go-reticulum has no JSON-line control protocol."""
        return {"op": "announce", "error": "not supported: go-reticulum has no control protocol"}

    async def seed_peer(self, peer) -> dict:
        """Not supported — use Docker networking + UDP forwarding instead."""
        return {"op": "seed_peer", "error": "not supported: go-reticulum has no control protocol"}

    async def peer_count(self) -> int:
        return 0

    async def link_count(self) -> int:
        return 0

    async def has_path(self, target_hex: str) -> bool:
        return False

    async def initiate_link(self, target_hex: str) -> dict:
        return {"op": "initiate_link", "error": "not supported"}

    async def send_over_link(self, data_hex: str) -> dict:
        return {"op": "send_over_link", "error": "not supported"}

    async def recv_poll(self) -> list[str]:
        return []


# ── Plugin factory ──────────────────────────────────────────────────────────


def create_goreticulum_node(name: str, config, **kwargs) -> GoReticulumNode:
    """Factory for creating a GoReticulumNode from a NodeConfig.

    Registered as ``impl: goreticulum`` in the plugin registry.

    Supports config fields:
    - bind: UDP listen address (e.g., "127.0.0.1:50000")
    - forward: UDP forward address (e.g., "127.0.0.1:50001")
    - image: Docker image override (default: testiculum-goreticulum:latest)
    """
    node = GoReticulumNode(name=name or config.name, image=kwargs.get("image", "testiculum-goreticulum:latest"))

    # Parse bind address
    if config.bind and ":" in config.bind:
        ip, port_str = config.bind.rsplit(":", 1)
        node._bind_ip = ip
        node._bind_port = int(port_str)

    # Parse forward address
    if config.forward and ":" in config.forward:
        ip, port_str = config.forward.rsplit(":", 1)
        node._forward_ip = ip
        node._forward_port = int(port_str)

    return node
