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

# ── Base opcodes ───────────────────────────────────────────────────────

OP_READY = "ready"
OP_PING = "ping"
OP_PONG = "pong"
OP_IDENTITY = "identity"
OP_ANNOUNCE = "announce"
OP_SEED_PEER = "seed_peer"
OP_PEER_COUNT = "peer_count"
OP_LINK_COUNT = "link_count"
OP_HAS_PATH = "has_path"
OP_INITIATE_LINK = "initiate_link"
OP_SEND_OVER_LINK = "send_over_link"
OP_RECV_POLL = "recv_poll"
OP_SEND_RESOURCE = "send_resource"
OP_RECV_RESOURCE_POLL = "recv_resource_poll"
OP_STOP = "stop"
OP_STATUS = "status"
OP_UNKNOWN = "unknown"

# ── Extended: Hash opcodes ─────────────────────────────────────────────

OP_SHA256 = "sha256"
OP_FULL_HASH = "full_hash"
OP_TRUNCATED_HASH = "truncated_hash"
OP_NAME_HASH = "name_hash"
OP_HMAC_SHA256 = "hmac_sha256"

# ── Extended: Identity/Key opcodes ─────────────────────────────────────

OP_IDENTITY_FROM_SEED = "identity_from_seed"
OP_FULL_PUBLIC_KEY = "full_public_key"
OP_SIGN = "sign"
OP_VERIFY = "verify"
OP_SERIALIZE_IDENTITY = "serialize_identity"
OP_DESERIALIZE_IDENTITY = "deserialize_identity"
OP_ENCRYPT = "encrypt"
OP_DECRYPT = "decrypt"

# ── Extended: Destination opcodes ──────────────────────────────────────

OP_DESTINATION_HASH = "destination_hash"

# ── Extended: Framing opcodes ──────────────────────────────────────────

OP_HDLC_ENCODE = "hdlc_encode"
OP_HDLC_DECODE = "hdlc_decode"
OP_KISS_ENCODE = "kiss_encode"
OP_KISS_DECODE = "kiss_decode"

# ── Extended: Packet opcodes ───────────────────────────────────────────

OP_PACKET_FLAGS = "packet_flags"
OP_PARSE_FLAGS = "parse_flags"
OP_PACKET_PACK = "packet_pack"
OP_PACKET_UNPACK = "packet_unpack"

# ── Extended: X25519 / ECDH opcodes ───────────────────────────────────

OP_X25519_GENERATE = "x25519_generate"
OP_ECDH_SHARED = "ecdh_shared"

# ── Extended: HKDF opcodes ─────────────────────────────────────────────

OP_HKDF_EXTRACT = "hkdf_extract"
OP_HKDF_EXPAND = "hkdf_expand"

# ── Extended: Token AEAD opcodes ───────────────────────────────────────

OP_TOKEN_ENCRYPT = "token_encrypt"
OP_TOKEN_DECRYPT = "token_decrypt"

# ── Extended: Ratchet opcodes ──────────────────────────────────────────

OP_RATCHET_DERIVE = "ratchet_derive"
OP_RATCHET_ID = "ratchet_id"

# ── Extended: Resource hash opcodes ────────────────────────────────────

OP_RESOURCE_HASHMAP = "resource_hashmap"
OP_RESOURCE_PART_HASH = "resource_part_hash"

# ── Extended: Announce table ───────────────────────────────────────────

OP_ANNOUNCE_TABLE_SIZE = "announce_table_size"
OP_SEND_DATA = "send_data"

# ── Command builders — Base ────────────────────────────────────────────


def cmd_ping() -> dict[str, Any]:
    return {"op": OP_PING}


def cmd_identity() -> dict[str, Any]:
    return {"op": OP_IDENTITY}


def cmd_announce(app_name: str = "test") -> dict[str, Any]:
    return {"op": OP_ANNOUNCE, "app_name": app_name}


def cmd_seed_peer(target: str, endpoint: str = "", pub_key: str = "") -> dict[str, Any]:
    cmd: dict[str, Any] = {"op": OP_SEED_PEER, "target": target}
    if endpoint:
        cmd["endpoint"] = endpoint
    if pub_key:
        cmd["pub_key"] = pub_key
    return cmd


def cmd_has_path(target: str) -> dict[str, Any]:
    return {"op": OP_HAS_PATH, "target": target}


def cmd_peer_count() -> dict[str, Any]:
    return {"op": OP_PEER_COUNT}


def cmd_link_count() -> dict[str, Any]:
    return {"op": OP_LINK_COUNT}


def cmd_initiate_link(target: str, app_name: str = "test", pub_key: str = "") -> dict[str, Any]:
    cmd: dict[str, Any] = {"op": OP_INITIATE_LINK, "target": target, "app_name": app_name}
    if pub_key:
        cmd["pub_key"] = pub_key
    return cmd


def cmd_send_over_link(data_hex: str) -> dict[str, Any]:
    return {"op": OP_SEND_OVER_LINK, "data_hex": data_hex}


def cmd_recv_poll() -> dict[str, Any]:
    return {"op": OP_RECV_POLL}


def cmd_send_resource(data_hex: str, dest_hex: str = "") -> dict[str, Any]:
    cmd: dict[str, Any] = {"op": OP_SEND_RESOURCE, "data_hex": data_hex}
    if dest_hex:
        cmd["dest_hex"] = dest_hex
    return cmd


def cmd_recv_resource_poll() -> dict[str, Any]:
    return {"op": OP_RECV_RESOURCE_POLL}


def cmd_stop() -> dict[str, Any]:
    return {"op": OP_STOP}


def cmd_status() -> dict[str, Any]:
    return {"op": OP_STATUS}


# ── Command builders — Hash ────────────────────────────────────────────


def cmd_sha256(data_hex: str) -> dict[str, Any]:
    return {"op": OP_SHA256, "data_hex": data_hex}


def cmd_full_hash(data_hex: str) -> dict[str, Any]:
    return {"op": OP_FULL_HASH, "data_hex": data_hex}


def cmd_truncated_hash(data_hex: str) -> dict[str, Any]:
    return {"op": OP_TRUNCATED_HASH, "data_hex": data_hex}


def cmd_name_hash(app_name: str, aspects: list[str] | None = None) -> dict[str, Any]:
    cmd: dict[str, Any] = {"op": OP_NAME_HASH, "app_name": app_name}
    if aspects:
        cmd["aspects"] = aspects
    return cmd


def cmd_hmac_sha256(key_hex: str, data_hex: str) -> dict[str, Any]:
    return {"op": OP_HMAC_SHA256, "key_hex": key_hex, "data_hex": data_hex}


# ── Command builders — Identity ────────────────────────────────────────


def cmd_identity_from_seed(seed_hex: str) -> dict[str, Any]:
    return {"op": OP_IDENTITY_FROM_SEED, "seed_hex": seed_hex}


def cmd_full_public_key() -> dict[str, Any]:
    return {"op": OP_FULL_PUBLIC_KEY}


def cmd_sign(data_hex: str) -> dict[str, Any]:
    return {"op": OP_SIGN, "data_hex": data_hex}


def cmd_verify(data_hex: str, signature: str, public_key: str) -> dict[str, Any]:
    return {"op": OP_VERIFY, "data_hex": data_hex, "signature": signature, "public_key": public_key}


def cmd_serialize_identity() -> dict[str, Any]:
    return {"op": OP_SERIALIZE_IDENTITY}


def cmd_deserialize_identity(identity_hex: str) -> dict[str, Any]:
    return {"op": OP_DESERIALIZE_IDENTITY, "identity_hex": identity_hex}


def cmd_encrypt(data_hex: str, public_key: str) -> dict[str, Any]:
    return {"op": OP_ENCRYPT, "data_hex": data_hex, "public_key": public_key}


def cmd_decrypt(ciphertext_hex: str) -> dict[str, Any]:
    return {"op": OP_DECRYPT, "ciphertext_hex": ciphertext_hex}


# ── Command builders — Destination ─────────────────────────────────────


def cmd_destination_hash(identity_hash: str, app_name: str, aspects: list[str] | None = None) -> dict[str, Any]:
    cmd: dict[str, Any] = {"op": OP_DESTINATION_HASH, "identity_hash": identity_hash, "app_name": app_name}
    if aspects:
        cmd["aspects"] = aspects
    return cmd


# ── Command builders — Framing ─────────────────────────────────────────


def cmd_hdlc_encode(data_hex: str) -> dict[str, Any]:
    return {"op": OP_HDLC_ENCODE, "data_hex": data_hex}


def cmd_hdlc_decode(frame_hex: str) -> dict[str, Any]:
    return {"op": OP_HDLC_DECODE, "frame_hex": frame_hex}


def cmd_kiss_encode(data_hex: str) -> dict[str, Any]:
    return {"op": OP_KISS_ENCODE, "data_hex": data_hex}


def cmd_kiss_decode(frame_hex: str) -> dict[str, Any]:
    return {"op": OP_KISS_DECODE, "frame_hex": frame_hex}


# ── Command builders — Packet ──────────────────────────────────────────


def cmd_packet_flags(
    header_type: int = 0, dest_type: int = 0,
    context_flag: int = 0, transport_flag: int = 0,
    packet_type: int = 0,
) -> dict[str, Any]:
    return {
        "op": OP_PACKET_FLAGS,
        "header_type": header_type,
        "dest_type": dest_type,
        "context_flag": context_flag,
        "transport_flag": transport_flag,
        "packet_type": packet_type,
    }


def cmd_parse_flags(flags: int) -> dict[str, Any]:
    return {"op": OP_PARSE_FLAGS, "flags": flags}


def cmd_packet_pack(
    header_type: int, dest_type: int,
    context_flag: int, transport_flag: int,
    packet_type: int,
    destination_hash: str, payload: str,
    transport_id: str = "",
) -> dict[str, Any]:
    cmd: dict[str, Any] = {
        "op": OP_PACKET_PACK,
        "header_type": header_type,
        "dest_type": dest_type,
        "context_flag": context_flag,
        "transport_flag": transport_flag,
        "packet_type": packet_type,
        "destination_hash": destination_hash,
        "payload": payload,
    }
    if transport_id:
        cmd["transport_id"] = transport_id
    return cmd


def cmd_packet_unpack(packet_hex: str) -> dict[str, Any]:
    return {"op": OP_PACKET_UNPACK, "packet_hex": packet_hex}


# ── Command builders — X25519 / ECDH ───────────────────────────────────


def cmd_x25519_generate(seed_hex: str) -> dict[str, Any]:
    return {"op": OP_X25519_GENERATE, "seed_hex": seed_hex}


def cmd_ecdh_shared(alice_private_key: str, bob_public_key: str) -> dict[str, Any]:
    return {"op": OP_ECDH_SHARED, "alice_private_key": alice_private_key, "bob_public_key": bob_public_key}


# ── Command builders — HKDF ────────────────────────────────────────────


def cmd_hkdf_extract(salt_hex: str, ikm_hex: str) -> dict[str, Any]:
    return {"op": OP_HKDF_EXTRACT, "salt_hex": salt_hex, "ikm_hex": ikm_hex}


def cmd_hkdf_expand(prk_hex: str, info_hex: str, length: int = 32) -> dict[str, Any]:
    return {"op": OP_HKDF_EXPAND, "prk_hex": prk_hex, "info_hex": info_hex, "length": length}


# ── Command builders — Token AEAD ──────────────────────────────────────


def cmd_token_encrypt(plaintext_hex: str, key_hex: str) -> dict[str, Any]:
    return {"op": OP_TOKEN_ENCRYPT, "plaintext_hex": plaintext_hex, "key_hex": key_hex}


def cmd_token_decrypt(ciphertext_hex: str, key_hex: str) -> dict[str, Any]:
    return {"op": OP_TOKEN_DECRYPT, "ciphertext_hex": ciphertext_hex, "key_hex": key_hex}


# ── Command builders — Ratchet ─────────────────────────────────────────


def cmd_ratchet_derive(ratchet_key_hex: str) -> dict[str, Any]:
    return {"op": OP_RATCHET_DERIVE, "ratchet_key_hex": ratchet_key_hex}


def cmd_ratchet_id(public_key_hex: str) -> dict[str, Any]:
    return {"op": OP_RATCHET_ID, "public_key_hex": public_key_hex}


# ── Command builders — Resource hash ───────────────────────────────────


def cmd_resource_hashmap(data_hex: str, segment_size: int = 4096) -> dict[str, Any]:
    return {"op": OP_RESOURCE_HASHMAP, "data_hex": data_hex, "segment_size": segment_size}


def cmd_resource_part_hash(data_hex: str) -> dict[str, Any]:
    return {"op": OP_RESOURCE_PART_HASH, "data_hex": data_hex}


# ── Command builders — Announce table ──────────────────────────────────


def cmd_announce_table_size() -> dict[str, Any]:
    return {"op": OP_ANNOUNCE_TABLE_SIZE}


def cmd_send_data(data_hex: str) -> dict[str, Any]:
    return {"op": OP_SEND_DATA, "data_hex": data_hex}


# ── Response extractors ────────────────────────────────────────────────


def parse_ready(resp: dict[str, Any]) -> dict[str, Any]:
    """Extract identity fields from a ready response."""
    assert resp.get("op") == OP_READY, f"Expected ready, got: {resp}"
    return {
        "hexhash": resp["hexhash"],
        "hash_hex": resp.get("hash_hex", resp["hexhash"]),
        "identity_pub_key": resp.get("identity_pub_key", ""),
        "full_pub_key": resp.get("full_pub_key", ""),
    }


def parse_announce(resp: dict[str, Any]) -> str | None:
    return resp.get("dest_hash")


def parse_has_path(resp: dict[str, Any]) -> bool:
    return resp.get("result", False)


def parse_peer_count(resp: dict[str, Any]) -> int:
    return resp.get("count", 0)


def parse_link_count(resp: dict[str, Any]) -> int:
    return resp.get("count", 0)


def parse_recv_poll(resp: dict[str, Any]) -> list[str]:
    return resp.get("messages", [])


def parse_recv_resource_poll(resp: dict[str, Any]) -> list[str]:
    return resp.get("resources", [])


def parse_status(resp: dict[str, Any]) -> dict[str, Any]:
    return resp.get("result", resp)


def parse_identity(resp: dict[str, Any]) -> dict[str, Any]:
    assert resp.get("op") == OP_IDENTITY, f"Expected identity, got: {resp}"
    return {
        "hexhash": resp["hexhash"],
        "hash_hex": resp.get("hash_hex", resp["hexhash"]),
    }


def parse_send_resource(resp: dict[str, Any]) -> str:
    """Extract resource_hash from send_resource response."""
    return resp.get("resource_hash", "")


def parse_identity_from_seed(resp: dict[str, Any]) -> dict[str, Any]:
    return {
        "hexhash": resp.get("hexhash", ""),
        "hash_hex": resp.get("hash_hex", ""),
        "public_key": resp.get("public_key", ""),
        "identity_pub_key": resp.get("identity_pub_key", ""),
    }
