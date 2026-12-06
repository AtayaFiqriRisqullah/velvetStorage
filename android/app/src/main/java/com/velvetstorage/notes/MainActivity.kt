package com.velvetstorage.notes

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.viewmodel.compose.viewModel
import com.velvetstorage.notes.ui.editor.EditorScreen
import com.velvetstorage.notes.ui.editor.EditorViewModel
import com.velvetstorage.notes.ui.home.HomeScreen
import com.velvetstorage.notes.ui.home.HomeViewModel
import com.velvetstorage.notes.ui.settings.SettingsScreen
import com.velvetstorage.notes.ui.theme.VelvetNotesTheme
import kotlinx.coroutines.launch

private sealed class AppScreen {
    data object Home : AppScreen()
    data class Editor(val noteId: String) : AppScreen()
    data object Settings : AppScreen()
}

class MainActivity : ComponentActivity() {

    private var activeScreen by mutableStateOf<AppScreen>(AppScreen.Home)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()

        val app = application as VelvetNotesApplication
        handleIncomingPdfIntent(app, intent)

        setContent {
            VelvetNotesTheme {
                when (val screen = activeScreen) {
                    AppScreen.Home -> {
                        val homeVm: HomeViewModel = viewModel(
                            factory = remember { HomeViewModel.Factory(app) },
                        )
                        HomeScreen(
                            viewModel = homeVm,
                            onOpenNote = { noteId -> activeScreen = AppScreen.Editor(noteId) },
                            onOpenSettings = { activeScreen = AppScreen.Settings },
                        )
                    }

                    is AppScreen.Editor -> {
                        val editorVm: EditorViewModel = viewModel(
                            key = "editor_${screen.noteId}",
                            factory = remember(screen.noteId) {
                                EditorViewModel.Factory(app, screen.noteId)
                            },
                        )
                        EditorScreen(
                            viewModel = editorVm,
                            onNavigateBack = { activeScreen = AppScreen.Home },
                        )
                    }

                    AppScreen.Settings -> {
                        SettingsScreen(
                            onNavigateBack = { activeScreen = AppScreen.Home },
                        )
                    }
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        val app = application as VelvetNotesApplication
        handleIncomingPdfIntent(app, intent)
    }

    private fun handleIncomingPdfIntent(app: VelvetNotesApplication, intent: Intent?) {
        if (intent?.action != Intent.ACTION_VIEW) return
        val uri: Uri = intent.data ?: return
        lifecycleScope.launch {
            val imported = app.noteRepository.importLecturePdf(
                contentResolver = contentResolver,
                uri = uri,
                targetFolderRelPath = "Velvet Notes",
            )
            if (imported != null) {
                activeScreen = AppScreen.Editor(imported.noteId)
            }
        }
    }
}
