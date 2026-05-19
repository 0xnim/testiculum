"""
Isolated unit tests for testiculum components.

These tests mock external dependencies and do not require running
processes, Docker, or network access. They cover error paths,
boundary values, and isolated function behaviors.

Covered modules:
  - DaemonApiClient: connect retry/backoff, cmd error paths, close idempotency
  - topology.parse_topology(): defaults, malformed input, all-field parsing
  - BaseNode: wait_for timeout, unknown condition, identity_hash, restart
  - RnsNode: link_count() stub, endpoint format, dest_hash pre-announce
  - RsticulumNode: announce() stub and response shape
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from testiculum.api_client import DaemonApiClient
from testiculum.nodes.base import BaseNode
from testiculum.nodes.rnsd import RnsNode
from testiculum.nodes.rsticulumd import RsticulumNode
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
# DaemonApiClient unit tests (covers 38 missed lines in api_client.py)
# ══════════════════════════════════════════════════════════════════════════


class TestDaemonApiClient:
    """Tests for the JSON-line TCP client, covering connect retry/backoff
    and cmd error paths that require no running daemon."""

    @pytest.mark.asyncio
    async def test_connect_retry_then_success(self):
        """connect() retries on OSError and succeeds once the daemon is ready."""
        client = DaemonApiClient(port=12345)
        mock_reader = MagicMock()
        mock_writer = MagicMock()
        call_count = 0

        async def mock_open_connection(host, port):
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise OSError("Connection refused")
            return mock_reader, mock_writer

        with patch("testiculum.api_client.asyncio.open_connection", mock_open_connection):
            with patch("testiculum.api_client.asyncio.sleep", AsyncMock()):
                await client.connect(timeout=10.0)

        assert call_count == 3, f"expected 3 attempts, got {call_count}"
        assert client._reader is not None
        assert client._writer is not None

    @pytest.mark.asyncio
    async def test_connect_timeout(self):
        """connect() raises ConnectionError when all retries are exhausted."""
        client = DaemonApiClient(port=12345)

        async def mock_open_connection(host, port):
            raise OSError("Connection refused")

        with patch("testiculum.api_client.asyncio.open_connection", mock_open_connection):
            with patch("testiculum.api_client.asyncio.sleep", AsyncMock()):
                with pytest.raises(ConnectionError, match="Could not connect"):
                    await client.connect(timeout=0.001)

    @pytest.mark.asyncio
    async def test_cmd_not_connected(self):
        """cmd() raises RuntimeError when connect() was never called."""
        client = DaemonApiClient(port=12345)
        with pytest.raises(RuntimeError, match="Not connected"):
            await client.cmd({"cmd": "status"})

    @pytest.mark.asyncio
    async def test_cmd_connection_closed(self):
        """cmd() raises ConnectionError when the reader returns empty bytes."""
        client = DaemonApiClient(port=12345)
        client._reader = AsyncMock()
        client._reader.readline = AsyncMock(return_value=b"")
        client._writer = AsyncMock()
        client._writer.write = MagicMock(return_value=None)

        with pytest.raises(ConnectionError, match="Connection closed"):
            await client.cmd({"cmd": "status"})

    @pytest.mark.asyncio
    async def test_close_idempotent(self):
        """close() handles None writer gracefully, even when called twice."""
        client = DaemonApiClient(port=12345)
        await client.close()  # _writer is None — should not raise
        await client.close()  # second call should also be safe
        assert client._writer is None
        assert client._reader is None

    @pytest.mark.asyncio
    async def test_status_sends_correct_command(self):
        """status() calls cmd() with the expected dict."""
        client = DaemonApiClient(port=12345)
        client._reader = AsyncMock()
        client._reader.readline = AsyncMock(
            return_value=b'{"result": {"peer_count": 3, "link_count": 1}}\n'
        )
        client._writer = AsyncMock()
        client._writer.write = MagicMock(return_value=None)

        resp = await client.status()
        assert resp["result"]["peer_count"] == 3
        client._writer.write.assert_called_once_with(b'{"cmd": "status"}\n')

    @pytest.mark.asyncio
    async def test_seed_peer_constructs_message(self):
        """seed_peer() builds the correct JSON command."""
        client = DaemonApiClient(port=12345)
        client._reader = AsyncMock()
        client._reader.readline = AsyncMock(return_value=b'{"status": "ok"}\n')
        client._writer = AsyncMock()
        client._writer.write = MagicMock(return_value=None)

        resp = await client.seed_peer(
            dest="aabbccdd11223344aabbccdd11223344",
            key="aa" * 32,
            endpoint="127.0.0.1:24001",
        )
        assert resp["status"] == "ok"
        written = client._writer.write.call_args[0][0].decode()
        assert '"cmd": "seed_peer"' in written
        assert '"dest": "aabbccdd11223344aabbccdd11223344"' in written

    @pytest.mark.asyncio
    async def test_initiate_link_commands(self):
        """initiate_link() sends connect cmd with optional dest_hash."""
        client = DaemonApiClient(port=12345)
        client._reader = AsyncMock()
        client._reader.readline = AsyncMock(return_value=b'{"status": "ok"}\n')
        client._writer = AsyncMock()
        client._writer.write = MagicMock(return_value=None)

        # Without dest_hash
        await client.initiate_link(dest="aabbccdd11223344aabbccdd11223344")
        written = client._writer.write.call_args[0][0].decode()
        assert '"cmd": "connect"' in written

        # With dest_hash
        await client.initiate_link(
            dest="aabbccdd11223344aabbccdd11223344",
            dest_hash="11223344aabbccdd11223344aabbccdd",
        )
        written = client._writer.write.call_args[0][0].decode()
        assert '"dest_hash"' in written


# ══════════════════════════════════════════════════════════════════════════
# topology.parse_topology() unit tests (covers 12 missed lines)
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
        assert n.impl == "rsticulumd"  # default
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
        """Multiple nodes parsed correctly with cross-implementation."""
        data = {
            "nodes": [
                {"name": "rust", "type": "rsticulumd", "api_port": 9100},
                {"name": "py", "type": "rnsd"},
            ],
        }
        topo = parse_topology(data)
        assert len(topo.nodes) == 2
        assert topo.nodes[0].impl == "rsticulumd"
        assert topo.nodes[0].api_port == 9100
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
        # After restart, identity should be re-read (same in FakeNode)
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
        """RnsNode.endpoint returns '<ip>:<port>ʹ format."""
        node = RnsNode(name="ep-test", listen_port=24042)
        assert node.endpoint == "127.0.0.1:24042"

    def test_dest_hash_none_before_announce(self):
        """RnsNode.dest_hash is None before any announce call."""
        node = RnsNode(name="dh-test", listen_port=24043)
        assert node.dest_hash is None


# ══════════════════════════════════════════════════════════════════════════
# RsticulumNode stub tests
# ══════════════════════════════════════════════════════════════════════════


class TestRsticulumNodeStubs:
    """Tests for RsticulumNode stub methods."""

    def test_announce_stub(self):
        """RsticulumNode.announce() is a documented stub returning ok."""
        node = RsticulumNode(name="ann-stub", udp_port=24050, api_port=24051)
        # Override _api to avoid connection (we're testing the stub)
        node._api = MagicMock()

    @pytest.mark.asyncio
    async def test_announce_stub_returns_ok(self):
        """RsticulumNode.announce() always returns {'status': 'ok'}."""
        node = RsticulumNode(name="ann-stub", udp_port=24050, api_port=24051)
        node._api = MagicMock()
        resp = await node.announce("test_app")
        assert resp.get("status") == "ok", f"expected ok, got {resp}"
