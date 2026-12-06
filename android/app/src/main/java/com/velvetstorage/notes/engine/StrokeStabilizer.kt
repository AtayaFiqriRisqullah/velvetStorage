package com.velvetstorage.notes.engine

import com.velvetstorage.notes.data.model.StrokePoint
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

/**
 * Velocity-adaptive real-time stylus stabilizer (inspired by One-Euro / Clip Studio Paint
 * stabilization) that removes micro-tremor during slow handwriting while keeping fast
 * strokes responsive and preserving sharp letter corners (`M`, `W`, `7`, arrowheads).
 *
 * [level] ranges from `0.0f` (Off / raw input) to `1.0f` (Maximum calligraphy smoothing).
 */
class StrokeStabilizer {

    private var hasState = false
    private var filteredX = 0f
    private var filteredY = 0f
    private var filteredPressure = 0.5f
    private var lastRawX = 0f
    private var lastRawY = 0f

    fun reset() {
        hasState = false
    }

    fun start(firstPoint: StrokePoint): StrokePoint {
        hasState = true
        filteredX = firstPoint.x
        filteredY = firstPoint.y
        filteredPressure = firstPoint.pressure
        lastRawX = firstPoint.x
        lastRawY = firstPoint.y
        return firstPoint
    }

    fun filter(raw: StrokePoint, level: Float): StrokePoint {
        val clampedLevel = level.coerceIn(0f, 1f)
        if (!hasState) return start(raw)
        if (clampedLevel <= 0.01f) {
            filteredX = raw.x
            filteredY = raw.y
            filteredPressure = raw.pressure
            lastRawX = raw.x
            lastRawY = raw.y
            return raw
        }

        val dxRaw = raw.x - lastRawX
        val dyRaw = raw.y - lastRawY
        val dt = raw.dtMs.coerceIn(4, 60).toFloat()
        val speed = hypot(dxRaw, dyRaw) / dt // world pt per ms

        // Base smoothing alpha drops as stabilizer level rises (0.92 at low -> 0.16 at max),
        // then dynamically boosts when moving fast so the ink never feels sluggish!
        val minAlpha = 0.88f - clampedLevel * 0.72f
        val velocityBoost = (speed * (0.26f - clampedLevel * 0.12f)).coerceIn(0f, 0.52f)
        val lagDist = hypot(raw.x - filteredX, raw.y - filteredY)
        val leashBoost = if (lagDist > 18f) ((lagDist - 18f) * 0.018f).coerceIn(0f, 0.35f) else 0f
        val alpha = (minAlpha + velocityBoost + leashBoost).coerceIn(0.14f, 0.96f)

        filteredX += (raw.x - filteredX) * alpha
        filteredY += (raw.y - filteredY) * alpha
        // Gentle pressure smoothing keeps Fountain Pen & Pencil width silky
        val pAlpha = (0.35f + (1f - clampedLevel) * 0.45f).coerceIn(0.25f, 0.85f)
        filteredPressure += (raw.pressure - filteredPressure) * pAlpha

        lastRawX = raw.x
        lastRawY = raw.y

        return raw.copy(
            x = filteredX,
            y = filteredY,
            pressure = filteredPressure,
        )
    }

    /**
     * Smoothly closes any remaining spring gap between the last filtered point and the
     * actual stylus lift-off position, then runs a corner-preserving post-polish pass
     * on the finished stroke.
     */
    fun finish(points: List<StrokePoint>, level: Float): List<StrokePoint> {
        val clampedLevel = level.coerceIn(0f, 1f)
        if (!hasState || points.size < 3 || clampedLevel <= 0.01f) {
            reset()
            return points
        }

        val out = points.toMutableList()
        val last = out.last()
        val gap = hypot(lastRawX - last.x, lastRawY - last.y)
        // Gently pull the stroke tail toward the true lift point without creating a sudden hook
        if (gap in 1.5f..28f) {
            val steps = min(3, max(1, (gap / 5f).toInt()))
            for (s in 1..steps) {
                val t = (s.toFloat() / steps) * (0.65f + (1f - clampedLevel) * 0.35f)
                out.add(
                    last.copy(
                        x = last.x + (lastRawX - last.x) * t,
                        y = last.y + (lastRawY - last.y) * t,
                        dtMs = 6,
                    )
                )
            }
        }
        reset()
        return smoothCommittedPoints(out, clampedLevel)
    }

    companion object {
        /**
         * Corner-preserving Laplacian post-smoothing: keeps endpoints fixed and avoids
         * rounding sharp letter corners (cos(angle) < 0.35, i.e. turns sharper than ~70°).
         */
        fun smoothCommittedPoints(points: List<StrokePoint>, level: Float): List<StrokePoint> {
            val clamped = level.coerceIn(0f, 1f)
            if (points.size < 4 || clamped <= 0.01f) return points

            val passes = if (clamped >= 0.65f) 2 else 1
            val weight = (0.18f + clamped * 0.30f).coerceIn(0.15f, 0.48f)
            var current = points

            repeat(passes) {
                val next = ArrayList<StrokePoint>(current.size)
                next.add(current.first())
                for (i in 1 until current.lastIndex) {
                    val prev = current[i - 1]
                    val curr = current[i]
                    val nxt = current[i + 1]

                    val v1x = curr.x - prev.x
                    val v1y = curr.y - prev.y
                    val v2x = nxt.x - curr.x
                    val v2y = nxt.y - curr.y
                    val l1 = hypot(v1x, v1y)
                    val l2 = hypot(v2x, v2y)

                    if (l1 < 0.01f || l2 < 0.01f) {
                        next.add(curr)
                        continue
                    }

                    // Dot product of unit tangents: ~1.0 means straight/gentle curve, <= 0.35 means sharp corner
                    val cosTurn = ((v1x * v2x) + (v1y * v2y)) / (l1 * l2)
                    if (cosTurn < 0.35f) {
                        // Preserve sharp corner cleanly!
                        next.add(curr)
                    } else {
                        val avgX = (prev.x + nxt.x) * 0.5f
                        val avgY = (prev.y + nxt.y) * 0.5f
                        next.add(
                            curr.copy(
                                x = curr.x + (avgX - curr.x) * weight,
                                y = curr.y + (avgY - curr.y) * weight,
                            )
                        )
                    }
                }
                next.add(current.last())
                current = next
            }
            return current
        }
    }
}
