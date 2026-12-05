# -*- coding: utf-8 -*-
"""Spring-physics animation engine and idle-stopping 60 FPS FrameTicker for Velvet Storage.

Inspired by Morgana Companion's fluid motion system:
  * Interruptible damped springs preserve position & velocity when reversed mid-motion.
  * Sub-stepped semi-implicit Euler integration keeps behavior frame-rate independent.
  * `FrameTicker` automatically stops its `QTimer` as soon as `on_frame(dt)` returns False,
    guaranteeing 0% CPU usage when the UI is at rest.
"""
from __future__ import annotations

import logging
import math
import time

from PyQt6.QtCore import QObject, Qt, QTimer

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
        stiffness: float = 260.0,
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
        steps = max(1, int(math.ceil(dt * 120.0)))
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
    """~60 FPS timer that runs strictly on demand and stops itself at rest."""

    def __init__(self, on_frame, parent: QObject | None = None, interval_ms: int = 16) -> None:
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
