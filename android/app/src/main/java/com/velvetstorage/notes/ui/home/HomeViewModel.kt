package com.velvetstorage.notes.ui.home

import android.content.ContentResolver
import android.net.Uri
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import com.velvetstorage.notes.VelvetNotesApplication
import com.velvetstorage.notes.data.VelvetSettings
import com.velvetstorage.notes.data.db.NoteEntity
import com.velvetstorage.notes.data.drive.DriveBrowserItem
import com.velvetstorage.notes.data.drive.SyncSummary
import com.velvetstorage.notes.data.model.AcademicFolderHelper
import com.velvetstorage.notes.data.model.PageMode
import com.velvetstorage.notes.data.model.PageSizePreset
import com.velvetstorage.notes.data.model.PageTemplateConfig
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

sealed class NavDestination {
    data object Home : NavDestination()
    data object AllNotes : NavDestination()
    data object LecturePdfs : NavDestination()
    data object GoogleDrive : NavDestination()
    data class Course(val semesterLabel: String, val courseName: String) : NavDestination()
}

data class DriveBreadcrumb(
    val folderId: String,
    val name: String,
    val relPath: String,
)

data class DriveBrowserState(
    val stack: List<DriveBreadcrumb> = emptyList(),
    val items: List<DriveBrowserItem> = emptyList(),
    val isLoading: Boolean = false,
    val errorMessage: String? = null,
    val busyItemId: String? = null,
    val showHiddenVelvet: Boolean = false,
    val hasLoadedOnce: Boolean = false,
) {
    val currentFolder: DriveBreadcrumb? get() = stack.lastOrNull()
    val currentRelPath: String get() = currentFolder?.relPath.orEmpty()
}

data class SemesterGroup(
    val semesterNum: Int,
    val semesterLabel: String,
    val roman: String,
    val courses: List<CourseSummary>,
)

data class CourseSummary(
    val semesterLabel: String,
    val courseName: String,
    val folderRelPath: String,
    val count: Int,
)

data class HomeUiState(
    val destination: NavDestination = NavDestination.Home,
    val searchQuery: String = "",
    val visibleNotes: List<NoteEntity> = emptyList(),
    val localPdfRelPaths: Set<String> = emptySet(),
    val allNotesCount: Int = 0,
    val lecturePdfCount: Int = 0,
    val semesterGroups: List<SemesterGroup> = emptyList(),
    val existingFolders: List<String> = emptyList(),
    val pendingSyncCount: Int = 0,
    val isSyncing: Boolean = false,
    val settings: VelvetSettings = VelvetSettings(),
    val driveBrowser: DriveBrowserState = DriveBrowserState(),
    val statusBanner: String? = null,
)

class HomeViewModel(
    private val app: VelvetNotesApplication,
) : ViewModel() {

    private val _destination = MutableStateFlow<NavDestination>(NavDestination.Home)
    private val _searchQuery = MutableStateFlow("")
    private val _statusBanner = MutableStateFlow<String?>(null)
    private val _driveBrowser = MutableStateFlow(DriveBrowserState())

    private val notesFlow = app.noteRepository.observeAllNotes()
    private val pendingFlow = app.noteRepository.observePendingCount()

    val uiState: StateFlow<HomeUiState> = combine(
        combine(_destination, _searchQuery, notesFlow) { dest, q, notes -> Triple(dest, q, notes) },
        combine(pendingFlow, app.isSyncing, app.settingsStore.settings, _statusBanner) { pending, syncing, s, banner ->
            Quad(pending, syncing, s, banner)
        },
        _driveBrowser,
    ) { (dest, query, notes), (pending, syncing, settings, banner), browser ->
        val filtered = filterNotes(notes, dest, query)
        val semesters = buildSemesterGroups(notes)
        val folders = notes.mapNotNull { n ->
            AcademicFolderHelper.parentDirOf(n.linkedPdfRelPath).takeIf { it.isNotBlank() }
        }.distinct().sorted()
        val localPaths = notes.map { AcademicFolderHelper.normalizeRelPath(it.linkedPdfRelPath) }.toSet()

        HomeUiState(
            destination = dest,
            searchQuery = query,
            visibleNotes = filtered,
            localPdfRelPaths = localPaths,
            allNotesCount = notes.size,
            lecturePdfCount = notes.count { it.isLecturePdf },
            semesterGroups = semesters,
            existingFolders = folders,
            pendingSyncCount = pending,
            isSyncing = syncing,
            settings = settings,
            driveBrowser = browser,
            statusBanner = banner,
        )
    }.stateIn(
        scope = viewModelScope,
        started = SharingStarted.WhileSubscribed(5000),
        initialValue = HomeUiState(settings = app.settingsStore.current()),
    )

    fun selectDestination(dest: NavDestination) {
        _destination.value = dest
        if (dest == NavDestination.GoogleDrive) {
            ensureDriveBrowserLoaded()
        }
    }

    fun updateSearchQuery(query: String) {
        _searchQuery.value = query
    }

    fun clearStatusBanner() {
        _statusBanner.value = null
    }

    // -------------------------------------------------------------------------
    // Live Google Drive Folder Browser Actions
    // -------------------------------------------------------------------------

    fun ensureDriveBrowserLoaded(forceReload: Boolean = false) {
        val s = app.settingsStore.current()
        if (!s.isSignedIn) {
            _driveBrowser.value = DriveBrowserState(
                errorMessage = null,
                hasLoadedOnce = false,
            )
            return
        }
        val rootId = s.driveFolderId.ifBlank { "root" }
        val rootName = s.driveFolderName
            .substringAfterLast('/')
            .trim()
            .ifBlank { if (rootId == "root") "My Drive" else "Folder Kuliah" }

        val current = _driveBrowser.value
        val rootChanged = current.stack.firstOrNull()?.folderId != rootId
        if (!forceReload && current.hasLoadedOnce && !rootChanged && current.errorMessage == null) {
            return
        }
        val rootCrumb = DriveBreadcrumb(folderId = rootId, name = rootName, relPath = "")
        loadDriveFolder(listOf(rootCrumb))
    }

    fun openDriveSubfolder(item: DriveBrowserItem) {
        if (!item.isFolder) return
        val nextStack = _driveBrowser.value.stack + DriveBreadcrumb(
            folderId = item.id,
            name = item.name,
            relPath = AcademicFolderHelper.normalizeRelPath(item.relPath),
        )
        loadDriveFolder(nextStack)
    }

    fun navigateDriveBreadcrumb(index: Int) {
        val cur = _driveBrowser.value.stack
        if (index !in cur.indices || index == cur.lastIndex) return
        loadDriveFolder(cur.take(index + 1))
    }

    fun navigateDriveUp() {
        val cur = _driveBrowser.value.stack
        if (cur.size <= 1) return
        loadDriveFolder(cur.dropLast(1))
    }

    fun refreshDriveFolder() {
        val cur = _driveBrowser.value.stack
        if (cur.isEmpty()) {
            ensureDriveBrowserLoaded(forceReload = true)
        } else {
            loadDriveFolder(cur)
        }
    }

    fun toggleShowHiddenVelvet() {
        _driveBrowser.update { it.copy(showHiddenVelvet = !it.showHiddenVelvet) }
        refreshDriveFolder()
    }

    fun createDriveSubfolder(name: String) {
        val clean = name.trim()
        if (clean.isEmpty()) return
        val parentId = _driveBrowser.value.currentFolder?.folderId ?: return
        viewModelScope.launch {
            _driveBrowser.update { it.copy(isLoading = true, errorMessage = null) }
            try {
                withContext(Dispatchers.IO) {
                    app.createDriveClient().createFolder(clean, parentId)
                }
                _statusBanner.value = "Folder \"$clean\" dibuat di Google Drive."
                loadDriveFolder(_driveBrowser.value.stack)
            } catch (exc: Exception) {
                _driveBrowser.update {
                    it.copy(
                        isLoading = false,
                        errorMessage = exc.message ?: "Gagal membuat folder di Google Drive.",
                    )
                }
            }
        }
    }

    fun openDrivePdfInAnnotator(
        item: DriveBrowserItem,
        onReady: (noteId: String) -> Unit,
    ) {
        if (_driveBrowser.value.busyItemId != null) return
        viewModelScope.launch {
            _driveBrowser.update { it.copy(busyItemId = item.id) }
            try {
                val note = app.noteRepository.openOrDownloadDrivePdf(app.createDriveClient(), item)
                if (note != null) {
                    onReady(note.noteId)
                } else {
                    _statusBanner.value = "Gagal mengunduh PDF \"${item.name}\" dari Google Drive."
                }
            } catch (exc: Exception) {
                _statusBanner.value = exc.message ?: "Gagal membuka file dari Google Drive."
            } finally {
                _driveBrowser.update { it.copy(busyItemId = null) }
            }
        }
    }

    fun downloadDriveNonPdfForExternalOpen(
        item: DriveBrowserItem,
        onReady: (file: File, mimeType: String) -> Unit,
    ) {
        if (_driveBrowser.value.busyItemId != null) return
        viewModelScope.launch {
            _driveBrowser.update { it.copy(busyItemId = item.id) }
            try {
                val file = app.noteRepository.downloadDriveFileToCache(app.createDriveClient(), item)
                if (file != null) {
                    onReady(file, item.mimeType.ifBlank { "*/*" })
                } else {
                    _statusBanner.value = "Gagal mengunduh \"${item.name}\"."
                }
            } catch (exc: Exception) {
                _statusBanner.value = exc.message ?: "Gagal mengunduh file dari Google Drive."
            } finally {
                _driveBrowser.update { it.copy(busyItemId = null) }
            }
        }
    }

    private fun loadDriveFolder(targetStack: List<DriveBreadcrumb>) {
        val target = targetStack.lastOrNull() ?: return
        val showHidden = _driveBrowser.value.showHiddenVelvet
        viewModelScope.launch {
            _driveBrowser.update {
                it.copy(
                    stack = targetStack,
                    isLoading = true,
                    errorMessage = null,
                )
            }
            try {
                val items = withContext(Dispatchers.IO) {
                    app.createDriveClient().listFolderContents(
                        folderId = target.folderId,
                        currentRelPrefix = target.relPath,
                        includeHiddenVelvet = showHidden,
                    )
                }
                _driveBrowser.update {
                    it.copy(
                        stack = targetStack,
                        items = items,
                        isLoading = false,
                        errorMessage = null,
                        hasLoadedOnce = true,
                    )
                }
            } catch (exc: Exception) {
                _driveBrowser.update {
                    it.copy(
                        stack = targetStack,
                        isLoading = false,
                        errorMessage = exc.message ?: "Gagal memuat isi folder Google Drive.",
                        hasLoadedOnce = true,
                    )
                }
            }
        }
    }

    // -------------------------------------------------------------------------
    // Local Note & Sync Actions
    // -------------------------------------------------------------------------

    fun createNewNote(
        title: String,
        folderRelPath: String,
        mode: PageMode,
        pageSizePreset: PageSizePreset,
        template: PageTemplateConfig,
        onCreated: (noteId: String) -> Unit,
    ) {
        viewModelScope.launch {
            val doc = app.noteRepository.createNewNote(
                title = title,
                folderRelPath = folderRelPath,
                mode = mode,
                pageSizePreset = pageSizePreset,
                template = template,
            )
            onCreated(doc.noteId)
        }
    }

    fun importLecturePdf(
        contentResolver: ContentResolver,
        uri: Uri,
        folderRelPath: String,
        onImported: (noteId: String) -> Unit,
    ) {
        viewModelScope.launch {
            val imported = app.noteRepository.importLecturePdf(contentResolver, uri, folderRelPath)
            if (imported != null) {
                _statusBanner.value = "PDF \"${imported.title}\" siap dicoret-coret!"
                onImported(imported.noteId)
            } else {
                _statusBanner.value = "Gagal mengimpor file PDF tersebut."
            }
        }
    }

    fun renameOrMoveNote(noteId: String, newTitle: String, newFolder: String) {
        viewModelScope.launch {
            val ok = app.noteRepository.renameOrMoveNote(noteId, newTitle, newFolder)
            if (ok) {
                _statusBanner.value = "Catatan diperbarui."
            }
        }
    }

    fun deleteNote(noteId: String) {
        viewModelScope.launch {
            app.noteRepository.deleteNote(noteId)
            _statusBanner.value = "Catatan dihapus dari perangkat."
        }
    }

    fun triggerSyncNow(onResult: ((SyncSummary) -> Unit)? = null) {
        viewModelScope.launch {
            val summary = app.runDriveSyncNow()
            _statusBanner.value = summary.message
            if (_destination.value == NavDestination.GoogleDrive) {
                refreshDriveFolder()
            }
            onResult?.invoke(summary)
        }
    }

    private fun filterNotes(
        allNotes: List<NoteEntity>,
        dest: NavDestination,
        query: String,
    ): List<NoteEntity> {
        val base = when (dest) {
            NavDestination.Home -> allNotes.take(24)
            NavDestination.AllNotes -> allNotes
            NavDestination.LecturePdfs -> allNotes.filter { it.isLecturePdf }
            NavDestination.GoogleDrive -> emptyList()
            is NavDestination.Course -> allNotes.filter {
                it.semesterLabel == dest.semesterLabel && it.courseName == dest.courseName
            }
        }
        val q = query.trim().lowercase()
        if (q.isEmpty()) return base
        return base.filter { n ->
            n.title.lowercase().contains(q) ||
                n.courseName.lowercase().contains(q) ||
                n.semesterLabel.lowercase().contains(q) ||
                n.linkedPdfRelPath.lowercase().contains(q)
        }
    }

    private fun buildSemesterGroups(notes: List<NoteEntity>): List<SemesterGroup> {
        val bySem = linkedMapOf<Pair<Int, String>, MutableList<NoteEntity>>()
        for (n in notes) {
            if (n.courseName.isBlank()) continue
            val key = n.semesterNum to n.semesterLabel.ifBlank { "Folder Lainnya" }
            bySem.getOrPut(key) { mutableListOf() }.add(n)
        }
        return bySem.entries
            .sortedWith(compareBy<Map.Entry<Pair<Int, String>, *>> {
                if (it.key.first == 0) 999 else it.key.first
            }.thenBy { it.key.second })
            .map { (key, list) ->
                val (semNum, semLabel) = key
                val courses = list.groupBy { it.courseName }
                    .entries
                    .sortedBy { it.key.lowercase() }
                    .map { (course, items) ->
                        val sampleFolder = items.firstOrNull()?.let {
                            AcademicFolderHelper.parentDirOf(it.linkedPdfRelPath)
                        }.orEmpty()
                        CourseSummary(
                            semesterLabel = if (semNum > 0) semLabel else "",
                            courseName = course,
                            folderRelPath = sampleFolder,
                            count = items.size,
                        )
                    }
                SemesterGroup(
                    semesterNum = semNum,
                    semesterLabel = semLabel,
                    roman = if (semNum > 0) AcademicFolderHelper.toRoman(semNum) else "★",
                    courses = courses,
                )
            }
    }

    private data class Quad<A, B, C, D>(val a: A, val b: B, val c: C, val d: D)

    class Factory(private val app: VelvetNotesApplication) : ViewModelProvider.Factory {
        @Suppress("UNCHECKED_CAST")
        override fun <T : ViewModel> create(modelClass: Class<T>): T {
            return HomeViewModel(app) as T
        }
    }
}
