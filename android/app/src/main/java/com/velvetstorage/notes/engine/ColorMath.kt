package com.velvetstorage.notes.engine

import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

data class HsvColor(
    val hue: Float,        // 0..360
    val saturation: Float, // 0..1
    val value: Float,      // 0..1
)

/**
 * Pure Kotlin HSV <-> ARGB & Hex conversion utilities (zero android.graphics dependency
 * so color math is 100% unit-testable on JVM and shared cleanly across Compose & Canvas).
 */
object ColorMath {

    fun argbToHsv(argb: Int): HsvColor {
        val r = ((argb ushr 16) and 0xFF) / 255f
        val g = ((argb ushr 8) and 0xFF) / 255f
        val b = (argb and 0xFF) / 255f

        val maxC = max(r, max(g, b))
        val minC = min(r, min(g, b))
        val delta = maxC - minC

        val hue = when {
            delta < 1e-5f -> 0f
            maxC == r -> 60f * (((g - b) / delta) % 6f)
            maxC == g -> 60f * (((b - r) / delta) + 2f)
            else -> 60f * (((r - g) / delta) + 4f)
        }.let { if (it < 0f) it + 360f else it }

        val sat = if (maxC < 1e-5f) 0f else delta / maxC
        return HsvColor(
            hue = hue.coerceIn(0f, 360f),
            saturation = sat.coerceIn(0f, 1f),
            value = maxC.coerceIn(0f, 1f),
        )
    }

    fun hsvToArgb(hue: Float, saturation: Float, value: Float, alpha: Int = 255): Int {
        val h = ((hue % 360f) + 360f) % 360f
        val s = saturation.coerceIn(0f, 1f)
        val v = value.coerceIn(0f, 1f)

        val c = v * s
        val x = c * (1f - abs(((h / 60f) % 2f) - 1f))
        val m = v - c

        val (rf, gf, bf) = when {
            h < 60f -> Triple(c, x, 0f)
            h < 120f -> Triple(x, c, 0f)
            h < 180f -> Triple(0f, c, x)
            h < 240f -> Triple(0f, x, c)
            h < 300f -> Triple(x, 0f, c)
            else -> Triple(c, 0f, x)
        }

        val r = ((rf + m) * 255f).roundToInt().coerceIn(0, 255)
        val g = ((gf + m) * 255f).roundToInt().coerceIn(0, 255)
        val b = ((bf + m) * 255f).roundToInt().coerceIn(0, 255)
        val a = alpha.coerceIn(0, 255)
        return (a shl 24) or (r shl 16) or (g shl 8) or b
    }

    fun toHexRgb(argb: Int): String {
        val rgb = argb and 0x00FFFFFF
        return "#%06X".format(rgb)
    }

    fun parseHexRgb(raw: String): Int? {
        val cleaned = raw.trim().removePrefix("#").uppercase()
        if (cleaned.length == 6 && cleaned.all { it in '0'..'9' || it in 'A'..'F' }) {
            val rgb = cleaned.toIntOrNull(16) ?: return null
            return (0xFF shl 24) or rgb
        }
        if (cleaned.length == 3 && cleaned.all { it in '0'..'9' || it in 'A'..'F' }) {
            val r = cleaned[0].digitToInt(16) * 17
            val g = cleaned[1].digitToInt(16) * 17
            val b = cleaned[2].digitToInt(16) * 17
            return (0xFF shl 24) or (r shl 16) or (g shl 8) or b
        }
        return null
    }
}
