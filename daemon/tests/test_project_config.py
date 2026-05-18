"""
Unit tests for project_config module.

Tests cover: YAML parsing, JSON config, env var overrides,
placeholder formatting, and fallback behavior.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import pytest

from project_config import (
    CONFIG_FILE_NAMES,
    ProjectConfig,
    discover_config,
    format_command,
    load_project_config,
    _minimal_yaml_load,
)


class TestDiscoverConfig:
    """Verify config file discovery logic."""

    def test_no_config_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = discover_config(tmp)
            assert result is None

    def test_discovers_yaml(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "testiculum.yaml"
            path.write_text("test_command: pytest\n")
            result = discover_config(tmp)
            assert result == path

    def test_discovers_yml(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "testiculum.yml"
            path.write_text("test_command: pytest\n")
            result = discover_config(tmp)
            assert result == path

    def test_discovers_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "testiculum.json"
            path.write_text('{"test_command": "pytest"}\n')
            result = discover_config(tmp)
            assert result == path

    def test_yaml_preferred_over_yml(self):
        """When both .yaml and .yml exist, .yaml wins."""
        with tempfile.TemporaryDirectory() as tmp:
            yaml_path = Path(tmp) / "testiculum.yaml"
            yml_path = Path(tmp) / "testiculum.yml"
            yaml_path.write_text("test_command: from_yaml\n")
            yml_path.write_text("test_command: from_yml\n")
            result = discover_config(tmp)
            assert result == yaml_path

    def test_not_a_directory(self):
        with tempfile.NamedTemporaryFile() as f:
            result = discover_config(f.name)
            assert result is None


class TestMinimalYamlLoad:
    """Verify the fallback YAML parser handles our config subset."""

    def test_simple_key_value(self):
        content = "test_command: pytest -v\n"
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            f.write(content)
            path = Path(f.name)
        try:
            result = _minimal_yaml_load(path)
            assert result["test_command"] == "pytest -v"
        finally:
            path.unlink()

    def test_nested_map(self):
        content = """test_command: pytest
environment:
  DB_URL: sqlite:///test.db
  LOG_LEVEL: debug
"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            f.write(content)
            path = Path(f.name)
        try:
            result = _minimal_yaml_load(path)
            assert result["test_command"] == "pytest"
            assert result["environment"]["DB_URL"] == "sqlite:///test.db"
            assert result["environment"]["LOG_LEVEL"] == "debug"
        finally:
            path.unlink()

    def test_list_value(self):
        content = """language_runtimes:
  - python
  - node
  - java
"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            f.write(content)
            path = Path(f.name)
        try:
            result = _minimal_yaml_load(path)
            assert result["language_runtimes"] == ["python", "node", "java"]
        finally:
            path.unlink()

    def test_comments_ignored(self):
        content = """# This is a comment
test_command: pytest  # inline comment
language_runtimes:
  - python
"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            f.write(content)
            path = Path(f.name)
        try:
            result = _minimal_yaml_load(path)
            assert result["test_command"] == "pytest"
            assert "language_runtimes" in result
        finally:
            path.unlink()

    def test_empty_file(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            f.write("")
            path = Path(f.name)
        try:
            result = _minimal_yaml_load(path)
            assert result == {}
        finally:
            path.unlink()

    def test_boolean_values(self):
        content = "verbose: true\ndebug: false\n"
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            f.write(content)
            path = Path(f.name)
        try:
            result = _minimal_yaml_load(path)
            assert result["verbose"] is True
            assert result["debug"] is False
        finally:
            path.unlink()


class TestLoadProjectConfig:
    """Verify full config loading pipeline."""

    def test_empty_dir_returns_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = load_project_config(tmp, apply_env_overrides_flag=False)
            assert config.test_command is None
            assert config.working_directory is None
            assert config.environment == {}
            assert config.language_runtimes == []

    def test_loads_yaml_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "testiculum.yaml"
            path.write_text(
                "test_command: npx jest --verbose\n"
                "working_directory: tests/\n"
                "environment:\n"
                "  NODE_ENV: test\n"
                "language_runtimes:\n"
                "  - node\n"
            )
            config = load_project_config(tmp, apply_env_overrides_flag=False)
            assert config.test_command == "npx jest --verbose"
            assert config.working_directory == "tests/"
            assert config.language_runtimes == ["node"]

    def test_loads_json_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = {
                "test_command": "mvn test",
                "working_directory": ".",
                "environment": {"MAVEN_OPTS": "-Xmx512m"},
                "language_runtimes": ["java"],
            }
            path = Path(tmp) / "testiculum.json"
            path.write_text(json.dumps(data))
            config = load_project_config(tmp, apply_env_overrides_flag=False)
            assert config.test_command == "mvn test"
            assert config.working_directory == "."
            assert config.environment == {"MAVEN_OPTS": "-Xmx512m"}
            assert config.language_runtimes == ["java"]

    def test_env_override_test_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "testiculum.yaml"
            path.write_text("test_command: original_command\n")
            os.environ["TESTICULUM_TEST_COMMAND"] = "overridden_command"
            try:
                config = load_project_config(tmp, apply_env_overrides_flag=True)
                assert config.test_command == "overridden_command"
            finally:
                del os.environ["TESTICULUM_TEST_COMMAND"]

    def test_env_override_working_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "testiculum.yaml"
            path.write_text("working_directory: src/\n")
            os.environ["TESTICULUM_WORKING_DIR"] = "overridden/"
            try:
                config = load_project_config(tmp, apply_env_overrides_flag=True)
                assert config.working_directory == "overridden/"
            finally:
                del os.environ["TESTICULUM_WORKING_DIR"]

    def test_env_override_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "testiculum.yaml"
            path.write_text(
                "environment:\n"
                "  BASE_VAR: from_config\n"
                "  KEEP_ME: preserved\n"
            )
            os.environ["TESTICULUM_ENVIRONMENT"] = json.dumps({
                "OVERRIDE": "from_env",
                "BASE_VAR": "overridden",
            })
            try:
                config = load_project_config(tmp, apply_env_overrides_flag=True)
                assert config.environment["KEEP_ME"] == "preserved"
                assert config.environment["BASE_VAR"] == "overridden"
                assert config.environment["OVERRIDE"] == "from_env"
            finally:
                del os.environ["TESTICULUM_ENVIRONMENT"]

    def test_env_override_disabled(self):
        """When apply_env_overrides_flag=False, env vars are ignored."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "testiculum.yaml"
            path.write_text("test_command: from_file\n")
            os.environ["TESTICULUM_TEST_COMMAND"] = "from_env"
            try:
                config = load_project_config(tmp, apply_env_overrides_flag=False)
                assert config.test_command == "from_file"
            finally:
                del os.environ["TESTICULUM_TEST_COMMAND"]

    def test_missing_env_vars_ignored(self):
        """No crash when env vars are not set."""
        with tempfile.TemporaryDirectory() as tmp:
            config = load_project_config(tmp, apply_env_overrides_flag=True)
            assert config.test_command is None

    def test_no_file_with_env_overrides(self):
        """Env vars work even without a config file."""
        os.environ["TESTICULUM_TEST_COMMAND"] = "env_only_test"
        os.environ["TESTICULUM_ENVIRONMENT"] = json.dumps({"ENV_ONLY": "yes"})
        try:
            with tempfile.TemporaryDirectory() as tmp:
                config = load_project_config(tmp, apply_env_overrides_flag=True)
                assert config.test_command == "env_only_test"
                assert config.environment == {"ENV_ONLY": "yes"}
        finally:
            del os.environ["TESTICULUM_TEST_COMMAND"]
            del os.environ["TESTICULUM_ENVIRONMENT"]


class TestFormatCommand:
    """Verify placeholder substitution in command templates."""

    def test_no_template(self):
        result = format_command(None, "pytest -v")
        assert result is None

    def test_no_placeholders(self):
        result = format_command("pytest", "auto-command")
        assert result == "pytest"

    def test_language_placeholder(self):
        result = format_command(
            "{language}: run tests", "auto", language="python"
        )
        assert result == "python: run tests"

    def test_framework_placeholder(self):
        result = format_command(
            "run with {framework}", "auto", framework="jest"
        )
        assert result == "run with jest"

    def test_command_placeholder(self):
        result = format_command(
            "exec: {command}", "pytest -v"
        )
        assert result == "exec: pytest -v"

    def test_all_placeholders(self):
        result = format_command(
            "{language}-{framework}: {command}",
            "python3 -m pytest -v",
            language="python",
            framework="pytest",
        )
        assert result == "python-pytest: python3 -m pytest -v"

    def test_same_command(self):
        """When template matches detected command, it's a no-op."""
        cmd = "pytest -v"
        result = format_command("{command}", cmd)
        assert result == cmd

    def test_unknown_values(self):
        """Defaults for missing values."""
        result = format_command(
            "{language}/{framework}", None
        )
        assert result == "unknown/unknown"


class TestProjectConfigDefaults:
    """Verify ProjectConfig default values."""

    def test_all_defaults(self):
        config = ProjectConfig()
        assert config.test_command is None
        assert config.working_directory is None
        assert config.environment == {}
        assert config.language_runtimes == []

    def test_explicit_values(self):
        config = ProjectConfig(
            test_command="pytest",
            working_directory="tests/",
            environment={"CI": "true"},
            language_runtimes=["python", "node"],
        )
        assert config.test_command == "pytest"
        assert config.working_directory == "tests/"
        assert config.environment == {"CI": "true"}
        assert config.language_runtimes == ["python", "node"]
