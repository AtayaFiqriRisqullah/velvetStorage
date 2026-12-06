package com.velvetstorage.notes.engine

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.pdf.PdfDocument
import android.graphics.pdf.PdfRenderer
import android.os.ParcelFileDescriptor
import com.velvetstorage.notes.data.model.InfiniteExportMode
import com.velvetstorage.notes.data.model.NoteDocument
import com.velvetstorage.notes.data.model.NotePage
import com.velvetstorage.notes.data.model.PageMode
import com.velvetstorage.notes.data.model.PageSizePreset
import com.velvetstorage.notes.data.model.PaperColor
import com.velvetstorage.notes.data.serializer.PdfMetadataHelper
import java.io.File
import java.io.FileOutputStream
import kotlin.math.ceil
import kotlin.math.max
import kotlin.math.roundToInt

data class PdfPageDim(
    val pageIndex: Int,
    val widthPt: Float,
    val heightPt: Float,
)

/**
 * Handles reading lecture PDFs via [PdfRenderer] and flattening/exporting handwritten
 * notes & PDF annotations into standard `.pdf` files via [PdfDocument] so they render
 * crisply in Velvet Storage Windows' Chrome PDFium viewer.
 */
object PdfEngine {

    fun inspectPdfPages(pdfFile: File): List<PdfPageDim> {
        if (!pdfFile.isFile || pdfFile.length() == 0L) return emptyList()
        return runCatching {
            ParcelFileDescriptor.open(pdfFile, ParcelFileDescriptor.MODE_READ_ONLY).use { pfd ->
                PdfRenderer(pfd).use { renderer ->
                    (0 until renderer.pageCount).map { idx ->
                        renderer.openPage(idx).use { page ->
                            PdfPageDim(
                                pageIndex = idx,
                                widthPt = page.width.toFloat().coerceAtLeast(72f),
                                heightPt = page.height.toFloat().coerceAtLeast(72f),
                            )
                        }
                    }
                }
            }
        }.getOrDefault(emptyList())
    }

    /**
     * Renders a single page from a lecture PDF onto a crisp ARGB_8888 [Bitmap] with a
     * white background (PdfRenderer outputs transparent backgrounds by default).
     */
    fun renderPdfPageBitmap(
        pdfFile: File,
        pageIndex: Int,
        targetWidthPx: Int = 1600,
    ): Bitmap? {
        if (!pdfFile.isFile || pdfFile.length() == 0L) return null
        return runCatching {
            ParcelFileDescriptor.open(pdfFile, ParcelFileDescriptor.MODE_READ_ONLY).use { pfd ->
                PdfRenderer(pfd).use { renderer ->
                    if (pageIndex !in 0 until renderer.pageCount) return null
                    renderer.openPage(pageIndex).use { page ->
                        val scale = (targetWidthPx.toFloat() / page.width.coerceAtLeast(1))
                            .coerceIn(0.75f, 3.5f)
                        val w = (page.width * scale).roundToInt().coerceIn(120, 3200)
                        val h = (page.height * scale).roundToInt().coerceIn(120, 4400)
                        val bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
                        bmp.eraseColor(Color.WHITE)
                        val matrix = Matrix().apply { postScale(scale, scale) }
                        page.render(bmp, null, matrix, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                        bmp
                    }
                }
            }
        }.getOrNull()
    }

    /**
     * Exports a [NoteDocument] to a standard `.pdf` file atomically:
     * - [PageMode.PAGED]: 1:1 A4/B5 pages with paper template + strokes + images + text.
     * - [PageMode.INFINITE]: Tight bounding box single proportional page (or tiled A4 pages).
     * - [PageMode.PDF_ANNOTATION]: Renders original untouched lecture PDF pages underneath
     *   vector strokes, highlighter, images, and text boxes.
     *
     * Appends `%VELVET_NOTE_ID:<uuid>` at the PDF tail for Windows Auto-Sort relink safety.
     */
    fun exportNoteToPdf(
        document: NoteDocument,
        outputPdfFile: File,
        assetsDir: File?,
        originalPdfFile: File? = null,
    ): Boolean {
        outputPdfFile.parentFile?.mkdirs()
        val tmpFile = File(outputPdfFile.parentFile, "${outputPdfFile.name}.tmp")
        val pdfDoc = PdfDocument()
        val remapDarkToLight = document.template.paperColor.isDark && document.exportMidnightAsLight
        val exportPaperColor = if (remapDarkToLight) PaperColor.WHITE else document.template.paperColor

        return try {
            when (document.mode) {
                PageMode.PAGED -> {
                    document.pages.forEachIndexed { idx, page ->
                        writePagedPage(
                            pdfDoc = pdfDoc,
                            pageNumber = idx + 1,
                            page = page,
                            document = document,
                            exportPaperColor = exportPaperColor,
                            remapDarkToLight = remapDarkToLight,
                            assetsDir = assetsDir,
                        )
                    }
                }

                PageMode.INFINITE -> {
                    val page = document.pages.firstOrNull() ?: NotePage(index = 0)
                    writeInfinitePages(
                        pdfDoc = pdfDoc,
                        page = page,
                        document = document,
                        exportPaperColor = exportPaperColor,
                        remapDarkToLight = remapDarkToLight,
                        assetsDir = assetsDir,
                    )
                }

                PageMode.PDF_ANNOTATION -> {
                    writeAnnotatedPdfPages(
                        pdfDoc = pdfDoc,
                        document = document,
                        originalPdfFile = originalPdfFile,
                        assetsDir = assetsDir,
                    )
                }
            }

            FileOutputStream(tmpFile).use { fos ->
                pdfDoc.writeTo(fos)
            }
            pdfDoc.close()

            // Append lightweight Velvet note_id trailer comment for Windows Auto-Sort tracking
            PdfMetadataHelper.appendVelvetNoteId(tmpFile, document.noteId)

            if (outputPdfFile.exists()) outputPdfFile.delete()
            if (!tmpFile.renameTo(outputPdfFile)) {
                tmpFile.copyTo(outputPdfFile, overwrite = true)
                tmpFile.delete()
            }
            true
        } catch (_: Throwable) {
            runCatching { pdfDoc.close() }
            runCatching { tmpFile.delete() }
            false
        }
    }

    private fun writePagedPage(
        pdfDoc: PdfDocument,
        pageNumber: Int,
        page: NotePage,
        document: NoteDocument,
        exportPaperColor: PaperColor,
        remapDarkToLight: Boolean,
        assetsDir: File?,
    ) {
        val w = page.widthPt.roundToInt().coerceAtLeast(100)
        val h = page.heightPt.roundToInt().coerceAtLeast(100)
        val info = PdfDocument.PageInfo.Builder(w, h, pageNumber).create()
        val pdfPage = pdfDoc.startPage(info)
        val canvas = pdfPage.canvas

        TemplateRenderer.drawPageBackground(
            canvas = canvas,
            widthPt = w.toFloat(),
            heightPt = h.toFloat(),
            config = document.template,
            overridePaperColor = exportPaperColor,
        )
        BrushRenderer.drawPageContents(
            canvas = canvas,
            page = page,
            assetsDir = assetsDir,
            remapDarkInkForLightPdf = remapDarkToLight,
        )
        pdfDoc.finishPage(pdfPage)
    }

    private fun writeInfinitePages(
        pdfDoc: PdfDocument,
        page: NotePage,
        document: NoteDocument,
        exportPaperColor: PaperColor,
        remapDarkToLight: Boolean,
        assetsDir: File?,
    ) {
        val bounds = StrokeGeometry.computePageContentBounds(page, marginPt = 40f)
            ?: SelectionBounds(0f, 0f, PageSizePreset.A4_PORTRAIT.widthPt, PageSizePreset.A4_PORTRAIT.heightPt)

        val contentW = max(bounds.width, PageSizePreset.A4_PORTRAIT.widthPt * 0.7f)
        val contentH = max(bounds.height, PageSizePreset.A4_PORTRAIT.heightPt * 0.5f)

        if (document.infiniteExportMode == InfiniteExportMode.SINGLE_PAGE) {
            val w = contentW.roundToInt().coerceIn(200, 4800)
            val h = contentH.roundToInt().coerceIn(200, 6400)
            val info = PdfDocument.PageInfo.Builder(w, h, 1).create()
            val pdfPage = pdfDoc.startPage(info)
            val canvas = pdfPage.canvas

            canvas.save()
            canvas.translate(-bounds.left, -bounds.top)
            TemplateRenderer.drawInfiniteBackground(
                canvas = canvas,
                worldBounds = RectF(bounds.left, bounds.top, bounds.left + w, bounds.top + h),
                config = document.template,
                overridePaperColor = exportPaperColor,
            )
            BrushRenderer.drawPageContents(
                canvas = canvas,
                page = page,
                assetsDir = assetsDir,
                remapDarkInkForLightPdf = remapDarkToLight,
            )
            canvas.restore()
            pdfDoc.finishPage(pdfPage)
        } else {
            // Tiled A4 portrait pages covering the entire infinite canvas bounding box
            val tileW = PageSizePreset.A4_PORTRAIT.widthPt
            val tileH = PageSizePreset.A4_PORTRAIT.heightPt
            val cols = max(1, ceil(contentW / tileW).toInt())
            val rows = max(1, ceil(contentH / tileH).toInt())
            var pageNo = 1
            for (r in 0 until rows) {
                for (c in 0 until cols) {
                    val ox = bounds.left + c * tileW
                    val oy = bounds.top + r * tileH
                    val info = PdfDocument.PageInfo.Builder(tileW.roundToInt(), tileH.roundToInt(), pageNo++).create()
                    val pdfPage = pdfDoc.startPage(info)
                    val canvas = pdfPage.canvas
                    canvas.save()
                    canvas.translate(-ox, -oy)
                    TemplateRenderer.drawInfiniteBackground(
                        canvas = canvas,
                        worldBounds = RectF(ox, oy, ox + tileW, oy + tileH),
                        config = document.template,
                        overridePaperColor = exportPaperColor,
                    )
                    BrushRenderer.drawPageContents(
                        canvas = canvas,
                        page = page,
                        assetsDir = assetsDir,
                        remapDarkInkForLightPdf = remapDarkToLight,
                    )
                    canvas.restore()
                    pdfDoc.finishPage(pdfPage)
                }
            }
        }
    }

    private fun writeAnnotatedPdfPages(
        pdfDoc: PdfDocument,
        document: NoteDocument,
        originalPdfFile: File?,
        assetsDir: File?,
    ) {
        val pfd = if (originalPdfFile != null && originalPdfFile.isFile) {
            runCatching {
                ParcelFileDescriptor.open(originalPdfFile, ParcelFileDescriptor.MODE_READ_ONLY)
            }.getOrNull()
        } else null

        val renderer = pfd?.let { runCatching { PdfRenderer(it) }.getOrNull() }
        val imgPaint = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)

        try {
            document.pages.forEachIndexed { idx, page ->
                val w = page.widthPt.roundToInt().coerceAtLeast(100)
                val h = page.heightPt.roundToInt().coerceAtLeast(100)
                val info = PdfDocument.PageInfo.Builder(w, h, idx + 1).create()
                val pdfPage = pdfDoc.startPage(info)
                val canvas = pdfPage.canvas

                val pdfIdx = page.pdfPageIndex
                if (renderer != null && pdfIdx != null && pdfIdx in 0 until renderer.pageCount) {
                    renderer.openPage(pdfIdx).use { srcPage ->
                        // Render original PDF page at 2x (144+ DPI crisp text/slides)
                        val scale = 2.0f
                        val bw = (w * scale).roundToInt().coerceIn(200, 2600)
                        val bh = (h * scale).roundToInt().coerceIn(200, 3400)
                        val bmp = Bitmap.createBitmap(bw, bh, Bitmap.Config.ARGB_8888)
                        bmp.eraseColor(Color.WHITE)
                        val m = Matrix().apply {
                            postScale(bw.toFloat() / srcPage.width.coerceAtLeast(1), bh.toFloat() / srcPage.height.coerceAtLeast(1))
                        }
                        srcPage.render(bmp, null, m, PdfRenderer.Page.RENDER_MODE_FOR_PRINT)
                        canvas.drawBitmap(bmp, null, RectF(0f, 0f, w.toFloat(), h.toFloat()), imgPaint)
                        bmp.recycle()
                    }
                } else {
                    // Additional blank/ruled note page inserted inside an annotated lecture PDF!
                    TemplateRenderer.drawPageBackground(
                        canvas = canvas,
                        widthPt = w.toFloat(),
                        heightPt = h.toFloat(),
                        config = document.template,
                    )
                }

                // Draw vector annotations directly on top of the original PDF slide
                BrushRenderer.drawPageContents(
                    canvas = canvas,
                    page = page,
                    assetsDir = assetsDir,
                    remapDarkInkForLightPdf = false,
                )
                pdfDoc.finishPage(pdfPage)
            }
        } finally {
            runCatching { renderer?.close() }
            runCatching { pfd?.close() }
        }
    }
}
