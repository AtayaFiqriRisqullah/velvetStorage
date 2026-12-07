package com.velvetstorage.notes.data.drive

import com.velvetstorage.notes.data.db.NoteDao
import com.velvetstorage.notes.data.db.NoteEntity
import com.velvetstorage.notes.data.db.SyncLogEntity
import com.velvetstorage.notes.data.db.SyncStatus
import com.velvetstorage.notes.data.model.AcademicFolderHelper
import com.velvetstorage.notes.data.model.NoteDocument
import com.velvetstorage.notes.data.model.PageMode
import com.velvetstorage.notes.data.model.VelvetIndexEntry
import com.velvetstorage.notes.data.model.VelvetIndexManifest
import com.velvetstorage.notes.data.repo.VaultStoragePaths
import com.velvetstorage.notes.data.serializer.PdfMetadataHelper
import com.velvetstorage.notes.data.serializer.VNoteCodec
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID

data class SyncSummary(
    val ok: Boolean = true,
    val uploaded: Int = 0,
    val downloaded: Int = 0,
    val conflicts: Int = 0,
    val relinked: Int = 0,
    val skipped: Int = 0,
    val errors: Int = 0,
    val message: String = "",
)

/**
 * Storage abstraction so [DriveSyncManager] runs identically on Room DB in production
 * and on an in-memory test double in fast JVM unit tests.
 */
interface NoteSyncStore {
    suspend fun getAllNotes(): List<NoteEntity>
    suspend fun getById(noteId: String): NoteEntity?
    suspend fun getByLinkedPdfRelPath(relPath: String): NoteEntity?
    suspend fun upsert(note: NoteEntity)
    suspend fun insertSyncLog(log: SyncLogEntity)
}

class RoomNoteSyncStore(private val dao: NoteDao) : NoteSyncStore {
    override suspend fun getAllNotes(): List<NoteEntity> = dao.getAllNotes()
    override suspend fun getById(noteId: String): NoteEntity? = dao.getById(noteId)
    override suspend fun getByLinkedPdfRelPath(relPath: String): NoteEntity? =
        dao.getByLinkedPdfRelPath(relPath)
    override suspend fun upsert(note: NoteEntity) = dao.upsert(note)
    override suspend fun insertSyncLog(log: SyncLogEntity) = dao.insertSyncLog(log)
}

/**
 * Offline-first Dual-File Two-Way MD5 Sync Engine between Velvet Notes Android and
 * Google Drive (100% compatible with Velvet Storage Windows `drive_sync.py`):
 *
 * 1. Course PDFs live at `<Semester_X>/<Course>/<Name>.pdf` (visible immediately in Windows).
 * 2. Editable vector sources live inside `.velvet/` (automatically ignored by Windows):
 *    - `.velvet/index.json`
 *    - `.velvet/strokes/<note_id>.vnote.json`
 *    - `.velvet/assets/<sha256>.webp`
 *    - `.velvet/pdf_originals/<sha256>.pdf`
 * 3. Relinks notes transparently if Windows Auto-Sort moves a handwritten PDF to another folder.
 * 4. Conflict-safe: never overwrites user edits; saves conflicting version as
 *    `<Name> (Conflict YYYYMMDD-HHMM).pdf` + separate `.vnote.json`.
 */
class DriveSyncManager(
    private val vaultPaths: VaultStoragePaths,
    private val store: NoteSyncStore,
    private val driveClient: DriveClient,
    private val conflictTimestampProvider: () -> String = {
        SimpleDateFormat("yyyyMMdd-HHmm", Locale.US).format(Date())
    },
) {

    suspend fun sync(
        rootFolderId: String,
        selectedFolders: Set<String> = emptySet(),
    ): SyncSummary {
        if (rootFolderId.isBlank()) {
            return SyncSummary(ok = false, errors = 1, message = "Folder Google Drive belum dipilih.")
        }
        vaultPaths.ensureDirs()

        val normalizedSelected = selectedFolders
            .map { AcademicFolderHelper.normalizeRelPath(it) }
            .filter { it.isNotBlank() }
            .toSet()

        var uploaded = 0
        var downloaded = 0
        var conflicts = 0
        var relinked = 0
        var skipped = 0
        var errors = 0

        try {
            val remoteTree = driveClient.listTree(rootFolderId)
            val remoteByRel = remoteTree.associateBy { AcademicFolderHelper.normalizeRelPath(it.relPath) }
                .toMutableMap()

            // Partition remote files into `.velvet/*` vs visible academic `.pdf` files
            val remoteVnotes = remoteTree.filter {
                val p = AcademicFolderHelper.normalizeRelPath(it.relPath)
                p.startsWith("${AcademicFolderHelper.VELVET_STROKES_DIR}/") && p.endsWith(".vnote.json")
            }
            val remoteAssets = remoteTree.filter {
                AcademicFolderHelper.normalizeRelPath(it.relPath)
                    .startsWith("${AcademicFolderHelper.VELVET_ASSETS_DIR}/")
            }
            val remoteOriginals = remoteTree.filter {
                AcademicFolderHelper.normalizeRelPath(it.relPath)
                    .startsWith("${AcademicFolderHelper.VELVET_PDF_ORIGINALS_DIR}/")
            }
            val remotePdfs = remoteTree.filter {
                AcademicFolderHelper.isAcademicPdfPath(it.relPath) &&
                    matchesSelectedFolders(it.relPath, normalizedSelected)
            }

            // Step 1: Pull any missing `.velvet/assets/` and `.velvet/pdf_originals/`
            for (asset in remoteAssets) {
                val dest = File(vaultPaths.rootDir, AcademicFolderHelper.normalizeRelPath(asset.relPath))
                if (!dest.isFile || (asset.md5Checksum.isNotBlank() && VNoteCodec.md5Hex(dest) != asset.md5Checksum)) {
                    if (driveClient.downloadFile(asset.id, dest)) downloaded++
                }
            }
            for (orig in remoteOriginals) {
                val dest = File(vaultPaths.rootDir, AcademicFolderHelper.normalizeRelPath(orig.relPath))
                if (!dest.isFile || (orig.md5Checksum.isNotBlank() && VNoteCodec.md5Hex(dest) != orig.md5Checksum)) {
                    if (driveClient.downloadFile(orig.id, dest)) downloaded++
                }
            }

            // Step 2: Detect PDFs moved by Windows Auto-Sort (relink `linkedPdfRelPath` via `%VELVET_NOTE_ID:`)
            val localNotesBefore = store.getAllNotes()
            val localByPdfRel = localNotesBefore.associateBy {
                AcademicFolderHelper.normalizeRelPath(it.linkedPdfRelPath)
            }
            val unknownRemotePdfs = remotePdfs.filter {
                val norm = AcademicFolderHelper.normalizeRelPath(it.relPath)
                norm !in localByPdfRel
            }
            val movedNoteIdToRemotePdf = mutableMapOf<String, RemoteDriveFile>()
            for (rPdf in unknownRemotePdfs) {
                val destPdf = vaultPaths.pdfFileForRelPath(rPdf.relPath)
                if (!destPdf.isFile || (rPdf.md5Checksum.isNotBlank() && VNoteCodec.md5Hex(destPdf) != rPdf.md5Checksum)) {
                    driveClient.downloadFile(rPdf.id, destPdf)
                    downloaded++
                }
                val embeddedId = PdfMetadataHelper.extractVelvetNoteId(destPdf)
                if (!embeddedId.isNullOrBlank()) {
                    movedNoteIdToRemotePdf[embeddedId] = rPdf
                }
            }

            for (local in localNotesBefore) {
                val oldRel = AcademicFolderHelper.normalizeRelPath(local.linkedPdfRelPath)
                val movedRemote = movedNoteIdToRemotePdf[local.noteId]
                if (movedRemote != null && oldRel !in remoteByRel) {
                    val newRel = AcademicFolderHelper.normalizeRelPath(movedRemote.relPath)
                    if (newRel != oldRel) {
                        relinkMovedNote(local, newRel, movedRemote)
                        relinked++
                    }
                }
            }

            // Step 3: Pull & merge remote `.velvet/strokes/<noteId>.vnote.json`
            for (rVnote in remoteVnotes) {
                val noteId = rVnote.name.removeSuffix(".vnote.json")
                if (noteId.isBlank()) continue
                val existing = store.getById(noteId)
                if (existing != null && !matchesSelectedFolders(existing.linkedPdfRelPath, normalizedSelected)) {
                    skipped++
                    continue
                }
                val localVnoteFile = vaultPaths.vnoteFile(noteId)

                val remoteChanged = existing == null ||
                    !localVnoteFile.isFile ||
                    (rVnote.md5Checksum.isNotBlank() && rVnote.md5Checksum != existing.lastSyncedVnoteMd5)

                if (!remoteChanged) {
                    skipped++
                    continue
                }

                // Conflict detection: local note has unpushed edits AND remote also changed since last sync
                val isConflict = existing != null &&
                    existing.isDirty &&
                    existing.lastSyncedVnoteMd5.isNotBlank() &&
                    rVnote.md5Checksum.isNotBlank() &&
                    rVnote.md5Checksum != existing.lastSyncedVnoteMd5

                if (isConflict && existing != null) {
                    val tmpRemote = File(vaultPaths.strokesDir, "$noteId.remote.tmp")
                    driveClient.downloadFile(rVnote.id, tmpRemote)
                    val remoteDoc = VNoteCodec.readNote(tmpRemote)
                    tmpRemote.delete()
                    if (remoteDoc != null) {
                        saveConflictCopy(remoteDoc, existing)
                        conflicts++
                    }
                } else {
                    val targetFile = if (normalizedSelected.isNotEmpty() && existing == null) {
                        File(vaultPaths.strokesDir, "$noteId.peek.tmp")
                    } else {
                        localVnoteFile
                    }
                    driveClient.downloadFile(rVnote.id, targetFile)
                    val doc = VNoteCodec.readNote(targetFile)
                    if (doc != null) {
                        val linkedRel = AcademicFolderHelper.normalizeRelPath(doc.linkedPdfRelPath)
                        if (normalizedSelected.isNotEmpty() && !matchesSelectedFolders(linkedRel, normalizedSelected)) {
                            if (targetFile != localVnoteFile) targetFile.delete()
                            skipped++
                            continue
                        }
                        if (targetFile != localVnoteFile) {
                            targetFile.copyTo(localVnoteFile, overwrite = true)
                            targetFile.delete()
                        }
                        val rPdf = remoteByRel[linkedRel]
                        if (rPdf != null) {
                            val localPdf = vaultPaths.pdfFileForRelPath(linkedRel)
                            if (!localPdf.isFile || (rPdf.md5Checksum.isNotBlank() && VNoteCodec.md5Hex(localPdf) != rPdf.md5Checksum)) {
                                driveClient.downloadFile(rPdf.id, localPdf)
                            }
                        }
                        val meta = AcademicFolderHelper.detectAcademicMetadata(linkedRel)
                        val entity = NoteEntity(
                            noteId = doc.noteId,
                            title = doc.title,
                            linkedPdfRelPath = linkedRel,
                            semesterLabel = meta.semesterLabel,
                            semesterNum = meta.semesterNum,
                            courseName = meta.courseName,
                            isAdmin = meta.isAdmin,
                            mode = doc.mode.name,
                            isLecturePdf = doc.mode == PageMode.PDF_ANNOTATION,
                            hasAnnotations = doc.pages.any {
                                it.strokes.isNotEmpty() || it.textBoxes.isNotEmpty() || it.images.isNotEmpty()
                            },
                            templateStyle = doc.template.style.name,
                            paperColor = doc.template.paperColor.name,
                            pageCount = doc.pages.size.coerceAtLeast(1),
                            pdfOriginalSha256 = doc.pdfOriginalSha256,
                            drivePdfFileId = rPdf?.id ?: existing?.drivePdfFileId.orEmpty(),
                            driveVnoteFileId = rVnote.id,
                            lastSyncedPdfMd5 = rPdf?.md5Checksum ?: existing?.lastSyncedPdfMd5.orEmpty(),
                            lastSyncedVnoteMd5 = rVnote.md5Checksum.ifBlank { VNoteCodec.md5Hex(localVnoteFile) },
                            isDirty = false,
                            syncStatus = SyncStatus.SYNCED,
                            createdAtMs = doc.createdAtMs,
                            updatedAtMs = doc.updatedAtMs,
                        )
                        store.upsert(entity)
                        downloaded++
                    } else if (targetFile != localVnoteFile) {
                        targetFile.delete()
                    }
                }
            }

            // Step 4: Register any remaining remote academic PDFs (e.g. lecture slides from Windows!)
            for (rPdf in remotePdfs) {
                val normRel = AcademicFolderHelper.normalizeRelPath(rPdf.relPath)
                val existingByPath = store.getByLinkedPdfRelPath(normRel)
                val localPdf = vaultPaths.pdfFileForRelPath(normRel)

                if (existingByPath == null) {
                    if (!localPdf.isFile || (rPdf.md5Checksum.isNotBlank() && VNoteCodec.md5Hex(localPdf) != rPdf.md5Checksum)) {
                        driveClient.downloadFile(rPdf.id, localPdf)
                        downloaded++
                    }
                    // Skip if this PDF actually belonged to a note we just synced by embedded ID
                    val embeddedId = PdfMetadataHelper.extractVelvetNoteId(localPdf)
                    if (!embeddedId.isNullOrBlank() && store.getById(embeddedId) != null) {
                        continue
                    }
                    val meta = AcademicFolderHelper.detectAcademicMetadata(normRel)
                    val newEntity = NoteEntity(
                        noteId = UUID.randomUUID().toString(),
                        title = AcademicFolderHelper.titleFromPdfPath(normRel),
                        linkedPdfRelPath = normRel,
                        semesterLabel = meta.semesterLabel,
                        semesterNum = meta.semesterNum,
                        courseName = meta.courseName,
                        isAdmin = meta.isAdmin,
                        mode = PageMode.PDF_ANNOTATION.name,
                        isLecturePdf = true,
                        hasAnnotations = false,
                        templateStyle = "BLANK",
                        paperColor = "WHITE",
                        pageCount = 1,
                        pdfOriginalSha256 = VNoteCodec.sha256Hex(localPdf),
                        drivePdfFileId = rPdf.id,
                        driveVnoteFileId = "",
                        lastSyncedPdfMd5 = rPdf.md5Checksum.ifBlank { VNoteCodec.md5Hex(localPdf) },
                        lastSyncedVnoteMd5 = "",
                        isDirty = false,
                        syncStatus = SyncStatus.SYNCED,
                        createdAtMs = System.currentTimeMillis(),
                        updatedAtMs = System.currentTimeMillis(),
                    )
                    store.upsert(newEntity)
                } else if (!existingByPath.isDirty && rPdf.md5Checksum.isNotBlank() && rPdf.md5Checksum != existingByPath.lastSyncedPdfMd5) {
                    driveClient.downloadFile(rPdf.id, localPdf)
                    store.upsert(
                        existingByPath.copy(
                            drivePdfFileId = rPdf.id,
                            lastSyncedPdfMd5 = rPdf.md5Checksum,
                            syncStatus = SyncStatus.SYNCED,
                            updatedAtMs = System.currentTimeMillis(),
                        )
                    )
                    downloaded++
                }
            }

            // Step 5: Push all dirty local notes inside selected folders (assets + pdf_originals + .vnote.json + flattened .pdf)
            val allAfterPull = store.getAllNotes()
            for (note in allAfterPull) {
                if (!note.isDirty || !matchesSelectedFolders(note.linkedPdfRelPath, normalizedSelected)) {
                    skipped++
                    continue
                }
                val vnoteFile = vaultPaths.vnoteFile(note.noteId)
                val pdfFile = vaultPaths.pdfFileForRelPath(note.linkedPdfRelPath)

                // Upload referenced assets & untouched original PDF if present locally
                val doc = VNoteCodec.readNote(vnoteFile)
                if (doc != null) {
                    for (page in doc.pages) {
                        for (img in page.images) {
                            val assetRel = vaultPaths.assetRelPath(img.assetSha256)
                            val assetFile = vaultPaths.assetFile(img.assetSha256)
                            if (assetFile.isFile && assetRel !in remoteByRel) {
                                val uploadedAsset = uploadOrUpdateAtRelPath(
                                    rootFolderId = rootFolderId,
                                    relPath = assetRel,
                                    mimeType = "image/webp",
                                    file = assetFile,
                                    existingRemote = null,
                                )
                                remoteByRel[assetRel] = uploadedAsset
                            }
                        }
                    }
                    if (doc.pdfOriginalSha256.isNotBlank()) {
                        val origRel = vaultPaths.pdfOriginalRelPath(doc.pdfOriginalSha256)
                        val origFile = vaultPaths.pdfOriginalFile(doc.pdfOriginalSha256)
                        if (origFile.isFile && origRel !in remoteByRel) {
                            val uploadedOrig = uploadOrUpdateAtRelPath(
                                rootFolderId = rootFolderId,
                                relPath = origRel,
                                mimeType = "application/pdf",
                                file = origFile,
                                existingRemote = null,
                            )
                            remoteByRel[origRel] = uploadedOrig
                        }
                    }
                }

                // Upload `.velvet/strokes/<noteId>.vnote.json`
                var newDriveVnoteId = note.driveVnoteFileId
                var newVnoteMd5 = note.lastSyncedVnoteMd5
                if (vnoteFile.isFile) {
                    val vnoteRel = vaultPaths.vnoteRelPath(note.noteId)
                    val localMd5 = VNoteCodec.md5Hex(vnoteFile)
                    val remoteExisting = remoteByRel[vnoteRel]
                    if (remoteExisting == null || remoteExisting.md5Checksum != localMd5) {
                        val pushed = uploadOrUpdateAtRelPath(
                            rootFolderId = rootFolderId,
                            relPath = vnoteRel,
                            mimeType = "application/json",
                            file = vnoteFile,
                            existingRemote = remoteExisting,
                        )
                        remoteByRel[vnoteRel] = pushed
                        newDriveVnoteId = pushed.id
                        newVnoteMd5 = pushed.md5Checksum.ifBlank { localMd5 }
                    } else {
                        newDriveVnoteId = remoteExisting.id
                        newVnoteMd5 = localMd5
                    }
                }

                // Upload visible course `.pdf` (immediately viewable in Velvet Storage Windows!)
                var newDrivePdfId = note.drivePdfFileId
                var newPdfMd5 = note.lastSyncedPdfMd5
                if (pdfFile.isFile) {
                    val pdfRel = AcademicFolderHelper.normalizeRelPath(note.linkedPdfRelPath)
                    val localPdfMd5 = VNoteCodec.md5Hex(pdfFile)
                    val remoteExistingPdf = remoteByRel[pdfRel]
                    if (remoteExistingPdf == null || remoteExistingPdf.md5Checksum != localPdfMd5) {
                        val pushedPdf = uploadOrUpdateAtRelPath(
                            rootFolderId = rootFolderId,
                            relPath = pdfRel,
                            mimeType = "application/pdf",
                            file = pdfFile,
                            existingRemote = remoteExistingPdf,
                        )
                        remoteByRel[pdfRel] = pushedPdf
                        newDrivePdfId = pushedPdf.id
                        newPdfMd5 = pushedPdf.md5Checksum.ifBlank { localPdfMd5 }
                    } else {
                        newDrivePdfId = remoteExistingPdf.id
                        newPdfMd5 = localPdfMd5
                    }
                }

                store.upsert(
                    note.copy(
                        drivePdfFileId = newDrivePdfId,
                        driveVnoteFileId = newDriveVnoteId,
                        lastSyncedPdfMd5 = newPdfMd5,
                        lastSyncedVnoteMd5 = newVnoteMd5,
                        isDirty = false,
                        syncStatus = SyncStatus.SYNCED,
                    )
                )
                uploaded++
            }

            // Step 6: Update `.velvet/index.json` manifest locally and on Drive
            val finalNotes = store.getAllNotes()
            val manifest = VelvetIndexManifest(
                version = 1,
                updatedAtMs = System.currentTimeMillis(),
                notes = finalNotes.map { n ->
                    VelvetIndexEntry(
                        noteId = n.noteId,
                        title = n.title,
                        linkedPdfRelPath = n.linkedPdfRelPath,
                        mode = runCatching { PageMode.valueOf(n.mode) }.getOrDefault(PageMode.PAGED),
                        pdfOriginalSha256 = n.pdfOriginalSha256,
                        updatedAtMs = n.updatedAtMs,
                        vnoteMd5 = n.lastSyncedVnoteMd5,
                        pdfMd5 = n.lastSyncedPdfMd5,
                    )
                },
            )
            val indexText = VNoteCodec.encodeIndexManifest(manifest)
            vaultPaths.indexFile.parentFile?.mkdirs()
            vaultPaths.indexFile.writeText(indexText, Charsets.UTF_8)
            val indexRel = AcademicFolderHelper.VELVET_INDEX_FILE
            val existingIndexRemote = remoteByRel[indexRel]
            val localIndexMd5 = VNoteCodec.md5Hex(vaultPaths.indexFile)
            if (existingIndexRemote == null || existingIndexRemote.md5Checksum != localIndexMd5) {
                uploadOrUpdateAtRelPath(
                    rootFolderId = rootFolderId,
                    relPath = indexRel,
                    mimeType = "application/json",
                    file = vaultPaths.indexFile,
                    existingRemote = existingIndexRemote,
                )
            }

            val summaryMsg = buildSummaryMessage(uploaded, downloaded, conflicts, relinked, normalizedSelected.size)
            store.insertSyncLog(
                SyncLogEntity(
                    ok = true,
                    uploaded = uploaded,
                    downloaded = downloaded,
                    conflicts = conflicts,
                    relinked = relinked,
                    message = summaryMsg,
                )
            )
            return SyncSummary(
                ok = true,
                uploaded = uploaded,
                downloaded = downloaded,
                conflicts = conflicts,
                relinked = relinked,
                skipped = skipped,
                errors = errors,
                message = summaryMsg,
            )
        } catch (exc: Exception) {
            errors++
            val errMsg = exc.message ?: "Sinkronisasi Google Drive gagal."
            store.insertSyncLog(
                SyncLogEntity(
                    ok = false,
                    uploaded = uploaded,
                    downloaded = downloaded,
                    conflicts = conflicts,
                    relinked = relinked,
                    message = errMsg,
                )
            )
            return SyncSummary(
                ok = false,
                uploaded = uploaded,
                downloaded = downloaded,
                conflicts = conflicts,
                relinked = relinked,
                skipped = skipped,
                errors = errors,
                message = errMsg,
            )
        }
    }

    private suspend fun relinkMovedNote(
        local: NoteEntity,
        newRelPath: String,
        remotePdf: RemoteDriveFile,
    ) {
        // Update local `.vnote.json` linked_pdf_rel_path so future pushes go to the moved folder!
        val vnoteFile = vaultPaths.vnoteFile(local.noteId)
        val doc = VNoteCodec.readNote(vnoteFile)
        if (doc != null) {
            VNoteCodec.writeNoteAtomic(vnoteFile, doc.copy(linkedPdfRelPath = newRelPath))
        }
        // Remove stale old local PDF copy if different
        val oldPdf = vaultPaths.pdfFileForRelPath(local.linkedPdfRelPath)
        val newPdf = vaultPaths.pdfFileForRelPath(newRelPath)
        if (oldPdf.isFile && oldPdf.absolutePath != newPdf.absolutePath) {
            if (!newPdf.isFile) {
                newPdf.parentFile?.mkdirs()
                oldPdf.copyTo(newPdf, overwrite = true)
            }
            oldPdf.delete()
        }
        val meta = AcademicFolderHelper.detectAcademicMetadata(newRelPath)
        store.upsert(
            local.copy(
                linkedPdfRelPath = newRelPath,
                semesterLabel = meta.semesterLabel,
                semesterNum = meta.semesterNum,
                courseName = meta.courseName,
                isAdmin = meta.isAdmin,
                drivePdfFileId = remotePdf.id,
                lastSyncedPdfMd5 = remotePdf.md5Checksum.ifBlank { local.lastSyncedPdfMd5 },
                isDirty = true, // push updated `.vnote.json` pointer back to Drive
            )
        )
    }

    private suspend fun saveConflictCopy(remoteDoc: NoteDocument, existingLocal: NoteEntity) {
        val ts = conflictTimestampProvider()
        val conflictPdfRel = AcademicFolderHelper.buildConflictRelPath(
            existingLocal.linkedPdfRelPath,
            ts,
        )
        val conflictNoteId = UUID.randomUUID().toString()
        val conflictDoc = remoteDoc.copy(
            noteId = conflictNoteId,
            title = "${remoteDoc.title} (Conflict $ts)",
            linkedPdfRelPath = conflictPdfRel,
            updatedAtMs = System.currentTimeMillis(),
        )
        val conflictVnoteFile = vaultPaths.vnoteFile(conflictNoteId)
        VNoteCodec.writeNoteAtomic(conflictVnoteFile, conflictDoc)

        val meta = AcademicFolderHelper.detectAcademicMetadata(conflictPdfRel)
        store.upsert(
            NoteEntity(
                noteId = conflictNoteId,
                title = conflictDoc.title,
                linkedPdfRelPath = conflictPdfRel,
                semesterLabel = meta.semesterLabel,
                semesterNum = meta.semesterNum,
                courseName = meta.courseName,
                isAdmin = meta.isAdmin,
                mode = conflictDoc.mode.name,
                isLecturePdf = conflictDoc.mode == PageMode.PDF_ANNOTATION,
                hasAnnotations = true,
                templateStyle = conflictDoc.template.style.name,
                paperColor = conflictDoc.template.paperColor.name,
                pageCount = conflictDoc.pages.size.coerceAtLeast(1),
                pdfOriginalSha256 = conflictDoc.pdfOriginalSha256,
                isDirty = true,
                syncStatus = SyncStatus.CONFLICT,
                createdAtMs = conflictDoc.createdAtMs,
                updatedAtMs = conflictDoc.updatedAtMs,
            )
        )
    }

    private suspend fun uploadOrUpdateAtRelPath(
        rootFolderId: String,
        relPath: String,
        mimeType: String,
        file: File,
        existingRemote: RemoteDriveFile?,
    ): RemoteDriveFile {
        val norm = AcademicFolderHelper.normalizeRelPath(relPath)
        return if (existingRemote != null && existingRemote.id.isNotBlank()) {
            driveClient.updateFile(existingRemote.id, mimeType, file).copy(relPath = norm)
        } else {
            val parentDir = AcademicFolderHelper.parentDirOf(norm)
            val fileName = AcademicFolderHelper.fileNameOf(norm)
            val parentId = driveClient.findOrCreateSubpath(rootFolderId, parentDir)
            driveClient.uploadNewFile(parentId, fileName, mimeType, file).copy(relPath = norm)
        }
    }

    private fun buildSummaryMessage(
        uploaded: Int,
        downloaded: Int,
        conflicts: Int,
        relinked: Int,
        selectedFolderCount: Int = 0,
    ): String {
        val parts = mutableListOf<String>()
        if (uploaded > 0) parts.add("$uploaded diunggah")
        if (downloaded > 0) parts.add("$downloaded diunduh")
        if (relinked > 0) parts.add("$relinked dipindahkan (Auto-Sort)")
        if (conflicts > 0) parts.add("$conflicts salinan konflik aman")
        val base = if (parts.isEmpty()) "Semua catatan sudah sinkron" else parts.joinToString(" • ")
        return if (selectedFolderCount > 0) "$base ($selectedFolderCount folder terpilih)" else base
    }

    companion object {
        const val ROOT_FILES_TOKEN = "__ROOT__"

        fun matchesSelectedFolders(relPath: String, selectedFolders: Set<String>): Boolean {
            if (selectedFolders.isEmpty()) return true
            val norm = AcademicFolderHelper.normalizeRelPath(relPath)
            if (norm.isBlank()) return false
            if (norm == AcademicFolderHelper.VELVET_HIDDEN_DIR ||
                norm.startsWith("${AcademicFolderHelper.VELVET_HIDDEN_DIR}/")
            ) {
                return true
            }
            if (!norm.contains('/')) {
                return ROOT_FILES_TOKEN in selectedFolders
            }
            for (raw in selectedFolders) {
                val f = AcademicFolderHelper.normalizeRelPath(raw)
                if (f.isBlank() || f == ROOT_FILES_TOKEN) continue
                if (norm.equals(f, ignoreCase = true) || norm.startsWith("$f/", ignoreCase = true)) {
                    return true
                }
            }
            return false
        }
    }
}
