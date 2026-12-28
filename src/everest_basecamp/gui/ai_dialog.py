"""AI Hook Assistant dialog for macro generation, config patching, and MCP setup."""

from __future__ import annotations

import json
from typing import Any, Callable

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..ai.hooks import (
    AiActionPlan,
    AiMacroPlan,
    apply_action_plan,
    plan_host_bindings,
    request_ai_plan,
)
from ..config.store import AppConfig
from .theme import make_section_header


def _format_plan_preview(plan: AiActionPlan) -> str:
    lines: list[str] = []
    if plan.summary:
        lines.append(f"SUMMARY: {plan.summary}")
    if plan.warnings:
        lines.append("WARNINGS:")
        for w in plan.warnings:
            lines.append(f"  - {w}")
    if plan.macro is not None:
        total_ms = sum(int(s.get("delay_ms", 20)) for s in plan.macro.steps)
        target = plan.macro.target_key or "unassigned"
        lines.append(
            f"MACRO -> {target} ({len(plan.macro.steps)} steps · {total_ms} ms · "
            f"mode {plan.macro.mode} · x{plan.macro.repeats})"
        )
        for idx, s in enumerate(plan.macro.steps[:32], 1):
            edge = "DN" if int(s.get("action", 1)) == 1 else "UP"
            kname = str(s.get("key_name", s.get("key_byte")))
            lines.append(f"  {idx:02d}  {edge}  {kname:<18}  {int(s.get('delay_ms', 20)):>4} ms")
        if len(plan.macro.steps) > 32:
            lines.append(f"  ... ({len(plan.macro.steps) - 32} more steps)")
    if plan.remaps:
        lines.append("REMAPS:")
        for rm in plan.remaps:
            lines.append(f"  {rm.src_key} -> {rm.action} (mods={rm.mods})")
    if plan.display_keys:
        lines.append("DISPLAY KEYS:")
        for dk in plan.display_keys:
            parts = [f"D{dk.key_index}"]
            if dk.text is not None:
                parts.append(f'text="{dk.text}"')
            if dk.badge_style is not None:
                parts.append(f"style={dk.badge_style}")
            if dk.icon is not None:
                parts.append(f"icon={dk.icon or 'none'}")
            if dk.action_type is not None:
                parts.append(f"action={dk.action_type}:{dk.action_value or ''}")
            lines.append("  " + "  ".join(parts))
    if plan.config_patch:
        lines.append("CONFIG PATCH:")
        lines.append(json.dumps(plan.config_patch, indent=2))
    if not lines:
        lines.append("(empty plan)")
    return "\n".join(lines)


class _AiWorker(QThread):
    finished_plan = Signal(object)
    failed = Signal(str)

    def __init__(self, prompt: str, config: AppConfig, task: str) -> None:
        super().__init__()
        self._prompt = prompt
        self._config = config
        self._task = task

    def run(self) -> None:
        try:
            plan = request_ai_plan(self._prompt, self._config, task=self._task)
            self.finished_plan.emit(plan)
        except Exception as exc:
            self.failed.emit(str(exc))


class AiAssistantDialog(QDialog):
    """Modal industrial utility dialog for AI macro authoring and config hooks."""

    def __init__(
        self,
        config: AppConfig,
        send_request: Callable[[dict[str, Any]], dict[str, Any]],
        save_cfg: Callable[[], None],
        initial_task: str = "auto",
        on_macro_loaded: Callable[[AiMacroPlan], None] | None = None,
        on_plan_applied: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("AI Hooks — Macro & Config")
        self.resize(760, 560)
        self.setMinimumSize(640, 480)
        self._config = config
        self._send = send_request
        self._save_cfg = save_cfg
        self._on_macro_loaded = on_macro_loaded
        self._on_plan_applied = on_plan_applied
        self._current_plan: AiActionPlan | None = None
        self._worker: _AiWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        self.tabs = QTabWidget()
        self.tabs.setStyleSheet(
            "QWidget#AiTabPage { background-color: transparent; } "
            "QTabWidget::pane { border: 1px solid #2a2a30; border-radius: 6px; "
            "background-color: #161619; top: -1px; } "
            "QTabBar::tab { background: #121214; color: #9a9aa3; border: 1px solid #2a2a30; "
            "padding: 6px 14px; margin-right: 4px; border-top-left-radius: 4px; "
            "border-top-right-radius: 4px; font-weight: 600; font-size: 8.5pt; } "
            "QTabBar::tab:selected { background: #161619; color: #ececef; "
            "border-bottom-color: #161619; border-top: 2px solid #d97724; }"
        )

        # Tab 1: Prompt & Plan
        plan_tab = QWidget()
        plan_tab.setObjectName("AiTabPage")
        play = QVBoxLayout(plan_tab)
        play.setContentsMargins(16, 14, 16, 14)
        play.setSpacing(10)

        top_row = QHBoxLayout()
        top_row.setSpacing(10)
        lbl_task = QLabel("Task")
        lbl_task.setObjectName("FormLabel")
        self.cmb_task = QComboBox()
        self.cmb_task.addItem("Auto (Macro + Config)", "auto")
        self.cmb_task.addItem("Macro Only", "macro")
        self.cmb_task.addItem("Config && Display Keys", "config")
        t_idx = self.cmb_task.findData(initial_task)
        self.cmb_task.setCurrentIndex(max(0, t_idx))
        self.btn_copy_mcp = QPushButton("Copy MCP JSON")
        self.btn_copy_mcp.setProperty("class", "ghost")
        self.btn_copy_mcp.clicked.connect(self._copy_mcp_json)
        top_row.addWidget(lbl_task)
        top_row.addWidget(self.cmb_task)
        top_row.addStretch()
        top_row.addWidget(self.btn_copy_mcp)
        play.addLayout(top_row)

        self.txt_prompt = QPlainTextEdit()
        self.txt_prompt.setMaximumHeight(92)
        self.txt_prompt.setPlaceholderText(
            "Example: Bind F1 to Ctrl+Shift+C, wait 50 ms, press Enter. "
            "Set D1 to Crimson Record badge."
        )
        self.txt_prompt.setStyleSheet(
            "background-color: #101012; border: 1px solid #2a2a30; border-radius: 4px; "
            "padding: 6px; color: #ececef; font-size: 9pt;"
        )
        play.addWidget(self.txt_prompt)

        gen_row = QHBoxLayout()
        gen_row.setSpacing(8)
        self.btn_generate = QPushButton("Generate Plan")
        self.btn_generate.setProperty("class", "primary")
        self.btn_generate.clicked.connect(self._generate_plan)
        self.lbl_status = QLabel("configure endpoint or local hook command in Hook Settings")
        self.lbl_status.setObjectName("MutedText")
        gen_row.addWidget(self.btn_generate)
        gen_row.addWidget(self.lbl_status, 1)
        play.addLayout(gen_row)

        play.addWidget(make_section_header("Plan Preview", "review before applying"))
        self.txt_preview = QPlainTextEdit()
        self.txt_preview.setReadOnly(True)
        self.txt_preview.setPlaceholderText("Generated macro steps and config changes appear here.")
        self.txt_preview.setStyleSheet(
            "background-color: #101012; border: 1px solid #2a2a30; border-radius: 4px; "
            'padding: 8px; color: #d4d4da; font-family: "JetBrains Mono", "DejaVu Sans Mono", '
            "monospace; font-size: 8.2pt;"
        )
        play.addWidget(self.txt_preview, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.btn_load_macro = QPushButton("Load Macro into Editor")
        self.btn_load_macro.setEnabled(False)
        self.btn_load_macro.clicked.connect(self._load_macro_only)
        self.btn_apply = QPushButton("Apply Plan")
        self.btn_apply.setProperty("class", "primary")
        self.btn_apply.setEnabled(False)
        self.btn_apply.clicked.connect(self._apply_plan)
        btn_close = QPushButton("Close")
        btn_close.setProperty("class", "ghost")
        btn_close.clicked.connect(self.accept)
        footer.addWidget(self.btn_load_macro)
        footer.addWidget(self.btn_apply)
        footer.addStretch()
        footer.addWidget(btn_close)
        play.addLayout(footer)
        self.tabs.addTab(plan_tab, "Prompt && Plan")

        # Tab 2: Hook Settings
        cfg_tab = QWidget()
        cfg_tab.setObjectName("AiTabPage")
        clay = QVBoxLayout(cfg_tab)
        clay.setContentsMargins(16, 16, 16, 16)
        clay.setSpacing(12)
        clay.addWidget(make_section_header("OpenAI-Compatible Endpoint"))

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)

        def _fl(text: str) -> QLabel:
            lbl = QLabel(text)
            lbl.setObjectName("FormLabel")
            return lbl

        self.txt_endpoint = QLineEdit(config.ai.endpoint)
        self.txt_endpoint.setPlaceholderText("http://127.0.0.1:11434/v1")
        form.addRow(_fl("Endpoint"), self.txt_endpoint)

        self.txt_model = QLineEdit(config.ai.model)
        self.txt_model.setPlaceholderText("e.g. qwen2.5-coder:7b or gpt-4o-mini")
        form.addRow(_fl("Model"), self.txt_model)

        self.txt_api_env = QLineEdit(config.ai.api_key_env)
        self.txt_api_env.setPlaceholderText("EVEREST_AI_API_KEY")
        form.addRow(_fl("API Key Env"), self.txt_api_env)

        env_note = QLabel("Read from environment variable only. Plaintext keys are never saved.")
        env_note.setObjectName("MutedText")
        form.addRow("", env_note)

        self.txt_hook_cmd = QLineEdit(config.ai.hook_command)
        self.txt_hook_cmd.setPlaceholderText("Optional local CLI hook (JSON stdin -> JSON stdout)")
        form.addRow(_fl("Hook Command"), self.txt_hook_cmd)

        self.spn_timeout = QSpinBox()
        self.spn_timeout.setRange(5, 300)
        self.spn_timeout.setValue(int(config.ai.timeout_sec))
        self.spn_timeout.setSuffix(" s")
        form.addRow(_fl("Timeout"), self.spn_timeout)
        clay.addLayout(form)

        srow = QHBoxLayout()
        btn_save = QPushButton("Save Hook Settings")
        btn_save.setProperty("class", "primary")
        btn_save.clicked.connect(self._save_hook_settings)
        self.lbl_settings_status = QLabel("")
        self.lbl_settings_status.setObjectName("MutedText")
        srow.addWidget(btn_save)
        srow.addWidget(self.lbl_settings_status, 1)
        clay.addLayout(srow)
        clay.addSpacing(8)
        clay.addWidget(make_section_header("Built-in MCP Server", "stdio JSON-RPC 2.0"))
        mcp_box = QPlainTextEdit(
            json.dumps(
                {
                    "mcpServers": {
                        "everest-basecamp": {"command": "everest-basecamp", "args": ["mcp"]}
                    }
                },
                indent=2,
            )
        )
        mcp_box.setReadOnly(True)
        mcp_box.setMaximumHeight(110)
        mcp_box.setStyleSheet(
            "background-color: #101012; border: 1px solid #2a2a30; border-radius: 4px; "
            'padding: 6px; color: #9a9aa3; font-family: "JetBrains Mono", "DejaVu Sans Mono", '
            "monospace; font-size: 8pt;"
        )
        clay.addWidget(mcp_box)
        clay.addStretch()
        self.tabs.addTab(cfg_tab, "Hook Settings")

        root.addWidget(self.tabs, 1)
        if config.ai.hook_command.strip() or config.ai.model.strip():
            self.lbl_status.setText("ready")

    def _save_hook_settings(self) -> None:
        self._config.ai.endpoint = self.txt_endpoint.text().strip() or "http://127.0.0.1:11434/v1"
        self._config.ai.model = self.txt_model.text().strip()
        self._config.ai.api_key_env = self.txt_api_env.text().strip() or "EVEREST_AI_API_KEY"
        self._config.ai.hook_command = self.txt_hook_cmd.text().strip()
        self._config.ai.timeout_sec = float(self.spn_timeout.value())
        self._config.ai.enabled = bool(self._config.ai.hook_command or self._config.ai.model)
        self._save_cfg()
        self.lbl_settings_status.setText("saved hook settings")
        self.lbl_status.setText("hook settings updated")

    def _copy_mcp_json(self) -> None:
        snippet = json.dumps(
            {"mcpServers": {"everest-basecamp": {"command": "everest-basecamp", "args": ["mcp"]}}},
            indent=2,
        )
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(snippet)
        self.lbl_status.setText("copied MCP server config JSON")

    def _generate_plan(self) -> None:
        prompt = self.txt_prompt.toPlainText().strip()
        if not prompt:
            self.lbl_status.setText("enter a request first")
            return
        self.btn_generate.setEnabled(False)
        self.btn_apply.setEnabled(False)
        self.btn_load_macro.setEnabled(False)
        self.lbl_status.setText("generating plan...")
        task = str(self.cmb_task.currentData() or "auto")
        self._worker = _AiWorker(prompt, self._config, task)
        self._worker.finished_plan.connect(self._on_plan_ready)
        self._worker.failed.connect(self._on_plan_failed)
        self._worker.start()

    def _on_plan_ready(self, plan_obj: object) -> None:
        self.btn_generate.setEnabled(True)
        if not isinstance(plan_obj, AiActionPlan):
            return
        self._current_plan = plan_obj
        self.txt_preview.setPlainText(_format_plan_preview(plan_obj))
        self.btn_apply.setEnabled(True)
        self.btn_load_macro.setEnabled(plan_obj.macro is not None and bool(plan_obj.macro.steps))
        self.lbl_status.setText("plan ready — review and apply")

    def _on_plan_failed(self, error: str) -> None:
        self.btn_generate.setEnabled(True)
        self.lbl_status.setText(f"error: {error}")

    def _load_macro_only(self) -> None:
        if self._current_plan is None or self._current_plan.macro is None:
            return
        if self._on_macro_loaded is not None:
            self._on_macro_loaded(self._current_plan.macro)
        self.lbl_status.setText("loaded macro into Keys && Macros editor")

    def _confirm_host_bindings(self, bindings: list[str]) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Allow commands and URLs?")
        # The text comes from the AI, so never render it as markup
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(
            "This plan lets keys run these commands or open these URLs:\n\n" + "\n".join(bindings)
        )
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _apply_plan(self) -> None:
        if self._current_plan is None:
            return
        try:
            bindings = plan_host_bindings(self._current_plan, self._config)
            if bindings and not self._confirm_host_bindings(bindings):
                self.lbl_status.setText("plan not applied")
                return
            res = apply_action_plan(
                self._current_plan,
                self._config,
                self._send,
                self._save_cfg,
                apply_hardware=True,
                allow_commands=bool(bindings),
            )
        except (OSError, ValueError) as exc:
            self.lbl_status.setText(f"error: {exc}")
            return
        if self._on_plan_applied is not None:
            self._on_plan_applied()
        if res["ok"]:
            self.lbl_status.setText(f"applied {len(res['applied'])} change(s)")
        else:
            self.lbl_status.setText("partial errors: " + ", ".join(res["errors"]))
