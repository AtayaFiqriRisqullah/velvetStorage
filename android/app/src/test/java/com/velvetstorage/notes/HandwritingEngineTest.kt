package com.velvetstorage.notes

import com.velvetstorage.notes.data.model.CanvasImageItem
import com.velvetstorage.notes.data.model.CanvasTextBox
import com.velvetstorage.notes.data.model.NotePage
import com.velvetstorage.notes.data.model.PageMode
import com.velvetstorage.notes.data.model.PenTool
import com.velvetstorage.notes.data.model.StrokePoint
import com.velvetstorage.notes.data.model.VectorStroke
import com.velvetstorage.notes.engine.LassoController
import com.velvetstorage.notes.engine.RecognizedShapeType
import com.velvetstorage.notes.engine.ShapeRecognizer
import com.velvetstorage.notes.engine.StrokeGeometry
import com.velvetstorage.notes.engine.UndoRedoManager
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

class HandwritingEngineTest {

    @Test
    fun shapeRecognizer_detectsLineCircleRectangleTriangleAndArrow() {
        // 1. Straight Line (slightly wobbly horizontal)
        val linePts = (0..20).map { i ->
            StrokePoint(x = 50f + i * 10f, y = 100f + (if (i % 2 == 0) 1.5f else -1.5f))
        }
        val lineRes = ShapeRecognizer.recognize(linePts)
        assertNotNull(lineRes)
        assertEquals(RecognizedShapeType.LINE, lineRes!!.type)

        // 2. Circle
        val circlePts = (0..48).map { i ->
            val a = 2.0 * PI * i / 48.0
            StrokePoint(x = 200f + (cos(a) * 80f).toFloat(), y = 200f + (sin(a) * 80f).toFloat())
        }
        val circleRes = ShapeRecognizer.recognize(circlePts)
        assertNotNull(circleRes)
        assertEquals(RecognizedShapeType.CIRCLE, circleRes!!.type)

        // 3. Rectangle
        val rectPts = mutableListOf<StrokePoint>()
        for (i in 0..10) rectPts.add(StrokePoint(50f + i * 16f, 50f))
        for (i in 1..10) rectPts.add(StrokePoint(210f, 50f + i * 10f))
        for (i in 1..10) rectPts.add(StrokePoint(210f - i * 16f, 150f))
        for (i in 1..10) rectPts.add(StrokePoint(50f, 150f - i * 10f))
        val rectRes = ShapeRecognizer.recognize(rectPts)
        assertNotNull(rectRes)
        assertEquals(RecognizedShapeType.RECTANGLE, rectRes!!.type)

        // 4. Triangle
        val triPts = mutableListOf<StrokePoint>()
        val v1 = StrokePoint(150f, 40f)
        val v2 = StrokePoint(260f, 200f)
        val v3 = StrokePoint(40f, 200f)
        fun addEdge(a: StrokePoint, b: StrokePoint) {
            for (i in 0..12) {
                val t = i / 12f
                triPts.add(StrokePoint(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t))
            }
        }
        addEdge(v1, v2)
        addEdge(v2, v3)
        addEdge(v3, v1)
        val triRes = ShapeRecognizer.recognize(triPts)
        assertNotNull(triRes)
        assertEquals(RecognizedShapeType.TRIANGLE, triRes!!.type)

        // 5. Arrow (shaft + backward barb)
        val arrowPts = mutableListOf<StrokePoint>()
        for (i in 0..18) arrowPts.add(StrokePoint(40f + i * 10f, 120f))
        for (i in 1..5) arrowPts.add(StrokePoint(220f - i * 6f, 120f - i * 5f))
        val arrowRes = ShapeRecognizer.recognize(arrowPts)
        assertNotNull(arrowRes)
        assertEquals(RecognizedShapeType.ARROW, arrowRes!!.type)
    }

    @Test
    fun lassoController_selectsTranslatesScalesRecolorsDuplicatesAndDeletes() {
        val s1 = VectorStroke(
            id = "s1",
            colorArgb = 0xFF000000.toInt(),
            points = listOf(StrokePoint(100f, 100f), StrokePoint(140f, 120f)),
        )
        val s2 = VectorStroke(
            id = "s2",
            colorArgb = 0xFF000000.toInt(),
            points = listOf(StrokePoint(400f, 400f), StrokePoint(450f, 420f)),
        )
        val tb = CanvasTextBox(id = "t1", text = "Node A", x = 105f, y = 110f, width = 80f)
        val page = NotePage(index = 0, strokes = listOf(s1, s2), textBoxes = listOf(tb))

        // Lasso polygon encloses s1 and t1, excludes s2
        val poly = listOf(
            StrokePoint(80f, 80f),
            StrokePoint(220f, 80f),
            StrokePoint(220f, 180f),
            StrokePoint(80f, 180f),
        )
        val sel = LassoController.selectByPolygon(page, poly)
        assertEquals(setOf("s1"), sel.strokeIds)
        assertEquals(setOf("t1"), sel.textBoxIds)
        assertEquals(2, sel.itemCount)

        // Translate
        val (movedPage, movedSel) = LassoController.translate(page, sel, 30f, 20f)
        assertEquals(130f, movedPage.strokes[0].points[0].x, 0.01f)
        assertEquals(120f, movedPage.strokes[0].points[0].y, 0.01f)
        assertEquals(400f, movedPage.strokes[1].points[0].x, 0.01f) // untouched!

        // Recolor
        val cyan = 0xFF16CFFB.toInt()
        val recolored = LassoController.recolor(movedPage, movedSel, cyan)
        assertEquals(cyan, recolored.strokes[0].colorArgb)
        assertEquals(cyan, recolored.textBoxes[0].colorArgb)

        // Duplicate
        val (dupPage, dupSel) = LassoController.duplicate(recolored, movedSel, 20f, 20f)
        assertEquals(3, dupPage.strokes.size)
        assertEquals(2, dupPage.textBoxes.size)
        assertNotEquals(movedSel.strokeIds, dupSel.strokeIds)

        // Delete duplicated selection
        val afterDelete = LassoController.delete(dupPage, dupSel)
        assertEquals(2, afterDelete.strokes.size)
        assertEquals(1, afterDelete.textBoxes.size)
    }

    @Test
    fun lasso_cutCopyPasteAcrossPages_preservesLayoutClampsAndAssignsFreshIds() {
        val stroke = VectorStroke(
            id = "orig-stroke",
            colorArgb = 0xFF16CFFB.toInt(),
            baseWidth = 3f,
            points = listOf(StrokePoint(420f, 520f), StrokePoint(480f, 560f)),
        )
        val textBox = CanvasTextBox(
            id = "orig-text",
            text = "Rumus",
            x = 425f,
            y = 530f,
            width = 90f,
        )
        val image = CanvasImageItem(
            id = "orig-img",
            assetSha256 = "abc123",
            x = 430f,
            y = 540f,
            width = 60f,
            height = 40f,
        )
        val sourcePage = NotePage(
            index = 0,
            widthPt = 595f,
            heightPt = 842f,
            strokes = listOf(stroke),
            textBoxes = listOf(textBox),
            images = listOf(image),
        )
        val poly = listOf(
            StrokePoint(400f, 500f),
            StrokePoint(540f, 500f),
            StrokePoint(540f, 610f),
            StrokePoint(400f, 610f),
        )
        val sel = LassoController.selectByPolygon(sourcePage, poly)
        assertEquals(3, sel.itemCount)

        // 1. Copy & paste onto another A4 page -> exact coordinates preserved, fresh UUIDs
        val copied = LassoController.extractClipboard(
            page = sourcePage,
            selection = sel,
            sourceNoteId = "note-1",
            sourcePageIndex = 0,
            wasCut = false,
        )
        assertNotNull(copied)
        assertEquals(3, copied!!.itemCount)

        val targetPage = NotePage(index = 1, widthPt = 595f, heightPt = 842f)
        val (pastedOther, pastedSel) = LassoController.pasteClipboard(
            page = targetPage,
            clipboard = copied,
            pageMode = PageMode.PAGED,
            targetNoteId = "note-1",
            targetPageIndex = 1,
        )
        assertEquals(1, pastedOther.strokes.size)
        assertEquals(1, pastedOther.textBoxes.size)
        assertEquals(1, pastedOther.images.size)
        assertNotEquals("orig-stroke", pastedOther.strokes[0].id)
        assertNotEquals("orig-text", pastedOther.textBoxes[0].id)
        assertNotEquals("orig-img", pastedOther.images[0].id)
        assertEquals(420f, pastedOther.strokes[0].points[0].x, 0.01f)
        assertEquals(520f, pastedOther.strokes[0].points[0].y, 0.01f)
        assertEquals(3, pastedSel.itemCount)

        // 2. Paste onto a smaller page -> cleanly clamped within destination bounds
        val narrowPage = NotePage(index = 2, widthPt = 300f, heightPt = 400f)
        val (clampedPage, clampedSel) = LassoController.pasteClipboard(
            page = narrowPage,
            clipboard = copied,
            pageMode = PageMode.PAGED,
            targetNoteId = "note-1",
            targetPageIndex = 2,
        )
        assertNotNull(clampedSel.bounds)
        assertTrue(clampedSel.bounds!!.right <= 300f - 11.9f)
        assertTrue(clampedSel.bounds!!.bottom <= 400f - 11.9f)
        assertTrue(clampedSel.bounds!!.left >= 11.9f)
        assertTrue(clampedSel.bounds!!.top >= 11.9f)
        assertEquals(1, clampedPage.strokes.size)

        // 3. Same-page copy paste -> offsets by +24pt so it's visible
        val (samePagePasted, _) = LassoController.pasteClipboard(
            page = sourcePage,
            clipboard = copied,
            pageMode = PageMode.PAGED,
            targetNoteId = "note-1",
            targetPageIndex = 0,
        )
        assertEquals(2, samePagePasted.strokes.size)
        assertEquals(444f, samePagePasted.strokes[1].points[0].x, 0.01f)
        assertEquals(544f, samePagePasted.strokes[1].points[0].y, 0.01f)

        // 4. Cut removes from source & Infinite mode centers paste on viewport center
        val cutClip = LassoController.extractClipboard(
            page = sourcePage,
            selection = sel,
            sourceNoteId = "note-1",
            sourcePageIndex = 0,
            wasCut = true,
        )!!
        val afterCut = LassoController.delete(sourcePage, sel)
        assertTrue(afterCut.strokes.isEmpty())
        assertTrue(afterCut.textBoxes.isEmpty())
        assertTrue(afterCut.images.isEmpty())

        val infinitePage = NotePage(index = 0, widthPt = 1600f, heightPt = 2200f)
        val (_, infSel) = LassoController.pasteClipboard(
            page = infinitePage,
            clipboard = cutClip,
            pageMode = PageMode.INFINITE,
            targetNoteId = "note-2",
            targetPageIndex = 0,
            viewportCenterX = 900f,
            viewportCenterY = 1100f,
        )
        assertNotNull(infSel.bounds)
        assertEquals(900f, infSel.bounds!!.centerX, 1.0f)
        assertEquals(1100f, infSel.bounds!!.centerY, 1.0f)
    }

    @Test
    fun strokeGeometry_areaEraserSplitsStrokeIntoSubStrokesAndRemapsMidnightInk() {
        val longLine = VectorStroke(
            id = "long-1",
            tool = PenTool.BALLPOINT,
            colorArgb = 0xFFF0FAFF.toInt(),
            baseWidth = 3f,
            points = (0..20).map { i -> StrokePoint(x = i * 10f, y = 50f) },
        )
        assertTrue(StrokeGeometry.hitTestStroke(longLine, 100f, 52f, eraserRadius = 10f))
        assertFalse(StrokeGeometry.hitTestStroke(longLine, 100f, 120f, eraserRadius = 10f))

        // Erasing middle at x=100 splits 1 stroke into 2 editable vector sub-strokes!
        val split = StrokeGeometry.eraseStrokeInRadius(longLine, 100f, 50f, eraserRadius = 15f)
        assertNotNull(split)
        assertEquals(2, split!!.size)
        assertTrue(split[0].points.last().x < 90f)
        assertTrue(split[1].points.first().x > 110f)

        // Midnight white ink remaps to dark navy for light printable PDF export
        val remapped = StrokeGeometry.remapInkColorForLightExport(0xFFF0FAFF.toInt(), PenTool.BALLPOINT)
        assertEquals(0xFF102A43.toInt(), remapped)
    }

    @Test
    fun undoRedoManager_restoresAndClearsRedoOnNewEdit() {
        val mgr = UndoRedoManager()
        val p0 = NotePage(index = 0, strokes = emptyList())
        val p1 = p0.copy(strokes = listOf(VectorStroke(id = "a", points = listOf(StrokePoint(1f, 1f)))))
        val p2 = p1.copy(strokes = p1.strokes + VectorStroke(id = "b", points = listOf(StrokePoint(2f, 2f))))

        mgr.recordBeforeChange(p0)
        mgr.recordBeforeChange(p1)

        val undo1 = mgr.undo(p2)
        assertEquals(1, undo1!!.strokes.size)
        assertTrue(mgr.canRedo)

        val redo1 = mgr.redo(undo1)
        assertEquals(2, redo1!!.strokes.size)

        val undo2 = mgr.undo(redo1)
        val pBranch = undo2!!.copy(strokes = listOf(VectorStroke(id = "c", points = listOf(StrokePoint(9f, 9f)))))
        mgr.recordBeforeChange(undo2)
        assertFalse(mgr.canRedo)
        assertEquals(1, pBranch.strokes.size)
    }
}
