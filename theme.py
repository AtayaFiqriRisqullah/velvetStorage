# -*- coding: utf-8 -*-
"""Authentic Persona 3 Reload (P3R) visual theme — Underwater Cerulean, Electric Cyan & White Glass Shards.

Palette (modeled directly on Persona 3 Reload's camp/pause menus & calendar HUD):
  * Deep Sea-of-Souls Oceanic Navy (#020B1F / #05153A / #071D4E / #0B296B / #10378C)
  * Signature P3R Pause-Menu Cyan Triad (#16CFFB / #51EEFC / #7DE6FD / #77FEFC)
  * Crisp Pure White Skewed Polygons & High-Contrast Frames (#FFFFFF)
  * Razor Dark Navy Ink on White / Electric Cyan Polygons (#041029)
  * Signature P3R Crimson-Red Cursor Highlight & Shadow Accent (#FF1E42 / #FF3A62)

Fonts (SIL OFL bundled in `assets/fonts/`):
  * Barlow Condensed (ExtraBold Italic) — slanted Persona 3 Reload geometric menu & HUD display
  * Anton                               — bold condensed headers & KPI numbers
  * Arsenal                             — clean modern humanist sans for reading & body copy
"""
from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPen, QPolygonF

import app_paths

FONTS_DIR = app_paths.resource_path("assets/fonts")
_FONTS_LOADED = False

# Core Persona 3 Reload Oceanic Palette
BG_ABYSS = "#020B1F"        # deepest underwater abyss canvas
BG_RAIL = "#05153A"         # left P3R menu rail
BG_PANEL = "#071D4E"        # main cerulean workspace
BG_CARD = "#0B296B"         # elevated oceanic glass card
BG_SURFACE = "#10378C"      # interactive cerulean hover surface
BG_SELECTED = "#154BB8"     # luminous cerulean selection

# Signature P3R Electric Cyan Triad (from P3R pause menu reverse-engineering)
P3R_CYAN = "#16CFFB"        # primary P3R electric cyan
P3R_AQUA = "#51EEFC"        # bright liquid-glass aqua
P3R_SKY = "#7DE6FD"         # pause-menu cyan #2
P3R_ICE = "#77FEFC"         # pause-menu cyan #3
P3R_CERULEAN = "#0E52E8"    # rich mid-ocean cerulean blue
P3R_NAVY = "#041029"        # razor dark ink on pure white / electric cyan surfaces
P3R_RED = "#FF1E42"         # iconic P3R pulsing cursor crimson-red accent
P3R_RED_SOFT = "#FF3A62"    # P3R coral-magenta secondary cursor pulse

# Semantic & Compatibility Aliases (zero antique gold — pure P3R cyan/aqua/white!)
COBALT = P3R_CERULEAN
COBALT_HOVER = P3R_CYAN
COBALT_DEEP = "#0A38A8"
CYAN_GLOW = P3R_AQUA

GOLD = P3R_CYAN
GOLD_BRIGHT = P3R_ICE
GOLD_BG = "#08315A"
BORDER_GOLD = "#1B7AB8"

WHITE_HEX = "#FFFFFF"
TEXT_PRIMARY = "#F0FAFF"    # crisp pure ice-white
TEXT_SECONDARY = "#9AD3F5"  # luminous underwater sky-slate
TEXT_MUTED = "#6598C9"      # calm sea-mist caption

BORDER_SUBTLE = "#14428A"   # crisp oceanic glass hairline
BORDER_HI = "#2EA9E8"       # bright interactive cyan border

MINT = "#4CF0C4"            # Drive synced / Bridge online (aqua-mint)
MINT_BG = "#08323A"
AMBER = "#77FEFC"           # P3R highlight / pending badge
AMBER_BG = "#0B355C"
CRIMSON = P3R_RED           # P3R cursor crimson & Morgana Link
CRIMSON_HOVER = P3R_RED_SOFT
CRIMSON_BG = "#3C0C22"

# QColor objects for QPainter widgets
C_ABYSS = QColor(BG_ABYSS)
C_RAIL = QColor(BG_RAIL)
C_PANEL = QColor(BG_PANEL)
C_CARD = QColor(BG_CARD)
C_SURFACE = QColor(BG_SURFACE)
C_SELECTED = QColor(BG_SELECTED)
C_COBALT = QColor(COBALT)
C_COBALT_HI = QColor(COBALT_HOVER)
C_COBALT_DEEP = QColor(COBALT_DEEP)
C_CYAN = QColor(P3R_CYAN)
C_AQUA = QColor(P3R_AQUA)
C_SKY = QColor(P3R_SKY)
C_ICE = QColor(P3R_ICE)
C_NAVY = QColor(P3R_NAVY)
C_P3R_RED = QColor(P3R_RED)
C_P3R_RED_SOFT = QColor(P3R_RED_SOFT)
C_GOLD = QColor(GOLD)
C_GOLD_HI = QColor(GOLD_BRIGHT)
C_GOLD_BG = QColor(GOLD_BG)
C_WHITE = QColor("#FFFFFF")
C_TEXT = QColor(TEXT_PRIMARY)
C_SUB = QColor(TEXT_SECONDARY)
C_MUTED = QColor(TEXT_MUTED)
C_BORDER = QColor(BORDER_SUBTLE)
C_BORDER_HI = QColor(BORDER_HI)
C_MINT = QColor(MINT)
C_MINT_BG = QColor(MINT_BG)
C_CRIMSON = QColor(CRIMSON)
C_CRIMSON_HI = QColor(CRIMSON_HOVER)
C_CRIMSON_BG = QColor(CRIMSON_BG)
C_BLACK = QColor("#020817")


def load_fonts() -> None:
    """Register bundled SIL OFL fonts (`Anton`, `Barlow Condensed`, `Arsenal`)."""
    global _FONTS_LOADED
    if _FONTS_LOADED or QGuiApplication.instance() is None:
        return
    _FONTS_LOADED = True
    if FONTS_DIR.is_dir():
        for ttf in sorted(FONTS_DIR.glob("*.ttf")):
            QFontDatabase.addApplicationFont(str(ttf))


def sp(px: float, scale: float, lo: int = 1) -> int:
    return max(lo, int(round(px * scale)))


def p3r_italic_font(px: int, scale: float = 1.0, heavy: bool = True) -> QFont:
    """Signature Persona 3 Reload slanted geometric italic display font."""
    load_fonts()
    f = QFont()
    f.setFamilies(["Barlow Condensed", "Anton", "Segoe UI", "DejaVu Sans"])
    f.setPixelSize(sp(px, scale, 10))
    f.setWeight(QFont.Weight.ExtraBold if heavy else QFont.Weight.Bold)
    f.setItalic(True)
    f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 104.0)
    return f


def velvet_anton_font(px: int, scale: float = 1.0) -> QFont:
    """Heavy Persona 3 Reload display font (`Anton` >= 16px, `Barlow Condensed` ExtraBold below)."""
    load_fonts()
    f = QFont()
    sized = sp(px, scale, 10)
    if sized >= 16:
        f.setFamilies(["Anton", "Barlow Condensed", "Impact", "Arial Black", "DejaVu Sans"])
        f.setWeight(QFont.Weight.Normal)
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 104.0)
    else:
        f.setFamilies(["Barlow Condensed", "Anton", "Segoe UI", "DejaVu Sans"])
        f.setWeight(QFont.Weight.ExtraBold)
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 105.0)
    f.setPixelSize(sized)
    return f


def velvet_display_font(px: int, scale: float = 1.0, bold: bool = True, italic: bool = False) -> QFont:
    load_fonts()
    f = QFont()
    f.setFamilies(["Barlow Condensed", "Anton", "Arsenal", "Segoe UI", "DejaVu Sans"])
    f.setPixelSize(sp(px, scale, 9))
    f.setWeight(QFont.Weight.ExtraBold if bold else QFont.Weight.DemiBold)
    f.setItalic(italic)
    f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 105.0)
    return f


def velvet_body_font(px: int, scale: float = 1.0, bold: bool = False, italic: bool = False) -> QFont:
    load_fonts()
    f = QFont()
    f.setFamilies(["Arsenal", "Optima", "Segoe UI", "Liberation Sans", "DejaVu Sans"])
    f.setPixelSize(sp(px, scale, 10))
    f.setWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
    f.setItalic(italic)
    return f


def velvet_mono_font(px: int, scale: float = 1.0) -> QFont:
    f = QFont()
    f.setFamilies(["Cascadia Code", "Consolas", "DejaVu Sans Mono", "Monospace"])
    f.setPixelSize(sp(px, scale, 10))
    return f


def pen(color: QColor, width: float) -> QPen:
    return QPen(
        color,
        width,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.FlatCap,
        Qt.PenJoinStyle.MiterJoin,
    )


def lerp_color(a: QColor, b: QColor, t: float) -> QColor:
    t = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t
    return QColor(
        int(a.red() + (b.red() - a.red()) * t),
        int(a.green() + (b.green() - a.green()) * t),
        int(a.blue() + (b.blue() - a.blue()) * t),
        int(a.alpha() + (b.alpha() - a.alpha()) * t),
    )


def star_polygon(cx: float, cy: float, r_out: float, r_in: float, points: int = 4) -> QPolygonF:
    """Crisp 4- or 5-point sparkle / glass prism polygon."""
    pts = []
    for i in range(points * 2):
        r = r_out if i % 2 == 0 else r_in
        a = math.pi * i / points - math.pi / 2.0
        pts.append(QPointF(cx + r * math.cos(a), cy + r * math.sin(a)))
    return QPolygonF(pts)


def shard_polygon(cx: float, cy: float, w: float, h: float, skew: float = 0.35) -> QPolygonF:
    """Sharp Persona 3 Reload triangular/angular glass shard polygon."""
    return QPolygonF([
        QPointF(cx - w * 0.5 + w * skew, cy - h * 0.5),
        QPointF(cx + w * 0.5, cy - h * 0.15),
        QPointF(cx + w * 0.25 - w * skew, cy + h * 0.5),
        QPointF(cx - w * 0.5, cy + h * 0.22),
    ])


def markdown_preview_html(body_html: str, scale: float = 1.0) -> str:
    """Wrap rendered Markdown HTML in a Persona 3 Reload cerulean & electric-cyan stylesheet."""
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
        line-height: 1.58;
        margin: 10px 14px;
      }}
      h1 {{
        color: #FFFFFF;
        font-size: {h1}px;
        border-bottom: 2px solid {P3R_CYAN};
        padding-bottom: 5px;
      }}
      h2 {{ color: {P3R_AQUA}; font-size: {h2}px; margin-top: 14px; }}
      h3 {{ color: {P3R_SKY}; font-size: {h3}px; }}
      a {{ color: {P3R_ICE}; text-decoration: none; }}
      blockquote {{
        border-left: 3px solid {P3R_CYAN};
        background-color: {BG_CARD};
        padding: 7px 11px;
        margin: 8px 0;
        color: {TEXT_SECONDARY};
      }}
      code {{
        background-color: {BG_SURFACE};
        color: {P3R_ICE};
        padding: 1px 5px;
        border-radius: 3px;
        font-family: "Cascadia Code", "Consolas", monospace;
      }}
      pre {{
        background-color: {BG_RAIL};
        border: 1px solid {BORDER_SUBTLE};
        border-left: 3px solid {P3R_CYAN};
        padding: 9px 12px;
        border-radius: 4px;
        color: {TEXT_PRIMARY};
        font-family: "Cascadia Code", "Consolas", monospace;
      }}
      li {{ margin-bottom: 4px; }}
      hr {{ border: none; border-top: 1px solid {BORDER_SUBTLE}; }}
    </style></head><body>{body_html}</body></html>
    """


def app_qss(scale: float = 1.0) -> str:
    """Global Persona 3 Reload QSS scaled cleanly across 75%..150%."""
    fs_base = sp(13.5, scale, 10)
    fs_sm = sp(12, scale, 9)
    fs_xs = sp(11, scale, 9)
    fs_hd = sp(20, scale, 15)
    fs_sec = sp(13, scale, 10)
    fs_btn = sp(13, scale, 10)
    pad_v = sp(6, scale, 4)
    pad_h = sp(11, scale, 7)
    rad = sp(4, scale, 3)   # sharper, crisper P3R liquid-glass geometry!
    sb = sp(7, scale, 5)
    spin_w = sp(20, scale, 16)
    return f"""
QMainWindow {{
    background-color: {BG_ABYSS};
    color: {TEXT_PRIMARY};
    font-family: "Arsenal", "Segoe UI", sans-serif;
    font-size: {fs_base}px;
}}
QDialog {{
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
    background: qlineargradient(x1:0, y1:0, x2:0.2, y2:1, stop:0 #08235D, stop:0.50 {BG_RAIL}, stop:1 #020D28);
    border-right: 1.5px solid {BORDER_SUBTLE};
}}
QWidget#listPanel {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0A2766, stop:0.65 #061A48, stop:1 #031031);
    border-right: 1.5px solid {BORDER_SUBTLE};
}}
QWidget#detailPanel {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0A296B, stop:0.55 {BG_PANEL}, stop:1 #031030);
}}
QFrame#velvetCard {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0F3482, stop:1 #081F54);
    border: 1px solid {BORDER_SUBTLE};
    border-top: 1.5px solid #288BD4;
    border-radius: {rad + 1}px;
}}
QFrame#velvetGoldCard {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #103B92, stop:0.55 #0A2563, stop:1 #061742);
    border: 1.4px solid {P3R_CYAN};
    border-top: 2.5px solid #FFFFFF;
    border-radius: {rad + 1}px;
}}
QWidget#statusStrip {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #03102E, stop:0.5 #08235C, stop:1 #03102E);
    border-top: 1.5px solid {P3R_CYAN};
}}
QFrame#breadcrumbStrip {{
    background-color: #061844;
    border: 1px solid {BORDER_SUBTLE};
    border-radius: {rad}px;
}}
QScrollArea {{
    background-color: transparent;
    border: none;
}}
QWidget#scrollViewport, QWidget#scrollBody {{
    background-color: transparent;
}}
QLabel {{
    background: transparent;
}}
QLabel#brandTitle {{
    color: {P3R_NAVY};
    font-family: "Barlow Condensed", "Anton", "Impact", sans-serif;
    font-style: italic;
    font-weight: 900;
    font-size: {sp(23, scale, 16)}px;
    letter-spacing: 0.8px;
}}
QLabel#brandSubtitle {{
    color: #0D3C8A;
    font-family: "Barlow Condensed", "Arsenal", sans-serif;
    font-weight: 700;
    font-size: {fs_xs}px;
}}
QLabel#heading {{
    color: #FFFFFF;
    font-family: "Barlow Condensed", "Anton", "Impact", sans-serif;
    font-style: italic;
    font-weight: 900;
    font-size: {fs_hd}px;
    letter-spacing: 0.8px;
}}
QLabel#sectionLabel {{
    color: {P3R_AQUA};
    font-family: "Barlow Condensed", "Anton", sans-serif;
    font-style: italic;
    font-size: {fs_sec}px;
    font-weight: 800;
    letter-spacing: 1.3px;
}}
QLabel#muted {{
    color: {TEXT_SECONDARY};
    font-size: {fs_sm}px;
}}
QLabel#badgeGold {{
    background-color: #FFFFFF;
    color: {P3R_NAVY};
    border: 1.2px solid {P3R_CYAN};
    border-radius: {sp(2, scale, 2)}px;
    padding: 2px {sp(8, scale, 5)}px;
    font-family: "Barlow Condensed", sans-serif;
    font-style: italic;
    font-size: {fs_xs}px;
    font-weight: 900;
}}
QLabel#badgeMint {{
    background-color: {MINT_BG};
    color: {MINT};
    border: 1.2px solid {MINT};
    border-radius: {sp(2, scale, 2)}px;
    padding: 2px {sp(8, scale, 5)}px;
    font-family: "Barlow Condensed", sans-serif;
    font-style: italic;
    font-size: {fs_xs}px;
    font-weight: 900;
}}
QLabel#badgeCrimson {{
    background-color: {CRIMSON_BG};
    color: #FF8BA5;
    border: 1.2px solid {P3R_RED};
    border-radius: {sp(2, scale, 2)}px;
    padding: 2px {sp(8, scale, 5)}px;
    font-family: "Barlow Condensed", sans-serif;
    font-style: italic;
    font-size: {fs_xs}px;
    font-weight: 900;
}}
QLabel#badgeCobalt {{
    background-color: #0B337A;
    color: {P3R_ICE};
    border: 1.2px solid {P3R_CYAN};
    border-radius: {sp(2, scale, 2)}px;
    padding: 2px {sp(8, scale, 5)}px;
    font-family: "Barlow Condensed", sans-serif;
    font-style: italic;
    font-size: {fs_xs}px;
    font-weight: 900;
}}
QToolTip {{
    background-color: #FFFFFF;
    color: {P3R_NAVY};
    border: 1.8px solid {P3R_CYAN};
    padding: 4px 8px;
    font-family: "Arsenal", "Segoe UI", sans-serif;
    font-weight: bold;
    font-size: {fs_sm}px;
}}

/* Inputs — crisp Persona 3 Reload ocean-glass styling */
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDateTimeEdit {{
    background-color: #061A47;
    color: {TEXT_PRIMARY};
    border: 1.5px solid {BORDER_SUBTLE};
    border-radius: {rad}px;
    padding: {pad_v}px {pad_h}px;
    selection-background-color: {P3R_CYAN};
    selection-color: {P3R_NAVY};
}}
QLineEdit:hover, QPlainTextEdit:hover, QTextEdit:hover, QComboBox:hover, QSpinBox:hover, QDateTimeEdit:hover {{
    border: 1.5px solid {BORDER_HI};
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDateTimeEdit:focus {{
    border: 1.6px solid {P3R_AQUA};
    background-color: #0A2563;
}}
QLineEdit:disabled, QSpinBox:disabled, QDateTimeEdit:disabled, QComboBox:disabled {{
    background-color: #041232;
    color: {TEXT_MUTED};
    border: 1.2px solid #0E2B66;
}}
QLineEdit#omnibox {{
    background-color: rgba(4, 18, 52, 225);
    border: 1.6px solid {P3R_CYAN};
    border-radius: {rad}px;
    padding: {sp(6, scale, 4)}px {sp(12, scale, 8)}px;
    font-size: {sp(14, scale, 11)}px;
    color: #FFFFFF;
}}
QLineEdit#omnibox:focus {{
    border: 2.0px solid #FFFFFF;
    background-color: #092464;
}}
QSpinBox, QDateTimeEdit {{
    padding-right: {spin_w + 6}px;
}}
QSpinBox::up-button, QDateTimeEdit::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: {spin_w}px;
    background-color: #0E317A;
    border-left: 1px solid {BORDER_SUBTLE};
    border-bottom: 1px solid #082056;
    border-top-right-radius: 3px;
}}
QSpinBox::down-button, QDateTimeEdit::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: {spin_w}px;
    background-color: #0E317A;
    border-left: 1px solid {BORDER_SUBTLE};
    border-bottom-right-radius: 3px;
}}
QSpinBox::up-button:hover, QDateTimeEdit::up-button:hover,
QSpinBox::down-button:hover, QDateTimeEdit::down-button:hover {{
    background-color: {P3R_CYAN};
}}
QSpinBox::up-arrow, QSpinBox::down-arrow,
QDateTimeEdit::up-arrow, QDateTimeEdit::down-arrow,
QComboBox::down-arrow {{
    image: none;
    border: none;
    width: 0px;
    height: 0px;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    border: none;
    width: 24px;
}}
QComboBox QAbstractItemView {{
    background-color: #061A49;
    color: #FFFFFF;
    border: 1.6px solid {P3R_CYAN};
    selection-background-color: #FFFFFF;
    selection-color: {P3R_NAVY};
    outline: none;
}}

/* Standard QPushButton & P3R Pill Buttons */
QPushButton {{
    background-color: {BG_CARD};
    color: {TEXT_PRIMARY};
    border: 1.2px solid {BORDER_SUBTLE};
    border-radius: {rad}px;
    padding: {pad_v}px {pad_h}px;
    font-family: "Barlow Condensed", "Arsenal", sans-serif;
    font-size: {fs_btn}px;
    font-weight: bold;
    letter-spacing: 0.5px;
}}
QPushButton:hover {{
    background-color: {BG_SURFACE};
    border: 1.2px solid {P3R_CYAN};
}}
QPushButton#pillBtn {{
    background-color: #092460;
    color: {P3R_SKY};
    border: 1.2px solid {BORDER_SUBTLE};
    border-radius: {sp(3, scale, 2)}px;
    padding: {sp(4, scale, 2)}px {sp(9, scale, 6)}px;
    font-family: "Barlow Condensed", sans-serif;
    font-style: italic;
    font-weight: 800;
    font-size: {fs_xs}px;
}}
QPushButton#pillBtn:hover {{
    background-color: #113C94;
    color: #FFFFFF;
    border: 1.2px solid {P3R_CYAN};
}}
QPushButton#pillBtn[active="true"] {{
    background-color: #FFFFFF;
    color: {P3R_NAVY};
    border: 1.4px solid {P3R_RED};
}}

/* Trees & Lists */
QTreeWidget, QListWidget {{
    background-color: transparent;
    border: none;
    outline: none;
}}
QTreeWidget::item, QListWidget::item {{
    padding: {sp(5, scale, 3)}px {sp(7, scale, 4)}px;
    border-radius: {sp(3, scale, 2)}px;
    margin: 1px 2px;
    color: {TEXT_PRIMARY};
}}
QTreeWidget::item:hover, QListWidget::item:hover {{
    background-color: #10378A;
    color: {P3R_ICE};
}}
QTreeWidget::item:selected, QListWidget::item:selected {{
    background-color: #FFFFFF;
    color: {P3R_NAVY};
    border-left: 4px solid {P3R_RED};
    font-weight: bold;
}}
QListWidget#vaultList::item {{
    padding: 0px;
    margin: 0px;
    border: none;
    background: transparent;
}}

/* Tabs */
QTabWidget::pane {{
    border: 1.2px solid {BORDER_SUBTLE};
    background-color: #071D4E;
    border-radius: {rad}px;
}}
QTabBar::tab {{
    background-color: #05153B;
    color: {P3R_SKY};
    border: 1px solid {BORDER_SUBTLE};
    border-bottom: none;
    padding: {sp(7, scale, 4)}px {sp(14, scale, 9)}px;
    margin-right: 4px;
    border-top-left-radius: {sp(3, scale, 2)}px;
    border-top-right-radius: {sp(3, scale, 2)}px;
    font-family: "Barlow Condensed", sans-serif;
    font-style: italic;
    font-size: {fs_btn}px;
    font-weight: 800;
    letter-spacing: 0.6px;
}}
QTabBar::tab:selected {{
    background-color: #FFFFFF;
    color: {P3R_NAVY};
    border-top: 3px solid {P3R_RED};
    border-left: 1px solid {P3R_CYAN};
    border-right: 1px solid {P3R_CYAN};
}}
QTabBar::tab:hover:!selected {{
    background-color: #0E317D;
    color: #FFFFFF;
}}

/* Progress */
QProgressBar {{
    background-color: #041232;
    border: 1.2px solid {BORDER_HI};
    border-radius: {sp(3, scale, 2)}px;
    text-align: center;
    color: #FFFFFF;
    height: {sp(17, scale, 13)}px;
    font-family: "Barlow Condensed", sans-serif;
    font-style: italic;
    font-size: {fs_xs}px;
    font-weight: 900;
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {P3R_CERULEAN}, stop:0.55 {P3R_CYAN}, stop:1 #FFFFFF);
    border-radius: {sp(2, scale, 1)}px;
}}

/* Menus & Splitters */
QMenu {{
    background-color: #05163F;
    color: #FFFFFF;
    border: 1.8px solid #FFFFFF;
    padding: 5px 0px;
    font-family: "Barlow Condensed", "Arsenal", sans-serif;
    font-style: italic;
    font-size: {sp(14, scale, 11)}px;
    font-weight: bold;
}}
QMenu::item {{
    padding: {sp(6, scale, 4)}px {sp(24, scale, 15)}px {sp(6, scale, 4)}px {sp(14, scale, 9)}px;
    border-left: 4px solid transparent;
    color: {P3R_SKY};
}}
QMenu::item:selected {{
    background-color: #FFFFFF;
    color: {P3R_NAVY};
    border-left: 4px solid {P3R_RED};
}}
QMenu::separator {{
    height: 1.5px;
    background-color: {P3R_CYAN};
    margin: 4px 10px;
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
    margin: 3px 1px;
}}
QScrollBar::handle:vertical {{
    background: #1B5AC2;
    border-radius: {max(2, sb // 2)}px;
    min-height: 26px;
}}
QScrollBar::handle:vertical:hover {{
    background: {P3R_CYAN};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    height: 0px;
    width: 0px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: {sb}px;
    margin: 1px 3px;
}}
QScrollBar::handle:horizontal {{
    background: #1B5AC2;
    border-radius: {max(2, sb // 2)}px;
    min-width: 26px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {P3R_CYAN};
}}
"""
