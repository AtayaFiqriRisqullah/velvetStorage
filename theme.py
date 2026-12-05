# -*- coding: utf-8 -*-
"""Modern Persona Velvet Room theme: palette, bundled fonts, custom emblems, and scaled QSS.

Aesthetic:
  Refined Persona 3 Reload / Persona 5 Royal Velvet Room modernized for daily desktop focus —
  deep midnight velvet blues (#060A18 / #0B132B / #111D42), luminous electric cobalt (#3B82F6 / #67D4FF),
  antique gilded gold hairlines & Roman numeral accents (#DFB95A / #F5D984), and crisp alabaster text (#EDF3FF).
"""
from __future__ import annotations

import math
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QGuiApplication,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PyQt6.QtWidgets import QWidget

import app_paths

FONTS_DIR = app_paths.resource_path("assets/fonts")
_FONTS_LOADED = False

# Core Modern Velvet Room Palette
BG_ABYSS = "#060A18"        # deepest midnight velvet canvas
BG_RAIL = "#091026"         # left navigation sanctuary
BG_PANEL = "#0D1633"        # main panels & lists
BG_CARD = "#111D42"         # elevated cards & modals
BG_SURFACE = "#172654"      # inputs & hover surface
BG_SELECTED = "#1C3578"     # active selection highlight

COBALT = "#3B82F6"          # Velvet Room primary cobalt
COBALT_HOVER = "#4E92FF"    # primary button hover
COBALT_DEEP = "#1D4ED8"     # pressed royal blue
CYAN_GLOW = "#67D4FF"       # Persona 3 Reload luminous cyan accent

GOLD = "#DFB95A"            # Velvet Room gilded accent
GOLD_BRIGHT = "#F5D984"     # luminous gold label
GOLD_BG = "#251F11"         # gilded badge backdrop
BORDER_GOLD = "#725E2E"     # subtle antique gold hairline

BORDER_SUBTLE = "#1E3064"   # refined indigo panel border
BORDER_HI = "#33519C"       # interactive border

TEXT_PRIMARY = "#EDF3FF"    # crisp alabaster white
TEXT_SECONDARY = "#A2B6DC"  # calm moonlit slate
TEXT_MUTED = "#6B82AE"      # secondary captions

MINT = "#4ADE80"            # synced / online
MINT_BG = "#0D2B24"
AMBER = "#F5C451"           # pending / warning
AMBER_BG = "#2D230E"
CRIMSON = "#F43F5E"         # error / Morgana crimson accent
CRIMSON_BG = "#331223"


def load_fonts() -> None:
    """Register bundled SIL OFL fonts (`Arsenal`, `Barlow Condensed`) once a QApplication exists."""
    global _FONTS_LOADED
    if _FONTS_LOADED or QGuiApplication.instance() is None:
        return
    _FONTS_LOADED = True
    if FONTS_DIR.is_dir():
        for ttf in sorted(FONTS_DIR.glob("*.ttf")):
            QFontDatabase.addApplicationFont(str(ttf))


def sp(px: float, scale: float, lo: int = 1) -> int:
    return max(lo, int(round(px * scale)))


def velvet_display_font(px: int, scale: float = 1.0, bold: bool = True) -> QFont:
    load_fonts()
    f = QFont()
    f.setFamilies(["Barlow Condensed", "Arsenal", "Segoe UI", "DejaVu Sans"])
    f.setPixelSize(sp(px, scale, 10))
    f.setWeight(QFont.Weight.Bold if bold else QFont.Weight.DemiBold)
    f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 106.0)
    return f


def velvet_body_font(px: int, scale: float = 1.0, bold: bool = False) -> QFont:
    load_fonts()
    f = QFont()
    f.setFamilies(["Arsenal", "Segoe UI", "Liberation Sans", "DejaVu Sans"])
    f.setPixelSize(sp(px, scale, 10))
    f.setWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
    return f


def velvet_mono_font(px: int, scale: float = 1.0) -> QFont:
    f = QFont()
    f.setFamilies(["Cascadia Code", "Consolas", "DejaVu Sans Mono", "Monospace"])
    f.setPixelSize(sp(px, scale, 10))
    return f


class VelvetEmblem(QWidget):
    """Crisp geometric Modern Velvet Room butterfly & arcana diamond emblem drawn with QPainter."""

    def __init__(self, size: int = 34, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._size = max(20, int(size))
        self.setFixedSize(self._size, self._size)

    def set_emblem_size(self, size: int) -> None:
        self._size = max(20, int(size))
        self.setFixedSize(self._size, self._size)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        cx, cy = w * 0.5, h * 0.5
        s = min(w, h)

        # Subtle radial cobalt glow
        grad = QRadialGradient(cx, cy, s * 0.52)
        grad.setColorAt(0.0, QColor(78, 150, 255, 110))
        grad.setColorAt(0.7, QColor(28, 72, 180, 40))
        grad.setColorAt(1.0, QColor(6, 10, 24, 0))
        p.setBrush(grad)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(0, 0, w, h))

        # Gilded outer diamond lattice
        r = s * 0.43
        diamond = QPolygonF([
            QPointF(cx, cy - r),
            QPointF(cx + r, cy),
            QPointF(cx, cy + r),
            QPointF(cx - r, cy),
        ])
        p.setPen(QPen(QColor(GOLD), max(1.2, s * 0.045)))
        p.setBrush(QColor(11, 20, 52, 210))
        p.drawPolygon(diamond)

        # Stylized geometric Persona Velvet Room blue butterfly
        u = s * 0.01
        upper_l = QPolygonF([
            QPointF(cx - 2 * u, cy - 3 * u),
            QPointF(cx - 31 * u, cy - 26 * u),
            QPointF(cx - 36 * u, cy - 3 * u),
            QPointF(cx - 20 * u, cy + 5 * u),
            QPointF(cx - 3 * u, cy + 1 * u),
        ])
        upper_r = QPolygonF([QPointF(w - pt.x(), pt.y()) for pt in upper_l])
        lower_l = QPolygonF([
            QPointF(cx - 2 * u, cy + 3 * u),
            QPointF(cx - 23 * u, cy + 9 * u),
            QPointF(cx - 25 * u, cy + 26 * u),
            QPointF(cx - 8 * u, cy + 27 * u),
            QPointF(cx - 2 * u, cy + 9 * u),
        ])
        lower_r = QPolygonF([QPointF(w - pt.x(), pt.y()) for pt in lower_l])

        p.setPen(QPen(QColor(CYAN_GLOW), max(0.8, s * 0.025)))
        p.setBrush(QColor("#4396FF"))
        p.drawPolygon(upper_l)
        p.drawPolygon(upper_r)
        p.setBrush(QColor("#2468E0"))
        p.drawPolygon(lower_l)
        p.drawPolygon(lower_r)

        # Gold body pin
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(GOLD_BRIGHT))
        p.drawRoundedRect(QRectF(cx - 2.2 * u, cy - 11 * u, 4.4 * u, 26 * u), 2.0 * u, 2.0 * u)
        p.end()


class VelvetHeaderFrame(QWidget):
    """Top header painted with a midnight-velvet gradient, subtle lattice motif, and gilded bottom hairline."""

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())

        grad = QLinearGradient(0, 0, w, h)
        grad.setColorAt(0.0, QColor("#08102A"))
        grad.setColorAt(0.45, QColor("#0D1B44"))
        grad.setColorAt(1.0, QColor("#071028"))
        p.fillRect(self.rect(), grad)

        # Subtle modern Persona geometric diagonal velvet sheen
        sheen = QPolygonF([
            QPointF(w * 0.62, 0),
            QPointF(w * 0.78, 0),
            QPointF(w * 0.70, h),
            QPointF(w * 0.54, h),
        ])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(59, 130, 246, 18))
        p.drawPolygon(sheen)

        # Delicate diamond lattice flourish on far right
        p.setPen(QPen(QColor(223, 185, 90, 28), 1.0))
        step = max(24.0, h * 0.55)
        start_x = w - step * 4.0
        for i in range(5):
            x = start_x + i * step
            path = QPainterPath()
            path.moveTo(x, h * 0.5 - step * 0.42)
            path.lineTo(x + step * 0.42, h * 0.5)
            path.lineTo(x, h * 0.5 + step * 0.42)
            path.lineTo(x - step * 0.42, h * 0.5)
            path.closeSubpath()
            p.drawPath(path)

        # Gilded gold bottom hairline
        line_grad = QLinearGradient(0, h - 1, w, h - 1)
        line_grad.setColorAt(0.0, QColor(223, 185, 90, 45))
        line_grad.setColorAt(0.25, QColor(223, 185, 90, 175))
        line_grad.setColorAt(0.75, QColor(103, 212, 255, 130))
        line_grad.setColorAt(1.0, QColor(223, 185, 90, 45))
        p.setPen(QPen(line_grad, 1.4))
        p.drawLine(QPointF(0, h - 1), QPointF(w, h - 1))
        p.end()


class VelvetDivider(QWidget):
    """Thin gilded horizontal divider with centered arcana diamond."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(10)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, cy = float(self.width()), self.height() * 0.5
        grad = QLinearGradient(0, cy, w, cy)
        grad.setColorAt(0.0, QColor(30, 48, 100, 0))
        grad.setColorAt(0.35, QColor(223, 185, 90, 110))
        grad.setColorAt(0.5, QColor(245, 217, 132, 180))
        grad.setColorAt(0.65, QColor(223, 185, 90, 110))
        grad.setColorAt(1.0, QColor(30, 48, 100, 0))
        p.setPen(QPen(grad, 1.0))
        p.drawLine(QPointF(4, cy), QPointF(w - 4, cy))
        d = 3.2
        cx = w * 0.5
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(GOLD))
        p.drawPolygon(QPolygonF([
            QPointF(cx, cy - d), QPointF(cx + d, cy), QPointF(cx, cy + d), QPointF(cx - d, cy),
        ]))
        p.end()


def markdown_preview_html(body_html: str, scale: float = 1.0) -> str:
    """Wrap rendered Markdown HTML in a crisp Modern Velvet Room document stylesheet."""
    fs = sp(14, scale, 11)
    h1 = sp(22, scale, 16)
    h2 = sp(18, scale, 14)
    h3 = sp(15, scale, 12)
    return f"""
    <html><head><style>
      body {{
        background-color: {BG_PANEL};
        color: {TEXT_PRIMARY};
        font-family: "Arsenal", "Segoe UI", sans-serif;
        font-size: {fs}px;
        line-height: 1.55;
        margin: 8px 12px;
      }}
      h1 {{ color: {GOLD_BRIGHT}; font-size: {h1}px; border-bottom: 1px solid {BORDER_GOLD}; padding-bottom: 4px; }}
      h2 {{ color: {CYAN_GLOW}; font-size: {h2}px; margin-top: 14px; }}
      h3 {{ color: {TEXT_PRIMARY}; font-size: {h3}px; }}
      a {{ color: {CYAN_GLOW}; text-decoration: none; }}
      blockquote {{
        border-left: 3px solid {GOLD};
        background-color: {BG_CARD};
        padding: 6px 10px;
        margin: 8px 0;
        color: {TEXT_SECONDARY};
      }}
      code {{
        background-color: {BG_SURFACE};
        color: {GOLD_BRIGHT};
        padding: 1px 4px;
        border-radius: 3px;
        font-family: "Cascadia Code", "Consolas", monospace;
      }}
      pre {{
        background-color: {BG_RAIL};
        border: 1px solid {BORDER_SUBTLE};
        padding: 8px 10px;
        border-radius: 6px;
        color: {TEXT_PRIMARY};
        font-family: "Cascadia Code", "Consolas", monospace;
      }}
      li {{ margin-bottom: 3px; }}
      hr {{ border: none; border-top: 1px solid {BORDER_SUBTLE}; }}
    </style></head><body>{body_html}</body></html>
    """


def app_qss(scale: float = 1.0) -> str:
    """Global Modern Velvet Room QSS scaled cleanly from 75% to 150%."""
    fs_base = sp(13.5, scale, 10)
    fs_sm = sp(12, scale, 9)
    fs_xs = sp(11, scale, 9)
    fs_hd = sp(18, scale, 14)
    fs_sec = sp(13, scale, 10)
    fs_btn = sp(13, scale, 10)
    pad_v = sp(6, scale, 4)
    pad_h = sp(12, scale, 8)
    rad = sp(7, scale, 4)
    sb = sp(8, scale, 5)
    return f"""
QMainWindow, QDialog {{
    background-color: {BG_ABYSS};
    color: {TEXT_PRIMARY};
    font-family: "Arsenal", "Segoe UI", sans-serif;
    font-size: {fs_base}px;
}}
QWidget {{
    color: {TEXT_PRIMARY};
    font-family: "Arsenal", "Segoe UI", sans-serif;
    font-size: {fs_base}px;
}}
QWidget#railPanel {{
    background-color: {BG_RAIL};
    border-right: 1px solid {BORDER_SUBTLE};
}}
QWidget#listPanel {{
    background-color: {BG_PANEL};
    border-right: 1px solid {BORDER_SUBTLE};
}}
QWidget#detailPanel {{
    background-color: {BG_PANEL};
}}
QWidget#velvetCard {{
    background-color: {BG_CARD};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: {rad}px;
}}
QWidget#velvetGoldCard {{
    background-color: {BG_CARD};
    border: 1px solid {BORDER_GOLD};
    border-radius: {rad}px;
}}
QWidget#statusStrip {{
    background-color: {BG_RAIL};
    border-top: 1px solid {BORDER_SUBTLE};
}}
QScrollArea {{
    background-color: transparent;
    border: none;
}}
QWidget#scrollViewport, QWidget#scrollBody {{
    background-color: transparent;
}}
QLabel#brandTitle {{
    color: {GOLD_BRIGHT};
    font-family: "Barlow Condensed", "Arsenal", sans-serif;
    font-size: {sp(20, scale, 15)}px;
    font-weight: bold;
    letter-spacing: 1.5px;
}}
QLabel#brandSubtitle {{
    color: {TEXT_SECONDARY};
    font-size: {fs_xs}px;
}}
QLabel#heading {{
    color: {GOLD_BRIGHT};
    font-family: "Barlow Condensed", "Arsenal", sans-serif;
    font-size: {fs_hd}px;
    font-weight: bold;
    letter-spacing: 0.8px;
}}
QLabel#sectionLabel {{
    color: {GOLD};
    font-family: "Barlow Condensed", "Arsenal", sans-serif;
    font-size: {fs_sec}px;
    font-weight: bold;
    letter-spacing: 1.1px;
}}
QLabel#muted {{
    color: {TEXT_SECONDARY};
    font-size: {fs_sm}px;
}}
QLabel#badgeGold {{
    background-color: {GOLD_BG};
    color: {GOLD_BRIGHT};
    border: 1px solid {BORDER_GOLD};
    border-radius: {sp(4, scale, 3)}px;
    padding: 2px {sp(7, scale, 4)}px;
    font-family: "Barlow Condensed", sans-serif;
    font-size: {fs_xs}px;
    font-weight: bold;
}}
QLabel#badgeMint {{
    background-color: {MINT_BG};
    color: {MINT};
    border: 1px solid #1E6B52;
    border-radius: {sp(4, scale, 3)}px;
    padding: 2px {sp(7, scale, 4)}px;
    font-family: "Barlow Condensed", sans-serif;
    font-size: {fs_xs}px;
    font-weight: bold;
}}
QLabel#badgeCrimson {{
    background-color: {CRIMSON_BG};
    color: #FF8DA1;
    border: 1px solid #8A2444;
    border-radius: {sp(4, scale, 3)}px;
    padding: 2px {sp(7, scale, 4)}px;
    font-family: "Barlow Condensed", sans-serif;
    font-size: {fs_xs}px;
    font-weight: bold;
}}
QLabel#badgeCobalt {{
    background-color: #13285E;
    color: {CYAN_GLOW};
    border: 1px solid {BORDER_HI};
    border-radius: {sp(4, scale, 3)}px;
    padding: 2px {sp(7, scale, 4)}px;
    font-family: "Barlow Condensed", sans-serif;
    font-size: {fs_xs}px;
    font-weight: bold;
}}

/* Inputs */
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDateTimeEdit {{
    background-color: {BG_CARD};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: {rad}px;
    padding: {pad_v}px {sp(10, scale, 6)}px;
    selection-background-color: {COBALT};
    selection-color: #FFFFFF;
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDateTimeEdit:focus {{
    border: 1px solid {CYAN_GLOW};
    background-color: {BG_SURFACE};
}}
QLineEdit:disabled, QSpinBox:disabled, QDateTimeEdit:disabled, QComboBox:disabled {{
    background-color: {BG_RAIL};
    color: {TEXT_MUTED};
    border: 1px solid #152145;
}}
QLineEdit#omnibox {{
    background-color: #0B1536;
    border: 1.5px solid {BORDER_HI};
    border-radius: {sp(10, scale, 6)}px;
    padding: {sp(7, scale, 5)}px {sp(14, scale, 9)}px;
    font-size: {sp(14, scale, 11)}px;
}}
QLineEdit#omnibox:focus {{
    border: 1.5px solid {GOLD};
    background-color: #101E4A;
}}
QComboBox::drop-down {{
    border: none;
    width: {sp(22, scale, 16)}px;
}}
QComboBox QAbstractItemView {{
    background-color: {BG_CARD};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_HI};
    selection-background-color: {BG_SELECTED};
}}

/* Buttons */
QPushButton {{
    background-color: {BG_CARD};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: {rad}px;
    padding: {pad_v}px {pad_h}px;
    font-family: "Barlow Condensed", "Arsenal", sans-serif;
    font-size: {fs_btn}px;
    font-weight: bold;
    letter-spacing: 0.5px;
}}
QPushButton:hover {{
    background-color: {BG_SURFACE};
    border: 1px solid {COBALT_HOVER};
}}
QPushButton:pressed {{
    background-color: {BG_SELECTED};
}}
QPushButton:disabled {{
    color: {TEXT_MUTED};
    background-color: {BG_RAIL};
    border: 1px solid #152145;
}}
QPushButton#primaryBtn {{
    background-color: {COBALT};
    color: #FFFFFF;
    border: 1px solid {CYAN_GLOW};
}}
QPushButton#primaryBtn:hover {{
    background-color: {COBALT_HOVER};
    border: 1px solid #FFFFFF;
}}
QPushButton#primaryBtn:pressed {{
    background-color: {COBALT_DEEP};
}}
QPushButton#goldBtn {{
    background-color: {GOLD_BG};
    color: {GOLD_BRIGHT};
    border: 1px solid {GOLD};
}}
QPushButton#goldBtn:hover {{
    background-color: #362C14;
    border: 1px solid {GOLD_BRIGHT};
}}
QPushButton#morganaBtn {{
    background-color: {CRIMSON_BG};
    color: #FFE4EA;
    border: 1px solid #B8294B;
}}
QPushButton#morganaBtn:hover {{
    background-color: #4A182D;
    border: 1px solid {CRIMSON};
}}
QPushButton#navBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: {sp(6, scale, 4)}px;
    text-align: left;
    padding: {sp(6, scale, 4)}px {sp(10, scale, 7)}px;
    font-family: "Arsenal", "Segoe UI", sans-serif;
    font-size: {fs_base}px;
    font-weight: bold;
    letter-spacing: 0px;
}}
QPushButton#navBtn:hover {{
    background-color: {BG_CARD};
    border: 1px solid {BORDER_SUBTLE};
}}
QPushButton#navBtn[active="true"] {{
    background-color: {BG_SELECTED};
    border: 1px solid {COBALT};
    border-left: 3px solid {GOLD};
}}
QPushButton#pillBtn {{
    background-color: {BG_CARD};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: {sp(11, scale, 8)}px;
    padding: {sp(3, scale, 2)}px {sp(9, scale, 6)}px;
    font-size: {fs_xs}px;
}}
QPushButton#pillBtn:hover {{
    background-color: {BG_SURFACE};
    border: 1px solid {GOLD};
}}
QPushButton#pillBtn[active="true"] {{
    background-color: {GOLD_BG};
    color: {GOLD_BRIGHT};
    border: 1px solid {GOLD};
}}

/* Trees & Lists */
QTreeWidget, QListWidget {{
    background-color: transparent;
    border: none;
    outline: none;
}}
QTreeWidget::item, QListWidget::item {{
    padding: {sp(5, scale, 3)}px {sp(7, scale, 4)}px;
    border-radius: {sp(5, scale, 3)}px;
    margin: 1px 2px;
}}
QTreeWidget::item:hover, QListWidget::item:hover {{
    background-color: {BG_CARD};
}}
QTreeWidget::item:selected, QListWidget::item:selected {{
    background-color: {BG_SELECTED};
    border: 1px solid {COBALT};
}}
QListWidget#vaultList::item {{
    background-color: {BG_CARD};
    border: 1px solid #182752;
    border-radius: {rad}px;
    padding: {sp(8, scale, 5)}px {sp(10, scale, 6)}px;
    margin: {sp(3, scale, 2)}px {sp(4, scale, 2)}px;
}}
QListWidget#vaultList::item:hover {{
    background-color: {BG_SURFACE};
    border: 1px solid {BORDER_HI};
}}
QListWidget#vaultList::item:selected {{
    background-color: {BG_SELECTED};
    border: 1px solid {GOLD};
}}

/* Tabs */
QTabWidget::pane {{
    border: 1px solid {BORDER_SUBTLE};
    background-color: {BG_PANEL};
    border-radius: {rad}px;
}}
QTabBar::tab {{
    background-color: {BG_RAIL};
    color: {TEXT_SECONDARY};
    border: 1px solid {BORDER_SUBTLE};
    border-bottom: none;
    padding: {sp(7, scale, 4)}px {sp(14, scale, 9)}px;
    margin-right: 3px;
    border-top-left-radius: {sp(6, scale, 4)}px;
    border-top-right-radius: {sp(6, scale, 4)}px;
    font-family: "Barlow Condensed", sans-serif;
    font-size: {fs_btn}px;
    font-weight: bold;
}}
QTabBar::tab:selected {{
    background-color: {BG_CARD};
    color: {GOLD_BRIGHT};
    border-top: 2px solid {GOLD};
}}
QTabBar::tab:hover:!selected {{
    background-color: {BG_CARD};
}}

/* Progress & Checkboxes */
QProgressBar {{
    background-color: {BG_RAIL};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: {sp(5, scale, 3)}px;
    text-align: center;
    color: {TEXT_PRIMARY};
    height: {sp(16, scale, 12)}px;
    font-size: {fs_xs}px;
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {COBALT}, stop:1 {CYAN_GLOW});
    border-radius: {sp(4, scale, 2)}px;
}}
QCheckBox {{
    spacing: {sp(7, scale, 5)}px;
}}
QCheckBox::indicator {{
    width: {sp(15, scale, 12)}px;
    height: {sp(15, scale, 12)}px;
    border: 1.5px solid {BORDER_HI};
    border-radius: 3px;
    background-color: {BG_RAIL};
}}
QCheckBox::indicator:checked {{
    background-color: {COBALT};
    border: 1.5px solid {GOLD_BRIGHT};
}}

/* Menus & Splitters */
QMenu {{
    background-color: {BG_CARD};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_GOLD};
    padding: 4px 0px;
}}
QMenu::item {{
    padding: {sp(6, scale, 4)}px {sp(22, scale, 14)}px {sp(6, scale, 4)}px {sp(14, scale, 9)}px;
}}
QMenu::item:selected {{
    background-color: {BG_SELECTED};
    border-left: 3px solid {GOLD};
}}
QMenu::separator {{
    height: 1px;
    background-color: {BORDER_SUBTLE};
    margin: 4px 8px;
}}
QSplitter::handle {{
    background-color: {BORDER_SUBTLE};
    width: 1px;
    height: 1px;
}}

/* Scrollbars */
QScrollBar:vertical {{
    background: transparent;
    width: {sb}px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #283E7D;
    border-radius: {max(2, sb // 2)}px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: {COBALT};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    height: 0px;
    width: 0px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: {sb}px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: #283E7D;
    border-radius: {max(2, sb // 2)}px;
    min-width: 24px;
}}
"""
