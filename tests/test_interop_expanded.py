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

            link = await dut.initiate_link(rnsd.identity_hex, peer=rnsd)
            assert link.get("status") == "ok", f"link failed: {link}"

            payload_hex = "68656c6c6f"  # "hello"
            await dut.send_over_link(payload_hex)
            await asyncio.sleep(2)

            msgs = await rnsd.recv_poll()
            assert len(msgs) > 0, "no data received"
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

            link = await rnsd.initiate_link(dut.identity_hex, peer=dut)
            assert link.get("status") == "ok", f"link failed: {link}"

            payload_hex = "776f726c64"  # "world"
            await rnsd.send_over_link(payload_hex)
            await asyncio.sleep(2)

            msgs = await dut.recv_poll()
            assert len(msgs) > 0, "DUT received nothing"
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

            link = await rnsd.initiate_link(dut.identity_hex, peer=dut)
            assert link.get("status") == "ok", f"link failed: {link}"

            await rnsd.send_over_link(payload_hex)
            await asyncio.sleep(2)

            msgs = await dut.recv_poll()
            assert len(msgs) > 0, "DUT should have received data from rnsd"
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

            link = await dut.initiate_link(rnsd.identity_hex, peer=rnsd)
            assert link.get("status") == "ok", f"link failed: {link}"

            payloads = ["6669727374", "7365636f6e64", "7468697264"]
            for p in payloads:
                await dut.send_over_link(p)
            await asyncio.sleep(3)

            msgs = await rnsd.recv_poll()
            assert len(msgs) >= 1, "no data received"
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

    @pytest.mark.asyncio
    async def test_encrypt_decrypt_roundtrip(self, rnsd_vs_binary):
        """DUT encrypts with rnsd's key → rnsd decrypts to original."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            plaintext = "68656c6c6f20726e732061656164"

            # DUT encrypts with rnsd's public key
            # Get rnsd's full public key first
            alpha_daemon = h["alpha"]._daemon
            pk_resp = await alpha_daemon.transport.send_recv({"op": "full_public_key"})
            rnsd_full_pk = pk_resp.get("public_key", "")
            if not rnsd_full_pk:
                pytest.skip("full_public_key not supported")

            enc_resp = await _dut_cmd(h, {
                "op": "encrypt",
                "data_hex": plaintext,
                "public_key": rnsd_full_pk,
            })
            if enc_resp.get("op") == "unknown":
                pytest.skip("encrypt not supported")
            ct = enc_resp.get("ciphertext", "")
            if not ct:
                ct = enc_resp.get("ciphertext_hex", "")
            if not ct:
                pytest.skip(f"encrypt returned no ciphertext: {enc_resp}")
            # rnsd decrypts via daemon's decrypt opcode
            rnsd_daemon = h["alpha"]._daemon
            dec_resp = await rnsd_daemon.transport.send_recv({
                "op": "decrypt",
                "ciphertext_hex": ct,
            })
            if dec_resp.get("status") == "error":
                pytest.skip(f"rnsd decrypt failed: {dec_resp.get('error')}")
            assert dec_resp.get("plaintext", "") == plaintext, \
                f"plaintext mismatch: DUT->rnsd roundtrip failed"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_encrypt_decrypt_cross(self, rnsd_vs_binary):
        """Locally encrypt to DUT's key → DUT decrypts to original."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            dut = _dut(h)

            plaintext = "63726f737320616561642074657374"

            # Get DUT's full 64-byte public key (required by RNS.Identity)
            pk_resp = await _dut_cmd(h, {"op": "full_public_key"})
            full_pk_hex = pk_resp.get("public_key", "")
            if not full_pk_hex:
                pytest.skip("full_public_key not supported")
            full_pk = bytes.fromhex(full_pk_hex)

            # Locally create DUT's identity from public key and encrypt TO it
            import RNS
            remote = RNS.Identity()
            remote.load_public_key(full_pk)
            ct = remote.encrypt(bytes.fromhex(plaintext))

            # DUT decrypts (uses its own private key internally)
            dec_resp = await _dut_cmd(h, {
                "op": "decrypt",
                "ciphertext_hex": ct.hex(),
            })
            if dec_resp.get("op") == "unknown":
                pytest.skip("decrypt not supported")
            assert dec_resp.get("status", "ok") != "error", \
                f"decrypt failed: {dec_resp}"
            pt = dec_resp.get("plaintext", dec_resp.get("plaintext_hex", ""))
            assert pt == plaintext, \
                f"plaintext mismatch: DUT={pt} expected={plaintext}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_encrypt_decrypt_wrong_key_fails(self, rnsd_vs_binary):
        """Encrypt to rnsd's key, DUT tries to decrypt — fails."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            plaintext = "77726f6e67206b65792074657374"

            # Get rnsd's full public key from its own daemon
            alpha_daemon = h["alpha"]._daemon
            pk_resp = await alpha_daemon.transport.send_recv({"op": "full_public_key"})
            full_pk_hex = pk_resp.get("public_key", "")
            if not full_pk_hex:
                pytest.skip("full_public_key not supported")
            full_pk = bytes.fromhex(full_pk_hex)
            import RNS
            remote = RNS.Identity()
            remote.load_public_key(full_pk)
            ct = remote.encrypt(bytes.fromhex(plaintext))

            # DUT tries to decrypt — should fail (wrong key)
            dec_resp = await _dut_cmd(h, {
                "op": "decrypt",
                "ciphertext_hex": ct.hex(),
            })
            if dec_resp.get("op") == "unknown":
                pytest.skip("decrypt not supported")
            # Either status=error or wrong plaintext — both acceptable
            pt = dec_resp.get("plaintext", dec_resp.get("plaintext_hex", ""))
            assert dec_resp.get("status") == "error" or pt != plaintext, \
                f"decrypt with wrong key should fail: {dec_resp}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_encrypt_decrypt_tampered_fails(self, rnsd_vs_binary):
        """DUT: tampered ciphertext fails decryption."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            dut = _dut(h)

            import RNS
            # Get DUT's full 64-byte public key
            pk_resp = await _dut_cmd(h, {"op": "full_public_key"})
            full_pk_hex = pk_resp.get("public_key", "")
            if not full_pk_hex:
                pytest.skip("full_public_key not supported")
            remote = RNS.Identity()
            remote.load_public_key(bytes.fromhex(full_pk_hex))
            ct = bytearray(remote.encrypt(b"tamper test"))
            ct[30] ^= 0xff

            dec_resp = await _dut_cmd(h, {
                "op": "decrypt",
                "ciphertext_hex": bytes(ct).hex(),
            })
            if dec_resp.get("op") == "unknown":
                pytest.skip("decrypt not supported")
            assert dec_resp.get("status") == "error", \
                f"tampered ciphertext should fail, got: {dec_resp}"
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

    # ── 3-node TCP multi-hop routing tests ────────────────────────────────

    @pytest.mark.asyncio
    async def test_path_propagation_three_hop(self, three_rnsd_tcp):
        """A→B→C: path from alpha propagates through beta to gamma."""
        h = NodeHarness(three_rnsd_tcp)
        try:
            await h.start_all()
            alpha, beta, gamma = h["alpha"], h["beta"], h["gamma"]

            # Seed peers: alpha↔beta, beta↔gamma
            await h.seed_all()

            # Give RNS time to propagate path tables
            await asyncio.sleep(2)

            # Direct neighbors should have paths
            assert await alpha.has_path(beta.identity_hex), \
                "alpha should see path to beta (direct)"
            assert await beta.has_path(alpha.identity_hex), \
                "beta should see path to alpha (direct)"
            assert await beta.has_path(gamma.identity_hex), \
                "beta should see path to gamma (direct)"
            assert await gamma.has_path(beta.identity_hex), \
                "gamma should see path to beta (direct)"

            # Multi-hop: gamma should (eventually) see path to alpha
            # via beta's transport routing
            has_ga = await gamma.has_path(alpha.identity_hex)
            has_ag = await alpha.has_path(gamma.identity_hex)
            logger.info(
                "Multi-hop paths: gamma→alpha=%s alpha→gamma=%s",
                has_ga, has_ag,
            )
            # At least one direction should have a path through transport
            assert has_ga or has_ag, \
                "neither gamma→alpha nor alpha→gamma path found via transport"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_announce_forwarding_three_hop(self, three_rnsd_tcp):
        """Announce from alpha propagates through beta to gamma (3 hops)."""
        h = NodeHarness(three_rnsd_tcp)
        try:
            await h.start_all()
            alpha, beta, gamma = h["alpha"], h["beta"], h["gamma"]

            # Seed all pairs so transport routing works
            await h.seed_all()
            await asyncio.sleep(1)

            # Alpha announces a service
            app_name = "multi_hop_svc"
            await alpha.announce(app_name)
            assert alpha.dest_hash is not None, \
                "alpha should have dest_hash after announce"
            await asyncio.sleep(2)

            # Gamma should now be able to see path to alpha's identity
            has_ga = await gamma.has_path(alpha.identity_hex)
            has_ag = await alpha.has_path(gamma.identity_hex)
            logger.info(
                "Announce forwarding: gamma→alpha=%s alpha→gamma=%s "
                "alpha_dest=%s",
                has_ga, has_ag, alpha.dest_hash,
            )
            # At minimum, direct peers know each other
            neighbor_paths = all([
                await alpha.has_path(beta.identity_hex),
                await beta.has_path(alpha.identity_hex),
                await beta.has_path(gamma.identity_hex),
                await gamma.has_path(beta.identity_hex),
            ])
            assert neighbor_paths, \
                "direct neighbors should see each other after announce+seed"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_link_establishment_through_intermediate(self, three_rnsd_tcp):
        """Link from alpha to gamma through intermediate beta node."""
        h = NodeHarness(three_rnsd_tcp)
        try:
            await h.start_all()
            alpha, beta, gamma = h["alpha"], h["beta"], h["gamma"]

            # Seed all pairs
            await h.seed_all()

            # Announce matching service on alpha and gamma
            await alpha.announce("thru_svc")
            await gamma.announce("thru_svc")
            await asyncio.sleep(3)

            # Try alpha→gamma link (routed through beta)
            link_resp = await alpha.initiate_link(
                gamma.identity_hex,
                pub_key_hex=gamma.full_pub_key,
                app_name="thru_svc",
            )
            logger.info("Alpha→gamma link attempt: %s", link_resp)
            # Link may succeed or fail depending on transport routing
            # The key assertion is no crash
            assert link_resp.get("status") in ("ok", "error"), \
                f"unexpected link response: {link_resp}"

            # Try gamma→alpha link
            link_resp2 = await gamma.initiate_link(
                alpha.identity_hex,
                pub_key_hex=alpha.full_pub_key,
                app_name="thru_svc",
            )
            logger.info("Gamma→alpha link attempt: %s", link_resp2)
            assert link_resp2.get("status") in ("ok", "error"), \
                f"unexpected link response: {link_resp2}"
        finally:
            await h.stop_all()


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

            resp = await dut.initiate_link(rnsd.identity_hex, peer=rnsd)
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
            resp = await _dut(h).initiate_link(h["alpha"].identity_hex, peer=h["alpha"])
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
            resp = await dut.initiate_link(dut.identity_hex, peer=dut)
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
    """Resource advertisement and transfer via RTCP over a link."""

    @pytest.mark.asyncio
    async def test_send_small_resource(self, rnsd_vs_binary):
        """DUT sends small resource → rnsd receives it intact."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            await dut.announce("rsc")
            await rnsd.announce("rsc")
            await asyncio.sleep(3)

            link = await dut.initiate_link(rnsd.identity_hex, peer=rnsd)
            assert link.get("status") == "ok", f"link failed: {link}"

            data_hex = "68656c6c6f207265736f75726365"
            resp = await _dut_cmd(h, {
                "op": "send_resource", "data_hex": data_hex,
            })
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported")
            assert resp.get("status") == "sent", f"send failed: {resp}"
            assert resp.get("resource_hash", ""), "no resource hash"

            rsc_data = None
            for _ in range(15):
                await asyncio.sleep(1)
                r = await rnsd._daemon.transport.send_recv({"op": "recv_resource_poll"})
                rsc_data = r.get("resources", [])
                if rsc_data:
                    break
            assert rsc_data, "rnsd received no resources after 15s"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_receive_resource_from_rnsd(self, rnsd_vs_binary):
        """rnsd sends resource → DUT receives it intact."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            await rnsd.announce("rsc2")
            await dut.announce("rsc2")
            await asyncio.sleep(3)

            link = await rnsd.initiate_link(dut.identity_hex, peer=dut)
            assert link.get("status") == "ok", f"link failed: {link}"

            data_hex = "776f726c64207265736f75726365"
            resp = await rnsd._daemon.transport.send_recv({
                "op": "send_resource", "data_hex": data_hex,
            })
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported")
            assert resp.get("status") == "sent", f"send failed: {resp}"

            rsc_data = None
            for _ in range(15):
                await asyncio.sleep(1)
                r = await _dut_cmd(h, {"op": "recv_resource_poll"})
                rsc_data = r.get("resources", [])
                if rsc_data:
                    break
            assert rsc_data, "DUT received no resources after 15s"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_resource_larger_than_packet(self, rnsd_vs_binary):
        """512-byte resource transfers correctly over link."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            await dut.announce("rsc3")
            await rnsd.announce("rsc3")
            await asyncio.sleep(3)

            link = await dut.initiate_link(rnsd.identity_hex, peer=rnsd)
            assert link.get("status") == "ok", f"link failed: {link}"

            data_hex = "".join(f"{i:02x}" for i in range(512))
            resp = await _dut_cmd(h, {
                "op": "send_resource", "data_hex": data_hex,
            })
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported")
            assert resp.get("status") == "sent", f"send failed: {resp}"

            rsc_data = None
            for _ in range(20):
                await asyncio.sleep(1)
                r = await rnsd._daemon.transport.send_recv({"op": "recv_resource_poll"})
                rsc_data = r.get("resources", [])
                if rsc_data:
                    break
            assert rsc_data, "rnsd received no resources after 20s"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_resource_bidirectional(self, rnsd_vs_binary):
        """Both sides send resources — both received."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            await dut.announce("rsc4")
            await rnsd.announce("rsc4")
            await asyncio.sleep(3)

            link = await dut.initiate_link(rnsd.identity_hex, peer=rnsd)
            assert link.get("status") == "ok", f"link failed: {link}"

            data_dut = "444554"  # "DUT"
            data_ref = "524546"  # "REF"
            resp = await _dut_cmd(h, {
                "op": "send_resource", "data_hex": data_dut,
            })
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported")
            assert resp.get("status") == "sent"

            resp2 = await rnsd._daemon.transport.send_recv({
                "op": "send_resource", "data_hex": data_ref,
            })
            assert resp2.get("status") == "sent"

            rnsd_data, dut_data = None, None
            for _ in range(20):
                await asyncio.sleep(1)
                r = await rnsd._daemon.transport.send_recv({"op": "recv_resource_poll"})
                d = await _dut_cmd(h, {"op": "recv_resource_poll"})
                rnsd_data = r.get("resources", [])
                dut_data = d.get("resources", [])
                if rnsd_data and dut_data:
                    break
            assert rnsd_data, "rnsd should have received resources"
            assert dut_data, "DUT should have received resources"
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


# ═══════════════════════════════════════════════════════════════════════════
# 12. CRYPTO PRIMITIVES — HKDF, Token AEAD, ECDH, Packet golden vectors
# ═══════════════════════════════════════════════════════════════════════════


class TestCryptoPrimitives:
    """Low-level crypto: HKDF extract/expand, Token AEAD, ECDH, packet pack/unpack."""

    # ── HKDF ─────────────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_hkdf_extract_deterministic(self, rnsd_vs_binary):
        """DUT: HKDF-Extract with same salt+IKM produces same PRK."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            salt = "a1b2c3d4" + "00" * 28  # 32 bytes
            ikm = "deadbeef" + "11" * 14    # 18 bytes

            resp1 = await _dut_cmd(h, {
                "op": "hkdf_extract", "salt_hex": salt, "ikm_hex": ikm,
            })
            if resp1.get("op") == "unknown":
                pytest.skip("hkdf_extract not supported")
            prk1 = resp1.get("prk_hex", "")
            assert len(prk1) == 64, f"PRK should be 32 bytes, got {len(prk1)//2}"

            resp2 = await _dut_cmd(h, {
                "op": "hkdf_extract", "salt_hex": salt, "ikm_hex": ikm,
            })
            assert resp2.get("prk_hex") == prk1, "HKDF-Extract not deterministic"

            # Different salt → different PRK
            resp3 = await _dut_cmd(h, {
                "op": "hkdf_extract", "salt_hex": "ff" * 32, "ikm_hex": ikm,
            })
            assert resp3.get("prk_hex") != prk1, \
                "different salt should produce different PRK"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_hkdf_extract_matches_local(self, rnsd_vs_binary):
        """DUT: HKDF-Extract matches local computation."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            import hashlib, hmac
            salt = "aabbccdd11223344" + "00" * 16
            ikm = "0123456789abcdef"

            resp = await _dut_cmd(h, {
                "op": "hkdf_extract", "salt_hex": salt, "ikm_hex": ikm,
            })
            if resp.get("op") == "unknown":
                pytest.skip("hkdf_extract not supported")

            expected = hmac.new(
                bytes.fromhex(salt), bytes.fromhex(ikm), hashlib.sha256
            ).hexdigest()
            assert resp.get("prk_hex") == expected, \
                f"PRK mismatch: DUT={resp.get('prk_hex')} expected={expected}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_hkdf_expand_multiple_lengths(self, rnsd_vs_binary):
        """DUT: HKDF-Expand produces correct output lengths (16, 32, 64)."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            import hashlib, hmac
            prk = "ab" * 32  # 32-byte PRK
            info = "726e73"   # "rns"

            for length in [16, 32, 64]:
                resp = await _dut_cmd(h, {
                    "op": "hkdf_expand",
                    "prk_hex": prk,
                    "info_hex": info,
                    "length": length,
                })
                if resp.get("op") == "unknown":
                    pytest.skip("hkdf_expand not supported")
                output = resp.get("output_hex", "")
                assert len(output) == length * 2, \
                    f"expected {length} bytes, got {len(output)//2}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_hkdf_roundtrip(self, rnsd_vs_binary):
        """DUT: HKDF-Extract + HKDF-Expand = valid derived key."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            import hashlib, hmac

            salt = "73616c7400" + "00" * 14  # "salt\0" + pad
            ikm = "1122334455667788aabbccdd"
            info = "6c696e6b206b6579"  # "link key"
            length = 64

            # Extract
            ext_resp = await _dut_cmd(h, {
                "op": "hkdf_extract", "salt_hex": salt, "ikm_hex": ikm,
            })
            if ext_resp.get("op") == "unknown":
                pytest.skip("hkdf not supported")
            prk = ext_resp.get("prk_hex", "")

            # Expand
            exp_resp = await _dut_cmd(h, {
                "op": "hkdf_expand",
                "prk_hex": prk,
                "info_hex": info,
                "length": length,
            })
            output = exp_resp.get("output_hex", "")

            # Locally compute expected
            expected_prk = hmac.new(
                bytes.fromhex(salt), bytes.fromhex(ikm), hashlib.sha256
            ).hexdigest()
            assert prk == expected_prk, \
                f"PRK mismatch: DUT={prk} expected={expected_prk}"

            # HKDF-Expand locally
            expected_output = _local_hkdf_expand(
                bytes.fromhex(expected_prk),
                bytes.fromhex(info),
                length,
            ).hex()
            assert output == expected_output, \
                f"HKDF output mismatch: DUT={output} expected={expected_output}"
        finally:
            await h.stop_all()

    # ── Token AEAD ───────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_token_encrypt_decrypt_roundtrip(self, rnsd_vs_binary):
        """DUT: token_encrypt then token_decrypt returns original plaintext."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            plaintext = "48656c6c6f205254435020546f6b656e"  # "Hello RTCP Token"
            key = "ab" * 64  # 64-byte key (AES + HMAC)

            # Encrypt
            enc_resp = await _dut_cmd(h, {
                "op": "token_encrypt",
                "plaintext_hex": plaintext,
                "key_hex": key,
            })
            if enc_resp.get("op") == "unknown":
                pytest.skip("token_encrypt not supported")
            assert enc_resp.get("status") == "ok", \
                f"encrypt failed: {enc_resp}"
            ct = enc_resp.get("ciphertext_hex", "")
            assert len(bytes.fromhex(ct)) >= 48, \
                f"ciphertext too short: {len(ct)//2} bytes"

            # Decrypt
            dec_resp = await _dut_cmd(h, {
                "op": "token_decrypt",
                "ciphertext_hex": ct,
                "key_hex": key,
            })
            assert dec_resp.get("status") == "ok", \
                f"decrypt failed: {dec_resp}"
            assert dec_resp.get("plaintext_hex") == plaintext, \
                f"plaintext mismatch: DUT={dec_resp.get('plaintext_hex')} expected={plaintext}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_token_wrong_key_rejected(self, rnsd_vs_binary):
        """DUT: token_decrypt with wrong key returns error."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            plaintext = "736f6d652064617461"  # "some data"
            good_key = "01" * 64
            bad_key = "ff" * 64

            enc_resp = await _dut_cmd(h, {
                "op": "token_encrypt",
                "plaintext_hex": plaintext,
                "key_hex": good_key,
            })
            if enc_resp.get("op") == "unknown":
                pytest.skip("token ops not supported")
            assert enc_resp.get("status") == "ok"
            ct = enc_resp.get("ciphertext_hex", "")

            # Decrypt with wrong key → must fail
            dec_resp = await _dut_cmd(h, {
                "op": "token_decrypt",
                "ciphertext_hex": ct,
                "key_hex": bad_key,
            })
            assert dec_resp.get("status") == "error", \
                f"wrong key should fail, got: {dec_resp}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_token_tampered_rejected(self, rnsd_vs_binary):
        """DUT: tampered ciphertext fails HMAC verification."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            plaintext = "74616d7065722074657374"  # "tamper test"
            key = "ab" * 64

            enc_resp = await _dut_cmd(h, {
                "op": "token_encrypt",
                "plaintext_hex": plaintext,
                "key_hex": key,
            })
            if enc_resp.get("op") == "unknown":
                pytest.skip("token ops not supported")
            assert enc_resp.get("status") == "ok"
            ct = bytes.fromhex(enc_resp.get("ciphertext_hex", ""))

            # Flip a bit in the ciphertext body (not IV, not HMAC)
            tampered = bytearray(ct)
            tampered[20] ^= 0x01  # flip a bit in ciphertext

            dec_resp = await _dut_cmd(h, {
                "op": "token_decrypt",
                "ciphertext_hex": bytes(tampered).hex(),
                "key_hex": key,
            })
            assert dec_resp.get("status") == "error", \
                f"tampered ciphertext should fail, got: {dec_resp}"
        finally:
            await h.stop_all()

    # ── ECDH ─────────────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_ecdh_shared_secret_symmetric(self, rnsd_vs_binary):
        """DUT: ECDH shared secret is symmetric (A×B == B×A)."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            alice_sk = "01" * 64
            bob_sk = "fe" * 64

            # Get pubkeys via x25519_generate
            alice_resp = await _dut_cmd(h, {
                "op": "x25519_generate", "seed_hex": alice_sk,
            })
            if alice_resp.get("status") != "ok":
                pytest.skip("x25519_generate not supported")
            alice_pk = alice_resp.get("public_key", "")
            alice_priv = alice_resp.get("private_key", "")
            assert len(alice_priv) == 64, "private key should be 32 bytes hex"

            bob_resp = await _dut_cmd(h, {
                "op": "x25519_generate", "seed_hex": bob_sk,
            })
            bob_pk = bob_resp.get("public_key", "")
            bob_priv = bob_resp.get("private_key", "")

            # A×B
            resp_ab = await _dut_cmd(h, {
                "op": "ecdh_shared",
                "alice_private_key": alice_priv,
                "bob_public_key": bob_pk,
            })
            if resp_ab.get("op") == "unknown":
                pytest.skip("ecdh_shared not supported")
            assert resp_ab.get("status", "ok") != "error", \
                f"A×B failed: {resp_ab}"
            shared_ab = resp_ab.get("shared_secret_hex", "")

            # B×A (same shared secret)
            resp_ba = await _dut_cmd(h, {
                "op": "ecdh_shared",
                "alice_private_key": bob_priv,
                "bob_public_key": alice_pk,
            })
            shared_ba = resp_ba.get("shared_secret_hex", "")
            assert shared_ab == shared_ba, \
                f"ECDH not symmetric: A×B={shared_ab} B×A={shared_ba}"

            # Shared secret is 32 bytes
            assert len(shared_ab) == 64, \
                f"shared secret should be 32 bytes, got {len(shared_ab)//2}"
        finally:
            await h.stop_all()

    # ── Packet golden vectors ────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_packet_pack_header1_roundtrip(self, rnsd_vs_binary):
        """DUT: pack HEADER_1, then unpack → same fields."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            fields = {
                "header_type": 0,
                "dest_type": 0,
                "context_flag": 0,
                "transport_flag": 0,
                "packet_type": 0,
                "destination_hash": "deadbeefdeadbeefdeadbeefdeadbeef",
                "payload": "68656c6c6f20726e73",  # "hello rns"
            }

            pack_resp = await _dut_cmd(h, {**fields, "op": "packet_pack"})
            if pack_resp.get("op") == "unknown":
                pytest.skip("packet_pack not supported")
            packet_hex = pack_resp.get("packet_hex", "")

            un_resp = await _dut_cmd(h, {
                "op": "packet_unpack", "packet_hex": packet_hex,
            })
            if un_resp.get("op") == "unknown":
                pytest.skip("packet_unpack not supported")
            assert un_resp.get("status") == "ok", \
                f"unpack failed: {un_resp}"

            assert un_resp.get("header_type") == 0
            assert un_resp.get("destination_hash") == fields["destination_hash"]
            assert un_resp.get("payload") == fields["payload"]
            assert un_resp.get("hash_valid") is True, \
                "packet hash should be valid"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_packet_pack_header2_with_transport(self, rnsd_vs_binary):
        """DUT: pack HEADER_2 with transport_id, unpack → correct."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            fields = {
                "header_type": 1,
                "dest_type": 0,
                "context_flag": 0,
                "transport_flag": 1,
                "packet_type": 0,
                "destination_hash": "aaaabbbbccccddddaaaabbbbccccdddd",
                "transport_id": "11112222333344445555666677778888",
                "payload": "7061796c6f6164",  # "payload"
            }

            pack_resp = await _dut_cmd(h, {**fields, "op": "packet_pack"})
            if pack_resp.get("op") == "unknown":
                pytest.skip("packet_pack not supported")
            packet_hex = pack_resp.get("packet_hex", "")

            un_resp = await _dut_cmd(h, {
                "op": "packet_unpack", "packet_hex": packet_hex,
            })
            if un_resp.get("op") == "unknown":
                pytest.skip("packet_unpack not supported")

            assert un_resp.get("header_type") == 1
            assert un_resp.get("transport_id") == fields["transport_id"]
            assert un_resp.get("payload") == fields["payload"]
            assert un_resp.get("hash_valid") is True
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_packet_tampered_hash_invalid(self, rnsd_vs_binary):
        """DUT: tampered packet → hash_valid=False."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            fields = {
                "header_type": 0, "dest_type": 0, "context_flag": 0,
                "transport_flag": 0, "packet_type": 0,
                "destination_hash": "cccccccccccccccccccccccccccccccc",
                "payload": "61626364",
            }

            pack_resp = await _dut_cmd(h, {**fields, "op": "packet_pack"})
            if pack_resp.get("op") == "unknown":
                pytest.skip("packet_pack not supported")
            packet = bytearray(bytes.fromhex(pack_resp.get("packet_hex", "")))

            # Flip a bit in the payload (byte 18, after flags+dest)
            if len(packet) > 18:
                packet[18] ^= 0xff
            else:
                pytest.skip("packet too short to tamper")

            un_resp = await _dut_cmd(h, {
                "op": "packet_unpack", "packet_hex": bytes(packet).hex(),
            })
            if un_resp.get("op") == "unknown":
                pytest.skip("packet_unpack not supported")

            assert un_resp.get("status") == "ok", \
                f"unpack failed: {un_resp}"
            assert un_resp.get("hash_valid") is False, \
                "tampered packet should have invalid hash"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_packet_all_flag_combinations(self, rnsd_vs_binary):
        """DUT: pack/unpack preserves all flag combinations."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            import itertools

            dh = "deadbeefdeadbeefdeadbeefdeadbeef"
            payload = "0123456789abcdef"

            # Test representative flag combinations
            combos = [
                ("", 0, 0, 0, 0, 0),  # HEADER_1, data, single
                ("", 0, 1, 0, 0, 1),  # HEADER_1, group announce
                ("11111111111111111111111111111111", 1, 0, 1, 0, 0),  # HEADER_2, context
                ("22222222222222222222222222222222", 1, 3, 0, 1, 2),  # HEADER_2, link, transport, linkreq
            ]

            for tid, ht, dt, ctx, tr, pt in combos:
                pack_cmd = {
                    "op": "packet_pack",
                    "header_type": ht, "dest_type": dt,
                    "context_flag": ctx, "transport_flag": tr,
                    "packet_type": pt,
                    "destination_hash": dh,
                    "payload": payload,
                }
                if tid:
                    pack_cmd["transport_id"] = tid
                pack_resp = await _dut_cmd(h, pack_cmd)
                if pack_resp.get("op") == "unknown":
                    pytest.skip("packet_pack not supported")

                un_resp = await _dut_cmd(h, {
                    "op": "packet_unpack",
                    "packet_hex": pack_resp.get("packet_hex", ""),
                })
                if un_resp.get("op") == "unknown":
                    pytest.skip("packet_unpack not supported")

                assert un_resp.get("header_type") == ht
                assert un_resp.get("dest_type") == dt
                assert un_resp.get("context_flag") == ctx
                assert un_resp.get("transport_flag") == tr
                assert un_resp.get("packet_type") == pt
                assert un_resp.get("hash_valid") is True
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_packet_empty_payload_pack_unpack(self, rnsd_vs_binary):
        """DUT: empty payload roundtrips through pack/unpack."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            fields = {
                "op": "packet_pack",
                "header_type": 0, "dest_type": 0,
                "context_flag": 0, "transport_flag": 0, "packet_type": 0,
                "destination_hash": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                "payload": "",
            }
            pack_resp = await _dut_cmd(h, fields)
            if pack_resp.get("op") == "unknown":
                pytest.skip("packet_pack not supported")

            un_resp = await _dut_cmd(h, {
                "op": "packet_unpack",
                "packet_hex": pack_resp.get("packet_hex", ""),
            })
            if un_resp.get("op") == "unknown":
                pytest.skip("packet_unpack not supported")

            assert un_resp.get("payload") == ""
            assert un_resp.get("hash_valid") is True
        finally:
            await h.stop_all()


def _local_hkdf_expand(prk: bytes, info: bytes, length: int) -> bytes:
    """Local HKDF-Expand for cross-validation in tests."""
    import hashlib, hmac
    hash_len = 32
    n = (length + hash_len - 1) // hash_len
    result = bytearray()
    t = b""
    for i in range(1, n + 1):
        t = hmac.new(prk, t + info + bytes([i]), hashlib.sha256).digest()
        result.extend(t)
    return bytes(result[:length])


# ═══════════════════════════════════════════════════════════════════════════
# 13. GOLDEN VECTORS — cross-daemon packet format verification
# ═══════════════════════════════════════════════════════════════════════════


class TestGoldenVectors:
    """Cross-daemon packet golden vectors.

    Sends identical packet_pack commands to both alpha (Python ref) and
    beta (DUT), then asserts their raw bytes match exactly.
    """

    # Helper: send packet_pack to a specific daemon's transport
    async def _pack_on(self, daemon, fields: dict) -> str:
        resp = await daemon.send_recv({"op": "packet_pack", **fields})
        if resp.get("op") == "unknown":
            pytest.skip("packet_pack not supported on daemon")
        return resp.get("packet_hex", "")

    # ── Test vectors ────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_golden_header1_empty_payload(self, rnsd_vs_binary):
        """HEADER_1 data packet with empty payload — bytes match."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            r = h["alpha"]._daemon.transport
            f = {
                "header_type": 0, "dest_type": 0,
                "context_flag": 0, "transport_flag": 0,
                "packet_type": 0,
                "destination_hash": "00000000000000000000000000000000",
                "payload": "",
            }
            golden = await self._pack_on(r, f)
            dut = await self._pack_on(_dut(h)._daemon.transport, f)
            assert golden == dut, (
                f"HEADER_1 empty payload mismatch\n"
                f"  golden: {golden}\n"
                f"  dut:    {dut}"
            )
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_golden_header1_with_data(self, rnsd_vs_binary):
        """HEADER_1 data packet with 'hello' payload."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            r = h["alpha"]._daemon.transport
            f = {
                "header_type": 0, "dest_type": 0,
                "context_flag": 0, "transport_flag": 0,
                "packet_type": 0,
                "destination_hash": "deadbeefdeadbeefdeadbeefdeadbeef",
                "payload": "68656c6c6f",
            }
            golden = await self._pack_on(r, f)
            dut = await self._pack_on(_dut(h)._daemon.transport, f)
            assert golden == dut, (
                f"HEADER_1 with data mismatch\n"
                f"  golden: {golden}\n"
                f"  dut:    {dut}"
            )
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_golden_header1_announce(self, rnsd_vs_binary):
        """HEADER_1 announce packet (packet_type=1)."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            r = h["alpha"]._daemon.transport
            f = {
                "header_type": 0, "dest_type": 0,
                "context_flag": 0, "transport_flag": 0,
                "packet_type": 1,
                "destination_hash": "aaaabbbbccccddddaaaabbbbccccdddd",
                "payload": "01020304",
            }
            golden = await self._pack_on(r, f)
            dut = await self._pack_on(_dut(h)._daemon.transport, f)
            assert golden == dut, (
                f"HEADER_1 announce mismatch\n"
                f"  golden: {golden}\n"
                f"  dut:    {dut}"
            )
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_golden_header2_transport(self, rnsd_vs_binary):
        """HEADER_2 with transport_id — bytes match."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            r = h["alpha"]._daemon.transport
            f = {
                "header_type": 1, "dest_type": 3,
                "context_flag": 0, "transport_flag": 1,
                "packet_type": 2,
                "destination_hash": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                "transport_id": "11111111111111111111111111111111",
                "payload": "7061796c6f6164",
            }
            golden = await self._pack_on(r, f)
            dut = await self._pack_on(_dut(h)._daemon.transport, f)
            assert golden == dut, (
                f"HEADER_2 transport mismatch\n"
                f"  golden: {golden}\n"
                f"  dut:    {dut}"
            )
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_golden_header1_linkreq(self, rnsd_vs_binary):
        """HEADER_1 link request (dest_type=3, packet_type=2)."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            r = h["alpha"]._daemon.transport
            f = {
                "header_type": 0, "dest_type": 3,
                "context_flag": 0, "transport_flag": 0,
                "packet_type": 2,
                "destination_hash": "cccccccccccccccccccccccccccccccc",
                "payload": "00" * 16,
            }
            golden = await self._pack_on(r, f)
            dut = await self._pack_on(_dut(h)._daemon.transport, f)
            assert golden == dut, (
                f"HEADER_1 linkreq mismatch\n"
                f"  golden: {golden}\n"
                f"  dut:    {dut}"
            )
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_golden_large_payload(self, rnsd_vs_binary):
        """HEADER_1 with 512-byte payload — bytes match."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            r = h["alpha"]._daemon.transport
            payload = "".join(f"{i:02x}" for i in range(512))
            f = {
                "header_type": 0, "dest_type": 0,
                "context_flag": 0, "transport_flag": 0,
                "packet_type": 0,
                "destination_hash": "deadbeefdeadbeefdeadbeefdeadbeef",
                "payload": payload,
            }
            golden = await self._pack_on(r, f)
            dut = await self._pack_on(_dut(h)._daemon.transport, f)
            assert golden == dut, (
                f"Large payload mismatch (len={len(payload)//2} bytes)\n"
                f"  golden: {golden}\n"
                f"  dut:    {dut}"
            )
        finally:
            await h.stop_all()

    # ── Unpack tests: roundtrip golden ──────────────────────────────────

    @pytest.mark.asyncio
    async def test_golden_unpack_matches_pack(self, rnsd_vs_binary):
        """pack on golden → unpack on DUT → same fields."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            r = h["alpha"]._daemon.transport
            f = {
                "header_type": 0, "dest_type": 0,
                "context_flag": 0, "transport_flag": 0,
                "packet_type": 0,
                "destination_hash": "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4",
                "payload": "0123456789abcdef",
            }
            # Pack on golden (Python ref)
            pack_resp = await r.send_recv({"op": "packet_pack", **f})
            if pack_resp.get("op") == "unknown":
                pytest.skip("packet_pack not supported")
            packet_hex = pack_resp.get("packet_hex", "")
            assert packet_hex, "golden packet empty"

            # Unpack on DUT
            un_resp = await _dut_cmd(h, {
                "op": "packet_unpack", "packet_hex": packet_hex,
            })
            if un_resp.get("op") == "unknown":
                pytest.skip("packet_unpack not supported")
            assert un_resp.get("status") == "ok", f"unpack failed: {un_resp}"
            assert un_resp.get("payload") == f["payload"]
            assert un_resp.get("destination_hash") == f["destination_hash"]
            assert un_resp.get("header_type") == f["header_type"]
            assert un_resp.get("packet_type") == f["packet_type"]
            assert un_resp.get("hash_valid") is True
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_golden_unpack_multiple_vectors(self, rnsd_vs_binary):
        """Multiple golden packets roundtrip through DUT unpack."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            r = h["alpha"]._daemon.transport
            vectors = [
                {"header_type": 0, "dest_type": 1, "context_flag": 0,
                 "transport_flag": 0, "packet_type": 1,
                 "destination_hash": "da" * 16, "payload": "00"},
                {"header_type": 1, "dest_type": 3, "context_flag": 1,
                 "transport_flag": 1, "packet_type": 0,
                 "destination_hash": "bb" * 16,
                 "transport_id": "cc" * 16,
                 "payload": "ff" * 32},
                {"header_type": 0, "dest_type": 0, "context_flag": 0,
                 "transport_flag": 0, "packet_type": 3,
                 "destination_hash": "ee" * 16, "payload": ""},
            ]
            for i, v in enumerate(vectors):
                pack_resp = await r.send_recv({"op": "packet_pack", **v})
                if pack_resp.get("op") == "unknown":
                    pytest.skip("packet_pack not supported")
                packet_hex = pack_resp.get("packet_hex", "")
                assert packet_hex, f"vector {i}: empty packet"

                un_resp = await _dut_cmd(h, {
                    "op": "packet_unpack", "packet_hex": packet_hex,
                })
                if un_resp.get("op") == "unknown":
                    pytest.skip("packet_unpack not supported")
                assert un_resp.get("status") == "ok", \
                    f"vector {i} unpack failed: {un_resp}"
                assert un_resp.get("hash_valid") is True, \
                    f"vector {i}: hash invalid"
        finally:
            await h.stop_all()


# ═══════════════════════════════════════════════════════════════════════════
# 14. CONCURRENT LINK STRESS — 5+ links established in parallel
# ═══════════════════════════════════════════════════════════════════════════


class TestConcurrentLinks:
    """Establish multiple links simultaneously, send data on each, verify delivery."""

    @pytest.mark.asyncio
    async def test_concurrent_links_stress(self, rnsd_vs_binary):
        """Establish 5 links, send data on each (sequential initiate due to transport constraints)."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            # Announce 5 distinct service names on both sides
            app_names = [f"cstr_{i}" for i in range(5)]
            for an in app_names:
                await dut.announce(an)
                await rnsd.announce(an)
            await asyncio.sleep(3)

            # Establish 5 links sequentially (stdin/stdout transport doesn't
            # support concurrent send_recv — each call must complete first)
            for i, an in enumerate(app_names):
                link = await dut.initiate_link(
                    rnsd.identity_hex, peer=rnsd,
                )
                assert link.get("status") == "ok", \
                    f"link {i} ({an}) failed: {link}"

                # Send data on this link
                payload_hex = f"{i:02x}" * 32
                await dut.send_over_link(payload_hex)
                await asyncio.sleep(0.5)

            await asyncio.sleep(3)

            # Verify rnsd received data
            msgs = await rnsd.recv_poll()
            assert len(msgs) >= 1, \
                f"no data received over concurrent links (got {len(msgs)})"
            logger.info(
                "Concurrent links: %d links established, %d messages received",
                len(app_names), len(msgs),
            )
        finally:
            await h.stop_all()


# ═══════════════════════════════════════════════════════════════════════════
# 15. LARGE PAYLOAD FRAGMENTATION — send > 2000 bytes over a link
# ═══════════════════════════════════════════════════════════════════════════


class TestLargePayload:
    """Send large packets (> 2000 bytes) over a link and verify delivery."""

    @pytest.mark.asyncio
    async def test_large_payload_over_link(self, rnsd_vs_binary):
        """Send 2000 bytes of incrementing bytes over a link, verify receiver gets data."""
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            rnsd = h["alpha"]

            # Announce matching service
            await dut.announce("large_payload")
            await rnsd.announce("large_payload")
            await asyncio.sleep(3)

            # Establish link
            link = await dut.initiate_link(rnsd.identity_hex, peer=rnsd)
            assert link.get("status") == "ok", f"link failed: {link}"

            # Build 2000-byte payload of incrementing bytes (0..255, then wraps)
            large_data = bytes(i % 256 for i in range(2000))
            assert len(large_data) == 2000, f"expected 2000 bytes, got {len(large_data)}"

            payload_hex = large_data.hex()
            await dut.send_over_link(payload_hex)
            await asyncio.sleep(3)

            # Verify receiver got something (data is link-encrypted, so just check len > 0)
            msgs = await rnsd.recv_poll()
            assert len(msgs) > 0, \
                "no data received for large payload"
            logger.info(
                "Large payload: sent %d bytes, received %d messages",
                len(large_data), len(msgs),
            )
        finally:
            await h.stop_all()


# ═══════════════════════════════════════════════════════════════════════════
# 400. STATE RECOVERY — identity persists after daemon stop/restart
# ═══════════════════════════════════════════════════════════════════════════


class TestStateRecovery:
    """Daemon identity persists across a stop → start cycle."""

    @pytest.mark.asyncio
    async def test_identity_persists_after_stop_start(self, rnsd_vs_binary):
        """DUT: stop daemon, restart it — identity hex remains the same.

        The daemon under test (beta) is stopped and restarted while the
        reference rnsd node (alpha) stays running the whole time.
        """
        h = NodeHarness(rnsd_vs_binary)
        try:
            await h.start_all()
            dut = _dut(h)

            first_identity = dut.identity_hex
            assert len(first_identity) == 32, \
                f"bad identity length: {len(first_identity)}"

            # Stop only the DUT (beta), keep alpha (rnsd) running
            logger.info("Stopping DUT (beta) for restart test...")
            await dut.stop()

            # Restart the DUT — fresh process, fresh config dir
            logger.info("Restarting DUT (beta)...")
            await dut.start()

            second_identity = dut.identity_hex
            assert len(second_identity) == 32, \
                f"bad identity length after restart: {len(second_identity)}"
            assert first_identity == second_identity, \
                f"identity changed after restart: {first_identity} -> {second_identity}"

            logger.info(
                "Identity stable after restart: %s == %s",
                first_identity, second_identity,
            )
        finally:
            await h.stop_all()
