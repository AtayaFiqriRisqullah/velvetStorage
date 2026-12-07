package com.velvetstorage.notes.engine

import com.velvetstorage.notes.data.model.CanvasImageItem
import com.velvetstorage.notes.data.model.CanvasTextBox
import com.velvetstorage.notes.data.model.NotePage
import com.velvetstorage.notes.data.model.PageMode
import com.velvetstorage.notes.data.model.StrokePoint
import com.velvetstorage.notes.data.model.VectorStroke
import java.util.UUID

data class SelectionBounds(
    val left: Float,
    val top: Float,
    val right: Float,
    val bottom: Float,
) {
    val width: Float get() = (right - left).coerceAtLeast(1f)
    val height: Float get() = (bottom - top).coerceAtLeast(1f)
    val centerX: Float get() = (left + right) * 0.5f
    val centerY: Float get() = (top + bottom) * 0.5f

    fun contains(x: Float, y: Float, padding: Float = 16f): Boolean {
        return x in (left - padding)..(right + padding) &&
            y in (top - padding)..(bottom + padding)
    }
}

data class LassoSelection(
    val strokeIds: Set<String> = emptySet(),
    val textBoxIds: Set<String> = emptySet(),
    val imageIds: Set<String> = emptySet(),
    val bounds: SelectionBounds? = null,
) {
    val isEmpty: Boolean
        get() = strokeIds.isEmpty() && textBoxIds.isEmpty() && imageIds.isEmpty()

    val itemCount: Int
        get() = strokeIds.size + textBoxIds.size + imageIds.size
}

/**
 * Immutable vector clipboard supporting Cut / Copy / Paste across pages and across notes.
 */
data class LassoClipboard(
    val strokes: List<VectorStroke> = emptyList(),
    val textBoxes: List<CanvasTextBox> = emptyList(),
    val images: List<CanvasImageItem> = emptyList(),
    val bounds: SelectionBounds? = null,
    val sourceNoteId: String = "",
    val sourcePageIndex: Int = -1,
    val wasCut: Boolean = false,
) {
    val isEmpty: Boolean
        get() = strokes.isEmpty() && textBoxes.isEmpty() && images.isEmpty()

    val itemCount: Int
        get() = strokes.size + textBoxes.size + images.size
}

/**
 * Pure Kotlin Lasso selection & manipulation engine supporting:
 * - Freehand polygon selection (ray-casting point-in-polygon)
 * - Translate (drag-to-move)
 * - Uniform Scale around selection center
 * - Batch Recolor (strokes + text boxes)
 * - Duplicate with offset
 * - Cross-page Cut / Copy / Paste (`extractClipboard` + `pasteClipboard`)
 * - Delete selection
 */
object LassoController {

    fun isPointInPolygon(x: Float, y: Float, polygon: List<StrokePoint>): Boolean {
        if (polygon.size < 3) return false
        var inside = false
        var j = polygon.lastIndex
        for (i in polygon.indices) {
            val xi = polygon[i].x
            val yi = polygon[i].y
            val xj = polygon[j].x
            val yj = polygon[j].y
            val intersects = ((yi > y) != (yj > y)) &&
                (x < (xj - xi) * (y - yi) / ((yj - yi).takeIf { it != 0f } ?: 1e-6f) + xi)
            if (intersects) inside = !inside
            j = i
        }
        return inside
    }

    fun selectByPolygon(page: NotePage, polygon: List<StrokePoint>): LassoSelection {
        if (polygon.size < 3) return LassoSelection()

        val selectedStrokes = mutableSetOf<String>()
        for (stroke in page.strokes) {
            if (stroke.points.isEmpty()) continue
            var insideCount = 0
            for (pt in stroke.points) {
                if (isPointInPolygon(pt.x, pt.y, polygon)) {
                    insideCount++
                }
            }
            // Select stroke if >= 40% of its points lie inside the lasso loop
            if (insideCount.toFloat() / stroke.points.size >= 0.40f) {
                selectedStrokes.add(stroke.id)
            }
        }

        val selectedTexts = mutableSetOf<String>()
        for (tb in page.textBoxes) {
            val cx = tb.x + tb.width * 0.5f
            val cy = tb.y + tb.fontSizeSp * 0.8f
            if (isPointInPolygon(cx, cy, polygon) || isPointInPolygon(tb.x, tb.y, polygon)) {
                selectedTexts.add(tb.id)
            }
        }

        val selectedImages = mutableSetOf<String>()
        for (img in page.images) {
            val cx = img.x + img.width * 0.5f
            val cy = img.y + img.height * 0.5f
            if (isPointInPolygon(cx, cy, polygon)) {
                selectedImages.add(img.id)
            }
        }

        val partial = LassoSelection(selectedStrokes, selectedTexts, selectedImages)
        return partial.copy(bounds = computeBounds(page, partial))
    }

    fun computeBounds(page: NotePage, selection: LassoSelection): SelectionBounds? {
        if (selection.isEmpty) return null
        var left = Float.POSITIVE_INFINITY
        var top = Float.POSITIVE_INFINITY
        var right = Float.NEGATIVE_INFINITY
        var bottom = Float.NEGATIVE_INFINITY

        for (stroke in page.strokes) {
            if (stroke.id !in selection.strokeIds) continue
            val pad = stroke.baseWidth * 0.5f
            for (pt in stroke.points) {
                if (pt.x - pad < left) left = pt.x - pad
                if (pt.y - pad < top) top = pt.y - pad
                if (pt.x + pad > right) right = pt.x + pad
                if (pt.y + pad > bottom) bottom = pt.y + pad
            }
        }

        for (tb in page.textBoxes) {
            if (tb.id !in selection.textBoxIds) continue
            val lines = tb.text.lines().size.coerceAtLeast(1)
            val estHeight = lines * tb.fontSizeSp * 1.45f
            if (tb.x < left) left = tb.x
            if (tb.y < top) top = tb.y
            if (tb.x + tb.width > right) right = tb.x + tb.width
            if (tb.y + estHeight > bottom) bottom = tb.y + estHeight
        }

        for (img in page.images) {
            if (img.id !in selection.imageIds) continue
            if (img.x < left) left = img.x
            if (img.y < top) top = img.y
            if (img.x + img.width > right) right = img.x + img.width
            if (img.y + img.height > bottom) bottom = img.y + img.height
        }

        if (!left.isFinite() || !top.isFinite()) return null
        return SelectionBounds(left, top, right, bottom)
    }

    fun translate(
        page: NotePage,
        selection: LassoSelection,
        dx: Float,
        dy: Float,
    ): Pair<NotePage, LassoSelection> {
        if (selection.isEmpty || (dx == 0f && dy == 0f)) return page to selection

        val updatedPage = page.copy(
            strokes = page.strokes.map { s ->
                if (s.id in selection.strokeIds) {
                    s.copy(points = s.points.map { p -> p.copy(x = p.x + dx, y = p.y + dy) })
                } else s
            },
            textBoxes = page.textBoxes.map { tb ->
                if (tb.id in selection.textBoxIds) tb.copy(x = tb.x + dx, y = tb.y + dy) else tb
            },
            images = page.images.map { img ->
                if (img.id in selection.imageIds) img.copy(x = img.x + dx, y = img.y + dy) else img
            },
        )
        return updatedPage to selection.copy(bounds = computeBounds(updatedPage, selection))
    }

    fun scale(
        page: NotePage,
        selection: LassoSelection,
        scaleFactor: Float,
    ): Pair<NotePage, LassoSelection> {
        val bounds = selection.bounds ?: computeBounds(page, selection) ?: return page to selection
        val factor = scaleFactor.coerceIn(0.25f, 4.0f)
        val cx = bounds.centerX
        val cy = bounds.centerY

        val updatedPage = page.copy(
            strokes = page.strokes.map { s ->
                if (s.id in selection.strokeIds) {
                    s.copy(
                        baseWidth = (s.baseWidth * factor).coerceIn(0.8f, 64f),
                        points = s.points.map { p ->
                            p.copy(
                                x = cx + (p.x - cx) * factor,
                                y = cy + (p.y - cy) * factor,
                            )
                        },
                    )
                } else s
            },
            textBoxes = page.textBoxes.map { tb ->
                if (tb.id in selection.textBoxIds) {
                    tb.copy(
                        x = cx + (tb.x - cx) * factor,
                        y = cy + (tb.y - cy) * factor,
                        width = (tb.width * factor).coerceAtLeast(48f),
                        fontSizeSp = (tb.fontSizeSp * factor).coerceIn(8f, 72f),
                    )
                } else tb
            },
            images = page.images.map { img ->
                if (img.id in selection.imageIds) {
                    img.copy(
                        x = cx + (img.x - cx) * factor,
                        y = cy + (img.y - cy) * factor,
                        width = (img.width * factor).coerceAtLeast(32f),
                        height = (img.height * factor).coerceAtLeast(32f),
                    )
                } else img
            },
        )
        return updatedPage to selection.copy(bounds = computeBounds(updatedPage, selection))
    }

    fun recolor(
        page: NotePage,
        selection: LassoSelection,
        newColorArgb: Int,
    ): NotePage {
        if (selection.isEmpty) return page
        return page.copy(
            strokes = page.strokes.map { s ->
                if (s.id in selection.strokeIds) s.copy(colorArgb = newColorArgb) else s
            },
            textBoxes = page.textBoxes.map { tb ->
                if (tb.id in selection.textBoxIds) tb.copy(colorArgb = newColorArgb) else tb
            },
        )
    }

    fun duplicate(
        page: NotePage,
        selection: LassoSelection,
        offsetX: Float = 24f,
        offsetY: Float = 24f,
    ): Pair<NotePage, LassoSelection> {
        if (selection.isEmpty) return page to selection

        val newStrokes = page.strokes
            .filter { it.id in selection.strokeIds }
            .map { s ->
                s.copy(
                    id = UUID.randomUUID().toString(),
                    points = s.points.map { p -> p.copy(x = p.x + offsetX, y = p.y + offsetY) },
                )
            }
        val newTextBoxes = page.textBoxes
            .filter { it.id in selection.textBoxIds }
            .map { tb ->
                tb.copy(
                    id = UUID.randomUUID().toString(),
                    x = tb.x + offsetX,
                    y = tb.y + offsetY,
                )
            }
        val newImages = page.images
            .filter { it.id in selection.imageIds }
            .map { img ->
                img.copy(
                    id = UUID.randomUUID().toString(),
                    x = img.x + offsetX,
                    y = img.y + offsetY,
                )
            }

        val updatedPage = page.copy(
            strokes = page.strokes + newStrokes,
            textBoxes = page.textBoxes + newTextBoxes,
            images = page.images + newImages,
        )
        val newSelection = LassoSelection(
            strokeIds = newStrokes.map { it.id }.toSet(),
            textBoxIds = newTextBoxes.map { it.id }.toSet(),
            imageIds = newImages.map { it.id }.toSet(),
        )
        return updatedPage to newSelection.copy(bounds = computeBounds(updatedPage, newSelection))
    }

    fun delete(page: NotePage, selection: LassoSelection): NotePage {
        if (selection.isEmpty) return page
        return page.copy(
            strokes = page.strokes.filterNot { it.id in selection.strokeIds },
            textBoxes = page.textBoxes.filterNot { it.id in selection.textBoxIds },
            images = page.images.filterNot { it.id in selection.imageIds },
        )
    }

    fun extractClipboard(
        page: NotePage,
        selection: LassoSelection,
        sourceNoteId: String = "",
        sourcePageIndex: Int = -1,
        wasCut: Boolean = false,
    ): LassoClipboard? {
        if (selection.isEmpty) return null
        val strokes = page.strokes
            .filter { it.id in selection.strokeIds }
            .map { s -> s.copy(points = s.points.map { p -> p.copy() }) }
        val textBoxes = page.textBoxes
            .filter { it.id in selection.textBoxIds }
            .map { it.copy() }
        val images = page.images
            .filter { it.id in selection.imageIds }
            .map { it.copy() }
        if (strokes.isEmpty() && textBoxes.isEmpty() && images.isEmpty()) return null
        return LassoClipboard(
            strokes = strokes,
            textBoxes = textBoxes,
            images = images,
            bounds = selection.bounds ?: computeBounds(page, selection),
            sourceNoteId = sourceNoteId,
            sourcePageIndex = sourcePageIndex,
            wasCut = wasCut,
        )
    }

    fun pasteClipboard(
        page: NotePage,
        clipboard: LassoClipboard,
        pageMode: PageMode = PageMode.PAGED,
        targetNoteId: String = "",
        targetPageIndex: Int = -1,
        viewportCenterX: Float = 280f,
        viewportCenterY: Float = 320f,
        samePageOffset: Float = 24f,
    ): Pair<NotePage, LassoSelection> {
        if (clipboard.isEmpty) return page to LassoSelection()

        val samePage = targetNoteId.isNotBlank() &&
            clipboard.sourceNoteId == targetNoteId &&
            clipboard.sourcePageIndex == targetPageIndex

        var dx = 0f
        var dy = 0f
        val b = clipboard.bounds
        if (b != null) {
            if (pageMode == PageMode.INFINITE) {
                if (samePage && !clipboard.wasCut) {
                    dx = samePageOffset
                    dy = samePageOffset
                } else {
                    dx = viewportCenterX - b.centerX
                    dy = viewportCenterY - b.centerY
                }
            } else {
                if (samePage && !clipboard.wasCut) {
                    dx = samePageOffset
                    dy = samePageOffset
                }
                val margin = 12f
                val pw = page.widthPt.coerceAtLeast(60f)
                val ph = page.heightPt.coerceAtLeast(60f)
                if (b.right + dx > pw - margin) {
                    dx -= (b.right + dx) - (pw - margin)
                }
                if (b.left + dx < margin) {
                    dx += margin - (b.left + dx)
                }
                if (b.bottom + dy > ph - margin) {
                    dy -= (b.bottom + dy) - (ph - margin)
                }
                if (b.top + dy < margin) {
                    dy += margin - (b.top + dy)
                }
            }
        }

        val newStrokes = clipboard.strokes.map { s ->
            s.copy(
                id = UUID.randomUUID().toString(),
                points = s.points.map { p -> p.copy(x = p.x + dx, y = p.y + dy) },
            )
        }
        val newTextBoxes = clipboard.textBoxes.map { tb ->
            tb.copy(
                id = UUID.randomUUID().toString(),
                x = tb.x + dx,
                y = tb.y + dy,
            )
        }
        val newImages = clipboard.images.map { img ->
            img.copy(
                id = UUID.randomUUID().toString(),
                x = img.x + dx,
                y = img.y + dy,
            )
        }

        val updatedPage = page.copy(
            strokes = page.strokes + newStrokes,
            textBoxes = page.textBoxes + newTextBoxes,
            images = page.images + newImages,
        )
        val newSelection = LassoSelection(
            strokeIds = newStrokes.map { it.id }.toSet(),
            textBoxIds = newTextBoxes.map { it.id }.toSet(),
            imageIds = newImages.map { it.id }.toSet(),
        )
        return updatedPage to newSelection.copy(bounds = computeBounds(updatedPage, newSelection))
    }
}
