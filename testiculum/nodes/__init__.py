"""Node types and plugin registration for testiculum."""

from testiculum.nodes.base import BaseNode
from testiculum.nodes.rsticulumd import RsticulumNode, create_rsticulumd_node
from testiculum.nodes.rnsd import RnsNode, create_rnsd_node
from testiculum.nodes.daemon_node import DaemonNode
from testiculum.nodes.docker_rnsd import DockerRnsdNode, create_docker_rnsd_node
from testiculum.nodes.goreticulum import GoReticulumNode, create_goreticulum_node

# Register built-in plugins in the plugin registry
from testiculum import plugin_registry

plugin_registry.register("rnsd", create_rnsd_node)
plugin_registry.register("rsticulumd", create_rsticulumd_node)
plugin_registry.register("docker-rnsd", create_docker_rnsd_node)
plugin_registry.register("goreticulum", create_goreticulum_node)

__all__ = [
    "BaseNode",
    "DaemonNode",
    "RsticulumNode",
    "RnsNode",
    "DockerRnsdNode",
    "GoReticulumNode",
]
