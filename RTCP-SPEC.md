# Reticulum Test Control Protocol (RTCP)

RTCP is the standard protocol that all testable Reticulum daemon implementations MUST implement. It is a JSON-line protocol over stdin/stdout — each command is a JSON object on stdin, each response is a JSON object on stdout, both terminated by `\n`.

This is the *only* way testiculum communicates with a daemon under test. There is no REST API, no log-parsing, no container attach — just stdin/stdout JSON lines.

## How it works

```
[testiculum]  -- JSON line on stdin -->  [daemon under test]
[daemon under test]  -- JSON line on stdout -->  [testiculum]
```

The daemon process is spawned with `--daemon-binary`. Its stdin/stdout are connected to testiculum's `BinaryNode`. Everything else (stderr, log files) goes to the investigator.

## Startup Handshake

1. Daemon starts, initializes networking
2. Daemon prints a single JSON line on stdout: `{"op": "ready", "identity_hex": "abc...", "pub_key": "def...", "hash_hex": "abc..."}`
3. Daemon then waits for commands on stdin

The `identity_hex` field is the 32-char lowercase hex RNS identity hash.
The `pub_key` field is the 64-char lowercase hex Ed25519 public key.

If initialization fails, the daemon MUST print an error and exit with non-zero status.

## Required Opcodes

### 1. `ping`

**Request:**
```json
{"op": "ping"}
```

**Response:**
```json
{"op": "pong"}
```

Used for liveness checks.

### 2. `identity`

**Request:**
```json
{"op": "identity"}
```

**Response:**
```json
{"op": "identity", "hexhash": "abc...", "hash_hex": "abc...", "pub_key_hex": "def..."}
```

Returns the daemon's identity. `hexhash` and `hash_hex` are both the 32-char hex identity hash.

### 3. `announce`

**Request:**
```json
{"op": "announce", "app_name": "my-service"}
```

Register a destination and announce it on the Reticulum network. `app_name` is optional (default: `"test"`).

**Response:**
```json
{"op": "announce", "status": "ok", "dest_hash": "abc...", "app_name": "my-service"}
```

`dest_hash` is the 32-char hex hash of the announced destination.

### 4. `seed_peer`

**Request:**
```json
{"op": "seed_peer", "dest_hex": "abc...", "pub_key_hex": "def...", "endpoint": "127.0.0.1:24201"}
```

Inject a peer's identity and endpoint into the daemon's path table, so it knows how to reach that peer.

**Response:**
```json
{"op": "seed_peer", "status": "ok", "target": "abc...", "has_path": true}
```

### 5. `has_path`

**Request:**
```json
{"op": "has_path", "dest_hex": "abc..."}
```

**Response:**
```json
{"op": "has_path", "dest_hex": "abc...", "has_path": true}
```

Check whether the daemon knows a path to the given destination hash.

### 6. `peer_count`

**Request:**
```json
{"op": "peer_count"}
```

**Response:**
```json
{"op": "peer_count", "count": 3}
```

Return the number of peers in the path table.

### 7. `link_count`

**Request:**
```json
{"op": "link_count"}
```

**Response:**
```json
{"op": "link_count", "count": 1}
```

Return the number of active links.

### 8. `initiate_link`

**Request:**
```json
{"op": "initiate_link", "dest_hex": "abc...", "app_name": "my-app", "pub_key_hex": "def..."}
```

Initiate a Reticulum link to the given destination. Fields `app_name` and `pub_key_hex` are optional.

**Response:**
```json
{"op": "initiate_link", "status": "ok", "link_active": true}
```

### 9. `send_over_link`

**Request:**
```json
{"op": "send_over_link", "data_hex": "68656c6c6f"}
```

Send data (hex-encoded bytes) over the active link.

**Response:**
```json
{"op": "send_over_link", "status": "sent"}
```

### 10. `recv_poll`

**Request:**
```json
{"op": "recv_poll"}
```

**Response:**
```json
{"op": "recv_poll", "messages": ["68656c6c6f", "776f726c64"]}
```

Return all buffered received data messages (hex-encoded). Clears the buffer after reading.

### 11. `send_resource`

**Request:**
```json
{"op": "send_resource", "data_hex": "...", "dest_hex": "abc..."}
```

Send a Reticulum resource (for resource transfer tests). Response may be async.

**Response:**
```json
{"op": "send_resource", "status": "sent"}
```

### 12. `recv_resource_poll`

**Request:**
```json
{"op": "recv_resource_poll"}
```

**Response:**
```json
{"op": "recv_resource_poll", "resources": ["..."]}
```

Return all buffered received resources. See `recv_poll` for semantics.

### 13. `stop`

**Request:**
```json
{"op": "stop"}
```

Gracefully shut down the daemon.

**Response:**
```json
{"op": "stop", "status": "ok"}
```

The daemon SHOULD exit shortly after sending this response.

## Error Handling

For unknown opcodes, the daemon MUST respond with:

```json
{"op": "unknown", "command": "the_unknown_opcode"}
```

For operations that fail gracefully (e.g., send before announce), respond with:

```json
{"op": "<opcode>", "status": "error", "message": "description of error"}
```

The daemon MUST NOT crash on any input. Invalid JSON on stdin SHOULD be ignored or responded to with an error.

## Implementation Strategy

The simplest way to implement RTCP in any daemon:

1. On startup, create a thread/task that reads JSON from stdin and writes JSON to stdout
2. Inside the read loop, match on `msg["op"]` and dispatch to internal functions
3. Write response to stdout, flush

For daemons that already have a REST API or other interface, add a thin RTCP adapter that wraps the REST calls. The adapter runs as a separate process that translates stdin/stdout JSON to REST calls, or you can embed the RTCP loop directly in the daemon's main event loop.

## Testing Your RTCP Implementation

```bash
# First, verify the daemon starts and prints identity
echo '{"op": "identity"}' | ./my-daemon

# Then run the full compliance suite
cd testiculum
pytest tests/test_interop_rnsd_vs_binary.py --daemon-binary=./my-daemon -v
pytest tests/test_cross_daemon.py --daemon-binary=./my-daemon -v
```
