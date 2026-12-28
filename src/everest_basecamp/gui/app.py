"""Main PySide6 hardware control center window, system tray icon, and IPC bridge."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QPushButton,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from ..config.store import load_config, save_config
from ..daemon.service import send_ipc_request
from .dashboard_tab import DashboardTab
from .display_keys_tab import DisplayKeysTab
from .dock_tab import DockTab
from .keys_tab import KeysTab
from .lighting_tab import LightingTab

DARK_QSS = """
* {
    font-family: "Inter", "Noto Sans", "DejaVu Sans", sans-serif;
}
QMainWindow, QWidget {
    background-color: #0b1018;
    color: #e2e8f0;
    font-size: 9.5pt;
}
QFrame#HeaderBar {
    background-color: #0f1520;
    border-bottom: 1px solid #1f2b3f;
}
QLabel#AppTitle {
    font-size: 12.5pt;
    font-weight: 700;
    color: #f1f5f9;
    letter-spacing: 0.3px;
}
QLabel#AppSubtitle {
    font-size: 8.5pt;
    color: #64748b;
}
QLabel#BadgeOnline {
    background-color: rgba(16, 185, 129, 0.16);
    color: #34d399;
    border: 1px solid rgba(52, 211, 153, 0.45);
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 8.5pt;
    font-weight: 600;
}
QLabel#BadgeOffline {
    background-color: rgba(244, 63, 94, 0.16);
    color: #fb7185;
    border: 1px solid rgba(251, 113, 133, 0.45);
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 8.5pt;
    font-weight: 600;
}
QLabel#BadgeDock {
    background-color: rgba(56, 189, 248, 0.14);
    color: #38bdf8;
    border: 1px solid rgba(56, 189, 248, 0.38);
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 8.5pt;
    font-weight: 600;
}
QListWidget#Sidebar {
    background-color: #0f1520;
    border: none;
    border-right: 1px solid #1f2b3f;
    padding: 12px 8px;
    outline: none;
}
QListWidget#Sidebar::item {
    color: #94a3b8;
    padding: 10px 14px;
    margin-bottom: 4px;
    border-radius: 8px;
    font-weight: 500;
}
QListWidget#Sidebar::item:hover {
    background-color: #172030;
    color: #e2e8f0;
}
QListWidget#Sidebar::item:selected {
    background-color: #1a2940;
    color: #38bdf8;
    font-weight: 600;
    border-left: 3px solid #38bdf8;
}
QGroupBox {
    background-color: #131a26;
    border: 1px solid #243146;
    border-radius: 10px;
    margin-top: 12px;
    padding: 16px 14px 12px 14px;
    font-weight: 600;
    color: #f1f5f9;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 14px;
    padding: 0 6px;
    color: #38bdf8;
    font-size: 9pt;
    font-weight: 700;
    letter-spacing: 0.4px;
}
QPushButton {
    background-color: #1b2434;
    border: 1px solid #2c3b54;
    border-radius: 7px;
    padding: 6px 13px;
    color: #e2e8f0;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #243146;
    border-color: #38bdf8;
}
QPushButton:pressed {
    background-color: #162030;
}
QPushButton:disabled {
    background-color: #111824;
    border-color: #1d2738;
    color: #475569;
}
QPushButton[class="primary"] {
    background-color: #0284c7;
    border: 1px solid #38bdf8;
    color: #f8fafc;
    font-weight: 600;
}
QPushButton[class="primary"]:hover {
    background-color: #0369a1;
}
QPushButton[class="danger"] {
    background-color: #3b1c26;
    border: 1px solid #9f1239;
    color: #fda4af;
}
QPushButton[class="danger"]:hover {
    background-color: #4c1d2e;
    border-color: #fb7185;
}
QPushButton[class="pill"] {
    background-color: #131c2b;
    border: 1px solid #243146;
    border-radius: 6px;
    padding: 4px 10px;
    min-width: 30px;
    font-weight: 600;
    color: #94a3b8;
}
QPushButton[class="pill"]:hover {
    color: #f1f5f9;
    border-color: #38bdf8;
}
QPushButton[class="pill"]:checked {
    background-color: #0284c7;
    border-color: #38bdf8;
    color: #f8fafc;
}
QPushButton#GameModeBtn:checked {
    background-color: rgba(245, 158, 11, 0.22);
    border-color: #f59e0b;
    color: #fbbf24;
    font-weight: 600;
}
QComboBox, QLineEdit, QSpinBox, QListWidget {
    background-color: #0d131d;
    border: 1px solid #243146;
    border-radius: 6px;
    padding: 5px 8px;
    color: #e2e8f0;
}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus {
    border-color: #38bdf8;
}
QComboBox::drop-down {
    border: none;
    padding-right: 6px;
}
QComboBox QAbstractItemView {
    background-color: #131a26;
    border: 1px solid #2c3b54;
    selection-background-color: #1e3a5f;
    color: #e2e8f0;
}
QSlider::groove:horizontal {
    height: 6px;
    background: #1f2b3f;
    border-radius: 3px;
}
QSlider::sub-page:horizontal {
    background: #38bdf8;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #f1f5f9;
    border: 2px solid #38bdf8;
    width: 14px;
    margin: -5px 0;
    border-radius: 8px;
}
QProgressBar {
    background-color: #0d131d;
    border: 1px solid #243146;
    border-radius: 6px;
    height: 16px;
    text-align: center;
    font-size: 8pt;
    font-weight: 600;
    color: #f1f5f9;
}
QProgressBar::chunk {
    background-color: #0ea5e9;
    border-radius: 5px;
}
QCheckBox {
    spacing: 8px;
    color: #cbd5e1;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #334155;
    background-color: #0d131d;
}
QCheckBox::indicator:checked {
    background-color: #0284c7;
    border-color: #38bdf8;
}
QScrollArea {
    border: none;
    background-color: transparent;
}
QScrollBar:vertical {
    background: #0b1018;
    width: 8px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #243146;
    min-height: 24px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #38bdf8;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QStatusBar {
    background-color: #0f1520;
    border-top: 1px solid #1f2b3f;
    color: #94a3b8;
    font-size: 8.5pt;
}
"""


def _load_app_icon() -> QIcon:
    svg_path = Path(__file__).resolve().parents[3] / "assets" / "everest-basecamp.svg"
    if svg_path.is_file():
        icon = QIcon(str(svg_path))
        if not icon.isNull():
            return icon
    pix = QPixmap(64, 64)
    pix.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#0ea5e9"))
    painter.setPen(QColor("#e0f2fe"))
    painter.drawRoundedRect(6, 6, 52, 52, 12, 12)
    painter.end()
    return QIcon(pix)


class MainWindow(QMainWindow):
    """Main desktop window for Everest Base Camp Linux."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Everest Base Camp for Linux")
        self.resize(1180, 780)
        self.setMinimumSize(980, 660)
        app_icon = _load_app_icon()
        self.setWindowIcon(app_icon)
        self.config = load_config()

        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top header bar
        header = QFrame()
        header.setObjectName("HeaderBar")
        header.setFixedHeight(60)
        hlay = QHBoxLayout(header)
        hlay.setContentsMargins(16, 8, 16, 8)
        hlay.setSpacing(12)

        logo_lbl = QLabel()
        logo_lbl.setPixmap(app_icon.pixmap(QSize(32, 32)))
        hlay.addWidget(logo_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(0)
        lbl_title = QLabel("Everest Base Camp")
        lbl_title.setObjectName("AppTitle")
        lbl_sub = QLabel("Mountain Everest Max · Linux")
        lbl_sub.setObjectName("AppSubtitle")
        title_col.addWidget(lbl_title)
        title_col.addWidget(lbl_sub)
        hlay.addLayout(title_col)

        hlay.addSpacing(12)
        self.lbl_conn_badge = QLabel("Checking...")
        self.lbl_conn_badge.setObjectName("BadgeOffline")
        hlay.addWidget(self.lbl_conn_badge)

        self.lbl_dock_badge = QLabel("Dock: Idle")
        self.lbl_dock_badge.setObjectName("BadgeDock")
        hlay.addWidget(self.lbl_dock_badge)

        hlay.addStretch()

        hlay.addWidget(QLabel("Profile:"))
        self._profile_group = QButtonGroup(self)
        self._profile_group.setExclusive(True)
        self._profile_btns: dict[int, QPushButton] = {}
        for i in range(1, 6):
            btn = QPushButton(f"P{i}")
            btn.setCheckable(True)
            btn.setProperty("class", "pill")
            if i == self.config.active_profile:
                btn.setChecked(True)
            btn.clicked.connect(lambda _c=False, idx=i: self.switch_profile(idx))
            self._profile_group.addButton(btn, i)
            self._profile_btns[i] = btn
            hlay.addWidget(btn)

        hlay.addSpacing(6)
        self.btn_game_mode = QPushButton("Game Mode")
        self.btn_game_mode.setObjectName("GameModeBtn")
        self.btn_game_mode.setCheckable(True)
        self.btn_game_mode.setChecked(self.config.game_mode)
        self.btn_game_mode.clicked.connect(self._toggle_game_mode)
        hlay.addWidget(self.btn_game_mode)

        root.addWidget(header)

        # Body: left sidebar + stacked page area
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        self.sidebar = QListWidget()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(205)
        self.sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for label in [
            "Dashboard",
            "Lighting & RGB",
            "Keys & Macros",
            "Display Keys (D1-D4)",
            "Media Dock",
        ]:
            item = QListWidgetItem(label)
            item.setSizeHint(QSize(180, 40))
            self.sidebar.addItem(item)

        self.pages = QStackedWidget()
        self.dashboard_tab = DashboardTab(
            initial_layout=self.config.layout,
            initial_game_mode=self.config.game_mode,
            send_request=self._send_request,
            on_layout_change=self._on_layout_change,
            on_game_mode_change=self.set_game_mode,
            on_profile_change=self.switch_profile,
        )
        self.lighting_tab = LightingTab(self.config, self._send_request, self._save_cfg)
        self.keys_tab = KeysTab(self.config.layout, self._send_request)
        self.display_keys_tab = DisplayKeysTab(self.config, self._send_request, self._save_cfg)
        self.dock_tab = DockTab(self.config, self._send_request, self._save_cfg)

        for page in (
            self.dashboard_tab,
            self.lighting_tab,
            self.keys_tab,
            self.display_keys_tab,
            self.dock_tab,
        ):
            self.pages.addWidget(page)

        self.sidebar.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.sidebar.setCurrentRow(0)

        body.addWidget(self.sidebar)
        body.addWidget(self.pages, 1)
        root.addLayout(body, 1)
        self.setCentralWidget(central)
        self.statusBar().showMessage("Ready")

        # System tray icon
        self._tray = QSystemTrayIcon(app_icon, self)
        tray_menu = QMenu()
        act_show = QAction("Show Window", self)
        act_show.triggered.connect(self.showNormal)
        tray_menu.addAction(act_show)
        tray_menu.addSeparator()
        for i in range(1, 6):
            act_p = QAction(f"Switch to Profile {i}", self)
            act_p.triggered.connect(lambda _c=False, idx=i: self.switch_profile(idx))
            tray_menu.addAction(act_p)
        tray_menu.addSeparator()
        act_quit = QAction("Quit", self)
        act_quit.triggered.connect(QApplication.quit)
        tray_menu.addAction(act_quit)
        self._tray.setContextMenu(tray_menu)
        self._tray.setToolTip("Everest Base Camp Linux")
        self._tray.show()

        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._poll_status)
        self._timer.start()

    def _save_cfg(self) -> None:
        save_config(self.config)

    def _send_request(self, req: dict[str, Any]) -> dict[str, Any]:
        try:
            return send_ipc_request(req, timeout=8.0)
        except OSError as exc:
            return {"ok": False, "error": f"Daemon unreachable: {exc}"}

    def _update_conn_badge(self, connected: bool, label: str | None = None) -> None:
        new_name = "BadgeOnline" if connected else "BadgeOffline"
        text = label or ("Connected" if connected else "Disconnected")
        if self.lbl_conn_badge.objectName() != new_name:
            self.lbl_conn_badge.setObjectName(new_name)
            self.lbl_conn_badge.style().unpolish(self.lbl_conn_badge)
            self.lbl_conn_badge.style().polish(self.lbl_conn_badge)
        self.lbl_conn_badge.setText(text)

    def _poll_status(self) -> None:
        resp = self._send_request({"cmd": "telemetry"})
        if not resp.get("ok"):
            self._update_conn_badge(False, "Daemon Offline")
            return
        menu_name = str(resp.get("dock_menu_name", "idle")).replace("_", " ").title()
        self.lbl_dock_badge.setText(f"Dock: {menu_name}")
        t = resp.get("telemetry", {})
        self.dashboard_tab.update_telemetry(t)
        self.dock_tab.apply_telemetry(resp)

    def refresh_all(self) -> None:
        info_resp = self.dashboard_tab.refresh()
        if info_resp.get("ok"):
            info = info_resp.get("info", {})
            self._update_conn_badge(True, f"Connected · {info.get('fw_version', '')}".rstrip(" ·"))
            menu_name = str(info.get("dock_menu_name", "idle")).replace("_", " ").title()
            self.lbl_dock_badge.setText(f"Dock: {menu_name}")
            prof = int(info.get("current_profile") or self.config.active_profile)
            if prof in self._profile_btns:
                self._profile_btns[prof].blockSignals(True)
                self._profile_btns[prof].setChecked(True)
                self._profile_btns[prof].blockSignals(False)
            if "game_mode" in info:
                gm = bool(info["game_mode"])
                self.btn_game_mode.blockSignals(True)
                self.btn_game_mode.setChecked(gm)
                self.btn_game_mode.blockSignals(False)
                self.dashboard_tab.set_game_mode_ui(gm)
        else:
            self._update_conn_badge(False, "Disconnected")
        self.dock_tab.sync_from_hardware()

    def switch_profile(self, profile: int) -> None:
        profile = max(1, min(5, int(profile)))
        resp = self._send_request({"cmd": "set_profile", "profile": profile})
        if resp.get("ok"):
            self.config.active_profile = profile
            self._save_cfg()
            if profile in self._profile_btns:
                self._profile_btns[profile].blockSignals(True)
                self._profile_btns[profile].setChecked(True)
                self._profile_btns[profile].blockSignals(False)
            self.lighting_tab.on_profile_changed(profile)
            self.display_keys_tab.on_profile_changed(profile)
            self.dock_tab.on_profile_changed(profile)
            self.dashboard_tab.refresh()
            self.statusBar().showMessage(f"Switched to Profile {profile}", 4000)
        else:
            self.statusBar().showMessage(f"Profile switch failed: {resp.get('error')}", 5000)

    def _toggle_game_mode(self) -> None:
        self.set_game_mode(self.btn_game_mode.isChecked())

    def set_game_mode(self, enabled: bool) -> None:
        resp = self._send_request({"cmd": "set_game_mode", "enabled": enabled})
        if resp.get("ok"):
            self.config.game_mode = enabled
            self._save_cfg()
            self.btn_game_mode.blockSignals(True)
            self.btn_game_mode.setChecked(enabled)
            self.btn_game_mode.blockSignals(False)
            self.dashboard_tab.set_game_mode_ui(enabled)
            state_txt = "enabled" if enabled else "disabled"
            self.statusBar().showMessage(f"Game Mode {state_txt}", 3000)
        else:
            self.btn_game_mode.blockSignals(True)
            self.btn_game_mode.setChecked(not enabled)
            self.btn_game_mode.blockSignals(False)
            self.statusBar().showMessage(f"Game Mode failed: {resp.get('error')}", 5000)

    def _on_layout_change(self, layout: str) -> None:
        self.config.layout = layout
        self._save_cfg()
        self.lighting_tab.set_keyboard_layout(layout)
        self.keys_tab.set_keyboard_layout(layout)
        self.statusBar().showMessage(f"Layout set to {layout}", 3000)


def run_gui(smoke_test: bool = False) -> int:
    """Launch the Qt 6 GUI (or perform an offscreen smoke test)."""
    app = QApplication.instance() or QApplication(sys.argv)
    if isinstance(app, QApplication):
        app.setStyleSheet(DARK_QSS)
        app.setApplicationName("everest-basecamp")
    win = MainWindow()
    if smoke_test:
        win.close()
        return 0
    win.show()
    win.refresh_all()
    return int(app.exec())
