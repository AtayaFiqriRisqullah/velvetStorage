package com.velvetstorage.notes.engine

import android.animation.ValueAnimator
import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.DashPathEffect
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.os.SystemClock
import android.util.LruCache
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.VelocityTracker
import android.view.View
import android.view.animation.PathInterpolator
import android.widget.OverScroller
import com.velvetstorage.notes.data.model.CanvasImageItem
import com.velvetstorage.notes.data.model.NotePage
import com.velvetstorage.notes.data.model.PageMode
import com.velvetstorage.notes.data.model.PageTemplateConfig
import com.velvetstorage.notes.data.model.PenTool
import com.velvetstorage.notes.data.model.StrokePoint
import com.velvetstorage.notes.data.model.VectorStroke
import java.io.File
import java.util.UUID
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

enum class CanvasInteractionMode {
    DRAW,
    LASSO,
    TEXT_PLACE,
    HAND_PAN,
}

data class CanvasToolState(
    val interactionMode: CanvasInteractionMode = CanvasInteractionMode.DRAW,
    val penTool: PenTool = PenTool.BALLPOINT,
    val colorArgb: Int = 0xFF102A43.toInt(),
    val strokeWidth: Float = 2.8f,
    val inkOpacity: Float = 1.0f,
    val stabilizerLevel: Float = 0.35f,
    val highlighterWidth: Float = 16f,
    val highlighterOpacity: Float = 0.34f,
    val eraserRadius: Float = 16f,
    val stylusOnlyDraw: Boolean = true,
    val autoShapeHoldToSnap: Boolean = true,
    val multiFingerUndoRedo: Boolean = true,
    val highlighterAutoStraight: Boolean = true,
)

/**
 * Pure GPU-vector 120Hz handwriting & PDF annotation View designed for Android tablets + stylus:
 * - Zero pixelation in Paper Mode (`PAGED`), Infinite Canvas (`INFINITE`), AND `PDF_ANNOTATION`:
 *   paper templates, strokes, and text render directly as hardware-accelerated vectors at native
 *   display resolution × zoom scale, accelerated with fast viewport culling & Bézier Path caching.
 * - Dynamic Hi-Res PDF background re-render callback when zooming into lecture slides.
 * - Native palm rejection (`TOOL_TYPE_STYLUS` draws; `TOOL_TYPE_FINGER` pans/pinch-zooms;
 *   `TOOL_TYPE_ERASER` automatically erases).
 * - 2-finger quick tap = Undo, 3-finger quick tap = Redo.
 * - Historical `MotionEvent` sampling + pressure + tilt + Hold-to-Snap Auto-Shape (~400ms) + real-time Stabilizer.
 */
@SuppressLint("ViewConstructor")
class HandwritingCanvasView(context: Context) : View(context) {

    var page: NotePage = NotePage(index = 0)
        private set
    var pageMode: PageMode = PageMode.PAGED
        private set
    var templateConfig: PageTemplateConfig = PageTemplateConfig()
        private set
    var toolState: CanvasToolState = CanvasToolState()
        private set
    var lassoSelection: LassoSelection = LassoSelection()
        private set
    var assetsDir: File? = null
    var pdfBackgroundBitmap: Bitmap? = null
        private set

    // Callbacks into EditorViewModel / Compose screen
    var onStrokeCommitted: ((VectorStroke) -> Unit)? = null
    var onPageMutated: ((updatedPage: NotePage, recordUndo: Boolean) -> Unit)? = null
    var onLassoSelectionChanged: ((LassoSelection) -> Unit)? = null
    var onRequestInsertTextAt: ((worldX: Float, worldY: Float) -> Unit)? = null
    var onTwoFingerUndo: (() -> Unit)? = null
    var onThreeFingerRedo: (() -> Unit)? = null
    var onZoomChanged: ((Float) -> Unit)? = null
    var onZoomSettledForPdf: ((Float) -> Unit)? = null
    var onAutoShapeSnapped: ((RecognizedShapeType) -> Unit)? = null
    var onCanvasInteractionStarted: (() -> Unit)? = null

    // World -> Screen transform
    private var zoomScale = 1.0f
    private var panX = 0f
    private var panY = 0f
    private var hasInitializedViewport = false

    // Active gesture state
    private var activeStroke: VectorStroke? = null
    private var activeStrokePoints = mutableListOf<StrokePoint>()
    private var lastStrokeEventMs = 0L
    private var strokeSnappedInGesture = false
    private val strokeStabilizer = StrokeStabilizer()

    // Hold-to-snap dwell tracking
    private var dwellAnchorX = 0f
    private var dwellAnchorY = 0f
    private val holdSnapRunnable = Runnable { performHoldToSnap() }

    // Debounced hi-res PDF re-render on zoom settle
    private val pdfZoomSettleRunnable = Runnable {
        if (pageMode == PageMode.PDF_ANNOTATION) {
            onZoomSettledForPdf?.invoke(zoomScale)
        }
    }

    // Eraser gesture state
    private var isErasing = false
    private var eraserUndoPushedForGesture = false
    private var lastEraserWorldX = Float.NaN
    private var lastEraserWorldY = Float.NaN

    // Lasso gesture state
    private var isDrawingLasso = false
    private var lassoPolygon = mutableListOf<StrokePoint>()
    private var isDraggingSelection = false
    private var dragUndoPushedForGesture = false
    private var lastDragWorldX = 0f
    private var lastDragWorldY = 0f

    // Pan / Pinch-zoom / 120Hz Inertial Momentum Fling state
    private var isPanning = false
    private var lastPanScreenX = 0f
    private var lastPanScreenY = 0f
    private val flingScroller = OverScroller(context)
    private var velocityTracker: VelocityTracker? = null
    private var lastFlingX = 0
    private var lastFlingY = 0
    private var cameraAnimator: ValueAnimator? = null
    private val fluidOutInterpolator = PathInterpolator(0.16f, 1.0f, 0.30f, 1.0f)

    // Auto-Shape tactile electric-cyan snap pulse
    private var snapPulsePath: Path? = null
    private var snapPulseProgress = 1f
    private var snapPulseAnimator: ValueAnimator? = null
    private val snapPulsePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#16CFFB")
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }

    // Marching-ants lasso dash phase (only ticks while selection is visible)
    private var lassoDashPhase = 0f
    private var lastLassoTickMs = 0L

    private val flingStepRunnable: Runnable = object : Runnable {
        override fun run() {
            if (flingScroller.computeScrollOffset()) {
                val curX = flingScroller.currX
                val curY = flingScroller.currY
                panX += (curX - lastFlingX).toFloat()
                panY += (curY - lastFlingY).toFloat()
                lastFlingX = curX
                lastFlingY = curY
                invalidate()
                postOnAnimation(this)
            } else {
                schedulePdfZoomRefresh()
            }
        }
    }

    // 2-finger Undo / 3-finger Redo quick tap tracker
    private var multiTapStartMs = 0L
    private var multiTapMaxPointers = 0
    private var multiTapMoved = false
    private var multiTapAnchorX = 0f
    private var multiTapAnchorY = 0f

    // Pure GPU Vector cache (stroke bounds + Bézier paths — never pixelates!)
    private val strokeRenderCache = StrokeRenderCache()

    // Cached decoded image assets
    private val assetBitmapCache = object : LruCache<String, Bitmap>(16 * 1024 * 1024) {
        override fun sizeOf(key: String, value: Bitmap): Int = value.byteCount
    }

    // Reusable UI overlay paints
    private val backdropPaint = Paint().apply { style = Paint.Style.FILL }
    private val pdfBitmapPaint = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)
    private val pageShadowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.argb(95, 2, 11, 31)
        style = Paint.Style.FILL
    }
    private val pageBorderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.argb(120, 22, 207, 251)
        style = Paint.Style.STROKE
        strokeWidth = 1.5f
    }
    private val lassoPathPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#16CFFB")
        style = Paint.Style.STROKE
        strokeWidth = 2.4f
        pathEffect = DashPathEffect(floatArrayOf(12f, 8f), 0f)
    }
    private val lassoFillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.argb(28, 22, 207, 251)
        style = Paint.Style.FILL
    }
    private val selectionBoxPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#16CFFB")
        style = Paint.Style.STROKE
        strokeWidth = 2.0f
        pathEffect = DashPathEffect(floatArrayOf(10f, 6f), 0f)
    }
    private val eraserCursorPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#FF1E42")
        style = Paint.Style.STROKE
        strokeWidth = 1.8f
    }
    private val tempRect = RectF()
    private val visibleWorldRect = RectF()
    private val tempPath = Path()

    private val scaleDetector = ScaleGestureDetector(
        context,
        object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
            override fun onScale(detector: ScaleGestureDetector): Boolean {
                stopCameraMotion()
                val prevZoom = zoomScale
                val nextZoom = (zoomScale * detector.scaleFactor).coerceIn(0.35f, 6.0f)
                if (nextZoom == prevZoom) return false
                val focusX = detector.focusX
                val focusY = detector.focusY
                val worldX = (focusX - panX) / prevZoom
                val worldY = (focusY - panY) / prevZoom
                zoomScale = nextZoom
                panX = focusX - worldX * zoomScale
                panY = focusY - worldY * zoomScale
                onZoomChanged?.invoke(zoomScale)
                schedulePdfZoomRefresh()
                invalidate()
                return true
            }
        },
    )

    init {
        isFocusable = true
        isFocusableInTouchMode = true
    }

    fun bindState(
        newPage: NotePage,
        newMode: PageMode,
        newTemplate: PageTemplateConfig,
        newToolState: CanvasToolState,
        newLasso: LassoSelection,
        newPdfBitmap: Bitmap?,
        newAssetsDir: File?,
    ) {
        val pageChanged = page.index != newPage.index ||
            page.widthPt != newPage.widthPt ||
            page.heightPt != newPage.heightPt ||
            pageMode != newMode

        if (pageChanged) {
            strokeRenderCache.clear()
        } else if (page.strokes !== newPage.strokes) {
            strokeRenderCache.pruneTo(newPage.strokes.mapTo(HashSet(newPage.strokes.size)) { it.id })
        }

        page = newPage
        pageMode = newMode
        templateConfig = newTemplate
        toolState = newToolState
        lassoSelection = newLasso
        pdfBackgroundBitmap = newPdfBitmap
        assetsDir = newAssetsDir

        if (pageChanged && width > 0 && height > 0) {
            fitPageToView()
        }
        invalidate()
    }

    fun fitPageToView(animate: Boolean = false) {
        if (width <= 0 || height <= 0) return
        val marginPx = 36f
        val targetZoom: Float
        val targetPanX: Float
        val targetPanY: Float
        if (pageMode == PageMode.INFINITE) {
            targetZoom = 1.0f
            targetPanX = width * 0.12f
            targetPanY = height * 0.12f
        } else {
            val availW = (width - marginPx * 2f).coerceAtLeast(100f)
            val availH = (height - marginPx * 2f).coerceAtLeast(100f)
            targetZoom = min(availW / page.widthPt, availH / page.heightPt).coerceIn(0.45f, 3.0f)
            targetPanX = (width - page.widthPt * targetZoom) * 0.5f
            targetPanY = max(marginPx, (height - page.heightPt * targetZoom) * 0.5f)
        }
        hasInitializedViewport = true
        if (animate) {
            animateViewportTo(targetZoom, targetPanX, targetPanY)
        } else {
            stopCameraMotion()
            zoomScale = targetZoom
            panX = targetPanX
            panY = targetPanY
            onZoomChanged?.invoke(zoomScale)
            schedulePdfZoomRefresh()
            invalidate()
        }
    }

    fun centerOnInfiniteContent(animate: Boolean = false) {
        if (width <= 0 || height <= 0) return
        val bounds = StrokeGeometry.computePageContentBounds(page, marginPt = 40f)
        if (bounds == null) {
            fitPageToView(animate = animate)
            return
        }
        val targetZoom = min(
            (width - 64f) / bounds.width,
            (height - 64f) / bounds.height,
        ).coerceIn(0.4f, 2.5f)
        val targetPanX = width * 0.5f - bounds.centerX * targetZoom
        val targetPanY = height * 0.5f - bounds.centerY * targetZoom
        if (animate) {
            animateViewportTo(targetZoom, targetPanX, targetPanY)
        } else {
            stopCameraMotion()
            zoomScale = targetZoom
            panX = targetPanX
            panY = targetPanY
            onZoomChanged?.invoke(zoomScale)
            invalidate()
        }
    }

    private fun animateViewportTo(targetZoom: Float, targetPanX: Float, targetPanY: Float) {
        stopCameraMotion()
        val startZoom = zoomScale
        val startPanX = panX
        val startPanY = panY
        cameraAnimator = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 280L
            interpolator = fluidOutInterpolator
            addUpdateListener { anim ->
                val t = anim.animatedValue as Float
                zoomScale = startZoom + (targetZoom - startZoom) * t
                panX = startPanX + (targetPanX - startPanX) * t
                panY = startPanY + (targetPanY - startPanY) * t
                onZoomChanged?.invoke(zoomScale)
                invalidate()
                if (t >= 0.999f) {
                    schedulePdfZoomRefresh()
                }
            }
            start()
        }
    }

    private fun stopCameraMotion() {
        cameraAnimator?.cancel()
        cameraAnimator = null
        if (!flingScroller.isFinished) {
            flingScroller.forceFinished(true)
        }
        removeCallbacks(flingStepRunnable)
    }

    fun getViewportCenterWorld(): Pair<Float, Float> {
        val cx = ((width * 0.5f) - panX) / zoomScale
        val cy = ((height * 0.5f) - panY) / zoomScale
        return cx to cy
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        if (!hasInitializedViewport && w > 0 && h > 0) {
            fitPageToView(animate = false)
        }
    }

    override fun onDetachedFromWindow() {
        super.onDetachedFromWindow()
        stopCameraMotion()
        snapPulseAnimator?.cancel()
        snapPulseAnimator = null
        velocityTracker?.recycle()
        velocityTracker = null
        removeCallbacks(holdSnapRunnable)
        removeCallbacks(pdfZoomSettleRunnable)
        strokeRenderCache.clear()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)

        // Distraction-free backdrop surrounding the paper sheet
        backdropPaint.color = if (templateConfig.paperColor.isDark) {
            Color.parseColor("#040B18")
        } else {
            Color.parseColor("#182233")
        }
        canvas.drawRect(0f, 0f, width.toFloat(), height.toFloat(), backdropPaint)

        // Compute visible world rectangle once per frame for fast stroke culling
        val padWorld = 48f / zoomScale
        visibleWorldRect.set(
            -panX / zoomScale - padWorld,
            -panY / zoomScale - padWorld,
            (width - panX) / zoomScale + padWorld,
            (height - panY) / zoomScale + padWorld,
        )

        canvas.save()
        canvas.translate(panX, panY)
        canvas.scale(zoomScale, zoomScale)

        if (pageMode == PageMode.INFINITE) {
            drawInfiniteWorld(canvas)
        } else {
            drawBoundedPageVector(canvas)
        }

        // Draw live active stroke directly on top for minimum stylus latency
        activeStroke?.let { live ->
            if (pageMode != PageMode.INFINITE) {
                canvas.save()
                canvas.clipRect(0f, 0f, page.widthPt, page.heightPt)
                BrushRenderer.drawStroke(canvas, live)
                canvas.restore()
            } else {
                BrushRenderer.drawStroke(canvas, live)
            }
        }

        // Tactile Auto-Shape electric-cyan pulse halo when Hold-to-Snap locks a shape
        val pulseP = snapPulsePath
        if (pulseP != null && snapPulseProgress < 0.999f) {
            val inv = (1f - snapPulseProgress).coerceIn(0f, 1f)
            snapPulsePaint.alpha = (inv * 185f).toInt().coerceIn(0, 255)
            snapPulsePaint.strokeWidth = ((3.5f + snapPulseProgress * 16f) / zoomScale).coerceAtLeast(1.5f)
            canvas.drawPath(pulseP, snapPulsePaint)
        }

        // Advance marching-ants dash phase smoothly only while lasso is visible (0% CPU when idle)
        val hasLassoOverlay = (isDrawingLasso && lassoPolygon.size >= 2) || lassoSelection.bounds != null
        if (hasLassoOverlay) {
            val nowMs = SystemClock.uptimeMillis()
            val dtSec = if (lastLassoTickMs == 0L) 0.016f else ((nowMs - lastLassoTickMs).coerceIn(1L, 50L) / 1000f)
            lastLassoTickMs = nowMs
            lassoDashPhase = (lassoDashPhase + dtSec * 36f) % 32f
            val scaledDash = DashPathEffect(floatArrayOf(10f / zoomScale, 6f / zoomScale), -lassoDashPhase / zoomScale)
            lassoPathPaint.pathEffect = scaledDash
            selectionBoxPaint.pathEffect = scaledDash
        } else {
            lastLassoTickMs = 0L
        }

        // Draw active lasso freehand loop
        if (isDrawingLasso && lassoPolygon.size >= 2) {
            tempPath.reset()
            tempPath.moveTo(lassoPolygon[0].x, lassoPolygon[0].y)
            for (i in 1 until lassoPolygon.size) {
                tempPath.lineTo(lassoPolygon[i].x, lassoPolygon[i].y)
            }
            canvas.drawPath(tempPath, lassoFillPaint)
            lassoPathPaint.strokeWidth = 2.4f / zoomScale
            canvas.drawPath(tempPath, lassoPathPaint)
        }

        // Draw active selection bounding box
        lassoSelection.bounds?.let { b ->
            tempRect.set(b.left - 8f, b.top - 8f, b.right + 8f, b.bottom + 8f)
            canvas.drawRoundRect(tempRect, 6f / zoomScale, 6f / zoomScale, lassoFillPaint)
            selectionBoxPaint.strokeWidth = 2.0f / zoomScale
            canvas.drawRoundRect(tempRect, 6f / zoomScale, 6f / zoomScale, selectionBoxPaint)
        }

        // Draw eraser cursor feedback ring while actively erasing
        if (isErasing && !lastEraserWorldX.isNaN()) {
            eraserCursorPaint.strokeWidth = 1.8f / zoomScale
            canvas.drawCircle(lastEraserWorldX, lastEraserWorldY, toolState.eraserRadius, eraserCursorPaint)
        }

        canvas.restore()

        if (hasLassoOverlay) {
            postOnAnimation { invalidate() }
        }
    }

    private fun drawInfiniteWorld(canvas: Canvas) {
        TemplateRenderer.drawInfiniteBackground(
            canvas = canvas,
            worldBounds = visibleWorldRect,
            config = templateConfig,
        )
        BrushRenderer.drawPageContents(
            canvas = canvas,
            page = page,
            assetsDir = assetsDir,
            bitmapResolver = ::resolveCachedAssetBitmap,
            visibleWorldRect = visibleWorldRect,
            renderCache = strokeRenderCache,
        )
    }

    /**
     * Renders bounded Paper Mode (`PAGED`) and `PDF_ANNOTATION` pages directly via hardware-accelerated
     * GPU vectors — eliminating bitmap raster pixelation at all zoom levels (up to 600%)!
     */
    private fun drawBoundedPageVector(canvas: Canvas) {
        val w = page.widthPt
        val h = page.heightPt

        // Subtle sheet drop shadow
        val shadowOff = 6f / zoomScale
        tempRect.set(shadowOff, shadowOff, w + shadowOff, h + shadowOff)
        canvas.drawRoundRect(tempRect, 4f / zoomScale, 4f / zoomScale, pageShadowPaint)

        // Clip cleanly to page bounds and render paper/PDF + crisp GPU vector strokes
        canvas.save()
        canvas.clipRect(0f, 0f, w, h)

        val pdfBmp = pdfBackgroundBitmap
        if (pageMode == PageMode.PDF_ANNOTATION && pdfBmp != null && !pdfBmp.isRecycled) {
            tempRect.set(0f, 0f, w, h)
            canvas.drawBitmap(pdfBmp, null, tempRect, pdfBitmapPaint)
        } else {
            TemplateRenderer.drawPageBackground(canvas, w, h, templateConfig)
        }

        BrushRenderer.drawPageContents(
            canvas = canvas,
            page = page,
            assetsDir = assetsDir,
            bitmapResolver = ::resolveCachedAssetBitmap,
            visibleWorldRect = visibleWorldRect,
            renderCache = strokeRenderCache,
        )
        canvas.restore()

        // Crisp hairline page frame
        pageBorderPaint.strokeWidth = 1.0f / zoomScale
        canvas.drawRect(0f, 0f, w, h, pageBorderPaint)
    }

    private fun schedulePdfZoomRefresh() {
        if (pageMode != PageMode.PDF_ANNOTATION) return
        removeCallbacks(pdfZoomSettleRunnable)
        postDelayed(pdfZoomSettleRunnable, 220L)
    }

    private fun resolveCachedAssetBitmap(item: CanvasImageItem): Bitmap? {
        val key = item.assetSha256
        assetBitmapCache.get(key)?.let { if (!it.isRecycled) return it }
        val dir = assetsDir ?: return null
        val file = listOf(
            File(dir, "$key.webp"),
            File(dir, "$key.jpg"),
            File(dir, "$key.png"),
        ).firstOrNull { it.isFile } ?: return null
        val decoded = runCatching { BitmapFactory.decodeFile(file.absolutePath) }.getOrNull() ?: return null
        assetBitmapCache.put(key, decoded)
        return decoded
    }

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(event: MotionEvent): Boolean {
        val actionMasked = event.actionMasked
        if (actionMasked == MotionEvent.ACTION_DOWN) {
            onCanvasInteractionStarted?.invoke()
        }
        val pointerCount = event.pointerCount
        val primaryToolType = event.getToolType(0)
        val isStylus = primaryToolType == MotionEvent.TOOL_TYPE_STYLUS ||
            primaryToolType == MotionEvent.TOOL_TYPE_ERASER
        val isStylusTailEraser = primaryToolType == MotionEvent.TOOL_TYPE_ERASER

        if (!isStylus && toolState.multiFingerUndoRedo) {
            handleMultiFingerTapTracker(event)
        }

        if (!isStylus && (pointerCount >= 2 || toolState.stylusOnlyDraw || toolState.interactionMode == CanvasInteractionMode.HAND_PAN)) {
            scaleDetector.onTouchEvent(event)
        }

        val shouldNavigateOnly =
            toolState.interactionMode == CanvasInteractionMode.HAND_PAN ||
                (!isStylus && pointerCount >= 2) ||
                (!isStylus && toolState.stylusOnlyDraw && toolState.interactionMode != CanvasInteractionMode.TEXT_PLACE)

        if (shouldNavigateOnly) {
            cancelActiveDrawingWithoutCommit()
            return handlePanTouch(event)
        }

        if (toolState.interactionMode == CanvasInteractionMode.TEXT_PLACE) {
            if (actionMasked == MotionEvent.ACTION_UP) {
                val (wx, wy) = screenToWorld(event.x, event.y)
                onRequestInsertTextAt?.invoke(wx, wy)
            }
            return true
        }

        if (toolState.interactionMode == CanvasInteractionMode.LASSO) {
            return handleLassoTouch(event)
        }

        val effectiveTool = if (isStylusTailEraser) PenTool.ERASER_STROKE else toolState.penTool
        if (effectiveTool == PenTool.ERASER_STROKE || effectiveTool == PenTool.ERASER_AREA) {
            return handleEraserTouch(event, effectiveTool)
        }

        return handleDrawingTouch(event, effectiveTool, isStylus)
    }

    private fun handleMultiFingerTapTracker(event: MotionEvent) {
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                multiTapStartMs = SystemClock.uptimeMillis()
                multiTapMaxPointers = 1
                multiTapMoved = false
                multiTapAnchorX = event.x
                multiTapAnchorY = event.y
            }
            MotionEvent.ACTION_POINTER_DOWN -> {
                multiTapMaxPointers = max(multiTapMaxPointers, event.pointerCount)
            }
            MotionEvent.ACTION_MOVE -> {
                if (hypot(event.x - multiTapAnchorX, event.y - multiTapAnchorY) > 28f) {
                    multiTapMoved = true
                }
            }
            MotionEvent.ACTION_UP -> {
                val elapsed = SystemClock.uptimeMillis() - multiTapStartMs
                if (!multiTapMoved && elapsed <= 320L) {
                    when (multiTapMaxPointers) {
                        2 -> {
                            performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                            onTwoFingerUndo?.invoke()
                        }
                        3 -> {
                            performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                            onThreeFingerRedo?.invoke()
                        }
                    }
                }
                multiTapMaxPointers = 0
            }
        }
    }

    private fun handlePanTouch(event: MotionEvent): Boolean {
        val cx = focalX(event)
        val cy = focalY(event)
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN, MotionEvent.ACTION_POINTER_DOWN -> {
                stopCameraMotion()
                isPanning = true
                lastPanScreenX = cx
                lastPanScreenY = cy
                if (velocityTracker == null) {
                    velocityTracker = VelocityTracker.obtain()
                } else if (event.actionMasked == MotionEvent.ACTION_DOWN) {
                    velocityTracker?.clear()
                }
                velocityTracker?.addMovement(event)
            }
            MotionEvent.ACTION_MOVE -> {
                velocityTracker?.addMovement(event)
                if (isPanning && !scaleDetector.isInProgress) {
                    panX += cx - lastPanScreenX
                    panY += cy - lastPanScreenY
                    invalidate()
                }
                lastPanScreenX = cx
                lastPanScreenY = cy
            }
            MotionEvent.ACTION_POINTER_UP -> {
                val remaining = focalExcluding(event, event.actionIndex)
                lastPanScreenX = remaining.first
                lastPanScreenY = remaining.second
            }
            MotionEvent.ACTION_UP -> {
                isPanning = false
                if (!scaleDetector.isInProgress) {
                    velocityTracker?.let { vt ->
                        vt.addMovement(event)
                        vt.computeCurrentVelocity(1000, 9000f)
                        val vx = vt.xVelocity.toInt()
                        val vy = vt.yVelocity.toInt()
                        if (hypot(vx.toFloat(), vy.toFloat()) > 220f) {
                            lastFlingX = 0
                            lastFlingY = 0
                            flingScroller.fling(
                                0, 0,
                                vx, vy,
                                -120_000, 120_000,
                                -120_000, 120_000,
                            )
                            postOnAnimation(flingStepRunnable)
                        }
                    }
                }
                velocityTracker?.recycle()
                velocityTracker = null
            }
            MotionEvent.ACTION_CANCEL -> {
                isPanning = false
                velocityTracker?.recycle()
                velocityTracker = null
            }
        }
        return true
    }

    private fun handleDrawingTouch(
        event: MotionEvent,
        tool: PenTool,
        isStylus: Boolean,
    ): Boolean {
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                stopCameraMotion()
                parent?.requestDisallowInterceptTouchEvent(true)
                if (!lassoSelection.isEmpty) {
                    lassoSelection = LassoSelection()
                    onLassoSelectionChanged?.invoke(lassoSelection)
                }
                val (wx, wy) = screenToWorld(event.x, event.y)
                val pressure = extractPressure(event, isStylus)
                val tilt = extractTilt(event)
                lastStrokeEventMs = event.eventTime
                strokeSnappedInGesture = false
                val startPt = strokeStabilizer.start(StrokePoint(wx, wy, pressure, tilt, 0))
                activeStrokePoints = mutableListOf(startPt)

                val width = if (tool == PenTool.HIGHLIGHTER) toolState.highlighterWidth else toolState.strokeWidth
                val opacity = if (tool == PenTool.HIGHLIGHTER) toolState.highlighterOpacity else toolState.inkOpacity
                activeStroke = VectorStroke(
                    id = UUID.randomUUID().toString(),
                    tool = tool,
                    colorArgb = toolState.colorArgb,
                    baseWidth = width,
                    opacity = opacity,
                    points = activeStrokePoints.toList(),
                )
                resetHoldToSnapTimer(wx, wy)
                invalidate()
            }

            MotionEvent.ACTION_MOVE -> {
                val live = activeStroke ?: return true
                val histSize = event.historySize
                for (h in 0 until histSize) {
                    val (hx, hy) = screenToWorld(event.getHistoricalX(0, h), event.getHistoricalY(0, h))
                    val hp = if (isStylus) event.getHistoricalPressure(0, h).coerceIn(0.05f, 1.5f) else 0.55f
                    val ht = event.getHistoricalAxisValue(MotionEvent.AXIS_TILT, 0, h).coerceIn(0f, 1.5f)
                    val hTime = event.getHistoricalEventTime(h)
                    val dt = (hTime - lastStrokeEventMs).toInt().coerceIn(0, 200)
                    appendStrokePointIfMoved(hx, hy, hp, ht, dt)
                    lastStrokeEventMs = hTime
                }

                val (wx, wy) = screenToWorld(event.x, event.y)
                val pressure = extractPressure(event, isStylus)
                val tilt = extractTilt(event)
                val dt = (event.eventTime - lastStrokeEventMs).toInt().coerceIn(0, 200)
                appendStrokePointIfMoved(wx, wy, pressure, tilt, dt)
                lastStrokeEventMs = event.eventTime

                if (!strokeSnappedInGesture) {
                    activeStroke = live.copy(points = activeStrokePoints.toList())
                    if (hypot(wx - dwellAnchorX, wy - dwellAnchorY) > 6.5f) {
                        resetHoldToSnapTimer(wx, wy)
                    }
                }
                invalidate()
            }

            MotionEvent.ACTION_UP -> {
                removeCallbacks(holdSnapRunnable)
                var committed = activeStroke
                if (committed != null && committed.points.isNotEmpty()) {
                    if (!committed.isAutoShape) {
                        val polished = strokeStabilizer.finish(committed.points, toolState.stabilizerLevel)
                        committed = committed.copy(points = polished)
                    } else {
                        strokeStabilizer.reset()
                    }
                    if (committed.tool == PenTool.HIGHLIGHTER &&
                        toolState.highlighterAutoStraight &&
                        !committed.isAutoShape &&
                        committed.points.size >= 4
                    ) {
                        val snapped = ShapeRecognizer.recognize(committed.points)
                        if (snapped != null && snapped.type == RecognizedShapeType.LINE) {
                            committed = committed.copy(points = snapped.points, isAutoShape = true)
                        }
                    }
                    activeStroke = null
                    activeStrokePoints.clear()
                    onStrokeCommitted?.invoke(committed)
                } else {
                    strokeStabilizer.reset()
                    activeStroke = null
                    activeStrokePoints.clear()
                }
                invalidate()
            }

            MotionEvent.ACTION_CANCEL -> {
                cancelActiveDrawingWithoutCommit()
            }
        }
        return true
    }

    private fun handleEraserTouch(event: MotionEvent, eraserTool: PenTool): Boolean {
        val (wx, wy) = screenToWorld(event.x, event.y)
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                parent?.requestDisallowInterceptTouchEvent(true)
                isErasing = true
                eraserUndoPushedForGesture = false
                lastEraserWorldX = wx
                lastEraserWorldY = wy
                applyEraserAt(wx, wy, eraserTool)
                invalidate()
            }
            MotionEvent.ACTION_MOVE -> {
                if (isErasing) {
                    for (h in 0 until event.historySize) {
                        val (hx, hy) = screenToWorld(event.getHistoricalX(0, h), event.getHistoricalY(0, h))
                        applyEraserAt(hx, hy, eraserTool)
                    }
                    lastEraserWorldX = wx
                    lastEraserWorldY = wy
                    applyEraserAt(wx, wy, eraserTool)
                    invalidate()
                }
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                isErasing = false
                eraserUndoPushedForGesture = false
                lastEraserWorldX = Float.NaN
                lastEraserWorldY = Float.NaN
                invalidate()
            }
        }
        return true
    }

    private fun applyEraserAt(wx: Float, wy: Float, eraserTool: PenTool) {
        val radius = toolState.eraserRadius
        var changed = false
        val nextStrokes = mutableListOf<VectorStroke>()

        if (eraserTool == PenTool.ERASER_STROKE) {
            for (stroke in page.strokes) {
                if (StrokeGeometry.hitTestStroke(stroke, wx, wy, radius)) {
                    changed = true
                } else {
                    nextStrokes.add(stroke)
                }
            }
        } else {
            for (stroke in page.strokes) {
                val split = StrokeGeometry.eraseStrokeInRadius(stroke, wx, wy, radius)
                if (split != null) {
                    changed = true
                    nextStrokes.addAll(split)
                } else {
                    nextStrokes.add(stroke)
                }
            }
        }

        if (changed) {
            val updated = page.copy(strokes = nextStrokes)
            val shouldRecordUndo = !eraserUndoPushedForGesture
            eraserUndoPushedForGesture = true
            page = updated
            onPageMutated?.invoke(updated, shouldRecordUndo)
        }
    }

    private fun handleLassoTouch(event: MotionEvent): Boolean {
        val (wx, wy) = screenToWorld(event.x, event.y)
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                parent?.requestDisallowInterceptTouchEvent(true)
                val existingBounds = lassoSelection.bounds
                if (!lassoSelection.isEmpty && existingBounds != null && existingBounds.contains(wx, wy, padding = 18f)) {
                    isDraggingSelection = true
                    dragUndoPushedForGesture = false
                    lastDragWorldX = wx
                    lastDragWorldY = wy
                } else {
                    isDrawingLasso = true
                    lassoPolygon.clear()
                    lassoPolygon.add(StrokePoint(wx, wy))
                    if (!lassoSelection.isEmpty) {
                        lassoSelection = LassoSelection()
                        onLassoSelectionChanged?.invoke(lassoSelection)
                    }
                }
                invalidate()
            }

            MotionEvent.ACTION_MOVE -> {
                if (isDraggingSelection) {
                    val dx = wx - lastDragWorldX
                    val dy = wy - lastDragWorldY
                    if (hypot(dx, dy) >= 0.5f) {
                        val (updatedPage, updatedSelection) = LassoController.translate(page, lassoSelection, dx, dy)
                        val shouldRecordUndo = !dragUndoPushedForGesture
                        dragUndoPushedForGesture = true
                        page = updatedPage
                        lassoSelection = updatedSelection
                        onPageMutated?.invoke(updatedPage, shouldRecordUndo)
                        onLassoSelectionChanged?.invoke(updatedSelection)
                        lastDragWorldX = wx
                        lastDragWorldY = wy
                        invalidate()
                    }
                } else if (isDrawingLasso) {
                    val last = lassoPolygon.lastOrNull()
                    if (last == null || hypot(wx - last.x, wy - last.y) >= 4f) {
                        lassoPolygon.add(StrokePoint(wx, wy))
                        invalidate()
                    }
                }
            }

            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                if (isDrawingLasso) {
                    isDrawingLasso = false
                    if (lassoPolygon.size >= 3) {
                        val sel = LassoController.selectByPolygon(page, lassoPolygon)
                        lassoSelection = sel
                        onLassoSelectionChanged?.invoke(sel)
                    }
                    lassoPolygon.clear()
                }
                isDraggingSelection = false
                dragUndoPushedForGesture = false
                invalidate()
            }
        }
        return true
    }

    private fun appendStrokePointIfMoved(x: Float, y: Float, pressure: Float, tilt: Float, dtMs: Int) {
        val filtered = strokeStabilizer.filter(
            raw = StrokePoint(x, y, pressure, tilt, dtMs),
            level = toolState.stabilizerLevel,
        )
        val last = activeStrokePoints.lastOrNull()
        if (last == null || hypot(filtered.x - last.x, filtered.y - last.y) >= 0.85f) {
            activeStrokePoints.add(filtered)
        }
    }

    private fun resetHoldToSnapTimer(wx: Float, wy: Float) {
        removeCallbacks(holdSnapRunnable)
        dwellAnchorX = wx
        dwellAnchorY = wy
        if (toolState.autoShapeHoldToSnap && !strokeSnappedInGesture) {
            postDelayed(holdSnapRunnable, HOLD_TO_SNAP_DELAY_MS)
        }
    }

    private fun performHoldToSnap() {
        val live = activeStroke ?: return
        if (strokeSnappedInGesture || live.points.size < 6) return
        val recognized = ShapeRecognizer.recognize(live.points) ?: return
        activeStroke = live.copy(
            points = recognized.points,
            isAutoShape = true,
        )
        strokeSnappedInGesture = true
        snapPulsePath = BrushRenderer.buildSmoothPath(recognized.points)
        snapPulseAnimator?.cancel()
        snapPulseAnimator = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 280L
            interpolator = fluidOutInterpolator
            addUpdateListener { anim ->
                snapPulseProgress = anim.animatedValue as Float
                invalidate()
            }
            start()
        }
        performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
        onAutoShapeSnapped?.invoke(recognized.type)
        invalidate()
    }

    private fun cancelActiveDrawingWithoutCommit() {
        removeCallbacks(holdSnapRunnable)
        strokeStabilizer.reset()
        if (activeStroke != null || isDrawingLasso || isErasing) {
            activeStroke = null
            activeStrokePoints.clear()
            isDrawingLasso = false
            lassoPolygon.clear()
            isErasing = false
            invalidate()
        }
    }

    private fun screenToWorld(sx: Float, sy: Float): Pair<Float, Float> {
        return ((sx - panX) / zoomScale) to ((sy - panY) / zoomScale)
    }

    private fun extractPressure(event: MotionEvent, isStylus: Boolean): Float {
        if (!isStylus) return 0.55f
        val p = event.pressure
        return if (p <= 0f) 0.5f else p.coerceIn(0.05f, 1.5f)
    }

    private fun extractTilt(event: MotionEvent): Float {
        return runCatching {
            event.getAxisValue(MotionEvent.AXIS_TILT).coerceIn(0f, 1.5f)
        }.getOrDefault(0f)
    }

    private fun focalX(event: MotionEvent): Float {
        var sum = 0f
        for (i in 0 until event.pointerCount) sum += event.getX(i)
        return sum / event.pointerCount.coerceAtLeast(1)
    }

    private fun focalY(event: MotionEvent): Float {
        var sum = 0f
        for (i in 0 until event.pointerCount) sum += event.getY(i)
        return sum / event.pointerCount.coerceAtLeast(1)
    }

    private fun focalExcluding(event: MotionEvent, excludeIdx: Int): Pair<Float, Float> {
        var sx = 0f
        var sy = 0f
        var count = 0
        for (i in 0 until event.pointerCount) {
            if (i == excludeIdx) continue
            sx += event.getX(i)
            sy += event.getY(i)
            count++
        }
        if (count == 0) return event.x to event.y
        return (sx / count) to (sy / count)
    }

    companion object {
        private const val HOLD_TO_SNAP_DELAY_MS = 400L
    }
}
