"""Extended fuzz/negative testing for RTCP daemons.

Expands fuzz coverage beyond the existing test_fuzz.py with additional
edge cases: extreme payload sizes, unicode/null in payloads, rapid-fire
operations, and protocol-level misuse scenarios.

Uses a single reference rnsd node for testing (rnsd_node pattern).
All tests verify the daemon remains responsive after receiving
malformed or abusive input.

Usage:
    pytest tests/test_fuzz_extended.py -v
"""

from __future__ import annotations

import asyncio
import json
import logging

import pytest

from testiculum.harness import NodeHarness
from testiculum.topology import Topology, NetworkConfig, NodeConfig

logger = logging.getLogger(__name__)

# ── Dedicated port range ─────────────────────────────────────────────────

_port_base = 27000


def _fresh_port() -> int:
    """Return an incrementing port for single-node topologies."""
    global _port_base
    p = _port_base
    _port_base += 10
    return p


# ── Shared helper utilities ──────────────────────────────────────────────


async def _start_single_rnsd(impl: str = "rnsd") -> NodeHarness:
    """Start a single rnsd daemon and return the harness.

    Uses a dedicated port so each test gets an isolated daemon.
    """
    port = _fresh_port()
    topo = Topology(
        name=f"fuzz-rnsd-{port}",
        network=NetworkConfig(type="shared_udp", ports=[port]),
        nodes=[
            NodeConfig(
                name="alpha", impl=impl,
                bind=f"127.0.0.1:{port}",
            ),
        ],
    )
    h = NodeHarness(topo)
    try:
        await h.start_all()
    except Exception:
        await h.stop_all()
        raise
    return h


async def _write_raw(h: NodeHarness, data: bytes) -> None:
    """Write raw bytes to the rnsd node's stdin transport."""
    node = h["alpha"]
    daemon = getattr(node, "_daemon", None)
    assert daemon is not None, "Daemon not available"
    writer = daemon.transport._writer
    writer.write(data)
    await writer.drain()


async def _send_cmd(h: NodeHarness, cmd: dict) -> dict:
    """Send a JSON command to the rnsd node and get the response."""
    node = h["alpha"]
    daemon = getattr(node, "_daemon", None)
    assert daemon is not None, "Daemon not available"
    return await daemon.transport.send_recv(cmd)


async def _ping(h: NodeHarness) -> bool:
    """Send a valid ping and return True if pong received."""
    try:
        resp = await _send_cmd(h, {"op": "ping"})
        ok = resp.get("op") == "pong" or resp.get("response") == "pong"
        if ok:
            logger.debug("Ping OK: %s", resp)
        else:
            logger.warning("Unexpected ping response: %s", resp)
        return ok
    except Exception as exc:
        logger.warning("Ping failed: %s", exc)
        return False


# ══════════════════════════════════════════════════════════════════════════════
# TestMalformedJsonExtended — additional JSON malformations
# ══════════════════════════════════════════════════════════════════════════════


class TestMalformedJsonExtended:
    """Daemon must not crash on additional JSON malformations."""

    @pytest.mark.asyncio
    async def test_empty_json_string(self) -> None:
        """Send an empty JSON string '' — daemon must not crash."""
        h = await _start_single_rnsd()
        try:
            await _write_raw(h, b"\n")
            await asyncio.sleep(0.2)
            alive = await _ping(h)
            assert alive, "Daemon crashed after receiving empty line"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_truncated_json(self) -> None:
        """Send a truncated JSON object '{' — daemon must not crash."""
        h = await _start_single_rnsd()
        try:
            await _write_raw(h, b"{\n")
            await asyncio.sleep(0.2)
            alive = await _ping(h)
            assert alive, "Daemon crashed after truncated JSON '{'"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_extra_braces_json(self) -> None:
        """Send JSON with extra closing braces '{\"op\":\"ping\"}}' — daemon
        must not crash.
        """
        h = await _start_single_rnsd()
        try:
            await _write_raw(h, b'{"op":"ping"}}\n')
            await asyncio.sleep(0.2)
            alive = await _ping(h)
            assert alive, "Daemon crashed after JSON with extra braces"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_unclosed_bracket_json(self) -> None:
        """Send JSON with unclosed bracket '{\"op\":\"ping\"' — no closing
        brace.
        """
        h = await _start_single_rnsd()
        try:
            await _write_raw(h, b'{"op": "ping"\n')
            await asyncio.sleep(0.2)
            alive = await _ping(h)
            assert alive, "Daemon crashed after unclosed bracket JSON"
        finally:
            await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# TestOversizedPayloads — extreme sizes
# ══════════════════════════════════════════════════════════════════════════════


class TestOversizedPayloads:
    """Daemon must handle oversized payloads gracefully — truncate or
    error, not crash.
    """

    @pytest.mark.asyncio
    async def test_very_large_opcode_name(self) -> None:
        """Send an opcode name that is 4KB long — daemon should truncate
        or error, not crash.
        """
        h = await _start_single_rnsd()
        try:
            huge_op = "x" * 4096
            cmd = {"op": huge_op}
            line = json.dumps(cmd) + "\n"
            await _write_raw(h, line.encode())
            await asyncio.sleep(0.3)
            alive = await _ping(h)
            assert alive, "Daemon crashed after 4KB opcode name"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_very_large_json_payload(self) -> None:
        """Send a 1MB JSON payload — daemon must not crash. May reject
        with an error.
        """
        h = await _start_single_rnsd()
        try:
            # Build a 1MB payload
            large_field = "A" * (1024 * 1024)  # 1MB of 'A's
            cmd = {"op": "ping", "data": large_field}
            line = json.dumps(cmd) + "\n"
            await _write_raw(h, line.encode())
            await asyncio.sleep(0.5)
            alive = await _ping(h)
            assert alive, "Daemon crashed after 1MB JSON payload"
        finally:
            await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# TestRapidFire — repeated operations fast
# ══════════════════════════════════════════════════════════════════════════════


class TestRapidFire:
    """Daemon must survive rapid-fire operation bursts."""

    @pytest.mark.asyncio
    async def test_rapid_fire_50_pings(self) -> None:
        """Send 50 pings in rapid succession within 1 second — daemon
        must still respond to a follow-up ping.
        """
        h = await _start_single_rnsd()
        try:
            node = h["alpha"]
            daemon = getattr(node, "_daemon", None)
            assert daemon is not None
            transport = daemon.transport

            # Send 50 pings in batches, draining responses between batches
            for batch_start in range(0, 50, 10):
                for i in range(batch_start, min(batch_start + 10, 50)):
                    line = json.dumps({"op": "ping"}) + "\n"
                    transport._writer.write(line.encode())
                await transport._writer.drain()
                await asyncio.sleep(0.02)  # 20ms between batches

            # Drain all pong responses
            for _ in range(50):
                try:
                    await asyncio.wait_for(transport.recv(), timeout=0.05)
                except (asyncio.TimeoutError, Exception):
                    break

            alive = await _ping(h)
            assert alive, "Daemon crashed after 50 rapid-fire pings"
            logger.info("Daemon survived 50 rapid-fire pings")
        finally:
            await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# TestProtocolMisuse — protocol-level abuse
# ══════════════════════════════════════════════════════════════════════════════


class TestProtocolMisuse:
    """Daemon must handle protocol misuse gracefully — not crash."""

    @pytest.mark.asyncio
    async def test_stop_then_commands(self) -> None:
        """Send 'stop' followed by more commands — daemon should ignore
        or error on post-stop commands, but not crash the test framework.
        Note: stopping the daemon means subsequent pings will fail, which
        is expected. We verify the stop doesn't cause an exception.
        """
        h = await _start_single_rnsd()
        try:
            # Send stop
            await _send_cmd(h, {"op": "stop"})
            await asyncio.sleep(0.3)

            # Send ping after stop — daemon may or may not respond
            try:
                await _send_cmd(h, {"op": "ping"})
            except (ConnectionError, asyncio.TimeoutError, Exception):
                pass

            # The important thing: no unhandled exception in the test
            logger.info("Stop-then-commands test completed without crash")
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_unknown_opcode_looks_real(self) -> None:
        """Send opcodes that look real but are unknown: 'pingo' and
        'announce_extra'. Daemon must not crash.
        """
        h = await _start_single_rnsd()
        try:
            for fake_op in ["pingo", "announce_extra"]:
                resp = await _send_cmd(h, {"op": fake_op})
                logger.debug("Response to '%s': %s", fake_op, resp)
                await asyncio.sleep(0.1)

            alive = await _ping(h)
            assert alive, "Daemon crashed after unknown opcodes"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_send_without_announce(self) -> None:
        """Send 'send_over_link' without having announced or linked first.
        Daemon must error gracefully, not crash.
        """
        h = await _start_single_rnsd()
        try:
            resp = await _send_cmd(h, {
                "op": "send_over_link",
                "data_hex": "deadbeef",
            })
            logger.debug("send_over_link without link: %s", resp)
            alive = await _ping(h)
            assert alive, "Daemon crashed after send_over_link without link"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_link_to_unknown_destination(self) -> None:
        """Initiate a link to a non-existent 32-char hex destination.
        Daemon must error gracefully, not crash.
        """
        h = await _start_single_rnsd()
        try:
            unknown = "ffffffffffffffffffffffffffffffff"
            resp = await _send_cmd(h, {
                "op": "initiate_link",
                "target": unknown,
            })
            logger.debug("Link to unknown dest: %s", resp)
            alive = await _ping(h)
            assert alive, (
                "Daemon crashed after initiating link to unknown destination"
            )
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_send_resource_without_link(self) -> None:
        """Send 'send_resource' without an active link. Daemon must error
        gracefully, not crash.
        """
        h = await _start_single_rnsd()
        try:
            resp = await _send_cmd(h, {
                "op": "send_resource",
                "data_hex": "deadbeef",
            })
            logger.debug("send_resource without link: %s", resp)
            alive = await _ping(h)
            assert alive, (
                "Daemon crashed after send_resource without link"
            )
        finally:
            await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# TestMissingRequiredFields — missing op, wrong types, negatives
# ══════════════════════════════════════════════════════════════════════════════


class TestMissingRequiredFields:
    """Daemon must not crash when required fields are missing or have
    wrong types.
    """

    @pytest.mark.asyncio
    async def test_no_op_key(self) -> None:
        """Send a JSON object with no 'op' key at all — daemon must not
        crash.
        """
        h = await _start_single_rnsd()
        try:
            resp = await _send_cmd(h, {"not_op": "ping", "foo": "bar"})
            logger.debug("No op key response: %s", resp)
            alive = await _ping(h)
            assert alive, "Daemon crashed after receiving message with no 'op' key"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_wrong_types_string_for_number(self) -> None:
        """Send a command with a string where a number is expected.
        For example, 'peer_count' doesn't need args, but if we send
        one with a string argument, daemon shouldn't crash.
        """
        h = await _start_single_rnsd()
        try:
            # Send a command where 'count' should be a number but is a string
            resp = await _send_cmd(h, {"op": "peer_count", "count": "not_a_number"})
            logger.debug("Wrong types response: %s", resp)
            alive = await _ping(h)
            assert alive, "Daemon crashed after wrong types in command"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_negative_integers_for_unsigned(self) -> None:
        """Send negative values for fields that should be unsigned
        (e.g., port numbers, counts). Daemon must not crash.
        """
        h = await _start_single_rnsd()
        try:
            # Send seed_peer with a negative port-like number
            line = json.dumps({
                "op": "seed_peer",
                "target": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa1",
                "endpoint": "127.0.0.1:-1",
            }) + "\n"
            await _write_raw(h, line.encode())
            await asyncio.sleep(0.3)
            alive = await _ping(h)
            assert alive, "Daemon crashed after negative integer in command"
        finally:
            await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# TestStringBoundaries — extreme hex strings, unicode, null bytes
# ══════════════════════════════════════════════════════════════════════════════


class TestStringBoundaries:
    """Daemon must handle extreme string boundaries gracefully."""

    @pytest.mark.asyncio
    async def test_very_long_hex_string_boundary(self) -> None:
        """Send a hash/identity command with an extremely long hex string.
        Use a boundary large enough to stress the parser but not exhaust
        memory (e.g. 100KB hex).
        """
        h = await _start_single_rnsd()
        try:
            huge_hex = "ab" * (50 * 1024)  # 100KB hex string
            resp = await _send_cmd(h, {
                "op": "has_path",
                "target": huge_hex,
            })
            logger.debug("Long hex response: %s", resp)
            alive = await _ping(h)
            assert alive, "Daemon crashed after very long hex string"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_unicode_in_opcode(self) -> None:
        """Send an opcode name containing unicode characters (emoji,
        accented chars). Daemon must not crash.
        """
        h = await _start_single_rnsd()
        try:
            unicode_ops = [
                "ping☃",       # snowman
                "announçé",     # accented
                "操 ping",      # CJK
                "🏓 ping",      # emoji
            ]
            for op in unicode_ops:
                line = json.dumps({"op": op}) + "\n"
                await _write_raw(h, line.encode())
                await asyncio.sleep(0.1)

            alive = await _ping(h)
            assert alive, "Daemon crashed after unicode opcodes"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_null_bytes_in_payload(self) -> None:
        """Send a JSON command containing null bytes (\\x00) in a string
        field. Daemon must not crash.
        """
        h = await _start_single_rnsd()
        try:
            # JSON with null bytes in a string value
            payload_with_null = '{"op": "ping", "data": "hello\\u0000world"}\n'
            await _write_raw(h, payload_with_null.encode())
            await asyncio.sleep(0.3)
            alive = await _ping(h)
            assert alive, "Daemon crashed after null bytes in payload"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_non_hex_characters_in_hex_fields(self) -> None:
        """Send hex fields containing non-hex characters ('zzzz', 'GGGG',
        special chars). Daemon must not crash.
        """
        h = await _start_single_rnsd()
        try:
            bad_hexes = [
                "zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz",  # all 'z'
                "GGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGG",  # all 'G'
                "!!!! !!!! !!!! !!!! !!!! !!!! !!!! !!!!",  # special chars
                "abcdefghijklmnopqrstuvwxyz012345",  # g-n are invalid hex
            ]
            for bad_hex in bad_hexes:
                line = json.dumps({
                    "op": "has_path",
                    "target": bad_hex,
                }) + "\n"
                await _write_raw(h, line.encode())
                await asyncio.sleep(0.1)

            alive = await _ping(h)
            assert alive, "Daemon crashed after non-hex characters in hex field"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_empty_hex_strings(self) -> None:
        """Send commands with empty hex string fields (e.g., target='').
        Daemon must not crash.
        """
        h = await _start_single_rnsd()
        try:
            cmds = [
                {"op": "has_path", "target": ""},
                {"op": "seed_peer", "target": "", "endpoint": "127.0.0.1:9999"},
                {"op": "send_over_link", "data_hex": ""},
                {"op": "initiate_link", "target": "", "pub_key": ""},
            ]
            for cmd in cmds:
                resp = await _send_cmd(h, cmd)
                logger.debug("Empty hex response: %s", resp)
                await asyncio.sleep(0.1)

            alive = await _ping(h)
            assert alive, "Daemon crashed after empty hex strings"
        finally:
            await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# TestMisconfiguredCommands — syntactically valid but semantically wrong
# ══════════════════════════════════════════════════════════════════════════════


class TestMisconfiguredCommands:
    """Daemon must handle semantically invalid commands gracefully."""

    @pytest.mark.asyncio
    async def test_seed_peer_malformed_endpoint(self) -> None:
        """Send seed_peer with a malformed endpoint (no port, bad format).
        Daemon must not crash.
        """
        h = await _start_single_rnsd()
        try:
            malformed_endpoints = [
                "not-an-endpoint",
                "127.0.0.1:",            # no port
                "127.0.0.1:abc",         # non-numeric port
                ":9999",                 # no host
                "256.256.256.256:9999",  # invalid IP
                "",                      # empty
            ]
            for ep in malformed_endpoints:
                line = json.dumps({
                    "op": "seed_peer",
                    "target": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa1",
                    "endpoint": ep,
                }) + "\n"
                await _write_raw(h, line.encode())
                await asyncio.sleep(0.1)

            alive = await _ping(h)
            assert alive, "Daemon crashed after malformed endpoint in seed_peer"
        finally:
            await h.stop_all()

    @pytest.mark.asyncio
    async def test_initiate_link_non_existent_hex_dest(self) -> None:
        """Initiate a link to a valid-looking but non-existent 32-char
        hex destination. Daemon must not crash (should fail gracefully).
        """
        h = await _start_single_rnsd()
        try:
            # A 32-char hex string that doesn't correspond to any known identity
            fake_dest = "0123456789abcdef0123456789abcdef"
            resp = await _send_cmd(h, {
                "op": "initiate_link",
                "target": fake_dest,
            })
            logger.debug("Init link to non-existent dest: %s", resp)
            alive = await _ping(h)
            assert alive, (
                "Daemon crashed after initiating link to non-existent dest"
            )
        finally:
            await h.stop_all()
