"""
parsers.factory — Parser factory and auto-registration.

Selects the right :class:`~parsers.base.OutputParser` for a given
language+framework pair, with fallback to heuristic detection from
the output text itself.

Usage::

    factory = ParserFactory()
    parser = factory.get_parser(language="python", framework="pytest")
    if parser:
        schema = parser.parse(stdout, stderr, exit_code, dur, timed_out)
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

# Lazy imports so the factory can be imported without loading every parser
_PARSER_MODULES = {
    "python-pytest": "parsers.pytest_parser:PytestParser",
    "node-jest": "parsers.jest_parser:JestParser",
    "node-vitest": "parsers.jest_parser:JestParser",
    "java-maven-junit": "parsers.maven_parser:MavenParser",
    "java-maven": "parsers.maven_parser:MavenParser",
    "java-gradle-junit": "parsers.maven_parser:MavenParser",
    "go-test": "parsers.go_parser:GoTestParser",
    "rust-cargo-test": "parsers.cargo_parser:CargoTestParser",
}

# Framework-to-adapter mapping (same keys as language_detector.LanguageInfo.adapter_name)
_FRAMEWORK_MAP = {
    # (language, framework) -> adapter_name
    ("python", "pytest"): "python-pytest",
    ("javascript", "jest"): "node-jest",
    ("javascript", "vitest"): "node-vitest",
    ("javascript", "mocha"): "node-jest",  # Jest-like output format
    ("javascript", "ava"): "node-jest",
    ("java", "maven-junit"): "java-maven-junit",
    ("java", "maven"): "java-maven",
    ("java", "gradle-junit"): "java-gradle-junit",
    ("go", "go-test"): "go-test",
    ("rust", "cargo-test"): "rust-cargo-test",
}


class ParserFactory:
    """Creates parsers by language/framework lookup or output heuristic.

    Caches parser instances (parsers are stateless).
    """

    def __init__(self) -> None:
        self._cache: dict[str, "OutputParser"] = {}

    def get_parser(self, language: str = "", framework: str = "",
                   stdout: str = "", stderr: str = "") -> Optional["OutputParser"]:
        """Select a parser by language/framework or fall back to output heuristics.

        Args:
            language: Detected language (e.g. ``"python"``).
            framework: Detected framework (e.g. ``"pytest"``).
            stdout: Raw stdout (used for heuristic fallback).
            stderr: Raw stderr (used for heuristic fallback).

        Returns:
            An ``OutputParser`` instance, or ``None`` if no parser matches.
        """
        # 1. Try exact language+framework lookup
        key = _FRAMEWORK_MAP.get((language, framework))
        if key and key in _PARSER_MODULES:
            parser = self._get_or_load(key)
            if parser:
                return parser

        # 2. Try framework-only lookup (handle unknown language but known framework)
        for (lang, fw), adapter_name in _FRAMEWORK_MAP.items():
            if fw == framework and lang == language:
                parser = self._get_or_load(adapter_name)
                if parser:
                    return parser

        # 3. Try adapter_name directly (if LanguageInfo provided adapter_name)
        if framework and framework in _PARSER_MODULES:
            parser = self._get_or_load(framework)
            if parser:
                return parser

        # 4. Heuristic: ask each parser if it can handle the output text
        for adapter_name in _PARSER_MODULES:
            parser = self._get_or_load(adapter_name)
            if parser and parser.can_parse(stdout, stderr, language, framework):
                return parser

        return None

    def list_parsers(self) -> list[str]:
        """Return available parser adapter names."""
        return list(_PARSER_MODULES.keys())

    def _get_or_load(self, key: str) -> Optional["OutputParser"]:
        """Get a cached parser or import and instantiate it."""
        if key in self._cache:
            return self._cache[key]

        entry = _PARSER_MODULES.get(key)
        if not entry:
            return None

        module_path, class_name = entry.split(":")
        try:
            import importlib
            module = importlib.import_module(module_path)
            cls = getattr(module, class_name)
            instance = cls() if isinstance(cls, type) else cls
            self._cache[key] = instance
            return instance
        except (ImportError, AttributeError) as e:
            return None


# ── Convenience ──────────────────────────────────────────────────────────────

_FACTORY: ParserFactory | None = None


def get_parser(language: str = "", framework: str = "",
               stdout: str = "", stderr: str = "") -> Optional["OutputParser"]:
    """Convenience: get a parser from the global singleton factory."""
    global _FACTORY
    if _FACTORY is None:
        _FACTORY = ParserFactory()
    return _FACTORY.get_parser(language=language, framework=framework,
                                stdout=stdout, stderr=stderr)
