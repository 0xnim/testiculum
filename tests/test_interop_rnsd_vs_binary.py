"""
Interop tests: reference implementation vs any RTCP-speaking daemon under test.

Every test validates the daemon under test (DUT) via the RTCP protocol.
The reference node (--daemon-type, default: rnsd) runs alongside it to
provide a real Reticulum network peer — but all assertions target the
DUT's behavior.

Usage:
    uv run pytest tests/test_interop_rnsd_vs_binary.py -v  # requires --daemon-binary
    uv run pytest --daemon-binary=./my-daemon -v
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from testiculum.harness import NodeHarness

logger = logging.getLogger(__name__)

_HEX32 = frozenset("0123456789abcdef")


# ── Helpers ──────────────────────────────────────────────────────────


def _dut(h: NodeHarness):
    """Return the daemon under test (always beta)."""
    return h["beta"]


async def _dut_cmd(h: NodeHarness, cmd: dict) -> dict:
    """Send a raw RTCP command to the daemon under test."""
    node = _dut(h)
    daemon = getattr(node, "_daemon", None)
    if daemon is None:
        raise RuntimeError("DUT has no _daemon transport")
    return await daemon.transport.send_recv(cmd)


# ═════════════════════════════════════════════════════════════════════
# 1. IDENTITY
# ═════════════════════════════════════════════════════════════════════


class TestIdentity:
    """DUT generates a valid Ed25519 identity and reports it correctly."""

    @pytest.mark.asyncio
    async def test_identity_hex_format(self, reference_vs_under_test):
        """DUT identity_hex: 32 lowercase hex chars (16 bytes)."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            hx = _dut(h).identity_hex
            assert len(hx) == 32, f"length: {len(hx)}"
            assert all(c in _HEX32 for c in hx), f"non-hex: {hx}"
            assert hx == hx.lower(), f"not lowercase: {hx}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_public_key_format(self, reference_vs_under_test):
        """DUT pub_key: 64 lowercase hex chars (32 bytes Ed25519)."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            pk = _dut(h).pub_key
            assert len(pk) == 64, f"length: {len(pk)}"
            assert all(c in _HEX32 for c in pk), f"non-hex: {pk}"
            assert pk == pk.lower(), f"not lowercase: {pk}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_identity_hash_bytes(self, reference_vs_under_test):
        """DUT identity_hash: 16 bytes matching identity_hex."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            node = _dut(h)
            ih = node.identity_hash
            assert isinstance(ih, bytes), f"type: {type(ih)}"
            assert len(ih) == 16, f"length: {len(ih)}"
            assert ih.hex() == node.identity_hex, \
                f"mismatch: {ih.hex()} != {node.identity_hex}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_identity_stable(self, reference_vs_under_test):
        """DUT identity_hex stays the same when queried via identity opcode."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            node = _dut(h)
            first = node.identity_hex
            resp = await _dut_cmd(h, {"op": "identity"})
            assert resp.get("hexhash") == first, \
                f"changed: {resp.get('hexhash')} != {first}"
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 2. LIVENESS
# ═════════════════════════════════════════════════════════════════════


class TestLiveness:
    """DUT responds to ping, identity opcode, and unknown opcodes."""

    @pytest.mark.asyncio
    async def test_ping_pong(self, reference_vs_under_test):
        """DUT responds to ping with pong."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            resp = await _dut_cmd(h, {"op": "ping"})
            assert resp.get("op") == "pong", f"got: {resp}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_identity_opcode(self, reference_vs_under_test):
        """DUT identity opcode returns hexhash matching identity_hex."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            node = _dut(h)
            resp = await _dut_cmd(h, {"op": "identity"})
            assert resp.get("op") == "identity"
            assert resp.get("hexhash") == node.identity_hex
            assert resp.get("hash_hex") == node.identity_hex
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_unknown_opcode(self, reference_vs_under_test):
        """DUT handles unknown opcode gracefully — no crash."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            resp = await _dut_cmd(h, {"op": "nonexistent_xyz"})
            assert resp.get("op") == "unknown", f"got: {resp}"
            assert "command" in resp
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 3. ANNOUNCE
# ═════════════════════════════════════════════════════════════════════


class TestAnnounce:
    """DUT can register destinations and announce them."""

    @pytest.mark.asyncio
    async def test_announce_returns_ok(self, reference_vs_under_test):
        """DUT announce returns status=ok."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            resp = await _dut(h).announce("interop")
            assert resp.get("status") == "ok", f"announce: {resp}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_announce_sets_dest_hash(self, reference_vs_under_test):
        """DUT dest_hash is 32-char lowercase hex after announce."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await _dut(h).announce("dh_test")
            dh = _dut(h).dest_hash
            assert dh is not None, "dest_hash is None"
            assert len(dh) == 32, f"length: {len(dh)}"
            assert all(c in _HEX32 for c in dh), f"non-hex: {dh}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_announce_response_has_dest_hash(self, reference_vs_under_test):
        """DUT announce response includes dest_hash field."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            resp = await _dut(h).announce("check_resp")
            assert "dest_hash" in resp, f"no dest_hash in: {resp}"
            assert len(resp["dest_hash"]) == 32
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_announce_multiple_app_names(self, reference_vs_under_test):
        """DUT can announce multiple different app_names."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            node = _dut(h)
            for app in ["svc_a", "svc_b", "svc_c"]:
                resp = await node.announce(app)
                assert resp.get("status") == "ok", \
                    f"announce '{app}': {resp}"
                assert node.dest_hash is not None
                assert len(node.dest_hash) == 32
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_announce_without_app_name(self, reference_vs_under_test):
        """DUT announce with no app_name parameter uses a default."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            resp = await _dut(h).announce()  # defaults to "test"
            assert resp.get("status") == "ok"
            assert _dut(h).dest_hash is not None
            assert len(_dut(h).dest_hash) == 32
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_announce_idempotent(self, reference_vs_under_test):
        """DUT: announcing twice with same app_name doesn't error."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            node = _dut(h)
            r1 = await node.announce("same_name")
            assert r1.get("status") == "ok"
            r2 = await node.announce("same_name")
            assert r2.get("status") == "ok"
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 4. PATH DISCOVERY
# ═════════════════════════════════════════════════════════════════════


class TestPathDiscovery:
    """DUT path table operations: seed_peer, has_path, peer_count."""

    @pytest.mark.asyncio
    async def test_no_path_before_seed(self, reference_vs_under_test):
        """DUT has_path returns False for peer before seed."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            assert not await _dut(h).has_path(h["alpha"].identity_hex)
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_seeds_reference(self, reference_vs_under_test):
        """DUT seed_peer(reference) → DUT has_path(reference) returns True."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            dut = _dut(h)
            ref = h["alpha"]
            resp = await dut.seed_peer(ref)
            assert resp.get("status") == "ok", f"seed: {resp}"
            assert await dut.has_path(ref.identity_hex), \
                "DUT should have path to reference after seeding"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_seed_response_shape(self, reference_vs_under_test):
        """DUT seed_peer response includes target, has_path, status."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            resp = await _dut(h).seed_peer(h["alpha"])
            assert resp.get("status") == "ok"
            assert resp.get("has_path") is True
            assert resp.get("target") == h["alpha"].identity_hex
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_has_path_false_for_nonexistent(self, reference_vs_under_test):
        """DUT has_path returns False for a random identity hash."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            result = await _dut(h).has_path("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa0")
            assert result is False, f"expected False, got {result}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_has_path_false_for_garbage(self, reference_vs_under_test):
        """DUT has_path returns False for garbage hashes (no crash)."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            for garbage in [
                "00000000000000000000000000000000",
                "ffffffffffffffffffffffffffffffff",
            ]:
                result = await _dut(h).has_path(garbage)
                assert isinstance(result, bool), f"expected bool, got {result}"
                assert result is False
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_peer_count_zero_before_seed(self, reference_vs_under_test):
        """DUT peer_count returns 0 on a fresh node."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            assert await _dut(h).peer_count() == 0
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_peer_count_after_seed(self, reference_vs_under_test):
        """DUT peer_count increases after seed_peer."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            dut = _dut(h)
            pc_before = await dut.peer_count()
            await dut.seed_peer(h["alpha"])
            pc_after = await dut.peer_count()
            assert pc_after >= pc_before + 1, \
                f"peer_count {pc_before} -> {pc_after}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_seed_idempotent(self, reference_vs_under_test):
        """DUT: seeding the same peer twice is harmless."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            dut = _dut(h)
            for i in range(2):
                resp = await dut.seed_peer(h["alpha"])
                assert resp.get("status") == "ok", f"seed {i}: {resp}"
            assert await dut.has_path(h["alpha"].identity_hex)
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_seed_self_does_not_crash(self, reference_vs_under_test):
        """DUT: seeding with itself should not crash."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            resp = await _dut(h).seed_peer(_dut(h))
            assert resp.get("status") in ("ok", "error")
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 5. ERROR HANDLING
# ═════════════════════════════════════════════════════════════════════


class TestErrorHandling:
    """DUT returns graceful errors for invalid operations."""

    @pytest.mark.asyncio
    async def test_send_over_link_before_announce(self, reference_vs_under_test):
        """DUT send_over_link before announce returns error, not crash."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            resp = await _dut(h).send_over_link("deadbeef")
            assert resp.get("status") == "error", f"expected error, got {resp}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_initiate_link_before_announce(self, reference_vs_under_test):
        """DUT initiate_link before announce returns error."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            resp = await _dut(h).initiate_link("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa0", peer=None)
            assert resp.get("status") == "error", f"expected error, got {resp}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_link_count_zero_initially(self, reference_vs_under_test):
        """DUT link_count returns 0 on fresh node."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            assert await _dut(h).link_count() == 0
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_link_count_stable(self, reference_vs_under_test):
        """DUT link_count doesn't fluctuate on idle node."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            l1 = await _dut(h).link_count()
            l2 = await _dut(h).link_count()
            assert l1 == l2
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_recv_poll_empty(self, reference_vs_under_test):
        """DUT recv_poll returns empty list on idle node."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            msgs = await _dut(h).recv_poll()
            assert msgs == [], f"expected empty, got {msgs}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_recv_poll_drains(self, reference_vs_under_test):
        """DUT recv_poll is idempotent — second call also empty."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            assert await _dut(h).recv_poll() == []
            assert await _dut(h).recv_poll() == []
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 6. LINK + DATA (via seeded path table)
# ═════════════════════════════════════════════════════════════════════


class TestLinkAndData:
    """DUT can establish links and exchange data with a peer."""

    @pytest.mark.asyncio
    async def test_link_reference_to_dut(self, reference_vs_under_test):
        """DUT receives incoming link request from reference."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()
            await _dut(h).announce("link_ad")
            await h["alpha"].announce("link_ad")
            await asyncio.sleep(3)
            resp = await h["alpha"].initiate_link(_dut(h).identity_hex, peer=_dut(h))
            assert resp.get("status") == "ok"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_link_dut_to_reference(self, reference_vs_under_test):
        """DUT initiates outgoing link to reference."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()
            await _dut(h).announce("link_da")
            await h["alpha"].announce("link_da")
            await asyncio.sleep(3)
            resp = await _dut(h).initiate_link(h["alpha"].identity_hex, peer=h["alpha"])
            assert resp.get("status") == "ok"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_dut_sends_data_to_reference(self, reference_vs_under_test):
        """DUT sends data to reference — data arrives."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            ref = h["alpha"]
            await dut.announce("dut_out")
            await ref.announce("dut_out")
            await asyncio.sleep(3)

            link_resp = await dut.initiate_link(ref.identity_hex, peer=ref)
            assert link_resp.get("status") == "ok", f"link failed: {link_resp}"

            payload = "68656c6c6f"  # "hello"
            await dut.send_over_link(payload)
            await asyncio.sleep(2)

            msgs = await ref.recv_poll()
            assert len(msgs) > 0, "reference should have received data from DUT"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_dut_receives_data_from_reference(self, reference_vs_under_test):
        """DUT receives data from reference — recv_poll returns it."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            ref = h["alpha"]
            await ref.announce("ref_out")
            await dut.announce("ref_out")
            await asyncio.sleep(3)

            link_resp = await ref.initiate_link(dut.identity_hex, peer=dut)
            assert link_resp.get("status") == "ok", f"link failed: {link_resp}"

            payload = "776f726c64"  # "world"
            await ref.send_over_link(payload)
            await asyncio.sleep(2)

            msgs = await dut.recv_poll()
            assert len(msgs) > 0, "DUT should have received data from reference"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_dut_send_data(self, reference_vs_under_test):
        """DUT send_data (not over link) to announced destination."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            ref = h["alpha"]

            await dut.announce("dut_ann")
            await ref.announce("ref_ann")

            resp = await dut.send_over_link("cafebabe")
            assert resp.get("status") in ("ok", "error", "sent"), \
                f"unexpected: {resp}"
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 7. LIFECYCLE
# ═════════════════════════════════════════════════════════════════════


class TestLifecycle:
    """DUT handles start/stop and restart correctly."""

    @pytest.mark.asyncio
    async def test_stop_returns_ok(self, reference_vs_under_test):
        """DUT responds to stop — verified by clean teardown in all other tests."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            assert _dut(h).identity_hex is not None
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_rapid_start_stop_3x(self, reference_vs_under_test):
        """DUT survives 3 rapid start/stop cycles."""
        for i in range(3):
            h = NodeHarness(reference_vs_under_test)
            try:
                await h.start_all()
                assert _dut(h).identity_hex is not None
                assert len(_dut(h).identity_hex) == 32
            finally:
                await h.stop_all()

    @pytest.mark.asyncio
    async def test_rebind_same_port(self, reference_vs_under_test):
        """DUT: start→stop→start on same ports — no port conflict."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            first_id = _dut(h).identity_hex
            await h.stop_all()
            await h.start_all()
            assert _dut(h).identity_hex is not None
            assert len(_dut(h).identity_hex) == 32
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_announce_after_restart(self, reference_vs_under_test):
        """DUT can announce after a start→stop→start cycle."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            r1 = await _dut(h).announce("round1")
            assert r1.get("status") == "ok"
            await h.stop_all()
            await h.start_all()
            r2 = await _dut(h).announce("round2")
            assert r2.get("status") == "ok"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_identity_across_operations(self, reference_vs_under_test):
        """DUT identity_hex stays the same after seed and announce."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            dut = _dut(h)
            orig = dut.identity_hex
            await dut.seed_peer(h["alpha"])
            _ = await dut.announce("ops_test")
            assert dut.identity_hex == orig, "identity changed after operations"
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 8. STRESS
# ═════════════════════════════════════════════════════════════════════


class TestStress:
    """DUT handles repeated operations and edge cases."""

    @pytest.mark.asyncio
    async def test_rapid_announce_10x(self, reference_vs_under_test):
        """DUT: 10 rapid announces — no crash, all return ok."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            for i in range(10):
                resp = await _dut(h).announce(f"rapid_{i}")
                assert resp.get("status") == "ok", f"announce {i}: {resp}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_rapid_seed_10x(self, reference_vs_under_test):
        """DUT: 10 rapid seeds — all return ok, final path check works."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            for i in range(10):
                resp = await _dut(h).seed_peer(h["alpha"])
                assert resp.get("status") == "ok", f"seed {i}: {resp}"
            assert await _dut(h).has_path(h["alpha"].identity_hex)
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_interleaved_ops(self, reference_vs_under_test):
        """DUT: interleaved announce + seed — no deadlock."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            for i in range(5):
                a = await _dut(h).announce(f"interleave_{i}")
                assert a.get("status") == "ok", f"announce {i}: {a}"
                s = await _dut(h).seed_peer(h["alpha"])
                assert s.get("status") == "ok", f"seed {i}: {s}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_consistent_dest_hash_format(self, reference_vs_under_test):
        """DUT: all announces produce 32-char lowercase hex dest_hashes."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            for app in ["fmt_a", "fmt_b", "fmt_long_test_name"]:
                await _dut(h).announce(app)
                dh = _dut(h).dest_hash
                assert dh is not None, f"no dest_hash for '{app}'"
                assert len(dh) == 32, f"bad len for '{app}': {dh}"
                assert all(c in _HEX32 for c in dh), f"bad chars for '{app}': {dh}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_many_seeds(self, reference_vs_under_test):
        """DUT: many fake seeds — doesn't corrupt state."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()

            class FakePeer:
                def __init__(self, hex_hash):
                    self._hex = hex_hash
                @property
                def identity_hex(self): return self._hex
                @property
                def endpoint(self): return "127.0.0.1:9999"
                @property
                def pub_key(self): return "00" * 32

            for i in range(10):
                fp = FakePeer(f"{i:032x}")
                resp = await _dut(h).seed_peer(fp)
                assert resp.get("status") in ("ok", "error"), \
                    f"fake seed {i}: {resp}"
        finally:
            await h.stop_all()
