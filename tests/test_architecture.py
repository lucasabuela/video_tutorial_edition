"""Checks the dependency rules described in CLAUDE.md."""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# Directory -> modules its code must not import.
FORBIDDEN = {
    "agent": {"backend"},
    "backend/api": {"agent", "backend.worker", "backend.rendering"},
    "backend/api/routes": {"backend.database", "sqlalchemy"},
    "backend/database": {
        "agent",
        "backend.api",
        "backend.rendering",
        "backend.services",
        "backend.worker",
        "fastapi",
        "starlette",
    },
    "backend/services": {"backend.api", "fastapi", "starlette"},
    # The editing scripts import it outside the backend's process (decision 0015).
    "backend/plan": {
        "agent",
        "backend.api",
        "backend.database",
        "backend.rendering",
        "backend.services",
        "backend.worker",
        "fastapi",
        "sqlalchemy",
        "starlette",
    },
}


def imported_modules(source: str, package: str) -> set[str]:
    """Returns the absolute names of the modules imported by a source file.

    `package` is the dotted name of the package containing the file.
    """
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = package.split(".")
                parent = ".".join(parts[: len(parts) - node.level + 1])
                base = f"{parent}.{base}" if base else parent
            imported.add(base)
            imported.update(f"{base}.{alias.name}" for alias in node.names)
    return imported


def violations(imported: set[str], forbidden: set[str]) -> set[str]:
    return {
        name
        for name in imported
        for module in forbidden
        if name == module or name.startswith(f"{module}.")
    }


@pytest.mark.parametrize("directory", sorted(FORBIDDEN))
def test_package_boundaries(directory: str) -> None:
    files = list((ROOT / directory).rglob("*.py"))
    assert files, f"no Python file in {directory}"
    for path in files:
        package = ".".join(path.relative_to(ROOT).parent.parts)
        found = violations(
            imported_modules(path.read_text(), package), FORBIDDEN[directory]
        )
        assert not found, f"{path.relative_to(ROOT)} imports {sorted(found)}"


@pytest.mark.parametrize(
    ("source", "package", "directory"),
    [
        ("import backend.api.main", "agent", "agent"),
        ("from backend import api", "agent.tools", "agent"),
        ("from agent import runtime", "backend.api", "backend/api"),
        ("from ..worker import run", "backend.api", "backend/api"),
        ("from .. import rendering", "backend.api", "backend/api"),
        ("from ..api import main", "backend.services", "backend/services"),
        ("from fastapi import Request", "backend.services", "backend/services"),
        ("from ...database import engine", "backend.api.routes", "backend/api/routes"),
        ("from sqlalchemy import select", "backend.api.routes", "backend/api/routes"),
        (
            "from ..services import media_service",
            "backend.database",
            "backend/database",
        ),
        ("from ..database import engine", "backend.plan", "backend/plan"),
        ("from sqlalchemy import select", "backend.plan", "backend/plan"),
    ],
)
def test_forbidden_imports_are_detected(
    source: str, package: str, directory: str
) -> None:
    assert violations(imported_modules(source, package), FORBIDDEN[directory])


def test_similar_names_are_allowed() -> None:
    imported = imported_modules("import agent_tools", "backend.api")
    assert not violations(imported, FORBIDDEN["backend/api"])
