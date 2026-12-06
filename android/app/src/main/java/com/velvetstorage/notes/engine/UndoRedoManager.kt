package com.velvetstorage.notes.engine

import com.velvetstorage.notes.data.model.NotePage

/**
 * Per-session Undo/Redo command stack for a single [NotePage].
 * Keeps full immutable snapshots so every stroke, erase, auto-shape, lasso move,
 * image insert, and text box edit is 100% cleanly reversible.
 */
class UndoRedoManager(
    private val maxHistory: Int = 200,
) {
    private val undoStack = ArrayDeque<NotePage>()
    private val redoStack = ArrayDeque<NotePage>()

    val canUndo: Boolean get() = undoStack.isNotEmpty()
    val canRedo: Boolean get() = redoStack.isNotEmpty()
    val undoDepth: Int get() = undoStack.size
    val redoDepth: Int get() = redoStack.size

    fun recordBeforeChange(previousPage: NotePage) {
        undoStack.addLast(previousPage)
        while (undoStack.size > maxHistory) {
            undoStack.removeFirst()
        }
        redoStack.clear()
    }

    fun undo(currentPage: NotePage): NotePage? {
        if (undoStack.isEmpty()) return null
        val prev = undoStack.removeLast()
        redoStack.addLast(currentPage)
        return prev
    }

    fun redo(currentPage: NotePage): NotePage? {
        if (redoStack.isEmpty()) return null
        val next = redoStack.removeLast()
        undoStack.addLast(currentPage)
        return next
    }

    fun clear() {
        undoStack.clear()
        redoStack.clear()
    }
}
