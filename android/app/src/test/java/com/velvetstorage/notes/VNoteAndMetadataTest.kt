package com.velvetstorage.notes

import com.velvetstorage.notes.data.model.AcademicFolderHelper
import com.velvetstorage.notes.data.model.CanvasImageItem
import com.velvetstorage.notes.data.model.CanvasTextBox
import com.velvetstorage.notes.data.model.NoteDocument
import com.velvetstorage.notes.data.model.NotePage
import com.velvetstorage.notes.data.model.PageMode
import com.velvetstorage.notes.data.model.PageSizePreset
import com.velvetstorage.notes.data.model.PageTemplateConfig
import com.velvetstorage.notes.data.model.PaperColor
import com.velvetstorage.notes.data.model.PaperTemplate
import com.velvetstorage.notes.data.model.PenTool
import com.velvetstorage.notes.data.model.StrokePoint
import com.velvetstorage.notes.data.model.VectorStroke
import com.velvetstorage.notes.data.serializer.PdfMetadataHelper
import com.velvetstorage.notes.data.serializer.VNoteCodec
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class VNoteAndMetadataTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    @Test
    fun vnoteCodec_roundTripAndCompactPointQuantization() {
        val stroke = VectorStroke(
            id = "stroke-1",
            tool = PenTool.FOUNTAIN,
            colorArgb = 0xFF16CFFB.toInt(),
            baseWidth = 3.2f,
            opacity = 1.0f,
            points = listOf(
                StrokePoint(12.3456f, 99.876f, 0.72345f, 0.4129f, 8),
                StrokePoint(18.12f, 105.04f, 0.8911f, 0.3881f, 12),
            ),
        )
        val doc = NoteDocument(
            noteId = "note-uuid-1234",
            title = "Catatan OSPF",
            linkedPdfRelPath = "Semester_3/JarKom/Catatan OSPF.pdf",
            mode = PageMode.PAGED,
            pageSizePreset = PageSizePreset.A4_PORTRAIT,
            template = PageTemplateConfig(
                style = PaperTemplate.CORNELL,
                paperColor = PaperColor.MIDNIGHT,
                spacingMm = 7f,
            ),
            exportMidnightAsLight = true,
            pages = listOf(
                NotePage(
                    index = 0,
                    strokes = listOf(stroke),
                    images = listOf(
                        CanvasImageItem(
                            id = "img-1",
                            assetSha256 = "abcdef0123456789",
                            x = 40f,
                            y = 60f,
                            width = 200f,
                            height = 150f,
                        )
                    ),
                    textBoxes = listOf(
                        CanvasTextBox(
                            id = "tb-1",
                            text = "Dijkstra SPF",
                            x = 120f,
                            y = 30f,
                            isBold = true,
                        )
                    ),
                )
            ),
        )

        val encoded = VNoteCodec.encodeNote(doc)
        // Compact point array representation `[12.3,99.9,0.723,0.413,8.0]`
        assertTrue("Expected compact numeric point array in JSON: $encoded", encoded.contains("[12.3,99.9"))

        val decoded = VNoteCodec.decodeNote(encoded)
        assertEquals(doc.noteId, decoded.noteId)
        assertEquals(doc.title, decoded.title)
        assertEquals(doc.linkedPdfRelPath, decoded.linkedPdfRelPath)
        assertEquals(PaperTemplate.CORNELL, decoded.template.style)
        assertEquals(PaperColor.MIDNIGHT, decoded.template.paperColor)
        assertTrue(decoded.exportMidnightAsLight)
        assertEquals(1, decoded.pages.size)
        assertEquals(1, decoded.pages[0].strokes.size)
        assertEquals(12.3f, decoded.pages[0].strokes[0].points[0].x, 0.05f)
        assertEquals(99.9f, decoded.pages[0].strokes[0].points[0].y, 0.05f)
        assertEquals(0.723f, decoded.pages[0].strokes[0].points[0].pressure, 0.002f)
        assertEquals("Dijkstra SPF", decoded.pages[0].textBoxes[0].text)
        assertEquals("abcdef0123456789", decoded.pages[0].images[0].assetSha256)
    }

    @Test
    fun pdfMetadataHelper_appendsAndExtractsNoteId() {
        val pdf = tempFolder.newFile("sample.pdf")
        pdf.writeText("%PDF-1.4\n1 0 obj <<>> endobj\n%%EOF\n", Charsets.US_ASCII)

        val noteId = "550e8400-e29b-41d4-a716-446655440000"
        PdfMetadataHelper.appendVelvetNoteId(pdf, noteId)
        assertEquals(noteId, PdfMetadataHelper.extractVelvetNoteId(pdf))

        // Idempotent second append does not duplicate
        val lenAfterFirst = pdf.length()
        PdfMetadataHelper.appendVelvetNoteId(pdf, noteId)
        assertEquals(lenAfterFirst, pdf.length())
    }

    @Test
    fun academicFolderHelper_matchesWindowsCourseAndIgnoreRules() {
        val meta1 = AcademicFolderHelper.detectAcademicMetadata("Semester_3/JarKom/Catatan_OSPF.pdf")
        assertEquals("Semester 3", meta1.semesterLabel)
        assertEquals(3, meta1.semesterNum)
        assertEquals("JarKom", meta1.courseName)
        assertFalse(meta1.isAdmin)
        assertEquals("III", AcademicFolderHelper.toRoman(meta1.semesterNum))

        val metaAdmin = AcademicFolderHelper.detectAcademicMetadata("Semester 4/Kartu Rencana Studi.pdf")
        assertEquals(4, metaAdmin.semesterNum)
        assertTrue(metaAdmin.isAdmin)

        // Ignored folders & code files stay cleanly out of the course browser
        assertTrue(AcademicFolderHelper.isIgnoredPath(".velvet/strokes/abc.vnote.json"))
        assertTrue(AcademicFolderHelper.isIgnoredPath("Semester_3/GrafKom/build/out.pdf"))
        assertTrue(AcademicFolderHelper.isIgnoredPath("Semester_3/Web/node_modules/pkg/doc.pdf"))
        assertFalse(AcademicFolderHelper.isAcademicPdfPath("Semester_3/GrafKom/main.cpp"))
        assertFalse(AcademicFolderHelper.isAcademicPdfPath("Semester_3/GrafKom/shader.glsl"))
        assertFalse(AcademicFolderHelper.isAcademicPdfPath("Semester_3/AI/train.py"))
        assertTrue(AcademicFolderHelper.isAcademicPdfPath("Semester_3/JarKom/Modul_TCP.pdf"))

        // Conflict-safe naming
        assertEquals(
            "Semester_3/JarKom/Catatan_OSPF (Conflict 20261206-1430).pdf",
            AcademicFolderHelper.buildConflictRelPath("Semester_3/JarKom/Catatan_OSPF.pdf", "20261206-1430"),
        )
    }
}
