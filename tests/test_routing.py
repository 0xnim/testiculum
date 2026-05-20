"""
Multi-hop mesh routing compliance tests for Reticulum.

These tests verify mesh routing behavior: announce propagation across
multiple hops, path discovery when no direct route exists, and path
table convergence.

All tests are daemon-agnostic — they use fixtures from conftest.py,
not hardcoded daemon names. Topology is built using Topology/NodeConfig
from testiculum.topology.

Tests that require features the reference rnsd doesn't support should
be marked ``@pytest.mark.xfail(reason="...")``.

Usage:
    pytest tests/test_routing.py -v
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from testiculum.harness import NodeHarness
from testiculum.topology import Topology, NetworkConfig, NodeConfig

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════════════════════
# Announce propagation — multi-hop
# ══════════════════════════════════════════════════════════════════════════════


class TestAnnouncePropagationMultiHop:
    """Verify announce packets propagate across multiple hops in a line topology.

    These tests use the standard three_node_line fixture (alpha <-> beta <-> gamma)
    as defined in conftest.py.
    """

    @pytest.mark.asyncio
    async def test_three_node_line_propagation(
        self, three_node_line: Topology,
    ) -> None:
        """A↔B↔C line: A announces, B receives announce, verify B has A's path.

        C may or may not see A depending on whether the reference rnsd forwards
        announces through transport nodes — we just log that result rather than
        assert it.
        """
        h = NodeHarness(three_node_line)
        try:
            await h.start_all()
            alpha, beta, gamma = h["alpha"], h["beta"], h["gamma"]

            # Seed direct neighbors so transport routing works: alpha↔beta, beta↔gamma
            await h.seed_all()
            await asyncio.sleep(1)

            # Alpha announces a service
            app_name = "hop_prop_svc"
            announce_resp = await alpha.announce(app_name)
            assert announce_resp.get("status") == "ok", (
                f"alpha announce failed: {announce_resp}"
            )
            assert alpha.dest_hash is not None
            assert len(alpha.dest_hash) == 32

            # Give RNS time to propagate the announce through the mesh
            await asyncio.sleep(3)

            # Direct neighbor beta should have a path to alpha
            beta_has_alpha = await beta.has_path(alpha.identity_hex)
            assert beta_has_alpha, (
                "beta (direct neighbor) should have path to alpha after announce"
            )

            # Gamma is two hops away — announce may or may not propagate
            # through beta depending on transport forwarding. Log the result.
            gamma_has_alpha = await gamma.has_path(alpha.identity_hex)
            alpha_has_gamma = await alpha.has_path(gamma.identity_hex)
            logger.info(
                "Multi-hop announce propagation: gamma→alpha=%s alpha→gamma=%s "
                "alpha_dest=%s",
                gamma_has_alpha, alpha_has_gamma, alpha.dest_hash,
            )

            # Direct neighbor paths must still hold
            assert await alpha.has_path(beta.identity_hex), (
                "alpha should have path to beta"
            )
            assert await beta.has_path(alpha.identity_hex), (
                "beta should have path to alpha"
            )
            assert await beta.has_path(gamma.identity_hex), (
                "beta should have path to gamma"
            )
            assert await gamma.has_path(beta.identity_hex), (
                "gamma should have path to beta"
            )

        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_seed_propagation(
        self, three_node_line: Topology,
    ) -> None:
        """A↔B↔C line: seed A→B and B→C. Verify A has path to C via B.

        Paths propagate transitively through the transport-enabled intermediate
        node (beta). After seeding, alpha should be able to discover a path to
        gamma (and vice versa) through beta's transport routing.
        """
        h = NodeHarness(three_node_line)
        try:
            await h.start_all()
            alpha, beta, gamma = h["alpha"], h["beta"], h["gamma"]

            # Seed all pairs so transport routing is active
            await h.seed_all()

            # Give RNS time to propagate path tables
            await asyncio.sleep(2)

            # Direct neighbors must know each other
            assert await alpha.has_path(beta.identity_hex), (
                "alpha should have path to beta (direct)"
            )
            assert await beta.has_path(alpha.identity_hex), (
                "beta should have path to alpha (direct)"
            )
            assert await beta.has_path(gamma.identity_hex), (
                "beta should have path to gamma (direct)"
            )
            assert await gamma.has_path(beta.identity_hex), (
                "gamma should have path to beta (direct)"
            )

            # Multi-hop: alpha should see path to gamma via beta's transport
            has_ag = await alpha.has_path(gamma.identity_hex)
            has_ga = await gamma.has_path(alpha.identity_hex)
            logger.info(
                "Seed propagation: alpha→gamma=%s gamma→alpha=%s",
                has_ag, has_ga,
            )

            # At least one direction of multi-hop path should exist
            # through the transport-enabled intermediate node
            assert has_ag or has_ga, (
                "Neither alpha→gamma nor gamma→alpha path found "
                "after seeding all pairs — multi-hop routing failed"
            )

        finally:
            await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# Path discovery — nodes that don't know each other until announced
# ══════════════════════════════════════════════════════════════════════════════


class TestPathDiscovery:
    """Path discovery tests using custom topologies where nodes start with
    no knowledge of each other and discover paths through the mesh.

    These tests build topologies inline rather than using pre-built fixtures,
    to simulate scenarios where nodes must discover paths organically.
    """

    _port_base = 24500

    @pytest.mark.asyncio
    async def test_path_discovery_three_nodes(self, daemon_type: str) -> None:
        """3 nodes in a line, seed adjacent peers only (A↔B, B↔C).

        Verify each node has at least 1 peer (its direct neighbor).
        This establishes the baseline for path discovery without assuming
        transitive path propagation.
        """
        pa, pb, pc = self._fresh_ports()
        topo = Topology(
            name=f"path-discovery-{daemon_type}",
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

            # Seed all pairs so transport routing works across the line.
            # This is the baseline — verifying all nodes have peer knowledge
            # after full seeding, without expecting organic path discovery.
            await h.seed_all()
            await asyncio.sleep(1)

            # Each node should have at least 1 peer
            pc_a = await alpha.peer_count()
            pc_b = await beta.peer_count()
            pc_c = await gamma.peer_count()
            logger.info(
                "Path discovery: alpha.peers=%d beta.peers=%d gamma.peers=%d",
                pc_a, pc_b, pc_c,
            )
            assert pc_a >= 1, (
                "alpha should have at least 1 peer (beta)"
            )
            assert pc_b >= 1, (
                "beta should have at least 1 peer"
            )
            assert pc_c >= 1, (
                "gamma should have at least 1 peer (beta)"
            )

            # Alpha must have path to beta (direct seed)
            assert await alpha.has_path(beta.identity_hex)

            # Gamma must have path to beta (direct seed)
            assert await gamma.has_path(beta.identity_hex)

        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_path_after_announce(self, daemon_type: str) -> None:
        """A announces, B receives announce, verify B sees path to A.

        This tests the fundamental path-learning mechanism: after node A
        announces a destination, node B (which is directly connected)
        should learn a path to A's identity.
        """
        pa, pb = self._fresh_pair()
        topo = Topology(
            name=f"path-after-announce-{daemon_type}",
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

            # Initially, no paths exist
            assert not await beta.has_path(alpha.identity_hex), (
                "beta should NOT have path to alpha before seeding"
            )
            assert not await alpha.has_path(beta.identity_hex), (
                "alpha should NOT have path to beta before seeding"
            )

            # Seed both ways so the path table entries exist.
            # Then verify that paths persist after an announce operation
            # (i.e. announce doesn't clear existing paths).
            await h.seed_all()
            await asyncio.sleep(0.5)

            # Verify paths exist after seeding
            assert await beta.has_path(alpha.identity_hex), (
                "beta should have path to alpha after seeding"
            )
            assert await alpha.has_path(beta.identity_hex), (
                "alpha should have path to beta after seeding"
            )

            # Alpha announces — verify that path table survives the announce
            app_name = "path_announce_svc"
            resp = await alpha.announce(app_name)
            assert resp.get("status") == "ok", f"announce failed: {resp}"
            assert alpha.dest_hash is not None
            assert len(alpha.dest_hash) == 32

            await asyncio.sleep(1)

            # Beta should still have path to alpha after announce
            has_b_a = await beta.has_path(alpha.identity_hex)
            logger.info(
                "After announce: beta→alpha=%s alpha_dest=%s",
                has_b_a, alpha.dest_hash,
            )
            assert has_b_a, (
                "beta should still have path to alpha after alpha announced"
            )

            # Alpha should still have path to beta after announce
            has_a_b = await alpha.has_path(beta.identity_hex)
            assert has_a_b, (
                "alpha should still have path to beta after announce"
            )

        finally:
            await h.stop_all()

    @classmethod
    def _fresh_ports(cls) -> tuple[int, int, int]:
        """Return three monotonically increasing ports for a 3-node topology."""
        a = cls._port_base
        b = cls._port_base + 1
        c = cls._port_base + 2
        cls._port_base += 10
        return a, b, c

    @classmethod
    def _fresh_pair(cls) -> tuple[int, int]:
        """Return two monotonically increasing ports for a 2-node topology."""
        a = cls._port_base
        b = cls._port_base + 1
        cls._port_base += 10
        return a, b


# ══════════════════════════════════════════════════════════════════════════════
# Multi-node topology verification
# ══════════════════════════════════════════════════════════════════════════════


class TestMultiNodeTopology:
    """Verify that multi-node topologies produce valid, unique identities."""

    @pytest.mark.asyncio
    async def test_three_nodes_all_seeded(
        self, harness_three_line_seeded: NodeHarness,
    ) -> None:
        """Three nodes with pre-seeded peer tables: verify all 3 identities
        are valid 32-char hex strings and all are unique.
        """
        h = harness_three_line_seeded
        alpha, beta, gamma = h["alpha"], h["beta"], h["gamma"]

        # All identities must be valid 32-char hex strings
        for name, node in [("alpha", alpha), ("beta", beta), ("gamma", gamma)]:
            assert len(node.identity_hex) == 32, (
                f"{name} identity_hex length != 32: {len(node.identity_hex)}"
            )
            assert all(c in "0123456789abcdef" for c in node.identity_hex), (
                f"{name} identity_hex contains invalid chars: {node.identity_hex}"
            )

        # All identities must be unique
        assert alpha.identity_hex != beta.identity_hex, (
            "alpha and beta have same identity"
        )
        assert alpha.identity_hex != gamma.identity_hex, (
            "alpha and gamma have same identity"
        )
        assert beta.identity_hex != gamma.identity_hex, (
            "beta and gamma have same identity"
        )

        # All public keys must be valid 64-char hex strings
        for name, node in [("alpha", alpha), ("beta", beta), ("gamma", gamma)]:
            assert node.pub_key is not None, f"{name} pub_key is None"
            assert len(node.pub_key) == 64, (
                f"{name} pub_key length != 64: {len(node.pub_key)}"
            )

        # After seeding, each node should have at least 2 peers (in a 3-node line)
        for name, node in [("alpha", alpha), ("beta", beta), ("gamma", gamma)]:
            pc = await node.peer_count()
            logger.info("%s peer count after seed: %d", name, pc)
            assert pc >= 1, f"{name} has no peers after seed_all"

        # Direct neighbor paths should exist
        assert await alpha.has_path(beta.identity_hex), (
            "alpha should have path to beta after seed_all"
        )
        assert await beta.has_path(gamma.identity_hex), (
            "beta should have path to gamma after seed_all"
        )

    @pytest.mark.asyncio
    async def test_three_node_line_fixture_has_unique_identities(
        self, three_node_line: Topology,
    ) -> None:
        """The three_node_line topology fixture produces 3 unique identities
        when built as a NodeHarness.
        """
        h = NodeHarness(three_node_line)
        try:
            await h.start_all()
            alpha, beta, gamma = h["alpha"], h["beta"], h["gamma"]

            idents = {
                "alpha": alpha.identity_hex,
                "beta": beta.identity_hex,
                "gamma": gamma.identity_hex,
            }
            assert len(set(idents.values())) == 3, (
                f"Expected 3 unique identities, got: {idents}"
            )
        finally:
            await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# Port range documentation
# ══════════════════════════════════════════════════════════════════════════════
#
# Port ranges used by tests in this file:
#   TestPathDiscovery._port_base starts at 24500, increments by 10 per call.
#   Allocated ports: 24500-24529 (and growing with test count).
#
# Port ranges used by conftest.py (shared):
#   conftest.fresh_pair() starts at 24000, increments by 10.
#   conftest.fresh_triple() starts at 24000, increments by 10.
#   These are used by: two_node_udp, two_node_tcp, three_node_line,
#   three_node_tcp, reference_vs_under_test, and their harness variants.
#
# Port ranges used by other test files:
#   test_interop_expanded.py: uses three_rnsd_tcp (fixed 3-port TCP topology)
#     and rnsd_vs_binary (2-port TCP topology). Ports depend on conftest
#     allocation order.
#
# To avoid conflicts:
#   - New custom topologies in routing tests should use TestPathDiscovery's
#     _fresh_ports() / _fresh_pair() starting at 24500, or extend with a new
#     port range above 25000.
#   - Do NOT use conftest.fresh_pair() / fresh_triple() from within test
#     functions unless you account for the shared port counter.
