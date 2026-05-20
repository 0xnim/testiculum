"""
Topology loading and execution tests.

Tests exercise:
  - YAML topology loading from topology files
  - YAML topology execution via NodeHarness (with rnsd reference)
  - Port conflict avoidance

All daemons under test connect via --daemon-binary (RTCP over stdin/stdout).
The only built-in node type is rnsd (Python reference).
"""

from __future__ import annotations

import logging
import os

import pytest

from testiculum.harness import NodeHarness
from testiculum.topology import (
    Topology,
    load_topology,
)

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════════════════════
# YAML topology loading and execution
# ══════════════════════════════════════════════════════════════════════════════


class TestYamlTopologies:
    """Test YAML topology descriptions load and execute correctly.

    Verifies that YAML topology files in topologies/ are:
    1. Loadable by load_topology()
    2. Produce correct NodeConfig objects
    3. Can be started (at least identity extracted) via NodeHarness

    YAML files embed specific impl values — these tests validate that
    the parser correctly reads whatever impl type is in the file.
    """

    TOPOLOGIES_DIR = os.path.expanduser("~/testiculum/topologies")

    def _resolve_yaml(self, name: str) -> str:
        path = os.path.join(self.TOPOLOGIES_DIR, name)
        assert os.path.exists(path), f"YAML not found: {path}"
        return path

    def test_go_udp_pair_yaml_loads(self):
        """go-udp-pair.yaml loads and produces correct node configs."""
        topo = load_topology(self._resolve_yaml("go-udp-pair.yaml"))
        assert topo.name == "go-udp-pair"
        assert len(topo.nodes) == 2
        assert topo.nodes[0].impl is not None
        assert topo.nodes[1].impl is not None
        assert topo.nodes[0].name == "alice"
        assert topo.nodes[1].name == "bob"
        assert "50000" in topo.nodes[0].bind
        assert "50001" in topo.nodes[1].bind

    def test_three_node_line_yaml_loads(self):
        """three_node_line.yaml loads and produces 3-node line topology."""
        topo = load_topology(self._resolve_yaml("three_node_line.yaml"))
        assert topo.name == "three-node-line"
        assert len(topo.nodes) == 3
        names = [n.name for n in topo.nodes]
        assert names == ["alpha", "beta", "gamma"]

    def test_two_node_tcp_yaml_loads(self):
        """two_node_tcp.yaml loads."""
        topo = load_topology(self._resolve_yaml("two_node_tcp.yaml"))
        assert len(topo.nodes) == 2

    def test_two_node_udp_yaml_loads(self):
        """two_node_udp.yaml loads."""
        topo = load_topology(self._resolve_yaml("two_node_udp.yaml"))
        assert len(topo.nodes) == 2

    @pytest.mark.asyncio
    async def test_three_node_line_yaml_execution(self):
        """three_node_line.yaml: start all 3 rnsd nodes, verify identities.

        Tests that the YAML pipeline works end-to-end: load -> parse ->
        create nodes -> start -> extract identity.
        """
        topo = load_topology(self._resolve_yaml("three_node_line.yaml"))
        h = NodeHarness(topo)
        try:
            await h.start_all()
            for name in ("alpha", "beta", "gamma"):
                node = h[name]
                assert len(node.identity_hex) == 32, \
                    f"{name} identity wrong length: {node.identity_hex}"
                logger.info(f"  {name}: {node.identity_hex}")
            ids = set(h[n].identity_hex for n in ("alpha", "beta", "gamma"))
            assert len(ids) == 3, "Nodes must have unique identities"
        finally:
            await h.stop_all()


# ══════════════════════════════════════════════════════════════════════════════
# Port range documentation (avoid conflicts between test files)
# ══════════════════════════════════════════════════════════════════════════════
# conftest.py: 24000+ (dynamic allocator)
# test_cross_daemon.py: conftest fixtures (dynamic)
# This file: YAML tests use ports from files
