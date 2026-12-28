"""Media Dock apps, clock, telemetry gauges, display brightness, and Custom Mode tab."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..config.store import AppConfig, DockActionConfig
from ..protocol.constants import DOCK_BANNER_SIZE, DOCK_BUTTON_NAMES
from ..protocol.display import render_banner_image
from ..protocol.dock import SCREENSAVER_TYPES
from ..protocol.lighting import parse_hex_color

MENU_LABELS: list[tuple[str, str]] = [
    ("clock", "Clock / Stopwatch / Timer"),
    ("profile", "Profile Switcher"),
    ("lighting", "Lighting Mode"),
    ("volume", "Volume"),
    ("brightness", "Brightness"),
    ("pc_info", "PC Info Gauges"),
    ("apm", "APM Counter"),
    ("custom_mode", "Custom Mode"),
]

DOCK_BUTTON_LABELS: list[tuple[str, str]] = [
    ("prev", "Prev Track Button"),
    ("play_pause", "Play/Pause Button"),
    ("next", "Next Track Button"),
    ("mute", "Mute Button"),
    ("scroll_left", "Dial Rotate Left"),
    ("scroll_right", "Dial Rotate Right"),
]


def _make_gauge(maximum: int = 100) -> QProgressBar:
    bar = QProgressBar()
    bar.setRange(0, maximum)
    bar.setValue(0)
    bar.setFormat("0%")
    return bar


def _pil_to_pixmap(img: Image.Image) -> QPixmap:
    rgb = img.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimg = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(qimg.copy())


class DockTab(QWidget):
    """Manage all Media Dock apps, clock, power, brightness, banners, and Custom Mode."""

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
        self._menu_color = config.dock.menu_color or "#f3cc23"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        root = QVBoxLayout(container)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(14)

        # Section 1: Live Telemetry Gauges & Active Dock App
        stats_box = QGroupBox("Live System Telemetry & Active Dock App")
        stats_root = QVBoxLayout(stats_box)
        stats_root.setSpacing(10)

        active_row = QHBoxLayout()
        active_row.addWidget(QLabel("Active Dock App:"))
        self.lbl_active_app = QLabel("Idle")
        self.lbl_active_app.setObjectName("BadgeDock")
        active_row.addWidget(self.lbl_active_app)
        active_row.addStretch()
        self.chk_push = QCheckBox("Push live telemetry every second")
        self.chk_push.setChecked(config.dock.push_telemetry)
        btn_sync_hw = QPushButton("Sync from Hardware")
        btn_sync_hw.clicked.connect(self.sync_from_hardware)
        active_row.addWidget(self.chk_push)
        active_row.addWidget(btn_sync_hw)
        stats_root.addLayout(active_row)

        ggrid = QGridLayout()
        ggrid.setHorizontalSpacing(18)
        ggrid.setVerticalSpacing(8)
        self.bar_cpu = _make_gauge()
        self.bar_gpu = _make_gauge()
        self.bar_ram = _make_gauge()
        self.bar_disk = _make_gauge()
        self.bar_net = _make_gauge()
        self.bar_vol = _make_gauge()
        self.bar_apm = _make_gauge(maximum=999)
        self.bar_apm.setFormat("0 KPM")

        entries: list[tuple[str, QProgressBar]] = [
            ("CPU", self.bar_cpu),
            ("GPU", self.bar_gpu),
            ("RAM", self.bar_ram),
            ("Disk", self.bar_disk),
            ("Network", self.bar_net),
            ("Volume", self.bar_vol),
            ("APM (KPM)", self.bar_apm),
        ]
        for idx, (label, bar) in enumerate(entries):
            r = idx // 2
            c = (idx % 2) * 2
            ggrid.addWidget(QLabel(f"{label}:"), r, c)
            ggrid.addWidget(bar, r, c + 1)
        ggrid.setColumnStretch(1, 1)
        ggrid.setColumnStretch(3, 1)
        stats_root.addLayout(ggrid)
        root.addWidget(stats_box)

        # Section 2: Media Dock Apps (Show Menus) & Accent Color
        menus_box = QGroupBox("Media Dock Apps (Show Menus) & Accent Color")
        menus_layout = QVBoxLayout(menus_box)
        grid = QGridLayout()
        self._menu_checks: dict[str, QCheckBox] = {}
        for idx, (key, label) in enumerate(MENU_LABELS):
            chk = QCheckBox(label)
            chk.setChecked(bool(config.dock.menus.get(key, True)))
            chk.toggled.connect(lambda checked, k=key: self._guard_last_menu(k, checked))
            self._menu_checks[key] = chk
            grid.addWidget(chk, idx // 2, idx % 2)
        menus_layout.addLayout(grid)

        color_row = QHBoxLayout()
        color_row.addWidget(QLabel("Menu Accent Color:"))
        self.btn_menu_color = QPushButton()
        self.btn_menu_color.clicked.connect(self._pick_menu_color)
        self._refresh_color_button()
        color_row.addWidget(self.btn_menu_color)
        color_row.addStretch()
        menus_layout.addLayout(color_row)
        root.addWidget(menus_box)

        # Section 3: Clock & Countdown Timer
        clk_box = QGroupBox("Clock & Countdown Timer")
        cform = QFormLayout(clk_box)
        self.chk_digital = QCheckBox("Digital Clock Style")
        self.chk_digital.setChecked(config.dock.is_digital_clock)
        self.chk_12hr = QCheckBox("12 Hour Format")
        self.chk_12hr.setChecked(config.dock.is_12hr)
        self.chk_notify_timer = QCheckBox("Desktop notification when Countdown Timer finishes")
        self.chk_notify_timer.setChecked(config.dock.notify_timer_end)
        btn_sync = QPushButton("Sync Clock Now")
        btn_sync.clicked.connect(self._sync_clock)
        cform.addRow("", self.chk_digital)
        cform.addRow("", self.chk_12hr)
        cform.addRow("", self.chk_notify_timer)
        cform.addRow("", btn_sync)
        root.addWidget(clk_box)

        # Section 4: Screensaver, Power, Brightness & Banners
        ss_box = QGroupBox("Screensaver, Power, Brightness & Profile Banners")
        ssform = QFormLayout(ss_box)
        ssform.setVerticalSpacing(9)
        self.chk_ss_en = QCheckBox("Enable Screensaver")
        self.chk_ss_en.setChecked(config.dock.screensaver_enabled)
        self.cmb_ss_type = QComboBox()
        for name in SCREENSAVER_TYPES:
            self.cmb_ss_type.addItem(name.replace("_", " ").title(), name)
        t_idx = self.cmb_ss_type.findData(config.dock.screensaver_type)
        if t_idx >= 0:
            self.cmb_ss_type.setCurrentIndex(t_idx)
        self.spn_ss_delay = QSpinBox()
        self.spn_ss_delay.setRange(5, 1800)
        self.spn_ss_delay.setValue(config.dock.screensaver_delay_sec)
        self.spn_ss_delay.setSuffix(" s")

        self.chk_to_en = QCheckBox("Enable Display Turn Off")
        self.chk_to_en.setChecked(config.dock.turn_off_enabled)
        self.spn_to_delay = QSpinBox()
        self.spn_to_delay.setRange(5, 1800)
        self.spn_to_delay.setValue(config.dock.turn_off_sec)
        self.spn_to_delay.setSuffix(" s")

        self.spn_pixel_shift = QSpinBox()
        self.spn_pixel_shift.setRange(0, 200)
        self.spn_pixel_shift.setValue(config.dock.pixel_shift_time)

        self.chk_disp_sync = QCheckBox("Sync Display Brightness with Keyboard LEDs")
        self.chk_disp_sync.setChecked(config.dock.display_brightness_sync)
        self.chk_disp_sync.toggled.connect(self._on_disp_sync_toggled)

        bright_row = QHBoxLayout()
        self.sld_disp_bright = QSlider(Qt.Orientation.Horizontal)
        self.sld_disp_bright.setRange(0, 100)
        self.sld_disp_bright.setValue(config.dock.display_brightness)
        self.lbl_disp_bright = QLabel(f"{config.dock.display_brightness}%")
        self.lbl_disp_bright.setMinimumWidth(40)
        self.sld_disp_bright.valueChanged.connect(lambda v: self.lbl_disp_bright.setText(f"{v}%"))
        bright_row.addWidget(self.sld_disp_bright, 1)
        bright_row.addWidget(self.lbl_disp_bright)
        self._on_disp_sync_toggled(self.chk_disp_sync.isChecked())

        img_row = QHBoxLayout()
        self.txt_ss_img = QLineEdit(config.dock.screensaver_image)
        btn_pick = QPushButton("Browse 240×204...")
        btn_pick.clicked.connect(self._browse_ss)
        btn_up = QPushButton("Upload Image")
        btn_up.clicked.connect(self._upload_ss)
        btn_reset = QPushButton("Reset Default")
        btn_reset.setProperty("class", "danger")
        btn_reset.clicked.connect(self._reset_ss)
        img_row.addWidget(self.txt_ss_img, 1)
        img_row.addWidget(btn_pick)
        img_row.addWidget(btn_up)
        img_row.addWidget(btn_reset)

        banner_row = QHBoxLayout()
        self.cmb_banner_prof = QComboBox()
        for prof_idx in range(1, 6):
            self.cmb_banner_prof.addItem(f"P{prof_idx}", prof_idx)
        self.txt_banner = QLineEdit()
        self.txt_banner.setPlaceholderText("Banner text or 128×32 image path")
        self.txt_banner.textChanged.connect(self._update_banner_preview)
        btn_ban_browse = QPushButton("Browse 128×32...")
        btn_ban_browse.clicked.connect(self._browse_banner)
        btn_ban_up = QPushButton("Upload Banner")
        btn_ban_up.clicked.connect(self._upload_banner)
        banner_row.addWidget(self.cmb_banner_prof)
        banner_row.addWidget(self.txt_banner, 1)
        banner_row.addWidget(btn_ban_browse)
        banner_row.addWidget(btn_ban_up)

        self.lbl_banner_preview = QLabel()
        self.lbl_banner_preview.setFixedSize(256, 64)
        self.lbl_banner_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_banner_preview.setStyleSheet(
            "border: 1px solid #2c3b54; border-radius: 6px; background: #0d131d;"
        )

        btn_apply_all = QPushButton("Apply && Save All Dock Settings")
        btn_apply_all.setProperty("class", "primary")
        btn_apply_all.clicked.connect(self._apply_dock_settings)

        ssform.addRow("", self.chk_ss_en)
        ssform.addRow("Screensaver Type:", self.cmb_ss_type)
        ssform.addRow("Screensaver Delay:", self.spn_ss_delay)
        ssform.addRow("", self.chk_to_en)
        ssform.addRow("Turn Off Delay:", self.spn_to_delay)
        ssform.addRow("Pixel Shift Time:", self.spn_pixel_shift)
        ssform.addRow("", self.chk_disp_sync)
        ssform.addRow("Display Brightness:", bright_row)
        ssform.addRow("Screensaver Image:", img_row)
        ssform.addRow("Profile Banner:", banner_row)
        ssform.addRow("Banner Preview:", self.lbl_banner_preview)
        ssform.addRow("", btn_apply_all)
        root.addWidget(ss_box)

        # Section 5: Custom Mode Host Actions
        custom_box = QGroupBox("Custom Mode Dock Button Actions")
        cact_form = QFormLayout(custom_box)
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

        self.txt_dock_action_val = QLineEdit()
        self.txt_dock_action_val.setPlaceholderText(
            "e.g. play-pause, mute, kitty, 2, or https://..."
        )
        btn_save_act = QPushButton("Save Custom Mode Action")
        btn_save_act.setProperty("class", "primary")
        btn_save_act.clicked.connect(self._save_dock_action)

        cact_form.addRow("Dock Control:", self.cmb_dock_btn)
        cact_form.addRow("Linux PC Action:", self.cmb_dock_action)
        cact_form.addRow("Action Value:", self.txt_dock_action_val)
        cact_form.addRow("", btn_save_act)
        root.addWidget(custom_box)

        self.lbl_status = QLabel("")
        root.addWidget(self.lbl_status)
        root.addStretch()

        scroll.setWidget(container)
        outer.addWidget(scroll)
        self._load_selected_dock_action()
        self._update_banner_preview()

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
            self.lbl_status.setText("At least one Media Dock app must stay enabled")

    def _refresh_color_button(self) -> None:
        col = QColor(self._menu_color)
        lum = 0.299 * col.red() + 0.587 * col.green() + 0.114 * col.blue()
        fg = "#0f172a" if lum > 150 else "#f8fafc"
        self.btn_menu_color.setText(self._menu_color)
        self.btn_menu_color.setStyleSheet(
            f"background-color: {self._menu_color}; color: {fg}; font-weight: 600;"
        )

    def _pick_menu_color(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._menu_color), self, "Select Dock Accent Color")
        if chosen.isValid():
            self._menu_color = chosen.name()
            self._refresh_color_button()
            self._update_banner_preview()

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
            f"Saved Custom Mode action for {self.cmb_dock_btn.currentText()} (Profile {self._config.active_profile})"
        )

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
        pix = _pil_to_pixmap(img).scaled(256, 64, Qt.AspectRatioMode.KeepAspectRatio)
        self.lbl_banner_preview.setPixmap(pix)

    def apply_telemetry(self, resp: dict[str, Any]) -> None:
        t = resp.get("telemetry", {})
        menu_name = str(resp.get("dock_menu_name", "idle")).replace("_", " ").title()
        menu_idx = resp.get("dock_menu_index", 0)
        self.lbl_active_app.setText(f"{menu_name} ({menu_idx})")

        cpu = int(t.get("cpu_pct", 0))
        cpu_t = int(t.get("cpu_temp_c", 0))
        self.bar_cpu.setValue(cpu)
        self.bar_cpu.setFormat(f"{cpu}% ({cpu_t} °C)" if cpu_t else f"{cpu}%")

        gpu = int(t.get("gpu_pct", 0))
        gpu_t = int(t.get("gpu_temp_c", 0))
        self.bar_gpu.setValue(gpu)
        self.bar_gpu.setFormat(f"{gpu}% ({gpu_t} °C)" if gpu_t else f"{gpu}%")

        ram = int(t.get("ram_pct", 0))
        self.bar_ram.setValue(ram)
        self.bar_ram.setFormat(f"{ram}%")

        disk = int(t.get("disk_pct", 0))
        self.bar_disk.setValue(disk)
        self.bar_disk.setFormat(f"{disk}%")

        net = int(t.get("net_pct", 0))
        self.bar_net.setValue(net)
        self.bar_net.setFormat(f"{net}%")

        vol = int(t.get("volume_pct", 0))
        muted = bool(t.get("muted", False))
        self.bar_vol.setValue(0 if muted else vol)
        self.bar_vol.setFormat("Muted" if muted else f"{vol}%")

        kpm = max(0, min(999, int(t.get("kpm", 0))))
        self.bar_apm.setValue(kpm)
        self.bar_apm.setFormat(f"{kpm} KPM")

    def refresh_telemetry(self) -> None:
        resp = self._send({"cmd": "telemetry"})
        if resp.get("ok"):
            self.apply_telemetry(resp)

    def sync_from_hardware(self) -> None:
        resp = self._send({"cmd": "get_dock_settings"})
        if not resp.get("ok"):
            self.lbl_status.setText(f"Hardware sync skipped: {resp.get('error')}")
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
        self.lbl_status.setText("Synced settings from Media Dock")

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
        self.lbl_status.setText("Clock synced" if resp.get("ok") else f"Error: {resp.get('error')}")

    def _browse_ss(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Screensaver Image", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)"
        )
        if path:
            self.txt_ss_img.setText(path)

    def _upload_ss(self) -> None:
        path = self.txt_ss_img.text().strip()
        if not path:
            self.lbl_status.setText("Pick an image file first")
            return
        self._config.dock.screensaver_image = path
        self._save_cfg()
        resp = self._send({"cmd": "upload_screensaver", "image_path": path})
        self.lbl_status.setText(
            "Screensaver uploaded" if resp.get("ok") else f"Error: {resp.get('error')}"
        )

    def _reset_ss(self) -> None:
        resp = self._send({"cmd": "reset_dock_screensaver", "mask": 1})
        self.lbl_status.setText(
            "Screensaver reset to default" if resp.get("ok") else f"Error: {resp.get('error')}"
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
            self.lbl_status.setText("Enter banner text or choose an image path")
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
            f"Banner uploaded to Profile {prof}"
            if resp.get("ok")
            else f"Error: {resp.get('error')}"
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
                "menus": menus,
                "menu_color": self._menu_color,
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
            "All Media Dock settings applied" if resp.get("ok") else f"Error: {resp.get('error')}"
        )
