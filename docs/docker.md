# Docker-Based Multi-Node Testing

For full multi-node integration tests (announce propagation, link
establishment, data exchange), each RNS node must run in its own Docker
container on a shared bridge network. This provides a working broadcast
domain via AutoInterface.

## Docker Images

Two images are pre-configured:

- **testiculum-rnsd**: Python RNS reference node (from Dockerfile.rnsd)
- **testiculum-rsticulumd**: Rust rsticulumd daemon (from Dockerfile.rsticulumd,
  requires rsticulum repo at ~/new_internet)

## Building

```bash
# rnsd image (always available)
docker build -t testiculum-rnsd -f docker/Dockerfile.rnsd .

# rsticulumd image (requires ~/new_internet with rsticulum code)
docker build -t testiculum-rsticulumd \
  --build-context rsticulum=~/new_internet \
  -f docker/Dockerfile.rsticulumd .
```

## How It Works

1. A Docker bridge network is created per test (e.g. `testiculum-net-abc123`)
2. Each node container joins this network
3. AutoInterface discovers peers via broadcast on the bridge
4. JSON commands are sent via container stdin/stdout (docker attach)

## Current Status

The `docker_node.py` module provides the scaffolding for Docker-based
testing, but is not yet integrated into the pytest fixture system. The
module supports:
- Container lifecycle (create, start, stop, remove)
- Config injection via bind-mounted temp directories
- JSON-line command protocol via container attach
- AutoInterface-based announce propagation

## Future Work

- Wire Docker fixtures into conftest.py (parallel to subprocess fixtures)
- Support heterogeneous topologies (mix rnsd and rsticulumd containers)
- Add pytest markers for Docker-only tests
