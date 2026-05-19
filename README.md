# testiculum — Black-Box Integration Testing for Reticulum

testiculum has **two modes**:

1. **Native test runner** — spawns real Reticulum daemon processes locally, connects them over real UDP/TCP, and verifies full-stack network behaviour.
2. **Multi-language Docker daemon** (`daemon/`) — a lightweight HTTP server that spawns language-specific Docker containers for test execution, returning structured results. Supports any language runtime without host-side installation.

---

## Quick Start — Native Mode

```bash
cd ~/testiculum
uv run pytest
```

Requires Python 3.11+ and the `rns` package (installed automatically by `uv`).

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

**Cross-process UDP announce propagation** between separate RNS instances on localhost is unreliable. Two independent `RNS.Reticulum()` instances with separate UDP interfaces don't reliably exchange announces on localhost.

**Workaround:** `seed_peer` injects paths directly into each node's `Transport.path_table`. For full multi-node tests (announce propagation, link establishment, data exchange), use the Docker approach: each node in its own container with AutoInterface on a shared bridge network. See `docs/docker.md`.

---

## Cross-Daemon Testing Framework

testiculum supports language-agnostic daemon testing via a **plugin architecture**
and a formal **Reticulum Daemon Test Specification** (docs/RETICULUM_DAEMON_SPEC.md).

### Supported Daemons

| Daemon | Language | Plugin | JSON-line Protocol | Identity | Ann/Link/Data |
|--------|----------|--------|--------------------|----------|--------------|
| rnsd | Python | `rnsd` | ✅ stdin/stdout | ✅ | ✅ |
| rsticulumd | Rust | `rsticulumd` | ✅ TCP API | ✅ | ✅ |
| goreticulum | Go | `goreticulum` | ❌ (Docker only) | ✅ (logs) | ❌ (UDP fwd) |

### Add a New Daemon

See `docs/adding-a-daemon.md` for the complete guide. In short:

1. Implement the JSON-line protocol in your daemon (see §3.2 of the spec)
2. Create a Python factory function
3. Register it: `plugin_registry.register("my-daemon", create_my_daemon)`
4. Write cross-daemon tests parameterized over `impl:`

### Cross-Daemon Test Suite

```bash
# Run all cross-daemon tests
uv run pytest tests/test_cross_daemon.py -v

# Run only one daemon type
uv run pytest tests/test_cross_daemon.py -k "rnsd" -v

# Run only Tier 1 (core) tests
uv run pytest tests/test_cross_daemon.py -k "Core" -v
```

The test suite maps to the spec's four tiers:

| Tier | What it covers | Tests | Status |
|------|---------------|-------|--------|
| Tier 1 | Identity, ping, start/stop | test_cross_daemon.py::TestCore* | ✅ All daemons |
| Tier 2 | Announce, seed_peer, has_path | test_cross_daemon.py::TestDiscovery* | ✅ JSON-line daemons |
| Tier 3 | Link establish, send/receive | test_cross_daemon.py::TestLinksData* | ✅ JSON-line daemons |
| Tier 4 | Stress, edge cases | test_cross_daemon.py::TestStress* | ✅ Subprocess daemons |

**Run tests in any language without installing a runtime on your host.** The daemon is a lightweight HTTP server (`daemon/`) that sits next to your Docker socket and spawns language-specific test runner containers on demand.

### Build images

```bash
# Build the daemon image (~172 MB)
docker build -t testiculum-daemon:latest -f daemon/Dockerfile.daemon daemon/

# Build the multi-runtime runner image (~1.2 GB; Python 3 + Node 22 + Java 21 + Go 1.22)
docker build -t testiculum-runner:latest -f daemon/Dockerfile.runner daemon/
```

### Start the daemon

```bash
docker run --rm -p 8080:8080 \
  -v /var/run/docker.sock:/var/run/docker.sock \
  testiculum-daemon:latest
```

### Run a test suite

```bash
# Local path
curl -X POST http://localhost:8080/api/v1/test \
  -H 'Content-Type: application/json' \
  -d '{"project": "/path/to/my-project"}'

# Git URL
curl -X POST http://localhost:8080/api/v1/test \
  -H 'Content-Type: application/json' \
  -d '{"project": "https://github.com/user/repo.git"}'
```

### Read results

```bash
curl http://localhost:8080/api/v1/test/<run_id>
curl http://localhost:8080/api/v1/test/<run_id>/results    # OutputSchema format
curl http://localhost:8080/api/v1/test/<run_id>/results.json
```

For full daemon documentation, see `README.daemon.md` or run `python daemon/daemon.py --help`.

---

## Project Structure

```
testiculum/
├── pyproject.toml              # Native test runner project config
├── conftest.py                 # Root pytest config + fixtures
├── SPEC.md                     # Generic test execution interface spec
├── interface.py                # Python Protocol stubs (TestAdapter)
├── interface.rs                # Rust trait stubs (TestAdapter)
├── docker-compose.yml          # Docker Compose for daemon + runner
├── README.md                   # This file
├── README.daemon.md            # Full daemon documentation
├── testiculum/
│   ├── harness.py              # NodeHarness — orchestrates node lifecycle
│   ├── topology.py             # Topology loader + dataclasses
│   ├── api_client.py           # Async JSON-line TCP client (rsticulumd)
│   ├── docker_node.py          # Docker container management
│   └── nodes/
│       ├── base.py             # Abstract BaseNode
│       ├── rnsd.py             # Python RNS node (subprocess)
│       ├── rsticulumd.py       # rsticulumd node (subprocess + API)
│       └── docker_rnsd.py      # RNS node in Docker container
├── daemon/                     # Multi-language Docker test execution daemon
│   ├── daemon.py               # aiohttp HTTP server
│   ├── test_runner.py          # Docker container spawning + result parsing
│   ├── output_schema.py        # Standardized test result schema
│   ├── interface_rns.py        # RNS transport adapter interface
│   ├── language_detector.py    # Auto-detect test framework from files
│   ├── project_config.py       # Per-project config loader (YAML/JSON/env)
│   ├── requirements.txt        # Python dependencies
│   ├── Dockerfile              # → testiculum-daemon image
│   ├── Dockerfile.runner       # → testiculum-runner image (multi-runtime)
│   ├── parsers/                # Framework-specific output parsers
│   │   ├── base.py             # OutputParser protocol
│   │   ├── factory.py          # ParserFactory (language + framework aware)
│   │   ├── pytest_parser.py
│   │   ├── jest_parser.py
│   │   ├── maven_parser.py
│   │   ├── go_parser.py
│   │   └── cargo_parser.py
│   ├── sample_projects/        # Sample projects for integration tests
│   └── tests/                  # Daemon unit + integration tests
├── tests/
│   └── test_core/
│       ├── test_rnsd_lifecycle.py
│       ├── test_new_integration.py
│       ├── test_unit.py
│       └── test_example_new_test.py
├── scripts/
│   └── node_runner.py
├── docker/
│   ├── Dockerfile.rnsd
│   └── Dockerfile.rsticulumd
├── topologies/
└── docs/
```

## Fixtures (Native Mode)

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

## Daemon API

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/v1/health` | Health check |
| POST | `/api/v1/test` | Submit a test run |
| GET | `/api/v1/test` | List recent runs |
| GET | `/api/v1/test/{run_id}` | Get run status/results |
| GET | `/api/v1/test/{run_id}/results` | Results in OutputSchema format |
| GET | `/api/v1/test/{run_id}/results.json` | Results in OutputSchema format |
| DELETE | `/api/v1/test/{run_id}` | Cancel a queued or running test |
| POST | `/api/v1/gc` | Garbage-collect old completed runs |

## Writing Tests (Native Mode)

See `tests/test_core/test_example_new_test.py` for a working template:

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

## Design Docs

- `SPEC.md` — Generic test execution interface specification (adapter contract, data structures, wire format)
- `daemon/interface_rns.py` — RNS transport adapter protocol and implementation (runs tests over Reticulum network stack)
- `daemon/output_schema.py` — Canonical test result OutputSchema definition
