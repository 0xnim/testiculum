"""
Pluggable node factory registry for testiculum.

Any daemon implementation (Rust, Python, Go, etc.) can register its
node factory here and be usable from topology YAML via ``impl: <name>``.

Usage::

    from testiculum.plugin_registry import register_node_type

    def my_node_factory(name: str, **kwargs) -> BaseNode:
        ...  # return a node that implements the standard protocol

    register_node_type("my-daemon", my_node_factory)

Third-party plugins can do this at import time. The harness picks up
registered types automatically.
"""

from __future__ import annotations

from typing import Any, Callable

from testiculum.nodes.base import BaseNode
from testiculum.topology import NodeConfig

# Factory signature: (name: str, config: NodeConfig, **kwargs) -> Any
# The return type is BaseNode-compatible (has start/stop/announce/seed_peer etc.)
# but we keep Any so DockerRnsdNode (which doesn't inherit BaseNode) works.
NodeFactory = Callable[..., Any]

_registry: dict[str, NodeFactory] = {}


def register(impl_name: str, factory: NodeFactory) -> None:
    """Register a node factory under *impl_name* for use in topology YAML.

    The factory receives ``(name, config, **extra_kwargs)`` where *config*
    is the ``NodeConfig`` from the topology.
    """
    _registry[impl_name] = factory


def registered_types() -> dict[str, NodeFactory]:
    """Return a copy of the registered factories."""
    return dict(_registry)


def create_node(
    impl_name: str,
    name: str,
    config: NodeConfig,
    **kwargs: Any,
) -> BaseNode:
    """Create a node from the registry, raising KeyError if unknown."""
    factory = _registry.get(impl_name)
    if factory is None:
        raise KeyError(
            f"Unknown node type: '{impl_name}'. "
            f"Registered: {', '.join(sorted(_registry))}. "
            f"Use register() to add new types."
        )
    return factory(name=name, config=config, **kwargs)


def deregister(impl_name: str) -> None:
    """Remove a registered node type."""
    _registry.pop(impl_name, None)


def clear() -> None:
    """Clear all registered types (for testing)."""
    _registry.clear()
