# Generic Test Execution Interface — Specification

> **Status:** Draft v1 — Adapter Contract
> **Context:** testiculum language-agnostic daemon (task `t_c7cd170a`)
> **Downstream consumers:** `t_a12338fc` (adapter refactoring), `t_e59e91fe` (daemon core)

## 1. Architecture Overview

The generic test execution interface decouples test orchestration from
language-specific test frameworks. Every language runtime gets an *adapter* that
wraps its native test runner behind a uniform contract. The adapter is the only
component that knows about pytest, Jest, JUnit, etc. — the daemon core speaks
only to the adapter.

```
┌──────────────┐     TestRequest     ┌─────────────────────┐
│   Daemon     │ ──────────────────▶  │  AdapterRegistry    │
│   (Rust/     │                     │  (finds the right    │
│    Python)   │                     │   adapter for this   │
│              │                     │   language/runtime)  │
│              │                     └────────┬────────────┘
│              │                              │
│              │                     ┌────────▼────────┐
│              │   TestConfig       │  TestAdapter    │
│              │ ◀───────────────── │  (trait/proto)  │
│              │                    │                 │
│              │   TestResult       │  ┌────────────┐ │
│              │ ─────────────────▶  │  │ PyAdapter  │ │
│              │                    │  ├────────────┤ │
│              │                    │  │ JSAdapter  │ │
│              │                    │  ├────────────┤ │
│              │                    │  │ JavaAdapter│ │
│              │                    │  └────────────┘ │
│              │                    └─────────────────┘
└──────────────┘
```

### 1.1 Design Principles

1. **Zero language-specific logic in the interface definition.** The trait/protocol
   uses only primitive types (strings, ints, maps, filesystem paths).
2. **Adapters are injectable and swappable.** They can be loaded dynamically at
   runtime via a registry — no compile-time coupling.
3. **Results are structured and deterministic.** Every run produces a
   `TestResult` with the same schema regardless of the underlying framework.
4. **Callers control the execution environment.** Config includes workdir, env,
   runtime paths, and timeout.

## 2. Data Structures

### 2.1 TestConfig

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `command` | `string` | yes | Shell command to invoke the test runner (e.g. `pytest`, `npx jest`, `mvn test`). May include flags/args. |
| `workdir` | `string` (path) | no | Working directory for the test run. If absent, uses current directory. |
| `environment` | `map<string, string>` | no | Extra environment variables merged before the test run. |
| `runtime_paths` | `map<string, string>` | no | Inject runtime binary locations (e.g. `python3`, `node`, `java`). Keys are logical names; adapters may override from this map. |
| `timeout_seconds` | `uint64` | no | Hard timeout per test run. Zero/none means no timeout (caller-managed). |
| `project_root` | `string` (path) | no | Project root directory. Defaults to `workdir` if unset. Used by adapters to locate config files (e.g. `pytest.ini`, `package.json`, `pom.xml`). |
| `extra_args` | `list<string>` | no | Additional arguments appended to the command (e.g. `-k` filter, `--test` selector). |

### 2.2 TestResult

| Field | Type | Description |
|-------|------|-------------|
| `passed` | `uint32` | Number of tests that passed. |
| `failed` | `uint32` | Number of tests that failed. |
| `skipped` | `uint32` | Number of tests that were skipped. |
| `errors` | `uint32` | Number of errors (errors vs failures is framework-dependent; when no distinction, sum into `failed`). |
| `total` | `uint32` | Total tests = `passed + failed + skipped + errors`. |
| `exit_code` | `int32` | Process exit code. 0 = no process-level failure. |
| `duration_ms` | `uint64` | Wall-clock duration of the test run in milliseconds. |
| `stdout_log` | `string` | Full stdout from the test runner (truncated to caller's max). |
| `stderr_log` | `string` | Full stderr from the test runner (truncated to caller's max). |
| `failures` | `list<TestFailure>` | Structured failure details (see below). Optional — may be empty for framework-agnostic parsers. |
| `timed_out` | `bool` | True if the run was killed by the timeout. |
| `error_message` | `string?` | If `timed_out` or process crashed before results, a human-readable error. |

#### TestFailure

| Field | Type | Description |
|-------|------|-------------|
| `name` | `string` | Test name / identifier. |
| `suite` | `string?` | Test suite or class name. |
| `message` | `string?` | Failure message / assertion error. |
| `traceback` | `string?` | Stack trace or failure details. |
| `file` | `string?` | Source file path (relative to project_root). |
| `line` | `uint32?` | Source line number. |

### 2.3 AdapterInfo

| Field | Type | Description |
|-------|------|-------------|
| `name` | `string` | Adapter identifier (e.g. `"python-pytest"`, `"node-jest"`). |
| `languages` | `list<string>` | Supported language tags (e.g. `["python"]`, `["javascript", "typescript"]`). |
| `version` | `string` | Adapter version (semver). |
| `project_requirements` | `list<string>` | What the target project must have (e.g. `["pytest.ini or pyproject.toml with pytest"]`, `["package.json"]`). |

## 3. Core Interface

### 3.1 Rust Trait

A single method, `run`, is all the adapter needs to implement:

```rust
/// Result of a single test run.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TestResult {
    pub passed: u32,
    pub failed: u32,
    pub skipped: u32,
    pub errors: u32,
    pub total: u32,
    pub exit_code: i32,
    pub duration_ms: u64,
    pub stdout_log: String,
    pub stderr_log: String,
    pub failures: Vec<TestFailure>,
    pub timed_out: bool,
    pub error_message: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TestFailure {
    pub name: String,
    pub suite: Option<String>,
    pub message: Option<String>,
    pub traceback: Option<String>,
    pub file: Option<String>,
    pub line: Option<u32>,
}

/// Configuration for a single test run.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TestConfig {
    pub command: String,
    pub workdir: Option<PathBuf>,
    pub environment: HashMap<String, String>,
    pub runtime_paths: HashMap<String, String>,
    pub timeout_seconds: Option<u64>,
    pub project_root: Option<PathBuf>,
    pub extra_args: Vec<String>,
}

/// Adapter metadata — used by the registry for discovery and selection.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AdapterInfo {
    pub name: String,
    pub languages: Vec<String>,
    pub version: String,
    pub project_requirements: Vec<String>,
}

/// The abstract test adapter interface.
///
/// Every language-specific adapter MUST implement this trait.
/// The daemon NEVER accesses language-specific functionality directly.
#[async_trait]
pub trait TestAdapter: Send + Sync {
    /// Return static metadata about this adapter.
    fn info(&self) -> AdapterInfo;

    /// Detect whether this adapter applies to the given project.
    ///
    /// This is how the AdapterRegistry selects the right adapter:
    /// it calls `can_handle` on each registered adapter until one
    /// returns `true`.
    fn can_handle(&self, project_root: &Path) -> bool;

    /// Run tests according to the provided config.
    ///
    /// Implementations SHOULD:
    ///   - Resolve runtime paths from `config.runtime_paths` (if provided).
    ///   - Apply `config.extra_args` to the underlying test command.
    ///   - Respect `config.timeout_seconds` and return `timed_out=true` if exceeded.
    ///
    /// Implementations MUST:
    ///   - Never throw framework-specific errors; always return `TestResult`.
    ///   - Capture both stdout and stderr.
    async fn run(&self, config: &TestConfig) -> TestResult;
}
```

### 3.2 Python Protocol

```python
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, Optional, runtime_checkable


@dataclass
class TestConfig:
    command: str
    workdir: Optional[Path] = None
    environment: dict[str, str] = field(default_factory=dict)
    runtime_paths: dict[str, str] = field(default_factory=dict)
    timeout_seconds: Optional[int] = None
    project_root: Optional[Path] = None
    extra_args: list[str] = field(default_factory=list)


@dataclass
class TestFailure:
    name: str
    suite: Optional[str] = None
    message: Optional[str] = None
    traceback: Optional[str] = None
    file: Optional[str] = None
    line: Optional[int] = None


@dataclass
class TestResult:
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    errors: int = 0
    total: int = 0
    exit_code: int = -1
    duration_ms: int = 0
    stdout_log: str = ""
    stderr_log: str = ""
    failures: list[TestFailure] = field(default_factory=list)
    timed_out: bool = False
    error_message: Optional[str] = None

    @property
    def success(self) -> bool:
        return self.exit_code == 0 and self.failed == 0 and self.errors == 0


@dataclass
class AdapterInfo:
    name: str
    languages: list[str]
    version: str
    project_requirements: list[str]


@runtime_checkable
class TestAdapter(Protocol):
    """Protocol for all language-specific test adapters."""

    def info(self) -> AdapterInfo:
        """Return static metadata about this adapter."""
        ...

    def can_handle(self, project_root: Path) -> bool:
        """Detect whether this adapter applies to the given project."""
        ...

    async def run(self, config: TestConfig) -> TestResult:
        """Execute tests according to config and return structured results."""
        ...
```

### 3.3 AdapterRegistry

The registry is a simple container that language-agnostic code uses to find
the right adapter for a project.

```python
class AdapterRegistry:
    """Discovers and selects TestAdapter implementations."""

    def __init__(self):
        self._adapters: list[TestAdapter] = []

    def register(self, adapter: TestAdapter) -> None:
        """Register a new adapter."""

    def register_from_module(self, module_path: str) -> None:
        """Dynamically load a Python module and register adapters found inside."""

    def select(self, project_root: Path) -> Optional[TestAdapter]:
        """Return the first adapter whose can_handle returns True."""

    def list_available(self) -> list[AdapterInfo]:
        """List all registered adapters and their metadata."""
```

```rust
pub struct AdapterRegistry {
    adapters: Vec<Box<dyn TestAdapter>>,
}

impl AdapterRegistry {
    pub fn new() -> Self { ... }

    pub fn register(&mut self, adapter: Box<dyn TestAdapter>) { ... }

    /// Load adapters from a dynamic library (.so / .dylib / .dll).
    /// Each library exports a `register_adapters(registry: &mut AdapterRegistry)` fn.
    pub fn register_library(&mut self, lib_path: &Path) -> Result<(), AdapterError> { ... }

    pub fn select(&self, project_root: &Path) -> Option<&dyn TestAdapter> { ... }

    pub fn list_available(&self) -> Vec<AdapterInfo> { ... }
}
```

## 4. Adapter Implementations (Outlined)

### 4.1 Python / pytest Adapter

```python
class PytestAdapter:
    """Adapter for Python projects using pytest."""

    def info(self) -> AdapterInfo:
        return AdapterInfo(
            name="python-pytest",
            languages=["python"],
            version="1.0.0",
            project_requirements=["pytest.ini or [tool.pytest] in pyproject.toml or setup.cfg"],
        )

    def can_handle(self, project_root: Path) -> bool:
        # Check for pytest config files
        indicators = ["pytest.ini", "setup.cfg", "tox.ini"]
        if (project_root / "pyproject.toml").exists():
            content = (project_root / "pyproject.toml").read_text()
            if "[tool.pytest" in content:
                return True
        return any((project_root / f).exists() for f in indicators)

    async def run(self, config: TestConfig) -> TestResult:
        # 1. Resolve python3 from runtime_paths or PATH
        python = config.runtime_paths.get("python3", "python3")

        # 2. Build command: python -m pytest [extra_args] --json-report
        import tempfile, json, subprocess, time
        report_file = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
        cmd = [python, "-m", "pytest", f"--json-report-file={report_file.name}"]
        cmd.extend(config.extra_args)

        # 3. Execute with timeout
        env = {**os.environ, **config.environment}
        start = time.monotonic()
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=config.workdir or config.project_root,
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=config.timeout_seconds
            )
        except asyncio.TimeoutError:
            proc.kill()
            return TestResult(
                timed_out=True,
                error_message=f"Test run timed out after {config.timeout_seconds}s",
            )

        # 4. Parse JSON report
        duration = int((time.monotonic() - start) * 1000)
        try:
            with open(report_file.name) as f:
                report = json.load(f)
            return TestResult(
                passed=report.get("passed", 0),
                failed=report.get("failed", 0),
                skipped=report.get("skipped", 0),
                errors=report.get("errors", 0),
                total=report.get("total", 0),
                exit_code=proc.returncode or 0,
                duration_ms=duration,
                stdout_log=stdout.decode(),
                stderr_log=stderr.decode(),
                failures=[
                    TestFailure(
                        name=t.get("nodeid", "unknown"),
                        message=t.get("call", {}).get("longrepr", ""),
                    )
                    for t in report.get("tests", [])
                    if t.get("outcome") in ("failed", "error")
                ],
            )
        except (json.JSONDecodeError, FileNotFoundError):
            return TestResult(
                exit_code=proc.returncode or -1,
                duration_ms=duration,
                stdout_log=stdout.decode(),
                stderr_log=stderr.decode(),
                error_message="Failed to parse pytest JSON report",
            )
        finally:
            Path(report_file.name).unlink(missing_ok=True)
```

### 4.2 JavaScript / Jest Adapter

```python
class JestAdapter:
    """Adapter for JavaScript/TypeScript projects using Jest."""

    def info(self) -> AdapterInfo:
        return AdapterInfo(
            name="node-jest",
            languages=["javascript", "typescript"],
            version="1.0.0",
            project_requirements=["package.json with jest config"],
        )

    def can_handle(self, project_root: Path) -> bool:
        pkg = project_root / "package.json"
        if not pkg.exists():
            return False
        try:
            data = json.loads(pkg.read_text())
            deps = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
            return "jest" in deps
        except (json.JSONDecodeError, KeyError):
            return False

    async def run(self, config: TestConfig) -> TestResult:
        npx = config.runtime_paths.get("npx", "npx")
        cmd = [npx, "jest", "--json", "--outputFile=jest-results.json"]
        cmd.extend(config.extra_args)

        env = {**os.environ, **config.environment}
        start = time.monotonic()

        proc = await asyncio.create_subprocess_exec(
            *cmd, cwd=config.workdir, env=env,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )

        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=config.timeout_seconds
            )
        except asyncio.TimeoutError:
            proc.kill()
            return TestResult(timed_out=True, error_message=f"Jest timed out after {config.timeout_seconds}s")

        duration = int((time.monotonic() - start) * 1000)
        results_path = Path(config.workdir or ".") / "jest-results.json"

        try:
            report = json.loads(results_path.read_text())
            num_failed = report.get("numFailedTests", 0)
            num_passed = report.get("numPassedTests", 0)
            num_skipped = report.get("numPendingTests", 0)
            return TestResult(
                passed=num_passed,
                failed=num_failed,
                skipped=num_skipped,
                total=num_passed + num_failed + num_skipped,
                exit_code=proc.returncode or 0,
                duration_ms=duration,
                stdout_log=stdout.decode(),
                stderr_log=stderr.decode(),
                failures=[
                    TestFailure(
                        name=t.get("fullName", "unknown"),
                        message=(
                            t.get("failureDetails", [{}])[0]
                            .get("message", "") if isinstance(t.get("failureDetails"), list) else t.get("failureDetails", "")
                        ),
                        file=t.get("file", ""),
                    )
                    for t in report.get("testResults", [])
                    for _ in t.get("assertionResults", [])
                    if t.get("status") == "failed"
                ],
            )
        except (json.JSONDecodeError, FileNotFoundError):
            return TestResult(
                exit_code=proc.returncode or -1,
                duration_ms=duration,
                stdout_log=stdout.decode(),
                stderr_log=stderr.decode(),
                error_message="Failed to parse Jest JSON output",
            )
        finally:
            results_path.unlink(missing_ok=True)
```

### 4.3 Java / JUnit (Maven) Adapter

```python
class MavenJUnitAdapter:
    """Adapter for JVM projects using Maven + JUnit."""

    def info(self) -> AdapterInfo:
        return AdapterInfo(
            name="java-maven-junit",
            languages=["java"],
            version="1.0.0",
            project_requirements=["pom.xml with junit dependency"],
        )

    def can_handle(self, project_root: Path) -> bool:
        pom = project_root / "pom.xml"
        return pom.exists() and "junit" in pom.read_text().lower()

    async def run(self, config: TestConfig) -> TestResult:
        mvn = config.runtime_paths.get("mvn", "mvn")
        cmd = [mvn, "test", "--batch-mode"]
        if config.extra_args:
            cmd.extend(config.extra_args)

        env = {**os.environ, **config.environment}
        start = time.monotonic()

        proc = await asyncio.create_subprocess_exec(
            *cmd, cwd=config.workdir or config.project_root, env=env,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )

        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=config.timeout_seconds
            )
        except asyncio.TimeoutError:
            proc.kill()
            return TestResult(timed_out=True, error_message=f"Maven timed out after {config.timeout_seconds}s")

        duration = int((time.monotonic() - start) * 1000)
        stdout_str = stdout.decode()
        stderr_str = stderr.decode()

        # Parse Maven/JUnit output for summary line: "Tests run: N, Failures: M, Errors: E, Skipped: S"
        import re
        summary_pattern = r"Tests run:\s*(\d+),\s*Failures:\s*(\d+),\s*Errors:\s*(\d+),\s*Skipped:\s*(\d+)"
        match = re.search(summary_pattern, stdout_str)

        if match:
            total = int(match.group(1))
            failures = int(match.group(2))
            errors = int(match.group(3))
            skipped = int(match.group(4))
            passed = total - failures - errors - skipped
            return TestResult(
                passed=passed,
                failed=failures,
                skipped=skipped,
                errors=errors,
                total=total,
                exit_code=proc.returncode or 0,
                duration_ms=duration,
                stdout_log=stdout_str,
                stderr_log=stderr_str,
                # JUnit doesn't produce structured per-test JSON by default
                # without surefire-report plugin; raw log is available
            )
        else:
            return TestResult(
                exit_code=proc.returncode or -1,
                duration_ms=duration,
                stdout_log=stdout_str,
                stderr_log=stderr_str,
                error_message=None if proc.returncode == 0 else "Could not parse Maven summary",
            )
```

## 5. Edge Cases & Error Handling

| Scenario | Expected Behavior |
|----------|------------------|
| **Binary not found** | Adapter returns `exit_code = -1`, `error_message` describing the missing runtime. |
| **Project has no tests** | Adapter returns `total = 0`, `passed = 0`, `failed = 0`. No crash. |
| **Timeout** | Adapter kills the subprocess, returns `TestResult` with `timed_out = true` and partial log output. |
| **Adapter can't detect a project** | `can_handle()` returns `false`. Registry tries the next adapter. |
| **Multiple adapters match** | First match wins (registry order is registration order). Adapters for more specific languages should be registered last to avoid false positives. |
| **Adapter crashes internally** | The adapter MUST catch all exceptions and return a `TestResult` with an `error_message`. The daemon must never crash because of an adapter bug. |
| **Extra args conflict** | If `extra_args` conflicts with adapter-internal flags (like `--json-report`), adapter should detect the conflict and warn via stderr rather than silently doubling. |
| **stdout/stderr too large** | Caller may truncate logs; adapter should structure output so failures are also in `failures` list. |

## 6. Adapter Writer's Guide

### Prerequisites

- The adapter must implement `TestAdapter` (or the Rust `TestAdapter` trait).
- The adapter must be stateless — multiple concurrent `run()` calls on the same
  adapter instance must be safe.
- The adapter should be self-contained: install nothing outside the project
  it's running in.

### Step-by-step

1. **Choose language.** Pick the runtime language for your adapter. Python is
   the reference implementation because testiculum is Python-based, but any
   language that can be loaded dynamically works.

2. **Implement `info()`.** Return accurate metadata so the registry can display
   available capabilities.

3. **Implement `can_handle()`.** This is the most important method for
   correctness — a false positive means the wrong adapter runs. Prefer detecting
   multiple markers (config files + dependency declarations + shebangs) over a
   single check.

4. **Implement `run()`.** The method body typically:
   - Resolve the test runner command (from `runtime_paths` or `PATH`).
   - Build the command line, appending `config.extra_args`.
   - Spawn a subprocess with `config.environment` merged over inherited env.
   - Set a wall-clock timer for `config.timeout_seconds`.
   - Stream / capture stdout and stderr.
   - Parse the test runner's output into `TestResult`.
   - Handle every path — including crashes, timeouts, and malformed output.

5. **Register the adapter.** In Python: `registry.register(MyAdapter())`.
   In Rust: `registry.register(Box::new(MyAdapter))`.

### Testing Your Adapter

Each adapter should ship unit tests that validate against a sample project:

| Test | What it checks |
|------|---------------|
| `test_can_handle_match` | `can_handle` returns `True` for a project with the expected config. |
| `test_can_handle_no_match` | `can_handle` returns `False` for an empty project. |
| `test_run_all_pass` | All tests pass; `TestResult.passed == total`. |
| `test_run_some_fail` | Some tests fail; `TestResult.failed > 0`. |
| `test_run_timeout` | A deliberately slow test triggers `timed_out = true`. |
| `test_run_missing_runtime` | `runtime_paths` points to a nonexistent binary; graceful error. |
| `test_run_extra_args` | Passing `-k test_name` filters correctly. |
| `test_result_idempotent` | Running twice with same config produces comparable results. |

## 7. Migration Path

### Phase 1 — Define (this task)
Spec + code stubs in place. Adapter trait/protocol accepted.

### Phase 2 — Isolate (upstream task `t_a12338fc`)
Extract current hardcoded node types into adapters that implement the interface.
The daemon core learns `AdapterRegistry.select()` instead of `if language == "python"`.

### Phase 3 — Containerize (upstream task `t_e59e91fe`)
Daemon wraps adapter invocation inside Docker containers. Adapters run inside
the container; results are serialized back as JSON over stdout.

### Phase 4 — Extend
Third-party adapter packages can be dropped into a `testiculum/adapters/`
directory and auto-discovered.

---

## Appendix: JSON Wire Format

For cross-process / Docker container communication, the interface is serialized
to JSON:

```json
{
  "config": {
    "command": "pytest",
    "workdir": "/app",
    "environment": {"CI": "true"},
    "runtime_paths": {"python3": "/usr/local/bin/python3"},
    "timeout_seconds": 300,
    "project_root": "/app",
    "extra_args": ["-x", "-v"]
  },
  "result": {
    "passed": 42,
    "failed": 1,
    "skipped": 3,
    "errors": 0,
    "total": 46,
    "exit_code": 1,
    "duration_ms": 12340,
    "stdout_log": "===== test session starts =====...",
    "stderr_log": "",
    "failures": [
      {
        "name": "tests/test_api.py::test_create_user",
        "suite": "tests.test_api",
        "message": "AssertionError: Expected 201, got 400",
        "traceback": "tests/test_api.py:42: in test_create_user\n    assert response.status_code == 201\nE   AssertionError: Expected 201, got 400",
        "file": "tests/test_api.py",
        "line": 42
      }
    ],
    "timed_out": false,
    "error_message": null
  }
}
```
