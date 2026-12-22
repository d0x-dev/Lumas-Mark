"""Frameless transparent animated floating bubble UI centered on the display."""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

# Pure Apple monochrome palettes (white, silver, black only): (primary, secondary, accent, core)
STATE_PALETTES: Dict[str, Tuple[Tuple[int, int, int], ...]] = {
    "standby": (
        (142, 142, 147),
        (72, 72, 74),
        (199, 199, 204),
        (242, 242, 247),
    ),
    "listening": (
        (209, 209, 214),
        (99, 99, 102),
        (245, 245, 247),
        (255, 255, 255),
    ),
    "thinking": (
        (174, 174, 178),
        (58, 58, 60),
        (229, 229, 234),
        (255, 255, 255),
    ),
    "speaking": (
        (229, 229, 234),
        (142, 142, 147),
        (255, 255, 255),
        (255, 255, 255),
    ),
    "error": (
        (120, 120, 124),
        (44, 44, 46),
        (174, 174, 178),
        (229, 229, 234),
    ),
}

STATE_LABELS: Dict[str, str] = {
    "standby": "Say \"Hi, Lumas\"",
    "listening": "Listening...",
    "thinking": "Thinking...",
    "speaking": "Speaking...",
    "error": "Hold on...",
}


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _lerp_color(c1: List[float], c2: Tuple[int, int, int], t: float) -> None:
    c1[0] = _lerp(c1[0], c2[0], t)
    c1[1] = _lerp(c1[1], c2[1], t)
    c1[2] = _lerp(c1[2], c2[2], t)


def _qcol(rgb: List[float], alpha: float) -> QColor:
    return QColor(
        max(0, min(255, int(rgb[0]))),
        max(0, min(255, int(rgb[1]))),
        max(0, min(255, int(rgb[2]))),
        max(0, min(255, int(alpha))),
    )


class OrbCanvas(QWidget):
    """60 FPS liquid-plasma glowing orb reacting live to audio amplitude."""

    clicked = pyqtSignal()
    double_clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(280, 250)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._state = "listening"
        self._target_level = 0.0
        self._level = 0.0
        self._phase = 0.0
        self._scale = 0.05
        self._target_scale = 1.0
        self._ripple_phase = 0.0

        p = STATE_PALETTES["listening"]
        self._c1 = [float(x) for x in p[0]]
        self._c2 = [float(x) for x in p[1]]
        self._c3 = [float(x) for x in p[2]]
        self._cc = [float(x) for x in p[3]]

        self._particles = [
            (i * 0.785, 0.92 + (i % 3) * 0.14, 0.65 + (i % 4) * 0.25, 2.0 + (i % 3) * 1.1)
            for i in range(10)
        ]

    def set_state(self, state: str) -> None:
        if state in STATE_PALETTES:
            self._state = state

    def set_level(self, level: float) -> None:
        self._target_level = max(0.0, min(1.0, level))

    def set_target_scale(self, scale: float) -> None:
        self._target_scale = max(0.0, min(1.2, scale))

    def step_animation(self, dt: float) -> None:
        # Smooth audio level (fast attack, gentle decay)
        if self._target_level > self._level:
            self._level = _lerp(self._level, self._target_level, min(1.0, dt * 18.0))
        else:
            self._level = _lerp(self._level, self._target_level, min(1.0, dt * 7.5))

        # Smooth spring scale
        self._scale = _lerp(self._scale, self._target_scale, min(1.0, dt * 9.5))

        # Dynamic rotation speed per state
        speed_map = {
            "standby": 1.1,
            "listening": 2.1 + self._level * 3.0,
            "thinking": 4.4,
            "speaking": 2.8 + self._level * 4.2,
            "error": 2.6,
        }
        self._phase += dt * speed_map.get(self._state, 2.0)
        self._ripple_phase = (self._ripple_phase + dt * (0.65 + self._level * 0.9)) % 1.0

        # Smooth color blending
        pal = STATE_PALETTES.get(self._state, STATE_PALETTES["listening"])
        ct = min(1.0, dt * 5.0)
        _lerp_color(self._c1, pal[0], ct)
        _lerp_color(self._c2, pal[1], ct)
        _lerp_color(self._c3, pal[2], ct)
        _lerp_color(self._cc, pal[3], ct)

        self.update()

    def _build_organic_path(
        self, cx: float, cy: float, base_r: float, amp: float, phase: float, freq1: int = 3, freq2: int = 5
    ) -> QPainterPath:
        steps = 64
        pts: List[QPointF] = []
        for i in range(steps):
            theta = (2.0 * math.pi * i) / steps
            wobble = (
                math.sin(theta * freq1 + phase) * 0.55
                + math.cos(theta * freq2 - phase * 1.35) * 0.30
                + math.sin(theta * 2 + phase * 0.7) * 0.15
            )
            r = base_r + wobble * amp
            pts.append(QPointF(cx + math.cos(theta) * r, cy + math.sin(theta) * r))

        path = QPainterPath()
        mid_last = QPointF((pts[-1].x() + pts[0].x()) / 2.0, (pts[-1].y() + pts[0].y()) / 2.0)
        path.moveTo(mid_last)
        for i in range(steps):
            p1 = pts[i]
            p2 = pts[(i + 1) % steps]
            mid = QPointF((p1.x() + p2.x()) / 2.0, (p1.y() + p2.y()) / 2.0)
            path.quadTo(p1, mid)
        path.closeSubpath()
        return path

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._scale <= 0.02:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        pulse = math.sin(self._phase * 1.4) * 3.0
        level_boost = self._level * 22.0
        base_r = (66.0 + pulse + level_boost) * self._scale

        # 1. Wide soft ambient halo
        halo_r = min(self.width() / 2.0 - 4.0, base_r * 1.82)
        halo = QRadialGradient(cx, cy, halo_r)
        halo.setColorAt(0.0, _qcol(self._c1, 88 + self._level * 65))
        halo.setColorAt(0.42, _qcol(self._c2, 42 + self._level * 40))
        halo.setColorAt(0.76, _qcol(self._c3, 14))
        halo.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(QPointF(cx, cy), halo_r, halo_r)

        # 2. Expanding pulse ripple rings
        for ring_offset in (0.0, 0.5):
            rp = (self._ripple_phase + ring_offset) % 1.0
            ring_r = base_r * (1.02 + rp * (0.72 + self._level * 0.35))
            alpha = (1.0 - rp) ** 1.7 * (55.0 + self._level * 120.0)
            if alpha > 2:
                pen = QPen(_qcol(self._c1 if ring_offset == 0.0 else self._c3, alpha))
                pen.setWidthF(1.8 + (1.0 - rp) * 1.6)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(QPointF(cx, cy), ring_r, ring_r)

        # 3. Outer organic liquid-plasma shell
        wobble_amp = (2.6 + self._level * 8.5) * self._scale
        if self._state == "thinking":
            wobble_amp *= 1.25
        outer_path = self._build_organic_path(cx, cy, base_r * 1.05, wobble_amp, self._phase, 3, 5)
        outer_grad = QLinearGradient(
            cx - base_r, cy - base_r, cx + base_r, cy + base_r
        )
        outer_grad.setColorAt(0.0, _qcol(self._c1, 210))
        outer_grad.setColorAt(0.5, _qcol(self._c2, 185))
        outer_grad.setColorAt(1.0, _qcol(self._c3, 210))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(outer_grad)
        painter.drawPath(outer_path)

        # 4. Counter-rotating second plasma layer for fluid depth
        mid_path = self._build_organic_path(
            cx, cy, base_r * 0.94, wobble_amp * 0.7, -self._phase * 1.15, 5, 3
        )
        mid_grad = QRadialGradient(
            cx + math.cos(self._phase * 0.9) * base_r * 0.25,
            cy + math.sin(self._phase * 0.8) * base_r * 0.25,
            base_r * 1.1,
        )
        mid_grad.setColorAt(0.0, _qcol(self._cc, 220))
        mid_grad.setColorAt(0.45, _qcol(self._c1, 200))
        mid_grad.setColorAt(0.85, _qcol(self._c2, 180))
        mid_grad.setColorAt(1.0, _qcol(self._c3, 120))
        painter.setBrush(mid_grad)
        painter.drawPath(mid_path)

        # 5. Swirl aurora ribbons clipped inside the bubble
        painter.save()
        painter.setClipPath(mid_path)
        for i in range(3):
            angle = self._phase * (0.9 + i * 0.35) + i * 2.094
            rx = cx + math.cos(angle) * base_r * 0.34
            ry = cy + math.sin(angle * 1.2) * base_r * 0.26
            rb_r = base_r * (0.58 + self._level * 0.2)
            col = [self._c1, self._c2, self._c3][i]
            ribbon = QRadialGradient(rx, ry, rb_r)
            ribbon.setColorAt(0.0, _qcol(col, 175))
            ribbon.setColorAt(0.65, _qcol(col, 45))
            ribbon.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.setBrush(ribbon)
            painter.drawEllipse(QPointF(rx, ry), rb_r, rb_r)

        # Bright luminous center core
        core_r = base_r * (0.48 + self._level * 0.24)
        core_grad = QRadialGradient(cx, cy - base_r * 0.08, core_r)
        core_grad.setColorAt(0.0, _qcol(self._cc, 235))
        core_grad.setColorAt(0.55, _qcol(self._c1, 95))
        core_grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setBrush(core_grad)
        painter.drawEllipse(QPointF(cx, cy - base_r * 0.08), core_r, core_r)

        # Specular glass highlight at top-left (soft spherical sheen)
        spec_rect = QRectF(
            cx - base_r * 0.50, cy - base_r * 0.72, base_r * 0.86, base_r * 0.44
        )
        spec_grad = QLinearGradient(
            spec_rect.left(), spec_rect.top(), spec_rect.left(), spec_rect.bottom()
        )
        spec_grad.setColorAt(0.0, QColor(255, 255, 255, 130))
        spec_grad.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setBrush(spec_grad)
        painter.drawEllipse(spec_rect)
        painter.restore()

        # 6. Orbiting harmonic arc for Thinking / Speaking states
        if self._state in ("thinking", "speaking"):
            arc_r = base_r * (1.22 + self._level * 0.14)
            arc_rect = QRectF(cx - arc_r, cy - arc_r, arc_r * 2, arc_r * 2)
            pen = QPen(_qcol(self._cc, 165))
            pen.setWidthF(2.4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            start_deg = int((self._phase * 90) % 360)
            painter.drawArc(arc_rect, start_deg * 16, 75 * 16)
            painter.drawArc(arc_rect, (start_deg + 180) * 16, 55 * 16)

        # 7. Crisp inner glass rim
        rim_pen = QPen(QColor(255, 255, 255, 105))
        rim_pen.setWidthF(1.3)
        painter.setPen(rim_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(mid_path)

        # 8. Delicate orbiting starlight particles
        painter.setPen(Qt.PenStyle.NoPen)
        for base_ang, radius_mult, speed, dot_r in self._particles:
            ang = base_ang + self._phase * speed * 0.55
            dist = base_r * (radius_mult + 0.18 * math.sin(self._phase + base_ang)) + self._level * 12.0
            px = cx + math.cos(ang) * dist
            py = cy + math.sin(ang) * dist * 0.92
            alpha = 110 + 90 * (0.5 + 0.5 * math.sin(self._phase * 2.0 + base_ang))
            painter.setBrush(_qcol(self._cc, alpha))
            r_scaled = dot_r * self._scale * (1.0 + self._level * 0.4)
            painter.drawEllipse(QPointF(px, py), r_scaled, r_scaled)

        # 9. Tiny live voice wave bars inside center when speaking or listening loudly
        if self._state in ("listening", "speaking") and self._level > 0.06 and self._scale > 0.5:
            bar_count = 5
            bar_gap = 7.5 * self._scale
            start_x = cx - ((bar_count - 1) * bar_gap) / 2.0
            painter.setBrush(QColor(255, 255, 255, 215))
            for i in range(bar_count):
                weight = 1.0 - abs(i - 2) * 0.22
                h = (
                    8.0
                    + (30.0 * self._level * weight)
                    * (0.65 + 0.35 * abs(math.sin(self._phase * 3.1 + i * 1.1)))
                ) * self._scale
                w = 3.6 * self._scale
                bx = start_x + i * bar_gap - w / 2.0
                by = cy - h / 2.0
                painter.drawRoundedRect(QRectF(bx, by, w, h), w / 2.0, w / 2.0)

        painter.end()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self.double_clicked.emit()
        super().mouseDoubleClickEvent(event)


class GlassCaptionCard(QWidget):
    """Clean solid dark rounded panel below the floating orb (themeable via Settings)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._bg_color = QColor("#000000")
        self._border_color = QColor("#2c2c2c")

    def set_colors(self, bg_hex: str, border_hex: str) -> None:
        self._bg_color = QColor(bg_hex)
        self._border_color = QColor(border_hex)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)

        p.setBrush(self._bg_color)

        border = QPen(self._border_color)
        border.setWidthF(1.2)
        p.setPen(border)
        p.drawRoundedRect(rect, 20, 20)
        p.end()


class LumasBubbleWindow(QWidget):
    """Always-on-top middle-screen floating Lumas assistant window."""

    text_submitted = pyqtSignal(str)
    wake_requested = pyqtSignal()
    sleep_requested = pyqtSignal()
    mute_toggled = pyqtSignal()
    user_activity = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Lumas AI Assistant")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(440)

        self._drag_offset: QPoint | None = None
        self._user_moved = False
        self._is_active_visible = True
        self._state = "listening"
        self._muted = False
        self._max_reply_height = 260
        self._btn_bg = "#141414"
        self._btn_border = "#2e2e2e"
        self._btn_hover = "#242424"

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 6, 16, 16)
        root.setSpacing(6)
        root.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        # Animated Orb
        self.orb = OrbCanvas(self)
        self.orb.double_clicked.connect(self.center_on_screen)
        root.addWidget(self.orb, alignment=Qt.AlignmentFlag.AlignHCenter)

        # Glass Caption & Controls Card
        self.card = GlassCaptionCard(self)
        self.card_layout = QVBoxLayout(self.card)
        card_layout = self.card_layout
        card_layout.setContentsMargins(18, 12, 18, 14)
        card_layout.setSpacing(8)
        card_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        # Header row: Lumas dot + status + active model pill
        header = QHBoxLayout()
        header.setSpacing(8)

        self.name_label = QLabel("LUMAS")
        self.name_label.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.name_label.setStyleSheet("color: #f5f5f7; letter-spacing: 2px;")
        header.addWidget(self.name_label)

        self.status_label = QLabel("Listening...")
        self.status_label.setFont(QFont("Segoe UI", 9))
        self.status_label.setStyleSheet("color: #aeaeb2;")
        header.addWidget(self.status_label)

        header.addStretch(1)

        self.model_badge = QLabel("")
        self.model_badge.setFont(QFont("Segoe UI", 8))
        self.model_badge.setStyleSheet(
            "color: #d1d1d6;"
            "background: #1c1c1e;"
            "border: 1px solid #3a3a3c;"
            "border-radius: 10px; padding: 3px 10px;"
        )
        self.model_badge.hide()
        header.addWidget(self.model_badge)
        card_layout.addLayout(header)

        # User spoken transcript
        self.user_label = QLabel("")
        self.user_label.setWordWrap(True)
        self.user_label.setFont(QFont("Segoe UI", 10))
        self.user_label.setStyleSheet("color: #98989d; font-style: italic;")
        self.user_label.hide()
        card_layout.addWidget(self.user_label)

        # Lumas reply text inside a clean scrollable container so long replies never clip off-screen
        self.reply_scroll = QScrollArea()
        self.reply_scroll.setWidgetResizable(True)
        self.reply_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.reply_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.reply_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.reply_scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollArea > QWidget > QWidget { background: transparent; }"
            "QScrollBar:vertical { background: transparent; width: 6px; margin: 0px; }"
            "QScrollBar::handle:vertical { background: #333333; border-radius: 3px; min-height: 24px; }"
            "QScrollBar::handle:vertical:hover { background: #525252; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }"
        )

        self.reply_label = QLabel("Hi! Say \"Hi, Lumas\" anytime to wake me up.")
        self.reply_label.setWordWrap(True)
        self.reply_label.setFont(QFont("Segoe UI", 11))
        self.reply_label.setStyleSheet("color: #f5f5f5; background: transparent; padding-right: 4px;")
        self.reply_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.reply_scroll.setWidget(self.reply_label)
        card_layout.addWidget(self.reply_scroll)

        # Quick input row + buttons
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(6)

        self.text_input = QLineEdit()
        self.text_input.setPlaceholderText("Or type a message to Lumas...")
        self.text_input.setFont(QFont("Segoe UI", 9))
        self.text_input.setStyleSheet(
            "QLineEdit {"
            "  background: #111111;"
            "  color: #f5f5f5;"
            "  border: 1px solid #2e2e2e;"
            "  border-radius: 12px;"
            "  padding: 6px 12px;"
            "}"
            "QLineEdit:focus {"
            "  border: 1px solid #525252;"
            "  background: #161616;"
            "}"
        )
        self.text_input.returnPressed.connect(self._emit_text)
        self.text_input.textEdited.connect(lambda _: self.user_activity.emit())
        ctrl_row.addWidget(self.text_input, 1)

        btn_style = (
            "QPushButton {"
            "  background: #141414;"
            "  color: #e5e5e5;"
            "  border: 1px solid #2e2e2e;"
            "  border-radius: 12px;"
            "  padding: 5px 10px;"
            "  font-family: 'Segoe UI'; font-size: 9pt;"
            "}"
            "QPushButton:hover {"
            "  background: #242424;"
            "  border: 1px solid #4a4a4a;"
            "}"
        )

        self.mute_btn = QPushButton("Mic")
        self.mute_btn.setToolTip("Mute / Unmute microphone")
        self.mute_btn.setStyleSheet(btn_style)
        self.mute_btn.clicked.connect(self.mute_toggled.emit)
        ctrl_row.addWidget(self.mute_btn)

        self.sleep_btn = QPushButton("Hide")
        self.sleep_btn.setToolTip("Return to standby (Esc)")
        self.sleep_btn.setStyleSheet(btn_style)
        self.sleep_btn.clicked.connect(self.sleep_requested.emit)
        ctrl_row.addWidget(self.sleep_btn)

        card_layout.addLayout(ctrl_row)
        self._header_layout = header
        self._ctrl_layout = ctrl_row
        root.addWidget(self.card)

        self._refit_keeping_center(force=True)
        self.center_on_screen()

        # 60 FPS animation timer
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._on_tick)
        self._anim_timer.start()

    def _on_tick(self) -> None:
        self.orb.step_animation(0.016)

    def _emit_text(self) -> None:
        txt = self.text_input.text().strip()
        if txt:
            self.text_input.clear()
            self.text_submitted.emit(txt)

    def center_on_screen(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        x = geo.center().x() - self.width() // 2
        y = geo.center().y() - self.height() // 2 - 20
        self.move(x, y)
        self._user_moved = False

    def set_state(self, state: str, status_text: str | None = None) -> None:
        self._state = state
        self.orb.set_state(state)
        self.status_label.setText(status_text or STATE_LABELS.get(state, ""))

    def set_level(self, level: float) -> None:
        self.orb.set_level(level)

    def set_user_text(self, text: str) -> None:
        if text.strip():
            self.user_label.setText(f"You: \"{text.strip()}\"")
            self.user_label.show()
        else:
            self.user_label.setText("")
            self.user_label.hide()
        self._refit_keeping_center()

    def set_reply_text(self, text: str) -> None:
        self.reply_label.setText(text.strip())
        self.reply_scroll.verticalScrollBar().setValue(0)
        self._refit_keeping_center()

    def apply_appearance(self, theme_dict: Dict[str, str], max_height: int = 260, always_on_top: bool = True, assistant_name: str = "LUMAS") -> None:
        """Apply bubble card colors, max height, header title & always-on-top dynamically."""
        self.card.set_colors(theme_dict.get("bg", "#000000"), theme_dict.get("border", "#2c2c2c"))
        self._btn_bg = theme_dict.get("btn_bg", "#141414")
        self._btn_border = theme_dict.get("border", "#2e2e2e")
        self._btn_hover = theme_dict.get("btn_hover", "#242424")
        in_bg = theme_dict.get("input_bg", "#111111")
        self.text_input.setStyleSheet(
            f"QLineEdit {{ background: {in_bg}; color: #f5f5f5; border: 1px solid {self._btn_border}; "
            f"border-radius: 12px; padding: 6px 12px; }}"
            f"QLineEdit:focus {{ border: 1px solid #525252; background: {self._btn_hover}; }}"
        )
        btn_style = (
            f"QPushButton {{ background: {self._btn_bg}; color: #e5e5e5; border: 1px solid {self._btn_border}; "
            f"border-radius: 12px; padding: 5px 10px; font-family: 'Segoe UI'; font-size: 9pt; }}"
            f"QPushButton:hover {{ background: {self._btn_hover}; border: 1px solid #4a4a4a; }}"
        )
        self.sleep_btn.setStyleSheet(btn_style)
        if not self._muted:
            self.mute_btn.setStyleSheet(btn_style)
        self._max_reply_height = max(140, min(460, int(max_height)))
        self.name_label.setText((assistant_name or "LUMAS").upper())

        want_flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if always_on_top:
            want_flags |= Qt.WindowType.WindowStaysOnTopHint
        if self.windowFlags() != want_flags:
            was_vis = self.isVisible()
            self.setWindowFlags(want_flags)
            if was_vis:
                self.show()
                self.raise_()
        self._refit_keeping_center(force=False)

    def set_model_badge(self, label: str) -> None:
        self.model_badge.setText(label)

    def set_muted(self, muted: bool) -> None:
        self._muted = muted
        if muted:
            self.mute_btn.setText("Muted")
            self.mute_btn.setStyleSheet(
                "QPushButton {"
                "  background: #f5f5f7;"
                "  color: #000000;"
                "  border: 1px solid #ffffff;"
                "  border-radius: 12px; padding: 5px 10px;"
                "  font-family: 'Segoe UI'; font-size: 9pt; font-weight: 600;"
                "}"
                "QPushButton:hover {"
                "  background: #d1d1d6;"
                "}"
            )
        else:
            self.mute_btn.setText("Mic")
            self.mute_btn.setStyleSheet(
                "QPushButton {"
                "  background: #141414;"
                "  color: #e5e5e5;"
                "  border: 1px solid #2e2e2e;"
                "  border-radius: 12px; padding: 5px 10px;"
                "  font-family: 'Segoe UI'; font-size: 9pt;"
                "}"
                "QPushButton:hover {"
                "  background: #242424;"
                "  border: 1px solid #4a4a4a;"
                "}"
            )

    def _measure_wrapped_height(self, label: QLabel, width: int) -> int:
        txt = label.text().strip()
        if not txt:
            return 0
        flags = int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        rect = label.fontMetrics().boundingRect(QRect(0, 0, max(120, width), 10000), flags, txt)
        return rect.height()

    def _refit_keeping_center(self, force: bool = False) -> None:
        if not force and not self.card.isVisible():
            return
        old_cx = self.x() + self.width() // 2
        old_cy = self.y() + self.orb.height() // 2

        card_w = self.width() - 32  # root left+right margins (16+16)
        inner_w = max(200, card_w - 36)  # card left+right margins (18+18)
        reply_text_w = max(180, inner_w - 14)  # room for scrollbar + right padding

        header_h = max(
            self.name_label.sizeHint().height(),
            self.status_label.sizeHint().height(),
        )
        ctrl_h = max(
            self.text_input.sizeHint().height(),
            self.mute_btn.sizeHint().height(),
            self.sleep_btn.sizeHint().height(),
        )

        user_visible = bool(self.user_label.text().strip()) and (force or not self.user_label.isHidden())
        user_h = (self._measure_wrapped_height(self.user_label, inner_w) + 4) if user_visible else 0
        if user_visible:
            self.user_label.setFixedHeight(user_h)

        reply_raw_h = self._measure_wrapped_height(self.reply_label, reply_text_w)
        reply_h = max(26, min(self._max_reply_height, reply_raw_h + 6))
        self.reply_scroll.setFixedHeight(reply_h)

        spacing = 8
        card_h = 12 + header_h + spacing
        if user_visible:
            card_h += user_h + spacing
        card_h += reply_h + spacing + ctrl_h + 14

        self.card.setFixedHeight(card_h)
        total_h = 6 + self.orb.height() + 6 + card_h + 16
        self.setFixedHeight(total_h)
        self.card_layout.activate()
        if self.layout():
            self.layout().activate()
        self.card.update()

        if not self._user_moved:
            self.center_on_screen()
        else:
            self.move(old_cx - self.width() // 2, old_cy - self.orb.height() // 2)

    def show_active_bubble(self) -> None:
        """Bloom the animated bubble right in the middle of the display."""
        self._is_active_visible = True
        self.card.show()
        self.orb.set_target_scale(1.0)
        self._refit_keeping_center(force=True)
        if not self._user_moved:
            self.center_on_screen()
        self.show()
        self.raise_()
        self.activateWindow()

    def show_standby_mode(self, show_mini_dot: bool = True) -> None:
        """Shrink smoothly back to standby (either hidden or subtle floating orb)."""
        self._is_active_visible = False
        self.orb.set_state("standby")
        self.orb.set_level(0.0)
        if show_mini_dot:
            self.card.hide()
            self.orb.set_target_scale(0.0)
            # Hide shortly after shrink animation completes
            QTimer.singleShot(280, self._finish_hide_if_standby)
        else:
            self.orb.set_target_scale(0.0)
            QTimer.singleShot(260, self._finish_hide_if_standby)

    def _finish_hide_if_standby(self) -> None:
        if not self._is_active_visible:
            self.hide()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            self._user_moved = True
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.sleep_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)
