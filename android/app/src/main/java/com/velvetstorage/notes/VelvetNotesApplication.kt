package com.velvetstorage.notes

import android.app.Application
import com.velvetstorage.notes.data.SettingsStore
import com.velvetstorage.notes.data.db.VelvetDatabase
import com.velvetstorage.notes.data.drive.DriveRestClient
import com.velvetstorage.notes.data.drive.DriveSyncManager
import com.velvetstorage.notes.data.drive.DriveSyncWorker
import com.velvetstorage.notes.data.drive.GoogleAuthHelper
import com.velvetstorage.notes.data.drive.PendingOAuthSession
import com.velvetstorage.notes.data.drive.RoomNoteSyncStore
import com.velvetstorage.notes.data.drive.SyncSummary
import com.velvetstorage.notes.data.repo.NoteRepository
import com.velvetstorage.notes.data.repo.VaultStoragePaths
import com.velvetstorage.notes.engine.LassoClipboard
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.File

sealed class BrowserLoginState {
    data object Idle : BrowserLoginState()
    data class WaitingForBrowser(val authUrl: String) : BrowserLoginState()
    data object ExchangingToken : BrowserLoginState()
    data class Success(val email: String) : BrowserLoginState()
    data class Error(val message: String) : BrowserLoginState()
}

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

    private val _browserLoginState = MutableStateFlow<BrowserLoginState>(BrowserLoginState.Idle)
    val browserLoginState: StateFlow<BrowserLoginState> = _browserLoginState.asStateFlow()

    private val oauthLock = Any()
    private var activeOAuthSession: PendingOAuthSession? = null
    private var activeOAuthJob: Job? = null
    private var activeSessionId: Long = 0L

    private val _isAppInForeground = MutableStateFlow(true)
    val isAppInForeground: StateFlow<Boolean> = _isAppInForeground.asStateFlow()

    private val _vectorClipboard = MutableStateFlow<LassoClipboard?>(null)
    val vectorClipboard: StateFlow<LassoClipboard?> = _vectorClipboard.asStateFlow()

    fun setVectorClipboard(clip: LassoClipboard?) {
        _vectorClipboard.value = clip?.takeUnless { it.isEmpty }
    }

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

    /**
     * Starts an IPv4 `127.0.0.1` loopback OAuth2 session owned by [applicationScope],
     * completely decoupled from Compose UI lifecycle / rotation, and opens the browser.
     */
    fun startBrowserOAuthLogin(onOpenBrowser: (authUrl: String) -> Unit) {
        val oldSession: PendingOAuthSession?
        val oldJob: Job?
        val sessionId: Long
        synchronized(oauthLock) {
            oldSession = activeOAuthSession
            oldJob = activeOAuthJob
            activeOAuthSession = null
            activeOAuthJob = null
            activeSessionId += 1L
            sessionId = activeSessionId
        }
        oldSession?.close()
        oldJob?.cancel()

        _browserLoginState.value = BrowserLoginState.WaitingForBrowser("")

        val job = applicationScope.launch {
            val session = googleAuthHelper.createBrowserSession().getOrElse { err ->
                synchronized(oauthLock) {
                    if (activeSessionId != sessionId) return@launch
                    activeOAuthJob = null
                }
                _browserLoginState.value = BrowserLoginState.Error(
                    err.message ?: "Gagal memulai sesi login OAuth."
                )
                return@launch
            }

            synchronized(oauthLock) {
                if (activeSessionId != sessionId) {
                    session.close()
                    return@launch
                }
                activeOAuthSession = session
            }

            _browserLoginState.value = BrowserLoginState.WaitingForBrowser(session.authUrl)

            val openResult = withContext(Dispatchers.Main) {
                runCatching { onOpenBrowser(session.authUrl) }
            }
            if (openResult.isFailure) {
                synchronized(oauthLock) {
                    if (activeSessionId == sessionId) {
                        activeOAuthSession = null
                        activeOAuthJob = null
                    }
                }
                session.close()
                _browserLoginState.value = BrowserLoginState.Error(
                    "Gagal membuka browser: ${openResult.exceptionOrNull()?.message}"
                )
                return@launch
            }

            val result = googleAuthHelper.completeBrowserSessionFromLoopback(
                session = session,
                foregroundState = isAppInForeground,
                onCodeReceived = {
                    synchronized(oauthLock) {
                        if (activeSessionId == sessionId) {
                            _browserLoginState.value = BrowserLoginState.ExchangingToken
                        }
                    }
                },
            )
            synchronized(oauthLock) {
                if (activeSessionId != sessionId) {
                    // Superseded by manual callback paste or user cancellation — do not overwrite state
                    return@launch
                }
                activeOAuthSession = null
                activeOAuthJob = null
            }
            result.onSuccess { acct ->
                _browserLoginState.value = BrowserLoginState.Success(
                    acct.email.ifBlank { "Akun Google" }
                )
            }.onFailure { err ->
                if (err is CancellationException) return@launch
                _browserLoginState.value = BrowserLoginState.Error(
                    err.message ?: "Login via Browser gagal."
                )
            }
        }
        synchronized(oauthLock) {
            if (activeSessionId == sessionId) {
                activeOAuthJob = job
            } else {
                job.cancel()
            }
        }
    }

    /**
     * Completes an active browser login session using a pasted callback URL from the browser
     * address bar (`http://127.0.0.1:.../callback?code=...`).
     *
     * Returns a validation error message without cancelling the active session if [rawInput]
     * does not contain a valid authorization code, or `null` once token exchange has started.
     */
    fun submitManualOAuthCallback(rawInput: String): String? {
        val session: PendingOAuthSession
        val oldJob: Job?
        val manualSessionId: Long
        synchronized(oauthLock) {
            val current = activeOAuthSession
                ?: return "Tidak ada sesi login browser aktif. Tekan '2. Login via Browser' terlebih dahulu."
            val validation = com.velvetstorage.notes.data.drive.OAuthLoopbackFlow.extractCodeFromCallbackInput(
                rawInput = rawInput,
                expectedState = current.expectedState,
            )
            if (validation.isFailure) {
                return validation.exceptionOrNull()?.message ?: "URL callback tidak valid."
            }
            session = current
            oldJob = activeOAuthJob
            activeOAuthSession = null
            activeOAuthJob = null
            activeSessionId += 1L
            manualSessionId = activeSessionId
        }

        // Unblock loopback accept() thread cleanly before exchanging the pasted code
        session.close()
        oldJob?.cancel()
        _browserLoginState.value = BrowserLoginState.ExchangingToken

        val job = applicationScope.launch {
            val result = googleAuthHelper.completeBrowserSessionFromManualUrl(
                session = session,
                rawInput = rawInput,
            )
            synchronized(oauthLock) {
                if (activeSessionId != manualSessionId) return@launch
                activeOAuthJob = null
            }
            result.onSuccess { acct ->
                _browserLoginState.value = BrowserLoginState.Success(
                    acct.email.ifBlank { "Akun Google" }
                )
            }.onFailure { err ->
                if (err is CancellationException) return@launch
                _browserLoginState.value = BrowserLoginState.Error(
                    err.message ?: "Gagal memproses URL callback."
                )
            }
        }
        synchronized(oauthLock) {
            if (activeSessionId == manualSessionId) {
                activeOAuthJob = job
            } else {
                job.cancel()
            }
        }
        return null
    }

    fun cancelBrowserOAuthLogin() {
        val session: PendingOAuthSession?
        val job: Job?
        synchronized(oauthLock) {
            session = activeOAuthSession
            job = activeOAuthJob
            activeOAuthSession = null
            activeOAuthJob = null
            activeSessionId += 1L
        }
        session?.close()
        job?.cancel()
        _browserLoginState.value = BrowserLoginState.Idle
    }

    fun clearBrowserLoginResult() {
        val current = _browserLoginState.value
        if (current is BrowserLoginState.Success || current is BrowserLoginState.Error) {
            _browserLoginState.value = BrowserLoginState.Idle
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
                val summary = manager.sync(s.driveFolderId, s.selectedSyncFolders)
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
