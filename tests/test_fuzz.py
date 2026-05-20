"""
Negative testing and crash resistance for RTCP daemons.

These tests verify daemons handle garbage input gracefully without crashing.
A daemon that crashes on malformed input is not production-ready.

Usage:
    pytest tests/test_fuzz.py --daemon-binary=./my-daemon -v
"""

from __future__ import annotations

import asyncio
import json
import logging

import pytest

from testiculum.harness import NodeHarness

logger = logging.getLogger(__name__)


# ── Helper utilities ─────────────────────────────────────────────────────


def _dut(h: NodeHarness):
    """Return the node under test (beta, the binary daemon)."""
    return h["beta"]


async def _dut_cmd(h: NodeHarness, cmd: dict):
    """Send a JSON command to the daemon under test and return the response."""
    node = _dut(h)
    daemon = getattr(node, "_daemon", None)
    return await daemon.transport.send_recv(cmd)


async def _dut_write_raw(h: NodeHarness, data: bytes):
    """Write raw bytes to the daemon under test's stdin."""
    node = _dut(h)
    daemon = getattr(node, "_daemon", None)
    writer = daemon.transport._writer
    writer.write(data)
    await writer.drain()


async def _dut_ping(h: NodeHarness) -> bool:
    """Send a valid ping and return True if pong received."""
    try:
        resp = await _dut_cmd(h, {"op": "ping"})
        ok = resp.get("op") == "pong" or resp.get("response") == "pong"
        if ok:
            logger.debug("Ping OK: %s", resp)
        else:
            logger.warning("Unexpected ping response: %s", resp)
        return ok
    except Exception as exc:
        logger.warning("Ping failed: %s", exc)
        return False


async def _start_harness(reference_vs_under_test) -> NodeHarness:
    """Start harness and return it."""
    h = NodeHarness(reference_vs_under_test)
    try:
        await h.start_all()
    except Exception:
        await h.stop_all()
        raise
    return h


# ══════════════════════════════════════════════════════════════════════════════
# TestMalformedJson — garbage JSON and non-JSON input
# ══════════════════════════════════════════════════════════════════════════════


class TestMalformedJson:
    """Daemon must not crash on malformed or non-JSON input."""

    @pytest.mark.asyncio
    async def test_not_json(self, reference_vs_under_test):
        """Send 'not json' as stdin — daemon must not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            await _dut_write_raw(h, b"not json\n")
            await asyncio.sleep(0.2)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after receiving non-JSON input"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_partial_json(self, reference_vs_under_test):
        """Send {'op': — daemon must not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            await _dut_write_raw(h, b'{"op":\n')
            await asyncio.sleep(0.2)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after receiving partial JSON"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_array_instead_of_object(self, reference_vs_under_test):
        """Send [1,2,3] — daemon must not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            await _dut_write_raw(h, b"[1,2,3]\n")
            await asyncio.sleep(0.2)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after receiving array instead of object"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_unclosed_brace(self, reference_vs_under_test):
        """Send {'op': 'ping' (no closing brace) — daemon must not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            await _dut_write_raw(h, b'{"op": "ping"\n')
            await asyncio.sleep(0.2)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after receiving unclosed brace"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_utf8_bom(self, reference_vs_under_test):
        """Send UTF-8 BOM then valid ping — daemon must not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            bom = b"\xef\xbb\xbf"
            await _dut_write_raw(h, bom + b'{"op": "ping"}\n')
            await asyncio.sleep(0.2)
            # BOM-prefixed JSON may or may not be parsed; daemon should still be alive
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after receiving UTF-8 BOM"
        finally:
            await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# TestInvalidOpcodes — invalid op field values
# ══════════════════════════════════════════════════════════════════════════════


class TestInvalidOpcodes:
    """Daemon must handle invalid opcodes gracefully."""

    @pytest.mark.asyncio
    async def test_op_is_number(self, reference_vs_under_test):
        """Send {'op': 123} — daemon should not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            await _dut_write_raw(h, json.dumps({"op": 123}).encode() + b"\n")
            await asyncio.sleep(0.2)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after receiving numeric op"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_op_is_null(self, reference_vs_under_test):
        """Send {'op': null} — daemon should not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            await _dut_write_raw(h, json.dumps({"op": None}).encode() + b"\n")
            await asyncio.sleep(0.2)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after receiving null op"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_missing_op_field(self, reference_vs_under_test):
        """Send {'not_op': 'ping'} — daemon should not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            await _dut_write_raw(h, json.dumps({"not_op": "ping"}).encode() + b"\n")
            await asyncio.sleep(0.2)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after receiving message with missing op field"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_empty_object(self, reference_vs_under_test):
        """Send {} — daemon should not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            await _dut_write_raw(h, b"{}\n")
            await asyncio.sleep(0.2)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after receiving empty object"
        finally:
            await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# TestMissingFields — operations without required fields
# ══════════════════════════════════════════════════════════════════════════════


class TestMissingFields:
    """Daemon must not crash when required fields are missing."""

    @pytest.mark.asyncio
    async def test_announce_no_app_name(self, reference_vs_under_test):
        """Send announce without app_name — daemon should use default or error, not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            resp = await _dut_cmd(h, {"op": "announce"})
            logger.debug("announce no app_name: %s", resp)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after announce without app_name"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_seed_no_dest(self, reference_vs_under_test):
        """Send seed_peer without dest_hex — daemon should not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            resp = await _dut_cmd(h, {"op": "seed_peer"})
            logger.debug("seed_peer without dest: %s", resp)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after seed_peer without dest_hex"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_has_path_no_dest(self, reference_vs_under_test):
        """Send has_path without dest_hex — daemon should not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            resp = await _dut_cmd(h, {"op": "has_path"})
            logger.debug("has_path without dest: %s", resp)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after has_path without dest_hex"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_initiate_link_no_dest(self, reference_vs_under_test):
        """Send initiate_link without dest_hex — daemon should not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            resp = await _dut_cmd(h, {"op": "initiate_link"})
            logger.debug("initiate_link without dest: %s", resp)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after initiate_link without dest_hex"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_send_no_data(self, reference_vs_under_test):
        """Send send_over_link without data_hex — daemon should not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            resp = await _dut_cmd(h, {"op": "send_over_link"})
            logger.debug("send_over_link without data: %s", resp)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after send_over_link without data_hex"
        finally:
            await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# TestInvalidValues — operations with badly-formed value fields
# ══════════════════════════════════════════════════════════════════════════════


class TestInvalidValues:
    """Daemon must handle invalid field values without crashing."""

    @pytest.mark.asyncio
    async def test_dest_hex_short(self, reference_vs_under_test):
        """Send has_path with 8-char dest_hex instead of 32 — daemon should not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            resp = await _dut_cmd(h, {"op": "has_path", "target": "abcdef12"})
            logger.debug("has_path short dest: %s", resp)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after receiving short dest_hex"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_dest_hex_garbage(self, reference_vs_under_test):
        """Send has_path with 'zzzz' as dest_hex — daemon should not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            resp = await _dut_cmd(h, {"op": "has_path", "target": "zzzz"})
            logger.debug("has_path garbage dest: %s", resp)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after receiving garbage dest_hex"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_data_hex_garbage(self, reference_vs_under_test):
        """Send send_over_link with 'zzzz' as data_hex — daemon should not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            resp = await _dut_cmd(h, {"op": "send_over_link", "data_hex": "zzzz"})
            logger.debug("send_over_link garbage data: %s", resp)
            # It's acceptable if there's no link yet — the test is about not crashing
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after receiving garbage data_hex"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_app_name_very_long(self, reference_vs_under_test):
        """Send announce with 10000-char app_name — daemon should truncate or error, not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            long_name = "x" * 10000
            resp = await _dut_cmd(h, {"op": "announce", "app_name": long_name})
            logger.debug("announce very long name: %s", resp)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after receiving very long app_name"
        finally:
            await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# TestProtocolEdgeCases — protocol-level edge cases
# ══════════════════════════════════════════════════════════════════════════════


class TestProtocolEdgeCases:
    """Daemon must handle protocol edge cases without crashing."""

    @pytest.mark.asyncio
    async def test_empty_line(self, reference_vs_under_test):
        """Send an empty line followed by a valid ping — ping should work."""
        h = await _start_harness(reference_vs_under_test)
        try:
            await _dut_write_raw(h, b"\n")
            await asyncio.sleep(0.1)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after receiving empty line"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_newlines_only(self, reference_vs_under_test):
        """Send \\n\\n\\n then ping — daemon must not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            await _dut_write_raw(h, b"\n\n\n")
            await asyncio.sleep(0.2)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after receiving newlines only"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_very_long_line(self, reference_vs_under_test):
        """Send a 100KB line of garbage — daemon must not crash."""
        h = await _start_harness(reference_vs_under_test)
        try:
            garbage = b"A" * 100_000 + b"\n"
            await _dut_write_raw(h, garbage)
            await asyncio.sleep(0.3)
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after receiving 100KB garbage line"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_multiple_objects_one_line(self, reference_vs_under_test):
        """Send {'op':'ping'}{'op':'ping'} — daemon should handle first, not crash on second."""
        h = await _start_harness(reference_vs_under_test)
        try:
            await _dut_write_raw(h, b'{"op":"ping"}{"op":"ping"}\n')
            await asyncio.sleep(0.3)
            # Try to read any response — if it crashes, ping will fail
            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after receiving multiple JSON objects on one line"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_stress_100_fast(self, reference_vs_under_test):
        """Send 100 rapid-fire announces — verify daemon still responds."""
        h = await _start_harness(reference_vs_under_test)
        try:
            # Fire 100 announces in batches, draining responses between batches
            node = _dut(h)
            daemon = getattr(node, "_daemon", None)
            transport = daemon.transport

            for batch_start in range(0, 100, 10):
                for i in range(batch_start, min(batch_start + 10, 100)):
                    cmd = {"op": "announce", "app_name": f"stress_{i}"}
                    line = json.dumps(cmd) + "\n"
                    transport._writer.write(line.encode())
                await transport._writer.drain()
                await asyncio.sleep(0.2)

            # Drain all remaining announce responses
            for _ in range(100):
                try:
                    await asyncio.wait_for(transport.recv(), timeout=0.1)
                except (asyncio.TimeoutError, Exception):
                    break

            alive = await _dut_ping(h)
            assert alive, "Daemon crashed after 100 rapid-fire announces"
            logger.info("Daemon survived 100 rapid-fire announces")
        finally:
            await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# Port range documentation
# ══════════════════════════════════════════════════════════════════════════════
#
# Port allocation for fuzz tests:
#   These tests use the `reference_vs_under_test` fixture, which allocates ports
#   from the global sequential allocator in conftest.py (starting at 24000,
#   incrementing by 10 per allocation). Each fuzz test creates one topology
#   with a TCP server (alpha, reference) and a TCP client (beta, binary under test).
#
#   Since fuzz tests do not require port-level isolation between individual
#   test cases (each test starts and stops its own NodeHarness), the sequential
#   allocator is sufficient. If parallel execution is needed, the allocator
#   must become session-scoped or use OS-assigned ephemeral ports.
#
# Port range used: 24000–24999 (default test range)
# Actual ports allocated per test: 2 (server + ephemeral client)
