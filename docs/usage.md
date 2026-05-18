# Usage

testiculum is a black-box integration test framework for Reticulum networks.
It spawns real daemon processes (or Python RNS reference implementation),
connects them over real UDP/TCP, and verifies full-stack behaviour.

## Quick Start

```bash
cd ~/testiculum
uv run pytest
```

## Running Tests

```bash
# All tests
uv run pytest

# Specific test class
uv run pytest -k "TestSeededDiscovery"

# Verbose output
uv run pytest -v

# Stop on first failure
uv run pytest -x
```

## What Works

| Test                                      | Status | Notes                                      |
|-------------------------------------------|--------|--------------------------------------------|
| TCP topology connectivity                 | ✅     | Two nodes over TCP server/client           |
| Node lifecycle (start, identity)          | ✅     | Single node tests                          |
| Announce creates dest hash                | ✅     | Local announce within a single process     |
| Seeded path table (has_path)              | ✅     | seed_peer injects into Transport.path_table|
| Seed edge cases (idempotency, self-seed)  | ✅     | Multi-seed, response shape, self-rejection |
| Non-seeded behavior (empty paths, recv)   | ✅     | Pre-seed state verification                |
| Announce edge cases (multi-app, format)   | ✅     | dest_hash consistency across app names     |
| Three-node topology (non-transitivity)    | ✅     | Partial seed, all-pairs, announce          |
| Harness API (contains, keys, nodes)       | ✅     | NodeHarness convenience methods            |
| DaemonApiClient unit tests                | ✅     | Connect retry/backoff, cmd error paths     |
| Topology parsing unit tests               | ✅     | Defaults, all fields, edge cases           |
| BaseNode / stub unit tests                | ✅     | wait_for, identity_hash, stubs             |
| Announce propagation (cross-process UDP)  | ❌     | Requires Docker + AutoInterface bridge     |
| Link establishment (cross-process)        | ❌     | Requires Docker + AutoInterface bridge     |
| Three-node mesh discovery                 | ❌     | Requires Docker + AutoInterface bridge     |

## Limitations

**UDP announce propagation between separate RNS processes on localhost is
unreliable.** This is a known architectural limitation: two independent
`RNS.Reticulum()` instances with `shared_instance = no` and separate UDP
interfaces don't reliably exchange announce packets via UDP forwarding on
localhost, even with correctly configured `forward_port` / `forward_ip`.

**Workaround:** use the `seed_peer` mechanism to inject paths directly into
each node's `Transport.path_table`. This provides `has_path()` verification
without relying on wire-level announce propagation.

**For full multi-node tests** (announce propagation, link establishment,
data exchange), use Docker with AutoInterface on a bridge network. See
docs/docker.md.

## Writing a Test

See `tests/test_core/test_example_new_test.py` for a complete working template.
Key fixture options:

| Fixture | Use case |
|---------|----------|
| `harness_two` | Two unseeded nodes over UDP |
| `harness_two_seeded` | Two nodes with paths pre-seeded |
| `harness_two_tcp` | Two nodes over TCP |
| `harness_three` | Three unseeded nodes |
| `harness_three_seeded` | Three nodes with paths pre-seeded |

```python
import pytest


class TestMyFeature:
    @pytest.mark.asyncio
    async def test_basic_seeded(self, harness_two_seeded):
        alpha = harness_two_seeded["alpha"]
        beta = harness_two_seeded["beta"]
        assert await beta.has_path(alpha.identity_hex)
```
