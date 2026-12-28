"""Lighting page: keyboard preview first, clean 2-column flat controls below."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ..config.store import AppConfig
from .keyboard_widget import KeyboardWidget
from .theme import make_section_header, make_vhairline, text_on_color


class LightingTab(QWidget):
    """Hardware lighting controls plus interactive per-key RGB painter."""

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

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(16)

        # Hardware visual first
        root.addWidget(
            make_section_header("Per-Key Canvas", "left click/drag to paint · right click to erase")
        )
        self.kb_widget = KeyboardWidget(layout=config.layout)
        self.kb_widget.set_paint_mode(True)
        self.kb_widget.set_paint_color(self._color1)
        self.kb_widget.set_key_colors(prof.custom_colors)
        root.addWidget(self.kb_widget, 1)

        # 2-column flat controls below
        cols = QHBoxLayout()
        cols.setSpacing(24)

        left = QVBoxLayout()
        left.setSpacing(10)
        left.addWidget(make_section_header("Effect"))
        lform = QFormLayout()
        lform.setHorizontalSpacing(18)
        lform.setVerticalSpacing(9)

        def _fl(txt: str) -> QLabel:
            lbl = QLabel(txt)
            lbl.setObjectName("FormLabel")
            return lbl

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
        lform.addRow(_fl("Mode"), self.cmb_effect)

        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem("Single Color", "single")
        self.cmb_mode.addItem("Dual Color", "dual")
        self.cmb_mode.addItem("Rainbow", "rainbow")
        midx = self.cmb_mode.findData(prof.color_mode)
        if midx >= 0:
            self.cmb_mode.setCurrentIndex(midx)
        lform.addRow(_fl("Palette"), self.cmb_mode)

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
        lform.addRow(_fl("Direction"), self.cmb_direction)

        color_row = QHBoxLayout()
        color_row.setSpacing(8)
        self.btn_color1 = QPushButton(self._color1)
        self.btn_color1.setFixedWidth(96)
        self.btn_color1.clicked.connect(lambda: self._pick_color(1))
        self.btn_color2 = QPushButton(self._color2)
        self.btn_color2.setFixedWidth(96)
        self.btn_color2.clicked.connect(lambda: self._pick_color(2))
        self._refresh_color_buttons()
        color_row.addWidget(self.btn_color1)
        color_row.addWidget(_fl("Secondary"))
        color_row.addWidget(self.btn_color2)
        color_row.addStretch()
        lform.addRow(_fl("Primary"), color_row)

        self.chk_save_flash = QCheckBox("Save to keyboard flash (persistent)")
        self.chk_save_flash.setChecked(False)
        lform.addRow(_fl(""), self.chk_save_flash)
        left.addLayout(lform)
        left.addStretch()

        right = QVBoxLayout()
        right.setSpacing(10)
        right.addWidget(make_section_header("Output"))
        rform = QFormLayout()
        rform.setHorizontalSpacing(18)
        rform.setVerticalSpacing(12)

        bright_row = QHBoxLayout()
        self.sld_brightness = QSlider(Qt.Orientation.Horizontal)
        self.sld_brightness.setRange(0, 100)
        self.sld_brightness.setValue(prof.brightness)
        self.lbl_brightness = QLabel(f"{prof.brightness}%")
        self.lbl_brightness.setObjectName("MonoValue")
        self.lbl_brightness.setFixedWidth(40)
        self.lbl_brightness.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.sld_brightness.valueChanged.connect(lambda v: self.lbl_brightness.setText(f"{v}%"))
        bright_row.addWidget(self.sld_brightness, 1)
        bright_row.addWidget(self.lbl_brightness)
        rform.addRow(_fl("Brightness"), bright_row)

        speed_row = QHBoxLayout()
        self.sld_speed = QSlider(Qt.Orientation.Horizontal)
        self.sld_speed.setRange(0, 100)
        self.sld_speed.setValue(prof.speed)
        self.lbl_speed = QLabel(f"{prof.speed}%")
        self.lbl_speed.setObjectName("MonoValue")
        self.lbl_speed.setFixedWidth(40)
        self.lbl_speed.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.sld_speed.valueChanged.connect(lambda v: self.lbl_speed.setText(f"{v}%"))
        speed_row.addWidget(self.sld_speed, 1)
        speed_row.addWidget(self.lbl_speed)
        rform.addRow(_fl("Speed"), speed_row)
        right.addLayout(rform)

        right.addSpacing(8)
        act_row1 = QHBoxLayout()
        act_row1.setSpacing(8)
        btn_apply = QPushButton("Apply Effect")
        btn_apply.setProperty("class", "primary")
        btn_apply.clicked.connect(self._apply_effect)
        btn_apply_custom = QPushButton("Send Per-Key")
        btn_apply_custom.clicked.connect(self._apply_custom)
        act_row1.addWidget(btn_apply)
        act_row1.addWidget(btn_apply_custom)
        act_row1.addStretch()
        right.addLayout(act_row1)

        act_row2 = QHBoxLayout()
        act_row2.setSpacing(8)
        btn_fill_all = QPushButton("Fill All Keys")
        btn_fill_all.setProperty("class", "ghost")
        btn_fill_all.clicked.connect(self._fill_all)
        btn_clear_paint = QPushButton("Clear Canvas")
        btn_clear_paint.setProperty("class", "danger")
        btn_clear_paint.clicked.connect(self._clear_paint)
        act_row2.addWidget(btn_fill_all)
        act_row2.addWidget(btn_clear_paint)
        act_row2.addStretch()
        right.addLayout(act_row2)

        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("MutedText")
        right.addWidget(self.lbl_status)
        right.addStretch()

        cols.addLayout(left, 11)
        cols.addWidget(make_vhairline())
        cols.addLayout(right, 9)
        root.addLayout(cols)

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
        self.lbl_status.setText(f"loaded profile {profile}")

    def _refresh_color_buttons(self) -> None:
        mono = '"JetBrains Mono", "DejaVu Sans Mono", monospace'
        self.btn_color1.setText(self._color1)
        self.btn_color1.setStyleSheet(
            f"background-color: {self._color1}; color: {text_on_color(self._color1)}; "
            f"border: 1px solid #3a3a42; font-family: {mono}; font-weight: 600;"
        )
        self.btn_color2.setText(self._color2)
        self.btn_color2.setStyleSheet(
            f"background-color: {self._color2}; color: {text_on_color(self._color2)}; "
            f"border: 1px solid #3a3a42; font-family: {mono}; font-weight: 600;"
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
        self.lbl_status.setText(f"filled all keys with {self._color1}")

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
            self.lbl_status.setText("effect applied")
        else:
            self.lbl_status.setText(f"error: {resp.get('error')}")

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
            self.lbl_status.setText("per-key colors sent")
        else:
            self.lbl_status.setText(f"error: {resp.get('error')}")

    def _clear_paint(self) -> None:
        self.kb_widget.set_key_colors({})
        self._config.get_profile(self._config.active_profile).custom_colors = {}
        self._save_cfg()
        self.lbl_status.setText("canvas cleared")
