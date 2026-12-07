package com.velvetstorage.notes.ui.editor

import android.content.Intent
import android.graphics.BitmapFactory
import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.animateContentSize
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.Redo
import androidx.compose.material.icons.automirrored.filled.Undo
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.ArrowDownward
import androidx.compose.material.icons.filled.ArrowUpward
import androidx.compose.material.icons.filled.AutoFixHigh
import androidx.compose.material.icons.filled.Brush
import androidx.compose.material.icons.filled.CameraAlt
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.CleaningServices
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.ContentCut
import androidx.compose.material.icons.filled.ContentPaste
import androidx.compose.material.icons.filled.Create
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Draw
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.filled.ExpandLess
import androidx.compose.material.icons.filled.ExpandMore
import androidx.compose.material.icons.filled.FormatColorText
import androidx.compose.material.icons.filled.Gesture
import androidx.compose.material.icons.filled.Highlight
import androidx.compose.material.icons.filled.Image
import androidx.compose.material.icons.filled.KeyboardArrowLeft
import androidx.compose.material.icons.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.LibraryAdd
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.Palette
import androidx.compose.material.icons.filled.PhotoLibrary
import androidx.compose.material.icons.filled.Share
import androidx.compose.material.icons.filled.Sync
import androidx.compose.material.icons.filled.TextFields
import androidx.compose.material.icons.filled.TouchApp
import androidx.compose.material.icons.filled.ViewSidebar
import androidx.compose.material.icons.filled.ZoomIn
import androidx.compose.material.icons.filled.ZoomOut
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.FileProvider
import com.velvetstorage.notes.data.model.InfiniteExportMode
import com.velvetstorage.notes.data.model.PageMode
import com.velvetstorage.notes.data.model.PaperColor
import com.velvetstorage.notes.data.model.PaperTemplate
import com.velvetstorage.notes.data.model.PenTool
import com.velvetstorage.notes.engine.CanvasInteractionMode
import com.velvetstorage.notes.engine.CanvasToolState
import com.velvetstorage.notes.engine.HandwritingCanvasView
import com.velvetstorage.notes.engine.LassoSelection
import com.velvetstorage.notes.ui.theme.VelvetColors
import kotlinx.coroutines.delay
import java.io.File

@Composable
fun EditorScreen(
    viewModel: EditorViewModel,
    onNavigateBack: () -> Unit,
) {
    val state by viewModel.uiState.collectAsState()
    val context = LocalContext.current

    var canvasViewRef by remember { mutableStateOf<HandwritingCanvasView?>(null) }
    var showInsertImageChoice by remember { mutableStateOf(false) }
    var showDocOptionsDialog by remember { mutableStateOf(false) }
    var showLassoRecolorDialog by remember { mutableStateOf(false) }
    var pendingTextCoords by remember { mutableStateOf<Pair<Float, Float>?>(null) }
    var pendingCameraPhotoFile by remember { mutableStateOf<File?>(null) }
    var pendingDeletePageIndex by remember { mutableStateOf<Int?>(null) }

    val galleryLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.GetContent(),
    ) { uri: Uri? ->
        if (uri != null) {
            runCatching {
                context.contentResolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it) }
            }.getOrNull()?.let { bmp ->
                val (cx, cy) = canvasViewRef?.getViewportCenterWorld() ?: (280f to 320f)
                viewModel.insertBitmapImage(bmp, cx, cy)
            }
        }
    }

    val cameraLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.TakePicture(),
    ) { success ->
        val file = pendingCameraPhotoFile
        if (success && file != null && file.isFile) {
            runCatching { BitmapFactory.decodeFile(file.absolutePath) }.getOrNull()?.let { bmp ->
                val (cx, cy) = canvasViewRef?.getViewportCenterWorld() ?: (280f to 320f)
                viewModel.insertBitmapImage(bmp, cx, cy)
            }
            file.delete()
        }
    }

    LaunchedEffect(state.toastMessage, state.toastNonce) {
        if (!state.toastMessage.isNullOrBlank()) {
            val timeout = if (!state.toastActionLabel.isNullOrBlank()) 4800L else 2100L
            delay(timeout)
            viewModel.clearToast()
        }
    }

    val handleExit: () -> Unit = {
        viewModel.saveAndExportNow(triggerImmediateDriveSync = false) {
            onNavigateBack()
        }
    }

    BackHandler {
        when {
            state.showPenPopover -> viewModel.setPenPopoverVisible(false)
            !state.lassoSelection.isEmpty -> viewModel.updateLassoSelection(LassoSelection())
            state.showPageStrip -> viewModel.togglePageStrip()
            else -> handleExit()
        }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color(0xFF0A1220)),
    ) {
        if (state.isLoading || state.document == null || state.currentPage == null) {
            CircularProgressIndicator(
                color = VelvetColors.P3RCyan,
                modifier = Modifier.align(Alignment.Center),
            )
            return@Box
        }

        val doc = state.document!!
        val page = state.currentPage!!

        // 1. 95%+ Distraction-Free 120Hz Pure GPU Vector Canvas
        AndroidView(
            modifier = Modifier.fillMaxSize(),
            factory = { ctx ->
                HandwritingCanvasView(ctx).apply {
                    onStrokeCommitted = { stroke -> viewModel.commitStroke(stroke) }
                    onPageMutated = { updatedPage, recordUndo ->
                        viewModel.mutateCurrentPage(updatedPage, recordUndo)
                    }
                    onLassoSelectionChanged = { sel -> viewModel.updateLassoSelection(sel) }
                    onRequestInsertTextAt = { wx, wy -> pendingTextCoords = wx to wy }
                    onTwoFingerUndo = { viewModel.undo() }
                    onThreeFingerRedo = { viewModel.redo() }
                    onZoomChanged = { z -> viewModel.updateZoomPercent(z) }
                    onZoomSettledForPdf = { z -> viewModel.onPdfZoomSettled(z) }
                    onAutoShapeSnapped = { shape -> viewModel.notifyAutoShapeSnapped(shape) }
                    onCanvasInteractionStarted = {
                        if (viewModel.uiState.value.showPenPopover) {
                            viewModel.setPenPopoverVisible(false)
                        }
                    }
                    canvasViewRef = this
                }
            },
            update = { view ->
                canvasViewRef = view
                view.bindState(
                    newPage = page,
                    newMode = doc.mode,
                    newTemplate = doc.template,
                    newToolState = state.toolState,
                    newLasso = state.lassoSelection,
                    newPdfBitmap = state.pdfPageBitmap,
                    newAssetsDir = viewModel.assetsDir,
                )
            },
        )

        // 2. Smoothly Morphing Top Floating Collapsible Pill Toolbar (Silky 120Hz Spring)
        Box(
            modifier = Modifier
                .align(Alignment.TopCenter)
                .statusBarsPadding()
                .padding(top = 10.dp, start = 12.dp, end = 12.dp)
                .animateContentSize(
                    animationSpec = spring(
                        dampingRatio = 0.85f,
                        stiffness = 480f,
                    )
                ),
        ) {
            AnimatedContent(
                targetState = state.toolbarCollapsed,
                transitionSpec = {
                    val morphSpring = spring<Float>(dampingRatio = 0.84f, stiffness = 520f)
                    (fadeIn(tween(150)) + scaleIn(initialScale = 0.92f, animationSpec = morphSpring)) togetherWith
                        (fadeOut(tween(110)) + scaleOut(targetScale = 0.92f, animationSpec = morphSpring))
                },
                label = "toolbarMorph",
            ) { collapsed ->
                if (collapsed) {
                    Surface(
                        shape = RoundedCornerShape(24.dp),
                        color = VelvetColors.BgAbyss.copy(alpha = 0.88f),
                        border = BorderStroke(1.dp, VelvetColors.P3RCyan.copy(alpha = 0.65f)),
                        shadowElevation = 6.dp,
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.padding(horizontal = 6.dp, vertical = 4.dp),
                        ) {
                            IconButton(onClick = handleExit, modifier = Modifier.size(34.dp)) {
                                Icon(Icons.AutoMirrored.Filled.ArrowBack, "Kembali", tint = Color.White, modifier = Modifier.size(18.dp))
                            }
                            IconButton(
                                onClick = viewModel::undo,
                                enabled = state.canUndo,
                                modifier = Modifier.size(34.dp),
                            ) {
                                Icon(
                                    Icons.AutoMirrored.Filled.Undo,
                                    "Undo",
                                    tint = if (state.canUndo) Color.White else VelvetColors.TextMuted,
                                    modifier = Modifier.size(18.dp),
                                )
                            }
                            IconButton(
                                onClick = viewModel::toggleToolbarCollapsed,
                                modifier = Modifier.size(34.dp),
                            ) {
                                Icon(Icons.Default.ExpandMore, "Buka Toolbar", tint = VelvetColors.P3RCyan, modifier = Modifier.size(20.dp))
                            }
                        }
                    }
                } else {
                    FloatingEditorToolbar(
                        toolState = state.toolState,
                        quickColors = state.quickToolbarColors,
                        canUndo = state.canUndo,
                        canRedo = state.canRedo,
                        isSaving = state.isSaving,
                        penPopoverOpen = state.showPenPopover,
                        onBack = handleExit,
                        onSelectPen = { tool ->
                            if (state.toolState.interactionMode == CanvasInteractionMode.DRAW && state.toolState.penTool == tool) {
                                viewModel.togglePenPopover()
                            } else {
                                viewModel.selectPenTool(tool)
                            }
                        },
                        onOpenPenSettings = viewModel::togglePenPopover,
                        onSelectLasso = { viewModel.selectInteractionMode(CanvasInteractionMode.LASSO) },
                        onSelectText = { viewModel.selectInteractionMode(CanvasInteractionMode.TEXT_PLACE) },
                        onInsertImage = { showInsertImageChoice = true },
                        onSelectColor = { color ->
                            viewModel.selectColor(color)
                            if (state.toolState.interactionMode != CanvasInteractionMode.DRAW ||
                                state.toolState.penTool == PenTool.ERASER_STROKE ||
                                state.toolState.penTool == PenTool.ERASER_AREA
                            ) {
                                viewModel.selectPenTool(PenTool.BALLPOINT)
                            }
                        },
                        onUndo = viewModel::undo,
                        onRedo = viewModel::redo,
                        onTogglePalmRejection = viewModel::toggleStylusOnlyDraw,
                        onToggleAutoShape = viewModel::toggleAutoShape,
                        onOpenDocOptions = { showDocOptionsDialog = true },
                        onCollapse = viewModel::toggleToolbarCollapsed,
                    )
                }
            }
        }

        // 3. Fluid Pen Tools + Full HSV Color Picker Popover (120Hz Spring Pop)
        AnimatedVisibility(
            visible = state.showPenPopover && !state.toolbarCollapsed,
            enter = fadeIn(tween(140)) +
                scaleIn(
                    initialScale = 0.90f,
                    transformOrigin = TransformOrigin(0.5f, 0f),
                    animationSpec = spring(dampingRatio = 0.82f, stiffness = 500f),
                ) +
                slideInVertically(
                    initialOffsetY = { -18 },
                    animationSpec = spring(dampingRatio = 0.84f, stiffness = 500f),
                ),
            exit = fadeOut(tween(110)) +
                scaleOut(
                    targetScale = 0.93f,
                    transformOrigin = TransformOrigin(0.5f, 0f),
                    animationSpec = spring(dampingRatio = 0.90f, stiffness = 560f),
                ) +
                slideOutVertically(targetOffsetY = { -12 }, animationSpec = tween(110)),
            modifier = Modifier
                .align(Alignment.TopCenter)
                .statusBarsPadding()
                .padding(top = 68.dp, start = 16.dp, end = 16.dp),
        ) {
            PenAndColorPopover(
                toolState = state.toolState,
                isDarkPaper = doc.template.paperColor.isDark,
                customFavorites = state.customFavoriteColors,
                onSelectTool = viewModel::selectPenTool,
                onSelectColor = viewModel::selectColor,
                onWidthChange = viewModel::updateStrokeWidth,
                onOpacityChange = viewModel::updateOpacity,
                onStabilizerChange = viewModel::updateStabilizerLevel,
                onPinFavoriteColor = viewModel::pinFavoriteColor,
                onRemoveFavoriteColor = viewModel::removeFavoriteColor,
                onToggleHighlighterStraight = viewModel::toggleHighlighterAutoStraight,
                onDismiss = { viewModel.setPenPopoverVisible(false) },
            )
        }

        // 4. Live Temporary Stylus Hold Badge (e.g., while holding Xiaomi Smart Pen PageUp!)
        AnimatedVisibility(
            visible = !state.temporaryHoldBadge.isNullOrBlank(),
            enter = fadeIn(tween(100)) + slideInVertically(
                initialOffsetY = { -20 },
                animationSpec = spring(dampingRatio = 0.82f, stiffness = 540f),
            ),
            exit = fadeOut(tween(100)) + slideOutVertically(targetOffsetY = { -20 }),
            modifier = Modifier
                .align(Alignment.TopEnd)
                .statusBarsPadding()
                .padding(top = 68.dp, end = 16.dp),
        ) {
            Surface(
                shape = RoundedCornerShape(16.dp),
                color = VelvetColors.P3RCrimson.copy(alpha = 0.94f),
                shadowElevation = 6.dp,
            ) {
                Text(
                    text = state.temporaryHoldBadge.orEmpty(),
                    color = Color.White,
                    fontWeight = FontWeight.ExtraBold,
                    fontSize = 12.sp,
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                )
            }
        }

        // 5. Smoothly Sliding Right-Side Page Navigator & Management Strip (120Hz Spring)
        AnimatedVisibility(
            visible = doc.mode != PageMode.INFINITE && state.showPageStrip,
            enter = slideInHorizontally(
                initialOffsetX = { it },
                animationSpec = spring(dampingRatio = 0.86f, stiffness = 460f),
            ) + fadeIn(tween(140)),
            exit = slideOutHorizontally(
                targetOffsetX = { it },
                animationSpec = spring(dampingRatio = 0.92f, stiffness = 520f),
            ) + fadeOut(tween(110)),
            modifier = Modifier
                .align(Alignment.CenterEnd)
                .width(168.dp)
                .fillMaxHeight(0.70f),
        ) {
            Surface(
                color = VelvetColors.BgAbyss.copy(alpha = 0.95f),
                border = BorderStroke(1.dp, VelvetColors.BorderSubtle),
                shape = RoundedCornerShape(topStart = 18.dp, bottomStart = 18.dp),
                shadowElevation = 8.dp,
                modifier = Modifier.fillMaxSize(),
            ) {
                Column(modifier = Modifier.padding(10.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text("Halaman (${doc.pages.size})", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 12.sp)
                        IconButton(onClick = viewModel::togglePageStrip, modifier = Modifier.size(24.dp)) {
                            Icon(Icons.Default.ChevronRight, "Tutup Panel", tint = VelvetColors.TextSecondary, modifier = Modifier.size(18.dp))
                        }
                    }
                    HorizontalDivider(color = VelvetColors.BorderSubtle, modifier = Modifier.padding(vertical = 6.dp))
                    LazyColumn(
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                        modifier = Modifier.weight(1f),
                    ) {
                        items(doc.pages, key = { it.index }) { p ->
                            val selected = p.index == state.currentPageIndex
                            val count = p.strokes.size + p.textBoxes.size + p.images.size
                            val isBlankAdded = count == 0 && p.pdfPageIndex == null
                            val canDelete = doc.pages.size > 1
                            var menuExpanded by remember(p.index, doc.pages.size) { mutableStateOf(false) }

                            val bg by animateColorAsState(
                                if (selected) VelvetColors.BgSelected else VelvetColors.BgPanel,
                                label = "pageBg",
                            )
                            Surface(
                                onClick = { viewModel.goToPage(p.index) },
                                shape = RoundedCornerShape(10.dp),
                                color = bg,
                                border = BorderStroke(
                                    width = if (selected) 2.dp else 1.dp,
                                    color = if (selected) VelvetColors.P3RCyan else VelvetColors.BorderSubtle,
                                ),
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Row(
                                    modifier = Modifier.padding(start = 10.dp, end = 4.dp, top = 8.dp, bottom = 8.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Column(modifier = Modifier.weight(1f)) {
                                        Text(
                                            text = if (p.pdfPageIndex != null) "Slide ${p.pdfPageIndex + 1}" else "Hal ${p.index + 1}",
                                            color = if (selected) VelvetColors.P3RIce else Color.White,
                                            fontWeight = FontWeight.Bold,
                                            fontSize = 12.sp,
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis,
                                        )
                                        Text(
                                            text = when {
                                                count > 0 -> "$count elemen"
                                                p.pdfPageIndex != null -> "(Asli)"
                                                else -> "(Kosong)"
                                            },
                                            color = if (count > 0) VelvetColors.P3RCyan else VelvetColors.TextMuted,
                                            fontSize = 10.sp,
                                        )
                                    }

                                    // 1-tap instant delete for accidentally added blank pages!
                                    if (isBlankAdded && canDelete) {
                                        IconButton(
                                            onClick = { viewModel.deletePage(p.index) },
                                            modifier = Modifier.size(24.dp),
                                        ) {
                                            Icon(
                                                Icons.Default.Close,
                                                "Hapus halaman kosong",
                                                tint = VelvetColors.P3RCrimson,
                                                modifier = Modifier.size(15.dp),
                                            )
                                        }
                                    }

                                    Box {
                                        IconButton(
                                            onClick = { menuExpanded = true },
                                            modifier = Modifier.size(26.dp),
                                        ) {
                                            Icon(
                                                Icons.Default.MoreVert,
                                                "Opsi Halaman",
                                                tint = VelvetColors.TextSecondary,
                                                modifier = Modifier.size(16.dp),
                                            )
                                        }
                                        DropdownMenu(
                                            expanded = menuExpanded,
                                            onDismissRequest = { menuExpanded = false },
                                            containerColor = VelvetColors.BgPanel,
                                        ) {
                                            DropdownMenuItem(
                                                text = { Text("Sisipkan Sebelum", color = Color.White, fontSize = 12.5.sp) },
                                                leadingIcon = { Icon(Icons.Default.Add, null, tint = VelvetColors.P3RCyan, modifier = Modifier.size(16.dp)) },
                                                onClick = {
                                                    menuExpanded = false
                                                    viewModel.insertBlankPage(p.index)
                                                },
                                            )
                                            DropdownMenuItem(
                                                text = { Text("Sisipkan Sesudah", color = Color.White, fontSize = 12.5.sp) },
                                                leadingIcon = { Icon(Icons.Default.Add, null, tint = VelvetColors.P3RCyan, modifier = Modifier.size(16.dp)) },
                                                onClick = {
                                                    menuExpanded = false
                                                    viewModel.insertBlankPage(p.index + 1)
                                                },
                                            )
                                            DropdownMenuItem(
                                                text = { Text("Duplikat Halaman", color = Color.White, fontSize = 12.5.sp) },
                                                leadingIcon = { Icon(Icons.Default.ContentCopy, null, tint = VelvetColors.Mint, modifier = Modifier.size(16.dp)) },
                                                onClick = {
                                                    menuExpanded = false
                                                    viewModel.duplicatePage(p.index)
                                                },
                                            )
                                            DropdownMenuItem(
                                                text = { Text("Pindah ke Atas", color = if (p.index > 0) Color.White else VelvetColors.TextMuted, fontSize = 12.5.sp) },
                                                leadingIcon = { Icon(Icons.Default.ArrowUpward, null, tint = if (p.index > 0) VelvetColors.P3RAqua else VelvetColors.TextMuted, modifier = Modifier.size(16.dp)) },
                                                enabled = p.index > 0,
                                                onClick = {
                                                    menuExpanded = false
                                                    viewModel.movePage(p.index, p.index - 1)
                                                },
                                            )
                                            DropdownMenuItem(
                                                text = { Text("Pindah ke Bawah", color = if (p.index < doc.pages.lastIndex) Color.White else VelvetColors.TextMuted, fontSize = 12.5.sp) },
                                                leadingIcon = { Icon(Icons.Default.ArrowDownward, null, tint = if (p.index < doc.pages.lastIndex) VelvetColors.P3RAqua else VelvetColors.TextMuted, modifier = Modifier.size(16.dp)) },
                                                enabled = p.index < doc.pages.lastIndex,
                                                onClick = {
                                                    menuExpanded = false
                                                    viewModel.movePage(p.index, p.index + 1)
                                                },
                                            )
                                            DropdownMenuItem(
                                                text = { Text("Kosongkan Coretan", color = if (count > 0) Color.White else VelvetColors.TextMuted, fontSize = 12.5.sp) },
                                                leadingIcon = { Icon(Icons.Default.CleaningServices, null, tint = if (count > 0) VelvetColors.Amber else VelvetColors.TextMuted, modifier = Modifier.size(16.dp)) },
                                                enabled = count > 0,
                                                onClick = {
                                                    menuExpanded = false
                                                    viewModel.clearPage(p.index)
                                                },
                                            )
                                            DropdownMenuItem(
                                                text = { Text("Hapus Halaman", color = if (canDelete) VelvetColors.P3RCrimson else VelvetColors.TextMuted, fontSize = 12.5.sp, fontWeight = FontWeight.Bold) },
                                                leadingIcon = { Icon(Icons.Default.Delete, null, tint = if (canDelete) VelvetColors.P3RCrimson else VelvetColors.TextMuted, modifier = Modifier.size(16.dp)) },
                                                enabled = canDelete,
                                                onClick = {
                                                    menuExpanded = false
                                                    if (isBlankAdded) {
                                                        viewModel.deletePage(p.index)
                                                    } else {
                                                        pendingDeletePageIndex = p.index
                                                    }
                                                },
                                            )
                                        }
                                    }
                                }
                            }
                        }
                    }
                    Spacer(Modifier.height(6.dp))
                    Button(
                        onClick = viewModel::addNewPageAfterCurrent,
                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 4.dp),
                        colors = ButtonDefaults.buttonColors(
                            containerColor = VelvetColors.P3RCyan,
                            contentColor = VelvetColors.P3RNavy,
                        ),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Icon(Icons.Default.Add, null, modifier = Modifier.size(15.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("Halaman Baru", fontSize = 11.5.sp, fontWeight = FontWeight.Bold)
                    }
                }
            }
        }

        // 6. Smoothly Sliding Lasso Floating Action Strip (120Hz Spring)
        AnimatedVisibility(
            visible = !state.lassoSelection.isEmpty,
            enter = slideInVertically(
                initialOffsetY = { it / 2 },
                animationSpec = spring(dampingRatio = 0.80f, stiffness = 520f),
            ) + scaleIn(initialScale = 0.94f, animationSpec = spring(dampingRatio = 0.82f, stiffness = 520f)) +
                fadeIn(tween(130)),
            exit = slideOutVertically(targetOffsetY = { it / 2 }) + fadeOut(tween(100)),
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .padding(bottom = 72.dp, start = 16.dp, end = 16.dp),
        ) {
            Surface(
                shape = RoundedCornerShape(24.dp),
                color = VelvetColors.BgAbyss.copy(alpha = 0.94f),
                border = BorderStroke(1.2.dp, VelvetColors.P3RCyan),
                shadowElevation = 8.dp,
            ) {
                Row(
                    modifier = Modifier
                        .horizontalScroll(rememberScrollState())
                        .padding(horizontal = 12.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Text(
                        text = "${state.lassoSelection.itemCount} dipilih (geser langsung)",
                        color = VelvetColors.P3RIce,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.padding(end = 6.dp),
                    )
                    IconButton(onClick = { viewModel.scaleLassoSelection(0.85f) }, modifier = Modifier.size(34.dp)) {
                        Icon(Icons.Default.ZoomOut, "Perkecil", tint = Color.White, modifier = Modifier.size(18.dp))
                    }
                    IconButton(onClick = { viewModel.scaleLassoSelection(1.18f) }, modifier = Modifier.size(34.dp)) {
                        Icon(Icons.Default.ZoomIn, "Perbesar", tint = Color.White, modifier = Modifier.size(18.dp))
                    }
                    IconButton(onClick = { showLassoRecolorDialog = true }, modifier = Modifier.size(34.dp)) {
                        Icon(Icons.Default.FormatColorText, "Ganti Warna", tint = VelvetColors.P3RCyan, modifier = Modifier.size(18.dp))
                    }
                    IconButton(onClick = viewModel::cutLassoSelection, modifier = Modifier.size(34.dp)) {
                        Icon(Icons.Default.ContentCut, "Potong ke Halaman Lain", tint = VelvetColors.Amber, modifier = Modifier.size(18.dp))
                    }
                    IconButton(onClick = viewModel::copyLassoSelection, modifier = Modifier.size(34.dp)) {
                        Icon(Icons.Default.ContentCopy, "Salin ke Halaman Lain", tint = VelvetColors.P3RAqua, modifier = Modifier.size(18.dp))
                    }
                    IconButton(onClick = viewModel::duplicateLassoSelection, modifier = Modifier.size(34.dp)) {
                        Icon(Icons.Default.LibraryAdd, "Duplikat di Halaman Ini", tint = VelvetColors.Mint, modifier = Modifier.size(18.dp))
                    }
                    IconButton(onClick = viewModel::deleteLassoSelection, modifier = Modifier.size(34.dp)) {
                        Icon(Icons.Default.Delete, "Hapus", tint = VelvetColors.P3RCrimson, modifier = Modifier.size(18.dp))
                    }
                    IconButton(
                        onClick = { viewModel.selectInteractionMode(CanvasInteractionMode.DRAW) },
                        modifier = Modifier.size(34.dp),
                    ) {
                        Icon(Icons.Default.Check, "Selesai", tint = VelvetColors.P3RCyan, modifier = Modifier.size(18.dp))
                    }
                }
            }
        }

        // 6b. Floating Cross-Page Paste Pill (elevates smoothly above Lasso Strip if active, otherwise sits right above page switcher)
        val pastePillBottomPadding by animateDpAsState(
            targetValue = if (!state.lassoSelection.isEmpty) 132.dp else 68.dp,
            animationSpec = spring(dampingRatio = 0.80f, stiffness = 520f),
            label = "pastePillBottom",
        )
        AnimatedVisibility(
            visible = state.clipboardItemCount > 0,
            enter = slideInVertically(
                initialOffsetY = { 24 },
                animationSpec = spring(dampingRatio = 0.80f, stiffness = 520f),
            ) + scaleIn(initialScale = 0.92f, animationSpec = spring(dampingRatio = 0.82f, stiffness = 520f)) +
                fadeIn(tween(130)),
            exit = slideOutVertically(targetOffsetY = { 20 }) + fadeOut(tween(100)),
            modifier = Modifier
                .align(Alignment.BottomEnd)
                .padding(end = 14.dp, bottom = pastePillBottomPadding),
        ) {
            Surface(
                shape = RoundedCornerShape(20.dp),
                color = VelvetColors.BgPanel.copy(alpha = 0.96f),
                border = BorderStroke(1.2.dp, VelvetColors.P3RCyan),
                shadowElevation = 8.dp,
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                    modifier = Modifier.padding(start = 6.dp, end = 4.dp, top = 4.dp, bottom = 4.dp),
                ) {
                    Surface(
                        onClick = {
                            val (cx, cy) = canvasViewRef?.getViewportCenterWorld() ?: (280f to 320f)
                            viewModel.pasteFromClipboard(cx, cy)
                        },
                        shape = RoundedCornerShape(14.dp),
                        color = VelvetColors.P3RCyan,
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(5.dp),
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                        ) {
                            Icon(
                                Icons.Default.ContentPaste,
                                "Tempel Coretan",
                                tint = VelvetColors.P3RNavy,
                                modifier = Modifier.size(15.dp),
                            )
                            Text(
                                text = if (state.clipboardWasCut) {
                                    "Tempel Potongan (${state.clipboardItemCount})"
                                } else {
                                    "Tempel (${state.clipboardItemCount})"
                                },
                                color = VelvetColors.P3RNavy,
                                fontSize = 11.5.sp,
                                fontWeight = FontWeight.ExtraBold,
                            )
                        }
                    }
                    IconButton(
                        onClick = viewModel::clearVectorClipboard,
                        modifier = Modifier.size(28.dp),
                    ) {
                        Icon(
                            Icons.Default.Close,
                            "Kosongkan Clipboard",
                            tint = VelvetColors.TextSecondary,
                            modifier = Modifier.size(15.dp),
                        )
                    }
                }
            }
        }

        // 7. Bottom-Right Page / Zoom Navigator Pill
        Surface(
            shape = RoundedCornerShape(22.dp),
            color = VelvetColors.BgAbyss.copy(alpha = 0.88f),
            border = BorderStroke(1.dp, VelvetColors.BorderSubtle),
            modifier = Modifier
                .align(Alignment.BottomEnd)
                .padding(14.dp),
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                horizontalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                Text(
                    text = "${state.zoomPercent}%",
                    color = VelvetColors.TextSecondary,
                    fontSize = 11.5.sp,
                    fontWeight = FontWeight.SemiBold,
                    modifier = Modifier
                        .clip(RoundedCornerShape(8.dp))
                        .clickable {
                            if (doc.mode == PageMode.INFINITE) {
                                canvasViewRef?.centerOnInfiniteContent(animate = true)
                            } else {
                                canvasViewRef?.fitPageToView(animate = true)
                            }
                        }
                        .padding(horizontal = 8.dp, vertical = 4.dp),
                )

                if (doc.mode != PageMode.INFINITE) {
                    IconButton(
                        onClick = { viewModel.goToPage(state.currentPageIndex - 1) },
                        enabled = state.currentPageIndex > 0,
                        modifier = Modifier.size(30.dp),
                    ) {
                        Icon(
                            Icons.Default.KeyboardArrowLeft,
                            "Halaman Sebelumnya",
                            tint = if (state.currentPageIndex > 0) Color.White else VelvetColors.TextMuted,
                            modifier = Modifier.size(18.dp),
                        )
                    }
                    AnimatedContent(
                        targetState = state.currentPageIndex to doc.pages.size,
                        transitionSpec = {
                            val dir = if (targetState.first > initialState.first) 1 else -1
                            (slideInVertically(initialOffsetY = { dir * 14 }) + fadeIn(tween(140))) togetherWith
                                (slideOutVertically(targetOffsetY = { -dir * 14 }) + fadeOut(tween(110)))
                        },
                        label = "pageCounterFlip",
                    ) { (idx, total) ->
                        Text(
                            text = "${idx + 1} / $total",
                            color = Color.White,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier
                                .clip(RoundedCornerShape(8.dp))
                                .clickable { viewModel.togglePageStrip() }
                                .padding(horizontal = 6.dp, vertical = 4.dp),
                        )
                    }
                    IconButton(
                        onClick = { viewModel.goToPage(state.currentPageIndex + 1) },
                        enabled = state.currentPageIndex < doc.pages.lastIndex,
                        modifier = Modifier.size(30.dp),
                    ) {
                        Icon(
                            Icons.Default.KeyboardArrowRight,
                            "Halaman Berikutnya",
                            tint = if (state.currentPageIndex < doc.pages.lastIndex) Color.White else VelvetColors.TextMuted,
                            modifier = Modifier.size(18.dp),
                        )
                    }
                    VerticalPillDivider()
                    IconButton(
                        onClick = viewModel::addNewPageAfterCurrent,
                        modifier = Modifier.size(30.dp),
                    ) {
                        Icon(Icons.Default.Add, "Tambah Halaman", tint = VelvetColors.P3RCyan, modifier = Modifier.size(18.dp))
                    }
                    IconButton(
                        onClick = viewModel::togglePageStrip,
                        modifier = Modifier.size(30.dp),
                    ) {
                        Icon(
                            Icons.Default.ViewSidebar,
                            "Manajemen Halaman",
                            tint = if (state.showPageStrip) VelvetColors.P3RCyan else VelvetColors.TextSecondary,
                            modifier = Modifier.size(17.dp),
                        )
                    }
                }
            }
        }

        // 8. Smooth Shortcut & Status Feedback Pill (with optional 1-click Undo button)
        AnimatedVisibility(
            visible = !state.toastMessage.isNullOrBlank(),
            enter = slideInVertically(
                initialOffsetY = { 26 },
                animationSpec = spring(dampingRatio = 0.80f, stiffness = 520f),
            ) + scaleIn(initialScale = 0.94f, animationSpec = spring(dampingRatio = 0.82f, stiffness = 520f)) +
                fadeIn(tween(130)),
            exit = slideOutVertically(targetOffsetY = { 22 }) + fadeOut(tween(110)),
            modifier = Modifier
                .align(Alignment.BottomStart)
                .padding(16.dp),
        ) {
            Surface(
                shape = RoundedCornerShape(18.dp),
                color = VelvetColors.BgPanel.copy(alpha = 0.96f),
                border = BorderStroke(1.dp, VelvetColors.P3RCyan),
                shadowElevation = 6.dp,
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.padding(start = 14.dp, end = if (!state.toastActionLabel.isNullOrBlank()) 8.dp else 14.dp, top = 6.dp, bottom = 6.dp),
                ) {
                    Text(
                        text = state.toastMessage.orEmpty(),
                        color = VelvetColors.P3RIce,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                    val actionLabel = state.toastActionLabel
                    if (!actionLabel.isNullOrBlank()) {
                        Surface(
                            onClick = viewModel::triggerToastAction,
                            shape = RoundedCornerShape(12.dp),
                            color = VelvetColors.P3RCyan,
                        ) {
                            Text(
                                text = actionLabel,
                                color = VelvetColors.P3RNavy,
                                fontSize = 11.5.sp,
                                fontWeight = FontWeight.ExtraBold,
                                modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                            )
                        }
                    }
                }
            }
        }
    }

    pendingDeletePageIndex?.let { targetIdx ->
        val targetPage = state.document?.pages?.getOrNull(targetIdx)
        if (targetPage != null) {
            val count = targetPage.strokes.size + targetPage.textBoxes.size + targetPage.images.size
            val title = if (targetPage.pdfPageIndex != null) "Slide ${targetPage.pdfPageIndex + 1}" else "Halaman ${targetIdx + 1}"
            val detail = if (count > 0) {
                "$title memiliki $count elemen coretan/teks/gambar."
            } else {
                "$title merupakan halaman PDF asli."
            }
            AlertDialog(
                onDismissRequest = { pendingDeletePageIndex = null },
                containerColor = VelvetColors.BgPanel,
                title = { Text("Hapus $title?", color = Color.White, fontWeight = FontWeight.Bold) },
                text = {
                    Text(
                        text = "$detail\n\nKamu tetap bisa mengetuk 'Urungkan' segera setelah dihapus.",
                        color = VelvetColors.TextSecondary,
                        fontSize = 13.sp,
                    )
                },
                confirmButton = {
                    Button(
                        onClick = {
                            pendingDeletePageIndex = null
                            viewModel.deletePage(targetIdx)
                        },
                        colors = ButtonDefaults.buttonColors(
                            containerColor = VelvetColors.P3RCrimson,
                            contentColor = Color.White,
                        ),
                    ) {
                        Text("Hapus", fontWeight = FontWeight.Bold)
                    }
                },
                dismissButton = {
                    TextButton(onClick = { pendingDeletePageIndex = null }) {
                        Text("Batal", color = VelvetColors.TextSecondary)
                    }
                },
            )
        } else {
            pendingDeletePageIndex = null
        }
    }

    pendingTextCoords?.let { (wx, wy) ->
        InsertTextDialog(
            onDismiss = { pendingTextCoords = null },
            onConfirm = { text, fontSize, isBold ->
                pendingTextCoords = null
                viewModel.insertTextBox(text, wx, wy, fontSize, isBold)
            },
        )
    }

    if (showInsertImageChoice) {
        AlertDialog(
            onDismissRequest = { showInsertImageChoice = false },
            containerColor = VelvetColors.BgPanel,
            title = { Text("Sisipkan Gambar / Foto Papan Tulis", color = Color.White, fontWeight = FontWeight.Bold) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Surface(
                        onClick = {
                            showInsertImageChoice = false
                            val cacheDir = File(context.cacheDir, "camera").apply { mkdirs() }
                            val photoFile = File(cacheDir, "whiteboard_${System.currentTimeMillis()}.jpg")
                            pendingCameraPhotoFile = photoFile
                            val photoUri = FileProvider.getUriForFile(
                                context,
                                "${context.packageName}.fileprovider",
                                photoFile,
                            )
                            cameraLauncher.launch(photoUri)
                        },
                        shape = RoundedCornerShape(12.dp),
                        color = VelvetColors.BgCard,
                        border = BorderStroke(1.dp, VelvetColors.P3RCyan.copy(alpha = 0.6f)),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Row(
                            modifier = Modifier.padding(14.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            Icon(Icons.Default.CameraAlt, null, tint = VelvetColors.P3RCyan)
                            Column {
                                Text("Ambil Foto Papan Tulis (Kamera)", color = Color.White, fontWeight = FontWeight.Bold)
                                Text("Foto langsung dari kamera tablet/HP", color = VelvetColors.TextSecondary, fontSize = 12.sp)
                            }
                        }
                    }

                    Surface(
                        onClick = {
                            showInsertImageChoice = false
                            galleryLauncher.launch("image/*")
                        },
                        shape = RoundedCornerShape(12.dp),
                        color = VelvetColors.BgCard,
                        border = BorderStroke(1.dp, VelvetColors.BorderSubtle),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Row(
                            modifier = Modifier.padding(14.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            Icon(Icons.Default.PhotoLibrary, null, tint = VelvetColors.P3RAqua)
                            Column {
                                Text("Pilih dari Galeri", color = Color.White, fontWeight = FontWeight.Bold)
                                Text("Tempel diagram, screenshot, atau foto materi", color = VelvetColors.TextSecondary, fontSize = 12.sp)
                            }
                        }
                    }
                }
            },
            confirmButton = {},
            dismissButton = {
                TextButton(onClick = { showInsertImageChoice = false }) {
                    Text("Tutup", color = VelvetColors.TextSecondary)
                }
            },
        )
    }

    if (showLassoRecolorDialog) {
        val doc = state.document
        val palette = (state.customFavoriteColors + if (doc?.template?.paperColor?.isDark == true) {
            VelvetColors.InkPresetsDarkPaper
        } else {
            VelvetColors.InkPresetsLightPaper
        }).distinct()
        AlertDialog(
            onDismissRequest = { showLassoRecolorDialog = false },
            containerColor = VelvetColors.BgPanel,
            title = { Text("Ganti Warna Coretan Terpilih", color = Color.White, fontWeight = FontWeight.Bold) },
            text = {
                Row(
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                ) {
                    palette.forEach { argb ->
                        Box(
                            modifier = Modifier
                                .size(38.dp)
                                .clip(CircleShape)
                                .background(Color(argb))
                                .border(2.dp, Color.White, CircleShape)
                                .clickable {
                                    viewModel.recolorLassoSelection(argb)
                                    showLassoRecolorDialog = false
                                },
                        )
                    }
                }
            },
            confirmButton = {},
            dismissButton = {
                TextButton(onClick = { showLassoRecolorDialog = false }) {
                    Text("Batal", color = VelvetColors.TextSecondary)
                }
            },
        )
    }

    if (showDocOptionsDialog && state.document != null) {
        val doc = state.document!!
        DocumentOptionsDialog(
            document = doc,
            onUpdateTemplate = { style, color -> viewModel.updateTemplate(style, color) },
            onToggleMidnightLightExport = viewModel::toggleExportMidnightAsLight,
            onSetInfiniteExportMode = viewModel::setInfiniteExportMode,
            onSaveAndSync = {
                showDocOptionsDialog = false
                viewModel.saveAndExportNow(triggerImmediateDriveSync = true)
            },
            onSharePdf = {
                showDocOptionsDialog = false
                viewModel.saveAndExportNow(triggerImmediateDriveSync = false) { ok ->
                    if (ok) {
                        val pdfFile = viewModel.getExportedPdfFile()
                        if (pdfFile != null && pdfFile.isFile) {
                            val uri = FileProvider.getUriForFile(
                                context,
                                "${context.packageName}.fileprovider",
                                pdfFile,
                            )
                            val share = Intent(Intent.ACTION_SEND).apply {
                                type = "application/pdf"
                                putExtra(Intent.EXTRA_STREAM, uri)
                                putExtra(Intent.EXTRA_SUBJECT, doc.title)
                                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                            }
                            context.startActivity(Intent.createChooser(share, "Bagikan PDF"))
                        }
                    }
                }
            },
            onDismiss = { showDocOptionsDialog = false },
        )
    }
}

@Composable
private fun FloatingEditorToolbar(
    toolState: CanvasToolState,
    quickColors: List<Int>,
    canUndo: Boolean,
    canRedo: Boolean,
    isSaving: Boolean,
    penPopoverOpen: Boolean,
    onBack: () -> Unit,
    onSelectPen: (PenTool) -> Unit,
    onOpenPenSettings: () -> Unit,
    onSelectLasso: () -> Unit,
    onSelectText: () -> Unit,
    onInsertImage: () -> Unit,
    onSelectColor: (Int) -> Unit,
    onUndo: () -> Unit,
    onRedo: () -> Unit,
    onTogglePalmRejection: () -> Unit,
    onToggleAutoShape: () -> Unit,
    onOpenDocOptions: () -> Unit,
    onCollapse: () -> Unit,
) {
    Surface(
        shape = RoundedCornerShape(28.dp),
        color = VelvetColors.BgAbyss.copy(alpha = 0.92f),
        border = BorderStroke(1.dp, VelvetColors.BorderHighlight.copy(alpha = 0.7f)),
        shadowElevation = 8.dp,
    ) {
        Row(
            modifier = Modifier
                .horizontalScroll(rememberScrollState())
                .padding(horizontal = 8.dp, vertical = 5.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(3.dp),
        ) {
            IconButton(onClick = onBack, modifier = Modifier.size(36.dp)) {
                Icon(Icons.AutoMirrored.Filled.ArrowBack, "Kembali & Simpan", tint = Color.White, modifier = Modifier.size(20.dp))
            }

            val isDraw = toolState.interactionMode == CanvasInteractionMode.DRAW
            val isPenActive = isDraw && toolState.penTool in listOf(PenTool.BALLPOINT, PenTool.FOUNTAIN, PenTool.PENCIL)
            ToolbarIconToggle(
                icon = when (toolState.penTool) {
                    PenTool.FOUNTAIN -> Icons.Default.Brush
                    PenTool.PENCIL -> Icons.Default.Create
                    else -> Icons.Default.Edit
                },
                label = "Pena",
                active = isPenActive,
                onClick = {
                    val activePen = if (toolState.penTool in listOf(PenTool.BALLPOINT, PenTool.FOUNTAIN, PenTool.PENCIL)) {
                        toolState.penTool
                    } else PenTool.BALLPOINT
                    onSelectPen(activePen)
                },
            )
            ToolbarIconToggle(
                icon = Icons.Default.Highlight,
                label = "Stabilo",
                active = isDraw && toolState.penTool == PenTool.HIGHLIGHTER,
                onClick = { onSelectPen(PenTool.HIGHLIGHTER) },
            )
            ToolbarIconToggle(
                icon = Icons.Default.CleaningServices,
                label = "Penghapus",
                active = isDraw && toolState.penTool in listOf(PenTool.ERASER_STROKE, PenTool.ERASER_AREA),
                onClick = {
                    val eraser = if (toolState.penTool == PenTool.ERASER_AREA) PenTool.ERASER_AREA else PenTool.ERASER_STROKE
                    onSelectPen(eraser)
                },
            )
            ToolbarIconToggle(
                icon = Icons.Default.Gesture,
                label = "Lasso",
                active = toolState.interactionMode == CanvasInteractionMode.LASSO,
                onClick = onSelectLasso,
            )
            ToolbarIconToggle(
                icon = Icons.Default.TextFields,
                label = "Teks",
                active = toolState.interactionMode == CanvasInteractionMode.TEXT_PLACE,
                onClick = onSelectText,
            )
            ToolbarIconToggle(
                icon = Icons.Default.Image,
                label = "Foto",
                active = false,
                onClick = onInsertImage,
            )

            VerticalPillDivider()

            // Quick Favorite Ink Swatches + Full HSV Color Picker Trigger
            quickColors.forEach { argb ->
                val isSelected = (toolState.colorArgb and 0x00FFFFFF) == (argb and 0x00FFFFFF) &&
                    isDraw && toolState.penTool != PenTool.HIGHLIGHTER
                val swatchScale by animateFloatAsState(if (isSelected) 1.15f else 1.0f, label = "swatchScale")
                Box(
                    modifier = Modifier
                        .padding(horizontal = 2.dp)
                        .size(24.dp)
                        .scale(swatchScale)
                        .clip(CircleShape)
                        .background(Color(argb))
                        .border(
                            width = if (isSelected) 2.5.dp else 1.dp,
                            color = if (isSelected) VelvetColors.P3RCyan else Color.White.copy(alpha = 0.55f),
                            shape = CircleShape,
                        )
                        .clickable { onSelectColor(argb) },
                )
            }
            ToolbarIconToggle(
                icon = Icons.Default.Palette,
                label = "Color Picker & Pena",
                active = penPopoverOpen,
                onClick = onOpenPenSettings,
            )

            VerticalPillDivider()

            IconButton(onClick = onUndo, enabled = canUndo, modifier = Modifier.size(34.dp)) {
                Icon(
                    Icons.AutoMirrored.Filled.Undo,
                    "Undo",
                    tint = if (canUndo) Color.White else VelvetColors.TextMuted,
                    modifier = Modifier.size(19.dp),
                )
            }
            IconButton(onClick = onRedo, enabled = canRedo, modifier = Modifier.size(34.dp)) {
                Icon(
                    Icons.AutoMirrored.Filled.Redo,
                    "Redo",
                    tint = if (canRedo) Color.White else VelvetColors.TextMuted,
                    modifier = Modifier.size(19.dp),
                )
            }

            VerticalPillDivider()

            ToolbarIconToggle(
                icon = if (toolState.stylusOnlyDraw) Icons.Default.Draw else Icons.Default.TouchApp,
                label = if (toolState.stylusOnlyDraw) "Stylus Only" else "Touch+Stylus",
                active = toolState.stylusOnlyDraw,
                onClick = onTogglePalmRejection,
            )
            ToolbarIconToggle(
                icon = Icons.Default.AutoFixHigh,
                label = "Auto-Shape",
                active = toolState.autoShapeHoldToSnap,
                onClick = onToggleAutoShape,
            )

            IconButton(onClick = onOpenDocOptions, modifier = Modifier.size(34.dp)) {
                if (isSaving) {
                    CircularProgressIndicator(
                        color = VelvetColors.P3RCyan,
                        strokeWidth = 2.dp,
                        modifier = Modifier.size(16.dp),
                    )
                } else {
                    Icon(Icons.Default.MoreVert, "Template & Sync", tint = Color.White, modifier = Modifier.size(19.dp))
                }
            }
            IconButton(onClick = onCollapse, modifier = Modifier.size(32.dp)) {
                Icon(Icons.Default.ExpandLess, "Sembunyikan Toolbar", tint = VelvetColors.TextSecondary, modifier = Modifier.size(19.dp))
            }
        }
    }
}

@Composable
private fun ToolbarIconToggle(
    icon: ImageVector,
    label: String,
    active: Boolean,
    onClick: () -> Unit,
) {
    val bg by animateColorAsState(
        targetValue = if (active) VelvetColors.P3RCyan else Color.Transparent,
        animationSpec = tween(140),
        label = "toolBg",
    )
    val tint by animateColorAsState(
        targetValue = if (active) VelvetColors.P3RNavy else Color.White,
        animationSpec = tween(140),
        label = "toolTint",
    )
    val scale by animateFloatAsState(
        targetValue = if (active) 1.06f else 1.0f,
        animationSpec = spring(dampingRatio = Spring.DampingRatioMediumBouncy, stiffness = Spring.StiffnessMedium),
        label = "toolScale",
    )
    Surface(
        onClick = onClick,
        shape = CircleShape,
        color = bg,
        modifier = Modifier.size(36.dp).scale(scale),
    ) {
        Box(contentAlignment = Alignment.Center) {
            Icon(
                imageVector = icon,
                contentDescription = label,
                tint = tint,
                modifier = Modifier.size(19.dp),
            )
        }
    }
}

@Composable
private fun VerticalPillDivider() {
    Box(
        modifier = Modifier
            .padding(horizontal = 4.dp)
            .width(1.dp)
            .height(22.dp)
            .background(VelvetColors.BorderSubtle),
    )
}

@Composable
private fun PenAndColorPopover(
    toolState: CanvasToolState,
    isDarkPaper: Boolean,
    customFavorites: List<Int>,
    onSelectTool: (PenTool) -> Unit,
    onSelectColor: (Int) -> Unit,
    onWidthChange: (Float) -> Unit,
    onOpacityChange: (Float) -> Unit,
    onStabilizerChange: (Float) -> Unit,
    onPinFavoriteColor: (Int) -> Unit,
    onRemoveFavoriteColor: (Int) -> Unit,
    onToggleHighlighterStraight: () -> Unit,
    onDismiss: () -> Unit,
) {
    Surface(
        shape = RoundedCornerShape(20.dp),
        color = VelvetColors.BgPanel.copy(alpha = 0.97f),
        border = BorderStroke(1.dp, VelvetColors.P3RCyan.copy(alpha = 0.72f)),
        shadowElevation = 12.dp,
        modifier = Modifier.widthIn(max = 520.dp).fillMaxWidth(0.94f),
    ) {
        Column(
            modifier = Modifier
                .verticalScroll(rememberScrollState())
                .padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            // 1. 5 Pen & 2 Eraser Tool Chips
            Row(
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                modifier = Modifier.horizontalScroll(rememberScrollState()),
            ) {
                PenTool.entries.forEach { t ->
                    FilterChip(
                        selected = toolState.penTool == t,
                        onClick = { onSelectTool(t) },
                        label = { Text(t.label, fontSize = 12.sp) },
                    )
                }
            }

            // 2. Stroke / Eraser Width Slider
            val (sliderVal, sliderRange, unitLabel) = when (toolState.penTool) {
                PenTool.HIGHLIGHTER -> Triple(toolState.highlighterWidth, 6f..42f, "Lebar Stabilo")
                PenTool.ERASER_STROKE, PenTool.ERASER_AREA -> Triple(toolState.eraserRadius, 6f..48f, "Ukuran Penghapus")
                else -> Triple(toolState.strokeWidth, 1.0f..14.0f, "Ketebalan Pena")
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    text = "$unitLabel: ${"%.1f".format(sliderVal)}pt",
                    color = VelvetColors.TextSecondary,
                    fontSize = 12.sp,
                    modifier = Modifier.width(142.dp),
                )
                Slider(
                    value = sliderVal,
                    onValueChange = onWidthChange,
                    valueRange = sliderRange,
                    colors = SliderDefaults.colors(
                        thumbColor = VelvetColors.P3RCyan,
                        activeTrackColor = VelvetColors.P3RCyan,
                    ),
                    modifier = Modifier.weight(1f).height(28.dp),
                )
            }

            // 2b. Pen Stabilizer Slider (0% = Off .. 100% = Smooth Calligraphy)
            if (toolState.penTool != PenTool.ERASER_STROKE && toolState.penTool != PenTool.ERASER_AREA) {
                val stabPct = (toolState.stabilizerLevel * 100f).toInt()
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        text = if (stabPct == 0) "Stabilizer: Mati" else "Stabilizer: $stabPct%",
                        color = VelvetColors.TextSecondary,
                        fontSize = 12.sp,
                        modifier = Modifier.width(142.dp),
                    )
                    Slider(
                        value = toolState.stabilizerLevel,
                        onValueChange = onStabilizerChange,
                        valueRange = 0f..1f,
                        colors = SliderDefaults.colors(
                            thumbColor = VelvetColors.P3RAqua,
                            activeTrackColor = VelvetColors.P3RAqua,
                        ),
                        modifier = Modifier.weight(1f).height(28.dp),
                    )
                }
            }

            // 3. Full Interactive HSV Color Picker (for all Ink & Highlighter tools)
            if (toolState.penTool != PenTool.ERASER_STROKE && toolState.penTool != PenTool.ERASER_AREA) {
                val presets = when {
                    toolState.penTool == PenTool.HIGHLIGHTER -> VelvetColors.HighlighterPresets
                    isDarkPaper -> VelvetColors.InkPresetsDarkPaper
                    else -> VelvetColors.InkPresetsLightPaper
                }
                val isHl = toolState.penTool == PenTool.HIGHLIGHTER
                HsvPenColorPicker(
                    selectedColorArgb = toolState.colorArgb,
                    opacity = if (isHl) toolState.highlighterOpacity else toolState.inkOpacity,
                    opacityRange = if (isHl) 0.14f..0.70f else 0.20f..1.0f,
                    presetColors = presets,
                    customFavorites = customFavorites,
                    onColorSelected = onSelectColor,
                    onOpacityChanged = onOpacityChange,
                    onPinFavoriteColor = onPinFavoriteColor,
                    onRemoveFavoriteColor = onRemoveFavoriteColor,
                )
            }

            if (toolState.penTool == PenTool.HIGHLIGHTER) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text(
                        text = "Auto-Luruskan Garis Stabilo (untuk PDF)",
                        color = VelvetColors.TextPrimary,
                        fontSize = 12.5.sp,
                    )
                    Switch(
                        checked = toolState.highlighterAutoStraight,
                        onCheckedChange = { onToggleHighlighterStraight() },
                    )
                }
            }

            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                TextButton(onClick = onDismiss) {
                    Text("Selesai", color = VelvetColors.P3RCyan, fontWeight = FontWeight.Bold)
                }
            }
        }
    }
}

@Composable
private fun InsertTextDialog(
    onDismiss: () -> Unit,
    onConfirm: (text: String, fontSizeSp: Float, isBold: Boolean) -> Unit,
) {
    var text by remember { mutableStateOf("") }
    var fontSize by remember { mutableFloatStateOf(16f) }
    var isBold by remember { mutableStateOf(false) }

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = VelvetColors.BgPanel,
        title = { Text("Sisipkan Kotak Teks", color = Color.White, fontWeight = FontWeight.Bold) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedTextField(
                    value = text,
                    onValueChange = { text = it },
                    placeholder = { Text("Ketik judul, rumus, atau catatan...") },
                    minLines = 2,
                    maxLines = 6,
                    modifier = Modifier.fillMaxWidth(),
                )
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Ukuran: ${fontSize.toInt()}pt", color = VelvetColors.TextSecondary, fontSize = 12.sp)
                    Spacer(Modifier.width(10.dp))
                    Slider(
                        value = fontSize,
                        onValueChange = { fontSize = it },
                        valueRange = 11f..36f,
                        modifier = Modifier.weight(1f),
                    )
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(checked = isBold, onCheckedChange = { isBold = it })
                    Text("Cetak Tebal (Bold)", color = VelvetColors.TextPrimary, fontSize = 13.sp)
                }
            }
        },
        confirmButton = {
            Button(
                onClick = { onConfirm(text, fontSize, isBold) },
                enabled = text.isNotBlank(),
                colors = ButtonDefaults.buttonColors(
                    containerColor = VelvetColors.P3RCyan,
                    contentColor = VelvetColors.P3RNavy,
                ),
            ) {
                Text("Tempel", fontWeight = FontWeight.Bold)
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Batal", color = VelvetColors.TextSecondary)
            }
        },
    )
}

@Composable
private fun DocumentOptionsDialog(
    document: com.velvetstorage.notes.data.model.NoteDocument,
    onUpdateTemplate: (PaperTemplate?, PaperColor?) -> Unit,
    onToggleMidnightLightExport: () -> Unit,
    onSetInfiniteExportMode: (InfiniteExportMode) -> Unit,
    onSaveAndSync: () -> Unit,
    onSharePdf: () -> Unit,
    onDismiss: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = VelvetColors.BgPanel,
        title = {
            Column {
                Text(document.title, color = Color.White, fontWeight = FontWeight.ExtraBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(document.linkedPdfRelPath, color = VelvetColors.TextSecondary, fontSize = 11.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                if (document.mode != PageMode.PDF_ANNOTATION) {
                    Text("Template Kertas", color = VelvetColors.TextSecondary, fontWeight = FontWeight.Bold, fontSize = 12.sp)
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                    ) {
                        PaperTemplate.entries.forEach { tpl ->
                            FilterChip(
                                selected = document.template.style == tpl,
                                onClick = { onUpdateTemplate(tpl, null) },
                                label = { Text(tpl.label, fontSize = 11.5.sp) },
                            )
                        }
                    }

                    Text("Warna Kertas", color = VelvetColors.TextSecondary, fontWeight = FontWeight.Bold, fontSize = 12.sp)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        PaperColor.entries.forEach { pc ->
                            val active = document.template.paperColor == pc
                            Surface(
                                onClick = { onUpdateTemplate(null, pc) },
                                shape = RoundedCornerShape(10.dp),
                                color = Color(pc.bgArgb),
                                border = BorderStroke(
                                    width = if (active) 2.5.dp else 1.dp,
                                    color = if (active) VelvetColors.P3RCyan else VelvetColors.BorderSubtle,
                                ),
                                modifier = Modifier.weight(1f),
                            ) {
                                Text(
                                    text = pc.label,
                                    color = Color(pc.defaultInkArgb),
                                    fontSize = 11.sp,
                                    fontWeight = FontWeight.Bold,
                                    modifier = Modifier.padding(8.dp),
                                )
                            }
                        }
                    }

                    if (document.template.paperColor.isDark) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Text(
                                text = "Ekspor PDF Midnight ke Kertas Putih",
                                color = VelvetColors.TextPrimary,
                                fontSize = 12.5.sp,
                                modifier = Modifier.weight(1f),
                            )
                            Switch(
                                checked = document.exportMidnightAsLight,
                                onCheckedChange = { onToggleMidnightLightExport() },
                            )
                        }
                    }
                }

                if (document.mode == PageMode.INFINITE) {
                    Text("Ekspor PDF Kanvas Bebas", color = VelvetColors.TextSecondary, fontWeight = FontWeight.Bold, fontSize = 12.sp)
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        InfiniteExportMode.entries.forEach { m ->
                            FilterChip(
                                selected = document.infiniteExportMode == m,
                                onClick = { onSetInfiniteExportMode(m) },
                                label = { Text(m.label, fontSize = 11.sp) },
                            )
                        }
                    }
                }

                HorizontalDivider(color = VelvetColors.BorderSubtle)

                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                    Button(
                        onClick = onSaveAndSync,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = VelvetColors.P3RCyan,
                            contentColor = VelvetColors.P3RNavy,
                        ),
                        modifier = Modifier.weight(1f),
                    ) {
                        Icon(Icons.Default.Sync, null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Simpan & Sync", fontWeight = FontWeight.Bold, fontSize = 12.5.sp)
                    }
                    Button(
                        onClick = onSharePdf,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = VelvetColors.BgSurface,
                            contentColor = Color.White,
                        ),
                        modifier = Modifier.weight(1f),
                    ) {
                        Icon(Icons.Default.Share, null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Bagikan PDF", fontWeight = FontWeight.Bold, fontSize = 12.5.sp)
                    }
                }
            }
        },
        confirmButton = {},
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Tutup", color = VelvetColors.TextSecondary)
            }
        },
    )
}
