# Adding a New Reticulum Daemon to the Test Harness

This guide explains how to integrate any Reticulum daemon implementation
(Go, C, Haskell, Zig, …) into testiculum's language-agnostic test harness.

## Architecture Overview

```
testiculum/testiculum/
├── topology.py          # NodeConfig + Topology (language-agnostic)
├── harness.py           # NodeHarness orchestrator
├── plugin_registry.py   # Plugin registration system
├── protocol.py          # JSON-line protocol opcodes
├── transport.py         # stdin/stdout, TCP, Unix transport
└── nodes/
    ├── base.py          # BaseNode abstract class
    ├── daemon_node.py   # Generic JSON-line DaemonNode
    ├── rnsd.py          # Python RNS node
    ├── rsticulumd.py    # Rust rsticulumd node
    ├── docker_rnsd.py   # Docker-based Python RNS node
    └── goreticulum.py   # Docker-based go-reticulum node
```

## Two Integration Paths

### Path A: Daemon implements JSON-line protocol (Recommended)

If your daemon implements the standard JSON-line control protocol
(see `RETICULUM_DAEMON_SPEC.md` §3.2), integration is a single Python file:

```python
# testiculum/nodes/my_daemon.py

import asyncio
import subprocess
import tempfile
from pathlib import Path

from testiculum.nodes.daemon_node import DaemonNode
from testiculum.transport import stdinout_transport


def create_my_daemon(name: str, config, **kwargs) -> DaemonNode:
    \"\"\"Factory for my-daemon nodes.\"\"\"

    # 1. Write config files for the daemon
    config_dir = tempfile.mkdtemp(prefix=f"my-{name}-")
    config_path = Path(config_dir) / "config.toml"
    config_path.write_text(f\"\"\"
[reticulum]
  enable_transport = Yes

[interfaces]
  [[UDP Interface]]
    type = UDPInterface
    enabled = yes
    listen_ip = 127.0.0.1
    listen_port = 50000

[logging]
  loglevel = 4
\"\"\")

    # 2. Spawn the daemon subprocess
    process = await asyncio.create_subprocess_exec(
        "my-daemon", "-config", config_dir,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    # 3. Create transport over stdin/stdout
    transport = stdinout_transport(process, name=name)

    # 4. Return DaemonNode — handles all standard opcodes
    return DaemonNode(name, transport=transport)
```

Then register it:

```python
# In testiculum/nodes/__init__.py:
from testiculum.nodes.my_daemon import create_my_daemon
plugin_registry.register("my-daemon", create_my_daemon)
```

### Path B: Daemon has no control protocol (Limited support)

If your daemon cannot implement the JSON-line protocol (like go-reticulum),
create a Docker-based node that:

1. Runs the daemon in a container
2. Extracts identity from startup logs
3. Provides start/stop lifecycle only
4. Tests use UDP forwarding from JSON-line-capable peers

See `testiculum/nodes/goreticulum.py` for a complete example.

## Creating a Docker Image

Each daemon should have a Docker image for integration testing:

```dockerfile
# docker/Dockerfile.my-daemon

FROM alpine:3.19
RUN apk add --no-cache ca-certificates
COPY my-daemon-binary /usr/local/bin/my-daemon
VOLUME /config
EXPOSE 7802/udp
ENTRYPOINT ["my-daemon"]
```

Build and tag:

```bash
docker build -t testiculum-my-daemon:latest \
  -f docker/Dockerfile.my-daemon \
  --build-context my-daemon=/path/to/source \
  .
```

## Writing Tests

Add cross-daemon tests using parametrized classes:

```python
# tests/test_cross_daemon.py

from testiculum.harness import NodeHarness

class TestCoreMyDaemon:
    \"\"\"Tier 1 spec compliance for my-daemon.\"\"\"

    @pytest.mark.asyncio
    async def test_identity(self, topo_my_daemon_pair):
        h = NodeHarness(topo_my_daemon_pair)
        try:
            await h.start_all()
            a, b = h["alpha"], h["beta"]
            assert len(a.identity_hex) == 32
            assert a.identity_hex != b.identity_hex
        finally:
            await h.stop_all()
```

Create the topology fixture:

```python
@pytest.fixture
def topo_my_daemon_pair() -> Topology:
    from testiculum.topology import Topology, NetworkConfig, NodeConfig
    return Topology(
        name="my-daemon-pair",
        network=NetworkConfig(type="udp_pair", ports=[26000, 26001]),
        nodes=[
            NodeConfig(name="alpha", impl="my-daemon"),
            NodeConfig(name="beta", impl="my-daemon"),
        ],
    )
```

## Checklist

| Step | Done? |
|------|-------|
| □ Daemon implements JSON-line protocol (or has Dockered alternative) | |
| □ Node class written in `testiculum/nodes/<name>.py` | |
| □ Plugin registered in `testiculum/nodes/__init__.py` | |
| □ Docker image built and tagged (if Docker-based) | |
| □ Sample YAML topology in `topologies/` | |
| □ Cross-daemon test fixtures and test class written | |
| □ Tests pass: `pytest tests/test_cross_daemon.py -k "<name>" -v` | |
