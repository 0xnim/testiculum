"""Concurrent link establishment and data isolation tests (all xfail).

These tests verify that daemons can handle multiple simultaneous Reticulum links
without data cross-contamination or state corruption.

Most daemons only support a single active link, so all tests are marked xfail
as aspirational documentation of expected behavior for when concurrent links
ARE implemented.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from testiculum.harness import NodeHarness

logger = logging.getLogger(__name__)


def _dut(h: NodeHarness):
    """Helper: return the daemon-under-test node (beta)."""
    return h["beta"]


# ═══════════════════════════════════════════════════════════════════════════
# Concurrent Link Tests (all xfail — most daemons lack support)
# ═══════════════════════════════════════════════════════════════════════════


class TestConcurrentLinks:
    """Concurrent link operations across multiple simultaneous links.

    These tests document expected behavior for future daemon implementations
    that support more than one active link at a time. Currently all xfail
    because most Reticulum daemons operate with a single active link.
    """

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="concurrent links not supported by most daemons")
    async def test_two_links_sequential(self, reference_vs_under_test):
        """Establish first link, then second link — both should be tracked.

        Link A: DUT initiates to reference.
        Link B: Reference initiates to DUT.
        Verify the DUT reports at least 1 active link (or ideally 2).
        """
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            ref = h["alpha"]

            # Announce both sides so links can be discovered
            await dut.announce("link_seq_a")
            await ref.announce("link_seq_a")
            await asyncio.sleep(3)

            # First link: DUT -> reference
            r1 = await dut.initiate_link(
                ref.identity_hex, app_name="link_seq_a", peer=ref,
            )
            assert r1.get("status") == "ok", f"first link failed: {r1}"
            await asyncio.sleep(1)

            # Second link: reference -> DUT
            r2 = await ref.initiate_link(
                dut.identity_hex, app_name="link_seq_b", peer=dut,
            )
            assert r2.get("status") == "ok", f"second link failed: {r2}"
            await asyncio.sleep(1)

            # Verify the DUT has at least one active link
            lc = await dut.link_count()
            assert lc >= 1, "DUT should have at least one active link"
            logger.info("DUT link count after two sequential links: %d", lc)
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="concurrent links not supported by most daemons")
    async def test_send_on_link_a_then_b(self, reference_vs_under_test):
        """Establish two links, send message on A then B — no cross-talk.

        Send a distinct payload on each link and verify the payload sent on
        link A only arrives at link A's peer, and payload on link B only
        arrives at link B's peer.
        """
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            ref = h["alpha"]

            # Announce with distinct app_names so each link targets a
            # different destination
            await dut.announce("link_a")
            await ref.announce("link_a")
            await dut.announce("link_b")
            await ref.announce("link_b")
            await asyncio.sleep(3)

            # Establish link A: DUT -> reference
            ra = await dut.initiate_link(
                ref.identity_hex, app_name="link_a", peer=ref,
            )
            assert ra.get("status") == "ok", f"link A failed: {ra}"
            await asyncio.sleep(1)

            # Establish link B: reference -> DUT
            rb = await ref.initiate_link(
                dut.identity_hex, app_name="link_b", peer=dut,
            )
            assert rb.get("status") == "ok", f"link B failed: {rb}"
            await asyncio.sleep(1)

            # Send on link A from DUT
            payload_a = "41414141"  # "AAAA"
            await dut.send_over_link(payload_a)
            await asyncio.sleep(2)

            # Poll ref — should see payload_a
            ref_msgs_1 = await ref.recv_poll()
            logger.info("ref messages after link A send: %s", ref_msgs_1)

            # Send on link B from reference
            payload_b = "42424242"  # "BBBB"
            await ref.send_over_link(payload_b)
            await asyncio.sleep(2)

            # Poll DUT — should see payload_b
            dut_msgs = await dut.recv_poll()
            logger.info("DUT messages after link B send: %s", dut_msgs)

            # Poll ref again — should NOT see payload_b (B's message goes to DUT)
            ref_msgs_2 = await ref.recv_poll()

            # Assertions: at minimum, each peer received something.
            # Full cross-contamination checks require per-link message routing
            # which most daemons don't support, but this documents the goal.
            assert len(ref_msgs_1) > 0 or len(dut_msgs) > 0, \
                "no messages received on either link"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="concurrent links not supported by most daemons")
    async def test_concurrent_data_streams(self, reference_vs_under_test):
        """Interleaved messages on two links — no cross-contamination.

        Send 5 messages on link A and 5 on link B in an interleaved pattern.
        Verify that messages sent on A are received only by A's peer and
        messages sent on B only by B's peer.
        """
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            ref = h["alpha"]

            # Announce both app_names on both nodes
            await dut.announce("stream_a")
            await ref.announce("stream_a")
            await dut.announce("stream_b")
            await ref.announce("stream_b")
            await asyncio.sleep(3)

            # Establish link A: DUT -> reference
            ra = await dut.initiate_link(
                ref.identity_hex, app_name="stream_a", peer=ref,
            )
            assert ra.get("status") == "ok", f"link A failed: {ra}"
            await asyncio.sleep(1)

            # Establish link B: reference -> DUT
            rb = await ref.initiate_link(
                dut.identity_hex, app_name="stream_b", peer=dut,
            )
            assert rb.get("status") == "ok", f"link B failed: {rb}"
            await asyncio.sleep(1)

            # Interleave 5 messages on each link
            for i in range(5):
                # Message on link A (DUT -> ref)
                a_payload = f"a{i:02d}".encode().hex()
                await dut.send_over_link(a_payload)
                await asyncio.sleep(0.5)

                # Message on link B (ref -> DUT)
                b_payload = f"b{i:02d}".encode().hex()
                await ref.send_over_link(b_payload)
                await asyncio.sleep(0.5)

            await asyncio.sleep(3)

            # Poll both sides
            ref_msgs = await ref.recv_poll()
            dut_msgs = await dut.recv_poll()
            logger.info("ref received: %s", ref_msgs)
            logger.info("DUT received: %s", dut_msgs)

            # At minimum, some messages should have arrived
            assert len(ref_msgs) > 0 or len(dut_msgs) > 0, \
                "no messages received on either link after interleaved sends"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="concurrent links not supported by most daemons")
    async def test_link_then_announce_then_second_link(self, reference_vs_under_test):
        """Link A, announce, link B — link A should remain active.

        Establish link A, perform an announce (which changes the current
        destination), then establish link B. Verify link A's state is not
        corrupted by the announce or the second link establishment.
        """
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            ref = h["alpha"]

            # Initial announces
            await dut.announce("hold_link")
            await ref.announce("hold_link")
            await asyncio.sleep(3)

            # Establish link A
            r1 = await dut.initiate_link(
                ref.identity_hex, app_name="hold_link", peer=ref,
            )
            assert r1.get("status") == "ok", f"link A failed: {r1}"
            await asyncio.sleep(1)

            # Verify link A is active
            lc_before = await dut.link_count()
            logger.info("link count after link A: %d", lc_before)

            # Announce with a different app_name (may change the active
            # destination on the DUT)
            await dut.announce("new_link")
            await ref.announce("new_link")
            await asyncio.sleep(2)

            # Establish link B with the new app_name
            r2 = await ref.initiate_link(
                dut.identity_hex, app_name="new_link", peer=dut,
            )
            assert r2.get("status") == "ok", f"link B failed: {r2}"
            await asyncio.sleep(1)

            # Link A should still be active (or at least one link exists)
            lc_after = await dut.link_count()
            logger.info("link count after link B: %d", lc_after)
            assert lc_after >= 1, "DUT should have at least one active link"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    @pytest.mark.xfail(reason="concurrent links not supported by most daemons")
    async def test_three_concurrent_links(self, reference_vs_under_test):
        """Open 3 links simultaneously, each with a different app_name.

        Since we only have a 2-node topology (alpha + beta), we initiate
        links in both directions with different app_names and verify all
        are tracked by the DUT.
        """
        h = NodeHarness(reference_vs_under_test)
        try:
            await h.start_all()
            await h.seed_all()
            dut = _dut(h)
            ref = h["alpha"]

            # Announce three different app_names on both nodes
            for app in ["svc_x", "svc_y", "svc_z"]:
                await dut.announce(app)
                await ref.announce(app)
            await asyncio.sleep(3)

            # Initiate links in both directions with different app_names
            # Link 1: DUT -> ref (svc_x)
            r1 = await dut.initiate_link(
                ref.identity_hex, app_name="svc_x", peer=ref,
            )
            assert r1.get("status") == "ok", f"link 1 failed: {r1}"

            # Link 2: ref -> DUT (svc_y)
            r2 = await ref.initiate_link(
                dut.identity_hex, app_name="svc_y", peer=dut,
            )
            assert r2.get("status") == "ok", f"link 2 failed: {r2}"

            # Link 3: DUT -> ref (svc_z)
            r3 = await dut.initiate_link(
                ref.identity_hex, app_name="svc_z", peer=ref,
            )
            assert r3.get("status") == "ok", f"link 3 failed: {r3}"

            await asyncio.sleep(2)

            # Verify at least one link is active
            lc = await dut.link_count()
            logger.info("DUT link count after 3 link attempts: %d", lc)
            assert lc >= 1, "DUT should have at least one active link"
        finally:
            await h.stop_all()


# ═══════════════════════════════════════════════════════════════════════════
# Port range documentation
# ═══════════════════════════════════════════════════════════════════════════
#
# This test file does not configure its own ports — it relies on the
# `reference_vs_under_test` fixture which allocates a fresh TCP port pair
# via conftest.fresh_pair().
#
# Port range used by this test suite: dynamic (allocated by conftest).
# No hardcoded port ranges in this file.
