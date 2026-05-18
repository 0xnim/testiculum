"""
Language detection for testiculum daemon.

Auto-detects project type by inspecting files in the project root.
Returns language tag + suggested test command.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class LanguageInfo:
    """Detected language and corresponding test runner info."""
    language: str
    framework: str
    command: str
    adapter_name: str
    config_files: list[str] = field(default_factory=list)
    detections: list[str] = field(default_factory=list)


def detect_language(project_root: Path | str) -> LanguageInfo:
    """Detect the project language and return recommended test config.

    Checks are ordered by specificity — more specific markers take priority.
    Falls back to a best-effort guess based on file extensions.
    """
    root = Path(project_root) if isinstance(project_root, str) else project_root

    detections: list[str] = []
    candidates: list[LanguageInfo] = []

    # 1. Python / pytest
    has_pytest_ini = (root / "pytest.ini").exists()
    has_setup_cfg = (root / "setup.cfg").exists()
    has_tox_ini = (root / "tox.ini").exists()
    has_pyproject = (root / "pyproject.toml").exists()
    if has_pyproject:
        try:
            content = (root / "pyproject.toml").read_text()
            if "[tool.pytest" in content:
                detections.append("pyproject.toml [tool.pytest.ini_options]")
                has_pytest_ini = True
            if "[project]" in content and not has_pytest_ini:
                detections.append("pyproject.toml project (no pytest config)")
        except Exception:
            pass
    # Check for setup.py as a general Python indicator
    has_setup_py = (root / "setup.py").exists()

    if has_pytest_ini:
        detections.append("pytest.ini")
        candidates.append(LanguageInfo(
            language="python", framework="pytest",
            command="python3 -m pytest -v",
            adapter_name="python-pytest",
            config_files=["pytest.ini"],
            detections=list(detections),
        ))

    has_python_files = len(list(root.glob("**/*.py"))) > 0

    # 2. JavaScript / Jest
    has_package_json = (root / "package.json").exists()
    has_jest_config = False
    if has_package_json:
        try:
            pkg = json.loads((root / "package.json").read_text())
            all_deps = {
                **pkg.get("dependencies", {}),
                **pkg.get("devDependencies", {}),
            }
            if "jest" in all_deps:
                has_jest_config = True
                detections.append("package.json (jest dependency)")
            if "vitest" in all_deps:
                detections.append("package.json (vitest dependency)")
                candidates.append(LanguageInfo(
                    language="javascript", framework="vitest",
                    command="npx vitest run --reporter=verbose",
                    adapter_name="node-vitest",
                    config_files=["package.json"],
                    detections=list(detections),
                ))
            if "mocha" in all_deps:
                detections.append("package.json (mocha dependency)")
                candidates.append(LanguageInfo(
                    language="javascript", framework="mocha",
                    command="npx mocha --reporter spec",
                    adapter_name="node-mocha",
                    config_files=["package.json"],
                    detections=list(detections),
                ))
            if "ava" in all_deps:
                detections.append("package.json (ava)")
                candidates.append(LanguageInfo(
                    language="javascript", framework="ava",
                    command="npx ava",
                    adapter_name="node-ava",
                    config_files=["package.json"],
                    detections=list(detections),
                ))
        except (json.JSONDecodeError, KeyError):
            pass

    if has_jest_config:
        candidates.append(LanguageInfo(
            language="javascript", framework="jest",
            command="npx jest --verbose",
            adapter_name="node-jest",
            config_files=["package.json"],
            detections=list(detections),
        ))
    # Check for .js/.ts/.jsx/.tsx files as fallback JS indicator
    has_js_files = len(list(root.glob("**/*.{js,jsx,ts,tsx,mjs}"))) > 0

    # 3. Java / Maven + JUnit
    has_pom_xml = (root / "pom.xml").exists()
    if has_pom_xml:
        try:
            content = (root / "pom.xml").read_text()
            if "junit" in content.lower():
                detections.append("pom.xml (junit dependency)")
                candidates.append(LanguageInfo(
                    language="java", framework="maven-junit",
                    command="mvn test --batch-mode",
                    adapter_name="java-maven-junit",
                    config_files=["pom.xml"],
                    detections=list(detections),
                ))
            else:
                detections.append("pom.xml (no junit)")
                candidates.append(LanguageInfo(
                    language="java", framework="maven",
                    command="mvn test --batch-mode",
                    adapter_name="java-maven",
                    config_files=["pom.xml"],
                    detections=list(detections),
                ))
        except Exception:
            pass

    # 4. Gradle / JUnit
    has_gradle = (root / "build.gradle").exists() or (root / "build.gradle.kts").exists()
    if has_gradle:
        detections.append("build.gradle")
        candidates.append(LanguageInfo(
            language="java", framework="gradle-junit",
            command="gradle test",
            adapter_name="java-gradle-junit",
            config_files=["build.gradle"],
            detections=list(detections),
        ))

    # 5. Go
    has_go_mod = (root / "go.mod").exists()
    if has_go_mod:
        detections.append("go.mod")
        candidates.append(LanguageInfo(
            language="go", framework="go-test",
            command="go test ./... -v",
            adapter_name="go-test",
            config_files=["go.mod"],
            detections=list(detections),
        ))

    # 6. Rust
    has_cargo = (root / "Cargo.toml").exists()
    if has_cargo:
        detections.append("Cargo.toml")
        candidates.append(LanguageInfo(
            language="rust", framework="cargo-test",
            command="cargo test",
            adapter_name="rust-cargo-test",
            config_files=["Cargo.toml"],
            detections=list(detections),
        ))

    # Return first detection — most specific + first registered wins
    if candidates:
        best = candidates[0]
        best.detections = detections
        return best

    # Fallback: guess by file extension
    if has_setup_py or has_python_files or has_pyproject:
        return LanguageInfo(
            language="python", framework="pytest",
            command="python3 -m pytest -v",
            adapter_name="python-pytest",
            config_files=[],
            detections=detections + ["fallback: python files found"],
        )
    if has_js_files:
        return LanguageInfo(
            language="javascript", framework="jest",
            command="npx jest --verbose",
            adapter_name="node-jest",
            config_files=[],
            detections=detections + ["fallback: js/ts files found"],
        )

    return LanguageInfo(
        language="unknown", framework="unknown",
        command="echo 'No test framework detected'; exit 1",
        adapter_name="unknown",
        config_files=[],
        detections=detections + ["no recognizable project type"],
    )
