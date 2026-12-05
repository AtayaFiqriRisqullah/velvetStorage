# -*- coding: utf-8 -*-
"""Authentic Persona Velvet Room visual theme (modernized with Morgana Companion's Persona polish).

Palette:
  * Deep Velvet Room Royal Indigo / Sapphire (#040A22 / #08143B / #0D1E54 / #132B73)
  * Signature Electric Velvet Cobalt (#1F66FF / #3B89FF) & P3R Luminous Cyan (#5CE1FF)
  * Velvet Room Antique Gold / Arcana Brass (#E6C365 / #FFE28A)
  * Razor-sharp Persona White framing (#FFFFFF / #F0F5FF)
  * Morgana Companion Crimson accent (#E60012) exclusively for Morgana Link cues

Fonts (SIL OFL bundled in `assets/fonts/`):
  * Anton            — heavy condensed Persona display headers & slanted banners
  * Barlow Condensed — crisp tall badges, Roman numerals & fluid action buttons
  * Arsenal          — Optima-inspired flared humanist sans for reading & body copy
"""
from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPen, QPolygonF

import app_paths

FONTS_DIR = app_paths.resource_path("assets/fonts")
_FONTS_LOADED = False

# Core Persona Velvet Room Palette (richer royal blue & silver-white Persona contrast)
BG_ABYSS = "#040A22"        # deepest Velvet Room canvas
BG_RAIL = "#071236"         # left sanctuary rail
BG_PANEL = "#0A1845"        # main Velvet workspace
BG_CARD = "#0E2058"         # elevated royal velvet card
BG_SURFACE = "#142B72"      # interactive hover / surface
BG_SELECTED = "#1B3D9E"     # luminous active selection

COBALT = "#1E66FF"          # iconic Velvet Room royal electric blue
COBALT_HOVER = "#3D82FF"    # luminous hover cobalt
COBALT_DEEP = "#1346C4"     # deep pressed royal blue
CYAN_GLOW = "#5CE1FF"       # Persona 3 Reload butterfly cyan glow

GOLD = "#E4C05A"            # Velvet Room gilded filigree & Roman numerals
GOLD_BRIGHT = "#FFE28A"     # luminous gold display accent
GOLD_BG = "#28210E"         # antique gold tint
BORDER_GOLD = "#8A7130"     # gilded hairline

WHITE_HEX = "#FFFFFF"
TEXT_PRIMARY = "#F1F6FF"    # crisp alabaster white
TEXT_SECONDARY = "#A6BEE8"  # moonlit royal slate
TEXT_MUTED = "#6F89BA"      # calm subtle caption

BORDER_SUBTLE = "#1E387E"   # refined Velvet sapphire hairline
BORDER_HI = "#3A64CA"       # interactive bright cobalt border

MINT = "#4CE39B"            # Drive synced / Bridge online
MINT_BG = "#0C2D27"
AMBER = "#F8CA52"           # pending / warning
AMBER_BG = "#2E240E"
CRIMSON = "#E60012"         # Morgana Companion signature Persona 5 crimson
CRIMSON_HOVER = "#FF1F30"
CRIMSON_BG = "#380D19"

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
C_CYAN = QColor(CYAN_GLOW)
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
C_BLACK = QColor("#040712")


def load_fonts() -> None:
    """Register bundled Persona-style SIL OFL fonts (`Anton`, `Barlow Condensed`, `Arsenal`)."""
    global _FONTS_LOADED
    if _FONTS_LOADED or QGuiApplication.instance() is None:
        return
    _FONTS_LOADED = True
    if FONTS_DIR.is_dir():
        for ttf in sorted(FONTS_DIR.glob("*.ttf")):
            QFontDatabase.addApplicationFont(str(ttf))


def sp(px: float, scale: float, lo: int = 1) -> int:
    return max(lo, int(round(px * scale)))


def velvet_anton_font(px: int, scale: float = 1.0) -> QFont:
    """Heavy Persona display font (`Anton` >= 16px, `Barlow Condensed` ExtraBold below)."""
    load_fonts()
    f = QFont()
    sized = sp(px, scale, 10)
    if sized >= 16:
        f.setFamilies(["Anton", "Barlow Condensed", "Impact", "Arial Black", "DejaVu Sans"])
        f.setWeight(QFont.Weight.Normal)
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 105.0)
    else:
        f.setFamilies(["Barlow Condensed", "Anton", "Segoe UI", "DejaVu Sans"])
        f.setWeight(QFont.Weight.ExtraBold)
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 106.0)
    f.setPixelSize(sized)
    return f


def velvet_display_font(px: int, scale: float = 1.0, bold: bool = True) -> QFont:
    load_fonts()
    f = QFont()
    f.setFamilies(["Barlow Condensed", "Anton", "Arsenal", "Segoe UI", "DejaVu Sans"])
    f.setPixelSize(sp(px, scale, 9))
    f.setWeight(QFont.Weight.ExtraBold if bold else QFont.Weight.DemiBold)
    f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 106.0)
    return f


def velvet_body_font(px: int, scale: float = 1.0, bold: bool = False) -> QFont:
    load_fonts()
    f = QFont()
    f.setFamilies(["Arsenal", "Optima", "Segoe UI", "Liberation Sans", "DejaVu Sans"])
    f.setPixelSize(sp(px, scale, 10))
    f.setWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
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
    """Crisp 4- or 5-point Persona Velvet Room star / sparkle polygon."""
    pts = []
    for i in range(points * 2):
        r = r_out if i % 2 == 0 else r_in
        a = math.pi * i / points - math.pi / 2.0
        pts.append(QPointF(cx + r * math.cos(a), cy + r * math.sin(a)))
    return QPolygonF(pts)


def markdown_preview_html(body_html: str, scale: float = 1.0) -> str:
    """Wrap rendered Markdown HTML in a Velvet Room royal-blue & gold document stylesheet."""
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
        color: {GOLD_BRIGHT};
        font-size: {h1}px;
        border-bottom: 1.5px solid {BORDER_GOLD};
        padding-bottom: 5px;
      }}
      h2 {{ color: {CYAN_GLOW}; font-size: {h2}px; margin-top: 14px; }}
      h3 {{ color: #FFFFFF; font-size: {h3}px; }}
      a {{ color: {CYAN_GLOW}; text-decoration: none; }}
      blockquote {{
        border-left: 3px solid {GOLD};
        background-color: {BG_CARD};
        padding: 7px 11px;
        margin: 8px 0;
        color: {TEXT_SECONDARY};
      }}
      code {{
        background-color: {BG_SURFACE};
        color: {GOLD_BRIGHT};
        padding: 1px 5px;
        border-radius: 4px;
        font-family: "Cascadia Code", "Consolas", monospace;
      }}
      pre {{
        background-color: {BG_RAIL};
        border: 1px solid {BORDER_SUBTLE};
        padding: 9px 12px;
        border-radius: 7px;
        color: {TEXT_PRIMARY};
        font-family: "Cascadia Code", "Consolas", monospace;
      }}
      li {{ margin-bottom: 4px; }}
      hr {{ border: none; border-top: 1px solid {BORDER_SUBTLE}; }}
    </style></head><body>{body_html}</body></html>
    """


def app_qss(scale: float = 1.0) -> str:
    """Global Persona Velvet Room QSS scaled cleanly across 75%..150%."""
    fs_base = sp(13.5, scale, 10)
    fs_sm = sp(12, scale, 9)
    fs_xs = sp(11, scale, 9)
    fs_hd = sp(20, scale, 15)
    fs_sec = sp(13, scale, 10)
    fs_btn = sp(13, scale, 10)
    pad_v = sp(6, scale, 4)
    pad_h = sp(11, scale, 7)
    rad = sp(7, scale, 4)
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
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #081540, stop:0.55 {BG_RAIL}, stop:1 #050D29);
    border-right: 1.5px solid {BORDER_SUBTLE};
}}
QWidget#listPanel {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0B1B4F, stop:1 #071238);
    border-right: 1.5px solid {BORDER_SUBTLE};
}}
QWidget#detailPanel {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0B1B4D, stop:0.6 {BG_PANEL}, stop:1 #061030);
}}
QFrame#velvetCard {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #13286C, stop:1 #0C1B4C);
    border: 1px solid {BORDER_SUBTLE};
    border-top: 1px solid #2A4CA6;
    border-radius: {rad + 2}px;
}}
QFrame#velvetGoldCard {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #152D78, stop:1 #0C1C50);
    border: 1.2px solid {BORDER_GOLD};
    border-top: 1.5px solid {GOLD};
    border-radius: {rad + 2}px;
}}
QWidget#statusStrip {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #060F2E, stop:0.5 #091845, stop:1 #060F2E);
    border-top: 1.5px solid {BORDER_SUBTLE};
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
    color: #FFFFFF;
    font-family: "Anton", "Barlow Condensed", "Impact", sans-serif;
    font-size: {sp(22, scale, 16)}px;
    letter-spacing: 1.2px;
}}
QLabel#brandSubtitle {{
    color: #D2E4FF;
    font-size: {fs_xs}px;
}}
QLabel#heading {{
    color: #FFFFFF;
    font-family: "Anton", "Barlow Condensed", "Impact", sans-serif;
    font-size: {fs_hd}px;
    letter-spacing: 0.7px;
}}
QLabel#sectionLabel {{
    color: {GOLD_BRIGHT};
    font-family: "Barlow Condensed", "Anton", sans-serif;
    font-size: {fs_sec}px;
    font-weight: 800;
    letter-spacing: 1.2px;
}}
QLabel#muted {{
    color: {TEXT_SECONDARY};
    font-size: {fs_sm}px;
}}
QLabel#badgeGold {{
    background-color: {GOLD_BG};
    color: {GOLD_BRIGHT};
    border: 1px solid {GOLD};
    border-radius: {sp(4, scale, 3)}px;
    padding: 2px {sp(8, scale, 5)}px;
    font-family: "Barlow Condensed", sans-serif;
    font-size: {fs_xs}px;
    font-weight: 800;
}}
QLabel#badgeMint {{
    background-color: {MINT_BG};
    color: {MINT};
    border: 1px solid #247E60;
    border-radius: {sp(4, scale, 3)}px;
    padding: 2px {sp(8, scale, 5)}px;
    font-family: "Barlow Condensed", sans-serif;
    font-size: {fs_xs}px;
    font-weight: 800;
}}
QLabel#badgeCrimson {{
    background-color: {CRIMSON_BG};
    color: #FF8DA1;
    border: 1px solid {CRIMSON};
    border-radius: {sp(4, scale, 3)}px;
    padding: 2px {sp(8, scale, 5)}px;
    font-family: "Barlow Condensed", sans-serif;
    font-size: {fs_xs}px;
    font-weight: 800;
}}
QLabel#badgeCobalt {{
    background-color: #102B78;
    color: {CYAN_GLOW};
    border: 1px solid {COBALT_HOVER};
    border-radius: {sp(4, scale, 3)}px;
    padding: 2px {sp(8, scale, 5)}px;
    font-family: "Barlow Condensed", sans-serif;
    font-size: {fs_xs}px;
    font-weight: 800;
}}
QToolTip {{
    background-color: #050D29;
    color: #FFFFFF;
    border: 1.5px solid {GOLD};
    padding: 4px 8px;
    font-family: "Arsenal", "Segoe UI", sans-serif;
    font-size: {fs_sm}px;
}}

/* Inputs — clean Persona Velvet styling with hidden ugly default spin/combo arrows */
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDateTimeEdit {{
    background-color: #091742;
    color: {TEXT_PRIMARY};
    border: 1.5px solid {BORDER_SUBTLE};
    border-radius: {rad}px;
    padding: {pad_v}px {pad_h}px;
    selection-background-color: {COBALT};
    selection-color: #FFFFFF;
}}
QLineEdit:hover, QPlainTextEdit:hover, QTextEdit:hover, QComboBox:hover, QSpinBox:hover, QDateTimeEdit:hover {{
    border: 1.5px solid {BORDER_HI};
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDateTimeEdit:focus {{
    border: 1.5px solid {CYAN_GLOW};
    background-color: #0D205A;
}}
QLineEdit:disabled, QSpinBox:disabled, QDateTimeEdit:disabled, QComboBox:disabled {{
    background-color: #061030;
    color: {TEXT_MUTED};
    border: 1.2px solid #132559;
}}
QLineEdit#omnibox {{
    background-color: #061033;
    border: 1.6px solid {BORDER_HI};
    border-radius: {sp(9, scale, 6)}px;
    padding: {sp(7, scale, 5)}px {sp(14, scale, 9)}px;
    font-size: {sp(14, scale, 11)}px;
    color: #FFFFFF;
}}
QLineEdit#omnibox:focus {{
    border: 1.8px solid {GOLD_BRIGHT};
    background-color: #0B1B52;
}}
QSpinBox, QDateTimeEdit {{
    padding-right: {spin_w + 6}px;
}}
QSpinBox::up-button, QDateTimeEdit::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: {spin_w}px;
    background-color: #13286B;
    border-left: 1px solid {BORDER_SUBTLE};
    border-bottom: 1px solid #0E1F54;
    border-top-right-radius: 6px;
}}
QSpinBox::down-button, QDateTimeEdit::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: {spin_w}px;
    background-color: #13286B;
    border-left: 1px solid {BORDER_SUBTLE};
    border-bottom-right-radius: 6px;
}}
QSpinBox::up-button:hover, QDateTimeEdit::up-button:hover,
QSpinBox::down-button:hover, QDateTimeEdit::down-button:hover {{
    background-color: {COBALT};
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
    background-color: #0A1847;
    color: #FFFFFF;
    border: 1.5px solid {GOLD};
    selection-background-color: {COBALT};
    selection-color: #FFFFFF;
    outline: none;
}}

/* Fallback styling for standard QPushButton (most buttons use VelvetFluidButton) */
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
    border: 1.2px solid {CYAN_GLOW};
}}
QPushButton#pillBtn {{
    background-color: #0C1E55;
    border: 1.2px solid {BORDER_SUBTLE};
    border-radius: {sp(11, scale, 8)}px;
    padding: {sp(4, scale, 2)}px {sp(9, scale, 6)}px;
    font-size: {fs_xs}px;
}}
QPushButton#pillBtn:hover {{
    background-color: {BG_SURFACE};
    border: 1.2px solid {GOLD};
}}
QPushButton#pillBtn[active="true"] {{
    background-color: {GOLD_BG};
    color: {GOLD_BRIGHT};
    border: 1.4px solid {GOLD_BRIGHT};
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
    background-color: #13286B;
}}
QTreeWidget::item:selected, QListWidget::item:selected {{
    background-color: {BG_SELECTED};
    border-left: 3px solid {GOLD_BRIGHT};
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
    background-color: #091640;
    border-radius: {rad}px;
}}
QTabBar::tab {{
    background-color: #071236;
    color: {TEXT_SECONDARY};
    border: 1px solid {BORDER_SUBTLE};
    border-bottom: none;
    padding: {sp(7, scale, 4)}px {sp(14, scale, 9)}px;
    margin-right: 4px;
    border-top-left-radius: {sp(6, scale, 4)}px;
    border-top-right-radius: {sp(6, scale, 4)}px;
    font-family: "Barlow Condensed", sans-serif;
    font-size: {fs_btn}px;
    font-weight: 800;
    letter-spacing: 0.5px;
}}
QTabBar::tab:selected {{
    background-color: #102463;
    color: #FFFFFF;
    border-top: 2.5px solid {GOLD_BRIGHT};
    border-left: 1px solid {BORDER_HI};
    border-right: 1px solid {BORDER_HI};
}}
QTabBar::tab:hover:!selected {{
    background-color: #0E2058;
}}

/* Progress */
QProgressBar {{
    background-color: #061030;
    border: 1.2px solid {BORDER_SUBTLE};
    border-radius: {sp(5, scale, 3)}px;
    text-align: center;
    color: #FFFFFF;
    height: {sp(17, scale, 13)}px;
    font-size: {fs_xs}px;
    font-weight: bold;
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {COBALT}, stop:0.65 {CYAN_GLOW}, stop:1 {GOLD_BRIGHT});
    border-radius: {sp(4, scale, 2)}px;
}}

/* Menus & Splitters */
QMenu {{
    background-color: #08153E;
    color: #FFFFFF;
    border: 1.6px solid #FFFFFF;
    padding: 5px 0px;
    font-family: "Barlow Condensed", "Arsenal", sans-serif;
    font-size: {sp(14, scale, 11)}px;
    font-weight: bold;
}}
QMenu::item {{
    padding: {sp(6, scale, 4)}px {sp(24, scale, 15)}px {sp(6, scale, 4)}px {sp(14, scale, 9)}px;
    border-left: 4px solid transparent;
}}
QMenu::item:selected {{
    background-color: {COBALT};
    border-left: 4px solid {GOLD_BRIGHT};
}}
QMenu::separator {{
    height: 1.5px;
    background-color: {GOLD};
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
    background: #2748A3;
    border-radius: {max(2, sb // 2)}px;
    min-height: 26px;
}}
QScrollBar::handle:vertical:hover {{
    background: {CYAN_GLOW};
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
    background: #2748A3;
    border-radius: {max(2, sb // 2)}px;
    min-width: 26px;
}}
"""
