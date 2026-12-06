# -*- coding: utf-8 -*-
"""Interactive Visual PDF Reader, Image Viewer & Velvet Command Hub for Velvet Storage.

Delivers daily-driver capabilities Windows File Explorer cannot match:
  - `VelvetPdfPreviewWidget`: Chrome-grade PDFium page rendering (zero Windows file locking!),
    LRU page cache, zoom/fit, page jump, remembered reading page, text toggle & Copy Page.
  - `VelvetImagePreviewWidget`: High-DPI EXIF-aware image viewer with zoom, rotate & Copy Image.
  - `VelvetCommandHubWidget`: Actionable Study & Essentials Command Center with 1-click Copy File
    (OS clipboard `Ctrl+V` ready for WhatsApp/Chrome/Word!), Continue Studying & Course Readiness.
"""
from __future__ import annotations

import logging
from collections import OrderedDict
from pathlib import Path

from PyQt6.QtCore import QMimeData, QSize, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QImage, QImageReader, QPixmap, QTextDocument, QTransform
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

import audio_manager
from theme import markdown_preview_html, sp
from velvet_widgets import VelvetDivider, VelvetFluidButton, VelvetSpinBox

log = logging.getLogger("velvet.preview")

try:
    import pypdfium2 as _pdfium
except Exception:
    _pdfium = None

MAX_PDF_RAM_BYTES = 48 * 1024 * 1024  # Read into RAM so Windows never locks open PDFs!


def pdfium_available() -> bool:
    return _pdfium is not None


def copy_file_to_clipboard(abs_path: Path) -> bool:
    """Place a real OS file reference (`QUrl.fromLocalFile`) + path text onto the clipboard.

    Allows pressing `Ctrl+V` directly into WhatsApp Desktop, Discord, Gmail, or Windows Explorer!
    """
    cb = QApplication.clipboard()
    if cb is None or not abs_path.exists():
        return False
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(abs_path.resolve()))])
    mime.setText(str(abs_path.resolve()))
    cb.setMimeData(mime)
    return True


def _pdfium_bitmap_to_qimage(bitmap) -> QImage:
    """Convert a `pypdfium2` PdfBitmap cleanly into an owned `QImage`."""
    try:
        pil_img = bitmap.to_pil().convert("RGBA")
        raw = pil_img.tobytes("raw", "RGBA")
        qimg = QImage(raw, pil_img.width, pil_img.height, pil_img.width * 4, QImage.Format.Format_RGBA8888)
        return qimg.copy()
    except Exception:
        # Pure-Qt fallback using raw BGRA buffer if Pillow isn't present
        w, h = int(bitmap.width), int(bitmap.height)
        stride = int(bitmap.stride)
        buf = bytes(bitmap.buffer)
        fmt = QImage.Format.Format_ARGB32 if bitmap.n_channels == 4 else QImage.Format.Format_BGR888
        return QImage(buf, w, h, stride, fmt).copy()


def _fmt_kb(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


# ===========================================================================
# 1. Interactive Visual PDF Reader (Chrome PDFium + LRU Cache + Text Toggle)
# ===========================================================================
class VelvetPdfPreviewWidget(QWidget):
    """Built-in visual PDF viewer with page jump, zoom/fit, Copy Page, Text toggle & page memory."""

    page_changed = pyqtSignal(int)         # 0-based page index
    status_feedback = pyqtSignal(str, str)  # (message, tone)

    def __init__(self, ui_scale: float = 1.0, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ui_scale = max(0.75, min(1.5, float(ui_scale)))
        self._doc = None
        self._raw_bytes: bytes | None = None
        self._page_count = 0
        self._current_page = 0
        self._zoom = 1.0
        self._fit_width = True
        self._text_mode = False
        self._current_pixmap: QPixmap | None = None
        self._cache: OrderedDict[tuple[int, int], QPixmap] = OrderedDict()
        self._extracted_text = ""
        self._summary_text = ""
        self._updating_spin = False

        self._btns: list[VelvetFluidButton] = []
        self._build_ui()

    def _fbtn(self, text: str, variant: str = "soft", icon: str = "", px: int = 10) -> VelvetFluidButton:
        b = VelvetFluidButton(text, variant=variant, icon=icon, px=px, scale=self.ui_scale)
        self._btns.append(b)
        return b

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        # Toolbar
        bar = QFrame()
        bar.setObjectName("velvetCard")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(8, 4, 8, 4)
        bl.setSpacing(5)

        self.btn_prev = self._fbtn("◀", variant="soft", px=10)
        self.btn_prev.setToolTip("Previous Page")
        self.btn_prev.clicked.connect(lambda: self.go_to_page(self._current_page - 1))

        self.spin_page = VelvetSpinBox()
        self.spin_page.setMinimum(1)
        self.spin_page.setMaximum(1)
        self.spin_page.setFixedWidth(sp(58, self.ui_scale, 46))
        self.spin_page.valueChanged.connect(self._on_spin_changed)

        self.lbl_total = QLabel("/ 0")
        self.lbl_total.setObjectName("muted")

        self.btn_next = self._fbtn("▶", variant="soft", px=10)
        self.btn_next.setToolTip("Next Page")
        self.btn_next.clicked.connect(lambda: self.go_to_page(self._current_page + 1))

        self.btn_zout = self._fbtn("", variant="soft", icon="zoom_out", px=10)
        self.btn_zout.setToolTip("Zoom Out")
        self.btn_zout.clicked.connect(lambda: self._step_zoom(-0.20))

        self.btn_fit = self._fbtn("Fit", variant="soft", px=10)
        self.btn_fit.setToolTip("Fit Page Width")
        self.btn_fit.clicked.connect(self._enable_fit_width)

        self.btn_zin = self._fbtn("", variant="soft", icon="zoom_in", px=10)
        self.btn_zin.setToolTip("Zoom In")
        self.btn_zin.clicked.connect(lambda: self._step_zoom(0.20))

        self.lbl_zoom = QLabel("FIT")
        self.lbl_zoom.setObjectName("badgeCobalt")

        self.btn_text = self._fbtn("Text", variant="soft", px=10)
        self.btn_text.setToolTip("Switch between Visual PDF Page and Extracted Searchable Text")
        self.btn_text.clicked.connect(self._toggle_text_mode)

        self.btn_copy_pg = self._fbtn("Copy Page", variant="soft", icon="copy", px=10)
        self.btn_copy_pg.setToolTip("Copy current PDF page as crisp image to clipboard")
        self.btn_copy_pg.clicked.connect(self._copy_page_image)

        for w in (
            self.btn_prev, self.spin_page, self.lbl_total, self.btn_next,
            self.btn_zout, self.btn_fit, self.btn_zin, self.lbl_zoom,
        ):
            bl.addWidget(w)
        bl.addStretch(1)
        bl.addWidget(self.btn_text)
        bl.addWidget(self.btn_copy_pg)
        lay.addWidget(bar)

        # Dual view: Visual Canvas (index 0) / Extracted Text Fallback (index 1)
        self.stack = QStackedWidget()

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.viewport().setObjectName("scrollViewport")

        self._canvas_host = QWidget()
        self._canvas_host.setObjectName("scrollBody")
        ch_lay = QVBoxLayout(self._canvas_host)
        ch_lay.setContentsMargins(10, 10, 10, 10)
        ch_lay.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)

        self.page_lbl = QLabel("Select a PDF to preview.")
        self.page_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_lbl.setStyleSheet("background: transparent;")
        ch_lay.addWidget(self.page_lbl)
        self.scroll.setWidget(self._canvas_host)
        self.stack.addWidget(self.scroll)  # 0

        self.text_view = QTextBrowser()
        self.text_view.setOpenExternalLinks(True)
        self.stack.addWidget(self.text_view)  # 1

        lay.addWidget(self.stack, 1)

    def set_scale(self, scale: float) -> None:
        self.ui_scale = max(0.75, min(1.5, float(scale)))
        self.spin_page.setFixedWidth(sp(58, self.ui_scale, 46))
        for b in self._btns:
            b.set_scale(self.ui_scale)
        if self._text_mode:
            self._render_text_fallback()

    def clear(self) -> None:
        self._cache.clear()
        self._current_pixmap = None
        if self._doc is not None:
            try:
                self._doc.close()
            except Exception:
                pass
            self._doc = None
        self._raw_bytes = None
        self._page_count = 0
        self._current_page = 0

    def closeEvent(self, event) -> None:  # noqa: N802
        self.clear()
        super().closeEvent(event)

    def load_pdf(
        self,
        abs_path: Path | None,
        *,
        start_page: int = 0,
        extracted_text: str = "",
        summary_text: str = "",
    ) -> bool:
        """Load a PDF into RAM (no Windows file lock) and render `start_page`."""
        self.clear()
        self._extracted_text = extracted_text or ""
        self._summary_text = summary_text or ""
        self._text_mode = False
        self.btn_text.set_active(False)
        self._fit_width = True
        self._zoom = 1.0

        if abs_path is None or not abs_path.is_file():
            self._show_fallback("*PDF file not found on disk.*")
            return False

        try:
            sz = abs_path.stat().st_size
        except OSError:
            sz = 0
        if sz == 0:
            self._show_fallback("*This PDF file is 0 bytes (empty file).*")
            return False

        if _pdfium is None:
            self._show_fallback(
                "*Visual PDF preview requires `pypdfium2` (`pip install pypdfium2`). "
                "Showing indexed text content below.*"
            )
            return False

        try:
            if sz <= MAX_PDF_RAM_BYTES:
                self._raw_bytes = abs_path.read_bytes()
                self._doc = _pdfium.PdfDocument(self._raw_bytes)
            else:
                self._doc = _pdfium.PdfDocument(str(abs_path))
            self._page_count = len(self._doc)
        except Exception as exc:
            log.debug("PDFium open failed for %s: %s", abs_path.name, exc)
            self._show_fallback(f"*Could not visually render this PDF ({exc}). Showing extracted text below.*")
            return False

        if self._page_count <= 0:
            self._show_fallback("*This PDF has 0 readable pages.*")
            return False

        self._updating_spin = True
        self.spin_page.setEnabled(True)
        self.spin_page.setRange(1, self._page_count)
        self._current_page = max(0, min(self._page_count - 1, int(start_page)))
        self.spin_page.setValue(self._current_page + 1)
        self._updating_spin = False
        self.lbl_total.setText(f"/ {self._page_count}")
        self.btn_copy_pg.setEnabled(True)
        self.stack.setCurrentIndex(0)
        self._render_current_page()
        return True

    def _show_fallback(self, notice: str) -> None:
        self._page_count = 0
        self._updating_spin = True
        self.spin_page.setRange(1, 1)
        self.spin_page.setValue(1)
        self.spin_page.setEnabled(False)
        self._updating_spin = False
        self.lbl_total.setText("/ 0")
        self.btn_prev.setEnabled(False)
        self.btn_next.setEnabled(False)
        self.btn_copy_pg.setEnabled(False)
        self._render_text_fallback(notice)
        self.stack.setCurrentIndex(1)

    def _render_text_fallback(self, header_note: str = "") -> None:
        parts: list[str] = []
        if header_note:
            parts.append(header_note)
        if self._summary_text.strip():
            parts.append(f"## Velvet AI Summary\n\n{self._summary_text.strip()}\n\n---")
        if self._extracted_text.strip():
            parts.append(f"## Extracted PDF Text\n\n{self._extracted_text.strip()[:14000]}")
        elif not header_note:
            parts.append("*No extractable text found in this PDF (it may be a scanned image PDF — switch back to Visual mode!).*")
        doc = QTextDocument()
        doc.setMarkdown("\n\n".join(parts))
        self.text_view.setHtml(markdown_preview_html(doc.toHtml(), self.ui_scale))

    def _render_current_page(self) -> None:
        if self._doc is None or self._page_count <= 0:
            return
        idx = max(0, min(self._page_count - 1, self._current_page))
        self._current_page = idx
        self.btn_prev.setEnabled(idx > 0)
        self.btn_next.setEnabled(idx < self._page_count - 1)
        self.btn_fit.set_active(self._fit_width, active_variant="gold")

        try:
            page = self._doc[idx]
            pw_pt = max(100.0, float(page.get_width()))
            avail_w = max(300.0, float(self.scroll.viewport().width() - 30))
            if self._fit_width:
                render_scale = max(0.65, min(2.6, avail_w / pw_pt))
                self.lbl_zoom.setText("FIT")
            else:
                render_scale = max(0.50, min(3.0, 1.35 * self._zoom))
                self.lbl_zoom.setText(f"{int(round(self._zoom * 100))}%")

            cache_key = (idx, int(round(render_scale * 20)))
            pix = self._cache.get(cache_key)
            if pix is None:
                bm = page.render(scale=render_scale)
                qimg = _pdfium_bitmap_to_qimage(bm)
                bm.close()
                pix = QPixmap.fromImage(qimg)
                self._cache[cache_key] = pix
                while len(self._cache) > 10:
                    self._cache.popitem(last=False)
            else:
                self._cache.move_to_end(cache_key)

            self._current_pixmap = pix
            self.page_lbl.setPixmap(pix)
            self.page_lbl.setStyleSheet("background: #FFFFFF; border: 2px solid #16CFFB; border-radius: 2px;")
            self.page_lbl.adjustSize()
        except Exception as exc:
            log.debug("PDF page render failed: %s", exc)
            self._show_fallback(f"*Failed to render page {idx + 1}: {exc}*")

    def go_to_page(self, page_idx: int) -> None:
        if self._page_count <= 0:
            return
        clamped = max(0, min(self._page_count - 1, int(page_idx)))
        if clamped == self._current_page:
            return
        self._current_page = clamped
        self._updating_spin = True
        self.spin_page.setValue(clamped + 1)
        self._updating_spin = False
        self._render_current_page()
        self.scroll.verticalScrollBar().setValue(0)
        self.page_changed.emit(clamped)

    def _on_spin_changed(self, val: int) -> None:
        if self._updating_spin:
            return
        self.go_to_page(val - 1)

    def _step_zoom(self, delta: float) -> None:
        self._fit_width = False
        self._zoom = max(0.45, min(2.40, self._zoom + delta))
        self._render_current_page()

    def _enable_fit_width(self) -> None:
        self._fit_width = True
        self._zoom = 1.0
        self._render_current_page()

    def _toggle_text_mode(self) -> None:
        if self._doc is None:
            return
        self._text_mode = not self._text_mode
        self.btn_text.set_active(self._text_mode, active_variant="gold")
        if self._text_mode:
            self._render_text_fallback()
            self.stack.setCurrentIndex(1)
        else:
            self.stack.setCurrentIndex(0)

    def _copy_page_image(self) -> None:
        if self._current_pixmap is None or self._current_pixmap.isNull():
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setPixmap(self._current_pixmap)
            self.status_feedback.emit(f"Copied PDF page {self._current_page + 1} as image!", "ok")

    def wheelEvent(self, event) -> None:  # noqa: N802
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and not self._text_mode:
            dy = event.angleDelta().y()
            if dy != 0:
                self._step_zoom(0.15 if dy > 0 else -0.15)
                event.accept()
                return
        super().wheelEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._fit_width and self._doc is not None and not self._text_mode:
            self._render_current_page()


# ===========================================================================
# 2. Interactive High-DPI Image Viewer (Zoom + Rotate + Copy Image)
# ===========================================================================
class VelvetImagePreviewWidget(QWidget):
    """Interactive image previewer with EXIF auto-orient, zoom/fit, 90° rotate & 1-click Copy Image."""

    status_feedback = pyqtSignal(str, str)

    def __init__(self, ui_scale: float = 1.0, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ui_scale = max(0.75, min(1.5, float(ui_scale)))
        self._base_pix: QPixmap | None = None
        self._rotation = 0
        self._zoom = 1.0
        self._fit_mode = True
        self._btns: list[VelvetFluidButton] = []
        self._build_ui()

    def _fbtn(self, text: str, variant: str = "soft", icon: str = "", px: int = 10) -> VelvetFluidButton:
        b = VelvetFluidButton(text, variant=variant, icon=icon, px=px, scale=self.ui_scale)
        self._btns.append(b)
        return b

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        bar = QFrame()
        bar.setObjectName("velvetCard")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(8, 4, 8, 4)
        bl.setSpacing(5)

        self.btn_zout = self._fbtn("", variant="soft", icon="zoom_out", px=10)
        self.btn_zout.setToolTip("Zoom Out")
        self.btn_zout.clicked.connect(lambda: self._step_zoom(-0.20))

        self.btn_fit = self._fbtn("Fit", variant="soft", px=10)
        self.btn_fit.clicked.connect(self._set_fit)

        self.btn_100 = self._fbtn("100%", variant="soft", px=10)
        self.btn_100.clicked.connect(self._set_100)

        self.btn_zin = self._fbtn("", variant="soft", icon="zoom_in", px=10)
        self.btn_zin.setToolTip("Zoom In")
        self.btn_zin.clicked.connect(lambda: self._step_zoom(0.20))

        self.btn_rot = self._fbtn("Rotate", variant="soft", icon="rotate", px=10)
        self.btn_rot.clicked.connect(self._rotate_cw)

        self.lbl_info = QLabel("")
        self.lbl_info.setObjectName("badgeCobalt")

        self.btn_copy = self._fbtn("Copy Image", variant="primary", icon="copy", px=10)
        self.btn_copy.setToolTip("Copy image bitmap to clipboard (paste straight into WhatsApp/Word/Slides!)")
        self.btn_copy.clicked.connect(self._copy_image)

        for w in (self.btn_zout, self.btn_fit, self.btn_100, self.btn_zin, self.btn_rot):
            bl.addWidget(w)
        bl.addStretch(1)
        bl.addWidget(self.lbl_info)
        bl.addWidget(self.btn_copy)
        lay.addWidget(bar)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.viewport().setObjectName("scrollViewport")

        self._host = QWidget()
        self._host.setObjectName("scrollBody")
        hl = QVBoxLayout(self._host)
        hl.setContentsMargins(10, 10, 10, 10)
        hl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.img_lbl = QLabel("No image loaded.")
        self.img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hl.addWidget(self.img_lbl)
        self.scroll.setWidget(self._host)
        lay.addWidget(self.scroll, 1)

    def set_scale(self, scale: float) -> None:
        self.ui_scale = max(0.75, min(1.5, float(scale)))
        for b in self._btns:
            b.set_scale(self.ui_scale)

    def load_image(self, abs_path: Path | None) -> bool:
        self._base_pix = None
        self._rotation = 0
        self._zoom = 1.0
        self._fit_mode = True

        if abs_path is None or not abs_path.is_file():
            self.img_lbl.setText("Image file not found on disk.")
            self.lbl_info.setText("MISSING")
            self.btn_copy.setEnabled(False)
            return False

        reader = QImageReader(str(abs_path))
        reader.setAutoTransform(True)
        qimg = reader.read()
        if qimg.isNull():
            self.img_lbl.setText(f"Cannot decode image: {abs_path.name}")
            self.lbl_info.setText("UNREADABLE")
            self.btn_copy.setEnabled(False)
            return False

        self._base_pix = QPixmap.fromImage(qimg)
        sz_str = _fmt_kb(abs_path.stat().st_size)
        self.lbl_info.setText(f"{self._base_pix.width()} × {self._base_pix.height()} · {sz_str}")
        self.btn_copy.setEnabled(True)
        self._render()
        return True

    def _transformed_pixmap(self) -> QPixmap | None:
        if self._base_pix is None or self._base_pix.isNull():
            return None
        if self._rotation % 360 == 0:
            return self._base_pix
        return self._base_pix.transformed(QTransform().rotate(self._rotation), Qt.TransformationMode.SmoothTransformation)

    def _render(self) -> None:
        pix = self._transformed_pixmap()
        if pix is None:
            return
        self.btn_fit.set_active(self._fit_mode, active_variant="gold")
        self.btn_100.set_active((not self._fit_mode) and abs(self._zoom - 1.0) < 0.03, active_variant="gold")

        if self._fit_mode:
            avail = self.scroll.viewport().size()
            max_w = max(240, avail.width() - 28)
            max_h = max(200, avail.height() - 28)
            shown = pix.scaled(
                QSize(max_w, max_h),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        else:
            tw = max(48, int(round(pix.width() * self._zoom)))
            th = max(48, int(round(pix.height() * self._zoom)))
            shown = pix.scaled(
                QSize(tw, th),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        self.img_lbl.setPixmap(shown)
        self.img_lbl.setStyleSheet("background: #041232; border: 1.5px solid #16CFFB; border-radius: 3px; padding: 3px;")
        self.img_lbl.adjustSize()

    def _step_zoom(self, delta: float) -> None:
        self._fit_mode = False
        self._zoom = max(0.20, min(4.0, self._zoom + delta))
        self._render()

    def _set_fit(self) -> None:
        self._fit_mode = True
        self._zoom = 1.0
        self._render()

    def _set_100(self) -> None:
        self._fit_mode = False
        self._zoom = 1.0
        self._render()

    def _rotate_cw(self) -> None:
        self._rotation = (self._rotation + 90) % 360
        self._render()

    def _copy_image(self) -> None:
        pix = self._transformed_pixmap()
        if pix is None:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setPixmap(pix)
            self.status_feedback.emit("Image copied to clipboard — press Ctrl+V anywhere!", "ok")

    def wheelEvent(self, event) -> None:  # noqa: N802
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            dy = event.angleDelta().y()
            if dy != 0:
                self._step_zoom(0.15 if dy > 0 else -0.15)
                event.accept()
                return
        super().wheelEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._fit_mode and self._base_pix is not None:
            self._render()


# ===========================================================================
# 3. Guided Home Hub ("Mulai Dari Sini" — Clear, Calm First-Run Experience)
# ===========================================================================
class VelvetCommandHubWidget(QWidget):
    """Calm 3-step guided home hub answering 'what do I do here?' immediately for CS students."""

    open_file_requested = pyqtSignal(str)
    copy_file_requested = pyqtSignal(str)
    open_course_requested = pyqtSignal(str, str)  # (semester, course)
    quick_jump_requested = pyqtSignal()
    auto_sort_requested = pyqtSignal()
    choose_vault_requested = pyqtSignal()

    def __init__(self, ui_scale: float = 1.0, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ui_scale = max(0.75, min(1.5, float(ui_scale)))
        self._static_btns: list[VelvetFluidButton] = []
        self._build_ui()

    def _fbtn(
        self,
        text: str,
        variant: str = "soft",
        icon: str = "",
        display: bool = False,
        px: int = 11,
    ) -> VelvetFluidButton:
        b = VelvetFluidButton(text, variant=variant, icon=icon, display=display, px=px, scale=self.ui_scale)
        self._static_btns.append(b)
        return b

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        # Clean Calm Header
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.lbl_title = QLabel("MULAI DARI SINI")
        self.lbl_title.setObjectName("heading")
        self.lbl_sub = QLabel("Fokus pada PDF, Word, PPT, dan gambar kuliah — file coding diabaikan otomatis.")
        self.lbl_sub.setObjectName("muted")
        self.lbl_sub.setWordWrap(True)
        title_col.addWidget(self.lbl_title)
        title_col.addWidget(self.lbl_sub)
        outer.addLayout(title_col)

        # Scrollable Guided Sections
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.viewport().setObjectName("scrollViewport")
        body = QWidget()
        body.setObjectName("scrollBody")
        self._body_lay = QVBoxLayout(body)
        self._body_lay.setContentsMargins(0, 2, 4, 8)
        self._body_lay.setSpacing(10)

        # Card 1: 3-Step Visual Action Guide
        self.sec_guide = QFrame()
        self.sec_guide.setObjectName("velvetGoldCard")
        gl = QVBoxLayout(self.sec_guide)
        gl.setContentsMargins(14, 12, 14, 12)
        gl.setSpacing(10)

        gh = QLabel("PANDUAN CEPAT  //  3 LANGKAH MUDAH")
        gh.setObjectName("sectionLabel")
        gl.addWidget(gh)

        # Step 1: Folder Kuliah & Smart Filter
        s1 = QHBoxLayout()
        s1.setSpacing(8)
        self.lbl_step1 = QLabel("1. Folder Kuliah terhubung.")
        self.lbl_step1.setWordWrap(True)
        self.btn_step1 = self._fbtn("Ganti Folder", variant="soft", icon="folder", px=10)
        self.btn_step1.clicked.connect(self.choose_vault_requested.emit)
        s1.addWidget(self.lbl_step1, 1)
        s1.addWidget(self.btn_step1)
        gl.addLayout(s1)

        gl.addWidget(VelvetDivider())

        # Step 2: Rapikan Dokumen Lepas
        s2 = QHBoxLayout()
        s2.setSpacing(8)
        self.lbl_step2 = QLabel("2. Rapikan dokumen yang masih berantakan.")
        self.lbl_step2.setWordWrap(True)
        self.btn_step2 = self._fbtn("Rapikan", variant="primary", icon="sort", display=True, px=11)
        self.btn_step2.clicked.connect(self.auto_sort_requested.emit)
        s2.addWidget(self.lbl_step2, 1)
        s2.addWidget(self.btn_step2)
        gl.addLayout(s2)

        gl.addWidget(VelvetDivider())

        # Step 3: Preview PDF/Gambar & Copy File
        s3 = QHBoxLayout()
        s3.setSpacing(8)
        self.lbl_step3 = QLabel(
            "3. Klik PDF atau gambar di daftar tengah untuk langsung membaca di sini, "
            "atau klik Copy File lalu Ctrl+V di WhatsApp / Chrome."
        )
        self.lbl_step3.setWordWrap(True)
        self.lbl_step3.setObjectName("muted")
        self.btn_step3 = self._fbtn("Cari Cepat (Ctrl+P)", variant="soft", icon="jump", px=10)
        self.btn_step3.clicked.connect(self.quick_jump_requested.emit)
        s3.addWidget(self.lbl_step3, 1)
        s3.addWidget(self.btn_step3)
        gl.addLayout(s3)

        self._body_lay.addWidget(self.sec_guide)

        # Card 2: Dokumen Penting (KTP, CV, KRS, Jadwal, Pinned) — hidden if empty
        self.sec_ess = QFrame()
        self.sec_ess.setObjectName("velvetCard")
        el = QVBoxLayout(self.sec_ess)
        el.setContentsMargins(14, 10, 14, 10)
        el.setSpacing(6)
        eh = QLabel("DOKUMEN PENTING  //  1-KLIK PREVIEW ATAU COPY FILE")
        eh.setObjectName("sectionLabel")
        el.addWidget(eh)
        self._ess_list_lay = QVBoxLayout()
        self._ess_list_lay.setSpacing(5)
        el.addLayout(self._ess_list_lay)
        self._body_lay.addWidget(self.sec_ess)

        # Card 3: Lanjutkan Membaca (hidden if no recent opens — zero first-run clutter!)
        self.sec_recent = QFrame()
        self.sec_recent.setObjectName("velvetCard")
        rl = QVBoxLayout(self.sec_recent)
        rl.setContentsMargins(14, 10, 14, 10)
        rl.setSpacing(6)
        rh = QLabel("LANJUTKAN MEMBACA  //  INGAT HALAMAN PDF TERAKHIR")
        rh.setObjectName("sectionLabel")
        rl.addWidget(rh)
        self._recent_list_lay = QVBoxLayout()
        self._recent_list_lay.setSpacing(5)
        rl.addLayout(self._recent_list_lay)
        self._body_lay.addWidget(self.sec_recent)

        # Card 4: Progress Belajar Matkul (hidden until student marks any file Reading/Mastered!)
        self.sec_courses = QFrame()
        self.sec_courses.setObjectName("velvetCard")
        cl = QVBoxLayout(self.sec_courses)
        cl.setContentsMargins(14, 10, 14, 10)
        cl.setSpacing(6)
        ch = QLabel("PROGRESS BELAJAR MATKUL")
        ch.setObjectName("sectionLabel")
        cl.addWidget(ch)
        self._courses_list_lay = QVBoxLayout()
        self._courses_list_lay.setSpacing(6)
        cl.addLayout(self._courses_list_lay)
        self._body_lay.addWidget(self.sec_courses)

        self._body_lay.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

    def set_scale(self, scale: float) -> None:
        self.ui_scale = max(0.75, min(1.5, float(scale)))
        for b in self._static_btns:
            b.set_scale(self.ui_scale)

    @staticmethod
    def _clear_layout(lay: QVBoxLayout) -> None:
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def refresh(
        self,
        *,
        stats: dict,
        essentials: list[dict],
        recent: list[dict],
        readiness: list[dict],
        vault_name: str = "KULIAH",
        filter_label: str = "Dokumen Kuliah",
        skipped_code_count: int = 0,
    ) -> None:
        loose = int(stats.get("loose", 0))
        total = int(stats.get("total_files", 0))
        courses = int(stats.get("courses", 0))

        if skipped_code_count > 0:
            self.lbl_sub.setText(
                f"{total} dokumen kuliah siap dicari  ·  {courses} matkul terdeteksi  ·  "
                f"{skipped_code_count} file coding & .md diabaikan otomatis"
            )
        else:
            self.lbl_sub.setText(
                f"{total} dokumen kuliah siap dicari  ·  {courses} matkul terdeteksi  ·  Mode: {filter_label}"
            )

        # Step 1
        code_note = (
            f" ({skipped_code_count} file coding/OpenGL/Python/.md diabaikan)"
            if skipped_code_count > 0
            else ""
        )
        self.lbl_step1.setText(
            f"1. Folder '{vault_name}' terhubung  ·  Filter: {filter_label}{code_note}"
        )

        # Step 2
        if loose > 0:
            self.lbl_step2.setText(
                f"2. Ada {loose} dokumen lepas di luar folder matkul/admin — rapikan otomatis dengan 1 klik (bisa Undo)."
            )
            self.btn_step2.setText(f"Rapikan ({loose})")
            self.btn_step2.set_variant("primary")
        else:
            self.lbl_step2.setText("2. Semua dokumen kuliah sudah tersusun rapi di foldernya!")
            self.btn_step2.setText("Cek Rapikan")
            self.btn_step2.set_variant("soft")

        # Card 2: Dokumen Penting (KTP, CV, KRS, Jadwal, Pinned)
        self._clear_layout(self._ess_list_lay)
        if not essentials:
            self.sec_ess.setVisible(False)
        else:
            self.sec_ess.setVisible(True)
            for it in essentials[:5]:
                row = QWidget()
                rl = QHBoxLayout(row)
                rl.setContentsMargins(0, 0, 0, 0)
                rl.setSpacing(6)
                badge = "PIN" if it.get("pinned") else "ADMIN"
                safe_name = it["name"].replace("&", "&&")
                b_open = QPushButton(f"[{badge}]  {safe_name}")
                b_open.setObjectName("pillBtn")
                b_open.setCursor(Qt.CursorShape.PointingHandCursor)
                b_open.setStyleSheet("text-align: left; padding-left: 8px;")
                b_open.setToolTip(f"Preview {it['rel_path']}")
                b_open.clicked.connect(
                    lambda _=False, rp=it["rel_path"]: (audio_manager.play_sfx("select"), self.open_file_requested.emit(rp))
                )
                b_copy = VelvetFluidButton("Copy File", variant="soft", icon="copy", px=10, scale=self.ui_scale, sfx="none")
                b_copy.setToolTip("Salin file ke clipboard (Ctrl+V di WhatsApp, Chrome, Explorer)")
                b_copy.clicked.connect(lambda _=False, rp=it["rel_path"]: self.copy_file_requested.emit(rp))
                rl.addWidget(b_open, 1)
                rl.addWidget(b_copy)
                self._ess_list_lay.addWidget(row)

        # Card 3: Lanjutkan Membaca (only shown when user has opened files!)
        self._clear_layout(self._recent_list_lay)
        if not recent:
            self.sec_recent.setVisible(False)
        else:
            self.sec_recent.setVisible(True)
            for it in recent[:4]:
                row = QWidget()
                rl = QHBoxLayout(row)
                rl.setContentsMargins(0, 0, 0, 0)
                rl.setSpacing(6)
                page_hint = f" · Hal. {it['last_page'] + 1}" if (it["ext"] == ".pdf" and it.get("last_page", 0) > 0) else ""
                st = (it.get("study_status") or "unread").upper()
                safe_name = it["name"].replace("&", "&&")
                b_res = QPushButton(f"{safe_name}{page_hint}")
                b_res.setObjectName("pillBtn")
                b_res.setCursor(Qt.CursorShape.PointingHandCursor)
                b_res.setStyleSheet("text-align: left; padding-left: 8px;")
                b_res.clicked.connect(
                    lambda _=False, rp=it["rel_path"]: (audio_manager.play_sfx("select"), self.open_file_requested.emit(rp))
                )
                rl.addWidget(b_res, 1)
                if st != "UNREAD":
                    lbl_st = QLabel("PAHAM" if st == "MASTERED" else "DIBACA")
                    lbl_st.setObjectName("badgeMint" if st == "MASTERED" else "badgeGold")
                    rl.addWidget(lbl_st)
                self._recent_list_lay.addWidget(row)

        # Card 4: Progress Belajar Matkul (only shown once student has started tracking any file!)
        self._clear_layout(self._courses_list_lay)
        active_courses = [cr for cr in readiness if cr.get("mastered", 0) > 0 or cr.get("reading", 0) > 0]
        if not active_courses:
            self.sec_courses.setVisible(False)
        else:
            self.sec_courses.setVisible(True)
            for cr in active_courses[:6]:
                row = QWidget()
                rl = QHBoxLayout(row)
                rl.setContentsMargins(0, 0, 0, 0)
                rl.setSpacing(8)
                safe_course = f"{cr['semester']} · {cr['course']}".replace("&", "&&")
                b_course = QPushButton(safe_course)
                b_course.setObjectName("pillBtn")
                b_course.setCursor(Qt.CursorShape.PointingHandCursor)
                b_course.setFixedWidth(sp(175, self.ui_scale, 130))
                b_course.clicked.connect(
                    lambda _=False, s=cr["semester"], c=cr["course"]: (
                        audio_manager.play_sfx("select"),
                        self.open_course_requested.emit(s, c),
                    )
                )
                bar = QProgressBar()
                bar.setRange(0, 100)
                bar.setValue(cr["percent"])
                bar.setFormat(f"{cr['mastered']}/{cr['total']} paham ({cr['percent']}%)")
                rl.addWidget(b_course)
                rl.addWidget(bar, 1)
                self._courses_list_lay.addWidget(row)
