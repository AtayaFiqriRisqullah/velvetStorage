"""PyQt6 vector canvas renderer & native PDF exporter for Velvet Notes Windows.

Exact 1:1 port of Android's `TemplateRenderer.kt`, `BrushRenderer.kt`, and `PdfEngine.kt`:
- Renders all 5 paper templates (Blank, Lined, Grid, Dotted, Cornell) x 3 themes (White, Cream, Midnight)
- Renders all 4 ink brushes (Ballpoint, Fountain calligraphy, Pencil graphite grain, Highlighter underlay)
- Renders embedded WebP/PNG/JPG whiteboard photos and multi-line text boxes
- Renders lecture PDFs via `pypdfium2` and exports crisp vector `.pdf` files via `QPdfWriter` (72 DPI)
  with `%VELVET_NOTE_ID:<uuid>` trailer for Windows <-> Android Google Drive sync!
"""

from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QMarginsF, QPointF, QRectF, QSizeF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QPainterPath,
    QPdfWriter,
    QPen,
    QPixmap,
    QTextOption,
)

from velvet_notes_engine import SelectionBounds, StrokeGeometry
from velvet_notes_model import (
    CanvasImageItem,
    CanvasTextBox,
    InfiniteExportMode,
    NoteDocument,
    NotePage,
    PageMode,
    PageSizePreset,
    PageTemplateConfig,
    PaperColor,
    PaperTemplate,
    PenTool,
    StrokePoint,
    VectorStroke,
    append_velvet_note_id,
)

log = logging.getLogger("velvet.notes_render")

PT_PER_MM = 2.8346457


def qcolor_from_argb(argb: int, alpha_override: int | None = None) -> QColor:
    a = ((argb >> 24) & 0xFF) if alpha_override is None else max(0, min(255, int(alpha_override)))
    r = (argb >> 16) & 0xFF
    g = (argb >> 8) & 0xFF
    b = argb & 0xFF
    return QColor(r, g, b, a)


def _java_string_hash(s: str) -> int:
    h = 0
    for ch in s:
        h = (31 * h + ord(ch)) & 0xFFFFFFFF
    return h


# ---------------------------------------------------------------------------
# Vector Stroke Cache (bounds for culling + pre-built quadratic Bezier QPainterPath)
# ---------------------------------------------------------------------------
@dataclass
class _CachedStrokeEntry:
    point_count: int
    first_x: float
    first_y: float
    base_width: float
    bounds: SelectionBounds
    smooth_path: QPainterPath | None = None


class StrokeRenderCache:
    def __init__(self) -> None:
        self._entries: dict[str, _CachedStrokeEntry] = {}

    def bounds_for(self, stroke: VectorStroke) -> SelectionBounds | None:
        pts = stroke.points
        if not pts:
            return None
        first = pts[0]
        cached = self._entries.get(stroke.id)
        if (
            cached is not None
            and cached.point_count == len(pts)
            and cached.first_x == first.x
            and cached.first_y == first.y
            and cached.base_width == stroke.base_width
        ):
            return cached.bounds
        b = StrokeGeometry.compute_stroke_bounds(stroke)
        if b is None:
            return None
        self._entries[stroke.id] = _CachedStrokeEntry(
            point_count=len(pts),
            first_x=first.x,
            first_y=first.y,
            base_width=stroke.base_width,
            bounds=b,
        )
        return b

    def smooth_path_for(self, stroke: VectorStroke) -> QPainterPath:
        pts = stroke.points
        if not pts:
            return QPainterPath()
        first = pts[0]
        cached = self._entries.get(stroke.id)
        if (
            cached is not None
            and cached.point_count == len(pts)
            and cached.first_x == first.x
            and cached.first_y == first.y
            and cached.base_width == stroke.base_width
            and cached.smooth_path is not None
        ):
            return cached.smooth_path
        path = build_smooth_path(pts)
        b = cached.bounds if cached is not None else StrokeGeometry.compute_stroke_bounds(stroke)
        if b is not None:
            self._entries[stroke.id] = _CachedStrokeEntry(
                point_count=len(pts),
                first_x=first.x,
                first_y=first.y,
                base_width=stroke.base_width,
                bounds=b,
                smooth_path=path,
            )
        return path

    def prune_to(self, valid_ids: set[str]) -> None:
        if len(self._entries) > len(valid_ids) + 64:
            for k in list(self._entries.keys()):
                if k not in valid_ids:
                    del self._entries[k]

    def clear(self) -> None:
        self._entries.clear()


# ---------------------------------------------------------------------------
# TemplateRenderer (1:1 port of Android TemplateRenderer.kt)
# ---------------------------------------------------------------------------
def _line_pen(argb: int, width: float, alpha: int = 220) -> QPen:
    pen = QPen(qcolor_from_argb(argb, alpha), width)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    return pen


def draw_page_background(
    painter: QPainter,
    width_pt: float,
    height_pt: float,
    config: PageTemplateConfig,
    override_paper_color: PaperColor | None = None,
) -> None:
    color = override_paper_color or config.paper_color
    painter.fillRect(QRectF(0.0, 0.0, width_pt, height_pt), qcolor_from_argb(color.bg_argb))

    step_pt = max(4.0, min(16.0, float(config.spacing_mm))) * PT_PER_MM
    style = config.style
    if style == PaperTemplate.BLANK:
        return
    if style == PaperTemplate.LINED:
        _draw_lined(painter, width_pt, height_pt, step_pt, color)
    elif style == PaperTemplate.GRID:
        _draw_grid(painter, width_pt, height_pt, step_pt, color)
    elif style == PaperTemplate.DOTTED:
        _draw_dotted(painter, width_pt, height_pt, step_pt, color)
    elif style == PaperTemplate.CORNELL:
        _draw_cornell(painter, width_pt, height_pt, step_pt, color)


def draw_infinite_background(
    painter: QPainter,
    world_bounds: QRectF,
    config: PageTemplateConfig,
    override_paper_color: PaperColor | None = None,
) -> None:
    color = override_paper_color or config.paper_color
    painter.fillRect(world_bounds, qcolor_from_argb(color.bg_argb))

    step_pt = max(4.0, min(16.0, float(config.spacing_mm))) * PT_PER_MM
    left, top, right, bottom = world_bounds.left(), world_bounds.top(), world_bounds.right(), world_bounds.bottom()
    start_x = math.floor(left / step_pt) * step_pt
    start_y = math.floor(top / step_pt) * step_pt

    style = config.style
    if style == PaperTemplate.BLANK:
        return
    if style in (PaperTemplate.LINED, PaperTemplate.CORNELL):
        painter.setPen(_line_pen(color.line_argb, 0.75))
        y = start_y
        while y <= bottom:
            painter.drawLine(QPointF(left, y), QPointF(right, y))
            y += step_pt
    elif style == PaperTemplate.GRID:
        minor_pen = _line_pen(color.line_argb, 0.6, alpha=150)
        major_pen = _line_pen(color.line_argb, 1.05, alpha=235)
        x = start_x
        while x <= right:
            idx = int(round(x / step_pt))
            painter.setPen(major_pen if idx % 5 == 0 else minor_pen)
            painter.drawLine(QPointF(x, top), QPointF(x, bottom))
            x += step_pt
        y = start_y
        while y <= bottom:
            idx = int(round(y / step_pt))
            painter.setPen(major_pen if idx % 5 == 0 else minor_pen)
            painter.drawLine(QPointF(left, y), QPointF(right, y))
            y += step_pt
    elif style == PaperTemplate.DOTTED:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor_from_argb(color.line_argb))
        y = start_y
        while y <= bottom:
            x = start_x
            while x <= right:
                painter.drawEllipse(QPointF(x, y), 1.2, 1.2)
                x += step_pt
            y += step_pt


def _draw_lined(painter: QPainter, w: float, h: float, step_pt: float, color: PaperColor) -> None:
    top_header = 56.0
    left_margin = max(44.0, min(76.0, w * 0.11))
    painter.setPen(_line_pen(color.line_argb, 0.75))
    y = top_header
    while y < h - 24.0:
        painter.drawLine(QPointF(18.0, y), QPointF(w - 18.0, y))
        y += step_pt
    painter.setPen(_line_pen(color.margin_argb, 1.0, alpha=130 if color.is_dark else 165))
    painter.drawLine(QPointF(left_margin, 0.0), QPointF(left_margin, h))


def _draw_grid(painter: QPainter, w: float, h: float, step_pt: float, color: PaperColor) -> None:
    pad = 18.0
    minor_pen = _line_pen(color.line_argb, 0.55, alpha=155)
    major_pen = _line_pen(color.line_argb, 1.0, alpha=235)
    idx_x = 0
    x = pad
    while x <= w - pad:
        painter.setPen(major_pen if idx_x % 5 == 0 else minor_pen)
        painter.drawLine(QPointF(x, pad), QPointF(x, h - pad))
        x += step_pt
        idx_x += 1
    idx_y = 0
    y = pad
    while y <= h - pad:
        painter.setPen(major_pen if idx_y % 5 == 0 else minor_pen)
        painter.drawLine(QPointF(pad, y), QPointF(w - pad, y))
        y += step_pt
        idx_y += 1


def _draw_dotted(painter: QPainter, w: float, h: float, step_pt: float, color: PaperColor) -> None:
    pad = 22.0
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(qcolor_from_argb(color.line_argb))
    y = pad
    while y <= h - pad:
        x = pad
        while x <= w - pad:
            painter.drawEllipse(QPointF(x, y), 1.15, 1.15)
            x += step_pt
        y += step_pt


def _draw_cornell(painter: QPainter, w: float, h: float, step_pt: float, color: PaperColor) -> None:
    pad = 24.0
    header_bottom = max(66.0, min(96.0, h * 0.105))
    summary_top = max(h - 150.0, min(h - 95.0, h * 0.84))
    cue_right = max(130.0, min(210.0, w * 0.28))

    painter.setPen(_line_pen(color.line_argb, 0.7))
    y = header_bottom + step_pt
    while y < summary_top - 4.0:
        painter.drawLine(QPointF(cue_right + 8.0, y), QPointF(w - pad, y))
        y += step_pt
    sy = summary_top + step_pt + 6.0
    while sy < h - pad:
        painter.drawLine(QPointF(pad, sy), QPointF(w - pad, sy))
        sy += step_pt

    painter.setPen(_line_pen(color.margin_argb, 1.35, alpha=190 if color.is_dark else 210))
    painter.drawLine(QPointF(pad, header_bottom), QPointF(w - pad, header_bottom))
    painter.drawLine(QPointF(cue_right, header_bottom), QPointF(cue_right, summary_top))
    painter.drawLine(QPointF(pad, summary_top), QPointF(w - pad, summary_top))

    font = QFont("Segoe UI")
    font.setPixelSize(9)
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(qcolor_from_argb(color.margin_argb, 170 if color.is_dark else 185))
    painter.drawText(QPointF(pad, pad + 12.0), "TOPIK / MATA KULIAH")
    painter.drawText(QPointF(pad, header_bottom + 14.0), "KATA KUNCI")
    painter.drawText(QPointF(cue_right + 10.0, header_bottom + 14.0), "CATATAN UTAMA")
    painter.drawText(QPointF(pad, summary_top + 14.0), "RINGKASAN")


# ---------------------------------------------------------------------------
# BrushRenderer (1:1 port of Android BrushRenderer.kt)
# ---------------------------------------------------------------------------
def build_smooth_path(pts: list[StrokePoint]) -> QPainterPath:
    path = QPainterPath()
    if not pts:
        return path
    path.moveTo(pts[0].x, pts[0].y)
    if len(pts) == 1:
        path.lineTo(pts[0].x + 0.1, pts[0].y + 0.1)
        return path
    for i in range(1, len(pts)):
        prev = pts[i - 1]
        curr = pts[i]
        mid_x = (prev.x + curr.x) * 0.5
        mid_y = (prev.y + curr.y) * 0.5
        path.quadTo(prev.x, prev.y, mid_x, mid_y)
    last = pts[-1]
    path.lineTo(last.x, last.y)
    return path


def _has_pressure_variation(pts: list[StrokePoint]) -> bool:
    if len(pts) < 3:
        return False
    first = pts[0].pressure
    for i in range(1, len(pts)):
        if abs(pts[i].pressure - first) > 0.06:
            return True
    return False


def _is_stroke_visible(
    stroke: VectorStroke,
    visible_rect: QRectF | None,
    cache: StrokeRenderCache | None,
) -> bool:
    if visible_rect is None:
        return True
    b = cache.bounds_for(stroke) if cache is not None else StrokeGeometry.compute_stroke_bounds(stroke)
    if b is None:
        return False
    return StrokeGeometry.bounds_intersect(
        b, visible_rect.left(), visible_rect.top(), visible_rect.right(), visible_rect.bottom()
    )


def draw_page_contents(
    painter: QPainter,
    page: NotePage,
    assets_dir: Path | None,
    *,
    image_resolver: Callable[[CanvasImageItem], QImage | None] | None = None,
    remap_dark_ink_for_light_pdf: bool = False,
    visible_world_rect: QRectF | None = None,
    render_cache: StrokeRenderCache | None = None,
) -> None:
    # 1. Embedded photos underneath ink
    for img in page.images:
        if visible_world_rect is not None:
            if (
                img.x + img.width < visible_world_rect.left()
                or img.x > visible_world_rect.right()
                or img.y + img.height < visible_world_rect.top()
                or img.y > visible_world_rect.bottom()
            ):
                continue
        _draw_image_item(painter, img, assets_dir, image_resolver)

    # 2. Highlighter underlay
    for stroke in page.strokes:
        if stroke.tool != PenTool.HIGHLIGHTER:
            continue
        if not _is_stroke_visible(stroke, visible_world_rect, render_cache):
            continue
        draw_stroke(painter, stroke, remap_dark_ink_for_light_pdf, render_cache)

    # 3. Opaque / semi-transparent ink tools
    for stroke in page.strokes:
        if stroke.tool == PenTool.HIGHLIGHTER:
            continue
        if not _is_stroke_visible(stroke, visible_world_rect, render_cache):
            continue
        draw_stroke(painter, stroke, remap_dark_ink_for_light_pdf, render_cache)

    # 4. Typed text boxes
    for tb in page.text_boxes:
        if visible_world_rect is not None:
            est_h = max(1, len(tb.text.splitlines())) * tb.font_size_sp * 1.6 + 16.0
            if (
                tb.x + tb.width < visible_world_rect.left()
                or tb.x > visible_world_rect.right()
                or tb.y + est_h < visible_world_rect.top()
                or tb.y > visible_world_rect.bottom()
            ):
                continue
        _draw_text_box(painter, tb, remap_dark_ink_for_light_pdf)


def draw_stroke(
    painter: QPainter,
    stroke: VectorStroke,
    remap_dark_ink_for_light_pdf: bool = False,
    render_cache: StrokeRenderCache | None = None,
) -> None:
    pts = stroke.points
    if not pts:
        return
    eff_color = (
        StrokeGeometry.remap_ink_color_for_light_export(stroke.color_argb, stroke.tool)
        if remap_dark_ink_for_light_pdf
        else stroke.color_argb
    )
    if stroke.tool == PenTool.HIGHLIGHTER:
        _draw_highlighter(painter, stroke, eff_color, render_cache)
    elif stroke.tool == PenTool.BALLPOINT:
        _draw_ballpoint(painter, stroke, eff_color, render_cache)
    elif stroke.tool == PenTool.FOUNTAIN:
        _draw_fountain(painter, stroke, eff_color, render_cache)
    elif stroke.tool == PenTool.PENCIL:
        _draw_pencil(painter, stroke, eff_color)


def _draw_highlighter(
    painter: QPainter, stroke: VectorStroke, color_argb: int, cache: StrokeRenderCache | None
) -> None:
    alpha_int = max(32, min(178, int(max(0.12, min(0.70, stroke.opacity)) * 255.0)))
    pen = QPen(qcolor_from_argb(color_argb, alpha_int), max(6.0, stroke.base_width))
    pen.setCapStyle(Qt.PenCapStyle.SquareCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    path = cache.smooth_path_for(stroke) if cache is not None else build_smooth_path(stroke.points)
    painter.drawPath(path)


def _draw_ballpoint(
    painter: QPainter, stroke: VectorStroke, color_argb: int, cache: StrokeRenderCache | None
) -> None:
    pts = stroke.points
    alpha_int = int(max(0.08, min(1.0, stroke.opacity)) * 255.0)
    col = qcolor_from_argb(color_argb, alpha_int)

    if len(pts) == 1:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(col)
        r = max(0.8, stroke.base_width * 0.5)
        painter.drawEllipse(QPointF(pts[0].x, pts[0].y), r, r)
        return

    pen = QPen(col, stroke.base_width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    if stroke.is_auto_shape or not _has_pressure_variation(pts):
        painter.setPen(pen)
        path = cache.smooth_path_for(stroke) if cache is not None else build_smooth_path(pts)
        painter.drawPath(path)
        return

    prev_mid_x, prev_mid_y = pts[0].x, pts[0].y
    for i in range(1, len(pts)):
        p0, p1 = pts[i - 1], pts[i]
        mid_x, mid_y = (p0.x + p1.x) * 0.5, (p0.y + p1.y) * 0.5
        pf = 0.78 + max(0.1, min(1.2, (p0.pressure + p1.pressure) * 0.5)) * 0.44
        pen.setWidthF(max(0.7, stroke.base_width * pf))
        painter.setPen(pen)
        seg = QPainterPath()
        seg.moveTo(prev_mid_x, prev_mid_y)
        seg.quadTo(p0.x, p0.y, mid_x, mid_y)
        painter.drawPath(seg)
        prev_mid_x, prev_mid_y = mid_x, mid_y

    last = pts[-1]
    pen.setWidthF(max(0.7, stroke.base_width * (0.78 + max(0.1, min(1.2, last.pressure)) * 0.44)))
    painter.setPen(pen)
    painter.drawLine(QPointF(prev_mid_x, prev_mid_y), QPointF(last.x, last.y))


def _draw_fountain(
    painter: QPainter, stroke: VectorStroke, color_argb: int, cache: StrokeRenderCache | None
) -> None:
    pts = stroke.points
    alpha_int = int(max(0.08, min(1.0, stroke.opacity)) * 255.0)
    col = qcolor_from_argb(color_argb, alpha_int)

    if len(pts) == 1:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(col)
        r = max(1.0, stroke.base_width * 0.55)
        painter.drawEllipse(QPointF(pts[0].x, pts[0].y), r, r)
        return

    pen = QPen(col, stroke.base_width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    if stroke.is_auto_shape:
        painter.setPen(pen)
        path = cache.smooth_path_for(stroke) if cache is not None else build_smooth_path(pts)
        painter.drawPath(path)
        return

    nib_rad = math.radians(45.0)
    nib_cos = math.cos(nib_rad)
    nib_sin = math.sin(nib_rad)
    prev_mid_x, prev_mid_y = pts[0].x, pts[0].y
    smooth_w = stroke.base_width

    for i in range(1, len(pts)):
        p0, p1 = pts[i - 1], pts[i]
        dx, dy = p1.x - p0.x, p1.y - p0.y
        dist = max(0.01, math.hypot(dx, dy))
        dt = float(max(4, p1.dt_ms))
        velocity = dist / dt

        pressure = max(0.08, min(1.3, (p0.pressure + p1.pressure) * 0.5))
        vel_factor = max(0.55, min(1.20, 1.18 - velocity * 0.28))
        dir_cross = abs((dx / dist) * nib_sin - (dy / dist) * nib_cos)
        nib_factor = 0.68 + dir_cross * 0.56
        tilt_bonus = 1.0 + max(0.0, min(1.2, p1.tilt)) * 0.25

        target_w = max(
            stroke.base_width * 0.28,
            min(stroke.base_width * 2.15, stroke.base_width * (0.35 + pressure * 1.15) * vel_factor * nib_factor * tilt_bonus),
        )
        smooth_w = smooth_w * 0.55 + target_w * 0.45

        mid_x, mid_y = (p0.x + p1.x) * 0.5, (p0.y + p1.y) * 0.5
        pen.setWidthF(smooth_w)
        painter.setPen(pen)
        seg = QPainterPath()
        seg.moveTo(prev_mid_x, prev_mid_y)
        seg.quadTo(p0.x, p0.y, mid_x, mid_y)
        painter.drawPath(seg)
        prev_mid_x, prev_mid_y = mid_x, mid_y

    last = pts[-1]
    pen.setWidthF(max(0.6, smooth_w * 0.72))
    painter.setPen(pen)
    painter.drawLine(QPointF(prev_mid_x, prev_mid_y), QPointF(last.x, last.y))


def _draw_pencil(painter: QPainter, stroke: VectorStroke, color_argb: int) -> None:
    pts = stroke.points
    if not pts:
        return
    base_alpha = max(24, min(210, int(max(0.10, min(1.0, stroke.opacity)) * 195.0)))

    if len(pts) == 1:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor_from_argb(color_argb, base_alpha))
        r = max(0.8, stroke.base_width * 0.5)
        painter.drawEllipse(QPointF(pts[0].x, pts[0].y), r, r)
        return

    core_pen = QPen(qcolor_from_argb(color_argb, base_alpha), stroke.base_width)
    core_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    core_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

    prev_mid_x, prev_mid_y = pts[0].x, pts[0].y
    seed_base = _java_string_hash(stroke.id)

    for i in range(1, len(pts)):
        p0, p1 = pts[i - 1], pts[i]
        pressure = max(0.15, min(1.2, (p0.pressure + p1.pressure) * 0.5))
        tilt = max(0.0, min(1.3, p1.tilt))
        tilt_shade = (1.0 + (tilt - 0.45) * 2.2) if tilt > 0.45 else 1.0
        width = max(0.8, min(stroke.base_width * 3.4, stroke.base_width * (0.7 + pressure * 0.55) * tilt_shade))
        seg_alpha = max(22, min(225, int(base_alpha * (0.55 + pressure * 0.45) / (1.0 + (tilt_shade - 1.0) * 0.35))))

        core_pen.setWidthF(width)
        core_pen.setColor(qcolor_from_argb(color_argb, max(18, min(200, int(seg_alpha * 0.72)))))
        painter.setPen(core_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        mid_x, mid_y = (p0.x + p1.x) * 0.5, (p0.y + p1.y) * 0.5
        seg = QPainterPath()
        seg.moveTo(prev_mid_x, prev_mid_y)
        seg.quadTo(p0.x, p0.y, mid_x, mid_y)
        painter.drawPath(seg)

        dist = math.hypot(p1.x - p0.x, p1.y - p0.y)
        dots = min(6, max(1, int(dist / 3.5)))
        grain_r = max(0.45, min(1.8, width * 0.19))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor_from_argb(color_argb, max(14, min(160, int(seg_alpha * 0.55)))))
        for k in range(dots):
            h = (seed_base * 31 + i * 17 + k * 53) & 0xFFFF
            t = (k + 0.5) / dots
            jx = (((h & 0xFF) / 255.0) - 0.5) * width * 0.9
            jy = ((((h >> 8) & 0xFF) / 255.0) - 0.5) * width * 0.9
            gx = p0.x + (p1.x - p0.x) * t + jx
            gy = p0.y + (p1.y - p0.y) * t + jy
            painter.drawEllipse(QPointF(gx, gy), grain_r, grain_r)

        prev_mid_x, prev_mid_y = mid_x, mid_y


def _load_asset_qimage(item: CanvasImageItem, assets_dir: Path | None) -> QImage | None:
    if assets_dir is None or not item.asset_sha256:
        return None
    for ext in ("webp", "png", "jpg", "jpeg"):
        cand = Path(assets_dir) / f"{item.asset_sha256}.{ext}"
        if cand.is_file():
            img = QImage(str(cand))
            if not img.isNull():
                return img
    return None


def _draw_image_item(
    painter: QPainter,
    item: CanvasImageItem,
    assets_dir: Path | None,
    image_resolver: Callable[[CanvasImageItem], QImage | None] | None,
) -> None:
    qimg = image_resolver(item) if image_resolver is not None else _load_asset_qimage(item, assets_dir)
    rect = QRectF(item.x, item.y, item.width, item.height)
    painter.save()
    if item.rotation_deg:
        painter.translate(rect.center())
        painter.rotate(item.rotation_deg)
        painter.translate(-rect.center())
    if qimg is not None and not qimg.isNull():
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(rect, qimg)
    else:
        painter.setBrush(QColor(22, 207, 251, 40))
        painter.setPen(QPen(QColor(22, 207, 251, 180), 1.5))
        painter.drawRoundedRect(rect, 6.0, 6.0)
    painter.restore()


def _draw_text_box(painter: QPainter, tb: CanvasTextBox, remap_dark_ink: bool) -> None:
    if not tb.text:
        return
    eff_color = (
        StrokeGeometry.remap_ink_color_for_light_export(tb.color_argb, PenTool.BALLPOINT)
        if remap_dark_ink
        else tb.color_argb
    )
    painter.save()
    font = QFont("Segoe UI")
    font.setPixelSize(int(round(max(8.0, min(72.0, tb.font_size_sp)))))
    font.setBold(bool(tb.is_bold))
    painter.setFont(font)
    painter.setPen(qcolor_from_argb(eff_color))
    opt = QTextOption()
    opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    box_w = max(48.0, float(tb.width))
    est_h = max(1, len(tb.text.splitlines()) + 4) * tb.font_size_sp * 2.2 + 200.0
    painter.drawText(QRectF(tb.x, tb.y, box_w, est_h), tb.text, opt)
    painter.restore()


# ---------------------------------------------------------------------------
# PDF Inspection, Page Rendering (pypdfium2) & Vector PDF Export (QPdfWriter)
# ---------------------------------------------------------------------------
def inspect_pdf_pages(pdf_path: Path) -> list[tuple[float, float]]:
    """Return list of `(width_pt, height_pt)` for every page in `pdf_path`."""
    p = Path(pdf_path)
    if not p.is_file() or p.stat().st_size == 0:
        return []
    try:
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(str(p))
        try:
            dims: list[tuple[float, float]] = []
            for i in range(len(doc)):
                w, h = doc[i].get_size()
                dims.append((max(72.0, float(w)), max(72.0, float(h))))
            return dims
        finally:
            doc.close()
    except Exception as exc:
        log.warning("inspect_pdf_pages failed for %s: %s", p, exc)
        return []


def render_pdf_page_qimage(
    pdf_path: Path, page_index: int, target_width_px: int = 1800
) -> QImage | None:
    """Render a single PDF page onto a crisp white-backed RGB QImage via pypdfium2."""
    p = Path(pdf_path)
    if not p.is_file() or p.stat().st_size == 0:
        return None
    try:
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(str(p))
        try:
            if not (0 <= page_index < len(doc)):
                return None
            page = doc[page_index]
            pw, _ph = page.get_size()
            scale = max(0.75, min(3.5, float(target_width_px) / max(1.0, float(pw))))
            pil_img = page.render(scale=scale).to_pil()
            if pil_img.mode != "RGBA":
                pil_img = pil_img.convert("RGBA")
            data = pil_img.tobytes("raw", "RGBA")
            qimg = QImage(data, pil_img.width, pil_img.height, pil_img.width * 4, QImage.Format.Format_RGBA8888)
            return qimg.copy()
        finally:
            doc.close()
    except Exception as exc:
        log.warning("render_pdf_page_qimage failed (%s p.%s): %s", p, page_index, exc)
        return None


def _configure_pdf_page(writer: QPdfWriter, width_pt: float, height_pt: float) -> None:
    w = max(100.0, float(width_pt))
    h = max(100.0, float(height_pt))
    layout = QPageLayout(
        QPageSize(QSizeF(w, h), QPageSize.Unit.Point),
        QPageLayout.Orientation.Portrait,
        QMarginsF(0.0, 0.0, 0.0, 0.0),
    )
    writer.setPageLayout(layout)


def export_note_to_pdf(
    document: NoteDocument,
    output_pdf_path: Path,
    assets_dir: Path | None,
    original_pdf_path: Path | None = None,
) -> bool:
    """Export a NoteDocument to a standard `.pdf` atomically via QPdfWriter (72 DPI = exact PDF pt)."""
    out_path = Path(output_pdf_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_name(out_path.name + ".tmp")

    remap_dark = document.template.paper_color.is_dark and document.export_midnight_as_light
    export_paper = PaperColor.WHITE if remap_dark else document.template.paper_color

    writer = QPdfWriter(str(tmp_path))
    writer.setResolution(72)
    writer.setTitle(document.title)
    writer.setCreator("Velvet Storage Notes")

    painter = QPainter()
    try:
        if document.mode == PageMode.PAGED:
            pages = document.pages or [NotePage(index=0)]
            for idx, page in enumerate(pages):
                w = max(100.0, float(page.width_pt))
                h = max(100.0, float(page.height_pt))
                _configure_pdf_page(writer, w, h)
                if idx == 0:
                    if not painter.begin(writer):
                        raise RuntimeError("QPainter.begin(QPdfWriter) failed")
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                else:
                    writer.newPage()
                draw_page_background(painter, w, h, document.template, override_paper_color=export_paper)
                draw_page_contents(
                    painter, page, assets_dir, remap_dark_ink_for_light_pdf=remap_dark
                )

        elif document.mode == PageMode.INFINITE:
            page = document.pages[0] if document.pages else NotePage(index=0)
            bounds = StrokeGeometry.compute_page_content_bounds(page, margin_pt=40.0) or SelectionBounds(
                0.0, 0.0, PageSizePreset.A4_PORTRAIT.width_pt, PageSizePreset.A4_PORTRAIT.height_pt
            )
            content_w = max(bounds.width, PageSizePreset.A4_PORTRAIT.width_pt * 0.7)
            content_h = max(bounds.height, PageSizePreset.A4_PORTRAIT.height_pt * 0.5)

            if document.infinite_export_mode == InfiniteExportMode.SINGLE_PAGE:
                w = max(200.0, min(4800.0, round(content_w)))
                h = max(200.0, min(6400.0, round(content_h)))
                _configure_pdf_page(writer, w, h)
                if not painter.begin(writer):
                    raise RuntimeError("QPainter.begin(QPdfWriter) failed")
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.save()
                painter.translate(-bounds.left, -bounds.top)
                draw_infinite_background(
                    painter, QRectF(bounds.left, bounds.top, w, h), document.template, override_paper_color=export_paper
                )
                draw_page_contents(painter, page, assets_dir, remap_dark_ink_for_light_pdf=remap_dark)
                painter.restore()
            else:
                tile_w = PageSizePreset.A4_PORTRAIT.width_pt
                tile_h = PageSizePreset.A4_PORTRAIT.height_pt
                cols = max(1, int(math.ceil(content_w / tile_w)))
                rows = max(1, int(math.ceil(content_h / tile_h)))
                first = True
                for r in range(rows):
                    for c in range(cols):
                        ox = bounds.left + c * tile_w
                        oy = bounds.top + r * tile_h
                        _configure_pdf_page(writer, tile_w, tile_h)
                        if first:
                            if not painter.begin(writer):
                                raise RuntimeError("QPainter.begin(QPdfWriter) failed")
                            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                            first = False
                        else:
                            writer.newPage()
                        painter.save()
                        painter.translate(-ox, -oy)
                        draw_infinite_background(
                            painter, QRectF(ox, oy, tile_w, tile_h), document.template, override_paper_color=export_paper
                        )
                        draw_page_contents(painter, page, assets_dir, remap_dark_ink_for_light_pdf=remap_dark)
                        painter.restore()

        else:  # PageMode.PDF_ANNOTATION
            pages = document.pages or [NotePage(index=0, pdf_page_index=0)]
            src_pdf = Path(original_pdf_path) if original_pdf_path and Path(original_pdf_path).is_file() else None
            for idx, page in enumerate(pages):
                w = max(100.0, float(page.width_pt))
                h = max(100.0, float(page.height_pt))
                _configure_pdf_page(writer, w, h)
                if idx == 0:
                    if not painter.begin(writer):
                        raise RuntimeError("QPainter.begin(QPdfWriter) failed")
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                else:
                    writer.newPage()
                if src_pdf is not None and page.pdf_page_index is not None:
                    bg = render_pdf_page_qimage(src_pdf, page.pdf_page_index, target_width_px=int(min(2600, w * 2.2)))
                    if bg is not None and not bg.isNull():
                        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                        painter.drawImage(QRectF(0.0, 0.0, w, h), bg)
                    else:
                        draw_page_background(painter, w, h, document.template)
                else:
                    draw_page_background(painter, w, h, document.template)
                draw_page_contents(painter, page, assets_dir, remap_dark_ink_for_light_pdf=False)

        if painter.isActive():
            painter.end()

        append_velvet_note_id(tmp_path, document.note_id)
        os.replace(tmp_path, out_path)
        return True
    except Exception as exc:
        log.warning("export_note_to_pdf failed for %s: %s", out_path, exc)
        if painter.isActive():
            painter.end()
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        return False


def render_note_thumbnail(
    doc: NoteDocument,
    assets_dir: Path | None,
    orig_pdf_path: Path | None = None,
    width: int = 240,
    height: int = 152,
) -> QPixmap:
    """Render a crisp live miniature preview of page 0 for Velvet Notes Library cards."""
    pm = QPixmap(width, height)
    pm.fill(QColor(8, 22, 54))
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    page = doc.pages[0] if doc.pages else NotePage(index=0)
    pw = max(100.0, float(page.width_pt))
    ph = max(100.0, float(page.height_pt))

    if doc.mode == PageMode.INFINITE:
        bounds = StrokeGeometry.compute_page_content_bounds(page, margin_pt=36.0)
        if bounds is not None:
            sx = width / max(260.0, bounds.width)
            sy = height / max(180.0, bounds.height)
            scale = min(sx, sy)
            ox = (width - bounds.width * scale) * 0.5 - bounds.left * scale
            oy = (height - bounds.height * scale) * 0.5 - bounds.top * scale
            painter.translate(ox, oy)
            painter.scale(scale, scale)
            world_rect = QRectF(-ox / scale, -oy / scale, width / scale, height / scale)
            draw_infinite_background(painter, world_rect, doc.template)
            draw_page_contents(painter, page, assets_dir)
        else:
            painter.scale(0.35, 0.35)
            draw_infinite_background(painter, QRectF(0.0, 0.0, width / 0.35, height / 0.35), doc.template)
    else:
        scale = min((width - 16.0) / pw, (height - 12.0) / ph)
        ox = (width - pw * scale) * 0.5
        oy = (height - ph * scale) * 0.5
        painter.translate(ox, oy)
        painter.scale(scale, scale)
        if doc.mode == PageMode.PDF_ANNOTATION and orig_pdf_path and orig_pdf_path.is_file() and page.pdf_page_index is not None:
            bg = render_pdf_page_qimage(orig_pdf_path, page.pdf_page_index, target_width_px=380)
            if bg is not None and not bg.isNull():
                painter.drawImage(QRectF(0.0, 0.0, pw, ph), bg)
            else:
                draw_page_background(painter, pw, ph, doc.template)
        else:
            draw_page_background(painter, pw, ph, doc.template)
        draw_page_contents(painter, page, assets_dir)

    painter.end()
    return pm
