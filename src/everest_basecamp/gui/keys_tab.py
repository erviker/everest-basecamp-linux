"""Key remapping and onboard macro editor tab."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..data import load_functions, load_keymap
from ..protocol.keys import MACRO_MODE_HOLD, MACRO_MODE_ONCE, MACRO_MODE_TOGGLE, modifier_mask
from .keyboard_widget import KeyboardWidget


class KeysTab(QWidget):
    """Select a key to remap, bind a shortcut, or upload a hardware macro."""

    def __init__(
        self,
        layout_name: str,
        send_request: Callable[[dict[str, Any]], dict[str, Any]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._send = send_request
        self._layout_name = layout_name
        self._selected_key: dict[str, Any] | None = None
        self._functions = load_functions()
        self._macro_steps: list[dict[str, int]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(14)

        kb_box = QGroupBox("Select a Key to Remap or Bind a Macro")
        kb_lay = QVBoxLayout(kb_box)
        self.kb_widget = KeyboardWidget(layout=layout_name)
        self.kb_widget.set_paint_mode(False)
        self.kb_widget.key_clicked.connect(self._on_key_selected)
        kb_lay.addWidget(self.kb_widget)
        root.addWidget(kb_box)

        bottom = QHBoxLayout()
        bottom.setSpacing(14)

        remap_box = QGroupBox("Key Remap / Shortcut")
        rform = QFormLayout(remap_box)
        rform.setVerticalSpacing(10)
        self.lbl_selected = QLabel("Click a key above")
        rform.addRow("Selected Key:", self.lbl_selected)

        self.cmb_action = QComboBox()
        rform.addRow("Assign:", self.cmb_action)

        mod_row = QHBoxLayout()
        self.chk_ctrl = QCheckBox("Ctrl")
        self.chk_shift = QCheckBox("Shift")
        self.chk_alt = QCheckBox("Alt")
        self.chk_win = QCheckBox("Win")
        for chk in (self.chk_ctrl, self.chk_shift, self.chk_alt, self.chk_win):
            mod_row.addWidget(chk)
        mod_row.addStretch()
        rform.addRow("Modifiers:", mod_row)

        btn_send = QPushButton("Send Key Binding")
        btn_send.setProperty("class", "primary")
        btn_send.clicked.connect(self._apply_remap)
        rform.addRow("", btn_send)
        self.lbl_status = QLabel("")
        rform.addRow("", self.lbl_status)
        bottom.addWidget(remap_box, 1)

        macro_box = QGroupBox("Hardware Macro")
        mlayout = QVBoxLayout(macro_box)
        self.lst_steps = QListWidget()
        mlayout.addWidget(self.lst_steps, 1)

        add_row = QHBoxLayout()
        self.cmb_macro_key = QComboBox()
        self.cmb_edge = QComboBox()
        self.cmb_edge.addItem("Down", 1)
        self.cmb_edge.addItem("Up", 2)
        self.spn_delay = QSpinBox()
        self.spn_delay.setRange(1, 10000)
        self.spn_delay.setValue(20)
        self.spn_delay.setSuffix(" ms")
        add_row.addWidget(self.cmb_macro_key, 1)
        add_row.addWidget(self.cmb_edge)
        add_row.addWidget(self.spn_delay)
        mlayout.addLayout(add_row)

        step_btn_row = QHBoxLayout()
        btn_add = QPushButton("Add Step")
        btn_add.clicked.connect(self._add_step)
        btn_tap = QPushButton("Add Tap (Down + Up)")
        btn_tap.clicked.connect(self._add_tap)
        btn_rem = QPushButton("Remove Selected")
        btn_rem.clicked.connect(self._remove_selected_step)
        btn_clr = QPushButton("Clear")
        btn_clr.setProperty("class", "danger")
        btn_clr.clicked.connect(self._clear_steps)
        step_btn_row.addWidget(btn_add)
        step_btn_row.addWidget(btn_tap)
        step_btn_row.addWidget(btn_rem)
        step_btn_row.addWidget(btn_clr)
        mlayout.addLayout(step_btn_row)

        mode_row = QHBoxLayout()
        self.cmb_macro_mode = QComboBox()
        self.cmb_macro_mode.addItem("Play Once", MACRO_MODE_ONCE)
        self.cmb_macro_mode.addItem("Toggle", MACRO_MODE_TOGGLE)
        self.cmb_macro_mode.addItem("While Held", MACRO_MODE_HOLD)
        self.spn_repeats = QSpinBox()
        self.spn_repeats.setRange(1, 255)
        self.spn_repeats.setPrefix("x")
        btn_upload_macro = QPushButton("Send Macro to Key")
        btn_upload_macro.setProperty("class", "primary")
        btn_upload_macro.clicked.connect(self._upload_macro)
        mode_row.addWidget(self.cmb_macro_mode)
        mode_row.addWidget(self.spn_repeats)
        mode_row.addWidget(btn_upload_macro, 1)
        mlayout.addLayout(mode_row)
        bottom.addWidget(macro_box, 1)

        root.addLayout(bottom, 1)
        self._populate_key_combos(layout_name)

    def _populate_key_combos(self, layout_name: str) -> None:
        keymap = load_keymap(layout_name)

        self.cmb_action.clear()
        self.cmb_action.addItem("Restore Default (255)", ("key", 255))
        self.cmb_action.addItem("Disable Key (0)", ("key", 0))
        for cat in ("media", "mouse", "profile", "system"):
            for name, code in self._functions.get(cat, {}).items():
                self.cmb_action.addItem(
                    f"{cat.title()}: {name.replace('_', ' ').title()}", ("key", code)
                )
        for key in keymap:
            self.cmb_action.addItem(f"Key: {key['full_name']}", ("target_key", int(key["dll_id"])))

        self.cmb_macro_key.clear()
        for key in keymap:
            self.cmb_macro_key.addItem(f"{key['full_name']} ({key['dll_id']})", int(key["dll_id"]))

    def set_keyboard_layout(self, layout: str) -> None:
        self._layout_name = layout
        self.kb_widget.set_layout(layout)
        self._populate_key_combos(layout)

    def _on_key_selected(self, key: dict[str, Any]) -> None:
        self._selected_key = key
        self.lbl_selected.setText(
            f"{key['full_name']} (DLL {key['dll_id']}, matrix {key['matrix_id']})"
        )

    def _apply_remap(self) -> None:
        if self._selected_key is None:
            self.lbl_status.setText("Select a key first")
            return
        src = int(self._selected_key["dll_id"])
        kind, val = self.cmb_action.currentData()
        mods = modifier_mask(
            self.chk_ctrl.isChecked(),
            self.chk_shift.isChecked(),
            self.chk_alt.isChecked(),
            self.chk_win.isChecked(),
        )
        if kind == "target_key" and mods > 0:
            resp = self._send(
                {"cmd": "set_shortcut", "src_dll_id": src, "target_dll_id": val, "mods": mods}
            )
        else:
            resp = self._send({"cmd": "remap_key", "src_dll_id": src, "value": val})
        self.lbl_status.setText(
            "Saved to keyboard" if resp.get("ok") else f"Error: {resp.get('error')}"
        )

    def _append_step(self, key_byte: int, key_name: str, action: int, delay_ms: int) -> None:
        step = {"key_byte": key_byte, "page": 0, "action": action, "delay_ms": delay_ms}
        self._macro_steps.append(step)
        edge_label = "Down" if action == 1 else "Up"
        self.lst_steps.addItem(f"{key_name}  {edge_label}  ({delay_ms} ms)")

    def _add_step(self) -> None:
        data = self.cmb_macro_key.currentData()
        if data is None:
            return
        self._append_step(
            int(data),
            self.cmb_macro_key.currentText(),
            int(self.cmb_edge.currentData()),
            self.spn_delay.value(),
        )

    def _add_tap(self) -> None:
        data = self.cmb_macro_key.currentData()
        if data is None:
            return
        key_byte = int(data)
        name = self.cmb_macro_key.currentText()
        delay = self.spn_delay.value()
        self._append_step(key_byte, name, 1, delay)
        self._append_step(key_byte, name, 2, delay)

    def _remove_selected_step(self) -> None:
        row = self.lst_steps.currentRow()
        if 0 <= row < len(self._macro_steps):
            self._macro_steps.pop(row)
            self.lst_steps.takeItem(row)

    def _clear_steps(self) -> None:
        self._macro_steps.clear()
        self.lst_steps.clear()

    def _upload_macro(self) -> None:
        if self._selected_key is None or not self._macro_steps:
            self.lbl_status.setText("Select a key and add macro steps")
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
            "Macro uploaded" if resp.get("ok") else f"Error: {resp.get('error')}"
        )
