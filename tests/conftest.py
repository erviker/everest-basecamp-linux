"""Shared pytest fixtures for offscreen Qt 6 tests."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

_QAPP: Any = None


@pytest.fixture(scope="session", autouse=True)
def _keep_qapp_alive() -> Any:
    """Keep a single QApplication alive for the whole test session under PySide6."""
    global _QAPP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        yield None
        return
    if _QAPP is None:
        _QAPP = QApplication.instance() or QApplication([])
    yield _QAPP


@pytest.fixture(autouse=True)
def _isolated_xdg_dirs(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Keep every test away from the real config, state, and daemon socket."""
    base = tmp_path_factory.mktemp("xdg")
    for name in ("CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(base / name.lower()))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(base / "runtime"))
    return base
