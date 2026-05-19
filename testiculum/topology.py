"""
Topology loader — reads YAML topology descriptions and produces node configs.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Literal


@dataclass
class NodeConfig:
    """Configuration for a single node in the topology.

    The ``impl`` field accepts any registered daemon type name
    (e.g. ``"rsticulumd"``, ``"rnsd"``, ``"goreticulum"``,
    ``"docker-rnsd"``). Third-party types are registered via
    ``testiculum.plugin_registry.register()``.
    """
    name: str
    impl: str  # was: Literal["rsticulumd", "rnsd"]; now any registered type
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
            impl=node_data.get("type", node_data.get("impl", "rsticulumd")),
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


# ── Preset topologies (usable without YAML files) ──────────────────────────

def two_node_udp(port_a: int, port_b: int, api_port_a: int, api_port_b: int) -> Topology:
    return Topology(
        name="two-node-udp",
        network=NetworkConfig(type="udp_pair", ports=[port_a, port_b]),
        nodes=[
            NodeConfig(name="alice", impl="rsticulumd", bind=f"127.0.0.1:{port_a}", api_port=api_port_a),
            NodeConfig(name="bob", impl="rsticulumd", bind=f"127.0.0.1:{port_b}", api_port=api_port_b),
        ],
    )


def two_node_rns_rsticulum(
    rns_port: int, rst_port: int, api_port: int,
    forward: bool = True,
) -> Topology:
    return Topology(
        name="rnsd-to-rsticulumd",
        network=NetworkConfig(type="udp_pair", ports=[rns_port, rst_port]),
        nodes=[
            NodeConfig(
                name="python", impl="rnsd",
                bind=f"127.0.0.1:{rns_port}",
                forward=f"127.0.0.1:{rst_port}" if forward else None,
            ),
            NodeConfig(
                name="rust", impl="rsticulumd",
                bind=f"127.0.0.1:{rst_port}",
                api_port=api_port,
            ),
        ],
    )
