package com.velvetstorage.notes

import com.velvetstorage.notes.data.model.StrokePoint
import com.velvetstorage.notes.data.model.VectorStroke
import com.velvetstorage.notes.engine.ColorMath
import com.velvetstorage.notes.engine.StrokeGeometry
import com.velvetstorage.notes.engine.StylusButtonSlot
import com.velvetstorage.notes.engine.StylusShortcutAction
import com.velvetstorage.notes.engine.StylusShortcutConfig
import com.velvetstorage.notes.engine.StylusShortcutEvent
import com.velvetstorage.notes.engine.StylusShortcutStateMachine
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class StylusShortcutAndColorTest {

    @Test
    fun stylusShortcut_pageUpTapAndTemporaryHoldToErase() {
        val sm = StylusShortcutStateMachine()
        val cfg = StylusShortcutConfig()

        // Xiaomi Smart Pen hardware key codes map properly
        assertEquals(StylusButtonSlot.PAGE_UP, StylusShortcutStateMachine.keyCodeToSlot(92))
        assertEquals(StylusButtonSlot.PAGE_DOWN, StylusShortcutStateMachine.keyCodeToSlot(93))
        assertEquals(StylusButtonSlot.PAGE_UP, StylusShortcutStateMachine.keyCodeToSlot(308))
        assertEquals(StylusButtonSlot.PAGE_DOWN, StylusShortcutStateMachine.keyCodeToSlot(309))
        assertNull(StylusShortcutStateMachine.keyCodeToSlot(24))

        // 1. Short Tap on PageUp (< 260ms) -> TOGGLE_PEN_ERASER
        assertNull(sm.onButtonDown(StylusButtonSlot.PAGE_UP, eventTimeMs = 1000L, repeatCount = 0, config = cfg))
        val tapEvt = sm.onButtonUp(StylusButtonSlot.PAGE_UP, cfg)
        assertTrue(tapEvt is StylusShortcutEvent.TriggerAction)
        tapEvt as StylusShortcutEvent.TriggerAction
        assertEquals(StylusShortcutAction.TOGGLE_PEN_ERASER, tapEvt.action)
        assertFalse(tapEvt.isHold)

        // 2. Long Press / Hold on PageUp (>= 260ms) -> StartTemporaryHold(HOLD_ERASER_STROKE)
        assertNull(sm.onButtonDown(StylusButtonSlot.PAGE_UP, eventTimeMs = 2000L, repeatCount = 0, config = cfg))
        val holdStart = sm.onHoldTimerElapsed(StylusButtonSlot.PAGE_UP, nowMs = 2260L, config = cfg)
        assertTrue(holdStart is StylusShortcutEvent.StartTemporaryHold)
        assertEquals(
            StylusShortcutAction.HOLD_ERASER_STROKE,
            (holdStart as StylusShortcutEvent.StartTemporaryHold).action,
        )
        // Android key repeats while held must not re-fire
        assertNull(sm.onButtonDown(StylusButtonSlot.PAGE_UP, eventTimeMs = 2400L, repeatCount = 2, config = cfg))
        // Releasing reverts smoothly back to previous pen!
        val holdEnd = sm.onButtonUp(StylusButtonSlot.PAGE_UP, cfg)
        assertTrue(holdEnd is StylusShortcutEvent.EndTemporaryHold)
        assertEquals(
            StylusShortcutAction.HOLD_ERASER_STROKE,
            (holdEnd as StylusShortcutEvent.EndTemporaryHold).action,
        )
    }

    @Test
    fun stylusShortcut_pageDownTapUndoAndHoldLassoWithoutDoubleFire() {
        val sm = StylusShortcutStateMachine()
        val cfg = StylusShortcutConfig()

        // Short Tap PageDown -> UNDO
        assertNull(sm.onButtonDown(StylusButtonSlot.PAGE_DOWN, eventTimeMs = 100L, repeatCount = 0, config = cfg))
        val tap = sm.onButtonUp(StylusButtonSlot.PAGE_DOWN, cfg) as StylusShortcutEvent.TriggerAction
        assertEquals(StylusShortcutAction.UNDO, tap.action)
        assertFalse(tap.isHold)

        // Hold PageDown via Android repeatCount > 0 -> SELECT_LASSO once, release does NOT fire UNDO!
        assertNull(sm.onButtonDown(StylusButtonSlot.PAGE_DOWN, eventTimeMs = 500L, repeatCount = 0, config = cfg))
        val hold = sm.onButtonDown(StylusButtonSlot.PAGE_DOWN, eventTimeMs = 780L, repeatCount = 1, config = cfg)
        assertTrue(hold is StylusShortcutEvent.TriggerAction)
        hold as StylusShortcutEvent.TriggerAction
        assertEquals(StylusShortcutAction.SELECT_LASSO, hold.action)
        assertTrue(hold.isHold)
        assertNull(sm.onButtonUp(StylusButtonSlot.PAGE_DOWN, cfg))
    }

    @Test
    fun colorMath_hsvRoundTripAndHexParsing() {
        val samples = listOf(
            0xFF16CFFB.toInt() to "#16CFFB",
            0xFFFF1E42.toInt() to "#FF1E42",
            0xFF102A43.toInt() to "#102A43",
            0xFFFFFFFF.toInt() to "#FFFFFF",
            0xFF000000.toInt() to "#000000",
        )
        for ((argb, expectedHex) in samples) {
            assertEquals(expectedHex, ColorMath.toHexRgb(argb))
            assertEquals(argb, ColorMath.parseHexRgb(expectedHex))
            val hsv = ColorMath.argbToHsv(argb)
            val back = ColorMath.hsvToArgb(hsv.hue, hsv.saturation, hsv.value)
            assertEquals("HSV round-trip mismatch for $expectedHex", argb, back)
        }

        // 3-digit shorthand & invalid strings
        assertEquals(0xFFFF00AA.toInt(), ColorMath.parseHexRgb("#f0a"))
        assertEquals(0xFF16CFFB.toInt(), ColorMath.parseHexRgb("16cffb"))
        assertNull(ColorMath.parseHexRgb("#ZZZZZZ"))
        assertNull(ColorMath.parseHexRgb("12345"))
    }

    @Test
    fun strokeGeometry_viewportCullingBoundsCheck() {
        val stroke = VectorStroke(
            id = "culled-1",
            baseWidth = 4f,
            points = listOf(StrokePoint(100f, 200f), StrokePoint(180f, 260f)),
        )
        val bounds = StrokeGeometry.computeStrokeBounds(stroke)
        assertNotNull(bounds)
        assertTrue(StrokeGeometry.boundsIntersect(bounds!!, 150f, 220f, 400f, 500f))
        assertFalse(StrokeGeometry.boundsIntersect(bounds, 300f, 300f, 600f, 600f))
    }

    @Test
    fun strokeStabilizer_reducesHandJitterAndPreservesSharpCorners() {
        val stabilizer = com.velvetstorage.notes.engine.StrokeStabilizer()

        // Generate a slow horizontal stroke with high-frequency +/- 4pt hand tremor
        val jittery = (0..30).map { i ->
            val tremor = if (i % 2 == 0) 4.0f else -4.0f
            StrokePoint(x = 20f + i * 3.0f, y = 100f + tremor, pressure = 0.6f, dtMs = 12)
        }

        // Level 0f passes raw coordinates through untouched
        val rawPass = mutableListOf<StrokePoint>()
        rawPass.add(stabilizer.start(jittery.first()))
        for (i in 1 until jittery.size) {
            rawPass.add(stabilizer.filter(jittery[i], level = 0f))
        }
        val finishedRaw = stabilizer.finish(rawPass, level = 0f)
        assertEquals(jittery[5].y, finishedRaw[5].y, 0.001f)

        // Level 0.65f dramatically lowers vertical oscillation variance!
        val smoothPass = mutableListOf<StrokePoint>()
        smoothPass.add(stabilizer.start(jittery.first()))
        for (i in 1 until jittery.size) {
            smoothPass.add(stabilizer.filter(jittery[i], level = 0.65f))
        }
        val finishedSmooth = stabilizer.finish(smoothPass, level = 0.65f)
        val rawAvgDev = jittery.drop(2).dropLast(2).map { kotlin.math.abs(it.y - 100f) }.average()
        val smoothAvgDev = finishedSmooth.drop(2).dropLast(2).map { kotlin.math.abs(it.y - 100f) }.average()
        assertTrue(
            "Expected stabilizer to reduce jitter (raw=$rawAvgDev, smooth=$smoothAvgDev)",
            smoothAvgDev < rawAvgDev * 0.55,
        )

        // Sharp 90-degree corner is preserved by post-polish
        val sharpCorner = listOf(
            StrokePoint(0f, 0f),
            StrokePoint(40f, 0f),
            StrokePoint(80f, 0f),
            StrokePoint(80f, 40f),
            StrokePoint(80f, 80f),
        )
        val polishedCorner = com.velvetstorage.notes.engine.StrokeStabilizer.smoothCommittedPoints(sharpCorner, 0.8f)
        assertEquals(80f, polishedCorner[2].x, 0.01f)
        assertEquals(0f, polishedCorner[2].y, 0.01f)
    }
}
