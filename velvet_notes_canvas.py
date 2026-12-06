"""High-FPS pure-vector PyQt6 handwriting & PDF annotation canvas for Velvet Notes Windows.

Mirrors Android's `HandwritingCanvasView.kt` with full Windows input ergonomics:
- Native `QTabletEvent` stylus pressure, tilt, and pen-tail eraser support (Wacom/Huion/Surface/XP-Pen)
- Smooth Mouse & Trackpad fallback with wheel zoom-to-cursor and Space / Middle-click / Right-click pan
- Real-time `StrokeStabilizer` (0-100%) + 400ms Hold-to-Snap `ShapeRecognizer` + Highlighter Auto-Straight
- Stroke Eraser & Vector Area Eraser with live world-space red ring cursor
- Freehand Lasso polygon selection & direct drag-to-move on canvas
- Tap-to-place Text Boxes & embedded images underneath ink
- Viewport culling + cached Bezier QPainterPath rendering + dynamic hi-res PDF zoom refresh
"""

from __future__ import annotations

import math
import time
import uuid
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QImage,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QTabletEvent,
    QWheelEvent,
)
from PyQt6.QtWidgets import QWidget

from velvet_notes_engine import (
    LassoController,
    LassoSelection,
    RecognizedShapeType,
    ShapeRecognizer,
    StrokeGeometry,
    StrokeStabilizer,
)
from velvet_notes_model import (
    CanvasImageItem,
    CanvasInteractionMode,
    CanvasToolState,
    NotePage,
    PageMode,
    PageTemplateConfig,
    PenTool,
    StrokePoint,
    VectorStroke,
)
from velvet_notes_render import (
    StrokeRenderCache,
    draw_infinite_background,
    draw_page_background,
    draw_page_contents,
    draw_stroke,
)


class HandwritingCanvasWidget(QWidget):
    stroke_committed = pyqtSignal(object)              # VectorStroke
    page_mutated = pyqtSignal(object, bool)            # (updated_page: NotePage, record_undo: bool)
    lasso_selection_changed = pyqtSignal(object)       # LassoSelection
    request_insert_text_at = pyqtSignal(float, float)  # (world_x, world_y)
    zoom_changed = pyqtSignal(float)                   # zoom_scale
    zoom_settled_for_pdf = pyqtSignal(float)           # zoom_scale
    auto_shape_snapped = pyqtSignal(object)            # RecognizedShapeType

    HOLD_TO_SNAP_MS = 400

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._page: NotePage = NotePage(index=0)
        self._page_mode: PageMode = PageMode.PAGED
        self._template: PageTemplateConfig = PageTemplateConfig()
        self._tool_state: CanvasToolState = CanvasToolState()
        self._lasso: LassoSelection = LassoSelection()
        self._assets_dir: Path | None = None
        self._pdf_bg: QImage | None = None

        # World <-> Screen camera transform
        self._zoom: float = 1.0
        self._pan_x: float = 0.0
        self._pan_y: float = 0.0
        self._viewport_initialized: bool = False

        # Active stroke state
        self._active_stroke: VectorStroke | None = None
        self._active_points: list[StrokePoint] = []
        self._last_event_ms: float = 0.0
        self._snapped_in_gesture: bool = False
        self._stabilizer = StrokeStabilizer()
        self._dwell_anchor_x: float = 0.0
        self._dwell_anchor_y: float = 0.0

        # Tablet event deduplication flag (Windows sends synthesized mouse events alongside tablet events)
        self._tablet_down: bool = False

        # Eraser gesture & hover cursor
        self._is_erasing: bool = False
        self._eraser_undo_pushed: bool = False
        self._eraser_world_pos: tuple[float, float] | None = None

        # Lasso state
        self._is_drawing_lasso: bool = False
        self._lasso_polygon: list[StrokePoint] = []
        self._is_dragging_selection: bool = False
        self._drag_undo_pushed: bool = False
        self._last_drag_world: tuple[float, float] = (0.0, 0.0)

        # Pan state (Hand tool, Spacebar hold, or Middle/Right mouse button)
        self._space_held: bool = False
        self._is_panning: bool = False
        self._last_pan_screen: QPointF = QPointF()

        # Caches
        self._render_cache = StrokeRenderCache()
        self._asset_cache: dict[str, QImage] = {}

        # Timers
        self._hold_snap_timer = QTimer(self)
        self._hold_snap_timer.setSingleShot(True)
        self._hold_snap_timer.timeout.connect(self._perform_hold_to_snap)

        self._pdf_zoom_timer = QTimer(self)
        self._pdf_zoom_timer.setSingleShot(True)
        self._pdf_zoom_timer.timeout.connect(self._emit_pdf_zoom_settled)

    # ------------------------------------------------------------- public API
    def bind_state(
        self,
        *,
        page: NotePage,
        mode: PageMode,
        template: PageTemplateConfig,
        tool_state: CanvasToolState,
        lasso: LassoSelection,
        pdf_bg: QImage | None,
        assets_dir: Path | None,
    ) -> None:
        page_changed = (
            self._page.index != page.index
            or self._page.width_pt != page.width_pt
            or self._page.height_pt != page.height_pt
            or self._page_mode != mode
        )
        if page_changed:
            self._render_cache.clear()
        else:
            self._render_cache.prune_to({s.id for s in page.strokes})

        self._page = page
        self._page_mode = mode
        self._template = template
        self._tool_state = tool_state
        self._lasso = lasso
        self._pdf_bg = pdf_bg
        self._assets_dir = assets_dir
        self._update_cursor()

        if page_changed and self.width() > 20 and self.height() > 20:
            self.fit_page_to_view()
        self.update()

    def set_space_pan_held(self, held: bool) -> None:
        self._space_held = held
        self._update_cursor()

    def reset_viewport_fit(self) -> None:
        self._viewport_initialized = False

    def fit_page_to_view(self) -> None:
        vw, vh = float(self.width()), float(self.height())
        if vw <= 20 or vh <= 20:
            return
        if self._page_mode == PageMode.INFINITE:
            self.center_on_infinite_content()
            return
        pw = max(100.0, float(self._page.width_pt))
        ph = max(100.0, float(self._page.height_pt))
        top_pad = 78.0
        side_pad = 36.0
        bottom_pad = 54.0
        avail_w = max(120.0, vw - side_pad * 2.0)
        avail_h = max(120.0, vh - top_pad - bottom_pad)
        self._zoom = max(0.35, min(3.0, min(avail_w / pw, avail_h / ph)))
        self._pan_x = (vw - pw * self._zoom) * 0.5
        self._pan_y = top_pad + (avail_h - ph * self._zoom) * 0.5
        self._viewport_initialized = True
        self.zoom_changed.emit(self._zoom)
        self._schedule_pdf_zoom_refresh()
        self.update()

    def center_on_infinite_content(self) -> None:
        vw, vh = float(self.width()), float(self.height())
        if vw <= 20 or vh <= 20:
            return
        bounds = StrokeGeometry.compute_page_content_bounds(self._page, margin_pt=60.0)
        if bounds is None:
            self._zoom = 1.0
            self._pan_x = vw * 0.5 - 300.0
            self._pan_y = vh * 0.5 - 300.0
        else:
            avail_w = max(120.0, vw - 80.0)
            avail_h = max(120.0, vh - 140.0)
            self._zoom = max(0.35, min(1.8, min(avail_w / bounds.width, avail_h / bounds.height)))
            self._pan_x = vw * 0.5 - bounds.center_x * self._zoom
            self._pan_y = vh * 0.5 - bounds.center_y * self._zoom
        self._viewport_initialized = True
        self.zoom_changed.emit(self._zoom)
        self.update()

    def set_zoom_around_center(self, new_zoom: float) -> None:
        self._zoom_at(QPointF(self.width() * 0.5, self.height() * 0.5), new_zoom)

    def zoom_scale(self) -> float:
        return self._zoom

    def get_viewport_center_world(self) -> tuple[float, float]:
        return self._screen_to_world(self.width() * 0.5, self.height() * 0.5)

    def _update_cursor(self) -> None:
        if self._space_held or self._tool_state.interaction_mode == CanvasInteractionMode.HAND_PAN:
            self.setCursor(Qt.CursorShape.OpenHandCursor if not self._is_panning else Qt.CursorShape.ClosedHandCursor)
        elif self._tool_state.interaction_mode == CanvasInteractionMode.TEXT_PLACE:
            self.setCursor(Qt.CursorShape.IBeamCursor)
        elif self._tool_state.interaction_mode == CanvasInteractionMode.LASSO:
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif self._tool_state.pen_tool.is_eraser:
            self.setCursor(Qt.CursorShape.BlankCursor)
        else:
            self.setCursor(Qt.CursorShape.CrossCursor)

    # ------------------------------------------------------------ coordinates
    def _screen_to_world(self, sx: float, sy: float) -> tuple[float, float]:
        z = max(0.01, self._zoom)
        return (sx - self._pan_x) / z, (sy - self._pan_y) / z

    def _zoom_at(self, screen_pt: QPointF, target_zoom: float) -> None:
        prev = self._zoom
        nxt = max(0.30, min(6.0, float(target_zoom)))
        if abs(nxt - prev) < 1e-4:
            return
        wx = (screen_pt.x() - self._pan_x) / prev
        wy = (screen_pt.y() - self._pan_y) / prev
        self._zoom = nxt
        self._pan_x = screen_pt.x() - wx * nxt
        self._pan_y = screen_pt.y() - wy * nxt
        self.zoom_changed.emit(self._zoom)
        self._schedule_pdf_zoom_refresh()
        self.update()

    def _schedule_pdf_zoom_refresh(self) -> None:
        if self._page_mode == PageMode.PDF_ANNOTATION:
            self._pdf_zoom_timer.start(220)

    def _emit_pdf_zoom_settled(self) -> None:
        if self._page_mode == PageMode.PDF_ANNOTATION:
            self.zoom_settled_for_pdf.emit(self._zoom)

    def _resolve_asset_image(self, item: CanvasImageItem) -> QImage | None:
        if not item.asset_sha256:
            return None
        cached = self._asset_cache.get(item.asset_sha256)
        if cached is not None:
            return cached
        if self._assets_dir is None:
            return None
        for ext in ("webp", "png", "jpg", "jpeg"):
            cand = self._assets_dir / f"{item.asset_sha256}.{ext}"
            if cand.is_file():
                qimg = QImage(str(cand))
                if not qimg.isNull():
                    if len(self._asset_cache) > 24:
                        self._asset_cache.clear()
                    self._asset_cache[item.asset_sha256] = qimg
                    return qimg
        return None

    # ------------------------------------------------------------------ paint
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self._viewport_initialized and self.width() > 20 and self.height() > 20:
            self.fit_page_to_view()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Dark studio backdrop
        painter.fillRect(self.rect(), QColor(10, 18, 32))

        vw, vh = float(self.width()), float(self.height())
        w_left, w_top = self._screen_to_world(0.0, 0.0)
        w_right, w_bottom = self._screen_to_world(vw, vh)
        vis_rect = QRectF(w_left, w_top, max(1.0, w_right - w_left), max(1.0, w_bottom - w_top))

        painter.save()
        painter.translate(self._pan_x, self._pan_y)
        painter.scale(self._zoom, self._zoom)

        if self._page_mode == PageMode.INFINITE:
            draw_infinite_background(painter, vis_rect, self._template)
        else:
            pw, ph = float(self._page.width_pt), float(self._page.height_pt)
            # Crisp elevation shadow
            painter.fillRect(QRectF(6.0, 8.0, pw, ph), QColor(2, 11, 31, 105))
            if self._page_mode == PageMode.PDF_ANNOTATION and self._pdf_bg is not None and not self._pdf_bg.isNull():
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                painter.drawImage(QRectF(0.0, 0.0, pw, ph), self._pdf_bg)
            else:
                draw_page_background(painter, pw, ph, self._template)

            # Subtle electric-cyan page border
            pen_border = QPen(QColor(22, 207, 251, 120), 1.5 / max(0.4, self._zoom))
            painter.setPen(pen_border)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(0.0, 0.0, pw, ph))

            # Clip contents cleanly to page sheet
            painter.setClipRect(QRectF(0.0, 0.0, pw, ph))

        # Committed strokes, images, text boxes
        draw_page_contents(
            painter,
            self._page,
            self._assets_dir,
            image_resolver=self._resolve_asset_image,
            remap_dark_ink_for_light_pdf=False,
            visible_world_rect=vis_rect,
            render_cache=self._render_cache,
        )

        # Live active stroke
        if self._active_stroke is not None:
            draw_stroke(painter, self._active_stroke, remap_dark_ink_for_light_pdf=False, render_cache=None)

        # Active lasso freehand polygon
        if self._is_drawing_lasso and len(self._lasso_polygon) >= 2:
            lpath = QPainterPath()
            lpath.moveTo(self._lasso_polygon[0].x, self._lasso_polygon[0].y)
            for pt in self._lasso_polygon[1:]:
                lpath.lineTo(pt.x, pt.y)
            painter.setBrush(QColor(22, 207, 251, 28))
            lpen = QPen(QColor("#16CFFB"), 2.2 / max(0.4, self._zoom))
            lpen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(lpen)
            painter.drawPath(lpath)

        # Active lasso selection bounding box
        if not self._lasso.is_empty and self._lasso.bounds is not None:
            b = self._lasso.bounds
            pad = 8.0 / max(0.5, self._zoom)
            sel_rect = QRectF(b.left - pad, b.top - pad, b.width + pad * 2.0, b.height + pad * 2.0)
            spen = QPen(QColor("#16CFFB"), 2.0 / max(0.4, self._zoom))
            spen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(spen)
            painter.setBrush(QColor(22, 207, 251, 22))
            painter.drawRoundedRect(sel_rect, 6.0 / max(0.5, self._zoom), 6.0 / max(0.5, self._zoom))

        # Live red ring cursor when Eraser tool is active
        if self._eraser_world_pos is not None and (
            self._is_erasing
            or (self._tool_state.interaction_mode == CanvasInteractionMode.DRAW and self._tool_state.pen_tool.is_eraser)
        ):
            ex, ey = self._eraser_world_pos
            epen = QPen(QColor("#FF1E42"), 1.8 / max(0.4, self._zoom))
            painter.setPen(epen)
            painter.setBrush(QColor(255, 30, 66, 26))
            painter.drawEllipse(QPointF(ex, ey), self._tool_state.eraser_radius, self._tool_state.eraser_radius)

        painter.restore()
        painter.end()

    # ----------------------------------------------------------- input events
    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            return
        mods = event.modifiers()
        if mods & Qt.KeyboardModifier.ControlModifier or self._page_mode == PageMode.INFINITE:
            factor = 1.12 if delta > 0 else (1.0 / 1.12)
            self._zoom_at(event.position(), self._zoom * factor)
        elif mods & Qt.KeyboardModifier.ShiftModifier:
            self._pan_x += delta * 0.45
            self.update()
        else:
            self._pan_y += delta * 0.45
            self.update()
        event.accept()

    def tabletEvent(self, event: QTabletEvent) -> None:
        """Native Windows Ink / Wacom / Surface stylus input with true pressure, tilt & tail-eraser."""
        pos = event.position()
        wx, wy = self._screen_to_world(pos.x(), pos.y())
        pressure = max(0.05, min(1.5, float(event.pressure()) if event.pressure() > 0 else 0.5))
        xt = math.radians(float(event.xTilt()))
        yt = math.radians(float(event.yTilt()))
        tilt = max(0.0, min(1.5, math.hypot(xt, yt)))

        is_tail_eraser = event.pointerType() == event.pointerType().Eraser
        tool = PenTool.ERASER_STROKE if is_tail_eraser else self._tool_state.pen_tool

        etype = event.type()
        if etype == event.Type.TabletPress:
            self._tablet_down = True
            self._begin_pointer(pos, wx, wy, pressure, tilt, tool, is_pan_override=self._space_held)
            event.accept()
        elif etype == event.Type.TabletMove:
            if self._tablet_down:
                self._move_pointer(pos, wx, wy, pressure, tilt, tool)
                event.accept()
            else:
                self._eraser_world_pos = (wx, wy)
                if tool.is_eraser:
                    self.update()
        elif etype == event.Type.TabletRelease:
            self._end_pointer()
            self._tablet_down = False
            event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._tablet_down:
            return
        pos = event.position()
        wx, wy = self._screen_to_world(pos.x(), pos.y())
        is_pan_btn = (
            event.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton)
            or self._space_held
            or self._tool_state.interaction_mode == CanvasInteractionMode.HAND_PAN
        )
        if is_pan_btn:
            self._is_panning = True
            self._last_pan_screen = pos
            self._update_cursor()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._begin_pointer(pos, wx, wy, pressure=0.55, tilt=0.0, tool=self._tool_state.pen_tool, is_pan_override=False)
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._tablet_down:
            return
        pos = event.position()
        wx, wy = self._screen_to_world(pos.x(), pos.y())
        if self._is_panning:
            self._pan_x += pos.x() - self._last_pan_screen.x()
            self._pan_y += pos.y() - self._last_pan_screen.y()
            self._last_pan_screen = pos
            self.update()
            event.accept()
            return

        if event.buttons() & Qt.MouseButton.LeftButton:
            self._move_pointer(pos, wx, wy, pressure=0.55, tilt=0.0, tool=self._tool_state.pen_tool)
            event.accept()
        else:
            if self._tool_state.interaction_mode == CanvasInteractionMode.DRAW and self._tool_state.pen_tool.is_eraser:
                self._eraser_world_pos = (wx, wy)
                self.update()
            elif self._eraser_world_pos is not None:
                self._eraser_world_pos = None
                self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._tablet_down:
            return
        if self._is_panning:
            self._is_panning = False
            self._update_cursor()
            event.accept()
            return
        self._end_pointer()
        event.accept()

    def leaveEvent(self, event) -> None:
        if self._eraser_world_pos is not None and not self._is_erasing:
            self._eraser_world_pos = None
            self.update()
        super().leaveEvent(event)

    # ---------------------------------------------------- unified pointer ops
    def _begin_pointer(
        self,
        screen_pos: QPointF,
        wx: float,
        wy: float,
        pressure: float,
        tilt: float,
        tool: PenTool,
        *,
        is_pan_override: bool,
    ) -> None:
        if is_pan_override or self._tool_state.interaction_mode == CanvasInteractionMode.HAND_PAN:
            self._is_panning = True
            self._last_pan_screen = screen_pos
            self._update_cursor()
            return

        mode = self._tool_state.interaction_mode
        if mode == CanvasInteractionMode.TEXT_PLACE:
            self.request_insert_text_at.emit(wx, wy)
            return

        if mode == CanvasInteractionMode.LASSO:
            self._begin_lasso(wx, wy)
            return

        if tool.is_eraser:
            self._is_erasing = True
            self._eraser_undo_pushed = False
            self._eraser_world_pos = (wx, wy)
            self._apply_eraser_at(wx, wy, tool)
            self.update()
            return

        # Normal ink drawing
        if not self._lasso.is_empty:
            self._lasso = LassoSelection()
            self.lasso_selection_changed.emit(self._lasso)

        self._last_event_ms = time.monotonic() * 1000.0
        self._snapped_in_gesture = False
        start_pt = self._stabilizer.start(StrokePoint(wx, wy, pressure, tilt, 0))
        self._active_points = [start_pt]

        width = self._tool_state.highlighter_width if tool == PenTool.HIGHLIGHTER else self._tool_state.stroke_width
        opacity = self._tool_state.highlighter_opacity if tool == PenTool.HIGHLIGHTER else self._tool_state.ink_opacity
        self._active_stroke = VectorStroke(
            id=str(uuid.uuid4()),
            tool=tool,
            color_argb=self._tool_state.color_argb,
            base_width=width,
            opacity=opacity,
            points=list(self._active_points),
        )
        self._reset_hold_snap_timer(wx, wy)
        self.update()

    def _move_pointer(
        self,
        screen_pos: QPointF,
        wx: float,
        wy: float,
        pressure: float,
        tilt: float,
        tool: PenTool,
    ) -> None:
        if self._is_panning:
            self._pan_x += screen_pos.x() - self._last_pan_screen.x()
            self._pan_y += screen_pos.y() - self._last_pan_screen.y()
            self._last_pan_screen = screen_pos
            self.update()
            return

        if self._is_erasing:
            self._eraser_world_pos = (wx, wy)
            self._apply_eraser_at(wx, wy, tool)
            self.update()
            return

        if self._is_dragging_selection or self._is_drawing_lasso:
            self._move_lasso(wx, wy)
            return

        if self._active_stroke is None:
            return

        now = time.monotonic() * 1000.0
        dt = max(0, min(200, int(round(now - self._last_event_ms))))
        self._last_event_ms = now

        filtered = self._stabilizer.filter(
            StrokePoint(wx, wy, pressure, tilt, dt), self._tool_state.stabilizer_level
        )
        if not self._active_points or math.hypot(filtered.x - self._active_points[-1].x, filtered.y - self._active_points[-1].y) >= 0.85:
            self._active_points.append(filtered)

        if not self._snapped_in_gesture:
            self._active_stroke.points = list(self._active_points)
            if math.hypot(wx - self._dwell_anchor_x, wy - self._dwell_anchor_y) > 6.5:
                self._reset_hold_snap_timer(wx, wy)
        self.update()

    def _end_pointer(self) -> None:
        if self._is_panning:
            self._is_panning = False
            self._update_cursor()
            return

        if self._is_erasing:
            self._is_erasing = False
            self._eraser_undo_pushed = False
            self.update()
            return

        if self._is_drawing_lasso or self._is_dragging_selection:
            self._end_lasso()
            return

        self._hold_snap_timer.stop()
        committed = self._active_stroke
        self._active_stroke = None
        if committed is not None and committed.points:
            if not committed.is_auto_shape:
                committed.points = self._stabilizer.finish(committed.points, self._tool_state.stabilizer_level)
            else:
                self._stabilizer.reset()

            if (
                committed.tool == PenTool.HIGHLIGHTER
                and self._tool_state.highlighter_auto_straight
                and not committed.is_auto_shape
                and len(committed.points) >= 4
            ):
                snapped = ShapeRecognizer.recognize(committed.points)
                if snapped is not None and snapped.shape_type == RecognizedShapeType.LINE:
                    committed.points = snapped.points
                    committed.is_auto_shape = True

            self._active_points.clear()
            self.stroke_committed.emit(committed)
        else:
            self._stabilizer.reset()
            self._active_points.clear()
        self.update()

    # ------------------------------------------------------------ Hold-to-Snap
    def _reset_hold_snap_timer(self, wx: float, wy: float) -> None:
        self._hold_snap_timer.stop()
        self._dwell_anchor_x = wx
        self._dwell_anchor_y = wy
        if self._tool_state.auto_shape_hold_to_snap and not self._snapped_in_gesture:
            self._hold_snap_timer.start(self.HOLD_TO_SNAP_MS)

    def _perform_hold_to_snap(self) -> None:
        live = self._active_stroke
        if live is None or self._snapped_in_gesture or len(live.points) < 6:
            return
        recognized = ShapeRecognizer.recognize(live.points)
        if recognized is None:
            return
        live.points = recognized.points
        live.is_auto_shape = True
        self._snapped_in_gesture = True
        self.auto_shape_snapped.emit(recognized.shape_type)
        self.update()

    # ----------------------------------------------------------------- Eraser
    def _apply_eraser_at(self, wx: float, wy: float, eraser_tool: PenTool) -> None:
        radius = self._tool_state.eraser_radius
        changed = False
        next_strokes: list[VectorStroke] = []
        if eraser_tool == PenTool.ERASER_STROKE:
            for s in self._page.strokes:
                if StrokeGeometry.hit_test_stroke(s, wx, wy, radius):
                    changed = True
                else:
                    next_strokes.append(s)
        else:
            for s in self._page.strokes:
                split = StrokeGeometry.erase_stroke_in_radius(s, wx, wy, radius)
                if split is not None:
                    changed = True
                    next_strokes.extend(split)
                else:
                    next_strokes.append(s)
        if changed:
            updated = self._page.clone()
            updated.strokes = next_strokes
            should_undo = not self._eraser_undo_pushed
            self._eraser_undo_pushed = True
            self._page = updated
            self.page_mutated.emit(updated, should_undo)

    # ------------------------------------------------------------------ Lasso
    def _begin_lasso(self, wx: float, wy: float) -> None:
        b = self._lasso.bounds
        if not self._lasso.is_empty and b is not None and b.contains(wx, wy, padding=18.0):
            self._is_dragging_selection = True
            self._drag_undo_pushed = False
            self._last_drag_world = (wx, wy)
        else:
            self._is_drawing_lasso = True
            self._lasso_polygon = [StrokePoint(wx, wy)]
            if not self._lasso.is_empty:
                self._lasso = LassoSelection()
                self.lasso_selection_changed.emit(self._lasso)
        self.update()

    def _move_lasso(self, wx: float, wy: float) -> None:
        if self._is_dragging_selection:
            dx = wx - self._last_drag_world[0]
            dy = wy - self._last_drag_world[1]
            if math.hypot(dx, dy) >= 0.5:
                updated_page, updated_sel = LassoController.translate(self._page, self._lasso, dx, dy)
                should_undo = not self._drag_undo_pushed
                self._drag_undo_pushed = True
                self._page = updated_page
                self._lasso = updated_sel
                self._last_drag_world = (wx, wy)
                self.page_mutated.emit(updated_page, should_undo)
                self.lasso_selection_changed.emit(updated_sel)
                self.update()
        elif self._is_drawing_lasso:
            if not self._lasso_polygon or math.hypot(wx - self._lasso_polygon[-1].x, wy - self._lasso_polygon[-1].y) >= 4.0:
                self._lasso_polygon.append(StrokePoint(wx, wy))
                self.update()

    def _end_lasso(self) -> None:
        if self._is_drawing_lasso:
            self._is_drawing_lasso = False
            if len(self._lasso_polygon) >= 3:
                sel = LassoController.select_by_polygon(self._page, self._lasso_polygon)
                self._lasso = sel
                self.lasso_selection_changed.emit(sel)
            self._lasso_polygon.clear()
        self._is_dragging_selection = False
        self._drag_undo_pushed = False
        self.update()
