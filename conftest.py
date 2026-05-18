"""
Root-level pytest configuration for testiculum.

Primary test target: Python RNS nodes (rnsd) on separate UDP ports with
bidirectional forwarding. This is the standard approach for local multi-node
RNS testing — each node listens on its own port and forwards outbound
packets to the other node's port.
"""

import logging

import pytest

from testiculum.harness import NodeHarness
from testiculum.topology import Topology, NetworkConfig, NodeConfig

logger = logging.getLogger(__name__)

# ── Port allocator ───────────────────────────────────────────────────────

_next_base = 24000


def fresh_pair() -> tuple[int, int]:
    """Return (port_a, port_b) for a two-node topology."""
    global _next_base
    a = _next_base
    b = _next_base + 1
    _next_base += 10
    return a, b


def fresh_triple() -> tuple[int, int, int]:
    """Return (port_a, port_b, port_c) for a three-node line topology."""
    global _next_base
    a = _next_base
    b = _next_base + 1
    c = _next_base + 2
    _next_base += 10
    return a, b, c


# ── Topology fixtures — rnsd on separate UDP with forwarding ────────────

@pytest.fixture
def two_rnsd() -> Topology:
    """Two rnsd nodes, different ports, each forwarding to the other."""
    pa, pb = fresh_pair()
    return Topology(
        name="two-rnsd-forward",
        network=NetworkConfig(type="udp_pair", ports=[pa, pb]),
        nodes=[
            NodeConfig(name="alpha", impl="rnsd", bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}"),
            NodeConfig(name="beta", impl="rnsd", bind=f"127.0.0.1:{pb}", forward=f"127.0.0.1:{pa}"),
        ],
    )


@pytest.fixture
def three_rnsd() -> Topology:
    """Three rnsd nodes in a line: alpha ↔ beta ↔ gamma."""
    pa, pb, pc = fresh_triple()
    return Topology(
        name="three-rnsd-line",
        network=NetworkConfig(type="line", ports=[pa, pb, pc]),
        nodes=[
            NodeConfig(name="alpha", impl="rnsd", bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}"),
            NodeConfig(name="beta", impl="rnsd", bind=f"127.0.0.1:{pb}", forward=f"127.0.0.1:{pa}"),
            NodeConfig(name="gamma", impl="rnsd", bind=f"127.0.0.1:{pc}", forward=f"127.0.0.1:{pb}"),
        ],
    )


# ── Topology fixtures — TCP (reliable for local multi-node) ─────────────

@pytest.fixture
def two_rnsd_tcp() -> Topology:
    """Two rnsd nodes connected via TCP: TCPServer + TCPClient."""
    server_port, _ = fresh_pair()
    return Topology(
        name="two-rnsd-tcp",
        network=NetworkConfig(type="tcp_pair", ports=[server_port]),
        nodes=[
            NodeConfig(
                name="alpha", impl="rnsd",
                interface="tcp_server", bind=f"127.0.0.1:{server_port}",
            ),
            NodeConfig(
                name="beta", impl="rnsd",
                interface="tcp_client", bind="127.0.0.1:0",
                forward=f"127.0.0.1:{server_port}",
            ),
        ],
    )


@pytest.fixture
async def harness_two_tcp(two_rnsd_tcp: Topology) -> NodeHarness:
    """Two rnsd nodes over TCP, auto-cleaned."""
    h = NodeHarness(two_rnsd_tcp)
    try:
        await h.start_all()
        yield h
    finally:
        await h.stop_all()


# ── Harness fixtures ─────────────────────────────────────────────────────

@pytest.fixture
async def harness_two(two_rnsd: Topology) -> NodeHarness:
    """Two rnsd nodes, separate UDP with forwarding, auto-cleaned."""
    h = NodeHarness(two_rnsd)
    try:
        await h.start_all()
        yield h
    finally:
        await h.stop_all()


@pytest.fixture
async def harness_two_seeded(two_rnsd: Topology) -> NodeHarness:
    """Two rnsd nodes with pre-seeded peer tables, auto-cleaned."""
    h = NodeHarness(two_rnsd)
    try:
        await h.start_all()
        await h.seed_all()
        yield h
    finally:
        await h.stop_all()


@pytest.fixture
async def harness_three(three_rnsd: Topology) -> NodeHarness:
    """Three rnsd nodes in a line, auto-cleaned."""
    h = NodeHarness(three_rnsd)
    try:
        await h.start_all()
        yield h
    finally:
        await h.stop_all()


@pytest.fixture
async def harness_three_seeded(three_rnsd: Topology) -> NodeHarness:
    """Three rnsd nodes with pre-seeded peer tables, auto-cleaned."""
    h = NodeHarness(three_rnsd)
    try:
        await h.start_all()
        await h.seed_all()
        yield h
    finally:
        await h.stop_all()
