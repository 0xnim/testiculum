"""
Async JSON-line TCP client for the rsticulumd daemon API.

The daemon listens on a TCP socket. Each command is a JSON object followed
by a newline. Each response is a JSON object followed by a newline.
"""

import json
import asyncio
import logging

logger = logging.getLogger(__name__)


class ApiError(Exception):
    """Raised when the daemon returns an error response."""


class DaemonApiClient:
    """Persistent JSON-line TCP connection to an rsticulumd daemon."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0):
        self.host = host
        self.port = port
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None

    async def connect(self, timeout: float = 15.0) -> None:
        """Connect to the daemon API with retry and backoff."""
        deadline = asyncio.get_event_loop().time() + timeout
        last_err = None
        while asyncio.get_event_loop().time() < deadline:
            try:
                self._reader, self._writer = await asyncio.wait_for(
                    asyncio.open_connection(self.host, self.port),
                    timeout=2.0,
                )
                logger.info("API connected to %s:%d", self.host, self.port)
                return
            except (OSError, asyncio.TimeoutError) as e:
                last_err = e
                await asyncio.sleep(0.3)
        raise ConnectionError(
            f"Could not connect to {self.host}:{self.port} after {timeout}s: {last_err}"
        )

    async def close(self) -> None:
        if self._writer:
            self._writer.close()
            await self._writer.wait_closed()
            self._reader = None
            self._writer = None

    async def cmd(self, command: dict, timeout: float = 10.0) -> dict:
        """Send a JSON command and return the parsed JSON response."""
        if not self._writer:
            raise RuntimeError("Not connected — call connect() first")

        line = json.dumps(command) + "\n"
        self._writer.write(line.encode())
        await self._writer.drain()

        raw = await asyncio.wait_for(self._reader.readline(), timeout=timeout)
        if not raw:
            raise ConnectionError("Connection closed by daemon")

        resp = json.loads(raw.decode())
        logger.debug("API << %s", resp)
        return resp

    async def status(self) -> dict:
        return await self.cmd({"cmd": "status"})

    async def seed_peer(
        self, dest: str, key: str, endpoint: str
    ) -> dict:
        return await self.cmd({
            "cmd": "seed_peer",
            "dest": dest,
            "key": key,
            "endpoint": endpoint,
        })

    async def initiate_link(self, dest: str, dest_hash: str | None = None) -> dict:
        cmd: dict[str, str] = {"cmd": "connect", "dest": dest}
        if dest_hash:
            cmd["dest_hash"] = dest_hash
        return await self.cmd(cmd)

    async def send(self, dest: str, data_hex: str) -> dict:
        return await self.cmd({
            "cmd": "send",
            "dest": dest,
            "data": data_hex,
        })
