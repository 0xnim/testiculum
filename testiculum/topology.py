"""
Topology loader — reads YAML topology descriptions and produces node configs.

Any daemon can be used via ``impl`` — the value is looked up in the
plugin registry. Built-in: ``rnsd``. All others connect via
``--daemon-binary`` (RTCP over stdin/stdout).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Literal


@dataclass
class NodeConfig:
    """Configuration for a single node in the topology.

    The ``impl`` field accepts any registered daemon type name.
    Built-in: ``\"rnsd\"``. Additional types registered via
    ``testiculum.plugin_registry.register()`` or ``--daemon-binary``.
    """
    name: str
    impl: str
    interface: str = "udp"
    bind: str = "127.0.0.1:0"
    api_port: int | None = None
    forward: str | None = None  # For rnsd: forward outbound UDP to this endpoint
    config_path: str | None = None  # Override config dir for the daemon


@dataclass
class NetworkConfig:
    type: Literal["udp_pair", "shared_udp", "tcp_pair"] = "udp_pair"
    ports: list[int] = field(default_factory=list)


@dataclass
class Topology:
    name: str = "unknown"
    network: NetworkConfig = field(default_factory=NetworkConfig)
    nodes: list[NodeConfig] = field(default_factory=list)


def parse_topology(data: dict) -> Topology:
    """Parse a topology dict (from YAML or inline) into a Topology object."""
    topo = Topology(name=data.get("name", "unnamed"))

    net = data.get("network", {})
    topo.network = NetworkConfig(
        type=net.get("type", "udp_pair"),
        ports=net.get("ports", []),
    )

    for node_data in data.get("nodes", []):
        topo.nodes.append(NodeConfig(
            name=node_data["name"],
            impl=node_data.get("type", node_data.get("impl", "rnsd")),
            interface=node_data.get("interface", "udp"),
            bind=node_data.get("bind", "127.0.0.1:0"),
            api_port=node_data.get("api_port"),
            forward=node_data.get("forward"),
            config_path=node_data.get("config_path"),
        ))

    return topo


def load_topology(path: str) -> Topology:
    """Load a YAML topology file."""
    import yaml
    with open(path) as f:
        data = yaml.safe_load(f)
    return parse_topology(data)
