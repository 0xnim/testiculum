"""
Docker-based node management for testiculum.

Each test node runs in its own container on a shared per-test Docker network.
Announce propagation works natively via Docker bridge broadcast (AutoInterface).

Lifecycle per test:
  1. docker network create testiculum-{test_id}
  2. docker run --rm --net testiculum-{test_id} --name {node_name} ...
  3. Attach stdin/stdout for JSON protocol
  4. Test runs
  5. docker rm -f {node_name} && docker network rm testiculum-{test_id}
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import threading
import uuid

import docker

logger = logging.getLogger(__name__)


class DockerClient:
    """Singleton docker client — connects once, reused across test runs."""

    _client: docker.DockerClient | None = None

    @classmethod
    def get(cls) -> docker.DockerClient:
        if cls._client is None:
            cls._client = docker.from_env()
        return cls._client


class DockerNode:
    """Base class: a container-based test node.

    Manages: network creation, container lifecycle, stdin/stdout JSON pipe.
    """

    def __init__(self, name: str, image: str):
        self.name = name
        self.image = image
        self._container: docker.models.containers.Container | None = None
        self._network_name: str | None = None
        self._identity_hex: str | None = None
        self._identity_hash: str | None = None
        self._pub_key: str | None = None
        self._dest_hash_val: str | None = None
        self._stdin_fd: int | None = None
        self._stdout_buffer: list[str] = []
        self._stdout_thread: threading.Thread | None = None
        self._config_dir: str | None = None

    @property
    def identity_hex(self) -> str:
        assert self._identity_hex, f"Node '{self.name}' not started"
        return self._identity_hex

    @property
    def identity_hash(self) -> bytes:
        return bytes.fromhex(self.identity_hex)

    @property
    def pub_key(self) -> str:
        assert self._pub_key, f"Node '{self.name}' not started"
        return self._pub_key

    @property
    def dest_hash(self) -> str | None:
        return self._dest_hash_val

    @classmethod
    def ensure_images(cls) -> None:
        """Ensure all required Docker images exist, building if needed."""
        client = DockerClient.get()
        needed = {
            "testiculum-rnsd": cls._build_rnsd_image,
            "testiculum-rsticulumd": cls._build_rsticulumd_image,
        }
        for image, builder in needed.items():
            try:
                client.images.get(image)
                logger.info("Image %s found", image)
            except docker.errors.ImageNotFound:
                logger.info("Building image %s...", image)
                builder(client)

    @staticmethod
    def _build_rnsd_image(client: docker.DockerClient) -> None:
        """Build the rnsd Docker image from the testiculum repo."""
        repo_root = os.path.expanduser("~/testiculum")
        client.images.build(
            path=repo_root,
            dockerfile="docker/Dockerfile.rnsd",
            tag="testiculum-rnsd",
            rm=True,
        )
        logger.info("Built testiculum-rnsd")

    @staticmethod
    def _build_rsticulumd_image(client: docker.DockerClient) -> None:
        """Build the rsticulumd Docker image from the rsticulum repo."""
        repo_root = os.path.expanduser("~/new_internet")
        client.images.build(
            path=repo_root,
            dockerfile="docker/Dockerfile.rsticulumd",
            tag="testiculum-rsticulumd",
            rm=True,
        )
        logger.info("Built testiculum-rsticulumd")

    # ── Container management ────────────────────────────────────────────

    async def start(
        self,
        entrypoint: list[str] | None = None,
        env: dict[str, str] | None = None,
        network_name: str | None = None,
    ) -> None:
        """Start the container and wait for it to be ready."""
        client = DockerClient.get()

        # Create network if not provided
        if network_name:
            self._network_name = network_name
        else:
            self._network_name = f"testiculum-net-{uuid.uuid4().hex[:8]}"
            try:
                client.networks.create(self._network_name, driver="bridge")
            except docker.errors.APIError as e:
                if "already exists" not in str(e):
                    raise

        # Create temp dir for config
        self._config_dir = tempfile.mkdtemp(prefix=f"testiculum-{self.name}-")

        # Mount config dir and run container
        binds = {self._config_dir: {"bind": "/config", "mode": "rw"}}
        ports = None  # No port exposure needed — internal network only

        self._container = client.containers.run(
            image=self.image,
            name=self.name,
            network=self._network_name,
            volumes=binds,
            detach=True,
            stdin_open=True,
            remove=True,  # auto-remove on stop
        )

        logger.info(
            "Container %s started (image=%s, net=%s)",
            self.name, self.image, self._network_name,
        )

    async def _read_stdout_line(self, timeout: float = 30.0) -> str | None:
        """Read one line from the container's stdout (blocking, with timeout)."""
        if not self._container:
            raise RuntimeError("Container not started")

        # Use asyncio-compatible polling via the docker SDK's attach
        # Actually docker-py's attach is synchronous — we use a thread
        import time
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                logs = self._container.logs(stdout=True, stderr=False, tail=1)
                if logs:
                    line = logs.decode().strip()
                    if line:
                        return line
            except Exception:
                pass
            await asyncio.sleep(0.1)
        return None

    async def stop(self) -> None:
        """Stop and remove the container."""
        if self._container:
            try:
                self._container.stop(timeout=5)
            except Exception:
                self._container.kill()
            self._container = None

        # Clean up temp dir
        if self._config_dir and os.path.exists(self._config_dir):
            import shutil
            shutil.rmtree(self._config_dir, ignore_errors=True)
            self._config_dir = None
