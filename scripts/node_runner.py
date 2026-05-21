#!/usr/bin/env python3
"""
Reticulum Test Control Protocol — Reference Daemon (Expanded)
=============================================================

Implements the full RTCP spec including primitive-level opcodes for
crypto, framing, packet format, and resource operations.

See docs/TEST_CONTROL_PROTOCOL.md for the spec.
"""

from __future__ import annotations

import hashlib
import hmac as hmac_mod
import json
import logging
import os
import select
import struct
import sys
import time
from collections.abc import Callable

os.environ.setdefault("RNS_LOGLEVEL", "3")

import RNS  # type: ignore[import-untyped]

log = logging.getLogger("node_runner")

# ── Transport ──────────────────────────────────────────────────────────


def send(data: dict) -> None:
    sys.stdout.write(json.dumps(data) + "\n")
    sys.stdout.flush()


def read_line(source: int = sys.stdin.fileno()) -> str | None:
    raw = os.read(source, 65536)
    if not raw:
        return None
    text = raw.decode("utf-8", errors="replace")
    return text.split("\n", 1)[0]


# ── Crypto helpers ─────────────────────────────────────────────────────


def _full_hash(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def _hkdf_extract(salt: bytes, ikm: bytes) -> bytes:
    """HKDF-Extract: PRK = HMAC-SHA256(salt, IKM)."""
    return hmac_mod.new(salt, ikm, hashlib.sha256).digest()


def _hkdf_expand(prk: bytes, info: bytes, length: int) -> bytes:
    """HKDF-Expand: OKM = T(1) || T(2) || ..."""
    hash_len = 32  # SHA-256 output length
    n = (length + hash_len - 1) // hash_len
    result = bytearray()
    t = b""
    for i in range(1, n + 1):
        t = hmac_mod.new(prk, t + info + bytes([i]), hashlib.sha256).digest()
        result.extend(t)
    return bytes(result[:length])


def _token_encrypt(plaintext: bytes, key: bytes) -> bytes:
    """RNS Token encryption: AES-256-CBC + HMAC-SHA256.

    Key is 64 bytes: first 32 = AES key, last 32 = HMAC key.
    Output: IV(16) + ciphertext(N) + HMAC(32)
    """
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    aes_key = key[:32]
    hmac_key = key[32:64]
    iv = os.urandom(16)

    cipher = Cipher(algorithms.AES(aes_key), modes.CBC(iv))
    encryptor = cipher.encryptor()

    pad_len = 16 - (len(plaintext) % 16)
    padded = plaintext + bytes([pad_len] * pad_len)

    ciphertext = encryptor.update(padded) + encryptor.finalize()
    mac = hmac_mod.new(hmac_key, iv + ciphertext, hashlib.sha256).digest()
    return iv + ciphertext + mac


def _token_decrypt(data: bytes, key: bytes) -> bytes:
    """RNS Token decryption: verify HMAC, then AES-256-CBC decrypt."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    aes_key = key[:32]
    hmac_key = key[32:64]

    if len(data) < 48:
        raise ValueError("data too short for token")

    iv = data[:16]
    mac = data[-32:]
    ciphertext = data[16:-32]

    expected_mac = hmac_mod.new(hmac_key, iv + ciphertext, hashlib.sha256).digest()
    if not hmac_mod.compare_digest(mac, expected_mac):
        raise ValueError("HMAC mismatch — data tampered or wrong key")

    cipher = Cipher(algorithms.AES(aes_key), modes.CBC(iv))
    decryptor = cipher.decryptor()
    padded = decryptor.update(ciphertext) + decryptor.finalize()

    pad_len = padded[-1]
    if pad_len < 1 or pad_len > 16:
        raise ValueError("invalid padding")
    return padded[:-pad_len]


def _ecdh_shared(alice_sk: bytes, bob_pk: bytes) -> bytes:
    """Compute X25519 ECDH shared secret.

    alice_sk: Alice's 32-byte X25519 private key (Ed25519 seed, clamped)
    bob_pk: Bob's 32-byte X25519 public key (first 32 bytes of full 64-byte pubkey)

    Returns 32-byte shared secret.
    """
    from cryptography.hazmat.primitives.asymmetric.x25519 import (
        X25519PrivateKey,
        X25519PublicKey,
    )

    alice_priv = X25519PrivateKey.from_private_bytes(alice_sk)
    bob_pub = X25519PublicKey.from_public_bytes(bob_pk)
    return alice_priv.exchange(bob_pub)


def _packet_pack(header_type: int, dest_type: int, context_flag: int,
                 transport_flag: int, packet_type: int,
                 destination_hash: bytes, payload: bytes,
                 transport_id: bytes | None = None) -> bytes:
    """Pack a minimal RNS packet (same format as RNS.Packet)."""
    flags = _packet_flags(header_type, dest_type, context_flag, transport_flag, packet_type)
    raw = bytearray()
    raw.append(flags)
    raw.extend(destination_hash[:16])
    if header_type == 1 and transport_id:
        raw.extend(transport_id[:16])
    raw.extend(payload)
    pkt_hash = hashlib.sha256(bytes(raw)).digest()[:4]
    raw.extend(pkt_hash)
    return bytes(raw)


def _packet_unpack(raw: bytes) -> dict:
    """Unpack a minimal RNS packet, returning all fields."""
    if len(raw) < 17:
        raise ValueError("packet too short")
    flags = raw[0]
    parsed = _parse_flags(flags)
    dest_hash = raw[1:17]
    offset = 17
    transport_id = None
    if parsed["header_type"] == 1:
        transport_id = raw[offset:offset + 16]
        offset += 16
    payload = raw[offset:-4]
    pkt_hash = raw[-4:]
    expected_hash = hashlib.sha256(raw[:-4]).digest()[:4]
    hash_valid = pkt_hash == expected_hash
    return {
        **parsed,
        "destination_hash": dest_hash.hex(),
        "transport_id": transport_id.hex() if transport_id else "",
        "payload": payload.hex(),
        "packet_hash": pkt_hash.hex(),
        "hash_valid": hash_valid,
    }


def _truncated_hash(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()[:16]


def _name_hash(app_name: str, aspects: list[str]) -> bytes:
    """RNS destination name hash: SHA-256 of dotted name, truncated to 10 bytes."""
    name = app_name
    for a in aspects:
        name += "." + a
    return hashlib.sha256(name.encode()).digest()[:10]


def _destination_hash(identity_hash: bytes, app_name: str, aspects: list[str]) -> bytes:
    """RNS destination hash: SHA-256(name_hash + identity_hash)[:16]."""
    nh = _name_hash(app_name, aspects)
    return hashlib.sha256(nh + identity_hash).digest()[:16]


def _identity_hash(public_key: bytes) -> bytes:
    """RNS identity hash: SHA-256(full 64-byte public key)[:16]."""
    return hashlib.sha256(public_key).digest()[:16]


# ── HDLC framing ───────────────────────────────────────────────────────

_HDLC_FLAG = 0x7E
_HDLC_ESC = 0x7D


def _hdlc_encode(data: bytes) -> bytes:
    """Encode data as HDLC frame with flag bytes and escaping."""
    result = bytearray()
    result.append(_HDLC_FLAG)
    for b in data:
        if b == _HDLC_FLAG:
            result.extend([_HDLC_ESC, 0x5E])
        elif b == _HDLC_ESC:
            result.extend([_HDLC_ESC, 0x5D])
        else:
            result.append(b)
    result.append(_HDLC_FLAG)
    return bytes(result)


def _hdlc_decode(frame: bytes) -> bytes:
    """Decode HDLC frame, stripping flags and unescaping."""
    if not frame or frame[0] != _HDLC_FLAG or frame[-1] != _HDLC_FLAG:
        raise ValueError("Invalid HDLC frame: missing flags")
    inner = frame[1:-1]
    result = bytearray()
    i = 0
    while i < len(inner):
        if inner[i] == _HDLC_ESC:
            if i + 1 >= len(inner):
                raise ValueError("Invalid HDLC: escape at end")
            next_byte = inner[i + 1]
            if next_byte == 0x5E:
                result.append(_HDLC_FLAG)
            elif next_byte == 0x5D:
                result.append(_HDLC_ESC)
            else:
                raise ValueError(f"Invalid HDLC escape: 0x{next_byte:02x}")
            i += 2
        else:
            result.append(inner[i])
            i += 1
    return bytes(result)


# ── KISS framing ───────────────────────────────────────────────────────

_KISS_DATA = 0x00
_KISS_FEND = 0xC0
_KISS_FESC = 0xDB
_KISS_TFEND = 0xDC
_KISS_TFESC = 0xDD


def _kiss_encode(data: bytes) -> bytes:
    """Encode data as KISS frame with FEND markers and escaping."""
    result = bytearray()
    result.append(_KISS_DATA)  # port nibble
    result.append(_KISS_FEND)
    for b in data:
        if b == _KISS_FEND:
            result.extend([_KISS_FESC, _KISS_TFEND])
        elif b == _KISS_FESC:
            result.extend([_KISS_FESC, _KISS_TFESC])
        else:
            result.append(b)
    result.append(_KISS_FEND)
    return bytes(result)


def _kiss_decode(pkt: bytes) -> bytes:
    """Decode KISS frame, removing FEND markers and unescaping."""
    if len(pkt) < 3 or pkt[1] != _KISS_FEND or pkt[-1] != _KISS_FEND:
        raise ValueError("Invalid KISS frame")
    inner = pkt[2:-1]
    result = bytearray()
    i = 0
    while i < len(inner):
        if inner[i] == _KISS_FESC:
            if i + 1 >= len(inner):
                raise ValueError("Invalid KISS escape at end")
            next_byte = inner[i + 1]
            if next_byte == _KISS_TFEND:
                result.append(_KISS_FEND)
            elif next_byte == _KISS_TFESC:
                result.append(_KISS_FESC)
            else:
                raise ValueError(f"Invalid KISS escape: 0x{next_byte:02x}")
            i += 2
        else:
            result.append(inner[i])
            i += 1
    return bytes(result)


# ── RNS packet helpers ─────────────────────────────────────────────────


def _packet_flags(header_type: int = 0, dest_type: int = 0,
                  context: int = 0, transport: int = 0,
                  packet_type: int = 0) -> int:
    """Build RNS flags byte from individual fields.

    Bit layout:
      bits 7-6: header_type (0=header1, 1=header2)
      bit 5:    context_flag (0=data, 1=context)
      bit 4:    transport_flag (0=no, 1=yes)
      bits 3-2: dest_type (0=single, 1=group, 2=plain, 3=link)
      bits 1-0: packet_type (0=data, 1=announce, 2=linkreq, 3=proof)
    """
    return (header_type << 6) | (context << 5) | (transport << 4) \
           | (dest_type << 2) | packet_type


def _parse_flags(flags: int) -> dict:
    return {
        "header_type": (flags >> 6) & 0x03,
        "context_flag": (flags >> 5) & 0x01,
        "transport_flag": (flags >> 4) & 0x01,
        "dest_type": (flags >> 2) & 0x03,
        "packet_type": flags & 0x03,
    }


# ── Opcode handlers ────────────────────────────────────────────────────


def handle_identity(identity: RNS.Identity) -> dict:
    return {
        "op": "identity",
        "hexhash": identity.hexhash,
        "hash_hex": identity.hash.hex(),
    }


def handle_announce(
    identity: RNS.Identity, app_name: str,
    dest: RNS.Destination | None,
    packet_cb: Callable, link_cb: Callable,
) -> tuple[RNS.Destination | None, dict]:
    try:
        dest = RNS.Destination(identity, RNS.Destination.IN,
                                RNS.Destination.SINGLE, app_name)
    except Exception:
        if dest:
            try:
                dest.announce()
            except Exception:
                pass
        return dest, {"op": "announce", "status": "ok",
                       "dest_hash": dest.hash.hex() if dest else "unknown"}
    dest.announce()
    dest.set_packet_callback(packet_cb)
    dest.set_link_established_callback(link_cb)
    return dest, {"op": "announce", "status": "ok", "dest_hash": dest.hash.hex()}


def handle_seed_peer(cmd: dict) -> dict:
    target = bytes.fromhex(cmd["target"])
    interfaces = RNS.Transport.interfaces or []
    iface = interfaces[0] if interfaces else None
    now = time.time()
    if iface:
        RNS.Transport.path_table[target] = [now, target, 1, now + 3600, [], iface, target]
        from collections import namedtuple
        AE = namedtuple("AnnounceEntry", ["identity", "app_data", "timestamp", "hops", "interface"])
        RNS.Transport.announce_table[target] = AE(target, b"", now, 1, iface)
    # Cache identity from public key so RNS.Identity.recall works for link establishment
    if "pub_key" in cmd:
        pub_bytes = bytes.fromhex(cmd["pub_key"])
        if len(pub_bytes) == 64:  # Full 64-byte key
            id_trunc = RNS.Identity.truncated_hash(pub_bytes)
            RNS.Identity.known_destinations[id_trunc] = [now, 0, pub_bytes, b"", 0]
    return {"op": "seed_peer", "status": "ok", "target": cmd["target"],
            "has_path": bool(iface), "endpoint": cmd.get("endpoint", "")}


def handle_has_path(cmd: dict) -> dict:
    return {"op": "has_path", "target": cmd["target"],
            "result": RNS.Transport.has_path(bytes.fromhex(cmd["target"]))}


# ── Main loop ──────────────────────────────────────────────────────────


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", "-c", default=None)
    args, _ = parser.parse_known_args()

    reticulum = RNS.Reticulum(configdir=args.config, loglevel=RNS.LOG_CRITICAL)
    identity = RNS.Identity()
    raw_pub = identity.get_public_key()
    ed25519_pub = raw_pub[32:].hex() if len(raw_pub) > 32 else raw_pub.hex()
    full_pub_hex = raw_pub.hex()

    send({"op": "ready", "hexhash": identity.hexhash,
           "hash_hex": identity.hash.hex(), "identity_pub_key": ed25519_pub,
           "full_pub_key": full_pub_hex})

    dest: RNS.Destination | None = None
    received: list[bytes] = []
    received_resources: list[bytes] = []
    links: list[RNS.Link] = []

    def packet_cb(*args):
        msg = args[-1]  # Link: (link, packet), Dest: (packet)
        received.append(bytes(msg.data))

    def link_cb(link):
        links.append(link)
        link.set_packet_callback(packet_cb)
        link.set_resource_callback(lambda r: True)
        link.set_resource_concluded_callback(resource_cb)
        link.resource_strategy = RNS.Link.ACCEPT_ALL

    def resource_cb(resource):
        try:
            # resource.data may be a file-like BufferedReader when the callback
            # fires (RNS.Resource stores completed data on disk). Read its
            # contents if needed.
            if hasattr(resource.data, 'read'):
                received_resources.append(resource.data.read())
            else:
                received_resources.append(resource.data)
        except Exception as e:
            import sys
            print(f"RESOURCE_CB ERROR: {e}", file=sys.stderr, flush=True)

    poll = select.poll()
    poll.register(sys.stdin, select.POLLIN)
    running = True

    while running:
        events = poll.poll(100)
        for fd, _event in events:
            if fd != sys.stdin.fileno():
                continue
            line = read_line()
            if line is None:
                running = False
                break
            try:
                cmd = json.loads(line.strip())
            except json.JSONDecodeError:
                continue

            op = cmd.get("op", "")

            # ── Base opcodes (13 original) ──
            if op == "ping":
                send({"op": "pong"})

            elif op == "identity":
                send(handle_identity(identity))

            elif op == "announce":
                app_name = cmd.get("app_name", "test_harness")
                dest, resp = handle_announce(identity, app_name, dest, packet_cb, link_cb)
                send(resp)

            elif op == "seed_peer":
                send(handle_seed_peer(cmd))

            elif op == "has_path":
                send(handle_has_path(cmd))

            elif op == "peer_count":
                send({"op": "peer_count", "count": len(RNS.Transport.announce_table)})

            elif op == "announce_table_size":
                send({"op": "announce_table_size", "count": len(RNS.Transport.announce_table)})

            elif op == "initiate_link":
                try:
                    if dest is None:
                        send({"op": "initiate_link", "status": "error", "error": "not announced"})
                    else:
                        target = bytes.fromhex(cmd["target"])
                        # Create remote identity — try recall first, then from pub_key
                        remote_id = RNS.Identity.recall(target)
                        if remote_id is None and "pub_key" in cmd:
                            pub_bytes = bytes.fromhex(cmd["pub_key"])
                            if len(pub_bytes) == 64:
                                remote_id = RNS.Identity(create_keys=False)
                                remote_id.load_public_key(pub_bytes)
                        if remote_id is None:
                            send({"op": "initiate_link", "status": "error",
                                   "error": "unknown identity"})
                        else:
                            remote_dest = RNS.Destination(remote_id,
                                RNS.Destination.OUT, RNS.Destination.SINGLE,
                                cmd.get("app_name", "link_req"))
                            link = RNS.Link(remote_dest)
                            link.identify(cmd.get("link_name", "test_link"))
                            # Poll until active with timeout
                            import time
                            deadline = time.monotonic() + cmd.get("timeout", 30.0)
                            active = False
                            while time.monotonic() < deadline:
                                if link.status == RNS.Link.ACTIVE:
                                    active = True
                                    break
                                time.sleep(0.1)
                            links.append(link)
                            link.set_packet_callback(packet_cb)
                            link.set_resource_callback(lambda r: True)
                            link.set_resource_concluded_callback(resource_cb)
                            link.resource_strategy = RNS.Link.ACCEPT_ALL
                            send({"op": "initiate_link", "status": "ok",
                                   "link_active": active,
                                   "link_hash": link.hash.hex() if hasattr(link, 'hash') else ""})
                except Exception as e:
                    with open("/tmp/hermes_crash.log", "a") as logf:
                        import traceback
                        traceback.print_exc(file=logf)
                    send({"op": "initiate_link", "status": "error",
                           "error": f"exception: {e}"})

            elif op == "send_over_link":
                if not links:
                    send({"op": "send_over_link", "status": "error", "error": "no links"})
                else:
                    data = bytes.fromhex(cmd["data_hex"])
                    l = links[-1]
                    pkt = RNS.Packet(l, data)
                    pkt.pack()
                    result = pkt.send()
                    if result is False:
                        send({"op": "send_over_link", "status": "error",
                               "error": "send returned False"})
                    else:
                        send({"op": "send_over_link", "status": "sent"})

            elif op == "send_data":
                if dest is None:
                    send({"op": "send_data", "status": "error", "error": "not announced"})
                else:
                    try:
                        data = bytes.fromhex(cmd["data_hex"])
                        pkt = RNS.Packet(dest, data)
                        pkt.send()
                        send({"op": "send_data", "status": "sent"})
                    except Exception as e:
                        send({"op": "send_data", "status": "error", "error": str(e)})

            elif op == "link_count":
                send({"op": "link_count", "count": len(links)})

            elif op == "recv_poll":
                msgs = list(received)
                received.clear()
                send({"op": "recv_poll", "messages": [m.hex() for m in msgs]})

            elif op == "stop":
                RNS.Transport.detach_interfaces()
                send({"op": "stop", "status": "ok"})
                running = False
                break

            # ── Hash opcodes ──
            elif op == "sha256":
                data = bytes.fromhex(cmd.get("data_hex", ""))
                send({"op": "sha256", "hash": hashlib.sha256(data).hexdigest()})

            elif op == "truncated_hash":
                data = bytes.fromhex(cmd.get("data_hex", ""))
                send({"op": "truncated_hash", "hash": _truncated_hash(data).hex()})

            elif op == "full_hash":
                data = bytes.fromhex(cmd.get("data_hex", ""))
                send({"op": "full_hash", "hash": _full_hash(data).hex()})

            elif op == "name_hash":
                app_name = cmd.get("app_name", "")
                aspects = cmd.get("aspects", [])
                send({"op": "name_hash", "hash": _name_hash(app_name, aspects).hex()})

            elif op == "hmac_sha256":
                key = bytes.fromhex(cmd.get("key_hex", ""))
                data = bytes.fromhex(cmd.get("data_hex", ""))
                h = hmac_mod.new(key, data, hashlib.sha256).digest()
                send({"op": "hmac_sha256", "hmac": h.hex()})

            # ── Identity/Key opcodes ──
            elif op == "identity_from_seed":
                try:
                    seed = bytes.fromhex(cmd.get("seed_hex", ""))
                    new_id = RNS.Identity()
                    new_id.load_private_key(seed)
                    pub = new_id.get_public_key()
                    ed_pub = pub[32:].hex() if len(pub) > 32 else pub.hex()
                    send({"op": "identity_from_seed", "status": "ok",
                           "hexhash": new_id.hexhash, "hash_hex": new_id.hash.hex(),
                           "public_key": pub.hex(), "identity_pub_key": ed_pub})
                except Exception as e:
                    send({"op": "identity_from_seed", "status": "error", "error": str(e)})

            elif op == "full_public_key":
                full = identity.get_public_key()
                send({"op": "full_public_key", "public_key": full.hex()})

            elif op == "sign":
                data = bytes.fromhex(cmd.get("data_hex", ""))
                sig = identity.sign(data)
                send({"op": "sign", "signature": sig.hex()})

            elif op == "verify":
                data = bytes.fromhex(cmd.get("data_hex", ""))
                sig = bytes.fromhex(cmd.get("signature", ""))
                pk = bytes.fromhex(cmd.get("public_key", ""))
                vid = RNS.Identity()
                try:
                    vid.load_public_key(pk)
                    valid = vid.validate(sig, data)
                except Exception:
                    valid = False
                send({"op": "verify", "valid": valid})

            elif op == "serialize_identity":
                pk = identity.get_public_key()
                sk = identity.get_private_key()
                send({"op": "serialize_identity", "status": "ok",
                       "identity_hex": sk.hex()})

            elif op == "deserialize_identity":
                sk = bytes.fromhex(cmd.get("identity_hex", ""))
                new_id = RNS.Identity()
                new_id.load_private_key(sk)
                pub = new_id.get_public_key()
                ed_pub = pub[32:].hex() if len(pub) > 32 else pub.hex()
                send({"op": "deserialize_identity", "status": "ok",
                       "hexhash": new_id.hexhash, "hash_hex": new_id.hash.hex(),
                       "public_key": pub.hex(), "identity_pub_key": ed_pub})

            elif op == "encrypt":
                data = bytes.fromhex(cmd.get("data_hex", ""))
                pk = bytes.fromhex(cmd.get("public_key", ""))
                remote = RNS.Identity()
                remote.load_public_key(pk)
                ct = remote.encrypt(data)
                send({"op": "encrypt", "ciphertext": ct.hex()})

            elif op == "decrypt":
                ct = bytes.fromhex(cmd.get("ciphertext_hex", ""))
                try:
                    pt = identity.decrypt(ct)
                    send({"op": "decrypt", "plaintext": pt.hex()})
                except Exception as e:
                    send({"op": "decrypt", "status": "error", "error": str(e)})

            # ── Destination opcodes ──
            elif op == "destination_hash":
                ih = bytes.fromhex(cmd.get("identity_hash", ""))
                app_name = cmd.get("app_name", "")
                aspects = cmd.get("aspects", [])
                dh = _destination_hash(ih, app_name, aspects)
                send({"op": "destination_hash", "dest_hash": dh.hex()})

            # ── Framing opcodes ──
            elif op == "hdlc_encode":
                data = bytes.fromhex(cmd.get("data_hex", ""))
                frame = _hdlc_encode(data)
                send({"op": "hdlc_encode", "frame_hex": frame.hex()})

            elif op == "hdlc_decode":
                frame = bytes.fromhex(cmd.get("frame_hex", ""))
                try:
                    data = _hdlc_decode(frame)
                    send({"op": "hdlc_decode", "data_hex": data.hex()})
                except ValueError as e:
                    send({"op": "hdlc_decode", "status": "error", "error": str(e)})

            elif op == "kiss_encode":
                data = bytes.fromhex(cmd.get("data_hex", ""))
                frame = _kiss_encode(data)
                send({"op": "kiss_encode", "frame_hex": frame.hex()})

            elif op == "kiss_decode":
                frame = bytes.fromhex(cmd.get("frame_hex", ""))
                try:
                    data = _kiss_decode(frame)
                    send({"op": "kiss_decode", "data_hex": data.hex()})
                except ValueError as e:
                    send({"op": "kiss_decode", "status": "error", "error": str(e)})

            # ── Packet opcodes ──
            elif op == "packet_flags":
                flags = _packet_flags(
                    header_type=cmd.get("header_type", 0),
                    dest_type=cmd.get("dest_type", 0),
                    context=cmd.get("context_flag", 0),
                    transport=cmd.get("transport_flag", 0),
                    packet_type=cmd.get("packet_type", 0),
                )
                send({"op": "packet_flags", "flags": flags, "hex": f"{flags:02x}"})

            elif op == "parse_flags":
                flags_val = cmd.get("flags", 0)
                if isinstance(flags_val, str):
                    flags_val = int(flags_val, 16)
                parsed = _parse_flags(flags_val)
                send({"op": "parse_flags", **parsed})

            # ── X25519 opcodes ──
            elif op == "x25519_generate":
                seed = bytes.fromhex(cmd.get("seed_hex", ""))
                if len(seed) != 32:
                    send({"op": "x25519_generate", "status": "error",
                           "error": f"seed must be 32 bytes, got {len(seed)}"})
                else:
                    try:
                        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
                        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
                        priv = X25519PrivateKey.from_private_bytes(seed)
                        pub = priv.public_key()
                        pub_bytes = pub.public_bytes(Encoding.Raw, PublicFormat.Raw)
                        send({"op": "x25519_generate", "status": "ok",
                               "public_key": pub_bytes.hex(),
                               "private_key": seed.hex()})
                    except Exception as e:
                        send({"op": "x25519_generate", "status": "error", "error": str(e)})

            # ── Ratchet opcodes ──
            elif op == "ratchet_derive":
                current = bytes.fromhex(cmd.get("ratchet_key_hex", ""))
                new_r = hashlib.sha256(current).digest()
                send({"op": "ratchet_derive", "ratchet_key_hex": new_r.hex()})

            elif op == "ratchet_id":
                pub_k = bytes.fromhex(cmd.get("public_key_hex", ""))
                rid = hashlib.sha256(pub_k).digest()[:16]
                send({"op": "ratchet_id", "ratchet_id_hex": rid.hex()})

            # ── Resource opcodes ──
            elif op == "resource_hashmap":
                data = bytes.fromhex(cmd.get("data_hex", ""))
                seg_size = cmd.get("segment_size", 4096)
                hashes = []
                for offset in range(0, len(data), seg_size):
                    seg = data[offset:offset + seg_size]
                    hashes.append(hashlib.sha256(seg).hexdigest())
                # Top hash = SHA-256 of concatenated segment hashes
                top = hashlib.sha256(
                    b"".join(bytes.fromhex(h) for h in hashes)
                ).hexdigest() if hashes else hashlib.sha256(b"").hexdigest()
                send({"op": "resource_hashmap",
                       "segment_hashes": hashes,
                       "top_hash": top})

            elif op == "resource_part_hash":
                data = bytes.fromhex(cmd.get("data_hex", ""))
                ph = hashlib.sha256(data).digest()[:16]
                send({"op": "resource_part_hash", "part_hash_hex": ph.hex()})

            # ── Resource transfer opcodes ──
            elif op == "send_resource":
                if not links:
                    send({"op": "send_resource", "status": "error",
                           "error": "no links available"})
                else:
                    data = bytes.fromhex(cmd.get("data_hex", ""))
                    try:
                        r = RNS.Resource(data, links[-1])
                        send({"op": "send_resource", "status": "sent",
                               "resource_hash": r.hash.hex() if r.hash else ""})
                    except Exception as e:
                        send({"op": "send_resource", "status": "error",
                               "error": str(e)})

            elif op == "recv_resource_poll":
                resources = list(received_resources)
                received_resources.clear()
                send({"op": "recv_resource_poll",
                       "resources": [r.hex() for r in resources]})

            # ── HKDF opcodes ──
            elif op == "hkdf_extract":
                salt = bytes.fromhex(cmd.get("salt_hex", ""))
                ikm = bytes.fromhex(cmd.get("ikm_hex", ""))
                prk = _hkdf_extract(salt, ikm)
                send({"op": "hkdf_extract", "prk_hex": prk.hex()})

            elif op == "hkdf_expand":
                prk = bytes.fromhex(cmd.get("prk_hex", ""))
                info = bytes.fromhex(cmd.get("info_hex", ""))
                length = cmd.get("length", 32)
                output = _hkdf_expand(prk, info, length)
                send({"op": "hkdf_expand", "output_hex": output.hex()})

            # ── Token encrypt/decrypt opcodes ──
            elif op == "token_encrypt":
                try:
                    plaintext = bytes.fromhex(cmd.get("plaintext_hex", ""))
                    key = bytes.fromhex(cmd.get("key_hex", ""))
                    if len(key) != 64:
                        send({"op": "token_encrypt", "status": "error",
                               "error": f"key must be 64 bytes, got {len(key)}"})
                    else:
                        ct = _token_encrypt(plaintext, key)
                        send({"op": "token_encrypt", "status": "ok",
                               "ciphertext_hex": ct.hex()})
                except Exception as e:
                    send({"op": "token_encrypt", "status": "error", "error": str(e)})

            elif op == "token_decrypt":
                try:
                    data = bytes.fromhex(cmd.get("ciphertext_hex", ""))
                    key = bytes.fromhex(cmd.get("key_hex", ""))
                    if len(key) != 64:
                        send({"op": "token_decrypt", "status": "error",
                               "error": f"key must be 64 bytes, got {len(key)}"})
                    else:
                        pt = _token_decrypt(data, key)
                        send({"op": "token_decrypt", "status": "ok",
                               "plaintext_hex": pt.hex()})
                except Exception as e:
                    send({"op": "token_decrypt", "status": "error", "error": str(e)})

            # ── ECDH opcodes ──
            elif op == "ecdh_shared":
                alice_sk = bytes.fromhex(cmd.get("alice_private_key", ""))
                bob_pk = bytes.fromhex(cmd.get("bob_public_key", ""))
                try:
                    shared = _ecdh_shared(alice_sk, bob_pk)
                    send({"op": "ecdh_shared", "shared_secret_hex": shared.hex()})
                except Exception as e:
                    send({"op": "ecdh_shared", "status": "error", "error": str(e)})

            # ── Packet pack/unpack opcodes ──
            elif op == "packet_pack":
                dh = bytes.fromhex(cmd.get("destination_hash", ""))
                payload = bytes.fromhex(cmd.get("payload", ""))
                tid_hex = cmd.get("transport_id", "")
                tid = bytes.fromhex(tid_hex) if tid_hex else None
                raw = _packet_pack(
                    header_type=cmd.get("header_type", 0),
                    dest_type=cmd.get("dest_type", 0),
                    context_flag=cmd.get("context_flag", 0),
                    transport_flag=cmd.get("transport_flag", 0),
                    packet_type=cmd.get("packet_type", 0),
                    destination_hash=dh,
                    payload=payload,
                    transport_id=tid,
                )
                send({"op": "packet_pack", "packet_hex": raw.hex()})

            elif op == "packet_unpack":
                try:
                    raw = bytes.fromhex(cmd.get("packet_hex", ""))
                    result = _packet_unpack(raw)
                    send({"op": "packet_unpack", "status": "ok", **result})
                except ValueError as e:
                    send({"op": "packet_unpack", "status": "error", "error": str(e)})

            else:
                send({"op": "unknown", "command": op})


if __name__ == "__main__":
    main()
