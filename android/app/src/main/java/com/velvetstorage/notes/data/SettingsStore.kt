package com.velvetstorage.notes.data

import android.content.Context
import android.content.SharedPreferences
import com.velvetstorage.notes.data.model.PageMode
import com.velvetstorage.notes.data.model.PageSizePreset
import com.velvetstorage.notes.data.model.PaperColor
import com.velvetstorage.notes.data.model.PaperTemplate
import com.velvetstorage.notes.data.model.PenTool
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

data class VelvetSettings(
    val googleAccountEmail: String = "",
    val googleAccountName: String = "",
    val driveFolderId: String = "",
    val driveFolderName: String = "",
    val manualAccessToken: String = "",
    val autoSyncEnabled: Boolean = true,
    val wifiOnlySync: Boolean = false,
    val syncIntervalMinutes: Int = 15,
    val lastSyncTimestampMs: Long = 0L,
    val lastSyncMessage: String = "Belum pernah sinkronisasi",
    val stylusOnlyDraw: Boolean = true,
    val autoShapeHoldToSnap: Boolean = true,
    val multiFingerUndoRedo: Boolean = true,
    val highlighterAutoStraight: Boolean = true,
    val exportMidnightAsLight: Boolean = false,
    val defaultPenTool: PenTool = PenTool.BALLPOINT,
    val defaultTemplate: PaperTemplate = PaperTemplate.LINED,
    val defaultPaperColor: PaperColor = PaperColor.CREAM,
    val defaultPageMode: PageMode = PageMode.PAGED,
    val defaultPageSize: PageSizePreset = PageSizePreset.A4_PORTRAIT,
) {
    val isDriveConfigured: Boolean
        get() = driveFolderId.isNotBlank() &&
            (googleAccountEmail.isNotBlank() || manualAccessToken.isNotBlank())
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
        return VelvetSettings(
            googleAccountEmail = prefs.getString(KEY_ACCOUNT_EMAIL, "").orEmpty(),
            googleAccountName = prefs.getString(KEY_ACCOUNT_NAME, "").orEmpty(),
            driveFolderId = prefs.getString(KEY_DRIVE_FOLDER_ID, "").orEmpty(),
            driveFolderName = prefs.getString(KEY_DRIVE_FOLDER_NAME, "").orEmpty(),
            manualAccessToken = prefs.getString(KEY_MANUAL_TOKEN, "").orEmpty(),
            autoSyncEnabled = prefs.getBoolean(KEY_AUTO_SYNC, true),
            wifiOnlySync = prefs.getBoolean(KEY_WIFI_ONLY, false),
            syncIntervalMinutes = prefs.getInt(KEY_SYNC_INTERVAL, 15).coerceIn(15, 240),
            lastSyncTimestampMs = prefs.getLong(KEY_LAST_SYNC_MS, 0L),
            lastSyncMessage = prefs.getString(KEY_LAST_SYNC_MSG, "Belum pernah sinkronisasi").orEmpty(),
            stylusOnlyDraw = prefs.getBoolean(KEY_STYLUS_ONLY, true),
            autoShapeHoldToSnap = prefs.getBoolean(KEY_AUTO_SHAPE, true),
            multiFingerUndoRedo = prefs.getBoolean(KEY_MULTI_FINGER_UNDO, true),
            highlighterAutoStraight = prefs.getBoolean(KEY_HIGHLIGHTER_STRAIGHT, true),
            exportMidnightAsLight = prefs.getBoolean(KEY_EXPORT_MIDNIGHT_LIGHT, false),
            defaultPenTool = enumOrDefault(prefs.getString(KEY_DEFAULT_PEN, null), PenTool.BALLPOINT),
            defaultTemplate = enumOrDefault(prefs.getString(KEY_DEFAULT_TEMPLATE, null), PaperTemplate.LINED),
            defaultPaperColor = enumOrDefault(prefs.getString(KEY_DEFAULT_PAPER_COLOR, null), PaperColor.CREAM),
            defaultPageMode = enumOrDefault(prefs.getString(KEY_DEFAULT_PAGE_MODE, null), PageMode.PAGED),
            defaultPageSize = enumOrDefault(prefs.getString(KEY_DEFAULT_PAGE_SIZE, null), PageSizePreset.A4_PORTRAIT),
        )
    }

    private fun save(s: VelvetSettings) {
        prefs.edit()
            .putString(KEY_ACCOUNT_EMAIL, s.googleAccountEmail)
            .putString(KEY_ACCOUNT_NAME, s.googleAccountName)
            .putString(KEY_DRIVE_FOLDER_ID, s.driveFolderId)
            .putString(KEY_DRIVE_FOLDER_NAME, s.driveFolderName)
            .putString(KEY_MANUAL_TOKEN, s.manualAccessToken)
            .putBoolean(KEY_AUTO_SYNC, s.autoSyncEnabled)
            .putBoolean(KEY_WIFI_ONLY, s.wifiOnlySync)
            .putInt(KEY_SYNC_INTERVAL, s.syncIntervalMinutes.coerceIn(15, 240))
            .putLong(KEY_LAST_SYNC_MS, s.lastSyncTimestampMs)
            .putString(KEY_LAST_SYNC_MSG, s.lastSyncMessage)
            .putBoolean(KEY_STYLUS_ONLY, s.stylusOnlyDraw)
            .putBoolean(KEY_AUTO_SHAPE, s.autoShapeHoldToSnap)
            .putBoolean(KEY_MULTI_FINGER_UNDO, s.multiFingerUndoRedo)
            .putBoolean(KEY_HIGHLIGHTER_STRAIGHT, s.highlighterAutoStraight)
            .putBoolean(KEY_EXPORT_MIDNIGHT_LIGHT, s.exportMidnightAsLight)
            .putString(KEY_DEFAULT_PEN, s.defaultPenTool.name)
            .putString(KEY_DEFAULT_TEMPLATE, s.defaultTemplate.name)
            .putString(KEY_DEFAULT_PAPER_COLOR, s.defaultPaperColor.name)
            .putString(KEY_DEFAULT_PAGE_MODE, s.defaultPageMode.name)
            .putString(KEY_DEFAULT_PAGE_SIZE, s.defaultPageSize.name)
            .apply()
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
        private const val KEY_AUTO_SYNC = "auto_sync_enabled"
        private const val KEY_WIFI_ONLY = "wifi_only_sync"
        private const val KEY_SYNC_INTERVAL = "sync_interval_min"
        private const val KEY_LAST_SYNC_MS = "last_sync_ms"
        private const val KEY_LAST_SYNC_MSG = "last_sync_msg"
        private const val KEY_STYLUS_ONLY = "stylus_only_draw"
        private const val KEY_AUTO_SHAPE = "auto_shape_hold"
        private const val KEY_MULTI_FINGER_UNDO = "multi_finger_undo"
        private const val KEY_HIGHLIGHTER_STRAIGHT = "highlighter_straight"
        private const val KEY_EXPORT_MIDNIGHT_LIGHT = "export_midnight_light"
        private const val KEY_DEFAULT_PEN = "default_pen"
        private const val KEY_DEFAULT_TEMPLATE = "default_template"
        private const val KEY_DEFAULT_PAPER_COLOR = "default_paper_color"
        private const val KEY_DEFAULT_PAGE_MODE = "default_page_mode"
        private const val KEY_DEFAULT_PAGE_SIZE = "default_page_size"
    }
}
