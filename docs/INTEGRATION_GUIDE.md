# Adding the Test Protocol to a New Daemon

The Reticulum Test Control Protocol is a **13-opcode JSON-line protocol** over stdin/stdout. Any daemon that implements it becomes fully testable by testiculum with zero adapter code.

## How Long It Takes

| Language | Lines of code | Developer time |
|----------|--------------|----------------|
| Rust | ~150 | ~1 hour |
| Go | ~150 | ~1 hour |
| Python | ~120 | ~30 min |
| C/C++ | ~200 | ~2 hours |

## What to Implement

See `docs/TEST_CONTROL_PROTOCOL.md` for the full spec. Here's the minimal checklist:

```rust
// On startup, print ONE line to stdout:
println!("{}", json!({
    "op": "ready",
    "hexhash": identity.hexhash,
    "hash_hex": identity.hash_hex,
    "identity_pub_key": ed25519_pubkey_hex,
}));

// Then enter a read-eval-print loop on stdin:
// read one JSON line → dispatch → write one JSON line → repeat
```

### 13 Required Opcodes

1. **ping** → pong (trivial liveness check)
2. **identity** → return identity fields
3. **announce** → register destination + announce on network
4. **seed_peer** → inject peer into path table
5. **has_path** → check if path to target exists
6. **peer_count** → count of announce table entries
7. **announce_table_size** → same as peer_count
8. **initiate_link** → attempt link establishment
9. **send_over_link** → send data over established link
10. **send_data** → send data to announced destination
11. **recv_poll** → drain received messages
12. **link_count** → number of active links
13. **stop** → clean shutdown, exit 0

Plus: unknown opcodes → `{"op":"unknown","command":"..."}` (no crash)

## Testing Your Implementation

Once the protocol is implemented, run it through testiculum:

```bash
# Test it manually first (like the reference test above):
python3 -c "
import subprocess, json
p = subprocess.Popen(['./your-daemon'], stdin=PIPE, stdout=PIPE, text=True)
print(p.stdout.readline())  # should print 'ready'
p.stdin.write('{\"op\":\"ping\"}\\\n'); p.stdin.flush()
print(p.stdout.readline())  # should print 'pong'
p.stdin.write('{\"op\":\"stop\"}\\\n'); p.stdin.flush()
p.wait()
print(p.returncode)  # should be 0
"

# Then run the cross-daemon test suite:
cd ~/testiculum
uv run pytest tests/test_core/ -v
```

## Reference Implementation

The canonical reference is `scripts/node_runner.py` (148 lines of Python). Read it alongside the spec — every opcode handler maps directly to one section in the protocol doc.

```bash
# Read the reference:
cat ~/testiculum/scripts/node_runner.py

# Read the spec:
cat ~/testiculum/docs/TEST_CONTROL_PROTOCOL.md

# Run against existing tests:
cd ~/testiculum && uv run pytest -v
```
