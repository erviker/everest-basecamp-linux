"""Tests that macro text and chords hit the keys that type each character."""

from __future__ import annotations

import os

import pytest

from everest_basecamp.ai.hooks import parse_action_plan
from everest_basecamp.ai.macro_dsl import (
    compile_macro_sequence,
    resolve_key_entry,
    text_to_macro_steps,
)
from everest_basecamp.data import load_keymap

SHIFT = "Shift Left"
ALTGR = "Alt Gr"

NORWEGIAN = {
    '!"#¤%&/()=': [(SHIFT, digit) for digit in "1234567890"],
    "@£${[]}": [(ALTGR, digit) for digit in "2347890"],
    "1234567890": [(digit,) for digit in "1234567890"],
    "+?§|": [("+",), (SHIFT, "+"), (SHIFT, "§"), ("§",)],
    "<>,;.:-_'*": [
        ("<",),
        (SHIFT, "<"),
        ("Comma",),
        (SHIFT, "Comma"),
        ("Period",),
        (SHIFT, "Period"),
        ("-",),
        (SHIFT, "-"),
        ("'",),
        (SHIFT, "'"),
    ],
    "aAåÆ€ ": [("A",), (SHIFT, "A"), ("Å",), (SHIFT, "Æ"), (ALTGR, "E"), ("Mellomrom",)],
}
AMERICAN = {
    "!@#$%^&*()": [(SHIFT, digit) for digit in "1234567890"],
    "-_=+": [("Minus",), (SHIFT, "Minus"), ("Equal",), (SHIFT, "Equal")],
    "[{]}": [
        ("Bracket Left",),
        (SHIFT, "Bracket Left"),
        ("Bracket Right",),
        (SHIFT, "Bracket Right"),
    ],
    "\\|`~": [("Backslash",), (SHIFT, "Backslash"), ("Backquote",), (SHIFT, "Backquote")],
    ";:'\"": [("Semicolon",), (SHIFT, "Semicolon"), ("Quote",), (SHIFT, "Quote")],
    ",<.>/?": [
        ("Comma",),
        (SHIFT, "Comma"),
        ("Period",),
        (SHIFT, "Period"),
        ("Slash",),
        (SHIFT, "Slash"),
    ],
}


def _pressed(steps: list[dict[str, object]]) -> list[object]:
    return [step["key_name"] for step in steps if step["action"] == 1]


@pytest.mark.parametrize(
    ("layout", "text", "expected"),
    [("iso_no", *case) for case in NORWEGIAN.items()]
    + [("ansi", *case) for case in AMERICAN.items()],
)
def test_text_presses_the_right_keys(
    layout: str, text: str, expected: list[tuple[str, ...]]
) -> None:
    keymap = load_keymap(layout)
    for char, keys in zip(text, expected, strict=True):
        steps = text_to_macro_steps(char, keymap)
        assert _pressed(steps) == list(keys), char
        assert [s["action"] for s in steps] == [1] * len(keys) + [2] * len(keys)


@pytest.mark.parametrize(
    ("sequence", "keys"),
    [
        ("Ctrl+1", ["Control Left", "1"]),
        ("9", ["9"]),
        ("tap:0", ["0"]),
        ("down:1, up:1", ["1"]),
        ("Ctrl+C", ["Control Left", "C"]),
        ("Ctrl++", ["Control Left", "+"]),
        ("Ctrl+/", ["Control Left", SHIFT, "7"]),
        ("Ctrl+Shift+/", ["Control Left", SHIFT, "7"]),
        ("Ctrl+112", ["Control Left", "F1"]),
    ],
)
def test_sequence_characters_are_not_dll_ids(sequence: str, keys: list[str]) -> None:
    assert _pressed(compile_macro_sequence(sequence, load_keymap("iso_no"))) == keys


@pytest.mark.parametrize(
    ("layout", "text"), [("iso_no", "~"), ("iso_no", "^"), ("iso_no", "`"), ("ansi", "å")]
)
def test_untypable_character_is_named(layout: str, text: str) -> None:
    keymap = load_keymap(layout)
    with pytest.raises(ValueError, match=f"'\\{text}'" if text == "^" else f"'{text}'"):
        text_to_macro_steps(f"a{text}", keymap)
    with pytest.raises(ValueError):
        compile_macro_sequence(f"Ctrl+{text}", keymap)


def test_numeric_references_outside_macros_stay_dll_ids() -> None:
    keymap = load_keymap("iso_no")
    for ref in ("112", 112):
        entry = resolve_key_entry(ref, keymap)
        assert entry is not None and entry["full_name"] == "F1"
    entry = resolve_key_entry("2", keymap)
    assert entry is not None and entry["full_name"] == "1"


def test_ai_step_key_name_is_a_character() -> None:
    plan = parse_action_plan({"macro": {"steps": [{"key": "1"}, {"key_byte": 1}]}})
    assert plan.macro is not None
    assert [s["key_name"] for s in plan.macro.steps] == ["1", "§"]


def test_comma_has_a_label() -> None:
    for layout in ("iso_no", "ansi"):
        entry = resolve_key_entry(",", load_keymap(layout))
        assert entry is not None and entry["full_name"] == "Comma"


def test_gui_quick_text_shows_the_error() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from everest_basecamp.gui.keys_tab import KeysTab

    tab = KeysTab("iso_no", lambda _r: {"ok": True})
    tab.txt_quick_text.setText("a~")
    tab._add_quick_text()
    assert "'~'" in tab.lbl_status.text()
    assert tab._macro_steps == []
    tab.deleteLater()
