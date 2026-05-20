"""Node types and plugin registration for testiculum.

Only the Python reference (rnsd) is built-in. All other daemons connect
via --daemon-binary and speak RTCP over stdin/stdout.
"""

from testiculum.nodes.base import BaseNode
from testiculum.nodes.rnsd import RnsNode, create_rnsd_node
from testiculum.nodes.daemon_node import DaemonNode
from testiculum.nodes.binary import BinaryNode

# Register the Python reference implementation
from testiculum import plugin_registry

plugin_registry.register("rnsd", create_rnsd_node)

__all__ = [
    "BaseNode",
    "DaemonNode",
    "BinaryNode",
    "RnsNode",
]
