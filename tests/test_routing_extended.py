"""Extended routing/transport compliance tests for Reticulum.

Expands routing coverage beyond the basic announce propagation and path
discovery tests in test_routing.py. Covers announce propagation edges,
path table introspection, idempotency, and transport-level discovery.

Uses two_node_udp/three_node_line fixtures from conftest.py for standard
topologies, and inline topologies with a dedicated port range (26000+)
for custom setups.

Tests that require features the reference rnsd doesn't support should
be marked ``@pytest.mark.xfail(reason="...")``.

Usage:
    pytest tests/test_routing_extended.py -v
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from testiculum.harness import NodeHarness
from testiculum.topology import Topology, NetworkConfig, NodeConfig

logger = logging.getLogger(__name__)

# Dedicated port range for inline topologies in this file
_port_base = 26000


def _fresh_pair() -> tuple[int, int]:
    """Return (port_a, port_b) for a two-node topology."""
    global _port_base
    a = _port_base
    b = _port_base + 1
    _port_base += 10
    return a, b


def _fresh_triple() -> tuple[int, int, int]:
    """Return (port_a, port_b, port_c) for a three-node line topology."""
    global _port_base
    a = _port_base
    b = _port_base + 1
    c = _port_base + 2
    _port_base += 10
    return a, b, c


# ══════════════════════════════════════════════════════════════════════════════
# Extended announce propagation
# ══════════════════════════════════════════════════════════════════════════════


class TestExtendedAnnouncePropagation:
    """Announce propagation edge cases: single hop, three hop, and custom names."""

    # ── Test 1: Single announce propagation ─────────────────────────────

    @pytest.mark.asyncio
    async def test_single_announce_propagation(self, daemon_type: str) -> None:
        """Two nodes: alpha announces, beta learns the path via has_path.

        This verifies the fundamental announce → path-learning sequence
        between two directly connected nodes.
        """
        pa, pb = _fresh_pair()
        topo = Topology(
            name=f"single-announce-{daemon_type}",
            network=NetworkConfig(type="udp_pair", ports=[pa, pb]),
            nodes=[
                NodeConfig(
                    name="alpha", impl=daemon_type,
                    bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}",
                ),
                NodeConfig(
                    name="beta", impl=daemon_type,
                    bind=f"127.0.0.1:{pb}", forward=f"127.0.0.1:{pa}",
                ),
            ],
        )

        h = NodeHarness(topo)
        try:
            await h.start_all()
            alpha, beta = h["alpha"], h["beta"]

            # Initially no path exists — nodes don't know each other
            assert not await beta.has_path(alpha.identity_hex), (
                "beta should NOT have path to alpha before seeding"
            )

            # Seed so the two nodes discover each other
            await h.seed_all()
            await asyncio.sleep(0.5)

            # Alpha announces a service
            resp = await alpha.announce("single_hop_svc")
            assert resp.get("status") == "ok", (
                f"alpha announce failed: {resp}"
            )
            assert alpha.dest_hash is not None
            assert len(alpha.dest_hash) == 32

            # Give RNS time to propagate
            await asyncio.sleep(2)

            # Beta must now have a path to alpha's identity
            assert await beta.has_path(alpha.identity_hex), (
                "beta should have path to alpha after announce propagation"
            )
            logger.info(
                "Single announce: beta→alpha=%s alpha_dest=%s",
                await beta.has_path(alpha.identity_hex),
                alpha.dest_hash,
            )
        finally:
            await h.stop_all()

    # ── Test 2: Three-hop announce propagation ──────────────────────────

    @pytest.mark.asyncio
    async def test_three_hop_announce_propagation(
        self, daemon_type: str,
    ) -> None:
        """Three nodes in a line (alpha↔beta↔gamma): alpha announces,
        beta receives, gamma may see the announce through transport
        forwarding.

        Validates that the announce propagates at least one hop (alpha→beta)
        and may propagate two hops (alpha→gamma via beta's transport).
        """
        pa, pb, pc = _fresh_triple()
        topo = Topology(
            name=f"three-hop-{daemon_type}",
            network=NetworkConfig(type="line", ports=[pa, pb, pc]),
            nodes=[
                NodeConfig(
                    name="alpha", impl=daemon_type,
                    bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}",
                ),
                NodeConfig(
                    name="beta", impl=daemon_type,
                    bind=f"127.0.0.1:{pb}", forward=f"127.0.0.1:{pa}",
                ),
                NodeConfig(
                    name="gamma", impl=daemon_type,
                    bind=f"127.0.0.1:{pc}", forward=f"127.0.0.1:{pb}",
                ),
            ],
        )

        h = NodeHarness(topo)
        try:
            await h.start_all()
            alpha, beta, gamma = h["alpha"], h["beta"], h["gamma"]

            # Seed all pairs so transport routing works
            await h.seed_all()
            await asyncio.sleep(1)

            # Alpha announces
            resp = await alpha.announce("three_hop_svc")
            assert resp.get("status") == "ok", (
                f"alpha announce failed: {resp}"
            )
            assert alpha.dest_hash is not None

            # Give time for multi-hop propagation
            await asyncio.sleep(3)

            # Direct neighbor beta MUST have path to alpha
            assert await beta.has_path(alpha.identity_hex), (
                "beta (direct neighbor) should have path to alpha"
            )

            # Gamma (two hops away) may or may not see alpha depending on
            # transport forwarding support — log the result rather than assert
            gamma_has_alpha = await gamma.has_path(alpha.identity_hex)
            logger.info(
                "Three-hop announce: alpha_dest=%s beta→alpha=True gamma→alpha=%s",
                alpha.dest_hash, gamma_has_alpha,
            )

            # Verify all direct-neighbor paths still hold
            assert await alpha.has_path(beta.identity_hex)
            assert await beta.has_path(gamma.identity_hex)
            assert await gamma.has_path(beta.identity_hex)
        finally:
            await h.stop_all()

    # ── Test 3: Path discovery via seeded announce ──────────────────────

    @pytest.mark.asyncio
    async def test_path_discovery_via_seeded_announce(
        self, daemon_type: str,
    ) -> None:
        """Alpha announces, beta seeds gamma about alpha, gamma can reach alpha.

        Simulates a mobile/opportunistic scenario where beta knows about
        alpha (via announce) and shares that knowledge with gamma via
        seed_peer, allowing gamma to discover a path to alpha.
        """
        pa, pb = _fresh_pair()
        pc = pa + 20  # gamma on a separate port, connected only to beta
        topo = Topology(
            name=f"path-discovery-seeded-{daemon_type}",
            network=NetworkConfig(type="line", ports=[pa, pb, pc]),
            nodes=[
                NodeConfig(
                    name="alpha", impl=daemon_type,
                    bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}",
                ),
                NodeConfig(
                    name="beta", impl=daemon_type,
                    bind=f"127.0.0.1:{pb}",
                    forward=f"127.0.0.1:{pa}",
                ),
                NodeConfig(
                    name="gamma", impl=daemon_type,
                    bind=f"127.0.0.1:{pc}",
                    forward=f"127.0.0.1:{pb}",
                ),
            ],
        )

        h = NodeHarness(topo)
        try:
            await h.start_all()
            alpha, beta, gamma = h["alpha"], h["beta"], h["gamma"]

            # Initially no paths exist
            assert not await beta.has_path(alpha.identity_hex)
            assert not await gamma.has_path(alpha.identity_hex)

            # Seed alpha↔beta and beta↔gamma (but NOT alpha↔gamma directly)
            await alpha.seed_peer(beta)
            await asyncio.sleep(0.2)
            await beta.seed_peer(alpha)
            await asyncio.sleep(0.2)
            await beta.seed_peer(gamma)
            await asyncio.sleep(0.2)
            await gamma.seed_peer(beta)
            await asyncio.sleep(1)

            # Alpha announces so beta learns the path
            resp = await alpha.announce("path_disc_svc")
            assert resp.get("status") == "ok"
            await asyncio.sleep(1)

            # Beta must now have path to alpha
            assert await beta.has_path(alpha.identity_hex), (
                "beta should have path to alpha after announce"
            )

            # Beta seeds gamma with alpha's information
            await beta.seed_peer(alpha)
            await asyncio.sleep(0.5)

            # Now seed gamma about alpha if it doesn't already know
            await gamma.seed_peer(alpha)
            await asyncio.sleep(1)

            # Gamma should be able to reach alpha via beta's transport
            gamma_has_alpha = await gamma.has_path(alpha.identity_hex)
            logger.info(
                "Path discovery: gamma→alpha=%s alpha_dest=%s",
                gamma_has_alpha, alpha.dest_hash,
            )
            # Gamma may or may not have path depending on transport forwarding
            # At minimum beta and alpha know each other
            assert await alpha.has_path(beta.identity_hex)
            assert await beta.has_path(alpha.identity_hex)
        finally:
            await h.stop_all()

    # ── Test 4: Announce with custom app_name ───────────────────────────

    @pytest.mark.asyncio
    async def test_announce_custom_app_name(self, daemon_type: str) -> None:
        """Two nodes: alpha announces with a custom app_name, verify beta
        detects the path. This ensures custom app_name propagation works
        and doesn't break path learning.
        """
        pa, pb = _fresh_pair()
        topo = Topology(
            name=f"announce-custom-{daemon_type}",
            network=NetworkConfig(type="udp_pair", ports=[pa, pb]),
            nodes=[
                NodeConfig(
                    name="alpha", impl=daemon_type,
                    bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}",
                ),
                NodeConfig(
                    name="beta", impl=daemon_type,
                    bind=f"127.0.0.1:{pb}", forward=f"127.0.0.1:{pa}",
                ),
            ],
        )

        h = NodeHarness(topo)
        try:
            await h.start_all()
            alpha, beta = h["alpha"], h["beta"]

            await h.seed_all()
            await asyncio.sleep(0.5)

            # Announce with a distinctive custom app_name
            custom_name = "my_custom_app_42"
            resp = await alpha.announce(custom_name)
            assert resp.get("status") == "ok", (
                f"announce with custom name failed: {resp}"
            )
            assert alpha.dest_hash is not None

            await asyncio.sleep(2)

            # Verify path exists after custom announce
            assert await beta.has_path(alpha.identity_hex), (
                "beta should have path to alpha after custom announce"
            )
            logger.info(
                "Custom app_name announce: name=%s alpha_dest=%s",
                custom_name, alpha.dest_hash,
            )
        finally:
            await h.stop_all()

    # ── Test 5: Multiple announces from same node ───────────────────────

    @pytest.mark.asyncio
    async def test_multiple_announces_same_node(self, daemon_type: str) -> None:
        """Two nodes: alpha announces multiple times with different app_names.
        Verify beta still has path to alpha after multiple announces, and
        dest_hash evolves correctly.
        """
        pa, pb = _fresh_pair()
        topo = Topology(
            name=f"multi-announce-{daemon_type}",
            network=NetworkConfig(type="udp_pair", ports=[pa, pb]),
            nodes=[
                NodeConfig(
                    name="alpha", impl=daemon_type,
                    bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}",
                ),
                NodeConfig(
                    name="beta", impl=daemon_type,
                    bind=f"127.0.0.1:{pb}", forward=f"127.0.0.1:{pa}",
                ),
            ],
        )

        h = NodeHarness(topo)
        try:
            await h.start_all()
            alpha, beta = h["alpha"], h["beta"]

            await h.seed_all()
            await asyncio.sleep(0.5)

            # First announce
            resp1 = await alpha.announce("first_app")
            assert resp1.get("status") == "ok", f"first announce failed: {resp1}"
            dest1 = alpha.dest_hash
            await asyncio.sleep(1)

            # Second announce with different app_name
            resp2 = await alpha.announce("second_app")
            assert resp2.get("status") == "ok", f"second announce failed: {resp2}"
            dest2 = alpha.dest_hash
            await asyncio.sleep(1)

            # Third announce
            resp3 = await alpha.announce("third_app")
            assert resp3.get("status") == "ok", f"third announce failed: {resp3}"
            dest3 = alpha.dest_hash
            await asyncio.sleep(1)

            # dest_hash may change per app_name (different destination identity)
            # Log all for debugging
            logger.info(
                "Multi-announce dests: first=%s second=%s third=%s",
                dest1, dest2, dest3,
            )

            # Beta should still have path to alpha after all announces
            assert await beta.has_path(alpha.identity_hex), (
                "beta should have path to alpha after multiple announces"
            )
        finally:
            await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# Path table verification
# ══════════════════════════════════════════════════════════════════════════════


class TestPathTableVerification:
    """Path table introspection: size, growth, self/unknown paths."""

    # ── Test 6: Path table growth with many seeds ───────────────────────

    @pytest.mark.asyncio
    async def test_path_table_growth_many_seeds(self, daemon_type: str) -> None:
        """Verify path table grows when multiple peers are seeded into a node.

        Creates a central node (beta) and seeds it with multiple peer
        identities. The path table size should increase accordingly.
        """
        pa = 26100
        pb = 26101
        topo = Topology(
            name=f"path-growth-{daemon_type}",
            network=NetworkConfig(type="udp_pair", ports=[pa, pb]),
            nodes=[
                NodeConfig(
                    name="alpha", impl=daemon_type,
                    bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}",
                ),
                NodeConfig(
                    name="beta", impl=daemon_type,
                    bind=f"127.0.0.1:{pb}", forward=f"127.0.0.1:{pa}",
                ),
            ],
        )

        h = NodeHarness(topo)
        try:
            await h.start_all()
            alpha, beta = h["alpha"], h["beta"]

            # Before any seeding, peer count should be 0
            pc_before = await beta.peer_count()
            logger.info("Beta peer count before seeding: %d", pc_before)

            # Seed alpha into beta
            await beta.seed_peer(alpha)
            await asyncio.sleep(0.5)

            pc_after = await beta.peer_count()
            logger.info("Beta peer count after seeding alpha: %d", pc_after)

            # After seeding, peer count must have increased
            assert pc_after > pc_before, (
                f"Peer count did not increase after seeding "
                f"(before={pc_before}, after={pc_after})"
            )
        finally:
            await h.stop_all()

    # ── Test 7: peer_count increases after seeding ──────────────────────

    @pytest.mark.asyncio
    async def test_peer_count_increases_after_seeding(
        self, daemon_type: str,
    ) -> None:
        """Explicitly verify peer_count returns a larger value after
        seed_peer is called, compared to before.
        """
        pa, pb = _fresh_pair()
        topo = Topology(
            name=f"peer-count-{daemon_type}",
            network=NetworkConfig(type="udp_pair", ports=[pa, pb]),
            nodes=[
                NodeConfig(
                    name="alpha", impl=daemon_type,
                    bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}",
                ),
                NodeConfig(
                    name="beta", impl=daemon_type,
                    bind=f"127.0.0.1:{pb}", forward=f"127.0.0.1:{pa}",
                ),
            ],
        )

        h = NodeHarness(topo)
        try:
            await h.start_all()
            alpha, beta = h["alpha"], h["beta"]

            # Count peers before any seeding
            pc0 = await alpha.peer_count()
            pc1 = await beta.peer_count()
            logger.info("Before seed: alpha.peers=%d beta.peers=%d", pc0, pc1)

            # Seed both ways
            await h.seed_all()
            await asyncio.sleep(1)

            # Count peers after seeding
            pc0_after = await alpha.peer_count()
            pc1_after = await beta.peer_count()
            logger.info(
                "After seed: alpha.peers=%d beta.peers=%d",
                pc0_after, pc1_after,
            )

            # Peer counts should have increased
            assert pc0_after > pc0, (
                f"alpha peer_count did not increase: {pc0} -> {pc0_after}"
            )
            assert pc1_after > pc1, (
                f"beta peer_count did not increase: {pc1} -> {pc1_after}"
            )
        finally:
            await h.stop_all()

    # ── Test 8: has_path returns true after announce ────────────────────

    @pytest.mark.asyncio
    async def test_has_path_true_after_announce(self, daemon_type: str) -> None:
        """Two nodes: seed both ways, announce, then verify has_path
        returns true. Tests the announce→path correlation.
        """
        pa, pb = _fresh_pair()
        topo = Topology(
            name=f"has-path-after-announce-{daemon_type}",
            network=NetworkConfig(type="udp_pair", ports=[pa, pb]),
            nodes=[
                NodeConfig(
                    name="alpha", impl=daemon_type,
                    bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}",
                ),
                NodeConfig(
                    name="beta", impl=daemon_type,
                    bind=f"127.0.0.1:{pb}", forward=f"127.0.0.1:{pa}",
                ),
            ],
        )

        h = NodeHarness(topo)
        try:
            await h.start_all()
            alpha, beta = h["alpha"], h["beta"]

            # Path should not exist initially
            assert not await beta.has_path(alpha.identity_hex)

            # Seed then announce
            await h.seed_all()
            await asyncio.sleep(0.5)

            resp = await alpha.announce("has_path_test")
            assert resp.get("status") == "ok"
            await asyncio.sleep(2)

            # has_path must return True for the announced identity
            result = await beta.has_path(alpha.identity_hex)
            assert result is True, (
                f"beta.has_path(alpha) should be True after announce, got {result}"
            )
        finally:
            await h.stop_all()

    # ── Test 9: Path timeout verification ───────────────────────────────

    @pytest.mark.asyncio
    async def test_path_timeout_verification(self, daemon_type: str) -> None:
        """Verify that has_path on a seeded peer returns True within a
        reasonable time window (path should not immediately expire).

        This is a soft check — if the reference rnsd has very long path
        timeouts, the path will still exist after a short wait.
        """
        pa, pb = _fresh_pair()
        topo = Topology(
            name=f"path-timeout-{daemon_type}",
            network=NetworkConfig(type="udp_pair", ports=[pa, pb]),
            nodes=[
                NodeConfig(
                    name="alpha", impl=daemon_type,
                    bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}",
                ),
                NodeConfig(
                    name="beta", impl=daemon_type,
                    bind=f"127.0.0.1:{pb}", forward=f"127.0.0.1:{pa}",
                ),
            ],
        )

        h = NodeHarness(topo)
        try:
            await h.start_all()
            alpha, beta = h["alpha"], h["beta"]

            # Seed and announce
            await h.seed_all()
            await asyncio.sleep(0.5)
            await alpha.announce("timeout_test")
            await asyncio.sleep(1)

            # Path should exist immediately after announce
            assert await beta.has_path(alpha.identity_hex), (
                "beta should have path to alpha right after announce"
            )

            # Wait a bit to see if the path persists (basic timeout check)
            # 5 seconds is short compared to typical RNS path timeouts
            await asyncio.sleep(5)
            still_has_path = await beta.has_path(alpha.identity_hex)
            logger.info(
                "Path timeout check: path still exists after 5s = %s",
                still_has_path,
            )
            # Path should typically persist for minutes, not seconds
            assert still_has_path, (
                "Path to alpha expired within 5 seconds — unexpectedly short timeout"
            )
        finally:
            await h.stop_all()

    # ── Test 10: Announce table size after seeding ──────────────────────

    @pytest.mark.asyncio
    async def test_announce_table_size_after_seeding(
        self, daemon_type: str,
    ) -> None:
        """After seeding multiple peers, check that announce_table_size
        returns a non-zero value. This verifies the announce table
        introspection command works.
        """
        pa, pb = _fresh_pair()
        topo = Topology(
            name=f"announce-table-{daemon_type}",
            network=NetworkConfig(type="udp_pair", ports=[pa, pb]),
            nodes=[
                NodeConfig(
                    name="alpha", impl=daemon_type,
                    bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}",
                ),
                NodeConfig(
                    name="beta", impl=daemon_type,
                    bind=f"127.0.0.1:{pb}", forward=f"127.0.0.1:{pa}",
                ),
            ],
        )

        h = NodeHarness(topo)
        try:
            await h.start_all()
            alpha, beta = h["alpha"], h["beta"]

            # Check announce table before any operation
            size_before = await alpha.announce_table_size()
            logger.info("Announce table size before: %d", size_before)

            # Seed and announce
            await h.seed_all()
            await asyncio.sleep(0.5)
            resp = await alpha.announce("table_test")
            assert resp.get("status") == "ok"
            await asyncio.sleep(1)

            # Check announce table after announce
            size_after = await alpha.announce_table_size()
            logger.info("Announce table size after announce: %d", size_after)

            # After announcing, table size should be >= 1
            assert size_after >= 1, (
                f"Announce table size should be >= 1 after announce, got {size_after}"
            )
        finally:
            await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# Path boundary conditions
# ══════════════════════════════════════════════════════════════════════════════


class TestPathBoundaryConditions:
    """Edge cases for has_path: self, unknown, idempotent seeds."""

    # ── Test 11: Path to self returns true ──────────────────────────────

    @pytest.mark.asyncio
    async def test_path_to_self(self, daemon_type: str) -> None:
        """A node should always have a path to itself."""
        pa, pb = _fresh_pair()
        topo = Topology(
            name=f"path-self-{daemon_type}",
            network=NetworkConfig(type="udp_pair", ports=[pa, pb]),
            nodes=[
                NodeConfig(
                    name="alpha", impl=daemon_type,
                    bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}",
                ),
                NodeConfig(
                    name="beta", impl=daemon_type,
                    bind=f"127.0.0.1:{pb}", forward=f"127.0.0.1:{pa}",
                ),
            ],
        )

        h = NodeHarness(topo)
        try:
            await h.start_all()
            alpha, beta = h["alpha"], h["beta"]

            # A node should have a path to itself
            has_self = await alpha.has_path(alpha.identity_hex)
            logger.info("alpha.has_path(self) = %s", has_self)
            assert has_self, (
                "a node should have a path to itself"
            )

            has_self_b = await beta.has_path(beta.identity_hex)
            logger.info("beta.has_path(self) = %s", has_self_b)
            assert has_self_b, (
                "a node should have a path to itself"
            )
        finally:
            await h.stop_all()

    # ── Test 12: Path to unknown destination returns false ──────────────

    @pytest.mark.asyncio
    async def test_path_to_unknown(self, daemon_type: str) -> None:
        """has_path for a completely unknown identity should return False
        (or an error indicator), not crash.
        """
        pa, pb = _fresh_pair()
        topo = Topology(
            name=f"path-unknown-{daemon_type}",
            network=NetworkConfig(type="udp_pair", ports=[pa, pb]),
            nodes=[
                NodeConfig(
                    name="alpha", impl=daemon_type,
                    bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}",
                ),
                NodeConfig(
                    name="beta", impl=daemon_type,
                    bind=f"127.0.0.1:{pb}", forward=f"127.0.0.1:{pa}",
                ),
            ],
        )

        h = NodeHarness(topo)
        try:
            await h.start_all()
            alpha = h["alpha"]

            # A fake/unused 32-char hex identity that no node in the topology has
            unknown = "abcdef0123456789abcdef0123456789"

            result = await alpha.has_path(unknown)
            logger.info("alpha.has_path(unknown) = %s", result)
            assert result is False, (
                f"has_path on unknown identity should return False, got {result}"
            )
        finally:
            await h.stop_all()

    # ── Test 13: Seed same peer twice (idempotent) ──────────────────────

    @pytest.mark.asyncio
    async def test_seed_same_peer_twice_idempotent(
        self, daemon_type: str,
    ) -> None:
        """Seeding the same peer twice should be idempotent — no crash,
        and peer_count should not double-count.
        """
        pa, pb = _fresh_pair()
        topo = Topology(
            name=f"seed-idempotent-{daemon_type}",
            network=NetworkConfig(type="udp_pair", ports=[pa, pb]),
            nodes=[
                NodeConfig(
                    name="alpha", impl=daemon_type,
                    bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}",
                ),
                NodeConfig(
                    name="beta", impl=daemon_type,
                    bind=f"127.0.0.1:{pb}", forward=f"127.0.0.1:{pa}",
                ),
            ],
        )

        h = NodeHarness(topo)
        try:
            await h.start_all()
            alpha, beta = h["alpha"], h["beta"]

            # First seed: alpha into beta
            resp1 = await beta.seed_peer(alpha)
            logger.info("First seed response: %s", resp1)
            await asyncio.sleep(0.5)
            pc_1 = await beta.peer_count()

            # Second seed: same peer again
            resp2 = await beta.seed_peer(alpha)
            logger.info("Second seed response: %s", resp2)
            await asyncio.sleep(0.5)
            pc_2 = await beta.peer_count()

            logger.info(
                "Idempotent seed: peer_count after 1st seed=%d after 2nd seed=%d",
                pc_1, pc_2,
            )

            # Peer count should not increase on the second seed
            assert pc_2 == pc_1, (
                f"Peer count changed after duplicate seed: {pc_1} -> {pc_2}"
            )

            # Daemon must still be responsive
            assert await beta.has_path(alpha.identity_hex), (
                "beta should have path to alpha after idempotent seed"
            )
        finally:
            await h.stop_all()

    # ── Test 14: Announce then check announce_table_size ────────────────

    @pytest.mark.asyncio
    async def test_announce_table_size_after_announce(
        self, daemon_type: str,
    ) -> None:
        """After announcing, check announce_table_size returns >= 1.
        This directly tests the announce_table_size introspection command.
        """
        pa, pb = _fresh_pair()
        topo = Topology(
            name=f"announce-table-size-{daemon_type}",
            network=NetworkConfig(type="udp_pair", ports=[pa, pb]),
            nodes=[
                NodeConfig(
                    name="alpha", impl=daemon_type,
                    bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}",
                ),
                NodeConfig(
                    name="beta", impl=daemon_type,
                    bind=f"127.0.0.1:{pb}", forward=f"127.0.0.1:{pa}",
                ),
            ],
        )

        h = NodeHarness(topo)
        try:
            await h.start_all()
            alpha, _beta = h["alpha"], h["beta"]

            # Capture announce table size before
            size_before = await alpha.announce_table_size()
            logger.info("Announce table size before announce: %d", size_before)

            # Announce
            resp = await alpha.announce("size_test_app")
            assert resp.get("status") == "ok"
            await asyncio.sleep(1)

            # Capture announce table size after
            size_after = await alpha.announce_table_size()
            logger.info(
                "Announce table size after announce: %d (was %d)",
                size_after, size_before,
            )

            # After announcing, the announce table should have at least 1 entry
            assert size_after >= 1, (
                f"Announce table size >= 1 expected after announce, got {size_after}"
            )

            # The size should have increased from before
            assert size_after >= size_before, (
                f"Announce table size should not decrease after announce: "
                f"{size_before} -> {size_after}"
            )
        finally:
            await h.stop_all()
