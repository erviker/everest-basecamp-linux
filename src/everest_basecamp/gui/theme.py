"""Shared industrial gunmetal + warm amber design system for Everest Base Camp."""

from __future__ import annotations

from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout, QWidget

BG_CANVAS = "#121214"
BG_CHROME = "#161619"
BG_SURFACE = "#1b1b1f"
BG_WELL = "#101012"
BORDER_HAIRLINE = "#2a2a30"
BORDER_STRONG = "#3a3a42"
TEXT_PRIMARY = "#ececef"
TEXT_SECONDARY = "#9a9aa3"
TEXT_MUTED = "#64646d"
ACCENT = "#d97724"
ACCENT_HOVER = "#e88934"
STATUS_ONLINE = "#4ade80"

MONO_FONT_FAMILY = '"JetBrains Mono", "DejaVu Sans Mono", "Liberation Mono", monospace'

APP_QSS = """
* {
    font-family: "Inter", "Noto Sans", "DejaVu Sans", sans-serif;
}
QMainWindow, QWidget {
    background-color: #121214;
    color: #ececef;
    font-size: 9pt;
}
QFrame#HeaderBar {
    background-color: #161619;
    border-bottom: 1px solid #2a2a30;
}
QLabel#AppTitle {
    font-size: 10.5pt;
    font-weight: 700;
    color: #ececef;
    letter-spacing: 0.2px;
}
QLabel#HeaderStatus {
    font-family: "JetBrains Mono", "DejaVu Sans Mono", "Liberation Mono", monospace;
    font-size: 8.5pt;
    color: #9a9aa3;
    background-color: transparent;
}
QLabel#MonoValue {
    font-family: "JetBrains Mono", "DejaVu Sans Mono", "Liberation Mono", monospace;
    font-size: 8.5pt;
    color: #ececef;
    background-color: transparent;
}
QLabel#MutedText {
    font-size: 8pt;
    color: #64646d;
    background-color: transparent;
}
QLabel#SectionTitle {
    font-size: 8.5pt;
    font-weight: 700;
    color: #9a9aa3;
    letter-spacing: 0.9px;
    background-color: transparent;
}
QLabel#FormLabel {
    color: #9a9aa3;
    font-size: 8.5pt;
    background-color: transparent;
}
QFrame#Hairline {
    background-color: #2a2a30;
    max-height: 1px;
    min-height: 1px;
    border: none;
}
QFrame#VHairline {
    background-color: #2a2a30;
    max-width: 1px;
    min-width: 1px;
    border: none;
}
QFrame#SurfacePanel {
    background-color: #1b1b1f;
    border: 1px solid #2a2a30;
    border-radius: 6px;
}
QFrame#NavRail {
    background-color: #161619;
    border-right: 1px solid #2a2a30;
}
QListWidget#Sidebar {
    background-color: transparent;
    border: none;
    padding: 10px 0px;
    outline: none;
}
QListWidget#Sidebar::item {
    color: #9a9aa3;
    padding: 8px 14px 8px 16px;
    margin: 1px 0px;
    border-left: 2px solid transparent;
    font-size: 9pt;
    font-weight: 500;
}
QListWidget#Sidebar::item:hover {
    background-color: #1e1e23;
    color: #ececef;
}
QListWidget#Sidebar::item:selected {
    background-color: #1f1a16;
    color: #ececef;
    font-weight: 600;
    border-left: 2px solid #d97724;
}
QFrame#NavFooter {
    background-color: transparent;
    border-top: 1px solid #2a2a30;
}
QLabel#NavFooterTitle {
    font-family: "JetBrains Mono", "DejaVu Sans Mono", "Liberation Mono", monospace;
    font-size: 7.5pt;
    color: #64646d;
    letter-spacing: 0.6px;
    background-color: transparent;
}
QLabel#NavFooterValue {
    font-family: "JetBrains Mono", "DejaVu Sans Mono", "Liberation Mono", monospace;
    font-size: 8pt;
    color: #9a9aa3;
    background-color: transparent;
}
QPushButton {
    background-color: #202025;
    border: 1px solid #2e2e36;
    border-radius: 4px;
    padding: 5px 12px;
    color: #ececef;
    font-size: 8.5pt;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #28282f;
    border-color: #464652;
}
QPushButton:pressed {
    background-color: #18181c;
}
QPushButton:disabled {
    background-color: #161619;
    border-color: #222228;
    color: #55555e;
}
QPushButton[class="primary"] {
    background-color: #d97724;
    border: 1px solid #e08232;
    color: #111113;
    font-weight: 700;
}
QPushButton[class="primary"]:hover {
    background-color: #e88934;
    border-color: #f09b4d;
}
QPushButton[class="primary"]:pressed {
    background-color: #bd651b;
}
QPushButton[class="ghost"] {
    background-color: transparent;
    border: 1px solid #2a2a30;
    color: #9a9aa3;
}
QPushButton[class="ghost"]:hover {
    background-color: #202025;
    color: #ececef;
    border-color: #3a3a42;
}
QPushButton[class="danger"] {
    background-color: transparent;
    border: 1px solid #592f32;
    color: #e09195;
}
QPushButton[class="danger"]:hover {
    background-color: #2c191b;
    border-color: #8c4246;
}
QPushButton[class="seg"] {
    background-color: #121214;
    border: 1px solid #2a2a30;
    border-radius: 0px;
    padding: 4px 10px;
    min-width: 24px;
    color: #9a9aa3;
    font-family: "JetBrains Mono", "DejaVu Sans Mono", "Liberation Mono", monospace;
    font-size: 8.5pt;
    font-weight: 600;
    margin-left: -1px;
}
QPushButton[class="seg"]:hover {
    color: #ececef;
    background-color: #1e1e23;
}
QPushButton[class="seg"]:checked {
    background-color: #d97724;
    border-color: #d97724;
    color: #111113;
}
QPushButton[segPos="first"] {
    border-top-left-radius: 4px;
    border-bottom-left-radius: 4px;
    margin-left: 0px;
}
QPushButton[segPos="last"] {
    border-top-right-radius: 4px;
    border-bottom-right-radius: 4px;
}
QPushButton#GameModeBtn {
    background-color: #1b1b1f;
    border: 1px solid #2a2a30;
    border-radius: 4px;
    padding: 4px 10px;
    color: #9a9aa3;
    font-size: 8pt;
    font-weight: 600;
}
QPushButton#GameModeBtn:hover {
    color: #ececef;
    border-color: #3a3a42;
}
QPushButton#GameModeBtn:checked {
    background-color: #2b1d12;
    border-color: #d97724;
    color: #f2a15a;
}
QComboBox, QLineEdit, QSpinBox {
    background-color: #101012;
    border: 1px solid #2a2a30;
    border-radius: 4px;
    padding: 4px 8px;
    color: #ececef;
    font-size: 8.5pt;
}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus {
    border-color: #d97724;
}
QComboBox::drop-down {
    border: none;
    width: 18px;
}
QComboBox QAbstractItemView {
    background-color: #1b1b1f;
    border: 1px solid #3a3a42;
    selection-background-color: #2d2219;
    selection-color: #ececef;
    color: #ececef;
    outline: none;
}
QListWidget#MacroList {
    background-color: #101012;
    border: 1px solid #2a2a30;
    border-radius: 4px;
    padding: 4px;
    font-family: "JetBrains Mono", "DejaVu Sans Mono", "Liberation Mono", monospace;
    font-size: 8.2pt;
    color: #d4d4da;
    outline: none;
}
QListWidget#MacroList::item {
    padding: 3px 6px;
    border-radius: 2px;
}
QListWidget#MacroList::item:selected {
    background-color: #2b1d12;
    color: #ececef;
}
QSlider::groove:horizontal {
    height: 4px;
    background: #26262c;
    border-radius: 2px;
}
QSlider::sub-page:horizontal {
    background: #d97724;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #ececef;
    border: 1px solid #161619;
    width: 12px;
    height: 12px;
    margin: -4px 0;
    border-radius: 6px;
}
QSlider::handle:horizontal:hover {
    background: #ffffff;
    border-color: #d97724;
}
QProgressBar#SlimMeter {
    background-color: #232329;
    border: none;
    border-radius: 2px;
    min-height: 4px;
    max-height: 4px;
}
QProgressBar#SlimMeter::chunk {
    background-color: #d97724;
    border-radius: 2px;
}
QCheckBox {
    spacing: 8px;
    color: #d4d4da;
    font-size: 8.5pt;
    background-color: transparent;
}
QCheckBox::indicator {
    width: 14px;
    height: 14px;
    border-radius: 3px;
    border: 1px solid #3a3a42;
    background-color: #101012;
}
QCheckBox::indicator:hover {
    border-color: #64646d;
}
QCheckBox::indicator:checked {
    background-color: #d97724;
    border-color: #d97724;
    image: url(__CHECK_SVG__);
}
QCheckBox:disabled {
    color: #55555e;
}
QCheckBox::indicator:disabled {
    border-color: #2a2a30;
    background-color: #141417;
}
QCheckBox::indicator:checked:disabled {
    background-color: #3a3a42;
    border-color: #464652;
    image: url(__CHECK_SVG__);
}
QComboBox::down-arrow {
    image: url(__CHEVRON_SVG__);
    width: 10px;
    height: 6px;
}
QScrollArea {
    border: none;
    background-color: transparent;
}
QScrollBar:vertical {
    background: #121214;
    width: 7px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #2a2a30;
    min-height: 24px;
    border-radius: 3px;
}
QScrollBar::handle:vertical:hover {
    background: #464652;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QToolTip {
    background-color: #1b1b1f;
    color: #ececef;
    border: 1px solid #3a3a42;
    padding: 4px 6px;
    font-family: "JetBrains Mono", "DejaVu Sans Mono", "Liberation Mono", monospace;
    font-size: 8pt;
}
QStatusBar {
    background-color: #161619;
    border-top: 1px solid #2a2a30;
    color: #64646d;
    font-family: "JetBrains Mono", "DejaVu Sans Mono", "Liberation Mono", monospace;
    font-size: 8pt;
}
"""


def build_qss() -> str:
    """Return APP_QSS with resolved local SVG indicator URLs."""
    icon_dir = Path(__file__).resolve().parent / "icons"
    check_url = (icon_dir / "check.svg").as_posix()
    chevron_url = (icon_dir / "chevron-down.svg").as_posix()
    return APP_QSS.replace("__CHECK_SVG__", check_url).replace("__CHEVRON_SVG__", chevron_url)


def text_on_color(hex_color: str) -> str:
    """Choose dark or light text with strong contrast on an RGB swatch."""
    col = QColor(hex_color)
    lum = 0.299 * col.red() + 0.587 * col.green() + 0.114 * col.blue()
    return "#111113" if lum > 145 else "#f4f4f6"


def pil_to_pixmap(img: Image.Image) -> QPixmap:
    """Convert a Pillow image safely into a Qt QPixmap."""
    rgb = img.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimg = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(qimg.copy())


def make_hairline() -> QFrame:
    """Create a 1 px horizontal divider."""
    line = QFrame()
    line.setObjectName("Hairline")
    return line


def make_vhairline() -> QFrame:
    """Create a 1 px vertical divider."""
    line = QFrame()
    line.setObjectName("VHairline")
    return line


def make_section_header(title: str, subtitle: str = "") -> QWidget:
    """Clean typographic section heading with a 1 px bottom hairline."""
    wrapper = QWidget()
    wrapper.setStyleSheet("background-color: transparent;")
    lay = QVBoxLayout(wrapper)
    lay.setContentsMargins(0, 0, 0, 4)
    lay.setSpacing(4)

    top = QHBoxLayout()
    top.setContentsMargins(0, 0, 0, 0)
    lbl = QLabel(title.upper())
    lbl.setObjectName("SectionTitle")
    top.addWidget(lbl)
    if subtitle:
        sub = QLabel(subtitle)
        sub.setObjectName("MutedText")
        top.addStretch()
        top.addWidget(sub)
    else:
        top.addStretch()
    lay.addLayout(top)
    lay.addWidget(make_hairline())
    return wrapper


class TelemetryRow(QWidget):
    """Compact metric row with label, slim 4 px meter, and monospace readout."""

    def __init__(
        self,
        label: str,
        maximum: int = 100,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setStyleSheet("background-color: transparent;")
        self._max = max(1, maximum)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(10)

        self.lbl_name = QLabel(label)
        self.lbl_name.setObjectName("FormLabel")
        self.lbl_name.setFixedWidth(56)

        self.bar = QProgressBar()
        self.bar.setObjectName("SlimMeter")
        self.bar.setRange(0, self._max)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)

        self.lbl_value = QLabel("0%")
        self.lbl_value.setObjectName("MonoValue")
        self.lbl_value.setFixedWidth(92)
        self.lbl_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        lay.addWidget(self.lbl_name)
        lay.addWidget(self.bar, 1)
        lay.addWidget(self.lbl_value)

    def value(self) -> int:
        return int(self.bar.value())

    def set_reading(self, val: int, text: str) -> None:
        clamped = max(0, min(self._max, int(val)))
        self.bar.setValue(clamped)
        self.lbl_value.setText(text)
