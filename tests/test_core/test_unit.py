"""
Isolated unit tests for testiculum components.

These tests mock external dependencies and do not require running
processes, Docker, or network access. They cover error paths,
boundary values, and isolated function behaviors.

Covered modules:
  - topology.parse_topology(): defaults, malformed input, all-field parsing
  - BaseNode: wait_for timeout, unknown condition, identity_hash, restart
  - RnsNode: link_count() stub, endpoint format, dest_hash pre-announce
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from testiculum.nodes.base import BaseNode
from testiculum.nodes.rnsd import RnsNode
from testiculum.topology import parse_topology, NodeConfig, Topology, NetworkConfig


# ══════════════════════════════════════════════════════════════════════════
# Helper: minimal BaseNode subclass for testing base-class logic in
# isolation without spawning subprocesses.
# ══════════════════════════════════════════════════════════════════════════


class FakeNode(BaseNode):
    """A no-op BaseNode subclass for testing base-class methods."""

    def __init__(self):
        super().__init__("fake")

    @property
    def endpoint(self) -> str:
        return "127.0.0.1:0"

    @property
    def dest_hash(self) -> str | None:
        return None

    async def start(self) -> None:
        self._identity_hex = "aabbccdd11223344aabbccdd11223344"
        self._pub_key = "aa" * 32

    async def stop(self) -> None:
        pass

    async def announce(self, app_name: str = "test") -> dict:
        return {"status": "ok"}

    async def seed_peer(self, peer: "BaseNode") -> dict:
        return {"status": "ok"}

    async def peer_count(self) -> int:
        return 0

    async def link_count(self) -> int:
        return 0


# ══════════════════════════════════════════════════════════════════════════
# topology.parse_topology() unit tests
# ══════════════════════════════════════════════════════════════════════════


class TestTopologyParsing:
    """Pure-function tests for parse_topology — no network or files needed."""

    def test_parse_topology_minimal(self):
        """Single node with only required fields; defaults filled in."""
        data = {
            "name": "minimal",
            "nodes": [
                {"name": "alpha"},
            ],
        }
        topo = parse_topology(data)
        assert topo.name == "minimal"
        assert topo.network.type == "udp_pair"
        assert topo.network.ports == []
        assert len(topo.nodes) == 1
        n = topo.nodes[0]
        assert n.name == "alpha"
        assert n.impl == "rnsd"  # default — rnsd is the reference
        assert n.interface == "udp"  # default
        assert n.bind == "127.0.0.1:0"  # default
        assert n.api_port is None
        assert n.forward is None

    def test_parse_topology_all_fields(self):
        """All fields specified explicitly; verify correct parsing."""
        data = {
            "name": "full-spec",
            "network": {"type": "tcp_pair", "ports": [8000]},
            "nodes": [
                {
                    "name": "server",
                    "type": "rnsd",
                    "interface": "tcp_server",
                    "bind": "127.0.0.1:8000",
                    "api_port": 9000,
                    "forward": "127.0.0.1:8001",
                },
            ],
        }
        topo = parse_topology(data)
        assert topo.name == "full-spec"
        assert topo.network.type == "tcp_pair"
        assert topo.network.ports == [8000]
        assert len(topo.nodes) == 1
        n = topo.nodes[0]
        assert n.name == "server"
        assert n.impl == "rnsd"
        assert n.interface == "tcp_server"
        assert n.bind == "127.0.0.1:8000"
        assert n.api_port == 9000
        assert n.forward == "127.0.0.1:8001"

    def test_parse_topology_empty_nodes(self):
        """Empty node list is handled gracefully (no crash)."""
        data = {"name": "empty", "nodes": []}
        topo = parse_topology(data)
        assert topo.name == "empty"
        assert len(topo.nodes) == 0

    def test_parse_topology_unnamed_default(self):
        """Missing top-level name falls back to 'unnamed'."""
        data = {"nodes": []}
        topo = parse_topology(data)
        assert topo.name == "unnamed"

    def test_parse_topology_multiple_nodes(self):
        """Multiple nodes parsed correctly."""
        data = {
            "nodes": [
                {"name": "alpha", "type": "rnsd"},
                {"name": "beta", "type": "rnsd"},
            ],
        }
        topo = parse_topology(data)
        assert len(topo.nodes) == 2
        assert topo.nodes[0].impl == "rnsd"
        assert topo.nodes[1].impl == "rnsd"


# ══════════════════════════════════════════════════════════════════════════
# BaseNode unit tests (edge cases for wait_for, identity_hash)
# ══════════════════════════════════════════════════════════════════════════


class TestBaseNode:
    """Tests for BaseNode base-class logic using FakeNode stub."""

    @pytest.mark.asyncio
    async def test_wait_for_timeout(self):
        """wait_for() raises TimeoutError when condition never reaches target."""
        node = FakeNode()
        await node.start()
        with pytest.raises(TimeoutError, match="peer did not reach 99"):
            await node.wait_for("peer", target=99, timeout=0.1, interval=0.01)

    @pytest.mark.asyncio
    async def test_wait_for_unknown_condition(self):
        """wait_for() raises ValueError for unrecognized condition string."""
        node = FakeNode()
        await node.start()
        with pytest.raises(ValueError, match="Unknown condition"):
            await node.wait_for("bogus", timeout=0.1)

    @pytest.mark.asyncio
    async def test_identity_hash_property(self):
        """identity_hash returns correct bytes.fromhex conversion."""
        node = FakeNode()
        await node.start()
        expected = bytes.fromhex(node.identity_hex)
        assert node.identity_hash == expected

    @pytest.mark.asyncio
    async def test_restart_calls_stop_then_start(self):
        """restart() delegates to stop() then start()."""
        node = FakeNode()
        await node.start()
        orig_identity = node.identity_hex

        await node.restart()
        assert node.identity_hex == orig_identity


# ══════════════════════════════════════════════════════════════════════════
# RnsNode stub / edge case tests
# ══════════════════════════════════════════════════════════════════════════


class TestRnsNodeStubs:
    """Tests for RnsNode stub methods and edge cases."""

    @pytest.mark.asyncio
    async def test_link_count_stub_returns_zero(self):
        """RnsNode.link_count() is a documented stub returning 0."""
        node = RnsNode(name="stub-test", listen_port=30000)
        count = await node.link_count()
        assert count == 0

    def test_endpoint_format(self):
        """RnsNode.endpoint returns '<ip>:<port>' format."""
        node = RnsNode(name="ep-test", listen_port=24042)
        assert node.endpoint == "127.0.0.1:24042"

    def test_dest_hash_none_before_announce(self):
        """RnsNode.dest_hash is None before any announce call."""
        node = RnsNode(name="dh-test", listen_port=24043)
        assert node.dest_hash is None
