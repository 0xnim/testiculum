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

    # ── Operations (all via protocol) ──────────────────────────────────────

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

    async def status(self) -> dict:
        return await self._transport.send_recv({"op": "status"})
