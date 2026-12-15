"""Checks that every Python test file is collected by `uv run pytest`, as CI runs it."""

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Folders that are not part of the project's code.
IGNORED = {".git", ".venv", "node_modules", "POC", "data"}


def test_every_test_file_is_under_testpaths() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    testpaths = [ROOT / p for p in config["tool"]["pytest"]["ini_options"]["testpaths"]]
    stray = sorted(
        str(path.relative_to(ROOT))
        for path in ROOT.rglob("test_*.py")
        if not IGNORED & set(path.relative_to(ROOT).parts)
        and not any(path.is_relative_to(p) for p in testpaths)
    )
    assert not stray, f"pytest never collects these files (see testpaths): {stray}"
