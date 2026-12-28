"""Numpad Display Keys (D1..D4) OLED strip preview, editor, slots, and PC actions."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PIL import Image
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..config.store import AppConfig, DisplayKeyConfig, default_config_path
from ..protocol.display import BADGE_ICONS, BADGE_STYLES, render_badge_image
from .theme import make_hairline, make_section_header, make_vhairline, pil_to_pixmap, text_on_color

BADGE_STYLE_LABELS: list[tuple[str, str]] = [
    ("Framed", "framed"),
    ("Top Bar", "solid_bar"),
    ("Minimal", "minimal"),
    ("Split Header", "split"),
]

BADGE_ICON_LABELS: list[tuple[str, str]] = [
    ("None", ""),
    ("Play", "play"),
    ("Pause", "pause"),
    ("Next", "next"),
    ("Previous", "prev"),
    ("Mute", "mute"),
    ("Volume +", "vol_up"),
    ("Volume -", "vol_down"),
    ("Lock", "lock"),
    ("Mic", "mic"),
    ("Terminal", "terminal"),
    ("Web", "web"),
    ("Camera", "camera"),
    ("Record", "record"),
]

COLOR_PRESETS: list[tuple[str, str, str, str]] = [
    ("Gunmetal", "#161619", "#ececef", "#d97724"),
    ("Obsidian", "#0d1117", "#e6edf3", "#38bdf8"),
    ("Crimson", "#181314", "#f3ecec", "#dc4c4c"),
    ("Emerald", "#111715", "#e9f3ee", "#34d399"),
    ("Mono", "#141416", "#f4f4f6", "#a1a1aa"),
]

ACTION_HINTS: dict[str, str] = {
    "none": "No host action triggered when pressed.",
    "command": "Shell command executed on press, e.g. kitty or obs.",
    "media": "playerctl verb: play-pause, next, previous, or stop.",
    "volume": "wpctl adjustment: mute, +5%, or -5%.",
    "profile": "Target hardware profile slot number from 1 to 5.",
    "lock": "Locks the current desktop session (no value needed).",
    "url": "URL opened with xdg-open, e.g. https://example.org.",
}


def format_action_summary(dk: DisplayKeyConfig) -> str:
    """Short single-line summary for a tile subtitle under D1..D4."""
    atype = dk.action_type.strip().lower()
    aval = dk.action_value.strip()
    if atype == "none":
        return "unassigned"
    if atype == "lock":
        return "lock"
    if not aval:
        return atype
    summary = f"{atype}: {aval}" if atype in ("profile",) else aval
    return summary if len(summary) <= 14 else f"{summary[:13]}…"


class _OledKeyTile(QFrame):
    """Clickable 76x76 OLED hardware preview tile inside the numpad strip."""

    clicked = Signal(int)

    def __init__(self, key_index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._key_index = key_index
        self._selected = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(124, 134)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 8)
        lay.setSpacing(4)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.lbl_img = QLabel()
        self.lbl_img.setFixedSize(76, 76)
        self.lbl_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_img.setStyleSheet("background-color: #0d0d10; border: none;")

        self.lbl_tag = QLabel(f"D{key_index}")
        self.lbl_tag.setObjectName("MonoValue")
        self.lbl_tag.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.lbl_sub = QLabel("unassigned")
        self.lbl_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_sub.setStyleSheet(
            "color: #64646d; font-size: 7.5pt; background-color: transparent;"
        )

        lay.addWidget(self.lbl_img, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self.lbl_tag)
        lay.addWidget(self.lbl_sub)
        self.set_selected(False)

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        border = "#d97724" if selected else "#2a2a30"
        bg = "#1f1a16" if selected else "#141417"
        self.setStyleSheet(
            f"_OledKeyTile {{ background-color: {bg}; border: 1.5px solid {border}; border-radius: 6px; }}"
        )
        self.lbl_tag.setStyleSheet(
            f"color: {'#f2a15a' if selected else '#d4d4da'}; "
            'font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace; '
            "font-size: 8.5pt; font-weight: 700; background-color: transparent;"
        )
        self.lbl_sub.setStyleSheet(
            f"color: {'#b8a596' if selected else '#64646d'}; "
            'font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace; '
            "font-size: 7.5pt; background-color: transparent;"
        )

    def set_image(self, img: Image.Image) -> None:
        pix = pil_to_pixmap(img).scaled(76, 76, Qt.AspectRatioMode.KeepAspectRatio)
        self.lbl_img.setPixmap(pix)

    def set_subtitle(self, text: str) -> None:
        self.lbl_sub.setText(text)
        self.lbl_sub.setToolTip(text)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._key_index)


class DisplayKeysTab(QWidget):
    """Configure D1..D4 72x72 OLED display keys, active slots, and Linux PC actions."""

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
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(16)

        # Top 4-key OLED bezel strip
        root.addWidget(make_section_header("Numpad Display Strip", "72×72 RGB565"))
        bezel = QFrame()
        bezel.setObjectName("SurfacePanel")
        bezel_lay = QHBoxLayout(bezel)
        bezel_lay.setContentsMargins(20, 14, 20, 14)
        bezel_lay.setSpacing(18)
        bezel_lay.addStretch()

        self._tiles: dict[int, _OledKeyTile] = {}
        for i in range(1, 5):
            tile = _OledKeyTile(i)
            tile.clicked.connect(self._select_key)
            self._tiles[i] = tile
            bezel_lay.addWidget(tile)
        bezel_lay.addStretch()
        root.addWidget(bezel)

        # 2-column editor below
        cols = QHBoxLayout()
        cols.setSpacing(24)

        def _fl(txt: str) -> QLabel:
            lbl = QLabel(txt)
            lbl.setObjectName("FormLabel")
            return lbl

        # Left column: Artwork & badge editor
        left = QVBoxLayout()
        left.setSpacing(12)
        left.addWidget(make_section_header("Key Artwork", "2× preview"))

        art_top = QHBoxLayout()
        art_top.setSpacing(16)
        self.lbl_preview = QLabel()
        self.lbl_preview.setFixedSize(144, 144)
        self.lbl_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_preview.setStyleSheet(
            "border: 1px solid #3a3a42; border-radius: 6px; background-color: #0e0e10;"
        )
        art_top.addWidget(self.lbl_preview, 0, Qt.AlignmentFlag.AlignTop)

        art_form = QFormLayout()
        art_form.setHorizontalSpacing(12)
        art_form.setVerticalSpacing(10)

        self.txt_label = QLineEdit()
        self.txt_label.setPlaceholderText("PLAY or LINE1\\nLINE2")
        self.txt_label.textChanged.connect(self._update_preview)
        art_form.addRow(_fl("Text"), self.txt_label)

        self.cmb_style = QComboBox()
        for label, key in BADGE_STYLE_LABELS:
            if key in BADGE_STYLES:
                self.cmb_style.addItem(label, key)
        self.cmb_style.currentIndexChanged.connect(self._on_style_changed)
        art_form.addRow(_fl("Style"), self.cmb_style)

        self.cmb_icon = QComboBox()
        for label, key in BADGE_ICON_LABELS:
            if key in BADGE_ICONS:
                self.cmb_icon.addItem(label, key)
        self.cmb_icon.currentIndexChanged.connect(self._on_icon_changed)
        art_form.addRow(_fl("Icon"), self.cmb_icon)

        art_top.addLayout(art_form, 1)
        left.addLayout(art_top)

        # Colors & presets
        color_form = QFormLayout()
        color_form.setHorizontalSpacing(12)
        color_form.setVerticalSpacing(9)

        swatch_row = QHBoxLayout()
        swatch_row.setSpacing(8)
        self.btn_bg = QPushButton("#161619")
        self.btn_bg.setMinimumWidth(86)
        self.btn_bg.clicked.connect(lambda: self._pick_color("bg_color", "Badge Background"))
        self.btn_fg = QPushButton("#ececef")
        self.btn_fg.setMinimumWidth(86)
        self.btn_fg.clicked.connect(lambda: self._pick_color("fg_color", "Badge Text"))
        self.btn_accent = QPushButton("#d97724")
        self.btn_accent.setMinimumWidth(86)
        self.btn_accent.clicked.connect(lambda: self._pick_color("accent_color", "Badge Accent"))

        for cap, btn in (("Bg", self.btn_bg), ("Text", self.btn_fg), ("Accent", self.btn_accent)):
            pair = QVBoxLayout()
            pair.setSpacing(3)
            c_lbl = QLabel(cap)
            c_lbl.setObjectName("MutedText")
            pair.addWidget(c_lbl)
            pair.addWidget(btn)
            swatch_row.addLayout(pair)
        swatch_row.addStretch()
        color_form.addRow(_fl("Colors"), swatch_row)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        self._preset_buttons: list[QPushButton] = []
        for name, bg_hex, fg_hex, ac_hex in COLOR_PRESETS:
            pbtn = QPushButton(name)
            pbtn.setProperty("class", "ghost")
            pbtn.setStyleSheet(
                f"padding: 4px 8px; font-size: 7.8pt; border-left: 3px solid {ac_hex};"
            )
            pbtn.clicked.connect(
                lambda _c=False, b=bg_hex, f=fg_hex, a=ac_hex, n=name: self.apply_preset(b, f, a, n)
            )
            self._preset_buttons.append(pbtn)
            preset_row.addWidget(pbtn)
        preset_row.addStretch()
        color_form.addRow(_fl("Presets"), preset_row)

        img_row = QHBoxLayout()
        img_row.setSpacing(6)
        self.txt_image = QLineEdit()
        self.txt_image.setPlaceholderText("Optional custom PNG/JPG path")
        btn_browse = QPushButton("Browse")
        btn_browse.clicked.connect(self._browse_image)
        btn_clear_img = QPushButton("Use Badge")
        btn_clear_img.setProperty("class", "ghost")
        btn_clear_img.clicked.connect(self._use_badge)
        img_row.addWidget(self.txt_image, 1)
        img_row.addWidget(btn_browse)
        img_row.addWidget(btn_clear_img)
        color_form.addRow(_fl("Image"), img_row)
        left.addLayout(color_form)

        up_row = QHBoxLayout()
        up_row.setSpacing(8)
        btn_upload = QPushButton("Upload to Key")
        btn_upload.setProperty("class", "primary")
        btn_upload.clicked.connect(self._upload_current)
        btn_upload_all = QPushButton("Upload All 4")
        btn_upload_all.clicked.connect(self._upload_all)
        up_row.addWidget(btn_upload)
        up_row.addWidget(btn_upload_all)
        up_row.addStretch()
        left.addLayout(up_row)
        left.addStretch()

        # Right column: Linux PC action + hardware slot selector
        right = QVBoxLayout()
        right.setSpacing(12)
        right.addWidget(make_section_header("Linux PC Action", "host daemon"))
        aform = QFormLayout()
        aform.setHorizontalSpacing(14)
        aform.setVerticalSpacing(10)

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
        self.cmb_action_type.currentIndexChanged.connect(self._update_action_hint)
        aform.addRow(_fl("Action"), self.cmb_action_type)

        self.txt_action_val = QLineEdit()
        self.txt_action_val.setPlaceholderText("play-pause, mute, kitty, 2, or https://...")
        aform.addRow(_fl("Value"), self.txt_action_val)
        right.addLayout(aform)

        self.lbl_action_hint = QLabel("")
        self.lbl_action_hint.setObjectName("MutedText")
        self.lbl_action_hint.setWordWrap(True)
        right.addWidget(self.lbl_action_hint)

        save_row = QHBoxLayout()
        btn_save = QPushButton("Save Action")
        btn_save.clicked.connect(self._save_current)
        save_row.addWidget(btn_save)
        save_row.addStretch()
        right.addLayout(save_row)

        right.addSpacing(10)
        right.addWidget(make_hairline())
        right.addSpacing(6)
        right.addWidget(make_section_header("Active Picture Mode", "0 = profile, 1..30 = gallery"))

        sgrid = QGridLayout()
        sgrid.setHorizontalSpacing(10)
        sgrid.setVerticalSpacing(8)
        self._slot_combos: list[QComboBox] = []
        for idx in range(4):
            sgrid.addWidget(_fl(f"D{idx + 1}"), 0, idx * 2)
            cmb = QComboBox()
            cmb.addItem("Auto", 0)
            for slot in range(1, 31):
                cmb.addItem(f"G{slot}", slot)
            cmb.setToolTip(
                "0 (Auto) = active profile image, 1..30 (G1..G30) = shared gallery override"
            )
            self._slot_combos.append(cmb)
            sgrid.addWidget(cmb, 0, idx * 2 + 1)
        right.addLayout(sgrid)

        sbtn_row = QHBoxLayout()
        sbtn_row.setSpacing(8)
        btn_read_slots = QPushButton("Read")
        btn_read_slots.setProperty("class", "ghost")
        btn_read_slots.clicked.connect(self.read_slots)
        btn_apply_slots = QPushButton("Apply")
        btn_apply_slots.clicked.connect(self.apply_slots)
        sbtn_row.addWidget(btn_read_slots)
        sbtn_row.addWidget(btn_apply_slots)
        sbtn_row.addStretch()
        right.addLayout(sbtn_row)

        right.addSpacing(8)
        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("MutedText")
        self.lbl_status.setWordWrap(True)
        right.addWidget(self.lbl_status)
        right.addStretch()

        cols.addLayout(left, 11)
        cols.addWidget(make_vhairline())
        cols.addLayout(right, 9)
        root.addLayout(cols, 1)

        self._refresh_all_tiles()
        self._select_key(1)

    def on_profile_changed(self, _profile: int) -> None:
        self._refresh_all_tiles()
        self._select_key(self._current_index)

    def _use_badge(self) -> None:
        self.txt_image.clear()
        self._update_preview()

    def _key_cfg(self, idx: int) -> DisplayKeyConfig:
        prof = self._config.get_profile(self._config.active_profile)
        return prof.display_keys.setdefault(str(idx), DisplayKeyConfig())

    def _current_cfg(self) -> DisplayKeyConfig:
        return self._key_cfg(self._current_index)

    def _render_key_image(self, idx: int, text_override: str | None = None) -> Image.Image:
        dk = self._key_cfg(idx)
        img_path = self.txt_image.text().strip() if idx == self._current_index else dk.image_path
        if img_path and Path(img_path).exists():
            try:
                with Image.open(img_path) as opened:
                    return opened.convert("RGB").resize((72, 72), Image.Resampling.LANCZOS)
            except OSError:
                pass
        ac = QColor(dk.accent_color)
        bg = QColor(dk.bg_color)
        fg = QColor(dk.fg_color)
        label = text_override if text_override is not None else (dk.text or f"D{idx}")
        return render_badge_image(
            label if label or dk.icon else f"D{idx}",
            bg_color=(bg.red(), bg.green(), bg.blue()),
            fg_color=(fg.red(), fg.green(), fg.blue()),
            accent_color=(ac.red(), ac.green(), ac.blue()),
            style=dk.badge_style,
            icon=dk.icon,
        )

    def _refresh_all_tiles(self) -> None:
        for idx, tile in self._tiles.items():
            dk = self._key_cfg(idx)
            tile.set_image(self._render_key_image(idx))
            tile.set_subtitle(format_action_summary(dk))

    def _select_key(self, idx: int) -> None:
        self._current_index = idx
        for k_idx, tile in self._tiles.items():
            tile.set_selected(k_idx == idx)
        dk = self._current_cfg()
        self.txt_label.blockSignals(True)
        self.txt_label.setText(dk.text)
        self.txt_label.blockSignals(False)

        self.cmb_style.blockSignals(True)
        s_idx = self.cmb_style.findData(dk.badge_style)
        self.cmb_style.setCurrentIndex(max(0, s_idx))
        self.cmb_style.blockSignals(False)

        self.cmb_icon.blockSignals(True)
        i_idx = self.cmb_icon.findData(dk.icon)
        self.cmb_icon.setCurrentIndex(max(0, i_idx))
        self.cmb_icon.blockSignals(False)

        self.txt_image.setText(dk.image_path)
        a_idx = self.cmb_action_type.findData(dk.action_type)
        self.cmb_action_type.setCurrentIndex(max(0, a_idx))
        self.txt_action_val.setText(dk.action_value)
        self._update_action_hint()
        self._refresh_color_buttons(dk)
        self._update_preview()

    def _refresh_swatch(self, btn: QPushButton, hex_color: str) -> None:
        mono = '"JetBrains Mono", "DejaVu Sans Mono", monospace'
        btn.setText(hex_color)
        btn.setStyleSheet(
            f"background-color: {hex_color}; color: {text_on_color(hex_color)}; "
            f"border: 1px solid #3a3a42; font-family: {mono}; font-weight: 600; font-size: 8pt;"
        )

    def _refresh_color_buttons(self, dk: DisplayKeyConfig) -> None:
        self._refresh_swatch(self.btn_bg, dk.bg_color)
        self._refresh_swatch(self.btn_fg, dk.fg_color)
        self._refresh_swatch(self.btn_accent, dk.accent_color)

    def _pick_color(self, attr: str, title: str) -> None:
        dk = self._current_cfg()
        current_hex = str(getattr(dk, attr))
        chosen = QColorDialog.getColor(QColor(current_hex), self, title)
        if chosen.isValid():
            setattr(dk, attr, chosen.name())
            self._refresh_color_buttons(dk)
            self._update_preview()

    def apply_preset(self, bg_hex: str, fg_hex: str, accent_hex: str, name: str = "") -> None:
        dk = self._current_cfg()
        dk.bg_color = bg_hex
        dk.fg_color = fg_hex
        dk.accent_color = accent_hex
        self._refresh_color_buttons(dk)
        self._update_preview()
        if name:
            self.lbl_status.setText(f"applied {name.lower()} palette to D{self._current_index}")

    def _on_style_changed(self) -> None:
        self._current_cfg().badge_style = str(self.cmb_style.currentData())
        self._update_preview()

    def _on_icon_changed(self) -> None:
        self._current_cfg().icon = str(self.cmb_icon.currentData())
        self._update_preview()

    def _update_action_hint(self) -> None:
        key = str(self.cmb_action_type.currentData() or "none")
        self.lbl_action_hint.setText(ACTION_HINTS.get(key, ""))
        self.txt_action_val.setEnabled(key not in ("none", "lock"))

    def _browse_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Key Image", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)"
        )
        if path:
            self.txt_image.setText(path)
            self._update_preview()

    def _render_current_image(self) -> Image.Image:
        return self._render_key_image(self._current_index, text_override=self.txt_label.text())

    def _update_preview(self) -> None:
        img = self._render_current_image()
        pix = pil_to_pixmap(img).scaled(144, 144, Qt.AspectRatioMode.KeepAspectRatio)
        self.lbl_preview.setPixmap(pix)
        if self._current_index in self._tiles:
            self._tiles[self._current_index].set_image(img)

    def _save_current(self) -> None:
        dk = self._current_cfg()
        dk.text = self.txt_label.text().strip()
        dk.badge_style = str(self.cmb_style.currentData())
        dk.icon = str(self.cmb_icon.currentData())
        dk.image_path = self.txt_image.text().strip()
        dk.action_type = str(self.cmb_action_type.currentData())
        dk.action_value = self.txt_action_val.text().strip()
        self._save_cfg()
        self._send({"cmd": "reload_config"})
        if self._current_index in self._tiles:
            self._tiles[self._current_index].set_subtitle(format_action_summary(dk))
        self.lbl_status.setText(f"saved D{self._current_index}")

    def _upload_key(self, idx: int) -> dict[str, Any]:
        asset_dir = default_config_path().parent / "generated"
        asset_dir.mkdir(parents=True, exist_ok=True)
        out_path = asset_dir / f"d{idx}_p{self._config.active_profile}.png"
        self._render_key_image(idx).save(out_path, "PNG")
        return self._send(
            {
                "cmd": "upload_display_key",
                "key_index": idx,
                "profile": self._config.active_profile,
                "image_path": str(out_path),
            }
        )

    def _save_before_upload(self) -> bool:
        """Save, and stop the upload if saving picked up a profile switch made elsewhere."""
        profile = self._config.active_profile
        self._save_current()
        if self._config.active_profile == profile:
            return True
        self.lbl_status.setText("active profile changed, check the keys and upload again")
        return False

    def _upload_current(self) -> None:
        if not self._save_before_upload():
            return
        resp = self._upload_key(self._current_index)
        self.lbl_status.setText(
            f"uploaded D{self._current_index}" if resp.get("ok") else f"error: {resp.get('error')}"
        )

    def _upload_all(self) -> None:
        if not self._save_before_upload():
            return
        errors: list[str] = []
        for idx in range(1, 5):
            resp = self._upload_key(idx)
            if not resp.get("ok"):
                errors.append(f"D{idx}: {resp.get('error')}")
        if errors:
            self.lbl_status.setText("upload errors: " + ", ".join(errors))
        else:
            self.lbl_status.setText("uploaded D1..D4")

    def read_slots(self) -> None:
        resp = self._send({"cmd": "get_display_key_slots"})
        if not resp.get("ok"):
            self.lbl_status.setText(f"slot read failed: {resp.get('error')}")
            return
        slots = resp.get("slots", [])
        for cmb, val in zip(self._slot_combos, slots):
            idx = cmb.findData(int(val))
            if idx >= 0:
                cmb.setCurrentIndex(idx)
        self.lbl_status.setText(f"read slots: {slots}")

    def apply_slots(self) -> None:
        slots = [int(cmb.currentData()) for cmb in self._slot_combos]
        resp = self._send({"cmd": "set_display_key_slots", "slots": slots})
        self.lbl_status.setText(
            f"applied slots: {slots}" if resp.get("ok") else f"error: {resp.get('error')}"
        )
