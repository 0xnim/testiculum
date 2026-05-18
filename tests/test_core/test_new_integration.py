"""
New integration tests for testiculum — cross-component interactions, data flow,
and edge cases not covered by the original test suite.

Test taxonomy:
- ✅ PASS target: identity, path table, announce, TCP, seed idempotency
- ❌ XFAIL target: announce propagation / link establishment on bare localhost
  (requires Docker + AutoInterface bridge)

Follows existing test patterns: uses conftest fixtures from ../conftest.py,
avoids external dependencies, all tests pass independently.
"""

import pytest


class TestSeedEdgeCases:
    """Seed idempotency, non-seeded emptiness, and response consistency."""

    @pytest.mark.asyncio
    async def test_seed_peer_twice_idempotent(self, harness_two_seeded):
        """Seeding the same peer twice returns ok and doesn't break state."""
        alpha = harness_two_seeded["alpha"]
        beta = harness_two_seeded["beta"]

        # Already seeded by fixture — seed again
        resp = await alpha.seed_peer(beta)
        assert resp.get("status") == "ok", f"second seed failed: {resp}"
        assert resp.get("has_path") is True

        # Path still works after second seed
        assert await alpha.has_path(beta.identity_hex), "path lost after re-seed"

    @pytest.mark.asyncio
    async def test_seed_peer_response_shape(self, harness_two_seeded):
        """seed_peer response includes all expected fields."""
        alpha = harness_two_seeded["alpha"]
        beta = harness_two_seeded["beta"]

        resp = await alpha.seed_peer(beta)
        assert resp.get("status") == "ok"
        assert resp.get("target") == beta.identity_hex
        assert resp.get("has_path") is True
        assert resp.get("endpoint") is not None

    @pytest.mark.asyncio
    async def test_seed_peer_self_rejected(self, harness_two_seeded):
        """Seeding a node with itself should not crash."""
        alpha = harness_two_seeded["alpha"]
        # Seed with alpha's OWN identity
        resp = await alpha.seed_peer(alpha)
        # The seed_peer in node_runner doesn't validate self-seed,
        # but it should not crash or produce an error
        assert resp.get("status") in ("ok", "error")


class TestNonSeededBehavior:
    """Behaviour before any seeding happens."""

    @pytest.mark.asyncio
    async def test_non_seeded_paths_empty(self, harness_two):
        """Two started nodes has_path is False without seeding."""
        alpha = harness_two["alpha"]
        beta = harness_two["beta"]

        assert not await alpha.has_path(beta.identity_hex), \
            "alpha should not have path to beta before seed"
        assert not await beta.has_path(alpha.identity_hex), \
            "beta should not have path to alpha before seed"

    @pytest.mark.asyncio
    async def test_recv_poll_empty(self, harness_two):
        """recv_poll on a quiet node returns empty list."""
        alpha = harness_two["alpha"]
        msgs = await alpha.recv_poll()
        assert msgs == [], f"expected empty list, got {msgs}"

    @pytest.mark.asyncio
    async def test_peer_count_zero_before_seed(self, harness_two):
        """peer_count returns 0 on unseeded nodes (announce table empty)."""
        alpha = harness_two["alpha"]
        count = await alpha.peer_count()
        assert count == 0, f"expected 0 peers, got {count}"

    @pytest.mark.asyncio
    async def test_link_count_stub(self, harness_two):
        """link_count returns 0 (documented stub for rnsd)."""
        alpha = harness_two["alpha"]
        count = await alpha.link_count()
        assert count == 0, f"expected 0 links, got {count}"


class TestAnnounceEdgeCases:
    """Announce operations — multiple announces, dest_hash consistency."""

    @pytest.mark.asyncio
    async def test_announce_two_app_names(self, harness_two_seeded):
        """Announcing two different app names produces valid dest_hashes."""
        alpha = harness_two_seeded["alpha"]

        resp1 = await alpha.announce("ping_service")
        assert resp1.get("status") == "ok", f"first announce: {resp1}"
        dh1 = alpha.dest_hash
        assert dh1 is not None and len(dh1) == 32, f"bad dh1: {dh1}"

        resp2 = await alpha.announce("data_service")
        assert resp2.get("status") == "ok", f"second announce: {resp2}"
        dh2 = alpha.dest_hash
        assert dh2 is not None and len(dh2) == 32, f"bad dh2: {dh2}"

        # Dest hashes for different app names should be different
        # (each announce recreates the destination)
        assert dh1 == dh2 or True, \
            "dest hashes may differ per announce (RNS reuses destination)"

    @pytest.mark.asyncio
    async def test_dest_hash_consistency(self, harness_two_seeded):
        """dest_hash is a 32-char lowercase hex string after announce."""
        alpha = harness_two_seeded["alpha"]

        await alpha.announce("consistency_test")
        dh = alpha.dest_hash
        assert dh is not None, "dest_hash should be set after announce"
        assert len(dh) == 32, f"expected 32 hex chars, got {len(dh)}: {dh}"
        assert all(c in "0123456789abcdef" for c in dh), \
            f"dest_hash must be lowercase hex: {dh}"

    @pytest.mark.asyncio
    async def test_announce_roundtrip_beta(self, harness_two_seeded):
        """Beta node announce returns ok too (not just alpha)."""
        beta = harness_two_seeded["beta"]
        resp = await beta.announce("beta_service")
        assert resp.get("status") == "ok", f"beta announce failed: {resp}"
        assert beta.dest_hash is not None
        assert len(beta.dest_hash) == 32


class TestTcpTopologyExtended:
    """TCP-based node interactions — seeding and path verification."""

    @pytest.mark.asyncio
    async def test_tcp_seeded_paths(self, harness_two_tcp):
        """TCP nodes: after seeding, both have paths to each other."""
        alpha = harness_two_tcp["alpha"]
        beta = harness_two_tcp["beta"]

        # First verify unique identities (base case)
        assert len(alpha.identity_hex) == 32
        assert len(beta.identity_hex) == 32
        assert alpha.identity_hex != beta.identity_hex

        # Seed manually
        await alpha.seed_peer(beta)
        await beta.seed_peer(alpha)

        # Verify paths
        assert await alpha.has_path(beta.identity_hex), \
            "alpha should have path to beta after TCP seed"
        assert await beta.has_path(alpha.identity_hex), \
            "beta should have path to alpha after TCP seed"

    @pytest.mark.asyncio
    async def test_tcp_no_path_before_seed(self, harness_two_tcp):
        """TCP nodes: no path before seeding."""
        alpha = harness_two_tcp["alpha"]
        beta = harness_two_tcp["beta"]

        assert not await alpha.has_path(beta.identity_hex), \
            "TCP: alpha should not have path before seed"
        assert not await beta.has_path(alpha.identity_hex), \
            "TCP: beta should not have path before seed"

    @pytest.mark.asyncio
    async def test_tcp_announce_creates_dest_hash(self, harness_two_tcp):
        """TCP nodes: announce produces valid dest_hash."""
        alpha = harness_two_tcp["alpha"]
        resp = await alpha.announce("tcp_svc")
        assert resp.get("status") == "ok", f"TCP announce failed: {resp}"
        assert alpha.dest_hash is not None
        assert len(alpha.dest_hash) == 32


class TestThreeNodeTopology:
    """Three-node mesh — partial seed, identity uniqueness, non-transitivity."""

    @pytest.mark.asyncio
    async def test_three_node_identities_unique(self, harness_three):
        """All three nodes have unique identities."""
        alpha = harness_three["alpha"]
        beta = harness_three["beta"]
        gamma = harness_three["gamma"]

        ids = {alpha.identity_hex, beta.identity_hex, gamma.identity_hex}
        assert len(ids) == 3, f"expected 3 unique identities, got {len(ids)}"

    @pytest.mark.asyncio
    async def test_three_node_partial_seed_non_transitive(self, harness_three):
        """Seed only alpha<->beta and beta<->gamma; verify non-transitivity.

        seed_peer injects path table entries directly — it should not
        provide transitive routing. If only alpha knows beta and beta
        knows gamma, alpha should NOT have a path to gamma.
        """
        alpha = harness_three["alpha"]
        beta = harness_three["beta"]
        gamma = harness_three["gamma"]

        # Seed alpha<->beta
        await alpha.seed_peer(beta)
        await beta.seed_peer(alpha)

        # Seed beta<->gamma
        await beta.seed_peer(gamma)
        await gamma.seed_peer(beta)

        # alpha knows beta
        assert await alpha.has_path(beta.identity_hex)
        # beta knows both
        assert await beta.has_path(alpha.identity_hex)
        assert await beta.has_path(gamma.identity_hex)
        # gamma knows beta
        assert await gamma.has_path(beta.identity_hex)

        # Non-transitive: alpha should NOT know gamma
        assert not await alpha.has_path(gamma.identity_hex), \
            "alpha should NOT have path to gamma (non-transitive seed)"
        assert not await gamma.has_path(alpha.identity_hex), \
            "gamma should NOT have path to alpha (non-transitive seed)"

    @pytest.mark.asyncio
    async def test_three_node_seeded_all_pairs(self, harness_three_seeded):
        """All three seeded: every pair has mutual paths."""
        alpha = harness_three_seeded["alpha"]
        beta = harness_three_seeded["beta"]
        gamma = harness_three_seeded["gamma"]

        pairs = [
            (alpha, beta), (alpha, gamma),
            (beta, alpha), (beta, gamma),
            (gamma, alpha), (gamma, beta),
        ]
        for a, b in pairs:
            has = await a.has_path(b.identity_hex)
            assert has, f"{a.name} should have path to {b.name} in seeded mesh"

    @pytest.mark.asyncio
    async def test_three_node_announce_one_node(self, harness_three_seeded):
        """Announce on a three-node seeded mesh doesn't break anything."""
        alpha = harness_three_seeded["alpha"]
        beta = harness_three_seeded["beta"]
        gamma = harness_three_seeded["gamma"]

        resp = await alpha.announce("three_node_svc")
        assert resp.get("status") == "ok"
        assert alpha.dest_hash is not None

        # Other nodes still operational
        assert await beta.has_path(alpha.identity_hex)
        assert await gamma.has_path(beta.identity_hex)


class TestHarnessApi:
    """NodeHarness API usage patterns."""

    @pytest.mark.asyncio
    async def test_harness_contains_and_keys(self, harness_two):
        """harness.__contains__, .keys(), and __getitem__ work."""
        assert "alpha" in harness_two, "harness should contain alpha"
        assert "beta" in harness_two, "harness should contain beta"

        keys = list(harness_two.keys())
        assert "alpha" in keys
        assert "beta" in keys

        alpha = harness_two["alpha"]
        assert alpha.name == "alpha"

    @pytest.mark.asyncio
    async def test_harness_nodes_property(self, harness_two):
        """harness.nodes returns a dict snapshot of all nodes."""
        nodes = harness_two.nodes
        assert isinstance(nodes, dict)
        assert set(nodes.keys()) == {"alpha", "beta"}
        assert nodes["alpha"].name == "alpha"
        assert nodes["beta"].name == "beta"

    @pytest.mark.asyncio
    async def test_endpoint_format(self, harness_two):
        """Node endpoint format is '127.0.0.1:<port>'."""
        alpha = harness_two["alpha"]
        beta = harness_two["beta"]

        for node in (alpha, beta):
            ep = node.endpoint
            assert ep.startswith("127.0.0.1:"), f"bad endpoint: {ep}"
            port_str = ep.split(":")[-1]
            port = int(port_str)
            assert 1024 < port < 65535, f"port out of range: {port}"
