"""Dashboard tab with hardware status cards, live telemetry gauges, and quick controls."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


def _make_gauge(fmt: str = "%p%", maximum: int = 100) -> QProgressBar:
    bar = QProgressBar()
    bar.setRange(0, maximum)
    bar.setValue(0)
    bar.setFormat(fmt)
    return bar


class DashboardTab(QWidget):
    """Status overview, live gauges, subdevice firmware probe, and quick actions."""

    def __init__(
        self,
        initial_layout: str,
        send_request: Callable[[dict[str, Any]], dict[str, Any]],
        on_layout_change: Callable[[str], None],
        initial_game_mode: bool = False,
        on_game_mode_change: Callable[[bool], None] | None = None,
        on_profile_change: Callable[[int], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._send = send_request
        self._on_layout_change = on_layout_change
        self._on_game_mode_change = on_game_mode_change
        self._on_profile_change = on_profile_change

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(14)

        top_grid = QGridLayout()
        top_grid.setSpacing(14)

        # Card 1: Hardware Status & Modules
        status_box = QGroupBox("Hardware Status & Modules")
        form = QFormLayout(status_box)
        form.setVerticalSpacing(8)
        self.lbl_conn = QLabel("Checking...")
        self.lbl_path = QLabel("-")
        self.lbl_fw = QLabel("-")
        self.lbl_profile = QLabel("-")
        self.lbl_numpad = QLabel("-")
        self.lbl_dock = QLabel("-")
        self.lbl_subfw = QLabel("Not probed")
        form.addRow("Connection:", self.lbl_conn)
        form.addRow("HID Device:", self.lbl_path)
        form.addRow("TKL Firmware:", self.lbl_fw)
        form.addRow("Active Profile:", self.lbl_profile)
        form.addRow("Numpad Module:", self.lbl_numpad)
        form.addRow("Media Dock:", self.lbl_dock)
        form.addRow("Subdevice FW:", self.lbl_subfw)

        btn_row = QHBoxLayout()
        btn_refresh = QPushButton("Refresh Status")
        btn_refresh.setProperty("class", "primary")
        btn_refresh.clicked.connect(self.refresh)
        btn_probe = QPushButton("Probe Subdevice FW")
        btn_probe.clicked.connect(self.probe_subdevices)
        btn_row.addWidget(btn_refresh)
        btn_row.addWidget(btn_probe)
        btn_row.addStretch()
        form.addRow("", btn_row)
        top_grid.addWidget(status_box, 0, 0)

        # Card 2: Live System Telemetry Gauges
        tele_box = QGroupBox("Live System Telemetry")
        tform = QFormLayout(tele_box)
        tform.setVerticalSpacing(10)
        self.bar_cpu = _make_gauge("0%")
        self.bar_gpu = _make_gauge("0%")
        self.bar_ram = _make_gauge("0%")
        self.bar_disk = _make_gauge("0%")
        self.bar_vol = _make_gauge("0%")
        self.bar_apm = _make_gauge("0 KPM", maximum=999)
        tform.addRow("CPU Load:", self.bar_cpu)
        tform.addRow("GPU Load:", self.bar_gpu)
        tform.addRow("Memory:", self.bar_ram)
        tform.addRow("Disk Usage:", self.bar_disk)
        tform.addRow("Volume:", self.bar_vol)
        tform.addRow("Typing APM:", self.bar_apm)
        top_grid.addWidget(tele_box, 0, 1)

        top_grid.setColumnStretch(0, 1)
        top_grid.setColumnStretch(1, 1)
        root.addLayout(top_grid)

        # Card 3: Quick Controls & Preferences
        prefs_box = QGroupBox("Preferences & Quick Actions")
        playout = QVBoxLayout(prefs_box)
        playout.setSpacing(10)

        prof_row = QHBoxLayout()
        prof_row.addWidget(QLabel("Quick Profile Switch:"))
        for i in range(1, 6):
            btn = QPushButton(f"Profile {i}")
            btn.clicked.connect(lambda _checked=False, idx=i: self._switch_profile(idx))
            prof_row.addWidget(btn)
        prof_row.addStretch()
        playout.addLayout(prof_row)

        opts_row = QHBoxLayout()
        opts_row.addWidget(QLabel("Physical Keymap:"))
        self.cmb_layout = QComboBox()
        self.cmb_layout.addItem("ISO Norwegian (Æ Ø Å)", "iso_no")
        self.cmb_layout.addItem("US ANSI", "ansi")
        idx = self.cmb_layout.findData(initial_layout)
        if idx >= 0:
            self.cmb_layout.setCurrentIndex(idx)
        self.cmb_layout.currentIndexChanged.connect(self._layout_changed)
        opts_row.addWidget(self.cmb_layout)

        opts_row.addSpacing(20)
        self.chk_game_mode = QCheckBox("Game Mode (disable Win key)")
        self.chk_game_mode.setChecked(initial_game_mode)
        self.chk_game_mode.toggled.connect(self._game_mode_toggled)
        opts_row.addWidget(self.chk_game_mode)

        opts_row.addStretch()
        btn_clock = QPushButton("Sync Dock Clock")
        btn_clock.clicked.connect(self._sync_clock)
        opts_row.addWidget(btn_clock)
        playout.addLayout(opts_row)

        self.lbl_status = QLabel("")
        playout.addWidget(self.lbl_status)
        root.addWidget(prefs_box)
        root.addStretch()

    def _switch_profile(self, profile: int) -> None:
        if self._on_profile_change is not None:
            self._on_profile_change(profile)
            return
        self._send({"cmd": "set_profile", "profile": profile})
        self.refresh()

    def _layout_changed(self) -> None:
        code = str(self.cmb_layout.currentData())
        self._on_layout_change(code)

    def _game_mode_toggled(self, checked: bool) -> None:
        if self._on_game_mode_change is not None:
            self._on_game_mode_change(checked)
            return
        self._send({"cmd": "set_game_mode", "enabled": checked})

    def set_game_mode_ui(self, enabled: bool) -> None:
        self.chk_game_mode.blockSignals(True)
        self.chk_game_mode.setChecked(enabled)
        self.chk_game_mode.blockSignals(False)

    def _sync_clock(self) -> None:
        resp = self._send({"cmd": "sync_clock"})
        self.lbl_status.setText(
            "Media Dock clock synced" if resp.get("ok") else f"Error: {resp.get('error')}"
        )

    def update_telemetry(self, t: dict[str, Any]) -> None:
        cpu = int(t.get("cpu_pct", 0))
        cpu_t = int(t.get("cpu_temp_c", 0))
        self.bar_cpu.setValue(cpu)
        self.bar_cpu.setFormat(f"{cpu}%  ({cpu_t} °C)" if cpu_t else f"{cpu}%")

        gpu = int(t.get("gpu_pct", 0))
        gpu_t = int(t.get("gpu_temp_c", 0))
        self.bar_gpu.setValue(gpu)
        self.bar_gpu.setFormat(f"{gpu}%  ({gpu_t} °C)" if gpu_t else f"{gpu}%")

        ram = int(t.get("ram_pct", 0))
        self.bar_ram.setValue(ram)
        self.bar_ram.setFormat(f"{ram}%")

        disk = int(t.get("disk_pct", 0))
        self.bar_disk.setValue(disk)
        self.bar_disk.setFormat(f"{disk}%")

        vol = int(t.get("volume_pct", 0))
        muted = bool(t.get("muted", False))
        self.bar_vol.setValue(0 if muted else vol)
        self.bar_vol.setFormat("Muted" if muted else f"{vol}%")

        kpm = max(0, min(999, int(t.get("kpm", 0))))
        self.bar_apm.setValue(kpm)
        self.bar_apm.setFormat(f"{kpm} KPM")

    def probe_subdevices(self) -> None:
        resp = self._send({"cmd": "subdevices"})
        if not resp.get("ok"):
            self.lbl_subfw.setText(f"Probe failed: {resp.get('error')}")
            return
        subs = resp.get("subdevices", {})
        parts: list[str] = []
        dock = subs.get("dock")
        numpad = subs.get("numpad")
        if dock:
            parts.append(f"Dock {dock.get('fw_version')} (BL {dock.get('bootloader_version')})")
        if numpad:
            parts.append(
                f"Numpad {numpad.get('fw_version')} (BL {numpad.get('bootloader_version')})"
            )
        self.lbl_subfw.setText(" · ".join(parts) if parts else "None detected")

    def refresh(self) -> dict[str, Any]:
        resp = self._send({"cmd": "info"})
        if not resp.get("ok"):
            self.lbl_conn.setText(f"Disconnected ({resp.get('error', 'daemon stopped')})")
            return resp
        info = resp.get("info", {})
        self.lbl_conn.setText("Connected")
        self.lbl_path.setText(str(info.get("device_path", "-")))
        self.lbl_fw.setText(str(info.get("fw_version", "-")))
        self.lbl_profile.setText(f"Profile {info.get('current_profile', '-')}")
        self.lbl_numpad.setText(
            f"Connected ({info.get('numpad_side')})" if info.get("numpad_connected") else "Detached"
        )
        self.lbl_dock.setText(
            f"Connected ({info.get('dock_side')})" if info.get("dock_connected") else "Detached"
        )
        if "game_mode" in info:
            self.set_game_mode_ui(bool(info["game_mode"]))
        if isinstance(info.get("telemetry"), dict):
            self.update_telemetry(info["telemetry"])
        return resp
