# Per-Project Configuration

Projects can include a `testiculum.yaml` (or `testiculum.yml` or `testiculum.json`)
in their root to override auto-detected settings. The daemon discovers and applies
this config before each test run.

## Quick Example

```yaml
# testiculum.yaml
test_command: pytest -v --tb=short
working_directory: tests/
environment:
  DB_URL: sqlite:///test.db
  LOG_LEVEL: debug
language_runtimes:
  - python
```

## Configuration Fields

### `test_command`

Override the auto-detected test command. Supports placeholder substitution
for language and framework:

| Placeholder  | Resolves to                         |
|-------------|--------------------------------------|
| `{language}` | Detected language tag (`python`, `javascript`, `java`, etc.) |
| `{framework}`| Detected framework (`pytest`, `jest`, `junit`, etc.) |
| `{command}`  | Auto-detected default command        |

Example:
```yaml
test_command: echo "Testing {language}/{framework}" && {command}
```

### `working_directory`

Relative path inside the container to run tests from. Defaults to `/workspace`
(the project root mount). When set, tests only discover files within that
subdirectory.

Example:
```yaml
working_directory: tests/
```

### `environment`

Extra environment variables set inside the test container. Merged with any
environment variables passed via the API request (request env takes precedence).

```yaml
environment:
  CI: "true"
  PYTHONDONTWRITEBYTECODE: "1"
  LOG_LEVEL: debug
```

### `language_runtimes`

List of required language runtimes for validation. When specified, the daemon
validates that the runner image supports all listed runtimes. Reserved for
future multi-image support.

```yaml
language_runtimes:
  - python
  - node
  - java
```

## Environment Variable Overrides

Environment variables take precedence over the config file. Set them before
starting the daemon or in the daemon's environment:

| Env Var                          | Overrides             |
|----------------------------------|-----------------------|
| `TESTICULUM_TEST_COMMAND`        | `test_command`        |
| `TESTICULUM_WORKING_DIR`         | `working_directory`   |
| `TESTICULUM_ENVIRONMENT` (JSON)  | `environment` (merged)|
| `TESTICULUM_TIMEOUT`             | Per-run timeout       |

Example:
```bash
export TESTICULUM_TEST_COMMAND="pytest -x -v"
export TESTICULUM_ENVIRONMENT='{"CI":"true","DB":"sqlite:///test.db"}'
```

## Precedence (highest to lowest)

1. **Request body** fields (`command`, `workdir`, `environment`) in the HTTP API
2. **Environment variables** (`TESTICULUM_*`)
3. **Config file** (`testiculum.yaml` / `.yml` / `.json`)
4. **Auto-detection** (language detector)

## Resolution Order

Config file discovery checks in order:
1. `testiculum.yaml` (preferred)
2. `testiculum.yml`
3. `testiculum.json`

The first file found is used.
