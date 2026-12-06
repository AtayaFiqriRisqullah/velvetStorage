# -*- coding: utf-8 -*-
"""Spring-physics animation engine and idle-stopping 120Hz FrameTicker for Velvet Storage.

Inspired by Morgana Companion's fluid motion system:
  * Interruptible damped springs preserve position & velocity when reversed mid-motion.
  * Sub-stepped semi-implicit Euler integration keeps behavior frame-rate independent.
  * `FrameTicker` runs at ~120Hz (8ms PreciseTimer) on demand and automatically stops
    as soon as `on_frame(dt)` returns False — guaranteeing 0% CPU usage at rest.
  * `FluidTransitionOverlay` renders silky crossfade + subtle glide + Persona 3 Reload
    cyan glass sheen across `QStackedWidget` tab/view switches with zero layout thrash.
"""
from __future__ import annotations

import logging
import math
import time

from PyQt6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPixmap, QPolygonF
from PyQt6.QtWidgets import QStackedWidget, QWidget

log = logging.getLogger("velvet.motion")


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if x < lo else hi if x > hi else x


def critical_damping(stiffness: float) -> float:
    """Critically damped coefficient: reaches target fast with zero overshoot."""
    return 2.0 * math.sqrt(max(1.0, float(stiffness)))


class Spring:
    """1D damped spring with semi-implicit Euler sub-stepping."""

    __slots__ = ("value", "target", "velocity", "stiffness", "damping")

    def __init__(
        self,
        value: float = 0.0,
        stiffness: float = 320.0,
        damping: float | None = None,
    ) -> None:
        self.value = float(value)
        self.target = float(value)
        self.velocity = 0.0
        self.stiffness = float(stiffness)
        self.damping = critical_damping(self.stiffness) if damping is None else float(damping)

    def configure(self, stiffness: float, damping: float | None = None) -> None:
        self.stiffness = float(stiffness)
        self.damping = critical_damping(self.stiffness) if damping is None else float(damping)

    def snap(self, value: float) -> None:
        self.value = self.target = float(value)
        self.velocity = 0.0

    @property
    def at_rest(self) -> bool:
        return self.velocity == 0.0 and self.value == self.target

    def step(self, dt: float) -> bool:
        """Advance spring by `dt` seconds. Returns True while still moving."""
        if self.at_rest:
            return False
        steps = max(1, int(math.ceil(dt * 180.0)))
        h = dt / steps
        for _ in range(steps):
            accel = self.stiffness * (self.target - self.value) - self.damping * self.velocity
            self.velocity += accel * h
            self.value += self.velocity * h
        if abs(self.velocity) < 0.02 and abs(self.target - self.value) < 0.0015:
            self.value = self.target
            self.velocity = 0.0
            return False
        return True


class FrameTicker(QObject):
    """~120Hz timer that runs strictly on demand and stops itself at rest (0% idle CPU)."""

    def __init__(self, on_frame, parent: QObject | None = None, interval_ms: int = 8) -> None:
        super().__init__(parent)
        self._on_frame = on_frame
        self._last = 0.0
        self._interval = max(8, int(interval_ms))
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(self._interval)
        self._timer.timeout.connect(self._tick)

    @property
    def active(self) -> bool:
        return self._timer.isActive()

    def start(self) -> None:
        if not self._timer.isActive():
            self._last = time.perf_counter()
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        now = time.perf_counter()
        dt = min(max(0.001, now - self._last), 0.05)
        self._last = now
        try:
            keep = bool(self._on_frame(dt))
        except Exception:
            log.exception("Animation ticker stopped due to error")
            keep = False
        if not keep:
            self._timer.stop()


class FluidTransitionOverlay(QWidget):
    """Non-blocking 120Hz spring crossfade + glide overlay for `QStackedWidget`.

    Captures a snapshot of the outgoing page right before switching index, then
    smoothly fades and slides it out over the newly-revealed page with a subtle
    Persona 3 Reload electric-cyan glass razor sheen. Releases the snapshot and
    hides itself the instant the spring settles (0% CPU and 0 memory overhead at rest).
    """

    def __init__(self, stack: QStackedWidget) -> None:
        super().__init__(stack)
        self._stack = stack
        self._snapshot: QPixmap | None = None
        self._direction: int = 1
        self._progress = Spring(1.0, stiffness=380.0)
        self._ticker = FrameTicker(self._on_frame, self, interval_ms=8)

        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.hide()
        stack.installEventFilter(self)

    def switch_to(self, target_index: int, *, direction: int = 1) -> None:
        """Switch `QStackedWidget` to `target_index` with a smooth fluid glide."""
        count = self._stack.count()
        if target_index < 0 or target_index >= count:
            return
        cur_idx = self._stack.currentIndex()
        if cur_idx == target_index:
            return

        old_widget = self._stack.currentWidget()
        can_animate = (
            old_widget is not None
            and self._stack.isVisible()
            and self._stack.width() > 24
            and self._stack.height() > 24
        )
        snap: QPixmap | None = None
        if can_animate:
            try:
                snap = old_widget.grab()
                if snap.isNull():
                    snap = None
            except Exception:
                snap = None

        self._stack.setCurrentIndex(target_index)
        if snap is None:
            self._finish()
            return

        self._snapshot = snap
        self._direction = 1 if direction >= 0 else -1
        self._progress.snap(0.0)
        self._progress.target = 1.0
        self.setGeometry(self._stack.rect())
        self.show()
        self.raise_()
        self._ticker.start()
        self.update()

    @property
    def is_animating(self) -> bool:
        return self._ticker.active and self._snapshot is not None

    def _finish(self) -> None:
        self._ticker.stop()
        self._progress.snap(1.0)
        self._snapshot = None
        if self.isVisible():
            self.hide()

    def _on_frame(self, dt: float) -> bool:
        moving = self._progress.step(dt)
        if not moving or self._progress.value >= 0.992:
            self._finish()
            return False
        self.update()
        return True

    def eventFilter(self, obj: QObject | None, event: QEvent | None) -> bool:
        if obj is self._stack and event is not None and event.type() == QEvent.Type.Resize:
            if self.isVisible():
                self.setGeometry(self._stack.rect())
        return super().eventFilter(obj, event)

    def hideEvent(self, event) -> None:
        self._ticker.stop()
        self._snapshot = None
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:
        snap = self._snapshot
        if snap is None or snap.isNull():
            return
        t = clamp(self._progress.value, 0.0, 1.0)
        w = float(self.width())
        h = float(self.height())
        if w <= 1.0 or h <= 1.0:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        # Smoothly glide & fade out the previous page snapshot
        out_alpha = clamp((1.0 - t) ** 1.45, 0.0, 1.0)
        dx = -float(self._direction) * 28.0 * t
        if out_alpha > 0.01:
            painter.save()
            painter.setOpacity(out_alpha)
            painter.drawPixmap(QRectF(dx, 0.0, w, h), snap, QRectF(snap.rect()))
            painter.restore()

        # Subtle Persona 3 Reload diagonal electric-cyan glass razor sheen
        sheen_strength = math.sin(math.pi * t)
        if sheen_strength > 0.02:
            sweep_x = (-0.25 + 1.50 * t) * w if self._direction >= 0 else (1.25 - 1.50 * t) * w
            band_w = max(56.0, w * 0.14)
            skew = h * 0.18
            poly = QPolygonF([
                QPointF(sweep_x - band_w * 0.5 + skew, 0.0),
                QPointF(sweep_x + band_w * 0.5 + skew, 0.0),
                QPointF(sweep_x + band_w * 0.5 - skew, h),
                QPointF(sweep_x - band_w * 0.5 - skew, h),
            ])
            grad = QLinearGradient(sweep_x - band_w * 0.5, 0.0, sweep_x + band_w * 0.5, 0.0)
            a_peak = int(round(46 * sheen_strength))
            a_core = int(round(88 * sheen_strength))
            grad.setColorAt(0.0, QColor(22, 207, 251, 0))
            grad.setColorAt(0.45, QColor(22, 207, 251, a_peak))
            grad.setColorAt(0.55, QColor(119, 254, 252, a_core))
            grad.setColorAt(1.0, QColor(22, 207, 251, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(grad)
            painter.drawPolygon(poly)

        painter.end()

