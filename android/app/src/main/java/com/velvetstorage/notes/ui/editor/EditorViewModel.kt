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
import kotlinx.coroutines.withContext
import java.io.File
import java.util.UUID

data class EditorUiState(
    val isLoading: Boolean = true,
    val document: NoteDocument? = null,
    val currentPageIndex: Int = 0,
    val pdfPageBitmap: Bitmap? = null,
    val toolState: CanvasToolState = CanvasToolState(),
    val favoriteColors: List<Int> = listOf(
        0xFF102A43.toInt(),
        0xFF0E52E8.toInt(),
        0xFFE11D48.toInt(),
    ),
    val lassoSelection: LassoSelection = LassoSelection(),
    val canUndo: Boolean = false,
    val canRedo: Boolean = false,
    val zoomPercent: Int = 100,
    val toolbarCollapsed: Boolean = false,
    val showPageStrip: Boolean = false,
    val isSaving: Boolean = false,
    val toastMessage: String? = null,
) {
    val currentPage: NotePage?
        get() = document?.pages?.getOrNull(currentPageIndex)
}

class EditorViewModel(
    private val app: VelvetNotesApplication,
    private val noteId: String,
) : ViewModel() {

    private val _uiState = MutableStateFlow(EditorUiState())
    val uiState: StateFlow<EditorUiState> = _uiState.asStateFlow()

    private val pageUndoManagers = mutableMapOf<Int, UndoRedoManager>()
    private val pdfBitmapCache = mutableMapOf<Int, Bitmap>()
    private var autoSaveJob: Job? = null
    private var hasUnsavedChanges = false

    val assetsDir: File get() = app.vaultPaths.assetsDir

    init {
        loadDocument()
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
            val favs = if (isDarkPaper) {
                VelvetColors.InkPresetsDarkPaper.take(3)
            } else {
                VelvetColors.InkPresetsLightPaper.take(3)
            }

            val initialTool = CanvasToolState(
                interactionMode = CanvasInteractionMode.DRAW,
                penTool = s.defaultPenTool,
                colorArgb = if (s.defaultPenTool == PenTool.HIGHLIGHTER) {
                    VelvetColors.HighlighterPresets.first()
                } else {
                    defaultInk
                },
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
                    favoriteColors = favs,
                )
            }
            loadPdfBackgroundIfNeeded(doc, 0)
        }
    }

    private fun undoManagerFor(pageIndex: Int): UndoRedoManager {
        return pageUndoManagers.getOrPut(pageIndex) { UndoRedoManager() }
    }

    private fun loadPdfBackgroundIfNeeded(doc: NoteDocument, pageIndex: Int) {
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
        pdfBitmapCache[pdfPageIdx]?.let { cached ->
            if (!cached.isRecycled) {
                _uiState.update { it.copy(pdfPageBitmap = cached) }
                return
            }
        }
        val origFile = app.noteRepository.getOriginalPdfFile(doc.pdfOriginalSha256)
            ?: app.vaultPaths.pdfFileForRelPath(doc.linkedPdfRelPath).takeIf { it.isFile }
            ?: return

        viewModelScope.launch(Dispatchers.IO) {
            val bmp = PdfEngine.renderPdfPageBitmap(origFile, pdfPageIdx, targetWidthPx = 1800)
            if (bmp != null) {
                if (pdfBitmapCache.size >= 6) {
                    val oldestKey = pdfBitmapCache.keys.firstOrNull { it != pdfPageIdx }
                    oldestKey?.let { pdfBitmapCache.remove(it)?.recycle() }
                }
                pdfBitmapCache[pdfPageIdx] = bmp
                if (_uiState.value.currentPageIndex == pageIndex) {
                    _uiState.update { it.copy(pdfPageBitmap = bmp) }
                }
            }
        }
    }

    fun selectPenTool(tool: PenTool) {
        _uiState.update { state ->
            val isDark = state.document?.template?.paperColor?.isDark == true
            val nextColor = when {
                tool == PenTool.HIGHLIGHTER && state.toolState.penTool != PenTool.HIGHLIGHTER ->
                    VelvetColors.HighlighterPresets.first()
                tool != PenTool.HIGHLIGHTER && state.toolState.penTool == PenTool.HIGHLIGHTER ->
                    if (isDark) VelvetColors.InkPresetsDarkPaper.first() else VelvetColors.InkPresetsLightPaper.first()
                else -> state.toolState.colorArgb
            }
            state.copy(
                toolState = state.toolState.copy(
                    interactionMode = CanvasInteractionMode.DRAW,
                    penTool = tool,
                    colorArgb = nextColor,
                ),
                lassoSelection = LassoSelection(),
            )
        }
    }

    fun selectInteractionMode(mode: CanvasInteractionMode) {
        _uiState.update {
            it.copy(
                toolState = it.toolState.copy(interactionMode = mode),
                lassoSelection = if (mode == CanvasInteractionMode.LASSO) it.lassoSelection else LassoSelection(),
            )
        }
    }

    fun selectColor(colorArgb: Int) {
        _uiState.update { state ->
            val updatedFavs = if (state.toolState.penTool == PenTool.HIGHLIGHTER) {
                state.favoriteColors
            } else {
                if (colorArgb in state.favoriteColors) state.favoriteColors
                else listOf(colorArgb) + state.favoriteColors.take(2)
            }
            state.copy(
                toolState = state.toolState.copy(colorArgb = colorArgb),
                favoriteColors = updatedFavs,
            )
        }
    }

    fun updateStrokeWidth(width: Float) {
        _uiState.update { state ->
            val ts = state.toolState
            val nextTs = when (ts.penTool) {
                PenTool.HIGHLIGHTER -> ts.copy(highlighterWidth = width.coerceIn(6f, 44f))
                PenTool.ERASER_STROKE, PenTool.ERASER_AREA -> ts.copy(eraserRadius = width.coerceIn(6f, 52f))
                else -> ts.copy(strokeWidth = width.coerceIn(0.8f, 18f))
            }
            state.copy(toolState = nextTs)
        }
    }

    fun toggleStylusOnlyDraw() {
        _uiState.update { state ->
            val next = !state.toolState.stylusOnlyDraw
            app.settingsStore.update { it.copy(stylusOnlyDraw = next) }
            state.copy(
                toolState = state.toolState.copy(stylusOnlyDraw = next),
                toastMessage = if (next) "Palm Rejection AKTIF (hanya stylus menggambar)" else "Mode Jari + Stylus AKTIF",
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
        _uiState.update { it.copy(toolbarCollapsed = !it.toolbarCollapsed) }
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
        _uiState.update { it.copy(toastMessage = "Auto-Shape: $label") }
    }

    fun clearToast() {
        _uiState.update { it.copy(toastMessage = null) }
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
        // Return cleanly to draw mode after dropping a text box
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
        loadPdfBackgroundIfNeeded(doc, clamped)
    }

    fun addNewPageAfterCurrent() {
        val state = _uiState.value
        val doc = state.document ?: return
        if (doc.mode == PageMode.INFINITE) return

        val insertAt = (state.currentPageIndex + 1).coerceIn(0, doc.pages.size)
        val refPage = doc.pages.getOrNull(state.currentPageIndex)
        val newPage = NotePage(
            index = insertAt,
            widthPt = refPage?.widthPt ?: doc.pageSizePreset.widthPt,
            heightPt = refPage?.heightPt ?: doc.pageSizePreset.heightPt,
            pdfPageIndex = null, // blank/templated note page even inside annotated PDF!
        )
        val nextPages = doc.pages.toMutableList().apply { add(insertAt, newPage) }
            .mapIndexed { i, p -> p.copy(index = i) }
        val updatedDoc = doc.copy(pages = nextPages, updatedAtMs = System.currentTimeMillis())
        hasUnsavedChanges = true
        _uiState.update {
            it.copy(
                document = updatedDoc,
                currentPageIndex = insertAt,
                pdfPageBitmap = null,
                lassoSelection = LassoSelection(),
                canUndo = false,
                canRedo = false,
                toastMessage = "Halaman ${insertAt + 1} ditambahkan",
            )
        }
        scheduleAutoSave(updatedDoc)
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

        // Automatically adapt default pen color if switching between Dark Midnight & Light paper!
        val paperDarkChanged = paperColor != null && paperColor.isDark != doc.template.paperColor.isDark
        val nextFavs = if (nextTemplate.paperColor.isDark) {
            VelvetColors.InkPresetsDarkPaper.take(3)
        } else {
            VelvetColors.InkPresetsLightPaper.take(3)
        }
        val nextTool = if (paperDarkChanged && state.toolState.penTool != PenTool.HIGHLIGHTER) {
            state.toolState.copy(colorArgb = nextTemplate.paperColor.defaultInkArgb)
        } else {
            state.toolState
        }

        _uiState.update {
            it.copy(
                document = updatedDoc,
                toolState = nextTool,
                favoriteColors = nextFavs,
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

    /**
     * Full save: writes `.vnote.json` + flattens & exports `.pdf` + schedules Drive sync.
     */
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

    /**
     * Lightweight debounced auto-save writes `.vnote.json` rapidly without blocking
     * 120Hz writing; full PDF flattening happens on manual save or editor exit.
     */
    private fun scheduleAutoSave(doc: NoteDocument) {
        autoSaveJob?.cancel()
        autoSaveJob = viewModelScope.launch(Dispatchers.IO) {
            delay(2000L)
            VNoteCodec.writeNoteAtomic(app.vaultPaths.vnoteFile(doc.noteId), doc)
        }
    }

    override fun onCleared() {
        super.onCleared()
        pdfBitmapCache.values.forEach { runCatching { it.recycle() } }
        pdfBitmapCache.clear()
        val doc = _uiState.value.document
        if (doc != null && hasUnsavedChanges) {
            // Best-effort synchronous vector backup so no stroke is ever lost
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
