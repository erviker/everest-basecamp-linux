"""Lighting effects and interactive per-key RGB painter tab."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ..config.store import AppConfig
from .keyboard_widget import KeyboardWidget


def _text_on_color(hex_color: str) -> str:
    col = QColor(hex_color)
    lum = 0.299 * col.red() + 0.587 * col.green() + 0.114 * col.blue()
    return "#0f172a" if lum > 150 else "#f8fafc"


class LightingTab(QWidget):
    """Hardware lighting controls plus custom per-key RGB canvas."""

    def __init__(
        self,
        config: AppConfig,
        send_request: Callable[[dict[str, Any]], dict[str, Any]],
        save_cfg: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._send = send_request
        self._save_cfg = save_cfg
        prof = config.get_profile(config.active_profile)
        self._color1 = prof.color1
        self._color2 = prof.color2

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(14)

        box = QGroupBox("Hardware Effect")
        form = QFormLayout(box)
        form.setVerticalSpacing(10)

        self.cmb_effect = QComboBox()
        for label, key in [
            ("Static", "static"),
            ("Color Wave", "wave"),
            ("Tornado", "tornado"),
            ("Breathing", "breathing"),
            ("Reactive", "reactive"),
            ("Matrix", "matrix"),
            ("Custom (Per-Key)", "custom"),
            ("Yeti", "yeti"),
            ("Off", "off"),
        ]:
            self.cmb_effect.addItem(label, key)
        idx = self.cmb_effect.findData(prof.effect)
        if idx >= 0:
            self.cmb_effect.setCurrentIndex(idx)
        form.addRow("Effect:", self.cmb_effect)

        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem("Single Color", "single")
        self.cmb_mode.addItem("Dual Color", "dual")
        self.cmb_mode.addItem("Rainbow", "rainbow")
        midx = self.cmb_mode.findData(prof.color_mode)
        if midx >= 0:
            self.cmb_mode.setCurrentIndex(midx)
        form.addRow("Color Mode:", self.cmb_mode)

        color_row = QHBoxLayout()
        self.btn_color1 = QPushButton(self._color1)
        self.btn_color1.clicked.connect(lambda: self._pick_color(1))
        self.btn_color2 = QPushButton(self._color2)
        self.btn_color2.clicked.connect(lambda: self._pick_color(2))
        self._refresh_color_buttons()
        color_row.addWidget(QLabel("Primary:"))
        color_row.addWidget(self.btn_color1)
        color_row.addSpacing(8)
        color_row.addWidget(QLabel("Secondary:"))
        color_row.addWidget(self.btn_color2)
        color_row.addStretch()
        form.addRow("Colors:", color_row)

        bright_row = QHBoxLayout()
        self.sld_brightness = QSlider(Qt.Orientation.Horizontal)
        self.sld_brightness.setRange(0, 100)
        self.sld_brightness.setValue(prof.brightness)
        self.lbl_brightness = QLabel(f"{prof.brightness}%")
        self.lbl_brightness.setMinimumWidth(40)
        self.sld_brightness.valueChanged.connect(lambda v: self.lbl_brightness.setText(f"{v}%"))
        bright_row.addWidget(self.sld_brightness, 1)
        bright_row.addWidget(self.lbl_brightness)
        form.addRow("Brightness:", bright_row)

        speed_row = QHBoxLayout()
        self.sld_speed = QSlider(Qt.Orientation.Horizontal)
        self.sld_speed.setRange(0, 100)
        self.sld_speed.setValue(prof.speed)
        self.lbl_speed = QLabel(f"{prof.speed}%")
        self.lbl_speed.setMinimumWidth(40)
        self.sld_speed.valueChanged.connect(lambda v: self.lbl_speed.setText(f"{v}%"))
        speed_row.addWidget(self.sld_speed, 1)
        speed_row.addWidget(self.lbl_speed)
        form.addRow("Speed:", speed_row)

        self.cmb_direction = QComboBox()
        for label, key in [
            ("Right", "right"),
            ("Left", "left"),
            ("Up", "up"),
            ("Down", "down"),
            ("Clockwise (Tornado)", "cw"),
            ("Counterclockwise (Tornado)", "ccw"),
        ]:
            self.cmb_direction.addItem(label, key)
        didx = self.cmb_direction.findData(prof.direction)
        if didx >= 0:
            self.cmb_direction.setCurrentIndex(didx)
        form.addRow("Direction:", self.cmb_direction)

        self.chk_save_flash = QCheckBox("Save to keyboard flash (persistent)")
        self.chk_save_flash.setChecked(False)
        form.addRow("", self.chk_save_flash)

        btn_row = QHBoxLayout()
        btn_apply = QPushButton("Apply Lighting")
        btn_apply.setProperty("class", "primary")
        btn_apply.clicked.connect(self._apply_effect)
        btn_apply_custom = QPushButton("Send Per-Key Colors")
        btn_apply_custom.clicked.connect(self._apply_custom)
        btn_fill_all = QPushButton("Fill All Keys")
        btn_fill_all.clicked.connect(self._fill_all)
        btn_clear_paint = QPushButton("Clear Painted Keys")
        btn_clear_paint.setProperty("class", "danger")
        btn_clear_paint.clicked.connect(self._clear_paint)
        btn_row.addWidget(btn_apply)
        btn_row.addWidget(btn_apply_custom)
        btn_row.addWidget(btn_fill_all)
        btn_row.addWidget(btn_clear_paint)
        btn_row.addStretch()
        self.lbl_status = QLabel("")
        btn_row.addWidget(self.lbl_status)
        form.addRow("", btn_row)

        layout.addWidget(box)

        paint_box = QGroupBox(
            "Per-Key RGB Painter (left click/drag to paint · right click to erase)"
        )
        paint_layout = QVBoxLayout(paint_box)
        self.kb_widget = KeyboardWidget(layout=config.layout)
        self.kb_widget.set_paint_mode(True)
        self.kb_widget.set_paint_color(self._color1)
        self.kb_widget.set_key_colors(prof.custom_colors)
        paint_layout.addWidget(self.kb_widget)
        layout.addWidget(paint_box, 1)

    def set_keyboard_layout(self, layout: str) -> None:
        self.kb_widget.set_layout(layout)

    def on_profile_changed(self, profile: int) -> None:
        prof = self._config.get_profile(profile)
        self._color1 = prof.color1
        self._color2 = prof.color2
        self._refresh_color_buttons()
        idx = self.cmb_effect.findData(prof.effect)
        if idx >= 0:
            self.cmb_effect.setCurrentIndex(idx)
        midx = self.cmb_mode.findData(prof.color_mode)
        if midx >= 0:
            self.cmb_mode.setCurrentIndex(midx)
        didx = self.cmb_direction.findData(prof.direction)
        if didx >= 0:
            self.cmb_direction.setCurrentIndex(didx)
        self.sld_brightness.setValue(prof.brightness)
        self.sld_speed.setValue(prof.speed)
        self.kb_widget.set_paint_color(self._color1)
        self.kb_widget.set_key_colors(prof.custom_colors)
        self.lbl_status.setText(f"Loaded Profile {profile}")

    def _refresh_color_buttons(self) -> None:
        self.btn_color1.setText(self._color1)
        self.btn_color1.setStyleSheet(
            f"background-color: {self._color1}; color: {_text_on_color(self._color1)}; font-weight: 600;"
        )
        self.btn_color2.setText(self._color2)
        self.btn_color2.setStyleSheet(
            f"background-color: {self._color2}; color: {_text_on_color(self._color2)}; font-weight: 600;"
        )

    def _pick_color(self, slot: int) -> None:
        initial = QColor(self._color1 if slot == 1 else self._color2)
        chosen = QColorDialog.getColor(initial, self, "Select LED Color")
        if not chosen.isValid():
            return
        if slot == 1:
            self._color1 = chosen.name()
            self.kb_widget.set_paint_color(self._color1)
        else:
            self._color2 = chosen.name()
        self._refresh_color_buttons()

    def _fill_all(self) -> None:
        self.kb_widget.fill_all_keys(self._color1)
        self.lbl_status.setText(f"Filled all keys with {self._color1}")

    def _apply_effect(self) -> None:
        eff = str(self.cmb_effect.currentData())
        mode = str(self.cmb_mode.currentData())
        direction = str(self.cmb_direction.currentData())
        bright = self.sld_brightness.value()
        speed = self.sld_speed.value()
        resp = self._send(
            {
                "cmd": "apply_lighting",
                "effect": eff,
                "color_mode": mode,
                "color1": self._color1,
                "color2": self._color2,
                "brightness": bright,
                "speed": speed,
                "direction": direction,
                "save_flash": self.chk_save_flash.isChecked(),
            }
        )
        if resp.get("ok"):
            prof = self._config.get_profile(self._config.active_profile)
            prof.effect = eff
            prof.color_mode = mode
            prof.color1 = self._color1
            prof.color2 = self._color2
            prof.brightness = bright
            prof.speed = speed
            prof.direction = direction
            self._save_cfg()
            self.lbl_status.setText("Applied")
        else:
            self.lbl_status.setText(f"Error: {resp.get('error')}")

    def _apply_custom(self) -> None:
        colors = self.kb_widget.get_key_colors_hex()
        resp = self._send(
            {
                "cmd": "apply_custom",
                "colors": colors,
                "brightness": self.sld_brightness.value(),
                "save_flash": self.chk_save_flash.isChecked(),
            }
        )
        if resp.get("ok"):
            self._config.get_profile(self._config.active_profile).custom_colors = colors
            self._save_cfg()
            self.lbl_status.setText("Custom RGB sent")
        else:
            self.lbl_status.setText(f"Error: {resp.get('error')}")

    def _clear_paint(self) -> None:
        self.kb_widget.set_key_colors({})
        self._config.get_profile(self._config.active_profile).custom_colors = {}
        self._save_cfg()
        self.lbl_status.setText("Cleared")
