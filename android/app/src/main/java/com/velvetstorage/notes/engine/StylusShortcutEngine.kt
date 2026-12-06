package com.velvetstorage.notes.engine

/**
 * Actions assignable to Xiaomi Smart Pen side buttons (`KEYCODE_PAGE_UP` / `KEYCODE_PAGE_DOWN`)
 * for both single Tap and Long-Press / Hold gestures.
 */
enum class StylusShortcutAction(
    val label: String,
    val isTemporaryHold: Boolean = false,
) {
    NONE("Nonaktif"),
    TOGGLE_PEN_ERASER("Toggle Pena ↔ Penghapus"),
    HOLD_ERASER_STROKE("Tahan: Hapus Coretan Sementara", isTemporaryHold = true),
    HOLD_ERASER_AREA("Tahan: Hapus Area Sementara", isTemporaryHold = true),
    HOLD_LASSO("Tahan: Lasso Sementara", isTemporaryHold = true),
    HOLD_HIGHLIGHTER("Tahan: Stabilo Sementara", isTemporaryHold = true),
    SELECT_LASSO("Pilih Alat Lasso"),
    CYCLE_PEN_TOOL("Ganti Tipe Pena (Pulpen/Fountain/Pensil/Stabilo)"),
    TOGGLE_HIGHLIGHTER("Toggle Stabilo"),
    UNDO("Undo"),
    REDO("Redo"),
    OPEN_COLOR_PICKER("Buka Color Picker & Atur Pena"),
    TOGGLE_TOOLBAR("Sembunyikan / Tampilkan Toolbar"),
    PREV_PAGE("Halaman Sebelumnya"),
    NEXT_PAGE("Halaman Berikutnya"),
}

enum class StylusButtonSlot(val displayName: String) {
    PAGE_UP("Tombol PageUp (Atas)"),
    PAGE_DOWN("Tombol PageDown (Bawah)"),
}

data class StylusShortcutConfig(
    val pageUpTap: StylusShortcutAction = StylusShortcutAction.TOGGLE_PEN_ERASER,
    val pageUpHold: StylusShortcutAction = StylusShortcutAction.HOLD_ERASER_STROKE,
    val pageDownTap: StylusShortcutAction = StylusShortcutAction.UNDO,
    val pageDownHold: StylusShortcutAction = StylusShortcutAction.SELECT_LASSO,
    val holdThresholdMs: Long = 260L,
) {
    fun tapActionFor(slot: StylusButtonSlot): StylusShortcutAction = when (slot) {
        StylusButtonSlot.PAGE_UP -> pageUpTap
        StylusButtonSlot.PAGE_DOWN -> pageDownTap
    }

    fun holdActionFor(slot: StylusButtonSlot): StylusShortcutAction = when (slot) {
        StylusButtonSlot.PAGE_UP -> pageUpHold
        StylusButtonSlot.PAGE_DOWN -> pageDownHold
    }
}

sealed class StylusShortcutEvent {
    data class TriggerAction(val slot: StylusButtonSlot, val action: StylusShortcutAction, val isHold: Boolean) : StylusShortcutEvent()
    data class StartTemporaryHold(val slot: StylusButtonSlot, val action: StylusShortcutAction) : StylusShortcutEvent()
    data class EndTemporaryHold(val slot: StylusButtonSlot, val action: StylusShortcutAction) : StylusShortcutEvent()
}

/**
 * Pure-Kotlin state machine separating Tap vs Hold on hardware stylus buttons
 * (`KEYCODE_PAGE_UP` / `KEYCODE_PAGE_DOWN` on Xiaomi Smart Pen, plus standard stylus buttons).
 *
 * - On `ACTION_DOWN` (repeatCount == 0): marks button pressed and starts a hold threshold window.
 * - If held >= `holdThresholdMs` (either via scheduled timer tick or Android repeat KeyEvent):
 *   fires either [StylusShortcutEvent.StartTemporaryHold] (for spring-loaded tools like
 *   Hold-to-Erase) or [StylusShortcutEvent.TriggerAction] once.
 * - On `ACTION_UP`:
 *   - If released before hold fired -> fires [StylusShortcutEvent.TriggerAction] for the Tap slot.
 *   - If a temporary Hold was active -> fires [StylusShortcutEvent.EndTemporaryHold] to revert
 *     seamlessly back to the user's previous pen!
 */
class StylusShortcutStateMachine {

    private data class ActivePress(
        val slot: StylusButtonSlot,
        val downTimeMs: Long,
        var holdFired: Boolean = false,
        var activeTemporaryAction: StylusShortcutAction? = null,
    )

    private var activePress: ActivePress? = null

    fun onButtonDown(
        slot: StylusButtonSlot,
        eventTimeMs: Long,
        repeatCount: Int,
        config: StylusShortcutConfig,
    ): StylusShortcutEvent? {
        val current = activePress
        if (current != null && current.slot == slot) {
            // Android sends repeated ACTION_DOWN events while button is held down
            if (!current.holdFired && (repeatCount > 0 || eventTimeMs - current.downTimeMs >= config.holdThresholdMs)) {
                return fireHold(current, config)
            }
            return null
        }

        // Fresh press
        activePress = ActivePress(slot = slot, downTimeMs = eventTimeMs)
        return null
    }

    /**
     * Called by a UI handler timer after [StylusShortcutConfig.holdThresholdMs] elapsed
     * (in case the stylus firmware doesn't emit repeat KEY_DOWN events while held).
     */
    fun onHoldTimerElapsed(
        slot: StylusButtonSlot,
        nowMs: Long,
        config: StylusShortcutConfig,
    ): StylusShortcutEvent? {
        val current = activePress ?: return null
        if (current.slot != slot || current.holdFired) return null
        if (nowMs - current.downTimeMs >= config.holdThresholdMs) {
            return fireHold(current, config)
        }
        return null
    }

    fun onButtonUp(
        slot: StylusButtonSlot,
        config: StylusShortcutConfig,
    ): StylusShortcutEvent? {
        val current = activePress ?: return null
        if (current.slot != slot) return null
        activePress = null

        val tempAction = current.activeTemporaryAction
        if (tempAction != null) {
            return StylusShortcutEvent.EndTemporaryHold(slot, tempAction)
        }
        if (current.holdFired) {
            // Non-temporary hold action already fired while held
            return null
        }
        val tapAction = config.tapActionFor(slot)
        if (tapAction == StylusShortcutAction.NONE) return null
        return StylusShortcutEvent.TriggerAction(slot, tapAction, isHold = false)
    }

    fun reset(): StylusShortcutEvent? {
        val current = activePress
        activePress = null
        val temp = current?.activeTemporaryAction
        return if (current != null && temp != null) {
            StylusShortcutEvent.EndTemporaryHold(current.slot, temp)
        } else null
    }

    private fun fireHold(press: ActivePress, config: StylusShortcutConfig): StylusShortcutEvent? {
        press.holdFired = true
        val holdAction = config.holdActionFor(press.slot)
        if (holdAction == StylusShortcutAction.NONE) return null
        return if (holdAction.isTemporaryHold) {
            press.activeTemporaryAction = holdAction
            StylusShortcutEvent.StartTemporaryHold(press.slot, holdAction)
        } else {
            StylusShortcutEvent.TriggerAction(press.slot, holdAction, isHold = true)
        }
    }

    companion object {
        /**
         * Maps Android hardware key codes to our stylus slots:
         * - Xiaomi Smart Pen sends `KEYCODE_PAGE_UP` (92) and `KEYCODE_PAGE_DOWN` (93)
         * - Standard Android 14+ styluses may send `KEYCODE_STYLUS_BUTTON_PRIMARY` (308) / `SECONDARY` (309)
         */
        fun keyCodeToSlot(keyCode: Int): StylusButtonSlot? = when (keyCode) {
            92, 308 -> StylusButtonSlot.PAGE_UP   // KEYCODE_PAGE_UP / KEYCODE_STYLUS_BUTTON_PRIMARY
            93, 309 -> StylusButtonSlot.PAGE_DOWN // KEYCODE_PAGE_DOWN / KEYCODE_STYLUS_BUTTON_SECONDARY
            else -> null
        }
    }
}
