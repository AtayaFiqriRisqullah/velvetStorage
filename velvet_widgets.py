# -*- coding: utf-8 -*-
"""Persona Velvet Room custom animated & QPainter widgets (inspired by Morgana Companion).

Includes:
  * `VelvetButterflyEmblem`  — spring-fluttering Persona Velvet Room Blue Butterfly crest
  * `VelvetHeaderBanner`     — slanted Royal Cobalt Persona header + white/gold trailing slashes
  * `VelvetDivider`          — gilded gold filigree hairline with centered arcana diamond
  * `VelvetFluidButton`      — spring hover/press button with diagonal Persona light-slash flash
  * `VelvetNavButton`        — animated sidebar sanctuary view row with count pill & gold bar
  * `VelvetCheckBox` / `VelvetComboBox` / `VelvetSpinBox` / `VelvetDateTimeEdit`
  * `VelvetKpiCard`          — interactive clickable KPI card with hover lift & flash sweep
  * `VelvetToastOverlay`     — floating slanted Persona Velvet Room toast notification
  * `VelvetSparkleOverlay`   — 0%-CPU-when-idle blue butterfly & Velvet sparkle burst overlay
  * `VelvetFileCardDelegate` — custom QPainter file/note card delegate (Morgana NoteCard style)
  * `VelvetWelcomeCanvas`    — Persona Velvet Room Arcana Clock (`I`..`XII`) sanctuary backdrop
  * `VelvetFluidDialog`      — frameless Persona Velvet Room dialog with slanted banner & spring reveal
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QStyleOptionSpinBox,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from motion import FrameTicker, Spring, clamp
from theme import (
    C_ABYSS,
    C_BLACK,
    C_BORDER,
    C_BORDER_HI,
    C_CARD,
    C_COBALT,
    C_COBALT_DEEP,
    C_COBALT_HI,
    C_CRIMSON,
    C_CRIMSON_BG,
    C_CRIMSON_HI,
    C_CYAN,
    C_GOLD,
    C_GOLD_BG,
    C_GOLD_HI,
    C_MINT,
    C_MINT_BG,
    C_MUTED,
    C_PANEL,
    C_RAIL,
    C_SELECTED,
    C_SUB,
    C_SURFACE,
    C_TEXT,
    C_WHITE,
    lerp_color,
    load_fonts,
    pen,
    sp,
    star_polygon,
    velvet_anton_font,
    velvet_body_font,
    velvet_display_font,
)

# Custom item data roles for VelvetFileCardDelegate
ROLE_REL_PATH = Qt.ItemDataRole.UserRole.value
ROLE_ITEM_DICT = ROLE_REL_PATH + 1


# ---------------------------------------------------------------------------
# Crisp vector icon painter (zero external SVG dependencies)
# ---------------------------------------------------------------------------
def draw_velvet_icon(p: QPainter, kind: str, rect: QRectF, color: QColor) -> None:
    cx, cy = rect.center().x(), rect.center().y()
    r = min(rect.width(), rect.height()) * 0.37
    p.save()
    p.setPen(QPen(color, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    if kind == "plus":
        p.drawLine(QPointF(cx - r, cy), QPointF(cx + r, cy))
        p.drawLine(QPointF(cx, cy - r), QPointF(cx, cy + r))
    elif kind == "close":
        k = r * 0.82
        p.drawLine(QPointF(cx - k, cy - k), QPointF(cx + k, cy + k))
        p.drawLine(QPointF(cx + k, cy - k), QPointF(cx - k, cy + k))
    elif kind == "folder":
        p.drawRoundedRect(QRectF(cx - r, cy - r * 0.55, r * 2.0, r * 1.45), 1.8, 1.8)
        p.drawLine(QPointF(cx - r, cy - r * 0.55), QPointF(cx - r * 0.25, cy - r * 0.55))
        p.drawLine(QPointF(cx - r * 0.9, cy - r * 0.88), QPointF(cx - r * 0.15, cy - r * 0.88))
    elif kind == "cloud":
        p.drawArc(QRectF(cx - r * 0.95, cy - r * 0.2, r * 0.9, r * 0.9), 40 * 16, 210 * 16)
        p.drawArc(QRectF(cx - r * 0.45, cy - r * 0.8, r * 1.05, r * 1.05), 10 * 16, 170 * 16)
        p.drawArc(QRectF(cx + r * 0.15, cy - r * 0.25, r * 0.85, r * 0.95), -85 * 16, 210 * 16)
        p.drawLine(QPointF(cx - r * 0.55, cy + r * 0.68), QPointF(cx + r * 0.62, cy + r * 0.68))
    elif kind == "sparkle":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawPolygon(star_polygon(cx, cy, r * 1.05, r * 0.34, 4))
    elif kind == "capture":
        p.drawPolyline(QPolygonF([
            QPointF(cx + r * 0.18, cy - r * 0.95),
            QPointF(cx - r * 0.50, cy + r * 0.08),
            QPointF(cx + r * 0.08, cy + r * 0.08),
            QPointF(cx - r * 0.22, cy + r * 0.95),
        ]))
    elif kind == "morgana":
        # Stylized Morgana cat-ear silhouette / diamond crest
        p.drawPolygon(QPolygonF([
            QPointF(cx - r * 0.78, cy - r * 0.88),
            QPointF(cx - r * 0.28, cy - r * 0.35),
            QPointF(cx + r * 0.28, cy - r * 0.35),
            QPointF(cx + r * 0.78, cy - r * 0.88),
            QPointF(cx + r * 0.85, cy + r * 0.35),
            QPointF(cx, cy + r * 0.92),
            QPointF(cx - r * 0.85, cy + r * 0.35),
        ]))
    elif kind == "gear":
        p.drawEllipse(QPointF(cx, cy), r * 0.38, r * 0.38)
        p.drawEllipse(QPointF(cx, cy), r * 0.86, r * 0.86)
    elif kind == "refresh":
        arc = QRectF(cx - r * 0.85, cy - r * 0.85, r * 1.7, r * 1.7)
        p.drawArc(arc, 35 * 16, 275 * 16)
        p.drawPolyline(QPolygonF([
            QPointF(cx + r * 0.42, cy - r * 0.82),
            QPointF(cx + r * 0.82, cy - r * 0.48),
            QPointF(cx + r * 0.34, cy - r * 0.32),
        ]))
    elif kind == "pin":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawPolygon(star_polygon(cx, cy, r * 1.0, r * 0.42, 5))
    elif kind == "open":
        p.drawRoundedRect(QRectF(cx - r * 0.85, cy - r * 0.45, r * 1.25, r * 1.25), 1.5, 1.5)
        p.drawLine(QPointF(cx - r * 0.1, cy + r * 0.1), QPointF(cx + r * 0.85, cy - r * 0.85))
        p.drawPolyline(QPolygonF([
            QPointF(cx + r * 0.25, cy - r * 0.85),
            QPointF(cx + r * 0.85, cy - r * 0.85),
            QPointF(cx + r * 0.85, cy - r * 0.25),
        ]))
    elif kind == "import":
        p.drawLine(QPointF(cx, cy - r * 0.85), QPointF(cx, cy + r * 0.45))
        p.drawPolyline(QPolygonF([
            QPointF(cx - r * 0.48, cy + r * 0.02),
            QPointF(cx, cy + r * 0.52),
            QPointF(cx + r * 0.48, cy + r * 0.02),
        ]))
        p.drawLine(QPointF(cx - r * 0.82, cy + r * 0.85), QPointF(cx + r * 0.82, cy + r * 0.85))
    elif kind == "check":
        p.drawLine(QPointF(cx - r * 0.65, cy + r * 0.05), QPointF(cx - r * 0.14, cy + r * 0.56))
        p.drawLine(QPointF(cx - r * 0.14, cy + r * 0.56), QPointF(cx + r * 0.72, cy - r * 0.50))
    elif kind == "quiz":
        p.drawRoundedRect(QRectF(cx - r * 0.8, cy - r * 0.85, r * 1.6, r * 1.7), 2.0, 2.0)
        p.drawLine(QPointF(cx - r * 0.4, cy - r * 0.3), QPointF(cx + r * 0.4, cy - r * 0.3))
        p.drawLine(QPointF(cx - r * 0.4, cy + r * 0.15), QPointF(cx + r * 0.25, cy + r * 0.15))
    elif kind == "reset":
        p.drawLine(QPointF(cx - r * 0.75, cy - r * 0.75), QPointF(cx + r * 0.75, cy + r * 0.75))
        p.drawLine(QPointF(cx + r * 0.75, cy - r * 0.75), QPointF(cx - r * 0.75, cy + r * 0.75))
    elif kind == "up":
        p.drawLine(QPointF(cx, cy + r * 0.75), QPointF(cx, cy - r * 0.70))
        p.drawPolyline(QPolygonF([
            QPointF(cx - r * 0.55, cy - r * 0.18),
            QPointF(cx, cy - r * 0.75),
            QPointF(cx + r * 0.55, cy - r * 0.18),
        ]))
    p.restore()


def _draw_velvet_butterfly(p: QPainter, cx: float, cy: float, size: float, wing_flap: float = 1.0, glow: float = 0.0) -> None:
    """Draw the iconic luminous Persona Velvet Room Blue Butterfly."""
    s = size
    u = s * 0.01
    wf = clamp(wing_flap, 0.35, 1.15)

    p.save()
    if glow > 0.02:
        g = QRadialGradient(cx, cy, s * (0.48 + 0.18 * glow))
        g.setColorAt(0.0, QColor(92, 225, 255, int(130 * glow)))
        g.setColorAt(0.6, QColor(30, 102, 255, int(65 * glow)))
        g.setColorAt(1.0, QColor(30, 102, 255, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(QPointF(cx, cy), s * 0.55, s * 0.55)

    upper_l = QPolygonF([
        QPointF(cx - 2 * u, cy - 3 * u),
        QPointF(cx - 32 * u * wf, cy - 28 * u),
        QPointF(cx - 38 * u * wf, cy - 2 * u),
        QPointF(cx - 21 * u * wf, cy + 6 * u),
        QPointF(cx - 3 * u, cy + 1 * u),
    ])
    upper_r = QPolygonF([QPointF(2 * cx - pt.x(), pt.y()) for pt in upper_l])
    lower_l = QPolygonF([
        QPointF(cx - 2 * u, cy + 3 * u),
        QPointF(cx - 24 * u * wf, cy + 9 * u),
        QPointF(cx - 26 * u * wf, cy + 28 * u),
        QPointF(cx - 8 * u * wf, cy + 29 * u),
        QPointF(cx - 2 * u, cy + 9 * u),
    ])
    lower_r = QPolygonF([QPointF(2 * cx - pt.x(), pt.y()) for pt in lower_l])

    p.setPen(QPen(C_CYAN, max(0.9, s * 0.028)))
    wing_grad = QLinearGradient(cx, cy - s * 0.3, cx, cy + s * 0.3)
    wing_grad.setColorAt(0.0, QColor("#67D8FF"))
    wing_grad.setColorAt(0.55, QColor("#297BFF"))
    wing_grad.setColorAt(1.0, QColor("#154AE0"))
    p.setBrush(wing_grad)
    p.drawPolygon(upper_l)
    p.drawPolygon(upper_r)
    p.setBrush(QColor("#1A59EE"))
    p.drawPolygon(lower_l)
    p.drawPolygon(lower_r)

    # Gold inner wing filigree highlights
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 226, 138, 215))
    p.drawPolygon(QPolygonF([
        QPointF(cx - 10 * u * wf, cy - 8 * u),
        QPointF(cx - 24 * u * wf, cy - 17 * u),
        QPointF(cx - 22 * u * wf, cy - 4 * u),
    ]))
    p.drawPolygon(QPolygonF([
        QPointF(cx + 10 * u * wf, cy - 8 * u),
        QPointF(cx + 24 * u * wf, cy - 17 * u),
        QPointF(cx + 22 * u * wf, cy - 4 * u),
    ]))

    # Gilded butterfly body
    p.setBrush(C_GOLD_HI)
    p.drawRoundedRect(QRectF(cx - 2.2 * u, cy - 11 * u, 4.4 * u, 26 * u), 2.0 * u, 2.0 * u)
    p.restore()


# ---------------------------------------------------------------------------
# 1. Animated Velvet Butterfly Emblem (flutter on hover/click, 0% idle CPU)
# ---------------------------------------------------------------------------
class VelvetButterflyEmblem(QWidget):
    """Persona Velvet Room butterfly crest with spring wing-flutter animation on hover/click."""

    clicked = pyqtSignal()

    def __init__(self, size: int = 38, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._size = max(22, int(size))
        self.setFixedSize(self._size, self._size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._flutter = 0.0
        self._phase = 0.0
        self._glow = Spring(0.25, 240.0)
        self._ticker = FrameTicker(self._frame, self)

    def set_emblem_size(self, size: int) -> None:
        self._size = max(22, int(size))
        self.setFixedSize(self._size, self._size)
        self.update()

    def trigger_flutter(self) -> None:
        self._flutter = 1.0
        self._glow.target = 1.0
        self._ticker.start()

    def enterEvent(self, e) -> None:
        self.trigger_flutter()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._glow.target = 0.25
        self._ticker.start()
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.trigger_flutter()
            self.clicked.emit()
        super().mousePressEvent(e)

    def _frame(self, dt: float) -> bool:
        moving = self._glow.step(dt)
        if self._flutter > 0.01:
            self._phase += dt * 16.0
            self._flutter = max(0.0, self._flutter - dt * 1.4)
            moving = True
        else:
            self._flutter = 0.0
        self.update()
        return moving

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        cx, cy = w * 0.5, h * 0.5
        s = min(w, h)
        g = clamp(self._glow.value)

        # Arcana diamond frame with crisp white/gold Velvet border
        r = s * 0.44
        diamond = QPolygonF([
            QPointF(cx, cy - r),
            QPointF(cx + r, cy),
            QPointF(cx, cy + r),
            QPointF(cx - r, cy),
        ])
        p.setPen(QPen(lerp_color(C_GOLD, C_WHITE, g * 0.55), max(1.4, s * 0.045)))
        p.setBrush(QColor(8, 22, 68, 230))
        p.drawPolygon(diamond)

        wing_flap = 1.0 - 0.30 * self._flutter * abs(math.sin(self._phase))
        _draw_velvet_butterfly(p, cx, cy, s * 0.92, wing_flap=wing_flap, glow=0.35 + 0.65 * g)
        p.end()


# ---------------------------------------------------------------------------
# 2. Slanted Persona Velvet Room Header Banner (Morgana P5FluidPanel inspired)
# ---------------------------------------------------------------------------
class VelvetHeaderBanner(QWidget):
    """Top Velvet Room header with slanted Royal Cobalt banner, trailing white/gold slashes & subtle lattice."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._reveal = Spring(1.0, 260.0)
        self._pulse = 0.0
        self._banner_w = 248.0
        self._ticker = FrameTicker(self._frame, self)

    def set_banner_width(self, px: float) -> None:
        self._banner_w = max(195.0, float(px))
        self.update()

    def animate_reveal(self) -> None:
        self._reveal.snap(0.25)
        self._reveal.target = 1.0
        self._pulse = 1.0
        self._ticker.start()

    def pulse_shimmer(self) -> None:
        self._pulse = 1.0
        self._ticker.start()

    def _frame(self, dt: float) -> bool:
        moving = self._reveal.step(dt)
        if self._pulse > 0.01:
            self._pulse = max(0.0, self._pulse - dt * 2.2)
            moving = True
        else:
            self._pulse = 0.0
        self.update()
        return moving

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        rev = clamp(self._reveal.value)

        # Deep Velvet Room midnight-to-royal backdrop
        bg = QLinearGradient(0, 0, w, h)
        bg.setColorAt(0.0, QColor("#050D2B"))
        bg.setColorAt(0.45, QColor("#09194D"))
        bg.setColorAt(1.0, QColor("#050D29"))
        p.fillRect(self.rect(), bg)

        # Slanted Royal Electric Cobalt Persona Banner behind brand logo (left side)
        slant = max(18.0, h * 0.36)
        cut = min(w * 0.34, self._banner_w + slant) * rev
        if cut > 30:
            slash_grad = QLinearGradient(0, 0, cut, h)
            slash_grad.setColorAt(0.0, QColor("#2572FF"))
            slash_grad.setColorAt(0.75, QColor("#154CE0"))
            slash_grad.setColorAt(1.0, QColor("#0E38B8"))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(slash_grad)
            p.drawPolygon(QPolygonF([
                QPointF(0, 0),
                QPointF(cut, 0),
                QPointF(cut - slant, h),
                QPointF(0, h),
            ]))
            # Crisp parallel WHITE trailing slash (Persona Royal signature!)
            gap = 4.0
            wb = 5.5
            p.setBrush(C_WHITE)
            p.drawPolygon(QPolygonF([
                QPointF(cut + gap, 0),
                QPointF(cut + gap + wb, 0),
                QPointF(cut + gap + wb - slant, h),
                QPointF(cut + gap - slant, h),
            ]))
            # Secondary delicate GOLD parallel slash
            gb = 2.6
            g_off = gap + wb + 3.5
            p.setBrush(C_GOLD_HI)
            p.drawPolygon(QPolygonF([
                QPointF(cut + g_off, 0),
                QPointF(cut + g_off + gb, 0),
                QPointF(cut + g_off + gb - slant, h),
                QPointF(cut + g_off - slant, h),
            ]))

        # Subtle Persona racing stripes + Arcana diamonds on right side
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(92, 225, 255, 13))
        sx = w - 26.0
        for _ in range(5):
            p.drawPolygon(QPolygonF([
                QPointF(sx, 0),
                QPointF(sx + 10.0, 0),
                QPointF(sx + 10.0 - 18.0, h),
                QPointF(sx - 18.0, h),
            ]))
            sx -= 24.0

        # Sweeping velvet light shimmer pulse on vault switch / sync / reveal
        if self._pulse > 0.01:
            prog = 1.0 - self._pulse
            fx = -60.0 + prog * (w + 140.0)
            p.setBrush(QColor(92, 225, 255, int(68 * self._pulse)))
            p.drawPolygon(QPolygonF([
                QPointF(fx, 0),
                QPointF(fx + 56.0, 0),
                QPointF(fx + 32.0, h),
                QPointF(fx - 24.0, h),
            ]))

        # Razor-sharp Velvet Cobalt bottom border + gold highlight dash under slanted banner
        p.setPen(pen(C_COBALT_HI, 1.8))
        p.drawLine(QPointF(0, h - 1.0), QPointF(w, h - 1.0))
        if cut > 30:
            p.setPen(pen(C_GOLD_HI, 2.4))
            p.drawLine(QPointF(cut - slant, h - 1.0), QPointF(cut - slant + 36.0, h - 1.0))
        p.end()


# ---------------------------------------------------------------------------
# 3. Gilded Arcana Divider
# ---------------------------------------------------------------------------
class VelvetDivider(QWidget):
    """Thin gilded horizontal divider with centered Persona Velvet Room diamond."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(10)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, cy = float(self.width()), self.height() * 0.5
        grad = QLinearGradient(0, cy, w, cy)
        grad.setColorAt(0.0, QColor(30, 56, 126, 0))
        grad.setColorAt(0.32, QColor(228, 192, 90, 125))
        grad.setColorAt(0.5, QColor(255, 226, 138, 220))
        grad.setColorAt(0.68, QColor(228, 192, 90, 125))
        grad.setColorAt(1.0, QColor(30, 56, 126, 0))
        p.setPen(QPen(grad, 1.1))
        p.drawLine(QPointF(4, cy), QPointF(w - 4, cy))
        d = 3.4
        cx = w * 0.5
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(C_GOLD_HI)
        p.drawPolygon(QPolygonF([
            QPointF(cx, cy - d), QPointF(cx + d, cy), QPointF(cx, cy + d), QPointF(cx - d, cy),
        ]))
        p.end()


# ---------------------------------------------------------------------------
# 4. VelvetFluidButton (Morgana P5FluidButton adapted to Persona Velvet Room)
# ---------------------------------------------------------------------------
class VelvetFluidButton(QPushButton):
    """Spring-animated Persona Velvet Room button with diagonal click-slash flash & vector icons."""

    # variant -> (bg_idle, bg_hover, border_idle, border_hover, fg_fixed)
    VARIANTS = {
        "primary": (C_COBALT, C_COBALT_HI, C_WHITE, C_WHITE, C_WHITE),
        "soft":    (C_CARD, C_SURFACE, C_BORDER, C_CYAN, C_TEXT),
        "ghost":   (QColor(20, 43, 114, 0), C_SURFACE, QColor(0, 0, 0, 0), C_BORDER_HI, C_TEXT),
        "gold":    (C_GOLD_BG, QColor("#3D3113"), QColor("#8A7130"), C_GOLD_HI, C_GOLD_HI),
        "morgana": (C_CRIMSON, C_CRIMSON_HI, C_WHITE, C_WHITE, C_WHITE),
        "danger":  (C_CRIMSON_BG, QColor("#541325"), QColor("#8C223B"), QColor("#FF6B81"), QColor("#FF99AA")),
        "mint":    (C_MINT_BG, QColor("#12453B"), QColor("#227A62"), C_MINT, C_MINT),
    }

    def __init__(
        self,
        text: str = "",
        variant: str = "soft",
        icon: str = "",
        display: bool = False,
        px: int = 12,
        radius: float = 6.5,
        scale: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self._variant = variant
        self._base_variant = variant
        self._icon = icon
        self._display = display
        self._base_px = px
        self._radius = radius
        self._scale = max(0.75, min(1.5, float(scale)))
        self._active = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._apply_font()
        self._hover = Spring(0.0, 380.0)
        self._press = Spring(0.0, 640.0)
        self._flash = 0.0
        self._ticker = FrameTicker(self._frame, self)

    def _apply_font(self) -> None:
        fpx = self._base_px + (2 if self._display else 1)
        self.setFont(
            velvet_display_font(fpx, self._scale, bold=True)
            if self._display
            else velvet_body_font(fpx, self._scale, bold=True)
        )

    def set_scale(self, scale: float) -> None:
        self._scale = max(0.75, min(1.5, float(scale)))
        self._apply_font()
        self.updateGeometry()
        self.update()

    def set_variant(self, variant: str) -> None:
        self._variant = variant
        self.update()

    def set_active(self, on: bool, active_variant: str = "gold") -> None:
        was = self._active and self._variant == active_variant
        self._active = bool(on)
        self._variant = active_variant if on else self._base_variant
        if on and not was and self.isVisible():
            self._flash = 0.80
            self._ticker.start()
        self.update()

    def pulse(self) -> None:
        self._flash = 1.0
        self._ticker.start()

    def sizeHint(self) -> QSize:
        fm = QFontMetrics(self.font())
        label = self.text().replace("&&", "&")
        tw = fm.horizontalAdvance(label) if label else 0
        sc = self._scale
        iw = sp(15, sc, 11) if self._icon else 0
        gap = sp(6, sc, 4) if (self._icon and label) else 0
        pad = sp(22, sc, 16) if label else sp(14, sc, 10)
        h = sp(31, sc, 24)
        return QSize(max(h, tw + iw + gap + pad), h)

    def enterEvent(self, e) -> None:
        if self.isEnabled():
            self._hover.target = 1.0
            self._ticker.start()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._hover.target = 0.0
        self._ticker.start()
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self._press.target = 1.0
            self._flash = 1.0
            self._ticker.start()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        self._press.target = 0.0
        self._ticker.start()
        super().mouseReleaseEvent(e)

    def _frame(self, dt: float) -> bool:
        moving = self._hover.step(dt) | self._press.step(dt)
        if self._flash > 0.01:
            self._flash = max(0.0, self._flash - dt * 4.6)
            moving = True
        else:
            self._flash = 0.0
        self.update()
        return moving

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        bg0, bg1, bd0, bd1, fg = self.VARIANTS.get(self._variant, self.VARIANTS["soft"])
        hov = clamp(self._hover.value)
        prs = clamp(self._press.value)
        fl = clamp(self._flash)

        bg = lerp_color(bg0, bg1, hov)
        bd = lerp_color(bd0, bd1, hov)
        if fl > 0.05 and bg.alpha() > 20:
            bd = lerp_color(bd, C_WHITE, fl * 0.85)
            bd.setAlpha(255)

        r = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        if prs > 0.01:
            s = 1.0 - 0.048 * prs
            c = r.center()
            p.translate(c.x(), c.y() + 1.3 * prs)
            p.scale(s, s)
            p.translate(-c.x(), -c.y())
        if not self.isEnabled():
            p.setOpacity(0.38)

        clip = QPainterPath()
        clip.addRoundedRect(r, self._radius, self._radius)

        if bg.alpha() > 20:
            grad = QLinearGradient(r.topLeft(), r.bottomLeft())
            grad.setColorAt(0.0, bg.lighter(118 if self._variant in ("primary", "morgana") else 114))
            grad.setColorAt(1.0, bg.darker(110))
            p.fillPath(clip, grad)
        else:
            p.fillPath(clip, bg)

        if bg.alpha() > 20 or fl > 0.02:
            p.save()
            p.setClipPath(clip)
            p.setPen(Qt.PenStyle.NoPen)
            if bg.alpha() > 20:
                p.setBrush(QColor(255, 255, 255, 45 if self._variant in ("primary", "morgana") else 22))
                p.drawRect(QRectF(r.left(), r.top(), r.width(), 1.3))
                # Sweeping diagonal Persona gloss slash on accent buttons
                if self._variant in ("primary", "gold", "mint", "morgana", "danger"):
                    sx = r.left() + r.width() * (0.12 + 0.58 * hov)
                    sw = max(14.0, r.width() * 0.16)
                    p.setBrush(QColor(255, 255, 255, int(22 + 28 * hov)))
                    p.drawPolygon(QPolygonF([
                        QPointF(sx, r.top()),
                        QPointF(sx + sw, r.top()),
                        QPointF(sx + sw - 12.0, r.bottom()),
                        QPointF(sx - 12.0, r.bottom()),
                    ]))
                elif self._variant == "soft" and hov > 0.02:
                    bar_h = r.height() * (0.35 + 0.65 * hov)
                    p.setBrush(C_CYAN)
                    p.drawRect(QRectF(r.left(), r.center().y() - bar_h * 0.5, 3.5, bar_h))

            # Crisp Persona diagonal click-flash burst!
            if fl > 0.01:
                prog = 1.0 - fl
                fx = r.left() - 18.0 + prog * (r.width() + 48.0)
                fw = max(18.0, r.width() * 0.25)
                p.setBrush(QColor(255, 255, 255, int(145 * fl)))
                p.drawPolygon(QPolygonF([
                    QPointF(fx, r.top()),
                    QPointF(fx + fw, r.top()),
                    QPointF(fx + fw - 14.0, r.bottom()),
                    QPointF(fx - 14.0, r.bottom()),
                ]))
                p.setBrush(QColor(255, 255, 255, int(40 * fl)))
                p.drawRect(r)
            p.restore()

        if bd.alpha() > 4:
            p.setPen(QPen(bd, 1.5 if (hov > 0.3 or fl > 0.1 or self._variant in ("primary", "morgana")) else 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r, self._radius, self._radius)

        txt = self.text().replace("&&", "&")
        p.setFont(self.font())
        p.setPen(fg)
        if self._icon and txt:
            fm = QFontMetrics(self.font())
            tw = fm.horizontalAdvance(txt)
            ic = 14.5 * self._scale
            gap = 5.5 * self._scale
            total = ic + gap + tw
            x0 = r.center().x() - total * 0.5
            draw_velvet_icon(p, self._icon, QRectF(x0, r.center().y() - ic * 0.5, ic, ic), fg)
            p.drawText(
                QRectF(x0 + ic + gap, r.top(), tw + 4.0, r.height()),
                Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignLeft.value,
                txt,
            )
        elif self._icon:
            ic = 16.5 * self._scale
            draw_velvet_icon(p, self._icon, QRectF(r.center().x() - ic * 0.5, r.center().y() - ic * 0.5, ic, ic), fg)
        else:
            p.drawText(r, Qt.AlignmentFlag.AlignCenter.value, txt)
        p.end()


# ---------------------------------------------------------------------------
# 5. VelvetNavButton (Animated Sidebar Sanctuary View Row with Count Badge)
# ---------------------------------------------------------------------------
class VelvetNavButton(QPushButton):
    """Spring-animated sanctuary sidebar row with sliding gold accent bar and right count pill."""

    def __init__(self, label: str, icon: str = "", scale: float = 1.0, parent: QWidget | None = None) -> None:
        super().__init__(label, parent)
        self._label = label
        self._icon = icon
        self._count_text = ""
        self._scale = max(0.75, min(1.5, float(scale)))
        self._active = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._hover = Spring(0.0, 360.0)
        self._active_sp = Spring(0.0, 320.0)
        self._flash = 0.0
        self._ticker = FrameTicker(self._frame, self)
        self.set_scale(self._scale)

    def set_scale(self, scale: float) -> None:
        self._scale = max(0.75, min(1.5, float(scale)))
        self.setFixedHeight(sp(33, self._scale, 26))
        self.setFont(velvet_body_font(13, self._scale, bold=True))
        self.update()

    def set_count(self, count: int | None) -> None:
        self._count_text = "" if count is None else str(count)
        self.update()

    def set_active(self, on: bool) -> None:
        was = self._active
        self._active = bool(on)
        self._active_sp.target = 1.0 if on else 0.0
        if on and not was and self.isVisible():
            self._flash = 0.85
        self._ticker.start()

    def enterEvent(self, e) -> None:
        self._hover.target = 1.0
        self._ticker.start()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._hover.target = 0.0
        self._ticker.start()
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._flash = 0.9
            self._ticker.start()
        super().mousePressEvent(e)

    def _frame(self, dt: float) -> bool:
        moving = self._hover.step(dt) | self._active_sp.step(dt)
        if self._flash > 0.01:
            self._flash = max(0.0, self._flash - dt * 4.5)
            moving = True
        else:
            self._flash = 0.0
        self.update()
        return moving

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        hov = clamp(self._hover.value)
        act = clamp(self._active_sp.value)
        fl = clamp(self._flash)
        r = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        sc = self._scale

        clip = QPainterPath()
        clip.addRoundedRect(r, 6.0, 6.0)

        bg_mix = max(act, hov * 0.65)
        if bg_mix > 0.02:
            grad = QLinearGradient(r.topLeft(), r.topRight())
            left_c = lerp_color(QColor(18, 40, 108, int(200 * bg_mix)), QColor("#1D47BA"), act)
            right_c = lerp_color(QColor(12, 27, 74, int(170 * bg_mix)), QColor("#112872"), act)
            grad.setColorAt(0.0, left_c)
            grad.setColorAt(1.0, right_c)
            p.fillPath(clip, grad)

        p.save()
        p.setClipPath(clip)
        # Animated left gold/cyan Velvet accent bar
        bar_v = max(act, hov * 0.7)
        if bar_v > 0.02:
            bh = r.height() * (0.28 + 0.72 * bar_v)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(lerp_color(C_CYAN, C_GOLD_HI, act))
            p.drawRect(QRectF(r.left(), r.center().y() - bh * 0.5, 3.6, bh))

        if fl > 0.01:
            prog = 1.0 - fl
            fx = r.left() - 16.0 + prog * (r.width() + 44.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(92, 225, 255, int(110 * fl)))
            p.drawPolygon(QPolygonF([
                QPointF(fx, r.top()),
                QPointF(fx + 22.0, r.top()),
                QPointF(fx + 10.0, r.bottom()),
                QPointF(fx - 12.0, r.bottom()),
            ]))
        p.restore()

        if act > 0.05 or hov > 0.1:
            bd = lerp_color(C_BORDER, C_COBALT_HI, max(act, hov * 0.6))
            p.setPen(QPen(bd, 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r, 6.0, 6.0)

        # Slide text slightly right on active/hover (tactile Persona polish!)
        x = r.left() + 11.0 * sc + 3.0 * max(act, hov * 0.6)
        if self._icon:
            ic = 13.5 * sc
            draw_velvet_icon(
                p, self._icon, QRectF(x, r.center().y() - ic * 0.5, ic, ic),
                C_GOLD_HI if act > 0.5 else C_CYAN if hov > 0.4 else C_SUB,
            )
            x += ic + 7.0 * sc

        pill_w = 0.0
        if self._count_text:
            cf = velvet_display_font(11, sc, bold=True)
            cfm = QFontMetrics(cf)
            pw = max(22.0 * sc, cfm.horizontalAdvance(self._count_text) + 12.0 * sc)
            ph = 18.0 * sc
            pr = QRectF(r.right() - pw - 6.0 * sc, r.center().y() - ph * 0.5, pw, ph)
            p.setPen(QPen(C_GOLD if act > 0.5 else C_BORDER, 1.0))
            p.setBrush(C_GOLD_BG if act > 0.5 else QColor("#091642"))
            p.drawRoundedRect(pr, ph * 0.45, ph * 0.45)
            p.setFont(cf)
            p.setPen(C_GOLD_HI if act > 0.5 else C_SUB)
            p.drawText(pr, Qt.AlignmentFlag.AlignCenter.value, self._count_text)
            pill_w = pw + 12.0 * sc

        p.setFont(self.font())
        p.setPen(C_WHITE if act > 0.35 else C_TEXT)
        tw = max(20.0, r.right() - x - pill_w - 4.0)
        elided = QFontMetrics(self.font()).elidedText(self._label, Qt.TextElideMode.ElideRight, int(tw))
        p.drawText(
            QRectF(x, r.top(), tw, r.height()),
            Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignLeft.value,
            elided,
        )
        p.end()


# ---------------------------------------------------------------------------
# 6. Velvet CheckBox, ComboBox, SpinBox, DateTimeEdit (Morgana crisp vector style)
# ---------------------------------------------------------------------------
class VelvetCheckBox(QCheckBox):
    """Crisp Persona Velvet Room checkbox with royal-cobalt fill, white checkmark & word-wrap."""

    def __init__(self, text: str, scale: float = 1.0, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._scale = max(0.75, min(1.5, float(scale)))
        self._hovered = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(velvet_body_font(13, self._scale, bold=True))
        pol = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        pol.setHeightForWidth(True)
        self.setSizePolicy(pol)

    def enterEvent(self, e) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(e)

    def hitButton(self, pos: QPoint) -> bool:
        return self.rect().contains(pos)

    def _text_left(self) -> float:
        return 18.0 * self._scale + 9.0 * self._scale

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        tx = int(math.ceil(self._text_left()))
        tw = max(48, int(width) - tx - 2)
        rect = QFontMetrics(self.font()).boundingRect(
            0, 0, tw, 10000,
            Qt.AlignmentFlag.AlignLeft.value | Qt.AlignmentFlag.AlignTop.value | Qt.TextFlag.TextWordWrap.value,
            self.text().replace("&&", "&"),
        )
        return max(sp(25, self._scale, 21), rect.height() + sp(6, self._scale, 4))

    def sizeHint(self) -> QSize:
        label = self.text().replace("&&", "&")
        full_w = sp(28, self._scale, 22) + QFontMetrics(self.font()).horizontalAdvance(label) + 8
        cur_w = self.width()
        if cur_w > 60 and cur_w < full_w:
            return QSize(cur_w, self.heightForWidth(cur_w))
        return QSize(full_w, sp(25, self._scale, 21))

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        sc = self._scale
        bs = 17.5 * sc
        tx = self._text_left()
        box = QRectF(1.0, (self.height() - bs) * 0.5, bs, bs)
        if self.isChecked():
            grad = QLinearGradient(box.topLeft(), box.bottomLeft())
            grad.setColorAt(0.0, C_COBALT_HI)
            grad.setColorAt(1.0, C_COBALT)
            p.setPen(QPen(C_GOLD_HI, 1.6))
            p.setBrush(grad)
            p.drawRoundedRect(box, 4.0, 4.0)
            c = box.center()
            p.setPen(QPen(C_WHITE, 2.2 * sc, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawLine(QPointF(c.x() - 4.2 * sc, c.y() + 0.4 * sc), QPointF(c.x() - 1.1 * sc, c.y() + 3.5 * sc))
            p.drawLine(QPointF(c.x() - 1.1 * sc, c.y() + 3.5 * sc), QPointF(c.x() + 4.6 * sc, c.y() - 3.6 * sc))
        else:
            p.setPen(QPen(C_CYAN if self._hovered else C_BORDER_HI, 1.5))
            p.setBrush(C_SURFACE if self._hovered else C_RAIL)
            p.drawRoundedRect(box, 4.0, 4.0)
        p.setFont(self.font())
        p.setPen(C_TEXT if self.isEnabled() else C_MUTED)
        p.drawText(
            QRectF(tx, 0.0, max(10.0, self.width() - tx - 2.0), float(self.height())),
            Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignLeft.value | Qt.TextFlag.TextWordWrap.value,
            self.text().replace("&&", "&"),
        )
        p.end()


def _paint_gold_chevrons(widget, dropdown: bool = False) -> None:
    p = QPainter(widget)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    enabled = widget.isEnabled()
    if dropdown:
        col = C_GOLD_HI if enabled else C_MUTED
        p.setPen(QPen(col, 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        cx, cy = widget.width() - 13.0, widget.height() * 0.5
        p.drawLine(QPointF(cx - 3.8, cy - 1.8), QPointF(cx, cy + 2.3))
        p.drawLine(QPointF(cx, cy + 2.3), QPointF(cx + 3.8, cy - 1.8))
        p.end()
        return

    opt = QStyleOptionSpinBox()
    widget.initStyleOption(opt)
    st = widget.style()
    r_up = st.subControlRect(QStyle.ComplexControl.CC_SpinBox, opt, QStyle.SubControl.SC_SpinBoxUp, widget)
    r_dn = st.subControlRect(QStyle.ComplexControl.CC_SpinBox, opt, QStyle.SubControl.SC_SpinBoxDown, widget)
    col = C_GOLD_HI if enabled else C_MUTED
    p.setPen(QPen(col, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    if r_up.isValid() and r_up.width() > 4:
        cx, cy = r_up.center().x() + 0.5, r_up.center().y() + 1.0
        p.drawLine(QPointF(cx - 3.0, cy + 1.4), QPointF(cx, cy - 1.7))
        p.drawLine(QPointF(cx, cy - 1.7), QPointF(cx + 3.0, cy + 1.4))
    if r_dn.isValid() and r_dn.width() > 4:
        cx, cy = r_dn.center().x() + 0.5, r_dn.center().y()
        p.drawLine(QPointF(cx - 3.0, cy - 1.4), QPointF(cx, cy + 1.7))
        p.drawLine(QPointF(cx, cy + 1.7), QPointF(cx + 3.0, cy - 1.4))
    p.end()


class VelvetComboBox(QComboBox):
    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        _paint_gold_chevrons(self, dropdown=True)


class VelvetSpinBox(QSpinBox):
    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        _paint_gold_chevrons(self, dropdown=False)


class VelvetDateTimeEdit(QDateTimeEdit):
    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        _paint_gold_chevrons(self, dropdown=self.calendarPopup())


# ---------------------------------------------------------------------------
# 7. VelvetKpiCard (Interactive Velvet Room KPI stat card with flash sweep)
# ---------------------------------------------------------------------------
class VelvetKpiCard(QFrame):
    """Interactive Persona Velvet Room KPI summary card (inspired by Morgana _P5KpiCard)."""

    clicked = pyqtSignal()

    def __init__(
        self,
        title: str,
        accent_hex: str,
        tint_hex: str,
        hint: str = "",
        scale: float = 1.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._scale = max(0.75, min(1.5, float(scale)))
        self._accent = QColor(accent_hex)
        self._accent_hex = accent_hex
        self._tint = QColor(tint_hex)
        self._hint = hint
        self._active = False
        self._hover = Spring(0.0, 380.0)
        self._press = Spring(0.0, 640.0)
        self._flash = 0.0
        self._ticker = FrameTicker(self._frame, self)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        cl = QVBoxLayout(self)
        cl.setContentsMargins(sp(11, self._scale, 8), sp(6, self._scale, 4), sp(9, self._scale, 6), sp(6, self._scale, 4))
        cl.setSpacing(1)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        self._title_lbl = QLabel(title)
        top.addWidget(self._title_lbl)
        top.addStretch(1)
        self._hint_lbl = QLabel(hint)
        self._hint_lbl.setVisible(False)
        top.addWidget(self._hint_lbl)
        cl.addLayout(top)

        self.val_lbl = QLabel("0")
        cl.addWidget(self.val_lbl)
        self.sub_lbl = QLabel("")
        cl.addWidget(self.sub_lbl)
        self._apply_fonts()

    def _apply_fonts(self) -> None:
        sc = self._scale
        self._title_lbl.setStyleSheet(
            f'color: #A6BEE8; font-family: "Barlow Condensed", sans-serif; '
            f'font-size: {sp(10, sc, 8)}px; font-weight: 800; letter-spacing: 0.9px; background: transparent;'
        )
        self._hint_lbl.setStyleSheet(
            f'color: {self._accent_hex}; font-family: "Barlow Condensed", sans-serif; '
            f'font-size: {sp(9.5, sc, 8)}px; font-weight: 800; background: transparent;'
        )
        self.val_lbl.setStyleSheet(
            f'color: {self._accent_hex}; font-family: "Anton", "Barlow Condensed", sans-serif; '
            f'font-size: {sp(19, sc, 14)}px; background: transparent;'
        )
        self.sub_lbl.setStyleSheet(
            f'color: #829CCE; font-size: {sp(10, sc, 8)}px; background: transparent;'
        )

    def set_scale(self, scale: float) -> None:
        self._scale = max(0.75, min(1.5, float(scale)))
        self._apply_fonts()
        self.update()

    def set_value(self, value_text: str, sub_text: str = "") -> None:
        changed = self.val_lbl.text() != value_text
        self.val_lbl.setText(value_text)
        self.sub_lbl.setText(sub_text)
        if changed and self.isVisible():
            self.pulse()

    def set_active(self, on: bool) -> None:
        self._active = bool(on)
        self.update()

    def pulse(self) -> None:
        self._flash = 1.0
        self._ticker.start()

    def enterEvent(self, e) -> None:
        self._hover.target = 1.0
        if self._hint:
            self._hint_lbl.setVisible(True)
        self._ticker.start()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._hover.target = 0.0
        self._hint_lbl.setVisible(False)
        self._ticker.start()
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._press.target = 1.0
            self._flash = 1.0
            self._ticker.start()
            self.clicked.emit()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        self._press.target = 0.0
        self._ticker.start()
        super().mouseReleaseEvent(e)

    def _frame(self, dt: float) -> bool:
        moving = self._hover.step(dt) | self._press.step(dt)
        if self._flash > 0.01:
            self._flash = max(0.0, self._flash - dt * 3.8)
            moving = True
        else:
            self._flash = 0.0
        self.update()
        return moving

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hov = clamp(self._hover.value)
        prs = clamp(self._press.value)
        fl = clamp(self._flash)
        r = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        if prs > 0.01:
            p.translate(0.0, 1.2 * prs)

        clip = QPainterPath()
        clip.addRoundedRect(r, 8.0, 8.0)

        bg = QLinearGradient(r.topLeft(), r.bottomRight())
        t0 = self._tint.lighter(int(100 + 24 * hov + (16 if self._active else 0)))
        bg.setColorAt(0.0, t0)
        bg.setColorAt(0.65, QColor("#102464") if (hov > 0.2 or self._active) else QColor("#0C1C50"))
        bg.setColorAt(1.0, QColor("#08143B"))
        p.fillPath(clip, bg)

        p.save()
        p.setClipPath(clip)
        p.setPen(Qt.PenStyle.NoPen)
        bar_w = 3.5 + 2.0 * max(hov, 1.0 if self._active else 0.0)
        p.setBrush(self._accent)
        p.drawRect(QRectF(r.left(), r.top(), bar_w, r.height()))
        p.setBrush(QColor(255, 255, 255, int(18 + 24 * hov)))
        p.drawRect(QRectF(r.left(), r.top(), r.width(), 1.2))
        if fl > 0.01:
            prog = 1.0 - fl
            fx = r.left() - 20.0 + prog * (r.width() + 56.0)
            fw = max(22.0, r.width() * 0.28)
            fc = QColor(self._accent)
            fc.setAlpha(int(105 * fl))
            p.setBrush(fc)
            p.drawPolygon(QPolygonF([
                QPointF(fx, r.top()),
                QPointF(fx + fw, r.top()),
                QPointF(fx + fw - 16.0, r.bottom()),
                QPointF(fx - 16.0, r.bottom()),
            ]))
            p.setBrush(QColor(255, 255, 255, int(45 * fl)))
            p.drawRect(r)
        p.restore()

        bd = lerp_color(C_BORDER, self._accent, max(hov * 0.85, 0.92 if self._active else fl))
        p.setPen(QPen(bd, 1.5 if (self._active or hov > 0.2 or fl > 0.1) else 1.1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 8.0, 8.0)
        p.end()


# ---------------------------------------------------------------------------
# 8. VelvetToastOverlay (Floating Slanted Persona Velvet Room Toast)
# ---------------------------------------------------------------------------
class VelvetToastOverlay(QWidget):
    """Floating slanted Persona Velvet Room toast notification (inspired by Morgana P5ToastOverlay)."""

    TONES = {
        "ok":      (C_MINT,    C_BLACK, "✓"),
        "velvet":  (C_COBALT,  C_WHITE, "✦"),
        "gold":    (C_GOLD_HI, C_BLACK, "★"),
        "warn":    (C_GOLD,    C_BLACK, "!"),
        "morgana": (C_CRIMSON, C_WHITE, "★"),
        "err":     (C_CRIMSON, C_WHITE, "×"),
    }

    def __init__(self, parent: QWidget, scale: float = 1.0) -> None:
        super().__init__(parent)
        self._scale = max(0.75, min(1.5, float(scale)))
        self._text = ""
        self._tone = "velvet"
        self._show = Spring(0.0, 380.0, 26.0)
        self._ticker = FrameTicker(self._frame, self)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.dismiss)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.hide()

    def set_scale(self, scale: float) -> None:
        self._scale = max(0.75, min(1.5, float(scale)))
        if self.isVisible():
            self._reposition()

    def show_toast(self, message: str, tone: str = "velvet", ms: int = 2400) -> None:
        msg = (message or "").strip()
        if not msg:
            return
        self._text = msg
        self._tone = tone if tone in self.TONES else "velvet"
        sc = self._scale
        par = self.parentWidget()
        max_w = max(240, (par.width() - 60) if par else 460)
        f = velvet_body_font(13, sc, bold=True)
        tw = QFontMetrics(f).horizontalAdvance(msg)
        w = min(max_w, max(sp(170, sc, 130), tw + sp(68, sc, 52)))
        h = sp(38, sc, 28)
        self.setFixedSize(w + 10, h + 10)
        self._reposition()
        self._show.target = 1.0
        if not self.isVisible():
            self._show.snap(0.0)
        else:
            self._show.value = min(self._show.value, 0.72)
        self.show()
        self.raise_()
        self._ticker.start()
        self._hide_timer.start(max(900, int(ms)))

    def _reposition(self) -> None:
        par = self.parentWidget()
        if par is None:
            return
        x = max(14, (par.width() - self.width()) // 2)
        y = max(14, par.height() - self.height() - sp(48, self._scale, 36))
        self.move(x, y)

    def dismiss(self) -> None:
        self._hide_timer.stop()
        if not self.isVisible():
            return
        self._show.target = 0.0
        self._ticker.start()

    def stop_all(self) -> None:
        self._hide_timer.stop()
        self._ticker.stop()
        self._show.snap(0.0)
        self.hide()

    def _frame(self, dt: float) -> bool:
        moving = self._show.step(dt)
        self.update()
        if self._show.target == 0.0 and self._show.value < 0.04:
            self._show.snap(0.0)
            self.hide()
            return False
        return moving

    def paintEvent(self, _event) -> None:
        sv = clamp(self._show.value)
        if sv <= 0.02 or not self._text:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        sc = self._scale
        accent, ic_fg, glyph = self.TONES.get(self._tone, self.TONES["velvet"])
        p.setOpacity(sv)
        p.translate(0.0, (1.0 - sv) * 14.0 * sc)

        skew = 10.0 * sc
        r = QRectF(3.0, 2.0, self.width() - 10.0, self.height() - 10.0)
        poly = QPolygonF([
            QPointF(r.left() + skew, r.top()),
            QPointF(r.right(), r.top()),
            QPointF(r.right() - skew, r.bottom()),
            QPointF(r.left(), r.bottom()),
        ])

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 150))
        p.drawPolygon(poly.translated(5.0, 5.0))
        p.setBrush(accent)
        p.drawPolygon(poly.translated(3.0, 3.0))
        p.setBrush(QColor("#061033"))
        p.drawPolygon(poly)

        clip = QPainterPath()
        clip.addPolygon(poly)
        clip.closeSubpath()
        badge_w = 29.0 * sc
        p.save()
        p.setClipPath(clip)
        slash = QPolygonF([
            QPointF(r.left(), r.top()),
            QPointF(r.left() + skew + badge_w, r.top()),
            QPointF(r.left() + badge_w, r.bottom()),
            QPointF(r.left(), r.bottom()),
        ])
        p.setBrush(accent)
        p.drawPolygon(slash)
        p.setPen(pen(C_WHITE, 1.4))
        p.drawLine(QPointF(r.left() + skew + badge_w + 1.0, r.top()),
                   QPointF(r.left() + badge_w + 1.0, r.bottom()))
        p.restore()

        p.setPen(pen(C_WHITE, 1.7))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolygon(poly)

        p.setFont(velvet_anton_font(14, sc))
        p.setPen(ic_fg)
        p.drawText(QRectF(r.left() + skew * 0.45, r.top(), badge_w, r.height()),
                   Qt.AlignmentFlag.AlignCenter.value, glyph)

        f = velvet_body_font(13, sc, bold=True)
        p.setFont(f)
        p.setPen(C_WHITE)
        tx = r.left() + skew + badge_w + 9.0 * sc
        tw = max(40.0, r.right() - tx - skew - 4.0 * sc)
        elided = QFontMetrics(f).elidedText(self._text, Qt.TextElideMode.ElideRight, int(tw))
        p.drawText(QRectF(tx, r.top(), tw, r.height()),
                   Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignLeft.value, elided)
        p.end()


# ---------------------------------------------------------------------------
# 9. VelvetSparkleOverlay (0%-CPU-when-idle Blue Butterflies & Sparkles!)
# ---------------------------------------------------------------------------
@dataclass
class _VelvetParticle:
    kind: str  # "sparkle" | "butterfly" | "ring"
    x: float
    y: float
    vx: float
    vy: float
    size: float
    life: float = 0.0
    max_life: float = 1.1
    rot: float = 0.0
    vrot: float = 0.0
    phase: float = 0.0
    color: QColor = field(default_factory=lambda: QColor(C_CYAN))


class VelvetSparkleOverlay(QWidget):
    """Click-through Velvet Room particle celebration overlay (0% CPU when idle)."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._particles: list[_VelvetParticle] = []
        self._ticker = FrameTicker(self._frame, self)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.hide()

    def burst(self, x: float | None = None, y: float | None = None, *, tone: str = "velvet", count: int = 12) -> None:
        par = self.parentWidget()
        if par is None:
            return
        self.setGeometry(par.rect())
        cx = float(par.width() * 0.5) if x is None else float(x)
        cy = float(par.height() * 0.45) if y is None else float(y)
        palette = (
            (C_CYAN, C_COBALT_HI, C_GOLD_HI, C_WHITE)
            if tone != "morgana"
            else (C_CRIMSON_HI, C_GOLD_HI, C_WHITE, C_CYAN)
        )
        # Expanding Velvet ring
        self._particles.append(_VelvetParticle(
            kind="ring", x=cx, y=cy, vx=0.0, vy=0.0, size=18.0,
            max_life=0.65, color=QColor(palette[0]),
        ))
        # 2 fluttering Velvet Blue Butterflies
        for i in range(2):
            ang = -math.pi * 0.5 + (-0.55 if i == 0 else 0.55) + random.uniform(-0.2, 0.2)
            spd = random.uniform(55.0, 95.0)
            self._particles.append(_VelvetParticle(
                kind="butterfly", x=cx, y=cy,
                vx=math.cos(ang) * spd, vy=math.sin(ang) * spd - 20.0,
                size=random.uniform(20.0, 26.0), max_life=1.25,
                phase=random.uniform(0.0, 6.28),
            ))
        # Crisp 4-point Velvet sparkles
        for _ in range(min(18, count)):
            ang = random.uniform(0.0, math.tau)
            spd = random.uniform(45.0, 155.0)
            self._particles.append(_VelvetParticle(
                kind="sparkle", x=cx, y=cy,
                vx=math.cos(ang) * spd, vy=math.sin(ang) * spd - 15.0,
                size=random.uniform(6.0, 12.0), max_life=random.uniform(0.65, 1.15),
                rot=random.uniform(0.0, 360.0), vrot=random.uniform(-140.0, 140.0),
                color=QColor(random.choice(palette)),
            ))
        # Bound max particles to protect memory
        if len(self._particles) > 64:
            self._particles = self._particles[-64:]
        self.show()
        self.raise_()
        self._ticker.start()

    def stop_all(self) -> None:
        self._ticker.stop()
        self._particles.clear()
        self.hide()

    def _frame(self, dt: float) -> bool:
        alive: list[_VelvetParticle] = []
        for pt in self._particles:
            pt.life += dt
            if pt.life >= pt.max_life:
                continue
            pt.vx *= max(0.0, 1.0 - 1.8 * dt)
            pt.vy *= max(0.0, 1.0 - 1.6 * dt)
            if pt.kind == "butterfly":
                pt.phase += dt * 14.0
                pt.x += (pt.vx + math.sin(pt.phase * 0.5) * 18.0) * dt
                pt.y += (pt.vy - 12.0) * dt
            else:
                pt.x += pt.vx * dt
                pt.y += pt.vy * dt
                pt.rot += pt.vrot * dt
            alive.append(pt)
        self._particles = alive
        self.update()
        if not alive:
            self.hide()
            return False
        return True

    def paintEvent(self, _event) -> None:
        if not self._particles:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for pt in self._particles:
            prog = clamp(pt.life / max(0.01, pt.max_life))
            alpha = 1.0 - prog * prog
            p.save()
            p.setOpacity(alpha)
            if pt.kind == "ring":
                rad = pt.size + prog * 68.0
                p.setPen(QPen(pt.color, max(1.0, 3.0 * (1.0 - prog))))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(pt.x, pt.y), rad, rad)
            elif pt.kind == "butterfly":
                flap = 0.65 + 0.35 * abs(math.sin(pt.phase))
                _draw_velvet_butterfly(p, pt.x, pt.y, pt.size, wing_flap=flap, glow=0.7 * alpha)
            else:
                p.translate(pt.x, pt.y)
                p.rotate(pt.rot)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(pt.color)
                sz = pt.size * (0.65 + 0.45 * math.sin(prog * math.pi))
                p.drawPolygon(star_polygon(0.0, 0.0, sz, sz * 0.30, 4))
            p.restore()
        p.end()


# ---------------------------------------------------------------------------
# 10. VelvetFileCardDelegate (Custom Painted Persona Velvet Room File Cards)
# ---------------------------------------------------------------------------
class VelvetFileCardDelegate(QStyledItemDelegate):
    """Rich Persona Velvet Room file/note card renderer (inspired by Morgana NoteCardDelegate)."""

    KIND_COLORS = {
        "note":   (QColor("#1742B8"), C_CYAN,              "MD"),
        "pdf":    (QColor("#6E152E"), QColor("#FF8DA8"),   "PDF"),
        "office": (QColor("#0F4A3C"), C_MINT,              "DOC"),
        "image":  (QColor("#1A3D78"), QColor("#7CE8FF"),   "IMG"),
        "code":   (QColor("#3D3010"), C_GOLD_HI,           "CODE"),
    }

    def __init__(self, view: QListWidget, scale: float = 1.0) -> None:
        super().__init__(view)
        self._sc = 1.0
        self.set_scale(scale)

    def set_scale(self, scale: float) -> None:
        self._sc = max(0.75, min(1.5, float(scale)))
        self._title_font = velvet_body_font(14, self._sc, bold=True)
        self._sub_font = velvet_body_font(11.5, self._sc, bold=False)
        self._chip_font = velvet_display_font(10.5, self._sc, bold=True)
        self._date_font = velvet_body_font(10.5, self._sc, bold=False)

    def sizeHint(self, option, index) -> QSize:
        item = index.data(ROLE_ITEM_DICT)
        has_snip = bool(isinstance(item, dict) and item.get("snippet"))
        h = sp(96 if has_snip else 80, self._sc, 66)
        return QSize(220, h)

    def paint(self, painter: QPainter, option, index) -> None:
        item = index.data(ROLE_ITEM_DICT)
        if not isinstance(item, dict):
            super().paint(painter, option, index)
            return

        sc = self._sc
        r = QRectF(option.rect)
        card = r.adjusted(3, 3, -5, -3)
        pinned = bool(item.get("pinned"))
        is_admin = bool(item.get("is_admin"))
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        if selected:
            bg0, bg1, bd = QColor("#1E46B8"), QColor("#122B78"), C_GOLD_HI
        elif hovered:
            bg0, bg1, bd = QColor("#173387"), QColor("#0F2362"), C_CYAN
        else:
            bg0, bg1, bd = QColor("#112566"), QColor("#0B1A4B"), C_BORDER

        grad = QLinearGradient(card.topLeft(), card.bottomLeft())
        grad.setColorAt(0.0, bg0)
        grad.setColorAt(1.0, bg1)
        painter.setPen(QPen(bd, 1.4 if selected else 1.1))
        painter.setBrush(grad)
        painter.drawRoundedRect(card, 8.0, 8.0)

        # Left Persona Velvet stripe (Gold when pinned/selected, Cyan on hover)
        if selected or pinned or hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            stripe_col = C_GOLD_HI if (selected or pinned) else C_CYAN
            painter.setBrush(stripe_col)
            painter.drawRoundedRect(QRectF(card.left(), card.top() + 5, 3.6, card.height() - 10), 1.6, 1.6)

        # Top subtle specular edge
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 28 if selected else 15))
        painter.drawRect(QRectF(card.left() + 8, card.top() + 1, card.width() - 16, 1.0))

        # File kind pill badge (top-left)
        doc_kind = str(item.get("doc_kind") or "file")
        ext = str(item.get("ext") or "")
        k_bg, k_fg, k_lbl = self.KIND_COLORS.get(
            doc_kind, (QColor("#1A2D64"), C_SUB, ext.lstrip(".").upper()[:4] or "FILE")
        )
        if doc_kind == "office" and ext:
            k_lbl = ext.lstrip(".").upper()[:4]

        x0 = card.left() + 11.0 * sc
        top_y = card.top() + 8.0 * sc
        cfm = QFontMetrics(self._chip_font)
        kw = max(30.0 * sc, cfm.horizontalAdvance(k_lbl) + 10.0 * sc)
        kh = 18.0 * sc
        k_rect = QRectF(x0, top_y, kw, kh)
        painter.setBrush(k_bg)
        painter.setPen(QPen(k_fg, 0.9))
        painter.drawRoundedRect(k_rect, 4.0, 4.0)
        painter.setFont(self._chip_font)
        painter.setPen(k_fg)
        painter.drawText(k_rect, Qt.AlignmentFlag.AlignCenter.value, k_lbl)

        # Title + optional gold star pin on far right
        title_x = k_rect.right() + 7.0 * sc
        pin_space = 18.0 * sc if pinned else 0.0
        title_w = max(40.0, card.right() - title_x - 10.0 * sc - pin_space)
        tfm = QFontMetrics(self._title_font)
        painter.setFont(self._title_font)
        painter.setPen(C_WHITE)
        title_txt = tfm.elidedText(str(item.get("name") or ""), Qt.TextElideMode.ElideRight, int(title_w))
        painter.drawText(
            QRectF(title_x, top_y - 1.0, title_w, kh + 2.0),
            Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignLeft.value,
            title_txt,
        )
        if pinned:
            draw_velvet_icon(painter, "pin", QRectF(card.right() - 22.0 * sc, top_y + 1.0, 15.0 * sc, 15.0 * sc), C_GOLD_HI)

        # Middle line: folder path + optional FTS5 snippet
        sub_y = top_y + kh + 4.0 * sc
        sfm = QFontMetrics(self._sub_font)
        painter.setFont(self._sub_font)
        loc = str(item.get("folder_rel") or "(Vault Root)")
        size_str = str(item.get("_size_str") or "")
        sub_txt = f"{loc}  ·  {size_str}" if size_str else loc
        painter.setPen(QColor("#D0E2FF") if selected else C_SUB)
        max_sub_w = max(40.0, card.right() - x0 - 10.0 * sc)
        painter.drawText(
            QPointF(x0, sub_y + sfm.ascent()),
            sfm.elidedText(sub_txt, Qt.TextElideMode.ElideRight, int(max_sub_w)),
        )

        snip = str(item.get("snippet") or "").replace("\n", " ").strip()
        if snip:
            painter.setPen(C_CYAN)
            painter.drawText(
                QPointF(x0, sub_y + sfm.height() + 2.0 + sfm.ascent()),
                sfm.elidedText(f"↳ {snip}", Qt.TextElideMode.ElideRight, int(max_sub_w)),
            )

        # Bottom chip strip: Course/Roman pill, ADMIN pill, PARA, #tag, Drive SYNCED + Date right-aligned
        ch = 16.5 * sc
        by = card.bottom() - ch - 6.0 * sc
        date_txt = str(item.get("_date_str") or "")
        dfm = QFontMetrics(self._date_font)
        date_w = (dfm.horizontalAdvance(date_txt) + 10.0) if date_txt else 0.0
        max_chip_x = card.right() - date_w - 8.0 * sc

        cx = x0
        chips: list[tuple[str, QColor, QColor]] = []
        roman = str(item.get("_roman") or "")
        course = str(item.get("course") or "")
        if roman and course:
            chips.append((f"{roman} · {course.upper()}", QColor("#15358F"), C_CYAN))
        elif course:
            chips.append((course.upper(), QColor("#15358F"), C_CYAN))
        if is_admin:
            chips.append(("ADMIN", C_GOLD_BG, C_GOLD_HI))
        if item.get("para_bucket"):
            chips.append((str(item["para_bucket"]).upper(), QColor("#1B2D69"), C_TEXT))
        tags = item.get("tags") or []
        if tags:
            chips.append((f"#{tags[0]}", C_GOLD_BG, C_GOLD_HI))
        if item.get("sync_status") == "synced":
            chips.append(("SYNCED", C_MINT_BG, C_MINT))

        painter.setFont(self._chip_font)
        for label, bg_c, fg_c in chips:
            cw = cfm.horizontalAdvance(label) + 10.0 * sc
            if cx + cw > max_chip_x:
                break
            pill = QRectF(cx, by, cw, ch)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg_c)
            painter.drawRoundedRect(pill, 4.0, 4.0)
            painter.setPen(fg_c)
            painter.drawText(pill, Qt.AlignmentFlag.AlignCenter.value, label)
            cx = pill.right() + 4.5 * sc

        if date_txt:
            painter.setFont(self._date_font)
            painter.setPen(C_MUTED if not selected else QColor("#B9D3FF"))
            painter.drawText(
                QRectF(cx, by, max(0.0, card.right() - cx - 8.0 * sc), ch),
                Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignRight.value,
                date_txt,
            )

        painter.restore()


# ---------------------------------------------------------------------------
# 11. VelvetWelcomeCanvas (Persona Velvet Room Arcana Clock Sanctuary Backdrop)
# ---------------------------------------------------------------------------
class VelvetWelcomeCanvas(QWidget):
    """Paints a subtle Persona Velvet Room Arcana Clock (`I`..`XII`) & sapphire radial aura behind welcome cards."""

    ROMAN_TICKS = ("XII", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI")

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        cx, cy = w * 0.5, h * 0.5
        rad = min(w, h) * 0.44

        # Deep Velvet Sanctuary radial cobalt halo
        aura = QRadialGradient(cx, cy, max(w, h) * 0.58)
        aura.setColorAt(0.0, QColor(30, 102, 255, 58))
        aura.setColorAt(0.5, QColor(12, 34, 108, 30))
        aura.setColorAt(1.0, QColor(4, 10, 34, 0))
        p.fillRect(self.rect(), aura)

        # Concentric gilded Velvet Room Arcana Clock rings
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(228, 192, 90, 42), 1.4))
        p.drawEllipse(QPointF(cx, cy), rad, rad)
        p.setPen(QPen(QColor(92, 225, 255, 32), 1.0))
        p.drawEllipse(QPointF(cx, cy), rad * 0.84, rad * 0.84)

        # Roman numerals I..XII around the outer Velvet clock
        p.setFont(velvet_display_font(12, 1.0, bold=True))
        p.setPen(QColor(228, 192, 90, 72))
        for i, numeral in enumerate(self.ROMAN_TICKS):
            ang = i * (math.tau / 12.0) - math.pi * 0.5
            tx = cx + math.cos(ang) * (rad * 0.92)
            ty = cy + math.sin(ang) * (rad * 0.92)
            p.drawText(QRectF(tx - 18, ty - 10, 36, 20), Qt.AlignmentFlag.AlignCenter.value, numeral)
        p.end()


# ---------------------------------------------------------------------------
# 12. VelvetFluidDialog (Frameless Persona Velvet Room Dialog — Morgana P5FluidPanel inspired!)
# ---------------------------------------------------------------------------
class VelvetFluidDialog(QDialog):
    """Frameless Persona Velvet Room dialog with slanted Royal Cobalt banner, crisp white border & spring slide reveal."""

    M = 10
    SHADOW = 6
    HEADER = 50
    SLIDE = 14

    def __init__(
        self,
        title: str,
        size: QSize,
        ui_scale: float = 1.0,
        parent: QWidget | None = None,
        accent_badge: str = "",
    ) -> None:
        super().__init__(parent)
        load_fonts()
        sc = max(0.75, min(1.5, float(ui_scale)))
        self.ui_scale = sc
        self._header_h = sp(self.HEADER, sc, 40)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(sp(size.width(), sc, 420), sp(size.height(), sc, 360))
        self.setWindowTitle(f"{title} — Velvet Storage")

        self._drag_offset: QPoint | None = None
        self._open = Spring(1.0, 320.0)
        self._ticker = FrameTicker(self._frame, self)

        m = self.M
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(m + 2, m + 2, m + self.SHADOW + 2, m + self.SHADOW + 2)
        self.outer.setSpacing(0)

        # Integrated Velvet Room header bar
        hdr_w = QWidget()
        hdr_w.setFixedHeight(self._header_h)
        self.header_bar = QHBoxLayout(hdr_w)
        self.header_bar.setContentsMargins(sp(14, sc, 10), sp(6, sc, 4), sp(10, sc, 8), sp(6, sc, 4))
        self.header_bar.setSpacing(sp(9, sc, 6))

        self.emblem = VelvetButterflyEmblem(sp(30, sc, 24), hdr_w)
        self.header_bar.addWidget(self.emblem)

        self._title_lbl = QLabel(title.upper())
        self._title_lbl.setStyleSheet(
            f'color: #FFFFFF; background: transparent; '
            f'font-family: "Anton", "Barlow Condensed", "Impact", sans-serif; '
            f'font-size: {sp(22, sc, 16)}px; letter-spacing: 1px;'
        )
        self.header_bar.addWidget(self._title_lbl)
        self.header_bar.addStretch(1)

        if accent_badge:
            self.header_badge = QLabel(accent_badge)
            self.header_badge.setObjectName("badgeGold")
            self.header_bar.addWidget(self.header_badge)
        else:
            self.header_badge = None

        self._close_btn = VelvetFluidButton("", variant="ghost", icon="close", scale=sc)
        csz = sp(28, sc, 22)
        self._close_btn.setFixedSize(csz, csz)
        self._close_btn.setToolTip("Close (Esc)")
        self._close_btn.clicked.connect(self.reject)
        self.header_bar.addWidget(self._close_btn)
        self.outer.addWidget(hdr_w)

        content_w = QWidget()
        content_w.setObjectName("scrollBody")
        self.body = QVBoxLayout(content_w)
        self.body.setContentsMargins(sp(14, sc, 10), sp(12, sc, 8), sp(14, sc, 10), sp(12, sc, 8))
        self.body.setSpacing(sp(9, sc, 6))
        self.outer.addWidget(content_w, 1)

        self._toast = VelvetToastOverlay(self, scale=sc)

    def notify(self, message: str, tone: str = "velvet", ms: int = 2400) -> None:
        self._toast.show_toast(message, tone=tone, ms=ms)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        # Windows-safe smooth Persona banner sweep & subtle spring settle (never sets opacity=0!)
        self._open.snap(0.35)
        self._open.target = 1.0
        self._ticker.start()
        self.emblem.trigger_flutter()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._ticker.stop()
        self._toast.stop_all()
        super().closeEvent(event)

    def _frame(self, dt: float) -> bool:
        moving = self._open.step(dt)
        self.update()
        return moving

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        M, S, H = self.M, self.SHADOW, self._header_h
        sc = self.ui_scale
        o = clamp(self._open.value)
        body = QRectF(M, M, self.width() - 2 * M - S, self.height() - 2 * M - S)

        # Layered Persona hard offset Velvet Cobalt shadow + deep dark shadow
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 125))
        p.drawRect(body.translated((S + 2.5) * o, (S + 2.5) * o))
        p.setBrush(C_COBALT)
        p.drawRect(body.translated(S * o, S * o))

        # Deep Velvet Room midnight sapphire gradient canvas
        bg = QLinearGradient(body.topLeft(), body.bottomRight())
        bg.setColorAt(0.0, QColor("#0B1C52"))
        bg.setColorAt(0.45, C_RAIL)
        bg.setColorAt(1.0, C_ABYSS)
        p.setBrush(bg)
        p.drawRect(body)

        p.save()
        p.setClipRect(body)

        # Ambient radial cobalt Velvet aura
        glow = QRadialGradient(QPointF(M + 70.0 * sc, M + H * 0.65), 290.0 * sc)
        glow.setColorAt(0.0, QColor(30, 102, 255, 42))
        glow.setColorAt(0.55, QColor(30, 102, 255, 14))
        glow.setColorAt(1.0, QColor(30, 102, 255, 0))
        p.fillRect(body, glow)

        # Dark header strip + subtle Persona racing stripes on right
        p.fillRect(QRectF(M, M, body.width(), H), QColor("#050D29"))
        p.setBrush(QColor(92, 225, 255, 14))
        sx = M + body.width() - 20.0 * sc
        for _ in range(4):
            p.drawPolygon(QPolygonF([
                QPointF(sx, M),
                QPointF(sx + 10.0 * sc, M),
                QPointF(sx + 10.0 * sc - 16.0 * sc, M + H),
                QPointF(sx - 16.0 * sc, M + H),
            ]))
            sx -= 22.0 * sc

        # Dynamic title-fitted slanted Royal Velvet Cobalt banner + trailing WHITE & GOLD slashes!
        slant = 20.0 * sc
        title_need = self._title_lbl.sizeHint().width() + sp(76, sc, 56) + slant
        cut = min(body.width() * 0.64, max(185.0 * sc, float(title_need))) * o
        if cut > 28:
            slash_grad = QLinearGradient(QPointF(M, M), QPointF(M, M + H))
            slash_grad.setColorAt(0.0, QColor("#2D7BFF"))
            slash_grad.setColorAt(1.0, QColor("#1244CA"))
            p.setBrush(slash_grad)
            p.drawPolygon(QPolygonF([
                QPointF(M, M),
                QPointF(M + cut, M),
                QPointF(M + cut - slant, M + H),
                QPointF(M, M + H),
            ]))
            gap = 4.0 * sc
            wb = 5.0 * sc
            p.setBrush(C_WHITE)
            p.drawPolygon(QPolygonF([
                QPointF(M + cut + gap, M),
                QPointF(M + cut + gap + wb, M),
                QPointF(M + cut + gap + wb - slant, M + H),
                QPointF(M + cut + gap - slant, M + H),
            ]))
            g_off = gap + wb + 3.0 * sc
            gb = 2.4 * sc
            p.setBrush(C_GOLD_HI)
            p.drawPolygon(QPolygonF([
                QPointF(M + cut + g_off, M),
                QPointF(M + cut + g_off + gb, M),
                QPointF(M + cut + g_off + gb - slant, M + H),
                QPointF(M + cut + g_off - slant, M + H),
            ]))

        # Bottom-right gold geometric Persona corner notch
        cn = 14.0 * sc
        p.setBrush(QColor(228, 192, 90, 95))
        p.drawPolygon(QPolygonF([
            QPointF(body.right(), body.bottom() - cn),
            QPointF(body.right(), body.bottom()),
            QPointF(body.right() - cn, body.bottom()),
        ]))
        p.restore()

        # Header divider + gold dash + crisp Persona WHITE outer border
        p.setPen(pen(C_COBALT_HI, 2.0))
        p.drawLine(QPointF(M, M + H), QPointF(M + body.width(), M + H))
        if cut > 28:
            p.setPen(pen(C_GOLD_HI, 2.5))
            p.drawLine(QPointF(M + cut - slant, M + H), QPointF(M + cut - slant + 26.0 * sc, M + H))
        p.setPen(pen(C_WHITE, 2.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(body)
        p.end()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and e.position().y() <= self.M + self._header_h:
            self._drag_offset = e.globalPosition().toPoint() - self.pos()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._drag_offset is not None:
            self.move(e.globalPosition().toPoint() - self._drag_offset)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(e)
