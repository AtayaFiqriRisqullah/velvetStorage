"""Pure-Python Velvet Notes drawing engine (1:1 port of Android Kotlin engine).

Zero Qt dependencies — 100% unit-testable:
- `StrokeStabilizer`  (StrokeStabilizer.kt): velocity-adaptive filter + corner-preserving polish
- `ShapeRecognizer`   (ShapeRecognizer.kt):  Hold-to-Snap Line, Arrow, Circle, Ellipse, Rectangle, Triangle
- `StrokeGeometry`    (StrokeGeometry.kt):   Stroke/Area Eraser, bounds, Midnight->Light contrast remapping
- `LassoController`   (LassoController.kt):  Polygon select, translate, scale, recolor, duplicate, delete
- `UndoRedoManager`   (UndoRedoManager.kt):  200-step immutable page snapshot history
- `ColorMath`         (ColorMath.kt):        HSV <-> ARGB <-> #RRGGBB conversion
"""

from __future__ import annotations

import math
import uuid
from collections import deque
from dataclasses import dataclass, field
from enum import Enum

from velvet_notes_model import (
    CanvasImageItem,
    CanvasTextBox,
    NotePage,
    PageMode,
    PenTool,
    StrokePoint,
    VectorStroke,
)


# ---------------------------------------------------------------------------
# ColorMath (1:1 with Android ColorMath.kt)
# ---------------------------------------------------------------------------
def argb_to_hsv(argb: int) -> tuple[float, float, float]:
    r = ((argb >> 16) & 0xFF) / 255.0
    g = ((argb >> 8) & 0xFF) / 255.0
    b = (argb & 0xFF) / 255.0
    mx = max(r, g, b)
    mn = min(r, g, b)
    delta = mx - mn
    if delta < 1e-6:
        h = 0.0
    elif mx == r:
        h = 60.0 * (((g - b) / delta) % 6.0)
    elif mx == g:
        h = 60.0 * (((b - r) / delta) + 2.0)
    else:
        h = 60.0 * (((r - g) / delta) + 4.0)
    if h < 0:
        h += 360.0
    s = 0.0 if mx < 1e-6 else (delta / mx)
    v = mx
    return h, s, v


def hsv_to_argb(h: float, s: float, v: float, alpha: int = 255) -> int:
    h = float(h) % 360.0
    s = max(0.0, min(1.0, float(s)))
    v = max(0.0, min(1.0, float(v)))
    c = v * s
    x = c * (1.0 - abs(((h / 60.0) % 2.0) - 1.0))
    m = v - c
    if h < 60:
        r1, g1, b1 = c, x, 0.0
    elif h < 120:
        r1, g1, b1 = x, c, 0.0
    elif h < 180:
        r1, g1, b1 = 0.0, c, x
    elif h < 240:
        r1, g1, b1 = 0.0, x, c
    elif h < 300:
        r1, g1, b1 = x, 0.0, c
    else:
        r1, g1, b1 = c, 0.0, x
    r = max(0, min(255, int(round((r1 + m) * 255))))
    g = max(0, min(255, int(round((g1 + m) * 255))))
    b = max(0, min(255, int(round((b1 + m) * 255))))
    a = max(0, min(255, int(alpha)))
    return (a << 24) | (r << 16) | (g << 8) | b


def to_hex_rgb(argb: int) -> str:
    return f"#{argb & 0x00FFFFFF:06X}"


def parse_hex_rgb(raw: str) -> int | None:
    s = (raw or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return 0xFF000000 | int(s, 16)
        except ValueError:
            return None
    if len(s) == 8:
        try:
            return int(s, 16) & 0xFFFFFFFF
        except ValueError:
            return None
    return None


# ---------------------------------------------------------------------------
# Selection Bounds & Lasso Models
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SelectionBounds:
    left: float
    top: float
    right: float
    bottom: float

    @property
    def width(self) -> float:
        return max(1.0, self.right - self.left)

    @property
    def height(self) -> float:
        return max(1.0, self.bottom - self.top)

    @property
    def center_x(self) -> float:
        return (self.left + self.right) * 0.5

    @property
    def center_y(self) -> float:
        return (self.top + self.bottom) * 0.5

    def contains(self, x: float, y: float, padding: float = 16.0) -> bool:
        return (self.left - padding) <= x <= (self.right + padding) and (
            self.top - padding
        ) <= y <= (self.bottom + padding)


@dataclass
class LassoSelection:
    stroke_ids: set[str] = field(default_factory=set)
    text_box_ids: set[str] = field(default_factory=set)
    image_ids: set[str] = field(default_factory=set)
    bounds: SelectionBounds | None = None

    @property
    def is_empty(self) -> bool:
        return not (self.stroke_ids or self.text_box_ids or self.image_ids)

    @property
    def item_count(self) -> int:
        return len(self.stroke_ids) + len(self.text_box_ids) + len(self.image_ids)


# ---------------------------------------------------------------------------
# StrokeStabilizer (1:1 port of Android StrokeStabilizer.kt)
# ---------------------------------------------------------------------------
class StrokeStabilizer:
    """Velocity-adaptive real-time pen stabilizer preserving sharp corners."""

    def __init__(self) -> None:
        self._has_state = False
        self._filtered_x = 0.0
        self._filtered_y = 0.0
        self._filtered_pressure = 0.5
        self._last_raw_x = 0.0
        self._last_raw_y = 0.0

    def reset(self) -> None:
        self._has_state = False

    def start(self, first_point: StrokePoint) -> StrokePoint:
        self._has_state = True
        self._filtered_x = first_point.x
        self._filtered_y = first_point.y
        self._filtered_pressure = first_point.pressure
        self._last_raw_x = first_point.x
        self._last_raw_y = first_point.y
        return first_point

    def filter(self, raw: StrokePoint, level: float) -> StrokePoint:
        clamped = max(0.0, min(1.0, float(level)))
        if not self._has_state:
            return self.start(raw)
        if clamped <= 0.01:
            self._filtered_x = raw.x
            self._filtered_y = raw.y
            self._filtered_pressure = raw.pressure
            self._last_raw_x = raw.x
            self._last_raw_y = raw.y
            return raw

        dx_raw = raw.x - self._last_raw_x
        dy_raw = raw.y - self._last_raw_y
        dt = float(max(4, min(60, raw.dt_ms)))
        speed = math.hypot(dx_raw, dy_raw) / dt

        min_alpha = 0.88 - clamped * 0.72
        velocity_boost = max(0.0, min(0.52, speed * (0.26 - clamped * 0.12)))
        lag_dist = math.hypot(raw.x - self._filtered_x, raw.y - self._filtered_y)
        leash_boost = max(0.0, min(0.35, (lag_dist - 18.0) * 0.018)) if lag_dist > 18.0 else 0.0
        alpha = max(0.14, min(0.96, min_alpha + velocity_boost + leash_boost))

        self._filtered_x += (raw.x - self._filtered_x) * alpha
        self._filtered_y += (raw.y - self._filtered_y) * alpha
        p_alpha = max(0.25, min(0.85, 0.35 + (1.0 - clamped) * 0.45))
        self._filtered_pressure += (raw.pressure - self._filtered_pressure) * p_alpha

        self._last_raw_x = raw.x
        self._last_raw_y = raw.y

        return StrokePoint(
            x=self._filtered_x,
            y=self._filtered_y,
            pressure=self._filtered_pressure,
            tilt=raw.tilt,
            dt_ms=raw.dt_ms,
        )

    def finish(self, points: list[StrokePoint], level: float) -> list[StrokePoint]:
        clamped = max(0.0, min(1.0, float(level)))
        if not self._has_state or len(points) < 3 or clamped <= 0.01:
            self.reset()
            return list(points)

        out = list(points)
        last = out[-1]
        gap = math.hypot(self._last_raw_x - last.x, self._last_raw_y - last.y)
        if 1.5 <= gap <= 28.0:
            steps = min(3, max(1, int(gap / 5.0)))
            for s in range(1, steps + 1):
                t = (float(s) / steps) * (0.65 + (1.0 - clamped) * 0.35)
                out.append(StrokePoint(
                    x=last.x + (self._last_raw_x - last.x) * t,
                    y=last.y + (self._last_raw_y - last.y) * t,
                    pressure=last.pressure,
                    tilt=last.tilt,
                    dt_ms=6,
                ))
        self.reset()
        return self.smooth_committed_points(out, clamped)

    @staticmethod
    def smooth_committed_points(points: list[StrokePoint], level: float) -> list[StrokePoint]:
        clamped = max(0.0, min(1.0, float(level)))
        if len(points) < 4 or clamped <= 0.01:
            return list(points)

        passes = 2 if clamped >= 0.65 else 1
        weight = max(0.15, min(0.48, 0.18 + clamped * 0.30))
        current = list(points)

        for _ in range(passes):
            nxt_list: list[StrokePoint] = [current[0]]
            for i in range(1, len(current) - 1):
                prev_p = current[i - 1]
                curr_p = current[i]
                next_p = current[i + 1]
                v1x, v1y = curr_p.x - prev_p.x, curr_p.y - prev_p.y
                v2x, v2y = next_p.x - curr_p.x, next_p.y - curr_p.y
                l1 = math.hypot(v1x, v1y)
                l2 = math.hypot(v2x, v2y)
                if l1 < 0.01 or l2 < 0.01:
                    nxt_list.append(curr_p)
                    continue
                cos_turn = (v1x * v2x + v1y * v2y) / (l1 * l2)
                if cos_turn < 0.35:
                    nxt_list.append(curr_p)
                else:
                    avg_x = (prev_p.x + next_p.x) * 0.5
                    avg_y = (prev_p.y + next_p.y) * 0.5
                    nxt_list.append(StrokePoint(
                        x=curr_p.x + (avg_x - curr_p.x) * weight,
                        y=curr_p.y + (avg_y - curr_p.y) * weight,
                        pressure=curr_p.pressure,
                        tilt=curr_p.tilt,
                        dt_ms=curr_p.dt_ms,
                    ))
            nxt_list.append(current[-1])
            current = nxt_list
        return current


# ---------------------------------------------------------------------------
# ShapeRecognizer (1:1 port of Android ShapeRecognizer.kt)
# ---------------------------------------------------------------------------
class RecognizedShapeType(str, Enum):
    LINE = "LINE"
    ARROW = "ARROW"
    CIRCLE = "CIRCLE"
    ELLIPSE = "ELLIPSE"
    RECTANGLE = "RECTANGLE"
    TRIANGLE = "TRIANGLE"

    @property
    def label_id(self) -> str:
        return {
            RecognizedShapeType.LINE: "Garis Lurus",
            RecognizedShapeType.ARROW: "Panah",
            RecognizedShapeType.CIRCLE: "Lingkaran",
            RecognizedShapeType.ELLIPSE: "Elips",
            RecognizedShapeType.RECTANGLE: "Persegi",
            RecognizedShapeType.TRIANGLE: "Segitiga",
        }[self]


@dataclass(frozen=True)
class RecognizedShape:
    shape_type: RecognizedShapeType
    points: list[StrokePoint]
    confidence: float


def point_to_segment_distance(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> float:
    dx = bx - ax
    dy = by - ay
    len_sq = dx * dx + dy * dy
    if len_sq < 1e-6:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / len_sq))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


class ShapeRecognizer:
    @classmethod
    def recognize(cls, raw_points: list[StrokePoint]) -> RecognizedShape | None:
        if len(raw_points) < 4:
            return None
        resampled = cls._resample_by_distance(raw_points, step=4.0)
        if len(resampled) < 3:
            return None
        total_len = cls._path_length(resampled)
        if total_len < 24.0:
            return None

        min_x = min(p.x for p in resampled)
        max_x = max(p.x for p in resampled)
        min_y = min(p.y for p in resampled)
        max_y = max(p.y for p in resampled)
        bbox_w = max(1.0, max_x - min_x)
        bbox_h = max(1.0, max_y - min_y)
        diag = math.hypot(bbox_w, bbox_h)
        if diag < 20.0:
            return None

        start = resampled[0]
        end = resampled[-1]
        end_gap = math.hypot(end.x - start.x, end.y - start.y)
        avg_pressure = max(0.35, min(1.0, sum(p.pressure for p in raw_points) / len(raw_points)))

        is_closed = end_gap <= max(diag * 0.28, 28.0) and total_len >= diag * 1.8
        if not is_closed:
            max_line_dev = cls._max_perp_dev(resampled, start, end)
            straight_ratio = end_gap / total_len
            if straight_ratio >= 0.86 and max_line_dev <= max(diag * 0.09, 10.0):
                snapped_end = cls._snap_cardinal_angle(start, end)
                return RecognizedShape(
                    shape_type=RecognizedShapeType.LINE,
                    points=cls._generate_line_points(start, snapped_end, avg_pressure),
                    confidence=max(0.75, min(0.99, 1.0 - max_line_dev / diag)),
                )
            arrow = cls._try_recognize_arrow(resampled, diag, avg_pressure)
            if arrow is not None:
                return arrow
            return None

        cx = (min_x + max_x) * 0.5
        cy = (min_y + max_y) * 0.5
        rx = max(6.0, bbox_w * 0.5)
        ry = max(6.0, bbox_h * 0.5)

        sum_rad_err = 0.0
        max_rad_err = 0.0
        for p in resampled:
            r = math.hypot((p.x - cx) / rx, (p.y - cy) / ry)
            err = abs(r - 1.0)
            sum_rad_err += err
            if err > max_rad_err:
                max_rad_err = err
        mean_rad_err = sum_rad_err / len(resampled)

        closed_loop = resampled + [resampled[0]]
        simplified = cls._simplify_closed_polygon(closed_loop, epsilon=max(diag * 0.065, 9.0))

        rect_err = cls._rect_border_error(resampled, min_x, min_y, max_x, max_y)
        if len(simplified) in (4, 5) and rect_err <= 0.14 and rect_err < mean_rad_err * 0.95:
            aspect = bbox_w / bbox_h
            if 0.88 <= aspect <= 1.14:
                half = (bbox_w + bbox_h) * 0.25
                f_min_x, f_max_x, f_min_y, f_max_y = cx - half, cx + half, cy - half, cy + half
            else:
                f_min_x, f_max_x, f_min_y, f_max_y = min_x, max_x, min_y, max_y
            return RecognizedShape(
                shape_type=RecognizedShapeType.RECTANGLE,
                points=cls._generate_rectangle_points(f_min_x, f_min_y, f_max_x, f_max_y, avg_pressure),
                confidence=max(0.75, min(0.98, 1.0 - rect_err)),
            )

        if len(simplified) == 3:
            tri_err = cls._polygon_edge_error(resampled, simplified) / diag
            if tri_err <= 0.08 and tri_err < mean_rad_err:
                return RecognizedShape(
                    shape_type=RecognizedShapeType.TRIANGLE,
                    points=cls._generate_polygon_points(simplified, avg_pressure),
                    confidence=max(0.72, min(0.97, 1.0 - tri_err * 4.0)),
                )

        if mean_rad_err <= 0.18 and max_rad_err <= 0.36:
            aspect = rx / ry
            if 0.82 <= aspect <= 1.22:
                r = (rx + ry) * 0.5
                return RecognizedShape(
                    shape_type=RecognizedShapeType.CIRCLE,
                    points=cls._generate_ellipse_points(cx, cy, r, r, avg_pressure),
                    confidence=max(0.75, min(0.99, 1.0 - mean_rad_err * 2.0)),
                )
            return RecognizedShape(
                shape_type=RecognizedShapeType.ELLIPSE,
                points=cls._generate_ellipse_points(cx, cy, rx, ry, avg_pressure),
                confidence=max(0.72, min(0.97, 1.0 - mean_rad_err * 2.0)),
            )

        if rect_err <= 0.18:
            return RecognizedShape(
                shape_type=RecognizedShapeType.RECTANGLE,
                points=cls._generate_rectangle_points(min_x, min_y, max_x, max_y, avg_pressure),
                confidence=0.72,
            )
        if len(simplified) == 3:
            tri_err = cls._polygon_edge_error(resampled, simplified) / diag
            if tri_err <= 0.12:
                return RecognizedShape(
                    shape_type=RecognizedShapeType.TRIANGLE,
                    points=cls._generate_polygon_points(simplified, avg_pressure),
                    confidence=0.70,
                )
        return None

    @classmethod
    def _snap_cardinal_angle(cls, start: StrokePoint, end: StrokePoint) -> StrokePoint:
        dx, dy = end.x - start.x, end.y - start.y
        length = math.hypot(dx, dy)
        if length < 1.0:
            return end
        angle_deg = math.degrees(math.atan2(dy, dx))
        for target in (-180.0, -135.0, -90.0, -45.0, 0.0, 45.0, 90.0, 135.0, 180.0):
            if abs(angle_deg - target) <= 5.5:
                rad = math.radians(target)
                return StrokePoint(
                    x=start.x + math.cos(rad) * length,
                    y=start.y + math.sin(rad) * length,
                    pressure=end.pressure,
                    tilt=end.tilt,
                    dt_ms=end.dt_ms,
                )
        return end

    @classmethod
    def _try_recognize_arrow(
        cls, pts: list[StrokePoint], diag: float, pressure: float
    ) -> RecognizedShape | None:
        if len(pts) < 8:
            return None
        start = pts[0]
        tip_idx = 0
        max_dist = 0.0
        for i, p in enumerate(pts):
            d = math.hypot(p.x - start.x, p.y - start.y)
            if d > max_dist:
                max_dist = d
                tip_idx = i
        if tip_idx < len(pts) * 0.50 or tip_idx > len(pts) * 0.90 or max_dist < 30.0:
            return None

        shaft = pts[: tip_idx + 1]
        tail = pts[tip_idx:]
        tip = pts[tip_idx]

        shaft_len = max(1.0, cls._path_length(shaft))
        if (max_dist / shaft_len) < 0.84 or cls._max_perp_dev(shaft, start, tip) > max(diag * 0.10, 12.0):
            return None

        tail_len = cls._path_length(tail)
        if tail_len < max(max_dist * 0.08, 10.0) or tail_len > max_dist * 0.85:
            return None

        shaft_dir_x = (tip.x - start.x) / max_dist
        shaft_dir_y = (tip.y - start.y) / max_dist
        tail_end = tail[-1]
        tvx, tvy = tail_end.x - tip.x, tail_end.y - tip.y
        tdist = max(1.0, math.hypot(tvx, tvy))
        dot = (tvx * shaft_dir_x + tvy * shaft_dir_y) / tdist
        if dot > -0.15:
            return None

        snapped_tip = cls._snap_cardinal_angle(start, tip)
        return RecognizedShape(
            shape_type=RecognizedShapeType.ARROW,
            points=cls._generate_arrow_points(start, snapped_tip, pressure),
            confidence=0.86,
        )

    @staticmethod
    def _generate_line_points(a: StrokePoint, b: StrokePoint, pressure: float) -> list[StrokePoint]:
        steps = max(8, int(math.hypot(b.x - a.x, b.y - a.y) / 12.0))
        return [
            StrokePoint(
                x=a.x + (b.x - a.x) * (i / steps),
                y=a.y + (b.y - a.y) * (i / steps),
                pressure=pressure,
            )
            for i in range(steps + 1)
        ]

    @classmethod
    def _generate_arrow_points(cls, start: StrokePoint, tip: StrokePoint, pressure: float) -> list[StrokePoint]:
        dx, dy = tip.x - start.x, tip.y - start.y
        length = max(1.0, math.hypot(dx, dy))
        angle = math.atan2(dy, dx)
        head_len = max(14.0, min(34.0, length * 0.18))
        spread = math.radians(28.0)
        barb1 = StrokePoint(
            tip.x - math.cos(angle - spread) * head_len,
            tip.y - math.sin(angle - spread) * head_len,
            pressure,
        )
        barb2 = StrokePoint(
            tip.x - math.cos(angle + spread) * head_len,
            tip.y - math.sin(angle + spread) * head_len,
            pressure,
        )
        out = cls._generate_line_points(start, tip, pressure)
        out.extend(cls._generate_line_points(tip, barb1, pressure)[1:])
        out.extend(cls._generate_line_points(barb1, tip, pressure)[1:])
        out.extend(cls._generate_line_points(tip, barb2, pressure)[1:])
        return out

    @staticmethod
    def _generate_ellipse_points(
        cx: float, cy: float, rx: float, ry: float, pressure: float
    ) -> list[StrokePoint]:
        segments = 64
        return [
            StrokePoint(
                x=cx + math.cos(2.0 * math.pi * i / segments) * rx,
                y=cy + math.sin(2.0 * math.pi * i / segments) * ry,
                pressure=pressure,
            )
            for i in range(segments + 1)
        ]

    @classmethod
    def _generate_rectangle_points(
        cls, min_x: float, min_y: float, max_x: float, max_y: float, pressure: float
    ) -> list[StrokePoint]:
        corners = [
            StrokePoint(min_x, min_y, pressure),
            StrokePoint(max_x, min_y, pressure),
            StrokePoint(max_x, max_y, pressure),
            StrokePoint(min_x, max_y, pressure),
        ]
        return cls._generate_polygon_points(corners, pressure)

    @classmethod
    def _generate_polygon_points(cls, corners: list[StrokePoint], pressure: float) -> list[StrokePoint]:
        if len(corners) < 3:
            return list(corners)
        out: list[StrokePoint] = []
        n = len(corners)
        for i in range(n):
            seg = cls._generate_line_points(corners[i], corners[(i + 1) % n], pressure)
            out.extend(seg if not out else seg[1:])
        return out

    @staticmethod
    def _resample_by_distance(pts: list[StrokePoint], step: float) -> list[StrokePoint]:
        if len(pts) <= 2:
            return list(pts)
        out = [pts[0]]
        acc = 0.0
        prev = pts[0]
        last_idx = len(pts) - 1
        for i in range(1, len(pts)):
            curr = pts[i]
            acc += math.hypot(curr.x - prev.x, curr.y - prev.y)
            if acc >= step or i == last_idx:
                out.append(curr)
                acc = 0.0
            prev = curr
        return out

    @staticmethod
    def _path_length(pts: list[StrokePoint]) -> float:
        return sum(math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y) for i in range(1, len(pts)))

    @staticmethod
    def _max_perp_dev(pts: list[StrokePoint], a: StrokePoint, b: StrokePoint) -> float:
        return max((point_to_segment_distance(p.x, p.y, a.x, a.y, b.x, b.y) for p in pts), default=0.0)

    @staticmethod
    def _rect_border_error(
        pts: list[StrokePoint], min_x: float, min_y: float, max_x: float, max_y: float
    ) -> float:
        half_min = max(1.0, min(max_x - min_x, max_y - min_y)) * 0.5
        total = 0.0
        for p in pts:
            d_edge = min(abs(p.x - min_x), abs(max_x - p.x), abs(p.y - min_y), abs(max_y - p.y))
            total += d_edge / half_min
        return total / len(pts)

    @staticmethod
    def _polygon_edge_error(pts: list[StrokePoint], corners: list[StrokePoint]) -> float:
        n = len(corners)
        total = 0.0
        for p in pts:
            best = min(
                point_to_segment_distance(p.x, p.y, corners[i].x, corners[i].y, corners[(i + 1) % n].x, corners[(i + 1) % n].y)
                for i in range(n)
            )
            total += best
        return total / len(pts)

    @classmethod
    def _simplify_closed_polygon(cls, pts: list[StrokePoint], epsilon: float) -> list[StrokePoint]:
        simp = list(cls._rdp(pts, epsilon))
        if len(simp) >= 2 and math.hypot(simp[0].x - simp[-1].x, simp[0].y - simp[-1].y) < epsilon * 1.4:
            simp.pop()
        changed = True
        while changed and len(simp) > 3:
            changed = False
            n = len(simp)
            for i in range(n):
                prev_p = simp[(i - 1) % n]
                curr_p = simp[i]
                next_p = simp[(i + 1) % n]
                if point_to_segment_distance(curr_p.x, curr_p.y, prev_p.x, prev_p.y, next_p.x, next_p.y) < epsilon * 0.65:
                    simp.pop(i)
                    changed = True
                    break
        return simp

    @classmethod
    def _rdp(cls, pts: list[StrokePoint], epsilon: float) -> list[StrokePoint]:
        if len(pts) <= 2:
            return list(pts)
        first, last = pts[0], pts[-1]
        max_d = -1.0
        max_i = 0
        for i in range(1, len(pts) - 1):
            d = point_to_segment_distance(pts[i].x, pts[i].y, first.x, first.y, last.x, last.y)
            if d > max_d:
                max_d = d
                max_i = i
        if max_d > epsilon:
            left = cls._rdp(pts[: max_i + 1], epsilon)
            right = cls._rdp(pts[max_i:], epsilon)
            return left[:-1] + right
        return [first, last]


# ---------------------------------------------------------------------------
# StrokeGeometry (1:1 port of Android StrokeGeometry.kt)
# ---------------------------------------------------------------------------
class StrokeGeometry:
    @staticmethod
    def hit_test_stroke(stroke: VectorStroke, x: float, y: float, eraser_radius: float) -> bool:
        pts = stroke.points
        if not pts:
            return False
        threshold = eraser_radius + stroke.base_width * 0.5
        if len(pts) == 1:
            return math.hypot(pts[0].x - x, pts[0].y - y) <= threshold
        for i in range(1, len(pts)):
            if point_to_segment_distance(x, y, pts[i - 1].x, pts[i - 1].y, pts[i].x, pts[i].y) <= threshold:
                return True
        return False

    @staticmethod
    def erase_stroke_in_radius(
        stroke: VectorStroke, x: float, y: float, eraser_radius: float
    ) -> list[VectorStroke] | None:
        pts = stroke.points
        if not pts:
            return None
        radius = eraser_radius + stroke.base_width * 0.35
        any_removed = False
        chunks: list[list[StrokePoint]] = []
        current: list[StrokePoint] = []
        for pt in pts:
            if math.hypot(pt.x - x, pt.y - y) <= radius:
                any_removed = True
                if len(current) >= 2:
                    chunks.append(current)
                current = []
            else:
                current.append(pt)
        if len(current) >= 2:
            chunks.append(current)
        if not any_removed:
            return None
        if not chunks:
            return []
        return [
            VectorStroke(
                id=stroke.id if idx == 0 else str(uuid.uuid4()),
                tool=stroke.tool,
                color_argb=stroke.color_argb,
                base_width=stroke.base_width,
                opacity=stroke.opacity,
                points=chunk,
                is_auto_shape=stroke.is_auto_shape,
            )
            for idx, chunk in enumerate(chunks)
        ]

    @staticmethod
    def compute_page_content_bounds(page: NotePage, margin_pt: float = 36.0) -> SelectionBounds | None:
        left = math.inf
        top = math.inf
        right = -math.inf
        bottom = -math.inf

        for s in page.strokes:
            pad = s.base_width * 0.6
            for p in s.points:
                if p.x - pad < left:
                    left = p.x - pad
                if p.y - pad < top:
                    top = p.y - pad
                if p.x + pad > right:
                    right = p.x + pad
                if p.y + pad > bottom:
                    bottom = p.y + pad

        for tb in page.text_boxes:
            lines = max(1, len(tb.text.splitlines()))
            h = lines * tb.font_size_sp * 1.45
            left = min(left, tb.x)
            top = min(top, tb.y)
            right = max(right, tb.x + tb.width)
            bottom = max(bottom, tb.y + h)

        for img in page.images:
            left = min(left, img.x)
            top = min(top, img.y)
            right = max(right, img.x + img.width)
            bottom = max(bottom, img.y + img.height)

        if not math.isfinite(left) or not math.isfinite(top):
            return None
        return SelectionBounds(left - margin_pt, top - margin_pt, right + margin_pt, bottom + margin_pt)

    @staticmethod
    def compute_stroke_bounds(stroke: VectorStroke) -> SelectionBounds | None:
        pts = stroke.points
        if not pts:
            return None
        pad = stroke.base_width * 1.6 + 2.0
        xs = [p.x for p in pts]
        ys = [p.y for p in pts]
        return SelectionBounds(min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)

    @staticmethod
    def bounds_intersect(
        bounds: SelectionBounds,
        view_left: float,
        view_top: float,
        view_right: float,
        view_bottom: float,
    ) -> bool:
        return (
            bounds.right >= view_left
            and bounds.left <= view_right
            and bounds.bottom >= view_top
            and bounds.top <= view_bottom
        )

    @staticmethod
    def remap_ink_color_for_light_export(color_argb: int, tool: PenTool) -> int:
        if tool == PenTool.HIGHLIGHTER:
            return color_argb
        a = (color_argb >> 24) & 0xFF
        r = (color_argb >> 16) & 0xFF
        g = (color_argb >> 8) & 0xFF
        b = color_argb & 0xFF
        lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
        mx = max(r, g, b)
        mn = min(r, g, b)
        sat = 0.0 if mx == 0 else (mx - mn) / float(mx)
        if lum > 0.78 and sat < 0.30:
            return (a << 24) | 0x00102A43
        if lum > 0.80:
            dr = max(0, min(255, int(r * 0.55)))
            dg = max(0, min(255, int(g * 0.55)))
            db = max(0, min(255, int(b * 0.65)))
            return (a << 24) | (dr << 16) | (dg << 8) | db
        return color_argb


# ---------------------------------------------------------------------------
# LassoController (1:1 port of Android LassoController.kt)
# ---------------------------------------------------------------------------
class LassoController:
    @staticmethod
    def is_point_in_polygon(x: float, y: float, polygon: list[StrokePoint]) -> bool:
        n = len(polygon)
        if n < 3:
            return False
        inside = False
        j = n - 1
        for i in range(n):
            xi, yi = polygon[i].x, polygon[i].y
            xj, yj = polygon[j].x, polygon[j].y
            denom = (yj - yi) if (yj - yi) != 0.0 else 1e-6
            if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / denom + xi):
                inside = not inside
            j = i
        return inside

    @classmethod
    def select_by_polygon(cls, page: NotePage, polygon: list[StrokePoint]) -> LassoSelection:
        if len(polygon) < 3:
            return LassoSelection()
        sel_strokes: set[str] = set()
        for s in page.strokes:
            if not s.points:
                continue
            inside = sum(1 for pt in s.points if cls.is_point_in_polygon(pt.x, pt.y, polygon))
            if inside / len(s.points) >= 0.40:
                sel_strokes.add(s.id)

        sel_texts: set[str] = set()
        for tb in page.text_boxes:
            cx = tb.x + tb.width * 0.5
            cy = tb.y + tb.font_size_sp * 0.8
            if cls.is_point_in_polygon(cx, cy, polygon) or cls.is_point_in_polygon(tb.x, tb.y, polygon):
                sel_texts.add(tb.id)

        sel_imgs: set[str] = set()
        for img in page.images:
            if cls.is_point_in_polygon(img.x + img.width * 0.5, img.y + img.height * 0.5, polygon):
                sel_imgs.add(img.id)

        sel = LassoSelection(sel_strokes, sel_texts, sel_imgs)
        sel.bounds = cls.compute_bounds(page, sel)
        return sel

    @staticmethod
    def compute_bounds(page: NotePage, selection: LassoSelection) -> SelectionBounds | None:
        if selection.is_empty:
            return None
        left = math.inf
        top = math.inf
        right = -math.inf
        bottom = -math.inf
        for s in page.strokes:
            if s.id not in selection.stroke_ids:
                continue
            pad = s.base_width * 0.5
            for p in s.points:
                left = min(left, p.x - pad)
                top = min(top, p.y - pad)
                right = max(right, p.x + pad)
                bottom = max(bottom, p.y + pad)
        for tb in page.text_boxes:
            if tb.id not in selection.text_box_ids:
                continue
            est_h = max(1, len(tb.text.splitlines())) * tb.font_size_sp * 1.45
            left = min(left, tb.x)
            top = min(top, tb.y)
            right = max(right, tb.x + tb.width)
            bottom = max(bottom, tb.y + est_h)
        for img in page.images:
            if img.id not in selection.image_ids:
                continue
            left = min(left, img.x)
            top = min(top, img.y)
            right = max(right, img.x + img.width)
            bottom = max(bottom, img.y + img.height)
        if not math.isfinite(left) or not math.isfinite(top):
            return None
        return SelectionBounds(left, top, right, bottom)

    @classmethod
    def translate(
        cls, page: NotePage, selection: LassoSelection, dx: float, dy: float
    ) -> tuple[NotePage, LassoSelection]:
        if selection.is_empty or (dx == 0.0 and dy == 0.0):
            return page, selection
        updated = page.clone()
        for s in updated.strokes:
            if s.id in selection.stroke_ids:
                s.points = [StrokePoint(p.x + dx, p.y + dy, p.pressure, p.tilt, p.dt_ms) for p in s.points]
        for tb in updated.text_boxes:
            if tb.id in selection.text_box_ids:
                tb.x += dx
                tb.y += dy
        for img in updated.images:
            if img.id in selection.image_ids:
                img.x += dx
                img.y += dy
        new_sel = LassoSelection(
            set(selection.stroke_ids), set(selection.text_box_ids), set(selection.image_ids)
        )
        new_sel.bounds = cls.compute_bounds(updated, new_sel)
        return updated, new_sel

    @classmethod
    def scale(
        cls, page: NotePage, selection: LassoSelection, scale_factor: float
    ) -> tuple[NotePage, LassoSelection]:
        bounds = selection.bounds or cls.compute_bounds(page, selection)
        if bounds is None:
            return page, selection
        factor = max(0.25, min(4.0, float(scale_factor)))
        cx, cy = bounds.center_x, bounds.center_y
        updated = page.clone()
        for s in updated.strokes:
            if s.id in selection.stroke_ids:
                s.base_width = max(0.8, min(64.0, s.base_width * factor))
                s.points = [
                    StrokePoint(cx + (p.x - cx) * factor, cy + (p.y - cy) * factor, p.pressure, p.tilt, p.dt_ms)
                    for p in s.points
                ]
        for tb in updated.text_boxes:
            if tb.id in selection.text_box_ids:
                tb.x = cx + (tb.x - cx) * factor
                tb.y = cy + (tb.y - cy) * factor
                tb.width = max(48.0, tb.width * factor)
                tb.font_size_sp = max(8.0, min(72.0, tb.font_size_sp * factor))
        for img in updated.images:
            if img.id in selection.image_ids:
                img.x = cx + (img.x - cx) * factor
                img.y = cy + (img.y - cy) * factor
                img.width = max(32.0, img.width * factor)
                img.height = max(32.0, img.height * factor)
        new_sel = LassoSelection(
            set(selection.stroke_ids), set(selection.text_box_ids), set(selection.image_ids)
        )
        new_sel.bounds = cls.compute_bounds(updated, new_sel)
        return updated, new_sel

    @staticmethod
    def recolor(page: NotePage, selection: LassoSelection, new_color_argb: int) -> NotePage:
        if selection.is_empty:
            return page
        updated = page.clone()
        for s in updated.strokes:
            if s.id in selection.stroke_ids:
                s.color_argb = new_color_argb
        for tb in updated.text_boxes:
            if tb.id in selection.text_box_ids:
                tb.color_argb = new_color_argb
        return updated

    @classmethod
    def duplicate(
        cls, page: NotePage, selection: LassoSelection, offset_x: float = 24.0, offset_y: float = 24.0
    ) -> tuple[NotePage, LassoSelection]:
        if selection.is_empty:
            return page, selection
        updated = page.clone()
        new_s_ids: set[str] = set()
        new_t_ids: set[str] = set()
        new_i_ids: set[str] = set()
        for s in page.strokes:
            if s.id in selection.stroke_ids:
                cp = VectorStroke(
                    id=str(uuid.uuid4()),
                    tool=s.tool,
                    color_argb=s.color_argb,
                    base_width=s.base_width,
                    opacity=s.opacity,
                    points=[StrokePoint(p.x + offset_x, p.y + offset_y, p.pressure, p.tilt, p.dt_ms) for p in s.points],
                    is_auto_shape=s.is_auto_shape,
                )
                updated.strokes.append(cp)
                new_s_ids.add(cp.id)
        for tb in page.text_boxes:
            if tb.id in selection.text_box_ids:
                cp = CanvasTextBox(
                    id=str(uuid.uuid4()),
                    text=tb.text,
                    x=tb.x + offset_x,
                    y=tb.y + offset_y,
                    width=tb.width,
                    font_size_sp=tb.font_size_sp,
                    color_argb=tb.color_argb,
                    is_bold=tb.is_bold,
                )
                updated.text_boxes.append(cp)
                new_t_ids.add(cp.id)
        for img in page.images:
            if img.id in selection.image_ids:
                cp = CanvasImageItem(
                    id=str(uuid.uuid4()),
                    asset_sha256=img.asset_sha256,
                    local_rel_path=img.local_rel_path,
                    x=img.x + offset_x,
                    y=img.y + offset_y,
                    width=img.width,
                    height=img.height,
                    rotation_deg=img.rotation_deg,
                )
                updated.images.append(cp)
                new_i_ids.add(cp.id)
        new_sel = LassoSelection(new_s_ids, new_t_ids, new_i_ids)
        new_sel.bounds = cls.compute_bounds(updated, new_sel)
        return updated, new_sel

    @staticmethod
    def delete(page: NotePage, selection: LassoSelection) -> NotePage:
        if selection.is_empty:
            return page
        updated = page.clone()
        updated.strokes = [s for s in updated.strokes if s.id not in selection.stroke_ids]
        updated.text_boxes = [t for t in updated.text_boxes if t.id not in selection.text_box_ids]
        updated.images = [i for i in updated.images if i.id not in selection.image_ids]
        return updated

    @classmethod
    def extract_clipboard(
        cls,
        page: NotePage,
        selection: LassoSelection,
        *,
        source_note_id: str = "",
        source_page_index: int = -1,
        was_cut: bool = False,
    ) -> LassoClipboard | None:
        """Snapshot selected strokes, text boxes & images into a deep-copied vector clipboard."""
        if selection.is_empty:
            return None
        strokes = [
            VectorStroke(
                id=s.id,
                tool=s.tool,
                color_argb=s.color_argb,
                base_width=s.base_width,
                opacity=s.opacity,
                points=[StrokePoint(p.x, p.y, p.pressure, p.tilt, p.dt_ms) for p in s.points],
                is_auto_shape=s.is_auto_shape,
            )
            for s in page.strokes
            if s.id in selection.stroke_ids
        ]
        text_boxes = [
            CanvasTextBox(
                id=tb.id,
                text=tb.text,
                x=tb.x,
                y=tb.y,
                width=tb.width,
                font_size_sp=tb.font_size_sp,
                color_argb=tb.color_argb,
                is_bold=tb.is_bold,
            )
            for tb in page.text_boxes
            if tb.id in selection.text_box_ids
        ]
        images = [
            CanvasImageItem(
                id=im.id,
                asset_sha256=im.asset_sha256,
                local_rel_path=im.local_rel_path,
                x=im.x,
                y=im.y,
                width=im.width,
                height=im.height,
                rotation_deg=im.rotation_deg,
            )
            for im in page.images
            if im.id in selection.image_ids
        ]
        if not strokes and not text_boxes and not images:
            return None
        bounds = selection.bounds or cls.compute_bounds(page, selection)
        return LassoClipboard(
            strokes=strokes,
            text_boxes=text_boxes,
            images=images,
            bounds=bounds,
            source_note_id=source_note_id,
            source_page_index=source_page_index,
            was_cut=was_cut,
        )

    @classmethod
    def paste_clipboard(
        cls,
        page: NotePage,
        clipboard: LassoClipboard,
        *,
        page_mode: PageMode = PageMode.PAGED,
        target_note_id: str = "",
        target_page_index: int = -1,
        viewport_center: tuple[float, float] = (280.0, 320.0),
        same_page_offset: float = 24.0,
    ) -> tuple[NotePage, LassoSelection]:
        """Paste vector clipboard onto any page (same page, another page, or another note) with fresh UUIDs."""
        if clipboard.is_empty:
            return page, LassoSelection()

        same_page = (
            bool(target_note_id)
            and clipboard.source_note_id == target_note_id
            and clipboard.source_page_index == target_page_index
        )
        dx, dy = 0.0, 0.0
        b = clipboard.bounds
        if b is not None:
            if page_mode == PageMode.INFINITE:
                if same_page and not clipboard.was_cut:
                    dx = same_page_offset
                    dy = same_page_offset
                else:
                    dx = float(viewport_center[0]) - b.center_x
                    dy = float(viewport_center[1]) - b.center_y
            else:
                if same_page and not clipboard.was_cut:
                    dx = same_page_offset
                    dy = same_page_offset
                # Clamp cleanly inside destination page bounds so cross-size pastes never vanish off-page
                margin = 12.0
                pw = max(60.0, float(page.width_pt))
                ph = max(60.0, float(page.height_pt))
                if b.right + dx > pw - margin:
                    dx -= (b.right + dx) - (pw - margin)
                if b.left + dx < margin:
                    dx += margin - (b.left + dx)
                if b.bottom + dy > ph - margin:
                    dy -= (b.bottom + dy) - (ph - margin)
                if b.top + dy < margin:
                    dy += margin - (b.top + dy)

        updated = page.clone()
        new_s_ids: set[str] = set()
        new_t_ids: set[str] = set()
        new_i_ids: set[str] = set()

        for s in clipboard.strokes:
            cp = VectorStroke(
                id=str(uuid.uuid4()),
                tool=s.tool,
                color_argb=s.color_argb,
                base_width=s.base_width,
                opacity=s.opacity,
                points=[StrokePoint(p.x + dx, p.y + dy, p.pressure, p.tilt, p.dt_ms) for p in s.points],
                is_auto_shape=s.is_auto_shape,
            )
            updated.strokes.append(cp)
            new_s_ids.add(cp.id)

        for tb in clipboard.text_boxes:
            cp = CanvasTextBox(
                id=str(uuid.uuid4()),
                text=tb.text,
                x=tb.x + dx,
                y=tb.y + dy,
                width=tb.width,
                font_size_sp=tb.font_size_sp,
                color_argb=tb.color_argb,
                is_bold=tb.is_bold,
            )
            updated.text_boxes.append(cp)
            new_t_ids.add(cp.id)

        for im in clipboard.images:
            cp = CanvasImageItem(
                id=str(uuid.uuid4()),
                asset_sha256=im.asset_sha256,
                local_rel_path=im.local_rel_path,
                x=im.x + dx,
                y=im.y + dy,
                width=im.width,
                height=im.height,
                rotation_deg=im.rotation_deg,
            )
            updated.images.append(cp)
            new_i_ids.add(cp.id)

        new_sel = LassoSelection(new_s_ids, new_t_ids, new_i_ids)
        new_sel.bounds = cls.compute_bounds(updated, new_sel)
        return updated, new_sel


@dataclass
class LassoClipboard:
    """In-memory vector clipboard supporting Cut/Copy/Paste across pages and across notes."""

    strokes: list[VectorStroke] = field(default_factory=list)
    text_boxes: list[CanvasTextBox] = field(default_factory=list)
    images: list[CanvasImageItem] = field(default_factory=list)
    bounds: SelectionBounds | None = None
    source_note_id: str = ""
    source_page_index: int = -1
    was_cut: bool = False

    @property
    def is_empty(self) -> bool:
        return not (self.strokes or self.text_boxes or self.images)

    @property
    def item_count(self) -> int:
        return len(self.strokes) + len(self.text_boxes) + len(self.images)


# ---------------------------------------------------------------------------
# UndoRedoManager (1:1 port of Android UndoRedoManager.kt)
# ---------------------------------------------------------------------------
class UndoRedoManager:
    def __init__(self, max_history: int = 200) -> None:
        self._max_history = max_history
        self._undo: deque[NotePage] = deque()
        self._redo: deque[NotePage] = deque()

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def record_before_change(self, previous_page: NotePage) -> None:
        self._undo.append(previous_page.clone())
        while len(self._undo) > self._max_history:
            self._undo.popleft()
        self._redo.clear()

    def undo(self, current_page: NotePage) -> NotePage | None:
        if not self._undo:
            return None
        prev = self._undo.pop()
        self._redo.append(current_page.clone())
        return prev

    def redo(self, current_page: NotePage) -> NotePage | None:
        if not self._redo:
            return None
        nxt = self._redo.pop()
        self._undo.append(current_page.clone())
        return nxt

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()
