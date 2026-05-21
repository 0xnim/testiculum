"""
Generic DaemonNode — speaks the standard JSON-line protocol over any transport.

This is the language-agnostic core: any daemon in any language that implements
the protocol (prints a "ready" message on stdout, reads JSON commands from
stdin, writes JSON responses to stdout) can be driven through DaemonNode.

The daemon's config and subprocess spawning are left to the plugin/creator —
DaemonNode only cares about the transport + identity fields.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable

from testiculum.nodes.base import BaseNode
from testiculum.transport import JsonLineTransport

logger = logging.getLogger(__name__)


class DaemonNode(BaseNode):
    """Generic node speaking the standard JSON-line protocol.

    Takes a transport (subprocess stdin/stdout, TCP, Unix socket) and
    optional callbacks for config writing and identity extraction.

    Config writer callback: called before start(), receives the node,
    and returns a dict of extra fields to merge into the identity.
    """

    def __init__(
        self,
        name: str,
        transport: JsonLineTransport,
        *,
        config_writer: Callable[["DaemonNode"], dict[str, Any] | None] | None = None,
        identity_data: dict[str, Any] | None = None,
    ):
        super().__init__(name)
        self._transport = transport
        self._config_writer = config_writer
        self._dest_hash_val: str | None = None
        self._identity_hex = ""
        self._identity_hash = ""
        self._pub_key: str | None = None
        self._full_pub_key: str = ""

        # Allow pre-populated identity (for tests / Docker nodes that parse identity before creating)
        if identity_data:
            self._identity_hex = identity_data.get("hexhash", "")
            self._identity_hash = identity_data.get("hash_hex", "")
            self._pub_key = identity_data.get("identity_pub_key", "")
            self._full_pub_key = identity_data.get("full_pub_key", "")

    # ── Transport access ──────────────────────────────────────────────────

    @property
    def transport(self) -> JsonLineTransport:
        return self._transport

    @property
    def endpoint(self) -> str:
        """Override in subclass or config writer if known statically."""
        return "127.0.0.1:0"

    @property
    def dest_hash(self) -> str | None:
        return self._dest_hash_val

    # ── Lifecycle ─────────────────────────────────────────────────────────

    async def start(self) -> None:
        """Await the daemon's \"ready\" message and extract identity."""
        # Run config writer if provided
        if self._config_writer:
            extra = self._config_writer(self)
            if extra:
                self._identity_hex = extra.get("hexhash", self._identity_hex or "")
                self._identity_hash = extra.get("hash_hex", self._identity_hash or "")
                self._pub_key = extra.get("identity_pub_key", self._pub_key or "")

        # Read ready message from transport
        ready = await self._transport.recv(timeout=30.0)
        op = ready.get("op", "")
        if op == "ready":
            self._identity_hex = ready.get("hexhash", self._identity_hex or "")
            self._identity_hash = ready.get("hash_hex", self._identity_hash or "")
            self._pub_key = ready.get("identity_pub_key", self._pub_key or "")
            self._full_pub_key = ready.get("full_pub_key", "")
        elif op == "identity":
            # Daemon sent identity instead of ready — also acceptable
            self._identity_hex = ready.get("hexhash", self._identity_hex or "")
            self._identity_hash = ready.get("hash_hex", self._identity_hash or "")
        else:
            logger.warning(
                "[%s] Unexpected first message: %s (expected 'ready')",
                self.name, op,
            )

        assert self._identity_hex, (
            f"Node '{self.name}' did not provide identity hexhash"
        )
        logger.info(
            "[%s] ready: identity=%s endpoint=%s",
            self.name, self._identity_hex, self.endpoint,
        )

    async def stop(self) -> None:
        """Send stop command and close transport."""
        try:
            await self._transport.send({"op": "stop"})
        except Exception:
            pass
        await self._transport.close()
        logger.info("[%s] stopped", self.name)

    # ── Base operations ──────────────────────────────────────────────────

    async def announce(self, app_name: str = "test") -> dict:
        resp = await self._transport.send_recv(
            {"op": "announce", "app_name": app_name},
        )
        if resp.get("op") == "announce":
            self._dest_hash_val = resp.get("dest_hash")
            self._last_app_name = app_name
        return resp

    async def seed_peer(self, peer) -> dict:
        cmd = {
            "op": "seed_peer",
            "target": peer.identity_hex,
            "endpoint": peer.endpoint,
        }
        pub = getattr(peer, "full_pub_key", None) or peer.pub_key
        if pub:
            cmd["pub_key"] = pub
        return await self._transport.send_recv(cmd)

    async def peer_count(self) -> int:
        resp = await self._transport.send_recv({"op": "peer_count"})
        return resp.get("count", 0)

    async def link_count(self) -> int:
        resp = await self._transport.send_recv({"op": "link_count"})
        return resp.get("count", 0)

    async def has_path(self, target_hex: str) -> bool:
        resp = await self._transport.send_recv({
            "op": "has_path", "target": target_hex,
        })
        return resp.get("result", False)

    async def initiate_link(self, target_hex: str, pub_key_hex: str = "", app_name: str = "", peer=None) -> dict:
        cmd = {"op": "initiate_link", "target": target_hex}
        if pub_key_hex:
            cmd["pub_key"] = pub_key_hex
        cmd["app_name"] = app_name or getattr(self, "_last_app_name", "test")
        return await self._transport.send_recv(cmd, timeout=120.0)

    async def send_over_link(self, data_hex: str) -> dict:
        return await self._transport.send_recv({
            "op": "send_over_link", "data_hex": data_hex,
        })

    async def recv_poll(self) -> list[str]:
        resp = await self._transport.send_recv({"op": "recv_poll"})
        return resp.get("messages", [])

    async def send_resource(self, data_hex: str) -> dict:
        return await self._transport.send_recv({
            "op": "send_resource", "data_hex": data_hex,
        }, timeout=60.0)

    async def recv_resource_poll(self) -> list[str]:
        resp = await self._transport.send_recv({"op": "recv_resource_poll"})
        return resp.get("resources", [])

    async def status(self) -> dict:
        return await self._transport.send_recv({"op": "status"})

    # ── Hash operations ──────────────────────────────────────────────────

    async def sha256(self, data_hex: str) -> str:
        resp = await self._transport.send_recv({"op": "sha256", "data_hex": data_hex})
        return resp.get("hash", "")

    async def full_hash(self, data_hex: str) -> str:
        resp = await self._transport.send_recv({"op": "full_hash", "data_hex": data_hex})
        return resp.get("hash", "")

    async def truncated_hash(self, data_hex: str) -> str:
        resp = await self._transport.send_recv({"op": "truncated_hash", "data_hex": data_hex})
        return resp.get("hash", "")

    async def name_hash(self, app_name: str, aspects: list[str] | None = None) -> str:
        cmd: dict[str, Any] = {"op": "name_hash", "app_name": app_name}
        if aspects:
            cmd["aspects"] = aspects
        resp = await self._transport.send_recv(cmd)
        return resp.get("hash", "")

    async def hmac_sha256(self, key_hex: str, data_hex: str) -> str:
        resp = await self._transport.send_recv({
            "op": "hmac_sha256", "key_hex": key_hex, "data_hex": data_hex,
        })
        return resp.get("hmac", "")

    # ── Identity/Key operations ──────────────────────────────────────────

    async def identity_from_seed(self, seed_hex: str) -> dict:
        resp = await self._transport.send_recv({
            "op": "identity_from_seed", "seed_hex": seed_hex,
        })
        return resp

    async def full_public_key(self) -> str:
        resp = await self._transport.send_recv({"op": "full_public_key"})
        return resp.get("public_key", "")

    async def sign(self, data_hex: str) -> str:
        resp = await self._transport.send_recv({"op": "sign", "data_hex": data_hex})
        return resp.get("signature", "")

    async def verify(self, data_hex: str, signature: str, public_key: str) -> bool:
        resp = await self._transport.send_recv({
            "op": "verify", "data_hex": data_hex, "signature": signature, "public_key": public_key,
        })
        return resp.get("valid", False)

    async def serialize_identity(self) -> str:
        resp = await self._transport.send_recv({"op": "serialize_identity"})
        return resp.get("identity_hex", "")

    async def deserialize_identity(self, identity_hex: str) -> dict:
        resp = await self._transport.send_recv({
            "op": "deserialize_identity", "identity_hex": identity_hex,
        })
        return resp

    async def encrypt(self, data_hex: str, public_key: str) -> str:
        resp = await self._transport.send_recv({
            "op": "encrypt", "data_hex": data_hex, "public_key": public_key,
        })
        return resp.get("ciphertext", "")

    async def decrypt(self, ciphertext_hex: str) -> dict:
        resp = await self._transport.send_recv({
            "op": "decrypt", "ciphertext_hex": ciphertext_hex,
        })
        return resp

    # ── Destination operations ───────────────────────────────────────────

    async def destination_hash(self, identity_hash: str, app_name: str, aspects: list[str] | None = None) -> str:
        cmd: dict[str, Any] = {"op": "destination_hash", "identity_hash": identity_hash, "app_name": app_name}
        if aspects:
            cmd["aspects"] = aspects
        resp = await self._transport.send_recv(cmd)
        return resp.get("dest_hash", "")

    # ── Framing operations ───────────────────────────────────────────────

    async def hdlc_encode(self, data_hex: str) -> str:
        resp = await self._transport.send_recv({"op": "hdlc_encode", "data_hex": data_hex})
        return resp.get("frame_hex", "")

    async def hdlc_decode(self, frame_hex: str) -> dict:
        resp = await self._transport.send_recv({"op": "hdlc_decode", "frame_hex": frame_hex})
        return resp

    async def kiss_encode(self, data_hex: str) -> str:
        resp = await self._transport.send_recv({"op": "kiss_encode", "data_hex": data_hex})
        return resp.get("frame_hex", "")

    async def kiss_decode(self, frame_hex: str) -> dict:
        resp = await self._transport.send_recv({"op": "kiss_decode", "frame_hex": frame_hex})
        return resp

    # ── Packet operations ────────────────────────────────────────────────

    async def packet_flags(
        self,
        header_type: int = 0, dest_type: int = 0,
        context_flag: int = 0, transport_flag: int = 0,
        packet_type: int = 0,
    ) -> dict:
        return await self._transport.send_recv({
            "op": "packet_flags",
            "header_type": header_type,
            "dest_type": dest_type,
            "context_flag": context_flag,
            "transport_flag": transport_flag,
            "packet_type": packet_type,
        })

    async def parse_flags(self, flags: int) -> dict:
        return await self._transport.send_recv({"op": "parse_flags", "flags": flags})

    async def packet_pack(
        self,
        header_type: int, dest_type: int,
        context_flag: int, transport_flag: int,
        packet_type: int,
        destination_hash: str, payload: str,
        transport_id: str = "",
    ) -> str:
        cmd: dict[str, Any] = {
            "op": "packet_pack",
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
        resp = await self._transport.send_recv(cmd)
        return resp.get("packet_hex", "")

    async def packet_unpack(self, packet_hex: str) -> dict:
        return await self._transport.send_recv({"op": "packet_unpack", "packet_hex": packet_hex})

    # ── X25519 / ECDH operations ─────────────────────────────────────────

    async def x25519_generate(self, seed_hex: str) -> dict:
        return await self._transport.send_recv({"op": "x25519_generate", "seed_hex": seed_hex})

    async def ecdh_shared(self, alice_private_key: str, bob_public_key: str) -> str:
        resp = await self._transport.send_recv({
            "op": "ecdh_shared",
            "alice_private_key": alice_private_key,
            "bob_public_key": bob_public_key,
        })
        return resp.get("shared_secret_hex", "")

    # ── HKDF operations ──────────────────────────────────────────────────

    async def hkdf_extract(self, salt_hex: str, ikm_hex: str) -> str:
        resp = await self._transport.send_recv({
            "op": "hkdf_extract", "salt_hex": salt_hex, "ikm_hex": ikm_hex,
        })
        return resp.get("prk_hex", "")

    async def hkdf_expand(self, prk_hex: str, info_hex: str, length: int = 32) -> str:
        resp = await self._transport.send_recv({
            "op": "hkdf_expand", "prk_hex": prk_hex, "info_hex": info_hex, "length": length,
        })
        return resp.get("output_hex", "")

    # ── Token AEAD operations ────────────────────────────────────────────

    async def token_encrypt(self, plaintext_hex: str, key_hex: str) -> dict:
        return await self._transport.send_recv({
            "op": "token_encrypt", "plaintext_hex": plaintext_hex, "key_hex": key_hex,
        })

    async def token_decrypt(self, ciphertext_hex: str, key_hex: str) -> dict:
        return await self._transport.send_recv({
            "op": "token_decrypt", "ciphertext_hex": ciphertext_hex, "key_hex": key_hex,
        })

    # ── Ratchet operations ───────────────────────────────────────────────

    async def ratchet_derive(self, ratchet_key_hex: str) -> str:
        resp = await self._transport.send_recv({
            "op": "ratchet_derive", "ratchet_key_hex": ratchet_key_hex,
        })
        return resp.get("ratchet_key_hex", "")

    async def ratchet_id(self, public_key_hex: str) -> str:
        resp = await self._transport.send_recv({
            "op": "ratchet_id", "public_key_hex": public_key_hex,
        })
        return resp.get("ratchet_id_hex", "")

    # ── Resource hash operations ─────────────────────────────────────────

    async def resource_hashmap(self, data_hex: str, segment_size: int = 4096) -> dict:
        return await self._transport.send_recv({
            "op": "resource_hashmap", "data_hex": data_hex, "segment_size": segment_size,
        })

    async def resource_part_hash(self, data_hex: str) -> str:
        resp = await self._transport.send_recv({
            "op": "resource_part_hash", "data_hex": data_hex,
        })
        return resp.get("part_hash_hex", "")


    # ── Announce table operations ────────────────────────────────────────

    async def announce_table_size(self) -> int:
        resp = await self._transport.send_recv({"op": "announce_table_size"})
        return resp.get("count", 0)

    async def send_data(self, data_hex: str) -> dict:
        return await self._transport.send_recv({
            "op": "send_data", "data_hex": data_hex,
        })
