"""Key remapping and onboard macro sequencer page."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..ai.hooks import AiMacroPlan
from ..ai.macro_dsl import text_to_macro_steps as _dsl_text_to_macro_steps
from ..data import load_functions, load_keymap
from ..protocol.keys import MACRO_MODE_HOLD, MACRO_MODE_ONCE, MACRO_MODE_TOGGLE, modifier_mask
from .keyboard_widget import KeyboardWidget
from .theme import make_section_header, make_vhairline

ACTION_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("All", "all"),
    ("Keys", "keys"),
    ("Media", "media"),
    ("Mouse", "mouse"),
    ("Profile", "profile"),
    ("System", "system"),
)

_QT_KEY_NAMES: dict[int, tuple[str, ...]] = {
    int(Qt.Key.Key_Escape): ("Escape",),
    int(Qt.Key.Key_Tab): ("Tab",),
    int(Qt.Key.Key_Backtab): ("Tab",),
    int(Qt.Key.Key_Backspace): ("Backspace",),
    int(Qt.Key.Key_Return): ("Enter",),
    int(Qt.Key.Key_Enter): ("Numpad Enter", "Enter"),
    int(Qt.Key.Key_Insert): ("Insert",),
    int(Qt.Key.Key_Delete): ("Delete",),
    int(Qt.Key.Key_Pause): ("Pause",),
    int(Qt.Key.Key_Print): ("Print Screen",),
    int(Qt.Key.Key_Home): ("Home",),
    int(Qt.Key.Key_End): ("End",),
    int(Qt.Key.Key_Left): ("Arrow Left",),
    int(Qt.Key.Key_Up): ("Arrow Up",),
    int(Qt.Key.Key_Right): ("Arrow Right",),
    int(Qt.Key.Key_Down): ("Arrow Down",),
    int(Qt.Key.Key_PageUp): ("Page Up",),
    int(Qt.Key.Key_PageDown): ("Page Down",),
    int(Qt.Key.Key_Shift): ("Shift Left", "Shift Right"),
    int(Qt.Key.Key_Control): ("Control Left", "Control Right"),
    int(Qt.Key.Key_Meta): ("Win L", "Win R"),
    int(Qt.Key.Key_Alt): ("Alt Left",),
    int(Qt.Key.Key_AltGr): ("Alt Gr",),
    int(Qt.Key.Key_CapsLock): ("Caps Lock",),
    int(Qt.Key.Key_NumLock): ("Num Lock",),
    int(Qt.Key.Key_ScrollLock): ("Scroll Lock",),
    int(Qt.Key.Key_Space): ("Space",),
}


@dataclass(frozen=True)
class ActionEntry:
    """Selectable target action for key remapping."""

    category: str
    label: str
    kind: str  # "key" or "target_key"
    value: int


def filter_actions(
    entries: list[ActionEntry],
    category: str = "all",
    query: str = "",
) -> list[ActionEntry]:
    """Filter action entries by category and case-insensitive substring query."""
    cat = category.lower()
    needle = query.strip().lower()
    result: list[ActionEntry] = []
    for entry in entries:
        if cat != "all" and entry.category != cat:
            continue
        if needle and needle not in entry.label.lower() and needle not in entry.category:
            continue
        result.append(entry)
    return result


def _find_keymap_entry(
    keymap: list[dict[str, Any]],
    names: tuple[str, ...],
) -> dict[str, Any] | None:
    by_full = {str(k.get("full_name", "")).lower(): k for k in keymap}
    by_label = {str(k.get("label", "")).lower(): k for k in keymap}
    for name in names:
        low = name.lower()
        if low in by_full:
            return by_full[low]
        if low in by_label:
            return by_label[low]
    return None


def qt_key_to_everest(
    qt_key: int,
    keymap: list[dict[str, Any]],
    text: str = "",
) -> tuple[int, str] | None:
    """Map a Qt key code to an Everest ``(dll_id, full_name)`` pair."""
    candidates: list[str] = []
    if qt_key in _QT_KEY_NAMES:
        candidates.extend(_QT_KEY_NAMES[qt_key])
    elif int(Qt.Key.Key_F1) <= qt_key <= int(Qt.Key.Key_F12):
        candidates.append(f"F{qt_key - int(Qt.Key.Key_F1) + 1}")
    elif int(Qt.Key.Key_A) <= qt_key <= int(Qt.Key.Key_Z):
        candidates.append(chr(qt_key))
    elif int(Qt.Key.Key_0) <= qt_key <= int(Qt.Key.Key_9):
        candidates.append(chr(qt_key))
    elif text and len(text) == 1:
        candidates.append(text)
    if 32 <= qt_key <= 126:
        ch = chr(qt_key)
        if ch not in candidates:
            candidates.append(ch)
    if not candidates:
        return None
    entry = _find_keymap_entry(keymap, tuple(candidates))
    if entry is None:
        return None
    return int(entry["dll_id"]), str(entry["full_name"])


def text_to_macro_steps(
    text: str,
    keymap: list[dict[str, Any]],
    delay_ms: int = 20,
) -> list[tuple[int, str, int, int]]:
    """Expand plain text into ``(dll_id, name, action, delay_ms)`` macro steps."""
    return [
        (int(s["key_byte"]), str(s["key_name"]), int(s["action"]), int(s["delay_ms"]))
        for s in _dsl_text_to_macro_steps(text, keymap, delay_ms=delay_ms)
    ]


class KeysTab(QWidget):
    """Select a key to remap, bind a shortcut, or record and upload a hardware macro."""

    def __init__(
        self,
        layout_name: str,
        send_request: Callable[[dict[str, Any]], dict[str, Any]],
        on_open_ai: Callable[[str], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._send = send_request
        self._on_open_ai = on_open_ai
        self._layout_name = layout_name
        self._keymap: list[dict[str, Any]] = []
        self._selected_key: dict[str, Any] | None = None
        self._functions = load_functions()
        self._all_actions: list[ActionEntry] = []
        self._active_category = "all"
        self._macro_steps: list[dict[str, int]] = []
        self._macro_names: list[str] = []
        self._recording = False
        self._last_rec_ts = 0.0

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        root.addWidget(make_section_header("Keymap", "click a key to bind or record a macro"))
        self.kb_widget = KeyboardWidget(layout=layout_name)
        self.kb_widget.set_paint_mode(False)
        self.kb_widget.key_clicked.connect(self._on_key_selected)
        root.addWidget(self.kb_widget)

        bottom = QHBoxLayout()
        bottom.setSpacing(22)

        # Left column: Key Binding with category pills + live search
        left = QVBoxLayout()
        left.setSpacing(8)
        left.addWidget(make_section_header("Key Binding"))

        sel_card = QFrame()
        sel_card.setObjectName("SurfacePanel")
        sel_lay = QHBoxLayout(sel_card)
        sel_lay.setContentsMargins(12, 8, 12, 8)
        sel_lay.setSpacing(10)
        sel_left = QVBoxLayout()
        sel_left.setSpacing(2)
        self.lbl_selected = QLabel("No key selected")
        self.lbl_selected.setStyleSheet(
            "font-weight: 700; font-size: 9.5pt; color: #ececef; background-color: transparent;"
        )
        self.lbl_hw_ids = QLabel("click any key on the map above")
        self.lbl_hw_ids.setObjectName("MutedText")
        sel_left.addWidget(self.lbl_selected)
        sel_left.addWidget(self.lbl_hw_ids)
        sel_lay.addLayout(sel_left, 1)

        self.lbl_preview_chord = QLabel("—")
        self.lbl_preview_chord.setObjectName("MonoValue")
        self.lbl_preview_chord.setStyleSheet(
            'color: #f2a15a; font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace; '
            "font-size: 8.5pt; font-weight: 600; background-color: transparent;"
        )
        sel_lay.addWidget(self.lbl_preview_chord)
        left.addWidget(sel_card)

        cat_row = QHBoxLayout()
        cat_row.setSpacing(0)
        self._cat_buttons: dict[str, QPushButton] = {}
        for idx, (label, key) in enumerate(ACTION_CATEGORIES):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setProperty("class", "seg")
            if idx == 0:
                btn.setProperty("segPos", "first")
                btn.setChecked(True)
            elif idx == len(ACTION_CATEGORIES) - 1:
                btn.setProperty("segPos", "last")
            btn.setStyleSheet("padding: 4px 8px; font-size: 7.8pt;")
            btn.clicked.connect(lambda _c=False, k=key: self.set_action_category(k))
            self._cat_buttons[key] = btn
            cat_row.addWidget(btn)
        cat_row.addStretch()
        left.addLayout(cat_row)

        self.txt_action_search = QLineEdit()
        self.txt_action_search.setPlaceholderText("Filter actions (e.g. mute, enter, profile)...")
        self.txt_action_search.textChanged.connect(self._refresh_action_list)
        left.addWidget(self.txt_action_search)

        self.lst_actions = QListWidget()
        self.lst_actions.setObjectName("MacroList")
        self.lst_actions.setMinimumHeight(108)
        self.lst_actions.currentItemChanged.connect(self._on_action_selection_changed)
        left.addWidget(self.lst_actions, 1)

        mod_row = QHBoxLayout()
        mod_row.setSpacing(12)
        mod_lbl = QLabel("Modifiers")
        mod_lbl.setObjectName("FormLabel")
        mod_row.addWidget(mod_lbl)
        self.chk_ctrl = QCheckBox("Ctrl")
        self.chk_shift = QCheckBox("Shift")
        self.chk_alt = QCheckBox("Alt")
        self.chk_win = QCheckBox("Win")
        for chk in (self.chk_ctrl, self.chk_shift, self.chk_alt, self.chk_win):
            chk.stateChanged.connect(self._update_chord_preview)
            mod_row.addWidget(chk)
        mod_row.addStretch()
        left.addLayout(mod_row)

        bind_row = QHBoxLayout()
        bind_row.setSpacing(6)
        btn_send = QPushButton("Send Binding")
        btn_send.setProperty("class", "primary")
        btn_send.clicked.connect(self._apply_remap)
        btn_default = QPushButton("Restore Default")
        btn_default.setProperty("class", "ghost")
        btn_default.clicked.connect(lambda: self._quick_remap(255, "restored default"))
        btn_disable = QPushButton("Disable")
        btn_disable.setProperty("class", "danger")
        btn_disable.clicked.connect(lambda: self._quick_remap(0, "key disabled"))
        bind_row.addWidget(btn_send)
        bind_row.addWidget(btn_default)
        bind_row.addWidget(btn_disable)
        bind_row.addStretch()
        left.addLayout(bind_row)

        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("MutedText")
        left.addWidget(self.lbl_status)

        # Right column: Hardware Macro Sequencer
        right = QVBoxLayout()
        right.setSpacing(8)
        macro_hdr_wrap = QWidget()
        macro_hdr_wrap.setStyleSheet("background-color: transparent;")
        macro_hdr_lay = QVBoxLayout(macro_hdr_wrap)
        macro_hdr_lay.setContentsMargins(0, 0, 0, 4)
        macro_hdr_lay.setSpacing(4)
        mh_top = QHBoxLayout()
        mh_top.setContentsMargins(0, 0, 0, 0)
        mh_title = QLabel("HARDWARE MACRO")
        mh_title.setObjectName("SectionTitle")
        self.lbl_macro_stats = QLabel("0 steps · 0 ms")
        self.lbl_macro_stats.setObjectName("MutedText")
        self.lbl_macro_stats.setStyleSheet(
            'color: #9a9aa3; font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace; '
            "font-size: 8pt;"
        )
        mh_top.addWidget(mh_title)
        mh_top.addStretch()
        mh_top.addWidget(self.lbl_macro_stats)
        macro_hdr_lay.addLayout(mh_top)
        hl = QFrame()
        hl.setObjectName("Hairline")
        macro_hdr_lay.addWidget(hl)
        right.addWidget(macro_hdr_wrap)

        rec_row = QHBoxLayout()
        rec_row.setSpacing(8)
        self.btn_record = QPushButton("Record Keys")
        self.btn_record.setCheckable(True)
        self.btn_record.toggled.connect(self._toggle_recording)
        self.chk_real_timing = QCheckBox("Real Timing")
        self.txt_quick_text = QLineEdit()
        self.txt_quick_text.setPlaceholderText("Expand text to key taps...")
        btn_add_text = QPushButton("Add Text")
        btn_add_text.clicked.connect(self._add_quick_text)
        self.btn_ai_macro = QPushButton("AI Macro")
        self.btn_ai_macro.setProperty("class", "ghost")
        self.btn_ai_macro.setEnabled(self._on_open_ai is not None)
        self.btn_ai_macro.clicked.connect(self._trigger_ai_macro)
        rec_row.addWidget(self.btn_record)
        rec_row.addWidget(self.chk_real_timing)
        rec_row.addWidget(self.txt_quick_text, 1)
        rec_row.addWidget(btn_add_text)
        rec_row.addWidget(self.btn_ai_macro)
        right.addLayout(rec_row)

        self.lst_steps = QListWidget()
        self.lst_steps.setObjectName("MacroList")
        self.lst_steps.setMinimumHeight(112)
        right.addWidget(self.lst_steps, 1)

        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        self.cmb_macro_key = QComboBox()
        self.cmb_edge = QComboBox()
        self.cmb_edge.addItem("Down", 1)
        self.cmb_edge.addItem("Up", 2)
        self.spn_delay = QSpinBox()
        self.spn_delay.setRange(1, 10000)
        self.spn_delay.setValue(20)
        self.spn_delay.setSuffix(" ms")
        btn_add = QPushButton("Add")
        btn_add.clicked.connect(self._add_step)
        btn_tap = QPushButton("Tap")
        btn_tap.clicked.connect(self._add_tap)
        add_row.addWidget(self.cmb_macro_key, 1)
        add_row.addWidget(self.cmb_edge)
        add_row.addWidget(self.spn_delay)
        add_row.addWidget(btn_add)
        add_row.addWidget(btn_tap)
        right.addLayout(add_row)

        edit_row = QHBoxLayout()
        edit_row.setSpacing(6)
        btn_up = QPushButton("Up")
        btn_up.setProperty("class", "ghost")
        btn_up.clicked.connect(lambda: self.move_step(-1))
        btn_dn = QPushButton("Down")
        btn_dn.setProperty("class", "ghost")
        btn_dn.clicked.connect(lambda: self.move_step(1))
        btn_delay = QPushButton("Set Delay")
        btn_delay.setProperty("class", "ghost")
        btn_delay.clicked.connect(self.apply_delay_to_steps)
        btn_rem = QPushButton("Remove")
        btn_rem.setProperty("class", "ghost")
        btn_rem.clicked.connect(self._remove_selected_step)
        btn_clr = QPushButton("Clear")
        btn_clr.setProperty("class", "danger")
        btn_clr.clicked.connect(self._clear_steps)
        edit_row.addWidget(btn_up)
        edit_row.addWidget(btn_dn)
        edit_row.addWidget(btn_delay)
        edit_row.addWidget(btn_rem)
        edit_row.addWidget(btn_clr)
        edit_row.addStretch()
        right.addLayout(edit_row)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(8)
        self.cmb_macro_mode = QComboBox()
        self.cmb_macro_mode.addItem("Play Once", MACRO_MODE_ONCE)
        self.cmb_macro_mode.addItem("Toggle", MACRO_MODE_TOGGLE)
        self.cmb_macro_mode.addItem("While Held", MACRO_MODE_HOLD)
        self.spn_repeats = QSpinBox()
        self.spn_repeats.setRange(1, 255)
        self.spn_repeats.setPrefix("x")
        btn_upload_macro = QPushButton("Send Macro")
        btn_upload_macro.setProperty("class", "primary")
        btn_upload_macro.clicked.connect(self._upload_macro)
        mode_row.addWidget(self.cmb_macro_mode)
        mode_row.addWidget(self.spn_repeats)
        mode_row.addStretch()
        mode_row.addWidget(btn_upload_macro)
        right.addLayout(mode_row)

        bottom.addLayout(left, 10)
        bottom.addWidget(make_vhairline())
        bottom.addLayout(right, 11)
        root.addLayout(bottom, 1)
        self._populate_key_combos(layout_name)

    def _populate_key_combos(self, layout_name: str) -> None:
        self._keymap = load_keymap(layout_name)
        entries: list[ActionEntry] = []
        for cat in ("media", "mouse", "profile", "system"):
            for name, code in self._functions.get(cat, {}).items():
                label = f"{cat.title()}: {name.replace('_', ' ').title()}"
                entries.append(ActionEntry(cat, label, "key", int(code)))
        for key in self._keymap:
            entries.append(
                ActionEntry("keys", str(key["full_name"]), "target_key", int(key["dll_id"]))
            )
        self._all_actions = entries
        self._refresh_action_list()

        self.cmb_macro_key.clear()
        for key in self._keymap:
            self.cmb_macro_key.addItem(f"{key['full_name']} ({key['dll_id']})", int(key["dll_id"]))

    def set_action_category(self, category: str) -> None:
        self._active_category = category
        for key, btn in self._cat_buttons.items():
            btn.setChecked(key == category)
        self._refresh_action_list()

    def _refresh_action_list(self) -> None:
        filtered = filter_actions(
            self._all_actions,
            category=self._active_category,
            query=self.txt_action_search.text(),
        )
        self.lst_actions.clear()
        for entry in filtered:
            item = QListWidgetItem(entry.label)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self.lst_actions.addItem(item)
        if filtered:
            self.lst_actions.setCurrentRow(0)
        else:
            self._update_chord_preview()

    def _selected_action(self) -> ActionEntry | None:
        item = self.lst_actions.currentItem()
        if item is None:
            return None
        data = item.data(Qt.ItemDataRole.UserRole)
        return data if isinstance(data, ActionEntry) else None

    def _on_action_selection_changed(self) -> None:
        entry = self._selected_action()
        is_key = entry is not None and entry.kind == "target_key"
        for chk in (self.chk_ctrl, self.chk_shift, self.chk_alt, self.chk_win):
            chk.setEnabled(is_key)
        self._update_chord_preview()

    def _update_chord_preview(self) -> None:
        entry = self._selected_action()
        if entry is None:
            self.lbl_preview_chord.setText("—")
            return
        if entry.kind == "target_key":
            parts: list[str] = []
            if self.chk_ctrl.isChecked():
                parts.append("Ctrl")
            if self.chk_shift.isChecked():
                parts.append("Shift")
            if self.chk_alt.isChecked():
                parts.append("Alt")
            if self.chk_win.isChecked():
                parts.append("Win")
            parts.append(entry.label)
            self.lbl_preview_chord.setText(" + ".join(parts))
        else:
            self.lbl_preview_chord.setText(entry.label)

    def set_keyboard_layout(self, layout: str) -> None:
        self._layout_name = layout
        self.kb_widget.set_layout(layout)
        self._populate_key_combos(layout)

    def _on_key_selected(self, key: dict[str, Any]) -> None:
        self._selected_key = key
        self.lbl_selected.setText(str(key["full_name"]))
        self.lbl_hw_ids.setText(f"M:{key['matrix_id']}  D:{key['dll_id']}")

    def _quick_remap(self, value: int, ok_msg: str) -> None:
        if self._selected_key is None:
            self.lbl_status.setText("select a key first")
            return
        src = int(self._selected_key["dll_id"])
        resp = self._send({"cmd": "remap_key", "src_dll_id": src, "value": value})
        self.lbl_status.setText(ok_msg if resp.get("ok") else f"error: {resp.get('error')}")

    def _apply_remap(self) -> None:
        if self._selected_key is None:
            self.lbl_status.setText("select a key first")
            return
        entry = self._selected_action()
        if entry is None:
            self.lbl_status.setText("select a target action")
            return
        src = int(self._selected_key["dll_id"])
        mods = modifier_mask(
            self.chk_ctrl.isChecked(),
            self.chk_shift.isChecked(),
            self.chk_alt.isChecked(),
            self.chk_win.isChecked(),
        )
        if entry.kind == "target_key" and mods > 0:
            resp = self._send(
                {
                    "cmd": "set_shortcut",
                    "src_dll_id": src,
                    "target_dll_id": entry.value,
                    "mods": mods,
                }
            )
        else:
            resp = self._send({"cmd": "remap_key", "src_dll_id": src, "value": entry.value})
        self.lbl_status.setText(
            f"bound {self._selected_key['full_name']} -> {self.lbl_preview_chord.text()}"
            if resp.get("ok")
            else f"error: {resp.get('error')}"
        )

    def _format_step(self, idx: int) -> str:
        step = self._macro_steps[idx]
        name = self._macro_names[idx]
        edge = "DN" if step["action"] == 1 else "UP"
        return f"{idx + 1:02d}  {edge}  {name:<20}  {step['delay_ms']:>4} ms"

    def _refresh_step_list(self, select_row: int = -1) -> None:
        self.lst_steps.clear()
        for idx in range(len(self._macro_steps)):
            self.lst_steps.addItem(self._format_step(idx))
        if 0 <= select_row < len(self._macro_steps):
            self.lst_steps.setCurrentRow(select_row)
        total_ms = sum(s["delay_ms"] for s in self._macro_steps)
        count = len(self._macro_steps)
        unit = "step" if count == 1 else "steps"
        self.lbl_macro_stats.setText(f"{count} {unit} · {total_ms} ms")

    def _append_step(self, key_byte: int, key_name: str, action: int, delay_ms: int) -> None:
        step = {"key_byte": key_byte, "page": 0, "action": action, "delay_ms": max(1, delay_ms)}
        self._macro_steps.append(step)
        self._macro_names.append(key_name[:20])
        self._refresh_step_list(len(self._macro_steps) - 1)

    def _add_step(self) -> None:
        data = self.cmb_macro_key.currentData()
        if data is None:
            return
        name = self.cmb_macro_key.currentText().split(" (")[0]
        self._append_step(int(data), name, int(self.cmb_edge.currentData()), self.spn_delay.value())

    def _add_tap(self) -> None:
        data = self.cmb_macro_key.currentData()
        if data is None:
            return
        key_byte = int(data)
        name = self.cmb_macro_key.currentText().split(" (")[0]
        delay = self.spn_delay.value()
        self._append_step(key_byte, name, 1, delay)
        self._append_step(key_byte, name, 2, delay)

    def _add_quick_text(self) -> None:
        raw = self.txt_quick_text.text()
        if not raw:
            return
        try:
            added = text_to_macro_steps(raw, self._keymap, self.spn_delay.value())
        except ValueError as exc:
            self.lbl_status.setText(f"error: {exc}")
            return
        for dll_id, name, action, delay_ms in added:
            self._macro_steps.append(
                {"key_byte": dll_id, "page": 0, "action": action, "delay_ms": delay_ms}
            )
            self._macro_names.append(name[:20])
        self._refresh_step_list(len(self._macro_steps) - 1)
        self.txt_quick_text.clear()
        self.lbl_status.setText(f"added {len(added)} steps from text")

    def move_step(self, delta: int) -> None:
        row = self.lst_steps.currentRow()
        if row < 0:
            return
        target = row + delta
        if not (0 <= target < len(self._macro_steps)):
            return
        self._macro_steps[row], self._macro_steps[target] = (
            self._macro_steps[target],
            self._macro_steps[row],
        )
        self._macro_names[row], self._macro_names[target] = (
            self._macro_names[target],
            self._macro_names[row],
        )
        self._refresh_step_list(target)

    def apply_delay_to_steps(self) -> None:
        if not self._macro_steps:
            return
        new_delay = self.spn_delay.value()
        row = self.lst_steps.currentRow()
        if 0 <= row < len(self._macro_steps):
            self._macro_steps[row]["delay_ms"] = new_delay
            self._refresh_step_list(row)
            self.lbl_status.setText(f"updated step {row + 1} delay to {new_delay} ms")
        else:
            for step in self._macro_steps:
                step["delay_ms"] = new_delay
            self._refresh_step_list()
            self.lbl_status.setText(f"set all step delays to {new_delay} ms")

    def _remove_selected_step(self) -> None:
        row = self.lst_steps.currentRow()
        if 0 <= row < len(self._macro_steps):
            self._macro_steps.pop(row)
            self._macro_names.pop(row)
            next_row = min(row, len(self._macro_steps) - 1)
            self._refresh_step_list(next_row)

    def _clear_steps(self) -> None:
        self._macro_steps.clear()
        self._macro_names.clear()
        self._refresh_step_list()

    def _stop_recording(self) -> None:
        if not self._recording:
            return
        self._recording = False
        win = self.window()
        if win is not None:
            win.removeEventFilter(self)
        self.removeEventFilter(self)
        self.btn_record.blockSignals(True)
        self.btn_record.setChecked(False)
        self.btn_record.setText("Record Keys")
        self.btn_record.setStyleSheet("")
        self.btn_record.blockSignals(False)

    def _toggle_recording(self, active: bool) -> None:
        if active:
            self._recording = True
            self._last_rec_ts = time.monotonic()
            self.btn_record.setText("Stop Recording")
            self.btn_record.setStyleSheet(
                "background-color: #2c191b; border: 1px solid #dc4c4c; color: #f4a4a8; font-weight: 700;"
            )
            win = self.window()
            if win is not None:
                win.installEventFilter(self)
            self.setFocus()
            self.lbl_status.setText("recording keyboard input... press Stop when done")
        else:
            self._stop_recording()
            self.lbl_status.setText(f"stopped recording ({len(self._macro_steps)} steps)")

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if self._recording and event.type() in (
            QEvent.Type.KeyPress,
            QEvent.Type.KeyRelease,
        ):
            ke = event
            if isinstance(ke, QKeyEvent) and not ke.isAutoRepeat():
                mapped = qt_key_to_everest(ke.key(), self._keymap, ke.text())
                if mapped is not None:
                    now = time.monotonic()
                    if self.chk_real_timing.isChecked():
                        delay = max(1, min(10000, int((now - self._last_rec_ts) * 1000)))
                    else:
                        delay = self.spn_delay.value()
                    self._last_rec_ts = now
                    action = 1 if event.type() == QEvent.Type.KeyPress else 2
                    self._append_step(mapped[0], mapped[1], action, delay)
                return True
        return super().eventFilter(obj, event)

    def hideEvent(self, event: Any) -> None:  # noqa: N802
        self._stop_recording()
        super().hideEvent(event)

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        self._stop_recording()
        super().closeEvent(event)

    def _trigger_ai_macro(self) -> None:
        if self._on_open_ai is not None:
            self._on_open_ai("macro")

    def load_macro_plan(self, plan: AiMacroPlan) -> None:
        """Populate the macro sequencer from an AI-generated ``AiMacroPlan``."""
        self._stop_recording()
        self._macro_steps.clear()
        self._macro_names.clear()
        for step in plan.steps:
            self._macro_steps.append(
                {
                    "key_byte": int(step["key_byte"]),
                    "page": int(step.get("page", 0)),
                    "action": int(step.get("action", 1)),
                    "delay_ms": max(1, int(step.get("delay_ms", 20))),
                }
            )
            self._macro_names.append(str(step.get("key_name", f"Key {step['key_byte']}"))[:20])
        m_idx = self.cmb_macro_mode.findData(plan.mode)
        if m_idx >= 0:
            self.cmb_macro_mode.setCurrentIndex(m_idx)
        self.spn_repeats.setValue(max(1, min(255, int(plan.repeats))))
        if plan.target_dll_id is not None:
            for entry in self._keymap:
                if int(entry["dll_id"]) == plan.target_dll_id:
                    self._on_key_selected(entry)
                    break
        self._refresh_step_list(0 if self._macro_steps else -1)
        self.lbl_status.setText(f"loaded {len(self._macro_steps)} steps from AI plan")

    def _upload_macro(self) -> None:
        self._stop_recording()
        if self._selected_key is None or not self._macro_steps:
            self.lbl_status.setText("select a key and add macro steps")
            return
        resp = self._send(
            {
                "cmd": "set_macro",
                "src_dll_id": int(self._selected_key["dll_id"]),
                "steps": self._macro_steps,
                "mode": int(self.cmb_macro_mode.currentData()),
                "repeats": self.spn_repeats.value(),
            }
        )
        self.lbl_status.setText(
            "macro uploaded" if resp.get("ok") else f"error: {resp.get('error')}"
        )
