from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import clips


@pytest.fixture(scope="session")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("clips")


@pytest.fixture(scope="session")
def good(folder: Path) -> Path:
    return clips.make(folder / "good.mp4")


@pytest.fixture(scope="session")
def bad(folder: Path) -> Path:
    """Six seconds with one mistake of every type."""
    return clips.make(folder / "bad.mp4", edit=clips.broken)


@pytest.fixture(autouse=True)
def fresh_cache() -> None:
    from glitchlens import core

    core._cache.clear()
