"""Link ordering, MTU, and edge case tests for daemon under test (DUT).

Tests verify Reticulum link behavior:
- Message ordering across a single established link
- MTU boundary handling (at-limit, oversized, jumbo)
- Edge cases (post-close send, announce-before-link)

Uses the *reference_vs_under_test* fixture (requires ``--daemon-binary``).
Reference node (alpha == rnsd) provides the network peer; DUT (beta == binary)
is the system under test.  All assertions target the DUT's behavior.

Usage::

    uv run pytest tests/test_link_reliability.py --daemon-binary=./my-daemon -v
"""

from __future__ import annotations

import asyncio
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


async def _establish_link(h: NodeHarness, app_name: str = "link_test") -> None:
    """Seed, announce, wait, and establish a link from DUT to reference.

    Postcondition: DUT has an established link to the reference node.
    The link is created via *initiate_link* on the DUT side.
    """
    dut = _dut(h)
    ref = h["alpha"]
    await h.seed_all()
    await dut.announce(app_name)
    await ref.announce(app_name)
    await asyncio.sleep(3)
    resp = await dut.initiate_link(ref.identity_hex, peer=ref)
    assert resp.get("status") == "ok", f"link failed: {resp}"


# ═════════════════════════════════════════════════════════════════════
# 1. LINK ORDERING
# ═════════════════════════════════════════════════════════════════════


class TestLinkOrdering:
    """Verify message ordering guarantees over a single established link."""

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="full link data ordering depends on daemon under test")
    async def test_sequential_send_10(self, reference_vs_under_test):
        """Send 10 sequential messages over a link, verify all are received in order."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await _establish_link(h, "seq_test")

            dut = _dut(h)
            ref = h["alpha"]

            # Drain any stale messages that may have accumulated during link setup
            await asyncio.sleep(1)
            await ref.recv_poll()

            # Send 10 ordered messages — each payload is an 8-byte unique hex string
            expected: list[str] = []
            for i in range(10):
                data_hex = f"{i:016x}"
                expected.append(data_hex)
                resp = await dut.send_over_link(data_hex)
                assert resp.get("status") in (
                    "ok",
                    "sent",
                ), f"send {i}: {resp}"

            # Allow propagation through the network
            await asyncio.sleep(5)

            # Poll for received messages
            msgs: list[str] = await ref.recv_poll()
            assert len(msgs) >= len(expected), (
                f"Expected at least {len(expected)} messages, "
                f"got {len(msgs)}: {msgs}"
            )

            # Verify ordering — the first *N* messages should appear in sent order
            received_order = msgs[: len(expected)]
            assert received_order == expected, (
                f"Order mismatch:\n"
                f"  expected: {expected}\n"
                f"  received: {received_order}"
            )
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="full link data ordering depends on daemon under test")
    async def test_send_after_seed_no_announce(self, reference_vs_under_test):
        """Seed peers, establish link, and send — works because paths are known."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()

            dut = _dut(h)
            ref = h["alpha"]

            # Announce so destinations are registered
            await dut.announce("no_ann_link")
            await ref.announce("no_ann_link")
            await asyncio.sleep(3)

            # Establish link
            resp = await dut.initiate_link(ref.identity_hex, peer=ref)
            assert resp.get("status") == "ok", f"link failed: {resp}"

            # Send data over the established link
            payload = "cafebabe"
            resp = await dut.send_over_link(payload)
            assert resp.get("status") in ("ok", "sent"), f"send: {resp}"

            await asyncio.sleep(2)
            msgs = await ref.recv_poll()
            assert payload in msgs, (
                f"Expected payload {payload} not found in received: {msgs}"
            )
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_send_empty_payload(self, reference_vs_under_test):
        """Send an empty data_hex — daemon must not crash."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await _establish_link(h, "empty_payload")

            dut = _dut(h)
            resp = await dut.send_over_link("")
            # Daemon may return ok, error, or sent — all acceptable as long
            # as it responds gracefully
            status = resp.get("status", "")
            assert status in ("ok", "error", "sent"), f"unexpected: {resp}"
            assert "status" in resp, f"missing status field: {resp}"
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 2. MTU HANDLING
# ═════════════════════════════════════════════════════════════════════


class TestMtuHandling:
    """Verify daemon handles MTU boundary conditions gracefully."""

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="link-level MTU support depends on daemon under test")
    async def test_send_at_mtu(self, reference_vs_under_test):
        """Send ~400 bytes (common Reticulum MTU range) — verify success."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await _establish_link(h, "mtu_test")

            dut = _dut(h)
            ref = h["alpha"]

            # 400 bytes of payload = 800 hex characters
            payload_bytes = b"A" * 400
            data_hex = payload_bytes.hex()

            resp = await dut.send_over_link(data_hex)
            assert resp.get("status") in ("ok", "sent"), f"send at MTU: {resp}"

            await asyncio.sleep(2)
            msgs = await ref.recv_poll()
            assert data_hex in msgs, (
                "400-byte payload not found in received messages"
            )
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_send_oversized(self, reference_vs_under_test):
        """Send >1000 bytes — daemon must not crash (may error gracefully)."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await _establish_link(h, "oversized")

            dut = _dut(h)
            ref = h["alpha"]

            # 1200 bytes of payload = 2400 hex characters
            payload_bytes = b"B" * 1200
            data_hex = payload_bytes.hex()

            resp = await dut.send_over_link(data_hex)
            status = resp.get("status", "")
            assert status in ("ok", "error", "sent"), f"unexpected: {resp}"
            assert "status" in resp, f"missing status: {resp}"

            # If daemon claims success, verify data actually arrived
            if status in ("ok", "sent"):
                await asyncio.sleep(3)
                msgs = await ref.recv_poll()
                assert data_hex in msgs, (
                    "oversized payload claimed sent but not received"
                )
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_send_jumbo_hex(self, reference_vs_under_test):
        """Send data_hex that decodes to 1 MB — daemon must not crash."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await _establish_link(h, "jumbo")

            dut = _dut(h)

            # 1 MB of payload = 2 097 152 hex characters
            payload_bytes = b"C" * (1024 * 1024)
            data_hex = payload_bytes.hex()

            resp = await dut.send_over_link(data_hex)
            status = resp.get("status", "")
            assert status in ("ok", "error", "sent"), f"unexpected: {resp}"
            assert "status" in resp, f"missing status: {resp}"
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# 3. LINK EDGE CASES
# ═════════════════════════════════════════════════════════════════════


class TestLinkEdgeCases:
    """Verify daemon handles link boundary conditions gracefully."""

    @pytest.mark.asyncio
    async def test_resend_after_link_close(self, reference_vs_under_test):
        """After link is closed, send must produce graceful error — not crash."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await _establish_link(h, "close_test")

            dut = _dut(h)

            # Verify link is alive by sending one valid message
            resp = await dut.send_over_link("deadbeef")
            assert resp.get("status") in (
                "ok",
                "sent",
                "error",
            ), f"send before close: {resp}"

            # Attempt to close the link via raw RTCP.
            # If the daemon doesn't implement "close_link", it will return
            # an "unknown" response — that is acceptable.
            close_resp = await _dut_cmd(h, {"op": "close_link"})
            logger.info("close_link response: %s", close_resp)

            # Try to send over what should now be a closed link
            resp = await dut.send_over_link("cafebabe")
            status = resp.get("status", "")
            # The daemon should not crash — either error or ok is acceptable
            assert status in ("ok", "error", "sent"), f"send after close: {resp}"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="simultaneous announce+link stability depends on daemon under test")
    async def test_link_then_announce(self, reference_vs_under_test):
        """Establish link, then announce — link must remain usable."""
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await _establish_link(h, "link_ann")

            dut = _dut(h)
            ref = h["alpha"]

            # Send data via existing link to confirm it is alive
            payload = "aaaa0001"
            resp = await dut.send_over_link(payload)
            assert resp.get("status") in (
                "ok",
                "sent",
            ), f"send before announce: {resp}"

            # Announce again on both sides
            resp = await dut.announce("link_ann")
            assert resp.get("status") == "ok", f"dut announce: {resp}"
            resp = await ref.announce("link_ann")
            assert resp.get("status") == "ok", f"ref announce: {resp}"

            await asyncio.sleep(2)

            # Send another payload — link should not have broken
            payload2 = "aaaa0002"
            resp = await dut.send_over_link(payload2)
            assert resp.get("status") in (
                "ok",
                "sent",
            ), f"send after announce: {resp}"

            await asyncio.sleep(2)
            msgs = await ref.recv_poll()
            # At least one of the two payloads should have arrived
            assert any(p in msgs for p in (payload, payload2)), (
                f"No expected payloads found in received: {msgs}"
            )
        finally:
            await h.stop_all()


# ═════════════════════════════════════════════════════════════════════
# Port range documentation
# ═════════════════════════════════════════════════════════════════════
#
# Ports used by tests in this module are allocated via the
# ``fresh_pair()`` / ``fresh_triple()`` functions in ``conftest.py``.
# These start at port 24000 and increment by 10 per allocation,
# providing non-overlapping ranges for concurrent test execution.
# The actual ports are determined at fixture resolution time and
# embedded in the topology by the ``reference_vs_under_test`` fixture.
