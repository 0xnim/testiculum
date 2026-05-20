"""
Transport abstractions for the JSON-line daemon protocol.

Provides:
  - JsonLineTransport: speaks JSON-line over any reader/writer pair
  - stdinout_transport(): from an asyncio subprocess
  - tcp_transport(): from a TCP connection

All transports implement the same send/recv interface so DaemonNode
works identically regardless of transport.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

logger = logging.getLogger(__name__)


class JsonLineTransport:
    """Speaks JSON-line protocol over any asyncio reader/writer pair.

    Each call to send() writes one JSON line. Each call to recv() reads
    one JSON line. Lines are '\\n'-terminated.
    """

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        name: str = "transport",
    ):
        self._reader = reader
        self._writer = writer
        self._name = name

    async def send(self, command: dict[str, Any]) -> None:
        """Write a JSON command (one line)."""
        line = json.dumps(command) + "\n"
        self._writer.write(line.encode())
        await self._writer.drain()
        logger.debug("[%s] >> %s", self._name, command.get("op", command))

    async def recv(self, timeout: float = 15.0) -> dict[str, Any]:
        """Read one JSON response line, skipping non-JSON lines (e.g. startup logs)."""
        deadline = asyncio.get_event_loop().time() + timeout
        last_err: Exception | None = None
        while asyncio.get_event_loop().time() < deadline:
            raw = await asyncio.wait_for(self._reader.readline(), timeout=timeout)
            if not raw:
                raise ConnectionError(
                    f"[{self._name}] Connection closed (empty read)"
                )
            text = raw.decode().strip()
            if not text:
                continue
            try:
                resp = json.loads(text)
                logger.debug("[%s] << %s", self._name, resp.get("op", resp))
                return resp
            except json.JSONDecodeError:
                # Non-JSON line (startup log, etc.) — skip and continue
                logger.debug("[%s] skipping non-JSON: %s", self._name, text[:200])
                last_err = None
                continue
        raise TimeoutError(
            f"[{self._name}] No valid JSON response after {timeout}s. "
            f"Last error: {last_err}"
        )

    async def send_recv(
        self, command: dict[str, Any], timeout: float = 15.0
    ) -> dict[str, Any]:
        """Convenience: send then recv."""
        await self.send(command)
        return await self.recv(timeout=timeout)

    async def close(self) -> None:
        try:
            self._writer.close()
            await self._writer.wait_closed()
        except Exception:
            pass

    @property
    def is_closing(self) -> bool:
        return self._writer.is_closing()


# ── Transport factories ────────────────────────────────────────────────────


def stdinout_transport(
    process: asyncio.subprocess.Process,
    name: str = "subprocess",
) -> JsonLineTransport:
    """Create a transport from a subprocess stdin/stdout.

    The daemon reads JSON commands from stdin and writes responses to stdout.
    """
    assert process.stdin is not None, "Process has no stdin"
    assert process.stdout is not None, "Process has no stdout"
    writer_transport = process.stdin  # type: ignore[assignment]
    return JsonLineTransport(
        reader=process.stdout,
        writer=writer_transport,
        name=name,
    )


async def tcp_transport(
    host: str = "127.0.0.1",
    port: int = 0,
    name: str = "tcp",
    connect_timeout: float = 15.0,
) -> JsonLineTransport:
    """Connect to a daemon's TCP JSON-line API and return a transport."""
    deadline = asyncio.get_event_loop().time() + connect_timeout
    last_err: Exception | None = None
    while asyncio.get_event_loop().time() < deadline:
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port),
                timeout=2.0,
            )
            logger.info("[%s] TCP connected to %s:%d", name, host, port)
            return JsonLineTransport(
                reader=reader, writer=writer, name=name
            )
        except (OSError, asyncio.TimeoutError) as e:
            last_err = e
            await asyncio.sleep(0.3)
    raise ConnectionError(
        f"[{name}] Could not connect to {host}:{port} "
        f"after {connect_timeout}s: {last_err}"
    )


def unix_transport(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    name: str = "unix",
) -> JsonLineTransport:
    """Create a transport from a Unix socket connection."""
    return JsonLineTransport(reader=reader, writer=writer, name=name)
