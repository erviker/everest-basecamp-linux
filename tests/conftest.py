"""Shared pytest fixtures for offscreen Qt 6 tests."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from everest_basecamp.daemon.service import HidrawTransport, TransportError

_QAPP: Any = None


@pytest.fixture(scope="session", autouse=True)
def _keep_qapp_alive() -> Any:
    """Keep a single QApplication alive for the whole test session under PySide6."""
    global _QAPP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QApplication
    except ImportError:
        yield None
        return
    if _QAPP is None:
        _QAPP = QApplication.instance() or QApplication([])
    yield _QAPP
    # Widgets that outlive the tests can crash the interpreter on exit
    for widget in _QAPP.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    _QAPP.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture(autouse=True)
def _isolate_from_host(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Keep tests away from the real keyboard, daemon socket, config and state."""
    base: Path = tmp_path_factory.mktemp("host")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(base / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(base / "state"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(base / "run"))

    def refuse(_self: HidrawTransport) -> None:
        raise TransportError("tests must not open the keyboard")

    monkeypatch.setattr(HidrawTransport, "open", refuse)
    return base
