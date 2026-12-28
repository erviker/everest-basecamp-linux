"""Interactive visual keyboard canvas supporting ISO Norwegian and ANSI layouts."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QToolTip, QWidget

from ..data import load_keymap


class KeyboardWidget(QWidget):
    """Draws the Everest Max with selectable, hoverable, and paintable physical keys."""

    key_clicked = Signal(dict)
    key_painted = Signal(int, str)  # (matrix_id, "#rrggbb")

    def __init__(self, layout: str = "iso_no", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout_name = layout
        self._keys: list[dict[str, Any]] = []
        self._rects: list[tuple[QRectF, dict[str, Any]]] = []
        self._colors: dict[int, QColor] = {}
        self._selected_dll_id: int | None = None
        self._hovered_dll_id: int | None = None
        self._paint_mode = False
        self._paint_color = QColor("#00aaff")
        self._dragging = False
        self._erasing = False
        self.setMinimumSize(760, 270)
        self.setMouseTracking(True)
        self.set_layout(layout)

    def set_layout(self, layout: str) -> None:
        self._layout_name = layout
        self._keys = [k for k in load_keymap(layout) if k.get("physical")]
        self._rebuild_rects()
        self.update()

    def set_paint_mode(self, enabled: bool) -> None:
        self._paint_mode = enabled

    def set_paint_color(self, hex_color: str) -> None:
        self._paint_color = QColor(hex_color)

    def fill_all_keys(self, hex_color: str) -> None:
        col = QColor(hex_color)
        for key in self._keys:
            matrix_id = int(key["matrix_id"])
            if 0 <= matrix_id < 126:
                self._colors[matrix_id] = QColor(col)
        self.update()

    def set_key_colors(self, colors: dict[str, str]) -> None:
        self._colors = {}
        for k, v in colors.items():
            try:
                self._colors[int(k)] = QColor(v)
            except ValueError:
                continue
        self.update()

    def get_key_colors_hex(self) -> dict[str, str]:
        return {str(k): c.name() for k, c in self._colors.items()}

    def _rebuild_rects(self) -> None:
        self._rects = []
        if not self._keys:
            return
        min_x = min(float(k["x"]) for k in self._keys)
        max_x = max(float(k["x"]) + float(k["w"]) for k in self._keys)
        min_y = min(float(k["y"]) for k in self._keys)
        max_y = max(float(k["y"]) + float(k["h"]) for k in self._keys)
        span_x = max(1.0, max_x - min_x)
        span_y = max(1.0, max_y - min_y)

        pad = 14.0
        avail_w = max(100.0, self.width() - pad * 2)
        avail_h = max(80.0, self.height() - pad * 2)
        unit = min(avail_w / span_x, avail_h / span_y)
        off_x = pad + (avail_w - span_x * unit) / 2.0
        off_y = pad + (avail_h - span_y * unit) / 2.0
        gap = max(2.5, unit * 0.085)

        for key in self._keys:
            rx = off_x + (float(key["x"]) - min_x) * unit + gap / 2.0
            ry = off_y + (float(key["y"]) - min_y) * unit + gap / 2.0
            rw = float(key["w"]) * unit - gap
            rh = float(key["h"]) * unit - gap
            self._rects.append((QRectF(rx, ry, rw, rh), key))

    def resizeEvent(self, event: object) -> None:
        del event
        self._rebuild_rects()

    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor("#0d131d"))
        painter.setPen(QPen(QColor("#1f2b3f"), 1.0))
        painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 8.0, 8.0)

        font = QFont("Sans Serif", 8)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)

        for rect, key in self._rects:
            matrix_id = int(key["matrix_id"])
            dll_id = int(key["dll_id"])
            zone = str(key.get("zone", "main"))
            base_bg = QColor("#1a2333") if zone != "display" else QColor("#1b2e47")
            is_painted = matrix_id in self._colors
            fill = self._colors.get(matrix_id, base_bg)
            is_selected = self._selected_dll_id == dll_id
            is_hovered = self._hovered_dll_id == dll_id

            if is_selected:
                border = QColor("#38bdf8")
                pen_w = 2.2
            elif is_hovered:
                border = QColor("#7dd3fc")
                pen_w = 1.6
            elif is_painted:
                border = fill.lighter(135)
                pen_w = 1.2
            else:
                border = QColor("#2c3b54")
                pen_w = 1.0

            grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            grad.setColorAt(0.0, fill.lighter(116 if is_hovered else 110))
            grad.setColorAt(1.0, fill.darker(108))

            painter.setPen(QPen(border, pen_w))
            painter.setBrush(grad)
            painter.drawRoundedRect(rect, 5.5, 5.5)

            lum = 0.299 * fill.red() + 0.587 * fill.green() + 0.114 * fill.blue()
            painter.setPen(QColor("#0f172a") if lum > 155 else QColor("#e5edf8"))
            label = str(key.get("label", ""))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)

    def _hit_test(self, pos: QPointF) -> dict[str, Any] | None:
        for rect, key in self._rects:
            if rect.contains(pos):
                return key
        return None

    def _handle_press_or_drag(self, pos: QPointF) -> None:
        key = self._hit_test(pos)
        if key is None:
            return
        self._selected_dll_id = int(key["dll_id"])
        if self._paint_mode:
            matrix_id = int(key["matrix_id"])
            if 0 <= matrix_id < 126:
                if self._erasing:
                    self._colors.pop(matrix_id, None)
                    self.key_painted.emit(matrix_id, "")
                else:
                    self._colors[matrix_id] = QColor(self._paint_color)
                    self.key_painted.emit(matrix_id, self._paint_color.name())
        self.key_clicked.emit(key)
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._erasing = False
            self._handle_press_or_drag(event.position())
        elif event.button() == Qt.MouseButton.RightButton and self._paint_mode:
            self._dragging = True
            self._erasing = True
            self._handle_press_or_drag(event.position())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        key = self._hit_test(event.position())
        new_hover = int(key["dll_id"]) if key is not None else None
        if new_hover != self._hovered_dll_id:
            self._hovered_dll_id = new_hover
            if key is not None:
                tip = f"{key['full_name']}  (Matrix {key['matrix_id']} · DLL {key['dll_id']})"
                QToolTip.showText(event.globalPosition().toPoint(), tip, self)
            else:
                QToolTip.hideText()
            self.update()
        if self._dragging and self._paint_mode:
            self._handle_press_or_drag(event.position())

    def leaveEvent(self, event: QEvent) -> None:
        del event
        if self._hovered_dll_id is not None:
            self._hovered_dll_id = None
            QToolTip.hideText()
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
            self._dragging = False
            self._erasing = False
