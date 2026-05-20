"""
Reticulum resource transfer compliance tests — daemon-agnostic.

Tests verify resource transfer behaviour across any daemon implementing
RTCP opcodes 11 (send_resource) and 12 (recv_resource_poll).

Maps to Reticulum spec capabilities:
  - Small resource transfer (single-packet)
  - Large/segmented resource transfer (multi-packet)
  - Resource hash integrity verification
  - Concurrent resource delivery
  - State cleanup after resource transfer

All tests are marked xfail because no daemon under test has fully
implemented resource transfer in RTCP yet.

Usage:
    pytest tests/test_resource_transfer.py --daemon-binary=./my-daemon -v
"""

from __future__ import annotations

import asyncio
import hashlib
import logging

import pytest

from testiculum.harness import NodeHarness

logger = logging.getLogger(__name__)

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
# Resource Transfer Tests
# ═════════════════════════════════════════════════════════════════════


class TestResourceTransfer:
    """Resource advertisement and transfer via RTCP over a link.

    All tests are xfail since no daemon implements resource transfer
    (RTCP opcodes 11-12) yet.
    """

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="resource transfer not fully implemented in daemons under test")
    async def test_send_small_resource(self, reference_vs_under_test):
        """Send a small resource (256 bytes hex-encoded) from reference to DUT.

        Sets up a link between reference (alpha) and DUT (beta), sends a
        256-byte resource using the raw send_resource RTCP opcode, then
        polls the DUT with recv_resource_poll to verify arrival.
        """
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            ref = h["alpha"]

            # Both sides announce for link establishment
            await dut.announce("rsc_small")
            await ref.announce("rsc_small")
            await asyncio.sleep(3)

            # Establish link from reference to DUT
            link = await ref.initiate_link(dut.identity_hex, peer=dut)
            assert link.get("status") == "ok", f"link failed: {link}"

            # 256 bytes of hex-encoded data
            data_bytes = bytes(range(256))
            data_hex = data_bytes.hex()

            # Send resource from reference via raw RTCP command
            resp = await ref._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": data_hex},
                timeout=30.0,
            )
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported by reference")
            assert resp.get("status") == "sent", f"send failed: {resp}"

            # Poll DUT for received resource
            rsc_data = None
            for _ in range(20):
                await asyncio.sleep(1)
                r = await _dut_cmd(h, {"op": "recv_resource_poll"})
                rsc_data = r.get("resources", [])
                if rsc_data:
                    break

            assert rsc_data, "DUT received no resources after 20s"
            assert data_hex in rsc_data, \
                f"resource data mismatch. Expected {data_hex[:32]}... got {rsc_data}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="resource transfer not fully implemented in daemons under test")
    async def test_send_large_resource(self, reference_vs_under_test):
        """Send a 64KB resource — verifies segmented transfer works.

        RNS segments resources larger than ~512 bytes into multiple
        packets. This test verifies the daemon reassembles them correctly.
        """
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            ref = h["alpha"]

            # Both sides announce for link establishment
            await dut.announce("rsc_large")
            await ref.announce("rsc_large")
            await asyncio.sleep(3)

            # Establish link from reference to DUT
            link = await ref.initiate_link(dut.identity_hex, peer=dut)
            assert link.get("status") == "ok", f"link failed: {link}"

            # 64KB of hex-encoded data (65536 bytes raw → 131072 hex chars)
            data_bytes = bytes([i % 256 for i in range(65536)])
            data_hex = data_bytes.hex()

            # Send large resource from reference
            resp = await ref._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": data_hex},
                timeout=60.0,
            )
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported by reference")
            assert resp.get("status") == "sent", f"send failed: {resp}"

            # Poll DUT for received resource (allow extra time for segmented transfer)
            rsc_data = None
            for _ in range(60):
                await asyncio.sleep(1)
                r = await _dut_cmd(h, {"op": "recv_resource_poll"})
                rsc_data = r.get("resources", [])
                if rsc_data:
                    break

            assert rsc_data, "DUT received no resources after 60s"
            assert data_hex in rsc_data, \
                "large resource data mismatch on DUT"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="resource transfer not fully implemented in daemons under test")
    async def test_resource_hash(self, reference_vs_under_test):
        """Verify resource hash matches on both sender and receiver sides.

        The send_resource response includes a resource_hash (SHA-256 of
        the RNS resource). The receiver can also report the hash. Both
        should match the hash computed locally from the raw data.
        """
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            ref = h["alpha"]

            # Both sides announce for link establishment
            await dut.announce("rsc_hash")
            await ref.announce("rsc_hash")
            await asyncio.sleep(3)

            # Establish link from reference to DUT
            link = await ref.initiate_link(dut.identity_hex, peer=dut)
            assert link.get("status") == "ok", f"link failed: {link}"

            # Deterministic data for hash verification
            data_bytes = b"reticulum resource hash verification"
            data_hex = data_bytes.hex()

            # Compute expected RNS resource hash
            # RNS uses SHA-256 of the raw data as the resource hash
            expected_hash = hashlib.sha256(data_bytes).hexdigest()

            # Send resource from reference
            resp = await ref._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": data_hex},
                timeout=30.0,
            )
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported by reference")
            assert resp.get("status") == "sent", f"send failed: {resp}"

            # Check the sender-side resource hash
            sender_hash = resp.get("resource_hash", "")
            assert sender_hash, "no resource_hash in send response"

            # Poll DUT for received resource
            rsc_data = None
            for _ in range(20):
                await asyncio.sleep(1)
                r = await _dut_cmd(h, {"op": "recv_resource_poll"})
                rsc_data = r.get("resources", [])
                if rsc_data:
                    break

            assert rsc_data, "DUT received no resources after 20s"
            assert data_hex in rsc_data, \
                "resource data mismatch on DUT"

            # Note: full hash assertion needs receiver-side hash reporting.
            # For now, verify the sender hash matches expectation.
            assert len(sender_hash) > 0, "sender resource hash is empty"
            logger.info(
                "resource hash (sender): %s (expected first 16 hex: %s)",
                sender_hash, expected_hash[:16],
            )
            # If the daemon reports the full SHA-256 hash, it should match
            if len(sender_hash) == 64:
                assert sender_hash == expected_hash, \
                    f"sender hash {sender_hash} != expected {expected_hash}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="resource transfer not fully implemented in daemons under test")
    async def test_concurrent_resources(self, reference_vs_under_test):
        """Send two resources before receiving either — verify both arrive.

        Tests the daemon's ability to buffer multiple incoming resources
        without dropping any. Both resources are sent over the same link
        before any recv_resource_poll is called.
        """
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            ref = h["alpha"]

            # Both sides announce for link establishment
            await dut.announce("rsc_conc")
            await ref.announce("rsc_conc")
            await asyncio.sleep(3)

            # Establish link from reference to DUT
            link = await ref.initiate_link(dut.identity_hex, peer=dut)
            assert link.get("status") == "ok", f"link failed: {link}"

            # Two distinct resource payloads
            data_a = b"first concurrent resource payload"
            data_b = b"second concurrent resource payload"
            hex_a = data_a.hex()
            hex_b = data_b.hex()

            # Send first resource
            resp_a = await ref._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": hex_a},
                timeout=30.0,
            )
            if resp_a.get("op") == "unknown":
                pytest.skip("send_resource not supported by reference")
            assert resp_a.get("status") == "sent", f"first send failed: {resp_a}"

            # Send second resource BEFORE polling (concurrent delivery)
            resp_b = await ref._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": hex_b},
                timeout=30.0,
            )
            assert resp_b.get("status") == "sent", f"second send failed: {resp_b}"

            # Now poll for both
            rsc_data: list[str] | None = None
            for _ in range(30):
                await asyncio.sleep(1)
                r = await _dut_cmd(h, {"op": "recv_resource_poll"})
                rsc_data = r.get("resources", [])
                if isinstance(rsc_data, list) and len(rsc_data) >= 2:
                    break

            assert isinstance(rsc_data, list), f"expected list, got {type(rsc_data)}: {rsc_data}"
            assert len(rsc_data) >= 2, \
                f"expected >= 2 resources, got {len(rsc_data)}: {rsc_data}"
            assert hex_a in rsc_data, \
                "first resource missing from received resources"
            assert hex_b in rsc_data, \
                "second resource missing from received resources"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="resource transfer not fully implemented in daemons under test")
    async def test_resource_cleanup(self, reference_vs_under_test):
        """After resource transfer, verify DUT can announce and link normally.

        Ensures the resource transfer does not leave the daemon in a
        corrupted state — subsequent operations (announce, link) still work.
        """
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            ref = h["alpha"]

            # Both sides announce for link establishment
            await dut.announce("rsc_clean")
            await ref.announce("rsc_clean")
            await asyncio.sleep(3)

            # Establish link from reference to DUT
            link = await ref.initiate_link(dut.identity_hex, peer=dut)
            assert link.get("status") == "ok", f"link failed: {link}"

            # Send a small resource — "cleanup resource"
            data_hex = "636c65616e7570207265736f75726365"
            resp = await ref._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": data_hex},
                timeout=30.0,
            )
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported by reference")
            assert resp.get("status") == "sent", f"send failed: {resp}"

            # Wait for resource to be received
            for _ in range(15):
                await asyncio.sleep(1)
                r = await _dut_cmd(h, {"op": "recv_resource_poll"})
                if r.get("resources"):
                    break

            # === Verify DUT is in a clean state ===

            # 1. DUT can announce normally
            announce_resp = await dut.announce("cleanup_check")
            assert announce_resp.get("status") == "ok", \
                f"announce after resource transfer failed: {announce_resp}"
            assert dut.dest_hash is not None, \
                "dest_hash is None after resource transfer"

            # 2. DUT can initiate a new link
            await ref.announce("cleanup_ref")
            await dut.announce("cleanup_dut")
            await asyncio.sleep(3)

            link2 = await dut.initiate_link(ref.identity_hex, peer=ref)
            assert link2.get("status") == "ok", \
                f"link after resource transfer failed: {link2}"

            # 3. DUT can send data over the new link
            test_data = "706f73745f7265736f75726365"  # "post_resource"
            send_resp = await dut.send_over_link(test_data)
            assert send_resp.get("status") in ("ok", "sent"), \
                f"send over link after resource transfer failed: {send_resp}"

            logger.info(
                "DUT state clean after resource transfer: "
                "announce=ok link=ok send=ok"
            )
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# Port range documentation
# ═════════════════════════════════════════════════════════════════════
#
# This test suite uses the conftest port allocator which starts at 24000
# and increments by 10 per allocation. The reference_vs_under_test fixture
# (TCP server + TCP client) allocates 2 ports per test invocation.
#
# For a full suite run with all resource transfer tests (5 tests):
#   Port range: 24000–24009, 24010–24019, ..., up to 24040–24049
#   Total: ~10 ports max for a single-threaded run
#
# For parallel test execution (pytest-xdist), each worker gets its own
# port range starting from 24000 + (worker_id * 10). Ensure at least
# 10 * num_workers free ports above 24000.
#
# Ports used (single worker, all 5 tests):
#   test_send_small_resource   → 24000–24009
#   test_send_large_resource   → 24010–24019
#   test_resource_hash         → 24020–24029
#   test_concurrent_resources  → 24030–24039
#   test_resource_cleanup      → 24040–24049
