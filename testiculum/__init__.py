"""
testiculum — Black-box integration testing for Reticulum networks.

Spawns real Reticulum daemon processes (reference: Python RNS),
connects them over real UDP/TCP, and verifies full-stack behaviour
through the RTCP JSON-line protocol (see RTCP-SPEC.md).

Any daemon implementation (Rust, Python, Go, Haskell, C, ...) that
implements the standard JSON-line protocol (see testiculum.protocol)
can be tested without modifying testiculum's source code. Register it::

    from testiculum.plugin_registry import register
    register("my-daemon", my_factory)
"""

__version__ = "0.1.0"

# Eager-import nodes so plugin registry is populated before anyone
# creates a NodeHarness. This is a no-op if the caller imports from
# testiculum.nodes directly, but guarantees registration when someone
# only imports NodeHarness or plugin_registry.
from testiculum import nodes  # noqa: F401, E402
