"""Binary daemon configuration for the RTCP test protocol.

Set by conftest.py from --daemon-binary / --daemon-args CLI flags.
Consumed by testiculum.nodes.binary.create_binary_node().
"""

from __future__ import annotations

# Path to the daemon binary (set by pytest --daemon-binary)
PATH: str = ""

# Additional CLI arguments for the binary (set by pytest --daemon-args)
ARGS: list[str] = []
