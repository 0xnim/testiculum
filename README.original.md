# testiculum — Black-Box Integration Testing Framework for Reticulum

**Black-box integration tests** for the Reticulum network stack. Spawns real
daemon processes (Python RNS reference implementation), connects them over
real UDP/TCP, and verifies full-stack behaviour.

Like [Complement](https://github.com/matrix-org/complement) for Matrix, but
for Reticulum networks.

## Quick Start

```bash
cd ~/testiculum
uv run pytest
```

Requires Python 3.11+ and the `rns` package (installed automatically by `uv`).

## Status

### What Works (local subprocess tests)

| Category | Tests | Notes |
|----------|-------|-------|
| Node lifecycle | 2 tests | Start, identity, announce (test_rnsd_lifecycle.py) |
| Seeded path discovery | 3 tests | seed_peer + has_path verification (test_rnsd_lifecycle.py) |
| TCP topology | 4 tests | Connectivity + paths + announce over TCP |
| Seed edge cases | 3 tests | Idempotency, self-seed, response shape (test_new_integration.py) |
| Non-seeded behavior | 4 tests | Empty paths, recv_poll, peer/link counts (test_new_integration.py) |
| Announce edge cases | 3 tests | Multi-app announce, dest_hash consistency (test_new_integration.py) |
| Three-node topology | 4 tests | Uniqueness, non-transitivity, full mesh (test_new_integration.py) |
| Harness API | 3 tests | Contains, keys, nodes property, endpoints (test_new_integration.py) |
| DaemonApiClient unit | 8 tests | Connect retry/backoff, cmd paths, close idempotency (test_unit.py) |
| Topology parsing unit | 5 tests | Defaults, all fields, empty, unnamed, multi-node (test_unit.py) |
| BaseNode unit | 4 tests | Wait_for, identity_hash, restart (test_unit.py) |
| RnsNode/RsticulumNode stubs | 4 tests | Link count, endpoint, dest_hash, announce stub (test_unit.py) |

### Known Limitations

**Cross-process UDP announce propagation** between separate RNS instances on
localhost is unreliable. This is an architectural limitation: two independent
`RNS.Reticulum()` instances with separate UDP interfaces and `forward_`
settings don't reliably exchange announces on localhost.

**Workaround:** `seed_peer` injects paths directly into each node's
`Transport.path_table`, enabling `has_path()` verification without wire-level
announce propagation. See `testiculum.tests.test_core.test_rnsd_lifecycle.TestSeededDiscovery`.

**For full multi-node tests** (announce propagation, link establishment, data
exchange), use the Docker approach: each node in its own container with
AutoInterface on a shared bridge network. See `docs/docker.md`.

## Project Structure

```
testiculum/
├── pyproject.toml            # Project config (pytest, deps)
├── conftest.py               # Root pytest config + fixtures
├── testiculum/
│   ├── harness.py            # NodeHarness — orchestrates node lifecycle
│   ├── topology.py           # Topology loader + dataclasses
│   ├── api_client.py         # Async JSON-line TCP client (rsticulumd)
│   ├── docker_node.py        # Docker container management
│   ├── nodes/
│   │   ├── base.py           # Abstract BaseNode
│   │   ├── rnsd.py           # Python RNS node (subprocess)
│   │   ├── rsticulumd.py     # rsticulumd node (subprocess + API)
│   │   └── docker_rnsd.py    # RNS node in Docker container
├── tests/
│   └── test_core/
│       ├── test_rnsd_lifecycle.py   # Original lifecycle tests
│       ├── test_new_integration.py  # Seed edge cases, TCP, three-node, harness API
│       ├── test_unit.py             # Mock-based unit tests (api_client, topology, base node)
│       └── test_example_new_test.py # Template for writing new tests
├── scripts/
│   └── node_runner.py        # RNS subprocess JSON protocol handler
├── docker/
│   ├── Dockerfile.rnsd       # Python RNS Docker image
│   └── Dockerfile.rsticulumd # Rust rsticulumd Docker image
├── topologies/               # YAML topology examples
└── docs/                     # Usage, topology reference, Docker guide
```

## Fixtures

| Fixture | Description |
|---------|-------------|
| `two_rnsd` | Two-node UDP topology (ports with forwarding) |
| `three_rnsd` | Three-node line topology |
| `two_rnsd_tcp` | Two-node TCP (server + client) |
| `harness_two` | Auto-cleaned two-node harness |
| `harness_two_seeded` | Two-node harness with peer tables pre-seeded |
| `harness_two_tcp` | Auto-cleaned two-node TCP harness |
| `harness_three` | Auto-cleaned three-node harness |
| `harness_three_seeded` | Three-node harness with peer tables pre-seeded |

## Writing Tests

See `tests/test_core/test_example_new_test.py` for a working template that demonstrates:
- Using seeded harness fixtures (`harness_two_seeded`, `harness_three_seeded`)
- Verifying paths via `has_path`
- Using topology fixtures directly (`two_rnsd`)
- Announce roundtrip verification

```python
import pytest


class TestMyFeature:
    @pytest.mark.asyncio
    async def test_seeded_path(self, harness_two_seeded):
        alpha = harness_two_seeded["alpha"]
        beta = harness_two_seeded["beta"]
        assert await beta.has_path(alpha.identity_hex)
```

See `docs/topologies.md` for the YAML topology format and more examples.
