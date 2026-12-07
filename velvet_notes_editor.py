"""Velvet Notes Windows full-screen distraction-free Editor, HSV Color Picker & Dialogs.

Mirrors Android's `EditorScreen.kt`, `EditorViewModel.kt`, `HsvColorPicker.kt`, and
`NewNoteDialog` / `DocumentOptionsDialog` in Persona 3 Reload styling with floating
pill overlays over a 95%+ distraction-free vector canvas.
"""

from __future__ import annotations

import io
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QBuffer, QEvent, QIODevice, QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QImage,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPen,
)
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from motion import FrameTicker, Spring, clamp
from settings_store import SettingsStore
from velvet_notes_canvas import HandwritingCanvasWidget
from velvet_notes_engine import (
    LassoClipboard,
    LassoController,
    LassoSelection,
    RecognizedShapeType,
    UndoRedoManager,
    argb_to_hsv,
    hsv_to_argb,
    parse_hex_rgb,
    to_hex_rgb,
)
from velvet_notes_model import (
    HIGHLIGHTER_PRESETS,
    INK_PRESETS_DARK_PAPER,
    INK_PRESETS_LIGHT_PAPER,
    CanvasImageItem,
    CanvasInteractionMode,
    CanvasTextBox,
    CanvasToolState,
    InfiniteExportMode,
    NoteDocument,
    NotePage,
    PageMode,
    PageSizePreset,
    PageTemplateConfig,
    PaperColor,
    PaperTemplate,
    PenTool,
    VectorStroke,
    VelvetNotesRepo,
    now_ms,
)
from velvet_notes_render import (
    export_note_to_pdf,
    qcolor_from_argb,
    render_pdf_page_qimage,
)
from velvet_notes_shortcuts import (
    PenTabletShortcutsDialog,
    key_event_to_portable,
    match_shortcut_action,
    resolve_shortcuts,
)


# ---------------------------------------------------------------------------
# Compact P3R Styling Helpers for Floating Editor Overlays
# ---------------------------------------------------------------------------
_PILL_FRAME_QSS = """
QFrame#velvetEditorPill {
    background-color: rgba(2, 11, 31, 236);
    border: 1.5px solid rgba(46, 169, 232, 185);
    border-radius: 22px;
}
QFrame#velvetEditorPopover {
    background-color: rgba(7, 29, 78, 248);
    border: 1.5px solid rgba(22, 207, 251, 195);
    border-radius: 18px;
}
QFrame#velvetPageStrip {
    background-color: rgba(2, 11, 31, 240);
    border: 1px solid #14428A;
    border-top-left-radius: 16px;
    border-bottom-left-radius: 16px;
}
QFrame#velvetToastPill {
    background-color: rgba(7, 29, 78, 245);
    border: 1.5px solid #16CFFB;
    border-radius: 14px;
}
"""


def _pill_btn(
    text: str,
    tooltip: str = "",
    *,
    checkable: bool = False,
    min_w: int = 34,
    height: int = 32,
    accent_crimson: bool = False,
) -> QPushButton:
    btn = QPushButton(text)
    btn.setCheckable(checkable)
    btn.setToolTip(tooltip or text)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    btn.setMinimumWidth(min_w)
    btn.setFixedHeight(height)
    fg = "#FF4D6D" if accent_crimson else "#F0FAFF"
    btn.setStyleSheet(f"""
        QPushButton {{
            background: transparent;
            color: {fg};
            border: 1px solid transparent;
            border-radius: 15px;
            padding: 0 9px;
            font-size: 12px;
            font-weight: 700;
        }}
        QPushButton:hover {{
            background: rgba(22, 207, 251, 36);
            border-color: rgba(22, 207, 251, 120);
        }}
        QPushButton:checked {{
            background: #16CFFB;
            color: #041029;
            border-color: #77FEFC;
        }}
        QPushButton:disabled {{
            color: #466692;
        }}
    """)
    return btn


def _chip_btn(text: str, *, checkable: bool = True) -> QPushButton:
    btn = QPushButton(text)
    btn.setCheckable(checkable)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    btn.setStyleSheet("""
        QPushButton {
            background: #0B296B;
            color: #DCEEFF;
            border: 1px solid #14428A;
            border-radius: 12px;
            padding: 5px 11px;
            font-size: 11.5px;
            font-weight: 600;
        }
        QPushButton:hover {
            border-color: #2EA9E8;
            background: #10378C;
        }
        QPushButton:checked {
            background: #16CFFB;
            color: #041029;
            border-color: #77FEFC;
            font-weight: 800;
        }
    """)
    return btn


class _ColorDotButton(QPushButton):
    def __init__(self, argb: int, size: int = 24, removable: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.argb = argb
        self._size = size
        self._selected = False
        self._removable = removable
        self._hovered = False
        self._pressed = False
        self._scale_spring = Spring(1.0, stiffness=540.0)
        self._glow_spring = Spring(0.0, stiffness=440.0)
        self._ticker = FrameTicker(self._on_anim_frame, self, interval_ms=8)
        self.setFixedSize(size + 4, size + 4)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip(to_hex_rgb(argb) + (" (klik kanan untuk hapus favorit)" if removable else ""))

    def _sync_targets(self) -> None:
        if self._pressed:
            self._scale_spring.target = 0.88
        elif self._hovered:
            self._scale_spring.target = 1.10
        elif self._selected:
            self._scale_spring.target = 1.04
        else:
            self._scale_spring.target = 1.0
        self._glow_spring.target = 1.0 if (self._selected or self._hovered) else 0.0
        self._ticker.start()

    def _on_anim_frame(self, dt: float) -> bool:
        m1 = self._scale_spring.step(dt)
        m2 = self._glow_spring.step(dt)
        self.update()
        return m1 or m2

    def set_selected(self, sel: bool) -> None:
        self._selected = sel
        self._sync_targets()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self._sync_targets()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._pressed = False
        self._sync_targets()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        self._pressed = True
        self._sync_targets()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._pressed = False
        self._sync_targets()
        super().mouseReleaseEvent(event)

    def hideEvent(self, event) -> None:
        self._ticker.stop()
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx, cy = self.width() * 0.5, self.height() * 0.5
        base_rad = (self._size - 5.0) * 0.5
        rad = base_rad * clamp(self._scale_spring.value, 0.78, 1.18)
        glow = clamp(self._glow_spring.value, 0.0, 1.0)

        if glow > 0.02:
            halo_alpha = int(round((110 if self._selected else 65) * glow))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(22, 207, 251, halo_alpha))
            p.drawEllipse(QPointF(cx, cy), rad + 3.0 * glow, rad + 3.0 * glow)

        p.setBrush(qcolor_from_argb(self.argb, 255))
        if self._selected:
            p.setPen(QPen(QColor("#16CFFB"), 2.4))
        else:
            p.setPen(QPen(QColor(255, 255, 255, int(145 + 75 * glow)), 1.3))
        p.drawEllipse(QPointF(cx, cy), rad, rad)
        p.end()


# ---------------------------------------------------------------------------
# Full Interactive HSV Color Picker (1:1 port of Android HsvColorPicker.kt)
# ---------------------------------------------------------------------------
class _SvSquareWidget(QWidget):
    sv_changed = pyqtSignal(float, float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._hue = 200.0
        self._sat = 0.8
        self._val = 0.8
        self.setFixedHeight(124)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def set_hsv(self, h: float, s: float, v: float) -> None:
        self._hue = float(h) % 360.0
        self._sat = max(0.0, min(1.0, float(s)))
        self._val = max(0.0, min(1.0, float(v)))
        self.update()

    def _emit_at(self, pos: QPointF) -> None:
        w = max(1.0, float(self.width()))
        h = max(1.0, float(self.height()))
        s = max(0.0, min(1.0, pos.x() / w))
        v = max(0.0, min(1.0, 1.0 - pos.y() / h))
        self._sat, self._val = s, v
        self.update()
        self.sv_changed.emit(s, v)

    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._emit_at(e.position())

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if e.buttons() & Qt.MouseButton.LeftButton:
            self._emit_at(e.position())

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.0, 0.0, float(self.width()), float(self.height()))

        pure = qcolor_from_argb(hsv_to_argb(self._hue, 1.0, 1.0))
        grad_h = QLinearGradient(0.0, 0.0, rect.width(), 0.0)
        grad_h.setColorAt(0.0, QColor("#FFFFFF"))
        grad_h.setColorAt(1.0, pure)
        p.fillRect(rect, grad_h)

        grad_v = QLinearGradient(0.0, 0.0, 0.0, rect.height())
        grad_v.setColorAt(0.0, QColor(0, 0, 0, 0))
        grad_v.setColorAt(1.0, QColor(0, 0, 0, 255))
        p.fillRect(rect, grad_v)

        p.setPen(QPen(QColor("#2EA9E8"), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(rect.adjusted(0.5, 0.5, -0.5, -0.5))

        cx = self._sat * rect.width()
        cy = (1.0 - self._val) * rect.height()
        p.setPen(QPen(QColor(0, 0, 0, 175), 3.0))
        p.drawEllipse(QPointF(cx, cy), 8.5, 8.5)
        p.setPen(QPen(QColor("#FFFFFF"), 2.0))
        p.drawEllipse(QPointF(cx, cy), 6.5, 6.5)
        p.end()


class _HueBarWidget(QWidget):
    hue_changed = pyqtSignal(float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._hue = 200.0
        self.setFixedHeight(22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_hue(self, h: float) -> None:
        self._hue = float(h) % 360.0
        self.update()

    def _emit_at(self, pos: QPointF) -> None:
        w = max(1.0, float(self.width()))
        h = max(0.0, min(1.0, pos.x() / w)) * 360.0
        self._hue = h
        self.update()
        self.hue_changed.emit(h)

    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._emit_at(e.position())

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if e.buttons() & Qt.MouseButton.LeftButton:
            self._emit_at(e.position())

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.0, 2.0, float(self.width()), float(self.height() - 4))
        grad = QLinearGradient(0.0, 0.0, rect.width(), 0.0)
        for stop, col in (
            (0.0 / 6.0, "#FF0000"),
            (1.0 / 6.0, "#FFFF00"),
            (2.0 / 6.0, "#00FF00"),
            (3.0 / 6.0, "#00FFFF"),
            (4.0 / 6.0, "#0000FF"),
            (5.0 / 6.0, "#FF00FF"),
            (1.0, "#FF0000"),
        ):
            grad.setColorAt(stop, QColor(col))
        p.setPen(QPen(QColor("#14428A"), 1.0))
        p.setBrush(grad)
        p.drawRoundedRect(rect, 9.0, 9.0)

        x = max(8.0, min(rect.width() - 8.0, (self._hue / 360.0) * rect.width()))
        cy = self.height() * 0.5
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(x, cy), 8.5, 8.5)
        p.setBrush(qcolor_from_argb(hsv_to_argb(self._hue, 1.0, 1.0)))
        p.drawEllipse(QPointF(x, cy), 5.5, 5.5)
        p.end()


class HsvColorPickerWidget(QWidget):
    color_selected = pyqtSignal(int)
    opacity_changed = pyqtSignal(float)
    pin_favorite_requested = pyqtSignal(int)
    remove_favorite_requested = pyqtSignal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color_argb: int = 0xFF102A43
        self._hue, self._sat, self._val = argb_to_hsv(self._color_argb)
        self._opacity: float = 1.0
        self._op_min: float = 0.20
        self._op_max: float = 1.0
        self._updating_hex = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        # Swatches row (presets + custom favorites + "+ Simpan")
        self._swatch_row = QHBoxLayout()
        self._swatch_row.setSpacing(6)
        lay.addLayout(self._swatch_row)

        self._sv = _SvSquareWidget()
        self._sv.sv_changed.connect(self._on_sv_changed)
        lay.addWidget(self._sv)

        self._hue_bar = _HueBarWidget()
        self._hue_bar.hue_changed.connect(self._on_hue_changed)
        lay.addWidget(self._hue_bar)

        # Opacity + preview + hex row
        bottom = QHBoxLayout()
        bottom.setSpacing(8)

        self._preview = QFrame()
        self._preview.setFixedSize(34, 34)
        bottom.addWidget(self._preview)

        op_col = QVBoxLayout()
        op_col.setSpacing(2)
        self._lbl_opacity = QLabel("Opasitas: 100%")
        self._lbl_opacity.setStyleSheet("color: #9AD3F5; font-size: 11px;")
        op_col.addWidget(self._lbl_opacity)
        self._sl_opacity = QSlider(Qt.Orientation.Horizontal)
        self._sl_opacity.setRange(14, 100)
        self._sl_opacity.valueChanged.connect(self._on_opacity_slider)
        op_col.addWidget(self._sl_opacity)
        bottom.addLayout(op_col, 1)

        self._edit_hex = QLineEdit("#102A43")
        self._edit_hex.setFixedWidth(92)
        self._edit_hex.setMaxLength(7)
        self._edit_hex.setPlaceholderText("#16CFFB")
        self._edit_hex.textEdited.connect(self._on_hex_edited)
        bottom.addWidget(self._edit_hex)

        lay.addLayout(bottom)

    def bind(
        self,
        *,
        color_argb: int,
        opacity: float,
        op_min: float,
        op_max: float,
        presets: list[int],
        favorites: list[int],
    ) -> None:
        self._color_argb = color_argb
        self._opacity = max(op_min, min(op_max, float(opacity)))
        self._op_min, self._op_max = op_min, op_max

        comp = hsv_to_argb(self._hue, self._sat, self._val)
        if (comp & 0x00FFFFFF) != (color_argb & 0x00FFFFFF):
            h, s, v = argb_to_hsv(color_argb)
            if s > 0.01:
                self._hue = h
            self._sat, self._val = s, v
        self._sv.set_hsv(self._hue, self._sat, self._val)
        self._hue_bar.set_hue(self._hue)

        self._sl_opacity.blockSignals(True)
        self._sl_opacity.setRange(int(round(op_min * 100)), int(round(op_max * 100)))
        self._sl_opacity.setValue(int(round(self._opacity * 100)))
        self._sl_opacity.blockSignals(False)
        self._lbl_opacity.setText(f"Opasitas: {int(round(self._opacity * 100))}%")

        if not self._updating_hex:
            expected = to_hex_rgb(color_argb)
            if self._edit_hex.text().upper() != expected:
                self._edit_hex.setText(expected)

        self._refresh_preview()
        self._rebuild_swatches(presets, favorites)

    def _rebuild_swatches(self, presets: list[int], favorites: list[int]) -> None:
        while self._swatch_row.count():
            item = self._swatch_row.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        cur_rgb = self._color_argb & 0x00FFFFFF
        for c in presets:
            dot = _ColorDotButton(c, size=24)
            dot.set_selected((c & 0x00FFFFFF) == cur_rgb)
            dot.clicked.connect(lambda _=False, col=c: self.color_selected.emit(col))
            self._swatch_row.addWidget(dot)

        if favorites:
            sep = QFrame()
            sep.setFixedSize(1, 18)
            sep.setStyleSheet("background: #14428A;")
            self._swatch_row.addWidget(sep)
            for c in favorites:
                dot = _ColorDotButton(c, size=24, removable=True)
                dot.set_selected((c & 0x00FFFFFF) == cur_rgb)
                dot.clicked.connect(lambda _=False, col=c: self.color_selected.emit(col))
                dot.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                dot.customContextMenuRequested.connect(
                    lambda _pt, col=c: self.remove_favorite_requested.emit(col)
                )
                self._swatch_row.addWidget(dot)

        btn_pin = _chip_btn("+ Simpan", checkable=False)
        btn_pin.clicked.connect(lambda: self.pin_favorite_requested.emit(self._color_argb))
        self._swatch_row.addWidget(btn_pin)
        self._swatch_row.addStretch(1)

    def _refresh_preview(self) -> None:
        c = qcolor_from_argb(self._color_argb, int(round(self._opacity * 255)))
        self._preview.setStyleSheet(
            f"background: rgba({c.red()},{c.green()},{c.blue()},{c.alpha()});"
            "border: 1.5px solid #16CFFB; border-radius: 9px;"
        )

    def _on_sv_changed(self, s: float, v: float) -> None:
        self._sat, self._val = s, v
        argb = hsv_to_argb(self._hue, self._sat, self._val)
        self._color_argb = argb
        self._edit_hex.setText(to_hex_rgb(argb))
        self._refresh_preview()
        self.color_selected.emit(argb)

    def _on_hue_changed(self, h: float) -> None:
        self._hue = h
        self._sv.set_hsv(self._hue, self._sat, self._val)
        argb = hsv_to_argb(self._hue, self._sat, self._val)
        self._color_argb = argb
        self._edit_hex.setText(to_hex_rgb(argb))
        self._refresh_preview()
        self.color_selected.emit(argb)

    def _on_opacity_slider(self, val: int) -> None:
        self._opacity = val / 100.0
        self._lbl_opacity.setText(f"Opasitas: {val}%")
        self._refresh_preview()
        self.opacity_changed.emit(self._opacity)

    def _on_hex_edited(self, text: str) -> None:
        parsed = parse_hex_rgb(text)
        if parsed is None:
            return
        self._updating_hex = True
        try:
            h, s, v = argb_to_hsv(parsed)
            if s > 0.01:
                self._hue = h
            self._sat, self._val = s, v
            self._color_argb = parsed
            self._sv.set_hsv(self._hue, self._sat, self._val)
            self._hue_bar.set_hue(self._hue)
            self._refresh_preview()
            self.color_selected.emit(parsed)
        finally:
            self._updating_hex = False


# ---------------------------------------------------------------------------
# Dialogs (NewNoteDialog, InsertTextDialog, DocOptionsDialog, LassoRecolorDialog)
# ---------------------------------------------------------------------------
class NewNoteDialog(QDialog):
    """Exact Windows mirror of Android's `NewNoteDialog` (Title, Folder, Mode, Size, Template, Paper)."""

    def __init__(
        self,
        existing_folders: list[str],
        initial_folder: str = "Velvet Notes",
        default_template: PaperTemplate = PaperTemplate.LINED,
        default_paper: PaperColor = PaperColor.CREAM,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Buat Catatan Tulis Tangan — Velvet Notes")
        self.setMinimumWidth(520)
        self.result_payload: dict | None = None

        self._mode = PageMode.PAGED
        self._size = PageSizePreset.A4_PORTRAIT
        self._template = default_template
        self._paper = default_paper

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        hdr = QLabel("Buat Catatan Tulis Tangan")
        hdr.setObjectName("heading")
        lay.addWidget(hdr)

        lay.addWidget(QLabel("Judul Catatan:"))
        self._edit_title = QLineEdit()
        self._edit_title.setPlaceholderText("mis. Catatan OSPF & Routing")
        lay.addWidget(self._edit_title)

        lay.addWidget(QLabel("Folder Mata Kuliah (Sync Drive & Android):"))
        self._edit_folder = QLineEdit(initial_folder or "Velvet Notes")
        self._edit_folder.setPlaceholderText("Semester_3/JarKom")
        lay.addWidget(self._edit_folder)

        if existing_folders:
            chip_row = QHBoxLayout()
            chip_row.setSpacing(5)
            for f in existing_folders[:6]:
                b = _chip_btn(f, checkable=False)
                b.clicked.connect(lambda _=False, path=f: self._edit_folder.setText(path))
                chip_row.addWidget(b)
            chip_row.addStretch(1)
            lay.addLayout(chip_row)

        lay.addWidget(QLabel("Mode Kanvas:"))
        mode_row = QHBoxLayout()
        self._mode_btns: dict[PageMode, QPushButton] = {}
        for m in (PageMode.PAGED, PageMode.INFINITE):
            b = _chip_btn(m.label)
            b.setChecked(m == self._mode)
            b.clicked.connect(lambda _=False, mode=m: self._select_mode(mode))
            self._mode_btns[m] = b
            mode_row.addWidget(b)
        mode_row.addStretch(1)
        lay.addLayout(mode_row)

        self._size_box = QWidget()
        s_lay = QVBoxLayout(self._size_box)
        s_lay.setContentsMargins(0, 0, 0, 0)
        s_lay.setSpacing(6)
        s_lay.addWidget(QLabel("Ukuran Halaman:"))
        size_row = QHBoxLayout()
        self._size_btns: dict[PageSizePreset, QPushButton] = {}
        for ps in (
            PageSizePreset.A4_PORTRAIT,
            PageSizePreset.A4_LANDSCAPE,
            PageSizePreset.B5_PORTRAIT,
            PageSizePreset.B5_LANDSCAPE,
        ):
            b = _chip_btn(ps.label)
            b.setChecked(ps == self._size)
            b.clicked.connect(lambda _=False, preset=ps: self._select_size(preset))
            self._size_btns[ps] = b
            size_row.addWidget(b)
        size_row.addStretch(1)
        s_lay.addLayout(size_row)
        lay.addWidget(self._size_box)

        lay.addWidget(QLabel("Template Kertas:"))
        tpl_row = QHBoxLayout()
        self._tpl_btns: dict[PaperTemplate, QPushButton] = {}
        for t in PaperTemplate:
            b = _chip_btn(t.label)
            b.setChecked(t == self._template)
            b.clicked.connect(lambda _=False, tpl=t: self._select_template(tpl))
            self._tpl_btns[t] = b
            tpl_row.addWidget(b)
        tpl_row.addStretch(1)
        lay.addLayout(tpl_row)

        lay.addWidget(QLabel("Warna Kertas:"))
        paper_row = QHBoxLayout()
        self._paper_btns: dict[PaperColor, QPushButton] = {}
        for pc in PaperColor:
            b = QPushButton(pc.label)
            b.setCheckable(True)
            b.setChecked(pc == self._paper)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            bg_hex = to_hex_rgb(pc.bg_argb)
            fg_hex = to_hex_rgb(pc.default_ink_argb)
            b.setStyleSheet(f"""
                QPushButton {{
                    background: {bg_hex};
                    color: {fg_hex};
                    border: 2px solid #14428A;
                    border-radius: 10px;
                    padding: 9px 12px;
                    font-weight: 700;
                }}
                QPushButton:checked {{
                    border: 2.5px solid #16CFFB;
                }}
            """)
            b.clicked.connect(lambda _=False, col=pc: self._select_paper(col))
            self._paper_btns[pc] = b
            paper_row.addWidget(b, 1)
        lay.addLayout(paper_row)

        btns = QHBoxLayout()
        btns.addStretch(1)
        btn_cancel = QPushButton("Batal")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("Buat & Mulai Menulis")
        btn_ok.setObjectName("primaryBtn")
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(self._submit)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_ok)
        lay.addLayout(btns)

    def _select_mode(self, m: PageMode) -> None:
        self._mode = m
        for k, b in self._mode_btns.items():
            b.setChecked(k == m)
        self._size_box.setVisible(m == PageMode.PAGED)

    def _select_size(self, ps: PageSizePreset) -> None:
        self._size = ps
        for k, b in self._size_btns.items():
            b.setChecked(k == ps)

    def _select_template(self, t: PaperTemplate) -> None:
        self._template = t
        for k, b in self._tpl_btns.items():
            b.setChecked(k == t)

    def _select_paper(self, pc: PaperColor) -> None:
        self._paper = pc
        for k, b in self._paper_btns.items():
            b.setChecked(k == pc)

    def _submit(self) -> None:
        title = self._edit_title.text().strip() or f"Catatan {datetime.now().strftime('%d %b %H-%M')}"
        self.result_payload = {
            "title": title,
            "folder": self._edit_folder.text().strip() or "Velvet Notes",
            "mode": self._mode,
            "page_size": PageSizePreset.INFINITE if self._mode == PageMode.INFINITE else self._size,
            "template": PageTemplateConfig(style=self._template, paper_color=self._paper),
        }
        self.accept()


class InsertTextDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Sisipkan Kotak Teks")
        self.setMinimumWidth(380)
        self.result_data: tuple[str, float, bool] | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        self._edit = QPlainTextEdit()
        self._edit.setPlaceholderText("Ketik judul, rumus, atau catatan...")
        self._edit.setFixedHeight(96)
        lay.addWidget(self._edit)

        row = QHBoxLayout()
        self._lbl_size = QLabel("Ukuran: 16pt")
        row.addWidget(self._lbl_size)
        self._sl_size = QSlider(Qt.Orientation.Horizontal)
        self._sl_size.setRange(10, 44)
        self._sl_size.setValue(16)
        self._sl_size.valueChanged.connect(lambda v: self._lbl_size.setText(f"Ukuran: {v}pt"))
        row.addWidget(self._sl_size, 1)
        self._chk_bold = QCheckBox("Tebal (Bold)")
        row.addWidget(self._chk_bold)
        lay.addLayout(row)

        btns = QHBoxLayout()
        btns.addStretch(1)
        b_cancel = QPushButton("Batal")
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("Sisipkan")
        b_ok.setObjectName("primaryBtn")
        b_ok.clicked.connect(self._ok)
        btns.addWidget(b_cancel)
        btns.addWidget(b_ok)
        lay.addLayout(btns)

    def _ok(self) -> None:
        txt = self._edit.toPlainText().strip()
        if not txt:
            return
        self.result_data = (txt, float(self._sl_size.value()), self._chk_bold.isChecked())
        self.accept()


class DocumentOptionsDialog(QDialog):
    """Mirror of Android's DocumentOptionsDialog (Template, Paper Color, Export options, Sync & Open PDF)."""

    template_changed = pyqtSignal(object, object)          # (PaperTemplate | None, PaperColor | None)
    export_midnight_toggled = pyqtSignal(bool)
    infinite_export_changed = pyqtSignal(object)           # InfiniteExportMode
    save_now_requested = pyqtSignal()
    open_pdf_requested = pyqtSignal()
    open_shortcuts_requested = pyqtSignal()

    def __init__(self, doc: NoteDocument, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Opsi Dokumen — {doc.title}")
        self.setMinimumWidth(480)
        self._doc = doc

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hdr = QLabel(doc.title)
        hdr.setObjectName("heading")
        lay.addWidget(hdr)
        sub = QLabel(f"{doc.mode.label}  ·  {doc.linked_pdf_rel_path}")
        sub.setObjectName("muted")
        lay.addWidget(sub)

        if doc.mode != PageMode.PDF_ANNOTATION:
            lay.addWidget(QLabel("Template Kertas:"))
            t_row = QHBoxLayout()
            self._t_btns: dict[PaperTemplate, QPushButton] = {}
            for t in PaperTemplate:
                b = _chip_btn(t.label)
                b.setChecked(doc.template.style == t)
                b.clicked.connect(lambda _=False, tpl=t: self._pick_tpl(tpl))
                self._t_btns[t] = b
                t_row.addWidget(b)
            lay.addLayout(t_row)

            lay.addWidget(QLabel("Warna Kertas:"))
            p_row = QHBoxLayout()
            self._p_btns: dict[PaperColor, QPushButton] = {}
            for pc in PaperColor:
                b = _chip_btn(pc.label)
                b.setChecked(doc.template.paper_color == pc)
                b.clicked.connect(lambda _=False, col=pc: self._pick_paper(col))
                self._p_btns[pc] = b
                p_row.addWidget(b, 1)
            lay.addLayout(p_row)

            chk_light = QCheckBox("Ekspor Kertas Gelap (Midnight) jadi PDF Putih Siap Cetak")
            chk_light.setChecked(doc.export_midnight_as_light)
            chk_light.toggled.connect(self.export_midnight_toggled.emit)
            lay.addWidget(chk_light)

        if doc.mode == PageMode.INFINITE:
            lay.addWidget(QLabel("Mode Ekspor PDF Kanvas Bebas:"))
            ie_row = QHBoxLayout()
            self._ie_btns: dict[InfiniteExportMode, QPushButton] = {}
            for mode in InfiniteExportMode:
                b = _chip_btn(mode.label)
                b.setChecked(doc.infinite_export_mode == mode)
                b.clicked.connect(lambda _=False, m=mode: self._pick_inf_mode(m))
                self._ie_btns[mode] = b
                ie_row.addWidget(b, 1)
            lay.addLayout(ie_row)

        act_row = QHBoxLayout()
        btn_save = QPushButton("Simpan & Ekspor PDF Sekarang")
        btn_save.setObjectName("primaryBtn")
        btn_save.clicked.connect(lambda: (self.save_now_requested.emit(), self.accept()))
        btn_open = QPushButton("Buka PDF di Windows")
        btn_open.clicked.connect(lambda: (self.open_pdf_requested.emit(), self.accept()))
        act_row.addWidget(btn_save, 1)
        act_row.addWidget(btn_open)
        lay.addLayout(act_row)

        close_row = QHBoxLayout()
        btn_sc = QPushButton("⌨ Shortcut Pen Tablet & Keyboard…")
        btn_sc.clicked.connect(lambda: (self.accept(), self.open_shortcuts_requested.emit()))
        close_row.addWidget(btn_sc)
        close_row.addStretch(1)
        b_close = QPushButton("Tutup")
        b_close.clicked.connect(self.accept)
        close_row.addWidget(b_close)
        lay.addLayout(close_row)

    def _pick_tpl(self, t: PaperTemplate) -> None:
        for k, b in self._t_btns.items():
            b.setChecked(k == t)
        self.template_changed.emit(t, None)

    def _pick_paper(self, pc: PaperColor) -> None:
        for k, b in self._p_btns.items():
            b.setChecked(k == pc)
        self.template_changed.emit(None, pc)

    def _pick_inf_mode(self, m: InfiniteExportMode) -> None:
        for k, b in self._ie_btns.items():
            b.setChecked(k == m)
        self.infinite_export_changed.emit(m)


class LassoRecolorDialog(QDialog):
    def __init__(self, palette: list[int], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Ganti Warna Coretan Terpilih")
        self.chosen_argb: int | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        lay.addWidget(QLabel("Pilih warna baru untuk coretan & teks terpilih:"))
        row = QHBoxLayout()
        row.setSpacing(8)
        for c in palette:
            dot = _ColorDotButton(c, size=34)
            dot.clicked.connect(lambda _=False, col=c: self._pick(col))
            row.addWidget(dot)
        lay.addLayout(row)
        b = QPushButton("Batal")
        b.clicked.connect(self.reject)
        lay.addWidget(b, alignment=Qt.AlignmentFlag.AlignRight)

    def _pick(self, argb: int) -> None:
        self.chosen_argb = argb
        self.accept()


# ---------------------------------------------------------------------------
# VelvetNotesEditorWidget (Full-Screen Distraction-Free Vector Note Editor)
# ---------------------------------------------------------------------------
class VelvetNotesEditorWidget(QWidget):
    """Complete Windows port of Android's Velvet Notes EditorScreen + EditorViewModel."""

    back_requested = pyqtSignal()
    document_saved = pyqtSignal(str)          # linked_pdf_rel_path
    open_pdf_external = pyqtSignal(str)       # absolute PDF path
    status_feedback = pyqtSignal(str, str)    # message, tone

    def __init__(self, settings: SettingsStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self._repo: VelvetNotesRepo | None = None
        self._doc: NoteDocument | None = None
        self._current_page_idx: int = 0
        self._undo_managers: dict[int, UndoRedoManager] = {}
        self._pdf_cache: dict[int, tuple[int, QImage]] = {}
        self._tool_colors: dict[PenTool, int] = {}
        self._tool_widths: dict[PenTool, float] = {}
        self._quick_colors: list[int] = list(INK_PRESETS_LIGHT_PAPER[:3])
        self._custom_favorites: list[int] = []
        self._tool_state = CanvasToolState()
        self._last_draw_tool: PenTool = PenTool.BALLPOINT
        self._last_eraser_tool: PenTool = PenTool.ERASER_STROKE
        self._active_shortcuts: dict[str, list[str]] = {}
        self._lasso = LassoSelection()
        self._toolbar_collapsed = False
        self._pen_popover_open = False
        self._page_strip_open = False
        self._has_unsaved = False
        self._page_undo_state: tuple[str, int, NotePage | None, UndoRedoManager | None] | None = None
        self._toast_action_cb: Callable[[], None] | None = None
        self._vector_clipboard: LassoClipboard | None = None
        self._os_clipboard_img_key: int | None = None

        self.setStyleSheet(_PILL_FRAME_QSS)
        self._build_ui()
        self._setup_timers_and_shortcuts()

    def _build_ui(self) -> None:
        # Full-bleed vector canvas fills 100% of editor area
        self.canvas = HandwritingCanvasWidget(self)
        self.canvas.stroke_committed.connect(self._on_stroke_committed)
        self.canvas.page_mutated.connect(self._on_page_mutated)
        self.canvas.lasso_selection_changed.connect(self._on_lasso_changed)
        self.canvas.request_insert_text_at.connect(self._on_request_insert_text)
        self.canvas.zoom_changed.connect(self._on_zoom_changed)
        self.canvas.zoom_settled_for_pdf.connect(self._on_pdf_zoom_settled)
        self.canvas.rotation_changed.connect(self._on_rotation_changed)
        self.canvas.color_eyedropped.connect(self._on_color_eyedropped)
        self.canvas.wheel_brush_size_delta.connect(self._step_brush_size)
        self.canvas.toggle_pen_eraser_requested.connect(self._toggle_pen_eraser_swap)
        self.canvas.auto_shape_snapped.connect(self._on_auto_shape_snapped)
        self.canvas.canvas_interaction_started.connect(self._on_canvas_interaction_started)

        # --- Floating Expanded Top Toolbar Pill ---
        self._toolbar_pill = QFrame(self)
        self._toolbar_pill.setObjectName("velvetEditorPill")
        tb = QHBoxLayout(self._toolbar_pill)
        tb.setContentsMargins(8, 5, 8, 5)
        tb.setSpacing(3)

        self.btn_back = _pill_btn("←", "Kembali & Simpan")
        self.btn_back.clicked.connect(self.save_and_exit)
        tb.addWidget(self.btn_back)

        self.btn_pen = _pill_btn("✏ Pena", "Pena (klik lagi untuk ubah jenis pena, stabilizer & warna) [B]", checkable=True)
        self.btn_pen.clicked.connect(self._on_pen_toolbar_clicked)
        tb.addWidget(self.btn_pen)

        self.btn_hl = _pill_btn("🖍 Stabilo", "Stabilo / Highlighter [H]", checkable=True)
        self.btn_hl.clicked.connect(lambda: self._select_or_toggle_popover(PenTool.HIGHLIGHTER))
        tb.addWidget(self.btn_hl)

        self.btn_eraser = _pill_btn("⌫ Hapus", "Penghapus (klik lagi untuk pilih Hapus Coretan / Area) [E]", checkable=True)
        self.btn_eraser.clicked.connect(self._on_eraser_toolbar_clicked)
        tb.addWidget(self.btn_eraser)

        self.btn_lasso = _pill_btn("⬡ Lasso", "Lasso Select (lingkari untuk geser/ubah ukuran/warna) [L / M]", checkable=True)
        self.btn_lasso.clicked.connect(lambda: self._select_interaction_mode(CanvasInteractionMode.LASSO))
        tb.addWidget(self.btn_lasso)

        self.btn_text = _pill_btn("T Teks", "Sisipkan Kotak Teks [T]", checkable=True)
        self.btn_text.clicked.connect(lambda: self._select_interaction_mode(CanvasInteractionMode.TEXT_PLACE))
        tb.addWidget(self.btn_text)

        self.btn_img = _pill_btn("🖼 Foto", "Sisipkan Gambar dari File (atau tekan Ctrl+V untuk tempel screenshot)")
        self.btn_img.clicked.connect(self._pick_and_insert_image)
        tb.addWidget(self.btn_img)

        self.btn_hand = _pill_btn("✋", "Geser Kanvas (atau tahan Spasi / klik-tengah)", checkable=True)
        self.btn_hand.clicked.connect(lambda: self._select_interaction_mode(CanvasInteractionMode.HAND_PAN))
        tb.addWidget(self.btn_hand)

        tb.addWidget(self._vdiv())

        self._quick_swatch_host = QWidget()
        self._quick_swatch_lay = QHBoxLayout(self._quick_swatch_host)
        self._quick_swatch_lay.setContentsMargins(2, 0, 2, 0)
        self._quick_swatch_lay.setSpacing(5)
        tb.addWidget(self._quick_swatch_host)

        self.btn_eyedropper = _pill_btn("💧", "Pipet Warna / Eyedropper [I atau tahan Alt]", checkable=True, min_w=32)
        self.btn_eyedropper.clicked.connect(lambda: self._select_interaction_mode(CanvasInteractionMode.EYEDROPPER))
        tb.addWidget(self.btn_eyedropper)

        self.btn_palette = _pill_btn("🎨", "Color Picker HSV, Ketebalan & Stabilizer [C]", checkable=True)
        self.btn_palette.clicked.connect(self._toggle_pen_popover)
        tb.addWidget(self.btn_palette)

        tb.addWidget(self._vdiv())

        self.btn_undo = _pill_btn("↶", "Undo (Ctrl+Z)")
        self.btn_undo.clicked.connect(self.undo)
        tb.addWidget(self.btn_undo)

        self.btn_redo = _pill_btn("↷", "Redo (Ctrl+Shift+Z / Ctrl+Y)")
        self.btn_redo.clicked.connect(self.redo)
        tb.addWidget(self.btn_redo)

        tb.addWidget(self._vdiv())

        self.btn_autoshape = _pill_btn("✨", "Auto-Shape Hold-to-Snap (~400ms) [Shift+A]", checkable=True)
        self.btn_autoshape.clicked.connect(self._toggle_auto_shape)
        tb.addWidget(self.btn_autoshape)

        self.btn_shortcuts = _pill_btn("⌨", "Pengaturan Shortcut Pen Tablet (VEIKK / Wacom / Huion) & Keyboard", min_w=32)
        self.btn_shortcuts.clicked.connect(self.open_shortcuts_dialog)
        tb.addWidget(self.btn_shortcuts)

        self.lbl_save_status = QLabel("✓")
        self.lbl_save_status.setToolTip("Semua perubahan tersimpan")
        self.lbl_save_status.setStyleSheet(
            "color: #36D6C7; font-size: 11px; font-weight: 800; padding: 0 5px; background: transparent;"
        )
        tb.addWidget(self.lbl_save_status)

        self.btn_more = _pill_btn("⋮", "Template Kertas, Warna, Ekspor & Simpan")
        self.btn_more.clicked.connect(self._open_doc_options)
        tb.addWidget(self.btn_more)

        self.btn_collapse = _pill_btn("▴", "Lipat Toolbar [Tab]")
        self.btn_collapse.clicked.connect(self._toggle_toolbar_collapsed)
        tb.addWidget(self.btn_collapse)

        # --- Floating Collapsed Mini Pill ---
        self._mini_pill = QFrame(self)
        self._mini_pill.setObjectName("velvetEditorPill")
        mp = QHBoxLayout(self._mini_pill)
        mp.setContentsMargins(6, 4, 6, 4)
        mp.setSpacing(3)
        b_mb = _pill_btn("←", "Kembali & Simpan")
        b_mb.clicked.connect(self.save_and_exit)
        self.btn_mini_undo = _pill_btn("↶", "Undo (Ctrl+Z)")
        self.btn_mini_undo.clicked.connect(self.undo)
        b_me = _pill_btn("▾", "Buka Toolbar")
        b_me.clicked.connect(self._toggle_toolbar_collapsed)
        mp.addWidget(b_mb)
        mp.addWidget(self.btn_mini_undo)
        mp.addWidget(b_me)
        self._mini_pill.setVisible(False)

        # --- Floating Pen & Full HSV Color Picker Popover ---
        self._pen_popover = QFrame(self)
        self._pen_popover.setObjectName("velvetEditorPopover")
        pop_lay = QVBoxLayout(self._pen_popover)
        pop_lay.setContentsMargins(14, 12, 14, 12)
        pop_lay.setSpacing(9)

        # 6 Pen & Eraser chips
        tool_row = QHBoxLayout()
        tool_row.setSpacing(5)
        self._tool_chips: dict[PenTool, QPushButton] = {}
        for t in PenTool:
            cb = _chip_btn(t.label)
            cb.clicked.connect(lambda _=False, tool=t: self._select_pen_tool(tool))
            self._tool_chips[t] = cb
            tool_row.addWidget(cb)
        pop_lay.addLayout(tool_row)

        # Width slider
        w_row = QHBoxLayout()
        self._lbl_width = QLabel("Ketebalan Pena: 2.8pt")
        self._lbl_width.setFixedWidth(155)
        self._lbl_width.setStyleSheet("color: #9AD3F5; font-size: 12px;")
        self._sl_width = QSlider(Qt.Orientation.Horizontal)
        self._sl_width.valueChanged.connect(self._on_width_slider_changed)
        w_row.addWidget(self._lbl_width)
        w_row.addWidget(self._sl_width, 1)
        pop_lay.addLayout(w_row)

        # Stabilizer slider (0% .. 100%)
        self._stab_row_widget = QWidget()
        st_row = QHBoxLayout(self._stab_row_widget)
        st_row.setContentsMargins(0, 0, 0, 0)
        self._lbl_stab = QLabel("Stabilizer: 35%")
        self._lbl_stab.setFixedWidth(155)
        self._lbl_stab.setStyleSheet("color: #9AD3F5; font-size: 12px;")
        self._sl_stab = QSlider(Qt.Orientation.Horizontal)
        self._sl_stab.setRange(0, 100)
        self._sl_stab.valueChanged.connect(self._on_stabilizer_slider_changed)
        st_row.addWidget(self._lbl_stab)
        st_row.addWidget(self._sl_stab, 1)
        pop_lay.addWidget(self._stab_row_widget)

        # Full HSV Color Picker
        self._hsv_picker = HsvColorPickerWidget()
        self._hsv_picker.color_selected.connect(self._on_color_selected)
        self._hsv_picker.opacity_changed.connect(self._on_opacity_changed)
        self._hsv_picker.pin_favorite_requested.connect(self._pin_favorite_color)
        self._hsv_picker.remove_favorite_requested.connect(self._remove_favorite_color)
        pop_lay.addWidget(self._hsv_picker)

        # Highlighter auto-straight checkbox
        self._chk_hl_straight = QCheckBox("Auto-Luruskan Garis Stabilo (untuk PDF)")
        self._chk_hl_straight.toggled.connect(self._on_hl_straight_toggled)
        pop_lay.addWidget(self._chk_hl_straight)

        done_row = QHBoxLayout()
        done_row.addStretch(1)
        btn_done = _pill_btn("Selesai")
        btn_done.clicked.connect(lambda: self._set_pen_popover_open(False))
        done_row.addWidget(btn_done)
        pop_lay.addLayout(done_row)
        self._pen_popover.setVisible(False)

        # --- Floating Right-Side Page Navigator & Management Strip ---
        self._page_strip = QFrame(self)
        self._page_strip.setObjectName("velvetPageStrip")
        ps_lay = QVBoxLayout(self._page_strip)
        ps_lay.setContentsMargins(10, 10, 10, 10)
        ps_lay.setSpacing(6)
        ps_hdr = QHBoxLayout()
        ps_lbl = QLabel("Halaman")
        ps_lbl.setStyleSheet("color: #FFFFFF; font-weight: 800; font-size: 12px;")
        ps_close = _pill_btn("›", "Tutup Panel Halaman [Esc]", min_w=26, height=24)
        ps_close.clicked.connect(self._toggle_page_strip)
        ps_hdr.addWidget(ps_lbl, 1)
        ps_hdr.addWidget(ps_close)
        ps_lay.addLayout(ps_hdr)

        self._page_list = QListWidget()
        self._page_list.setWordWrap(True)
        self._page_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self._page_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._page_list.customContextMenuRequested.connect(self._show_page_context_menu)
        self._page_list.setStyleSheet("""
            QListWidget { background: transparent; border: none; font-size: 11px; }
            QListWidget::item {
                background: #071D4E;
                color: #F0FAFF;
                border: 1px solid #14428A;
                border-radius: 9px;
                padding: 4px 4px;
                margin-bottom: 5px;
            }
            QListWidget::item:selected {
                background: #154BB8;
                border: 2px solid #16CFFB;
                color: #77FEFC;
                font-weight: 800;
            }
        """)
        self._page_list.currentRowChanged.connect(self._on_page_strip_clicked)
        ps_lay.addWidget(self._page_list, 1)

        # Quick Page Management action bar (Move Up/Down, Duplicate, Clear, Delete)
        pg_ops = QHBoxLayout()
        pg_ops.setSpacing(3)
        self.btn_pg_up = _pill_btn("↑", "Pindah halaman ke atas", min_w=28, height=26)
        self.btn_pg_up.clicked.connect(lambda: self.move_page(self._current_page_idx, self._current_page_idx - 1))
        self.btn_pg_down = _pill_btn("↓", "Pindah halaman ke bawah", min_w=28, height=26)
        self.btn_pg_down.clicked.connect(lambda: self.move_page(self._current_page_idx, self._current_page_idx + 1))
        self.btn_pg_dup = _pill_btn("⧉", "Duplikat halaman aktif", min_w=28, height=26)
        self.btn_pg_dup.clicked.connect(lambda: self.duplicate_page(self._current_page_idx))
        self.btn_pg_clear = _pill_btn("🧹", "Kosongkan coretan halaman ini (bisa di-Undo)", min_w=28, height=26)
        self.btn_pg_clear.clicked.connect(lambda: self.clear_page(self._current_page_idx))
        self.btn_pg_del = _pill_btn("🗑", "Hapus halaman aktif", min_w=28, height=26, accent_crimson=True)
        self.btn_pg_del.clicked.connect(lambda: self.delete_page(self._current_page_idx))
        for b_op in (self.btn_pg_up, self.btn_pg_down, self.btn_pg_dup, self.btn_pg_clear, self.btn_pg_del):
            pg_ops.addWidget(b_op)
        ps_lay.addLayout(pg_ops)

        ps_hint = QLabel("Klik kanan untuk opsi lainnya")
        ps_hint.setWordWrap(True)
        ps_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ps_hint.setStyleSheet("color: #6598C9; font-size: 9.5px;")
        ps_lay.addWidget(ps_hint)

        btn_add_pg_strip = QPushButton("+ Halaman Baru")
        btn_add_pg_strip.setObjectName("primaryBtn")
        btn_add_pg_strip.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_pg_strip.clicked.connect(self.add_new_page_after_current)
        ps_lay.addWidget(btn_add_pg_strip)
        self._page_strip.setVisible(False)

        # --- Floating Bottom-Center Lasso Action Strip ---
        self._lasso_bar = QFrame(self)
        self._lasso_bar.setObjectName("velvetEditorPill")
        lb = QHBoxLayout(self._lasso_bar)
        lb.setContentsMargins(12, 5, 10, 5)
        lb.setSpacing(4)
        self._lbl_lasso = QLabel("0 dipilih")
        self._lbl_lasso.setStyleSheet("color: #77FEFC; font-weight: 700; font-size: 12px; padding-right: 4px;")
        lb.addWidget(self._lbl_lasso)
        for label, tip, cb, is_del in (
            ("−", "Perkecil (0.85x)", lambda: self._scale_lasso(0.85), False),
            ("+", "Perbesar (1.18x)", lambda: self._scale_lasso(1.18), False),
            ("🎨 Warna", "Ganti Warna Terpilih", self._recolor_lasso_dialog, False),
            ("✂ Potong", "Potong ke Halaman Lain (Ctrl+X)", self._cut_lasso, False),
            ("📋 Salin", "Salin ke Halaman Lain (Ctrl+C)", self._copy_lasso, False),
            ("⧉ Duplikat", "Duplikat di Halaman Ini", self._duplicate_lasso, False),
            ("🗑 Hapus", "Hapus Terpilih (Del)", self._delete_lasso, True),
            ("✓ Selesai", "Selesai Lasso", lambda: self._select_interaction_mode(CanvasInteractionMode.DRAW), False),
        ):
            b = _pill_btn(label, tip, accent_crimson=is_del)
            b.clicked.connect(cb)
            lb.addWidget(b)
        self._lasso_bar.setVisible(False)

        # --- Floating Bottom-Right Cross-Page Paste Pill (visible when vector clipboard has items) ---
        self._paste_pill = QFrame(self)
        self._paste_pill.setObjectName("velvetToastPill")
        ppl = QHBoxLayout(self._paste_pill)
        ppl.setContentsMargins(8, 4, 6, 4)
        ppl.setSpacing(5)
        self.btn_paste_clip = _pill_btn("📋 Tempel (0)", "Tempel coretan/teks/gambar ke halaman ini (Ctrl+V)", height=26)
        self.btn_paste_clip.setStyleSheet("""
            QPushButton {
                background: #16CFFB;
                color: #020B1F;
                border: none;
                border-radius: 12px;
                padding: 3px 11px;
                font-size: 11.5px;
                font-weight: 800;
            }
            QPushButton:hover {
                background: #77FEFC;
            }
        """)
        self.btn_paste_clip.clicked.connect(self._paste_vector_clipboard)
        self.btn_clear_clip = _pill_btn("✕", "Kosongkan clipboard coretan", min_w=24, height=24)
        self.btn_clear_clip.clicked.connect(self._clear_vector_clipboard)
        ppl.addWidget(self.btn_paste_clip)
        ppl.addWidget(self.btn_clear_clip)
        self._paste_pill.setVisible(False)

        # --- Floating Bottom-Right Zoom & Page Navigator Pill ---
        self._bottom_pill = QFrame(self)
        self._bottom_pill.setObjectName("velvetEditorPill")
        bp = QHBoxLayout(self._bottom_pill)
        bp.setContentsMargins(8, 4, 8, 4)
        bp.setSpacing(3)

        self.btn_rotation = _pill_btn("0°", "Klik untuk reset rotasi kanvas ke 0° (Ctrl+`)", min_w=38, height=28)
        self.btn_rotation.clicked.connect(lambda: self.canvas.reset_rotation(animate=True))
        self.btn_rotation.setVisible(False)
        bp.addWidget(self.btn_rotation)

        self.btn_zoom = _pill_btn("100%", "Klik untuk pas ke layar (Ctrl+0)")
        self.btn_zoom.clicked.connect(lambda: self.canvas.fit_page_to_view(animate=True))
        bp.addWidget(self.btn_zoom)

        self.btn_prev_pg = _pill_btn("‹", "Halaman Sebelumnya (PgUp)", min_w=28, height=28)
        self.btn_prev_pg.clicked.connect(lambda: self.go_to_page(self._current_page_idx - 1))
        self.lbl_page_num = _pill_btn("1 / 1", "Klik untuk buka Manajemen Halaman", min_w=46, height=28)
        self.lbl_page_num.clicked.connect(self._toggle_page_strip)
        self.btn_next_pg = _pill_btn("›", "Halaman Berikutnya (PgDown)", min_w=28, height=28)
        self.btn_next_pg.clicked.connect(lambda: self.go_to_page(self._current_page_idx + 1))
        self._pg_div = self._vdiv()
        self.btn_add_pg = _pill_btn("+", "Tambah Halaman Baru (bisa di-Urungkan lewat notifikasi)", min_w=28, height=28)
        self.btn_add_pg.clicked.connect(self.add_new_page_after_current)
        self.btn_strip_toggle = _pill_btn("☰", "Manajemen Halaman (hapus, urutkan, duplikat)", checkable=True, min_w=28, height=28)
        self.btn_strip_toggle.clicked.connect(self._toggle_page_strip)
        for w in (self.btn_prev_pg, self.lbl_page_num, self.btn_next_pg, self._pg_div, self.btn_add_pg, self.btn_strip_toggle):
            bp.addWidget(w)

        # --- Floating Bottom-Left Status Toast Pill (with optional 1-click Undo action) ---
        self._toast_pill = QFrame(self)
        self._toast_pill.setObjectName("velvetToastPill")
        tl = QHBoxLayout(self._toast_pill)
        tl.setContentsMargins(12, 6, 10, 6)
        tl.setSpacing(8)
        self._lbl_toast = QLabel("")
        self._lbl_toast.setStyleSheet("color: #77FEFC; font-weight: 700; font-size: 12px;")
        tl.addWidget(self._lbl_toast)
        self.btn_toast_action = _pill_btn("Urungkan", "Batalkan tindakan terakhir", min_w=68, height=24)
        self.btn_toast_action.setStyleSheet("""
            QPushButton {
                background: #14428A;
                color: #FFFFFF;
                border: 1px solid #16CFFB;
                border-radius: 11px;
                padding: 2px 10px;
                font-size: 11px;
                font-weight: 800;
            }
            QPushButton:hover {
                background: #16CFFB;
                color: #020B1F;
            }
        """)
        self.btn_toast_action.clicked.connect(self._on_toast_action_clicked)
        self.btn_toast_action.setVisible(False)
        tl.addWidget(self.btn_toast_action)
        self._toast_pill.setVisible(False)

        # --- 120Hz Spring Overlay Effects & Motion Engine (0% CPU at rest) ---
        self._fx_toolbar = self._attach_opacity(self._toolbar_pill, 1.0)
        self._fx_mini = self._attach_opacity(self._mini_pill, 1.0)
        self._fx_popover = self._attach_opacity(self._pen_popover, 0.0)
        self._fx_strip = self._attach_opacity(self._page_strip, 0.0)
        self._fx_lasso = self._attach_opacity(self._lasso_bar, 0.0)
        self._fx_paste = self._attach_opacity(self._paste_pill, 0.0)
        self._fx_toast = self._attach_opacity(self._toast_pill, 0.0)

        self._toolbar_spring = Spring(1.0, stiffness=500.0)
        self._popover_spring = Spring(0.0, stiffness=460.0)
        self._strip_spring = Spring(0.0, stiffness=420.0)
        self._lasso_spring = Spring(0.0, stiffness=460.0)
        self._paste_spring = Spring(0.0, stiffness=480.0)
        self._toast_spring = Spring(0.0, stiffness=480.0)
        self._ui_ticker = FrameTicker(self._on_ui_motion_frame, self, interval_ms=8)

    @staticmethod
    def _attach_opacity(widget: QWidget, initial: float) -> QGraphicsOpacityEffect:
        fx = QGraphicsOpacityEffect(widget)
        v = clamp(initial, 0.0, 1.0)
        fx.setOpacity(v)
        fx.setEnabled(v < 0.995)
        widget.setGraphicsEffect(fx)
        return fx

    @staticmethod
    def _vdiv() -> QFrame:
        f = QFrame()
        f.setFixedSize(1, 20)
        f.setStyleSheet("background: #14428A; margin: 0 2px;")
        return f

    def _setup_timers_and_shortcuts(self) -> None:
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.timeout.connect(self.save_now)

        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._hide_toast)

        self.canvas.installEventFilter(self)
        self.installEventFilter(self)
        self.reload_shortcuts()

    def reload_shortcuts(self) -> None:
        """Reload Pen Tablet & Keyboard shortcuts + Dial/Stylus hardware prefs from SettingsStore."""
        preset = str(self.settings["velvet_notes_shortcut_preset"] or "veikk_csp")
        overrides = self.settings["velvet_notes_shortcuts"] or {}
        self._active_shortcuts = resolve_shortcuts(preset, overrides)
        self.canvas.set_tablet_hardware_prefs(
            wheel_mode=str(self.settings["velvet_notes_wheel_mode"] or "scroll_ctrl_zoom"),
            alt_hold_action=str(self.settings["velvet_notes_alt_hold_action"] or "eyedropper"),
            right_click_action=str(self.settings["velvet_notes_right_click_action"] or "pan"),
        )

    @staticmethod
    def _is_text_input_focused() -> bool:
        fw = QApplication.focusWidget()
        return isinstance(fw, (QLineEdit, QPlainTextEdit))

    def eventFilter(self, obj, event) -> bool:
        if event is None or not self.isVisible():
            return super().eventFilter(obj, event)
        etype = event.type()
        if etype == QEvent.Type.WindowDeactivate:
            self.canvas.set_space_pan_held(False)
            self.canvas.set_alt_hold(False)
            return super().eventFilter(obj, event)

        if etype == QEvent.Type.ShortcutOverride and isinstance(event, QKeyEvent):
            if self._is_text_input_focused():
                return super().eventFilter(obj, event)
            key = event.key()
            if key in (Qt.Key.Key_Space, Qt.Key.Key_Alt, Qt.Key.Key_Tab):
                event.accept()
                return True
            portable = key_event_to_portable(event)
            if portable and match_shortcut_action(portable, self._active_shortcuts) is not None:
                event.accept()
                return True

        if etype == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            if self._handle_editor_key_press(event):
                return True

        if etype == QEvent.Type.KeyRelease and isinstance(event, QKeyEvent):
            if self._handle_editor_key_release(event):
                return True

        return super().eventFilter(obj, event)

    def _handle_editor_key_press(self, event: QKeyEvent) -> bool:
        if self._is_text_input_focused():
            return False

        key = event.key()
        if key == Qt.Key.Key_Escape:
            if self._pen_popover_open:
                self._set_pen_popover_open(False)
                event.accept()
                return True
            if not self._lasso.is_empty:
                self._lasso = LassoSelection()
                self._sync_ui_and_canvas()
                event.accept()
                return True
            if self._page_strip_open:
                self._toggle_page_strip()
                event.accept()
                return True

        if key == Qt.Key.Key_Space:
            if not event.isAutoRepeat():
                self.canvas.set_space_pan_held(True)
            event.accept()
            return True

        if key == Qt.Key.Key_Alt:
            if not event.isAutoRepeat():
                self.canvas.set_alt_hold(True)
            event.accept()
            return True

        portable = key_event_to_portable(event)
        if not portable:
            return False
        action_id = match_shortcut_action(portable, self._active_shortcuts)
        if action_id is None:
            return False
        # Allow key repeat only for continuous actions (brush size, zoom, rotate, undo/redo)
        repeatable = action_id in (
            "brush_size_dec", "brush_size_inc", "zoom_in", "zoom_out",
            "rotate_left", "rotate_right", "undo", "redo", "prev_page", "next_page",
        )
        if event.isAutoRepeat() and not repeatable:
            event.accept()
            return True
        if self._dispatch_shortcut_action(action_id):
            event.accept()
            return True
        return False

    def _handle_editor_key_release(self, event: QKeyEvent) -> bool:
        key = event.key()
        if key == Qt.Key.Key_Space and not event.isAutoRepeat():
            self.canvas.set_space_pan_held(False)
            event.accept()
            return True
        if key == Qt.Key.Key_Alt and not event.isAutoRepeat():
            self.canvas.set_alt_hold(False)
            event.accept()
            return True
        return False

    def _dispatch_shortcut_action(self, action_id: str) -> bool:
        if action_id == "tool_ballpoint":
            self._select_pen_tool(PenTool.BALLPOINT)
            return True
        if action_id == "tool_fountain":
            self._select_pen_tool(PenTool.FOUNTAIN)
            return True
        if action_id == "tool_pencil":
            self._select_pen_tool(PenTool.PENCIL)
            return True
        if action_id == "tool_highlighter":
            self._select_pen_tool(PenTool.HIGHLIGHTER)
            return True
        if action_id == "tool_eraser_toggle":
            if self._tool_state.interaction_mode == CanvasInteractionMode.DRAW and self._tool_state.pen_tool.is_eraser:
                nxt = PenTool.ERASER_AREA if self._tool_state.pen_tool == PenTool.ERASER_STROKE else PenTool.ERASER_STROKE
                self._select_pen_tool(nxt)
                self._show_toast(f"Mode: {nxt.label}")
            else:
                self._select_pen_tool(self._last_eraser_tool)
            return True
        if action_id == "tool_pen_eraser_swap":
            self._toggle_pen_eraser_swap()
            return True
        if action_id == "tool_lasso":
            self._select_interaction_mode(CanvasInteractionMode.LASSO)
            return True
        if action_id == "tool_text":
            self._select_interaction_mode(CanvasInteractionMode.TEXT_PLACE)
            return True
        if action_id == "tool_eyedropper":
            self._select_interaction_mode(CanvasInteractionMode.EYEDROPPER)
            self._show_toast("Pipet Warna aktif — klik warna di kanvas")
            return True
        if action_id == "tool_hand":
            self._select_interaction_mode(CanvasInteractionMode.HAND_PAN)
            return True
        if action_id == "brush_size_dec":
            self._step_brush_size(-1)
            return True
        if action_id == "brush_size_inc":
            self._step_brush_size(1)
            return True
        if action_id == "toggle_pen_popover":
            self._toggle_pen_popover()
            return True
        if action_id == "cycle_quick_color":
            self._cycle_quick_color()
            return True
        if action_id == "toggle_auto_shape":
            self._toggle_auto_shape()
            return True
        if action_id == "rotate_left":
            self.canvas.rotate_by(-15.0, animate=True)
            return True
        if action_id == "rotate_right":
            self.canvas.rotate_by(15.0, animate=True)
            return True
        if action_id == "zoom_in":
            self.canvas.set_zoom_around_center(self.canvas.zoom_scale() * 1.18, animate=True)
            return True
        if action_id == "zoom_out":
            self.canvas.set_zoom_around_center(self.canvas.zoom_scale() / 1.18, animate=True)
            return True
        if action_id == "zoom_100":
            self.canvas.set_zoom_around_center(1.0, animate=True)
            return True
        if action_id == "zoom_200":
            self.canvas.set_zoom_around_center(2.0, animate=True)
            return True
        if action_id == "fit_screen":
            self.canvas.fit_page_to_view(animate=True)
            return True
        if action_id == "reset_display":
            self.canvas.reset_display(animate=True)
            self._show_toast("Tampilan direset (0° + Fit)")
            return True
        if action_id == "undo":
            self.undo()
            return True
        if action_id == "redo":
            self.redo()
            return True
        if action_id == "save_pdf":
            self.save_now()
            self._show_toast("Tersimpan & PDF diperbarui")
            return True
        if action_id == "copy_lasso":
            self._copy_lasso()
            return True
        if action_id == "cut_lasso":
            self._cut_lasso()
            return True
        if action_id == "paste_image":
            self._paste_smart()
            return True
        if action_id == "delete_lasso":
            self._delete_lasso()
            return True
        if action_id == "prev_page":
            self.go_to_page(self._current_page_idx - 1)
            return True
        if action_id == "next_page":
            self.go_to_page(self._current_page_idx + 1)
            return True
        if action_id == "add_page":
            self.add_new_page_after_current()
            return True
        if action_id == "toggle_page_strip":
            self._toggle_page_strip()
            return True
        if action_id == "toggle_toolbar":
            self._toggle_toolbar_collapsed()
            return True
        return False

    def _set_overlay_target(
        self,
        spring: Spring,
        widget: QWidget,
        fx: QGraphicsOpacityEffect,
        visible: bool,
        *,
        instant: bool = False,
    ) -> None:
        if instant:
            spring.snap(1.0 if visible else 0.0)
            fx.setOpacity(1.0 if visible else 0.0)
            fx.setEnabled(False)
            widget.setVisible(visible)
            return
        if visible:
            if not widget.isVisible():
                spring.snap(0.0)
                fx.setEnabled(True)
                fx.setOpacity(0.0)
                widget.setVisible(True)
            else:
                fx.setEnabled(spring.value < 0.995)
            spring.target = 1.0
            self._ui_ticker.start()
        else:
            if not widget.isVisible() and spring.value <= 0.005:
                spring.snap(0.0)
                fx.setOpacity(0.0)
                fx.setEnabled(False)
                return
            fx.setEnabled(True)
            spring.target = 0.0
            self._ui_ticker.start()

    def _on_ui_motion_frame(self, dt: float) -> bool:
        m_top = self._toolbar_spring.step(dt)
        m_pop = self._popover_spring.step(dt)
        m_str = self._strip_spring.step(dt)
        m_las = self._lasso_spring.step(dt)
        m_pst = self._paste_spring.step(dt)
        m_tst = self._toast_spring.step(dt)

        for sp, w, fx in (
            (self._popover_spring, self._pen_popover, self._fx_popover),
            (self._strip_spring, self._page_strip, self._fx_strip),
            (self._lasso_spring, self._lasso_bar, self._fx_lasso),
            (self._paste_spring, self._paste_pill, self._fx_paste),
            (self._toast_spring, self._toast_pill, self._fx_toast),
        ):
            v = clamp(sp.value, 0.0, 1.0)
            if sp.target == 1.0 and v >= 0.995:
                sp.snap(1.0)
                fx.setOpacity(1.0)
                fx.setEnabled(False)
            elif sp.target == 0.0 and v <= 0.015:
                sp.snap(0.0)
                fx.setOpacity(0.0)
                fx.setEnabled(False)
                if w.isVisible():
                    w.setVisible(False)
            else:
                fx.setEnabled(True)
                fx.setOpacity(v)

        top_v = clamp(self._toolbar_spring.value, 0.0, 1.0)
        top_fx = self._fx_mini if self._toolbar_collapsed else self._fx_toolbar
        if top_v >= 0.995:
            self._toolbar_spring.snap(1.0)
            top_fx.setOpacity(1.0)
            top_fx.setEnabled(False)
        else:
            top_fx.setEnabled(True)
            top_fx.setOpacity(top_v)

        self._layout_overlays()
        return m_top or m_pop or m_str or m_las or m_pst or m_tst

    def hideEvent(self, event) -> None:
        self._ui_ticker.stop()
        self.canvas.set_space_pan_held(False)
        self.canvas.set_alt_hold(False)
        super().hideEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._handle_editor_key_press(event):
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if self._handle_editor_key_release(event):
            return
        super().keyReleaseEvent(event)

    # -------------------------------------------------------- Overlay Layout
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.canvas.setGeometry(0, 0, self.width(), self.height())
        self._layout_overlays()

    def _layout_overlays(self) -> None:
        w, h = self.width(), self.height()
        if w <= 20 or h <= 20:
            return

        t_top = clamp(self._toolbar_spring.value, 0.0, 1.0)
        active_top = self._mini_pill if self._toolbar_collapsed else self._toolbar_pill
        active_top.adjustSize()
        tw = min(w - 24, active_top.sizeHint().width())
        th = active_top.sizeHint().height()
        top_dy = -int(round((1.0 - t_top) * 14.0))
        active_top.setGeometry((w - tw) // 2, 12 + top_dy, tw, th)
        active_top.raise_()

        if self._pen_popover.isVisible():
            t_pop = clamp(self._popover_spring.value, 0.0, 1.0)
            self._pen_popover.adjustSize()
            pw = min(w - 32, max(460, self._pen_popover.sizeHint().width()))
            ph = min(h - 90, self._pen_popover.sizeHint().height())
            pop_dy = -int(round((1.0 - t_pop) * 20.0))
            self._pen_popover.setGeometry((w - pw) // 2, 12 + th + 10 + pop_dy, pw, ph)
            self._pen_popover.raise_()

        if self._page_strip.isVisible():
            t_strip = clamp(self._strip_spring.value, 0.0, 1.0)
            sw = 186
            sh = min(h - 140, max(280, int(h * 0.68)))
            strip_dx = int(round((1.0 - t_strip) * (sw + 14)))
            self._page_strip.setGeometry(w - sw + strip_dx, (h - sh) // 2, sw, sh)
            self._page_strip.raise_()

        lasso_rect_y: int | None = None
        lasso_right: int = 0
        if self._lasso_bar.isVisible():
            t_lasso = clamp(self._lasso_spring.value, 0.0, 1.0)
            self._lasso_bar.adjustSize()
            lw = min(w - 32, self._lasso_bar.sizeHint().width())
            lh = self._lasso_bar.sizeHint().height()
            lasso_dy = int(round((1.0 - t_lasso) * 26.0))
            lx = (w - lw) // 2
            ly = h - lh - 64 + lasso_dy
            self._lasso_bar.setGeometry(lx, ly, lw, lh)
            self._lasso_bar.raise_()
            lasso_rect_y = h - lh - 64
            lasso_right = lx + lw

        self._bottom_pill.adjustSize()
        bw = self._bottom_pill.sizeHint().width()
        bh = self._bottom_pill.sizeHint().height()
        self._bottom_pill.setGeometry(w - bw - 16, h - bh - 14, bw, bh)
        self._bottom_pill.raise_()

        if self._paste_pill.isVisible():
            t_paste = clamp(self._paste_spring.value, 0.0, 1.0)
            self._paste_pill.adjustSize()
            pw2 = min(w - 40, self._paste_pill.sizeHint().width())
            ph2 = self._paste_pill.sizeHint().height()
            paste_dy = int(round((1.0 - t_paste) * 18.0))
            px = w - pw2 - 16
            base_py = h - bh - ph2 - 24
            if lasso_rect_y is not None and lasso_right > px - 10:
                base_py = min(base_py, lasso_rect_y - ph2 - 10)
            self._paste_pill.setGeometry(px, base_py + paste_dy, pw2, ph2)
            self._paste_pill.raise_()

        if self._toast_pill.isVisible():
            t_toast = clamp(self._toast_spring.value, 0.0, 1.0)
            self._toast_pill.adjustSize()
            tw2 = min(w - 40, self._toast_pill.sizeHint().width())
            th2 = self._toast_pill.sizeHint().height()
            toast_dy = int(round((1.0 - t_toast) * 20.0))
            self._toast_pill.setGeometry(16, h - th2 - 16 + toast_dy, tw2, th2)
            self._toast_pill.raise_()

    # ------------------------------------------------------------ Load / Save
    def open_document(self, repo: VelvetNotesRepo, doc: NoteDocument) -> None:
        self.save_if_dirty()
        self._repo = repo
        self._doc = doc
        self._current_page_idx = 0
        self._undo_managers.clear()
        self._pdf_cache.clear()
        self._lasso = LassoSelection()
        self._has_unsaved = False
        self._page_undo_state = None
        self._toast_action_cb = None
        self._pen_popover_open = False
        self._page_strip_open = False
        self._toolbar_collapsed = False
        self._ui_ticker.stop()
        self._toolbar_spring.snap(1.0)
        self._fx_toolbar.setOpacity(1.0)
        self._fx_mini.setOpacity(1.0)
        self._toolbar_pill.setVisible(True)
        self._mini_pill.setVisible(False)
        self._set_overlay_target(self._popover_spring, self._pen_popover, self._fx_popover, False, instant=True)
        self._set_overlay_target(self._strip_spring, self._page_strip, self._fx_strip, False, instant=True)
        self._set_overlay_target(self._lasso_spring, self._lasso_bar, self._fx_lasso, False, instant=True)
        self._set_overlay_target(self._toast_spring, self._toast_pill, self._fx_toast, False, instant=True)

        self._load_tool_prefs_for_doc(doc)
        self.reload_shortcuts()
        self.canvas.reset_viewport_fit()
        self._update_save_status_indicator()
        self._sync_ui_and_canvas(fit_view=False)
        self._refresh_page_strip()
        self._layout_overlays()
        QTimer.singleShot(0, lambda: self.canvas.fit_page_to_view(animate=False))
        self.canvas.setFocus()

    def _load_tool_prefs_for_doc(self, doc: NoteDocument) -> None:
        is_dark = doc.template.paper_color.is_dark
        default_ink = INK_PRESETS_DARK_PAPER[0] if is_dark else INK_PRESETS_LIGHT_PAPER[0]

        saved_colors = self.settings["velvet_notes_tool_colors"] or {}
        saved_widths = self.settings["velvet_notes_tool_widths"] or {}
        self._tool_colors.clear()
        self._tool_widths.clear()
        for t in PenTool:
            if t.value in saved_colors:
                self._tool_colors[t] = int(saved_colors[t.value]) & 0xFFFFFFFF
            if t.value in saved_widths:
                self._tool_widths[t] = float(saved_widths[t.value])
        if PenTool.HIGHLIGHTER not in self._tool_colors:
            self._tool_colors[PenTool.HIGHLIGHTER] = HIGHLIGHTER_PRESETS[0]

        self._custom_favorites = [int(c) & 0xFFFFFFFF for c in (self.settings["velvet_notes_fav_colors"] or [])][:8]
        base_presets = INK_PRESETS_DARK_PAPER[:3] if is_dark else INK_PRESETS_LIGHT_PAPER[:3]
        self._quick_colors = list(dict.fromkeys(self._custom_favorites + base_presets))[:4]

        start_color = self._tool_colors.get(PenTool.BALLPOINT, default_ink)
        if is_dark and start_color == INK_PRESETS_LIGHT_PAPER[0]:
            start_color = default_ink

        self._tool_state = CanvasToolState(
            interaction_mode=CanvasInteractionMode.DRAW,
            pen_tool=PenTool.BALLPOINT,
            color_argb=start_color,
            stroke_width=self._tool_widths.get(PenTool.BALLPOINT, 2.8),
            ink_opacity=1.0,
            stabilizer_level=float(self.settings["velvet_notes_stabilizer"]) / 100.0,
            highlighter_width=self._tool_widths.get(PenTool.HIGHLIGHTER, 16.0),
            highlighter_opacity=0.34,
            eraser_radius=self._tool_widths.get(PenTool.ERASER_STROKE, 16.0),
            auto_shape_hold_to_snap=bool(self.settings["velvet_notes_auto_shape"]),
            highlighter_auto_straight=bool(self.settings["velvet_notes_hl_straight"]),
        )

    def _persist_tool_prefs(self) -> None:
        self.settings.set(
            velvet_notes_stabilizer=int(round(self._tool_state.stabilizer_level * 100)),
            velvet_notes_auto_shape=bool(self._tool_state.auto_shape_hold_to_snap),
            velvet_notes_hl_straight=bool(self._tool_state.highlighter_auto_straight),
            velvet_notes_fav_colors=list(self._custom_favorites[:8]),
            velvet_notes_tool_colors={k.value: int(v) for k, v in self._tool_colors.items()},
            velvet_notes_tool_widths={k.value: float(v) for k, v in self._tool_widths.items()},
        )

    def _current_page(self) -> NotePage | None:
        if self._doc is None or not (0 <= self._current_page_idx < len(self._doc.pages)):
            return None
        return self._doc.pages[self._current_page_idx]

    def _undo_mgr(self, idx: int | None = None) -> UndoRedoManager:
        i = self._current_page_idx if idx is None else idx
        return self._undo_managers.setdefault(i, UndoRedoManager())

    def _load_pdf_bg_for_current(self, target_width_px: int = 1800) -> QImage | None:
        if self._doc is None or self._doc.mode != PageMode.PDF_ANNOTATION or self._repo is None:
            return None
        page = self._current_page()
        if page is None or page.pdf_page_index is None:
            return None
        pidx = page.pdf_page_index
        clamped = max(1400, min(3200, int(target_width_px)))
        cached = self._pdf_cache.get(pidx)
        if cached is not None and cached[0] >= clamped - 180:
            return cached[1]
        orig = self._repo.get_original_pdf_file(self._doc.pdf_original_sha256)
        if orig is None and self._doc.linked_pdf_rel_path:
            cand = self._repo.paths.pdf_file_for_rel_path(self._doc.linked_pdf_rel_path)
            if cand.is_file():
                orig = cand
        if orig is None:
            return None
        qimg = render_pdf_page_qimage(orig, pidx, target_width_px=clamped)
        if qimg is not None:
            if len(self._pdf_cache) > 5:
                for k in list(self._pdf_cache.keys()):
                    if k != pidx:
                        del self._pdf_cache[k]
                        break
            self._pdf_cache[pidx] = (clamped, qimg)
        return qimg

    def _sync_ui_and_canvas(self, *, fit_view: bool = False) -> None:
        if self._doc is None:
            return
        page = self._current_page()
        if page is None:
            return

        pdf_bg = self._load_pdf_bg_for_current()
        self.canvas.bind_state(
            page=page,
            mode=self._doc.mode,
            template=self._doc.template,
            tool_state=self._tool_state,
            lasso=self._lasso,
            pdf_bg=pdf_bg,
            assets_dir=self._repo.paths.assets_dir if self._repo else None,
        )
        if fit_view:
            self.canvas.fit_page_to_view()

        is_draw = self._tool_state.interaction_mode == CanvasInteractionMode.DRAW
        pen_t = self._tool_state.pen_tool
        self.btn_pen.setChecked(is_draw and pen_t in (PenTool.BALLPOINT, PenTool.FOUNTAIN, PenTool.PENCIL))
        self.btn_pen.setText(
            f"✏ {pen_t.label}" if pen_t in (PenTool.BALLPOINT, PenTool.FOUNTAIN, PenTool.PENCIL) else "✏ Pena"
        )
        self.btn_hl.setChecked(is_draw and pen_t == PenTool.HIGHLIGHTER)
        self.btn_eraser.setChecked(is_draw and pen_t.is_eraser)
        if is_draw and pen_t == PenTool.ERASER_AREA:
            self.btn_eraser.setText("⌫ Area")
        elif is_draw and pen_t == PenTool.ERASER_STROKE:
            self.btn_eraser.setText("⌫ Coretan")
        else:
            self.btn_eraser.setText("⌫ Hapus")
        self.btn_lasso.setChecked(self._tool_state.interaction_mode == CanvasInteractionMode.LASSO)
        self.btn_text.setChecked(self._tool_state.interaction_mode == CanvasInteractionMode.TEXT_PLACE)
        self.btn_hand.setChecked(self._tool_state.interaction_mode == CanvasInteractionMode.HAND_PAN)
        self.btn_eyedropper.setChecked(self._tool_state.interaction_mode == CanvasInteractionMode.EYEDROPPER)
        self.btn_palette.setChecked(self._pen_popover_open)
        self.btn_autoshape.setChecked(self._tool_state.auto_shape_hold_to_snap)

        mgr = self._undo_mgr()
        self.btn_undo.setEnabled(mgr.can_undo)
        self.btn_mini_undo.setEnabled(mgr.can_undo)
        self.btn_redo.setEnabled(mgr.can_redo)

        self._rebuild_quick_swatches()
        self._sync_pen_popover_controls()

        # Bottom page controls (hidden in INFINITE mode)
        show_pages = self._doc.mode != PageMode.INFINITE
        for w in (self.btn_prev_pg, self.lbl_page_num, self.btn_next_pg, self._pg_div, self.btn_add_pg, self.btn_strip_toggle):
            w.setVisible(show_pages)
        if show_pages:
            self.lbl_page_num.setText(f"{self._current_page_idx + 1} / {len(self._doc.pages)}")
            self.btn_prev_pg.setEnabled(self._current_page_idx > 0)
            self.btn_next_pg.setEnabled(self._current_page_idx < len(self._doc.pages) - 1)
            self.btn_strip_toggle.setChecked(self._page_strip_open)
            self._sync_page_strip_buttons()
        else:
            self._page_strip_open = False
            self._set_overlay_target(self._strip_spring, self._page_strip, self._fx_strip, False, instant=True)

        # Lasso action strip (smooth 120Hz spring glide)
        has_sel = not self._lasso.is_empty
        if has_sel:
            self._lbl_lasso.setText(f"{self._lasso.item_count} dipilih (geser langsung)")
        self._set_overlay_target(self._lasso_spring, self._lasso_bar, self._fx_lasso, has_sel)

        # Floating cross-page Paste pill (visible whenever vector clipboard has copied/cut items)
        has_clip = self._vector_clipboard is not None and not self._vector_clipboard.is_empty
        if has_clip and self._vector_clipboard is not None:
            verb = "Tempel Potongan" if self._vector_clipboard.was_cut else "Tempel"
            self.btn_paste_clip.setText(f"📋 {verb} ({self._vector_clipboard.item_count})")
        self._set_overlay_target(self._paste_spring, self._paste_pill, self._fx_paste, has_clip)

        self._layout_overlays()

    def _rebuild_quick_swatches(self) -> None:
        while self._quick_swatch_lay.count():
            item = self._quick_swatch_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        is_ink = self._tool_state.interaction_mode == CanvasInteractionMode.DRAW and self._tool_state.pen_tool not in (
            PenTool.HIGHLIGHTER, PenTool.ERASER_STROKE, PenTool.ERASER_AREA
        )
        cur_rgb = self._tool_state.color_argb & 0x00FFFFFF
        for c in self._quick_colors:
            dot = _ColorDotButton(c, size=22)
            dot.set_selected(is_ink and (c & 0x00FFFFFF) == cur_rgb)
            dot.clicked.connect(lambda _=False, col=c: self._on_quick_swatch_clicked(col))
            self._quick_swatch_lay.addWidget(dot)

    def _sync_pen_popover_controls(self) -> None:
        t = self._tool_state.pen_tool
        for k, cb in self._tool_chips.items():
            cb.setChecked(k == t)

        self._sl_width.blockSignals(True)
        if t == PenTool.HIGHLIGHTER:
            self._sl_width.setRange(60, 420)
            val = self._tool_state.highlighter_width
            self._sl_width.setValue(int(round(val * 10)))
            self._lbl_width.setText(f"Lebar Stabilo: {val:.1f}pt")
        elif t.is_eraser:
            self._sl_width.setRange(60, 480)
            val = self._tool_state.eraser_radius
            self._sl_width.setValue(int(round(val * 10)))
            self._lbl_width.setText(f"Ukuran Penghapus: {val:.1f}pt")
        else:
            self._sl_width.setRange(10, 140)
            val = self._tool_state.stroke_width
            self._sl_width.setValue(int(round(val * 10)))
            self._lbl_width.setText(f"Ketebalan Pena: {val:.1f}pt")
        self._sl_width.blockSignals(False)

        is_eraser = t.is_eraser
        self._stab_row_widget.setVisible(not is_eraser)
        self._hsv_picker.setVisible(not is_eraser)
        self._chk_hl_straight.setVisible(t == PenTool.HIGHLIGHTER)
        self._chk_hl_straight.blockSignals(True)
        self._chk_hl_straight.setChecked(self._tool_state.highlighter_auto_straight)
        self._chk_hl_straight.blockSignals(False)

        if not is_eraser:
            spct = int(round(self._tool_state.stabilizer_level * 100))
            self._sl_stab.blockSignals(True)
            self._sl_stab.setValue(spct)
            self._sl_stab.blockSignals(False)
            self._lbl_stab.setText("Stabilizer: Mati" if spct == 0 else f"Stabilizer: {spct}%")

            is_dark = bool(self._doc and self._doc.template.paper_color.is_dark)
            if t == PenTool.HIGHLIGHTER:
                presets = HIGHLIGHTER_PRESETS
                op = self._tool_state.highlighter_opacity
                op_min, op_max = 0.14, 0.70
            else:
                presets = INK_PRESETS_DARK_PAPER if is_dark else INK_PRESETS_LIGHT_PAPER
                op = self._tool_state.ink_opacity
                op_min, op_max = 0.20, 1.0
            self._hsv_picker.bind(
                color_argb=self._tool_state.color_argb,
                opacity=op,
                op_min=op_min,
                op_max=op_max,
                presets=presets,
                favorites=self._custom_favorites,
            )

    def _update_save_status_indicator(self) -> None:
        if self._has_unsaved:
            self.lbl_save_status.setText("●")
            self.lbl_save_status.setToolTip("Menyimpan perubahan secara otomatis...")
            self.lbl_save_status.setStyleSheet(
                "color: #FFB454; font-size: 11px; font-weight: 800; padding: 0 5px; background: transparent;"
            )
        else:
            self.lbl_save_status.setText("✓")
            self.lbl_save_status.setToolTip("Semua perubahan tersimpan")
            self.lbl_save_status.setStyleSheet(
                "color: #36D6C7; font-size: 11px; font-weight: 800; padding: 0 5px; background: transparent;"
            )

    def _schedule_autosave(self) -> None:
        self._has_unsaved = True
        self._update_save_status_indicator()
        self._autosave_timer.start(1800)

    def save_now(self) -> bool:
        self._autosave_timer.stop()
        if self._doc is None or self._repo is None:
            return False
        ok = self._repo.save_note(self._doc, pdf_exporter=export_note_to_pdf)
        self._has_unsaved = False
        self._update_save_status_indicator()
        if ok and self._doc.linked_pdf_rel_path:
            self.document_saved.emit(self._doc.linked_pdf_rel_path)
        return ok

    def save_if_dirty(self) -> None:
        if self._has_unsaved:
            self.save_now()

    def save_and_exit(self) -> None:
        self.save_now()
        self.back_requested.emit()

    # --------------------------------------------------------- Tool Callbacks
    def _on_pen_toolbar_clicked(self) -> None:
        cur = self._tool_state.pen_tool
        active_pen = cur if cur in (PenTool.BALLPOINT, PenTool.FOUNTAIN, PenTool.PENCIL) else PenTool.BALLPOINT
        self._select_or_toggle_popover(active_pen)

    def _on_eraser_toolbar_clicked(self) -> None:
        cur = self._tool_state.pen_tool
        eraser = PenTool.ERASER_AREA if cur == PenTool.ERASER_AREA else PenTool.ERASER_STROKE
        self._select_or_toggle_popover(eraser)

    def _select_or_toggle_popover(self, tool: PenTool) -> None:
        if self._tool_state.interaction_mode == CanvasInteractionMode.DRAW and self._tool_state.pen_tool == tool:
            self._toggle_pen_popover()
        else:
            self._select_pen_tool(tool)

    def _select_pen_tool(self, tool: PenTool) -> None:
        is_dark = bool(self._doc and self._doc.template.paper_color.is_dark)
        rem_col = self._tool_colors.get(tool)
        if rem_col is None:
            if tool == PenTool.HIGHLIGHTER:
                rem_col = HIGHLIGHTER_PRESETS[0]
            elif self._tool_state.pen_tool != PenTool.HIGHLIGHTER:
                rem_col = self._tool_state.color_argb
            else:
                rem_col = INK_PRESETS_DARK_PAPER[0] if is_dark else INK_PRESETS_LIGHT_PAPER[0]
        rem_w = self._tool_widths.get(tool)

        self._tool_state.interaction_mode = CanvasInteractionMode.DRAW
        self._tool_state.pen_tool = tool
        if tool.is_eraser:
            self._last_eraser_tool = tool
        else:
            self._last_draw_tool = tool
        if tool == PenTool.HIGHLIGHTER:
            self._tool_state.color_argb = rem_col
            if rem_w is not None:
                self._tool_state.highlighter_width = rem_w
        elif tool.is_eraser:
            if rem_w is not None:
                self._tool_state.eraser_radius = rem_w
        else:
            self._tool_state.color_argb = rem_col
            if rem_w is not None:
                self._tool_state.stroke_width = rem_w
        self._lasso = LassoSelection()
        self._sync_ui_and_canvas()

    def _select_interaction_mode(self, mode: CanvasInteractionMode) -> None:
        self._tool_state.interaction_mode = mode
        if mode != CanvasInteractionMode.DRAW:
            self._set_pen_popover_open(False)
        if mode != CanvasInteractionMode.LASSO:
            self._lasso = LassoSelection()
        self._sync_ui_and_canvas()

    def _toggle_pen_popover(self) -> None:
        self._set_pen_popover_open(not self._pen_popover_open)

    def _set_pen_popover_open(self, visible: bool) -> None:
        self._pen_popover_open = visible
        self.btn_palette.setChecked(visible)
        if visible:
            self._sync_pen_popover_controls()
        self._set_overlay_target(self._popover_spring, self._pen_popover, self._fx_popover, visible)
        self._layout_overlays()

    def _toggle_toolbar_collapsed(self) -> None:
        self._toolbar_collapsed = not self._toolbar_collapsed
        self._toolbar_pill.setVisible(not self._toolbar_collapsed)
        self._mini_pill.setVisible(self._toolbar_collapsed)
        self._toolbar_spring.snap(0.0)
        self._toolbar_spring.target = 1.0
        (self._fx_mini if self._toolbar_collapsed else self._fx_toolbar).setOpacity(0.0)
        self._ui_ticker.start()
        if self._toolbar_collapsed:
            self._set_pen_popover_open(False)
        self._layout_overlays()

    def _toggle_page_strip(self) -> None:
        self._page_strip_open = not self._page_strip_open
        self.btn_strip_toggle.setChecked(self._page_strip_open)
        if self._page_strip_open:
            self._refresh_page_strip()
        self._set_overlay_target(self._strip_spring, self._page_strip, self._fx_strip, self._page_strip_open)
        self._layout_overlays()

    def _on_quick_swatch_clicked(self, argb: int) -> None:
        self._on_color_selected(argb)
        if self._tool_state.interaction_mode != CanvasInteractionMode.DRAW or self._tool_state.pen_tool.is_eraser:
            self._select_pen_tool(PenTool.BALLPOINT)

    def _on_color_selected(self, argb: int) -> None:
        t = self._tool_state.pen_tool
        self._tool_state.color_argb = argb
        if not t.is_eraser:
            self._tool_colors[t] = argb
        if t != PenTool.HIGHLIGHTER:
            if argb not in self._quick_colors:
                self._quick_colors = list(dict.fromkeys([argb] + self._quick_colors))[:4]
        self._persist_tool_prefs()
        self._sync_ui_and_canvas()

    def _pin_favorite_color(self, argb: int) -> None:
        opaque = 0xFF000000 | (argb & 0x00FFFFFF)
        self._custom_favorites = list(dict.fromkeys([opaque] + self._custom_favorites))[:8]
        self._quick_colors = list(dict.fromkeys([opaque] + self._quick_colors))[:4]
        self._persist_tool_prefs()
        self._show_toast("Warna favorit disimpan")
        self._sync_ui_and_canvas()

    def _remove_favorite_color(self, argb: int) -> None:
        rgb = argb & 0x00FFFFFF
        self._custom_favorites = [c for c in self._custom_favorites if (c & 0x00FFFFFF) != rgb]
        self._persist_tool_prefs()
        self._sync_ui_and_canvas()

    def _on_width_slider_changed(self, raw_val: int) -> None:
        w = raw_val / 10.0
        t = self._tool_state.pen_tool
        self._tool_widths[t] = w
        if t == PenTool.HIGHLIGHTER:
            self._tool_state.highlighter_width = w
            self._lbl_width.setText(f"Lebar Stabilo: {w:.1f}pt")
        elif t.is_eraser:
            self._tool_state.eraser_radius = w
            self._lbl_width.setText(f"Ukuran Penghapus: {w:.1f}pt")
        else:
            self._tool_state.stroke_width = w
            self._lbl_width.setText(f"Ketebalan Pena: {w:.1f}pt")
        self._persist_tool_prefs()
        self.canvas.update()

    def _on_stabilizer_slider_changed(self, val: int) -> None:
        self._tool_state.stabilizer_level = max(0.0, min(1.0, val / 100.0))
        self._lbl_stab.setText("Stabilizer: Mati" if val == 0 else f"Stabilizer: {val}%")
        self._persist_tool_prefs()

    def _on_opacity_changed(self, op: float) -> None:
        if self._tool_state.pen_tool == PenTool.HIGHLIGHTER:
            self._tool_state.highlighter_opacity = max(0.14, min(0.70, op))
        else:
            self._tool_state.ink_opacity = max(0.15, min(1.0, op))

    def _on_hl_straight_toggled(self, on: bool) -> None:
        self._tool_state.highlighter_auto_straight = bool(on)
        self._persist_tool_prefs()

    def _toggle_auto_shape(self) -> None:
        nxt = not self._tool_state.auto_shape_hold_to_snap
        self._tool_state.auto_shape_hold_to_snap = nxt
        self._persist_tool_prefs()
        self._show_toast("Auto-Shape AKTIF (tahan kursor ~0.4d)" if nxt else "Auto-Shape dimatikan")
        self._sync_ui_and_canvas()

    # ------------------------------------------------------ Canvas Mutations
    def _apply_page_update(self, updated_page: NotePage, *, lasso: LassoSelection | None = None) -> None:
        if self._doc is None:
            return
        self._doc.pages[self._current_page_idx] = updated_page
        self._doc.updated_at_ms = now_ms()
        if lasso is not None:
            self._lasso = lasso
        self._sync_ui_and_canvas()
        if self._page_strip_open:
            self._refresh_page_strip()
        self._schedule_autosave()

    def _on_stroke_committed(self, stroke: VectorStroke) -> None:
        page = self._current_page()
        if page is None:
            return
        self._undo_mgr().record_before_change(page)
        updated = page.clone()
        updated.strokes.append(stroke)
        self._apply_page_update(updated)

    def _on_page_mutated(self, updated_page: NotePage, record_undo: bool) -> None:
        page = self._current_page()
        if page is None:
            return
        if record_undo:
            self._undo_mgr().record_before_change(page)
        self._apply_page_update(updated_page)

    def _on_lasso_changed(self, sel: LassoSelection) -> None:
        self._lasso = sel
        self._sync_ui_and_canvas()

    def _scale_lasso(self, factor: float) -> None:
        page = self._current_page()
        if page is None or self._lasso.is_empty:
            return
        self._undo_mgr().record_before_change(page)
        updated, new_sel = LassoController.scale(page, self._lasso, factor)
        self._apply_page_update(updated, lasso=new_sel)

    def _recolor_lasso_dialog(self) -> None:
        if self._doc is None or self._lasso.is_empty:
            return
        base = INK_PRESETS_DARK_PAPER if self._doc.template.paper_color.is_dark else INK_PRESETS_LIGHT_PAPER
        palette = list(dict.fromkeys(self._custom_favorites + base))
        dlg = LassoRecolorDialog(palette, self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.chosen_argb is not None:
            page = self._current_page()
            if page is None:
                return
            self._undo_mgr().record_before_change(page)
            updated = LassoController.recolor(page, self._lasso, dlg.chosen_argb)
            self._apply_page_update(updated)

    def _duplicate_lasso(self) -> None:
        page = self._current_page()
        if page is None or self._lasso.is_empty:
            return
        self._undo_mgr().record_before_change(page)
        updated, new_sel = LassoController.duplicate(page, self._lasso, 24.0, 24.0)
        self._apply_page_update(updated, lasso=new_sel)

    @staticmethod
    def _current_os_clipboard_img_key() -> int | None:
        cb = QApplication.clipboard()
        if cb is None:
            return None
        qimg = cb.image()
        if qimg.isNull():
            return None
        return int(qimg.cacheKey())

    def _copy_lasso(self) -> bool:
        page = self._current_page()
        if self._doc is None or page is None or self._lasso.is_empty:
            return False
        clip = LassoController.extract_clipboard(
            page,
            self._lasso,
            source_note_id=self._doc.note_id,
            source_page_index=self._current_page_idx,
            was_cut=False,
        )
        if clip is None or clip.is_empty:
            return False
        self._vector_clipboard = clip
        self._os_clipboard_img_key = self._current_os_clipboard_img_key()
        self._sync_ui_and_canvas()
        self._show_toast(f"{clip.item_count} elemen disalin — pindah halaman lalu klik Tempel (Ctrl+V)")
        return True

    def _cut_lasso(self) -> bool:
        page = self._current_page()
        if self._doc is None or page is None or self._lasso.is_empty:
            return False
        clip = LassoController.extract_clipboard(
            page,
            self._lasso,
            source_note_id=self._doc.note_id,
            source_page_index=self._current_page_idx,
            was_cut=True,
        )
        if clip is None or clip.is_empty:
            return False
        self._vector_clipboard = clip
        self._os_clipboard_img_key = self._current_os_clipboard_img_key()
        self._undo_mgr().record_before_change(page)
        updated = LassoController.delete(page, self._lasso)
        self._apply_page_update(updated, lasso=LassoSelection())
        self._show_toast(f"{clip.item_count} elemen dipotong — pindah halaman lalu klik Tempel (Ctrl+V)")
        return True

    def _paste_vector_clipboard(self) -> bool:
        page = self._current_page()
        clip = self._vector_clipboard
        if self._doc is None or page is None or clip is None or clip.is_empty:
            return False
        self._undo_mgr().record_before_change(page)
        cx, cy = self.canvas.get_viewport_center_world()
        updated, new_sel = LassoController.paste_clipboard(
            page,
            clip,
            page_mode=self._doc.mode,
            target_note_id=self._doc.note_id,
            target_page_index=self._current_page_idx,
            viewport_center=(cx, cy),
            same_page_offset=24.0,
        )
        # After pasting cut items once on a page, mark subsequent pastes as copies so repeated pastes offset cleanly
        if clip.was_cut:
            self._vector_clipboard = LassoClipboard(
                strokes=clip.strokes,
                text_boxes=clip.text_boxes,
                images=clip.images,
                bounds=new_sel.bounds or clip.bounds,
                source_note_id=self._doc.note_id,
                source_page_index=self._current_page_idx,
                was_cut=False,
            )
        self._tool_state.interaction_mode = CanvasInteractionMode.LASSO
        self._apply_page_update(updated, lasso=new_sel)
        self._show_toast(f"{new_sel.item_count} elemen ditempel! Geser langsung untuk mengatur posisi.")
        return True

    def _clear_vector_clipboard(self) -> None:
        self._vector_clipboard = None
        self._sync_ui_and_canvas()
        self._show_toast("Clipboard coretan dikosongkan")

    def _paste_smart(self) -> None:
        os_key = self._current_os_clipboard_img_key()
        has_fresh_os_img = os_key is not None and os_key != self._os_clipboard_img_key
        if has_fresh_os_img:
            self._paste_clipboard_image()
            return
        if self._vector_clipboard is not None and not self._vector_clipboard.is_empty:
            self._paste_vector_clipboard()
            return
        if os_key is not None:
            self._paste_clipboard_image()
            return
        self._show_toast("Clipboard kosong — pilih coretan dengan Lasso lalu Salin/Potong")

    def _delete_lasso(self) -> None:
        page = self._current_page()
        if page is None or self._lasso.is_empty:
            return
        self._undo_mgr().record_before_change(page)
        updated = LassoController.delete(page, self._lasso)
        self._apply_page_update(updated, lasso=LassoSelection())

    def _on_request_insert_text(self, wx: float, wy: float) -> None:
        if self._doc is None:
            return
        dlg = InsertTextDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted or dlg.result_data is None:
            return
        txt, font_sp, is_bold = dlg.result_data
        page = self._current_page()
        if page is None:
            return
        self._undo_mgr().record_before_change(page)
        ink = (
            self._doc.template.paper_color.default_ink_argb
            if self._tool_state.pen_tool == PenTool.HIGHLIGHTER
            else self._tool_state.color_argb
        )
        tb = CanvasTextBox(
            id=str(uuid.uuid4()),
            text=txt,
            x=wx,
            y=wy,
            width=260.0,
            font_size_sp=font_sp,
            color_argb=ink,
            is_bold=is_bold,
        )
        updated = page.clone()
        updated.text_boxes.append(tb)
        self._tool_state.interaction_mode = CanvasInteractionMode.DRAW
        self._apply_page_update(updated)

    def _pick_and_insert_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Pilih Gambar / Foto Papan Tulis", "", "Gambar (*.png *.jpg *.jpeg *.webp *.bmp)"
        )
        if not path:
            return
        try:
            raw = Path(path).read_bytes()
            self._insert_image_bytes(raw)
        except Exception as exc:
            self._show_toast(f"Gagal memuat gambar: {exc}")

    def _paste_clipboard_image(self) -> None:
        cb = QApplication.clipboard()
        if cb is None:
            return
        qimg = cb.image()
        if qimg.isNull():
            return
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        qimg.save(buf, "PNG")
        self._insert_image_bytes(bytes(buf.data()))

    def _insert_image_bytes(self, raw: bytes) -> None:
        if self._repo is None or self._doc is None:
            return
        page = self._current_page()
        if page is None:
            return
        try:
            sha, img_w, img_h, _dest = self._repo.save_image_asset_from_bytes(raw)
        except Exception as exc:
            self._show_toast(f"Format gambar tidak didukung: {exc}")
            return

        cx, cy = self.canvas.get_viewport_center_world()
        max_w = max(180.0, min(440.0, page.width_pt * 0.65))
        aspect = float(img_h) / max(1.0, float(img_w))
        w = max_w
        h = max(90.0, min(page.height_pt * 0.65, w * aspect))
        item = CanvasImageItem(
            id=str(uuid.uuid4()),
            asset_sha256=sha,
            local_rel_path=self._repo.paths.asset_rel_path(sha),
            x=cx - w * 0.5,
            y=cy - h * 0.5,
            width=w,
            height=h,
        )
        self._undo_mgr().record_before_change(page)
        updated = page.clone()
        updated.images.append(item)
        sel = LassoSelection(image_ids={item.id})
        sel.bounds = LassoController.compute_bounds(updated, sel)
        self._tool_state.interaction_mode = CanvasInteractionMode.LASSO
        self._apply_page_update(updated, lasso=sel)
        self._show_toast("Gambar disisipkan! Geser atau ubah ukuran langsung di kanvas.")

    # ------------------------------------------------------- Undo / Redo / Pages
    def undo(self) -> None:
        page = self._current_page()
        if page is None:
            return
        restored = self._undo_mgr().undo(page)
        if restored is not None:
            self._apply_page_update(restored, lasso=LassoSelection())

    def redo(self) -> None:
        page = self._current_page()
        if page is None:
            return
        restored = self._undo_mgr().redo(page)
        if restored is not None:
            self._apply_page_update(restored, lasso=LassoSelection())

    def go_to_page(self, target_idx: int) -> None:
        if self._doc is None:
            return
        clamped = max(0, min(len(self._doc.pages) - 1, int(target_idx)))
        if clamped == self._current_page_idx:
            return
        self._current_page_idx = clamped
        self._lasso = LassoSelection()
        self._sync_ui_and_canvas(fit_view=True)
        self._refresh_page_strip()

    def _remap_undo_on_insert(self, insert_at: int) -> None:
        self._undo_managers = {
            (k + 1 if k >= insert_at else k): v
            for k, v in self._undo_managers.items()
        }

    def _remap_undo_on_delete(self, del_idx: int) -> None:
        self._undo_managers = {
            (k - 1 if k > del_idx else k): v
            for k, v in self._undo_managers.items()
            if k != del_idx
        }

    def _remap_undo_on_move(self, from_idx: int, to_idx: int) -> None:
        if self._doc is None:
            return
        order = list(range(len(self._doc.pages)))
        moved = order.pop(from_idx)
        order.insert(to_idx, moved)
        self._undo_managers = {
            new_i: self._undo_managers[old_i]
            for new_i, old_i in enumerate(order)
            if old_i in self._undo_managers
        }

    def insert_blank_page(self, at_idx: int) -> bool:
        if self._doc is None or self._doc.mode == PageMode.INFINITE:
            return False
        insert_at = max(0, min(len(self._doc.pages), int(at_idx)))
        ref = self._current_page()
        new_pg = NotePage(
            index=insert_at,
            width_pt=ref.width_pt if ref else self._doc.page_size_preset.width_pt,
            height_pt=ref.height_pt if ref else self._doc.page_size_preset.height_pt,
            pdf_page_index=None,
        )
        self._remap_undo_on_insert(insert_at)
        self._doc.pages.insert(insert_at, new_pg)
        for i, p in enumerate(self._doc.pages):
            p.index = i
        self._doc.updated_at_ms = now_ms()
        self._current_page_idx = insert_at
        self._lasso = LassoSelection()
        self._page_undo_state = ("added", insert_at, None, None)
        self._sync_ui_and_canvas(fit_view=True)
        self._refresh_page_strip()
        self._schedule_autosave()
        self._show_toast(
            f"Halaman {insert_at + 1} ditambahkan",
            action_label="Urungkan",
            action_cb=self.undo_last_page_action,
        )
        return True

    def add_new_page_after_current(self) -> None:
        self.insert_blank_page(self._current_page_idx + 1)

    def delete_page(self, idx: int, *, confirm_if_non_empty: bool = True) -> bool:
        if self._doc is None or self._doc.mode == PageMode.INFINITE:
            return False
        if len(self._doc.pages) <= 1:
            self._show_toast("Halaman terakhir tidak bisa dihapus — gunakan Kosongkan Coretan.")
            return False
        if not (0 <= idx < len(self._doc.pages)):
            return False

        target = self._doc.pages[idx]
        has_content = target.item_count > 0 or target.pdf_page_index is not None
        if confirm_if_non_empty and has_content:
            title = f"Slide {target.pdf_page_index + 1}" if target.pdf_page_index is not None else f"Halaman {idx + 1}"
            detail = (
                f"{title} memiliki {target.item_count} elemen coretan/teks/gambar."
                if target.item_count > 0
                else f"{title} merupakan halaman PDF asli."
            )
            ans = QMessageBox.question(
                self,
                "Hapus Halaman?",
                f"Yakin ingin menghapus {title}?\n{detail}\n\nKamu tetap bisa klik 'Urungkan' segera setelah dihapus.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return False

        deleted_clone = target.clone()
        deleted_mgr = self._undo_managers.get(idx)
        self._doc.pages.pop(idx)
        self._remap_undo_on_delete(idx)
        for i, p in enumerate(self._doc.pages):
            p.index = i
        self._doc.updated_at_ms = now_ms()
        if idx < self._current_page_idx:
            self._current_page_idx = max(0, self._current_page_idx - 1)
        else:
            self._current_page_idx = max(0, min(self._current_page_idx, len(self._doc.pages) - 1))
        self._lasso = LassoSelection()
        self._page_undo_state = ("deleted", idx, deleted_clone, deleted_mgr)
        self._sync_ui_and_canvas(fit_view=True)
        self._refresh_page_strip()
        self._schedule_autosave()
        self._show_toast(
            f"Halaman {idx + 1} dihapus",
            action_label="Urungkan",
            action_cb=self.undo_last_page_action,
        )
        return True

    def duplicate_page(self, idx: int) -> bool:
        if self._doc is None or self._doc.mode == PageMode.INFINITE:
            return False
        if not (0 <= idx < len(self._doc.pages)):
            return False
        dup = self._doc.pages[idx].clone()
        for st in dup.strokes:
            st.id = str(uuid.uuid4())
        for tb in dup.text_boxes:
            tb.id = str(uuid.uuid4())
        for im in dup.images:
            im.id = str(uuid.uuid4())
        insert_at = idx + 1
        self._remap_undo_on_insert(insert_at)
        self._doc.pages.insert(insert_at, dup)
        for i, p in enumerate(self._doc.pages):
            p.index = i
        self._doc.updated_at_ms = now_ms()
        self._current_page_idx = insert_at
        self._lasso = LassoSelection()
        self._page_undo_state = ("added", insert_at, None, None)
        self._sync_ui_and_canvas(fit_view=True)
        self._refresh_page_strip()
        self._schedule_autosave()
        self._show_toast(
            f"Halaman {idx + 1} diduplikat",
            action_label="Urungkan",
            action_cb=self.undo_last_page_action,
        )
        return True

    def move_page(self, from_idx: int, to_idx: int) -> bool:
        if self._doc is None or self._doc.mode == PageMode.INFINITE:
            return False
        n = len(self._doc.pages)
        if not (0 <= from_idx < n and 0 <= to_idx < n) or from_idx == to_idx:
            return False
        self._remap_undo_on_move(from_idx, to_idx)
        pg = self._doc.pages.pop(from_idx)
        self._doc.pages.insert(to_idx, pg)
        for i, p in enumerate(self._doc.pages):
            p.index = i
        if self._current_page_idx == from_idx:
            self._current_page_idx = to_idx
        elif from_idx < self._current_page_idx <= to_idx:
            self._current_page_idx -= 1
        elif to_idx <= self._current_page_idx < from_idx:
            self._current_page_idx += 1
        self._doc.updated_at_ms = now_ms()
        self._page_undo_state = None
        self._lasso = LassoSelection()
        self._sync_ui_and_canvas(fit_view=True)
        self._refresh_page_strip()
        self._schedule_autosave()
        self._show_toast(f"Halaman dipindah ke posisi {to_idx + 1}")
        return True

    def clear_page(self, idx: int) -> bool:
        if self._doc is None or not (0 <= idx < len(self._doc.pages)):
            return False
        target = self._doc.pages[idx]
        if target.item_count == 0:
            self._show_toast("Halaman sudah kosong")
            return False
        self._undo_mgr(idx).record_before_change(target)
        cleared = target.clone()
        cleared.strokes.clear()
        cleared.text_boxes.clear()
        cleared.images.clear()
        self._doc.pages[idx] = cleared
        self._doc.updated_at_ms = now_ms()
        if idx == self._current_page_idx:
            self._lasso = LassoSelection()
        self._sync_ui_and_canvas()
        self._refresh_page_strip()
        self._schedule_autosave()
        self._show_toast(f"Coretan Halaman {idx + 1} dikosongkan (Ctrl+Z untuk batal)")
        return True

    def undo_last_page_action(self) -> bool:
        if self._doc is None or self._page_undo_state is None:
            return False
        kind, idx, saved_page, saved_mgr = self._page_undo_state
        self._page_undo_state = None
        if kind == "added":
            if len(self._doc.pages) <= 1 or not (0 <= idx < len(self._doc.pages)):
                return False
            self._doc.pages.pop(idx)
            self._remap_undo_on_delete(idx)
            for i, p in enumerate(self._doc.pages):
                p.index = i
            self._doc.updated_at_ms = now_ms()
            self._current_page_idx = max(0, min(idx - 1, len(self._doc.pages) - 1))
            self._lasso = LassoSelection()
            self._sync_ui_and_canvas(fit_view=True)
            self._refresh_page_strip()
            self._schedule_autosave()
            self._show_toast("Penambahan halaman dibatalkan")
            return True
        if kind == "deleted" and saved_page is not None:
            insert_at = max(0, min(len(self._doc.pages), idx))
            self._remap_undo_on_insert(insert_at)
            restored = saved_page.clone()
            self._doc.pages.insert(insert_at, restored)
            if saved_mgr is not None:
                self._undo_managers[insert_at] = saved_mgr
            for i, p in enumerate(self._doc.pages):
                p.index = i
            self._doc.updated_at_ms = now_ms()
            self._current_page_idx = insert_at
            self._lasso = LassoSelection()
            self._sync_ui_and_canvas(fit_view=True)
            self._refresh_page_strip()
            self._schedule_autosave()
            self._show_toast(f"Halaman {insert_at + 1} dikembalikan")
            return True
        return False

    def _sync_page_strip_buttons(self) -> None:
        if self._doc is None:
            return
        total = len(self._doc.pages)
        idx = self._current_page_idx
        page = self._current_page()
        self.btn_pg_up.setEnabled(idx > 0)
        self.btn_pg_down.setEnabled(idx < total - 1)
        self.btn_pg_dup.setEnabled(total > 0)
        self.btn_pg_clear.setEnabled(page is not None and page.item_count > 0)
        self.btn_pg_del.setEnabled(total > 1)
        self.btn_pg_del.setToolTip(
            "Hapus halaman aktif" if total > 1 else "Halaman terakhir tidak bisa dihapus — gunakan 🧹 Kosongkan"
        )

    def _refresh_page_strip(self) -> None:
        if self._doc is None:
            return
        self._page_list.blockSignals(True)
        self._page_list.clear()
        for p in self._doc.pages:
            title = f"Slide {p.pdf_page_index + 1}" if p.pdf_page_index is not None else f"Hal {p.index + 1}"
            cnt = p.item_count
            if cnt > 0:
                sub = f"{cnt} elemen"
            elif p.pdf_page_index is not None:
                sub = "(Asli)"
            else:
                sub = "(Kosong)"
            it = QListWidgetItem(f"{title}\n{sub}")
            it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it.setSizeHint(QSize(148, 46))
            self._page_list.addItem(it)
        if 0 <= self._current_page_idx < self._page_list.count():
            self._page_list.setCurrentRow(self._current_page_idx)
        self._page_list.blockSignals(False)
        self._sync_page_strip_buttons()

    def _on_page_strip_clicked(self, row: int) -> None:
        if row >= 0:
            self.go_to_page(row)

    def _show_page_context_menu(self, pos) -> None:
        if self._doc is None or self._doc.mode == PageMode.INFINITE:
            return
        item = self._page_list.itemAt(pos)
        if item is None:
            return
        row = self._page_list.row(item)
        total = len(self._doc.pages)
        if not (0 <= row < total):
            return
        page = self._doc.pages[row]

        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background: #061842;
                color: #F0FAFF;
                border: 1px solid #16CFFB;
                border-radius: 8px;
                padding: 4px;
            }
            QMenu::item { padding: 6px 14px; border-radius: 5px; }
            QMenu::item:selected { background: #14428A; color: #77FEFC; }
            QMenu::item:disabled { color: #4A6D9A; }
            QMenu::separator { height: 1px; background: #14428A; margin: 4px 8px; }
        """)
        act_ins_before = menu.addAction("＋ Sisipkan Halaman Sebelum")
        act_ins_after = menu.addAction("＋ Sisipkan Halaman Sesudah")
        act_dup = menu.addAction("⧉ Duplikat Halaman")
        menu.addSeparator()
        act_up = menu.addAction("↑ Pindah ke Atas")
        act_up.setEnabled(row > 0)
        act_down = menu.addAction("↓ Pindah ke Bawah")
        act_down.setEnabled(row < total - 1)
        menu.addSeparator()
        act_clear = menu.addAction("🧹 Kosongkan Coretan")
        act_clear.setEnabled(page.item_count > 0)
        act_del = menu.addAction("🗑 Hapus Halaman")
        act_del.setEnabled(total > 1)

        chosen = menu.exec(self._page_list.viewport().mapToGlobal(pos))
        if chosen == act_ins_before:
            self.insert_blank_page(row)
        elif chosen == act_ins_after:
            self.insert_blank_page(row + 1)
        elif chosen == act_dup:
            self.duplicate_page(row)
        elif chosen == act_up:
            self.move_page(row, row - 1)
        elif chosen == act_down:
            self.move_page(row, row + 1)
        elif chosen == act_clear:
            self.clear_page(row)
        elif chosen == act_del:
            self.delete_page(row)

    # ------------------------------------------------------------ Doc Options
    def _open_doc_options(self) -> None:
        if self._doc is None:
            return
        dlg = DocumentOptionsDialog(self._doc, self)
        dlg.template_changed.connect(self._on_template_changed)
        dlg.export_midnight_toggled.connect(self._on_export_midnight_toggled)
        dlg.infinite_export_changed.connect(self._on_infinite_export_changed)
        dlg.save_now_requested.connect(self._on_manual_save_now)
        dlg.open_pdf_requested.connect(self._on_open_exported_pdf)
        dlg.open_shortcuts_requested.connect(self.open_shortcuts_dialog)
        dlg.exec()

    def open_shortcuts_dialog(self) -> None:
        dlg = PenTabletShortcutsDialog(self.settings, self)
        dlg.shortcuts_applied.connect(self._on_shortcuts_applied)
        dlg.exec()
        self.canvas.setFocus()

    def _on_shortcuts_applied(self) -> None:
        self.reload_shortcuts()
        self._show_toast("Shortcut Pen Tablet diperbarui")

    def _step_brush_size(self, delta: int) -> None:
        """Increment or decrement active pen/highlighter/eraser size (`[` / `]` or VEIKK Dial)."""
        if delta == 0:
            return
        sign = 1 if delta > 0 else -1
        t = self._tool_state.pen_tool
        if t == PenTool.HIGHLIGHTER:
            nxt = round(clamp(self._tool_state.highlighter_width + sign * 2.0, 6.0, 42.0), 1)
            self._tool_state.highlighter_width = nxt
            self._tool_widths[t] = nxt
            label = f"Lebar Stabilo: {nxt:.1f}pt"
        elif t.is_eraser:
            nxt = round(clamp(self._tool_state.eraser_radius + sign * 3.0, 6.0, 48.0), 1)
            self._tool_state.eraser_radius = nxt
            self._tool_widths[t] = nxt
            label = f"Ukuran Penghapus: {nxt:.1f}pt"
        else:
            step = 0.4 if self._tool_state.stroke_width < 4.0 else 0.8
            nxt = round(clamp(self._tool_state.stroke_width + sign * step, 1.0, 14.0), 1)
            self._tool_state.stroke_width = nxt
            self._tool_widths[t] = nxt
            label = f"Ketebalan Pena: {nxt:.1f}pt"
        self._persist_tool_prefs()
        self._sync_pen_popover_controls()
        self.canvas.update()
        self._show_toast(label)

    def _toggle_pen_eraser_swap(self) -> None:
        if self._tool_state.interaction_mode == CanvasInteractionMode.DRAW and self._tool_state.pen_tool.is_eraser:
            self._select_pen_tool(self._last_draw_tool)
            self._show_toast(f"Pena: {self._last_draw_tool.label}")
        else:
            self._select_pen_tool(self._last_eraser_tool)
            self._show_toast(f"Penghapus: {self._last_eraser_tool.label}")

    def _cycle_quick_color(self) -> None:
        if not self._quick_colors:
            return
        cur_rgb = self._tool_state.color_argb & 0x00FFFFFF
        idx = 0
        for i, c in enumerate(self._quick_colors):
            if (c & 0x00FFFFFF) == cur_rgb:
                idx = (i + 1) % len(self._quick_colors)
                break
        chosen = self._quick_colors[idx]
        self._on_quick_swatch_clicked(chosen)
        self._show_toast(f"Warna: {to_hex_rgb(chosen)}")

    def _on_template_changed(self, style: PaperTemplate | None, paper: PaperColor | None) -> None:
        if self._doc is None:
            return
        was_dark = self._doc.template.paper_color.is_dark
        if style is not None:
            self._doc.template.style = style
            self.settings.set(velvet_notes_default_template=style.value)
        if paper is not None:
            self._doc.template.paper_color = paper
            self.settings.set(velvet_notes_default_paper=paper.value)
            if paper.is_dark != was_dark:
                base = INK_PRESETS_DARK_PAPER[:3] if paper.is_dark else INK_PRESETS_LIGHT_PAPER[:3]
                self._quick_colors = list(dict.fromkeys(self._custom_favorites + base))[:4]
                if self._tool_state.pen_tool != PenTool.HIGHLIGHTER:
                    self._tool_state.color_argb = paper.default_ink_argb
        self._sync_ui_and_canvas()
        self._schedule_autosave()

    def _on_export_midnight_toggled(self, on: bool) -> None:
        if self._doc is None:
            return
        self._doc.export_midnight_as_light = bool(on)
        self.settings.set(velvet_notes_export_light=bool(on))
        self._schedule_autosave()

    def _on_infinite_export_changed(self, mode: InfiniteExportMode) -> None:
        if self._doc is None:
            return
        self._doc.infinite_export_mode = mode
        self._schedule_autosave()

    def _on_manual_save_now(self) -> None:
        ok = self.save_now()
        self._show_toast("Catatan disimpan & PDF diekspor!" if ok else "Gagal mengekspor PDF.")

    def _on_open_exported_pdf(self) -> None:
        self.save_now()
        if self._doc and self._repo and self._doc.linked_pdf_rel_path:
            p = self._repo.paths.pdf_file_for_rel_path(self._doc.linked_pdf_rel_path)
            if p.is_file():
                self.open_pdf_external.emit(str(p))

    # ------------------------------------------------------------ Canvas Events
    def _on_canvas_interaction_started(self) -> None:
        if self._pen_popover_open:
            self._set_pen_popover_open(False)

    def _on_zoom_changed(self, scale: float) -> None:
        self.btn_zoom.setText(f"{int(round(scale * 100))}%")
        self._layout_overlays()

    def _on_rotation_changed(self, deg: float) -> None:
        norm = ((deg + 180.0) % 360.0) - 180.0
        rounded = int(round(norm))
        if abs(rounded) < 1:
            self.btn_rotation.setVisible(False)
        else:
            self.btn_rotation.setText(f"{rounded:+d}°" if rounded > 0 else f"{rounded}°")
            self.btn_rotation.setVisible(True)
        self._layout_overlays()

    def _on_color_eyedropped(self, argb: int) -> None:
        self._on_color_selected(argb)
        if self._tool_state.interaction_mode == CanvasInteractionMode.EYEDROPPER:
            self._tool_state.interaction_mode = CanvasInteractionMode.DRAW
            if self._tool_state.pen_tool.is_eraser:
                self._tool_state.pen_tool = self._last_draw_tool
            self._sync_ui_and_canvas()
        self._show_toast(f"Warna diambil: {to_hex_rgb(argb)}")

    def _on_pdf_zoom_settled(self, scale: float) -> None:
        page = self._current_page()
        if page is None or self._doc is None or self._doc.mode != PageMode.PDF_ANNOTATION:
            return
        desired = int(round(page.width_pt * scale * 2.1))
        bg = self._load_pdf_bg_for_current(target_width_px=desired)
        if bg is not None:
            self.canvas.bind_state(
                page=page,
                mode=self._doc.mode,
                template=self._doc.template,
                tool_state=self._tool_state,
                lasso=self._lasso,
                pdf_bg=bg,
                assets_dir=self._repo.paths.assets_dir if self._repo else None,
            )

    def _on_auto_shape_snapped(self, shape_type: RecognizedShapeType) -> None:
        self._show_toast(f"Auto-Shape: {shape_type.label_id}")

    def _show_toast(
        self,
        msg: str,
        *,
        action_label: str | None = None,
        action_cb: Callable[[], None] | None = None,
        duration_ms: int | None = None,
    ) -> None:
        self._lbl_toast.setText(msg)
        self._toast_action_cb = action_cb if (action_label and action_cb is not None) else None
        if self._toast_action_cb is not None and action_label:
            self.btn_toast_action.setText(action_label)
            self.btn_toast_action.setVisible(True)
            timeout = duration_ms if duration_ms is not None else 4800
        else:
            self.btn_toast_action.setVisible(False)
            timeout = duration_ms if duration_ms is not None else 2100
        self._set_overlay_target(self._toast_spring, self._toast_pill, self._fx_toast, True)
        self._layout_overlays()
        self._toast_timer.start(timeout)

    def _on_toast_action_clicked(self) -> None:
        cb = self._toast_action_cb
        self._toast_action_cb = None
        self._toast_timer.stop()
        self._hide_toast()
        if cb is not None:
            cb()

    def _hide_toast(self) -> None:
        self._toast_action_cb = None
        self._set_overlay_target(self._toast_spring, self._toast_pill, self._fx_toast, False)
