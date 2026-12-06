package com.velvetstorage.notes

import android.app.Application
import com.velvetstorage.notes.data.SettingsStore
import com.velvetstorage.notes.data.db.VelvetDatabase
import com.velvetstorage.notes.data.drive.DriveRestClient
import com.velvetstorage.notes.data.drive.DriveSyncManager
import com.velvetstorage.notes.data.drive.DriveSyncWorker
import com.velvetstorage.notes.data.drive.GoogleAuthHelper
import com.velvetstorage.notes.data.drive.RoomNoteSyncStore
import com.velvetstorage.notes.data.drive.SyncSummary
import com.velvetstorage.notes.data.repo.NoteRepository
import com.velvetstorage.notes.data.repo.VaultStoragePaths
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.File

class VelvetNotesApplication : Application() {

    val applicationScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    lateinit var settingsStore: SettingsStore
        private set
    lateinit var database: VelvetDatabase
        private set
    lateinit var vaultPaths: VaultStoragePaths
        private set
    lateinit var noteRepository: NoteRepository
        private set
    lateinit var googleAuthHelper: GoogleAuthHelper
        private set

    private val syncMutex = Mutex()
    private val _isSyncing = MutableStateFlow(false)
    val isSyncing: StateFlow<Boolean> = _isSyncing.asStateFlow()

    private val _isBrowserLoginInProgress = MutableStateFlow(false)
    val isBrowserLoginInProgress: StateFlow<Boolean> = _isBrowserLoginInProgress.asStateFlow()

    private val _isAppInForeground = MutableStateFlow(true)
    val isAppInForeground: StateFlow<Boolean> = _isAppInForeground.asStateFlow()

    fun setAppInForeground(inForeground: Boolean) {
        _isAppInForeground.value = inForeground
    }

    override fun onCreate() {
        super.onCreate()
        settingsStore = SettingsStore(this)
        database = VelvetDatabase.getInstance(this)
        vaultPaths = VaultStoragePaths(File(filesDir, "vault")).also { it.ensureDirs() }
        noteRepository = NoteRepository(
            context = this,
            vaultPaths = vaultPaths,
            noteDao = database.noteDao(),
            settingsStore = settingsStore,
        )
        googleAuthHelper = GoogleAuthHelper(this, settingsStore)

        val current = settingsStore.current()
        if (current.isDriveConfigured && current.autoSyncEnabled) {
            DriveSyncWorker.schedulePeriodic(
                context = this,
                enabled = true,
                intervalMinutes = current.syncIntervalMinutes,
                wifiOnly = current.wifiOnlySync,
            )
        }
    }

    fun createDriveClient(): DriveRestClient {
        return DriveRestClient(accessTokenProvider = { googleAuthHelper.requireBearerToken() })
    }

    suspend fun runBrowserOAuthLogin(
        onOpenBrowser: (authUrl: String) -> Unit,
    ): Result<com.velvetstorage.notes.data.drive.DriveAccountInfo> {
        if (_isBrowserLoginInProgress.value) {
            return Result.failure(IllegalStateException("Proses login browser sedang berlangsung."))
        }
        _isBrowserLoginInProgress.value = true
        return try {
            withContext(applicationScope.coroutineContext) {
                googleAuthHelper.signInViaBrowser(
                    onOpenBrowser = onOpenBrowser,
                    foregroundState = isAppInForeground,
                )
            }
        } finally {
            _isBrowserLoginInProgress.value = false
        }
    }

    suspend fun runDriveSyncNow(): SyncSummary = withContext(Dispatchers.IO) {
        syncMutex.withLock {
            val s = settingsStore.current()
            if (!s.isDriveConfigured) {
                return@withLock SyncSummary(
                    ok = false,
                    errors = 1,
                    message = "Login akun Google & pilih folder Drive dulu di Pengaturan.",
                )
            }
            _isSyncing.value = true
            try {
                val manager = DriveSyncManager(
                    vaultPaths = vaultPaths,
                    store = RoomNoteSyncStore(database.noteDao()),
                    driveClient = createDriveClient(),
                )
                val summary = manager.sync(s.driveFolderId)
                settingsStore.update {
                    it.copy(
                        lastSyncTimestampMs = System.currentTimeMillis(),
                        lastSyncMessage = summary.message,
                    )
                }
                summary
            } finally {
                _isSyncing.value = false
            }
        }
    }
}
