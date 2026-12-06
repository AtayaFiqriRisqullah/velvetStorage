package com.velvetstorage.notes.engine

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Typeface
import android.text.Layout
import android.text.StaticLayout
import android.text.TextPaint
import com.velvetstorage.notes.data.model.CanvasImageItem
import com.velvetstorage.notes.data.model.CanvasTextBox
import com.velvetstorage.notes.data.model.NotePage
import com.velvetstorage.notes.data.model.PenTool
import com.velvetstorage.notes.data.model.StrokePoint
import com.velvetstorage.notes.data.model.VectorStroke
import java.io.File
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

/**
 * Lightweight per-View vector geometry cache storing bounding boxes (for 120fps viewport culling)
 * and pre-built Bézier [Path] instances for committed strokes so pure GPU vector rendering stays
 * razor-sharp and ultra-fast at every zoom level.
 */
class StrokeRenderCache {
    private data class CachedEntry(
        val pointCount: Int,
        val firstX: Float,
        val firstY: Float,
        val baseWidth: Float,
        val bounds: SelectionBounds,
        val smoothPath: Path?,
    )

    private val entries = HashMap<String, CachedEntry>(256)

    fun boundsFor(stroke: VectorStroke): SelectionBounds? {
        val pts = stroke.points
        if (pts.isEmpty()) return null
        val first = pts.first()
        val cached = entries[stroke.id]
        if (cached != null &&
            cached.pointCount == pts.size &&
            cached.firstX == first.x &&
            cached.firstY == first.y &&
            cached.baseWidth == stroke.baseWidth
        ) {
            return cached.bounds
        }
        val b = StrokeGeometry.computeStrokeBounds(stroke) ?: return null
        entries[stroke.id] = CachedEntry(
            pointCount = pts.size,
            firstX = first.x,
            firstY = first.y,
            baseWidth = stroke.baseWidth,
            bounds = b,
            smoothPath = null,
        )
        return b
    }

    fun smoothPathFor(stroke: VectorStroke): Path {
        val pts = stroke.points
        if (pts.isEmpty()) return Path()
        val first = pts.first()
        val cached = entries[stroke.id]
        if (cached != null &&
            cached.pointCount == pts.size &&
            cached.firstX == first.x &&
            cached.firstY == first.y &&
            cached.baseWidth == stroke.baseWidth &&
            cached.smoothPath != null
        ) {
            return cached.smoothPath
        }
        val path = BrushRenderer.buildSmoothPath(pts)
        val bounds = cached?.bounds ?: StrokeGeometry.computeStrokeBounds(stroke)
        if (bounds != null) {
            entries[stroke.id] = CachedEntry(
                pointCount = pts.size,
                firstX = first.x,
                firstY = first.y,
                baseWidth = stroke.baseWidth,
                bounds = bounds,
                smoothPath = path,
            )
        }
        return path
    }

    fun pruneTo(validIds: Set<String>) {
        if (entries.size > validIds.size + 64) {
            entries.keys.retainAll(validIds)
        }
    }

    fun clear() {
        entries.clear()
    }
}

/**
 * Renders vector strokes for all 4 Xiaomi-Notes-style ink tools (Ballpoint, Fountain,
 * Pencil, Highlighter), plus embedded whiteboard images and typed text boxes onto
 * any Android [Canvas] (live 120Hz GPU vector editor or PDF exporter).
 */
object BrushRenderer {

    fun drawPageContents(
        canvas: Canvas,
        page: NotePage,
        assetsDir: File?,
        bitmapResolver: ((CanvasImageItem) -> Bitmap?)? = null,
        remapDarkInkForLightPdf: Boolean = false,
        visibleWorldRect: RectF? = null,
        renderCache: StrokeRenderCache? = null,
    ) {
        // 1. Embedded photos / whiteboard captures underneath ink so user can annotate over photos
        for (img in page.images) {
            if (visibleWorldRect != null) {
                if (img.x + img.width < visibleWorldRect.left ||
                    img.x > visibleWorldRect.right ||
                    img.y + img.height < visibleWorldRect.top ||
                    img.y > visibleWorldRect.bottom
                ) continue
            }
            drawImageItem(canvas, img, assetsDir, bitmapResolver)
        }

        // 2. Highlighter underlay layer (semi-transparent, behind dark ink)
        for (stroke in page.strokes) {
            if (stroke.tool != PenTool.HIGHLIGHTER) continue
            if (!isStrokeVisible(stroke, visibleWorldRect, renderCache)) continue
            drawStroke(canvas, stroke, remapDarkInkForLightPdf, renderCache)
        }

        // 3. Opaque / semi-transparent ink tools (Ballpoint, Fountain, Pencil)
        for (stroke in page.strokes) {
            if (stroke.tool == PenTool.HIGHLIGHTER) continue
            if (!isStrokeVisible(stroke, visibleWorldRect, renderCache)) continue
            drawStroke(canvas, stroke, remapDarkInkForLightPdf, renderCache)
        }

        // 4. Typed text boxes
        for (tb in page.textBoxes) {
            if (visibleWorldRect != null) {
                val estH = tb.text.lines().size.coerceAtLeast(1) * tb.fontSizeSp * 1.6f + 16f
                if (tb.x + tb.width < visibleWorldRect.left ||
                    tb.x > visibleWorldRect.right ||
                    tb.y + estH < visibleWorldRect.top ||
                    tb.y > visibleWorldRect.bottom
                ) continue
            }
            drawTextBox(canvas, tb, remapDarkInkForLightPdf)
        }
    }

    private fun isStrokeVisible(
        stroke: VectorStroke,
        visibleWorldRect: RectF?,
        renderCache: StrokeRenderCache?,
    ): Boolean {
        if (visibleWorldRect == null) return true
        val bounds = renderCache?.boundsFor(stroke) ?: StrokeGeometry.computeStrokeBounds(stroke)
            ?: return false
        return StrokeGeometry.boundsIntersect(
            bounds = bounds,
            viewLeft = visibleWorldRect.left,
            viewTop = visibleWorldRect.top,
            viewRight = visibleWorldRect.right,
            viewBottom = visibleWorldRect.bottom,
        )
    }

    fun drawStroke(
        canvas: Canvas,
        stroke: VectorStroke,
        remapDarkInkForLightPdf: Boolean = false,
        renderCache: StrokeRenderCache? = null,
    ) {
        val pts = stroke.points
        if (pts.isEmpty()) return

        val effectiveColor = if (remapDarkInkForLightPdf) {
            StrokeGeometry.remapInkColorForLightExport(stroke.colorArgb, stroke.tool)
        } else {
            stroke.colorArgb
        }

        when (stroke.tool) {
            PenTool.HIGHLIGHTER -> drawHighlighter(canvas, stroke, effectiveColor, renderCache)
            PenTool.BALLPOINT -> drawBallpoint(canvas, stroke, effectiveColor, renderCache)
            PenTool.FOUNTAIN -> drawFountainPen(canvas, stroke, effectiveColor, renderCache)
            PenTool.PENCIL -> drawPencil(canvas, stroke, effectiveColor)
            PenTool.ERASER_STROKE, PenTool.ERASER_AREA -> Unit
        }
    }

    private fun drawHighlighter(
        canvas: Canvas,
        stroke: VectorStroke,
        colorArgb: Int,
        renderCache: StrokeRenderCache?,
    ) {
        val alphaInt = ((stroke.opacity.coerceIn(0.12f, 0.70f)) * 255f).toInt().coerceIn(32, 178)
        val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = colorArgb
            alpha = alphaInt
            style = Paint.Style.STROKE
            strokeWidth = stroke.baseWidth.coerceAtLeast(6f)
            strokeCap = Paint.Cap.SQUARE
            strokeJoin = Paint.Join.ROUND
        }
        val path = renderCache?.smoothPathFor(stroke) ?: buildSmoothPath(stroke.points)
        canvas.drawPath(path, paint)
    }

    private fun drawBallpoint(
        canvas: Canvas,
        stroke: VectorStroke,
        colorArgb: Int,
        renderCache: StrokeRenderCache?,
    ) {
        val pts = stroke.points
        val alphaInt = (stroke.opacity.coerceIn(0.08f, 1f) * 255f).toInt()
        val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = colorArgb
            alpha = alphaInt
            style = Paint.Style.STROKE
            strokeCap = Paint.Cap.ROUND
            strokeJoin = Paint.Join.ROUND
        }

        if (pts.size == 1) {
            paint.style = Paint.Style.FILL
            canvas.drawCircle(pts[0].x, pts[0].y, (stroke.baseWidth * 0.5f).coerceAtLeast(0.8f), paint)
            return
        }

        // Auto-shapes or uniform pressure strokes draw fastest as a single cached smooth GPU path
        if (stroke.isAutoShape || !hasPressureVariation(pts)) {
            paint.strokeWidth = stroke.baseWidth
            val path = renderCache?.smoothPathFor(stroke) ?: buildSmoothPath(pts)
            canvas.drawPath(path, paint)
            return
        }

        var prevMidX = pts[0].x
        var prevMidY = pts[0].y
        val segPath = Path()
        for (i in 1 until pts.size) {
            val p0 = pts[i - 1]
            val p1 = pts[i]
            val midX = (p0.x + p1.x) * 0.5f
            val midY = (p0.y + p1.y) * 0.5f

            val pressureFactor = (0.78f + ((p0.pressure + p1.pressure) * 0.5f).coerceIn(0.1f, 1.2f) * 0.44f)
            paint.strokeWidth = (stroke.baseWidth * pressureFactor).coerceAtLeast(0.7f)

            segPath.reset()
            segPath.moveTo(prevMidX, prevMidY)
            segPath.quadTo(p0.x, p0.y, midX, midY)
            canvas.drawPath(segPath, paint)

            prevMidX = midX
            prevMidY = midY
        }
        val last = pts.last()
        paint.strokeWidth = (stroke.baseWidth * (0.78f + last.pressure.coerceIn(0.1f, 1.2f) * 0.44f))
        canvas.drawLine(prevMidX, prevMidY, last.x, last.y, paint)
    }

    private fun drawFountainPen(
        canvas: Canvas,
        stroke: VectorStroke,
        colorArgb: Int,
        renderCache: StrokeRenderCache?,
    ) {
        val pts = stroke.points
        val alphaInt = (stroke.opacity.coerceIn(0.08f, 1f) * 255f).toInt()
        val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = colorArgb
            alpha = alphaInt
            style = Paint.Style.STROKE
            strokeCap = Paint.Cap.ROUND
            strokeJoin = Paint.Join.ROUND
        }

        if (pts.size == 1) {
            paint.style = Paint.Style.FILL
            canvas.drawCircle(pts[0].x, pts[0].y, (stroke.baseWidth * 0.55f).coerceAtLeast(1f), paint)
            return
        }

        if (stroke.isAutoShape) {
            paint.strokeWidth = stroke.baseWidth
            val path = renderCache?.smoothPathFor(stroke) ?: buildSmoothPath(pts)
            canvas.drawPath(path, paint)
            return
        }

        val nibAngleRad = Math.toRadians(45.0)
        val nibCos = cos(nibAngleRad).toFloat()
        val nibSin = sin(nibAngleRad).toFloat()

        var prevMidX = pts[0].x
        var prevMidY = pts[0].y
        var smoothWidth = stroke.baseWidth
        val segPath = Path()

        for (i in 1 until pts.size) {
            val p0 = pts[i - 1]
            val p1 = pts[i]
            val dx = p1.x - p0.x
            val dy = p1.y - p0.y
            val dist = hypot(dx, dy).coerceAtLeast(0.01f)
            val dt = p1.dtMs.coerceAtLeast(4).toFloat()
            val velocity = dist / dt

            val pressure = ((p0.pressure + p1.pressure) * 0.5f).coerceIn(0.08f, 1.3f)
            val velocityFactor = (1.18f - (velocity * 0.28f)).coerceIn(0.55f, 1.20f)
            val dirCross = kotlin.math.abs((dx / dist) * nibSin - (dy / dist) * nibCos)
            val nibFactor = 0.68f + dirCross * 0.56f
            val tiltBonus = 1f + (p1.tilt.coerceIn(0f, 1.2f) * 0.25f)

            val targetWidth = (stroke.baseWidth * (0.35f + pressure * 1.15f) * velocityFactor * nibFactor * tiltBonus)
                .coerceIn(stroke.baseWidth * 0.28f, stroke.baseWidth * 2.15f)
            smoothWidth = smoothWidth * 0.55f + targetWidth * 0.45f

            val midX = (p0.x + p1.x) * 0.5f
            val midY = (p0.y + p1.y) * 0.5f
            paint.strokeWidth = smoothWidth

            segPath.reset()
            segPath.moveTo(prevMidX, prevMidY)
            segPath.quadTo(p0.x, p0.y, midX, midY)
            canvas.drawPath(segPath, paint)

            prevMidX = midX
            prevMidY = midY
        }
        val last = pts.last()
        paint.strokeWidth = smoothWidth * 0.72f
        canvas.drawLine(prevMidX, prevMidY, last.x, last.y, paint)
    }

    private fun drawPencil(canvas: Canvas, stroke: VectorStroke, colorArgb: Int) {
        val pts = stroke.points
        if (pts.isEmpty()) return

        val baseAlpha = (stroke.opacity.coerceIn(0.10f, 1f) * 195f).toInt().coerceIn(24, 210)
        val corePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = colorArgb
            style = Paint.Style.STROKE
            strokeCap = Paint.Cap.ROUND
            strokeJoin = Paint.Join.ROUND
        }
        val grainPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = colorArgb
            style = Paint.Style.FILL
        }

        if (pts.size == 1) {
            grainPaint.alpha = baseAlpha
            canvas.drawCircle(pts[0].x, pts[0].y, (stroke.baseWidth * 0.5f).coerceAtLeast(0.8f), grainPaint)
            return
        }

        val segPath = Path()
        var prevMidX = pts[0].x
        var prevMidY = pts[0].y
        val seedBase = stroke.id.hashCode()

        for (i in 1 until pts.size) {
            val p0 = pts[i - 1]
            val p1 = pts[i]
            val pressure = ((p0.pressure + p1.pressure) * 0.5f).coerceIn(0.15f, 1.2f)
            val tilt = p1.tilt.coerceIn(0f, 1.3f)
            val tiltShadeFactor = if (tilt > 0.45f) 1f + (tilt - 0.45f) * 2.2f else 1f
            val width = (stroke.baseWidth * (0.7f + pressure * 0.55f) * tiltShadeFactor)
                .coerceIn(0.8f, stroke.baseWidth * 3.4f)

            val segAlpha = (baseAlpha * (0.55f + pressure * 0.45f) / (1f + (tiltShadeFactor - 1f) * 0.35f))
                .toInt().coerceIn(22, 225)

            corePaint.strokeWidth = width
            corePaint.alpha = (segAlpha * 0.72f).toInt().coerceIn(18, 200)

            val midX = (p0.x + p1.x) * 0.5f
            val midY = (p0.y + p1.y) * 0.5f
            segPath.reset()
            segPath.moveTo(prevMidX, prevMidY)
            segPath.quadTo(p0.x, p0.y, midX, midY)
            canvas.drawPath(segPath, corePaint)

            val dist = hypot(p1.x - p0.x, p1.y - p0.y)
            val dots = min(6, max(1, (dist / 3.5f).toInt()))
            grainPaint.alpha = (segAlpha * 0.55f).toInt().coerceIn(14, 160)
            for (k in 0 until dots) {
                val h = ((seedBase * 31 + i * 17 + k * 53) and 0xFFFF)
                val t = (k + 0.5f) / dots
                val jitterX = (((h and 0xFF) / 255f) - 0.5f) * width * 0.9f
                val jitterY = ((((h ushr 8) and 0xFF) / 255f) - 0.5f) * width * 0.9f
                val gx = p0.x + (p1.x - p0.x) * t + jitterX
                val gy = p0.y + (p1.y - p0.y) * t + jitterY
                canvas.drawCircle(gx, gy, (width * 0.19f).coerceIn(0.45f, 1.8f), grainPaint)
            }

            prevMidX = midX
            prevMidY = midY
        }
    }

    fun buildSmoothPath(pts: List<StrokePoint>): Path {
        val path = Path()
        if (pts.isEmpty()) return path
        path.moveTo(pts[0].x, pts[0].y)
        if (pts.size == 1) {
            path.lineTo(pts[0].x + 0.1f, pts[0].y + 0.1f)
            return path
        }
        for (i in 1 until pts.size) {
            val prev = pts[i - 1]
            val curr = pts[i]
            val midX = (prev.x + curr.x) * 0.5f
            val midY = (prev.y + curr.y) * 0.5f
            path.quadTo(prev.x, prev.y, midX, midY)
        }
        val last = pts.last()
        path.lineTo(last.x, last.y)
        return path
    }

    private fun drawImageItem(
        canvas: Canvas,
        item: CanvasImageItem,
        assetsDir: File?,
        bitmapResolver: ((CanvasImageItem) -> Bitmap?)?,
    ) {
        val bmp = bitmapResolver?.invoke(item) ?: loadAssetBitmap(item, assetsDir)
        val rect = RectF(item.x, item.y, item.x + item.width, item.y + item.height)
        canvas.save()
        if (item.rotationDeg != 0f) {
            canvas.rotate(item.rotationDeg, rect.centerX(), rect.centerY())
        }
        if (bmp != null && !bmp.isRecycled) {
            val imgPaint = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)
            canvas.drawBitmap(bmp, null, rect, imgPaint)
        } else {
            val placeholderBg = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                color = Color.argb(40, 22, 207, 251)
                style = Paint.Style.FILL
            }
            val border = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                color = Color.argb(180, 22, 207, 251)
                style = Paint.Style.STROKE
                strokeWidth = 1.5f
            }
            canvas.drawRoundRect(rect, 6f, 6f, placeholderBg)
            canvas.drawRoundRect(rect, 6f, 6f, border)
        }
        canvas.restore()
    }

    private fun loadAssetBitmap(item: CanvasImageItem, assetsDir: File?): Bitmap? {
        if (assetsDir == null) return null
        val candidates = listOf(
            File(assetsDir, "${item.assetSha256}.webp"),
            File(assetsDir, "${item.assetSha256}.jpg"),
            File(assetsDir, "${item.assetSha256}.png"),
        )
        val found = candidates.firstOrNull { it.isFile } ?: return null
        return runCatching { BitmapFactory.decodeFile(found.absolutePath) }.getOrNull()
    }

    private fun drawTextBox(
        canvas: Canvas,
        tb: CanvasTextBox,
        remapDarkInkForLightPdf: Boolean,
    ) {
        if (tb.text.isEmpty()) return
        val color = if (remapDarkInkForLightPdf) {
            StrokeGeometry.remapInkColorForLightExport(tb.colorArgb, PenTool.BALLPOINT)
        } else {
            tb.colorArgb
        }
        val textPaint = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
            this.color = color
            textSize = tb.fontSizeSp.coerceIn(8f, 72f)
            typeface = if (tb.isBold) Typeface.DEFAULT_BOLD else Typeface.DEFAULT
        }
        val widthPx = tb.width.toInt().coerceAtLeast(48)
        val layout = StaticLayout.Builder
            .obtain(tb.text, 0, tb.text.length, textPaint, widthPx)
            .setAlignment(Layout.Alignment.ALIGN_NORMAL)
            .setIncludePad(false)
            .build()

        canvas.save()
        canvas.translate(tb.x, tb.y)
        layout.draw(canvas)
        canvas.restore()
    }

    private fun hasPressureVariation(pts: List<StrokePoint>): Boolean {
        if (pts.size < 3) return false
        val first = pts[0].pressure
        for (i in 1 until pts.size) {
            if (kotlin.math.abs(pts[i].pressure - first) > 0.06f) return true
        }
        return false
    }
}
