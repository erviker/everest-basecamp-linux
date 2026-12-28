"""Tests for how key actions start programs."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from everest_basecamp.config.store import DockActionConfig
from everest_basecamp.daemon import actions

SCOPE = [
    "/bin/systemd-run",
    "--user",
    "--scope",
    "--quiet",
    "--collect",
    "--expand-environment=no",
    "--",
]


@pytest.fixture(name="started")
def _started(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    started: list[list[str]] = []
    monkeypatch.setattr(subprocess, "Popen", lambda args, **_kwargs: started.append(args))
    return started


def _install(monkeypatch: pytest.MonkeyPatch, *names: str) -> None:
    known = {name: f"/bin/{name}" for name in names}
    monkeypatch.setattr(
        actions.shutil, "which", lambda name: name if name in known.values() else known.get(name)
    )


@pytest.mark.parametrize(
    ("binding", "command"),
    [
        (DockActionConfig("command", "obs --scene 'My $HOME'"), ["obs", "--scene", "My $HOME"]),
        (DockActionConfig("url", "https://a.no"), ["/bin/xdg-open", "https://a.no"]),
    ],
)
@pytest.mark.parametrize(
    ("has_systemd_run", "has_manager"), [(True, True), (True, False), (False, True)]
)
def test_programs_start_in_their_own_scope_when_possible(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    started: list[list[str]],
    binding: DockActionConfig,
    command: list[str],
    has_systemd_run: bool,
    has_manager: bool,
) -> None:
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    if has_manager:
        (tmp_path / "systemd").mkdir()
        (tmp_path / "systemd" / "private").touch()
    _install(monkeypatch, "obs", "xdg-open", *(["systemd-run"] if has_systemd_run else []))

    assert actions.dispatch_action(binding) is True
    scoped = has_systemd_run and has_manager
    assert started == [[*SCOPE, *command] if scoped else command]


def test_missing_program_is_reported(
    monkeypatch: pytest.MonkeyPatch,
    started: list[list[str]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    _install(monkeypatch, "systemd-run")
    assert actions.dispatch_action(DockActionConfig("command", "nosuch")) is False
    assert started == []
    assert "nosuch was not found" in caplog.text
