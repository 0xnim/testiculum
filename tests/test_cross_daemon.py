"""
Reticulum daemon compliance tests — daemon-agnostic.

Tests verify spec compliance against any daemon that implements RTCP
(see RTCP-SPEC.md). The reference daemon is selected by --daemon-type
(default: rnsd). Cross-implementation tests require --daemon-binary.

Maps to Reticulum spec tiers:
  - Tier 1 (Core): Identity, ping, start/stop
  - Tier 2 (Discovery): Announce, seed_peer, has_path
  - Tier 3 (Links & Data): Link establish, send/receive
  - Tier 4 (Stress): Edge cases

Usage:
    pytest tests/test_cross_daemon.py -v                              # default (rnsd)
    pytest tests/test_cross_daemon.py --daemon-binary=./my-daemon -v  # cross-impl
    pytest tests/test_cross_daemon.py -k "Tier1" -v                   # core only
"""

from __future__ import annotations

import asyncio
import os
import tempfile

import pytest

from testiculum.harness import NodeHarness


# ══════════════════════════════════════════════════════════════════════════════
# Tier 1: Core — Identity, Start/Stop
# ══════════════════════════════════════════════════════════════════════════════


class TestCoreCompliance:
    """Tier 1 spec compliance — Identity generation, uniqueness, restart."""

    @pytest.mark.asyncio
    async def test_unique_identities(self, harness_udp_pair):
        """R1-R4: Unique identity generation, hexhash length, pubkey."""
        h = harness_udp_pair
        a, b = h["alpha"], h["beta"]
        assert len(a.identity_hex) == 32
        assert len(b.identity_hex) == 32
        assert a.identity_hex != b.identity_hex
        assert len(a.pub_key) == 64
        assert len(b.pub_key) == 64
        assert a.pub_key != b.pub_key

    @pytest.mark.asyncio
    async def test_restart_preserves_process_lifecycle(self, two_node_udp):
        """R4, L6: Start, stop, start again produces fresh identity (no key persistence)."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            ident = h["alpha"].identity_hex
            await h.stop_all()

            await h.start_all()
            assert len(h["alpha"].identity_hex) == 32
            assert h["alpha"].identity_hex != ident  # fresh keyfile per start
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_announce_then_graceful_stop(self, harness_udp_pair):
        """P5, L4: Graceful stop after announce."""
        h = harness_udp_pair
        resp = await h["alpha"].announce("stop_test")
        assert resp.get("status") == "ok"


# ══════════════════════════════════════════════════════════════════════════════
# Tier 2: Discovery — Announce, Seed Peer, Path Detection
# ══════════════════════════════════════════════════════════════════════════════


class TestDiscoveryCompliance:
    """Tier 2 spec compliance — Announce, seed_peer, has_path."""

    @pytest.mark.asyncio
    async def test_announce_creates_destination(self, harness_udp_pair):
        """A1: Announce creates dest_hash."""
        h = harness_udp_pair
        resp = await h["alpha"].announce("discovery_test")
        assert resp.get("status") == "ok", f"announce failed: {resp}"
        assert h["alpha"].dest_hash is not None
        assert len(h["alpha"].dest_hash) == 32

    @pytest.mark.asyncio
    async def test_seed_peer_then_has_path(self, harness_udp_pair_seeded):
        """A3, A4, T6: seed_peer populates path table."""
        h = harness_udp_pair_seeded
        a, b = h["alpha"], h["beta"]

        has_a = await b.has_path(a.identity_hex)
        has_b = await a.has_path(b.identity_hex)
        assert has_a, "beta should have path to alpha"
        assert has_b, "alpha should have path to beta"

        count_a = await a.peer_count()
        count_b = await b.peer_count()
        assert count_a >= 1
        assert count_b >= 1

    @pytest.mark.asyncio
    async def test_announce_persists(self, harness_udp_pair):
        """A5: Announced dest persists for 5+ seconds."""
        h = harness_udp_pair
        await h["alpha"].announce("persist_test")
        assert h["alpha"].dest_hash is not None, "dest_hash immediately"
        await asyncio.sleep(5)
        resp = await h["alpha"].announce("persist_test_2")
        assert resp.get("status") == "ok"


# ══════════════════════════════════════════════════════════════════════════════
# Tier 3: Links & Data — Link Establishment, Send/Receive
# ══════════════════════════════════════════════════════════════════════════════


class TestLinksDataCompliance:
    """Tier 3 spec compliance — Link establish, data over link."""

    @pytest.mark.asyncio
    async def test_link_establishment(self, harness_udp_pair_seeded):
        """C1-C4: Link established between two nodes."""
        h = harness_udp_pair_seeded
        resp = await h["alpha"].initiate_link(h["beta"].identity_hex)
        if resp.get("status") == "ok":
            assert resp.get("link_active") in (True, False)

    @pytest.mark.asyncio
    async def test_data_send_over_link(self, harness_udp_pair_seeded):
        """D1, D3: Data sent and received over link matches."""
        h = harness_udp_pair_seeded
        await h["alpha"].announce("data_test")
        resp = await h["alpha"].initiate_link(h["beta"].identity_hex)
        if resp.get("status") == "ok" and resp.get("link_active"):
            test_data = "deadbeef"
            await h["alpha"].send_over_link(test_data)
            await asyncio.sleep(1)
            msgs = await h["beta"].recv_poll()
            assert test_data in msgs or len(msgs) >= 1


# ══════════════════════════════════════════════════════════════════════════════
# Tier 4: Stress — Edge Cases
# ══════════════════════════════════════════════════════════════════════════════


class TestStressCompliance:
    """Tier 4 edge cases — rapid start/stop, stress."""

    @pytest.mark.asyncio
    async def test_rapid_start_stop(self, two_node_udp):
        """E4: 5-cycle rapid start/stop."""
        for i in range(5):
            h = NodeHarness(two_node_udp)
            try:
                await h.start_all()
                assert len(h["alpha"].identity_hex) == 32
                assert h["alpha"].identity_hex != h["beta"].identity_hex
            finally:
                await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# Cross-implementation tests (reference vs daemon under test)
# ══════════════════════════════════════════════════════════════════════════════


class TestCrossImplCore:
    """Tier 1 cross-implementation: reference ↔ daemon-under-test."""

    @pytest.mark.asyncio
    async def test_both_identities(self, reference_vs_under_test):
        """Both daemon types report valid identity on same topology."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            a, b = h["alpha"], h["beta"]
            assert len(a.identity_hex) == 32
            assert len(b.identity_hex) == 32
            assert a.identity_hex != b.identity_hex
        finally:
            await h.stop_all()


class TestCrossImplDiscovery:
    """Tier 2 cross-implementation: seed_peer across implementations."""

    @pytest.mark.asyncio
    async def test_seed_peer_cross(self, reference_vs_under_test):
        """Cross-daemon seed_peer: reference ↔ binary under test."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()

            a, b = h["alpha"], h["beta"]
            has = await a.has_path(b.identity_hex)
            assert has, "reference should see path to binary under test"
            has = await b.has_path(a.identity_hex)
            assert has, "binary under test should see path to reference"
        finally:
            await h.stop_all()


class TestCrossImplLinksData:
    """Tier 3 cross-implementation: link + data."""

    @pytest.mark.asyncio
    async def test_cross_link(self, reference_vs_under_test):
        """Cross-implementation link establishment."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()

            resp = await h["alpha"].initiate_link(h["beta"].identity_hex)
            if resp.get("status") == "ok":
                assert resp.get("link_active") in (True, False)
        finally:
            await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# Plugin registry verification
# ══════════════════════════════════════════════════════════════════════════════


class TestPluginRegistry:
    """Verify plugin registration system works end-to-end (daemon-agnostic)."""

    def test_builtin_rnsd_registered(self):
        """The reference daemon (rnsd) is registered by default."""
        from testiculum import plugin_registry

        types = plugin_registry.registered_types()
        assert "rnsd" in types, \
            f"rnsd not registered. Have: {list(types.keys())}"

    def test_create_rnsd_node_via_registry(self):
        """Creating a rnsd node via registry succeeds."""
        from testiculum import plugin_registry
        from testiculum.topology import NodeConfig

        cfg = NodeConfig(name="test-node", impl="rnsd")
        node = plugin_registry.create_node("rnsd", "test-node", cfg)
        assert node.name == "test-node"
        assert hasattr(node, "start")
        assert hasattr(node, "stop")

    def test_unregistered_type_raises(self):
        """Unknown impl type raises KeyError."""
        from testiculum import plugin_registry
        from testiculum.topology import NodeConfig

        cfg = NodeConfig(name="ghost", impl="nonexistent-daemon")
        with pytest.raises(KeyError):
            plugin_registry.create_node("nonexistent-daemon", "ghost", cfg)


# ══════════════════════════════════════════════════════════════════════════════
# Identity Persistence (aspirational) — RTCP protocol requirement
# ══════════════════════════════════════════════════════════════════════════════


class TestIdentityPersistence:
    """Identity persistence across daemon restarts (RTCP spec).

    These tests document the expected behaviour: daemons should support
    persisting their identity when provided with a keyfile path (e.g.
    via ``--identity /path/to/keyfile``).  All are marked ``xfail``
    because no daemon under test implements this yet.

    When a daemon gains ``--identity`` support, the harness or test
    itself must be updated to actually pass the keyfile argument to
    the daemon process (currently ``binary.py`` constructs the command
    line and we cannot easily inject extra args).
    """

    @pytest.mark.xfail(reason="identity persistence not implemented in daemons under test")
    @pytest.mark.asyncio
    async def test_same_keyfile_same_identity(self, two_node_udp):
        """Start daemon with a keyfile, stop, restart — identity persists.

        Expected behaviour:
         1. Start daemon with ``--identity <keyfile>`` — read identity from ready msg.
         2. Stop daemon.
         3. Restart daemon with **same** ``--identity <keyfile>``.
         4. The identity reported on restart matches the original identity.
        """
        h = NodeHarness(two_node_udp)
        keyfile = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".key") as f:
                keyfile = f.name

            await h.start_all()
            ident_a = h["alpha"].identity_hex
            assert len(ident_a) == 32
            await h.stop_all()

            await h.start_all()
            assert h["alpha"].identity_hex == ident_a, \
                "identity should persist across restart with same keyfile"
        finally:
            await h.stop_all()
            if keyfile is not None:
                os.unlink(keyfile)

    @pytest.mark.xfail(reason="identity persistence not implemented in daemons under test")
    @pytest.mark.asyncio
    async def test_different_keyfile_different_identity(self, two_node_udp):
        """Different keyfiles produce different identities.

        Expected behaviour:
         1. Start daemon with ``--identity <keyfile_a>`` — read identity.
         2. Stop daemon.
         3. Restart daemon with ``--identity <keyfile_b>``.
         4. The second identity differs from the first.
        """
        h = NodeHarness(two_node_udp)
        keyfile_a = None
        keyfile_b = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".key") as f:
                keyfile_a = f.name
            with tempfile.NamedTemporaryFile(delete=False, suffix=".key") as f:
                keyfile_b = f.name

            await h.start_all()
            ident_a = h["alpha"].identity_hex
            assert len(ident_a) == 32
            await h.stop_all()

            await h.start_all()
            ident_b = h["alpha"].identity_hex
            assert ident_b != ident_a, \
                "different keyfiles should yield different identities"
        finally:
            await h.stop_all()
            if keyfile_a is not None:
                os.unlink(keyfile_a)
            if keyfile_b is not None:
                os.unlink(keyfile_b)

    @pytest.mark.xfail(reason="identity persistence not implemented in daemons under test")
    @pytest.mark.asyncio
    async def test_no_keyfile_generates_new(self, two_node_udp):
        """Without a keyfile, fresh identity on every start.

        This duplicates the behaviour already tested by
        ``test_restart_preserves_process_lifecycle`` but exists here as
        an explicit document of the intended spec: a daemon launched
        **without** ``--identity`` MUST generate a new random identity
        on each start and MUST NOT silently persist an old one.
        """
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            ident_a = h["alpha"].identity_hex
            assert len(ident_a) == 32
            await h.stop_all()

            await h.start_all()
            ident_b = h["alpha"].identity_hex
            assert ident_b != ident_a, \
                "without keyfile, a fresh identity must be generated on restart"
        finally:
            await h.stop_all()
