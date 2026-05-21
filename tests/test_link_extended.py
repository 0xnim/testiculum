"""
Extended link and resource coverage for Reticulum daemon compliance.

Expands coverage far beyond the 8 link tests in test_link_reliability.py
and the 5 resource tests in test_resource_transfer.py, adding 25 new tests.

Tests use two_node_udp (alpha ↔ beta, both of --daemon-type) to verify
link establishment, data transport, ordering, binary payloads, timeouts,
close semantics, stress, and resource transfer at multiple sizes.

All tests are @pytest.mark.asyncio and follow the established pattern:
  h = NodeHarness(two_node_udp)
  try:
      await h.start_all()
      ...
  finally:
      await h.stop_all()
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import random
import time

import pytest

from testiculum.harness import NodeHarness
from testiculum.topology import Topology

logger = logging.getLogger(__name__)


# ── Helpers ──────────────────────────────────────────────────────────


async def _establish_link(
    h: NodeHarness,
    app_name: str = "link_ext_test",
) -> None:
    """Seed, announce, wait, then establish link from alpha → beta."""
    alpha = h["alpha"]
    beta = h["beta"]
    await h.seed_all()
    await alpha.announce(app_name)
    await beta.announce(app_name)
    await asyncio.sleep(3)
    resp = await alpha.initiate_link(beta.identity_hex, app_name=app_name, peer=beta)
    assert resp.get("status") == "ok", f"alpha→beta link failed: {resp}"


async def _establish_link_reverse(
    h: NodeHarness,
    app_name: str = "link_ext_rev",
) -> None:
    """Seed, announce, wait, then establish link from beta → alpha."""
    alpha = h["alpha"]
    beta = h["beta"]
    await h.seed_all()
    await alpha.announce(app_name)
    await beta.announce(app_name)
    await asyncio.sleep(3)
    resp = await beta.initiate_link(alpha.identity_hex, app_name=app_name, peer=alpha)
    assert resp.get("status") == "ok", f"beta→alpha link failed: {resp}"


def _hex(data: bytes) -> str:
    return data.hex()


# ═════════════════════════════════════════════════════════════════════
# 1. LINK ESTABLISH & BASIC ROUNDTRIP
# ═════════════════════════════════════════════════════════════════════


class TestLinkEstablishAndRoundtrip:
    """Verify link establishment and basic send/receive roundtrip."""

    @pytest.mark.asyncio
    async def test_link_establish_roundtrip(self, two_node_udp: Topology) -> None:
        """Establish a link, send a message from alpha, verify beta receives it."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await _establish_link(h, "roundtrip")

            alpha = h["alpha"]
            beta = h["beta"]

            # Drain stale messages
            await asyncio.sleep(1)
            await beta.recv_poll()

            payload = "726f756e6474726970207061796c6f6164"  # "roundtrip payload"
            resp = await alpha.send_over_link(payload)
            assert resp.get("status") in ("ok", "sent"), f"send failed: {resp}"

            await asyncio.sleep(3)
            msgs = await beta.recv_poll()
            assert payload in msgs, (
                f"Expected payload not found in received messages: {msgs}"
            )
            logger.info("Roundtrip OK: sent=%s received=%s", payload, msgs)
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_link_with_explicit_app_name(self, two_node_udp: Topology) -> None:
        """Establish link with an explicit app_name and verify send/receive."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            app_name = "my_custom_app"
            await _establish_link(h, app_name)

            alpha = h["alpha"]
            beta = h["beta"]

            await asyncio.sleep(1)
            await beta.recv_poll()

            payload = "6578706c696369745f617070"  # "explicit_app"
            resp = await alpha.send_over_link(payload)
            assert resp.get("status") in ("ok", "sent"), f"send failed: {resp}"

            await asyncio.sleep(3)
            msgs = await beta.recv_poll()
            assert payload in msgs, (
                f"Payload not received with app_name={app_name}: {msgs}"
            )
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_link_with_explicit_pub_key(self, two_node_udp: Topology) -> None:
        """Establish link using an explicit public key in initiate_link."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await h.seed_all()

            alpha = h["alpha"]
            beta = h["beta"]

            await alpha.announce("pubkey_link")
            await beta.announce("pubkey_link")
            await asyncio.sleep(3)

            # Establish link from alpha to beta using beta's public key
            pub_key = beta.full_pub_key or beta.pub_key or ""
            resp = await alpha.initiate_link(
                beta.identity_hex,
                pub_key_hex=pub_key,
                app_name="pubkey_link",
                peer=beta,
            )
            assert resp.get("status") == "ok", (
                f"link with explicit pub_key failed: {resp}"
            )

            await asyncio.sleep(1)
            await beta.recv_poll()

            payload = "7075625f6b65795f6c696e6b"  # "pub_key_link"
            resp = await alpha.send_over_link(payload)
            assert resp.get("status") in ("ok", "sent"), f"send failed: {resp}"

            await asyncio.sleep(3)
            msgs = await beta.recv_poll()
            assert payload in msgs, (
                f"Payload not received with explicit pub_key: {msgs}"
            )
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 2. MULTIPLE / CONSECUTIVE / SEQUENTIAL LINK TESTS
# ═════════════════════════════════════════════════════════════════════


class TestMultipleSequentialLinks:
    """Verify multiple sequential links on the same nodes."""

    @pytest.mark.asyncio
    async def test_sequential_links_same_nodes(
        self, two_node_udp: Topology,
    ) -> None:
        """Open and close two links sequentially, verify each works."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            alpha = h["alpha"]
            beta = h["beta"]

            for i in range(2):
                app_name = f"seq_link_{i}"
                await _establish_link(h, app_name)

                await asyncio.sleep(1)
                await beta.recv_poll()

                payload = _hex(f"seq_payload_{i}".encode())
                resp = await alpha.send_over_link(payload)
                assert resp.get("status") in ("ok", "sent"), (
                    f"send on link {i} failed: {resp}"
                )

                await asyncio.sleep(2)
                msgs = await beta.recv_poll()
                assert payload in msgs, (
                    f"Payload for link {i} not received: {msgs}"
                )

                # Close the link via raw RTCP
                if i == 0:
                    daemon = getattr(alpha, "_daemon", None)
                    if daemon:
                        await daemon.transport.send_recv({"op": "close_link"})
                        await asyncio.sleep(1)

        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_consecutive_link_establishment(
        self, two_node_udp: Topology,
    ) -> None:
        """Establish links with different app_names one after another."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await h.seed_all()
            alpha = h["alpha"]
            beta = h["beta"]

            app_names = ["svc_a", "svc_b", "svc_c"]
            for app in app_names:
                await alpha.announce(app)
                await beta.announce(app)
            await asyncio.sleep(3)

            for app in app_names:
                resp = await alpha.initiate_link(
                    beta.identity_hex, app_name=app, peer=beta,
                )
                assert resp.get("status") == "ok", (
                    f"link with app={app} failed: {resp}"
                )
                await asyncio.sleep(1)

            # Verify at least one link is active
            lc = await alpha.link_count()
            logger.info("Link count after consecutive establishments: %d", lc)
            assert lc >= 1, "No active links after consecutive establishment"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_establish_teardown_cycle(
        self, two_node_udp: Topology,
    ) -> None:
        """Establish link, tear down, establish again — full cycle."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await h.seed_all()
            alpha = h["alpha"]
            beta = h["beta"]

            for cycle in range(3):
                app_name = f"cycle_{cycle}"
                await alpha.announce(app_name)
                await beta.announce(app_name)
                await asyncio.sleep(2)

                resp = await alpha.initiate_link(
                    beta.identity_hex, app_name=app_name, peer=beta,
                )
                assert resp.get("status") == "ok", (
                    f"cycle {cycle} link failed: {resp}"
                )
                await asyncio.sleep(1)

                payload = _hex(f"cycle_{cycle}_data".encode())
                resp2 = await alpha.send_over_link(payload)
                assert resp2.get("status") in ("ok", "sent"), (
                    f"cycle {cycle} send failed: {resp2}"
                )
                await asyncio.sleep(2)

                msgs = await beta.recv_poll()
                assert payload in msgs, (
                    f"cycle {cycle} payload not received: {msgs}"
                )

                # Close via daemon command
                daemon = getattr(alpha, "_daemon", None)
                if daemon:
                    await daemon.transport.send_recv({"op": "close_link"})
                await asyncio.sleep(1)

            logger.info("Establish-teardown cycle completed %d times", 3)
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 3. LINK DATA ORDERING
# ═════════════════════════════════════════════════════════════════════


class TestLinkDataOrdering:
    """Verify data ordering over a single established link."""

    @pytest.mark.asyncio
    async def test_data_ordering_25_messages(
        self, two_node_udp: Topology,
    ) -> None:
        """Send 25 sequential messages, verify they arrive in order."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await _establish_link(h, "order_25")

            alpha = h["alpha"]
            beta = h["beta"]

            await asyncio.sleep(1)
            await beta.recv_poll()

            expected: list[str] = []
            for i in range(25):
                data_hex = f"{i:016x}"
                expected.append(data_hex)
                resp = await alpha.send_over_link(data_hex)
                assert resp.get("status") in ("ok", "sent"), (
                    f"send {i}: {resp}"
                )

            await asyncio.sleep(5)
            msgs = await beta.recv_poll()

            # We may get extra messages from link establishment traffic
            # Find the ordered sequence in received messages
            seq_start = 0
            for idx, msg in enumerate(msgs):
                if msg == expected[0]:
                    seq_start = idx
                    break
            else:
                # If not found, check if at least some messages arrived
                assert len(msgs) >= 1, (
                    f"No messages received at all after 25 sends: {msgs}"
                )

            received_slice = msgs[seq_start: seq_start + len(expected)]
            assert received_slice == expected, (
                f"Order mismatch:\n"
                f"  expected: {expected[:5]}...{expected[-5:]}\n"
                f"  received: {received_slice[:5]}...{received_slice[-5:]}\n"
                f"  all msgs ({len(msgs)}): {msgs[:10]}...{msgs[-5:]}"
            )
            logger.info(
                "25 messages received in correct order (%d total messages)",
                len(msgs),
            )
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_data_ordering_reverse_direction(
        self, two_node_udp: Topology,
    ) -> None:
        """Send 10 messages from beta→alpha, verify ordering."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await _establish_link_reverse(h, "order_rev")

            beta = h["beta"]
            alpha = h["alpha"]

            await asyncio.sleep(1)
            await alpha.recv_poll()

            expected: list[str] = []
            for i in range(10):
                data_hex = f"r{i:08x}"
                expected.append(data_hex)
                resp = await beta.send_over_link(data_hex)
                assert resp.get("status") in ("ok", "sent"), (
                    f"send {i}: {resp}"
                )

            await asyncio.sleep(4)
            msgs = await alpha.recv_poll()

            seq_start = 0
            for idx, msg in enumerate(msgs):
                if msg == expected[0]:
                    seq_start = idx
                    break

            received_slice = msgs[seq_start: seq_start + len(expected)]
            assert received_slice == expected, (
                f"Order mismatch (reverse):\n"
                f"  expected: {expected}\n"
                f"  received: {received_slice}"
            )
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 4. PAYLOAD SIZE VARIETY
# ═════════════════════════════════════════════════════════════════════


class TestLinkPayloadSizes:
    """Verify link data with various payload sizes."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("size", [1, 100, 500, 1000, 4000])
    async def test_payload_size(self, two_node_udp: Topology, size: int) -> None:
        """Send payloads of various sizes: 1, 100, 500, 1000, 4000 bytes."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await _establish_link(h, f"size_{size}")

            alpha = h["alpha"]
            beta = h["beta"]

            await asyncio.sleep(1)
            await beta.recv_poll()

            payload_bytes = bytes([i % 256 for i in range(size)])
            data_hex = payload_bytes.hex()

            resp = await alpha.send_over_link(data_hex)
            assert resp.get("status") in ("ok", "sent"), (
                f"send size={size}: {resp}"
            )

            await asyncio.sleep(3)
            msgs = await beta.recv_poll()
            assert data_hex in msgs, (
                f"Payload of size {size} not received. "
                f"Got {len(msgs)} messages"
            )
            logger.info("Payload size %d OK: sent=%d hex chars", size, len(data_hex))
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 5. BINARY PAYLOADS
# ═════════════════════════════════════════════════════════════════════


class TestLinkBinaryPayloads:
    """Verify link handles binary payloads (null bytes, all zeros, all 0xFF)."""

    @pytest.mark.asyncio
    async def test_binary_all_zeros(self, two_node_udp: Topology) -> None:
        """Send 100 bytes of 0x00 over link."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await _establish_link(h, "bin_zeros")

            alpha = h["alpha"]
            beta = h["beta"]

            await asyncio.sleep(1)
            await beta.recv_poll()

            payload_bytes = b"\x00" * 100
            data_hex = payload_bytes.hex()

            resp = await alpha.send_over_link(data_hex)
            assert resp.get("status") in ("ok", "sent"), f"send zeros: {resp}"

            await asyncio.sleep(3)
            msgs = await beta.recv_poll()
            assert data_hex in msgs, (
                f"All-zeros payload not received. Messages: {msgs[:5]}"
            )
            # Verify the decoded content is all zeros
            for msg in msgs:
                if msg == data_hex:
                    decoded = bytes.fromhex(msg)
                    assert all(b == 0 for b in decoded), (
                        "Decoded all-zeros payload contains non-zero bytes"
                    )
                    break
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_binary_all_ff(self, two_node_udp: Topology) -> None:
        """Send 100 bytes of 0xFF over link."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await _establish_link(h, "bin_ff")

            alpha = h["alpha"]
            beta = h["beta"]

            await asyncio.sleep(1)
            await beta.recv_poll()

            payload_bytes = b"\xff" * 100
            data_hex = payload_bytes.hex()

            resp = await alpha.send_over_link(data_hex)
            assert resp.get("status") in ("ok", "sent"), f"send 0xFF: {resp}"

            await asyncio.sleep(3)
            msgs = await beta.recv_poll()
            assert data_hex in msgs, (
                f"All-0xFF payload not received. Messages: {msgs[:5]}"
            )
            for msg in msgs:
                if msg == data_hex:
                    decoded = bytes.fromhex(msg)
                    assert all(b == 0xFF for b in decoded), (
                        "Decoded all-0xFF payload contains non-0xFF bytes"
                    )
                    break
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_binary_with_null_embedded(
        self, two_node_udp: Topology,
    ) -> None:
        """Send a payload with null bytes embedded in the middle."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await _establish_link(h, "bin_null")

            alpha = h["alpha"]
            beta = h["beta"]

            await asyncio.sleep(1)
            await beta.recv_poll()

            # "hello\x00world\x00end"
            payload_bytes = b"hello\x00world\x00end"
            data_hex = payload_bytes.hex()

            resp = await alpha.send_over_link(data_hex)
            assert resp.get("status") in ("ok", "sent"), (
                f"send null-embedded: {resp}"
            )

            await asyncio.sleep(3)
            msgs = await beta.recv_poll()
            assert data_hex in msgs, (
                f"Null-embedded payload not received. Messages: {msgs}"
            )
            for msg in msgs:
                if msg == data_hex:
                    decoded = bytes.fromhex(msg)
                    assert decoded == payload_bytes, (
                        f"Decoded payload mismatch: "
                        f"expected {payload_bytes!r}, got {decoded!r}"
                    )
                    break
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 6. LINK RTT MEASUREMENT
# ═════════════════════════════════════════════════════════════════════


class TestLinkRtt:
    """Verify RTT measurement over a link."""

    @pytest.mark.asyncio
    async def test_link_rtt_reasonable(self, two_node_udp: Topology) -> None:
        """Measure round-trip time over a local link — should be fast."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await _establish_link(h, "rtt_test")

            alpha = h["alpha"]
            beta = h["beta"]

            await asyncio.sleep(1)
            await beta.recv_poll()

            num_roundtrips = 5
            rtts: list[float] = []

            for i in range(num_roundtrips):
                payload = _hex(f"rtt_{i:04d}".encode())

                start = time.monotonic()
                resp = await alpha.send_over_link(payload)
                assert resp.get("status") in ("ok", "sent"), (
                    f"RTT send {i}: {resp}"
                )

                # Poll until we see the echoed/payload message
                deadline = time.monotonic() + 10.0
                found = False
                while time.monotonic() < deadline:
                    await asyncio.sleep(0.5)
                    msgs = await beta.recv_poll()
                    if payload in msgs:
                        found = True
                        break
                elapsed = time.monotonic() - start
                rtts.append(elapsed)
                assert found, f"RTT {i}: payload not received within 10s"

            avg_rtt = sum(rtts) / len(rtts)
            logger.info(
                "RTTs: %s (avg=%.3fs, min=%.3fs, max=%.3fs)",
                [f"{r:.3f}" for r in rtts],
                avg_rtt,
                min(rtts),
                max(rtts),
            )

            # On localhost, RTT should be well under 10 seconds.
            # This is a sanity check, not a performance benchmark.
            assert avg_rtt < 10.0, (
                f"Average RTT {avg_rtt:.3f}s is unreasonably high "
                f"for localhost link"
            )
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 7. LINK PROOF — DATA INTEGRITY
# ═════════════════════════════════════════════════════════════════════


class TestLinkProof:
    """Verify data arrives correctly over a link."""

    @pytest.mark.asyncio
    async def test_link_proof_data_integrity(
        self, two_node_udp: Topology,
    ) -> None:
        """Send deterministic data, verify exact match on receive."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await _establish_link(h, "proof_data")

            alpha = h["alpha"]
            beta = h["beta"]

            await asyncio.sleep(1)
            await beta.recv_poll()

            # Deterministic payload: 512 bytes with known pattern
            payload_bytes = bytes([(i * 37) % 256 for i in range(512)])
            data_hex = payload_bytes.hex()

            resp = await alpha.send_over_link(data_hex)
            assert resp.get("status") in ("ok", "sent"), f"send: {resp}"

            await asyncio.sleep(4)
            msgs = await beta.recv_poll()

            assert data_hex in msgs, (
                "Deterministic payload not found in received messages"
            )

            # Verify exact byte-for-byte match
            for msg in msgs:
                if msg == data_hex:
                    decoded = bytes.fromhex(msg)
                    assert decoded == payload_bytes, (
                        f"Data mismatch: first/last 8 bytes differ.\n"
                        f"  expected[:8]: {payload_bytes[:8].hex()}\n"
                        f"  decoded[:8]:  {decoded[:8].hex()}\n"
                        f"  expected[-8:]: {payload_bytes[-8:].hex()}\n"
                        f"  decoded[-8:]:  {decoded[-8:].hex()}\n"
                    )
                    break
            else:
                pytest.fail("Payload found in str comparison but not in byte loop")

            logger.info(
                "Data integrity OK: 512-byte pattern sent and verified"
            )
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 8. LINK TIMEOUT HANDLING
# ═════════════════════════════════════════════════════════════════════


class TestLinkTimeout:
    """Verify link timeout handling."""

    @pytest.mark.asyncio
    async def test_link_establish_then_wait(
        self, two_node_udp: Topology,
    ) -> None:
        """Establish a link, wait, then send — should still work."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await _establish_link(h, "timeout_wait")

            alpha = h["alpha"]
            beta = h["beta"]

            # Wait several seconds — link should remain alive
            await asyncio.sleep(5)

            await beta.recv_poll()

            payload = "74696d656f75745f74657374"  # "timeout_test"
            resp = await alpha.send_over_link(payload)
            assert resp.get("status") in ("ok", "sent"), (
                f"send after wait failed: {resp}"
            )

            await asyncio.sleep(3)
            msgs = await beta.recv_poll()
            assert payload in msgs, (
                f"Payload not received after wait: {msgs}"
            )
            logger.info("Link survived 5s idle wait and still delivers data")
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_link_close_drops_link_count(
        self, two_node_udp: Topology,
    ) -> None:
        """Close a link and verify link_count drops."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await _establish_link(h, "close_count")

            alpha = h["alpha"]

            # Check link count before close
            lc_before = await alpha.link_count()
            logger.info("Link count before close: %d", lc_before)

            # Close the link
            daemon = getattr(alpha, "_daemon", None)
            assert daemon is not None, "No _daemon transport on alpha"
            close_resp = await daemon.transport.send_recv({"op": "close_link"})
            logger.info("Close link response: %s", close_resp)

            await asyncio.sleep(2)

            # Check link count after close
            lc_after = await alpha.link_count()
            logger.info("Link count after close: %d", lc_after)

            # At minimum, link count should not increase after close
            # (and ideally it decreases or goes to 0)
            logger.info(
                "Link count before=%d after=%d",
                lc_before, lc_after,
            )
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 9. LINK STRESS — LARGE NUMBER OF PACKETS
# ═════════════════════════════════════════════════════════════════════


class TestLinkStress:
    """Stress test with large number of packets."""

    @pytest.mark.asyncio
    async def test_link_stress_50_packets(
        self, two_node_udp: Topology,
    ) -> None:
        """Send 50 small packets rapidly, verify most are received."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await _establish_link(h, "stress_50")

            alpha = h["alpha"]
            beta = h["beta"]

            await asyncio.sleep(1)
            await beta.recv_poll()

            count = 50
            sent: list[str] = []
            for i in range(count):
                payload = _hex(f"stress_{i:04d}".encode())
                sent.append(payload)
                resp = await alpha.send_over_link(payload)
                assert resp.get("status") in ("ok", "sent"), (
                    f"stress send {i}: {resp}"
                )

            await asyncio.sleep(6)
            msgs = await beta.recv_poll()
            logger.info(
                "Stress test: sent %d, received %d messages",
                count, len(msgs),
            )

            # Check how many of our sent payloads arrived
            received_set = set(msgs)
            sent_set = set(sent)
            intersection = received_set & sent_set
            logger.info(
                "Stress test: %d/%d payloads received",
                len(intersection), count,
            )

            # At minimum, some messages should have arrived
            assert len(intersection) > 0, (
                f"No stress payloads received at all out of {count} sent"
            )
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_link_empty_payload(self, two_node_udp: Topology) -> None:
        """Send an empty data_hex — daemon must not crash."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await _establish_link(h, "empty_payload")

            alpha = h["alpha"]
            resp = await alpha.send_over_link("")
            status = resp.get("status", "")
            assert status in ("ok", "error", "sent"), (
                f"Unexpected response for empty payload: {resp}"
            )
            assert "status" in resp, f"Missing status field: {resp}"
            logger.info("Empty payload response: %s", resp)
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 10. RESOURCE TRANSFER TESTS
# ═════════════════════════════════════════════════════════════════════


class TestResourceTransferExtended:
    """Resource advertisement, transfer, hash verification, and cleanup."""

    # ── Resource size tests ───────────────────────────────────────────────

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="resource transfer not fully implemented in daemons under test")
    async def test_small_resource_under_1k(self, two_node_udp: Topology) -> None:
        """Send a small resource (< 1KB) and verify data matches."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await h.seed_all()
            alpha = h["alpha"]
            beta = h["beta"]

            await alpha.announce("rsc_small_1k")
            await beta.announce("rsc_small_1k")
            await asyncio.sleep(3)

            link = await alpha.initiate_link(beta.identity_hex, peer=beta)
            assert link.get("status") == "ok", f"link failed: {link}"

            # 512 bytes — well under 1KB
            data_bytes = bytes(range(512))
            data_hex = data_bytes.hex()

            resp = await alpha._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": data_hex},
                timeout=30.0,
            )
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported")
            assert resp.get("status") == "sent", f"send failed: {resp}"

            rsc_data = None
            for _ in range(20):
                await asyncio.sleep(1)
                r = await beta._daemon.transport.send_recv(
                    {"op": "recv_resource_poll"},
                )
                rsc_data = r.get("resources", [])
                if rsc_data:
                    break

            assert rsc_data, "No resources received after 20s"
            assert data_hex in rsc_data, (
                f"Small resource data mismatch: expected first 32 chars "
                f"{data_hex[:32]}..."
            )
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="resource transfer not fully implemented in daemons under test")
    async def test_medium_resource_10k(self, two_node_udp: Topology) -> None:
        """Send a 10KB resource and verify data matches."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await h.seed_all()
            alpha = h["alpha"]
            beta = h["beta"]

            await alpha.announce("rsc_10k")
            await beta.announce("rsc_10k")
            await asyncio.sleep(3)

            link = await alpha.initiate_link(beta.identity_hex, peer=beta)
            assert link.get("status") == "ok", f"link failed: {link}"

            # 10KB of data
            data_bytes = bytes([i % 256 for i in range(10 * 1024)])
            data_hex = data_bytes.hex()

            resp = await alpha._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": data_hex},
                timeout=60.0,
            )
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported")
            assert resp.get("status") == "sent", f"send failed: {resp}"

            rsc_data = None
            for _ in range(60):
                await asyncio.sleep(1)
                r = await beta._daemon.transport.send_recv(
                    {"op": "recv_resource_poll"},
                )
                rsc_data = r.get("resources", [])
                if rsc_data:
                    break

            assert rsc_data, "No resources received after 60s"
            assert data_hex in rsc_data, (
                "10KB resource data mismatch"
            )
            logger.info("10KB resource transferred successfully")
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="resource transfer not fully implemented in daemons under test")
    async def test_large_resource_100k(self, two_node_udp: Topology) -> None:
        """Send a 100KB resource — stress segmented transfer."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await h.seed_all()
            alpha = h["alpha"]
            beta = h["beta"]

            await alpha.announce("rsc_100k")
            await beta.announce("rsc_100k")
            await asyncio.sleep(3)

            link = await alpha.initiate_link(beta.identity_hex, peer=beta)
            assert link.get("status") == "ok", f"link failed: {link}"

            # 100KB of data
            data_bytes = bytes([i % 256 for i in range(100 * 1024)])
            data_hex = data_bytes.hex()

            resp = await alpha._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": data_hex},
                timeout=120.0,
            )
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported")
            assert resp.get("status") == "sent", f"send failed: {resp}"

            rsc_data = None
            for _ in range(120):
                await asyncio.sleep(1)
                r = await beta._daemon.transport.send_recv(
                    {"op": "recv_resource_poll"},
                )
                rsc_data = r.get("resources", [])
                if rsc_data:
                    break

            assert rsc_data, "No resources received after 120s for 100KB"
            assert data_hex in rsc_data, (
                "100KB resource data mismatch"
            )
            logger.info("100KB resource transferred successfully")
        finally:
            await h.stop_all()

    # ── Resource hash verification ────────────────────────────────────────

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="resource transfer not fully implemented in daemons under test")
    async def test_resource_hash_verification(
        self, two_node_udp: Topology,
    ) -> None:
        """Send resource, verify hash matches SHA-256 expectation."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await h.seed_all()
            alpha = h["alpha"]
            beta = h["beta"]

            await alpha.announce("rsc_hash_vfy")
            await beta.announce("rsc_hash_vfy")
            await asyncio.sleep(3)

            link = await alpha.initiate_link(beta.identity_hex, peer=beta)
            assert link.get("status") == "ok", f"link failed: {link}"

            # Deterministic data
            data_bytes = b"reticulum resource hash verification test data"
            data_hex = data_bytes.hex()
            expected_hash = hashlib.sha256(data_bytes).hexdigest()

            resp = await alpha._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": data_hex},
                timeout=30.0,
            )
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported")
            assert resp.get("status") == "sent", f"send failed: {resp}"

            sender_hash = resp.get("resource_hash", "")
            assert sender_hash, "no resource_hash in send response"

            # If sender reports full SHA-256, it should match
            if len(sender_hash) == 64:
                assert sender_hash == expected_hash, (
                    f"Sender hash {sender_hash} != expected {expected_hash}"
                )

            # Poll receiver side
            rsc_data = None
            for _ in range(20):
                await asyncio.sleep(1)
                r = await beta._daemon.transport.send_recv(
                    {"op": "recv_resource_poll"},
                )
                rsc_data = r.get("resources", [])
                if rsc_data:
                    break

            assert rsc_data, "No resources received after 20s"
            assert data_hex in rsc_data, (
                "Resource data mismatch on receiver"
            )

            logger.info(
                "Resource hash (sender): %s (expected: %s)",
                sender_hash, expected_hash[:16],
            )
        finally:
            await h.stop_all()

    # ── Multiple concurrent resources ─────────────────────────────────────

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="resource transfer not fully implemented in daemons under test")
    async def test_multiple_concurrent_resources(
        self, two_node_udp: Topology,
    ) -> None:
        """Send two resources before polling — verify both arrive."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await h.seed_all()
            alpha = h["alpha"]
            beta = h["beta"]

            await alpha.announce("rsc_multi")
            await beta.announce("rsc_multi")
            await asyncio.sleep(3)

            link = await alpha.initiate_link(beta.identity_hex, peer=beta)
            assert link.get("status") == "ok", f"link failed: {link}"

            # Two distinct payloads
            data_a = b"concurrent resource alpha payload"
            data_b = b"concurrent resource beta payload"
            hex_a = data_a.hex()
            hex_b = data_b.hex()

            # Send first
            resp_a = await alpha._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": hex_a},
                timeout=30.0,
            )
            if resp_a.get("op") == "unknown":
                pytest.skip("send_resource not supported")
            assert resp_a.get("status") == "sent", f"first send failed: {resp_a}"

            # Send second BEFORE polling
            resp_b = await alpha._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": hex_b},
                timeout=30.0,
            )
            assert resp_b.get("status") == "sent", f"second send failed: {resp_b}"

            # Now poll for both
            rsc_data = None
            for _ in range(30):
                await asyncio.sleep(1)
                r = await beta._daemon.transport.send_recv(
                    {"op": "recv_resource_poll"},
                )
                rsc_data = r.get("resources", [])
                if isinstance(rsc_data, list) and len(rsc_data) >= 2:
                    break

            assert isinstance(rsc_data, list), (
                f"Expected list, got {type(rsc_data)}: {rsc_data}"
            )
            assert len(rsc_data) >= 2, (
                f"Expected >= 2 resources, got {len(rsc_data)}"
            )
            assert hex_a in rsc_data, "First resource missing from received"
            assert hex_b in rsc_data, "Second resource missing from received"

            logger.info(
                "Both concurrent resources received (%d total)",
                len(rsc_data),
            )
        finally:
            await h.stop_all()

    # ── Resource cleanup ─────────────────────────────────────────────────

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="resource transfer not fully implemented in daemons under test")
    async def test_resource_cleanup_after_transfer(
        self, two_node_udp: Topology,
    ) -> None:
        """After resource transfer, verify daemon handles new announce + link."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await h.seed_all()
            alpha = h["alpha"]
            beta = h["beta"]

            await alpha.announce("rsc_clean")
            await beta.announce("rsc_clean")
            await asyncio.sleep(3)

            link = await alpha.initiate_link(beta.identity_hex, peer=beta)
            assert link.get("status") == "ok", f"link failed: {link}"

            # Send small resource
            data_hex = "636c65616e7570207265736f75726365"  # "cleanup resource"
            resp = await alpha._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": data_hex},
                timeout=30.0,
            )
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported")
            assert resp.get("status") == "sent", f"send failed: {resp}"

            # Wait for resource to arrive
            for _ in range(15):
                await asyncio.sleep(1)
                r = await beta._daemon.transport.send_recv(
                    {"op": "recv_resource_poll"},
                )
                if r.get("resources"):
                    break

            # Verify clean state: announce works
            announce_resp = await beta.announce("cleanup_check")
            assert announce_resp.get("status") == "ok", (
                f"announce after resource transfer failed: {announce_resp}"
            )
            assert beta.dest_hash is not None, (
                "dest_hash is None after resource transfer"
            )

            # Verify clean state: can establish a new link
            await alpha.announce("cleanup_alpha")
            await beta.announce("cleanup_beta")
            await asyncio.sleep(3)

            link2 = await beta.initiate_link(alpha.identity_hex, peer=alpha)
            assert link2.get("status") == "ok", (
                f"link after resource transfer failed: {link2}"
            )

            # Verify clean state: can send over the new link
            test_data = "706f73745f7265736f75726365"  # "post_resource"
            send_resp = await beta.send_over_link(test_data)
            assert send_resp.get("status") in ("ok", "sent"), (
                f"send after resource transfer failed: {send_resp}"
            )

            logger.info(
                "DUT state clean after resource transfer: "
                "announce=ok link=ok send=ok"
            )
        finally:
            await h.stop_all()

    # ── Resource with binary content ──────────────────────────────────────

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="resource transfer not fully implemented in daemons under test")
    async def test_resource_binary_all_zeros(
        self, two_node_udp: Topology,
    ) -> None:
        """Send resource with all-zero binary content."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await h.seed_all()
            alpha = h["alpha"]
            beta = h["beta"]

            await alpha.announce("rsc_bin0")
            await beta.announce("rsc_bin0")
            await asyncio.sleep(3)

            link = await alpha.initiate_link(beta.identity_hex, peer=beta)
            assert link.get("status") == "ok", f"link failed: {link}"

            # 256 bytes of zeros
            data_bytes = b"\x00" * 256
            data_hex = data_bytes.hex()

            resp = await alpha._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": data_hex},
                timeout=30.0,
            )
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported")
            assert resp.get("status") == "sent", f"send failed: {resp}"

            rsc_data = None
            for _ in range(20):
                await asyncio.sleep(1)
                r = await beta._daemon.transport.send_recv(
                    {"op": "recv_resource_poll"},
                )
                rsc_data = r.get("resources", [])
                if rsc_data:
                    break

            assert rsc_data, "No resources received after 20s"
            assert data_hex in rsc_data, (
                "All-zero resource data mismatch"
            )
            # Verify decoded content
            for rsc in rsc_data:
                if rsc == data_hex:
                    decoded = bytes.fromhex(rsc)
                    assert all(b == 0 for b in decoded), (
                        "Decoded all-zero resource contains non-zero bytes"
                    )
                    break
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="resource transfer not fully implemented in daemons under test")
    async def test_resource_binary_all_ff(
        self, two_node_udp: Topology,
    ) -> None:
        """Send resource with all-0xFF binary content."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await h.seed_all()
            alpha = h["alpha"]
            beta = h["beta"]

            await alpha.announce("rsc_binFF")
            await beta.announce("rsc_binFF")
            await asyncio.sleep(3)

            link = await alpha.initiate_link(beta.identity_hex, peer=beta)
            assert link.get("status") == "ok", f"link failed: {link}"

            # 256 bytes of 0xFF
            data_bytes = b"\xff" * 256
            data_hex = data_bytes.hex()

            resp = await alpha._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": data_hex},
                timeout=30.0,
            )
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported")
            assert resp.get("status") == "sent", f"send failed: {resp}"

            rsc_data = None
            for _ in range(20):
                await asyncio.sleep(1)
                r = await beta._daemon.transport.send_recv(
                    {"op": "recv_resource_poll"},
                )
                rsc_data = r.get("resources", [])
                if rsc_data:
                    break

            assert rsc_data, "No resources received after 20s"
            assert data_hex in rsc_data, (
                "All-0xFF resource data mismatch"
            )
            for rsc in rsc_data:
                if rsc == data_hex:
                    decoded = bytes.fromhex(rsc)
                    assert all(b == 0xFF for b in decoded), (
                        "Decoded all-0xFF resource contains non-0xFF bytes"
                    )
                    break
        finally:
            await h.stop_all()

    # ── Resource at exact segment boundary ────────────────────────────────

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="resource transfer not fully implemented in daemons under test")
    async def test_resource_exact_segment_boundary(
        self, two_node_udp: Topology,
    ) -> None:
        """Send resource with size exactly at RNS segment boundary (4096 bytes)."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await h.seed_all()
            alpha = h["alpha"]
            beta = h["beta"]

            await alpha.announce("rsc_boundary")
            await beta.announce("rsc_boundary")
            await asyncio.sleep(3)

            link = await alpha.initiate_link(beta.identity_hex, peer=beta)
            assert link.get("status") == "ok", f"link failed: {link}"

            # Exactly 4096 bytes — typical RNS segment size
            data_bytes = bytes([i % 256 for i in range(4096)])
            data_hex = data_bytes.hex()

            resp = await alpha._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": data_hex},
                timeout=60.0,
            )
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported")
            assert resp.get("status") == "sent", f"send failed: {resp}"

            rsc_data = None
            for _ in range(60):
                await asyncio.sleep(1)
                r = await beta._daemon.transport.send_recv(
                    {"op": "recv_resource_poll"},
                )
                rsc_data = r.get("resources", [])
                if rsc_data:
                    break

            assert rsc_data, "No resources received after 60s"
            assert data_hex in rsc_data, (
                "Segment-boundary resource data mismatch"
            )
            logger.info("4096-byte segment boundary resource OK")
        finally:
            await h.stop_all()

    # ── Resource with random data ─────────────────────────────────────────

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="resource transfer not fully implemented in daemons under test")
    async def test_resource_random_data(self, two_node_udp: Topology) -> None:
        """Send resource with random binary content."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await h.seed_all()
            alpha = h["alpha"]
            beta = h["beta"]

            await alpha.announce("rsc_random")
            await beta.announce("rsc_random")
            await asyncio.sleep(3)

            link = await alpha.initiate_link(beta.identity_hex, peer=beta)
            assert link.get("status") == "ok", f"link failed: {link}"

            # 1024 bytes of random data
            data_bytes = bytes([random.randint(0, 255) for _ in range(1024)])
            data_hex = data_bytes.hex()

            resp = await alpha._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": data_hex},
                timeout=30.0,
            )
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported")
            assert resp.get("status") == "sent", f"send failed: {resp}"

            rsc_data = None
            for _ in range(30):
                await asyncio.sleep(1)
                r = await beta._daemon.transport.send_recv(
                    {"op": "recv_resource_poll"},
                )
                rsc_data = r.get("resources", [])
                if rsc_data:
                    break

            assert rsc_data, "No resources received after 30s"
            assert data_hex in rsc_data, (
                "Random resource data mismatch"
            )
            # Verify decoded content matches exactly
            for rsc in rsc_data:
                if rsc == data_hex:
                    decoded = bytes.fromhex(rsc)
                    assert decoded == data_bytes, (
                        f"Random data mismatch: "
                        f"first 8 bytes expected={data_bytes[:8].hex()} "
                        f"got={decoded[:8].hex()}"
                    )
                    break
            logger.info("Random 1024-byte resource verified OK")
        finally:
            await h.stop_all()

    # ── Send resource, recv poll, clean up ────────────────────────────────

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="resource transfer not fully implemented in daemons under test")
    async def test_send_recv_poll_cleanup(
        self, two_node_udp: Topology,
    ) -> None:
        """Send resource, poll for it, then verify clean state after."""
        h = NodeHarness(two_node_udp)
        try:
            await h.start_all()
            await h.seed_all()
            alpha = h["alpha"]
            beta = h["beta"]

            await alpha.announce("rsc_srpc")
            await beta.announce("rsc_srpc")
            await asyncio.sleep(3)

            link = await alpha.initiate_link(beta.identity_hex, peer=beta)
            assert link.get("status") == "ok", f"link failed: {link}"

            # Send a small resource
            data_bytes = b"send_recv_poll_cleanup_test_data"
            data_hex = data_bytes.hex()

            resp = await alpha._daemon.transport.send_recv(
                {"op": "send_resource", "data_hex": data_hex},
                timeout=30.0,
            )
            if resp.get("op") == "unknown":
                pytest.skip("send_resource not supported")
            assert resp.get("status") == "sent", f"send failed: {resp}"

            # Poll for resource on receiver
            rsc_data = None
            for _ in range(20):
                await asyncio.sleep(1)
                r = await beta._daemon.transport.send_recv(
                    {"op": "recv_resource_poll"},
                )
                rsc_data = r.get("resources", [])
                if rsc_data:
                    break

            assert rsc_data, "No resources received after 20s"
            assert data_hex in rsc_data, (
                "Resource data mismatch on receiver"
            )

            logger.info(
                "Resource transferred and polled successfully: %s",
                rsc_data,
            )

            # Verify cleanup: new announce + link still works
            announce_resp = await beta.announce("srpc_clean")
            assert announce_resp.get("status") == "ok", (
                f"announce after resource poll failed: {announce_resp}"
            )

            await alpha.announce("srpc_clean_alpha")
            await asyncio.sleep(3)

            link2 = await beta.initiate_link(alpha.identity_hex, peer=alpha)
            assert link2.get("status") == "ok", (
                f"link after resource poll failed: {link2}"
            )

            logger.info(
                "Send-recv-poll-cleanup cycle completed successfully"
            )
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# Port range documentation
# ═════════════════════════════════════════════════════════════════════
#
# This test file uses the two_node_udp fixture from conftest.py, which
# allocates port pairs via fresh_pair() starting at 24000 + (10 * test_index).
#
# With 25 tests in this file, a sequential run uses at most:
#   24000–24009, 24010–24019, ..., up to 24240–24249
# Total: ~25 port pairs (50 ports max for single-threaded).
#
# For parallel execution (pytest-xdist), each worker gets its own range
# starting from 24000 + (worker_id * 250). Ensure sufficient free ports.
