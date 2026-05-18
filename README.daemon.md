# testiculum-daemon

**Run tests in any language without installing a runtime on your host.**

`testiculum-daemon` is a lightweight HTTP server that sits next to your Docker
socket and spawns language-specific test runner containers on demand. Send it a
project path or git URL; it auto-detects the framework (pytest, Jest, Maven,
Go test, Cargo, etc.), executes the tests in an isolated container, and returns
structured results.

---

## Quickstart

### Prerequisites

- Docker (any recent version)
- The testiculum-runner image (for executing tests)
- A project to test

### Step 1 — Build the daemon image

```bash
docker build -t testiculum-daemon:latest \
  -f /path/to/this/Dockerfile \
  /path/to/testiculum/daemon
```

The build context must be the `daemon/` directory containing `daemon.py`,
`test_runner.py`, `language_detector.py`, `project_config.py`, and
`requirements.txt`.

### Step 2 — Build the runner image

The daemon spawns test-execution containers from the `testiculum-runner` image,
which bundles Python 3, Node.js 22, Java 21 + Maven, and Go 1.22 runtimes:

```bash
docker build -t testiculum-runner:latest \
  -f /path/to/testiculum/daemon/Dockerfile.runner \
  /path/to/testiculum/daemon
```

> The runner image is ~1.2 GB (it ships multiple language runtimes). This is
> the **only** large image — the daemon itself stays under 200 MB.

### Step 3 — Start the daemon

```bash
docker run --rm -p 8080:8080 \
  -v /var/run/docker.sock:/var/run/docker.sock \
  testiculum-daemon:latest
```

Verify it's alive:

```bash
curl http://localhost:8080/api/v1/health
# → {"status":"ok","service":"testiculum-daemon","runner_image":"testiculum-runner:latest",...}
```

### Step 4 — Run a test suite

**Local project path:**

```bash
curl -X POST http://localhost:8080/api/v1/test \
  -H 'Content-Type: application/json' \
  -d '{"project": "/path/to/my-project"}'
```

> ⚠️ When the daemon runs inside Docker, volume mounts reference **host**
> paths. For local projects, either:
> - Mount the project into the daemon container at the same host path:
>   `-v /path/to/my-project:/path/to/my-project`
> - Use a git URL instead: `"project": "https://github.com/user/repo.git"`

**Remote git repo:**

```bash
curl -X POST http://localhost:8080/api/v1/test \
  -H 'Content-Type: application/json' \
  -d '{"project": "https://github.com/user/repo.git"}'
```

Using this repo's own tests as an example:

```bash
curl -X POST http://localhost:8080/api/v1/test \
  -H 'Content-Type: application/json' \
  -d '{"project": "https://github.com/nousresearch/testiculum.git"}'
```

### Step 5 — Read the results

```bash
curl http://localhost:8080/api/v1/test/<run_id>
```

Returns structured JSON with passed/failed/skipped counts, failure details,
duration, and full stdout/stderr logs.

---

## API

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/v1/health` | Health check |
| POST | `/api/v1/test` | Submit a test run |
| GET | `/api/v1/test` | List recent runs |
| GET | `/api/v1/test/{run_id}` | Get run status/results |
| DELETE | `/api/v1/test/{run_id}` | Cancel a queued or running test |
| POST | `/api/v1/gc` | Garbage-collect old completed runs |

### POST /api/v1/test — request body

```json
{
  "project": "/path/to/project",
  "command": "pytest -v --tb=short",
  "timeout": 300,
  "async": false,
  "environment": {"DB_URL": "sqlite:///test.db"},
  "workdir": "tests/"
}
```

All fields except `project` are optional. When `command` is omitted, the daemon
auto-detects the test framework from the project files.

When `async` is `true`, the daemon returns immediately with a `run_id` and you
poll `GET /api/v1/test/{run_id}` for the result.

---

## Using docker-compose

The included `docker-compose.yml` sets up both the daemon and a runner-builder
service. Start everything:

```bash
docker compose build --pull
docker compose up -d
```

The daemon listens on `localhost:8080`. The runner image is built automatically
as a one-shot service — run it explicitly with:

```bash
docker compose run --rm runner-builder
```

---

## Adding custom language runtimes

The default `testiculum-runner` ships with Python, Node.js, Java/Maven, and Go.
To extend it with additional runtimes (Rust, .NET, Elixir, etc.):

**Option A — Extend the runner image:**

Create a `Dockerfile.custom-runner`:

```dockerfile
FROM testiculum-runner:latest
RUN apt-get update && apt-get install -y --no-install-recommends rustc cargo
```

Build it and point the daemon at it:

```bash
docker build -t testiculum-runner-rust:latest -f Dockerfile.custom-runner .
docker run --rm -p 8080:8080 \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -e TESTICULUM_RUNNER_IMAGE=testiculum-runner-rust:latest \
  testiculum-daemon:latest
```

**Option B — Sidecar containers (docker-compose):**

For runtimes that conflict or need isolation, use shared volumes between the
project mount point and a dedicated language container (see comments in
`docker-compose.yml` for an example).

---

## Configuration

The daemon supports several configuration sources, in precedence order:

1. **Request body** — `command`, `timeout`, `environment`, `workdir` in the
   POST body
2. **Environment variables** — `TESTICULUM_*` vars on the daemon container:
   - `TESTICULUM_RUNNER_IMAGE` — override runner image (default:
     `testiculum-runner:latest`)
3. **Per-project config file** — `testiculum.yaml` (or `.yml`/`.json`) in the
   project root
4. **Auto-detection** — inspects project files for `pytest.ini`, `package.json`
   (with jest/vitest/mocha deps), `pom.xml`, `go.mod`, `Cargo.toml`, etc.

### Per-project config example (testiculum.yaml)

```yaml
test_command: "pytest -v --tb=short"
working_directory: "tests/"
environment:
  DB_URL: "sqlite:///test.db"
```

---

## Image size

The daemon image is built on `python:3.12-slim` (~120 MB base) with only
`git` and `ca-certificates` as additional system packages. Total size is
well under **200 MB**.

The runner image is intentionally larger (~1.2 GB) because it bundles
multiple language runtimes. This is a **runtime image** — it's pulled once
and reused for every test execution.

---

## Project structure

```
testiculum/
├── daemon/                        # Daemon source
│   ├── daemon.py                  # HTTP server (aiohttp)
│   ├── test_runner.py             # Docker container spawning + result parsing
│   ├── language_detector.py       # Auto-detect test framework from project files
│   ├── project_config.py          # Per-project config loader (YAML/JSON/env)
│   ├── requirements.txt           # Python dependencies
│   ├── Dockerfile                 # → testiculum-daemon image (under 200 MB)
│   ├── Dockerfile.runner          # → testiculum-runner image (multi-runtime)
│   └── tests/                     # Unit + integration tests
└── docs/
    └── config.md                  # Detailed config reference
```

---

## Troubleshooting

**Daemon won't start — "Cannot connect to Docker daemon"**
→ Ensure you mounted the Docker socket:
  `-v /var/run/docker.sock:/var/run/docker.sock`
→ On macOS, Docker Desktop must be running.

**Runner image not found**
→ Build the runner first:
  `docker build -t testiculum-runner:latest -f Dockerfile.runner .`
→ Or set a different image name with `TESTICULUM_RUNNER_IMAGE`.

**Local project path not found inside container**
→ When the daemon runs in Docker, mount the project at the same path:
  `-v /home/user/my-project:/home/user/my-project`
→ Or use a git URL instead of a local path.

**Tests time out**
→ Increase the timeout in the request body: `"timeout": 600`
→ Check the runner container for resource limits (default: 2 GB RAM, 256 pids).
