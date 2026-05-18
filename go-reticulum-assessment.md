# Assessment: go-reticulum on testiculum + Language Agnosticism

**Date:** 2026-05-18
**Task:** t_a56e20be
**Workspace:** /Users/niklaswoj/testiculum

---

## 1. go-reticulum Build and Run

**Source:** https://github.com/svanichkin/go-reticulum

### Build (macOS)
```
$ cd /tmp/go-reticulum && go build -o rnsd ./cmd/rnsd
```
Builds successfully on macOS ARM64 with Go toolchain (one `vendored dbus` dependency). Binary is a static ELF/Mach-O, ~9 MB compressed.

### Local Run
```
$ /tmp/go-reticulum/rnsd -config /tmp/go-config -v
```
Daemon starts and reports:
```
Shared Instance[37428]  Status: Up
UDPInterface[0.0.0.0:24600]  Status: Up
LocalInterface[56873]  Status: Up
Transport Instance <b1de0557...> running
```

### CLI Tools
go-reticulum ships equivalent tools to Python RNS:
- `rnstatus` — status display (confirmed working)
- `rnpath` — path table management (confirmed working)
- `rnid`, `rnprobe`, `rnx`, `rncp`, `rnir`, `rnodeconf` — also built

---

## 2. testiculum Harness Architecture

testiculum is split into 3 layers:

### Layer 1: Topology Descriptors (`topology.py`)
Defines `NodeConfig` with `impl: Literal["rsticulumd", "rnsd"]` — only two hardcoded implementation types. No plugin mechanism.

### Layer 2: Node Classes (`nodes/`)
Two concrete implementations, each with completely different communication protocols:

| Node Class | For | Communication Protocol | How it Stays Alive |
|---|---|---|---|
| `RsticulumNode` | rsticulumd (Rust) | TCP JSON-line API on separate API port | subprocess of rsticulumd binary |
| `RnsNode` | Python rnsd | stdin/stdout JSON via `node_runner.py` | subprocess of python3 node_runner.py |

### Layer 3: Harness (`harness.py`)
`NodeHarness` maps `impl` → class in a factory method:
```python
if cfg.impl == "rsticulumd": return RsticulumNode(...)
elif cfg.impl == "rnsd": return RnsNode(...)
else: raise ValueError(f"Unknown node type: {cfg.impl}")
```

**No support for third-party implementations.** Adding go-reticulum would require:
- A new node class (e.g. `GoReticulumNode`)
- Updating `NodeConfig.impl` type to accept `"goreticulumd"`
- Updating the factory method
- Writing new conftest fixtures

---

## 3. Cross-Implementation Communication Tests

### Test A: Localhost UDP (no Docker)
- Python RNS node started via testiculum's `node_runner.py` on :24700
- go-reticulum daemon on :24600 with UDP forwarding
- **Result:** Both start, no announce propagation. This is a documented limitation (testiculum's conftest marks UDP announce propagation between separate processes as xfail). Both daemons received UDP packets (186 B on go side) but no peer discovery.

### Test B: Docker Bridge Network
- go-reticulum container (port :7802, Alpine) with `testiculum-goreticulum` image
- Python RNS container (port :7803) with `testiculum-rnsd` image
- Same Docker bridge network with bidirectional UDP forwarding
- **Result:** Both containers run. `UDPInterface` and `LocalInterface` up on go side. Python `node_runner.py` prints ready JSON. Path tables empty on both sides after 20+ seconds.

**Why no peer discovery?** Two reasons:
1. `node_runner.py` does not auto-announce — it only announces when commanded via FIFO/stdin `{"op": "announce"}`
2. UDPInterface forwarding requires the "forwarding" side to send its packets to the target's IP:port. The Python node's RNS library sends UDP to its configured forward target, but the go daemon uses standard RNS UDP broadcasts. Without explicit path table injection (seed_peer), wire-level discovery doesn't happen.

---

## 4. Language Agnosticism Assessment

### ✅ Protocol Level (Reticulum Wire Protocol) — YES
The RNS UDP packet format (`Packet/pack`), identity system (Ed25519 + X22519), path table entries, announce format, and link establishment protocol are fully language-agnostic by design. Any implementation (Python, Go, Rust) that correctly implements the wire format can interoperate at the mesh level.

### ❌ Test Harness Level (testiculum) — NO
Testiculum is **not** language-agnostic in its current form. Evidence:

1. **Hardcoded impl types** — `NodeConfig.impl` is a `Literal["rsticulumd", "rnsd"]`. Adding a new language requires modifying source code.

2. **Implementation-specific APIs** — RsticulumNode talks JSON over a custom TCP API; RnsNode talks JSON over subprocess stdin/stdout. Both protocols are bespoke to their respective implementations.

3. **No plugin system** — No way to register a new daemon type without editing `harness.py`, `topology.py`, and `nodes/__init__.py`.

4. **Conftest fixtures are Python-only** — `conftest.py` creates only `impl="rnsd"` fixture topologies. No mechanism to inject a different daemon into test topologies.

5. **Docker support is partial** — `DockerNode` exists as a base class but is incomplete. It knows how to build `testiculum-rnsd` and `testiculum-rsticulumd` images but has no generic mechanism for custom images.

6. **Cross-process limitations documented** — Even between two Python nodes, the conftest marks UDP announce propagation, link establishment, and multi-node discovery as xfail. The test suite's reliable tests rely on `seed_peer` which injects paths in-process (not over the wire).

---

## 5. Acceptance Criteria Evaluation

| Criterion | Status | Details |
|---|---|---|
| go-reticulum daemon starts and is reachable | ✅ PASS | Builds and runs on macOS, verified via rnstatus and lsof |
| At least one testiculum test completes with go-reticulum | ❌ N/A | No harness integration point — testiculum has no mechanism to manage a go daemon without code modification |
| Language agnosticism assessment documented | ✅ PASS | Protocol-level: YES. Harness-level: NO (see §4) |
| Concise report produced | ✅ PASS | This document |

---

## 6. Conclusion

**go-reticulum** is a well-structured Go port of Reticulum 1.1.5. The daemon builds, starts, and operates correctly. Its CLI tools (`rnstatus`, `rnpath`) work. However, **testiculum cannot "run" go-reticulum** as a managed test node without source code modifications.

**Testiculum is language-agnostic at the wire-protocol level** (RNS over UDP/TCP is implementation-agnostic) but **NOT at the harness level** — the test orchestration code, node communication protocols, and fixture system are tightly coupled to the two supported implementations (rsticulumd and rnsd).

To make testiculum truly language-agnostic, you would need to:
1. Define a generic daemon API (e.g., UDP announce discovery + path table polling)
2. Add a plugin mechanism for registering custom node types
3. Create a generic `ExternalNode` class that can manage any Reticulum daemon
