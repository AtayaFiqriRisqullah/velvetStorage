package com.velvetstorage.notes.data.repo

import android.content.ContentResolver
import android.content.Context
import android.graphics.Bitmap
import android.net.Uri
import android.provider.OpenableColumns
import com.velvetstorage.notes.data.SettingsStore
import com.velvetstorage.notes.data.db.NoteDao
import com.velvetstorage.notes.data.db.NoteEntity
import com.velvetstorage.notes.data.db.SyncLogEntity
import com.velvetstorage.notes.data.db.SyncStatus
import com.velvetstorage.notes.data.drive.DriveSyncWorker
import com.velvetstorage.notes.data.model.AcademicFolderHelper
import com.velvetstorage.notes.data.model.NoteDocument
import com.velvetstorage.notes.data.model.NotePage
import com.velvetstorage.notes.data.model.PageMode
import com.velvetstorage.notes.data.model.PageSizePreset
import com.velvetstorage.notes.data.model.PageTemplateConfig
import com.velvetstorage.notes.data.model.PaperColor
import com.velvetstorage.notes.data.model.PaperTemplate
import com.velvetstorage.notes.data.serializer.VNoteCodec
import com.velvetstorage.notes.engine.PdfEngine
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.withContext
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.UUID

data class SavedImageAsset(
    val sha256: String,
    val widthPx: Int,
    val heightPx: Int,
    val file: File,
)

/**
 * Offline-first repository orchestrating Room DB, local vault files (`.pdf` + `.velvet/`),
 * PDF annotation backups, whiteboard photo compression, and WorkManager sync triggers.
 */
class NoteRepository(
    private val context: Context,
    val vaultPaths: VaultStoragePaths,
    private val noteDao: NoteDao,
    private val settingsStore: SettingsStore,
) {

    init {
        vaultPaths.ensureDirs()
    }

    fun observeAllNotes(): Flow<List<NoteEntity>> = noteDao.observeAllNotes()
    fun observeRecentNotes(limit: Int = 12): Flow<List<NoteEntity>> = noteDao.observeRecentNotes(limit)
    fun searchNotes(query: String): Flow<List<NoteEntity>> = noteDao.searchNotes(query)
    fun observePendingCount(): Flow<Int> = noteDao.observePendingCount()
    fun observeSyncLogs(): Flow<List<SyncLogEntity>> = noteDao.observeSyncLogs()

    suspend fun getNoteEntity(noteId: String): NoteEntity? = noteDao.getById(noteId)

    /**
     * Creates a brand-new handwritten note (Buku Berhalaman or Kanvas Bebas),
     * writes `.vnote.json` + initial `.pdf`, inserts into Room DB, and enqueues sync.
     */
    suspend fun createNewNote(
        title: String,
        folderRelPath: String,
        mode: PageMode,
        pageSizePreset: PageSizePreset,
        template: PageTemplateConfig,
    ): NoteDocument = withContext(Dispatchers.IO) {
        val settings = settingsStore.current()
        val uniqueRelFolder = AcademicFolderHelper.normalizeRelPath(folderRelPath)
        val baseDoc = NoteDocument.createNew(
            title = title,
            folderRelPath = uniqueRelFolder,
            mode = mode,
            pageSizePreset = pageSizePreset,
            template = template,
            exportMidnightAsLight = settings.exportMidnightAsLight,
        )
        // Ensure unique PDF path if another note already uses that exact name
        val uniqueLinkedRel = ensureUniquePdfRelPath(baseDoc.linkedPdfRelPath)
        val doc = baseDoc.copy(linkedPdfRelPath = uniqueLinkedRel)

        persistDocumentLocally(doc, isLecturePdf = false, originalPdfFile = null)
        scheduleSyncIfConfigured()
        doc
    }

    /**
     * Loads a [NoteDocument] for editing.
     * - If the `.vnote.json` already exists, loads it directly with full stroke editability.
     * - If the user taps a raw lecture PDF synced from Windows/Drive (not yet annotated),
     *   safely backs up the untouched PDF into `.velvet/pdf_originals/<sha256>.pdf` and
     *   initializes a `PDF_ANNOTATION` `.vnote.json` aligned 1:1 to every PDF page!
     */
    suspend fun loadOrInitializeDocument(noteId: String): NoteDocument? = withContext(Dispatchers.IO) {
        val entity = noteDao.getById(noteId) ?: return@withContext null
        val vnoteFile = vaultPaths.vnoteFile(noteId)
        VNoteCodec.readNote(vnoteFile)?.let { return@withContext it }

        val localPdf = vaultPaths.pdfFileForRelPath(entity.linkedPdfRelPath)
        if (localPdf.isFile) {
            val origSha = entity.pdfOriginalSha256.ifBlank { VNoteCodec.sha256Hex(localPdf) }
            val backupOrig = vaultPaths.pdfOriginalFile(origSha)
            if (!backupOrig.isFile) {
                backupOrig.parentFile?.mkdirs()
                localPdf.copyTo(backupOrig, overwrite = false)
            }
            val dims = PdfEngine.inspectPdfPages(backupOrig)
            val pages = if (dims.isNotEmpty()) {
                dims.map { d ->
                    NotePage(
                        index = d.pageIndex,
                        widthPt = d.widthPt,
                        heightPt = d.heightPt,
                        pdfPageIndex = d.pageIndex,
                    )
                }
            } else {
                listOf(
                    NotePage(
                        index = 0,
                        widthPt = PageSizePreset.A4_PORTRAIT.widthPt,
                        heightPt = PageSizePreset.A4_PORTRAIT.heightPt,
                        pdfPageIndex = 0,
                    )
                )
            }

            val doc = NoteDocument(
                version = NoteDocument.CURRENT_VNOTE_VERSION,
                noteId = entity.noteId,
                title = entity.title,
                linkedPdfRelPath = entity.linkedPdfRelPath,
                mode = PageMode.PDF_ANNOTATION,
                pageSizePreset = PageSizePreset.A4_PORTRAIT,
                pdfOriginalSha256 = origSha,
                template = PageTemplateConfig(
                    style = PaperTemplate.BLANK,
                    paperColor = PaperColor.WHITE,
                ),
                createdAtMs = entity.createdAtMs,
                updatedAtMs = System.currentTimeMillis(),
                pages = pages,
            )
            VNoteCodec.writeNoteAtomic(vnoteFile, doc)
            noteDao.upsert(
                entity.copy(
                    mode = PageMode.PDF_ANNOTATION.name,
                    pdfOriginalSha256 = origSha,
                    pageCount = pages.size,
                )
            )
            return@withContext doc
        }

        // Fallback blank note if files are missing
        NoteDocument(
            noteId = entity.noteId,
            title = entity.title,
            linkedPdfRelPath = entity.linkedPdfRelPath,
        )
    }

    /**
     * Saves `.vnote.json` atomically AND flattens/exports the visible course `.pdf`
     * (so Velvet Storage Windows immediately previews all handwriting & PDF annotations!).
     */
    suspend fun saveDocument(doc: NoteDocument): Boolean = withContext(Dispatchers.IO) {
        val existing = noteDao.getById(doc.noteId)
        val originalPdfFile = if (doc.mode == PageMode.PDF_ANNOTATION && doc.pdfOriginalSha256.isNotBlank()) {
            vaultPaths.pdfOriginalFile(doc.pdfOriginalSha256).takeIf { it.isFile }
        } else null

        val ok = persistDocumentLocally(
            doc = doc.copy(updatedAtMs = System.currentTimeMillis()),
            isLecturePdf = existing?.isLecturePdf ?: (doc.mode == PageMode.PDF_ANNOTATION),
            originalPdfFile = originalPdfFile,
        )
        if (ok) {
            scheduleSyncIfConfigured()
        }
        ok
    }

    /**
     * Imports a lecture PDF from Android storage (e.g., Downloads, Google Classroom, WhatsApp)
     * into the selected course folder and backs up the clean original for annotation.
     */
    suspend fun importLecturePdf(
        contentResolver: ContentResolver,
        uri: Uri,
        targetFolderRelPath: String,
    ): NoteEntity? = withContext(Dispatchers.IO) {
        val displayName = queryDisplayName(contentResolver, uri) ?: "Materi_Kuliah.pdf"
        val cleanName = AcademicFolderHelper.sanitizeFilename(
            displayName.removeSuffix(".pdf").removeSuffix(".PDF")
        ) + ".pdf"
        val folder = AcademicFolderHelper.normalizeRelPath(targetFolderRelPath)
        val desiredRel = if (folder.isEmpty()) cleanName else "$folder/$cleanName"
        val uniqueRel = ensureUniquePdfRelPath(desiredRel)

        val destPdf = vaultPaths.pdfFileForRelPath(uniqueRel)
        destPdf.parentFile?.mkdirs()

        val copied = runCatching {
            contentResolver.openInputStream(uri)?.use { input ->
                destPdf.outputStream().buffered().use { out ->
                    input.copyTo(out)
                }
            } != null
        }.getOrDefault(false)

        if (!copied || !destPdf.isFile || destPdf.length() == 0L) {
            destPdf.delete()
            return@withContext null
        }

        val sha = VNoteCodec.sha256Hex(destPdf)
        val backupOrig = vaultPaths.pdfOriginalFile(sha)
        if (!backupOrig.isFile) {
            backupOrig.parentFile?.mkdirs()
            destPdf.copyTo(backupOrig, overwrite = true)
        }

        val pagesCount = PdfEngine.inspectPdfPages(backupOrig).size.coerceAtLeast(1)
        val meta = AcademicFolderHelper.detectAcademicMetadata(uniqueRel)
        val now = System.currentTimeMillis()
        val entity = NoteEntity(
            noteId = UUID.randomUUID().toString(),
            title = AcademicFolderHelper.titleFromPdfPath(uniqueRel),
            linkedPdfRelPath = uniqueRel,
            semesterLabel = meta.semesterLabel,
            semesterNum = meta.semesterNum,
            courseName = meta.courseName,
            isAdmin = meta.isAdmin,
            mode = PageMode.PDF_ANNOTATION.name,
            isLecturePdf = true,
            hasAnnotations = false,
            templateStyle = PaperTemplate.BLANK.name,
            paperColor = PaperColor.WHITE.name,
            pageCount = pagesCount,
            pdfOriginalSha256 = sha,
            isDirty = true,
            syncStatus = if (settingsStore.current().isDriveConfigured) SyncStatus.PENDING else SyncStatus.LOCAL_ONLY,
            createdAtMs = now,
            updatedAtMs = now,
        )
        noteDao.upsert(entity)
        scheduleSyncIfConfigured()
        entity
    }

    /**
     * Compresses a whiteboard camera photo or gallery image to WebP inside
     * `.velvet/assets/<sha256>.webp` (max dimension 1920px to keep Drive sync nimble).
     */
    suspend fun saveImageAsset(bitmap: Bitmap): SavedImageAsset = withContext(Dispatchers.IO) {
        val scaled = scaleDownIfNeeded(bitmap, maxSide = 1920)
        val baos = ByteArrayOutputStream()
        @Suppress("DEPRECATION")
        scaled.compress(Bitmap.CompressFormat.WEBP, 82, baos)
        val bytes = baos.toByteArray()
        val sha = VNoteCodec.sha256Hex(bytes)
        val file = vaultPaths.assetFile(sha, "webp")
        file.parentFile?.mkdirs()
        if (!file.isFile) {
            file.writeBytes(bytes)
        }
        val w = scaled.width
        val h = scaled.height
        if (scaled !== bitmap) scaled.recycle()
        SavedImageAsset(sha256 = sha, widthPx = w, heightPx = h, file = file)
    }

    suspend fun renameOrMoveNote(
        noteId: String,
        newTitle: String,
        newFolderRelPath: String,
    ): Boolean = withContext(Dispatchers.IO) {
        val entity = noteDao.getById(noteId) ?: return@withContext false
        val cleanTitle = newTitle.trim().ifEmpty { entity.title }
        val safeFile = AcademicFolderHelper.sanitizeFilename(cleanTitle) + ".pdf"
        val normFolder = AcademicFolderHelper.normalizeRelPath(newFolderRelPath)
        val desiredRel = if (normFolder.isEmpty()) safeFile else "$normFolder/$safeFile"
        val newRel = if (desiredRel == entity.linkedPdfRelPath) {
            desiredRel
        } else {
            ensureUniquePdfRelPath(desiredRel)
        }

        val oldPdf = vaultPaths.pdfFileForRelPath(entity.linkedPdfRelPath)
        val newPdf = vaultPaths.pdfFileForRelPath(newRel)
        if (oldPdf.isFile && oldPdf.absolutePath != newPdf.absolutePath) {
            newPdf.parentFile?.mkdirs()
            if (!oldPdf.renameTo(newPdf)) {
                oldPdf.copyTo(newPdf, overwrite = true)
                oldPdf.delete()
            }
        }

        val vnoteFile = vaultPaths.vnoteFile(noteId)
        VNoteCodec.readNote(vnoteFile)?.let { doc ->
            VNoteCodec.writeNoteAtomic(
                vnoteFile,
                doc.copy(
                    title = cleanTitle,
                    linkedPdfRelPath = newRel,
                    updatedAtMs = System.currentTimeMillis(),
                ),
            )
        }

        val meta = AcademicFolderHelper.detectAcademicMetadata(newRel)
        noteDao.upsert(
            entity.copy(
                title = cleanTitle,
                linkedPdfRelPath = newRel,
                semesterLabel = meta.semesterLabel,
                semesterNum = meta.semesterNum,
                courseName = meta.courseName,
                isAdmin = meta.isAdmin,
                drivePdfFileId = if (newRel != entity.linkedPdfRelPath) "" else entity.drivePdfFileId,
                isDirty = true,
                syncStatus = if (settingsStore.current().isDriveConfigured) SyncStatus.PENDING else SyncStatus.LOCAL_ONLY,
                updatedAtMs = System.currentTimeMillis(),
            )
        )
        scheduleSyncIfConfigured()
        true
    }

    suspend fun deleteNote(noteId: String) = withContext(Dispatchers.IO) {
        val entity = noteDao.getById(noteId) ?: return@withContext
        vaultPaths.vnoteFile(noteId).delete()
        vaultPaths.pdfFileForRelPath(entity.linkedPdfRelPath).delete()
        noteDao.deleteById(noteId)
    }

    fun getLocalPdfFile(entity: NoteEntity): File = vaultPaths.pdfFileForRelPath(entity.linkedPdfRelPath)

    fun getOriginalPdfFile(sha256: String): File? {
        if (sha256.isBlank()) return null
        return vaultPaths.pdfOriginalFile(sha256).takeIf { it.isFile }
    }

    /**
     * Opens an existing local copy or downloads a PDF (or exports a Google Doc/Slide as PDF)
     * directly from the Google Drive tab so the user can annotate it immediately!
     */
    suspend fun openOrDownloadDrivePdf(
        driveClient: com.velvetstorage.notes.data.drive.DriveClient,
        item: com.velvetstorage.notes.data.drive.DriveBrowserItem,
    ): NoteEntity? = withContext(Dispatchers.IO) {
        val rawRel = AcademicFolderHelper.normalizeRelPath(item.relPath)
        val targetRel = if (rawRel.lowercase().endsWith(".pdf")) rawRel else "$rawRel.pdf"

        val existing = noteDao.getByLinkedPdfRelPath(targetRel)
        val destPdf = vaultPaths.pdfFileForRelPath(targetRel)
        if (existing != null && destPdf.isFile && destPdf.length() > 0L) {
            return@withContext existing
        }

        val ok = if (item.isExportableGoogleDoc) {
            driveClient.exportFileAsPdf(item.id, destPdf)
        } else {
            driveClient.downloadFile(item.id, destPdf)
        }
        if (!ok || !destPdf.isFile || destPdf.length() == 0L) {
            destPdf.delete()
            return@withContext null
        }

        // If this PDF was created by Velvet Notes on another device and already has a noteId in Room, open it
        val embeddedId = com.velvetstorage.notes.data.serializer.PdfMetadataHelper.extractVelvetNoteId(destPdf)
        if (!embeddedId.isNullOrBlank()) {
            noteDao.getById(embeddedId)?.let { return@withContext it }
        }

        val sha = VNoteCodec.sha256Hex(destPdf)
        val backupOrig = vaultPaths.pdfOriginalFile(sha)
        if (!backupOrig.isFile) {
            backupOrig.parentFile?.mkdirs()
            destPdf.copyTo(backupOrig, overwrite = true)
        }

        val pagesCount = PdfEngine.inspectPdfPages(backupOrig).size.coerceAtLeast(1)
        val meta = AcademicFolderHelper.detectAcademicMetadata(targetRel)
        val now = System.currentTimeMillis()
        val entity = NoteEntity(
            noteId = existing?.noteId ?: UUID.randomUUID().toString(),
            title = AcademicFolderHelper.titleFromPdfPath(targetRel),
            linkedPdfRelPath = targetRel,
            semesterLabel = meta.semesterLabel,
            semesterNum = meta.semesterNum,
            courseName = meta.courseName,
            isAdmin = meta.isAdmin,
            mode = PageMode.PDF_ANNOTATION.name,
            isLecturePdf = true,
            hasAnnotations = existing?.hasAnnotations ?: false,
            templateStyle = PaperTemplate.BLANK.name,
            paperColor = PaperColor.WHITE.name,
            pageCount = pagesCount,
            pdfOriginalSha256 = sha,
            drivePdfFileId = if (item.isExportableGoogleDoc) "" else item.id,
            lastSyncedPdfMd5 = item.md5Checksum.ifBlank { VNoteCodec.md5Hex(destPdf) },
            isDirty = item.isExportableGoogleDoc,
            syncStatus = if (item.isExportableGoogleDoc) SyncStatus.PENDING else SyncStatus.SYNCED,
            createdAtMs = existing?.createdAtMs ?: now,
            updatedAtMs = now,
        )
        noteDao.upsert(entity)
        entity
    }

    /**
     * Downloads any non-PDF Drive file (Word, PPT, Excel, Image, etc.) into `cache/share/`
     * so Android's installed viewer apps can open it via FileProvider.
     */
    suspend fun downloadDriveFileToCache(
        driveClient: com.velvetstorage.notes.data.drive.DriveClient,
        item: com.velvetstorage.notes.data.drive.DriveBrowserItem,
    ): File? = withContext(Dispatchers.IO) {
        val shareDir = File(context.cacheDir, "share").apply { mkdirs() }
        val safeName = AcademicFolderHelper.sanitizeFilename(item.name)
        val dest = File(shareDir, safeName)
        val ok = driveClient.downloadFile(item.id, dest)
        if (ok && dest.isFile && dest.length() > 0L) dest else null
    }

    private suspend fun persistDocumentLocally(
        doc: NoteDocument,
        isLecturePdf: Boolean,
        originalPdfFile: File?,
    ): Boolean {
        val vnoteFile = vaultPaths.vnoteFile(doc.noteId)
        VNoteCodec.writeNoteAtomic(vnoteFile, doc)

        val outputPdf = vaultPaths.pdfFileForRelPath(doc.linkedPdfRelPath)
        val exported = PdfEngine.exportNoteToPdf(
            document = doc,
            outputPdfFile = outputPdf,
            assetsDir = vaultPaths.assetsDir,
            originalPdfFile = originalPdfFile,
        )

        val existing = noteDao.getById(doc.noteId)
        val meta = AcademicFolderHelper.detectAcademicMetadata(doc.linkedPdfRelPath)
        val hasContent = doc.pages.any {
            it.strokes.isNotEmpty() || it.textBoxes.isNotEmpty() || it.images.isNotEmpty()
        }
        val status = if (settingsStore.current().isDriveConfigured) {
            SyncStatus.PENDING
        } else {
            SyncStatus.LOCAL_ONLY
        }

        noteDao.upsert(
            NoteEntity(
                noteId = doc.noteId,
                title = doc.title,
                linkedPdfRelPath = AcademicFolderHelper.normalizeRelPath(doc.linkedPdfRelPath),
                semesterLabel = meta.semesterLabel,
                semesterNum = meta.semesterNum,
                courseName = meta.courseName,
                isAdmin = meta.isAdmin,
                mode = doc.mode.name,
                isLecturePdf = isLecturePdf,
                hasAnnotations = hasContent,
                templateStyle = doc.template.style.name,
                paperColor = doc.template.paperColor.name,
                pageCount = doc.pages.size.coerceAtLeast(1),
                pdfOriginalSha256 = doc.pdfOriginalSha256,
                drivePdfFileId = existing?.drivePdfFileId.orEmpty(),
                driveVnoteFileId = existing?.driveVnoteFileId.orEmpty(),
                lastSyncedPdfMd5 = existing?.lastSyncedPdfMd5.orEmpty(),
                lastSyncedVnoteMd5 = existing?.lastSyncedVnoteMd5.orEmpty(),
                isDirty = true,
                syncStatus = status,
                createdAtMs = existing?.createdAtMs ?: doc.createdAtMs,
                updatedAtMs = doc.updatedAtMs,
            )
        )
        return exported
    }

    private suspend fun ensureUniquePdfRelPath(desiredRel: String): String {
        val norm = AcademicFolderHelper.normalizeRelPath(desiredRel)
        if (noteDao.getByLinkedPdfRelPath(norm) == null && !vaultPaths.pdfFileForRelPath(norm).exists()) {
            return norm
        }
        val parent = AcademicFolderHelper.parentDirOf(norm)
        val name = AcademicFolderHelper.fileNameOf(norm)
        val stem = name.removeSuffix(".pdf").removeSuffix(".PDF")
        for (i in 2..999) {
            val candName = "$stem ($i).pdf"
            val candRel = if (parent.isEmpty()) candName else "$parent/$candName"
            if (noteDao.getByLinkedPdfRelPath(candRel) == null && !vaultPaths.pdfFileForRelPath(candRel).exists()) {
                return candRel
            }
        }
        return if (parent.isEmpty()) "${stem}_${UUID.randomUUID().toString().take(6)}.pdf"
        else "$parent/${stem}_${UUID.randomUUID().toString().take(6)}.pdf"
    }

    private fun scheduleSyncIfConfigured() {
        val s = settingsStore.current()
        if (s.isDriveConfigured && s.autoSyncEnabled) {
            DriveSyncWorker.enqueueImmediate(context, wifiOnly = s.wifiOnlySync)
        }
    }

    private fun queryDisplayName(resolver: ContentResolver, uri: Uri): String? {
        return runCatching {
            resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                if (c.moveToFirst()) c.getString(0) else null
            }
        }.getOrNull()
    }

    private fun scaleDownIfNeeded(src: Bitmap, maxSide: Int): Bitmap {
        val w = src.width
        val h = src.height
        val longest = maxOf(w, h)
        if (longest <= maxSide) return src
        val ratio = maxSide.toFloat() / longest.toFloat()
        return Bitmap.createScaledBitmap(
            src,
            (w * ratio).toInt().coerceAtLeast(1),
            (h * ratio).toInt().coerceAtLeast(1),
            true,
        )
    }
}
