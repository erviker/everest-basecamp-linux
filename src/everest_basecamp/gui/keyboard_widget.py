"""Interactive visual keyboard canvas styled after anodized aluminum + matte PBT keycaps."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QToolTip, QWidget

from ..data import load_keymap

_SHORT_LABELS: dict[str, str] = {
    "Play/Pause": "Play",
    "Scroll Lk": "ScrLk",
    "Prt Sc": "PrtSc",
    "Num Lk": "Num",
    "Num Enter": "Ent",
    "Num +": "+",
    "Num -": "-",
    "Num *": "*",
    "Num /": "/",
    "Num .": ".",
    "Insert": "Ins",
    "Caps Lk": "Caps",
}


def _compact_label(raw: str) -> str:
    if raw in _SHORT_LABELS:
        return _SHORT_LABELS[raw]
    if raw.startswith("Num ") and len(raw) == 5:
        return raw[4]
    return raw


class KeyboardWidget(QWidget):
    """Draws the Everest Max with tactile dark keycaps, LED rim underglow, hover, and painting."""

    key_clicked = Signal(dict)
    key_painted = Signal(int, str)  # (matrix_id, "#rrggbb" or "")

    def __init__(self, layout: str = "iso_no", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout_name = layout
        self._keys: list[dict[str, Any]] = []
        self._rects: list[tuple[QRectF, dict[str, Any]]] = []
        self._colors: dict[int, QColor] = {}
        self._selected_dll_id: int | None = None
        self._hovered_dll_id: int | None = None
        self._paint_mode = False
        self._paint_color = QColor("#d97724")
        self._dragging = False
        self._erasing = False
        self.setMinimumSize(760, 260)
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

        pad = 16.0
        avail_w = max(100.0, self.width() - pad * 2)
        avail_h = max(80.0, self.height() - pad * 2)
        unit = min(avail_w / span_x, avail_h / span_y)
        off_x = pad + (avail_w - span_x * unit) / 2.0
        off_y = pad + (avail_h - span_y * unit) / 2.0
        gap = max(2.5, unit * 0.09)

        for key in self._keys:
            ky = float(key["y"])
            # Slightly tuck the detached Media Dock bar closer to the F-row so it reads cleanly
            if ky < -0.5:
                ky += 0.18
            rx = off_x + (float(key["x"]) - min_x) * unit + gap / 2.0
            ry = off_y + (ky - min_y) * unit + gap / 2.0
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

        # Anodized gunmetal chassis frame
        outer = self.rect().adjusted(0, 0, -1, -1)
        painter.setBrush(QColor("#19191d"))
        painter.setPen(QPen(QColor("#2c2c33"), 1.0))
        painter.drawRoundedRect(outer, 7.0, 7.0)

        # Recessed dark key switch well
        well = outer.adjusted(8, 8, -8, -8)
        painter.setBrush(QColor("#0e0e10"))
        painter.setPen(QPen(QColor("#222227"), 1.0))
        painter.drawRoundedRect(well, 4.0, 4.0)

        font = QFont("DejaVu Sans", 7)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)

        for rect, key in self._rects:
            matrix_id = int(key["matrix_id"])
            dll_id = int(key["dll_id"])
            zone = str(key.get("zone", "main"))
            led = self._colors.get(matrix_id)
            is_selected = self._selected_dll_id == dll_id
            is_hovered = self._hovered_dll_id == dll_id

            # Keycap skirt / LED underglow base
            skirt_rect = rect.adjusted(0.0, 1.0, 0.0, 0.0)
            if led is not None:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(led.darker(150))
                painter.drawRoundedRect(skirt_rect, 3.5, 3.5)
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#141417"))
                painter.drawRoundedRect(skirt_rect, 3.5, 3.5)

            # Matte PBT keycap top surface
            face = rect.adjusted(0.5, 0.0, -0.5, -2.0)
            base_face = QColor("#232328") if zone != "display" else QColor("#21262e")
            if is_hovered:
                base_face = base_face.lighter(118)
            if led is not None:
                # Subtle backlight tint across matte keycap rather than flat neon block
                tint_r = int(base_face.red() * 0.68 + led.red() * 0.32)
                tint_g = int(base_face.green() * 0.68 + led.green() * 0.32)
                tint_b = int(base_face.blue() * 0.68 + led.blue() * 0.32)
                face_fill = QColor(tint_r, tint_g, tint_b)
            else:
                face_fill = base_face

            if is_selected:
                border = QColor("#d97724")
                pen_w = 1.6
            elif is_hovered:
                border = QColor("#64646d")
                pen_w = 1.2
            elif led is not None:
                border = led.lighter(110)
                pen_w = 1.2
            else:
                border = QColor("#323239")
                pen_w = 0.9

            painter.setPen(QPen(border, pen_w))
            painter.setBrush(face_fill)
            painter.drawRoundedRect(face, 3.0, 3.0)

            # Top legend with auto-fit font size so no keycap text ever clips
            if led is not None:
                lum = 0.299 * led.red() + 0.587 * led.green() + 0.114 * led.blue()
                legend_col = led.lighter(165) if lum > 60 else QColor("#ececef")
            else:
                legend_col = QColor("#c8c8cf")
            painter.setPen(legend_col)
            label = _compact_label(str(key.get("label", "")))
            fit_font = QFont(font)
            avail_text_w = max(8.0, face.width() - 5.0)
            pt = 7.2 if len(label) <= 3 else 6.6
            fit_font.setPointSizeF(pt)
            while pt > 5.0 and QFontMetricsF(fit_font).horizontalAdvance(label) > avail_text_w:
                pt -= 0.4
                fit_font.setPointSizeF(pt)
            painter.setFont(fit_font)
            painter.drawText(face, Qt.AlignmentFlag.AlignCenter, label)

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
                tip = f"{key['full_name']}  [M:{key['matrix_id']} D:{key['dll_id']}]"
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
