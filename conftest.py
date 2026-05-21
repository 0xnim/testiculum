"""
Root-level pytest configuration for testiculum.

Daemon-agnostic test framework. All fixtures accept any registered daemon
type via --daemon-type (default: rnsd — the Python reference). Other
daemons connect via --daemon-binary speaking RTCP over stdin/stdout.

Usage:
    pytest tests/test_cross_daemon.py -v                              # reference pair (rnsd)
    pytest tests/test_cross_daemon.py --daemon-binary=./my-daemon -v          # cross-impl
"""

from __future__ import annotations

import logging
import os

import pytest

from testiculum.harness import NodeHarness
from testiculum.topology import Topology, NetworkConfig, NodeConfig

logger = logging.getLogger(__name__)


# ── Pytest CLI options ──────────────────────────────────────────────────


def pytest_addoption(parser):
    """Add daemon-agnostic CLI options."""
    parser.addoption(
        "--daemon-type",
        action="store",
        default="rnsd",
        help="Reference daemon implementation (default: rnsd). "
             "Built-in: rnsd. All others via --daemon-binary.",
    )
    parser.addoption(
        "--daemon-binary",
        action="store",
        default=None,
        help="Path to a daemon binary that implements RTCP (stdin/stdout JSON-line protocol). "
             "When set, cross-impl tests run reference (--daemon-type) vs this binary.",
    )
    parser.addoption(
        "--daemon-args",
        action="store",
        default="",
        help="Space-separated extra CLI arguments for --daemon-binary.",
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

        _binary_config.PATH = binary_path
        _binary_config.ARGS = binary_args
        plugin_registry.register("binary", create_binary_node)

        logger.info(
            "Registered 'binary' daemon: %s %s",
            _binary_config.PATH, " ".join(_binary_config.ARGS),
        )


# ── Port allocator ─────────────────────────────────────────────────────

_next_base = 24000
_single_base = 25000  # separate range for single-node primitive tests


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


def fresh_single() -> int:
    """Return a single port for standalone-node tests."""
    global _single_base
    port = _single_base
    _single_base += 10
    return port


# ── Topology fixtures — generic daemon pairs ──────────────────────────


def _get_daemon_type(config) -> str:
    """Return the daemon type for topology fixtures.

    If --daemon-binary is set, use "binary" (the dynamically registered
    plugin type). Otherwise use --daemon-type (default: "rnsd").
    """
    if config.getoption("--daemon-binary"):
        return "binary"
    return config.getoption("--daemon-type", "rnsd")


@pytest.fixture
def daemon_type(request) -> str:
    """The daemon type under test (from --daemon-type CLI flag)."""
    return _get_daemon_type(request.config)


@pytest.fixture
def two_node_udp(request) -> Topology:
    """Two nodes of --daemon-type, UDP forwarding between them."""
    impl = _get_daemon_type(request.config)
    pa, pb = fresh_pair()
    return Topology(
        name=f"two-{impl}-udp",
        network=NetworkConfig(type="udp_pair", ports=[pa, pb]),
        nodes=[
            NodeConfig(name="alpha", impl=impl, bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}"),
            NodeConfig(name="beta", impl=impl, bind=f"127.0.0.1:{pb}", forward=f"127.0.0.1:{pa}"),
        ],
    )


@pytest.fixture
def three_node_line(request) -> Topology:
    """Three nodes of --daemon-type in a line: alpha ↔ beta ↔ gamma."""
    impl = _get_daemon_type(request.config)
    pa, pb, pc = fresh_triple()
    return Topology(
        name=f"three-{impl}-line",
        network=NetworkConfig(type="line", ports=[pa, pb, pc]),
        nodes=[
            NodeConfig(name="alpha", impl=impl, bind=f"127.0.0.1:{pa}", forward=f"127.0.0.1:{pb}"),
            NodeConfig(name="beta", impl=impl, bind=f"127.0.0.1:{pb}", forward=f"127.0.0.1:{pa}"),
            NodeConfig(name="gamma", impl=impl, bind=f"127.0.0.1:{pc}", forward=f"127.0.0.1:{pb}"),
        ],
    )


@pytest.fixture
def two_node_tcp(request) -> Topology:
    """Two nodes of --daemon-type connected via TCP: server + client."""
    impl = _get_daemon_type(request.config)
    server_port, _ = fresh_pair()
    return Topology(
        name=f"two-{impl}-tcp",
        network=NetworkConfig(type="tcp_pair", ports=[server_port]),
        nodes=[
            NodeConfig(
                name="alpha", impl=impl,
                interface="tcp_server", bind=f"127.0.0.1:{server_port}",
            ),
            NodeConfig(
                name="beta", impl=impl,
                interface="tcp_client", bind="127.0.0.1:0",
                forward=f"127.0.0.1:{server_port}",
            ),
        ],
    )


@pytest.fixture
def three_node_tcp(request) -> Topology:
    """Three nodes of --daemon-type in a TCP line: alpha ↔ beta ↔ gamma.

    alpha = TCPServer (listens on port A)
    beta  = TCPClient (to alpha) + TCPServer (on port B, for gamma)
    gamma = TCPClient (to beta)
    """
    impl = _get_daemon_type(request.config)
    pa, pb, _ = fresh_triple()
    return Topology(
        name=f"three-{impl}-tcp-line",
        network=NetworkConfig(type="tcp_pair", ports=[pa, pb]),
        nodes=[
            NodeConfig(
                name="alpha", impl=impl,
                interface="tcp_server", bind=f"127.0.0.1:{pa}",
            ),
            NodeConfig(
                name="beta", impl=impl,
                interface="tcp_client+tcp_server",
                bind=f"127.0.0.1:{pb}",
                forward=f"127.0.0.1:{pa}",
            ),
            NodeConfig(
                name="gamma", impl=impl,
                interface="tcp_client", bind="127.0.0.1:0",
                forward=f"127.0.0.1:{pb}",
            ),
        ],
    )


# ── Cross-impl fixture: reference vs daemon-under-test (--daemon-binary) ──


@pytest.fixture
def reference_vs_under_test(request) -> Topology:
    """Topology: reference (--daemon-type) TCP server + binary TCP client.

    Requires --daemon-binary to be set. Tests cross-implementation interop.
    """
    binary_path = request.config.getoption("--daemon-binary")
    if not binary_path:
        pytest.skip("--daemon-binary not set (required for cross-impl tests)")

    ref_type = _get_daemon_type(request.config)
    server_port, _ = fresh_pair()
    return Topology(
        name=f"{ref_type}-vs-binary-tcp",
        network=NetworkConfig(type="tcp_pair", ports=[server_port]),
        nodes=[
            NodeConfig(
                name="alpha", impl=ref_type,
                interface="tcp_server", bind=f"127.0.0.1:{server_port}",
            ),
            NodeConfig(
                name="beta", impl="binary",
                interface="tcp_client", bind="127.0.0.1:0",
                forward=f"127.0.0.1:{server_port}",
            ),
        ],
    )


# ── Harness fixtures ───────────────────────────────────────────────────


@pytest.fixture
async def harness_udp_pair(two_node_udp: Topology) -> NodeHarness:
    """Two nodes (--daemon-type) over UDP, auto-cleaned."""
    h = NodeHarness(two_node_udp)
    try:
        await h.start_all()
        yield h
    finally:
        await h.stop_all()


@pytest.fixture
async def harness_udp_pair_seeded(two_node_udp: Topology) -> NodeHarness:
    """Two nodes (--daemon-type) with pre-seeded peer tables, auto-cleaned."""
    h = NodeHarness(two_node_udp)
    try:
        await h.start_all()
        await h.seed_all()
        yield h
    finally:
        await h.stop_all()


@pytest.fixture
async def harness_tcp_pair(two_node_tcp: Topology) -> NodeHarness:
    """Two nodes (--daemon-type) over TCP, auto-cleaned."""
    h = NodeHarness(two_node_tcp)
    try:
        await h.start_all()
        yield h
    finally:
        await h.stop_all()


@pytest.fixture
async def harness_three_line(three_node_line: Topology) -> NodeHarness:
    """Three nodes (--daemon-type) in a line, auto-cleaned."""
    h = NodeHarness(three_node_line)
    try:
        await h.start_all()
        yield h
    finally:
        await h.stop_all()


@pytest.fixture
async def harness_three_line_seeded(three_node_line: Topology) -> NodeHarness:
    """Three nodes (--daemon-type) with pre-seeded peer tables, auto-cleaned."""
    h = NodeHarness(three_node_line)
    try:
        await h.start_all()
        await h.seed_all()
        yield h
    finally:
        await h.stop_all()


@pytest.fixture
async def rnsd_node(request):
    """Single reference node for primitive protocol/framing tests.

    Uses --daemon-type (default: rnsd) or --daemon-binary if set.
    No network topology — just a standalone daemon for testing
    packet/framing/crypto primitives.

    Yields the underlying DaemonNode which exposes all protocol methods.
    """
    from testiculum import plugin_registry
    from testiculum.topology import NodeConfig, NetworkConfig

    binary_path = request.config.getoption("--daemon-binary")
    if binary_path:
        impl = "binary"
    else:
        impl = _get_daemon_type(request.config)

    port = fresh_single()
    cfg = NodeConfig(
        name="ref", impl=impl,
        bind=f"127.0.0.1:{port}",
        interface="udp",
    )
    node = plugin_registry.create_node(impl, "ref", cfg)
    await node.start()
    # Grab the underlying DaemonNode so tests can access all protocol methods
    daemon = getattr(node, "_daemon", node)
    try:
        yield daemon
    finally:
        await node.stop()
