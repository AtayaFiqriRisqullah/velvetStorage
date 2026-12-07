package com.velvetstorage.notes.ui.editor

import android.graphics.Bitmap
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import com.velvetstorage.notes.VelvetNotesApplication
import com.velvetstorage.notes.data.model.CanvasImageItem
import com.velvetstorage.notes.data.model.CanvasTextBox
import com.velvetstorage.notes.data.model.InfiniteExportMode
import com.velvetstorage.notes.data.model.NoteDocument
import com.velvetstorage.notes.data.model.NotePage
import com.velvetstorage.notes.data.model.PageMode
import com.velvetstorage.notes.data.model.PageTemplateConfig
import com.velvetstorage.notes.data.model.PaperColor
import com.velvetstorage.notes.data.model.PaperTemplate
import com.velvetstorage.notes.data.model.PenTool
import com.velvetstorage.notes.data.model.VectorStroke
import com.velvetstorage.notes.data.serializer.VNoteCodec
import com.velvetstorage.notes.engine.CanvasInteractionMode
import com.velvetstorage.notes.engine.CanvasToolState
import com.velvetstorage.notes.engine.LassoController
import com.velvetstorage.notes.engine.LassoSelection
import com.velvetstorage.notes.engine.PdfEngine
import com.velvetstorage.notes.engine.RecognizedShapeType
import com.velvetstorage.notes.engine.StylusShortcutAction
import com.velvetstorage.notes.engine.StylusShortcutEvent
import com.velvetstorage.notes.engine.UndoRedoManager
import com.velvetstorage.notes.ui.theme.VelvetColors
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.io.File
import java.util.UUID
import kotlin.math.roundToInt

data class EditorUiState(
    val isLoading: Boolean = true,
    val document: NoteDocument? = null,
    val currentPageIndex: Int = 0,
    val pdfPageBitmap: Bitmap? = null,
    val toolState: CanvasToolState = CanvasToolState(),
    val quickToolbarColors: List<Int> = listOf(
        0xFF102A43.toInt(),
        0xFF0E52E8.toInt(),
        0xFFE11D48.toInt(),
    ),
    val customFavoriteColors: List<Int> = emptyList(),
    val showPenPopover: Boolean = false,
    val lassoSelection: LassoSelection = LassoSelection(),
    val canUndo: Boolean = false,
    val canRedo: Boolean = false,
    val zoomPercent: Int = 100,
    val toolbarCollapsed: Boolean = false,
    val showPageStrip: Boolean = false,
    val temporaryHoldBadge: String? = null,
    val isSaving: Boolean = false,
    val clipboardItemCount: Int = 0,
    val clipboardWasCut: Boolean = false,
    val toastMessage: String? = null,
    val toastActionLabel: String? = null,
    val toastNonce: Long = 0L,
) {
    val currentPage: NotePage?
        get() = document?.pages?.getOrNull(currentPageIndex)
}

class EditorViewModel(
    private val app: VelvetNotesApplication,
    private val noteId: String,
) : ViewModel() {

    private sealed interface PageUndoAction {
        data class AddedPage(val index: Int) : PageUndoAction
        data class DeletedPage(
            val index: Int,
            val page: NotePage,
            val undoManager: UndoRedoManager?,
        ) : PageUndoAction
    }

    private val _uiState = MutableStateFlow(EditorUiState())
    val uiState: StateFlow<EditorUiState> = _uiState.asStateFlow()

    private val pageUndoManagers = mutableMapOf<Int, UndoRedoManager>()
    private val pdfBitmapCache = mutableMapOf<Int, Pair<Int, Bitmap>>() // pdfPageIdx -> (renderedWidthPx, Bitmap)
    private var autoSaveJob: Job? = null
    private var pdfZoomJob: Job? = null
    private var hasUnsavedChanges = false
    private var pendingPageUndo: PageUndoAction? = null

    // Per-pen memory inside session (synced to SettingsStore)
    private val toolColors = mutableMapOf<PenTool, Int>()
    private val toolWidths = mutableMapOf<PenTool, Float>()
    private var lastNonEraserPenTool: PenTool = PenTool.BALLPOINT
    private var preTemporaryHoldToolState: CanvasToolState? = null

    val assetsDir: File get() = app.vaultPaths.assetsDir

    init {
        loadDocument()
        viewModelScope.launch {
            app.vectorClipboard.collect { clip ->
                _uiState.update {
                    it.copy(
                        clipboardItemCount = clip?.itemCount ?: 0,
                        clipboardWasCut = clip?.wasCut ?: false,
                    )
                }
            }
        }
    }

    private fun loadDocument() {
        viewModelScope.launch {
            val s = app.settingsStore.current()
            val doc = app.noteRepository.loadOrInitializeDocument(noteId)
            if (doc == null) {
                _uiState.update { it.copy(isLoading = false, toastMessage = "Catatan tidak ditemukan.") }
                return@launch
            }
            val isDarkPaper = doc.template.paperColor.isDark
            val defaultInk = if (isDarkPaper) {
                VelvetColors.InkPresetsDarkPaper.first()
            } else {
                VelvetColors.InkPresetsLightPaper.first()
            }

            // Initialize per-tool color & width memory from persisted settings
            toolColors.putAll(s.rememberedColorsByTool)
            toolWidths.putAll(s.rememberedWidthsByTool)
            if (PenTool.HIGHLIGHTER !in toolColors) {
                toolColors[PenTool.HIGHLIGHTER] = VelvetColors.HighlighterPresets.first()
            }
            if (s.defaultPenTool != PenTool.ERASER_STROKE && s.defaultPenTool != PenTool.ERASER_AREA) {
                lastNonEraserPenTool = s.defaultPenTool
            }

            val startColor = toolColors[s.defaultPenTool] ?: if (s.defaultPenTool == PenTool.HIGHLIGHTER) {
                VelvetColors.HighlighterPresets.first()
            } else defaultInk
            val startWidth = toolWidths[s.defaultPenTool] ?: if (s.defaultPenTool == PenTool.HIGHLIGHTER) 16f else 2.8f

            val basePresets = if (isDarkPaper) {
                VelvetColors.InkPresetsDarkPaper.take(3)
            } else {
                VelvetColors.InkPresetsLightPaper.take(3)
            }
            val quickColors = (s.customFavoriteColors + basePresets).distinct().take(4)

            val initialTool = CanvasToolState(
                interactionMode = CanvasInteractionMode.DRAW,
                penTool = s.defaultPenTool,
                colorArgb = startColor,
                strokeWidth = if (s.defaultPenTool == PenTool.HIGHLIGHTER) (toolWidths[PenTool.BALLPOINT] ?: 2.8f) else startWidth,
                stabilizerLevel = s.penStabilizerLevel,
                highlighterWidth = toolWidths[PenTool.HIGHLIGHTER] ?: 16f,
                eraserRadius = toolWidths[PenTool.ERASER_STROKE] ?: 16f,
                stylusOnlyDraw = s.stylusOnlyDraw,
                autoShapeHoldToSnap = s.autoShapeHoldToSnap,
                multiFingerUndoRedo = s.multiFingerUndoRedo,
                highlighterAutoStraight = s.highlighterAutoStraight,
            )

            _uiState.update {
                it.copy(
                    isLoading = false,
                    document = doc,
                    currentPageIndex = 0,
                    toolState = initialTool,
                    quickToolbarColors = quickColors,
                    customFavoriteColors = s.customFavoriteColors,
                )
            }
            loadPdfBackgroundIfNeeded(doc, 0, targetWidthPx = 1800)
        }
    }

    private fun undoManagerFor(pageIndex: Int): UndoRedoManager {
        return pageUndoManagers.getOrPut(pageIndex) { UndoRedoManager() }
    }

    private fun loadPdfBackgroundIfNeeded(doc: NoteDocument, pageIndex: Int, targetWidthPx: Int = 1800) {
        if (doc.mode != PageMode.PDF_ANNOTATION) {
            _uiState.update { it.copy(pdfPageBitmap = null) }
            return
        }
        val page = doc.pages.getOrNull(pageIndex) ?: return
        val pdfPageIdx = page.pdfPageIndex
        if (pdfPageIdx == null) {
            _uiState.update { it.copy(pdfPageBitmap = null) }
            return
        }
        val clampedTarget = targetWidthPx.coerceIn(1600, 3200)
        val cachedEntry = pdfBitmapCache[pdfPageIdx]
        if (cachedEntry != null && !cachedEntry.second.isRecycled && cachedEntry.first >= clampedTarget - 180) {
            _uiState.update { it.copy(pdfPageBitmap = cachedEntry.second) }
            return
        }
        val origFile = app.noteRepository.getOriginalPdfFile(doc.pdfOriginalSha256)
            ?: app.vaultPaths.pdfFileForRelPath(doc.linkedPdfRelPath).takeIf { it.isFile }
            ?: return

        pdfZoomJob?.cancel()
        pdfZoomJob = viewModelScope.launch(Dispatchers.IO) {
            val bmp = PdfEngine.renderPdfPageBitmap(origFile, pdfPageIdx, targetWidthPx = clampedTarget)
            if (bmp != null) {
                val old = pdfBitmapCache.put(pdfPageIdx, clampedTarget to bmp)
                if (old != null && old.second !== bmp && _uiState.value.pdfPageBitmap !== old.second) {
                    runCatching { old.second.recycle() }
                }
                if (pdfBitmapCache.size > 5) {
                    val evictKey = pdfBitmapCache.keys.firstOrNull { it != pdfPageIdx }
                    evictKey?.let {
                        val removed = pdfBitmapCache.remove(it)
                        if (removed != null && _uiState.value.pdfPageBitmap !== removed.second) {
                            runCatching { removed.second.recycle() }
                        }
                    }
                }
                if (_uiState.value.currentPageIndex == pageIndex) {
                    _uiState.update { it.copy(pdfPageBitmap = bmp) }
                }
            }
        }
    }

    /**
     * Dynamically upgrades lecture PDF page resolution when the user zooms into small slide text.
     */
    fun onPdfZoomSettled(zoomScale: Float) {
        val state = _uiState.value
        val doc = state.document ?: return
        val page = state.currentPage ?: return
        if (doc.mode != PageMode.PDF_ANNOTATION) return
        val desiredWidth = (page.widthPt * zoomScale * 2.1f).roundToInt().coerceIn(1800, 3200)
        loadPdfBackgroundIfNeeded(doc, state.currentPageIndex, targetWidthPx = desiredWidth)
    }

    fun setPenPopoverVisible(visible: Boolean) {
        _uiState.update { it.copy(showPenPopover = visible) }
    }

    fun togglePenPopover() {
        _uiState.update { it.copy(showPenPopover = !it.showPenPopover) }
    }

    fun selectPenTool(tool: PenTool) {
        if (tool != PenTool.ERASER_STROKE && tool != PenTool.ERASER_AREA) {
            lastNonEraserPenTool = tool
        }
        _uiState.update { state ->
            val isDark = state.document?.template?.paperColor?.isDark == true
            val rememberedColor = toolColors[tool] ?: when {
                tool == PenTool.HIGHLIGHTER -> VelvetColors.HighlighterPresets.first()
                state.toolState.penTool != PenTool.HIGHLIGHTER -> state.toolState.colorArgb
                isDark -> VelvetColors.InkPresetsDarkPaper.first()
                else -> VelvetColors.InkPresetsLightPaper.first()
            }
            val rememberedW = toolWidths[tool]
            val ts = state.toolState
            val nextTs = when (tool) {
                PenTool.HIGHLIGHTER -> ts.copy(
                    interactionMode = CanvasInteractionMode.DRAW,
                    penTool = tool,
                    colorArgb = rememberedColor,
                    highlighterWidth = rememberedW ?: ts.highlighterWidth,
                )
                PenTool.ERASER_STROKE, PenTool.ERASER_AREA -> ts.copy(
                    interactionMode = CanvasInteractionMode.DRAW,
                    penTool = tool,
                    eraserRadius = rememberedW ?: ts.eraserRadius,
                )
                else -> ts.copy(
                    interactionMode = CanvasInteractionMode.DRAW,
                    penTool = tool,
                    colorArgb = rememberedColor,
                    strokeWidth = rememberedW ?: ts.strokeWidth,
                )
            }
            state.copy(
                toolState = nextTs,
                lassoSelection = LassoSelection(),
            )
        }
    }

    fun selectInteractionMode(mode: CanvasInteractionMode) {
        _uiState.update {
            it.copy(
                toolState = it.toolState.copy(interactionMode = mode),
                showPenPopover = if (mode != CanvasInteractionMode.DRAW) false else it.showPenPopover,
                lassoSelection = if (mode == CanvasInteractionMode.LASSO) it.lassoSelection else LassoSelection(),
            )
        }
    }

    fun selectColor(colorArgb: Int) {
        val currentTool = _uiState.value.toolState.penTool
        if (currentTool != PenTool.ERASER_STROKE && currentTool != PenTool.ERASER_AREA) {
            toolColors[currentTool] = colorArgb
            app.settingsStore.update { s ->
                s.copy(rememberedColorsByTool = s.rememberedColorsByTool + (currentTool to colorArgb))
            }
        }
        _uiState.update { state ->
            val nextQuick = if (state.toolState.penTool == PenTool.HIGHLIGHTER) {
                state.quickToolbarColors
            } else {
                if (colorArgb in state.quickToolbarColors) state.quickToolbarColors
                else (listOf(colorArgb) + state.quickToolbarColors).distinct().take(4)
            }
            state.copy(
                toolState = state.toolState.copy(colorArgb = colorArgb),
                quickToolbarColors = nextQuick,
            )
        }
    }

    fun pinFavoriteColor(colorArgb: Int) {
        val opaqueColor = (0xFF shl 24) or (colorArgb and 0x00FFFFFF)
        val current = app.settingsStore.current().customFavoriteColors
        val next = (listOf(opaqueColor) + current).distinct().take(8)
        app.settingsStore.update { it.copy(customFavoriteColors = next) }
        _uiState.update { state ->
            val quick = (listOf(opaqueColor) + state.quickToolbarColors).distinct().take(4)
            state.copy(
                customFavoriteColors = next,
                quickToolbarColors = quick,
                toastMessage = "Warna favorit disimpan",
            )
        }
    }

    fun removeFavoriteColor(colorArgb: Int) {
        val targetRgb = colorArgb and 0x00FFFFFF
        val next = app.settingsStore.current().customFavoriteColors.filterNot { (it and 0x00FFFFFF) == targetRgb }
        app.settingsStore.update { it.copy(customFavoriteColors = next) }
        _uiState.update { state ->
            state.copy(customFavoriteColors = next)
        }
    }

    fun updateStrokeWidth(width: Float) {
        val currentTool = _uiState.value.toolState.penTool
        val clamped = when (currentTool) {
            PenTool.HIGHLIGHTER -> width.coerceIn(6f, 44f)
            PenTool.ERASER_STROKE, PenTool.ERASER_AREA -> width.coerceIn(6f, 52f)
            else -> width.coerceIn(0.8f, 18f)
        }
        toolWidths[currentTool] = clamped
        app.settingsStore.update { s ->
            s.copy(rememberedWidthsByTool = s.rememberedWidthsByTool + (currentTool to clamped))
        }
        _uiState.update { state ->
            val ts = state.toolState
            val nextTs = when (ts.penTool) {
                PenTool.HIGHLIGHTER -> ts.copy(highlighterWidth = clamped)
                PenTool.ERASER_STROKE, PenTool.ERASER_AREA -> ts.copy(eraserRadius = clamped)
                else -> ts.copy(strokeWidth = clamped)
            }
            state.copy(toolState = nextTs)
        }
    }

    fun updateOpacity(opacity: Float) {
        _uiState.update { state ->
            val ts = state.toolState
            val nextTs = if (ts.penTool == PenTool.HIGHLIGHTER) {
                ts.copy(highlighterOpacity = opacity.coerceIn(0.14f, 0.70f))
            } else {
                ts.copy(inkOpacity = opacity.coerceIn(0.15f, 1.0f))
            }
            state.copy(toolState = nextTs)
        }
    }

    fun updateStabilizerLevel(level: Float) {
        val clamped = level.coerceIn(0f, 1f)
        app.settingsStore.update { it.copy(penStabilizerLevel = clamped) }
        _uiState.update { state ->
            state.copy(toolState = state.toolState.copy(stabilizerLevel = clamped))
        }
    }

    fun stepActiveToolSize(delta: Int) {
        if (delta == 0) return
        val sign = if (delta > 0) 1f else -1f
        val ts = _uiState.value.toolState
        val next = when (ts.penTool) {
            PenTool.HIGHLIGHTER -> (ts.highlighterWidth + sign * 2f).coerceIn(6f, 44f)
            PenTool.ERASER_STROKE, PenTool.ERASER_AREA -> (ts.eraserRadius + sign * 3f).coerceIn(6f, 52f)
            else -> {
                val step = if (ts.strokeWidth < 4f) 0.4f else 0.8f
                (ts.strokeWidth + sign * step).coerceIn(0.8f, 18f)
            }
        }
        updateStrokeWidth(next)
        val label = when (ts.penTool) {
            PenTool.HIGHLIGHTER -> "Lebar Stabilo: %.1fpt".format(next)
            PenTool.ERASER_STROKE, PenTool.ERASER_AREA -> "Ukuran Penghapus: %.1fpt".format(next)
            else -> "Ketebalan Pena: %.1fpt".format(next)
        }
        _uiState.update { it.copy(toastMessage = label) }
    }

    /**
     * Handles USB-OTG Pen Tablet (VEIKK / Huion / Wacom / XP-Pen) & Hardware Keyboard shortcuts
     * inside the Android Editor for seamless cross-platform muscle memory with Windows.
     */
    fun handleHardwareTabletKey(keyCode: Int, isCtrl: Boolean, isShift: Boolean): Boolean {
        if (isCtrl) {
            return when (keyCode) {
                android.view.KeyEvent.KEYCODE_Z -> {
                    if (isShift) redo() else undo()
                    true
                }
                android.view.KeyEvent.KEYCODE_Y -> {
                    redo()
                    true
                }
                android.view.KeyEvent.KEYCODE_S -> {
                    saveAndExportNow(triggerImmediateDriveSync = false)
                    _uiState.update { it.copy(toastMessage = "Tersimpan & PDF diperbarui") }
                    true
                }
                android.view.KeyEvent.KEYCODE_C -> {
                    copyLassoSelection()
                    true
                }
                android.view.KeyEvent.KEYCODE_X -> {
                    cutLassoSelection()
                    true
                }
                android.view.KeyEvent.KEYCODE_V -> {
                    pasteFromClipboard()
                    true
                }
                else -> false
            }
        }
        return when (keyCode) {
            android.view.KeyEvent.KEYCODE_B -> { selectPenTool(PenTool.BALLPOINT); true }
            android.view.KeyEvent.KEYCODE_F -> { selectPenTool(PenTool.FOUNTAIN); true }
            android.view.KeyEvent.KEYCODE_P -> { selectPenTool(PenTool.PENCIL); true }
            android.view.KeyEvent.KEYCODE_H -> { selectPenTool(PenTool.HIGHLIGHTER); true }
            android.view.KeyEvent.KEYCODE_E -> {
                val cur = _uiState.value.toolState.penTool
                val nxt = if (cur == PenTool.ERASER_STROKE) PenTool.ERASER_AREA else PenTool.ERASER_STROKE
                selectPenTool(nxt)
                true
            }
            android.view.KeyEvent.KEYCODE_X -> {
                val cur = _uiState.value.toolState.penTool
                if (cur == PenTool.ERASER_STROKE || cur == PenTool.ERASER_AREA) {
                    selectPenTool(PenTool.BALLPOINT)
                } else {
                    selectPenTool(PenTool.ERASER_STROKE)
                }
                true
            }
            android.view.KeyEvent.KEYCODE_L, android.view.KeyEvent.KEYCODE_M -> {
                selectInteractionMode(CanvasInteractionMode.LASSO)
                true
            }
            android.view.KeyEvent.KEYCODE_T -> {
                selectInteractionMode(CanvasInteractionMode.TEXT_PLACE)
                true
            }
            android.view.KeyEvent.KEYCODE_LEFT_BRACKET -> { stepActiveToolSize(-1); true }
            android.view.KeyEvent.KEYCODE_RIGHT_BRACKET -> { stepActiveToolSize(1); true }
            android.view.KeyEvent.KEYCODE_C -> { togglePenPopover(); true }
            android.view.KeyEvent.KEYCODE_I -> { if (isShift) { togglePenPopover(); true } else false }
            android.view.KeyEvent.KEYCODE_TAB -> { toggleToolbarCollapsed(); true }
            android.view.KeyEvent.KEYCODE_FORWARD_DEL -> { deleteLassoSelection(); true }
            else -> false
        }
    }

    /**
     * Executes Xiaomi Smart Pen (`KEYCODE_PAGE_UP` / `KEYCODE_PAGE_DOWN`) Tap & Hold events!
     */
    fun handleStylusShortcutEvent(event: StylusShortcutEvent) {
        when (event) {
            is StylusShortcutEvent.StartTemporaryHold -> {
                if (preTemporaryHoldToolState == null) {
                    preTemporaryHoldToolState = _uiState.value.toolState
                }
                when (event.action) {
                    StylusShortcutAction.HOLD_ERASER_STROKE -> {
                        selectPenTool(PenTool.ERASER_STROKE)
                        _uiState.update { it.copy(temporaryHoldBadge = "Hapus Coretan (Tahan)") }
                    }
                    StylusShortcutAction.HOLD_ERASER_AREA -> {
                        selectPenTool(PenTool.ERASER_AREA)
                        _uiState.update { it.copy(temporaryHoldBadge = "Hapus Area (Tahan)") }
                    }
                    StylusShortcutAction.HOLD_LASSO -> {
                        selectInteractionMode(CanvasInteractionMode.LASSO)
                        _uiState.update { it.copy(temporaryHoldBadge = "Lasso (Tahan)") }
                    }
                    StylusShortcutAction.HOLD_HIGHLIGHTER -> {
                        selectPenTool(PenTool.HIGHLIGHTER)
                        _uiState.update { it.copy(temporaryHoldBadge = "Stabilo (Tahan)") }
                    }
                    else -> Unit
                }
            }

            is StylusShortcutEvent.EndTemporaryHold -> {
                val saved = preTemporaryHoldToolState
                preTemporaryHoldToolState = null
                _uiState.update { state ->
                    state.copy(
                        toolState = saved ?: state.toolState,
                        temporaryHoldBadge = null,
                    )
                }
            }

            is StylusShortcutEvent.TriggerAction -> {
                executeDiscreteShortcut(event.action)
            }
        }
    }

    private fun executeDiscreteShortcut(action: StylusShortcutAction) {
        when (action) {
            StylusShortcutAction.NONE -> Unit
            StylusShortcutAction.TOGGLE_PEN_ERASER -> {
                val ts = _uiState.value.toolState
                val isErasing = ts.interactionMode == CanvasInteractionMode.DRAW &&
                    (ts.penTool == PenTool.ERASER_STROKE || ts.penTool == PenTool.ERASER_AREA)
                if (isErasing) {
                    selectPenTool(lastNonEraserPenTool)
                    showToast("Pena: ${lastNonEraserPenTool.label}")
                } else {
                    selectPenTool(PenTool.ERASER_STROKE)
                    showToast("Penghapus Coretan")
                }
            }
            StylusShortcutAction.HOLD_ERASER_STROKE -> {
                selectPenTool(PenTool.ERASER_STROKE)
                showToast("Penghapus Coretan")
            }
            StylusShortcutAction.HOLD_ERASER_AREA -> {
                selectPenTool(PenTool.ERASER_AREA)
                showToast("Penghapus Area")
            }
            StylusShortcutAction.HOLD_LASSO, StylusShortcutAction.SELECT_LASSO -> {
                val isLasso = _uiState.value.toolState.interactionMode == CanvasInteractionMode.LASSO
                if (isLasso) {
                    selectPenTool(lastNonEraserPenTool)
                    showToast("Kembali ke ${lastNonEraserPenTool.label}")
                } else {
                    selectInteractionMode(CanvasInteractionMode.LASSO)
                    showToast("Lasso Select")
                }
            }
            StylusShortcutAction.HOLD_HIGHLIGHTER, StylusShortcutAction.TOGGLE_HIGHLIGHTER -> {
                val isHl = _uiState.value.toolState.interactionMode == CanvasInteractionMode.DRAW &&
                    _uiState.value.toolState.penTool == PenTool.HIGHLIGHTER
                if (isHl) {
                    selectPenTool(PenTool.BALLPOINT)
                    showToast("Pulpen")
                } else {
                    selectPenTool(PenTool.HIGHLIGHTER)
                    showToast("Stabilo")
                }
            }
            StylusShortcutAction.CYCLE_PEN_TOOL -> {
                val cycle = listOf(PenTool.BALLPOINT, PenTool.FOUNTAIN, PenTool.PENCIL, PenTool.HIGHLIGHTER)
                val currIdx = cycle.indexOf(_uiState.value.toolState.penTool)
                val nextTool = cycle[(currIdx + 1) % cycle.size]
                selectPenTool(nextTool)
                showToast("Alat: ${nextTool.label}")
            }
            StylusShortcutAction.UNDO -> {
                if (_uiState.value.canUndo) {
                    undo()
                    showToast("Undo")
                }
            }
            StylusShortcutAction.REDO -> {
                if (_uiState.value.canRedo) {
                    redo()
                    showToast("Redo")
                }
            }
            StylusShortcutAction.OPEN_COLOR_PICKER -> {
                _uiState.update { it.copy(toolbarCollapsed = false, showPenPopover = !it.showPenPopover) }
            }
            StylusShortcutAction.TOGGLE_TOOLBAR -> {
                toggleToolbarCollapsed()
            }
            StylusShortcutAction.PREV_PAGE -> {
                goToPage(_uiState.value.currentPageIndex - 1)
            }
            StylusShortcutAction.NEXT_PAGE -> {
                goToPage(_uiState.value.currentPageIndex + 1)
            }
        }
    }

    private fun showToast(msg: String, actionLabel: String? = null) {
        if (actionLabel == null) {
            pendingPageUndo = null
        }
        _uiState.update {
            it.copy(
                toastMessage = msg,
                toastActionLabel = actionLabel,
                toastNonce = it.toastNonce + 1L,
            )
        }
    }

    fun toggleStylusOnlyDraw() {
        _uiState.update { state ->
            val next = !state.toolState.stylusOnlyDraw
            app.settingsStore.update { it.copy(stylusOnlyDraw = next) }
            state.copy(
                toolState = state.toolState.copy(stylusOnlyDraw = next),
                toastMessage = if (next) "Palm Rejection AKTIF (hanya stylus menggambar)" else "Mode Jari + Stylus AKTIF",
                toastActionLabel = null,
                toastNonce = state.toastNonce + 1L,
            )
        }
    }

    fun toggleAutoShape() {
        _uiState.update { state ->
            val next = !state.toolState.autoShapeHoldToSnap
            app.settingsStore.update { it.copy(autoShapeHoldToSnap = next) }
            state.copy(
                toolState = state.toolState.copy(autoShapeHoldToSnap = next),
                toastMessage = if (next) "Auto-Shape aktif (tahan ujung stylus untuk merapikan bentuk)" else "Auto-Shape dimatikan",
                toastActionLabel = null,
                toastNonce = state.toastNonce + 1L,
            )
        }
    }

    fun toggleHighlighterAutoStraight() {
        _uiState.update { state ->
            val next = !state.toolState.highlighterAutoStraight
            app.settingsStore.update { it.copy(highlighterAutoStraight = next) }
            state.copy(toolState = state.toolState.copy(highlighterAutoStraight = next))
        }
    }

    fun toggleToolbarCollapsed() {
        _uiState.update {
            val next = !it.toolbarCollapsed
            it.copy(
                toolbarCollapsed = next,
                showPenPopover = if (next) false else it.showPenPopover,
            )
        }
    }

    fun togglePageStrip() {
        _uiState.update { it.copy(showPageStrip = !it.showPageStrip) }
    }

    fun updateZoomPercent(scale: Float) {
        val pct = (scale * 100f).toInt().coerceIn(25, 600)
        if (_uiState.value.zoomPercent != pct) {
            _uiState.update { it.copy(zoomPercent = pct) }
        }
    }

    fun notifyAutoShapeSnapped(type: RecognizedShapeType) {
        val label = when (type) {
            RecognizedShapeType.LINE -> "Garis Lurus"
            RecognizedShapeType.ARROW -> "Panah"
            RecognizedShapeType.CIRCLE -> "Lingkaran"
            RecognizedShapeType.ELLIPSE -> "Elips"
            RecognizedShapeType.RECTANGLE -> "Persegi"
            RecognizedShapeType.TRIANGLE -> "Segitiga"
        }
        showToast("Auto-Shape: $label")
    }

    fun clearToast() {
        pendingPageUndo = null
        _uiState.update { it.copy(toastMessage = null, toastActionLabel = null) }
    }

    fun commitStroke(stroke: VectorStroke) {
        val state = _uiState.value
        val doc = state.document ?: return
        val idx = state.currentPageIndex
        val page = doc.pages.getOrNull(idx) ?: return

        undoManagerFor(idx).recordBeforeChange(page)
        val updatedPage = page.copy(strokes = page.strokes + stroke)
        applyPageUpdate(doc, idx, updatedPage)
    }

    fun mutateCurrentPage(updatedPage: NotePage, recordUndo: Boolean) {
        val state = _uiState.value
        val doc = state.document ?: return
        val idx = state.currentPageIndex
        val current = doc.pages.getOrNull(idx) ?: return
        if (recordUndo) {
            undoManagerFor(idx).recordBeforeChange(current)
        }
        applyPageUpdate(doc, idx, updatedPage)
    }

    fun updateLassoSelection(selection: LassoSelection) {
        _uiState.update { it.copy(lassoSelection = selection) }
    }

    fun scaleLassoSelection(factor: Float) {
        val state = _uiState.value
        val doc = state.document ?: return
        val idx = state.currentPageIndex
        val page = doc.pages.getOrNull(idx) ?: return
        if (state.lassoSelection.isEmpty) return

        undoManagerFor(idx).recordBeforeChange(page)
        val (updatedPage, updatedSel) = LassoController.scale(page, state.lassoSelection, factor)
        applyPageUpdate(doc, idx, updatedPage, updatedSelection = updatedSel)
    }

    fun recolorLassoSelection(colorArgb: Int) {
        val state = _uiState.value
        val doc = state.document ?: return
        val idx = state.currentPageIndex
        val page = doc.pages.getOrNull(idx) ?: return
        if (state.lassoSelection.isEmpty) return

        undoManagerFor(idx).recordBeforeChange(page)
        val updatedPage = LassoController.recolor(page, state.lassoSelection, colorArgb)
        applyPageUpdate(doc, idx, updatedPage, updatedSelection = state.lassoSelection)
    }

    fun duplicateLassoSelection() {
        val state = _uiState.value
        val doc = state.document ?: return
        val idx = state.currentPageIndex
        val page = doc.pages.getOrNull(idx) ?: return
        if (state.lassoSelection.isEmpty) return

        undoManagerFor(idx).recordBeforeChange(page)
        val (updatedPage, newSel) = LassoController.duplicate(page, state.lassoSelection, 24f, 24f)
        applyPageUpdate(doc, idx, updatedPage, updatedSelection = newSel)
    }

    fun copyLassoSelection() {
        val state = _uiState.value
        val doc = state.document ?: return
        val idx = state.currentPageIndex
        val page = doc.pages.getOrNull(idx) ?: return
        if (state.lassoSelection.isEmpty) return

        val clip = LassoController.extractClipboard(
            page = page,
            selection = state.lassoSelection,
            sourceNoteId = doc.noteId,
            sourcePageIndex = idx,
            wasCut = false,
        ) ?: return
        app.setVectorClipboard(clip)
        showToast("${clip.itemCount} elemen disalin — pindah halaman lalu ketuk Tempel")
    }

    fun cutLassoSelection() {
        val state = _uiState.value
        val doc = state.document ?: return
        val idx = state.currentPageIndex
        val page = doc.pages.getOrNull(idx) ?: return
        if (state.lassoSelection.isEmpty) return

        val clip = LassoController.extractClipboard(
            page = page,
            selection = state.lassoSelection,
            sourceNoteId = doc.noteId,
            sourcePageIndex = idx,
            wasCut = true,
        ) ?: return
        app.setVectorClipboard(clip)
        undoManagerFor(idx).recordBeforeChange(page)
        val updatedPage = LassoController.delete(page, state.lassoSelection)
        applyPageUpdate(doc, idx, updatedPage, updatedSelection = LassoSelection())
        showToast("${clip.itemCount} elemen dipotong — pindah halaman lalu ketuk Tempel")
    }

    fun pasteFromClipboard(viewportCenterX: Float = 280f, viewportCenterY: Float = 320f) {
        val state = _uiState.value
        val doc = state.document ?: return
        val idx = state.currentPageIndex
        val page = doc.pages.getOrNull(idx) ?: return
        val clip = app.vectorClipboard.value ?: return
        if (clip.isEmpty) return

        undoManagerFor(idx).recordBeforeChange(page)
        val (updatedPage, newSel) = LassoController.pasteClipboard(
            page = page,
            clipboard = clip,
            pageMode = doc.mode,
            targetNoteId = doc.noteId,
            targetPageIndex = idx,
            viewportCenterX = viewportCenterX,
            viewportCenterY = viewportCenterY,
            samePageOffset = 24f,
        )
        if (clip.wasCut) {
            app.setVectorClipboard(
                clip.copy(
                    bounds = newSel.bounds ?: clip.bounds,
                    sourceNoteId = doc.noteId,
                    sourcePageIndex = idx,
                    wasCut = false,
                )
            )
        }
        applyPageUpdate(doc, idx, updatedPage, updatedSelection = newSel)
        _uiState.update {
            it.copy(
                toolState = it.toolState.copy(interactionMode = CanvasInteractionMode.LASSO),
                toastMessage = "${newSel.itemCount} elemen ditempel! Geser langsung untuk mengatur posisi.",
                toastActionLabel = null,
                toastNonce = it.toastNonce + 1L,
            )
        }
    }

    fun clearVectorClipboard() {
        app.setVectorClipboard(null)
        showToast("Clipboard coretan dikosongkan")
    }

    fun deleteLassoSelection() {
        val state = _uiState.value
        val doc = state.document ?: return
        val idx = state.currentPageIndex
        val page = doc.pages.getOrNull(idx) ?: return
        if (state.lassoSelection.isEmpty) return

        undoManagerFor(idx).recordBeforeChange(page)
        val updatedPage = LassoController.delete(page, state.lassoSelection)
        applyPageUpdate(doc, idx, updatedPage, updatedSelection = LassoSelection())
    }

    fun insertTextBox(text: String, worldX: Float, worldY: Float, fontSizeSp: Float, isBold: Boolean) {
        val clean = text.trim()
        if (clean.isEmpty()) return
        val state = _uiState.value
        val doc = state.document ?: return
        val idx = state.currentPageIndex
        val page = doc.pages.getOrNull(idx) ?: return

        undoManagerFor(idx).recordBeforeChange(page)
        val tb = CanvasTextBox(
            id = UUID.randomUUID().toString(),
            text = clean,
            x = worldX,
            y = worldY,
            width = 260f,
            fontSizeSp = fontSizeSp.coerceIn(10f, 44f),
            colorArgb = if (state.toolState.penTool == PenTool.HIGHLIGHTER) {
                doc.template.paperColor.defaultInkArgb
            } else {
                state.toolState.colorArgb
            },
            isBold = isBold,
        )
        val updatedPage = page.copy(textBoxes = page.textBoxes + tb)
        applyPageUpdate(doc, idx, updatedPage)
        selectInteractionMode(CanvasInteractionMode.DRAW)
    }

    fun insertBitmapImage(bitmap: Bitmap, centerWorldX: Float, centerWorldY: Float) {
        viewModelScope.launch {
            val saved = app.noteRepository.saveImageAsset(bitmap)
            val state = _uiState.value
            val doc = state.document ?: return@launch
            val idx = state.currentPageIndex
            val page = doc.pages.getOrNull(idx) ?: return@launch

            val maxDisplayW = (page.widthPt * 0.65f).coerceIn(180f, 440f)
            val aspect = saved.heightPx.toFloat() / saved.widthPx.coerceAtLeast(1).toFloat()
            val w = maxDisplayW
            val h = (w * aspect).coerceIn(90f, page.heightPt * 0.65f)

            val item = CanvasImageItem(
                id = UUID.randomUUID().toString(),
                assetSha256 = saved.sha256,
                localRelPath = app.vaultPaths.assetRelPath(saved.sha256),
                x = centerWorldX - w * 0.5f,
                y = centerWorldY - h * 0.5f,
                width = w,
                height = h,
            )
            undoManagerFor(idx).recordBeforeChange(page)
            val updatedPage = page.copy(images = page.images + item)
            val selection = LassoSelection(
                imageIds = setOf(item.id),
                bounds = LassoController.computeBounds(updatedPage, LassoSelection(imageIds = setOf(item.id))),
            )
            applyPageUpdate(doc, idx, updatedPage, updatedSelection = selection)
            _uiState.update {
                it.copy(
                    toolState = it.toolState.copy(interactionMode = CanvasInteractionMode.LASSO),
                    toastMessage = "Foto disisipkan! Geser atau ubah ukuran langsung di kanvas.",
                )
            }
        }
    }

    fun undo() {
        val state = _uiState.value
        val doc = state.document ?: return
        val idx = state.currentPageIndex
        val page = doc.pages.getOrNull(idx) ?: return
        val mgr = undoManagerFor(idx)
        val restored = mgr.undo(page) ?: return
        applyPageUpdate(doc, idx, restored, updatedSelection = LassoSelection())
    }

    fun redo() {
        val state = _uiState.value
        val doc = state.document ?: return
        val idx = state.currentPageIndex
        val page = doc.pages.getOrNull(idx) ?: return
        val mgr = undoManagerFor(idx)
        val restored = mgr.redo(page) ?: return
        applyPageUpdate(doc, idx, restored, updatedSelection = LassoSelection())
    }

    fun goToPage(targetIndex: Int) {
        val doc = _uiState.value.document ?: return
        val clamped = targetIndex.coerceIn(0, doc.pages.lastIndex)
        if (clamped == _uiState.value.currentPageIndex) return
        val mgr = undoManagerFor(clamped)
        _uiState.update {
            it.copy(
                currentPageIndex = clamped,
                lassoSelection = LassoSelection(),
                canUndo = mgr.canUndo,
                canRedo = mgr.canRedo,
            )
        }
        loadPdfBackgroundIfNeeded(doc, clamped, targetWidthPx = 1800)
    }

    private fun remapUndoOnInsert(insertAt: Int) {
        val remapped = pageUndoManagers.entries.associate { (k, v) ->
            (if (k >= insertAt) k + 1 else k) to v
        }
        pageUndoManagers.clear()
        pageUndoManagers.putAll(remapped)
    }

    private fun remapUndoOnDelete(deleteIdx: Int) {
        val remapped = pageUndoManagers.entries
            .filter { it.key != deleteIdx }
            .associate { (k, v) ->
                (if (k > deleteIdx) k - 1 else k) to v
            }
        pageUndoManagers.clear()
        pageUndoManagers.putAll(remapped)
    }

    private fun remapUndoOnMove(totalPages: Int, fromIndex: Int, toIndex: Int) {
        val order = (0 until totalPages).toMutableList()
        val moved = order.removeAt(fromIndex)
        order.add(toIndex, moved)
        val remapped = mutableMapOf<Int, UndoRedoManager>()
        order.forEachIndexed { newIdx, oldIdx ->
            pageUndoManagers[oldIdx]?.let { remapped[newIdx] = it }
        }
        pageUndoManagers.clear()
        pageUndoManagers.putAll(remapped)
    }

    fun insertBlankPage(atIndex: Int) {
        val state = _uiState.value
        val doc = state.document ?: return
        if (doc.mode == PageMode.INFINITE) return

        val insertAt = atIndex.coerceIn(0, doc.pages.size)
        val refPage = doc.pages.getOrNull(state.currentPageIndex)
        val newPage = NotePage(
            index = insertAt,
            widthPt = refPage?.widthPt ?: doc.pageSizePreset.widthPt,
            heightPt = refPage?.heightPt ?: doc.pageSizePreset.heightPt,
            pdfPageIndex = null,
        )
        remapUndoOnInsert(insertAt)
        val nextPages = doc.pages.toMutableList().apply { add(insertAt, newPage) }
            .mapIndexed { i, p -> p.copy(index = i) }
        val updatedDoc = doc.copy(pages = nextPages, updatedAtMs = System.currentTimeMillis())
        hasUnsavedChanges = true
        pendingPageUndo = PageUndoAction.AddedPage(insertAt)
        _uiState.update {
            it.copy(
                document = updatedDoc,
                currentPageIndex = insertAt,
                pdfPageBitmap = null,
                lassoSelection = LassoSelection(),
                canUndo = false,
                canRedo = false,
                toastMessage = "Halaman ${insertAt + 1} ditambahkan",
                toastActionLabel = "Urungkan",
                toastNonce = it.toastNonce + 1L,
            )
        }
        scheduleAutoSave(updatedDoc)
    }

    fun addNewPageAfterCurrent() {
        val state = _uiState.value
        val doc = state.document ?: return
        insertBlankPage((state.currentPageIndex + 1).coerceIn(0, doc.pages.size))
    }

    fun deletePage(pageIndex: Int) {
        val state = _uiState.value
        val doc = state.document ?: return
        if (doc.mode == PageMode.INFINITE) return
        if (doc.pages.size <= 1) {
            showToast("Halaman terakhir tidak bisa dihapus — gunakan Kosongkan Coretan.")
            return
        }
        if (pageIndex !in doc.pages.indices) return

        val deletedPage = doc.pages[pageIndex]
        val deletedUndoMgr = pageUndoManagers[pageIndex]
        remapUndoOnDelete(pageIndex)
        val nextPages = doc.pages.toMutableList().apply { removeAt(pageIndex) }
            .mapIndexed { i, p -> p.copy(index = i) }
        val nextIdx = when {
            pageIndex < state.currentPageIndex -> (state.currentPageIndex - 1).coerceAtLeast(0)
            else -> state.currentPageIndex.coerceIn(0, nextPages.lastIndex)
        }
        val updatedDoc = doc.copy(pages = nextPages, updatedAtMs = System.currentTimeMillis())
        hasUnsavedChanges = true
        pendingPageUndo = PageUndoAction.DeletedPage(pageIndex, deletedPage, deletedUndoMgr)
        val mgr = undoManagerFor(nextIdx)
        _uiState.update {
            it.copy(
                document = updatedDoc,
                currentPageIndex = nextIdx,
                lassoSelection = LassoSelection(),
                canUndo = mgr.canUndo,
                canRedo = mgr.canRedo,
                toastMessage = "Halaman ${pageIndex + 1} dihapus",
                toastActionLabel = "Urungkan",
                toastNonce = it.toastNonce + 1L,
            )
        }
        loadPdfBackgroundIfNeeded(updatedDoc, nextIdx, targetWidthPx = 1800)
        scheduleAutoSave(updatedDoc)
    }

    fun duplicatePage(pageIndex: Int) {
        val state = _uiState.value
        val doc = state.document ?: return
        if (doc.mode == PageMode.INFINITE || pageIndex !in doc.pages.indices) return

        val src = doc.pages[pageIndex]
        val dup = src.copy(
            strokes = src.strokes.map { it.copy(id = UUID.randomUUID().toString()) },
            textBoxes = src.textBoxes.map { it.copy(id = UUID.randomUUID().toString()) },
            images = src.images.map { it.copy(id = UUID.randomUUID().toString()) },
        )
        val insertAt = pageIndex + 1
        remapUndoOnInsert(insertAt)
        val nextPages = doc.pages.toMutableList().apply { add(insertAt, dup) }
            .mapIndexed { i, p -> p.copy(index = i) }
        val updatedDoc = doc.copy(pages = nextPages, updatedAtMs = System.currentTimeMillis())
        hasUnsavedChanges = true
        pendingPageUndo = PageUndoAction.AddedPage(insertAt)
        _uiState.update {
            it.copy(
                document = updatedDoc,
                currentPageIndex = insertAt,
                lassoSelection = LassoSelection(),
                canUndo = false,
                canRedo = false,
                toastMessage = "Halaman ${pageIndex + 1} diduplikat",
                toastActionLabel = "Urungkan",
                toastNonce = it.toastNonce + 1L,
            )
        }
        loadPdfBackgroundIfNeeded(updatedDoc, insertAt, targetWidthPx = 1800)
        scheduleAutoSave(updatedDoc)
    }

    fun movePage(fromIndex: Int, toIndex: Int) {
        val state = _uiState.value
        val doc = state.document ?: return
        if (doc.mode == PageMode.INFINITE) return
        if (fromIndex !in doc.pages.indices || toIndex !in doc.pages.indices || fromIndex == toIndex) return

        remapUndoOnMove(doc.pages.size, fromIndex, toIndex)
        val nextPages = doc.pages.toMutableList().apply {
            val item = removeAt(fromIndex)
            add(toIndex, item)
        }.mapIndexed { i, p -> p.copy(index = i) }
        val nextCurrent = when {
            state.currentPageIndex == fromIndex -> toIndex
            fromIndex < state.currentPageIndex && state.currentPageIndex <= toIndex -> state.currentPageIndex - 1
            toIndex <= state.currentPageIndex && state.currentPageIndex < fromIndex -> state.currentPageIndex + 1
            else -> state.currentPageIndex
        }
        val updatedDoc = doc.copy(pages = nextPages, updatedAtMs = System.currentTimeMillis())
        hasUnsavedChanges = true
        pendingPageUndo = null
        val mgr = undoManagerFor(nextCurrent)
        _uiState.update {
            it.copy(
                document = updatedDoc,
                currentPageIndex = nextCurrent,
                lassoSelection = LassoSelection(),
                canUndo = mgr.canUndo,
                canRedo = mgr.canRedo,
                toastMessage = "Halaman dipindah ke posisi ${toIndex + 1}",
                toastActionLabel = null,
                toastNonce = it.toastNonce + 1L,
            )
        }
        loadPdfBackgroundIfNeeded(updatedDoc, nextCurrent, targetWidthPx = 1800)
        scheduleAutoSave(updatedDoc)
    }

    fun clearPage(pageIndex: Int) {
        val state = _uiState.value
        val doc = state.document ?: return
        val target = doc.pages.getOrNull(pageIndex) ?: return
        if (target.strokes.isEmpty() && target.textBoxes.isEmpty() && target.images.isEmpty()) {
            showToast("Halaman sudah kosong")
            return
        }
        undoManagerFor(pageIndex).recordBeforeChange(target)
        val cleared = target.copy(strokes = emptyList(), textBoxes = emptyList(), images = emptyList())
        val nextPages = doc.pages.toMutableList().apply { set(pageIndex, cleared) }
        val updatedDoc = doc.copy(pages = nextPages, updatedAtMs = System.currentTimeMillis())
        hasUnsavedChanges = true
        val curMgr = undoManagerFor(state.currentPageIndex)
        _uiState.update {
            it.copy(
                document = updatedDoc,
                lassoSelection = if (pageIndex == state.currentPageIndex) LassoSelection() else it.lassoSelection,
                canUndo = curMgr.canUndo,
                canRedo = curMgr.canRedo,
                toastMessage = "Coretan Halaman ${pageIndex + 1} dikosongkan (Undo untuk batal)",
                toastActionLabel = null,
                toastNonce = it.toastNonce + 1L,
            )
        }
        scheduleAutoSave(updatedDoc)
    }

    fun triggerToastAction() {
        val action = pendingPageUndo ?: return
        pendingPageUndo = null
        val state = _uiState.value
        val doc = state.document ?: return

        when (action) {
            is PageUndoAction.AddedPage -> {
                if (doc.pages.size <= 1 || action.index !in doc.pages.indices) {
                    clearToast()
                    return
                }
                remapUndoOnDelete(action.index)
                val nextPages = doc.pages.toMutableList().apply { removeAt(action.index) }
                    .mapIndexed { i, p -> p.copy(index = i) }
                val nextIdx = (action.index - 1).coerceIn(0, nextPages.lastIndex)
                val updatedDoc = doc.copy(pages = nextPages, updatedAtMs = System.currentTimeMillis())
                hasUnsavedChanges = true
                val mgr = undoManagerFor(nextIdx)
                _uiState.update {
                    it.copy(
                        document = updatedDoc,
                        currentPageIndex = nextIdx,
                        lassoSelection = LassoSelection(),
                        canUndo = mgr.canUndo,
                        canRedo = mgr.canRedo,
                        toastMessage = "Penambahan halaman dibatalkan",
                        toastActionLabel = null,
                        toastNonce = it.toastNonce + 1L,
                    )
                }
                loadPdfBackgroundIfNeeded(updatedDoc, nextIdx, targetWidthPx = 1800)
                scheduleAutoSave(updatedDoc)
            }
            is PageUndoAction.DeletedPage -> {
                val insertAt = action.index.coerceIn(0, doc.pages.size)
                remapUndoOnInsert(insertAt)
                if (action.undoManager != null) {
                    pageUndoManagers[insertAt] = action.undoManager
                }
                val nextPages = doc.pages.toMutableList().apply { add(insertAt, action.page) }
                    .mapIndexed { i, p -> p.copy(index = i) }
                val updatedDoc = doc.copy(pages = nextPages, updatedAtMs = System.currentTimeMillis())
                hasUnsavedChanges = true
                val mgr = undoManagerFor(insertAt)
                _uiState.update {
                    it.copy(
                        document = updatedDoc,
                        currentPageIndex = insertAt,
                        lassoSelection = LassoSelection(),
                        canUndo = mgr.canUndo,
                        canRedo = mgr.canRedo,
                        toastMessage = "Halaman ${insertAt + 1} dikembalikan",
                        toastActionLabel = null,
                        toastNonce = it.toastNonce + 1L,
                    )
                }
                loadPdfBackgroundIfNeeded(updatedDoc, insertAt, targetWidthPx = 1800)
                scheduleAutoSave(updatedDoc)
            }
        }
    }

    fun updateTemplate(style: PaperTemplate? = null, paperColor: PaperColor? = null) {
        val state = _uiState.value
        val doc = state.document ?: return
        val nextTemplate = PageTemplateConfig(
            style = style ?: doc.template.style,
            paperColor = paperColor ?: doc.template.paperColor,
            spacingMm = doc.template.spacingMm,
        )
        val updatedDoc = doc.copy(template = nextTemplate, updatedAtMs = System.currentTimeMillis())
        hasUnsavedChanges = true

        val paperDarkChanged = paperColor != null && paperColor.isDark != doc.template.paperColor.isDark
        val basePresets = if (nextTemplate.paperColor.isDark) {
            VelvetColors.InkPresetsDarkPaper.take(3)
        } else {
            VelvetColors.InkPresetsLightPaper.take(3)
        }
        val nextQuick = (state.customFavoriteColors + basePresets).distinct().take(4)
        val nextTool = if (paperDarkChanged && state.toolState.penTool != PenTool.HIGHLIGHTER) {
            state.toolState.copy(colorArgb = nextTemplate.paperColor.defaultInkArgb)
        } else {
            state.toolState
        }

        _uiState.update {
            it.copy(
                document = updatedDoc,
                toolState = nextTool,
                quickToolbarColors = nextQuick,
            )
        }
        scheduleAutoSave(updatedDoc)
    }

    fun toggleExportMidnightAsLight() {
        val doc = _uiState.value.document ?: return
        val next = !doc.exportMidnightAsLight
        val updatedDoc = doc.copy(exportMidnightAsLight = next, updatedAtMs = System.currentTimeMillis())
        hasUnsavedChanges = true
        _uiState.update { it.copy(document = updatedDoc) }
        scheduleAutoSave(updatedDoc)
    }

    fun setInfiniteExportMode(mode: InfiniteExportMode) {
        val doc = _uiState.value.document ?: return
        val updatedDoc = doc.copy(infiniteExportMode = mode, updatedAtMs = System.currentTimeMillis())
        hasUnsavedChanges = true
        _uiState.update { it.copy(document = updatedDoc) }
        scheduleAutoSave(updatedDoc)
    }

    fun saveAndExportNow(triggerImmediateDriveSync: Boolean = false, onDone: ((Boolean) -> Unit)? = null) {
        autoSaveJob?.cancel()
        val doc = _uiState.value.document
        if (doc == null) {
            onDone?.invoke(false)
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(isSaving = true) }
            val ok = app.noteRepository.saveDocument(doc)
            hasUnsavedChanges = false
            var msg = if (ok) "Disimpan (.vnote + PDF)" else "Gagal mengekspor PDF"
            if (ok && triggerImmediateDriveSync && app.settingsStore.current().isDriveConfigured) {
                val summary = app.runDriveSyncNow()
                msg = summary.message
            }
            _uiState.update { it.copy(isSaving = false, toastMessage = msg) }
            onDone?.invoke(ok)
        }
    }

    fun getExportedPdfFile(): File? {
        val doc = _uiState.value.document ?: return null
        return app.vaultPaths.pdfFileForRelPath(doc.linkedPdfRelPath)
    }

    private fun applyPageUpdate(
        doc: NoteDocument,
        pageIndex: Int,
        updatedPage: NotePage,
        updatedSelection: LassoSelection? = null,
    ) {
        val nextPages = doc.pages.toMutableList()
        if (pageIndex !in nextPages.indices) return
        nextPages[pageIndex] = updatedPage
        val updatedDoc = doc.copy(pages = nextPages, updatedAtMs = System.currentTimeMillis())
        hasUnsavedChanges = true
        val mgr = undoManagerFor(pageIndex)
        _uiState.update { state ->
            state.copy(
                document = updatedDoc,
                lassoSelection = updatedSelection ?: state.lassoSelection,
                canUndo = mgr.canUndo,
                canRedo = mgr.canRedo,
            )
        }
        scheduleAutoSave(updatedDoc)
    }

    private fun scheduleAutoSave(doc: NoteDocument) {
        autoSaveJob?.cancel()
        autoSaveJob = viewModelScope.launch(Dispatchers.IO) {
            delay(2000L)
            VNoteCodec.writeNoteAtomic(app.vaultPaths.vnoteFile(doc.noteId), doc)
        }
    }

    override fun onCleared() {
        super.onCleared()
        pdfBitmapCache.values.forEach { runCatching { it.second.recycle() } }
        pdfBitmapCache.clear()
        val doc = _uiState.value.document
        if (doc != null && hasUnsavedChanges) {
            runCatching { VNoteCodec.writeNoteAtomic(app.vaultPaths.vnoteFile(doc.noteId), doc) }
        }
    }

    class Factory(
        private val app: VelvetNotesApplication,
        private val noteId: String,
    ) : ViewModelProvider.Factory {
        @Suppress("UNCHECKED_CAST")
        override fun <T : ViewModel> create(modelClass: Class<T>): T {
            return EditorViewModel(app, noteId) as T
        }
    }
}
