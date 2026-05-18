"""
NodeHarness — orchestrates node lifecycle for a topology.

Uses the plugin registry to create nodes, making testiculum
daemon-agnostic. Any daemon registered via
``testiculum.plugin_registry.register()`` is usable from YAML.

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
from typing import TYPE_CHECKING, Any

from testiculum import plugin_registry

if TYPE_CHECKING:
    from testiculum.nodes.base import BaseNode
    from testiculum.topology import Topology, NodeConfig

logger = logging.getLogger(__name__)


class NodeHarness:
    """Manages the lifetime of all nodes in a topology.

    Args:
        topology: Topology describing nodes and network.
        node_factories: Optional dict of impl_name -> factory callable.
            Overrides the global plugin registry for this harness instance.
            Pass ``{}`` to restrict to only explicitly provided factories.
        extra_factory_kwargs: Extra keyword arguments forwarded to every
            node factory (e.g. rsticulum_dir, docker_image).
    """

    def __init__(
        self,
        topology: Topology,
        node_factories: dict[str, Any] | None = None,
        **extra_factory_kwargs: Any,
    ):
        self.topology = topology
        self._node_factories = node_factories or None
        self._extra_kwargs = extra_factory_kwargs
        self._nodes: dict[str, Any] = {}

    # ── Node factory ─────────────────────────────────────────────────────

    def _create_node(self, cfg: NodeConfig) -> Any:
        """Create a node using the plugin registry (or local overrides)."""
        # Local factories take precedence over global registry
        if self._node_factories and cfg.impl in self._node_factories:
            factory = self._node_factories[cfg.impl]
        else:
            try:
                factory = plugin_registry.registered_types()[cfg.impl]
            except KeyError:
                registered = ", ".join(sorted(plugin_registry.registered_types()))
                raise KeyError(
                    f"Unknown node type: '{cfg.impl}'. "
                    f"Registered: [{registered}]. "
                    f"Use testiculum.plugin_registry.register() to add new types, "
                    f"or pass node_factories to NodeHarness."
                )

        return factory(name=cfg.name, config=cfg, **self._extra_kwargs)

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
                logger.warning(
                    "Error stopping node '%s': %s: %s",
                    name, type(e).__name__, e,
                )
        self._nodes.clear()

    async def seed_all(self) -> None:
        """Seed every node with knowledge of every other node."""
        for name_a, node_a in self._nodes.items():
            for name_b, node_b in self._nodes.items():
                if name_a == name_b:
                    continue
                logger.info("Seeding %s -> %s", name_a, name_b)
                await node_a.seed_peer(node_b)

    def __getitem__(self, name: str) -> Any:
        return self._nodes[name]

    def __contains__(self, name: str) -> bool:
        return name in self._nodes

    def keys(self):
        return self._nodes.keys()

    @property
    def nodes(self) -> dict[str, Any]:
        return dict(self._nodes)
