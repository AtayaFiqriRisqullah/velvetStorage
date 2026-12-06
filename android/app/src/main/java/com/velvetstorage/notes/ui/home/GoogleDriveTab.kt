package com.velvetstorage.notes.ui.home

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.InsertDriveFile
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.CloudDownload
import androidx.compose.material.icons.filled.CloudOff
import androidx.compose.material.icons.filled.CloudQueue
import androidx.compose.material.icons.filled.CreateNewFolder
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.Image
import androidx.compose.material.icons.filled.PictureAsPdf
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Slideshow
import androidx.compose.material.icons.filled.TableChart
import androidx.compose.material.icons.filled.Visibility
import androidx.compose.material.icons.filled.VisibilityOff
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.velvetstorage.notes.data.drive.DriveBrowserItem
import com.velvetstorage.notes.data.model.AcademicFolderHelper
import com.velvetstorage.notes.ui.theme.VelvetColors
import java.util.Locale

@Composable
fun GoogleDriveBrowserTab(
    isSignedIn: Boolean,
    driveFolderName: String,
    searchQuery: String,
    browserState: DriveBrowserState,
    localPdfRelPaths: Set<String>,
    onConnectDrive: () -> Unit,
    onNavigateUp: () -> Unit,
    onNavigateBreadcrumb: (Int) -> Unit,
    onRefresh: () -> Unit,
    onToggleHiddenVelvet: () -> Unit,
    onCreateSubfolder: (String) -> Unit,
    onOpenSubfolder: (DriveBrowserItem) -> Unit,
    onOpenPdfOrDoc: (DriveBrowserItem) -> Unit,
    onOpenOtherFile: (DriveBrowserItem) -> Unit,
) {
    var showCreateFolderDialog by remember { mutableStateOf(false) }

    if (!isSignedIn) {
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
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(
                    modifier = Modifier.padding(28.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    Icon(
                        imageVector = Icons.Default.CloudOff,
                        contentDescription = null,
                        tint = VelvetColors.P3RCyan,
                        modifier = Modifier.size(56.dp),
                    )
                    Text(
                        text = "Google Drive Belum Terhubung",
                        color = Color.White,
                        fontWeight = FontWeight.ExtraBold,
                        fontSize = 19.sp,
                    )
                    Text(
                        text = "Hubungkan akun Google Drive di Pengaturan untuk menjelajahi folder kuliah, membuka PDF materi dosen langsung dari Drive, dan menyinkronkan catatan dengan Velvet Storage Windows.",
                        color = VelvetColors.TextSecondary,
                        fontSize = 13.5.sp,
                    )
                    Button(
                        onClick = onConnectDrive,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = VelvetColors.P3RCyan,
                            contentColor = VelvetColors.P3RNavy,
                        ),
                    ) {
                        Icon(Icons.Default.CloudQueue, null, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(8.dp))
                        Text("Hubungkan Google Drive", fontWeight = FontWeight.ExtraBold)
                    }
                }
            }
        }
        return
    }

    val filteredItems = remember(browserState.items, searchQuery) {
        val q = searchQuery.trim().lowercase()
        if (q.isEmpty()) browserState.items
        else browserState.items.filter { it.name.lowercase().contains(q) }
    }

    Column(modifier = Modifier.fillMaxSize()) {
        // Breadcrumb & Toolbar Strip
        Surface(
            color = VelvetColors.BgPanel.copy(alpha = 0.72f),
            border = BorderStroke(1.dp, VelvetColors.BorderSubtle),
            shape = RoundedCornerShape(14.dp),
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp, vertical = 6.dp),
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 8.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                if (browserState.stack.size > 1) {
                    IconButton(onClick = onNavigateUp, modifier = Modifier.size(34.dp)) {
                        Icon(
                            Icons.AutoMirrored.Filled.ArrowBack,
                            contentDescription = "Naik 1 level",
                            tint = VelvetColors.P3RCyan,
                            modifier = Modifier.size(19.dp),
                        )
                    }
                }

                // Interactive Breadcrumbs
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier
                        .weight(1f)
                        .horizontalScroll(rememberScrollState())
                        .padding(horizontal = 4.dp),
                ) {
                    if (browserState.stack.isEmpty()) {
                        Text(
                            text = driveFolderName.ifBlank { "My Drive" },
                            color = Color.White,
                            fontWeight = FontWeight.Bold,
                            fontSize = 13.sp,
                        )
                    } else {
                        browserState.stack.forEachIndexed { idx, crumb ->
                            val isLast = idx == browserState.stack.lastIndex
                            Text(
                                text = crumb.name,
                                color = if (isLast) VelvetColors.P3RCyan else VelvetColors.TextSecondary,
                                fontWeight = if (isLast) FontWeight.ExtraBold else FontWeight.Medium,
                                fontSize = 13.sp,
                                modifier = Modifier
                                    .clickable(enabled = !isLast) { onNavigateBreadcrumb(idx) }
                                    .padding(horizontal = 4.dp, vertical = 4.dp),
                            )
                            if (!isLast) {
                                Icon(
                                    Icons.Default.ChevronRight,
                                    contentDescription = null,
                                    tint = VelvetColors.TextMuted,
                                    modifier = Modifier.size(16.dp),
                                )
                            }
                        }
                    }
                }

                IconButton(
                    onClick = { showCreateFolderDialog = true },
                    modifier = Modifier.size(34.dp),
                ) {
                    Icon(
                        Icons.Default.CreateNewFolder,
                        contentDescription = "Folder Baru di Drive",
                        tint = VelvetColors.P3RAqua,
                        modifier = Modifier.size(19.dp),
                    )
                }
                IconButton(
                    onClick = onToggleHiddenVelvet,
                    modifier = Modifier.size(34.dp),
                ) {
                    Icon(
                        imageVector = if (browserState.showHiddenVelvet) Icons.Default.Visibility else Icons.Default.VisibilityOff,
                        contentDescription = "Tampilkan/Sembunyikan folder .velvet",
                        tint = if (browserState.showHiddenVelvet) VelvetColors.P3RCyan else VelvetColors.TextMuted,
                        modifier = Modifier.size(18.dp),
                    )
                }
                IconButton(
                    onClick = onRefresh,
                    enabled = !browserState.isLoading,
                    modifier = Modifier.size(34.dp),
                ) {
                    if (browserState.isLoading) {
                        CircularProgressIndicator(
                            color = VelvetColors.P3RCyan,
                            strokeWidth = 2.dp,
                            modifier = Modifier.size(16.dp),
                        )
                    } else {
                        Icon(
                            Icons.Default.Refresh,
                            contentDescription = "Muat ulang folder Drive",
                            tint = Color.White,
                            modifier = Modifier.size(19.dp),
                        )
                    }
                }
            }
        }

        // Main Drive Contents List
        when {
            browserState.isLoading && browserState.items.isEmpty() -> {
                Box(
                    modifier = Modifier.fillMaxSize(),
                    contentAlignment = Alignment.Center,
                ) {
                    Column(
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        CircularProgressIndicator(color = VelvetColors.P3RCyan)
                        Text("Memuat isi folder Google Drive...", color = VelvetColors.TextSecondary, fontSize = 13.sp)
                    }
                }
            }

            browserState.errorMessage != null -> {
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(24.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Surface(
                        color = VelvetColors.BgPanel,
                        shape = RoundedCornerShape(16.dp),
                        border = BorderStroke(1.dp, VelvetColors.P3RCrimson.copy(alpha = 0.7f)),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Column(
                            modifier = Modifier.padding(20.dp),
                            verticalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            Text("Gagal Memuat Google Drive", color = VelvetColors.P3RCrimson, fontWeight = FontWeight.Bold, fontSize = 16.sp)
                            Text(browserState.errorMessage, color = VelvetColors.TextSecondary, fontSize = 13.sp)
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                Button(
                                    onClick = onRefresh,
                                    colors = ButtonDefaults.buttonColors(
                                        containerColor = VelvetColors.P3RCyan,
                                        contentColor = VelvetColors.P3RNavy,
                                    ),
                                ) {
                                    Text("Coba Lagi", fontWeight = FontWeight.Bold)
                                }
                                OutlinedButton(
                                    onClick = onConnectDrive,
                                    border = BorderStroke(1.dp, VelvetColors.BorderHighlight),
                                ) {
                                    Text("Buka Pengaturan", color = VelvetColors.TextPrimary)
                                }
                            }
                        }
                    }
                }
            }

            filteredItems.isEmpty() -> {
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(28.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Column(
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Icon(
                            Icons.Default.Folder,
                            contentDescription = null,
                            tint = VelvetColors.TextMuted,
                            modifier = Modifier.size(44.dp),
                        )
                        Text(
                            text = if (searchQuery.isNotBlank()) "Tidak ada file yang cocok di folder ini" else "Folder Google Drive ini masih kosong",
                            color = VelvetColors.TextSecondary,
                            fontSize = 14.sp,
                        )
                        Text(
                            text = "Kamu bisa membuat folder baru di atas atau menekan '+ Catatan Baru' untuk menyimpan langsung ke folder ini.",
                            color = VelvetColors.TextMuted,
                            fontSize = 12.sp,
                        )
                    }
                }
            }

            else -> {
                LazyColumn(
                    contentPadding = PaddingValues(
                        start = 20.dp,
                        end = 20.dp,
                        top = 6.dp,
                        bottom = 96.dp,
                    ),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.fillMaxSize(),
                ) {
                    items(filteredItems, key = { it.id }) { item ->
                        val normRel = AcademicFolderHelper.normalizeRelPath(item.relPath)
                        val isSyncedLocally = !item.isFolder && (
                            normRel in localPdfRelPaths ||
                                "$normRel.pdf" in localPdfRelPaths
                            )
                        val isBusy = browserState.busyItemId == item.id

                        DriveBrowserItemRow(
                            item = item,
                            isSyncedLocally = isSyncedLocally,
                            isBusy = isBusy,
                            onClick = {
                                when {
                                    item.isFolder -> onOpenSubfolder(item)
                                    item.isPdf || item.isExportableGoogleDoc -> onOpenPdfOrDoc(item)
                                    else -> onOpenOtherFile(item)
                                }
                            },
                        )
                    }
                }
            }
        }
    }

    if (showCreateFolderDialog) {
        var newName by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { showCreateFolderDialog = false },
            containerColor = VelvetColors.BgPanel,
            title = { Text("Buat Folder Baru di Google Drive", color = Color.White, fontWeight = FontWeight.Bold) },
            text = {
                OutlinedTextField(
                    value = newName,
                    onValueChange = { newName = it },
                    label = { Text("Nama Folder (mis. Semester_4 atau GrafKom)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
            },
            confirmButton = {
                Button(
                    onClick = {
                        showCreateFolderDialog = false
                        onCreateSubfolder(newName)
                    },
                    enabled = newName.isNotBlank(),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = VelvetColors.P3RCyan,
                        contentColor = VelvetColors.P3RNavy,
                    ),
                ) {
                    Text("Buat", fontWeight = FontWeight.Bold)
                }
            },
            dismissButton = {
                TextButton(onClick = { showCreateFolderDialog = false }) {
                    Text("Batal", color = VelvetColors.TextSecondary)
                }
            },
        )
    }
}

@Composable
private fun DriveBrowserItemRow(
    item: DriveBrowserItem,
    isSyncedLocally: Boolean,
    isBusy: Boolean,
    onClick: () -> Unit,
) {
    val lowName = item.name.lowercase()
    val (icon, iconTint, typeLabel) = when {
        item.isFolder -> Triple(Icons.Default.Folder, VelvetColors.P3RCyan, "Folder")
        item.isPdf -> Triple(Icons.Default.PictureAsPdf, VelvetColors.P3RCrimson, "PDF • Coret di Velvet")
        item.isExportableGoogleDoc -> Triple(Icons.Default.Slideshow, VelvetColors.P3RAqua, "Google Docs/Slides → PDF")
        lowName.endsWith(".png") || lowName.endsWith(".jpg") || lowName.endsWith(".jpeg") || lowName.endsWith(".webp") ->
            Triple(Icons.Default.Image, VelvetColors.Mint, "Gambar")
        lowName.endsWith(".xlsx") || lowName.endsWith(".xls") || lowName.endsWith(".csv") ->
            Triple(Icons.Default.TableChart, VelvetColors.Mint, "Spreadsheet")
        lowName.endsWith(".pptx") || lowName.endsWith(".ppt") ->
            Triple(Icons.Default.Slideshow, VelvetColors.Amber, "Presentasi")
        else -> Triple(Icons.AutoMirrored.Filled.InsertDriveFile, VelvetColors.TextSecondary, extBadge(item.name))
    }

    Surface(
        onClick = onClick,
        shape = RoundedCornerShape(14.dp),
        color = VelvetColors.BgCard,
        border = BorderStroke(
            width = 1.dp,
            color = if (item.isFolder) VelvetColors.BorderHighlight.copy(alpha = 0.55f) else VelvetColors.BorderSubtle,
        ),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 14.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Box(
                modifier = Modifier
                    .size(40.dp)
                    .background(iconTint.copy(alpha = 0.14f), RoundedCornerShape(10.dp)),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = icon,
                    contentDescription = null,
                    tint = iconTint,
                    modifier = Modifier.size(22.dp),
                )
            }

            Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(
                    text = item.name,
                    color = Color.White,
                    fontWeight = FontWeight.Bold,
                    fontSize = 14.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        text = typeLabel,
                        color = VelvetColors.TextSecondary,
                        fontSize = 11.5.sp,
                    )
                    if (!item.isFolder && item.sizeBytes > 0L) {
                        Text(
                            text = "• ${formatFileSize(item.sizeBytes)}",
                            color = VelvetColors.TextMuted,
                            fontSize = 11.5.sp,
                        )
                    }
                    if (item.modifiedTime.length >= 10) {
                        Text(
                            text = "• ${item.modifiedTime.substring(0, 10)}",
                            color = VelvetColors.TextMuted,
                            fontSize = 11.5.sp,
                        )
                    }
                }
            }

            if (isBusy) {
                CircularProgressIndicator(
                    color = VelvetColors.P3RCyan,
                    strokeWidth = 2.dp,
                    modifier = Modifier.size(20.dp),
                )
            } else if (item.isFolder) {
                Icon(
                    Icons.Default.ChevronRight,
                    contentDescription = "Buka Folder",
                    tint = VelvetColors.P3RCyan,
                    modifier = Modifier.size(22.dp),
                )
            } else if (isSyncedLocally) {
                Surface(
                    color = VelvetColors.MintBg,
                    shape = RoundedCornerShape(8.dp),
                    border = BorderStroke(1.dp, VelvetColors.Mint.copy(alpha = 0.6f)),
                ) {
                    Text(
                        text = "Lokal",
                        color = VelvetColors.Mint,
                        fontSize = 10.5.sp,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                    )
                }
            } else {
                Icon(
                    Icons.Default.CloudDownload,
                    contentDescription = "Unduh & Buka",
                    tint = VelvetColors.P3RAqua,
                    modifier = Modifier.size(20.dp),
                )
            }
        }
    }
}

private fun extBadge(name: String): String {
    val dot = name.lastIndexOf('.')
    if (dot <= 0 || dot == name.lastIndex) return "File Drive"
    return name.substring(dot + 1).uppercase(Locale.US)
}

private fun formatFileSize(bytes: Long): String {
    if (bytes < 1024L) return "$bytes B"
    val kb = bytes / 1024.0
    if (kb < 1024.0) return String.format(Locale.US, "%.0f KB", kb)
    val mb = kb / 1024.0
    return String.format(Locale.US, "%.1f MB", mb)
}
