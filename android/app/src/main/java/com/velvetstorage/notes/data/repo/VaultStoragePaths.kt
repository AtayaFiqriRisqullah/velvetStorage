package com.velvetstorage.notes.data.repo

import com.velvetstorage.notes.data.model.AcademicFolderHelper
import java.io.File

/**
 * Local offline-first vault layout mirroring the Google Drive folder structure 1:1:
 * ```text
 * <rootDir>/
 * ├── Semester_3/JarKom/Catatan_OSPF.pdf
 * ├── Semester_3/OS/Modul_Deadlock.pdf
 * └── .velvet/
 *     ├── index.json
 *     ├── strokes/<note_id>.vnote.json
 *     ├── assets/<sha256>.webp
 *     └── pdf_originals/<sha256>.pdf
 * ```
 */
class VaultStoragePaths(val rootDir: File) {

    val velvetDir: File get() = File(rootDir, AcademicFolderHelper.VELVET_HIDDEN_DIR)
    val strokesDir: File get() = File(rootDir, AcademicFolderHelper.VELVET_STROKES_DIR)
    val assetsDir: File get() = File(rootDir, AcademicFolderHelper.VELVET_ASSETS_DIR)
    val pdfOriginalsDir: File get() = File(rootDir, AcademicFolderHelper.VELVET_PDF_ORIGINALS_DIR)
    val indexFile: File get() = File(rootDir, AcademicFolderHelper.VELVET_INDEX_FILE)

    fun ensureDirs() {
        rootDir.mkdirs()
        strokesDir.mkdirs()
        assetsDir.mkdirs()
        pdfOriginalsDir.mkdirs()
    }

    fun vnoteFile(noteId: String): File = File(strokesDir, "$noteId.vnote.json")

    fun vnoteRelPath(noteId: String): String =
        "${AcademicFolderHelper.VELVET_STROKES_DIR}/$noteId.vnote.json"

    fun assetFile(sha256: String, ext: String = "webp"): File = File(assetsDir, "$sha256.$ext")

    fun assetRelPath(sha256: String, ext: String = "webp"): String =
        "${AcademicFolderHelper.VELVET_ASSETS_DIR}/$sha256.$ext"

    fun pdfOriginalFile(sha256: String): File = File(pdfOriginalsDir, "$sha256.pdf")

    fun pdfOriginalRelPath(sha256: String): String =
        "${AcademicFolderHelper.VELVET_PDF_ORIGINALS_DIR}/$sha256.pdf"

    fun pdfFileForRelPath(relPosix: String): File {
        val norm = AcademicFolderHelper.normalizeRelPath(relPosix)
        return File(rootDir, norm)
    }
}
