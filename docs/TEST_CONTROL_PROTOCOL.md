# Reticulum Test Control Protocol (RTCP)

**Version:** 1.0  
**Transport:** Newline-delimited JSON over stdin/stdout (or TCP)  
**Field:** `op` identifies the operation  
**Reference daemon:** `scripts/node_runner.py` (Python RNS)

## 1. Protocol Rules

1. On startup, the daemon writes **exactly one** `ready` message to stdout
2. It then reads one JSON command per line from stdin
3. It writes one JSON response per line to stdout for each command
4. Unknown opcodes → `{"op":"unknown","command":"..."}` (no crash)
5. `{"op":"stop"}` → graceful shutdown, exit 0
6. Stderr is reserved for logging — never stdout

## 2. Startup Message

The daemon MUST print this as its first stdout line after initializing:

```json
{"op":"ready","hexhash":"a1b2...","hash_hex":"a1b2...","identity_pub_key":"dead...beef"}
```

| Field | Type | Description |
|-------|------|-------------|
| `hexhash` | string (32 hex) | RNS identity hash (16 bytes) |
| `hash_hex` | string (32 hex) | Same as hexhash (redundant, kept for compat) |
| `identity_pub_key` | string (64 hex) | Ed25519 public key (32 bytes) |

## 3. Required Opcodes

All 13 opcodes MUST be implemented. The test harness depends on every one.

### 3.1 Liveness

| Command | Response | Notes |
|---------|----------|-------|
| `{"op":"ping"}` | `{"op":"pong"}` | No-op; verifies daemon is alive |

### 3.2 Identity

| Command | Response | Notes |
|---------|----------|-------|
| `{"op":"identity"}` | `{"op":"identity","hexhash":"...","hash_hex":"..."}` | Return identity on demand |

### 3.3 Announce

| Command | Response | Notes |
|---------|----------|-------|
| `{"op":"announce","app_name":"test"}` | `{"op":"announce","status":"ok","dest_hash":"..."}` | Register destination + announce on network. `app_name` is optional (default: "test_harness"). Sets `dest_hash` for subsequent `send_data` |

### 3.4 Path Table Injection

| Command | Response | Notes |
|---------|----------|-------|
| `{"op":"seed_peer","target":"<32hex>","endpoint":"127.0.0.1:50001"}` | `{"op":"seed_peer","status":"ok","target":"...","has_path":true}` | Inject peer into path_table + announce_table. `endpoint` is informational |

### 3.5 Path Discovery

| Command | Response | Notes |
|---------|----------|-------|
| `{"op":"has_path","target":"<32hex>"}` | `{"op":"has_path","target":"...","result":true\|false}` | Check if path to target exists |
| `{"op":"peer_count"}` | `{"op":"peer_count","count":3}` | Number of entries in announce_table |
| `{"op":"announce_table_size"}` | `{"op":"announce_table_size","count":3}` | Alternative name for same thing |

### 3.6 Link Operations

| Command | Response | Notes |
|---------|----------|-------|
| `{"op":"initiate_link","target":"<32hex>"}` | `{"op":"initiate_link","status":"ok","link_active":true\|false}` | Initiate link to target. `link_active` reports current state (non-blocking) |
| `{"op":"send_over_link","data_hex":"<hex>"}` | `{"op":"send_over_link","status":"sent"}` | Send data over most recently established link |
| `{"op":"link_count"}` | `{"op":"link_count","count":1}` | Number of active links |

### 3.7 Data Delivery

| Command | Response | Notes |
|---------|----------|-------|
| `{"op":"send_data","target":"<32hex>","data_hex":"<hex>"}` | `{"op":"send_data","status":"sent"}` | Send data to an announced destination (not over a link) |
| `{"op":"recv_poll"}` | `{"op":"recv_poll","messages":["<hex>",...]}` | Drain and return all received messages since last poll |

### 3.8 Shutdown

| Command | Response | Notes |
|---------|----------|-------|
| `{"op":"stop"}` | `{"op":"stop","status":"ok"}` | Clean up interfaces, exit 0 |

## 4. Error Handling

Every response includes `status` or an `error` field on failure:

```json
{"op":"announce","status":"error","error":"no interfaces available"}
{"op":"initiate_link","status":"error","error":"not announced"}
{"op":"send_over_link","status":"error","error":"no links"}
```

The test harness (`DaemonNode`) treats any response without `"status":"ok"` as a failure.

## 5. Transport Options

### 5.1 stdin/stdout (default)

Daemon is spawned as a subprocess. Commands piped to stdin, responses read from stdout. This is the canonical transport.

### 5.2 TCP (alternative)

Daemon listens on a TCP socket. Same JSON-line format, one line per command/response. The test harness connects with `tcp_transport(host, port)`.

## 6. Implementation Checklist

- [ ] Print `ready` message on startup
- [ ] Implement `ping` → `pong`
- [ ] Implement `identity`
- [ ] Implement `announce` (with app_name)
- [ ] Implement `seed_peer` (inject into path_table + announce_table)
- [ ] Implement `has_path`
- [ ] Implement `peer_count`
- [ ] Implement `announce_table_size`
- [ ] Implement `initiate_link`
- [ ] Implement `send_over_link`
- [ ] Implement `send_data`
- [ ] Implement `recv_poll`
- [ ] Implement `link_count`
- [ ] Implement `stop` (graceful shutdown)
- [ ] Return `unknown` for unrecognized opcodes
- [ ] Never crash on malformed input
- [ ] All output to stdout only (stderr for logging)
