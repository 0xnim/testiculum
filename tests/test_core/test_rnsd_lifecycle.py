"""
Core lifecycle tests for Python RNS nodes.

Test taxonomy:
- ✅ PASS: single node lifecycle, identity, announce, TCP connectivity,
    path table seeding + has_path verification
- ❌ XFAIL (known): multi-node announce propagation and link establishment
    across separate RNS processes on localhost without Docker

For full multi-node link tests (announce propagation, link handshake, data
exchange), use the Docker-based approach: each node in its own container
with AutoInterface on a shared Docker bridge network. See docs/docker.md.
"""

import asyncio

import pytest


class TestTcpTopology:
    """Two rnsd nodes over TCP — connection establishment works."""

    @pytest.mark.asyncio
    async def test_both_nodes_connect(self, harness_two_tcp):
        """Both nodes start and have unique identities over TCP."""
        alpha = harness_two_tcp["alpha"]
        beta = harness_two_tcp["beta"]
        assert len(alpha.identity_hex) == 32
        assert len(beta.identity_hex) == 32
        assert alpha.identity_hex != beta.identity_hex


class TestRnsdLifecycle:
    """Basic node startup, identity, and networking."""

    @pytest.mark.asyncio
    async def test_node_starts_with_identity(self, two_rnsd):
        """Each rnsd node starts with a unique 16-byte identity and pubkey."""
        from testiculum.harness import NodeHarness
        harness = NodeHarness(two_rnsd)
        try:
            await harness.start_all()
            alpha = harness["alpha"]
            beta = harness["beta"]

            assert len(alpha.identity_hex) == 32, f"alpha: {alpha.identity_hex}"
            assert len(beta.identity_hex) == 32, f"beta: {beta.identity_hex}"
            assert alpha.identity_hex != beta.identity_hex, "identities must be unique"

            assert len(alpha.pub_key) == 64, f"alpha pub_key: {alpha.pub_key}"
            assert len(beta.pub_key) == 64
            assert alpha.pub_key != beta.pub_key
        finally:
            await harness.stop_all()

    @pytest.mark.asyncio
    async def test_node_announce_creates_dest_hash(self, two_rnsd):
        """After announcing, a node provides a valid destination hash."""
        from testiculum.harness import NodeHarness
        harness = NodeHarness(two_rnsd)
        try:
            await harness.start_all()
            alpha = harness["alpha"]

            resp = await alpha.announce("ping_test")
            assert resp.get("status") == "ok", f"announce failed: {resp}"
            assert alpha.dest_hash is not None, "dest_hash should be set"
            assert len(alpha.dest_hash) == 32, f"bad dest_hash: {alpha.dest_hash}"
        finally:
            await harness.stop_all()


# ── Seeded path-table tests — seed_peer injects paths directly via
# node_runner's Transport.path_table manipulation. These tests verify
# that routing metadata can be injected and inspected. Actual packet
# delivery between processes requires Docker + AutoInterface.          ──


class TestSeededDiscovery:
    """Path verification via seeded peer tables (no wire-level delivery)."""

    @pytest.mark.asyncio
    async def test_has_path_after_seed(self, harness_two_seeded):
        """After seeding, has_path returns True for the peer identity."""
        alpha = harness_two_seeded["alpha"]
        beta = harness_two_seeded["beta"]
        has_path = await beta.has_path(alpha.identity_hex)
        assert has_path, "beta should have a path to alpha via seed_peer"

    @pytest.mark.asyncio
    async def test_seed_peer_endpoint(self, harness_two_seeded):
        """Seeded peer responses include the correct target and endpoint."""
        alpha = harness_two_seeded["alpha"]
        beta = harness_two_seeded["beta"]
        resp = await alpha.seed_peer(beta)
        assert resp.get("status") == "ok"
        assert resp.get("has_path") is True

    @pytest.mark.asyncio
    async def test_mutual_seed(self, harness_two_seeded):
        """Both nodes report a path to each other after mutual seeding."""
        alpha = harness_two_seeded["alpha"]
        beta = harness_two_seeded["beta"]
        assert await alpha.has_path(beta.identity_hex)
        assert await beta.has_path(alpha.identity_hex)


# ── Cross-process announce propagation and link establishment are
# unreliable on localhost with separate RNS instances. These are
# documented limitations; the Docker-based test harness (see
# testiculum/docker_node.py + docs/docker.md) provides the correct
# environment via AutoInterface on a bridge network.                  ──


@pytest.mark.xfail(
    strict=False,
    reason=(
        "UDP announce propagation between separate RNS processes on localhost "
        "is unreliable — requires Docker + AutoInterface bridge"
    ),
)
class TestAnnouncePropagation:
    """Two rnsd nodes: one announces, the other sees it (via UDP)."""

    @pytest.mark.asyncio
    async def test_announce_reaches_peer(self, harness_two):
        alpha = harness_two["alpha"]
        beta = harness_two["beta"]
        await alpha.announce("alpha_svc")
        await asyncio.sleep(5)
        table_size = await beta.peer_count()
        assert table_size >= 1


@pytest.mark.xfail(
    strict=False,
    reason=(
        "Link establishment requires reliable packet delivery between "
        "processes — use Docker + AutoInterface for these tests"
    ),
)
class TestLinkEstablishment:
    """Full link handshake between two rnsd nodes."""

    @pytest.mark.asyncio
    async def test_initiate_link_succeeds(self, harness_two_seeded):
        alpha = harness_two_seeded["alpha"]
        beta = harness_two_seeded["beta"]
        await alpha.announce("link_test")
        await beta.announce("link_test")
        await asyncio.sleep(3)
        resp = await alpha.initiate_link(beta.identity_hex)
        assert resp.get("status") == "ok"
        assert resp.get("link_active") is True

    @pytest.mark.asyncio
    async def test_link_data_exchange(self, harness_two_seeded):
        alpha = harness_two_seeded["alpha"]
        beta = harness_two_seeded["beta"]
        await alpha.announce("data_test")
        await beta.announce("data_test")
        await asyncio.sleep(3)
        link_resp = await alpha.initiate_link(beta.identity_hex)
        assert link_resp.get("status") == "ok"
        if link_resp.get("link_active"):
            payload = b"hello from rnsd over the meshy data!"
            await alpha.send_over_link(payload.hex())
            await asyncio.sleep(1)
            messages = await beta.recv_poll()
            assert len(messages) > 0


@pytest.mark.xfail(
    strict=False,
    reason=(
        "Three-node discovery requires reliable announce propagation — "
        "use Docker + AutoInterface for these tests"
    ),
)
class TestThreeNodeMesh:
    """Three rnsd nodes on shared UDP (requires announce propagation)."""

    @pytest.mark.asyncio
    async def test_all_nodes_discover_each_other(self, harness_three):
        for name in ["alpha", "beta", "gamma"]:
            await harness_three[name].announce(f"{name}_svc")
        await asyncio.sleep(5)
        for name in ["alpha", "beta", "gamma"]:
            pc = await harness_three[name].peer_count()
            assert pc >= 2
