"""Overview tab with modular Everest Max hardware schematic, device readout, and meters."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .theme import TelemetryRow, make_hairline, make_section_header, make_vhairline


class ModuleStripWidget(QWidget):
    """Minimal anodized silhouette showing the attached Numpad, TKL, and Media Dock."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(112)
        self._connected = False
        self._fw_version = "0x----"
        self._profile = 1
        self._numpad_side: str | None = None
        self._dock_side: str | None = None
        self._dock_menu = "Idle"

    def set_state(
        self,
        connected: bool,
        fw_version: str = "0x----",
        profile: int = 1,
        numpad_side: str | None = None,
        dock_side: str | None = None,
        dock_menu: str = "Idle",
    ) -> None:
        self._connected = connected
        self._fw_version = fw_version
        self._profile = profile
        self._numpad_side = numpad_side
        self._dock_side = dock_side
        self._dock_menu = dock_menu
        self.update()

    def _draw_module_box(
        self,
        painter: QPainter,
        rect: QRectF,
        title: str,
        subtitle: str,
        active: bool,
        accent_dot: bool = False,
    ) -> None:
        bg = QColor("#1b1b1f") if active else QColor("#141417")
        border = QColor("#3a3a42") if active else QColor("#25252b")
        pen = QPen(border, 1.2 if active else 1.0)
        if not active:
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(bg)
        painter.drawRoundedRect(rect, 5.0, 5.0)

        if accent_dot and active:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#d97724"))
            painter.drawEllipse(QRectF(rect.right() - 15.0, rect.top() + 9.0, 6.0, 6.0))

        t_font = QFont("DejaVu Sans", 8)
        t_font.setWeight(QFont.Weight.Bold)
        painter.setFont(t_font)
        painter.setPen(QColor("#ececef") if active else QColor("#55555e"))
        painter.drawText(
            rect.adjusted(10, 8, -10, -rect.height() * 0.45),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
            title,
        )

        s_font = QFont("DejaVu Sans Mono", 7)
        painter.setFont(s_font)
        painter.setPen(QColor("#9a9aa3") if active else QColor("#46464e"))
        painter.drawText(
            rect.adjusted(10, rect.height() * 0.54, -10, -8),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            subtitle,
        )

    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        frame = self.rect().adjusted(0, 0, -1, -1)
        painter.setBrush(QColor("#161619"))
        painter.setPen(QPen(QColor("#2a2a30"), 1.0))
        painter.drawRoundedRect(frame, 6.0, 6.0)

        # Compute centered 3-piece layout respecting left/right magnetic dock orientation
        gap = 8.0
        np_w = 132.0
        tkl_w = 340.0
        dock_w = 148.0
        body_h = 68.0
        total_w = np_w + gap + tkl_w + gap + dock_w
        start_x = (self.width() - total_w) / 2.0
        cy = (self.height() - body_h) / 2.0

        left_slot = QRectF(start_x, cy, np_w, body_h)
        center_slot = QRectF(start_x + np_w + gap, cy, tkl_w, body_h)
        right_slot = QRectF(start_x + np_w + gap + tkl_w + gap, cy, dock_w, body_h)

        # Determine placement: default Numpad left, Dock right
        np_on_right = self._numpad_side == "right"
        dock_on_left = self._dock_side == "left"
        if np_on_right and not dock_on_left:
            np_rect, dock_rect = right_slot, left_slot
        elif dock_on_left and not np_on_right:
            np_rect, dock_rect = right_slot, left_slot
        else:
            np_rect, dock_rect = left_slot, right_slot

        # Magnetic connector bridges when attached
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#3a3a42"))
        if self._numpad_side:
            bx = min(np_rect.right(), center_slot.left())
            if np_rect.right() < center_slot.left():
                painter.drawRect(QRectF(bx, cy + 28, gap, 12))
            else:
                painter.drawRect(QRectF(center_slot.right(), cy + 28, gap, 12))
        if self._dock_side:
            if dock_rect.left() > center_slot.right():
                painter.drawRect(QRectF(center_slot.right(), cy + 28, gap, 12))
            else:
                painter.drawRect(QRectF(dock_rect.right(), cy + 28, gap, 12))

        # Numpad box with D1..D4 mini-key glyph strip
        np_sub = f"attached ({self._numpad_side})" if self._numpad_side else "detached"
        self._draw_module_box(painter, np_rect, "NUMPAD", np_sub, self._numpad_side is not None)
        if self._numpad_side is not None:
            for k in range(4):
                kr = QRectF(np_rect.left() + 12 + k * 27, np_rect.top() + 10, 22, 10)
                painter.setPen(QPen(QColor("#3a3a42"), 0.8))
                painter.setBrush(QColor("#101012"))
                painter.drawRoundedRect(kr, 2.0, 2.0)

        # Center TKL box with subtle key matrix dots
        tkl_sub = (
            f"fw {self._fw_version} · profile {self._profile}"
            if self._connected
            else "no device connected"
        )
        self._draw_module_box(
            painter,
            center_slot,
            "EVEREST MAX TKL",
            tkl_sub,
            self._connected,
            accent_dot=True,
        )
        if self._connected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#2a2a32"))
            for row in range(2):
                for col in range(18):
                    painter.drawRect(
                        QRectF(
                            center_slot.left() + 14 + col * 14,
                            center_slot.top() + 10 + row * 7,
                            10,
                            4,
                        )
                    )

        # Media Dock box with rotary dial ring graphic
        dk_sub = f"{self._dock_menu.lower()} ({self._dock_side})" if self._dock_side else "detached"
        self._draw_module_box(painter, dock_rect, "MEDIA DOCK", dk_sub, self._dock_side is not None)
        if self._dock_side is not None:
            dial = QRectF(dock_rect.right() - 32, dock_rect.top() + 10, 20, 20)
            painter.setPen(QPen(QColor("#d97724"), 1.5))
            painter.setBrush(QColor("#101012"))
            painter.drawEllipse(dial)


class DashboardTab(QWidget):
    """Overview page showing modular hardware schematic, device details, and slim meters."""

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
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(18)

        # Top modular schematic
        root.addWidget(make_section_header("Hardware", "3282:0001"))
        self.module_strip = ModuleStripWidget()
        root.addWidget(self.module_strip)

        # 2-column flat layout separated by a single hairline
        cols = QHBoxLayout()
        cols.setSpacing(24)

        # Left column: Device details + Preferences
        left = QVBoxLayout()
        left.setSpacing(12)
        left.addWidget(make_section_header("Device"))

        panel = QFrame()
        panel.setStyleSheet("background-color: transparent;")
        form = QFormLayout(panel)
        form.setContentsMargins(0, 2, 0, 0)
        form.setHorizontalSpacing(20)
        form.setVerticalSpacing(7)

        def _row_lbl(text: str) -> QLabel:
            lbl = QLabel(text)
            lbl.setObjectName("FormLabel")
            return lbl

        def _val_lbl(text: str = "-") -> QLabel:
            lbl = QLabel(text)
            lbl.setObjectName("MonoValue")
            return lbl

        self.lbl_conn = _val_lbl("checking")
        self.lbl_path = _val_lbl()
        self.lbl_fw = _val_lbl()
        self.lbl_profile = _val_lbl()
        self.lbl_numpad = _val_lbl()
        self.lbl_dock = _val_lbl()
        self.lbl_subfw = _val_lbl("not probed")

        form.addRow(_row_lbl("Connection"), self.lbl_conn)
        form.addRow(_row_lbl("HID Path"), self.lbl_path)
        form.addRow(_row_lbl("TKL FW"), self.lbl_fw)
        form.addRow(_row_lbl("Profile"), self.lbl_profile)
        form.addRow(_row_lbl("Numpad"), self.lbl_numpad)
        form.addRow(_row_lbl("Media Dock"), self.lbl_dock)
        form.addRow(_row_lbl("Subdevices"), self.lbl_subfw)
        left.addWidget(panel)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_refresh = QPushButton("Refresh")
        btn_refresh.setProperty("class", "primary")
        btn_refresh.clicked.connect(self.refresh)
        btn_probe = QPushButton("Probe FW")
        btn_probe.clicked.connect(self.probe_subdevices)
        btn_clock = QPushButton("Sync Clock")
        btn_clock.clicked.connect(self._sync_clock)
        btn_row.addWidget(btn_refresh)
        btn_row.addWidget(btn_probe)
        btn_row.addWidget(btn_clock)
        btn_row.addStretch()
        left.addLayout(btn_row)

        left.addSpacing(8)
        left.addWidget(make_section_header("Preferences"))

        pform = QFormLayout()
        pform.setHorizontalSpacing(20)
        pform.setVerticalSpacing(8)
        self.cmb_layout = QComboBox()
        self.cmb_layout.addItem("ISO Norwegian (Æ Ø Å)", "iso_no")
        self.cmb_layout.addItem("US ANSI", "ansi")
        idx = self.cmb_layout.findData(initial_layout)
        if idx >= 0:
            self.cmb_layout.setCurrentIndex(idx)
        self.cmb_layout.currentIndexChanged.connect(self._layout_changed)
        pform.addRow(_row_lbl("Keymap"), self.cmb_layout)

        self.chk_game_mode = QCheckBox("Disable Win key while Game Mode is active")
        self.chk_game_mode.setChecked(initial_game_mode)
        self.chk_game_mode.toggled.connect(self._game_mode_toggled)
        pform.addRow(_row_lbl("Game Mode"), self.chk_game_mode)
        left.addLayout(pform)

        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("MutedText")
        left.addWidget(self.lbl_status)
        left.addStretch()

        # Right column: System readout meters
        right = QVBoxLayout()
        right.setSpacing(10)
        right.addWidget(make_section_header("System Readout", "live · 1 s"))

        self.bar_cpu = TelemetryRow("CPU")
        self.bar_gpu = TelemetryRow("GPU")
        self.bar_ram = TelemetryRow("RAM")
        self.bar_disk = TelemetryRow("Disk")
        self.bar_vol = TelemetryRow("Volume")
        self.bar_apm = TelemetryRow("APM", maximum=999)
        self.bar_apm.set_reading(0, "0 KPM")

        for meter in (
            self.bar_cpu,
            self.bar_gpu,
            self.bar_ram,
            self.bar_disk,
            self.bar_vol,
            self.bar_apm,
        ):
            right.addWidget(meter)

        right.addSpacing(8)
        right.addWidget(make_hairline())
        right.addSpacing(4)
        note = QLabel(
            "Hardware metrics stream directly to the Media Dock dial screen when PC Info or APM is selected."
        )
        note.setWordWrap(True)
        note.setObjectName("MutedText")
        right.addWidget(note)
        right.addStretch()

        cols.addLayout(left, 11)
        cols.addWidget(make_vhairline())
        cols.addLayout(right, 9)
        root.addLayout(cols, 1)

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
            "Media Dock clock synced." if resp.get("ok") else f"Error: {resp.get('error')}"
        )

    def update_telemetry(self, t: dict[str, Any]) -> None:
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

        vol = int(t.get("volume_pct", 0))
        muted = bool(t.get("muted", False))
        self.bar_vol.set_reading(0 if muted else vol, "muted" if muted else f"{vol}%")

        kpm = max(0, min(999, int(t.get("kpm", 0))))
        self.bar_apm.set_reading(kpm, f"{kpm} KPM")

    def probe_subdevices(self) -> None:
        resp = self._send({"cmd": "subdevices"})
        if not resp.get("ok"):
            self.lbl_subfw.setText(f"error: {resp.get('error')}")
            return
        subs = resp.get("subdevices", {})
        parts: list[str] = []
        dock = subs.get("dock")
        numpad = subs.get("numpad")
        if dock:
            parts.append(f"dock {dock.get('fw_version')} (bl {dock.get('bootloader_version')})")
        if numpad:
            parts.append(
                f"numpad {numpad.get('fw_version')} (bl {numpad.get('bootloader_version')})"
            )
        self.lbl_subfw.setText("  ·  ".join(parts) if parts else "none detected")

    def refresh(self) -> dict[str, Any]:
        resp = self._send({"cmd": "info"})
        if not resp.get("ok"):
            self.lbl_conn.setText("disconnected")
            self.lbl_status.setText(str(resp.get("error", "daemon stopped")))
            self.module_strip.set_state(connected=False)
            return resp
        info = resp.get("info", {})
        fw = str(info.get("fw_version", "-"))
        prof = int(info.get("current_profile") or 1)
        np_side = str(info.get("numpad_side")) if info.get("numpad_connected") else None
        dk_side = str(info.get("dock_side")) if info.get("dock_connected") else None
        dk_menu = str(info.get("dock_menu_name", "idle")).replace("_", " ").title()

        self.lbl_conn.setText("connected")
        self.lbl_path.setText(str(info.get("device_path", "-")))
        self.lbl_fw.setText(fw)
        self.lbl_profile.setText(f"Profile {prof}")
        self.lbl_numpad.setText(f"attached ({np_side})" if np_side else "detached")
        self.lbl_dock.setText(f"{dk_menu.lower()} ({dk_side})" if dk_side else "detached")
        self.module_strip.set_state(
            connected=True,
            fw_version=fw,
            profile=prof,
            numpad_side=np_side,
            dock_side=dk_side,
            dock_menu=dk_menu,
        )
        if "game_mode" in info:
            self.set_game_mode_ui(bool(info["game_mode"]))
        if isinstance(info.get("telemetry"), dict):
            self.update_telemetry(info["telemetry"])
        return resp
