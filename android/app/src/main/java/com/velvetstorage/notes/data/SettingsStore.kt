package com.velvetstorage.notes.data

import android.content.Context
import android.content.SharedPreferences
import com.velvetstorage.notes.data.model.PageMode
import com.velvetstorage.notes.data.model.PageSizePreset
import com.velvetstorage.notes.data.model.PaperColor
import com.velvetstorage.notes.data.model.PaperTemplate
import com.velvetstorage.notes.data.model.PenTool
import com.velvetstorage.notes.engine.StylusShortcutAction
import com.velvetstorage.notes.engine.StylusShortcutConfig
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

data class VelvetSettings(
    val googleAccountEmail: String = "",
    val googleAccountName: String = "",
    val driveFolderId: String = "",
    val driveFolderName: String = "",
    val manualAccessToken: String = "",
    // Browser OAuth2 (PKCE) via imported Windows credentials.json (no SHA-1 error :10!)
    val oauthClientId: String = "",
    val oauthClientSecret: String = "",
    val oauthAccessToken: String = "",
    val oauthRefreshToken: String = "",
    val oauthExpiresAtMs: Long = 0L,
    val autoSyncEnabled: Boolean = true,
    val wifiOnlySync: Boolean = false,
    val syncIntervalMinutes: Int = 15,
    // Empty set = backup/sync ALL folders (default); non-empty = selective folder backup
    val selectedSyncFolders: Set<String> = emptySet(),
    val lastSyncTimestampMs: Long = 0L,
    val lastSyncMessage: String = "Belum pernah sinkronisasi",
    val stylusOnlyDraw: Boolean = true,
    val autoShapeHoldToSnap: Boolean = true,
    val multiFingerUndoRedo: Boolean = true,
    val highlighterAutoStraight: Boolean = true,
    val exportMidnightAsLight: Boolean = false,
    val penStabilizerLevel: Float = 0.35f,
    val defaultPenTool: PenTool = PenTool.BALLPOINT,
    val defaultTemplate: PaperTemplate = PaperTemplate.LINED,
    val defaultPaperColor: PaperColor = PaperColor.CREAM,
    val defaultPageMode: PageMode = PageMode.PAGED,
    val defaultPageSize: PageSizePreset = PageSizePreset.A4_PORTRAIT,
    // Xiaomi Smart Pen (PageUp / PageDown) Tap + Hold shortcut config
    val stylusShortcuts: StylusShortcutConfig = StylusShortcutConfig(),
    // User-pinned custom colors from the HSV Color Picker
    val customFavoriteColors: List<Int> = emptyList(),
    // Remembered ink color & stroke width per pen tool
    val rememberedColorsByTool: Map<PenTool, Int> = emptyMap(),
    val rememberedWidthsByTool: Map<PenTool, Float> = emptyMap(),
) {
    val hasOAuthClient: Boolean
        get() = oauthClientId.isNotBlank()

    val isSignedIn: Boolean
        get() = oauthRefreshToken.isNotBlank() ||
            oauthAccessToken.isNotBlank() ||
            googleAccountEmail.isNotBlank() ||
            manualAccessToken.isNotBlank()

    val isDriveConfigured: Boolean
        get() = driveFolderId.isNotBlank() && isSignedIn
}

class SettingsStore(context: Context) {

    private val prefs: SharedPreferences =
        context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    private val _settings = MutableStateFlow(load())
    val settings: StateFlow<VelvetSettings> = _settings.asStateFlow()

    fun current(): VelvetSettings = _settings.value

    fun update(transform: (VelvetSettings) -> VelvetSettings) {
        val next = transform(_settings.value)
        save(next)
        _settings.value = next
    }

    private fun load(): VelvetSettings {
        val shortcuts = StylusShortcutConfig(
            pageUpTap = enumOrDefault(prefs.getString(KEY_PEN_UP_TAP, null), StylusShortcutAction.TOGGLE_PEN_ERASER),
            pageUpHold = enumOrDefault(prefs.getString(KEY_PEN_UP_HOLD, null), StylusShortcutAction.HOLD_ERASER_STROKE),
            pageDownTap = enumOrDefault(prefs.getString(KEY_PEN_DOWN_TAP, null), StylusShortcutAction.UNDO),
            pageDownHold = enumOrDefault(prefs.getString(KEY_PEN_DOWN_HOLD, null), StylusShortcutAction.SELECT_LASSO),
        )
        val customFavs = prefs.getString(KEY_CUSTOM_FAV_COLORS, "")
            .orEmpty()
            .split(",")
            .mapNotNull { it.trim().toLongOrNull(16)?.toInt() }
            .distinct()
            .take(8)
        val syncFolders = prefs.getString(KEY_SELECTED_SYNC_FOLDERS, "")
            .orEmpty()
            .split("\n")
            .map { it.trim().replace('\\', '/').trim('/') }
            .filter { it.isNotBlank() }
            .distinct()
            .toSet()

        val rememberedColors = mutableMapOf<PenTool, Int>()
        val rememberedWidths = mutableMapOf<PenTool, Float>()
        for (tool in PenTool.entries) {
            val cKey = "${KEY_TOOL_COLOR_PREFIX}${tool.name}"
            if (prefs.contains(cKey)) {
                rememberedColors[tool] = prefs.getInt(cKey, 0xFF102A43.toInt())
            }
            val wKey = "${KEY_TOOL_WIDTH_PREFIX}${tool.name}"
            if (prefs.contains(wKey)) {
                rememberedWidths[tool] = prefs.getFloat(wKey, 2.8f)
            }
        }

        return VelvetSettings(
            googleAccountEmail = prefs.getString(KEY_ACCOUNT_EMAIL, "").orEmpty(),
            googleAccountName = prefs.getString(KEY_ACCOUNT_NAME, "").orEmpty(),
            driveFolderId = prefs.getString(KEY_DRIVE_FOLDER_ID, "").orEmpty(),
            driveFolderName = prefs.getString(KEY_DRIVE_FOLDER_NAME, "").orEmpty(),
            manualAccessToken = prefs.getString(KEY_MANUAL_TOKEN, "").orEmpty(),
            oauthClientId = prefs.getString(KEY_OAUTH_CLIENT_ID, "").orEmpty(),
            oauthClientSecret = prefs.getString(KEY_OAUTH_CLIENT_SECRET, "").orEmpty(),
            oauthAccessToken = prefs.getString(KEY_OAUTH_ACCESS_TOKEN, "").orEmpty(),
            oauthRefreshToken = prefs.getString(KEY_OAUTH_REFRESH_TOKEN, "").orEmpty(),
            oauthExpiresAtMs = prefs.getLong(KEY_OAUTH_EXPIRES_AT_MS, 0L),
            autoSyncEnabled = prefs.getBoolean(KEY_AUTO_SYNC, true),
            wifiOnlySync = prefs.getBoolean(KEY_WIFI_ONLY, false),
            syncIntervalMinutes = prefs.getInt(KEY_SYNC_INTERVAL, 15).coerceIn(15, 240),
            selectedSyncFolders = syncFolders,
            lastSyncTimestampMs = prefs.getLong(KEY_LAST_SYNC_MS, 0L),
            lastSyncMessage = prefs.getString(KEY_LAST_SYNC_MSG, "Belum pernah sinkronisasi").orEmpty(),
            stylusOnlyDraw = prefs.getBoolean(KEY_STYLUS_ONLY, true),
            autoShapeHoldToSnap = prefs.getBoolean(KEY_AUTO_SHAPE, true),
            multiFingerUndoRedo = prefs.getBoolean(KEY_MULTI_FINGER_UNDO, true),
            highlighterAutoStraight = prefs.getBoolean(KEY_HIGHLIGHTER_STRAIGHT, true),
            exportMidnightAsLight = prefs.getBoolean(KEY_EXPORT_MIDNIGHT_LIGHT, false),
            penStabilizerLevel = prefs.getFloat(KEY_PEN_STABILIZER, 0.35f).coerceIn(0f, 1f),
            defaultPenTool = enumOrDefault(prefs.getString(KEY_DEFAULT_PEN, null), PenTool.BALLPOINT),
            defaultTemplate = enumOrDefault(prefs.getString(KEY_DEFAULT_TEMPLATE, null), PaperTemplate.LINED),
            defaultPaperColor = enumOrDefault(prefs.getString(KEY_DEFAULT_PAPER_COLOR, null), PaperColor.CREAM),
            defaultPageMode = enumOrDefault(prefs.getString(KEY_DEFAULT_PAGE_MODE, null), PageMode.PAGED),
            defaultPageSize = enumOrDefault(prefs.getString(KEY_DEFAULT_PAGE_SIZE, null), PageSizePreset.A4_PORTRAIT),
            stylusShortcuts = shortcuts,
            customFavoriteColors = customFavs,
            rememberedColorsByTool = rememberedColors,
            rememberedWidthsByTool = rememberedWidths,
        )
    }

    private fun save(s: VelvetSettings) {
        val cleanedFolders = s.selectedSyncFolders
            .map { it.trim().replace('\\', '/').trim('/') }
            .filter { it.isNotBlank() }
            .distinct()
            .sorted()
            .take(200)
        val editor = prefs.edit()
            .putString(KEY_ACCOUNT_EMAIL, s.googleAccountEmail)
            .putString(KEY_ACCOUNT_NAME, s.googleAccountName)
            .putString(KEY_DRIVE_FOLDER_ID, s.driveFolderId)
            .putString(KEY_DRIVE_FOLDER_NAME, s.driveFolderName)
            .putString(KEY_MANUAL_TOKEN, s.manualAccessToken)
            .putString(KEY_OAUTH_CLIENT_ID, s.oauthClientId)
            .putString(KEY_OAUTH_CLIENT_SECRET, s.oauthClientSecret)
            .putString(KEY_OAUTH_ACCESS_TOKEN, s.oauthAccessToken)
            .putString(KEY_OAUTH_REFRESH_TOKEN, s.oauthRefreshToken)
            .putLong(KEY_OAUTH_EXPIRES_AT_MS, s.oauthExpiresAtMs)
            .putBoolean(KEY_AUTO_SYNC, s.autoSyncEnabled)
            .putBoolean(KEY_WIFI_ONLY, s.wifiOnlySync)
            .putInt(KEY_SYNC_INTERVAL, s.syncIntervalMinutes.coerceIn(15, 240))
            .putString(KEY_SELECTED_SYNC_FOLDERS, cleanedFolders.joinToString("\n"))
            .putLong(KEY_LAST_SYNC_MS, s.lastSyncTimestampMs)
            .putString(KEY_LAST_SYNC_MSG, s.lastSyncMessage)
            .putBoolean(KEY_STYLUS_ONLY, s.stylusOnlyDraw)
            .putBoolean(KEY_AUTO_SHAPE, s.autoShapeHoldToSnap)
            .putBoolean(KEY_MULTI_FINGER_UNDO, s.multiFingerUndoRedo)
            .putBoolean(KEY_HIGHLIGHTER_STRAIGHT, s.highlighterAutoStraight)
            .putBoolean(KEY_EXPORT_MIDNIGHT_LIGHT, s.exportMidnightAsLight)
            .putFloat(KEY_PEN_STABILIZER, s.penStabilizerLevel.coerceIn(0f, 1f))
            .putString(KEY_DEFAULT_PEN, s.defaultPenTool.name)
            .putString(KEY_DEFAULT_TEMPLATE, s.defaultTemplate.name)
            .putString(KEY_DEFAULT_PAPER_COLOR, s.defaultPaperColor.name)
            .putString(KEY_DEFAULT_PAGE_MODE, s.defaultPageMode.name)
            .putString(KEY_DEFAULT_PAGE_SIZE, s.defaultPageSize.name)
            .putString(KEY_PEN_UP_TAP, s.stylusShortcuts.pageUpTap.name)
            .putString(KEY_PEN_UP_HOLD, s.stylusShortcuts.pageUpHold.name)
            .putString(KEY_PEN_DOWN_TAP, s.stylusShortcuts.pageDownTap.name)
            .putString(KEY_PEN_DOWN_HOLD, s.stylusShortcuts.pageDownHold.name)
            .putString(
                KEY_CUSTOM_FAV_COLORS,
                s.customFavoriteColors.take(8).joinToString(",") { "%08X".format(it) },
            )

        for ((tool, color) in s.rememberedColorsByTool) {
            editor.putInt("${KEY_TOOL_COLOR_PREFIX}${tool.name}", color)
        }
        for ((tool, width) in s.rememberedWidthsByTool) {
            editor.putFloat("${KEY_TOOL_WIDTH_PREFIX}${tool.name}", width)
        }
        editor.apply()
    }

    private inline fun <reified T : Enum<T>> enumOrDefault(name: String?, fallback: T): T {
        if (name.isNullOrBlank()) return fallback
        return runCatching { enumValueOf<T>(name) }.getOrDefault(fallback)
    }

    companion object {
        private const val PREFS_NAME = "velvet_notes_settings"
        private const val KEY_ACCOUNT_EMAIL = "google_account_email"
        private const val KEY_ACCOUNT_NAME = "google_account_name"
        private const val KEY_DRIVE_FOLDER_ID = "drive_folder_id"
        private const val KEY_DRIVE_FOLDER_NAME = "drive_folder_name"
        private const val KEY_MANUAL_TOKEN = "manual_access_token"
        private const val KEY_OAUTH_CLIENT_ID = "oauth_client_id"
        private const val KEY_OAUTH_CLIENT_SECRET = "oauth_client_secret"
        private const val KEY_OAUTH_ACCESS_TOKEN = "oauth_access_token"
        private const val KEY_OAUTH_REFRESH_TOKEN = "oauth_refresh_token"
        private const val KEY_OAUTH_EXPIRES_AT_MS = "oauth_expires_at_ms"
        private const val KEY_AUTO_SYNC = "auto_sync_enabled"
        private const val KEY_WIFI_ONLY = "wifi_only_sync"
        private const val KEY_SYNC_INTERVAL = "sync_interval_min"
        private const val KEY_SELECTED_SYNC_FOLDERS = "selected_sync_folders"
        private const val KEY_LAST_SYNC_MS = "last_sync_ms"
        private const val KEY_LAST_SYNC_MSG = "last_sync_msg"
        private const val KEY_STYLUS_ONLY = "stylus_only_draw"
        private const val KEY_AUTO_SHAPE = "auto_shape_hold"
        private const val KEY_MULTI_FINGER_UNDO = "multi_finger_undo"
        private const val KEY_HIGHLIGHTER_STRAIGHT = "highlighter_straight"
        private const val KEY_EXPORT_MIDNIGHT_LIGHT = "export_midnight_light"
        private const val KEY_PEN_STABILIZER = "pen_stabilizer_level"
        private const val KEY_DEFAULT_PEN = "default_pen"
        private const val KEY_DEFAULT_TEMPLATE = "default_template"
        private const val KEY_DEFAULT_PAPER_COLOR = "default_paper_color"
        private const val KEY_DEFAULT_PAGE_MODE = "default_page_mode"
        private const val KEY_DEFAULT_PAGE_SIZE = "default_page_size"
        private const val KEY_PEN_UP_TAP = "stylus_pageup_tap"
        private const val KEY_PEN_UP_HOLD = "stylus_pageup_hold"
        private const val KEY_PEN_DOWN_TAP = "stylus_pagedown_tap"
        private const val KEY_PEN_DOWN_HOLD = "stylus_pagedown_hold"
        private const val KEY_CUSTOM_FAV_COLORS = "custom_fav_colors"
        private const val KEY_TOOL_COLOR_PREFIX = "tool_color_"
        private const val KEY_TOOL_WIDTH_PREFIX = "tool_width_"
    }
}
