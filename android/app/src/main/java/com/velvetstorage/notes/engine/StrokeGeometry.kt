package com.velvetstorage.notes.engine

import com.velvetstorage.notes.data.model.NotePage
import com.velvetstorage.notes.data.model.PenTool
import com.velvetstorage.notes.data.model.StrokePoint
import com.velvetstorage.notes.data.model.VectorStroke
import java.util.UUID
import kotlin.math.hypot
import kotlin.math.max

/**
 * Pure Kotlin stroke geometry utilities:
 * - Stroke Eraser hit-testing
 * - Vector Area Eraser (splits strokes cleanly around erased radius while keeping vector editability)
 * - Midnight-paper to Light-PDF automatic ink contrast remapping
 * - Infinite canvas content bounding box computation
 */
object StrokeGeometry {

    fun hitTestStroke(stroke: VectorStroke, x: Float, y: Float, eraserRadius: Float): Boolean {
        val pts = stroke.points
        if (pts.isEmpty()) return false
        val threshold = eraserRadius + stroke.baseWidth * 0.5f
        if (pts.size == 1) {
            return hypot(pts[0].x - x, pts[0].y - y) <= threshold
        }
        for (i in 1 until pts.size) {
            val d = ShapeRecognizer.pointToSegmentDistance(
                x, y,
                pts[i - 1].x, pts[i - 1].y,
                pts[i].x, pts[i].y,
            )
            if (d <= threshold) return true
        }
        return false
    }

    /**
     * Removes any stroke points within [eraserRadius] of `(x, y)` and returns 0, 1, or more
     * surviving vector sub-strokes. Returns `null` if the stroke was unaffected.
     */
    fun eraseStrokeInRadius(
        stroke: VectorStroke,
        x: Float,
        y: Float,
        eraserRadius: Float,
    ): List<VectorStroke>? {
        val pts = stroke.points
        if (pts.isEmpty()) return null
        val radius = eraserRadius + stroke.baseWidth * 0.35f

        var anyRemoved = false
        val chunks = mutableListOf<MutableList<StrokePoint>>()
        var current = mutableListOf<StrokePoint>()

        for (pt in pts) {
            val inside = hypot(pt.x - x, pt.y - y) <= radius
            if (inside) {
                anyRemoved = true
                if (current.size >= 2) {
                    chunks.add(current)
                }
                current = mutableListOf()
            } else {
                current.add(pt)
            }
        }
        if (current.size >= 2) {
            chunks.add(current)
        }

        if (!anyRemoved) return null
        if (chunks.isEmpty()) return emptyList()

        return chunks.mapIndexed { idx, chunk ->
            stroke.copy(
                id = if (idx == 0) stroke.id else UUID.randomUUID().toString(),
                points = chunk,
            )
        }
    }

    /**
     * Computes the tight bounding box around all strokes, text boxes, and images on a page
     * (used for clean Infinite Canvas PDF export).
     */
    fun computePageContentBounds(page: NotePage, marginPt: Float = 36f): SelectionBounds? {
        var left = Float.POSITIVE_INFINITY
        var top = Float.POSITIVE_INFINITY
        var right = Float.NEGATIVE_INFINITY
        var bottom = Float.NEGATIVE_INFINITY

        for (stroke in page.strokes) {
            val pad = stroke.baseWidth * 0.6f
            for (p in stroke.points) {
                if (p.x - pad < left) left = p.x - pad
                if (p.y - pad < top) top = p.y - pad
                if (p.x + pad > right) right = p.x + pad
                if (p.y + pad > bottom) bottom = p.y + pad
            }
        }
        for (tb in page.textBoxes) {
            val lines = tb.text.lines().size.coerceAtLeast(1)
            val h = lines * tb.fontSizeSp * 1.45f
            if (tb.x < left) left = tb.x
            if (tb.y < top) top = tb.y
            if (tb.x + tb.width > right) right = tb.x + tb.width
            if (tb.y + h > bottom) bottom = tb.y + h
        }
        for (img in page.images) {
            if (img.x < left) left = img.x
            if (img.y < top) top = img.y
            if (img.x + img.width > right) right = img.x + img.width
            if (img.y + img.height > bottom) bottom = img.y + img.height
        }

        if (!left.isFinite() || !top.isFinite()) return null
        return SelectionBounds(
            left = left - marginPt,
            top = top - marginPt,
            right = right + marginPt,
            bottom = bottom + marginPt,
        )
    }

    fun computeStrokeBounds(stroke: VectorStroke): SelectionBounds? {
        val pts = stroke.points
        if (pts.isEmpty()) return null
        val pad = stroke.baseWidth * 1.6f + 2f
        var left = Float.POSITIVE_INFINITY
        var top = Float.POSITIVE_INFINITY
        var right = Float.NEGATIVE_INFINITY
        var bottom = Float.NEGATIVE_INFINITY
        for (p in pts) {
            if (p.x < left) left = p.x
            if (p.y < top) top = p.y
            if (p.x > right) right = p.x
            if (p.y > bottom) bottom = p.y
        }
        return SelectionBounds(left - pad, top - pad, right + pad, bottom + pad)
    }

    fun boundsIntersect(
        bounds: SelectionBounds,
        viewLeft: Float,
        viewTop: Float,
        viewRight: Float,
        viewBottom: Float,
    ): Boolean {
        return bounds.right >= viewLeft &&
            bounds.left <= viewRight &&
            bounds.bottom >= viewTop &&
            bounds.top <= viewBottom
    }

    /**
     * When a user writes on Midnight Dark paper using white/ice-cyan ink and exports to a
     * light printable PDF, remaps very bright near-white ink to crisp dark navy so it stays readable.
     */
    fun remapInkColorForLightExport(colorArgb: Int, tool: PenTool): Int {
        if (tool == PenTool.HIGHLIGHTER) return colorArgb
        val a = (colorArgb ushr 24) and 0xFF
        val r = (colorArgb ushr 16) and 0xFF
        val g = (colorArgb ushr 8) and 0xFF
        val b = colorArgb and 0xFF
        val luminance = (0.299f * r + 0.587f * g + 0.114f * b) / 255f
        val maxC = max(r, max(g, b))
        val minC = minOf(r, minOf(g, b))
        val saturation = if (maxC == 0) 0f else (maxC - minC).toFloat() / maxC.toFloat()

        // Near-white or very light low-saturation ink -> deep navy ink
        if (luminance > 0.78f && saturation < 0.30f) {
            return (a shl 24) or 0x00102A43
        }
        // Very bright cyan/yellow ink on dark paper -> darken slightly for crisp white-paper contrast
        if (luminance > 0.80f) {
            val dr = (r * 0.55f).toInt().coerceIn(0, 255)
            val dg = (g * 0.55f).toInt().coerceIn(0, 255)
            val db = (b * 0.65f).toInt().coerceIn(0, 255)
            return (a shl 24) or (dr shl 16) or (dg shl 8) or db
        }
        return colorArgb
    }
}
