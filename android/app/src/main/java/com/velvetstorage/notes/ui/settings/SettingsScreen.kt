package com.velvetstorage.notes.ui.settings

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.browser.customtabs.CustomTabsIntent
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.Logout
import androidx.compose.material.icons.filled.AccountCircle
import androidx.compose.material.icons.filled.ArrowDropDown
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.CloudSync
import androidx.compose.material.icons.filled.ContentPaste
import androidx.compose.material.icons.filled.CreateNewFolder
import androidx.compose.material.icons.filled.Draw
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.FolderOpen
import androidx.compose.material.icons.filled.Key
import androidx.compose.material.icons.filled.Language
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.RestartAlt
import androidx.compose.material.icons.filled.UploadFile
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.velvetstorage.notes.BrowserLoginState
import com.velvetstorage.notes.VelvetNotesApplication
import com.velvetstorage.notes.data.drive.DriveFolderItem
import com.velvetstorage.notes.data.drive.DriveSyncManager
import com.velvetstorage.notes.data.drive.DriveSyncWorker
import com.velvetstorage.notes.data.drive.TokenFetchResult
import com.velvetstorage.notes.data.model.AcademicFolderHelper
import com.velvetstorage.notes.data.model.PaperColor
import com.velvetstorage.notes.data.model.PaperTemplate
import com.velvetstorage.notes.engine.StylusShortcutAction
import com.velvetstorage.notes.engine.StylusShortcutConfig
import com.velvetstorage.notes.ui.theme.VelvetColors
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

data class StylusKeyTestInfo(
    val keyCodeName: String,
    val slotLabel: String,
    val gestureLabel: String,
    val mappedActionLabel: String,
    val timestampMs: Long,
)

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun SettingsScreen(
    latestKeyTest: StylusKeyTestInfo? = null,
    onNavigateBack: () -> Unit,
) {
    val context = LocalContext.current
    val app = context.applicationContext as VelvetNotesApplication
    val settings by app.settingsStore.settings.collectAsState()
    val isSyncing by app.isSyncing.collectAsState()
    val browserLoginState by app.browserLoginState.collectAsState()
    val isBrowserLoggingIn = browserLoginState is BrowserLoginState.WaitingForBrowser ||
        browserLoginState is BrowserLoginState.ExchangingToken
    val syncLogs by app.noteRepository.observeSyncLogs().collectAsState(initial = emptyList())
    val allNotes by app.noteRepository.observeAllNotes().collectAsState(initial = emptyList())
    val scope = rememberCoroutineScope()
    val snackbarHostState = remember { SnackbarHostState() }

    var showFolderPicker by remember { mutableStateOf(false) }
    var showOAuthClientDialog by remember { mutableStateOf(false) }
    var showManualTokenDialog by remember { mutableStateOf(false) }
    var showManualCallbackDialog by remember { mutableStateOf(false) }
    var remoteBackupFolders by remember { mutableStateOf<List<String>>(emptyList()) }
    var loadingRemoteFolders by remember { mutableStateOf(false) }

    val availableBackupFolders = remember(allNotes, remoteBackupFolders, settings.selectedSyncFolders) {
        val found = linkedSetOf<String>()
        for (n in allNotes) {
            val norm = AcademicFolderHelper.normalizeRelPath(n.linkedPdfRelPath)
            val parent = AcademicFolderHelper.parentDirOf(norm)
            if (parent.isBlank() || parent == AcademicFolderHelper.VELVET_HIDDEN_DIR || parent.startsWith(".velvet/")) {
                continue
            }
            val parts = parent.split("/").filter { it.isNotBlank() }
            if (parts.isNotEmpty()) {
                found.add(parts[0])
                if (parts.size >= 2) {
                    found.add("${parts[0]}/${parts[1]}")
                }
            }
        }
        remoteBackupFolders.forEach { if (it.isNotBlank() && it != ".velvet") found.add(it) }
        settings.selectedSyncFolders.forEach {
            if (it.isNotBlank() && it != DriveSyncManager.ROOT_FILES_TOKEN) found.add(it)
        }
        found.sortedWith(compareBy({ it.substringBefore('/').lowercase() }, { it.count { ch -> ch == '/' } }, { it.lowercase() }))
    }

    LaunchedEffect(browserLoginState) {
        when (val state = browserLoginState) {
            is BrowserLoginState.Success -> {
                showManualCallbackDialog = false
                snackbarHostState.showSnackbar("Berhasil login sebagai ${state.email}! Pilih folder Drive tujuan.")
                showFolderPicker = true
                app.clearBrowserLoginResult()
            }
            is BrowserLoginState.Error -> {
                snackbarHostState.showSnackbar(state.message)
                app.clearBrowserLoginResult()
            }
            else -> Unit
        }
    }

    val startBrowserLogin: () -> Unit = {
        app.startBrowserOAuthLogin { authUrl ->
            openAuthUrlInCustomTab(context, authUrl)
        }
    }

    val credentialsJsonPicker = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenDocument(),
    ) { uri: Uri? ->
        if (uri != null) {
            scope.launch {
                val raw = withContext(Dispatchers.IO) {
                    runCatching {
                        context.contentResolver.openInputStream(uri)?.bufferedReader()?.use { it.readText() }
                    }.getOrNull()
                }
                if (raw.isNullOrBlank()) {
                    snackbarHostState.showSnackbar("Gagal membaca file credentials.json.")
                    return@launch
                }
                val parsed = app.googleAuthHelper.importCredentialsJson(raw)
                parsed.onSuccess { creds ->
                    val warn = if (creds.clientType == "web") {
                        " (Catatan: disarankan tipe Desktop App seperti Windows)"
                    } else ""
                    snackbarHostState.showSnackbar("credentials.json berhasil dimuat!$warn Sekarang tekan 'Login via Browser'.")
                }.onFailure { err ->
                    snackbarHostState.showSnackbar(err.message ?: "Format credentials.json tidak valid.")
                }
            }
        }
    }

    val consentLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.StartActivityForResult(),
    ) { result ->
        if (result.resultCode == Activity.RESULT_OK) {
            scope.launch {
                snackbarHostState.showSnackbar("Izin Google Drive diberikan! Sekarang pilih folder tujuan.")
                showFolderPicker = true
            }
        }
    }

    val signInLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.StartActivityForResult(),
    ) { result ->
        val parsed = app.googleAuthHelper.parseSignInResult(result.data)
        scope.launch {
            parsed.onSuccess { (email, _) ->
                when (val tokenRes = app.googleAuthHelper.fetchAccessToken()) {
                    is TokenFetchResult.Success -> {
                        snackbarHostState.showSnackbar("Terhubung sebagai $email")
                        showFolderPicker = true
                    }
                    is TokenFetchResult.NeedsConsent -> {
                        consentLauncher.launch(tokenRes.consentIntent)
                    }
                    is TokenFetchResult.Error -> {
                        snackbarHostState.showSnackbar("Akun tersimpan ($email), namun token gagal: ${tokenRes.message}")
                    }
                }
            }.onFailure { err ->
                snackbarHostState.showSnackbar(
                    "Play Services error (${err.message}). Gunakan 'Pilih credentials.json' → 'Login via Browser' agar bebas error :10!"
                )
            }
        }
    }

    Scaffold(
        containerColor = VelvetColors.BgAbyss,
        snackbarHost = { SnackbarHost(snackbarHostState) },
        topBar = {
            TopAppBar(
                title = { Text("Pengaturan Velvet Notes", color = Color.White, fontWeight = FontWeight.ExtraBold) },
                navigationIcon = {
                    IconButton(onClick = onNavigateBack) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, "Kembali", tint = Color.White)
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(containerColor = VelvetColors.BgPanel),
            )
        },
    ) { innerPadding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
                .verticalScroll(rememberScrollState())
                .padding(20.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            // 1. Xiaomi Smart Pen Shortcuts (PageUp / PageDown Tap & Hold) + Live Key Tester
            SettingsCard(title = "Shortcut Xiaomi Smart Pen (PageUp / PageDown)") {
                Text(
                    text = "Tombol samping Xiaomi Smart Pen terdeteksi sebagai KEYCODE_PAGE_UP dan KEYCODE_PAGE_DOWN. Atur aksi Tap (tekan singkat) dan Hold (tahan ≥260ms) secara terpisah:",
                    color = VelvetColors.TextSecondary,
                    fontSize = 12.5.sp,
                )

                // Live Stylus Button Tester Box
                Surface(
                    color = VelvetColors.BgAbyss,
                    shape = RoundedCornerShape(12.dp),
                    border = BorderStroke(
                        1.dp,
                        if (latestKeyTest != null) VelvetColors.P3RCyan else VelvetColors.BorderSubtle,
                    ),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Row(
                        modifier = Modifier.padding(12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Default.Draw,
                            contentDescription = null,
                            tint = if (latestKeyTest != null) VelvetColors.P3RCyan else VelvetColors.TextMuted,
                            modifier = Modifier.size(22.dp),
                        )
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "Tes Tombol Stylus Langsung",
                                color = Color.White,
                                fontWeight = FontWeight.Bold,
                                fontSize = 13.sp,
                            )
                            if (latestKeyTest == null) {
                                Text(
                                    text = "Tekan singkat atau tahan tombol samping Smart Pen sekarang untuk melihat deteksi PageUp/PageDown.",
                                    color = VelvetColors.TextMuted,
                                    fontSize = 11.5.sp,
                                )
                            } else {
                                Text(
                                    text = "${latestKeyTest.keyCodeName} (${latestKeyTest.slotLabel}) • ${latestKeyTest.gestureLabel}",
                                    color = VelvetColors.P3RCyan,
                                    fontWeight = FontWeight.Bold,
                                    fontSize = 12.sp,
                                )
                                Text(
                                    text = "Aksi aktif: ${latestKeyTest.mappedActionLabel}",
                                    color = VelvetColors.Mint,
                                    fontSize = 11.5.sp,
                                )
                            }
                        }
                    }
                }

                val sc = settings.stylusShortcuts
                val tapOptions = remember { StylusShortcutAction.entries.filterNot { it.isTemporaryHold } }
                val holdOptions = remember { StylusShortcutAction.entries }

                ShortcutDropdownRow(
                    label = "PageUp — Tap (Tekan Singkat)",
                    selected = sc.pageUpTap,
                    options = tapOptions,
                    onSelect = { act ->
                        app.settingsStore.update { it.copy(stylusShortcuts = it.stylusShortcuts.copy(pageUpTap = act)) }
                    },
                )
                ShortcutDropdownRow(
                    label = "PageUp — Hold (Tahan)",
                    selected = sc.pageUpHold,
                    options = holdOptions,
                    onSelect = { act ->
                        app.settingsStore.update { it.copy(stylusShortcuts = it.stylusShortcuts.copy(pageUpHold = act)) }
                    },
                )
                ShortcutDropdownRow(
                    label = "PageDown — Tap (Tekan Singkat)",
                    selected = sc.pageDownTap,
                    options = tapOptions,
                    onSelect = { act ->
                        app.settingsStore.update { it.copy(stylusShortcuts = it.stylusShortcuts.copy(pageDownTap = act)) }
                    },
                )
                ShortcutDropdownRow(
                    label = "PageDown — Hold (Tahan)",
                    selected = sc.pageDownHold,
                    options = holdOptions,
                    onSelect = { act ->
                        app.settingsStore.update { it.copy(stylusShortcuts = it.stylusShortcuts.copy(pageDownHold = act)) }
                    },
                )

                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                    TextButton(
                        onClick = {
                            app.settingsStore.update { it.copy(stylusShortcuts = StylusShortcutConfig()) }
                            scope.launch { snackbarHostState.showSnackbar("Shortcut Smart Pen dikembalikan ke default.") }
                        },
                    ) {
                        Icon(Icons.Default.RestartAlt, null, tint = VelvetColors.P3RAqua, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("Reset Default", color = VelvetColors.P3RAqua, fontSize = 12.sp)
                    }
                }
            }

            // 2. Google Drive Sync Card
            SettingsCard(title = "Sinkronisasi Google Drive (Windows ↔ Android)") {
                Text(
                    text = "Gunakan file credentials.json yang SAMA dengan Velvet Storage Windows lalu login lewat Browser (bebas error :10 / tidak perlu SHA-1!). PDF catatan langsung tampil di Windows, sementara stroke vektor disimpan di .velvet/.",
                    color = VelvetColors.TextSecondary,
                    fontSize = 12.5.sp,
                )

                Surface(
                    color = VelvetColors.BgAbyss,
                    shape = RoundedCornerShape(12.dp),
                    border = BorderStroke(1.dp, VelvetColors.BorderSubtle),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(
                        modifier = Modifier.padding(14.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(
                                imageVector = if (settings.hasOAuthClient) Icons.Default.CheckCircle else Icons.Default.UploadFile,
                                contentDescription = null,
                                tint = if (settings.hasOAuthClient) VelvetColors.Mint else VelvetColors.Amber,
                                modifier = Modifier.size(18.dp),
                            )
                            Spacer(Modifier.width(8.dp))
                            Text(
                                text = if (settings.hasOAuthClient) {
                                    "credentials.json siap (${settings.oauthClientId.take(22)}...)"
                                } else {
                                    "Langkah 1: Pilih file credentials.json dari PC Windows"
                                },
                                color = if (settings.hasOAuthClient) VelvetColors.Mint else VelvetColors.Amber,
                                fontWeight = FontWeight.SemiBold,
                                fontSize = 12.5.sp,
                            )
                        }
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Default.AccountCircle, null, tint = VelvetColors.P3RCyan)
                            Spacer(Modifier.width(8.dp))
                            Text(
                                text = settings.googleAccountEmail.ifBlank {
                                    when {
                                        settings.oauthRefreshToken.isNotBlank() || settings.oauthAccessToken.isNotBlank() ->
                                            "Akun Google Terhubung (Browser OAuth2)"
                                        settings.manualAccessToken.isNotBlank() ->
                                            "Token OAuth2 Manual Aktif"
                                        else -> "Belum login akun Google"
                                    }
                                },
                                color = Color.White,
                                fontWeight = FontWeight.Bold,
                                fontSize = 13.5.sp,
                            )
                        }
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Default.FolderOpen, null, tint = VelvetColors.P3RAqua)
                            Spacer(Modifier.width(8.dp))
                            Text(
                                text = if (settings.driveFolderName.isNotBlank()) {
                                    "Folder Drive: ${settings.driveFolderName}"
                                } else {
                                    "Folder Drive: Belum dipilih"
                                },
                                color = VelvetColors.TextSecondary,
                                fontSize = 13.sp,
                            )
                        }
                        if (settings.lastSyncTimestampMs > 0L) {
                            Text(
                                text = "Sync terakhir: ${formatDate(settings.lastSyncTimestampMs)} — ${settings.lastSyncMessage}",
                                color = VelvetColors.Mint,
                                fontSize = 11.5.sp,
                            )
                        }
                    }
                }

                // Primary Recommended Row: Import credentials.json -> Login via Browser -> Pilih Folder Drive
                Row(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                ) {
                    OutlinedButton(
                        onClick = {
                            credentialsJsonPicker.launch(arrayOf("application/json", "text/plain", "*/*"))
                        },
                        border = BorderStroke(
                            1.dp,
                            if (settings.hasOAuthClient) VelvetColors.Mint else VelvetColors.P3RCyan,
                        ),
                    ) {
                        Icon(
                            Icons.Default.UploadFile,
                            null,
                            tint = if (settings.hasOAuthClient) VelvetColors.Mint else VelvetColors.P3RCyan,
                            modifier = Modifier.size(18.dp),
                        )
                        Spacer(Modifier.width(6.dp))
                        Text(
                            if (settings.hasOAuthClient) "Ganti credentials.json" else "1. Pilih credentials.json",
                            color = VelvetColors.TextPrimary,
                            fontWeight = FontWeight.SemiBold,
                        )
                    }

                    Button(
                        onClick = {
                            if (!settings.hasOAuthClient) {
                                scope.launch {
                                    snackbarHostState.showSnackbar("Pilih file credentials.json (atau isi Client ID) terlebih dahulu.")
                                }
                            } else {
                                startBrowserLogin()
                            }
                        },
                        enabled = !isBrowserLoggingIn,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = VelvetColors.P3RCyan,
                            contentColor = VelvetColors.P3RNavy,
                        ),
                    ) {
                        if (isBrowserLoggingIn) {
                            CircularProgressIndicator(
                                color = VelvetColors.P3RNavy,
                                strokeWidth = 2.dp,
                                modifier = Modifier.size(16.dp),
                            )
                            Spacer(Modifier.width(6.dp))
                            Text(
                                if (browserLoginState is BrowserLoginState.ExchangingToken) {
                                    "Menukar Token..."
                                } else {
                                    "Menunggu Browser..."
                                },
                                fontWeight = FontWeight.ExtraBold,
                            )
                        } else {
                            Icon(Icons.Default.Language, null, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(6.dp))
                            Text(
                                if (settings.isSignedIn) "Ganti Akun (Browser)" else "2. Login via Browser",
                                fontWeight = FontWeight.ExtraBold,
                            )
                        }
                    }

                    OutlinedButton(
                        onClick = {
                            if (!settings.isSignedIn) {
                                scope.launch {
                                    snackbarHostState.showSnackbar("Login akun Google terlebih dahulu.")
                                }
                            } else {
                                showFolderPicker = true
                            }
                        },
                        border = BorderStroke(1.dp, VelvetColors.P3RAqua),
                    ) {
                        Icon(Icons.Default.Folder, null, tint = VelvetColors.P3RAqua, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("3. Pilih Folder Drive", color = VelvetColors.TextPrimary)
                    }
                }

                // Live OAuth2 waiting banner + 100% failsafe "Tempel URL Callback" option
                if (isBrowserLoggingIn) {
                    val waitingUrl = (browserLoginState as? BrowserLoginState.WaitingForBrowser)?.authUrl.orEmpty()
                    val isExchanging = browserLoginState is BrowserLoginState.ExchangingToken
                    Surface(
                        color = VelvetColors.P3RCyan.copy(alpha = 0.10f),
                        shape = RoundedCornerShape(12.dp),
                        border = BorderStroke(1.dp, VelvetColors.P3RCyan.copy(alpha = 0.65f)),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Column(
                            modifier = Modifier.padding(12.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                CircularProgressIndicator(
                                    color = VelvetColors.P3RCyan,
                                    strokeWidth = 2.dp,
                                    modifier = Modifier.size(16.dp),
                                )
                                Text(
                                    text = if (isExchanging) {
                                        "Kode diterima! Sedang menukar token Google Drive..."
                                    } else {
                                        "Menunggu izin Google di browser (IPv4 127.0.0.1 aktif)..."
                                    },
                                    color = VelvetColors.P3RIce,
                                    fontWeight = FontWeight.Bold,
                                    fontSize = 12.5.sp,
                                )
                            }
                            if (!isExchanging) {
                                Text(
                                    text = "Jika browser menampilkan halaman error setelah tekan Izinkan (misal karena VPN/ROM), salin URL dari address bar browser lalu ketuk 'Tempel URL Callback'.",
                                    color = VelvetColors.TextSecondary,
                                    fontSize = 11.5.sp,
                                )
                                Row(
                                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                                ) {
                                    if (waitingUrl.isNotBlank()) {
                                        OutlinedButton(
                                            onClick = { openAuthUrlInCustomTab(context, waitingUrl) },
                                            border = BorderStroke(1.dp, VelvetColors.P3RCyan),
                                        ) {
                                            Icon(Icons.Default.Language, null, tint = VelvetColors.P3RCyan, modifier = Modifier.size(15.dp))
                                            Spacer(Modifier.width(5.dp))
                                            Text("Buka Browser Lagi", color = VelvetColors.TextPrimary, fontSize = 12.sp)
                                        }
                                    }
                                    Button(
                                        onClick = { showManualCallbackDialog = true },
                                        colors = ButtonDefaults.buttonColors(
                                            containerColor = VelvetColors.P3RCyan,
                                            contentColor = VelvetColors.P3RNavy,
                                        ),
                                    ) {
                                        Icon(Icons.Default.ContentPaste, null, modifier = Modifier.size(15.dp))
                                        Spacer(Modifier.width(5.dp))
                                        Text("Tempel URL Callback", fontWeight = FontWeight.Bold, fontSize = 12.sp)
                                    }
                                    TextButton(onClick = { app.cancelBrowserOAuthLogin() }) {
                                        Icon(Icons.Default.Close, null, tint = VelvetColors.P3RCrimson, modifier = Modifier.size(15.dp))
                                        Spacer(Modifier.width(4.dp))
                                        Text("Batal", color = VelvetColors.P3RCrimson, fontSize = 12.sp)
                                    }
                                }
                            }
                        }
                    }
                }

                // Secondary / Advanced options row
                Row(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                ) {
                    OutlinedButton(
                        onClick = { showOAuthClientDialog = true },
                        border = BorderStroke(1.dp, VelvetColors.BorderSubtle),
                    ) {
                        Icon(Icons.Default.Key, null, tint = VelvetColors.TextSecondary, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Input Client ID Manual", color = VelvetColors.TextSecondary, fontSize = 12.sp)
                    }

                    OutlinedButton(
                        onClick = {
                            val client = app.googleAuthHelper.buildSignInClient()
                            client.signOut().addOnCompleteListener {
                                signInLauncher.launch(client.signInIntent)
                            }
                        },
                        border = BorderStroke(1.dp, VelvetColors.BorderSubtle),
                    ) {
                        Icon(Icons.Default.AccountCircle, null, tint = VelvetColors.TextSecondary, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Play Services (Opsional)", color = VelvetColors.TextSecondary, fontSize = 12.sp)
                    }

                    OutlinedButton(
                        onClick = { showManualTokenDialog = true },
                        border = BorderStroke(1.dp, VelvetColors.BorderSubtle),
                    ) {
                        Icon(Icons.Default.Key, null, tint = VelvetColors.TextSecondary, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Token Manual", color = VelvetColors.TextSecondary, fontSize = 12.sp)
                    }

                    if (settings.isSignedIn) {
                        OutlinedButton(
                            onClick = {
                                app.googleAuthHelper.signOut()
                                DriveSyncWorker.schedulePeriodic(context, enabled = false)
                                scope.launch { snackbarHostState.showSnackbar("Akun Google Drive diputuskan.") }
                            },
                            border = BorderStroke(1.dp, VelvetColors.P3RCrimson.copy(alpha = 0.7f)),
                        ) {
                            Icon(Icons.AutoMirrored.Filled.Logout, null, tint = VelvetColors.P3RCrimson, modifier = Modifier.size(16.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("Putuskan", color = VelvetColors.P3RCrimson, fontSize = 12.sp)
                        }
                    }
                }

                HorizontalDivider(color = VelvetColors.BorderSubtle)

                ToggleSettingRow(
                    title = "Auto-Sync Latar Belakang (WorkManager)",
                    subtitle = "Otomatis sinkron setiap kali selesai mencatat & saat kembali online.",
                    checked = settings.autoSyncEnabled,
                    onCheckedChange = { enabled ->
                        app.settingsStore.update { it.copy(autoSyncEnabled = enabled) }
                        DriveSyncWorker.schedulePeriodic(
                            context = context,
                            enabled = enabled && settings.isDriveConfigured,
                            intervalMinutes = settings.syncIntervalMinutes,
                            wifiOnly = settings.wifiOnlySync,
                        )
                    },
                )
                ToggleSettingRow(
                    title = "Sync Hanya via Wi-Fi",
                    subtitle = "Hemat kuota seluler saat mengunggah PDF berfoto papan tulis.",
                    checked = settings.wifiOnlySync,
                    onCheckedChange = { wifiOnly ->
                        app.settingsStore.update { it.copy(wifiOnlySync = wifiOnly) }
                        if (settings.autoSyncEnabled && settings.isDriveConfigured) {
                            DriveSyncWorker.schedulePeriodic(
                                context = context,
                                enabled = true,
                                intervalMinutes = settings.syncIntervalMinutes,
                                wifiOnly = wifiOnly,
                            )
                        }
                    },
                )

                HorizontalDivider(color = VelvetColors.BorderSubtle)

                // Selective Folder Backup Picker (Semua Folder vs folder tertentu)
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = "Folder yang Di-backup ke Drive",
                        color = VelvetColors.P3RAqua,
                        fontWeight = FontWeight.Bold,
                        fontSize = 13.sp,
                    )
                    if (settings.isDriveConfigured) {
                        TextButton(
                            enabled = !loadingRemoteFolders,
                            onClick = {
                                scope.launch {
                                    loadingRemoteFolders = true
                                    val fetched = withContext(Dispatchers.IO) {
                                        runCatching {
                                            app.createDriveClient()
                                                .listFolders(settings.driveFolderId)
                                                .map { it.name.trim() }
                                                .filter { it.isNotBlank() && it != ".velvet" }
                                        }.getOrNull()
                                    }
                                    loadingRemoteFolders = false
                                    if (fetched != null) {
                                        remoteBackupFolders = fetched
                                        snackbarHostState.showSnackbar("Ditemukan ${fetched.size} folder di Google Drive.")
                                    } else {
                                        snackbarHostState.showSnackbar("Gagal memuat daftar folder dari Drive.")
                                    }
                                }
                            },
                        ) {
                            if (loadingRemoteFolders) {
                                CircularProgressIndicator(
                                    color = VelvetColors.P3RCyan,
                                    strokeWidth = 2.dp,
                                    modifier = Modifier.size(14.dp),
                                )
                            } else {
                                Icon(Icons.Default.Refresh, null, tint = VelvetColors.P3RCyan, modifier = Modifier.size(15.dp))
                            }
                            Spacer(Modifier.width(4.dp))
                            Text("Muat dari Drive", color = VelvetColors.P3RCyan, fontSize = 11.5.sp)
                        }
                    }
                }

                Text(
                    text = if (settings.selectedSyncFolders.isEmpty()) {
                        "Mode: Semua folder disinkronkan otomatis (Default)."
                    } else {
                        "Mode Selektif (${settings.selectedSyncFolders.size} folder terpilih): hanya folder dicentang yang di-backup, folder lain tetap aman."
                    },
                    color = if (settings.selectedSyncFolders.isEmpty()) VelvetColors.TextSecondary else VelvetColors.P3RIce,
                    fontSize = 11.5.sp,
                )

                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalArrangement = Arrangement.spacedBy(2.dp),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    FilterChip(
                        selected = settings.selectedSyncFolders.isEmpty(),
                        onClick = {
                            app.settingsStore.update { it.copy(selectedSyncFolders = emptySet()) }
                        },
                        label = { Text("Semua Folder", fontSize = 11.5.sp, fontWeight = FontWeight.Bold) },
                    )
                    availableBackupFolders.forEach { folder ->
                        val isChosen = folder in settings.selectedSyncFolders
                        FilterChip(
                            selected = isChosen,
                            onClick = {
                                app.settingsStore.update { cur ->
                                    val next = if (folder in cur.selectedSyncFolders) {
                                        cur.selectedSyncFolders - folder
                                    } else {
                                        cur.selectedSyncFolders + folder
                                    }
                                    cur.copy(selectedSyncFolders = next)
                                }
                            },
                            label = { Text(folder, fontSize = 11.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                        )
                    }
                }
                if (availableBackupFolders.isEmpty()) {
                    Text(
                        text = "Belum ada subfolder terdeteksi. Buat catatan atau ketuk 'Muat dari Drive' untuk memilih folder spesifik.",
                        color = VelvetColors.TextMuted,
                        fontSize = 11.sp,
                    )
                }

                Button(
                    onClick = {
                        scope.launch {
                            val summary = app.runDriveSyncNow()
                            snackbarHostState.showSnackbar(summary.message)
                        }
                    },
                    enabled = settings.isDriveConfigured && !isSyncing,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = VelvetColors.BgSelected,
                        contentColor = Color.White,
                    ),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    if (isSyncing) {
                        CircularProgressIndicator(
                            color = VelvetColors.P3RCyan,
                            strokeWidth = 2.dp,
                            modifier = Modifier.size(18.dp),
                        )
                        Spacer(Modifier.width(10.dp))
                        Text("Menyinkronkan Google Drive...")
                    } else {
                        Icon(Icons.Default.CloudSync, null, tint = VelvetColors.P3RCyan)
                        Spacer(Modifier.width(8.dp))
                        Text("Sinkronkan Sekarang", fontWeight = FontWeight.Bold)
                    }
                }
            }

            // 3. Stylus & Canvas Defaults Card
            SettingsCard(title = "Stylus, Palm Rejection & Kanvas") {
                ToggleSettingRow(
                    title = "Palm Rejection Native (Hanya Stylus Menggambar)",
                    subtitle = "Sentuhan jari & telapak tangan otomatis untuk geser/zoom, tidak meninggalkan coretan.",
                    checked = settings.stylusOnlyDraw,
                    onCheckedChange = { v -> app.settingsStore.update { it.copy(stylusOnlyDraw = v) } },
                )
                ToggleSettingRow(
                    title = "Auto-Shape (Hold-to-Snap ~400ms)",
                    subtitle = "Tahan ujung stylus setelah menggambar garis, panah, lingkaran, persegi, atau segitiga.",
                    checked = settings.autoShapeHoldToSnap,
                    onCheckedChange = { v -> app.settingsStore.update { it.copy(autoShapeHoldToSnap = v) } },
                )
                ToggleSettingRow(
                    title = "Gestur Cepat 2-Jari Undo / 3-Jari Redo",
                    subtitle = "Ketuk cepat 2 jari untuk Undo, 3 jari untuk Redo di atas kanvas.",
                    checked = settings.multiFingerUndoRedo,
                    onCheckedChange = { v -> app.settingsStore.update { it.copy(multiFingerUndoRedo = v) } },
                )
                ToggleSettingRow(
                    title = "Stabilo Auto-Lurus untuk PDF",
                    subtitle = "Otomatis merapikan coretan stabilo lurus saat menandai baris materi dosen.",
                    checked = settings.highlighterAutoStraight,
                    onCheckedChange = { v -> app.settingsStore.update { it.copy(highlighterAutoStraight = v) } },
                )
                ToggleSettingRow(
                    title = "Ekspor Kertas Midnight Jadi PDF Putih",
                    subtitle = "Nyaman menulis di tema gelap saat kelas, tapi PDF hasil ekspor tetap siap cetak putih.",
                    checked = settings.exportMidnightAsLight,
                    onCheckedChange = { v -> app.settingsStore.update { it.copy(exportMidnightAsLight = v) } },
                )

                HorizontalDivider(color = VelvetColors.BorderSubtle)

                Text("Template Default Catatan Baru", color = VelvetColors.TextSecondary, fontWeight = FontWeight.Bold, fontSize = 12.sp)
                Row(
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                ) {
                    PaperTemplate.entries.forEach { tpl ->
                        FilterChip(
                            selected = settings.defaultTemplate == tpl,
                            onClick = { app.settingsStore.update { it.copy(defaultTemplate = tpl) } },
                            label = { Text(tpl.label, fontSize = 12.sp) },
                        )
                    }
                }

                Text("Warna Kertas Default", color = VelvetColors.TextSecondary, fontWeight = FontWeight.Bold, fontSize = 12.sp)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    PaperColor.entries.forEach { pc ->
                        FilterChip(
                            selected = settings.defaultPaperColor == pc,
                            onClick = { app.settingsStore.update { it.copy(defaultPaperColor = pc) } },
                            label = { Text(pc.label, fontSize = 12.sp) },
                        )
                    }
                }
            }

            // 4. Recent Sync Activity Logs
            if (syncLogs.isNotEmpty()) {
                SettingsCard(title = "Riwayat Sinkronisasi Terakhir") {
                    syncLogs.take(5).forEach { entry ->
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    text = entry.message,
                                    color = if (entry.ok) VelvetColors.Mint else VelvetColors.P3RCrimson,
                                    fontSize = 12.5.sp,
                                    fontWeight = FontWeight.SemiBold,
                                )
                                Text(
                                    text = formatDate(entry.timestampMs),
                                    color = VelvetColors.TextMuted,
                                    fontSize = 11.sp,
                                )
                            }
                        }
                    }
                }
            }

            // 5. Easy Setup Guide Box
            SettingsCard(title = "Cara Login Tanpa Error :10 (Disarankan)") {
                Text(
                    text = "1. Salin file credentials.json (OAuth Desktop App) yang sudah kamu pakai di Velvet Storage Windows ke tablet/HP ini (via WhatsApp/Telegram/USB/Drive).\n" +
                        "2. Ketuk '1. Pilih credentials.json' di atas dan pilih file tersebut.\n" +
                        "3. Ketuk '2. Login via Browser' → pilih akun Google di Chrome → ketuk Lanjutkan/Izinkan → otomatis kembali ke Velvet Notes.\n" +
                        "4. Ketuk '3. Pilih Folder Drive' yang sama dengan Windows. Token otomatis di-refresh di latar belakang!",
                    color = VelvetColors.TextSecondary,
                    fontSize = 12.sp,
                )
            }
        }
    }

    if (showFolderPicker) {
        DriveFolderPickerDialog(
            app = app,
            onDismiss = { showFolderPicker = false },
            onFolderSelected = { folderId, folderPath ->
                showFolderPicker = false
                app.settingsStore.update {
                    it.copy(driveFolderId = folderId, driveFolderName = folderPath)
                }
                if (settings.autoSyncEnabled) {
                    DriveSyncWorker.schedulePeriodic(
                        context = context,
                        enabled = true,
                        intervalMinutes = settings.syncIntervalMinutes,
                        wifiOnly = settings.wifiOnlySync,
                    )
                }
                scope.launch {
                    snackbarHostState.showSnackbar("Folder Drive tersimpan: $folderPath. Memulai sinkronisasi...")
                    val summary = app.runDriveSyncNow()
                    snackbarHostState.showSnackbar(summary.message)
                }
            },
        )
    }

    if (showOAuthClientDialog) {
        var clientIdInput by remember { mutableStateOf(settings.oauthClientId) }
        var clientSecretInput by remember { mutableStateOf(settings.oauthClientSecret) }
        AlertDialog(
            onDismissRequest = { showOAuthClientDialog = false },
            containerColor = VelvetColors.BgPanel,
            title = { Text("Input OAuth Client (Desktop App)", color = Color.White, fontWeight = FontWeight.Bold) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        text = "Tempel client_id & client_secret dari Google Cloud Console (OAuth Desktop App, sama dengan credentials.json Windows).",
                        color = VelvetColors.TextSecondary,
                        fontSize = 12.sp,
                    )
                    OutlinedTextField(
                        value = clientIdInput,
                        onValueChange = { clientIdInput = it },
                        label = { Text("Client ID (*.apps.googleusercontent.com)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = clientSecretInput,
                        onValueChange = { clientSecretInput = it },
                        label = { Text("Client Secret (opsional/sesuai JSON)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            },
            confirmButton = {
                Button(
                    onClick = {
                        app.googleAuthHelper.saveManualOAuthClient(clientIdInput, clientSecretInput)
                        showOAuthClientDialog = false
                        scope.launch {
                            snackbarHostState.showSnackbar("Client OAuth disimpan! Tekan '2. Login via Browser'.")
                        }
                    },
                    enabled = clientIdInput.isNotBlank(),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = VelvetColors.P3RCyan,
                        contentColor = VelvetColors.P3RNavy,
                    ),
                ) {
                    Text("Simpan", fontWeight = FontWeight.Bold)
                }
            },
            dismissButton = {
                TextButton(onClick = { showOAuthClientDialog = false }) {
                    Text("Batal", color = VelvetColors.TextSecondary)
                }
            },
        )
    }

    if (showManualTokenDialog) {
        var tokenInput by remember { mutableStateOf(settings.manualAccessToken) }
        AlertDialog(
            onDismissRequest = { showManualTokenDialog = false },
            containerColor = VelvetColors.BgPanel,
            title = { Text("Token OAuth2 Drive Manual", color = Color.White, fontWeight = FontWeight.Bold) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        text = "Opsional untuk pengujian sideload tanpa konfigurasi SHA-1 Google Cloud. Kosongkan untuk kembali memakai Login Google.",
                        color = VelvetColors.TextSecondary,
                        fontSize = 12.sp,
                    )
                    OutlinedTextField(
                        value = tokenInput,
                        onValueChange = { tokenInput = it },
                        label = { Text("Bearer Access Token") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            },
            confirmButton = {
                Button(
                    onClick = {
                        app.settingsStore.update { it.copy(manualAccessToken = tokenInput.trim()) }
                        showManualTokenDialog = false
                    },
                    colors = ButtonDefaults.buttonColors(
                        containerColor = VelvetColors.P3RCyan,
                        contentColor = VelvetColors.P3RNavy,
                    ),
                ) {
                    Text("Simpan", fontWeight = FontWeight.Bold)
                }
            },
            dismissButton = {
                TextButton(onClick = { showManualTokenDialog = false }) {
                    Text("Batal", color = VelvetColors.TextSecondary)
                }
            },
        )
    }

    if (showManualCallbackDialog) {
        var callbackInput by remember { mutableStateOf("") }
        var callbackError by remember { mutableStateOf<String?>(null) }
        AlertDialog(
            onDismissRequest = { showManualCallbackDialog = false },
            containerColor = VelvetColors.BgPanel,
            title = { Text("Tempel URL Callback", color = Color.White, fontWeight = FontWeight.Bold) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        text = "Setelah menekan Izinkan, jika browser menampilkan error, salin seluruh URL dari address bar (diawali http://127.0.0.1:.../callback?code=...) lalu tempel di sini.",
                        color = VelvetColors.TextSecondary,
                        fontSize = 12.sp,
                    )
                    OutlinedTextField(
                        value = callbackInput,
                        onValueChange = {
                            callbackInput = it
                            callbackError = null
                        },
                        label = { Text("URL callback / kode") },
                        isError = callbackError != null,
                        supportingText = callbackError?.let { msg -> { Text(msg) } },
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            },
            confirmButton = {
                Button(
                    onClick = {
                        val err = app.submitManualOAuthCallback(callbackInput)
                        if (err == null) {
                            showManualCallbackDialog = false
                        } else {
                            callbackError = err
                        }
                    },
                    enabled = callbackInput.isNotBlank(),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = VelvetColors.P3RCyan,
                        contentColor = VelvetColors.P3RNavy,
                    ),
                ) {
                    Text("Proses", fontWeight = FontWeight.Bold)
                }
            },
            dismissButton = {
                TextButton(onClick = { showManualCallbackDialog = false }) {
                    Text("Batal", color = VelvetColors.TextSecondary)
                }
            },
        )
    }
}

/**
 * Opens the Google consent page in Chrome Custom Tabs so Velvet Notes stays in the same
 * foreground task (prevents Xiaomi HyperOS from freezing the loopback socket / DNS).
 */
private fun openAuthUrlInCustomTab(context: Context, authUrl: String) {
    val uri = Uri.parse(authUrl)
    try {
        CustomTabsIntent.Builder().setShowTitle(true).build().launchUrl(context, uri)
    } catch (_: Exception) {
        context.startActivity(
            Intent(Intent.ACTION_VIEW, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        )
    }
}

@Composable
private fun ShortcutDropdownRow(
    label: String,
    selected: StylusShortcutAction,
    options: List<StylusShortcutAction>,
    onSelect: (StylusShortcutAction) -> Unit,
) {
    var expanded by remember { mutableStateOf(false) }

    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(
            text = label,
            color = Color.White,
            fontSize = 13.sp,
            fontWeight = FontWeight.SemiBold,
            modifier = Modifier.weight(1f).padding(end = 10.dp),
        )
        Box {
            Surface(
                onClick = { expanded = true },
                shape = RoundedCornerShape(10.dp),
                color = VelvetColors.BgCard,
                border = BorderStroke(1.dp, VelvetColors.BorderHighlight.copy(alpha = 0.7f)),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 7.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = selected.label,
                        color = VelvetColors.P3RIce,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.SemiBold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Spacer(Modifier.width(4.dp))
                    Icon(Icons.Default.ArrowDropDown, null, tint = VelvetColors.P3RCyan, modifier = Modifier.size(18.dp))
                }
            }
            DropdownMenu(
                expanded = expanded,
                onDismissRequest = { expanded = false },
                containerColor = VelvetColors.BgPanel,
            ) {
                options.forEach { act ->
                    DropdownMenuItem(
                        text = {
                            Text(
                                text = act.label,
                                color = if (act == selected) VelvetColors.P3RCyan else VelvetColors.TextPrimary,
                                fontWeight = if (act == selected) FontWeight.Bold else FontWeight.Normal,
                                fontSize = 13.sp,
                            )
                        },
                        onClick = {
                            expanded = false
                            onSelect(act)
                        },
                    )
                }
            }
        }
    }
}

@Composable
private fun SettingsCard(
    title: String,
    content: @Composable () -> Unit,
) {
    Surface(
        color = VelvetColors.BgPanel,
        shape = RoundedCornerShape(16.dp),
        border = BorderStroke(1.dp, VelvetColors.BorderSubtle),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text(
                text = title,
                color = VelvetColors.P3RCyan,
                fontWeight = FontWeight.ExtraBold,
                fontSize = 15.sp,
            )
            content()
        }
    }
}

@Composable
private fun ToggleSettingRow(
    title: String,
    subtitle: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
            Text(text = title, color = Color.White, fontWeight = FontWeight.SemiBold, fontSize = 13.5.sp)
            Text(text = subtitle, color = VelvetColors.TextSecondary, fontSize = 11.5.sp)
        }
        Switch(checked = checked, onCheckedChange = onCheckedChange)
    }
}

@Composable
private fun DriveFolderPickerDialog(
    app: VelvetNotesApplication,
    onDismiss: () -> Unit,
    onFolderSelected: (folderId: String, displayPath: String) -> Unit,
) {
    val stack = remember { mutableStateListOf("root" to "My Drive") }
    var folders by remember { mutableStateOf<List<DriveFolderItem>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var errorMsg by remember { mutableStateOf<String?>(null) }
    var showCreateFolder by remember { mutableStateOf(false) }
    var newFolderName by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()

    val currentPair = stack.last()
    val breadcrumbPath = stack.joinToString(" / ") { it.second }

    fun loadCurrent() {
        scope.launch {
            loading = true
            errorMsg = null
            try {
                val client = app.createDriveClient()
                val result = withContext(Dispatchers.IO) { client.listFolders(currentPair.first) }
                folders = result
            } catch (exc: Exception) {
                errorMsg = exc.message ?: "Gagal memuat daftar folder Google Drive."
            } finally {
                loading = false
            }
        }
    }

    LaunchedEffect(currentPair.first) {
        loadCurrent()
    }

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = VelvetColors.BgPanel,
        title = {
            Column {
                Text("Pilih Folder Google Drive", color = Color.White, fontWeight = FontWeight.ExtraBold)
                Text(
                    text = breadcrumbPath,
                    color = VelvetColors.P3RCyan,
                    fontSize = 12.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        },
        text = {
            Column(
                modifier = Modifier.fillMaxWidth(),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    if (stack.size > 1) {
                        TextButton(onClick = { stack.removeAt(stack.lastIndex) }) {
                            Icon(Icons.AutoMirrored.Filled.ArrowBack, null, modifier = Modifier.size(16.dp))
                            Spacer(Modifier.width(4.dp))
                            Text("Naik 1 Level", color = VelvetColors.TextPrimary)
                        }
                    } else {
                        Spacer(Modifier.width(1.dp))
                    }
                    TextButton(onClick = { showCreateFolder = !showCreateFolder }) {
                        Icon(Icons.Default.CreateNewFolder, null, tint = VelvetColors.P3RAqua, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("Folder Baru", color = VelvetColors.P3RAqua)
                    }
                }

                if (showCreateFolder) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        OutlinedTextField(
                            value = newFolderName,
                            onValueChange = { newFolderName = it },
                            placeholder = { Text("Nama folder (mis. Kuliah)") },
                            singleLine = true,
                            modifier = Modifier.weight(1f),
                        )
                        Button(
                            onClick = {
                                val name = newFolderName.trim()
                                if (name.isNotEmpty()) {
                                    scope.launch {
                                        runCatching {
                                            withContext(Dispatchers.IO) {
                                                app.createDriveClient().createFolder(name, currentPair.first)
                                            }
                                        }.onSuccess {
                                            newFolderName = ""
                                            showCreateFolder = false
                                            loadCurrent()
                                        }.onFailure { err ->
                                            errorMsg = err.message
                                        }
                                    }
                                }
                            },
                            colors = ButtonDefaults.buttonColors(
                                containerColor = VelvetColors.P3RCyan,
                                contentColor = VelvetColors.P3RNavy,
                            ),
                        ) {
                            Text("Buat", fontWeight = FontWeight.Bold)
                        }
                    }
                }

                when {
                    loading -> {
                        Box(
                            modifier = Modifier.fillMaxWidth().height(160.dp),
                            contentAlignment = Alignment.Center,
                        ) {
                            CircularProgressIndicator(color = VelvetColors.P3RCyan)
                        }
                    }
                    errorMsg != null -> {
                        Text(text = errorMsg.orEmpty(), color = VelvetColors.P3RCrimson, fontSize = 12.5.sp)
                    }
                    folders.isEmpty() -> {
                        Text(
                            text = "Tidak ada subfolder di dalam folder ini. Kamu bisa langsung memilih folder ini!",
                            color = VelvetColors.TextSecondary,
                            fontSize = 12.5.sp,
                        )
                    }
                    else -> {
                        LazyColumn(
                            modifier = Modifier
                                .fillMaxWidth()
                                .heightIn(max = 260.dp),
                            verticalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            items(folders, key = { it.id }) { folder ->
                                Surface(
                                    color = VelvetColors.BgCard,
                                    shape = RoundedCornerShape(10.dp),
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .clickable { stack.add(folder.id to folder.name) },
                                ) {
                                    Row(
                                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                    ) {
                                        Icon(Icons.Default.Folder, null, tint = VelvetColors.P3RCyan, modifier = Modifier.size(19.dp))
                                        Spacer(Modifier.width(10.dp))
                                        Text(
                                            text = folder.name,
                                            color = Color.White,
                                            fontWeight = FontWeight.Medium,
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis,
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }
        },
        confirmButton = {
            Button(
                onClick = { onFolderSelected(currentPair.first, breadcrumbPath) },
                colors = ButtonDefaults.buttonColors(
                    containerColor = VelvetColors.P3RCyan,
                    contentColor = VelvetColors.P3RNavy,
                ),
            ) {
                Text("Pilih Folder Ini", fontWeight = FontWeight.ExtraBold)
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Batal", color = VelvetColors.TextSecondary)
            }
        },
    )
}

private fun formatDate(ms: Long): String {
    return SimpleDateFormat("dd MMM yyyy, HH:mm", Locale.getDefault()).format(Date(ms))
}
