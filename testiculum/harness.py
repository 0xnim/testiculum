"""
NodeHarness — orchestrates node lifecycle for a topology.

Usage:
    harness = NodeHarness(topo)
    await harness.start_all()
    alice = harness["alice"]
    ...
    await harness.stop_all()  # always runs in pytest fixture teardown
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import TYPE_CHECKING

from testiculum.nodes import RsticulumNode, RnsNode

if TYPE_CHECKING:
    from testiculum.topology import Topology, NodeConfig

logger = logging.getLogger(__name__)


class NodeHarness:
    """Manages the lifetime of all nodes in a topology."""

    def __init__(self, topology: Topology, rsticulum_dir: str | None = None):
        self.topology = topology
        self.rsticulum_dir = rsticulum_dir
        self._nodes: dict[str, RsticulumNode | RnsNode] = {}

    # ── Node factory ─────────────────────────────────────────────────────

    def _create_node(self, cfg: NodeConfig) -> RsticulumNode | RnsNode:
        bind_host, bind_port_str = cfg.bind.rsplit(":", 1)
        bind_port = int(bind_port_str)

        if cfg.impl == "rsticulumd":
            if cfg.api_port is None:
                raise ValueError(f"Node '{cfg.name}': rsticulumd requires api_port")
            return RsticulumNode(
                name=cfg.name,
                udp_port=bind_port,
                api_port=cfg.api_port,
                rsticulum_dir=self.rsticulum_dir or os.path.expanduser("~/new_internet"),
            )
        elif cfg.impl == "rnsd":
            forward_port = None
            if cfg.forward:
                _, fwd_port = cfg.forward.rsplit(":", 1)
                forward_port = int(fwd_port)
            return RnsNode(
                name=cfg.name,
                listen_port=bind_port,
                forward_port=forward_port,
                interface_type=cfg.interface,
            )
        else:
            raise ValueError(f"Unknown node type: {cfg.impl}")

    # ── Lifecycle ────────────────────────────────────────────────────────

    async def start_all(self) -> None:
        """Create and start every node in the topology."""
        for cfg in self.topology.nodes:
            node = self._create_node(cfg)
            logger.info("Starting node '%s' (%s)...", cfg.name, cfg.impl)
            await node.start()
            self._nodes[cfg.name] = node
            logger.info(
                "Node '%s' ready: identity=%s", cfg.name, node.identity_hex,
            )

    async def stop_all(self) -> None:
        """Stop all nodes (reversed order)."""
        for name in reversed(list(self._nodes.keys())):
            try:
                await self._nodes[name].stop()
            except Exception as e:
                logger.warning("Error stopping node '%s': %s: %s", name, type(e).__name__, e)
        self._nodes.clear()

    async def seed_all(self) -> None:
        """Seed every node with knowledge of every other node."""
        for name_a, node_a in self._nodes.items():
            for name_b, node_b in self._nodes.items():
                if name_a == name_b:
                    continue
                logger.info("Seeding %s -> %s", name_a, name_b)
                await node_a.seed_peer(node_b)

    def __getitem__(self, name: str) -> RsticulumNode | RnsNode:
        return self._nodes[name]

    def __contains__(self, name: str) -> bool:
        return name in self._nodes

    def keys(self):
        return self._nodes.keys()

    @property
    def nodes(self) -> dict[str, RsticulumNode | RnsNode]:
        return dict(self._nodes)
