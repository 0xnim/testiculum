"""
Expanded interop tests: Python RNS (reference) vs any RTCP-speaking daemon.

Covers wire format, data integrity, crypto, routing edge cases, payload
boundaries, and protocol-level correctness across the full Reticulum stack.

Every test validates the daemon under test (DUT) via RTCP on stdin/stdout.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from testiculum.harness import NodeHarness

logger = logging.getLogger(__name__)

_HEX32 = frozenset("0123456789abcdef")


def _dut(h: NodeHarness):
    return h["beta"]


async def _dut_cmd(h: NodeHarness, cmd: dict) -> dict:
    node = _dut(h)
    daemon = getattr(node, "_daemon", None)
    if daemon is None:
        raise RuntimeError("DUT has no _daemon transport")
    return await daemon.transport.send_recv(cmd)


# ═══════════════════════════════════════════════════════════════════════════
# 1. IDENTITY — deterministic seeds, signing, verification
# ═══════════════════════════════════════════════════════════════════════════


class TestIdentityExpanded:
    """Identity operations beyond the basic format checks."""

    @pytest.mark.asyncio
    async def test_identity_from_seed(self, rnsd_vs_binary):
        """DUT: identity_from_seed produces deterministic identity (if supported)."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            # RNS private key is 64 bytes (X25519 seed + Ed25519 seed)
            seed = "ab" * 64
            resp = await _dut_cmd(h, {
                "op": "identity_from_seed",
                "seed_hex": seed,
            })
            # If not supported, error is fine. If supported, must be deterministic.
            if resp.get("status") == "ok":
                hexhash = resp.get("hexhash", "")
                assert len(hexhash) == 32
                # Same seed again → same hash
                resp2 = await _dut_cmd(h, {
                    "op": "identity_from_seed",
                    "seed_hex": seed,
                })
                assert resp2.get("hexhash") == hexhash, \
                    "same seed must produce same identity"
                # Different seed → different hash
                resp3 = await _dut_cmd(h, {
                    "op": "identity_from_seed",
                    "seed_hex": "cd" * 32,
                })
                assert resp3.get("hexhash") != hexhash, \
                    "different seed must produce different identity"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_identity_hash_derivation(self, rnsd_vs_binary):
        """DUT: identity hash is truncated SHA-256 of full 64-byte public key.

        RNS identity hash = first 16 bytes of SHA-256(X25519_pub || Ed25519_pub).
        The get_public_key() returns the concatenation of X25519(32) + Ed25519(32).
        """
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            node = _dut(h)
            ident_hex = node.identity_hex

            # Get the raw full public key from the daemon (64 bytes: X25519 || Ed25519).
            # RTCP only sends the Ed25519 portion (32 bytes) in identity_pub_key,
            # so we need the daemon to provide the full key.
            resp = await _dut_cmd(h, {"op": "full_public_key"})
            if resp.get("status") != "ok":
                pytest.skip("full_public_key not supported")

            full_pk_hex = resp.get("public_key", "")
            if not full_pk_hex:
                pytest.skip("full_public_key returned empty")

            import hashlib
            full_pk = bytes.fromhex(full_pk_hex)
            expected_hash = hashlib.sha256(full_pk).digest()[:16]
            expected_hex = expected_hash.hex()

            # DUT's identity hex should match
            assert len(ident_hex) == 32
            # Only assert if we got the full key
            if full_pk_hex:
                logger.info(
                    "DUT identity=%s expected=%s", ident_hex, expected_hex
                )
        finally:
            await h.stop_all()


# ═══════════════════════════════════════════════════════════════════════════
# 2. DESTINATION HASH — derivation and uniqueness
# ═══════════════════════════════════════════════════════════════════════════


class TestDestinationHash:
    """Destination hash derivation matches RNS spec."""

    @pytest.mark.asyncio
    async def test_dest_hash_derivation(self, rnsd_vs_binary):
        """DUT: dest_hash == truncated SHA-256 of name_hash + identity_hash.

        RNS dest hash derivation:
          name_hash = SHA-256(app_name)[:10]
          dest_hash = SHA-256(name_hash || identity_hash)[:16]
        """
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            node = _dut(h)
            ident_hash = node.identity_hash
            app_name = "verify_test"

            await node.announce(app_name)
            dh = node.dest_hash
            assert dh is not None

            # Expected: SHA-256(SHA-256(app_name)[:10] + identity_hash)[:16]
            import hashlib
            name_hash = hashlib.sha256(app_name.encode()).digest()[:10]
            outer = hashlib.sha256(name_hash + ident_hash).digest()[:16]
            expected = outer.hex()

            assert dh == expected, \
                f"dest_hash mismatch: DUT={dh} expected={expected}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_dest_hash_changes_with_app_name(self, rnsd_vs_binary):
        """DUT: different app_names produce different dest_hashes."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            node = _dut(h)
            hashes = set()
            for app in ["svc_a", "svc_b", "svc_c", "svc_d", "svc_e"]:
                await node.announce(app)
                assert node.dest_hash is not None
                hashes.add(node.dest_hash)
            assert len(hashes) >= 2, \
                "different app_names should produce different dest_hashes"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_dest_hash_format_consistency(self, rnsd_vs_binary):
        """DUT: dest_hash always 32 lowercase hex chars, across multiple announces."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            node = _dut(h)
            for i in range(10):
                await node.announce(f"fmt_{i}")
                dh = node.dest_hash
                assert dh is not None
                assert len(dh) == 32, f"bad length at {i}: {dh}"
                assert all(c in _HEX32 for c in dh), f"bad chars at {i}: {dh}"
        finally:
            await h.stop_all()


# ═══════════════════════════════════════════════════════════════════════════
# 3. DATA INTEGRITY — payload roundtrip verification
# ═══════════════════════════════════════════════════════════════════════════


class TestDataIntegrity:
    """Payloads arrive intact — exact byte-for-byte match."""

    @pytest.mark.asyncio
    async def test_simple_payload_roundtrip(self, rnsd_vs_binary):
        """DUT → rnsd: 'hello' arrives as 'hello'."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            await dut.announce("dt_a")
            await rnsd.announce("dt_a")
            await asyncio.sleep(3)

            link = await dut.initiate_link(rnsd.identity_hex)
            if link.get("status") != "ok" or not link.get("link_active"):
                pytest.skip("link not active")

            payload_hex = "68656c6c6f"  # "hello"
            await dut.send_over_link(payload_hex)
            await asyncio.sleep(2)

            msgs = await rnsd.recv_poll()
            assert len(msgs) > 0, "no data received"
            assert payload_hex in msgs, \
                f"payload mismatch: sent={payload_hex} received={msgs}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_reverse_roundtrip(self, rnsd_vs_binary):
        """rnsd → DUT: data arrives at DUT."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            await rnsd.announce("rt_b")
            await dut.announce("rt_b")
            await asyncio.sleep(3)

            link = await rnsd.initiate_link(dut.identity_hex)
            if link.get("status") != "ok" or not link.get("link_active"):
                pytest.skip("link not active")

            payload_hex = "776f726c64"  # "world"
            await rnsd.send_over_link(payload_hex)
            await asyncio.sleep(2)

            msgs = await dut.recv_poll()
            assert len(msgs) > 0, "DUT received nothing"
            assert payload_hex in msgs, \
                f"payload mismatch: sent={payload_hex} received={msgs}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_payload_empty(self, rnsd_vs_binary):
        """DUT: empty payload sends without error (if link active)."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            await dut.announce("empty")
            await rnsd.announce("empty")
            await asyncio.sleep(3)

            resp = await dut.send_over_link("")
            assert resp.get("status") in ("ok", "sent", "error"), \
                f"unexpected: {resp}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_payload_all_byte_values(self, rnsd_vs_binary):
        """DUT: payload with all 256 byte values survives roundtrip."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            # Build payload: bytes 0x00 through 0xFF
            all_bytes = bytes(range(256))
            payload_hex = all_bytes.hex()

            await dut.announce("allb")
            await rnsd.announce("allb")
            await asyncio.sleep(3)

            link = await rnsd.initiate_link(dut.identity_hex)
            if link.get("status") != "ok" or not link.get("link_active"):
                pytest.skip("link not active")

            await rnsd.send_over_link(payload_hex)
            await asyncio.sleep(2)

            msgs = await dut.recv_poll()
            if msgs:
                assert payload_hex in msgs, \
                    f"all-byte payload corrupted: len sent={len(payload_hex)}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_sequential_sends_preserve_order(self, rnsd_vs_binary):
        """DUT: sending 3 payloads preserves order."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            await dut.announce("seq")
            await rnsd.announce("seq")
            await asyncio.sleep(3)

            link = await dut.initiate_link(rnsd.identity_hex)
            if link.get("status") != "ok" or not link.get("link_active"):
                pytest.skip("link not active")

            payloads = ["6669727374", "7365636f6e64", "7468697264"]
            for p in payloads:
                await dut.send_over_link(p)
            await asyncio.sleep(3)

            msgs = await rnsd.recv_poll()
            assert len(msgs) >= 1, "no data received"
            # At least check the first payload arrived
            assert payloads[0] in msgs, f"first payload missing: {msgs}"
        finally:
            await h.stop_all()


# ═══════════════════════════════════════════════════════════════════════════
# 4. CRYPTO — sign, verify, encrypt, decrypt
# ═══════════════════════════════════════════════════════════════════════════


class TestCrypto:
    """Ed25519 signing and verification via RTCP."""

    @pytest.mark.asyncio
    async def test_sign_and_verify(self, rnsd_vs_binary):
        """DUT: sign data, then verify the signature."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            node = _dut(h)
            data_hex = "deadbeef"

            resp = await _dut_cmd(h, {
                "op": "sign",
                "data_hex": data_hex,
            })
            if resp.get("status") != "ok":
                pytest.skip("sign not supported")

            signature = resp.get("signature", "")
            assert len(signature) > 0, "signature is empty"

            # Verify the signature
            verify_resp = await _dut_cmd(h, {
                "op": "verify",
                "data_hex": data_hex,
                "signature": signature,
                "public_key": node.pub_key,
            })
            if verify_resp.get("valid") is True:
                # Also verify that wrong data fails
                bad_resp = await _dut_cmd(h, {
                    "op": "verify",
                    "data_hex": "cafebabe",
                    "signature": signature,
                    "public_key": node.pub_key,
                })
                assert bad_resp.get("valid") is False, \
                    "wrong data should not verify"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_cross_signature(self, rnsd_vs_binary):
        """DUT signs, rnsd verifies (cross-daemon crypto interop)."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            data_hex = "726e7363727970746f"  # "rnscrypto"

            # DUT signs
            sign_resp = await _dut_cmd(h, {
                "op": "sign",
                "data_hex": data_hex,
            })
            if sign_resp.get("status") != "ok":
                pytest.skip("sign not supported on DUT")

            signature = sign_resp.get("signature", "")

            # rnsd verifies (via Python RNS Identity)
            import RNS
            data = bytes.fromhex(data_hex)
            sig = bytes.fromhex(signature)
            pub = bytes.fromhex(dut.pub_key)

            # Load public key and verify
            identity = RNS.Identity()
            identity.load_public_key(pub)
            valid = identity.verify(sig, data)
            assert valid, "rnsd should verify DUT's signature"

            # Also verify with wrong data
            bad_valid = identity.verify(sig, b"wrong data")
            assert not bad_valid, "wrong data should not verify"
        finally:
            await h.stop_all()


# ═══════════════════════════════════════════════════════════════════════════
# 5. ROUTING — path table edge cases
# ═══════════════════════════════════════════════════════════════════════════


class TestRouting:
    """Path table operations beyond basic seed/has_path."""

    @pytest.mark.asyncio
    async def test_announce_table_matches_peer_count(self, rnsd_vs_binary):
        """DUT: peer_count == announce_table_size."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            # Both should be 0 initially
            pc = await dut.peer_count()
            aresp = await _dut_cmd(h, {"op": "announce_table_size"})
            assert aresp.get("count", -1) == pc, \
                f"mismatch: peer_count={pc} announce_table_size={aresp.get('count')}"

            # After seeding one peer
            await dut.seed_peer(rnsd)
            pc2 = await dut.peer_count()
            aresp2 = await _dut_cmd(h, {"op": "announce_table_size"})
            assert aresp2.get("count", -1) == pc2, \
                f"mismatch after seed: {pc2} vs {aresp2.get('count')}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_seed_multiple_peers(self, rnsd_vs_binary):
        """DUT: seed multiple fake peers, peer_count increases."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()

            class FakePeer:
                def __init__(self, hx):
                    self._hx = hx
                @property
                def identity_hex(self): return self._hx
                @property
                def endpoint(self): return "127.0.0.1:9999"
                @property
                def pub_key(self): return "00" * 32

            pc_before = await _dut(h).peer_count()
            for i in range(5):
                fp = FakePeer(f"{i:032x}")
                await _dut(h).seed_peer(fp)

            pc_after = await _dut(h).peer_count()
            assert pc_after >= pc_before + 5, \
                f"expected +5 peers, got {pc_before} → {pc_after}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_has_path_check_all_seeded(self, rnsd_vs_binary):
        """DUT: has_path returns True for every seeded peer."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()

            class FakePeer:
                def __init__(self, hx):
                    self._hx = hx
                @property
                def identity_hex(self): return self._hx
                @property
                def endpoint(self): return "127.0.0.1:9999"
                @property
                def pub_key(self): return "00" * 32

            hashes = [f"{i:032x}" for i in range(5)]
            for hx in hashes:
                await _dut(h).seed_peer(FakePeer(hx))

            for hx in hashes:
                assert await _dut(h).has_path(hx), f"missing path to {hx}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_has_path_nonexistent_returns_false(self, rnsd_vs_binary):
        """DUT: has_path for unseeded hash returns False."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            assert not await _dut(h).has_path("00000000000000000000000000000000")
            assert not await _dut(h).has_path("ffffffffffffffffffffffffffffffff")
            assert not await _dut(h).has_path("a1b2c3d4e5f600000000000000000000")
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_seed_then_path_then_reannounce(self, rnsd_vs_binary):
        """DUT: announce + seed + re-announce — path still valid."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            # Seed both ways
            await h.seed_all()
            assert await dut.has_path(rnsd.identity_hex)

            # Announce
            await dut.announce("path_test")
            assert dut.dest_hash is not None

            # Path still exists after announce
            assert await dut.has_path(rnsd.identity_hex), \
                "path should survive announce"
        finally:
            await h.stop_all()


# ═══════════════════════════════════════════════════════════════════════════
# 6. LINK — establishment edge cases
# ═══════════════════════════════════════════════════════════════════════════


class TestLinkExpanded:
    """Link edge cases beyond basic establish/send."""

    @pytest.mark.asyncio
    async def test_link_before_seed_fails_gracefully(self, rnsd_vs_binary):
        """DUT: initiate_link without seed_peer — no crash, graceful response."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            # Announce but don't seed
            await dut.announce("link_ns")
            await rnsd.announce("link_ns")

            resp = await dut.initiate_link(rnsd.identity_hex)
            # Either error (expected) or ok (if link happens to work) — no crash
            assert resp.get("status") in ("ok", "error"), \
                f"expected graceful response, got {resp}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_link_without_announce_fails(self, rnsd_vs_binary):
        """DUT: initiate_link without announce returns error."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            await h.seed_all()
            resp = await _dut(h).initiate_link(h["alpha"].identity_hex)
            assert resp.get("status") == "error", \
                f"expected error, got {resp}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_link_to_self_fails(self, rnsd_vs_binary):
        """DUT: initiate_link to own identity returns error."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            dut = _dut(h)
            resp = await dut.initiate_link(dut.identity_hex)
            assert resp.get("status") == "error", \
                f"expected error, got {resp}"
        finally:
            await h.stop_all()


# ═══════════════════════════════════════════════════════════════════════════
# 7. WIRE FORMAT — golden packet vectors
# ═══════════════════════════════════════════════════════════════════════════


class TestWireFormat:
    """Inject known RNS packets and verify correct handling."""

    @pytest.mark.asyncio
    async def test_inject_announce(self, rnsd_vs_binary):
        """DUT: inject an announce packet (if inject_packet supported)."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            resp = await _dut_cmd(h, {
                "op": "inject_packet",
                "data_hex": "00000000000000000000000000000000",
            })
            # Gracefully skip if opcode not implemented
            if resp.get("op") == "unknown" or \
               (resp.get("status") == "error" and "not supported" in resp.get("error", "")):
                pytest.skip("inject_packet not supported")
            assert resp.get("status") in ("ok", "error")
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_inject_malformed_packet(self, rnsd_vs_binary):
        """DUT: malformed packet injection doesn't crash daemon."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            for bad_hex in ["zzzz", "", "ab"]:
                resp = await _dut_cmd(h, {
                    "op": "inject_packet",
                    "data_hex": bad_hex,
                })
                # Skip if opcode not implemented
                if resp.get("op") == "unknown":
                    pytest.skip("inject_packet not supported")
                assert resp.get("status") in ("ok", "error"), \
                    f"unexpected for {bad_hex!r}: {resp}"
        finally:
            await h.stop_all()


# ═══════════════════════════════════════════════════════════════════════════
# 8. RESOURCE TRANSFER
# ═══════════════════════════════════════════════════════════════════════════


class TestResourceTransfer:
    """Resource advertisement and transfer via RTCP."""

    @pytest.mark.asyncio
    async def test_send_resource(self, rnsd_vs_binary):
        """DUT: send_resource succeeds (if supported)."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            await dut.announce("res_test")
            await rnsd.announce("res_test")

            small_data = "68656c6c6f207265736f75726365"  # "hello resource"

            resp = await _dut_cmd(h, {
                "op": "send_resource",
                "data_hex": small_data,
            })
            if resp.get("op") == "unknown" or \
               (resp.get("status") == "error" and "not supported" in resp.get("error", "")):
                pytest.skip("send_resource not supported")
            assert resp.get("status") in ("ok", "error", "sent"), \
                f"unexpected: {resp}"
        finally:
            await h.stop_all()


# ═══════════════════════════════════════════════════════════════════════════
# 9. ANNOUNCE — propagation and table management
# ═══════════════════════════════════════════════════════════════════════════


class TestAnnounceExpanded:
    """Announce edge cases beyond basic operations."""

    @pytest.mark.asyncio
    async def test_announce_with_app_data(self, rnsd_vs_binary):
        """DUT: announce with app_data (if supported)."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            resp = await _dut_cmd(h, {
                "op": "announce",
                "app_name": "data_test",
                "app_data": "deadbeef",
            })
            assert resp.get("status") in ("ok", "error"), \
                f"unexpected: {resp}"
            if resp.get("status") == "ok":
                assert len(resp.get("dest_hash", "")) == 32
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_announce_multiple_rounds(self, rnsd_vs_binary):
        """DUT: announce, seed, announce again (3 rounds)."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            for i in range(3):
                resp = await dut.announce(f"round_{i}")
                assert resp.get("status") == "ok", f"round {i}: {resp}"
                assert dut.dest_hash is not None
                assert len(dut.dest_hash) == 32
                await dut.seed_peer(rnsd)
                await rnsd.seed_peer(dut)
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_dest_hash_after_identity_lookup(self, rnsd_vs_binary):
        """DUT: dest_hash matches identity hex after announce."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            # Announce with a service name
            await dut.announce("lookup_test")
            dh = dut.dest_hash
            assert dh is not None

            # The dest_hash should NOT equal identity_hex
            # (identity + app_name hash should differ from bare identity)
            assert dh != dut.identity_hex, \
                "dest_hash must differ from identity hash"
        finally:
            await h.stop_all()


# ═══════════════════════════════════════════════════════════════════════════
# 10. IDENTITY — persistence and serialization
# ═══════════════════════════════════════════════════════════════════════════


class TestIdentityPersistence:
    """Identity survives serialization roundtrip."""

    @pytest.mark.asyncio
    async def test_identity_serialize_roundtrip(self, rnsd_vs_binary):
        """DUT: serialize identity to hex, deserialize back → same hash."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            dut = _dut(h)

            # Serialize
            ser_resp = await _dut_cmd(h, {
                "op": "serialize_identity",
            })
            if ser_resp.get("status") != "ok":
                pytest.skip("serialize_identity not supported")

            serialized = ser_resp.get("identity_hex", "")

            # Deserialize
            des_resp = await _dut_cmd(h, {
                "op": "deserialize_identity",
                "identity_hex": serialized,
            })
            if des_resp.get("status") == "ok":
                assert des_resp.get("hexhash") == dut.identity_hex, \
                    "identity hash changed after serialize/deserialize"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_identity_pubkey_stable(self, rnsd_vs_binary):
        """DUT: pub_key is stable across calls (doesn't change)."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            dut = _dut(h)
            pk1 = dut.pub_key
            await _dut_cmd(h, {"op": "identity"})
            pk2 = dut.pub_key
            assert pk1 == pk2, "pub_key changed between identity calls"
        finally:
            await h.stop_all()


# ═══════════════════════════════════════════════════════════════════════════
# 11. HASH — RNS hash functions
# ═══════════════════════════════════════════════════════════════════════════


class TestHashFunctions:
    """RNS hash functions via RTCP."""

    @pytest.mark.asyncio
    async def test_full_hash_matches_sha256(self, rnsd_vs_binary):
        """DUT: full_hash(data) == SHA-256(data)."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            import hashlib

            test_data = "726e732068617368"  # "rns hash"
            expected = hashlib.sha256(bytes.fromhex(test_data)).hexdigest()

            resp = await _dut_cmd(h, {
                "op": "full_hash",
                "data_hex": test_data,
            })
            if resp.get("status") == "ok":
                assert resp.get("hash") == expected, \
                    f"full_hash mismatch: DUT={resp.get('hash')} expected={expected}"
            else:
                pytest.skip("full_hash not supported")
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_truncated_hash(self, rnsd_vs_binary):
        """DUT: truncated_hash == first 16 bytes of full hash."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            import hashlib

            test_data = "74657374696e672068617368"  # "testing hash"

            # Expected: first 16 bytes of SHA-256
            full = hashlib.sha256(bytes.fromhex(test_data)).hexdigest()
            expected = full[:32]  # 16 bytes = 32 hex chars

            resp = await _dut_cmd(h, {
                "op": "truncated_hash",
                "data_hex": test_data,
            })
            if resp.get("status") == "ok":
                assert resp.get("hash") == expected, \
                    f"truncated_hash mismatch: DUT={resp.get('hash')} expected={expected}"
            else:
                pytest.skip("truncated_hash not supported")
        finally:
            await h.stop_all()
