# Reticulum Daemon Test Specification

> **Version:** 1.0.0  
> **Status:** Adopted  
> **Scope:** Any Reticulum daemon implementation (Python `rnsd`, Rust `rsticulumd`, Go `goreticulum`, C, Haskell, …)  

## 1. Purpose

This document defines the **required behaviors** that any Reticulum daemon must
satisfy to be considered protocol-compatible and testable within the testiculum
harness. It separates **mandatory** (MUST) requirements from **recommended**
(SHOULD) and **optional** (MAY) extensions.

## 2. Architecture Overview

A Reticulum daemon is a standalone process that:

1. Generates or loads an Ed25519 identity
2. Binds to one or more Reticulum transport interfaces (UDP, TCP, etc.)
3. Participates in the Reticulum packet-switched network (announce, path table,
   link establishment, data delivery)
4. Exposes a **JSON-line control interface** on stdin/stdout (or TCP) so the
   test harness can drive it programmatically

```
┌─────────────────────────────────────────────┐
│                Daemon Process                │
│                                              │
│  ┌──────────┐   ┌──────────────────────┐     │
│  │ Identity │──▶│  Transport Core      │     │
│  │ (Ed25519)│   │  (path table,        │     │
│  └──────────┘   │   announce, link mgt)│     │
│                 └───────┬──────────────┘     │
│                         │                    │
│  ┌──────────┐   ┌───────▼──────────────┐     │
│  │ Protocol │◀──│  JSON-line Ctrl I/F  │     │
│  │ Helpers  │   │  (stdin/stdout|TCP)   │     │
│  └──────────┘   └──────────────────────┘     │
└─────────────────────────────────────────────┘
```

## 3. Mandatory Requirements (MUST)

### 3.1 Identity

| # | Requirement | Verification |
|---|-------------|--------------|
| R1 | MUST generate an Ed25519 keypair with no pre-existing keyfile | Daemon starts and reports `hexhash` |
| R2 | MUST report its 16-byte RNS identity hash on startup | `{"op": "ready", "hexhash": "..."}` |
| R3 | MUST report its 32-byte Ed25519 public key on startup (hex) | `"identity_pub_key"` in ready response |
| R4 | MUST be deterministic: same keyfile → same identity hash | Restart with persisted keyfile |
| R5 | MUST accept `{"op": "identity"}` and return identity fields | `{"op": "identity", "hexhash": "..."}` |

### 3.2 JSON-Line Control Protocol

The daemon MUST implement the JSON-line control protocol for test automation:

| # | Requirement | Verification |
|---|-------------|--------------|
| P1 | MUST print a JSON "ready" or "identity" message to stdout on startup before processing commands | First line of stdout parsable as JSON with `op` field |
| P2 | MUST read one JSON command per line from stdin | Send `{"op": "ping"}` and receive `{"op": "pong"}` |
| P3 | MUST write one JSON response per line to stdout for each command | Each command gets exactly one response line |
| P4 | MUST tolerate unknown opcodes by returning `{"op": "unknown", "command": "..."}` | Send `{"op": "nonexistent"}` → error response, no crash |
| P5 | MUST support a `{"op": "stop"}` command for graceful shutdown | Exit code 0 within 5s |
| P6 | Response JSON MUST be valid and newline-terminated | Parse without error |

#### Required opcodes

| Opcode | Request Fields | Response Fields | Description |
|--------|---------------|-----------------|-------------|
| `ping` | — | `{"op":"pong"}` | Liveness check |
| `identity` | — | `{"op":"identity","hexhash":"...","hash_hex":"..."}` | Return identity |
| `announce` | `app_name` (str, opt) | `{"op":"announce","status":"ok","dest_hash":"..."}` | Register destination and announce |
| `seed_peer` | `target` (hex), `endpoint` (str) | `{"op":"seed_peer","status":"ok","target":"...","has_path":true}` | Inject path table entry |
| `has_path` | `target` (hex) | `{"op":"has_path","target":"...","result":bool}` | Check path existence |
| `peer_count` | — | `{"op":"peer_count","count":int}` | Peers in path table |
| `link_count` | — | `{"op":"link_count","count":int}` | Active links |
| `initiate_link` | `target` (hex) | `{"op":"initiate_link","status":"ok","link_active":bool}` | Establish link to target |
| `send_over_link` | `data_hex` (hex) | `{"op":"send_over_link","status":"sent"}` | Send data over last link |
| `send_data` | `target` (hex), `data_hex` (hex) | `{"op":"send_data","status":"sent"}` | Send data to announced dest |
| `recv_poll` | — | `{"op":"recv_poll","messages":[...]}` | Drain received messages |
| `announce_table_size` | — | `{"op":"announce_table_size","count":int}` | Known announces |
| `stop` | — | `{"op":"stop","status":"ok"}` | Graceful shutdown |

### 3.3 Lifecycle

| # | Requirement | Verification |
|---|-------------|--------------|
| L1 | MUST start without requiring any pre-existing state (fresh identity) | Start, get ready, stop — repeatable |
| L2 | MUST accept a config directory path as CLI argument | `rnsd /path/to/configdir` |
| L3 | MUST honour `RNS_LOGLEVEL` (or equivalent) env var for log suppression | Set to `3` or `CRITICAL`, no log noise on stdout |
| L4 | MUST exit with code 0 after `stop` command | Graceful shutdown |
| L5 | MUST exit with non-zero on bad config | Config with invalid port → exit ≥ 1 |
| L6 | MUST clean up UDP/TCP sockets on shutdown (`SO_REUSEADDR` for immediate re-bind) | Start, stop, start again on same port — succeeds |

### 3.4 Transport

| # | Requirement | Verification |
|---|-------------|--------------|
| T1 | MUST bind a UDP interface for RNS packet transport | Daemon logs "UDPInterface up" or equivalent |
| T2 | MUST respond to incoming RNS probe packets | Another daemon's probe reaches and returns |
| T3 | MUST accept and process incoming LINKREQUEST packets | Link established from another daemon |
| T4 | MUST forward packets to a known peer endpoint | Seed peer → path table updated |
| T5 | MUST be reachable from another daemon on the same host (UDP) | Cross-daemon "initiate_link" succeeds |
| T6 | Peer table MUST contain at least peer_count entries after seeding | `peer_count` ≥ 1 after `seed_peer` |

### 3.5 Announce & Path Discovery

| # | Requirement | Verification |
|---|-------------|--------------|
| A1 | MUST register a destination when `announce` command is received | `announce` returns `dest_hash` |
| A2 | MUST make the announced destination discoverable (path table populated) | Another node's `has_path` returns true for announced hash |
| A3 | MUST accept path table entries via `seed_peer` | `has_path` returns true after seeding |
| A4 | Peers seeded via `seed_peer` MUST appear in `peer_count` | Count increments |
| A5 | Announced destinations MUST persist until explicitly dropped or daemon restarts | Re-query `has_path` after 5s |

### 3.6 Link Establishment

| # | Requirement | Verification |
|---|-------------|--------------|
| C1 | MUST accept incoming LINKREQUEST from peer daemon | Link transitions to ACTIVE |
| C2 | MUST successfully initiate a link to a known peer | `initiate_link` returns `link_active: true` |
| C3 | Link count MUST reflect established links | `link_count` ≥ 1 after link established |
| C4 | Link establishment MUST complete within 15 seconds | Timeout-based verification |

### 3.7 Data Delivery

| # | Requirement | Verification |
|---|-------------|--------------|
| D1 | MUST deliver data sent over an established link | `send_over_link` → peer `recv_poll` contains the sent data |
| D2 | MUST deliver data to an announced destination | `send_data` → destination's `recv_poll` contains the data |
| D3 | Data MUST arrive without corruption (byte-for-byte identical) | Original hex matches received hex |
| D4 | Multiple messages on same link MUST deliver in order | Sequence preserved |
| D5 | MUST handle concurrent sends from multiple peers | Both peers' data received |

### 3.8 Error Handling

| # | Requirement | Verification |
|---|-------------|--------------|
| E1 | Daemon MUST NOT crash on malformed JSON input | Send garbage bytes → no crash |
| E2 | Daemon MUST NOT crash on unknown opcode | Unknown op → error response, continue |
| E3 | Daemon MUST timeout LINKREQUEST to unreachable targets gracefully | Link attempt to non-existent peer → clean timeout, no crash |
| E4 | Daemon MUST survive a `stop` + immediate restart cycle | Process exits, new process re-uses same config |

## 4. Recommended Behaviours (SHOULD)

| # | Recommendation | Rationale |
|---|---------------|-----------|
| S1 | SHOULD log to stderr, not stdout | Keeps JSON protocol clean on stdout |
| S2 | SHOULD support `RNS_LOGLEVEL=0..3` convention | Consistent with Python RNS ecosystem |
| S3 | SHOULD support `config.toml` (or `config.yaml`) in config directory | Follows rsticulumd and go-reticulum conventions |
| S4 | SHOULD report version string in `{"op":"status"}` response | Debugging and compatibility checks |
| S5 | SHOULD support `{"op":"status"}` returning identity + interface state | Diagnostic use in test harness |
| S6 | SHOULD support `seed_peer` with direct path injection (not just UDP forwarding) | Enables localhost testing without UDP propagation delays |

## 5. Optional Extensions (MAY)

| # | Extension | Notes |
|---|-----------|-------|
| O1 | MAY expose API over TCP instead of stdin/stdout | RsticulumNode uses this pattern |
| O2 | MAY support multiple interfaces simultaneously | Useful for testing ICN/scalability |
| O3 | MAY support `RSTICULUM_API_PORT` env var for TCP port binding | Companion to O1 |
| O4 | MAY support `{"op":"routing_table"}` for full routing dump | Debug endpoint |
| O5 | MAY support `{"op":"set_log_level"}` for runtime log control | Test debugging convenience |

## 6. Test Categories

### 6.1 Tier 1 — Core (MUST pass for all daemons)

| Test | Requirements Covered | Duration |
|------|---------------------|----------|
| Start and identity | R1–R4, L1, L2, L6 | < 5s |
| Ping-pong | P2–P4 | < 2s |
| Stop gracefully | P5, L4 | < 5s |
| Restart cycle | R4, L6 | < 10s |
| Unknown opcode tolerance | P4, E2 | < 2s |
| Malformed input tolerance | E1 | < 2s |

### 6.2 Tier 2 — Discovery (MUST pass for all daemons)

| Test | Requirements Covered | Duration |
|------|---------------------|----------|
| Announce destination | A1, R5 | < 5s |
| Seed peer | A3, A4, T6 | < 5s |
| Peer path detection | A2, A5, T5 | < 5s |
| Two-node announce propagation | A1–A5, T1–T6 | < 15s |

### 6.3 Tier 3 — Links & Data (MUST pass for all daemons)

| Test | Requirements Covered | Duration |
|------|---------------------|----------|
| Link establishment | C1–C4 | < 20s |
| Data over link | D1, D3 | < 10s |
| Data delivery to destination | D2, D3 | < 10s |
| Multi-message ordering | D4 | < 10s |
| Concurrent sends | D5 | < 15s |

### 6.4 Tier 4 — Stress (SHOULD pass, MAY xfail for known platform limits)

| Test | Requirements Covered | Duration |
|------|---------------------|----------|
| Bad config → non-zero exit | L5 | < 5s |
| Link to unreachable peer | E3 | < 20s |
| Rapid start-stop cycle (×5) | E4 | < 30s |

## 7. Plugin Integration Contract

To add a new daemon implementation to the test harness without modifying
testiculum's source:

```
from testiculum.plugin_registry import register
from testiculum.nodes.daemon_node import DaemonNode
from testiculum.transport import stdinout_transport

def create_my_daemon(name: str, config, **kwargs) -> DaemonNode:
    # 1. Write config files for the daemon
    # 2. Spawn the daemon subprocess
    process = await asyncio.create_subprocess_exec(
        "my-daemon", config_dir,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )
    # 3. Create transport
    transport = stdinout_transport(process, name=name)
    # 4. Return DaemonNode (language-agnostic)
    return DaemonNode(name, transport=transport)

register("my-daemon", create_my_daemon)
```

The `DaemonNode` class handles all standard opcodes, identity extraction, and
state management. The plugin only needs to:
1. Write the daemon's config files
2. Spawn the subprocess
3. Create a transport
4. Return a `DaemonNode`
