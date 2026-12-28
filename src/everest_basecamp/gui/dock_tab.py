"""Media Dock configuration page with balanced 2-column industrial layout."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PIL import Image
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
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
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..config.store import AppConfig, DockActionConfig
from ..protocol.constants import DOCK_BANNER_SIZE, DOCK_BUTTON_NAMES, DOCK_SCREENSAVER_SIZE
from ..protocol.display import render_banner_image
from ..protocol.dock import SCREENSAVER_TYPES
from ..protocol.lighting import parse_hex_color
from .theme import (
    TelemetryRow,
    make_hairline,
    make_section_header,
    make_vhairline,
    pil_to_pixmap,
    text_on_color,
)

MENU_LABELS: list[tuple[str, str]] = [
    ("clock", "Clock / Timer"),
    ("profile", "Profiles"),
    ("lighting", "Lighting"),
    ("volume", "Volume"),
    ("brightness", "Brightness"),
    ("pc_info", "PC Info"),
    ("apm", "APM Counter"),
    ("custom_mode", "Custom Mode"),
]

DOCK_BUTTON_LABELS: list[tuple[str, str]] = [
    ("prev", "Prev Track Button"),
    ("play_pause", "Play / Pause Button"),
    ("next", "Next Track Button"),
    ("mute", "Mute Button"),
    ("scroll_left", "Dial Rotate Left"),
    ("scroll_right", "Dial Rotate Right"),
]


def _render_screensaver_pixmap(accent_hex: str, label: str, w: int = 168, h: int = 143) -> QPixmap:
    pix = QPixmap(w, h)
    pix.fill(QColor("#101012"))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor("#2a2a30"), 1.0))
    painter.drawRect(0, 0, w - 1, h - 1)
    ring_size = min(w, h) - 38.0
    rx = (w - ring_size) / 2.0
    ry = (h - ring_size) / 2.0
    painter.setPen(QPen(QColor(accent_hex), 2.0))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(QRectF(rx, ry, ring_size, ring_size))
    font = QFont("DejaVu Sans Mono", 8)
    font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(font)
    painter.setPen(QColor("#d4d4da"))
    short = label.replace("_", " ").upper()[:14] or "DIAL"
    painter.drawText(QRectF(0, 0, w, h), Qt.AlignmentFlag.AlignCenter, short)
    painter.end()
    return pix


class DockTab(QWidget):
    """Manage all Media Dock apps, clock, display/power, artwork previews, and Custom Mode."""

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
        self._menu_color = config.dock.menu_color or "#d97724"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        root = QVBoxLayout(container)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        cols = QHBoxLayout()
        cols.setSpacing(24)

        def _fl(txt: str) -> QLabel:
            lbl = QLabel(txt)
            lbl.setObjectName("FormLabel")
            return lbl

        # ---------------- Left Column: Menus, Clock, Display & Power ----------------
        left = QVBoxLayout()
        left.setSpacing(12)

        left.addWidget(make_section_header("Dial Menus"))
        mgrid = QGridLayout()
        mgrid.setHorizontalSpacing(14)
        mgrid.setVerticalSpacing(6)
        self._menu_checks: dict[str, QCheckBox] = {}
        for idx, (key, label) in enumerate(MENU_LABELS):
            chk = QCheckBox(label)
            chk.setChecked(bool(config.dock.menus.get(key, True)))
            chk.toggled.connect(lambda checked, k=key: self._guard_last_menu(k, checked))
            self._menu_checks[key] = chk
            mgrid.addWidget(chk, idx // 2, idx % 2)
        left.addLayout(mgrid)

        color_row = QHBoxLayout()
        color_row.addWidget(_fl("Accent Color"))
        self.btn_menu_color = QPushButton()
        self.btn_menu_color.setFixedWidth(104)
        self.btn_menu_color.clicked.connect(self._pick_menu_color)
        self._refresh_color_button()
        color_row.addWidget(self.btn_menu_color)
        color_row.addStretch()
        left.addLayout(color_row)

        left.addSpacing(4)
        left.addWidget(make_section_header("Clock & Timer"))
        clk_row = QHBoxLayout()
        clk_row.setSpacing(14)
        self.chk_digital = QCheckBox("Digital")
        self.chk_digital.setChecked(config.dock.is_digital_clock)
        self.chk_12hr = QCheckBox("12h")
        self.chk_12hr.setChecked(config.dock.is_12hr)
        self.chk_notify_timer = QCheckBox("Notify on timer end")
        self.chk_notify_timer.setChecked(config.dock.notify_timer_end)
        btn_sync = QPushButton("Sync Clock")
        btn_sync.setProperty("class", "ghost")
        btn_sync.clicked.connect(self._sync_clock)
        clk_row.addWidget(self.chk_digital)
        clk_row.addWidget(self.chk_12hr)
        clk_row.addWidget(self.chk_notify_timer)
        clk_row.addStretch()
        clk_row.addWidget(btn_sync)
        left.addLayout(clk_row)

        left.addSpacing(4)
        left.addWidget(make_section_header("Display & Power"))
        dform = QFormLayout()
        dform.setHorizontalSpacing(16)
        dform.setVerticalSpacing(8)

        self.chk_ss_en = QCheckBox("Enable screensaver")
        self.chk_ss_en.setChecked(config.dock.screensaver_enabled)
        dform.addRow(_fl("Screensaver"), self.chk_ss_en)

        self.cmb_ss_type = QComboBox()
        for name in SCREENSAVER_TYPES:
            self.cmb_ss_type.addItem(name.replace("_", " ").title(), name)
        t_idx = self.cmb_ss_type.findData(config.dock.screensaver_type)
        if t_idx >= 0:
            self.cmb_ss_type.setCurrentIndex(t_idx)
        self.cmb_ss_type.currentIndexChanged.connect(self._update_ss_preview)
        dform.addRow(_fl("Idle View"), self.cmb_ss_type)

        self.spn_ss_delay = QSpinBox()
        self.spn_ss_delay.setRange(5, 1800)
        self.spn_ss_delay.setValue(config.dock.screensaver_delay_sec)
        self.spn_ss_delay.setSuffix(" s")
        dform.addRow(_fl("Idle Delay"), self.spn_ss_delay)

        to_row = QHBoxLayout()
        self.chk_to_en = QCheckBox("Turn off after")
        self.chk_to_en.setChecked(config.dock.turn_off_enabled)
        self.spn_to_delay = QSpinBox()
        self.spn_to_delay.setRange(5, 1800)
        self.spn_to_delay.setValue(config.dock.turn_off_sec)
        self.spn_to_delay.setSuffix(" s")
        to_row.addWidget(self.chk_to_en)
        to_row.addWidget(self.spn_to_delay)
        to_row.addStretch()
        dform.addRow(_fl("Sleep"), to_row)

        self.spn_pixel_shift = QSpinBox()
        self.spn_pixel_shift.setRange(0, 200)
        self.spn_pixel_shift.setValue(config.dock.pixel_shift_time)
        self.spn_pixel_shift.setSuffix(" s")
        dform.addRow(_fl("Pixel Shift"), self.spn_pixel_shift)

        self.chk_disp_sync = QCheckBox("Follow keyboard LED brightness")
        self.chk_disp_sync.setChecked(config.dock.display_brightness_sync)
        self.chk_disp_sync.toggled.connect(self._on_disp_sync_toggled)
        dform.addRow(_fl("Brightness"), self.chk_disp_sync)

        bright_row = QHBoxLayout()
        self.sld_disp_bright = QSlider(Qt.Orientation.Horizontal)
        self.sld_disp_bright.setRange(0, 100)
        self.sld_disp_bright.setValue(config.dock.display_brightness)
        self.lbl_disp_bright = QLabel(f"{config.dock.display_brightness}%")
        self.lbl_disp_bright.setObjectName("MonoValue")
        self.lbl_disp_bright.setFixedWidth(40)
        self.lbl_disp_bright.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.sld_disp_bright.valueChanged.connect(lambda v: self.lbl_disp_bright.setText(f"{v}%"))
        bright_row.addWidget(self.sld_disp_bright, 1)
        bright_row.addWidget(self.lbl_disp_bright)
        self._on_disp_sync_toggled(self.chk_disp_sync.isChecked())
        dform.addRow(_fl("Level"), bright_row)
        left.addLayout(dform)

        apply_row = QHBoxLayout()
        btn_apply_all = QPushButton("Apply && Save Settings")
        btn_apply_all.setProperty("class", "primary")
        btn_apply_all.clicked.connect(self._apply_dock_settings)
        apply_row.addWidget(btn_apply_all)
        apply_row.addStretch()
        left.addLayout(apply_row)

        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("MutedText")
        left.addWidget(self.lbl_status)
        left.addStretch()

        # ---------------- Right Column: Telemetry, Artwork Previews, Custom Mode ----------------
        right = QVBoxLayout()
        right.setSpacing(12)

        right.addWidget(make_section_header("Live Dial & Telemetry"))
        top_meta = QHBoxLayout()
        top_meta.addWidget(_fl("Active"))
        self.lbl_active_app = QLabel("Idle")
        self.lbl_active_app.setObjectName("MonoValue")
        top_meta.addWidget(self.lbl_active_app)
        top_meta.addStretch()
        self.chk_push = QCheckBox("Live push")
        self.chk_push.setChecked(config.dock.push_telemetry)
        btn_sync_hw = QPushButton("Sync from HW")
        btn_sync_hw.setProperty("class", "ghost")
        btn_sync_hw.clicked.connect(self.sync_from_hardware)
        top_meta.addWidget(self.chk_push)
        top_meta.addWidget(btn_sync_hw)
        right.addLayout(top_meta)

        self.bar_cpu = TelemetryRow("CPU")
        self.bar_gpu = TelemetryRow("GPU")
        self.bar_ram = TelemetryRow("RAM")
        self.bar_disk = TelemetryRow("Disk")
        self.bar_net = TelemetryRow("Net")
        self.bar_vol = TelemetryRow("Volume")
        self.bar_apm = TelemetryRow("APM", maximum=999)
        self.bar_apm.set_reading(0, "0 KPM")
        for meter in (
            self.bar_cpu,
            self.bar_gpu,
            self.bar_ram,
            self.bar_disk,
            self.bar_net,
            self.bar_vol,
            self.bar_apm,
        ):
            right.addWidget(meter)

        right.addSpacing(4)
        right.addWidget(make_section_header("Dial Artwork", "240×204 · 128×32"))

        art_row = QHBoxLayout()
        art_row.setSpacing(14)

        # Dial screensaver bezel preview (scaled cleanly to 168x143)
        ss_bezel = QFrame()
        ss_bezel.setObjectName("SurfacePanel")
        ss_bezel.setFixedSize(176, 151)
        ssb_lay = QVBoxLayout(ss_bezel)
        ssb_lay.setContentsMargins(4, 4, 4, 4)
        self.lbl_ss_preview = QLabel()
        self.lbl_ss_preview.setFixedSize(168, 143)
        self.lbl_ss_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_ss_preview.setStyleSheet("background-color: #101012; border: none;")
        ssb_lay.addWidget(self.lbl_ss_preview)
        art_row.addWidget(ss_bezel)

        art_ctrls = QVBoxLayout()
        art_ctrls.setSpacing(7)
        ss_input_row = QHBoxLayout()
        self.txt_ss_img = QLineEdit(config.dock.screensaver_image)
        self.txt_ss_img.setPlaceholderText("240×204 image path")
        self.txt_ss_img.textChanged.connect(self._update_ss_preview)
        btn_pick = QPushButton("Browse")
        btn_pick.clicked.connect(self._browse_ss)
        ss_input_row.addWidget(self.txt_ss_img, 1)
        ss_input_row.addWidget(btn_pick)
        art_ctrls.addLayout(ss_input_row)

        ss_btn_row = QHBoxLayout()
        btn_up = QPushButton("Upload Dial")
        btn_up.clicked.connect(self._upload_ss)
        btn_reset = QPushButton("Reset")
        btn_reset.setProperty("class", "danger")
        btn_reset.clicked.connect(self._reset_ss)
        ss_btn_row.addWidget(btn_up)
        ss_btn_row.addWidget(btn_reset)
        ss_btn_row.addStretch()
        art_ctrls.addLayout(ss_btn_row)

        art_ctrls.addWidget(make_hairline())

        self.lbl_banner_preview = QLabel()
        self.lbl_banner_preview.setFixedSize(216, 54)
        self.lbl_banner_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_banner_preview.setStyleSheet(
            "border: 1px solid #2a2a30; border-radius: 4px; background-color: #101012;"
        )
        art_ctrls.addWidget(self.lbl_banner_preview)

        banner_row = QHBoxLayout()
        banner_row.setSpacing(6)
        self.cmb_banner_prof = QComboBox()
        for prof_idx in range(1, 6):
            self.cmb_banner_prof.addItem(f"P{prof_idx}", prof_idx)
        self.txt_banner = QLineEdit()
        self.txt_banner.setPlaceholderText("Banner text or image")
        self.txt_banner.textChanged.connect(self._update_banner_preview)
        btn_ban_browse = QPushButton("Browse")
        btn_ban_browse.clicked.connect(self._browse_banner)
        btn_ban_up = QPushButton("Upload")
        btn_ban_up.clicked.connect(self._upload_banner)
        banner_row.addWidget(self.cmb_banner_prof)
        banner_row.addWidget(self.txt_banner, 1)
        banner_row.addWidget(btn_ban_browse)
        banner_row.addWidget(btn_ban_up)
        art_ctrls.addLayout(banner_row)

        art_row.addLayout(art_ctrls, 1)
        right.addLayout(art_row)

        right.addSpacing(4)
        right.addWidget(make_section_header("Custom Mode Actions"))
        cact_form = QFormLayout()
        cact_form.setHorizontalSpacing(14)
        cact_form.setVerticalSpacing(7)
        self.cmb_dock_btn = QComboBox()
        for key, label in DOCK_BUTTON_LABELS:
            self.cmb_dock_btn.addItem(label, key)
        self.cmb_dock_btn.currentIndexChanged.connect(self._load_selected_dock_action)

        self.cmb_dock_action = QComboBox()
        for label, key in [
            ("None", "none"),
            ("Run Command", "command"),
            ("Media (playerctl)", "media"),
            ("Volume (wpctl)", "volume"),
            ("Switch Profile (1..5)", "profile"),
            ("Lock Session", "lock"),
            ("Open URL", "url"),
        ]:
            self.cmb_dock_action.addItem(label, key)

        val_row = QHBoxLayout()
        self.txt_dock_action_val = QLineEdit()
        self.txt_dock_action_val.setPlaceholderText("play-pause, mute, kitty, 2, or URL")
        btn_save_act = QPushButton("Save")
        btn_save_act.clicked.connect(self._save_dock_action)
        val_row.addWidget(self.txt_dock_action_val, 1)
        val_row.addWidget(btn_save_act)

        cact_form.addRow(_fl("Control"), self.cmb_dock_btn)
        cact_form.addRow(_fl("Action"), self.cmb_dock_action)
        cact_form.addRow(_fl("Value"), val_row)
        right.addLayout(cact_form)
        right.addStretch()

        cols.addLayout(left, 10)
        cols.addWidget(make_vhairline())
        cols.addLayout(right, 11)
        root.addLayout(cols, 1)

        scroll.setWidget(container)
        outer.addWidget(scroll)
        self._load_selected_dock_action()
        self._update_banner_preview()
        self._update_ss_preview()

    def on_profile_changed(self, profile: int) -> None:
        self._load_selected_dock_action()
        idx = self.cmb_banner_prof.findData(profile)
        if idx >= 0:
            self.cmb_banner_prof.setCurrentIndex(idx)

    def _guard_last_menu(self, changed_key: str, checked: bool) -> None:
        if checked:
            return
        if not any(chk.isChecked() for chk in self._menu_checks.values()):
            chk = self._menu_checks[changed_key]
            chk.blockSignals(True)
            chk.setChecked(True)
            chk.blockSignals(False)
            self.lbl_status.setText("at least one dial app must stay enabled")

    def _refresh_color_button(self) -> None:
        mono = '"JetBrains Mono", "DejaVu Sans Mono", monospace'
        self.btn_menu_color.setText(self._menu_color)
        self.btn_menu_color.setStyleSheet(
            f"background-color: {self._menu_color}; color: {text_on_color(self._menu_color)}; "
            f"border: 1px solid #3a3a42; font-family: {mono}; font-weight: 600;"
        )

    def _pick_menu_color(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._menu_color), self, "Select Dial Accent Color")
        if chosen.isValid():
            self._menu_color = chosen.name()
            self._refresh_color_button()
            self._update_banner_preview()
            self._update_ss_preview()

    def _on_disp_sync_toggled(self, synced: bool) -> None:
        self.sld_disp_bright.setEnabled(not synced)

    def _load_selected_dock_action(self) -> None:
        key = str(self.cmb_dock_btn.currentData())
        prof = self._config.get_profile(self._config.active_profile)
        binding = prof.dock_custom_actions.get(key, DockActionConfig())
        idx = self.cmb_dock_action.findData(binding.action_type)
        self.cmb_dock_action.setCurrentIndex(max(0, idx))
        self.txt_dock_action_val.setText(binding.action_value)

    def _save_dock_action(self) -> None:
        key = str(self.cmb_dock_btn.currentData())
        if key not in DOCK_BUTTON_NAMES:
            return
        prof = self._config.get_profile(self._config.active_profile)
        prof.dock_custom_actions[key] = DockActionConfig(
            action_type=str(self.cmb_dock_action.currentData()),
            action_value=self.txt_dock_action_val.text().strip(),
        )
        self._save_cfg()
        self._send({"cmd": "reload_config"})
        self.lbl_status.setText(
            f"saved custom action: {key} (profile {self._config.active_profile})"
        )

    def _update_ss_preview(self) -> None:
        raw = self.txt_ss_img.text().strip()
        if raw and Path(raw).is_file():
            try:
                with Image.open(raw) as opened:
                    img = opened.convert("RGB").resize(
                        DOCK_SCREENSAVER_SIZE, Image.Resampling.LANCZOS
                    )
                pix = pil_to_pixmap(img).scaled(168, 143, Qt.AspectRatioMode.KeepAspectRatio)
                self.lbl_ss_preview.setPixmap(pix)
                return
            except OSError:
                self.lbl_ss_preview.setPixmap(
                    _render_screensaver_pixmap(self._menu_color, "invalid")
                )
                return
        ss_type = str(self.cmb_ss_type.currentData() or "digital_clock")
        self.lbl_ss_preview.setPixmap(_render_screensaver_pixmap(self._menu_color, ss_type))

    def _update_banner_preview(self) -> None:
        raw = self.txt_banner.text().strip()
        if raw and Path(raw).is_file():
            try:
                with Image.open(raw) as opened:
                    img = opened.convert("RGB").resize(DOCK_BANNER_SIZE, Image.Resampling.LANCZOS)
            except OSError:
                img = render_banner_image("INVALID", accent_color=parse_hex_color(self._menu_color))
        else:
            label = raw or f"PROFILE {self.cmb_banner_prof.currentData() or 1}"
            img = render_banner_image(label, accent_color=parse_hex_color(self._menu_color))
        pix = pil_to_pixmap(img).scaled(216, 54, Qt.AspectRatioMode.KeepAspectRatio)
        self.lbl_banner_preview.setPixmap(pix)

    def apply_telemetry(self, resp: dict[str, Any]) -> None:
        t = resp.get("telemetry", {})
        menu_name = str(resp.get("dock_menu_name", "idle")).replace("_", " ").title()
        menu_idx = resp.get("dock_menu_index", 0)
        self.lbl_active_app.setText(f"{menu_name} ({menu_idx})")

        cpu = int(t.get("cpu_pct", 0))
        cpu_t = int(t.get("cpu_temp_c", 0))
        self.bar_cpu.set_reading(cpu, f"{cpu}%  {cpu_t}°C" if cpu_t else f"{cpu}%")

        gpu = int(t.get("gpu_pct", 0))
        gpu_t = int(t.get("gpu_temp_c", 0))
        self.bar_gpu.set_reading(gpu, f"{gpu}%  {gpu_t}°C" if gpu_t else f"{gpu}%")

        ram = int(t.get("ram_pct", 0))
        self.bar_ram.set_reading(ram, f"{ram}%")

        disk = int(t.get("disk_pct", 0))
        self.bar_disk.set_reading(disk, f"{disk}%")

        net = int(t.get("net_pct", 0))
        self.bar_net.set_reading(net, f"{net}%")

        vol = int(t.get("volume_pct", 0))
        muted = bool(t.get("muted", False))
        self.bar_vol.set_reading(0 if muted else vol, "muted" if muted else f"{vol}%")

        kpm = max(0, min(999, int(t.get("kpm", 0))))
        self.bar_apm.set_reading(kpm, f"{kpm} KPM")

    def refresh_telemetry(self) -> None:
        resp = self._send({"cmd": "telemetry"})
        if resp.get("ok"):
            self.apply_telemetry(resp)

    def sync_from_hardware(self) -> None:
        resp = self._send({"cmd": "get_dock_settings"})
        if not resp.get("ok"):
            self.lbl_status.setText(f"sync skipped: {resp.get('error')}")
            return
        d = resp.get("dock", {})
        menus = d.get("menus", {})
        for key, chk in self._menu_checks.items():
            if key in menus:
                chk.blockSignals(True)
                chk.setChecked(bool(menus[key]))
                chk.blockSignals(False)
        if d.get("menu_color"):
            self._menu_color = str(d["menu_color"])
            self._refresh_color_button()
            self._update_banner_preview()
            self._update_ss_preview()
        self.chk_digital.setChecked(bool(d.get("is_digital_clock", True)))
        self.chk_12hr.setChecked(bool(d.get("is_12hr", False)))
        self.chk_ss_en.setChecked(bool(d.get("screensaver_enabled", True)))
        idx = self.cmb_ss_type.findData(str(d.get("screensaver_type", "digital_clock")))
        if idx >= 0:
            self.cmb_ss_type.setCurrentIndex(idx)
        self.spn_ss_delay.setValue(int(d.get("screensaver_delay_sec", 60)))
        self.chk_to_en.setChecked(bool(d.get("turn_off_enabled", False)))
        self.spn_to_delay.setValue(int(d.get("turn_off_sec", 300)))
        self.spn_pixel_shift.setValue(int(d.get("pixel_shift_time", 60)))
        self.chk_disp_sync.setChecked(bool(d.get("display_brightness_sync", True)))
        self.sld_disp_bright.setValue(int(d.get("display_brightness", 100)))
        if "notify_timer_end" in d:
            self.chk_notify_timer.setChecked(bool(d["notify_timer_end"]))
        if "push_telemetry" in d:
            self.chk_push.setChecked(bool(d["push_telemetry"]))
        menu_name = str(d.get("menu_name", "idle")).replace("_", " ").title()
        self.lbl_active_app.setText(f"{menu_name} ({d.get('menu_index', 0)})")
        self.lbl_status.setText("synced from hardware")

    def _sync_clock(self) -> None:
        self._config.dock.is_digital_clock = self.chk_digital.isChecked()
        self._config.dock.is_12hr = self.chk_12hr.isChecked()
        self._save_cfg()
        resp = self._send(
            {
                "cmd": "sync_clock",
                "is_digital": self._config.dock.is_digital_clock,
                "is_12hr": self._config.dock.is_12hr,
            }
        )
        self.lbl_status.setText("clock synced" if resp.get("ok") else f"error: {resp.get('error')}")

    def _browse_ss(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Screensaver Image", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)"
        )
        if path:
            self.txt_ss_img.setText(path)

    def _upload_ss(self) -> None:
        path = self.txt_ss_img.text().strip()
        if not path:
            self.lbl_status.setText("pick an image file first")
            return
        self._config.dock.screensaver_image = path
        self._save_cfg()
        resp = self._send({"cmd": "upload_screensaver", "image_path": path})
        self.lbl_status.setText(
            "screensaver uploaded" if resp.get("ok") else f"error: {resp.get('error')}"
        )

    def _reset_ss(self) -> None:
        resp = self._send({"cmd": "reset_dock_screensaver", "mask": 1})
        self.lbl_status.setText(
            "screensaver reset" if resp.get("ok") else f"error: {resp.get('error')}"
        )

    def _browse_banner(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Profile Banner Image", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)"
        )
        if path:
            self.txt_banner.setText(path)

    def _upload_banner(self) -> None:
        raw = self.txt_banner.text().strip()
        if not raw:
            self.lbl_status.setText("enter banner text or choose an image path")
            return
        prof = int(self.cmb_banner_prof.currentData())
        req: dict[str, Any] = {
            "cmd": "upload_dock_banner",
            "profile": prof,
            "accent": self._menu_color,
        }
        if Path(raw).is_file():
            req["image_path"] = raw
        else:
            req["text"] = raw
        resp = self._send(req)
        self.lbl_status.setText(
            f"banner uploaded to profile {prof}"
            if resp.get("ok")
            else f"error: {resp.get('error')}"
        )

    def _apply_dock_settings(self) -> None:
        menus = {key: chk.isChecked() for key, chk in self._menu_checks.items()}
        self._config.dock.menus = menus
        self._config.dock.menu_color = self._menu_color
        self._config.dock.push_telemetry = self.chk_push.isChecked()
        self._config.dock.is_digital_clock = self.chk_digital.isChecked()
        self._config.dock.is_12hr = self.chk_12hr.isChecked()
        self._config.dock.notify_timer_end = self.chk_notify_timer.isChecked()
        self._config.dock.screensaver_enabled = self.chk_ss_en.isChecked()
        self._config.dock.screensaver_type = str(self.cmb_ss_type.currentData())
        self._config.dock.screensaver_delay_sec = self.spn_ss_delay.value()
        self._config.dock.turn_off_enabled = self.chk_to_en.isChecked()
        self._config.dock.turn_off_sec = self.spn_to_delay.value()
        self._config.dock.pixel_shift_time = self.spn_pixel_shift.value()
        self._config.dock.display_brightness_sync = self.chk_disp_sync.isChecked()
        self._config.dock.display_brightness = self.sld_disp_bright.value()
        self._save_cfg()

        resp = self._send(
            {
                "cmd": "set_dock_settings",
                "menus": self._config.dock.menus,
                "menu_color": self._config.dock.menu_color,
                "is_digital_clock": self._config.dock.is_digital_clock,
                "is_12hr": self._config.dock.is_12hr,
                "screensaver_enabled": self._config.dock.screensaver_enabled,
                "screensaver_type": self._config.dock.screensaver_type,
                "screensaver_delay_sec": self._config.dock.screensaver_delay_sec,
                "turn_off_enabled": self._config.dock.turn_off_enabled,
                "turn_off_sec": self._config.dock.turn_off_sec,
                "pixel_shift_time": self._config.dock.pixel_shift_time,
                "display_brightness_sync": self._config.dock.display_brightness_sync,
                "display_brightness": self._config.dock.display_brightness,
                "notify_timer_end": self._config.dock.notify_timer_end,
                "push_telemetry": self._config.dock.push_telemetry,
            }
        )
        self.lbl_status.setText(
            "settings saved to dock" if resp.get("ok") else f"error: {resp.get('error')}"
        )
