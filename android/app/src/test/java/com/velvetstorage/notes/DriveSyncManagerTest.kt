package com.velvetstorage.notes

import com.velvetstorage.notes.data.db.NoteEntity
import com.velvetstorage.notes.data.db.SyncLogEntity
import com.velvetstorage.notes.data.db.SyncStatus
import com.velvetstorage.notes.data.drive.DriveAccountInfo
import com.velvetstorage.notes.data.drive.DriveClient
import com.velvetstorage.notes.data.drive.DriveFolderItem
import com.velvetstorage.notes.data.drive.DriveSyncManager
import com.velvetstorage.notes.data.drive.NoteSyncStore
import com.velvetstorage.notes.data.drive.RemoteDriveFile
import com.velvetstorage.notes.data.model.AcademicFolderHelper
import com.velvetstorage.notes.data.model.NoteDocument
import com.velvetstorage.notes.data.model.NotePage
import com.velvetstorage.notes.data.model.PageMode
import com.velvetstorage.notes.data.model.PageSizePreset
import com.velvetstorage.notes.data.model.PageTemplateConfig
import com.velvetstorage.notes.data.model.StrokePoint
import com.velvetstorage.notes.data.model.VectorStroke
import com.velvetstorage.notes.data.repo.VaultStoragePaths
import com.velvetstorage.notes.data.serializer.PdfMetadataHelper
import com.velvetstorage.notes.data.serializer.VNoteCodec
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

private class InMemorySyncStore : NoteSyncStore {
    val notes = linkedMapOf<String, NoteEntity>()
    val logs = mutableListOf<SyncLogEntity>()

    override suspend fun getAllNotes(): List<NoteEntity> = notes.values.toList()
    override suspend fun getById(noteId: String): NoteEntity? = notes[noteId]
    override suspend fun getByLinkedPdfRelPath(relPath: String): NoteEntity? =
        notes.values.firstOrNull {
            AcademicFolderHelper.normalizeRelPath(it.linkedPdfRelPath) == AcademicFolderHelper.normalizeRelPath(relPath)
        }
    override suspend fun upsert(note: NoteEntity) {
        notes[note.noteId] = note
    }
    override suspend fun insertSyncLog(log: SyncLogEntity) {
        logs.add(log)
    }
}

private class FakeDriveClient : DriveClient {
    private var nextId = 1
    private val folderIdToPath = mutableMapOf("drive-root" to "")
    private val pathToFolderId = mutableMapOf("" to "drive-root")

    data class StoredFile(
        val id: String,
        val relPath: String,
        val mimeType: String,
        var bytes: ByteArray,
        val parentId: String,
    )

    val filesById = linkedMapOf<String, StoredFile>()

    fun putRemoteFile(relPath: String, mimeType: String, bytes: ByteArray): RemoteDriveFile {
        val norm = AcademicFolderHelper.normalizeRelPath(relPath)
        val existing = filesById.values.firstOrNull { it.relPath == norm }
        if (existing != null) {
            existing.bytes = bytes.copyOf()
            return toRemote(existing)
        }
        val id = "file-${nextId++}"
        val parentPath = AcademicFolderHelper.parentDirOf(norm)
        val parentId = pathToFolderId.getOrPut(parentPath) {
            val fid = "folder-${nextId++}"
            folderIdToPath[fid] = parentPath
            fid
        }
        val stored = StoredFile(id, norm, mimeType, bytes.copyOf(), parentId)
        filesById[id] = stored
        return toRemote(stored)
    }

    fun moveRemoteFile(oldRelPath: String, newRelPath: String) {
        val oldNorm = AcademicFolderHelper.normalizeRelPath(oldRelPath)
        val newNorm = AcademicFolderHelper.normalizeRelPath(newRelPath)
        val found = filesById.values.first { it.relPath == oldNorm }
        filesById[found.id] = found.copy(relPath = newNorm)
    }

    private fun toRemote(s: StoredFile): RemoteDriveFile = RemoteDriveFile(
        id = s.id,
        name = AcademicFolderHelper.fileNameOf(s.relPath),
        relPath = s.relPath,
        mimeType = s.mimeType,
        md5Checksum = VNoteCodec.md5Hex(s.bytes),
        sizeBytes = s.bytes.size.toLong(),
        parentId = s.parentId,
    )

    override suspend fun getAccountInfo(): DriveAccountInfo = DriveAccountInfo("student@uni.ac.id", "Ataya")

    override suspend fun listFolders(parentId: String): List<DriveFolderItem> = emptyList()

    override suspend fun listFolderContents(
        folderId: String,
        currentRelPrefix: String,
        includeHiddenVelvet: Boolean,
    ): List<com.velvetstorage.notes.data.drive.DriveBrowserItem> = emptyList()

    override suspend fun createFolder(name: String, parentId: String): DriveFolderItem {
        val parent = folderIdToPath[parentId].orEmpty()
        val rel = if (parent.isEmpty()) name else "$parent/$name"
        val fid = pathToFolderId.getOrPut(rel) {
            val id = "folder-${nextId++}"
            folderIdToPath[id] = rel
            id
        }
        return DriveFolderItem(fid, name)
    }

    override suspend fun listTree(rootFolderId: String): List<RemoteDriveFile> =
        filesById.values.map { toRemote(it) }

    override suspend fun findOrCreateSubpath(rootFolderId: String, relDir: String): String {
        val norm = AcademicFolderHelper.normalizeRelPath(relDir)
        if (norm.isEmpty()) return rootFolderId
        return pathToFolderId.getOrPut(norm) {
            val id = "folder-${nextId++}"
            folderIdToPath[id] = norm
            id
        }
    }

    override suspend fun uploadNewFile(
        parentId: String,
        name: String,
        mimeType: String,
        file: File,
    ): RemoteDriveFile {
        val parentPath = folderIdToPath[parentId].orEmpty()
        val rel = if (parentPath.isEmpty()) name else "$parentPath/$name"
        return putRemoteFile(rel, mimeType, file.readBytes())
    }

    override suspend fun updateFile(fileId: String, mimeType: String, file: File): RemoteDriveFile {
        val existing = filesById[fileId] ?: error("Missing fileId $fileId")
        existing.bytes = file.readBytes()
        return toRemote(existing)
    }

    override suspend fun downloadFile(fileId: String, destFile: File): Boolean {
        val stored = filesById[fileId] ?: return false
        destFile.parentFile?.mkdirs()
        destFile.writeBytes(stored.bytes)
        return true
    }
}

class DriveSyncManagerTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    @Test
    fun sync_pushesDualFiles_pullsWindowsLecturePdf_andIsMd5Idempotent() = runTest {
        val vault = VaultStoragePaths(tempFolder.newFolder("vault")).also { it.ensureDirs() }
        val store = InMemorySyncStore()
        val drive = FakeDriveClient()

        // Pre-seed a lecture PDF uploaded from Velvet Storage Windows!
        drive.putRemoteFile(
            relPath = "Semester_3/OS/Modul_Deadlock.pdf",
            mimeType = "application/pdf",
            bytes = "%PDF-1.4\nDeadlock Slides\n%%EOF\n".toByteArray(),
        )

        // Create a local offline handwritten note on Android
        val doc = NoteDocument.createNew(
            title = "Catatan OSPF",
            folderRelPath = "Semester_3/JarKom",
            mode = PageMode.PAGED,
            pageSizePreset = PageSizePreset.A4_PORTRAIT,
            template = PageTemplateConfig(),
        )
        VNoteCodec.writeNoteAtomic(vault.vnoteFile(doc.noteId), doc)
        val localPdf = vault.pdfFileForRelPath(doc.linkedPdfRelPath)
        localPdf.parentFile?.mkdirs()
        localPdf.writeText("%PDF-1.4\nHandwritten OSPF\n%%EOF\n")
        PdfMetadataHelper.appendVelvetNoteId(localPdf, doc.noteId)

        store.upsert(
            NoteEntity(
                noteId = doc.noteId,
                title = doc.title,
                linkedPdfRelPath = doc.linkedPdfRelPath,
                semesterLabel = "Semester 3",
                semesterNum = 3,
                courseName = "JarKom",
                isDirty = true,
                syncStatus = SyncStatus.PENDING,
            )
        )

        val manager = DriveSyncManager(vault, store, drive) { "20261206-1500" }
        val first = manager.sync("drive-root")

        assertTrue(first.ok)
        assertEquals(1, first.uploaded)
        assertTrue(first.downloaded >= 1)

        // Verify both visible PDF & hidden `.velvet/` vector files landed on Drive
        val remotePaths = drive.filesById.values.map { it.relPath }.toSet()
        assertTrue("Semester_3/JarKom/Catatan OSPF.pdf" in remotePaths)
        assertTrue(".velvet/strokes/${doc.noteId}.vnote.json" in remotePaths)
        assertTrue(".velvet/index.json" in remotePaths)

        // Verify Windows lecture PDF was pulled and cataloged under Semester 3 / OS
        val lecture = store.getByLinkedPdfRelPath("Semester_3/OS/Modul_Deadlock.pdf")
        assertNotNull(lecture)
        assertTrue(lecture!!.isLecturePdf)
        assertEquals("Semester 3", lecture.semesterLabel)
        assertEquals("OS", lecture.courseName)
        assertTrue(vault.pdfFileForRelPath("Semester_3/OS/Modul_Deadlock.pdf").isFile)

        // Verify second sync is MD5-idempotent (0 uploads, 0 downloads)
        val second = manager.sync("drive-root")
        assertTrue(second.ok)
        assertEquals(0, second.uploaded)
        assertEquals(0, second.downloaded)
    }

    @Test
    fun sync_relinksMovedPdfAfterWindowsAutoSort() = runTest {
        val vault = VaultStoragePaths(tempFolder.newFolder("vault_autosort")).also { it.ensureDirs() }
        val store = InMemorySyncStore()
        val drive = FakeDriveClient()

        val doc = NoteDocument.createNew(
            title = "Catatan Routing",
            folderRelPath = "malas mode",
            mode = PageMode.PAGED,
            pageSizePreset = PageSizePreset.A4_PORTRAIT,
            template = PageTemplateConfig(),
        )
        VNoteCodec.writeNoteAtomic(vault.vnoteFile(doc.noteId), doc)
        val pdfFile = vault.pdfFileForRelPath(doc.linkedPdfRelPath)
        pdfFile.parentFile?.mkdirs()
        pdfFile.writeText("%PDF-1.4\nRouting\n%%EOF\n")
        PdfMetadataHelper.appendVelvetNoteId(pdfFile, doc.noteId)

        store.upsert(
            NoteEntity(
                noteId = doc.noteId,
                title = doc.title,
                linkedPdfRelPath = doc.linkedPdfRelPath,
                isDirty = true,
            )
        )

        val manager = DriveSyncManager(vault, store, drive) { "20261206-1505" }
        assertTrue(manager.sync("drive-root").ok)

        // Simulate Velvet Storage Windows Auto-Sort moving the PDF!
        drive.moveRemoteFile("malas mode/Catatan Routing.pdf", "Semester_3/JarKom/Catatan Routing.pdf")

        val afterMove = manager.sync("drive-root")
        assertTrue(afterMove.ok)
        assertEquals(1, afterMove.relinked)

        val updated = store.getById(doc.noteId)!!
        assertEquals("Semester_3/JarKom/Catatan Routing.pdf", updated.linkedPdfRelPath)
        assertEquals("Semester 3", updated.semesterLabel)
        assertEquals("JarKom", updated.courseName)
        assertFalse(updated.isDirty)
    }

    @Test
    fun sync_createsConflictCopyInsteadOfOverwritingOfflineEdits() = runTest {
        val vault = VaultStoragePaths(tempFolder.newFolder("vault_conflict")).also { it.ensureDirs() }
        val store = InMemorySyncStore()
        val drive = FakeDriveClient()

        val doc = NoteDocument.createNew(
            title = "Diagram ERD",
            folderRelPath = "Semester_3/Basis Data",
            mode = PageMode.INFINITE,
            pageSizePreset = PageSizePreset.INFINITE,
            template = PageTemplateConfig(),
        )
        VNoteCodec.writeNoteAtomic(vault.vnoteFile(doc.noteId), doc)
        val pdfFile = vault.pdfFileForRelPath(doc.linkedPdfRelPath)
        pdfFile.parentFile?.mkdirs()
        pdfFile.writeText("%PDF-1.4\nERD v1\n%%EOF\n")
        PdfMetadataHelper.appendVelvetNoteId(pdfFile, doc.noteId)

        store.upsert(
            NoteEntity(
                noteId = doc.noteId,
                title = doc.title,
                linkedPdfRelPath = doc.linkedPdfRelPath,
                semesterLabel = "Semester 3",
                semesterNum = 3,
                courseName = "Basis Data",
                mode = PageMode.INFINITE.name,
                isDirty = true,
            )
        )

        val manager = DriveSyncManager(vault, store, drive) { "20261206-1600" }
        assertTrue(manager.sync("drive-root").ok)

        // Now BOTH devices edit the same note offline!
        // Remote device uploads a modified `.vnote.json`
        val remoteEdited = doc.copy(
            pages = listOf(
                NotePage(
                    index = 0,
                    strokes = listOf(VectorStroke(id = "remote-s", points = listOf(StrokePoint(10f, 10f)))),
                )
            )
        )
        drive.putRemoteFile(
            relPath = ".velvet/strokes/${doc.noteId}.vnote.json",
            mimeType = "application/json",
            bytes = VNoteCodec.encodeNote(remoteEdited).toByteArray(),
        )

        // Local tablet also modified its copy and marked dirty
        val localEdited = doc.copy(
            pages = listOf(
                NotePage(
                    index = 0,
                    strokes = listOf(VectorStroke(id = "local-s", points = listOf(StrokePoint(99f, 99f)))),
                )
            )
        )
        VNoteCodec.writeNoteAtomic(vault.vnoteFile(doc.noteId), localEdited)
        store.upsert(store.getById(doc.noteId)!!.copy(isDirty = true, syncStatus = SyncStatus.PENDING))

        val conflictSync = manager.sync("drive-root")
        assertTrue(conflictSync.ok)
        assertEquals(1, conflictSync.conflicts)

        // Original local note is preserved AND remote version saved safely as Conflict sibling!
        assertEquals(2, store.getAllNotes().size)
        val conflictNote = store.getAllNotes().firstOrNull { it.linkedPdfRelPath.contains("(Conflict 20261206-1600)") }
        assertNotNull(conflictNote)
        val localReloaded = VNoteCodec.readNote(vault.vnoteFile(doc.noteId))!!
        assertEquals("local-s", localReloaded.pages[0].strokes[0].id)
    }

    @Test
    fun sync_selectiveFolderBackup_syncsOnlyChosenFoldersAndPreservesOthers() = runTest {
        val vault = VaultStoragePaths(tempFolder.newFolder("vault_selective")).also { it.ensureDirs() }
        val store = InMemorySyncStore()
        val drive = FakeDriveClient()

        // Remote has files in both Semester_4 and Semester_1
        drive.putRemoteFile(
            relPath = "Semester_4/JarKom/Slide_Routing.pdf",
            mimeType = "application/pdf",
            bytes = "%PDF-1.4\nSlide Routing\n%%EOF\n".toByteArray(),
        )
        drive.putRemoteFile(
            relPath = "Semester_1/Pancasila/Arsip_Lama.pdf",
            mimeType = "application/pdf",
            bytes = "%PDF-1.4\nArsip Lama\n%%EOF\n".toByteArray(),
        )

        // Local has dirty notes in both Semester_4 and Semester_1
        val sem4Doc = NoteDocument.createNew(
            title = "Catatan BGP",
            folderRelPath = "Semester_4/JarKom",
            mode = PageMode.PAGED,
            pageSizePreset = PageSizePreset.A4_PORTRAIT,
            template = PageTemplateConfig(),
        )
        VNoteCodec.writeNoteAtomic(vault.vnoteFile(sem4Doc.noteId), sem4Doc)
        vault.pdfFileForRelPath(sem4Doc.linkedPdfRelPath).apply {
            parentFile?.mkdirs()
            writeText("%PDF-1.4\nBGP\n%%EOF\n")
            PdfMetadataHelper.appendVelvetNoteId(this, sem4Doc.noteId)
        }
        store.upsert(
            NoteEntity(
                noteId = sem4Doc.noteId,
                title = sem4Doc.title,
                linkedPdfRelPath = sem4Doc.linkedPdfRelPath,
                isDirty = true,
                syncStatus = SyncStatus.PENDING,
            )
        )

        val sem1Doc = NoteDocument.createNew(
            title = "Catatan Lama",
            folderRelPath = "Semester_1/Pancasila",
            mode = PageMode.PAGED,
            pageSizePreset = PageSizePreset.A4_PORTRAIT,
            template = PageTemplateConfig(),
        )
        VNoteCodec.writeNoteAtomic(vault.vnoteFile(sem1Doc.noteId), sem1Doc)
        vault.pdfFileForRelPath(sem1Doc.linkedPdfRelPath).apply {
            parentFile?.mkdirs()
            writeText("%PDF-1.4\nLama\n%%EOF\n")
            PdfMetadataHelper.appendVelvetNoteId(this, sem1Doc.noteId)
        }
        store.upsert(
            NoteEntity(
                noteId = sem1Doc.noteId,
                title = sem1Doc.title,
                linkedPdfRelPath = sem1Doc.linkedPdfRelPath,
                isDirty = true,
                syncStatus = SyncStatus.PENDING,
            )
        )

        // Sync ONLY Semester_4
        val manager = DriveSyncManager(vault, store, drive) { "20261206-1700" }
        val res = manager.sync("drive-root", selectedFolders = setOf("Semester_4"))

        assertTrue(res.ok)
        assertEquals(1, res.uploaded)
        assertTrue(res.message.contains("1 folder terpilih"))

        // Semester_4 note was uploaded & Semester_4 remote PDF was downloaded
        val remotePaths = drive.filesById.values.map { it.relPath }.toSet()
        assertTrue(sem4Doc.linkedPdfRelPath in remotePaths)
        assertFalse(sem1Doc.linkedPdfRelPath in remotePaths)
        assertNotNull(store.getByLinkedPdfRelPath("Semester_4/JarKom/Slide_Routing.pdf"))
        assertTrue(store.getByLinkedPdfRelPath("Semester_1/Pancasila/Arsip_Lama.pdf") == null)

        // Unselected Semester_1 local note stays intact & still dirty (untouched, not deleted!)
        val sem1After = store.getById(sem1Doc.noteId)!!
        assertTrue(sem1After.isDirty)
        assertTrue(vault.pdfFileForRelPath(sem1Doc.linkedPdfRelPath).isFile)

        // Verify matchesSelectedFolders edge cases
        assertTrue(DriveSyncManager.matchesSelectedFolders("Semester_4/JarKom/a.pdf", setOf("Semester_4")))
        assertFalse(DriveSyncManager.matchesSelectedFolders("Semester_1/a.pdf", setOf("Semester_4")))
        assertTrue(DriveSyncManager.matchesSelectedFolders(".velvet/index.json", setOf("Semester_4")))
        assertTrue(DriveSyncManager.matchesSelectedFolders("loose.pdf", setOf(DriveSyncManager.ROOT_FILES_TOKEN)))
        assertFalse(DriveSyncManager.matchesSelectedFolders("loose.pdf", setOf("Semester_4")))
    }
}
