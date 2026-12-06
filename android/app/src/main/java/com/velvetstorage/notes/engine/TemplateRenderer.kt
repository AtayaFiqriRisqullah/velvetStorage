package com.velvetstorage.notes.engine

import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.RectF
import com.velvetstorage.notes.data.model.PageTemplateConfig
import com.velvetstorage.notes.data.model.PaperColor
import com.velvetstorage.notes.data.model.PaperTemplate
import kotlin.math.floor

/**
 * Renders the 5 paper templates (Blank, Lined, Grid, Dotted, Cornell Notes) across
 * the 3 paper themes (White, Cream Eye-Care, Midnight Dark) onto any Android [Canvas] —
 * shared seamlessly between the live 120Hz editor and vector PDF export.
 *
 * Units are PDF points (`1 mm ≈ 2.83465 pt`).
 */
object TemplateRenderer {

    private const val PT_PER_MM = 2.8346457f

    fun drawPageBackground(
        canvas: Canvas,
        widthPt: Float,
        heightPt: Float,
        config: PageTemplateConfig,
        overridePaperColor: PaperColor? = null,
    ) {
        val color = overridePaperColor ?: config.paperColor
        val bgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            this.color = color.bgArgb
            style = Paint.Style.FILL
        }
        canvas.drawRect(0f, 0f, widthPt, heightPt, bgPaint)

        val stepPt = (config.spacingMm.coerceIn(4f, 16f)) * PT_PER_MM
        when (config.style) {
            PaperTemplate.BLANK -> Unit
            PaperTemplate.LINED -> drawLined(canvas, widthPt, heightPt, stepPt, color)
            PaperTemplate.GRID -> drawGrid(canvas, widthPt, heightPt, stepPt, color)
            PaperTemplate.DOTTED -> drawDotted(canvas, widthPt, heightPt, stepPt, color)
            PaperTemplate.CORNELL -> drawCornell(canvas, widthPt, heightPt, stepPt, color)
        }
    }

    /**
     * Tiles the chosen paper background seamlessly across an arbitrary viewport region
     * in Infinite Canvas mode (`worldBounds`).
     */
    fun drawInfiniteBackground(
        canvas: Canvas,
        worldBounds: RectF,
        config: PageTemplateConfig,
        overridePaperColor: PaperColor? = null,
    ) {
        val color = overridePaperColor ?: config.paperColor
        val bgPaint = Paint().apply {
            this.color = color.bgArgb
            style = Paint.Style.FILL
        }
        canvas.drawRect(worldBounds, bgPaint)

        val stepPt = (config.spacingMm.coerceIn(4f, 16f)) * PT_PER_MM
        val startX = floor(worldBounds.left / stepPt) * stepPt
        val startY = floor(worldBounds.top / stepPt) * stepPt

        when (config.style) {
            PaperTemplate.BLANK -> Unit
            PaperTemplate.LINED, PaperTemplate.CORNELL -> {
                val linePaint = linePaint(color.lineArgb, 0.75f)
                var y = startY
                while (y <= worldBounds.bottom) {
                    canvas.drawLine(worldBounds.left, y, worldBounds.right, y, linePaint)
                    y += stepPt
                }
            }
            PaperTemplate.GRID -> {
                val minorPaint = linePaint(color.lineArgb, 0.6f, alpha = 150)
                val majorPaint = linePaint(color.lineArgb, 1.05f, alpha = 235)
                var x = startX
                while (x <= worldBounds.right) {
                    val idx = kotlin.math.round(x / stepPt).toInt()
                    canvas.drawLine(
                        x, worldBounds.top, x, worldBounds.bottom,
                        if (idx % 5 == 0) majorPaint else minorPaint,
                    )
                    x += stepPt
                }
                var y = startY
                while (y <= worldBounds.bottom) {
                    val idx = kotlin.math.round(y / stepPt).toInt()
                    canvas.drawLine(
                        worldBounds.left, y, worldBounds.right, y,
                        if (idx % 5 == 0) majorPaint else minorPaint,
                    )
                    y += stepPt
                }
            }
            PaperTemplate.DOTTED -> {
                val dotPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                    this.color = color.lineArgb
                    style = Paint.Style.FILL
                }
                var y = startY
                while (y <= worldBounds.bottom) {
                    var x = startX
                    while (x <= worldBounds.right) {
                        canvas.drawCircle(x, y, 1.2f, dotPaint)
                        x += stepPt
                    }
                    y += stepPt
                }
            }
        }
    }

    private fun drawLined(
        canvas: Canvas,
        widthPt: Float,
        heightPt: Float,
        stepPt: Float,
        color: PaperColor,
    ) {
        val topHeader = 56f
        val leftMargin = (widthPt * 0.11f).coerceIn(44f, 76f)
        val linePaint = linePaint(color.lineArgb, 0.75f)
        val marginPaint = linePaint(color.marginArgb, 1.0f, alpha = if (color.isDark) 130 else 165)

        var y = topHeader
        while (y < heightPt - 24f) {
            canvas.drawLine(18f, y, widthPt - 18f, y, linePaint)
            y += stepPt
        }
        // Classic subtle notebook vertical margin rule
        canvas.drawLine(leftMargin, 0f, leftMargin, heightPt, marginPaint)
    }

    private fun drawGrid(
        canvas: Canvas,
        widthPt: Float,
        heightPt: Float,
        stepPt: Float,
        color: PaperColor,
    ) {
        val pad = 18f
        val minorPaint = linePaint(color.lineArgb, 0.55f, alpha = 155)
        val majorPaint = linePaint(color.lineArgb, 1.0f, alpha = 235)

        var idxX = 0
        var x = pad
        while (x <= widthPt - pad) {
            canvas.drawLine(
                x, pad, x, heightPt - pad,
                if (idxX % 5 == 0) majorPaint else minorPaint,
            )
            x += stepPt
            idxX++
        }

        var idxY = 0
        var y = pad
        while (y <= heightPt - pad) {
            canvas.drawLine(
                pad, y, widthPt - pad, y,
                if (idxY % 5 == 0) majorPaint else minorPaint,
            )
            y += stepPt
            idxY++
        }
    }

    private fun drawDotted(
        canvas: Canvas,
        widthPt: Float,
        heightPt: Float,
        stepPt: Float,
        color: PaperColor,
    ) {
        val pad = 22f
        val dotPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            this.color = color.lineArgb
            style = Paint.Style.FILL
        }
        var y = pad
        while (y <= heightPt - pad) {
            var x = pad
            while (x <= widthPt - pad) {
                canvas.drawCircle(x, y, 1.15f, dotPaint)
                x += stepPt
            }
            y += stepPt
        }
    }

    private fun drawCornell(
        canvas: Canvas,
        widthPt: Float,
        heightPt: Float,
        stepPt: Float,
        color: PaperColor,
    ) {
        val pad = 24f
        val headerBottom = (heightPt * 0.105f).coerceIn(66f, 96f)
        val summaryTop = (heightPt * 0.84f).coerceIn(heightPt - 150f, heightPt - 95f)
        val cueRight = (widthPt * 0.28f).coerceIn(130f, 210f)

        val rulePaint = linePaint(color.lineArgb, 0.7f)
        val dividerPaint = linePaint(color.marginArgb, 1.35f, alpha = if (color.isDark) 190 else 210)
        val labelPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            this.color = color.marginArgb
            alpha = if (color.isDark) 170 else 185
            textSize = 9.5f
            isFakeBoldText = true
        }

        // Ruled horizontal lines inside main notes area & summary area
        var y = headerBottom + stepPt
        while (y < summaryTop - 4f) {
            canvas.drawLine(cueRight + 8f, y, widthPt - pad, y, rulePaint)
            y += stepPt
        }
        var sy = summaryTop + stepPt + 6f
        while (sy < heightPt - pad) {
            canvas.drawLine(pad, sy, widthPt - pad, sy, rulePaint)
            sy += stepPt
        }

        // Cornell structural dividers
        canvas.drawLine(pad, headerBottom, widthPt - pad, headerBottom, dividerPaint)
        canvas.drawLine(cueRight, headerBottom, cueRight, summaryTop, dividerPaint)
        canvas.drawLine(pad, summaryTop, widthPt - pad, summaryTop, dividerPaint)

        // Subtle section labels
        canvas.drawText("TOPIK / MATA KULIAH", pad, pad + 12f, labelPaint)
        canvas.drawText("KATA KUNCI", pad, headerBottom + 14f, labelPaint)
        canvas.drawText("CATATAN UTAMA", cueRight + 10f, headerBottom + 14f, labelPaint)
        canvas.drawText("RINGKASAN", pad, summaryTop + 14f, labelPaint)
    }

    private fun linePaint(argb: Int, width: Float, alpha: Int = 220): Paint {
        return Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = argb
            this.alpha = alpha
            style = Paint.Style.STROKE
            strokeWidth = width
        }
    }
}
