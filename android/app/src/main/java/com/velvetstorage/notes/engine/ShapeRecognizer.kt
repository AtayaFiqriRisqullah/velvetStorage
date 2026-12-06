package com.velvetstorage.notes.engine

import com.velvetstorage.notes.data.model.StrokePoint
import com.velvetstorage.notes.data.model.VectorStroke
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt

enum class RecognizedShapeType {
    LINE,
    ARROW,
    CIRCLE,
    ELLIPSE,
    RECTANGLE,
    TRIANGLE,
}

data class RecognizedShape(
    val type: RecognizedShapeType,
    val points: List<StrokePoint>,
    val confidence: Float,
)

/**
 * Pure Kotlin geometric shape recognizer for Hold-to-Snap (~400ms stylus dwell).
 * Detects straight lines, arrows, circles/ellipses, rectangles, and triangles —
 * essential for CS diagrams (graphs, trees, flowcharts, ERD, network topologies).
 */
object ShapeRecognizer {

    fun recognize(rawPoints: List<StrokePoint>): RecognizedShape? {
        if (rawPoints.size < 4) return null

        val resampled = resampleByDistance(rawPoints, step = 4f)
        if (resampled.size < 3) return null

        val totalLen = pathLength(resampled)
        if (totalLen < 24f) return null

        var minX = Float.POSITIVE_INFINITY
        var maxX = Float.NEGATIVE_INFINITY
        var minY = Float.POSITIVE_INFINITY
        var maxY = Float.NEGATIVE_INFINITY
        for (p in resampled) {
            if (p.x < minX) minX = p.x
            if (p.x > maxX) maxX = p.x
            if (p.y < minY) minY = p.y
            if (p.y > maxY) maxY = p.y
        }
        val bboxW = (maxX - minX).coerceAtLeast(1f)
        val bboxH = (maxY - minY).coerceAtLeast(1f)
        val diag = hypot(bboxW, bboxH)
        if (diag < 20f) return null

        val start = resampled.first()
        val end = resampled.last()
        val endGap = hypot(end.x - start.x, end.y - start.y)
        val avgPressure = rawPoints.map { it.pressure }.average().toFloat().coerceIn(0.35f, 1.0f)

        // 1. Open strokes -> Straight Line or Arrow
        val isClosed = endGap <= max(diag * 0.28f, 28f) && totalLen >= diag * 1.8f
        if (!isClosed) {
            // Check straight line first
            val maxLineDev = maxPerpendicularDeviation(resampled, start, end)
            val straightRatio = endGap / totalLen
            if (straightRatio >= 0.86f && maxLineDev <= max(diag * 0.09f, 10f)) {
                val snappedEnd = snapCardinalAngle(start, end)
                return RecognizedShape(
                    type = RecognizedShapeType.LINE,
                    points = generateLinePoints(start, snappedEnd, avgPressure),
                    confidence = (1f - maxLineDev / diag).coerceIn(0.75f, 0.99f),
                )
            }

            // Check Arrow: main shaft is straight for the first ~65-85% followed by a sharp backtrack/barbs
            val arrow = tryRecognizeArrow(resampled, diag, avgPressure)
            if (arrow != null) return arrow

            return null
        }

        // 2. Closed strokes -> Compare Circle/Ellipse vs Polygon (Triangle / Rectangle)
        val cx = (minX + maxX) * 0.5f
        val cy = (minY + maxY) * 0.5f
        val rx = (bboxW * 0.5f).coerceAtLeast(6f)
        val ry = (bboxH * 0.5f).coerceAtLeast(6f)

        // Normalized radial error to fitted axis-aligned ellipse
        var sumRadErr = 0f
        var maxRadErr = 0f
        for (p in resampled) {
            val nx = (p.x - cx) / rx
            val ny = (p.y - cy) / ry
            val r = hypot(nx, ny)
            val err = abs(r - 1f)
            sumRadErr += err
            if (err > maxRadErr) maxRadErr = err
        }
        val meanRadErr = sumRadErr / resampled.size

        // Ramer-Douglas-Peucker simplification for polygon corners
        val closedLoop = resampled + resampled.first()
        val simplified = simplifyClosedPolygon(closedLoop, epsilon = max(diag * 0.065f, 9f))

        // Check Rectangle / Square (4 corners with near-90° angles or low rectangular border error)
        val rectError = rectangularBorderError(resampled, minX, minY, maxX, maxY)
        if ((simplified.size == 4 || simplified.size == 5) && rectError <= 0.14f && rectError < meanRadErr * 0.95f) {
            val aspect = bboxW / bboxH
            val finalMinX: Float
            val finalMaxX: Float
            val finalMinY: Float
            val finalMaxY: Float
            if (aspect in 0.88f..1.14f) {
                val half = ((bboxW + bboxH) * 0.25f)
                finalMinX = cx - half
                finalMaxX = cx + half
                finalMinY = cy - half
                finalMaxY = cy + half
            } else {
                finalMinX = minX
                finalMaxX = maxX
                finalMinY = minY
                finalMaxY = maxY
            }
            return RecognizedShape(
                type = RecognizedShapeType.RECTANGLE,
                points = generateRectanglePoints(finalMinX, finalMinY, finalMaxX, finalMaxY, avgPressure),
                confidence = (1f - rectError).coerceIn(0.75f, 0.98f),
            )
        }

        // Check Triangle (3 distinct corners)
        if (simplified.size == 3) {
            val triErr = polygonEdgeError(resampled, simplified) / diag
            if (triErr <= 0.08f && triErr < meanRadErr) {
                return RecognizedShape(
                    type = RecognizedShapeType.TRIANGLE,
                    points = generatePolygonPoints(simplified, avgPressure),
                    confidence = (1f - triErr * 4f).coerceIn(0.72f, 0.97f),
                )
            }
        }

        // Check Circle / Ellipse
        if (meanRadErr <= 0.18f && maxRadErr <= 0.36f) {
            val aspect = rx / ry
            return if (aspect in 0.82f..1.22f) {
                val r = (rx + ry) * 0.5f
                RecognizedShape(
                    type = RecognizedShapeType.CIRCLE,
                    points = generateEllipsePoints(cx, cy, r, r, avgPressure),
                    confidence = (1f - meanRadErr * 2f).coerceIn(0.75f, 0.99f),
                )
            } else {
                RecognizedShape(
                    type = RecognizedShapeType.ELLIPSE,
                    points = generateEllipsePoints(cx, cy, rx, ry, avgPressure),
                    confidence = (1f - meanRadErr * 2f).coerceIn(0.72f, 0.97f),
                )
            }
        }

        // Fallback check for slightly noisy 4-sided rectangle or 3-sided triangle
        if (rectError <= 0.18f) {
            return RecognizedShape(
                type = RecognizedShapeType.RECTANGLE,
                points = generateRectanglePoints(minX, minY, maxX, maxY, avgPressure),
                confidence = 0.72f,
            )
        }
        if (simplified.size == 3) {
            val triErr = polygonEdgeError(resampled, simplified) / diag
            if (triErr <= 0.12f) {
                return RecognizedShape(
                    type = RecognizedShapeType.TRIANGLE,
                    points = generatePolygonPoints(simplified, avgPressure),
                    confidence = 0.70f,
                )
            }
        }

        return null
    }

    fun snapStroke(stroke: VectorStroke): VectorStroke? {
        val recognized = recognize(stroke.points) ?: return null
        return stroke.copy(
            points = recognized.points,
            isAutoShape = true,
        )
    }

    /**
     * Snaps nearly-horizontal or nearly-vertical lines cleanly to 0°/90°/45° when within 6°.
     */
    private fun snapCardinalAngle(start: StrokePoint, end: StrokePoint): StrokePoint {
        val dx = end.x - start.x
        val dy = end.y - start.y
        val len = hypot(dx, dy)
        if (len < 1f) return end
        val angleDeg = Math.toDegrees(atan2(dy.toDouble(), dx.toDouble()))
        val cardinals = listOf(-180.0, -135.0, -90.0, -45.0, 0.0, 45.0, 90.0, 135.0, 180.0)
        for (target in cardinals) {
            if (abs(angleDeg - target) <= 5.5) {
                val rad = Math.toRadians(target)
                return end.copy(
                    x = start.x + (cos(rad) * len).toFloat(),
                    y = start.y + (sin(rad) * len).toFloat(),
                )
            }
        }
        return end
    }

    private fun tryRecognizeArrow(
        pts: List<StrokePoint>,
        diag: Float,
        pressure: Float,
    ): RecognizedShape? {
        if (pts.size < 8) return null
        val start = pts.first()

        // Find the farthest point from start (the arrow tip!)
        var tipIdx = 0
        var maxDist = 0f
        for (i in pts.indices) {
            val d = hypot(pts[i].x - start.x, pts[i].y - start.y)
            if (d > maxDist) {
                maxDist = d
                tipIdx = i
            }
        }
        // Tip must be past 55% of the stroke and leave a visible barb tail after it
        if (tipIdx < pts.size * 0.50 || tipIdx > pts.size * 0.90 || maxDist < 30f) return null

        val shaft = pts.subList(0, tipIdx + 1)
        val tail = pts.subList(tipIdx, pts.size)
        val tip = pts[tipIdx]

        val shaftLen = pathLength(shaft)
        val shaftStraight = maxDist / shaftLen.coerceAtLeast(1f)
        val shaftDev = maxPerpendicularDeviation(shaft, start, tip)
        if (shaftStraight < 0.84f || shaftDev > max(diag * 0.10f, 12f)) return null

        val tailLen = pathLength(tail)
        if (tailLen < max(maxDist * 0.08f, 10f) || tailLen > maxDist * 0.85f) return null

        // Tail should fold back toward start (acute angle with reverse shaft vector)
        val shaftDirX = (tip.x - start.x) / maxDist
        val shaftDirY = (tip.y - start.y) / maxDist
        val tailEnd = tail.last()
        val tailVecX = tailEnd.x - tip.x
        val tailVecY = tailEnd.y - tip.y
        val tailDist = hypot(tailVecX, tailVecY).coerceAtLeast(1f)
        val dot = (tailVecX * shaftDirX + tailVecY * shaftDirY) / tailDist
        if (dot > -0.15f) return null // must head backward from the tip

        val snappedTip = snapCardinalAngle(start, tip)
        return RecognizedShape(
            type = RecognizedShapeType.ARROW,
            points = generateArrowPoints(start, snappedTip, pressure),
            confidence = 0.86f,
        )
    }

    private fun generateLinePoints(a: StrokePoint, b: StrokePoint, pressure: Float): List<StrokePoint> {
        val steps = max(8, (hypot(b.x - a.x, b.y - a.y) / 12f).toInt())
        return (0..steps).map { i ->
            val t = i.toFloat() / steps
            StrokePoint(
                x = a.x + (b.x - a.x) * t,
                y = a.y + (b.y - a.y) * t,
                pressure = pressure,
            )
        }
    }

    private fun generateArrowPoints(start: StrokePoint, tip: StrokePoint, pressure: Float): List<StrokePoint> {
        val dx = tip.x - start.x
        val dy = tip.y - start.y
        val len = hypot(dx, dy).coerceAtLeast(1f)
        val angle = atan2(dy.toDouble(), dx.toDouble())
        val headLen = (len * 0.18f).coerceIn(14f, 34f)
        val spread = Math.toRadians(28.0)

        val barb1 = StrokePoint(
            x = tip.x - (cos(angle - spread) * headLen).toFloat(),
            y = tip.y - (sin(angle - spread) * headLen).toFloat(),
            pressure = pressure,
        )
        val barb2 = StrokePoint(
            x = tip.x - (cos(angle + spread) * headLen).toFloat(),
            y = tip.y - (sin(angle + spread) * headLen).toFloat(),
            pressure = pressure,
        )

        val out = mutableListOf<StrokePoint>()
        out.addAll(generateLinePoints(start, tip, pressure))
        out.addAll(generateLinePoints(tip, barb1, pressure).drop(1))
        out.addAll(generateLinePoints(barb1, tip, pressure).drop(1))
        out.addAll(generateLinePoints(tip, barb2, pressure).drop(1))
        return out
    }

    private fun generateEllipsePoints(
        cx: Float,
        cy: Float,
        rx: Float,
        ry: Float,
        pressure: Float,
    ): List<StrokePoint> {
        val segments = 64
        return (0..segments).map { i ->
            val theta = (2.0 * PI * i) / segments
            StrokePoint(
                x = cx + (cos(theta) * rx).toFloat(),
                y = cy + (sin(theta) * ry).toFloat(),
                pressure = pressure,
            )
        }
    }

    private fun generateRectanglePoints(
        minX: Float,
        minY: Float,
        maxX: Float,
        maxY: Float,
        pressure: Float,
    ): List<StrokePoint> {
        val corners = listOf(
            StrokePoint(minX, minY, pressure),
            StrokePoint(maxX, minY, pressure),
            StrokePoint(maxX, maxY, pressure),
            StrokePoint(minX, maxY, pressure),
        )
        return generatePolygonPoints(corners, pressure)
    }

    private fun generatePolygonPoints(
        corners: List<StrokePoint>,
        pressure: Float,
    ): List<StrokePoint> {
        if (corners.size < 3) return corners
        val out = mutableListOf<StrokePoint>()
        for (i in corners.indices) {
            val a = corners[i]
            val b = corners[(i + 1) % corners.size]
            val seg = generateLinePoints(a, b, pressure)
            if (out.isEmpty()) out.addAll(seg) else out.addAll(seg.drop(1))
        }
        return out
    }

    private fun resampleByDistance(pts: List<StrokePoint>, step: Float): List<StrokePoint> {
        if (pts.size <= 2) return pts
        val out = mutableListOf(pts.first())
        var acc = 0f
        var prev = pts.first()
        for (i in 1 until pts.size) {
            val curr = pts[i]
            val d = hypot(curr.x - prev.x, curr.y - prev.y)
            acc += d
            if (acc >= step || i == pts.lastIndex) {
                out.add(curr)
                acc = 0f
            }
            prev = curr
        }
        return out
    }

    private fun pathLength(pts: List<StrokePoint>): Float {
        var total = 0f
        for (i in 1 until pts.size) {
            total += hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y)
        }
        return total
    }

    private fun maxPerpendicularDeviation(
        pts: List<StrokePoint>,
        a: StrokePoint,
        b: StrokePoint,
    ): Float {
        var maxD = 0f
        for (p in pts) {
            val d = pointToSegmentDistance(p.x, p.y, a.x, a.y, b.x, b.y)
            if (d > maxD) maxD = d
        }
        return maxD
    }

    private fun rectangularBorderError(
        pts: List<StrokePoint>,
        minX: Float,
        minY: Float,
        maxX: Float,
        maxY: Float,
    ): Float {
        val halfMinDim = min(maxX - minX, maxY - minY).coerceAtLeast(1f) * 0.5f
        var sum = 0f
        for (p in pts) {
            val dLeft = abs(p.x - minX)
            val dRight = abs(maxX - p.x)
            val dTop = abs(p.y - minY)
            val dBottom = abs(maxY - p.y)
            val dEdge = min(min(dLeft, dRight), min(dTop, dBottom))
            sum += dEdge / halfMinDim
        }
        return sum / pts.size
    }

    private fun polygonEdgeError(pts: List<StrokePoint>, corners: List<StrokePoint>): Float {
        var sum = 0f
        for (p in pts) {
            var best = Float.POSITIVE_INFINITY
            for (i in corners.indices) {
                val a = corners[i]
                val b = corners[(i + 1) % corners.size]
                val d = pointToSegmentDistance(p.x, p.y, a.x, a.y, b.x, b.y)
                if (d < best) best = d
            }
            sum += best
        }
        return sum / pts.size
    }

    private fun simplifyClosedPolygon(pts: List<StrokePoint>, epsilon: Float): List<StrokePoint> {
        val simplified = rdp(pts, epsilon).toMutableList()
        if (simplified.size >= 2) {
            val first = simplified.first()
            val last = simplified.last()
            if (hypot(first.x - last.x, first.y - last.y) < epsilon * 1.4f) {
                simplified.removeAt(simplified.lastIndex)
            }
        }
        // Merge near-collinear consecutive vertices
        var changed = true
        while (changed && simplified.size > 3) {
            changed = false
            for (i in simplified.indices) {
                val prev = simplified[(i - 1 + simplified.size) % simplified.size]
                val curr = simplified[i]
                val next = simplified[(i + 1) % simplified.size]
                val dist = pointToSegmentDistance(curr.x, curr.y, prev.x, prev.y, next.x, next.y)
                if (dist < epsilon * 0.65f) {
                    simplified.removeAt(i)
                    changed = true
                    break
                }
            }
        }
        return simplified
    }

    private fun rdp(pts: List<StrokePoint>, epsilon: Float): List<StrokePoint> {
        if (pts.size <= 2) return pts
        val first = pts.first()
        val last = pts.last()
        var maxDist = -1f
        var maxIdx = 0
        for (i in 1 until pts.lastIndex) {
            val d = pointToSegmentDistance(pts[i].x, pts[i].y, first.x, first.y, last.x, last.y)
            if (d > maxDist) {
                maxDist = d
                maxIdx = i
            }
        }
        return if (maxDist > epsilon) {
            val left = rdp(pts.subList(0, maxIdx + 1), epsilon)
            val right = rdp(pts.subList(maxIdx, pts.size), epsilon)
            left.dropLast(1) + right
        } else {
            listOf(first, last)
        }
    }

    internal fun pointToSegmentDistance(
        px: Float,
        py: Float,
        ax: Float,
        ay: Float,
        bx: Float,
        by: Float,
    ): Float {
        val dx = bx - ax
        val dy = by - ay
        val lenSq = dx * dx + dy * dy
        if (lenSq < 1e-6f) return hypot(px - ax, py - ay)
        val t = (((px - ax) * dx + (py - ay) * dy) / lenSq).coerceIn(0f, 1f)
        val projX = ax + t * dx
        val projY = ay + t * dy
        return hypot(px - projX, py - projY)
    }
}
