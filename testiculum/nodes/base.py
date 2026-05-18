"""Abstract base for all Reticulum node types in testiculum.

Each node wraps a process (subprocess or in-process thread) and provides
a uniform interface for identity, announce, link, and data operations.
"""

from __future__ import annotations
import abc
import asyncio
import logging

logger = logging.getLogger(__name__)


class BaseNode(abc.ABC):
    """Abstract test node — common interface for rsticulumd and rnsd."""

    def __init__(self, name: str):
        self.name = name
        self._identity_hex: str | None = None
        self._identity_hash: str | None = None
        self._pub_key: str | None = None

    # ── Lifecycle ────────────────────────────────────────────────────────

    @abc.abstractmethod
    async def start(self) -> None:
        """Spawn the node process and wait until it's ready."""

    @abc.abstractmethod
    async def stop(self) -> None:
        """Gracefully stop the node process and clean up."""

    async def restart(self) -> None:
        await self.stop()
        await self.start()

    # ── Identity ─────────────────────────────────────────────────────────

    @property
    def identity_hex(self) -> str:
        """32-char hex string (16-byte RNS identity hash)."""
        assert self._identity_hex, f"Node '{self.name}' not started yet"
        return self._identity_hex

    @property
    def identity_hash(self) -> bytes:
        """16-byte RNS identity hash."""
        return bytes.fromhex(self.identity_hex)

    @property
    def pub_key(self) -> str:
        """64-char hex string (32-byte Ed25519 public key)."""
        assert self._pub_key, f"Node '{self.name}' not started yet"
        return self._pub_key

    # ── Network ──────────────────────────────────────────────────────────

    @property
    @abc.abstractmethod
    def endpoint(self) -> str:
        """Network endpoint string like '127.0.0.1:4201'."""

    @property
    @abc.abstractmethod
    def dest_hash(self) -> str | None:
        """Destination hash hex string (for app-registered destinations)."""

    # ── Operations ───────────────────────────────────────────────────────

    @abc.abstractmethod
    async def announce(self, app_name: str = "test") -> dict:
        """Register and announce a destination. Returns response dict."""

    @abc.abstractmethod
    async def seed_peer(self, peer: "BaseNode") -> dict:
        """Inject peer information so this node knows a path to peer."""

    @abc.abstractmethod
    async def peer_count(self) -> int:
        """Number of known peers."""

    @abc.abstractmethod
    async def link_count(self) -> int:
        """Number of established links."""

    # ── State helpers ────────────────────────────────────────────────────

    async def wait_for(
        self,
        condition: str,
        target: int = 1,
        timeout: float = 30.0,
        interval: float = 0.5,
    ) -> None:
        """Poll until a numeric condition reaches target."""
        deadline = asyncio.get_event_loop().time() + timeout
        while asyncio.get_event_loop().time() < deadline:
            if condition == "peer":
                val = await self.peer_count()
            elif condition == "link":
                val = await self.link_count()
            else:
                raise ValueError(f"Unknown condition: {condition}")
            if val >= target:
                return
            await asyncio.sleep(interval)
        raise TimeoutError(
            f"Node '{self.name}': {condition} did not reach {target} "
            f"within {timeout}s (last value: {val})"
        )
