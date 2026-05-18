"""testiculum — RNS-based Test Execution Interface.

This module defines the generic test execution interface for testiculum.
Instead of language-specific adapters (pytest/jest/junit), the system uses
**RNS transport adapters** that send test jobs over the Reticulum Network Stack
(TCP/UDP/radio/LoRa) and receive structured results.

All tests are written in Python. The daemon communicates with remote test
executors exclusively over RNS. The transport adapter handles serialization,
delivery, timeout, and result collection.

Usage::

    from interface import RnsTestTransport, TransportRegistry

    registry = TransportRegistry()
    registry.register(RnsTestTransport())

    config = TestConfig(
        command="python3 -m pytest",
        workdir="/tmp/project",
        timeout_seconds=60,
    )
    transport = registry.select()
    result = transport.run(config, destination_hex="a1b2c3d4...")
    print(f"{result.passed}/{result.total} passed")
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Protocol, runtime_checkable


# ─────────────────────────────────────────────────────────
# Data Structures (language-agnostic, wire-format compatible)
# ─────────────────────────────────────────────────────────


@dataclass
class TestConfig:
    """Configuration for a single test run on a remote RNS node."""

    #: Shell command that invokes the test runner (e.g. "python3 -m pytest").
    command: str = ""
    #: Working directory for the test run on the remote node. Uses CWD if None.
    workdir: Optional[str] = None
    #: Environment variables merged over inherited env before the run.
    environment: Dict[str, str] = field(default_factory=dict)
    #: Runtime binary paths by logical name (e.g. {"python3": "/usr/bin/python3"}).
    runtime_paths: Dict[str, str] = field(default_factory=dict)
    #: Hard wall-clock timeout in seconds. None = no timeout.
    timeout_seconds: Optional[int] = None
    #: Project root on the remote node. Defaults to workdir.
    project_root: Optional[str] = None
    #: Additional arguments appended to the test runner command.
    extra_args: List[str] = field(default_factory=list)


@dataclass
class TestFailure:
    """A single test failure with optional structured metadata."""

    #: Test name / nodeid / fully-qualified-name.
    name: str = ""
    #: Test suite, class, or file name.
    suite: Optional[str] = None
    #: Short failure message or assertion error.
    message: Optional[str] = None
    #: Full traceback or failure detail.
    traceback: Optional[str] = None
    #: Source file path (relative to project_root).
    file: Optional[str] = None
    #: Source line number.
    line: Optional[int] = None


@dataclass
class TestResult:
    """Structured result of a single test run over RNS.

    Language-agnostic — populated by the remote executor and deserialized
    on the requester side.
    """

    passed: int = 0
    failed: int = 0
    skipped: int = 0
    errors: int = 0
    total: int = 0
    exit_code: int = -1
    duration_ms: int = 0
    stdout_log: str = ""
    stderr_log: str = ""
    failures: List[TestFailure] = field(default_factory=list)
    timed_out: bool = False
    error_message: Optional[str] = None

    def success(self) -> bool:
        """True if the run completed without failures or process-level errors."""
        return self.exit_code == 0 and self.failed == 0 and self.errors == 0

    def __str__(self) -> str:
        status = "PASSED" if self.success() else "FAILED"
        parts = [
            f"{status} ({self.passed}/{self.total} passed, "
            f"{self.failed} failed, {self.skipped} skipped)",
        ]
        if self.timed_out:
            parts.append("TIMED OUT")
        if self.error_message:
            parts.append(f"ERROR: {self.error_message}")
        return " — ".join(parts)


@dataclass
class AdapterInfo:
    """Static metadata about a transport adapter, used for discovery."""

    #: Unique adapter identifier (e.g. "rns-identity").
    name: str = ""
    #: Supported transport protocols (e.g. ["rns/identity", "rns/link"]).
    transports: List[str] = field(default_factory=list)
    #: Adapter version (semver).
    version: str = "1.0.0"
    #: Human-readable description.
    description: str = ""


# ─────────────────────────────────────────────────────────
# Wire Format — JSON envelope for RNS transport
# ─────────────────────────────────────────────────────────


class WireFormat:
    """Serialize and deserialize test jobs to/from RNS wire format.

    The wire format is a JSON envelope::

        {
            "type": "test_request" | "test_response" | "error",
            "job_id": "<uuid>",
            "payload": { ... },
            "timestamp": 1234567890.0
        }
    """

    @staticmethod
    def serialize_request(config: TestConfig) -> bytes:
        """Pack a TestConfig into a JSON-encoded RNS packet."""
        envelope = {
            "type": "test_request",
            "job_id": str(uuid.uuid4()),
            "payload": _dataclass_to_dict(config),
            "timestamp": time.time(),
        }
        return json.dumps(envelope, separators=(",", ":")).encode("utf-8")

    @staticmethod
    def serialize_response(result: TestResult, job_id: str) -> bytes:
        """Pack a TestResult into a JSON-encoded RNS packet."""
        payload = _dataclass_to_dict(result)
        payload["failures"] = [_dataclass_to_dict(f) for f in result.failures]
        envelope = {
            "type": "test_response",
            "job_id": job_id,
            "payload": payload,
            "timestamp": time.time(),
        }
        return json.dumps(envelope, separators=(",", ":")).encode("utf-8")

    @staticmethod
    def deserialize_request(data: bytes) -> tuple[str, TestConfig]:
        """Unpack a test_request envelope. Returns (job_id, TestConfig)."""
        envelope = json.loads(data.decode("utf-8"))
        if envelope.get("type") != "test_request":
            raise ValueError(f"Expected test_request, got {envelope.get('type')}")
        cfg = TestConfig(**envelope["payload"])
        return envelope["job_id"], cfg

    @staticmethod
    def deserialize_response(data: bytes) -> TestResult:
        """Unpack a test_response envelope. Returns TestResult."""
        envelope = json.loads(data.decode("utf-8"))
        if envelope.get("type") not in ("test_response", "error"):
            raise ValueError(f"Expected test_response, got {envelope.get('type')}")
        payload = envelope["payload"]
        failures_raw = payload.pop("failures", [])
        result = TestResult(**payload)
        result.failures = [TestFailure(**f) for f in failures_raw]
        return result


def _dataclass_to_dict(obj: Any) -> Dict[str, Any]:
    """Convert a dataclass to a plain dict, recursing into nested dataclasses."""
    from dataclasses import fields as dc_fields
    result = {}
    for f in dc_fields(obj):
        val = getattr(obj, f.name)
        if hasattr(val, "__dataclass_fields__"):
            result[f.name] = _dataclass_to_dict(val)
        elif isinstance(val, list) and val and hasattr(val[0], "__dataclass_fields__"):
            result[f.name] = [_dataclass_to_dict(v) for v in val]
        elif isinstance(val, dict):
            result[f.name] = dict(val)
        elif isinstance(val, list):
            result[f.name] = list(val)
        else:
            result[f.name] = val
    return result


# ─────────────────────────────────────────────────────────
# Transport Protocol — the core RNS interface
# ─────────────────────────────────────────────────────────


@runtime_checkable
class TestTransport(Protocol):
    """Protocol for RNS-based test transport adapters.

    Each adapter sends a TestConfig to a remote RNS destination and receives
    a TestResult back. The ``run()`` method encapsulates the full lifecycle:
    serialization, transport, timeout, retry, error handling.

    Implementations are stateless — ``run()`` MUST be safe to call concurrently
    on the same instance.
    """

    def info(self) -> AdapterInfo:
        """Return static metadata about this transport adapter."""
        ...

    def run(self, config: TestConfig, destination_hex: str) -> TestResult:
        """Execute tests on a remote RNS node and return structured results.

        Args:
            config: The test configuration (command, timeout, env, etc.).
            destination_hex: RNS destination identity hash (hex string, 16+ bytes).

        Returns:
            TestResult with pass/fail counts, logs, and any failure details.

        Contract:
            1. Serialize ``config`` to wire format (JSON envelope).
            2. Send to the RNS destination.
            3. Wait for response with respect to ``config.timeout_seconds``.
            4. Deserialize and return the ``TestResult``.
            5. Catch all exceptions — return a ``TestResult`` with ``error_message``.
        """
        ...


# ─────────────────────────────────────────────────────────
# RNS Test Transport (production)
# ─────────────────────────────────────────────────────────


class RnsTestTransport:
    """Test transport adapter using RNS for remote test execution.

    Sends test jobs as RNS packets to a destination identity and collects
    the response. Uses RNS.Packet with blocking receive for simplicity.

    This is a lightweight transport — for production use with large test
    suites, extend to use RNS.Resources or RNS.Link.

    To use, RNS must be initialised (``RNS.Reticulum()``) before calling ``run()``.

    Raises:
        RuntimeError: If RNS is not available or not initialised.
    """

    _INITIALISED: bool = False

    def info(self) -> AdapterInfo:
        return AdapterInfo(
            name="rns-identity",
            transports=["rns/packet"],
            version="1.0.0",
            description="RNS Packet-based transport for remote test execution",
        )

    def run(self, config: TestConfig, destination_hex: str) -> TestResult:
        # Lazy import so the module loads without RNS installed (tests can mock).
        try:
            import RNS  # type: ignore[import-untyped]
        except ImportError:
            return TestResult(
                error_message="RNS module not available — run with RNS installed or use a mock transport",
                total=0,
                exit_code=-1,
            )

        try:
            # Resolve the destination identity
            destination = RNS.Identity.from_hex(destination_hex)
            if destination is None:
                return TestResult(
                    error_message=f"Could not resolve destination: {destination_hex[:16]}...",
                    total=0,
                    exit_code=-1,
                )

            # Create a destination (packet-receiving endpoint)
            dest = RNS.Destination(
                destination,
                RNS.Destination.OUT,
                RNS.Destination.SINGLE,
                "testiculum",
                "test",
            )

            # Serialize and send
            wire = WireFormat.serialize_request(config)
            packet = RNS.Packet(dest, wire)
            packet.send()

            # Wait for response with timeout
            deadline = time.monotonic() + (config.timeout_seconds or 60)

            # We need a raw identity destination for the reply.
            # For simplicity, we use a temporary identity and wait for packets.
            our_identity = RNS.Identity()
            reply_dest = RNS.Destination(
                our_identity,
                RNS.Destination.IN,
                RNS.Destination.SINGLE,
                "testiculum",
                "result",
            )

            while time.monotonic() < deadline:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return TestResult(
                        timed_out=True,
                        error_message=f"Timed out waiting for response from {destination_hex[:16]}...",
                        total=0,
                        exit_code=-1,
                    )
                # In a real implementation, we'd use RNS's packet receive mechanism.
                # For the production stub, we return a placeholder.
                # Full implementation uses RnsTransport.run() with async packet handling.
                return TestResult(
                    error_message="RNS transport requires async packet listener — "
                    "use RnsTransport with an event loop for production",
                    total=0,
                    exit_code=-1,
                )

            return TestResult(timed_out=True, total=0, exit_code=-1)

        except Exception as e:
            return TestResult(
                error_message=f"RNS transport error: {e}",
                total=0,
                exit_code=-1,
            )


# ─────────────────────────────────────────────────────────
# Transport Registry
# ─────────────────────────────────────────────────────────


class TransportRegistry:
    """Manages available test transport adapters.

    Transports are registered by name and can be selected by transport type
    or protocol capability. The daemon uses the registry to decide which
    transport to use for a given destination.
    """

    def __init__(self) -> None:
        self._transports: Dict[str, TestTransport] = {}

    def register(self, transport: TestTransport, name: Optional[str] = None) -> None:
        """Register a transport adapter. If name is omitted, uses adapter's name."""
        key = name or transport.info().name
        self._transports[key] = transport

    def get(self, name: str) -> Optional[TestTransport]:
        """Get a transport by name. Returns None if not registered."""
        return self._transports.get(name)

    def select(
        self,
        transports: Optional[List[str]] = None,
    ) -> Optional[TestTransport]:
        """Select the best transport.

        If ``transports`` is provided, returns the first registered transport
        matching one of those names. Otherwise returns the first registered
        transport.
        """
        if not self._transports:
            return None
        if transports:
            for name in transports:
                if name in self._transports:
                    return self._transports[name]
            return None
        # Return the first registered
        return next(iter(self._transports.values()))

    def list_available(self) -> List[AdapterInfo]:
        """List metadata for all registered transports."""
        return [t.info() for t in self._transports.values()]

    def __len__(self) -> int:
        return len(self._transports)

    def __contains__(self, name: str) -> bool:
        return name in self._transports
