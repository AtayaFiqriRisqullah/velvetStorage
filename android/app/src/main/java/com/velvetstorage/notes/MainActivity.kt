package com.velvetstorage.notes

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.HapticFeedbackConstants
import android.view.KeyEvent
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.CubicBezierEasing
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Path
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.viewmodel.compose.viewModel
import com.velvetstorage.notes.engine.StylusButtonSlot
import com.velvetstorage.notes.engine.StylusShortcutEvent
import com.velvetstorage.notes.engine.StylusShortcutStateMachine
import com.velvetstorage.notes.ui.editor.EditorScreen
import com.velvetstorage.notes.ui.editor.EditorViewModel
import com.velvetstorage.notes.ui.home.HomeScreen
import com.velvetstorage.notes.ui.home.HomeViewModel
import com.velvetstorage.notes.ui.settings.SettingsScreen
import com.velvetstorage.notes.ui.settings.StylusKeyTestInfo
import com.velvetstorage.notes.ui.theme.VelvetColors
import com.velvetstorage.notes.ui.theme.VelvetNotesTheme
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch

private sealed class AppScreen {
    data object Home : AppScreen()
    data class Editor(val noteId: String) : AppScreen()
    data object Settings : AppScreen()
}

private val VelvetFluidOut = CubicBezierEasing(0.16f, 1.0f, 0.30f, 1.0f)

class MainActivity : ComponentActivity() {

    private var activeScreen by mutableStateOf<AppScreen>(AppScreen.Home)
    private var activeEditorViewModel: EditorViewModel? = null

    private val shortcutMachine = StylusShortcutStateMachine()
    private val mainHandler = Handler(Looper.getMainLooper())
    private var pendingHoldRunnable: Runnable? = null

    private val stylusTestInfo = MutableStateFlow<StylusKeyTestInfo?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()

        val app = application as VelvetNotesApplication
        handleIncomingPdfIntent(app, intent)

        setContent {
            VelvetNotesTheme {
                val latestKeyTest by stylusTestInfo.collectAsState()

                Box(modifier = Modifier.fillMaxSize()) {
                    // Silky 120Hz critically-damped spring screen transitions (zero jank, liquid feel)
                    AnimatedContent(
                        targetState = activeScreen,
                        transitionSpec = {
                            val slideSpring = spring<androidx.compose.ui.unit.IntOffset>(
                                dampingRatio = 0.88f,
                                stiffness = 420f,
                            )
                            val scaleSpring = spring<Float>(
                                dampingRatio = 0.88f,
                                stiffness = 420f,
                            )
                            when {
                                targetState is AppScreen.Editor -> {
                                    (slideInHorizontally(initialOffsetX = { (it * 0.12f).toInt() }, animationSpec = slideSpring) +
                                        scaleIn(initialScale = 0.945f, animationSpec = scaleSpring) +
                                        fadeIn(tween(220, easing = VelvetFluidOut))) togetherWith
                                        (scaleOut(targetScale = 0.965f, animationSpec = scaleSpring) +
                                            fadeOut(tween(150, easing = FastOutSlowInEasing)))
                                }

                                initialState is AppScreen.Editor && targetState is AppScreen.Home -> {
                                    (scaleIn(initialScale = 0.96f, animationSpec = scaleSpring) +
                                        fadeIn(tween(210, easing = VelvetFluidOut))) togetherWith
                                        (slideOutHorizontally(targetOffsetX = { (it * 0.10f).toInt() }, animationSpec = slideSpring) +
                                            scaleOut(targetScale = 0.95f, animationSpec = scaleSpring) +
                                            fadeOut(tween(150, easing = FastOutSlowInEasing)))
                                }

                                targetState is AppScreen.Settings -> {
                                    (slideInHorizontally(initialOffsetX = { (it * 0.20f).toInt() }, animationSpec = slideSpring) +
                                        fadeIn(tween(210, easing = VelvetFluidOut))) togetherWith
                                        (slideOutHorizontally(targetOffsetX = { -(it * 0.07f).toInt() }, animationSpec = slideSpring) +
                                            fadeOut(tween(150)))
                                }

                                else -> {
                                    (slideInHorizontally(initialOffsetX = { -(it * 0.14f).toInt() }, animationSpec = slideSpring) +
                                        fadeIn(tween(210, easing = VelvetFluidOut))) togetherWith
                                        (slideOutHorizontally(targetOffsetX = { (it * 0.14f).toInt() }, animationSpec = slideSpring) +
                                            fadeOut(tween(150)))
                                }
                            }
                        },
                        label = "p3rScreenTransition",
                    ) { screen ->
                        when (screen) {
                            AppScreen.Home -> {
                                activeEditorViewModel = null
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
                                activeEditorViewModel = editorVm
                                EditorScreen(
                                    viewModel = editorVm,
                                    onNavigateBack = {
                                        clearPendingStylusShortcut()
                                        activeEditorViewModel = null
                                        activeScreen = AppScreen.Home
                                    },
                                )
                            }

                            AppScreen.Settings -> {
                                activeEditorViewModel = null
                                SettingsScreen(
                                    latestKeyTest = latestKeyTest,
                                    onNavigateBack = {
                                        clearPendingStylusShortcut()
                                        activeScreen = AppScreen.Home
                                    },
                                )
                            }
                        }
                    }

                    // Expressive Persona 3 Reload diagonal electric-cyan glass shard sweep on screen changes
                    P3RDiagonalSlashSweep(triggerKey = activeScreen)
                }
            }
        }
    }

    /**
     * Globally intercepts Xiaomi Smart Pen side buttons (`KEYCODE_PAGE_UP` & `KEYCODE_PAGE_DOWN`)
     * as well as standard Android stylus buttons inside the Editor and Settings Key Tester.
     */
    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        val screen = activeScreen
        if (screen !is AppScreen.Editor && screen !is AppScreen.Settings) {
            return super.dispatchKeyEvent(event)
        }

        val slot = StylusShortcutStateMachine.keyCodeToSlot(event.keyCode)
        if (slot == null) {
            if (
                screen is AppScreen.Editor
                && event.action == KeyEvent.ACTION_DOWN
                && currentFocus !is android.widget.EditText
            ) {
                val handled = activeEditorViewModel?.handleHardwareTabletKey(
                    keyCode = event.keyCode,
                    isCtrl = event.isCtrlPressed,
                    isShift = event.isShiftPressed,
                ) == true
                if (handled) {
                    window.decorView.performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                    return true
                }
            }
            return super.dispatchKeyEvent(event)
        }

        val app = application as VelvetNotesApplication
        val config = app.settingsStore.current().stylusShortcuts

        when (event.action) {
            KeyEvent.ACTION_DOWN -> {
                val triggered = shortcutMachine.onButtonDown(
                    slot = slot,
                    eventTimeMs = event.eventTime,
                    repeatCount = event.repeatCount,
                    config = config,
                )
                if (event.repeatCount == 0) {
                    scheduleHoldTimer(slot, event.eventTime, config)
                    if (screen is AppScreen.Settings) {
                        stylusTestInfo.value = StylusKeyTestInfo(
                            keyCodeName = KeyEvent.keyCodeToString(event.keyCode),
                            slotLabel = slot.displayName,
                            gestureLabel = "Ditekan... (tahan ≥260ms untuk Hold)",
                            mappedActionLabel = config.tapActionFor(slot).label,
                            timestampMs = System.currentTimeMillis(),
                        )
                    }
                }
                if (triggered != null) {
                    cancelHoldTimer()
                    dispatchStylusShortcut(triggered, event.keyCode, screen)
                }
                return true
            }

            KeyEvent.ACTION_UP -> {
                cancelHoldTimer()
                val triggered = shortcutMachine.onButtonUp(slot, config)
                if (triggered != null) {
                    dispatchStylusShortcut(triggered, event.keyCode, screen)
                }
                return true
            }
        }
        return super.dispatchKeyEvent(event)
    }

    private fun scheduleHoldTimer(
        slot: StylusButtonSlot,
        downTimeMs: Long,
        config: com.velvetstorage.notes.engine.StylusShortcutConfig,
    ) {
        cancelHoldTimer()
        val runnable = Runnable {
            val evt = shortcutMachine.onHoldTimerElapsed(
                slot = slot,
                nowMs = downTimeMs + config.holdThresholdMs,
                config = config,
            )
            if (evt != null) {
                val keyCode = if (slot == StylusButtonSlot.PAGE_UP) KeyEvent.KEYCODE_PAGE_UP else KeyEvent.KEYCODE_PAGE_DOWN
                dispatchStylusShortcut(evt, keyCode, activeScreen)
            }
        }
        pendingHoldRunnable = runnable
        mainHandler.postDelayed(runnable, config.holdThresholdMs)
    }

    private fun cancelHoldTimer() {
        pendingHoldRunnable?.let { mainHandler.removeCallbacks(it) }
        pendingHoldRunnable = null
    }

    private fun clearPendingStylusShortcut() {
        cancelHoldTimer()
        val revert = shortcutMachine.reset()
        if (revert != null) {
            activeEditorViewModel?.handleStylusShortcutEvent(revert)
        }
    }

    private fun dispatchStylusShortcut(
        evt: StylusShortcutEvent,
        keyCode: Int,
        screen: AppScreen,
    ) {
        window.decorView.performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
        when (screen) {
            is AppScreen.Editor -> {
                activeEditorViewModel?.handleStylusShortcutEvent(evt)
            }
            is AppScreen.Settings -> {
                val (slot, gesture, action) = when (evt) {
                    is StylusShortcutEvent.TriggerAction -> Triple(
                        evt.slot,
                        if (evt.isHold) "HOLD (Tahan)" else "TAP (Tekan Singkat)",
                        evt.action.label,
                    )
                    is StylusShortcutEvent.StartTemporaryHold -> Triple(
                        evt.slot,
                        "HOLD AKTIF (Sementara)",
                        evt.action.label,
                    )
                    is StylusShortcutEvent.EndTemporaryHold -> Triple(
                        evt.slot,
                        "HOLD DILEPAS → Kembali ke Pena",
                        evt.action.label,
                    )
                }
                stylusTestInfo.value = StylusKeyTestInfo(
                    keyCodeName = KeyEvent.keyCodeToString(keyCode),
                    slotLabel = slot.displayName,
                    gestureLabel = gesture,
                    mappedActionLabel = action,
                    timestampMs = System.currentTimeMillis(),
                )
            }
            else -> Unit
        }
    }

    override fun onResume() {
        super.onResume()
        (application as? VelvetNotesApplication)?.setAppInForeground(true)
    }

    override fun onPause() {
        (application as? VelvetNotesApplication)?.setAppInForeground(false)
        super.onPause()
    }

    override fun onDestroy() {
        cancelHoldTimer()
        super.onDestroy()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        val app = application as VelvetNotesApplication
        handleIncomingPdfIntent(app, intent)
    }

    private fun handleIncomingPdfIntent(app: VelvetNotesApplication, intent: Intent?) {
        if (intent?.action != Intent.ACTION_VIEW) return
        val uri: Uri = intent.data ?: return
        if (uri.scheme.equals("velvetnotes", ignoreCase = true)) {
            // Browser OAuth2 redirect returned cleanly to Settings
            return
        }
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

/**
 * Brief Persona 3 Reload diagonal electric-cyan glass shard wipe on screen transitions —
 * dramatic & stylish on navigation, then completely vanishes so the editor stays 100% distraction-free.
 */
@Composable
private fun P3RDiagonalSlashSweep(triggerKey: Any) {
    val progress = remember { Animatable(1f) }
    var firstRender by remember { mutableStateOf(true) }

    LaunchedEffect(triggerKey) {
        if (firstRender) {
            firstRender = false
            return@LaunchedEffect
        }
        progress.snapTo(0f)
        progress.animateTo(
            targetValue = 1f,
            animationSpec = tween(durationMillis = 340, easing = FastOutSlowInEasing),
        )
    }

    val p = progress.value
    if (p in 0.001f..0.999f) {
        Canvas(modifier = Modifier.fillMaxSize()) {
            val w = size.width
            val h = size.height
            val skew = w * 0.22f
            val leadX = (w + skew * 2f) * p - skew
            val ribbonW = w * 0.16f * (1f - p * 0.45f)
            val alpha = ((1f - kotlin.math.abs(p - 0.45f) * 2.1f).coerceIn(0f, 1f)) * 0.42f

            val cyanShard = Path().apply {
                moveTo(leadX, 0f)
                lineTo(leadX + ribbonW, 0f)
                lineTo(leadX + ribbonW - skew, h)
                lineTo(leadX - skew, h)
                close()
            }
            drawPath(cyanShard, color = VelvetColors.P3RCyan.copy(alpha = alpha))

            val razorEdge = Path().apply {
                moveTo(leadX + ribbonW, 0f)
                lineTo(leadX + ribbonW + 10f, 0f)
                lineTo(leadX + ribbonW + 10f - skew, h)
                lineTo(leadX + ribbonW - skew, h)
                close()
            }
            drawPath(razorEdge, color = VelvetColors.P3RIce.copy(alpha = alpha * 1.35f))
        }
    }
}
