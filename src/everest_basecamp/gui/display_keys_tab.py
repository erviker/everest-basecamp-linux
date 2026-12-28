"""Numpad Display Keys (D1..D4) image, slot mapping, and PC action configuration tab."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..config.store import AppConfig, DisplayKeyConfig, default_config_path
from ..protocol.display import render_badge_image


def _pil_to_pixmap(img: Image.Image) -> QPixmap:
    rgb = img.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimg = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(qimg.copy())


class DisplayKeysTab(QWidget):
    """Configure D1..D4 72x72 OLED display keys, active slots, and Linux PC press actions."""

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
        self._current_index = 1

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(14)

        select_row = QHBoxLayout()
        select_row.addWidget(QLabel("Display Key:"))
        self._key_group = QButtonGroup(self)
        self._key_group.setExclusive(True)
        self._key_btns: dict[int, QPushButton] = {}
        for i in range(1, 5):
            btn = QPushButton(f"D{i}")
            btn.setCheckable(True)
            btn.setProperty("class", "pill")
            btn.setMinimumWidth(56)
            btn.clicked.connect(lambda _c=False, idx=i: self._select_key(idx))
            self._key_group.addButton(btn, i)
            self._key_btns[i] = btn
            select_row.addWidget(btn)
        select_row.addStretch()
        root.addLayout(select_row)

        box = QGroupBox("Key Display & Linux PC Action")
        form = QFormLayout(box)
        form.setVerticalSpacing(10)

        self.lbl_preview = QLabel()
        self.lbl_preview.setFixedSize(144, 144)
        self.lbl_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_preview.setStyleSheet(
            "border: 1px solid #2c3b54; border-radius: 10px; background: #0d131d;"
        )
        form.addRow("72×72 Preview:", self.lbl_preview)

        self.txt_label = QLineEdit()
        self.txt_label.textChanged.connect(self._update_preview)
        form.addRow("Badge Text:", self.txt_label)

        img_row = QHBoxLayout()
        self.txt_image = QLineEdit()
        btn_browse = QPushButton("Browse Image...")
        btn_browse.clicked.connect(self._browse_image)
        btn_clear_img = QPushButton("Use Badge")
        btn_clear_img.clicked.connect(self._use_badge)
        img_row.addWidget(self.txt_image, 1)
        img_row.addWidget(btn_browse)
        img_row.addWidget(btn_clear_img)
        form.addRow("Custom Image:", img_row)

        self.btn_accent = QPushButton("Accent Color")
        self.btn_accent.clicked.connect(self._pick_accent)
        form.addRow("Badge Accent:", self.btn_accent)

        self.cmb_action_type = QComboBox()
        for label, key in [
            ("None", "none"),
            ("Run Command", "command"),
            ("Media (playerctl)", "media"),
            ("Volume (wpctl)", "volume"),
            ("Switch Profile (1..5)", "profile"),
            ("Lock Session", "lock"),
            ("Open URL", "url"),
        ]:
            self.cmb_action_type.addItem(label, key)
        form.addRow("Linux PC Action:", self.cmb_action_type)

        self.txt_action_val = QLineEdit()
        self.txt_action_val.setPlaceholderText("e.g. play-pause, mute, kitty, 2, or https://...")
        form.addRow("Action Value:", self.txt_action_val)

        btn_row = QHBoxLayout()
        btn_save = QPushButton("Save Action")
        btn_save.clicked.connect(self._save_current)
        btn_upload = QPushButton("Send Image to Key")
        btn_upload.setProperty("class", "primary")
        btn_upload.clicked.connect(self._upload_current)
        btn_row.addWidget(btn_save)
        btn_row.addWidget(btn_upload)
        btn_row.addStretch()
        self.lbl_status = QLabel("")
        btn_row.addWidget(self.lbl_status)
        form.addRow("", btn_row)
        root.addWidget(box)

        # Active picture slots (1..5) for D1..D4
        slots_box = QGroupBox("Active Display Key Slots (1..5)")
        slay = QGridLayout(slots_box)
        self._slot_combos: list[QComboBox] = []
        for idx in range(4):
            slay.addWidget(QLabel(f"D{idx + 1} Slot:"), 0, idx * 2)
            cmb = QComboBox()
            for slot in range(1, 6):
                cmb.addItem(f"Slot {slot}", slot)
            self._slot_combos.append(cmb)
            slay.addWidget(cmb, 0, idx * 2 + 1)
        sbtn_row = QHBoxLayout()
        btn_read_slots = QPushButton("Read Slots")
        btn_read_slots.clicked.connect(self.read_slots)
        btn_apply_slots = QPushButton("Apply Slots")
        btn_apply_slots.setProperty("class", "primary")
        btn_apply_slots.clicked.connect(self.apply_slots)
        sbtn_row.addWidget(btn_read_slots)
        sbtn_row.addWidget(btn_apply_slots)
        sbtn_row.addStretch()
        slay.addLayout(sbtn_row, 1, 0, 1, 8)
        root.addWidget(slots_box)

        root.addStretch()
        self._select_key(1)

    def on_profile_changed(self, _profile: int) -> None:
        self._select_key(self._current_index)

    def _use_badge(self) -> None:
        self.txt_image.clear()
        self._update_preview()

    def _current_cfg(self) -> DisplayKeyConfig:
        prof = self._config.get_profile(self._config.active_profile)
        return prof.display_keys.setdefault(str(self._current_index), DisplayKeyConfig())

    def _select_key(self, idx: int) -> None:
        self._current_index = idx
        if idx in self._key_btns:
            self._key_btns[idx].blockSignals(True)
            self._key_btns[idx].setChecked(True)
            self._key_btns[idx].blockSignals(False)
        dk = self._current_cfg()
        self.txt_label.setText(dk.text)
        self.txt_image.setText(dk.image_path)
        a_idx = self.cmb_action_type.findData(dk.action_type)
        self.cmb_action_type.setCurrentIndex(max(0, a_idx))
        self.txt_action_val.setText(dk.action_value)
        self._refresh_accent_btn(dk.accent_color)
        self._update_preview()

    def _refresh_accent_btn(self, hex_color: str) -> None:
        col = QColor(hex_color)
        lum = 0.299 * col.red() + 0.587 * col.green() + 0.114 * col.blue()
        fg = "#0f172a" if lum > 150 else "#f8fafc"
        self.btn_accent.setText(hex_color)
        self.btn_accent.setStyleSheet(
            f"background-color: {hex_color}; color: {fg}; font-weight: 600;"
        )

    def _pick_accent(self) -> None:
        dk = self._current_cfg()
        chosen = QColorDialog.getColor(QColor(dk.accent_color), self, "Badge Accent")
        if chosen.isValid():
            dk.accent_color = chosen.name()
            self._refresh_accent_btn(dk.accent_color)
            self._update_preview()

    def _browse_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Key Image", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)"
        )
        if path:
            self.txt_image.setText(path)
            self._update_preview()

    def _render_current_image(self) -> Image.Image:
        img_path = self.txt_image.text().strip()
        if img_path and Path(img_path).exists():
            with Image.open(img_path) as opened:
                return opened.convert("RGB").resize((72, 72), Image.Resampling.LANCZOS)
        dk = self._current_cfg()
        ac = QColor(dk.accent_color)
        bg = QColor(dk.bg_color)
        fg = QColor(dk.fg_color)
        return render_badge_image(
            self.txt_label.text() or f"D{self._current_index}",
            bg_color=(bg.red(), bg.green(), bg.blue()),
            fg_color=(fg.red(), fg.green(), fg.blue()),
            accent_color=(ac.red(), ac.green(), ac.blue()),
        )

    def _update_preview(self) -> None:
        img = self._render_current_image()
        pix = _pil_to_pixmap(img).scaled(144, 144, Qt.AspectRatioMode.KeepAspectRatio)
        self.lbl_preview.setPixmap(pix)

    def _save_current(self) -> None:
        dk = self._current_cfg()
        dk.text = self.txt_label.text().strip()
        dk.image_path = self.txt_image.text().strip()
        dk.action_type = str(self.cmb_action_type.currentData())
        dk.action_value = self.txt_action_val.text().strip()
        self._save_cfg()
        self._send({"cmd": "reload_config"})
        self.lbl_status.setText(f"Saved D{self._current_index} action")

    def _upload_current(self) -> None:
        self._save_current()
        asset_dir = default_config_path().parent / "generated"
        asset_dir.mkdir(parents=True, exist_ok=True)
        out_path = asset_dir / f"d{self._current_index}_p{self._config.active_profile}.png"
        self._render_current_image().save(out_path, "PNG")
        resp = self._send(
            {
                "cmd": "upload_display_key",
                "key_index": self._current_index,
                "profile": self._config.active_profile,
                "image_path": str(out_path),
            }
        )
        self.lbl_status.setText(
            f"Uploaded D{self._current_index}" if resp.get("ok") else f"Error: {resp.get('error')}"
        )

    def read_slots(self) -> None:
        resp = self._send({"cmd": "get_display_key_slots"})
        if not resp.get("ok"):
            self.lbl_status.setText(f"Slot read failed: {resp.get('error')}")
            return
        slots = resp.get("slots", [])
        for cmb, val in zip(self._slot_combos, slots):
            idx = cmb.findData(int(val))
            if idx >= 0:
                cmb.setCurrentIndex(idx)
        self.lbl_status.setText(f"Read slots: {slots}")

    def apply_slots(self) -> None:
        slots = [int(cmb.currentData()) for cmb in self._slot_combos]
        resp = self._send({"cmd": "set_display_key_slots", "slots": slots})
        self.lbl_status.setText(
            f"Applied slots: {slots}" if resp.get("ok") else f"Error: {resp.get('error')}"
        )
