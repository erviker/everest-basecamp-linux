"""Main PySide6 hardware utility window, system tray icon, and IPC bridge."""

from __future__ import annotations

import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPaintEvent, QPixmap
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
from .ai_dialog import AiAssistantDialog
from .dashboard_tab import DashboardTab
from .display_keys_tab import DisplayKeysTab
from .dock_tab import DockTab
from .keys_tab import KeysTab
from .lighting_tab import LightingTab
from .theme import STATUS_ONLINE, TEXT_MUTED, build_qss

DARK_QSS = build_qss()


class _StatusDot(QWidget):
    """Minimal 7 px solid hardware connection indicator dot."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(10, 10)
        self._online = False

    def set_online(self, online: bool) -> None:
        if self._online != online:
            self._online = online
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(STATUS_ONLINE if self._online else TEXT_MUTED))
        painter.drawEllipse(1, 1, 8, 8)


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
    painter.setBrush(QColor("#1a1a1e"))
    painter.setPen(QColor("#d97724"))
    painter.drawRoundedRect(6, 14, 52, 36, 6, 6)
    painter.end()
    return QIcon(pix)


class MainWindow(QMainWindow):
    """Main desktop window for Everest Base Camp Linux."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Everest Base Camp")
        self.resize(1180, 760)
        self.setMinimumSize(1020, 680)
        app_icon = _load_app_icon()
        self.setWindowIcon(app_icon)
        self.config = load_config()

        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Slim 44 px top utility bar
        header = QFrame()
        header.setObjectName("HeaderBar")
        header.setFixedHeight(44)
        hlay = QHBoxLayout(header)
        hlay.setContentsMargins(14, 0, 14, 0)
        hlay.setSpacing(10)

        logo_lbl = QLabel()
        logo_lbl.setPixmap(app_icon.pixmap(QSize(22, 22)))
        logo_lbl.setStyleSheet("background-color: transparent;")
        hlay.addWidget(logo_lbl)

        lbl_title = QLabel("Everest Base Camp")
        lbl_title.setObjectName("AppTitle")
        lbl_title.setStyleSheet("background-color: transparent;")
        hlay.addWidget(lbl_title)

        sep = QFrame()
        sep.setObjectName("VHairline")
        sep.setFixedHeight(16)
        hlay.addSpacing(4)
        hlay.addWidget(sep)
        hlay.addSpacing(4)

        self._conn_dot = _StatusDot()
        self._conn_dot.setStyleSheet("background-color: transparent;")
        hlay.addWidget(self._conn_dot)

        self.lbl_conn_status = QLabel("checking")
        self.lbl_conn_status.setObjectName("HeaderStatus")
        hlay.addWidget(self.lbl_conn_status)

        hlay.addStretch()

        lbl_prof = QLabel("PROFILE")
        lbl_prof.setObjectName("NavFooterTitle")
        hlay.addWidget(lbl_prof)

        seg_wrap = QHBoxLayout()
        seg_wrap.setSpacing(0)
        self._profile_group = QButtonGroup(self)
        self._profile_group.setExclusive(True)
        self._profile_btns: dict[int, QPushButton] = {}
        for i in range(1, 6):
            btn = QPushButton(str(i))
            btn.setCheckable(True)
            btn.setProperty("class", "seg")
            if i == 1:
                btn.setProperty("segPos", "first")
            elif i == 5:
                btn.setProperty("segPos", "last")
            if i == self.config.active_profile:
                btn.setChecked(True)
            btn.clicked.connect(lambda _c=False, idx=i: self.switch_profile(idx))
            self._profile_group.addButton(btn, i)
            self._profile_btns[i] = btn
            seg_wrap.addWidget(btn)
        hlay.addLayout(seg_wrap)

        hlay.addSpacing(8)
        self.btn_ai_hooks = QPushButton("AI Hooks")
        self.btn_ai_hooks.setProperty("class", "ghost")
        self.btn_ai_hooks.clicked.connect(lambda: self.open_ai_dialog("auto"))
        hlay.addWidget(self.btn_ai_hooks)

        hlay.addSpacing(6)
        self.btn_game_mode = QPushButton("Game Mode")
        self.btn_game_mode.setObjectName("GameModeBtn")
        self.btn_game_mode.setCheckable(True)
        self.btn_game_mode.setChecked(self.config.game_mode)
        self.btn_game_mode.clicked.connect(self._toggle_game_mode)
        hlay.addWidget(self.btn_game_mode)

        root.addWidget(header)

        # Body: 172 px navigation rail + stacked page area
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        nav_rail = QFrame()
        nav_rail.setObjectName("NavRail")
        nav_rail.setFixedWidth(172)
        nlay = QVBoxLayout(nav_rail)
        nlay.setContentsMargins(0, 0, 0, 0)
        nlay.setSpacing(0)

        self.sidebar = QListWidget()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for label in [
            "Overview",
            "Lighting",
            "Keys & Macros",
            "Display Keys",
            "Media Dock",
        ]:
            item = QListWidgetItem(label)
            item.setSizeHint(QSize(170, 34))
            self.sidebar.addItem(item)
        nlay.addWidget(self.sidebar, 1)

        footer = QFrame()
        footer.setObjectName("NavFooter")
        flay = QVBoxLayout(footer)
        flay.setContentsMargins(14, 10, 14, 12)
        flay.setSpacing(3)
        ft_dock = QLabel("DIAL APP")
        ft_dock.setObjectName("NavFooterTitle")
        self.lbl_footer_dock = QLabel("Idle")
        self.lbl_footer_dock.setObjectName("NavFooterValue")
        ft_mod = QLabel("MODULES")
        ft_mod.setObjectName("NavFooterTitle")
        self.lbl_footer_modules = QLabel("No modules")
        self.lbl_footer_modules.setObjectName("NavFooterValue")
        flay.addWidget(ft_dock)
        flay.addWidget(self.lbl_footer_dock)
        flay.addSpacing(6)
        flay.addWidget(ft_mod)
        flay.addWidget(self.lbl_footer_modules)
        nlay.addWidget(footer)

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
        self.keys_tab = KeysTab(
            self.config.layout, self._send_request, on_open_ai=self.open_ai_dialog
        )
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

        body.addWidget(nav_rail)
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
            act_p = QAction(f"Profile {i}", self)
            act_p.triggered.connect(lambda _c=False, idx=i: self.switch_profile(idx))
            tray_menu.addAction(act_p)
        tray_menu.addSeparator()
        act_quit = QAction("Quit", self)
        act_quit.triggered.connect(QApplication.quit)
        tray_menu.addAction(act_quit)
        self._tray.setContextMenu(tray_menu)
        self._tray.setToolTip("Everest Base Camp")
        self._tray.show()

        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._poll_status)
        self._timer.start()

    def _save_cfg(self) -> None:
        before = asdict(self.config)
        save_config(self.config)
        if asdict(self.config) != before:
            # Another process changed the config, so stale widgets must not write it back
            self._show_config()

    def _send_request(self, req: dict[str, Any]) -> dict[str, Any]:
        try:
            return send_ipc_request(req, timeout=30.0)
        except OSError as exc:
            return {"ok": False, "error": f"Daemon unreachable: {exc}"}

    def _update_conn_status(self, connected: bool, label: str) -> None:
        self._conn_dot.set_online(connected)
        self.lbl_conn_status.setText(label)

    def _update_modules_footer(self, info: dict[str, Any]) -> None:
        parts: list[str] = []
        if info.get("numpad_connected"):
            parts.append("NP")
        if info.get("dock_connected"):
            parts.append("Dock")
        self.lbl_footer_modules.setText(" · ".join(parts) if parts else "TKL only")

    def _poll_status(self) -> None:
        resp = self._send_request({"cmd": "telemetry"})
        if not resp.get("ok"):
            self._update_conn_status(False, "daemon offline")
            return
        menu_name = str(resp.get("dock_menu_name", "idle")).replace("_", " ").title()
        self.lbl_footer_dock.setText(menu_name)
        t = resp.get("telemetry", {})
        self.dashboard_tab.update_telemetry(t)
        self.dock_tab.apply_telemetry(resp)

    def refresh_all(self) -> None:
        info_resp = self.dashboard_tab.refresh()
        if info_resp.get("ok"):
            info = info_resp.get("info", {})
            fw = str(info.get("fw_version", "")).strip()
            self._update_conn_status(True, f"3282:0001  fw {fw}" if fw else "3282:0001")
            menu_name = str(info.get("dock_menu_name", "idle")).replace("_", " ").title()
            self.lbl_footer_dock.setText(menu_name)
            self._update_modules_footer(info)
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
            self._update_conn_status(False, "disconnected")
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
            self.statusBar().showMessage(f"profile {profile}", 4000)
        else:
            self.statusBar().showMessage(f"profile switch failed: {resp.get('error')}", 5000)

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
            self.statusBar().showMessage("game mode on" if enabled else "game mode off", 3000)
        else:
            self.btn_game_mode.blockSignals(True)
            self.btn_game_mode.setChecked(not enabled)
            self.btn_game_mode.blockSignals(False)
            self.statusBar().showMessage(f"game mode failed: {resp.get('error')}", 5000)

    def open_ai_dialog(self, initial_task: str = "auto") -> None:
        dlg = AiAssistantDialog(
            config=self.config,
            send_request=self._send_request,
            save_cfg=self._save_cfg,
            initial_task=initial_task,
            on_macro_loaded=self._on_ai_macro_loaded,
            on_plan_applied=self._on_ai_plan_applied,
            parent=self,
        )
        dlg.exec()

    def _on_ai_macro_loaded(self, plan: Any) -> None:
        self.sidebar.setCurrentRow(2)
        self.keys_tab.load_macro_plan(plan)

    def _on_ai_plan_applied(self) -> None:
        self._show_config()
        self.statusBar().showMessage("AI plan applied", 4000)

    def _show_config(self) -> None:
        prof = self.config.active_profile
        self.lighting_tab.on_profile_changed(prof)
        self.display_keys_tab.on_profile_changed(prof)
        self.dock_tab.on_profile_changed(prof)
        self.lighting_tab.set_keyboard_layout(self.config.layout)
        self.keys_tab.set_keyboard_layout(self.config.layout)
        if prof in self._profile_btns:
            self._profile_btns[prof].blockSignals(True)
            self._profile_btns[prof].setChecked(True)
            self._profile_btns[prof].blockSignals(False)
        self.btn_game_mode.blockSignals(True)
        self.btn_game_mode.setChecked(self.config.game_mode)
        self.btn_game_mode.blockSignals(False)
        self.dashboard_tab.set_game_mode_ui(self.config.game_mode)

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        self._timer.stop()
        self._tray.hide()
        super().closeEvent(event)

    def _on_layout_change(self, layout: str) -> None:
        self.config.layout = layout
        self._save_cfg()
        self.lighting_tab.set_keyboard_layout(layout)
        self.keys_tab.set_keyboard_layout(layout)
        self.statusBar().showMessage(f"keymap {layout}", 3000)


def run_gui(smoke_test: bool = False) -> int:
    """Launch the Qt 6 GUI (or perform an offscreen smoke test)."""
    app = QApplication.instance() or QApplication(sys.argv)
    if isinstance(app, QApplication):
        app.setStyleSheet(build_qss())
        app.setApplicationName("everest-basecamp")
    win = MainWindow()
    if smoke_test:
        win.close()
        return 0
    win.show()
    win.refresh_all()
    return int(app.exec())
