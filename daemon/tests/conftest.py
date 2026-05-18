"""
Shared fixtures for testiculum daemon tests.
"""

from __future__ import annotations

from pathlib import Path

import pytest

PROJECTS_DIR = Path(__file__).resolve().parent.parent / "sample_projects"


@pytest.fixture
def python_sample() -> Path:
    return PROJECTS_DIR / "python-sample"


@pytest.fixture
def js_sample() -> Path:
    return PROJECTS_DIR / "javascript-sample"


@pytest.fixture
def java_sample() -> Path:
    return PROJECTS_DIR / "java-sample"
