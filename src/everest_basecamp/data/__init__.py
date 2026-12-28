"""Bundled clean key layout and function code tables."""

from __future__ import annotations

import json
from importlib import resources
from typing import Any


def load_keymap(layout: str = "iso_no") -> list[dict[str, Any]]:
    """Load key definitions for ``iso_no`` or ``ansi`` layout."""
    filename = "keys_iso_no.json" if layout == "iso_no" else "keys_ansi.json"
    text = resources.files("everest_basecamp.data").joinpath(filename).read_text(encoding="utf-8")
    payload: dict[str, Any] = json.loads(text)
    keys: list[dict[str, Any]] = payload["keys"]
    return keys


def load_functions() -> dict[str, dict[str, int]]:
    """Load remap function code tables (media, mouse, profile, system, modifiers)."""
    text = (
        resources.files("everest_basecamp.data")
        .joinpath("functions.json")
        .read_text(encoding="utf-8")
    )
    data: dict[str, dict[str, int]] = json.loads(text)
    return data
