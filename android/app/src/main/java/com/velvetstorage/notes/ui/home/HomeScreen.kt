package com.velvetstorage.notes.ui.home

import android.content.Intent
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.itemsIndexed
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.CloudDone
import androidx.compose.material.icons.filled.CloudOff
import androidx.compose.material.icons.filled.CloudQueue
import androidx.compose.material.icons.filled.CloudUpload
import androidx.compose.material.icons.filled.CreateNewFolder
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.DriveFileRenameOutline
import androidx.compose.material.icons.filled.EditNote
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.PictureAsPdf
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Share
import androidx.compose.material.icons.filled.Sync
import androidx.compose.material.icons.filled.UploadFile
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberDrawerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.FileProvider
import com.velvetstorage.notes.VelvetNotesApplication
import com.velvetstorage.notes.data.db.NoteEntity
import com.velvetstorage.notes.data.db.SyncStatus
import com.velvetstorage.notes.data.model.AcademicFolderHelper
import com.velvetstorage.notes.data.model.PageMode
import com.velvetstorage.notes.data.model.PageSizePreset
import com.velvetstorage.notes.data.model.PageTemplateConfig
import com.velvetstorage.notes.data.model.PaperColor
import com.velvetstorage.notes.data.model.PaperTemplate
import com.velvetstorage.notes.ui.theme.VelvetColors
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

@Composable
fun HomeScreen(
    viewModel: HomeViewModel,
    onOpenNote: (noteId: String) -> Unit,
    onOpenSettings: () -> Unit,
) {
    val state by viewModel.uiState.collectAsState()
    val context = LocalContext.current
    val app = context.applicationContext as VelvetNotesApplication
    val scope = rememberCoroutineScope()
    val snackbarHostState = remember { SnackbarHostState() }
    val drawerState = rememberDrawerState(DrawerValue.Closed)

    var showNewNoteDialog by remember { mutableStateOf(false) }
    var renameTarget by remember { mutableStateOf<NoteEntity?>(null) }
    var deleteTarget by remember { mutableStateOf<NoteEntity?>(null) }
    var pendingImportFolder by remember { mutableStateOf("Velvet Notes") }

    val pdfPickerLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenDocument(),
    ) { uri: Uri? ->
        if (uri != null) {
            viewModel.importLecturePdf(
                contentResolver = context.contentResolver,
                uri = uri,
                folderRelPath = pendingImportFolder,
                onImported = { noteId -> onOpenNote(noteId) },
            )
        }
    }

    LaunchedEffect(state.statusBanner) {
        val msg = state.statusBanner
        if (!msg.isNullOrBlank()) {
            snackbarHostState.showSnackbar(msg)
            viewModel.clearStatusBanner()
        }
    }

    val activeFolderSuggestion = remember(state.destination, state.existingFolders, state.driveBrowser.currentRelPath) {
        when (val d = state.destination) {
            is NavDestination.Course -> {
                val semSlug = d.semesterLabel.replace(' ', '_')
                if (semSlug.isBlank()) d.courseName else "$semSlug/${d.courseName}"
            }
            NavDestination.GoogleDrive -> {
                state.driveBrowser.currentRelPath.ifBlank {
                    state.existingFolders.firstOrNull() ?: "Velvet Notes"
                }
            }
            else -> state.existingFolders.firstOrNull() ?: "Velvet Notes"
        }
    }

    BoxWithConstraints(
        modifier = Modifier
            .fillMaxSize()
            .background(VelvetColors.BgAbyss),
    ) {
        val isTablet = maxWidth >= 720.dp

        val mainContent: @Composable () -> Unit = {
            Scaffold(
                containerColor = VelvetColors.BgAbyss,
                snackbarHost = { SnackbarHost(snackbarHostState) },
                floatingActionButton = {
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Surface(
                            onClick = {
                                pendingImportFolder = activeFolderSuggestion
                                pdfPickerLauncher.launch(arrayOf("application/pdf"))
                            },
                            shape = RoundedCornerShape(16.dp),
                            color = VelvetColors.BgCard,
                            border = BorderStroke(1.dp, VelvetColors.BorderHighlight),
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 16.dp, vertical = 14.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                Icon(
                                    imageVector = Icons.Default.UploadFile,
                                    contentDescription = "Import PDF",
                                    tint = VelvetColors.P3RAqua,
                                )
                                Text(
                                    text = "Import PDF",
                                    color = VelvetColors.TextPrimary,
                                    fontWeight = FontWeight.SemiBold,
                                    fontSize = 14.sp,
                                )
                            }
                        }
                        ExtendedFloatingActionButton(
                            onClick = { showNewNoteDialog = true },
                            containerColor = VelvetColors.P3RCyan,
                            contentColor = VelvetColors.P3RNavy,
                            icon = { Icon(Icons.Default.Add, contentDescription = null) },
                            text = { Text("Catatan Baru", fontWeight = FontWeight.ExtraBold) },
                        )
                    }
                },
            ) { innerPadding ->
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(innerPadding),
                ) {
                    HomeTopBar(
                        isTablet = isTablet,
                        searchQuery = state.searchQuery,
                        onSearchChange = viewModel::updateSearchQuery,
                        onOpenMenu = { scope.launch { drawerState.open() } },
                        isDriveConfigured = state.settings.isDriveConfigured,
                        isSyncing = state.isSyncing,
                        pendingCount = state.pendingSyncCount,
                        onSyncClick = {
                            if (state.settings.isDriveConfigured) {
                                viewModel.triggerSyncNow()
                            } else {
                                onOpenSettings()
                            }
                        },
                        onSettingsClick = onOpenSettings,
                    )

                    SectionHeaderStrip(
                        destination = state.destination,
                        totalShown = if (state.destination == NavDestination.GoogleDrive) {
                            state.driveBrowser.items.size
                        } else {
                            state.visibleNotes.size
                        },
                        driveFolderName = state.settings.driveFolderName,
                    )

                    AnimatedContent(
                        targetState = state.destination == NavDestination.GoogleDrive,
                        transitionSpec = {
                            val slideSpec = spring<androidx.compose.ui.unit.IntOffset>(
                                dampingRatio = 0.88f,
                                stiffness = 440f,
                            )
                            (slideInHorizontally(initialOffsetX = { if (targetState) it / 8 else -it / 8 }, animationSpec = slideSpec) +
                                fadeIn(tween(200))) togetherWith
                                (slideOutHorizontally(targetOffsetX = { if (targetState) -it / 10 else it / 10 }, animationSpec = slideSpec) +
                                    fadeOut(tween(140)))
                        },
                        modifier = Modifier.weight(1f),
                        label = "homeContentSwitch",
                    ) { isDriveTab ->
                        if (isDriveTab) {
                            GoogleDriveBrowserTab(
                                isSignedIn = state.settings.isSignedIn,
                                driveFolderName = state.settings.driveFolderName,
                                searchQuery = state.searchQuery,
                                browserState = state.driveBrowser,
                                localPdfRelPaths = state.localPdfRelPaths,
                                onConnectDrive = onOpenSettings,
                                onNavigateUp = viewModel::navigateDriveUp,
                                onNavigateBreadcrumb = viewModel::navigateDriveBreadcrumb,
                                onRefresh = viewModel::refreshDriveFolder,
                                onToggleHiddenVelvet = viewModel::toggleShowHiddenVelvet,
                                onCreateSubfolder = viewModel::createDriveSubfolder,
                                onOpenSubfolder = viewModel::openDriveSubfolder,
                                onOpenPdfOrDoc = { item ->
                                    viewModel.openDrivePdfInAnnotator(item) { noteId ->
                                        onOpenNote(noteId)
                                    }
                                },
                                onOpenOtherFile = { item ->
                                    viewModel.downloadDriveNonPdfForExternalOpen(item) { file, mime ->
                                        runCatching {
                                            val uri = FileProvider.getUriForFile(
                                                context,
                                                "${context.packageName}.fileprovider",
                                                file,
                                            )
                                            val viewIntent = Intent(Intent.ACTION_VIEW).apply {
                                                setDataAndType(uri, mime)
                                                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                                            }
                                            context.startActivity(
                                                Intent.createChooser(viewIntent, "Buka ${item.name}")
                                            )
                                        }.onFailure {
                                            scope.launch {
                                                snackbarHostState.showSnackbar("Tidak ada aplikasi untuk membuka ${item.name}.")
                                            }
                                        }
                                    }
                                },
                            )
                        } else if (state.visibleNotes.isEmpty()) {
                            EmptyNotesState(
                                hasSearchQuery = state.searchQuery.isNotBlank(),
                                isDriveConfigured = state.settings.isDriveConfigured,
                                onCreateNote = { showNewNoteDialog = true },
                                onImportPdf = {
                                    pendingImportFolder = activeFolderSuggestion
                                    pdfPickerLauncher.launch(arrayOf("application/pdf"))
                                },
                                onConnectDrive = onOpenSettings,
                            )
                        } else {
                            LazyVerticalGrid(
                                columns = GridCells.Adaptive(minSize = if (isTablet) 240.dp else 168.dp),
                                contentPadding = PaddingValues(
                                    start = 20.dp,
                                    end = 20.dp,
                                    top = 8.dp,
                                    bottom = 96.dp,
                                ),
                                horizontalArrangement = Arrangement.spacedBy(14.dp),
                                verticalArrangement = Arrangement.spacedBy(14.dp),
                                modifier = Modifier.fillMaxSize(),
                            ) {
                                itemsIndexed(state.visibleNotes, key = { _, n -> n.noteId }) { idx, note ->
                                    Box(modifier = Modifier.animateItem()) {
                                        NoteGridCard(
                                            note = note,
                                            staggerIndex = idx,
                                            destinationKey = state.destination,
                                            onClick = { onOpenNote(note.noteId) },
                                            onRenameMove = { renameTarget = note },
                                            onSharePdf = {
                                                val pdfFile = app.noteRepository.getLocalPdfFile(note)
                                                if (pdfFile.isFile) {
                                                    val uri = FileProvider.getUriForFile(
                                                        context,
                                                        "${context.packageName}.fileprovider",
                                                        pdfFile,
                                                    )
                                                    val shareIntent = Intent(Intent.ACTION_SEND).apply {
                                                        type = "application/pdf"
                                                        putExtra(Intent.EXTRA_STREAM, uri)
                                                        putExtra(Intent.EXTRA_SUBJECT, note.title)
                                                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                                                    }
                                                    context.startActivity(
                                                        Intent.createChooser(shareIntent, "Bagikan PDF Catatan")
                                                    )
                                                }
                                            },
                                            onDelete = { deleteTarget = note },
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        if (isTablet) {
            Row(modifier = Modifier.fillMaxSize()) {
                CourseNavigationSidebar(
                    state = state,
                    onSelect = viewModel::selectDestination,
                    modifier = Modifier
                        .width(256.dp)
                        .fillMaxHeight(),
                )
                Box(modifier = Modifier.weight(1f).fillMaxHeight()) {
                    mainContent()
                }
            }
        } else {
            ModalNavigationDrawer(
                drawerState = drawerState,
                drawerContent = {
                    ModalDrawerSheet(
                        drawerContainerColor = VelvetColors.BgRail,
                        modifier = Modifier.width(284.dp),
                    ) {
                        CourseNavigationSidebar(
                            state = state,
                            onSelect = { dest ->
                                viewModel.selectDestination(dest)
                                scope.launch { drawerState.close() }
                            },
                            modifier = Modifier.fillMaxSize(),
                        )
                    }
                },
                content = mainContent,
            )
        }
    }

    if (showNewNoteDialog) {
        NewNoteDialog(
            initialFolder = activeFolderSuggestion,
            existingFolders = state.existingFolders,
            defaultMode = state.settings.defaultPageMode,
            defaultSize = state.settings.defaultPageSize,
            defaultTemplate = state.settings.defaultTemplate,
            defaultPaperColor = state.settings.defaultPaperColor,
            onDismiss = { showNewNoteDialog = false },
            onCreate = { title, folder, mode, pageSize, template ->
                showNewNoteDialog = false
                viewModel.createNewNote(
                    title = title,
                    folderRelPath = folder,
                    mode = mode,
                    pageSizePreset = pageSize,
                    template = template,
                    onCreated = { noteId -> onOpenNote(noteId) },
                )
            },
        )
    }

    renameTarget?.let { target ->
        RenameMoveDialog(
            note = target,
            existingFolders = state.existingFolders,
            onDismiss = { renameTarget = null },
            onConfirm = { newTitle, newFolder ->
                renameTarget = null
                viewModel.renameOrMoveNote(target.noteId, newTitle, newFolder)
            },
        )
    }

    deleteTarget?.let { target ->
        AlertDialog(
            onDismissRequest = { deleteTarget = null },
            containerColor = VelvetColors.BgPanel,
            title = { Text("Hapus Catatan?", color = VelvetColors.TextPrimary) },
            text = {
                Text(
                    "\"${target.title}\" akan dihapus dari penyimpanan lokal perangkat ini.",
                    color = VelvetColors.TextSecondary,
                )
            },
            confirmButton = {
                Button(
                    onClick = {
                        deleteTarget = null
                        viewModel.deleteNote(target.noteId)
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = VelvetColors.P3RCrimson),
                ) {
                    Text("Hapus", color = Color.White)
                }
            },
            dismissButton = {
                TextButton(onClick = { deleteTarget = null }) {
                    Text("Batal", color = VelvetColors.TextSecondary)
                }
            },
        )
    }
}

@Composable
private fun CourseNavigationSidebar(
    state: HomeUiState,
    onSelect: (NavDestination) -> Unit,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier = modifier
            .background(
                Brush.verticalGradient(
                    colors = listOf(VelvetColors.BgRail, VelvetColors.BgAbyss),
                )
            )
            .border(width = 1.dp, color = VelvetColors.BorderSubtle),
    ) {
        // Expressive P3R stylized brand header with animated oceanic diagonal shard
        val infiniteTransition = rememberInfiniteTransition(label = "p3rHeaderShimmer")
        val shardShift by infiniteTransition.animateFloat(
            initialValue = -0.06f,
            targetValue = 0.08f,
            animationSpec = infiniteRepeatable(
                animation = tween(durationMillis = 4200, easing = LinearEasing),
                repeatMode = RepeatMode.Reverse,
            ),
            label = "shardShift",
        )
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(82.dp)
                .background(VelvetColors.BgPanel),
        ) {
            Canvas(modifier = Modifier.fillMaxSize()) {
                val shiftPx = size.width * shardShift
                val shard = Path().apply {
                    moveTo(size.width * 0.64f + shiftPx, 0f)
                    lineTo(size.width, 0f)
                    lineTo(size.width, size.height)
                    lineTo(size.width * 0.48f + shiftPx, size.height)
                    close()
                }
                drawPath(shard, color = VelvetColors.P3RCerulean.copy(alpha = 0.32f))
                val accentRibbon = Path().apply {
                    moveTo(size.width * 0.62f + shiftPx, 0f)
                    lineTo(size.width * 0.655f + shiftPx, 0f)
                    lineTo(size.width * 0.495f + shiftPx, size.height)
                    lineTo(size.width * 0.46f + shiftPx, size.height)
                    close()
                }
                drawPath(accentRibbon, color = VelvetColors.P3RCyan.copy(alpha = 0.35f))
                drawLine(
                    color = VelvetColors.P3RCyan,
                    start = Offset(0f, size.height - 2f),
                    end = Offset(size.width, size.height - 2f),
                    strokeWidth = 3f,
                )
            }
            Column(
                modifier = Modifier
                    .align(Alignment.CenterStart)
                    .padding(horizontal = 18.dp),
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        text = "VELVET",
                        color = Color.White,
                        fontWeight = FontWeight.Black,
                        fontSize = 20.sp,
                        letterSpacing = 1.4.sp,
                    )
                    Spacer(Modifier.width(6.dp))
                    Surface(
                        color = VelvetColors.P3RCyan,
                        shape = RoundedCornerShape(4.dp),
                    ) {
                        Text(
                            text = "NOTES",
                            color = VelvetColors.P3RNavy,
                            fontWeight = FontWeight.ExtraBold,
                            fontSize = 11.sp,
                            modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
                        )
                    }
                }
                Text(
                    text = "Handwriting & PDF Companion",
                    color = VelvetColors.TextSecondary,
                    fontSize = 11.sp,
                )
            }
        }

        LazyColumn(
            modifier = Modifier.weight(1f),
            contentPadding = PaddingValues(12.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            item {
                SidebarNavItem(
                    label = "Beranda",
                    icon = Icons.Default.Home,
                    count = null,
                    selected = state.destination == NavDestination.Home,
                    onClick = { onSelect(NavDestination.Home) },
                )
                SidebarNavItem(
                    label = "Semua Catatan & PDF",
                    icon = Icons.Default.Description,
                    count = state.allNotesCount,
                    selected = state.destination == NavDestination.AllNotes,
                    onClick = { onSelect(NavDestination.AllNotes) },
                )
                SidebarNavItem(
                    label = "PDF Materi Dosen",
                    icon = Icons.Default.PictureAsPdf,
                    count = state.lecturePdfCount,
                    selected = state.destination == NavDestination.LecturePdfs,
                    onClick = { onSelect(NavDestination.LecturePdfs) },
                )
                SidebarNavItem(
                    label = "Google Drive",
                    icon = Icons.Default.CloudQueue,
                    count = null,
                    selected = state.destination == NavDestination.GoogleDrive,
                    onClick = { onSelect(NavDestination.GoogleDrive) },
                )
            }

            item {
                Spacer(Modifier.height(10.dp))
                Text(
                    text = "MATA KULIAH (DRIVE)",
                    color = VelvetColors.TextMuted,
                    fontWeight = FontWeight.Bold,
                    fontSize = 11.sp,
                    letterSpacing = 1.1.sp,
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                )
            }

            if (state.semesterGroups.isEmpty()) {
                item {
                    Text(
                        text = "Folder Semester & Matkul akan terdeteksi otomatis saat kamu membuat catatan atau sync Google Drive.",
                        color = VelvetColors.TextMuted,
                        fontSize = 12.sp,
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                    )
                }
            } else {
                state.semesterGroups.forEach { sem ->
                    item(key = "sem_${sem.semesterNum}_${sem.semesterLabel}") {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.padding(start = 8.dp, top = 8.dp, bottom = 4.dp),
                        ) {
                            Surface(
                                color = VelvetColors.BgSurface,
                                shape = RoundedCornerShape(4.dp),
                                border = BorderStroke(1.dp, VelvetColors.P3RCyan.copy(alpha = 0.45f)),
                            ) {
                                Text(
                                    text = sem.roman,
                                    color = VelvetColors.P3RCyan,
                                    fontWeight = FontWeight.Black,
                                    fontSize = 10.sp,
                                    modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
                                )
                            }
                            Spacer(Modifier.width(8.dp))
                            Text(
                                text = sem.semesterLabel,
                                color = VelvetColors.TextSecondary,
                                fontWeight = FontWeight.Bold,
                                fontSize = 12.sp,
                            )
                        }
                    }
                    items(
                        items = sem.courses,
                        key = { "course_${it.semesterLabel}_${it.courseName}" },
                    ) { course ->
                        val dest = NavDestination.Course(course.semesterLabel, course.courseName)
                        SidebarNavItem(
                            label = course.courseName,
                            icon = Icons.Default.Folder,
                            count = course.count,
                            selected = state.destination == dest,
                            indented = true,
                            onClick = { onSelect(dest) },
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun SidebarNavItem(
    label: String,
    icon: ImageVector,
    count: Int?,
    selected: Boolean,
    indented: Boolean = false,
    onClick: () -> Unit,
) {
    val bg by animateColorAsState(
        targetValue = if (selected) VelvetColors.BgSelected else Color.Transparent,
        animationSpec = tween(180),
        label = "navBg",
    )
    val iconTint by animateColorAsState(
        targetValue = if (selected) VelvetColors.P3RCyan else VelvetColors.TextSecondary,
        animationSpec = tween(180),
        label = "navTint",
    )
    val slideOffset by animateFloatAsState(
        targetValue = if (selected) 4f else 0f,
        animationSpec = spring(dampingRatio = Spring.DampingRatioMediumBouncy, stiffness = Spring.StiffnessMedium),
        label = "navSlide",
    )
    val border = if (selected) BorderStroke(1.dp, VelvetColors.P3RCyan) else null
    Surface(
        onClick = onClick,
        color = bg,
        border = border,
        shape = RoundedCornerShape(10.dp),
        modifier = Modifier
            .fillMaxWidth()
            .padding(start = if (indented) 10.dp else 0.dp)
            .graphicsLayer { translationX = slideOffset },
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (selected) {
                Box(
                    modifier = Modifier
                        .width(3.dp)
                        .height(16.dp)
                        .clip(RoundedCornerShape(2.dp))
                        .background(VelvetColors.P3RCrimson),
                )
                Spacer(Modifier.width(8.dp))
            }
            Icon(
                imageVector = icon,
                contentDescription = null,
                tint = iconTint,
                modifier = Modifier.size(18.dp),
            )
            Spacer(Modifier.width(10.dp))
            Text(
                text = label,
                color = if (selected) Color.White else VelvetColors.TextPrimary,
                fontWeight = if (selected) FontWeight.Bold else FontWeight.Medium,
                fontSize = 13.5.sp,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            if (count != null && count > 0) {
                Text(
                    text = count.toString(),
                    color = if (selected) VelvetColors.P3RIce else VelvetColors.TextMuted,
                    fontSize = 11.5.sp,
                    fontWeight = FontWeight.Bold,
                )
            }
        }
    }
}

@Composable
private fun HomeTopBar(
    isTablet: Boolean,
    searchQuery: String,
    onSearchChange: (String) -> Unit,
    onOpenMenu: () -> Unit,
    isDriveConfigured: Boolean,
    isSyncing: Boolean,
    pendingCount: Int,
    onSyncClick: () -> Unit,
    onSettingsClick: () -> Unit,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .background(VelvetColors.BgPanel)
            .padding(horizontal = 16.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        if (!isTablet) {
            IconButton(onClick = onOpenMenu) {
                Icon(Icons.Default.Menu, contentDescription = "Menu", tint = VelvetColors.TextPrimary)
            }
        }

        OutlinedTextField(
            value = searchQuery,
            onValueChange = onSearchChange,
            placeholder = {
                Text("Cari catatan, PDF, atau mata kuliah...", color = VelvetColors.TextMuted, fontSize = 13.5.sp)
            },
            leadingIcon = {
                Icon(Icons.Default.Search, contentDescription = null, tint = VelvetColors.P3RCyan)
            },
            singleLine = true,
            shape = RoundedCornerShape(14.dp),
            colors = OutlinedTextFieldDefaults.colors(
                focusedContainerColor = VelvetColors.BgAbyss,
                unfocusedContainerColor = VelvetColors.BgAbyss,
                focusedBorderColor = VelvetColors.P3RCyan,
                unfocusedBorderColor = VelvetColors.BorderSubtle,
                focusedTextColor = VelvetColors.TextPrimary,
                unfocusedTextColor = VelvetColors.TextPrimary,
            ),
            modifier = Modifier.weight(1f),
        )

        // Drive Sync Status Pill
        val syncBg = when {
            !isDriveConfigured -> VelvetColors.BgCard
            isSyncing -> VelvetColors.BgSurface
            pendingCount > 0 -> VelvetColors.AmberBg
            else -> VelvetColors.MintBg
        }
        val syncTint = when {
            !isDriveConfigured -> VelvetColors.P3RCyan
            isSyncing -> VelvetColors.P3RAqua
            pendingCount > 0 -> VelvetColors.Amber
            else -> VelvetColors.Mint
        }
        val syncLabel = when {
            !isDriveConfigured -> "Hubungkan Drive"
            isSyncing -> "Sync..."
            pendingCount > 0 -> "$pendingCount Pending"
            else -> "Tersinkron"
        }

        Surface(
            onClick = onSyncClick,
            shape = RoundedCornerShape(20.dp),
            color = syncBg,
            border = BorderStroke(1.dp, syncTint.copy(alpha = 0.6f)),
        ) {
            Row(
                modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                if (isSyncing) {
                    CircularProgressIndicator(
                        color = syncTint,
                        strokeWidth = 2.dp,
                        modifier = Modifier.size(16.dp),
                    )
                } else {
                    Icon(
                        imageVector = when {
                            !isDriveConfigured -> Icons.Default.CloudOff
                            pendingCount > 0 -> Icons.Default.CloudUpload
                            else -> Icons.Default.CloudDone
                        },
                        contentDescription = null,
                        tint = syncTint,
                        modifier = Modifier.size(17.dp),
                    )
                }
                if (isTablet || !isDriveConfigured || pendingCount > 0) {
                    Text(
                        text = syncLabel,
                        color = syncTint,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Bold,
                    )
                }
            }
        }

        IconButton(onClick = onSettingsClick) {
            Icon(Icons.Default.Settings, contentDescription = "Pengaturan", tint = VelvetColors.TextPrimary)
        }
    }
}

@Composable
private fun SectionHeaderStrip(
    destination: NavDestination,
    totalShown: Int,
    driveFolderName: String,
) {
    val heading = when (destination) {
        NavDestination.Home -> "Beranda Catatan"
        NavDestination.AllNotes -> "Semua Catatan & PDF"
        NavDestination.LecturePdfs -> "PDF Materi Dosen"
        NavDestination.GoogleDrive -> "Folder Google Drive"
        is NavDestination.Course -> buildString {
            if (destination.semesterLabel.isNotBlank()) append("${destination.semesterLabel} • ")
            append(destination.courseName)
        }
    }
    AnimatedContent(
        targetState = heading,
        transitionSpec = {
            (slideInHorizontally(initialOffsetX = { 32 }, animationSpec = tween(220, easing = FastOutSlowInEasing)) +
                fadeIn(tween(200))) togetherWith
                (slideOutHorizontally(targetOffsetX = { -20 }, animationSpec = tween(140)) + fadeOut(tween(120)))
        },
        label = "sectionHeaderSlide",
    ) { title ->
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Column {
                Text(
                    text = title,
                    color = Color.White,
                    fontWeight = FontWeight.ExtraBold,
                    fontSize = 20.sp,
                )
                val subtitle = buildString {
                    append("$totalShown dokumen")
                    if (driveFolderName.isNotBlank()) append(" • Drive: $driveFolderName")
                }
                Text(
                    text = subtitle,
                    color = VelvetColors.TextSecondary,
                    fontSize = 12.sp,
                )
            }
        }
    }
}

@Composable
private fun NoteGridCard(
    note: NoteEntity,
    staggerIndex: Int,
    destinationKey: NavDestination,
    onClick: () -> Unit,
    onRenameMove: () -> Unit,
    onSharePdf: () -> Unit,
    onDelete: () -> Unit,
) {
    var menuExpanded by remember { mutableStateOf(false) }
    val interactionSource = remember { MutableInteractionSource() }
    val isPressed by interactionSource.collectIsPressedAsState()
    val pressScale by animateFloatAsState(
        targetValue = if (isPressed) 0.96f else 1f,
        animationSpec = spring(dampingRatio = Spring.DampingRatioMediumBouncy, stiffness = Spring.StiffnessMedium),
        label = "cardPressScale",
    )

    // Expressive P3R staggered spring entrance when switching course/folder
    val entranceProgress = remember(note.noteId, destinationKey) { Animatable(0f) }
    LaunchedEffect(note.noteId, destinationKey) {
        val delayMs = (staggerIndex.coerceAtMost(8) * 32L)
        if (delayMs > 0L) delay(delayMs)
        entranceProgress.animateTo(
            targetValue = 1f,
            animationSpec = spring(
                dampingRatio = Spring.DampingRatioLowBouncy,
                stiffness = Spring.StiffnessMediumLow,
            ),
        )
    }

    val paperColor = runCatching { PaperColor.valueOf(note.paperColor) }.getOrDefault(PaperColor.CREAM)
    val mode = runCatching { PageMode.valueOf(note.mode) }.getOrDefault(PageMode.PAGED)
    val template = runCatching { PaperTemplate.valueOf(note.templateStyle) }.getOrDefault(PaperTemplate.LINED)

    val modeBadgeText = when {
        mode == PageMode.PDF_ANNOTATION && note.hasAnnotations -> "PDF Beranotasi"
        mode == PageMode.PDF_ANNOTATION -> "PDF Materi"
        mode == PageMode.INFINITE -> "Kanvas Bebas"
        else -> "Buku ${note.pageCount} Hal"
    }
    val modeBadgeColor = when (mode) {
        PageMode.PDF_ANNOTATION -> VelvetColors.P3RCrimson
        PageMode.INFINITE -> VelvetColors.P3RAqua
        PageMode.PAGED -> VelvetColors.P3RCyan
    }

    val p = entranceProgress.value
    Card(
        onClick = onClick,
        interactionSource = interactionSource,
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = VelvetColors.BgCard),
        border = BorderStroke(1.dp, VelvetColors.BorderSubtle),
        modifier = Modifier
            .fillMaxWidth()
            .graphicsLayer {
                alpha = p.coerceIn(0f, 1f)
                translationY = (1f - p) * 28f
                val s = (0.94f + 0.06f * p) * pressScale
                scaleX = s
                scaleY = s
            },
    ) {
        Column {
            // Miniature paper / template preview banner
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(92.dp)
                    .background(Color(paperColor.bgArgb)),
            ) {
                Canvas(modifier = Modifier.fillMaxSize()) {
                    val lineCol = Color(paperColor.lineArgb)
                    when (template) {
                        PaperTemplate.LINED -> {
                            var y = 20f
                            while (y < size.height) {
                                drawLine(lineCol, Offset(10f, y), Offset(size.width - 10f, y), 1.5f)
                                y += 18f
                            }
                        }
                        PaperTemplate.GRID -> {
                            var y = 16f
                            while (y < size.height) {
                                drawLine(lineCol, Offset(0f, y), Offset(size.width, y), 1.2f)
                                y += 18f
                            }
                            var x = 16f
                            while (x < size.width) {
                                drawLine(lineCol, Offset(x, 0f), Offset(x, size.height), 1.2f)
                                x += 18f
                            }
                        }
                        PaperTemplate.DOTTED -> {
                            var y = 18f
                            while (y < size.height) {
                                var x = 18f
                                while (x < size.width) {
                                    drawCircle(lineCol, 2f, Offset(x, y))
                                    x += 20f
                                }
                                y += 20f
                            }
                        }
                        PaperTemplate.CORNELL -> {
                            drawLine(Color(paperColor.marginArgb), Offset(size.width * 0.28f, 22f), Offset(size.width * 0.28f, size.height - 14f), 2f)
                            drawLine(Color(paperColor.marginArgb), Offset(10f, 22f), Offset(size.width - 10f, 22f), 2f)
                            var y = 38f
                            while (y < size.height - 14f) {
                                drawLine(lineCol, Offset(size.width * 0.30f, y), Offset(size.width - 10f, y), 1.3f)
                                y += 16f
                            }
                        }
                        PaperTemplate.BLANK -> Unit
                    }
                }

                // Mode badge pill
                Surface(
                    color = VelvetColors.BgAbyss.copy(alpha = 0.85f),
                    shape = RoundedCornerShape(8.dp),
                    border = BorderStroke(1.dp, modeBadgeColor.copy(alpha = 0.8f)),
                    modifier = Modifier
                        .align(Alignment.TopStart)
                        .padding(10.dp),
                ) {
                    Text(
                        text = modeBadgeText,
                        color = modeBadgeColor,
                        fontSize = 10.5.sp,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                    )
                }

                // Overflow menu button
                Box(
                    modifier = Modifier
                        .align(Alignment.TopEnd)
                        .padding(4.dp),
                ) {
                    IconButton(
                        onClick = { menuExpanded = true },
                        modifier = Modifier
                            .size(32.dp)
                            .clip(CircleShape)
                            .background(VelvetColors.BgAbyss.copy(alpha = 0.65f)),
                    ) {
                        Icon(
                            imageVector = Icons.Default.MoreVert,
                            contentDescription = "Opsi",
                            tint = Color.White,
                            modifier = Modifier.size(18.dp),
                        )
                    }
                    DropdownMenu(
                        expanded = menuExpanded,
                        onDismissRequest = { menuExpanded = false },
                        containerColor = VelvetColors.BgPanel,
                    ) {
                        DropdownMenuItem(
                            text = { Text("Ganti Nama / Pindah Folder", color = VelvetColors.TextPrimary) },
                            leadingIcon = { Icon(Icons.Default.DriveFileRenameOutline, null, tint = VelvetColors.P3RCyan) },
                            onClick = {
                                menuExpanded = false
                                onRenameMove()
                            },
                        )
                        DropdownMenuItem(
                            text = { Text("Bagikan File PDF", color = VelvetColors.TextPrimary) },
                            leadingIcon = { Icon(Icons.Default.Share, null, tint = VelvetColors.P3RAqua) },
                            onClick = {
                                menuExpanded = false
                                onSharePdf()
                            },
                        )
                        DropdownMenuItem(
                            text = { Text("Hapus", color = VelvetColors.P3RCrimson) },
                            leadingIcon = { Icon(Icons.Default.Delete, null, tint = VelvetColors.P3RCrimson) },
                            onClick = {
                                menuExpanded = false
                                onDelete()
                            },
                        )
                    }
                }
            }

            // Card details
            Column(
                modifier = Modifier.padding(12.dp),
                verticalArrangement = Arrangement.spacedBy(5.dp),
            ) {
                Text(
                    text = note.title,
                    color = Color.White,
                    fontWeight = FontWeight.Bold,
                    fontSize = 14.5.sp,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )

                val folderCaption = buildString {
                    if (note.semesterLabel.isNotBlank()) append("${note.semesterLabel} • ")
                    append(note.courseName.ifBlank { AcademicFolderHelper.parentDirOf(note.linkedPdfRelPath).ifBlank { "Root Vault" } })
                }
                Text(
                    text = folderCaption,
                    color = VelvetColors.TextSecondary,
                    fontSize = 11.5.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = formatShortTimestamp(note.updatedAtMs),
                        color = VelvetColors.TextMuted,
                        fontSize = 11.sp,
                    )
                    val (dotColor, statusText) = when (note.syncStatus) {
                        SyncStatus.SYNCED -> VelvetColors.Mint to "Drive"
                        SyncStatus.PENDING -> VelvetColors.Amber to "Pending"
                        SyncStatus.CONFLICT -> VelvetColors.P3RCrimson to "Konflik"
                        else -> VelvetColors.TextMuted to "Lokal"
                    }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box(
                            modifier = Modifier
                                .size(7.dp)
                                .clip(CircleShape)
                                .background(dotColor),
                        )
                        Spacer(Modifier.width(4.dp))
                        Text(text = statusText, color = dotColor, fontSize = 10.5.sp, fontWeight = FontWeight.SemiBold)
                    }
                }
            }
        }
    }
}

@Composable
private fun EmptyNotesState(
    hasSearchQuery: Boolean,
    isDriveConfigured: Boolean,
    onCreateNote: () -> Unit,
    onImportPdf: () -> Unit,
    onConnectDrive: () -> Unit,
) {
    Box(
        modifier = Modifier
            .fillMaxSize()
            .padding(28.dp),
        contentAlignment = Alignment.Center,
    ) {
        Surface(
            color = VelvetColors.BgPanel,
            shape = RoundedCornerShape(22.dp),
            border = BorderStroke(1.dp, VelvetColors.BorderSubtle),
            modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp),
        ) {
            Column(
                modifier = Modifier.padding(28.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Icon(
                    imageVector = Icons.Default.EditNote,
                    contentDescription = null,
                    tint = VelvetColors.P3RCyan,
                    modifier = Modifier.size(56.dp),
                )
                Text(
                    text = if (hasSearchQuery) "Catatan tidak ditemukan" else "Siap Mencatat Kuliah!",
                    color = Color.White,
                    fontWeight = FontWeight.ExtraBold,
                    fontSize = 20.sp,
                )
                Text(
                    text = if (hasSearchQuery) {
                        "Coba kata kunci atau nama mata kuliah lain."
                    } else {
                        "Buat catatan tulis tangan dengan stylus (Buku Berhalaman / Kanvas Bebas), import PDF materi dosen untuk dicoret-coret, atau hubungkan Google Drive agar langsung sinkron ke Velvet Storage Windows."
                    },
                    color = VelvetColors.TextSecondary,
                    fontSize = 13.5.sp,
                )
                Spacer(Modifier.height(4.dp))
                Row(
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                ) {
                    Button(
                        onClick = onCreateNote,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = VelvetColors.P3RCyan,
                            contentColor = VelvetColors.P3RNavy,
                        ),
                    ) {
                        Icon(Icons.Default.Add, null, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Catatan Baru", fontWeight = FontWeight.Bold)
                    }
                    OutlinedButton(
                        onClick = onImportPdf,
                        border = BorderStroke(1.dp, VelvetColors.P3RAqua),
                    ) {
                        Icon(Icons.Default.PictureAsPdf, null, tint = VelvetColors.P3RAqua, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Buka PDF Dosen", color = VelvetColors.TextPrimary)
                    }
                    if (!isDriveConfigured) {
                        OutlinedButton(
                            onClick = onConnectDrive,
                            border = BorderStroke(1.dp, VelvetColors.Mint),
                        ) {
                            Icon(Icons.Default.Sync, null, tint = VelvetColors.Mint, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("Sync Google Drive", color = VelvetColors.Mint)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun NewNoteDialog(
    initialFolder: String,
    existingFolders: List<String>,
    defaultMode: PageMode,
    defaultSize: PageSizePreset,
    defaultTemplate: PaperTemplate,
    defaultPaperColor: PaperColor,
    onDismiss: () -> Unit,
    onCreate: (
        title: String,
        folder: String,
        mode: PageMode,
        pageSize: PageSizePreset,
        template: PageTemplateConfig,
    ) -> Unit,
) {
    var title by remember { mutableStateOf("") }
    var folder by remember { mutableStateOf(initialFolder.ifBlank { "Semester_3/JarKom" }) }
    var selectedMode by remember { mutableStateOf(if (defaultMode == PageMode.INFINITE) PageMode.INFINITE else PageMode.PAGED) }
    var selectedSize by remember { mutableStateOf(if (defaultSize == PageSizePreset.INFINITE) PageSizePreset.A4_PORTRAIT else defaultSize) }
    var selectedTemplate by remember { mutableStateOf(defaultTemplate) }
    var selectedPaperColor by remember { mutableStateOf(defaultPaperColor) }

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = VelvetColors.BgPanel,
        title = {
            Text(
                text = "Buat Catatan Tulis Tangan",
                color = Color.White,
                fontWeight = FontWeight.ExtraBold,
            )
        },
        text = {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                OutlinedTextField(
                    value = title,
                    onValueChange = { title = it },
                    label = { Text("Judul Catatan") },
                    placeholder = { Text("mis. Catatan OSPF & Routing") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )

                OutlinedTextField(
                    value = folder,
                    onValueChange = { folder = it },
                    label = { Text("Folder Mata Kuliah (Sync Drive & Windows)") },
                    placeholder = { Text("Semester_3/JarKom") },
                    leadingIcon = { Icon(Icons.Default.CreateNewFolder, null, tint = VelvetColors.P3RCyan) },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )

                if (existingFolders.isNotEmpty()) {
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                    ) {
                        existingFolders.take(8).forEach { f ->
                            FilterChip(
                                selected = folder == f,
                                onClick = { folder = f },
                                label = { Text(f, fontSize = 11.5.sp) },
                                colors = FilterChipDefaults.filterChipColors(
                                    selectedContainerColor = VelvetColors.BgSelected,
                                    selectedLabelColor = VelvetColors.P3RIce,
                                ),
                            )
                        }
                    }
                }

                Text("Mode Kanvas", color = VelvetColors.TextSecondary, fontWeight = FontWeight.Bold, fontSize = 12.5.sp)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    FilterChip(
                        selected = selectedMode == PageMode.PAGED,
                        onClick = { selectedMode = PageMode.PAGED },
                        label = { Text("Buku Berhalaman") },
                    )
                    FilterChip(
                        selected = selectedMode == PageMode.INFINITE,
                        onClick = { selectedMode = PageMode.INFINITE },
                        label = { Text("Kanvas Bebas") },
                    )
                }

                if (selectedMode == PageMode.PAGED) {
                    Text("Ukuran Halaman", color = VelvetColors.TextSecondary, fontWeight = FontWeight.Bold, fontSize = 12.5.sp)
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                    ) {
                        listOf(
                            PageSizePreset.A4_PORTRAIT,
                            PageSizePreset.A4_LANDSCAPE,
                            PageSizePreset.B5_PORTRAIT,
                            PageSizePreset.B5_LANDSCAPE,
                        ).forEach { preset ->
                            FilterChip(
                                selected = selectedSize == preset,
                                onClick = { selectedSize = preset },
                                label = { Text(preset.label, fontSize = 12.sp) },
                            )
                        }
                    }
                }

                Text("Template Kertas", color = VelvetColors.TextSecondary, fontWeight = FontWeight.Bold, fontSize = 12.5.sp)
                Row(
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                ) {
                    PaperTemplate.entries.forEach { tpl ->
                        FilterChip(
                            selected = selectedTemplate == tpl,
                            onClick = { selectedTemplate = tpl },
                            label = { Text(tpl.label, fontSize = 12.sp) },
                        )
                    }
                }

                Text("Warna Kertas", color = VelvetColors.TextSecondary, fontWeight = FontWeight.Bold, fontSize = 12.5.sp)
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    PaperColor.entries.forEach { pc ->
                        val active = selectedPaperColor == pc
                        Surface(
                            onClick = { selectedPaperColor = pc },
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
                                fontSize = 11.5.sp,
                                fontWeight = if (active) FontWeight.ExtraBold else FontWeight.Medium,
                                modifier = Modifier.padding(horizontal = 8.dp, vertical = 10.dp),
                            )
                        }
                    }
                }
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    val finalTitle = title.trim().ifEmpty {
                        "Catatan ${SimpleDateFormat("dd MMM HH-mm", Locale.getDefault()).format(Date())}"
                    }
                    onCreate(
                        finalTitle,
                        folder.trim(),
                        selectedMode,
                        if (selectedMode == PageMode.INFINITE) PageSizePreset.INFINITE else selectedSize,
                        PageTemplateConfig(
                            style = selectedTemplate,
                            paperColor = selectedPaperColor,
                        ),
                    )
                },
                colors = ButtonDefaults.buttonColors(
                    containerColor = VelvetColors.P3RCyan,
                    contentColor = VelvetColors.P3RNavy,
                ),
            ) {
                Text("Mulai Menulis", fontWeight = FontWeight.ExtraBold)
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
private fun RenameMoveDialog(
    note: NoteEntity,
    existingFolders: List<String>,
    onDismiss: () -> Unit,
    onConfirm: (newTitle: String, newFolder: String) -> Unit,
) {
    var title by remember { mutableStateOf(note.title) }
    var folder by remember { mutableStateOf(AcademicFolderHelper.parentDirOf(note.linkedPdfRelPath)) }

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = VelvetColors.BgPanel,
        title = { Text("Ganti Nama & Pindah Folder", color = Color.White, fontWeight = FontWeight.Bold) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedTextField(
                    value = title,
                    onValueChange = { title = it },
                    label = { Text("Judul") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = folder,
                    onValueChange = { folder = it },
                    label = { Text("Folder Mata Kuliah") },
                    placeholder = { Text("Semester_3/JarKom") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                if (existingFolders.isNotEmpty()) {
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                    ) {
                        existingFolders.take(6).forEach { f ->
                            FilterChip(
                                selected = folder == f,
                                onClick = { folder = f },
                                label = { Text(f, fontSize = 11.5.sp) },
                            )
                        }
                    }
                }
            }
        },
        confirmButton = {
            Button(
                onClick = { onConfirm(title, folder) },
                colors = ButtonDefaults.buttonColors(
                    containerColor = VelvetColors.P3RCyan,
                    contentColor = VelvetColors.P3RNavy,
                ),
            ) {
                Text("Simpan", fontWeight = FontWeight.Bold)
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Batal", color = VelvetColors.TextSecondary)
            }
        },
    )
}

private fun formatShortTimestamp(epochMs: Long): String {
    if (epochMs <= 0L) return ""
    return SimpleDateFormat("dd MMM, HH:mm", Locale.getDefault()).format(Date(epochMs))
}
