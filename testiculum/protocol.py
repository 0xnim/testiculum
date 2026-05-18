"""
Standard JSON-line protocol for testiculum daemons.

Any daemon (Rust, Python, Go, etc.) implements this protocol via its
stdin/stdout to be testable with testiculum. The daemon:

1. Prints a "ready" message on startup
2. Reads JSON commands from stdin (one per line)
3. Writes JSON responses to stdout (one per line)

Transport-agnostic: can run over subprocess pipes, TCP sockets,
Unix sockets, or Docker attach.
"""

from __future__ import annotations

from typing import Any

# ── Opcodes ────────────────────────────────────────────────────────────────

OP_READY = "ready"
OP_ANNOUNCE = "announce"
OP_SEED_PEER = "seed_peer"
OP_PEER_COUNT = "peer_count"
OP_LINK_COUNT = "link_count"
OP_HAS_PATH = "has_path"
OP_INITIATE_LINK = "initiate_link"
OP_SEND_OVER_LINK = "send_over_link"
OP_RECV_POLL = "recv_poll"
OP_STOP = "stop"
OP_STATUS = "status"
OP_IDENTITY = "identity"

# ── Command builders ───────────────────────────────────────────────────────


def ready_response(
    hexhash: str, hash_hex: str, identity_pub_key: str
) -> dict[str, Any]:
    """Daemon sends this once on startup via stdout."""
    return {
        "op": OP_READY,
        "hexhash": hexhash,
        "hash_hex": hash_hex,
        "identity_pub_key": identity_pub_key,
    }


def cmd_announce(app_name: str = "test") -> dict[str, Any]:
    return {"op": OP_ANNOUNCE, "app_name": app_name}


def cmd_seed_peer(target_hex: str, endpoint: str) -> dict[str, Any]:
    return {"op": OP_SEED_PEER, "target": target_hex, "endpoint": endpoint}


def cmd_peer_count() -> dict[str, Any]:
    return {"op": OP_PEER_COUNT}


def cmd_link_count() -> dict[str, Any]:
    return {"op": OP_LINK_COUNT}


def cmd_has_path(target_hex: str) -> dict[str, Any]:
    return {"op": OP_HAS_PATH, "target": target_hex}


def cmd_initiate_link(target_hex: str) -> dict[str, Any]:
    return {"op": OP_INITIATE_LINK, "target": target_hex}


def cmd_send_over_link(data_hex: str) -> dict[str, Any]:
    return {"op": OP_SEND_OVER_LINK, "data_hex": data_hex}


def cmd_recv_poll() -> dict[str, Any]:
    return {"op": OP_RECV_POLL}


def cmd_stop() -> dict[str, Any]:
    return {"op": OP_STOP}


def cmd_status() -> dict[str, Any]:
    return {"op": OP_STATUS}


def cmd_identity() -> dict[str, Any]:
    return {"op": OP_IDENTITY}


# ── Response extractors ────────────────────────────────────────────────────


def parse_ready(resp: dict[str, Any]) -> dict[str, Any]:
    """Extract identity fields from a ready response. Returns dict with
    hexhash, hash_hex, identity_pub_key."""
    assert resp.get("op") == OP_READY, f"Expected ready, got: {resp}"
    return {
        "hexhash": resp["hexhash"],
        "hash_hex": resp.get("hash_hex", resp["hexhash"]),
        "identity_pub_key": resp.get("identity_pub_key", ""),
    }


def parse_announce(resp: dict[str, Any]) -> str | None:
    """Extract dest_hash from an announce response."""
    return resp.get("dest_hash")


def parse_has_path(resp: dict[str, Any]) -> bool:
    return resp.get("result", False)


def parse_peer_count(resp: dict[str, Any]) -> int:
    return resp.get("count", 0)


def parse_link_count(resp: dict[str, Any]) -> int:
    return resp.get("count", 0)


def parse_recv_poll(resp: dict[str, Any]) -> list[str]:
    return resp.get("messages", [])


def parse_status(resp: dict[str, Any]) -> dict[str, Any]:
    """Extract status dict from a status response."""
    return resp.get("result", resp)


def parse_identity(resp: dict[str, Any]) -> dict[str, Any]:
    """Extract identity fields from an identity response."""
    assert resp.get("op") == OP_IDENTITY, f"Expected identity, got: {resp}"
    return {
        "hexhash": resp["hexhash"],
        "hash_hex": resp.get("hash_hex", resp["hexhash"]),
    }
