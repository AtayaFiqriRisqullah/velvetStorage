package com.velvetstorage.notes.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

/**
 * Authentic Persona 3 Reload (P3R) color tokens mirroring Velvet Storage Windows (`theme.py`):
 * Deep Sea-of-Souls oceanic blues, Electric Cyan Triad, pure white crisp headers,
 * and signature Crimson-Red accents — paired with distraction-free Xiaomi Notes canvas chrome.
 */
object VelvetColors {
    val BgAbyss = Color(0xFF020B1F)
    val BgRail = Color(0xFF05153A)
    val BgPanel = Color(0xFF071D4E)
    val BgCard = Color(0xFF0B296B)
    val BgSurface = Color(0xFF10378C)
    val BgSelected = Color(0xFF154BB8)

    val P3RCyan = Color(0xFF16CFFB)
    val P3RAqua = Color(0xFF51EEFC)
    val P3RSky = Color(0xFF7DE6FD)
    val P3RIce = Color(0xFF77FEFC)
    val P3RCerulean = Color(0xFF0E52E8)
    val P3RNavy = Color(0xFF041029)
    val P3RCrimson = Color(0xFFFF1E42)
    val P3RCrimsonBg = Color(0xFF3C0C22)

    val TextPrimary = Color(0xFFF0FAFF)
    val TextSecondary = Color(0xFF9AD3F5)
    val TextMuted = Color(0xFF6598C9)

    val BorderSubtle = Color(0xFF14428A)
    val BorderHighlight = Color(0xFF2EA9E8)

    val Mint = Color(0xFF4CF0C4)
    val MintBg = Color(0xFF08323A)
    val Amber = Color(0xFFFFC857)
    val AmberBg = Color(0xFF3A2A0B)

    // Curated Xiaomi-Notes style ink & highlighter presets
    val InkPresetsLightPaper = listOf(
        0xFF102A43.toInt(), // Deep Navy Black
        0xFF0E52E8.toInt(), // P3R Cobalt Blue
        0xFFE11D48.toInt(), // Crimson Correction Red
        0xFF0F766E.toInt(), // Academic Teal Green
        0xFF7C3AED.toInt(), // Violet Note Ink
        0xFFD97706.toInt(), // Warm Ochre
        0xFF475569.toInt(), // Graphite Gray
    )

    val InkPresetsDarkPaper = listOf(
        0xFFF0FAFF.toInt(), // Pure Ice White
        0xFF16CFFB.toInt(), // P3R Electric Cyan
        0xFFFF4D6D.toInt(), // Luminous Crimson
        0xFF4CF0C4.toInt(), // Aqua Mint
        0xFFFDE047.toInt(), // Bright Lemon
        0xFFC084FC.toInt(), // Lavender Glow
        0xFF9AD3F5.toInt(), // Sky Slate
    )

    val HighlighterPresets = listOf(
        0xFFFDE047.toInt(), // Classic Yellow
        0xFF51EEFC.toInt(), // P3R Cyan Glow
        0xFF86EFAC.toInt(), // Pastel Mint
        0xFFFDA4AF.toInt(), // Rose Pink
        0xFFFDBA74.toInt(), // Soft Peach
        0xFFD8B4FE.toInt(), // Soft Violet
    )
}

private val VelvetDarkScheme = darkColorScheme(
    primary = VelvetColors.P3RCyan,
    onPrimary = VelvetColors.P3RNavy,
    primaryContainer = VelvetColors.BgSelected,
    onPrimaryContainer = VelvetColors.TextPrimary,
    secondary = VelvetColors.P3RAqua,
    onSecondary = VelvetColors.P3RNavy,
    secondaryContainer = VelvetColors.BgSurface,
    onSecondaryContainer = VelvetColors.TextPrimary,
    tertiary = VelvetColors.P3RCrimson,
    onTertiary = Color.White,
    background = VelvetColors.BgAbyss,
    onBackground = VelvetColors.TextPrimary,
    surface = VelvetColors.BgPanel,
    onSurface = VelvetColors.TextPrimary,
    surfaceVariant = VelvetColors.BgCard,
    onSurfaceVariant = VelvetColors.TextSecondary,
    outline = VelvetColors.BorderSubtle,
    outlineVariant = VelvetColors.BorderHighlight,
    error = VelvetColors.P3RCrimson,
    onError = Color.White,
)

private val VelvetTypography = Typography(
    headlineMedium = TextStyle(
        fontWeight = FontWeight.ExtraBold,
        fontSize = 24.sp,
        letterSpacing = 0.5.sp,
    ),
    titleLarge = TextStyle(
        fontWeight = FontWeight.Bold,
        fontSize = 20.sp,
        letterSpacing = 0.2.sp,
    ),
    titleMedium = TextStyle(
        fontWeight = FontWeight.Bold,
        fontSize = 16.sp,
    ),
    bodyLarge = TextStyle(
        fontWeight = FontWeight.Normal,
        fontSize = 15.sp,
    ),
    bodyMedium = TextStyle(
        fontWeight = FontWeight.Normal,
        fontSize = 13.5.sp,
    ),
    labelLarge = TextStyle(
        fontWeight = FontWeight.SemiBold,
        fontSize = 13.sp,
        letterSpacing = 0.4.sp,
    ),
    labelSmall = TextStyle(
        fontWeight = FontWeight.SemiBold,
        fontSize = 11.sp,
        letterSpacing = 0.6.sp,
    ),
)

@Composable
fun VelvetNotesTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = VelvetDarkScheme,
        typography = VelvetTypography,
        content = content,
    )
}
