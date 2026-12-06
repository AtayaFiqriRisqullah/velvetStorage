package com.velvetstorage.notes.data.serializer

import java.io.File
import java.io.RandomAccessFile

/**
 * Embeds and reads a lightweight `velvet_note_id` PDF comment marker at the very end
 * of exported PDFs (well within the ISO 32000-1 1024-byte `%%EOF` search window and
 * without altering any `xref` byte offsets).
 *
 * When Velvet Storage Windows Auto-Sort moves a handwritten PDF to another folder,
 * Velvet Notes Android can read this marker to relink the moved PDF back to its
 * `.velvet/strokes/<note_id>.vnote.json` file without losing stroke editability.
 */
object PdfMetadataHelper {

    private const val MARKER_PREFIX = "%VELVET_NOTE_ID:"
    private val MARKER_REGEX = Regex("""%VELVET_NOTE_ID:([0-9a-fA-F\-]{8,64})""")

    fun appendVelvetNoteId(pdfFile: File, noteId: String) {
        if (!pdfFile.isFile || noteId.isBlank()) return
        val existing = extractVelvetNoteId(pdfFile)
        if (existing == noteId) return
        val marker = "\n$MARKER_PREFIX${noteId.trim()}\n"
        pdfFile.appendBytes(marker.toByteArray(Charsets.US_ASCII))
    }

    fun extractVelvetNoteId(pdfFile: File): String? {
        if (!pdfFile.isFile || pdfFile.length() == 0L) return null
        return runCatching {
            val tailBytes = readTailBytes(pdfFile, 1024)
            extractVelvetNoteId(tailBytes)
        }.getOrNull()
    }

    fun extractVelvetNoteId(bytes: ByteArray): String? {
        val text = String(bytes, Charsets.ISO_8859_1)
        val match = MARKER_REGEX.findAll(text).lastOrNull()
        return match?.groupValues?.getOrNull(1)?.trim()?.takeIf { it.isNotEmpty() }
    }

    private fun readTailBytes(file: File, maxBytes: Int): ByteArray {
        RandomAccessFile(file, "r").use { raf ->
            val len = raf.length()
            val toRead = minOf(len, maxBytes.toLong()).toInt()
            val start = len - toRead
            raf.seek(start)
            val buf = ByteArray(toRead)
            raf.readFully(buf)
            return buf
        }
    }
}
