# -*- coding: utf-8 -*-
"""Authentic Persona 3 Reload (P3R) custom animated & QPainter widgets with SFX hooks.

Includes:
  * `P3RDateMoonHud`         — iconic top-right Persona 3 Reload Date, Weekday, Time-of-Day & Moon Phase HUD
  * `VelvetButterflyEmblem`  — P3R crescent-moon & crystalline glass-shard crest (flutter/ripple on hover/click)
  * `VelvetHeaderBanner`     — P3R underwater caustics header + skewed pure-white left anchor + cyan/red shards
  * `VelvetDivider`          — electric-cyan glass hairline with slanted white shard diamond
  * `VelvetFluidButton`      — spring-animated P3R glass button with diagonal click-slash flash & automatic SFX
  * `VelvetNavButton`        — P3R pause-menu slanted cyan item with pure-white + crimson-red dual cursor & SFX
  * `VelvetCheckBox` / `VelvetComboBox` / `VelvetSpinBox` / `VelvetDateTimeEdit`
  * `VelvetKpiCard`          — interactive P3R angled glass-shard KPI block with caustic sheen & SFX
  * `VelvetToastOverlay`     — floating skewed white/cyan/crimson P3R notification toast
  * `VelvetSparkleOverlay`   — 0%-CPU-when-idle P3R glass shards, rising water bubbles & double-circle ripple burst
  * `VelvetFileCardDelegate` — P3R file card (deep ocean glass -> high-contrast pure white + red slash on select!)
  * `VelvetWelcomeCanvas`    — P3R underwater Sea-of-Souls caustics, bubbles, glass shards & moon orbit backdrop
  * `VelvetFluidDialog`      — frameless P3R camp-menu dialog with white skewed banner, cyan shadow & open/close SFX
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone

from PyQt6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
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

import audio_manager
from motion import FrameTicker, Spring, clamp
from theme import (
    C_ABYSS,
    C_AQUA,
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
    C_ICE,
    C_MINT,
    C_MINT_BG,
    C_MUTED,
    C_NAVY,
    C_P3R_RED,
    C_P3R_RED_SOFT,
    C_PANEL,
    C_RAIL,
    C_SELECTED,
    C_SKY,
    C_SUB,
    C_SURFACE,
    C_TEXT,
    C_WHITE,
    lerp_color,
    load_fonts,
    p3r_italic_font,
    pen,
    shard_polygon,
    sp,
    star_polygon,
    velvet_anton_font,
    velvet_body_font,
    velvet_display_font,
)

# Custom item data roles for VelvetFileCardDelegate
ROLE_REL_PATH = Qt.ItemDataRole.UserRole.value
ROLE_ITEM_DICT = ROLE_REL_PATH + 1
ROLE_ROW_KIND = ROLE_REL_PATH + 2   # "file" | "group" | "folder"

# Signature 3 Persona 3 Reload Pause-Menu Cyan Tones
P3R_MENU_CYANS: tuple[QColor, ...] = (C_CYAN, C_SKY, C_ICE)


# ---------------------------------------------------------------------------
# Moon Phase & Persona 3 Reload Time-of-Day Helpers
# ---------------------------------------------------------------------------
def compute_moon_phase(now: datetime | None = None) -> tuple[float, str, int]:
    """Return `(cycle_0_to_1, phase_label, days_to_full)` using standard synodic month (29.53059d).

    Reference New Moon: 2000-01-06 18:14 UTC.
    cycle == 0.0 -> New Moon, 0.5 -> Full Moon.
    """
    dt = now if now is not None else datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    ref = datetime(2000, 1, 6, 18, 14, tzinfo=timezone.utc)
    synodic = 29.53058867
    days = (dt - ref).total_seconds() / 86400.0
    cycle = (days % synodic) / synodic
    days_to_full = int(round(((0.5 - cycle) % 1.0) * synodic))

    if cycle < 0.04 or cycle >= 0.96:
        label = "NEW"
    elif cycle < 0.22:
        label = "CRESCENT"
    elif cycle < 0.29:
        label = "HALF"
    elif cycle < 0.46:
        label = "GIBBOUS"
    elif cycle < 0.54:
        label = "FULL"
    elif cycle < 0.72:
        label = "WANING"
    elif cycle < 0.79:
        label = "HALF"
    else:
        label = "CRESCENT"
    return cycle, label, days_to_full


def p3r_time_period(now: datetime | None = None) -> str:
    """Return authentic Persona 3 Reload time-of-day slot name."""
    dt = now if now is not None else datetime.now()
    h = dt.hour
    if h == 0:
        return "DARK HOUR"
    if 1 <= h < 6:
        return "LATE NIGHT"
    if 6 <= h < 11:
        return "MORNING"
    if 11 <= h < 15:
        return "DAYTIME"
    if 15 <= h < 18:
        return "AFTER SCHOOL"
    if 18 <= h < 22:
        return "EVENING"
    return "LATE NIGHT"


def _draw_moon_disc(p: QPainter, cx: float, cy: float, r: float, cycle: float, dark_hour: bool = False) -> None:
    """Paint a crisp luminous Persona 3 Reload Moon Phase disc."""
    p.save()
    glow_col = QColor(76, 240, 196, 115) if dark_hour else QColor(22, 207, 251, 115)
    g = QRadialGradient(cx, cy, r * 1.65)
    g.setColorAt(0.0, glow_col)
    g.setColorAt(1.0, QColor(22, 207, 251, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawEllipse(QPointF(cx, cy), r * 1.65, r * 1.65)

    # Dark base sphere
    p.setBrush(QColor("#061945"))
    p.setPen(QPen(C_CYAN if not dark_hour else C_MINT, 1.1))
    p.drawEllipse(QPointF(cx, cy), r, r)

    # Illuminated lit portion clipped to circle
    circle = QPainterPath()
    circle.addEllipse(QPointF(cx, cy), r - 0.6, r - 0.6)
    p.setClipPath(circle)
    p.setPen(Qt.PenStyle.NoPen)
    lit_col = QColor("#D6FFF0") if dark_hour else C_WHITE
    p.setBrush(lit_col)

    # Simple visually faithful waxing/waning moon rendering
    if 0.46 <= cycle <= 0.54:
        p.drawEllipse(QPointF(cx, cy), r, r)
    elif 0.04 <= cycle < 0.96:
        # Waxing (0..0.5): right side lit; Waning (0.5..1): left side lit
        waxing = cycle < 0.5
        illum = (cycle * 2.0) if waxing else ((1.0 - cycle) * 2.0)  # 0..1
        p.drawEllipse(QPointF(cx, cy), r, r)
        # Overlay shadow circle shifted away from lit crescent
        shift = (illum - 0.12) * r * 1.85
        sx = (cx - shift) if waxing else (cx + shift)
        p.setBrush(QColor("#061945"))
        p.drawEllipse(QPointF(sx, cy), r * 1.02, r * 1.02)
    p.restore()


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
        p.drawRoundedRect(QRectF(cx - r, cy - r * 0.55, r * 2.0, r * 1.45), 1.5, 1.5)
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
        p.drawRoundedRect(QRectF(cx - r * 0.8, cy - r * 0.85, r * 1.6, r * 1.7), 1.5, 1.5)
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
    elif kind == "sound":
        p.drawPolygon(QPolygonF([
            QPointF(cx - r * 0.85, cy - r * 0.32),
            QPointF(cx - r * 0.35, cy - r * 0.32),
            QPointF(cx + r * 0.15, cy - r * 0.78),
            QPointF(cx + r * 0.15, cy + r * 0.78),
            QPointF(cx - r * 0.35, cy + r * 0.32),
            QPointF(cx - r * 0.85, cy + r * 0.32),
        ]))
        p.drawArc(QRectF(cx + r * 0.05, cy - r * 0.45, r * 0.65, r * 0.9), -45 * 16, 90 * 16)
    elif kind == "sort":
        p.drawLine(QPointF(cx - r * 0.85, cy - r * 0.55), QPointF(cx + r * 0.85, cy - r * 0.55))
        p.drawLine(QPointF(cx - r * 0.55, cy), QPointF(cx + r * 0.55, cy))
        p.drawLine(QPointF(cx - r * 0.25, cy + r * 0.55), QPointF(cx + r * 0.25, cy + r * 0.55))
    elif kind == "back":
        p.drawLine(QPointF(cx + r * 0.72, cy), QPointF(cx - r * 0.68, cy))
        p.drawPolyline(QPolygonF([
            QPointF(cx - r * 0.16, cy - r * 0.56),
            QPointF(cx - r * 0.72, cy),
            QPointF(cx - r * 0.16, cy + r * 0.56),
        ]))
    elif kind == "wide":
        p.drawLine(QPointF(cx - r * 0.82, cy), QPointF(cx + r * 0.82, cy))
        p.drawPolyline(QPolygonF([QPointF(cx - r * 0.40, cy - r * 0.45), QPointF(cx - r * 0.85, cy), QPointF(cx - r * 0.40, cy + r * 0.45)]))
        p.drawPolyline(QPolygonF([QPointF(cx + r * 0.40, cy - r * 0.45), QPointF(cx + r * 0.85, cy), QPointF(cx + r * 0.40, cy + r * 0.45)]))
    elif kind == "move":
        p.drawRoundedRect(QRectF(cx - r * 0.85, cy - r * 0.55, r * 1.15, r * 1.15), 1.4, 1.4)
        p.drawLine(QPointF(cx + r * 0.05, cy), QPointF(cx + r * 0.88, cy))
        p.drawPolyline(QPolygonF([QPointF(cx + r * 0.50, cy - r * 0.40), QPointF(cx + r * 0.88, cy), QPointF(cx + r * 0.50, cy + r * 0.40)]))
    elif kind == "undo":
        p.drawArc(QRectF(cx - r * 0.65, cy - r * 0.42, r * 1.4, r * 1.2), -20 * 16, 200 * 16)
        p.drawPolyline(QPolygonF([QPointF(cx - r * 0.82, cy - r * 0.45), QPointF(cx - r * 0.62, cy + r * 0.15), QPointF(cx - r * 0.08, cy - r * 0.12)]))
    elif kind == "compact":
        for dy in (-0.52, 0.0, 0.52):
            p.drawLine(QPointF(cx - r * 0.82, cy + r * dy), QPointF(cx + r * 0.82, cy + r * dy))
    elif kind == "copy":
        p.drawRoundedRect(QRectF(cx - r * 0.30, cy - r * 0.82, r * 1.12, r * 1.25), 1.4, 1.4)
        p.drawPolyline(QPolygonF([
            QPointF(cx - r * 0.30, cy - r * 0.38),
            QPointF(cx - r * 0.82, cy - r * 0.38),
            QPointF(cx - r * 0.82, cy + r * 0.84),
            QPointF(cx + r * 0.35, cy + r * 0.84),
            QPointF(cx + r * 0.35, cy + r * 0.45),
        ]))
    elif kind == "hub":
        p.drawRoundedRect(QRectF(cx - r * 0.85, cy - r * 0.85, r * 0.72, r * 0.72), 1.2, 1.2)
        p.drawRoundedRect(QRectF(cx + r * 0.13, cy - r * 0.85, r * 0.72, r * 0.72), 1.2, 1.2)
        p.drawRoundedRect(QRectF(cx - r * 0.85, cy + r * 0.13, r * 0.72, r * 0.72), 1.2, 1.2)
        p.drawRoundedRect(QRectF(cx + r * 0.13, cy + r * 0.13, r * 0.72, r * 0.72), 1.2, 1.2)
    elif kind == "zoom_in":
        p.drawEllipse(QPointF(cx - r * 0.15, cy - r * 0.15), r * 0.62, r * 0.62)
        p.drawLine(QPointF(cx + r * 0.30, cy + r * 0.30), QPointF(cx + r * 0.82, cy + r * 0.82))
        p.drawLine(QPointF(cx - r * 0.42, cy - r * 0.15), QPointF(cx + r * 0.12, cy - r * 0.15))
        p.drawLine(QPointF(cx - r * 0.15, cy - r * 0.42), QPointF(cx - r * 0.15, cy + r * 0.12))
    elif kind == "zoom_out":
        p.drawEllipse(QPointF(cx - r * 0.15, cy - r * 0.15), r * 0.62, r * 0.62)
        p.drawLine(QPointF(cx + r * 0.30, cy + r * 0.30), QPointF(cx + r * 0.82, cy + r * 0.82))
        p.drawLine(QPointF(cx - r * 0.42, cy - r * 0.15), QPointF(cx + r * 0.12, cy - r * 0.15))
    elif kind == "rotate":
        p.drawArc(QRectF(cx - r * 0.72, cy - r * 0.72, r * 1.44, r * 1.44), 35 * 16, 260 * 16)
        p.drawPolyline(QPolygonF([
            QPointF(cx + r * 0.25, cy - r * 0.85),
            QPointF(cx + r * 0.78, cy - r * 0.55),
            QPointF(cx + r * 0.38, cy - r * 0.15),
        ]))
    elif kind == "duplicates":
        p.drawRoundedRect(QRectF(cx - r * 0.85, cy - r * 0.68, r * 1.05, r * 1.05), 1.3, 1.3)
        p.drawRoundedRect(QRectF(cx - r * 0.20, cy - r * 0.35, r * 1.05, r * 1.05), 1.3, 1.3)
    elif kind == "cheatsheet":
        p.drawRoundedRect(QRectF(cx - r * 0.75, cy - r * 0.88, r * 1.50, r * 1.76), 1.5, 1.5)
        for dy in (-0.38, 0.0, 0.38):
            p.drawLine(QPointF(cx - r * 0.42, cy + r * dy), QPointF(cx + r * 0.42, cy + r * dy))
    elif kind == "jump":
        p.drawEllipse(QPointF(cx - r * 0.16, cy - r * 0.16), r * 0.62, r * 0.62)
        p.drawLine(QPointF(cx + r * 0.30, cy + r * 0.30), QPointF(cx + r * 0.86, cy + r * 0.86))
    elif kind == "study":
        p.drawPolygon(QPolygonF([
            QPointF(cx, cy - r * 0.75),
            QPointF(cx + r * 0.90, cy - r * 0.28),
            QPointF(cx, cy + r * 0.18),
            QPointF(cx - r * 0.90, cy - r * 0.28),
        ]))
        p.drawPolyline(QPolygonF([
            QPointF(cx - r * 0.52, cy - r * 0.02),
            QPointF(cx - r * 0.52, cy + r * 0.52),
            QPointF(cx, cy + r * 0.78),
            QPointF(cx + r * 0.52, cy + r * 0.52),
            QPointF(cx + r * 0.52, cy - r * 0.02),
        ]))
    elif kind == "pen":
        # Stylized diagonal stylus nib + baseline rule
        p.drawPolygon(QPolygonF([
            QPointF(cx + r * 0.48, cy - r * 0.82),
            QPointF(cx + r * 0.82, cy - r * 0.48),
            QPointF(cx - r * 0.34, cy + r * 0.68),
            QPointF(cx - r * 0.80, cy + r * 0.80),
            QPointF(cx - r * 0.68, cy + r * 0.34),
        ]))
        p.drawLine(QPointF(cx + r * 0.22, cy - r * 0.56), QPointF(cx + r * 0.56, cy - r * 0.22))
    p.restore()


# ---------------------------------------------------------------------------
# 1. Iconic Persona 3 Reload Top-Right Date / Time-of-Day / Moon Phase HUD
# ---------------------------------------------------------------------------
class P3RDateMoonHud(QWidget):
    """Live Persona 3 Reload Date, Weekday, Time-of-Day & Moon Phase HUD widget."""

    clicked = pyqtSignal()

    def __init__(self, scale: float = 1.0, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scale = max(0.75, min(1.5, float(scale)))
        self._hover = Spring(0.0, 320.0)
        self._ticker = FrameTicker(self._frame, self)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Persona 3 Reload Calendar & Moon Phase HUD (click for water ripple)")
        self._clock = QTimer(self)
        self._clock.setInterval(60_000)
        self._clock.timeout.connect(self.update)
        self._clock.start()
        self.set_scale(self._scale)

    def set_scale(self, scale: float) -> None:
        self._scale = max(0.75, min(1.5, float(scale)))
        self.setFixedSize(sp(176, self._scale, 136), sp(42, self._scale, 34))
        self.update()

    def stop_timers(self) -> None:
        self._clock.stop()
        self._ticker.stop()

    def enterEvent(self, e) -> None:
        self._hover.target = 1.0
        self._ticker.start()
        audio_manager.play_sfx("hover")
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._hover.target = 0.0
        self._ticker.start()
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            audio_manager.play_sfx("notify")
            self.clicked.emit()
        super().mousePressEvent(e)

    def _frame(self, dt: float) -> bool:
        moving = self._hover.step(dt)
        self.update()
        return moving

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        w, h = float(self.width()), float(self.height())
        sc = self._scale
        hov = clamp(self._hover.value)

        now_local = datetime.now()
        cycle, phase_lbl, _ = compute_moon_phase()
        period = p3r_time_period(now_local)
        dark_hour = period == "DARK HOUR"
        day_str = now_local.strftime("%m/%d")
        wk_str = now_local.strftime("%a").upper()
        is_sun = now_local.weekday() == 6

        skew = 10.0 * sc
        outer = QPolygonF([
            QPointF(skew, 1.0),
            QPointF(w - 1.0, 1.0),
            QPointF(w - 1.0 - skew * 0.55, h - 1.0),
            QPointF(1.0, h - 1.0),
        ])

        # Deep cerulean translucent HUD backdrop
        bg = QLinearGradient(0, 0, w, h)
        bg.setColorAt(0.0, QColor(5, 22, 66, 232))
        bg.setColorAt(1.0, QColor(11, 46, 118, 228))
        p.setPen(QPen(C_MINT if dark_hour else lerp_color(C_CYAN, C_WHITE, hov * 0.8), 1.4))
        p.setBrush(bg)
        p.drawPolygon(outer)

        # Pure WHITE slanted date badge on left (signature P3R calendar contrast!)
        date_w = w * 0.44
        date_poly = QPolygonF([
            QPointF(skew, 1.0),
            QPointF(skew + date_w, 1.0),
            QPointF(date_w + 1.0, h - 1.0),
            QPointF(1.0, h - 1.0),
        ])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(C_WHITE)
        p.drawPolygon(date_poly)

        # Tiny P3R crimson accent wedge on top-left corner of date block
        p.setBrush(C_P3R_RED if not dark_hour else C_MINT)
        p.drawPolygon(QPolygonF([
            QPointF(skew, 1.0),
            QPointF(skew + 10.0 * sc, 1.0),
            QPointF(skew - 2.0 * sc, 11.0 * sc),
        ]))

        # Date + Weekday inside white skewed block
        p.setFont(p3r_italic_font(16, sc, heavy=True))
        p.setPen(C_NAVY)
        p.drawText(
            QRectF(skew * 0.55, 1.0, date_w * 0.68, h - 2.0),
            Qt.AlignmentFlag.AlignCenter.value,
            day_str,
        )

        # Weekday micro-badge
        wk_r = QRectF(skew * 0.45 + date_w * 0.63, h * 0.22, date_w * 0.34, h * 0.56)
        p.setBrush(C_P3R_RED if is_sun else C_NAVY)
        p.drawRoundedRect(wk_r, 2.0, 2.0)
        p.setFont(velvet_display_font(9.5, sc, bold=True, italic=True))
        p.setPen(C_WHITE)
        p.drawText(wk_r, Qt.AlignmentFlag.AlignCenter.value, wk_str)

        # Right side: Time-of-Day + Moon Phase disc
        rx = skew + date_w + 4.0 * sc
        moon_r = min(h * 0.29, 11.0 * sc)
        moon_cx = w - moon_r - 9.0 * sc
        moon_cy = h * 0.50
        _draw_moon_disc(p, moon_cx, moon_cy, moon_r, cycle, dark_hour=dark_hour)

        tw = max(24.0, moon_cx - moon_r - rx - 3.0 * sc)
        p.setFont(velvet_display_font(10, sc, bold=True, italic=True))
        p.setPen(C_MINT if dark_hour else C_ICE)
        p.drawText(
            QRectF(rx, 3.0 * sc, tw, h * 0.50),
            Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignLeft.value,
            period,
        )
        p.setFont(velvet_display_font(8.5, sc, bold=False, italic=True))
        p.setPen(C_SKY)
        p.drawText(
            QRectF(rx, h * 0.48, tw, h * 0.46),
            Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignLeft.value,
            phase_lbl,
        )
        p.end()


# ---------------------------------------------------------------------------
# 2. Animated Persona 3 Reload Moon & Glass-Shard Emblem (0% idle CPU)
# ---------------------------------------------------------------------------
class VelvetButterflyEmblem(QWidget):
    """Persona 3 Reload crescent-moon & electric-cyan glass-shard emblem with spring water-ripple."""

    clicked = pyqtSignal()

    def __init__(self, size: int = 38, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._size = max(22, int(size))
        self.setFixedSize(self._size, self._size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ripple = 0.0
        self._glow = Spring(0.25, 240.0)
        self._ticker = FrameTicker(self._frame, self)

    def set_emblem_size(self, size: int) -> None:
        self._size = max(22, int(size))
        self.setFixedSize(self._size, self._size)
        self.update()

    def trigger_flutter(self) -> None:
        self._ripple = 1.0
        self._glow.target = 1.0
        self._ticker.start()

    def enterEvent(self, e) -> None:
        self.trigger_flutter()
        audio_manager.play_sfx("hover")
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._glow.target = 0.25
        self._ticker.start()
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.trigger_flutter()
            audio_manager.play_sfx("select")
            self.clicked.emit()
        super().mousePressEvent(e)

    def _frame(self, dt: float) -> bool:
        moving = self._glow.step(dt)
        if self._ripple > 0.01:
            self._ripple = max(0.0, self._ripple - dt * 1.9)
            moving = True
        else:
            self._ripple = 0.0
        self.update()
        return moving

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        cx, cy = w * 0.5, h * 0.5
        s = min(w, h)
        g = clamp(self._glow.value)

        # Expanding water ripple ring on hover/click
        if self._ripple > 0.02:
            prog = 1.0 - self._ripple
            rr = s * (0.28 + 0.21 * prog)
            p.setPen(QPen(QColor(22, 207, 251, int(170 * self._ripple)), 1.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), rr, rr)

        # Sharp P3R slanted cerulean glass diamond badge
        r = s * 0.44
        diamond = QPolygonF([
            QPointF(cx + r * 0.14, cy - r),
            QPointF(cx + r, cy - r * 0.10),
            QPointF(cx - r * 0.14, cy + r),
            QPointF(cx - r, cy + r * 0.10),
        ])
        bg = QLinearGradient(cx - r, cy - r, cx + r, cy + r)
        bg.setColorAt(0.0, QColor("#0E4AE6"))
        bg.setColorAt(1.0, QColor("#041236"))
        p.setPen(QPen(lerp_color(C_NAVY, C_CYAN, 0.45 + 0.55 * g), max(1.4, s * 0.045)))
        p.setBrush(bg)
        p.drawPolygon(diamond)

        # Tiny signature P3R crimson accent triangle on bottom-right
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(C_P3R_RED)
        p.drawPolygon(QPolygonF([
            QPointF(cx + r * 0.24, cy + r * 0.20),
            QPointF(cx + r * 0.72, cy + r * 0.34),
            QPointF(cx + r * 0.34, cy + r * 0.72),
        ]))

        # Luminous electric-cyan & white slanted 'V' + crescent moon inside emblem
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(C_CYAN)
        p.drawPolygon(QPolygonF([
            QPointF(cx - r * 0.46, cy - r * 0.36),
            QPointF(cx - r * 0.20, cy - r * 0.36),
            QPointF(cx - r * 0.02, cy + r * 0.26),
            QPointF(cx + r * 0.28, cy - r * 0.36),
            QPointF(cx + r * 0.52, cy - r * 0.36),
            QPointF(cx + r * 0.04, cy + r * 0.52),
            QPointF(cx - r * 0.16, cy + r * 0.52),
        ]))
        # Crisp white glass shard highlight
        p.setBrush(C_WHITE)
        p.drawPolygon(QPolygonF([
            QPointF(cx - r * 0.40, cy - r * 0.32),
            QPointF(cx - r * 0.26, cy - r * 0.32),
            QPointF(cx - r * 0.14, cy + r * 0.12),
            QPointF(cx - r * 0.26, cy + r * 0.12),
        ]))
        p.end()


# ---------------------------------------------------------------------------
# 3. Persona 3 Reload Underwater Caustics + Skewed Pure-White Header Banner
# ---------------------------------------------------------------------------
class VelvetHeaderBanner(QWidget):
    """Persona 3 Reload header: oceanic caustics, rising bubbles, pure-white skewed left block & cyan/red shards."""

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
            self._pulse = max(0.0, self._pulse - dt * 2.1)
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

        # Deep Persona 3 Reload underwater cerulean-to-abyss gradient
        bg = QLinearGradient(0, 0, w, h)
        bg.setColorAt(0.0, QColor("#041642"))
        bg.setColorAt(0.45, QColor("#0A2D78"))
        bg.setColorAt(0.82, QColor("#061E56"))
        bg.setColorAt(1.0, QColor("#031030"))
        p.fillRect(self.rect(), bg)

        # Translucent underwater caustic diagonal glass shards across right side
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(22, 207, 251, 20))
        p.drawPolygon(QPolygonF([
            QPointF(w * 0.28, 0),
            QPointF(w * 0.44, 0),
            QPointF(w * 0.36, h),
            QPointF(w * 0.22, h),
        ]))
        p.setBrush(QColor(125, 230, 253, 15))
        p.drawPolygon(QPolygonF([
            QPointF(w * 0.62, 0),
            QPointF(w * 0.72, 0),
            QPointF(w * 0.65, h),
            QPointF(w * 0.56, h),
        ]))
        # Subtle water ripple arcs + delicate underwater bubbles
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(125, 230, 253, 34), 1.1))
        for bx, by, br in (
            (w * 0.38, h * 0.32, 5.5),
            (w * 0.41, h * 0.68, 3.0),
            (w * 0.58, h * 0.26, 4.2),
            (w * 0.76, h * 0.72, 6.0),
            (w * 0.80, h * 0.30, 3.2),
        ):
            p.drawEllipse(QPointF(bx, by), br, br)

        # Iconic Persona 3 Reload PURE WHITE skewed left anchor polygon (for brand title!)
        slant = max(20.0, h * 0.42)
        cut = min(w * 0.32, self._banner_w + slant) * rev
        if cut > 36:
            p.setPen(Qt.PenStyle.NoPen)
            # Soft electric cyan backdrop shadow under white shard
            p.setBrush(C_CYAN)
            p.drawPolygon(QPolygonF([
                QPointF(0, 0),
                QPointF(cut + 8.0, 0),
                QPointF(cut + 8.0 - slant, h),
                QPointF(0, h),
            ]))
            # Crisp PURE WHITE main polygon
            p.setBrush(C_WHITE)
            p.drawPolygon(QPolygonF([
                QPointF(0, 0),
                QPointF(cut, 0),
                QPointF(cut - slant, h),
                QPointF(0, h),
            ]))
            # Razor-sharp P3R CRIMSON-RED accent shard next to cyan edge!
            r_off = 12.0
            rb = 4.2
            p.setBrush(C_P3R_RED)
            p.drawPolygon(QPolygonF([
                QPointF(cut + r_off, 0),
                QPointF(cut + r_off + rb, 0),
                QPointF(cut + r_off + rb - slant, h),
                QPointF(cut + r_off - slant, h),
            ]))
            # Thin ice-cyan trailing glass line
            c_off = r_off + rb + 4.5
            p.setBrush(QColor(119, 254, 252, 165))
            p.drawPolygon(QPolygonF([
                QPointF(cut + c_off, 0),
                QPointF(cut + c_off + 2.2, 0),
                QPointF(cut + c_off + 2.2 - slant, h),
                QPointF(cut + c_off - slant, h),
            ]))

        # Sweeping cyan water-caustic shimmer pulse on vault switch / sync / reveal
        if self._pulse > 0.01:
            prog = 1.0 - self._pulse
            fx = -60.0 + prog * (w + 150.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(119, 254, 252, int(78 * self._pulse)))
            p.drawPolygon(QPolygonF([
                QPointF(fx, 0),
                QPointF(fx + 62.0, 0),
                QPointF(fx + 34.0, h),
                QPointF(fx - 28.0, h),
            ]))

        # Signature P3R electric-cyan bottom hairline + crimson dash under white anchor
        p.setPen(pen(C_CYAN, 1.8))
        p.drawLine(QPointF(0, h - 1.0), QPointF(w, h - 1.0))
        if cut > 36:
            p.setPen(pen(C_P3R_RED, 2.4))
            p.drawLine(QPointF(cut - slant, h - 1.0), QPointF(cut - slant + 36.0, h - 1.0))
        p.end()


# ---------------------------------------------------------------------------
# 4. Persona 3 Reload Electric-Cyan Glass Shard Divider
# ---------------------------------------------------------------------------
class VelvetDivider(QWidget):
    """Thin Persona 3 Reload electric-cyan horizontal rule with slanted white glass shard."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(10)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, cy = float(self.width()), self.height() * 0.5
        grad = QLinearGradient(0, cy, w, cy)
        grad.setColorAt(0.0, QColor(22, 207, 251, 0))
        grad.setColorAt(0.28, QColor(22, 207, 251, 140))
        grad.setColorAt(0.5, QColor(255, 255, 255, 230))
        grad.setColorAt(0.72, QColor(22, 207, 251, 140))
        grad.setColorAt(1.0, QColor(22, 207, 251, 0))
        p.setPen(QPen(grad, 1.2))
        p.drawLine(QPointF(4, cy), QPointF(w - 4, cy))
        cx = w * 0.5
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(C_CYAN)
        p.drawPolygon(QPolygonF([
            QPointF(cx - 5.5, cy + 2.4),
            QPointF(cx + 2.5, cy - 2.6),
            QPointF(cx + 6.0, cy - 2.6),
            QPointF(cx - 2.0, cy + 2.4),
        ]))
        p.end()


# ---------------------------------------------------------------------------
# 5. VelvetFluidButton (Persona 3 Reload Skewed Glass Action Button + SFX)
# ---------------------------------------------------------------------------
class VelvetFluidButton(QPushButton):
    """Spring-animated Persona 3 Reload glass button with diagonal flash sweep & automatic UI SFX."""

    # variant -> (bg_idle, bg_hover, border_idle, border_hover, fg_fixed)
    VARIANTS = {
        "primary": (C_CYAN, C_AQUA, C_WHITE, C_WHITE, C_NAVY),
        "gold":    (C_WHITE, QColor("#DCF7FF"), C_CYAN, C_P3R_RED, C_NAVY),  # P3R pure-white accent!
        "soft":    (C_CARD, C_SURFACE, C_BORDER, C_CYAN, C_TEXT),
        "ghost":   (QColor(16, 55, 140, 0), C_SURFACE, QColor(0, 0, 0, 0), C_CYAN, C_TEXT),
        "morgana": (C_CRIMSON, C_CRIMSON_HI, C_WHITE, C_WHITE, C_WHITE),
        "danger":  (C_CRIMSON_BG, QColor("#5E1233"), C_P3R_RED, QColor("#FF6B88"), QColor("#FFA6B8")),
        "mint":    (C_MINT_BG, QColor("#0F4F5E"), C_MINT, C_ICE, C_ICE),
    }

    def __init__(
        self,
        text: str = "",
        variant: str = "soft",
        icon: str = "",
        display: bool = False,
        px: int = 12,
        radius: float = 3.5,
        scale: float = 1.0,
        sfx: str = "",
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
        if sfx:
            self._sfx = sfx
        elif icon in ("close", "reset") or text.strip().lower() in ("cancel", "close", "stop", "disconnect"):
            self._sfx = "cancel"
        else:
            self._sfx = "select"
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
            p3r_italic_font(fpx, self._scale, heavy=True)
            if self._display
            else velvet_display_font(fpx, self._scale, bold=True, italic=False)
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
            self._flash = 0.85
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
            audio_manager.play_sfx("hover")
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
            if self._sfx and self._sfx != "none":
                audio_manager.play_sfx(self._sfx)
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
            s = 1.0 - 0.045 * prs
            c = r.center()
            p.translate(c.x(), c.y() + 1.2 * prs)
            p.scale(s, s)
            p.translate(-c.x(), -c.y())
        if not self.isEnabled():
            p.setOpacity(0.38)

        # Crisp Persona 3 Reload angled corner polygon (subtle chamfered glass!)
        ch = min(6.0, r.height() * 0.22)
        poly = QPolygonF([
            QPointF(r.left() + ch, r.top()),
            QPointF(r.right(), r.top()),
            QPointF(r.right(), r.bottom() - ch),
            QPointF(r.right() - ch, r.bottom()),
            QPointF(r.left(), r.bottom()),
            QPointF(r.left(), r.top() + ch),
        ])
        clip = QPainterPath()
        clip.addPolygon(poly)
        clip.closeSubpath()

        if bg.alpha() > 20:
            grad = QLinearGradient(r.topLeft(), r.bottomRight())
            if self._variant == "primary":
                grad.setColorAt(0.0, lerp_color(QColor("#2CE1FF"), C_ICE, hov * 0.6))
                grad.setColorAt(1.0, lerp_color(QColor("#0EB8EC"), C_CYAN, hov * 0.6))
            elif self._variant == "gold":
                grad.setColorAt(0.0, C_WHITE)
                grad.setColorAt(1.0, lerp_color(QColor("#E3F9FF"), QColor("#C6F4FF"), hov))
            else:
                grad.setColorAt(0.0, bg.lighter(115))
                grad.setColorAt(1.0, bg.darker(110))
            p.fillPath(clip, grad)
        else:
            p.fillPath(clip, bg)

        if bg.alpha() > 20 or fl > 0.02:
            p.save()
            p.setClipPath(clip)
            p.setPen(Qt.PenStyle.NoPen)
            if bg.alpha() > 20:
                p.setBrush(QColor(255, 255, 255, 55 if self._variant in ("primary", "morgana") else 24))
                p.drawRect(QRectF(r.left(), r.top(), r.width(), 1.2))
                # Sweeping diagonal P3R glass shard gloss
                if self._variant in ("primary", "gold", "mint", "morgana", "danger"):
                    sx = r.left() + r.width() * (0.12 + 0.58 * hov)
                    sw = max(14.0, r.width() * 0.17)
                    gloss_c = QColor(22, 207, 251, int(34 + 34 * hov)) if self._variant == "gold" else QColor(255, 255, 255, int(28 + 30 * hov))
                    p.setBrush(gloss_c)
                    p.drawPolygon(QPolygonF([
                        QPointF(sx, r.top()),
                        QPointF(sx + sw, r.top()),
                        QPointF(sx + sw - 12.0, r.bottom()),
                        QPointF(sx - 12.0, r.bottom()),
                    ]))
                if self._variant == "gold":
                    # Iconic tiny P3R crimson cursor wedge on white accent buttons
                    p.setBrush(C_P3R_RED)
                    p.drawPolygon(QPolygonF([
                        QPointF(r.right(), r.bottom() - 10.0),
                        QPointF(r.right(), r.bottom()),
                        QPointF(r.right() - 11.0, r.bottom()),
                    ]))
                elif self._variant == "soft" and hov > 0.02:
                    bar_h = r.height() * (0.35 + 0.65 * hov)
                    p.setBrush(C_CYAN)
                    p.drawRect(QRectF(r.left(), r.center().y() - bar_h * 0.5, 3.6, bar_h))

            # Crisp P3R diagonal click-flash burst
            if fl > 0.01:
                prog = 1.0 - fl
                fx = r.left() - 18.0 + prog * (r.width() + 48.0)
                fw = max(18.0, r.width() * 0.25)
                p.setBrush(QColor(255, 255, 255, int(155 * fl)))
                p.drawPolygon(QPolygonF([
                    QPointF(fx, r.top()),
                    QPointF(fx + fw, r.top()),
                    QPointF(fx + fw - 14.0, r.bottom()),
                    QPointF(fx - 14.0, r.bottom()),
                ]))
            p.restore()

        if bd.alpha() > 4:
            p.setPen(QPen(bd, 1.5 if (hov > 0.3 or fl > 0.1 or self._variant in ("primary", "gold", "morgana")) else 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolygon(poly)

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
# 6. VelvetNavButton (Authentic Persona 3 Reload Pause-Menu Row + White/Red Cursor!)
# ---------------------------------------------------------------------------
class VelvetNavButton(QPushButton):
    """Authentic P3R Pause-Menu item: italicized cyan text -> skewed PURE WHITE + CRIMSON cursor on hover/active."""

    def __init__(
        self,
        label: str,
        icon: str = "",
        scale: float = 1.0,
        color_index: int = 0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(label, parent)
        self._label = label
        self._icon = icon
        self._color_index = int(color_index) % len(P3R_MENU_CYANS)
        self._count_text = ""
        self._scale = max(0.75, min(1.5, float(scale)))
        self._active = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._hover = Spring(0.0, 380.0)
        self._active_sp = Spring(0.0, 340.0)
        self._flash = 0.0
        self._ticker = FrameTicker(self._frame, self)
        self.set_scale(self._scale)

    def set_scale(self, scale: float) -> None:
        self._scale = max(0.75, min(1.5, float(scale)))
        self.setFixedHeight(sp(34, self._scale, 27))
        self.setFont(p3r_italic_font(15, self._scale, heavy=True))
        self.update()

    def set_count(self, count: int | None) -> None:
        self._count_text = "" if count is None else str(count)
        self.update()

    def set_active(self, on: bool) -> None:
        was = self._active
        self._active = bool(on)
        self._active_sp.target = 1.0 if on else 0.0
        if on and not was and self.isVisible():
            self._flash = 0.90
        self._ticker.start()

    def enterEvent(self, e) -> None:
        self._hover.target = 1.0
        self._ticker.start()
        audio_manager.play_sfx("hover")
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._hover.target = 0.0
        self._ticker.start()
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._flash = 1.0
            self._ticker.start()
            audio_manager.play_sfx("select")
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
        r = QRectF(self.rect()).adjusted(2.0, 1.5, -2.0, -1.5)
        sc = self._scale

        sel = max(act, hov * 0.85)
        skew = 10.0 * sc

        # Iconic Persona 3 Reload Cursor: crimson-red jagged triangle + pure WHITE skewed selector!
        red_poly = QPolygonF()
        if sel > 0.04:
            # 1. Secondary P3R CRIMSON-RED jagged triangle behind white bar (pulses slightly on click!)
            expand = 1.0 + 0.06 * fl
            red_poly = QPolygonF([
                QPointF(r.left() + 1.0, r.top() + 1.0),
                QPointF(r.left() + (26.0 + 10.0 * act) * sc * expand, r.top()),
                QPointF(r.left() + (16.0 + 6.0 * act) * sc * expand, r.bottom()),
                QPointF(r.left(), r.bottom() - 1.0),
            ])
            # 2. Pure WHITE skewed selector polygon (shifts & opens smoothly via spring!)
            w_end = r.left() + r.width() * (0.25 + 0.75 * sel)
            white_poly = QPolygonF([
                QPointF(r.left() + skew * 0.8, r.top() + 1.0),
                QPointF(w_end, r.top() + 1.0),
                QPointF(w_end - skew, r.bottom() - 1.0),
                QPointF(r.left(), r.bottom() - 1.0),
            ])
            p.setPen(Qt.PenStyle.NoPen)
            # Subtle red accent shadow protruding on right tail when active
            if act > 0.25:
                p.setBrush(QColor(255, 30, 66, int(230 * act)))
                p.drawPolygon(QPolygonF([
                    QPointF(w_end - 4.0 * sc, r.top() + 2.0),
                    QPointF(w_end + 5.0 * sc, r.top() + 4.0),
                    QPointF(w_end - skew + 3.0 * sc, r.bottom() - 1.0),
                    QPointF(w_end - skew - 4.0 * sc, r.bottom() - 1.0),
                ]))
            p.setBrush(QColor(255, 255, 255, int(250 * sel)))
            p.drawPolygon(white_poly)
            # Red left cursor arrow/triangle sitting cleanly at leading edge
            p.setBrush(QColor(255, 30, 66, int(245 * sel)))
            p.drawPolygon(red_poly)

            # Click diagonal cyan/white flash sweep
            if fl > 0.02:
                clip = QPainterPath()
                clip.addPolygon(white_poly)
                clip.closeSubpath()
                p.save()
                p.setClipPath(clip)
                prog = 1.0 - fl
                fx = r.left() - 14.0 + prog * (r.width() + 40.0)
                p.setBrush(QColor(22, 207, 251, int(150 * fl)))
                p.drawPolygon(QPolygonF([
                    QPointF(fx, r.top()),
                    QPointF(fx + 22.0, r.top()),
                    QPointF(fx + 10.0, r.bottom()),
                    QPointF(fx - 12.0, r.bottom()),
                ]))
                p.restore()

        # Icon + Slanted Italic P3R Text (shifts right slightly on active/hover!)
        on_white = sel > 0.48
        idle_cyan = P3R_MENU_CYANS[self._color_index]
        x = r.left() + (12.0 + 5.0 * sel) * sc
        if self._icon:
            ic = 13.5 * sc
            icon_col = C_WHITE if on_white and x < r.left() + 24.0 * sc else (C_NAVY if on_white else idle_cyan)
            draw_velvet_icon(p, self._icon, QRectF(x, r.center().y() - ic * 0.5, ic, ic), icon_col)
            x += ic + 7.5 * sc

        # Right count pill (high-contrast dark navy pill on white selector!)
        pill_w = 0.0
        if self._count_text:
            cf = p3r_italic_font(11, sc, heavy=True)
            cfm = QFontMetrics(cf)
            pw = max(22.0 * sc, cfm.horizontalAdvance(self._count_text) + 12.0 * sc)
            ph = 18.0 * sc
            pr = QRectF(r.right() - pw - 9.0 * sc, r.center().y() - ph * 0.5, pw, ph)
            p.setPen(QPen(C_CYAN if on_white else C_BORDER_HI, 1.0))
            p.setBrush(C_NAVY if on_white else QColor("#071F56"))
            p.drawRoundedRect(pr, 2.5, 2.5)
            p.setFont(cf)
            p.setPen(C_ICE if on_white else C_SKY)
            p.drawText(pr, Qt.AlignmentFlag.AlignCenter.value, self._count_text)
            pill_w = pw + 14.0 * sc

        p.setFont(self.font())
        tw = max(20.0, r.right() - x - pill_w - 4.0)
        elided = QFontMetrics(self.font()).elidedText(self._label.upper(), Qt.TextElideMode.ElideRight, int(tw))
        text_rect = QRectF(x, r.top(), tw, r.height())

        # Crisp dark ink on pure-white cursor, or luminous P3R cyan triad when idle
        p.setPen(C_NAVY if on_white else idle_cyan)
        p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignLeft.value, elided)

        # Signature P3R overlap trick: clip text to crimson triangle -> overlapping pixels turn vivid P3R red!
        if on_white and not red_poly.isEmpty():
            p.save()
            red_clip = QPainterPath()
            red_clip.addPolygon(red_poly)
            red_clip.closeSubpath()
            p.setClipPath(red_clip)
            p.setPen(C_WHITE)
            p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignLeft.value, elided)
            p.restore()

        p.end()


# ---------------------------------------------------------------------------
# 7. P3R CheckBox, ComboBox, SpinBox, DateTimeEdit (crisp vector cyan accents)
# ---------------------------------------------------------------------------
class VelvetCheckBox(QCheckBox):
    """Crisp Persona 3 Reload checkbox with electric-cyan fill, dark navy checkmark & word-wrap."""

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
        audio_manager.play_sfx("hover")
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            audio_manager.play_sfx("select")
        super().mousePressEvent(e)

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
            grad = QLinearGradient(box.topLeft(), box.bottomRight())
            grad.setColorAt(0.0, C_AQUA)
            grad.setColorAt(1.0, C_CYAN)
            p.setPen(QPen(C_WHITE, 1.5))
            p.setBrush(grad)
            p.drawRoundedRect(box, 2.5, 2.5)
            c = box.center()
            p.setPen(QPen(C_NAVY, 2.4 * sc, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawLine(QPointF(c.x() - 4.2 * sc, c.y() + 0.4 * sc), QPointF(c.x() - 1.1 * sc, c.y() + 3.5 * sc))
            p.drawLine(QPointF(c.x() - 1.1 * sc, c.y() + 3.5 * sc), QPointF(c.x() + 4.6 * sc, c.y() - 3.6 * sc))
        else:
            p.setPen(QPen(C_AQUA if self._hovered else C_BORDER_HI, 1.5))
            p.setBrush(C_SURFACE if self._hovered else C_RAIL)
            p.drawRoundedRect(box, 2.5, 2.5)
        p.setFont(self.font())
        p.setPen(C_TEXT if self.isEnabled() else C_MUTED)
        p.drawText(
            QRectF(tx, 0.0, max(10.0, self.width() - tx - 2.0), float(self.height())),
            Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignLeft.value | Qt.TextFlag.TextWordWrap.value,
            self.text().replace("&&", "&"),
        )
        p.end()


def _paint_p3r_chevrons(widget, dropdown: bool = False) -> None:
    p = QPainter(widget)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    enabled = widget.isEnabled()
    col = C_AQUA if enabled else C_MUTED
    if dropdown:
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
        _paint_p3r_chevrons(self, dropdown=True)


class VelvetSpinBox(QSpinBox):
    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        _paint_p3r_chevrons(self, dropdown=False)


class VelvetDateTimeEdit(QDateTimeEdit):
    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        _paint_p3r_chevrons(self, dropdown=self.calendarPopup())


# ---------------------------------------------------------------------------
# 8. VelvetKpiCard (Interactive Persona 3 Reload Angled Glass-Shard KPI Block)
# ---------------------------------------------------------------------------
class VelvetKpiCard(QFrame):
    """Interactive Persona 3 Reload angled glass-shard KPI card (full or sleek single-row compact mode)."""

    clicked = pyqtSignal()

    def __init__(
        self,
        title: str,
        accent_hex: str,
        tint_hex: str,
        hint: str = "",
        scale: float = 1.0,
        compact: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._scale = max(0.75, min(1.5, float(scale)))
        self._accent = QColor(accent_hex)
        self._accent_hex = accent_hex
        self._tint = QColor(tint_hex)
        self._hint = hint
        self._compact = bool(compact)
        self._active = False
        self._hover = Spring(0.0, 380.0)
        self._press = Spring(0.0, 640.0)
        self._flash = 0.0
        self._ticker = FrameTicker(self._frame, self)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        if self._compact:
            row = QHBoxLayout(self)
            row.setContentsMargins(sp(10, self._scale, 7), sp(4, self._scale, 3), sp(8, self._scale, 5), sp(4, self._scale, 3))
            row.setSpacing(sp(6, self._scale, 4))
            self._title_lbl = QLabel(title)
            self.val_lbl = QLabel("0")
            self.sub_lbl = QLabel("")
            self.sub_lbl.setVisible(False)
            self._hint_lbl = QLabel(hint)
            self._hint_lbl.setVisible(False)
            row.addWidget(self._title_lbl, 1)
            row.addWidget(self.val_lbl)
        else:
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
            f'color: #9AD3F5; font-family: "Barlow Condensed", sans-serif; font-style: italic; '
            f'font-size: {sp(10.5, sc, 8)}px; font-weight: 800; letter-spacing: 0.8px; background: transparent;'
        )
        self._hint_lbl.setStyleSheet(
            f'color: {self._accent_hex}; font-family: "Barlow Condensed", sans-serif; font-style: italic; '
            f'font-size: {sp(9.5, sc, 8)}px; font-weight: 900; background: transparent;'
        )
        val_px = 17 if self._compact else 20
        self.val_lbl.setStyleSheet(
            f'color: {self._accent_hex}; font-family: "Anton", "Barlow Condensed", sans-serif; '
            f'font-size: {sp(val_px, sc, 13)}px; background: transparent;'
        )
        self.sub_lbl.setStyleSheet(
            f'color: #7DB8E8; font-size: {sp(10, sc, 8)}px; background: transparent;'
        )

    def set_scale(self, scale: float) -> None:
        self._scale = max(0.75, min(1.5, float(scale)))
        self._apply_fonts()
        self.update()

    def set_value(self, value_text: str, sub_text: str = "") -> None:
        changed = self.val_lbl.text() != value_text
        self.val_lbl.setText(value_text)
        self.sub_lbl.setText(sub_text)
        if self._compact and sub_text:
            self.setToolTip(f"{self._title_lbl.text()}: {value_text} ({sub_text})")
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
        audio_manager.play_sfx("hover")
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
            audio_manager.play_sfx("select")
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

        ch = 7.0
        poly = QPolygonF([
            QPointF(r.left() + ch, r.top()),
            QPointF(r.right(), r.top()),
            QPointF(r.right(), r.bottom() - ch),
            QPointF(r.right() - ch, r.bottom()),
            QPointF(r.left(), r.bottom()),
            QPointF(r.left(), r.top() + ch),
        ])
        clip = QPainterPath()
        clip.addPolygon(poly)
        clip.closeSubpath()

        bg = QLinearGradient(r.topLeft(), r.bottomRight())
        t0 = self._tint.lighter(int(100 + 24 * hov + (16 if self._active else 0)))
        bg.setColorAt(0.0, t0)
        bg.setColorAt(0.65, QColor("#0E327E") if (hov > 0.2 or self._active) else QColor("#092460"))
        bg.setColorAt(1.0, QColor("#05163F"))
        p.fillPath(clip, bg)

        p.save()
        p.setClipPath(clip)
        p.setPen(Qt.PenStyle.NoPen)
        # Translucent diagonal P3R glass caustic shard inside card
        p.setBrush(QColor(22, 207, 251, int(14 + 18 * hov)))
        p.drawPolygon(QPolygonF([
            QPointF(r.right() - 48.0, r.top()),
            QPointF(r.right() - 12.0, r.top()),
            QPointF(r.right() - 34.0, r.bottom()),
            QPointF(r.right() - 70.0, r.bottom()),
        ]))
        # Left slanted accent stripe
        bar_w = 3.8 + 2.0 * max(hov, 1.0 if self._active else 0.0)
        p.setBrush(C_P3R_RED if self._active else self._accent)
        p.drawRect(QRectF(r.left(), r.top(), bar_w, r.height()))
        p.setBrush(QColor(255, 255, 255, int(22 + 28 * hov)))
        p.drawRect(QRectF(r.left(), r.top(), r.width(), 1.2))
        if fl > 0.01:
            prog = 1.0 - fl
            fx = r.left() - 20.0 + prog * (r.width() + 56.0)
            fw = max(22.0, r.width() * 0.28)
            fc = QColor(self._accent)
            fc.setAlpha(int(115 * fl))
            p.setBrush(fc)
            p.drawPolygon(QPolygonF([
                QPointF(fx, r.top()),
                QPointF(fx + fw, r.top()),
                QPointF(fx + fw - 16.0, r.bottom()),
                QPointF(fx - 16.0, r.bottom()),
            ]))
        p.restore()

        bd = lerp_color(C_BORDER, C_WHITE if self._active else self._accent, max(hov * 0.85, 0.92 if self._active else fl))
        p.setPen(QPen(bd, 1.5 if (self._active or hov > 0.2 or fl > 0.1) else 1.1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolygon(poly)
        p.end()


# ---------------------------------------------------------------------------
# 9. VelvetToastOverlay (Floating Skewed Pure-White & Cyan P3R Toast!)
# ---------------------------------------------------------------------------
class VelvetToastOverlay(QWidget):
    """Floating Persona 3 Reload skewed white + electric-cyan + crimson-notch toast notification."""

    TONES = {
        "ok":      (C_MINT,    C_NAVY,  "✓"),
        "velvet":  (C_CYAN,    C_NAVY,  "✦"),
        "gold":    (C_AQUA,    C_NAVY,  "★"),
        "warn":    (C_P3R_RED, C_WHITE, "!"),
        "morgana": (C_CRIMSON, C_WHITE, "★"),
        "err":     (C_P3R_RED, C_WHITE, "×"),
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
        if self.isVisible() and self._text:
            sc = self._scale
            par = self.parentWidget()
            max_w = max(240, (par.width() - 60) if par else 460)
            f = velvet_body_font(13, sc, bold=True)
            tw = QFontMetrics(f).horizontalAdvance(self._text)
            w = min(max_w, max(sp(175, sc, 134), tw + sp(72, sc, 54)))
            h = sp(38, sc, 28)
            self.setFixedSize(w + 10, h + 10)
            self._reposition()

    def show_toast(self, message: str, tone: str = "velvet", ms: int = 2400, quiet: bool = False) -> None:
        msg = (message or "").strip()
        if not msg:
            return
        self._text = msg
        self._tone = tone if tone in self.TONES else "velvet"
        if not quiet:
            if self._tone == "err":
                audio_manager.play_sfx("error")
            elif self._tone in ("ok", "gold", "morgana"):
                audio_manager.play_sfx("notify")
        sc = self._scale
        par = self.parentWidget()
        max_w = max(240, (par.width() - 60) if par else 460)
        f = velvet_body_font(13, sc, bold=True)
        tw = QFontMetrics(f).horizontalAdvance(msg)
        w = min(max_w, max(sp(175, sc, 134), tw + sp(72, sc, 54)))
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

        skew = 11.0 * sc
        r = QRectF(3.0, 2.0, self.width() - 10.0, self.height() - 10.0)
        poly = QPolygonF([
            QPointF(r.left() + skew, r.top()),
            QPointF(r.right(), r.top()),
            QPointF(r.right() - skew, r.bottom()),
            QPointF(r.left(), r.bottom()),
        ])

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(2, 11, 31, 170))
        p.drawPolygon(poly.translated(5.0, 5.0))
        p.setBrush(accent)
        p.drawPolygon(poly.translated(3.0, 3.0))
        # Pure WHITE P3R floating notification surface!
        p.setBrush(C_WHITE)
        p.drawPolygon(poly)

        clip = QPainterPath()
        clip.addPolygon(poly)
        clip.closeSubpath()
        badge_w = 30.0 * sc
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
        # Signature tiny P3R crimson diagonal razor slash
        p.setBrush(C_P3R_RED)
        p.drawPolygon(QPolygonF([
            QPointF(r.left() + skew + badge_w + 2.0, r.top()),
            QPointF(r.left() + skew + badge_w + 5.5, r.top()),
            QPointF(r.left() + badge_w + 5.5, r.bottom()),
            QPointF(r.left() + badge_w + 2.0, r.bottom()),
        ]))
        p.restore()

        p.setPen(pen(C_CYAN if self._tone != "err" else C_P3R_RED, 1.7))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolygon(poly)

        p.setFont(velvet_anton_font(14, sc))
        p.setPen(ic_fg)
        p.drawText(QRectF(r.left() + skew * 0.45, r.top(), badge_w, r.height()),
                   Qt.AlignmentFlag.AlignCenter.value, glyph)

        f = velvet_body_font(13, sc, bold=True)
        p.setFont(f)
        p.setPen(C_NAVY)
        tx = r.left() + skew + badge_w + 11.0 * sc
        tw = max(40.0, r.right() - tx - skew - 4.0 * sc)
        elided = QFontMetrics(f).elidedText(self._text, Qt.TextElideMode.ElideRight, int(tw))
        p.drawText(QRectF(tx, r.top(), tw, r.height()),
                   Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignLeft.value, elided)
        p.end()


# ---------------------------------------------------------------------------
# 10. VelvetSparkleOverlay (0%-CPU-when-idle P3R Glass Shards, Bubbles & Ripples!)
# ---------------------------------------------------------------------------
@dataclass
class _P3RParticle:
    kind: str  # "shard" | "bubble" | "ring"
    x: float
    y: float
    vx: float
    vy: float
    size: float
    life: float = 0.0
    max_life: float = 1.0
    rot: float = 0.0
    vrot: float = 0.0
    color: QColor = field(default_factory=lambda: QColor(C_CYAN))


class VelvetSparkleOverlay(QWidget):
    """Click-through Persona 3 Reload glass-shard, rising-bubble & double-ripple burst (0% idle CPU)."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._particles: list[_P3RParticle] = []
        self._ticker = FrameTicker(self._frame, self)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.hide()

    def burst(self, x: float | None = None, y: float | None = None, *, tone: str = "velvet", count: int = 14) -> None:
        par = self.parentWidget()
        if par is None:
            return
        self.setGeometry(par.rect())
        cx = float(par.width() * 0.5) if x is None else float(x)
        cy = float(par.height() * 0.45) if y is None else float(y)
        palette = (
            (C_CYAN, C_AQUA, C_WHITE, C_ICE, C_P3R_RED)
            if tone != "morgana"
            else (C_P3R_RED, C_WHITE, C_CYAN, C_P3R_RED_SOFT)
        )
        # Signature P3R expanding double-circle water ripple!
        self._particles.append(_P3RParticle(
            kind="ring", x=cx, y=cy, vx=0.0, vy=0.0, size=14.0,
            max_life=0.60, color=QColor(palette[0]),
        ))
        self._particles.append(_P3RParticle(
            kind="ring", x=cx, y=cy, vx=0.0, vy=0.0, size=6.0,
            max_life=0.78, color=QColor(C_WHITE),
        ))
        # Rising translucent underwater bubbles
        for _ in range(5):
            self._particles.append(_P3RParticle(
                kind="bubble",
                x=cx + random.uniform(-24.0, 24.0),
                y=cy + random.uniform(-10.0, 14.0),
                vx=random.uniform(-24.0, 24.0),
                vy=random.uniform(-110.0, -55.0),
                size=random.uniform(4.5, 9.5),
                max_life=random.uniform(0.75, 1.25),
                color=QColor(C_ICE),
            ))
        # Crisp angular P3R translucent glass shards
        for _ in range(min(18, count)):
            ang = random.uniform(0.0, math.tau)
            spd = random.uniform(55.0, 170.0)
            self._particles.append(_P3RParticle(
                kind="shard", x=cx, y=cy,
                vx=math.cos(ang) * spd, vy=math.sin(ang) * spd - 12.0,
                size=random.uniform(7.0, 14.0), max_life=random.uniform(0.55, 1.05),
                rot=random.uniform(0.0, 360.0), vrot=random.uniform(-220.0, 220.0),
                color=QColor(random.choice(palette)),
            ))
        if len(self._particles) > 68:
            self._particles = self._particles[-68:]
        self.show()
        self.raise_()
        self._ticker.start()

    def stop_all(self) -> None:
        self._ticker.stop()
        self._particles.clear()
        self.hide()

    def _frame(self, dt: float) -> bool:
        alive: list[_P3RParticle] = []
        for pt in self._particles:
            pt.life += dt
            if pt.life >= pt.max_life:
                continue
            if pt.kind == "bubble":
                pt.vx *= max(0.0, 1.0 - 1.2 * dt)
                pt.x += (pt.vx + math.sin(pt.life * 9.0) * 16.0) * dt
                pt.y += pt.vy * dt
            else:
                pt.vx *= max(0.0, 1.0 - 2.2 * dt)
                pt.vy *= max(0.0, 1.0 - 2.0 * dt)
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
                rad = pt.size + prog * 76.0
                p.setPen(QPen(pt.color, max(1.0, 2.8 * (1.0 - prog))))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(pt.x, pt.y), rad, rad)
            elif pt.kind == "bubble":
                p.setPen(QPen(C_WHITE, 1.2))
                p.setBrush(QColor(119, 254, 252, 55))
                p.drawEllipse(QPointF(pt.x, pt.y), pt.size, pt.size)
                # Specular water-bubble glint
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(C_WHITE)
                p.drawEllipse(QPointF(pt.x - pt.size * 0.32, pt.y - pt.size * 0.32), pt.size * 0.22, pt.size * 0.22)
            else:
                p.translate(pt.x, pt.y)
                p.rotate(pt.rot)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(pt.color)
                sz = pt.size * (1.0 - 0.35 * prog)
                p.drawPolygon(shard_polygon(0.0, 0.0, sz * 1.35, sz * 0.65))
            p.restore()
        p.end()


# ---------------------------------------------------------------------------
# 11a. P3RBreadcrumbBar (Interactive Persona 3 Reload Folder Breadcrumb Strip)
# ---------------------------------------------------------------------------
class P3RBreadcrumbBar(QWidget):
    """Clickable Persona 3 Reload folder breadcrumb navigation bar (`←` `↑` `VAULT › Sem 3 › JarKom`)."""

    folder_clicked = pyqtSignal(str)
    back_clicked = pyqtSignal()
    up_clicked = pyqtSignal()

    def __init__(self, scale: float = 1.0, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scale = max(0.75, min(1.5, float(scale)))
        self._root_label = "VAULT"
        self._segments: list[tuple[str, str]] = [("", "VAULT")]
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(4)

        self.btn_back = VelvetFluidButton("", variant="soft", icon="back", scale=self._scale)
        self.btn_back.setToolTip("Back to previous view")
        self.btn_back.clicked.connect(self.back_clicked.emit)
        self.btn_up = VelvetFluidButton("", variant="soft", icon="up", scale=self._scale)
        self.btn_up.setToolTip("Up to parent folder")
        self.btn_up.clicked.connect(self.up_clicked.emit)
        self._lay.addWidget(self.btn_back)
        self._lay.addWidget(self.btn_up)

        self._crumbs_host = QFrame()
        self._crumbs_host.setObjectName("breadcrumbStrip")
        self._crumbs_lay = QHBoxLayout(self._crumbs_host)
        self._crumbs_lay.setContentsMargins(5, 2, 5, 2)
        self._crumbs_lay.setSpacing(4)
        self._lay.addWidget(self._crumbs_host, 1)
        self._crumb_btns: list[QPushButton] = []
        self._apply_btn_sizes()
        self.set_path("", root_label="VAULT")

    def _apply_btn_sizes(self) -> None:
        sz = sp(26, self._scale, 22)
        self.btn_back.setFixedSize(sz, sz)
        self.btn_up.setFixedSize(sz, sz)
        self.btn_back.set_scale(self._scale)
        self.btn_up.set_scale(self._scale)

    def set_scale(self, scale: float) -> None:
        self._scale = max(0.75, min(1.5, float(scale)))
        self._apply_btn_sizes()

    def set_nav_enabled(self, *, can_back: bool, can_up: bool) -> None:
        self.btn_back.setEnabled(bool(can_back))
        self.btn_up.setEnabled(bool(can_up))

    def set_path(self, rel_folder: str = "", *, root_label: str = "VAULT", context_label: str = "") -> None:
        self._root_label = root_label or "VAULT"
        while self._crumbs_lay.count():
            it = self._crumbs_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._crumb_btns.clear()

        parts = [p for p in (rel_folder or "").strip("/").split("/") if p]
        crumbs: list[tuple[str, str]] = [("", self._root_label)]
        acc = ""
        for p in parts:
            acc = f"{acc}/{p}" if acc else p
            crumbs.append((acc, p))

        # Keep last 3 segments visible cleanly so long deep paths never clip
        if len(crumbs) > 4:
            crumbs = [crumbs[0], ("", "…"), *crumbs[-2:]]

        for idx, (target_rel, label) in enumerate(crumbs):
            if idx > 0:
                sep = QLabel("›")
                sep.setStyleSheet("color: #16CFFB; font-weight: bold; background: transparent;")
                self._crumbs_lay.addWidget(sep)
            if label == "…":
                dots = QLabel("…")
                dots.setObjectName("muted")
                self._crumbs_lay.addWidget(dots)
                continue
            b = QPushButton(label)
            b.setObjectName("pillBtn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            is_last = (idx == len(crumbs) - 1) and not context_label
            b.setProperty("active", "true" if is_last else "false")
            b.clicked.connect(lambda _=False, r=target_rel: (audio_manager.play_sfx("select"), self.folder_clicked.emit(r)))
            self._crumbs_lay.addWidget(b)
            self._crumb_btns.append(b)

        if context_label:
            sep = QLabel("›")
            sep.setStyleSheet("color: #FF1E42; font-weight: bold; background: transparent;")
            self._crumbs_lay.addWidget(sep)
            ctx = QLabel(context_label)
            ctx.setObjectName("badgeCobalt")
            self._crumbs_lay.addWidget(ctx)

        self._crumbs_lay.addStretch(1)


# ---------------------------------------------------------------------------
# 11b. VelvetFileCardDelegate (P3R Group Headers + Folder Tiles + Compact/Card File Rows!)
# ---------------------------------------------------------------------------
class VelvetFileCardDelegate(QStyledItemDelegate):
    """Persona 3 Reload explorer renderer: group banners, clickable folder tiles & compact/card file rows."""

    KIND_COLORS_DARK = {
        "note":   (QColor("#0D3E8F"), C_ICE,             "MD"),
        "pdf":    (QColor("#5C122B"), QColor("#FF8BA5"), "PDF"),
        "office": (QColor("#09414A"), C_MINT,            "DOC"),
        "image":  (QColor("#103B78"), C_SKY,             "IMG"),
        "code":   (QColor("#0D3A6B"), C_AQUA,            "CODE"),
    }
    KIND_COLORS_SEL = {
        "note":   (C_NAVY,            C_ICE,             "MD"),
        "pdf":    (C_P3R_RED,         C_WHITE,           "PDF"),
        "office": (QColor("#0B4F4A"), C_WHITE,           "DOC"),
        "image":  (QColor("#0D3B8E"), C_WHITE,           "IMG"),
        "code":   (QColor("#0A2E66"), C_AQUA,            "CODE"),
    }

    def __init__(self, view: QListWidget, scale: float = 1.0, compact: bool = True) -> None:
        super().__init__(view)
        self._sc = 1.0
        self._compact = bool(compact)
        self.set_scale(scale)

    def set_compact(self, compact: bool) -> None:
        self._compact = bool(compact)

    def set_scale(self, scale: float) -> None:
        self._sc = max(0.75, min(1.5, float(scale)))
        self._title_font = velvet_body_font(13.5, self._sc, bold=True)
        self._sub_font = velvet_body_font(11.0, self._sc, bold=False)
        self._chip_font = p3r_italic_font(10.0, self._sc, heavy=True)
        self._group_font = p3r_italic_font(12.5, self._sc, heavy=True)
        self._date_font = velvet_body_font(10.0, self._sc, bold=False)

    def sizeHint(self, option, index) -> QSize:
        kind = index.data(ROLE_ROW_KIND) or "file"
        if kind == "group":
            return QSize(220, sp(29, self._sc, 24))
        if kind == "folder":
            return QSize(220, sp(38, self._sc, 31))
        item = index.data(ROLE_ITEM_DICT)
        has_snip = bool(isinstance(item, dict) and item.get("snippet"))
        if self._compact:
            h = sp(64 if has_snip else 48, self._sc, 40)
        else:
            h = sp(96 if has_snip else 80, self._sc, 66)
        return QSize(220, h)

    def _paint_group_header(self, painter: QPainter, option, item: dict) -> None:
        sc = self._sc
        r = QRectF(option.rect).adjusted(2, 4, -4, -2)
        title = str(item.get("title") or "").upper()
        count_txt = str(item.get("count") or "")
        is_warn = bool(item.get("warn"))
        accent = C_P3R_RED if is_warn else C_CYAN

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        # Subtle slanted P3R section bar
        bg = QLinearGradient(r.topLeft(), r.topRight())
        bg.setColorAt(0.0, QColor(255, 30, 66, 52) if is_warn else QColor(22, 207, 251, 40))
        bg.setColorAt(0.75, QColor(9, 34, 92, 120))
        bg.setColorAt(1.0, QColor(9, 34, 92, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRect(r)

        # Sharp slanted left P3R wedge
        painter.setBrush(accent)
        painter.drawPolygon(QPolygonF([
            QPointF(r.left(), r.top()),
            QPointF(r.left() + 8.0 * sc, r.top()),
            QPointF(r.left() + 4.0 * sc, r.bottom()),
            QPointF(r.left(), r.bottom()),
        ]))

        # Bottom thin glowing rule
        painter.setPen(QPen(QColor(255, 30, 66, 120) if is_warn else QColor(22, 207, 251, 115), 1.1))
        painter.drawLine(QPointF(r.left(), r.bottom()), QPointF(r.right(), r.bottom()))

        # Section title
        tx = r.left() + 14.0 * sc
        painter.setFont(self._group_font)
        painter.setPen(C_WHITE if is_warn else C_ICE)
        fm = QFontMetrics(self._group_font)
        pill_w = 34.0 * sc if count_txt else 0.0
        tw = max(40.0, r.right() - tx - pill_w - 8.0 * sc)
        painter.drawText(
            QRectF(tx, r.top(), tw, r.height()),
            Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignLeft.value,
            fm.elidedText(title, Qt.TextElideMode.ElideRight, int(tw)),
        )

        # Right count badge
        if count_txt:
            cfm = QFontMetrics(self._chip_font)
            pw = max(24.0 * sc, cfm.horizontalAdvance(count_txt) + 12.0 * sc)
            ph = 17.0 * sc
            pr = QRectF(r.right() - pw - 4.0 * sc, r.center().y() - ph * 0.5, pw, ph)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(C_P3R_RED if is_warn else C_NAVY)
            painter.drawRoundedRect(pr, 2.5, 2.5)
            painter.setPen(QPen(accent, 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(pr, 2.5, 2.5)
            painter.setFont(self._chip_font)
            painter.setPen(C_WHITE if is_warn else C_ICE)
            painter.drawText(pr, Qt.AlignmentFlag.AlignCenter.value, count_txt)

        painter.restore()

    def _paint_folder_row(self, painter: QPainter, option, item: dict) -> None:
        sc = self._sc
        card = QRectF(option.rect).adjusted(3, 2, -5, -2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        ch = 6.0
        poly = QPolygonF([
            QPointF(card.left() + ch, card.top()),
            QPointF(card.right(), card.top()),
            QPointF(card.right(), card.bottom() - ch),
            QPointF(card.right() - ch, card.bottom()),
            QPointF(card.left(), card.bottom()),
            QPointF(card.left(), card.top() + ch),
        ])
        bg = C_WHITE if selected else (QColor("#1445A8") if hovered else QColor("#0B2C74"))
        bd = C_P3R_RED if selected else (C_CYAN if hovered else C_BORDER_HI)
        painter.setBrush(bg)
        painter.setPen(QPen(bd, 1.4 if (selected or hovered) else 1.0))
        painter.drawPolygon(poly)

        # Left cyan/red folder tab stripe
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(C_P3R_RED if selected else C_CYAN)
        painter.drawRect(QRectF(card.left() + 1.0, card.top() + 5.0, 3.6, card.height() - 10.0))

        x = card.left() + 12.0 * sc
        ic = 15.0 * sc
        draw_velvet_icon(painter, "folder", QRectF(x, card.center().y() - ic * 0.5, ic, ic), C_NAVY if selected else C_CYAN)
        x += ic + 8.0 * sc

        cnt = int(item.get("count") or 0)
        cnt_txt = f"{cnt} file{'s' if cnt != 1 else ''}  ›"
        cfm = QFontMetrics(self._chip_font)
        cw = cfm.horizontalAdvance(cnt_txt) + 12.0 * sc
        painter.setFont(self._chip_font)
        painter.setPen(QColor("#103A86") if selected else C_SKY)
        painter.drawText(
            QRectF(card.right() - cw - 8.0 * sc, card.top(), cw, card.height()),
            Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignRight.value,
            cnt_txt,
        )

        tw = max(40.0, card.right() - x - cw - 12.0 * sc)
        tfm = QFontMetrics(self._title_font)
        painter.setFont(self._title_font)
        painter.setPen(C_NAVY if selected else C_WHITE)
        name = str(item.get("name") or "")
        painter.drawText(
            QRectF(x, card.top(), tw, card.height()),
            Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignLeft.value,
            tfm.elidedText(name, Qt.TextElideMode.ElideRight, int(tw)),
        )
        painter.restore()

    def paint(self, painter: QPainter, option, index) -> None:
        item = index.data(ROLE_ITEM_DICT)
        if not isinstance(item, dict):
            super().paint(painter, option, index)
            return
        kind = index.data(ROLE_ROW_KIND) or "file"
        if kind == "group":
            self._paint_group_header(painter, option, item)
            return
        if kind == "folder":
            self._paint_folder_row(painter, option, item)
            return

        sc = self._sc
        r = QRectF(option.rect)
        card = r.adjusted(3, 2 if self._compact else 3, -5, -2 if self._compact else -3)
        pinned = bool(item.get("pinned"))
        is_admin = bool(item.get("is_admin"))
        is_messy = bool(item.get("is_messy"))
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        ch = 5.5 if self._compact else 7.0
        poly = QPolygonF([
            QPointF(card.left() + ch, card.top()),
            QPointF(card.right(), card.top()),
            QPointF(card.right(), card.bottom() - ch),
            QPointF(card.right() - ch, card.bottom()),
            QPointF(card.left(), card.bottom()),
            QPointF(card.left(), card.top() + ch),
        ])
        clip = QPainterPath()
        clip.addPolygon(poly)
        clip.closeSubpath()

        if selected:
            bg0, bg1, bd = C_WHITE, QColor("#DCF7FF"), C_CYAN
        elif hovered:
            bg0, bg1, bd = QColor("#123C96"), QColor("#0B276B"), C_CYAN
        else:
            bg0, bg1, bd = QColor("#0C2A6C"), QColor("#071B49"), C_BORDER

        grad = QLinearGradient(card.topLeft(), card.bottomRight())
        grad.setColorAt(0.0, bg0)
        grad.setColorAt(1.0, bg1)
        painter.fillPath(clip, grad)

        painter.save()
        painter.setClipPath(clip)
        painter.setPen(Qt.PenStyle.NoPen)

        if selected:
            painter.setBrush(QColor(22, 207, 251, 38))
            painter.drawPolygon(QPolygonF([
                QPointF(card.right() - 78.0, card.top()),
                QPointF(card.right() - 28.0, card.top()),
                QPointF(card.right() - 56.0, card.bottom()),
                QPointF(card.right() - 106.0, card.bottom()),
            ]))
            painter.setBrush(C_P3R_RED)
            painter.drawPolygon(QPolygonF([
                QPointF(card.left(), card.top()),
                QPointF(card.left() + 10.5 * sc, card.top()),
                QPointF(card.left() + 5.0 * sc, card.bottom()),
                QPointF(card.left(), card.bottom()),
            ]))
        elif pinned or hovered:
            painter.setBrush(C_AQUA if pinned else C_CYAN)
            painter.drawRect(QRectF(card.left(), card.top(), 3.6, card.height()))

        painter.setBrush(QColor(255, 255, 255, 32 if not selected else 140))
        painter.drawRect(QRectF(card.left() + 8, card.top() + 0.5, card.width() - 16, 1.0))
        painter.restore()

        painter.setPen(QPen(bd, 1.5 if selected else 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolygon(poly)

        # File kind pill badge (top-left)
        doc_kind = str(item.get("doc_kind") or "file")
        ext = str(item.get("ext") or "")
        kmap = self.KIND_COLORS_SEL if selected else self.KIND_COLORS_DARK
        k_bg, k_fg, k_lbl = kmap.get(
            doc_kind,
            (C_NAVY if selected else QColor("#12306E"), C_ICE if selected else C_SKY, ext.lstrip(".").upper()[:4] or "FILE"),
        )
        if doc_kind == "office" and ext:
            k_lbl = ext.lstrip(".").upper()[:4]

        x0 = card.left() + (14.0 if selected else 10.0) * sc
        top_y = card.top() + (5.0 if self._compact else 8.0) * sc
        cfm = QFontMetrics(self._chip_font)
        kw = max(28.0 * sc, cfm.horizontalAdvance(k_lbl) + 10.0 * sc)
        kh = (16.5 if self._compact else 18.0) * sc
        k_rect = QRectF(x0, top_y, kw, kh)
        painter.setBrush(k_bg)
        painter.setPen(QPen(k_fg if not selected else k_bg, 0.9))
        painter.drawRoundedRect(k_rect, 2.5, 2.5)
        painter.setFont(self._chip_font)
        painter.setPen(k_fg)
        painter.drawText(k_rect, Qt.AlignmentFlag.AlignCenter.value, k_lbl)

        # Compact right-side quick badge (Course/Admin/Loose) + Pin + Date
        date_txt = str(item.get("_date_str") or "")
        dfm = QFontMetrics(self._date_font)
        right_edge = card.right() - 8.0 * sc

        if pinned:
            draw_velvet_icon(
                painter, "pin",
                QRectF(right_edge - 14.0 * sc, top_y + 1.0, 14.0 * sc, 14.0 * sc),
                C_P3R_RED if selected else C_AQUA,
            )
            right_edge -= 18.0 * sc

        if self._compact:
            # Show study status pill (if mastered/reading) + 1 semantic pill on line 1 right side
            st = str(item.get("study_status") or "unread")
            if st in ("mastered", "reading"):
                st_lbl = "DONE" if st == "mastered" else "READ"
                st_bg = (QColor("#0B4F4A") if selected else C_MINT_BG) if st == "mastered" else (C_NAVY if selected else QColor("#0C3A78"))
                st_fg = (C_WHITE if selected else C_MINT) if st == "mastered" else (C_ICE if selected else C_AQUA)
                sw = cfm.horizontalAdvance(st_lbl) + 8.0 * sc
                sr = QRectF(right_edge - sw, top_y + 0.5, sw, kh - 1.0)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(st_bg)
                painter.drawRoundedRect(sr, 2.5, 2.5)
                painter.setFont(self._chip_font)
                painter.setPen(st_fg)
                painter.drawText(sr, Qt.AlignmentFlag.AlignCenter.value, st_lbl)
                right_edge -= sw + 5.0 * sc

            pill_lbl, p_bg, p_fg = "", None, None
            course = str(item.get("course") or "")
            roman = str(item.get("_roman") or "")
            if is_admin:
                pill_lbl, p_bg, p_fg = "ADMIN", (C_P3R_RED if selected else QColor("#4D0F28")), (C_WHITE if selected else QColor("#FF99B0"))
            elif is_messy:
                pill_lbl, p_bg, p_fg = "LOOSE", (C_P3R_RED if selected else QColor("#4A1426")), (C_WHITE if selected else QColor("#FFA0B4"))
            elif course:
                tag_txt = f"{roman}·{course.upper()}" if roman else course.upper()
                pill_lbl, p_bg, p_fg = tag_txt[:14], (C_NAVY if selected else QColor("#0E3C8F")), C_ICE
            if pill_lbl and p_bg is not None and p_fg is not None:
                pw = cfm.horizontalAdvance(pill_lbl) + 9.0 * sc
                pr = QRectF(right_edge - pw, top_y + 0.5, pw, kh - 1.0)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(p_bg)
                painter.drawRoundedRect(pr, 2.5, 2.5)
                painter.setFont(self._chip_font)
                painter.setPen(p_fg)
                painter.drawText(pr, Qt.AlignmentFlag.AlignCenter.value, pill_lbl)
                right_edge -= pw + 6.0 * sc

        # Title
        title_x = k_rect.right() + 7.0 * sc
        title_w = max(40.0, right_edge - title_x - 4.0 * sc)
        tfm = QFontMetrics(self._title_font)
        painter.setFont(self._title_font)
        painter.setPen(C_NAVY if selected else C_WHITE)
        title_txt = tfm.elidedText(str(item.get("name") or ""), Qt.TextElideMode.ElideRight, int(title_w))
        painter.drawText(
            QRectF(title_x, top_y - 1.0, title_w, kh + 2.0),
            Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignLeft.value,
            title_txt,
        )

        # Line 2: folder path + size (+ note indicator + right-aligned date in compact mode)
        sub_y = top_y + kh + (2.5 if self._compact else 4.0) * sc
        sfm = QFontMetrics(self._sub_font)
        painter.setFont(self._sub_font)
        loc = str(item.get("folder_rel") or "(Vault Root)")
        size_str = str(item.get("_size_str") or "")
        has_note = bool((item.get("custom_note") or "").strip())
        sub_parts = [loc]
        if size_str:
            sub_parts.append(size_str)
        if has_note:
            sub_parts.append("Note")
        sub_txt = "  ·  ".join(sub_parts)
        date_w = (dfm.horizontalAdvance(date_txt) + 10.0) if date_txt else 0.0
        painter.setPen(QColor("#113A82") if selected else C_SUB)
        max_sub_w = max(40.0, card.right() - x0 - (date_w + 10.0 * sc if self._compact else 10.0 * sc))
        painter.drawText(
            QPointF(x0, sub_y + sfm.ascent()),
            sfm.elidedText(sub_txt, Qt.TextElideMode.ElideRight, int(max_sub_w)),
        )
        if self._compact and date_txt:
            painter.setFont(self._date_font)
            painter.setPen(QColor("#1E4E96") if selected else C_MUTED)
            painter.drawText(
                QRectF(card.right() - date_w - 8.0 * sc, sub_y, date_w, sfm.height()),
                Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignRight.value,
                date_txt,
            )

        snip = str(item.get("snippet") or "").replace("\n", " ").strip()
        if snip:
            painter.setFont(self._sub_font)
            painter.setPen(QColor("#0A4A9E") if selected else C_ICE)
            painter.drawText(
                QPointF(x0, sub_y + sfm.height() + 2.0 + sfm.ascent()),
                sfm.elidedText(f"↳ {snip}", Qt.TextElideMode.ElideRight, int(max(40.0, card.right() - x0 - 10.0 * sc))),
            )

        if not self._compact:
            # Full Card Mode bottom chip strip
            ch_h = 16.5 * sc
            by = card.bottom() - ch_h - 6.0 * sc
            max_chip_x = card.right() - date_w - 8.0 * sc

            cx = x0
            chips: list[tuple[str, QColor, QColor]] = []
            st = str(item.get("study_status") or "unread")
            if st == "mastered":
                chips.append(("MASTERED", QColor("#0B4F4A") if selected else C_MINT_BG, C_WHITE if selected else C_MINT))
            elif st == "reading":
                chips.append(("READING", C_NAVY if selected else QColor("#0C3A78"), C_ICE if selected else C_AQUA))
            roman = str(item.get("_roman") or "")
            course = str(item.get("course") or "")
            if roman and course:
                chips.append((f"{roman} · {course.upper()}", C_NAVY if selected else QColor("#0E3C8F"), C_ICE))
            elif course:
                chips.append((course.upper(), C_NAVY if selected else QColor("#0E3C8F"), C_ICE))
            if is_admin:
                chips.append(("ADMIN", C_P3R_RED if selected else QColor("#4D0F28"), C_WHITE if selected else QColor("#FF99B0")))
            elif is_messy:
                chips.append(("LOOSE", C_P3R_RED if selected else QColor("#4A1426"), C_WHITE if selected else QColor("#FFA0B4")))
            if item.get("para_bucket"):
                chips.append((str(item["para_bucket"]).upper(), QColor("#154BB8") if selected else QColor("#12398A"), C_WHITE))
            tags = item.get("tags") or []
            if tags:
                chips.append((f"#{tags[0]}", QColor("#0C3575") if selected else QColor("#0B355C"), C_AQUA))
            if item.get("sync_status") == "synced":
                chips.append(("SYNCED", QColor("#0B4F4A") if selected else C_MINT_BG, C_WHITE if selected else C_MINT))

            painter.setFont(self._chip_font)
            for label, bg_c, fg_c in chips:
                cw = cfm.horizontalAdvance(label) + 10.0 * sc
                if cx + cw > max_chip_x:
                    break
                pill = QRectF(cx, by, cw, ch_h)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(bg_c)
                painter.drawRoundedRect(pill, 2.5, 2.5)
                painter.setPen(fg_c)
                painter.drawText(pill, Qt.AlignmentFlag.AlignCenter.value, label)
                cx = pill.right() + 4.5 * sc

            if date_txt:
                painter.setFont(self._date_font)
                painter.setPen(QColor("#1E4E96") if selected else C_MUTED)
                painter.drawText(
                    QRectF(cx, by, max(0.0, card.right() - cx - 8.0 * sc), ch_h),
                    Qt.AlignmentFlag.AlignVCenter.value | Qt.AlignmentFlag.AlignRight.value,
                    date_txt,
                )

        painter.restore()


# ---------------------------------------------------------------------------
# 12. VelvetWelcomeCanvas (Authentic Persona 3 Reload Underwater Sea-of-Souls Backdrop!)
# ---------------------------------------------------------------------------
class VelvetWelcomeCanvas(QWidget):
    """Paints Persona 3 Reload's iconic underwater caustics, rising bubbles, glass shards & moon orbit."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._reveal = Spring(1.0, 220.0)
        self._ticker = FrameTicker(self._frame, self)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._reveal.snap(0.20)
        self._reveal.target = 1.0
        self._ticker.start()

    def _frame(self, dt: float) -> bool:
        moving = self._reveal.step(dt)
        self.update()
        return moving

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        w, h = float(self.width()), float(self.height())
        cx, cy = w * 0.5, h * 0.5
        rev = clamp(self._reveal.value)

        # 1. P3R Underwater 3-stop ocean depth grading (light cyan-blue top -> deep abyss bottom)
        depth = QLinearGradient(0, 0, 0, h)
        depth.setColorAt(0.0, QColor(22, 130, 235, 72))
        depth.setColorAt(0.45, QColor(11, 56, 152, 42))
        depth.setColorAt(1.0, QColor(2, 11, 31, 110))
        p.fillRect(self.rect(), depth)

        # 2. Luminous underwater light shaft / caustic radial glow from top-center
        shaft = QRadialGradient(cx, h * 0.14, max(w, h) * 0.62)
        shaft.setColorAt(0.0, QColor(81, 238, 252, 62))
        shaft.setColorAt(0.45, QColor(22, 207, 251, 24))
        shaft.setColorAt(1.0, QColor(2, 11, 31, 0))
        p.fillRect(self.rect(), shaft)

        # 3. Layered translucent Persona 3 Reload diagonal glass shards
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(22, 207, 251, 22))
        p.drawPolygon(QPolygonF([
            QPointF(-20, h * 0.72),
            QPointF(w * 0.58, h * 0.08),
            QPointF(w * 0.70, h * 0.18),
            QPointF(w * 0.06, h * 0.94),
        ]))
        p.setBrush(QColor(255, 255, 255, 16))
        p.drawPolygon(QPolygonF([
            QPointF(w * 0.34, h),
            QPointF(w + 20, h * 0.30),
            QPointF(w + 20, h * 0.44),
            QPointF(w * 0.50, h),
        ]))

        # 4. Huge stylized Persona 3 Reload slanted watermark text behind card!
        p.save()
        p.setFont(p3r_italic_font(max(44, int(min(w, h) * 0.14)), 1.0, heavy=True))
        p.setPen(QColor(125, 230, 253, 18))
        p.drawText(QRectF(18, 12, w - 36, h * 0.32), Qt.AlignmentFlag.AlignLeft.value | Qt.AlignmentFlag.AlignTop.value, "VELVET // P3R")
        p.setPen(QColor(255, 255, 255, 13))
        p.drawText(QRectF(18, h * 0.70, w - 36, h * 0.28), Qt.AlignmentFlag.AlignRight.value | Qt.AlignmentFlag.AlignBottom.value, "RELOAD")
        p.restore()

        # 5. Expanding double-circle underwater ripple rings & subtle moon orbit
        rad = min(w, h) * 0.42 * (0.85 + 0.15 * rev)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(81, 238, 252, 46), 1.6))
        p.drawEllipse(QPointF(cx, cy), rad, rad)
        p.setPen(QPen(QColor(255, 255, 255, 28), 1.1))
        p.drawEllipse(QPointF(cx, cy), rad * 0.86, rad * 0.86)

        # 6. Delicate rising underwater bubbles around edges
        for bx, by, br in (
            (w * 0.11, h * 0.24, 10.0),
            (w * 0.15, h * 0.32, 5.0),
            (w * 0.12, h * 0.76, 8.0),
            (w * 0.87, h * 0.22, 12.0),
            (w * 0.84, h * 0.33, 5.5),
            (w * 0.89, h * 0.78, 9.0),
            (w * 0.82, h * 0.84, 4.5),
        ):
            p.setPen(QPen(QColor(119, 254, 252, 68), 1.3))
            p.setBrush(QColor(22, 207, 251, 20))
            p.drawEllipse(QPointF(bx, by), br, br)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 110))
            p.drawEllipse(QPointF(bx - br * 0.3, by - br * 0.3), br * 0.22, br * 0.22)
        p.end()


# ---------------------------------------------------------------------------
# 13. VelvetFluidDialog (Frameless Persona 3 Reload Camp-Menu Dialog + SFX!)
# ---------------------------------------------------------------------------
class VelvetFluidDialog(QDialog):
    """Frameless Persona 3 Reload dialog with pure-white skewed banner, cyan shadow, bubbles & open/close SFX."""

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

        # Integrated Persona 3 Reload pure-white skewed title bar
        hdr_w = QWidget()
        hdr_w.setFixedHeight(self._header_h)
        self.header_bar = QHBoxLayout(hdr_w)
        self.header_bar.setContentsMargins(sp(14, sc, 10), sp(6, sc, 4), sp(10, sc, 8), sp(6, sc, 4))
        self.header_bar.setSpacing(sp(9, sc, 6))

        self.emblem = VelvetButterflyEmblem(sp(30, sc, 24), hdr_w)
        self.header_bar.addWidget(self.emblem)

        self._title_lbl = QLabel(title.upper())
        # Dark navy italic text sits cleanly inside the pure-WHITE skewed left banner!
        self._title_lbl.setStyleSheet(
            f'color: #041029; background: transparent; '
            f'font-family: "Barlow Condensed", "Anton", "Impact", sans-serif; '
            f'font-style: italic; font-weight: 900; '
            f'font-size: {sp(22, sc, 16)}px; letter-spacing: 0.9px;'
        )
        self.header_bar.addWidget(self._title_lbl)
        self.header_bar.addStretch(1)

        if accent_badge:
            self.header_badge = QLabel(accent_badge)
            self.header_badge.setObjectName("badgeGold")
            self.header_badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            self.header_bar.addWidget(self.header_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        else:
            self.header_badge = None

        self._close_btn = VelvetFluidButton("", variant="ghost", icon="close", scale=sc, sfx="none")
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

    def notify(self, message: str, tone: str = "velvet", ms: int = 2400, quiet: bool = False) -> None:
        self._toast.show_toast(message, tone=tone, ms=ms, quiet=quiet)

    def reject(self) -> None:
        audio_manager.play_sfx("close")
        super().reject()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        # Windows-safe smooth P3R banner sweep (never sets window opacity to 0!)
        self._open.snap(0.32)
        self._open.target = 1.0
        self._ticker.start()
        self.emblem.trigger_flutter()
        audio_manager.play_sfx("open")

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

        # Layered Persona 3 Reload hard offset ELECTRIC CYAN shadow + deep ocean shadow
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(2, 11, 31, 145))
        p.drawRect(body.translated((S + 2.5) * o, (S + 2.5) * o))
        p.setBrush(C_CYAN)
        p.drawRect(body.translated(S * o, S * o))

        # Deep Persona 3 Reload oceanic cerulean gradient canvas
        bg = QLinearGradient(body.topLeft(), body.bottomRight())
        bg.setColorAt(0.0, QColor("#0B2D78"))
        bg.setColorAt(0.48, C_PANEL)
        bg.setColorAt(1.0, C_ABYSS)
        p.setBrush(bg)
        p.drawRect(body)

        p.save()
        p.setClipRect(body)

        # Ambient underwater caustic glow + subtle diagonal glass shard
        glow = QRadialGradient(QPointF(M + 95.0 * sc, M + H * 0.7), 310.0 * sc)
        glow.setColorAt(0.0, QColor(22, 207, 251, 48))
        glow.setColorAt(0.55, QColor(14, 82, 232, 16))
        glow.setColorAt(1.0, QColor(2, 11, 31, 0))
        p.fillRect(body, glow)

        p.setBrush(QColor(125, 230, 253, 12))
        p.drawPolygon(QPolygonF([
            QPointF(body.right() - 180.0 * sc, body.top() + H),
            QPointF(body.right() - 60.0 * sc, body.top() + H),
            QPointF(body.right() - 140.0 * sc, body.bottom()),
            QPointF(body.right() - 260.0 * sc, body.bottom()),
        ]))

        # Dark cerulean header strip + subtle underwater bubbles on right
        p.fillRect(QRectF(M, M, body.width(), H), QColor("#04143B"))
        p.setPen(QPen(QColor(119, 254, 252, 34), 1.1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for bx, by, br in (
            (M + body.width() - 92.0 * sc, M + H * 0.34, 5.0 * sc),
            (M + body.width() - 74.0 * sc, M + H * 0.68, 3.0 * sc),
        ):
            p.drawEllipse(QPointF(bx, by), br, br)

        # Dynamic title-fitted PURE WHITE skewed P3R banner + trailing CYAN & CRIMSON shards!
        p.setPen(Qt.PenStyle.NoPen)
        slant = 22.0 * sc
        title_need = self._title_lbl.sizeHint().width() + sp(80, sc, 58) + slant
        cut = min(body.width() * 0.72, max(195.0 * sc, float(title_need))) * o
        if cut > 30:
            # Cyan backing slash
            p.setBrush(C_CYAN)
            p.drawPolygon(QPolygonF([
                QPointF(M, M),
                QPointF(M + cut + 7.0 * sc, M),
                QPointF(M + cut + 7.0 * sc - slant, M + H),
                QPointF(M, M + H),
            ]))
            # Crisp PURE WHITE title polygon
            p.setBrush(C_WHITE)
            p.drawPolygon(QPolygonF([
                QPointF(M, M),
                QPointF(M + cut, M),
                QPointF(M + cut - slant, M + H),
                QPointF(M, M + H),
            ]))
            # Razor P3R CRIMSON-RED parallel shard
            r_off = 11.0 * sc
            rb = 4.0 * sc
            p.setBrush(C_P3R_RED)
            p.drawPolygon(QPolygonF([
                QPointF(M + cut + r_off, M),
                QPointF(M + cut + r_off + rb, M),
                QPointF(M + cut + r_off + rb - slant, M + H),
                QPointF(M + cut + r_off - slant, M + H),
            ]))

        # Bottom-right P3R crimson & cyan corner notch
        cn = 14.0 * sc
        p.setBrush(C_CYAN)
        p.drawPolygon(QPolygonF([
            QPointF(body.right(), body.bottom() - cn),
            QPointF(body.right(), body.bottom()),
            QPointF(body.right() - cn, body.bottom()),
        ]))
        p.restore()

        # Header cyan divider + crimson highlight dash + crisp PURE WHITE outer border
        p.setPen(pen(C_CYAN, 2.0))
        p.drawLine(QPointF(M, M + H), QPointF(M + body.width(), M + H))
        if cut > 30:
            p.setPen(pen(C_P3R_RED, 2.6))
            p.drawLine(QPointF(M + cut - slant, M + H), QPointF(M + cut - slant + 28.0 * sc, M + H))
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
