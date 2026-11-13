"""Checks the dependency rules between packages described in CLAUDE.md."""

import ast
import importlib
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "tutogen"

PACKAGES = [
    "scenario",
    "analysis",
    "generation",
    "editing",
    "pipeline",
    "interface",
    "evaluation",
]

# Package -> tutogen packages it must not import.
FORBIDDEN = {
    "scenario": set(PACKAGES) - {"scenario"},
    "analysis": {"generation", "editing", "pipeline", "interface"},
    "generation": {"editing", "pipeline", "interface"},
    "editing": {"analysis", "generation", "pipeline", "interface"},
}


def imported_tutogen_packages(path: Path) -> set[str]:
    """Returns the tutogen subpackages imported by a source file."""
    module_parts = path.relative_to(SRC.parent).with_suffix("").parts
    imported = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            candidates = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = ".".join(module_parts[: -node.level])
                base = f"{base}.{node.module}" if node.module else base
            else:
                base = node.module or ""
            candidates = [base, *(f"{base}.{alias.name}" for alias in node.names)]
        else:
            continue
        for candidate in candidates:
            parts = candidate.split(".")
            if parts[0] == "tutogen" and len(parts) > 1:
                imported.add(parts[1])
    return imported


@pytest.mark.parametrize("package", PACKAGES)
def test_package_imports(package: str) -> None:
    importlib.import_module(f"tutogen.{package}")


@pytest.mark.parametrize("package", sorted(FORBIDDEN))
def test_package_boundaries(package: str) -> None:
    for path in (SRC / package).rglob("*.py"):
        violations = imported_tutogen_packages(path) & FORBIDDEN[package]
        assert not violations, f"{path.relative_to(SRC)} imports {sorted(violations)}"
