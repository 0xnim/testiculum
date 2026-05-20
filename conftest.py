"""
Root-level pytest configuration for testiculum.

Primary test target: Python RNS nodes (rnsd) on separate UDP ports with
bidirectional forwarding. This is the standard approach for local multi-node
RNS testing — each node listens on its own port and forwards outbound
packets to the other node's port.

Supports --daemon-binary and --daemon-args for testing any RTCP-speaking
daemon against the Python RNS reference implementation.
"""

from __future__ import annotations

import logging
import os

import pytest

from testiculum.harness import NodeHarness
from testiculum.topology import Topology, NetworkConfig, NodeConfig

logger = logging.getLogger(__name__)

# ── Pytest CLI options ──────────────────────────────────────────────────

# ── Binary daemon config (from --daemon-binary / --daemon-args CLI flags) ──


def pytest_addoption(parser):
    """Add --daemon-binary and --daemon-args for testing arbitrary daemons."""
    parser.addoption(
        "--daemon-binary",
        action="store",
        default=None,
        help="Path to a daemon binary that implements RTCP (stdin/stdout JSON-line protocol). "
             "When set, tests in test_interop_rnsd_vs_binary.py run against it.",
    )
    parser.addoption(
        "--daemon-args",
        action="store",
        default="",
        help="Space-separated extra CLI arguments for the daemon binary. "
             "The config directory is passed as the final argument automatically.",
    )


def pytest_configure(config):
    """Register the binary node factory if --daemon-binary is set."""
    binary_path = config.getoption("--daemon-binary")
    if binary_path:
        binary_path = os.path.expanduser(binary_path)
        assert os.path.exists(binary_path), (
            f"--daemon-binary path does not exist: {binary_path}"
        )

        args_str = config.getoption("--daemon-args", "")
        binary_args = args_str.split() if args_str.strip() else []

        from testiculum import plugin_registry
        from testiculum import _binary_config
        from testiculum.nodes.binary import create_binary_node

        # Store binary config for the factory to find
        _binary_config.PATH = binary_path
        _binary_config.ARGS = binary_args
        plugin_registry.register("binary", create_binary_node)

        logger.info(
            "Registered 'binary' daemon: %s %s",
            _binary_config.PATH, " ".join(_binary_config.ARGS),
        )


# ── Port allocator ─────────────────────────────────────────────────────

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


# ── Topology fixtures — rnsd on separate UDP with forwarding ───────────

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


# ── Topology fixtures — rnsd vs binary daemon under test ───────────────

@pytest.fixture
def rnsd_vs_binary(request) -> Topology:
    """Topology: rnsd TCP server + binary TCP client (reliable links).

    Requires --daemon-binary to be set. Uses TCP to avoid UDP loopback
    issues that break link establishment.
    """
    binary_path = request.config.getoption("--daemon-binary")
    if not binary_path:
        pytest.skip("--daemon-binary not set (required for rnsd_vs_binary fixture)")

    server_port, _ = fresh_pair()
    return Topology(
        name="rnsd-vs-binary-tcp",
        network=NetworkConfig(type="tcp_pair", ports=[server_port]),
        nodes=[
            NodeConfig(
                name="alpha", impl="rnsd",
                interface="tcp_server", bind=f"127.0.0.1:{server_port}",
            ),
            NodeConfig(
                name="beta", impl="binary",
                interface="tcp_client", bind="127.0.0.1:0",
                forward=f"127.0.0.1:{server_port}",
            ),
        ],
    )


@pytest.fixture
def rnsd_vs_binary_tcp(request) -> Topology:
    """Topology: rnsd TCP server + binary TCP client (reliable links).

    Requires --daemon-binary to be set. Uses TCP instead of UDP to avoid
    loopback issues that break link establishment.
    """
    binary_path = request.config.getoption("--daemon-binary")
    if not binary_path:
        pytest.skip("--daemon-binary not set (required for rnsd_vs_binary_tcp fixture)")

    server_port, _ = fresh_pair()
    return Topology(
        name="rnsd-vs-binary-tcp",
        network=NetworkConfig(type="tcp_pair", ports=[server_port]),
        nodes=[
            NodeConfig(
                name="alpha", impl="rnsd",
                interface="tcp_server", bind=f"127.0.0.1:{server_port}",
            ),
            NodeConfig(
                name="beta", impl="binary",
                interface="tcp_client", bind="127.0.0.1:0",
                forward=f"127.0.0.1:{server_port}",
            ),
        ],
    )


# ── Topology fixtures — TCP (reliable for local multi-node) ────────────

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
def three_rnsd_tcp() -> Topology:
    """Three rnsd nodes in a TCP line: alpha ↔ beta ↔ gamma.

    alpha = TCPServer (listens on port A)
    beta  = TCPClient (to alpha) + TCPServer (on port B, for gamma)
    gamma = TCPClient (to beta)
    """
    pa, pb, _ = fresh_triple()
    return Topology(
        name="three-rnsd-tcp-line",
        network=NetworkConfig(type="tcp_pair", ports=[pa, pb]),
        nodes=[
            NodeConfig(
                name="alpha", impl="rnsd",
                interface="tcp_server", bind=f"127.0.0.1:{pa}",
            ),
            NodeConfig(
                name="beta", impl="rnsd",
                interface="tcp_client+tcp_server",
                bind=f"127.0.0.1:{pb}",
                forward=f"127.0.0.1:{pa}",
            ),
            NodeConfig(
                name="gamma", impl="rnsd",
                interface="tcp_client", bind="127.0.0.1:0",
                forward=f"127.0.0.1:{pb}",
            ),
        ],
    )


# ── Harness fixtures ───────────────────────────────────────────────────

@pytest.fixture
async def harness_two_tcp(two_rnsd_tcp: Topology) -> NodeHarness:
    """Two rnsd nodes over TCP, auto-cleaned."""
    h = NodeHarness(two_rnsd_tcp)
    try:
        await h.start_all()
        yield h
    finally:
        await h.stop_all()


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
