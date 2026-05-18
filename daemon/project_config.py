"""
Per-project configuration loader for testiculum daemon.

Projects can include a ``testiculum.yaml`` (or ``testiculum.yml``) in their
root to override auto-detected settings. Environment variables take precedence
over the config file.

Config file format (testiculum.yaml):
```yaml
# Test command to run. Placeholders:
#   {language}  — detected language tag (e.g. "python", "javascript")
#   {framework} — detected framework (e.g. "pytest", "jest")
#   {command}   — auto-detected default command
test_command: "pytest -v --tb=short"

# Working directory inside the container (relative to project root).
# If unset, defaults to /workspace (the project root mount point).
working_directory: "tests/"

# Extra environment variables to set inside the container.
environment:
  DB_URL: "sqlite:///test.db"
  LOG_LEVEL: "debug"

# Required language runtimes. When specified, the daemon validates that
# the runner image supports all listed runtimes.
language_runtimes:
  - python
  - node
```

Environment variable overrides (all optional):
  TESTICULUM_TEST_COMMAND    — overrides config's test_command
  TESTICULUM_WORKING_DIR     — overrides config's working_directory
  TESTICULUM_ENVIRONMENT     — JSON object, merged over config's environment
  TESTICULUM_LANGUAGE        — force a specific language (skips detection)
  TESTICULUM_TIMEOUT         — overrides the timeout value
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Config file names, checked in order
CONFIG_FILE_NAMES = ["testiculum.yaml", "testiculum.yml", "testiculum.json"]

# Env var prefix
ENV_PREFIX = "TESTICULUM_"


@dataclass
class ProjectConfig:
    """Per-project configuration loaded from testiculum.yaml/env vars.

    All fields are optional — unset fields mean "use auto-detection / defaults".
    """

    test_command: str | None = None
    """Override the test command. Supports {language}, {framework}, {command} placeholders."""

    working_directory: str | None = None
    """Relative working directory inside the container."""

    environment: dict[str, str] = field(default_factory=dict)
    """Extra environment variables merged into the container."""

    language_runtimes: list[str] = field(default_factory=list)
    """Required language runtimes for validation."""


def discover_config(project_root: str | Path) -> Path | None:
    """Find the config file in the project root.

    Checks ``testiculum.yaml``, ``testiculum.yml``, ``testiculum.json``
    in that order. Returns the first found path, or None.
    """
    root = Path(project_root)
    if not root.is_dir():
        return None

    for name in CONFIG_FILE_NAMES:
        path = root / name
        if path.is_file():
            logger.debug("Found project config: %s", path)
            return path

    logger.debug("No project config found in %s", root)
    return None


def _load_yaml(path: Path) -> dict[str, Any] | None:
    """Load a YAML file. Uses PyYAML if available, otherwise falls back to
    a minimal parser that handles the subset we need (flat maps, nested maps,
    lists)."""
    try:
        import yaml

        with open(path) as f:
            return yaml.safe_load(f) or {}
    except ImportError:
        pass

    # Minimal fallback for basic YAML parsing
    return _minimal_yaml_load(path)


def _minimal_yaml_load(path: Path) -> dict[str, Any]:
    """Minimal YAML parser for testiculum config files.

    Handles the subset of YAML we need:
    - Scalar key-value pairs (strings, numbers, booleans)
    - Nested maps (for environment:)
    - Lists (for language_runtimes:)
    - Comments (#)
    - Mixed content (scalars + nested maps at top level)
    """
    result: dict[str, Any] = {}
    # Stack of (dict_to_insert_into, indent)
    stack: list[tuple[dict[str, Any], int]] = [(result, -1)]
    # Track keys that started a list section (key -> list so far)
    pending_lists: dict[tuple[int, str], list] = {}

    with open(path) as f:
        lines = f.readlines()

    for line in lines:
        stripped = line.rstrip("\n").rstrip("\r")
        raw_stripped = stripped.strip()

        if not raw_stripped or raw_stripped.startswith("#"):
            continue

        indent = len(stripped) - len(stripped.lstrip())
        content = raw_stripped

        if "#" in content and not _is_quoted(content):
            comment_pos = _find_unquoted_hash(content)
            if comment_pos is not None:
                content = content[:comment_pos].strip()

        if not content:
            continue

        # Pop stack to correct nesting
        while len(stack) > 1 and indent <= stack[-1][1]:
            stack.pop()

        parent_dict, _ = stack[-1]

        # List item — accumulate
        if content.startswith("- "):
            item = _parse_yaml_scalar(content[2:].strip())
            # Find or create a list accumulator for this indent level
            pending_key = (id(parent_dict), indent)
            if pending_key not in pending_lists:
                pending_lists[pending_key] = []
            pending_lists[pending_key].append(item)
            continue

        # Non-list item: flush any pending list at this indent level
        pending_key = (id(parent_dict), indent)
        if pending_key in pending_lists:
            lst = pending_lists.pop(pending_key)
            # Assign list to most recently created key (empty dict placeholder)
            for k in list(parent_dict.keys()):
                if isinstance(parent_dict[k], dict) and not parent_dict[k]:
                    parent_dict[k] = lst
                    break

        # Key with inline value
        if ": " in content:
            key, value = content.split(": ", 1)
            parent_dict[key.strip()] = _parse_yaml_scalar(value.strip())
            continue

        # Key-only — create empty placeholder, push to stack
        if content.endswith(":"):
            key = content.rstrip(":").strip()
            child = {}
            parent_dict[key] = child
            stack.append((child, indent))
            continue

        # Bare value
        parent_dict[content] = content

    # Flush remaining pending lists
    for pending_key, lst in list(pending_lists.items()):
        for parent_dict in [result]:
            for k in list(parent_dict.keys()):
                if isinstance(parent_dict[k], dict) and not parent_dict[k]:
                    parent_dict[k] = lst
                    pending_lists.pop(pending_key, None)
                    break

    return result


def _is_quoted(text: str) -> bool:
    """Check if the entire text is quoted (single or double)."""
    text = text.strip()
    return (text.startswith('"') and text.endswith('"')) or \
           (text.startswith("'") and text.endswith("'"))


def _find_unquoted_hash(text: str) -> int | None:
    """Find the first # that is not inside single or double quotes."""
    in_single = in_double = False
    for i, ch in enumerate(text):
        if ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "'" and not in_double:
            in_single = not in_single
        elif ch == "#" and not in_single and not in_double:
            return i
    return None


def _parse_yaml_scalar(value: str) -> Any:
    """Parse a YAML scalar value."""
    if value.lower() == "true":
        return True
    if value.lower() == "false":
        return False
    if value.lower() == "null" or value.lower() == "~":
        return None
    # Try integer
    try:
        return int(value)
    except ValueError:
        pass
    # Try float
    try:
        return float(value)
    except ValueError:
        pass
    # Just a string
    return value


def _load_json(path: Path) -> dict[str, Any]:
    """Load a JSON config file."""
    with open(path) as f:
        return json.load(f)


def _apply_env_overrides(config: ProjectConfig) -> ProjectConfig:
    """Apply environment variable overrides to a config.

    Environment variables take precedence over file-based config.
    """
    env = os.environ

    if test_cmd := env.get(f"{ENV_PREFIX}TEST_COMMAND"):
        config.test_command = test_cmd
        logger.debug("Env override: test_command = %s", test_cmd)

    if workdir := env.get(f"{ENV_PREFIX}WORKING_DIR"):
        config.working_directory = workdir
        logger.debug("Env override: working_directory = %s", workdir)

    if env_json := env.get(f"{ENV_PREFIX}ENVIRONMENT"):
        try:
            overrides = json.loads(env_json)
            if isinstance(overrides, dict):
                config.environment.update(overrides)
                logger.debug(
                    "Env override: environment merged %d keys", len(overrides)
                )
        except json.JSONDecodeError:
            logger.warning(
                "Invalid TESTICULUM_ENVIRONMENT JSON: %s", env_json
            )

    return config


def load_project_config(
    project_root: str | Path,
    apply_env_overrides_flag: bool = True,
) -> ProjectConfig:
    """Load per-project configuration.

    1. Looks for testiculum.yaml/yml/json in the project root.
    2. Optionally applies environment variable overrides.
    3. Returns a ProjectConfig with defaults for unset fields.

    Args:
        project_root: Path to the project root directory.
        apply_env_overrides_flag: If True, env vars override file config.

    Returns:
        ProjectConfig populated from file + env overrides.
    """
    config = ProjectConfig()

    # Step 1: Load from config file
    config_path = discover_config(project_root)
    if config_path is not None:
        try:
            if config_path.suffix in (".yaml", ".yml"):
                raw = _load_yaml(config_path) or {}
            else:
                raw = _load_json(config_path)

            if raw.get("test_command"):
                config.test_command = str(raw["test_command"])
            if raw.get("working_directory"):
                config.working_directory = str(raw["working_directory"])
            if raw.get("environment"):
                config.environment = dict(raw["environment"])
            if raw.get("language_runtimes"):
                config.language_runtimes = list(raw["language_runtimes"])

            logger.info(
                "Loaded project config from %s: test_command=%s, "
                "workdir=%s, env_keys=%d, runtimes=%s",
                config_path,
                config.test_command,
                config.working_directory,
                len(config.environment),
                config.language_runtimes,
            )
        except Exception as e:
            logger.warning(
                "Failed to load project config %s: %s", config_path, e
            )

    # Step 2: Apply environment variable overrides
    if apply_env_overrides_flag:
        config = _apply_env_overrides(config)

    return config


def format_command(
    template: str | None,
    detected_command: str | None,
    language: str = "unknown",
    framework: str = "unknown",
) -> str | None:
    """Format a command template with language/framework placeholders.

    Supported placeholders:
      {language}  — detected language (e.g. "python")
      {framework} — detected framework (e.g. "pytest")
      {command}   — auto-detected default command

    Returns the formatted command, or None if no template given.
    """
    if template is None:
        return None

    return template.format(
        language=language,
        framework=framework,
        command=detected_command or "",
    )
