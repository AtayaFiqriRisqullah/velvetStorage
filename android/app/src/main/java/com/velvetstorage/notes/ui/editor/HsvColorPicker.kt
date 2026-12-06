package com.velvetstorage.notes.ui.editor

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.velvetstorage.notes.engine.ColorMath
import com.velvetstorage.notes.ui.theme.VelvetColors

/**
 * Full interactive HSV Pen Color Picker:
 * - 2D Saturation × Brightness (SV) gradient square
 * - 360° Hue rainbow slider
 * - Opacity slider
 * - Editable Hex input (`#16CFFB`) + live preview swatch
 * - Custom pinned Favorite Color Swatches (`+ Simpan`)
 */
@Composable
fun HsvPenColorPicker(
    selectedColorArgb: Int,
    opacity: Float,
    opacityRange: ClosedFloatingPointRange<Float>,
    presetColors: List<Int>,
    customFavorites: List<Int>,
    onColorSelected: (Int) -> Unit,
    onOpacityChanged: (Float) -> Unit,
    onPinFavoriteColor: (Int) -> Unit,
    onRemoveFavoriteColor: (Int) -> Unit,
    modifier: Modifier = Modifier,
) {
    val initialHsv = remember(selectedColorArgb) { ColorMath.argbToHsv(selectedColorArgb) }
    var hue by remember { mutableFloatStateOf(initialHsv.hue) }
    var saturation by remember { mutableFloatStateOf(initialHsv.saturation) }
    var value by remember { mutableFloatStateOf(initialHsv.value) }
    var hexText by remember { mutableStateOf(ColorMath.toHexRgb(selectedColorArgb)) }

    // Sync sliders when external preset/swatch changes selectedColorArgb
    LaunchedEffect(selectedColorArgb) {
        val currentComputed = ColorMath.hsvToArgb(hue, saturation, value)
        if ((currentComputed and 0x00FFFFFF) != (selectedColorArgb and 0x00FFFFFF)) {
            val h = ColorMath.argbToHsv(selectedColorArgb)
            if (h.saturation > 0.01f) hue = h.hue
            saturation = h.saturation
            value = h.value
        }
        val expectedHex = ColorMath.toHexRgb(selectedColorArgb)
        if (hexText.uppercase() != expectedHex) {
            hexText = expectedHex
        }
    }

    fun emitHsv(h: Float, s: Float, v: Float) {
        hue = h.coerceIn(0f, 360f)
        saturation = s.coerceIn(0f, 1f)
        value = v.coerceIn(0f, 1f)
        val argb = ColorMath.hsvToArgb(hue, saturation, value)
        hexText = ColorMath.toHexRgb(argb)
        onColorSelected(argb)
    }

    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        // 1. Preset + Custom Pinned Swatches Row
        Row(
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier.horizontalScroll(rememberScrollState()),
        ) {
            presetColors.forEach { argb ->
                val active = (selectedColorArgb and 0x00FFFFFF) == (argb and 0x00FFFFFF)
                Box(
                    modifier = Modifier
                        .size(28.dp)
                        .clip(CircleShape)
                        .background(Color(argb))
                        .border(
                            width = if (active) 2.5.dp else 1.dp,
                            color = if (active) VelvetColors.P3RCyan else Color.White.copy(alpha = 0.5f),
                            shape = CircleShape,
                        )
                        .clickable { onColorSelected(argb) },
                )
            }

            if (customFavorites.isNotEmpty()) {
                Box(
                    modifier = Modifier
                        .width(1.dp)
                        .height(20.dp)
                        .background(VelvetColors.BorderSubtle),
                )
                customFavorites.forEach { argb ->
                    val active = (selectedColorArgb and 0x00FFFFFF) == (argb and 0x00FFFFFF)
                    Box(modifier = Modifier.size(30.dp)) {
                        Box(
                            modifier = Modifier
                                .size(28.dp)
                                .align(Alignment.Center)
                                .clip(CircleShape)
                                .background(Color(argb))
                                .border(
                                    width = if (active) 2.5.dp else 1.2.dp,
                                    color = if (active) VelvetColors.P3RCyan else VelvetColors.P3RAqua.copy(alpha = 0.7f),
                                    shape = CircleShape,
                                )
                                .clickable { onColorSelected(argb) },
                        )
                        Box(
                            modifier = Modifier
                                .size(13.dp)
                                .align(Alignment.TopEnd)
                                .clip(CircleShape)
                                .background(VelvetColors.BgAbyss)
                                .clickable { onRemoveFavoriteColor(argb) },
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                imageVector = Icons.Default.Close,
                                contentDescription = "Hapus favorit",
                                tint = VelvetColors.TextSecondary,
                                modifier = Modifier.size(9.dp),
                            )
                        }
                    }
                }
            }

            // Pin current custom color to favorites
            Surface(
                onClick = { onPinFavoriteColor(selectedColorArgb) },
                shape = RoundedCornerShape(14.dp),
                color = VelvetColors.BgSurface,
                border = BorderStroke(1.dp, VelvetColors.P3RCyan.copy(alpha = 0.65f)),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 5.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(3.dp),
                ) {
                    Icon(Icons.Default.Add, null, tint = VelvetColors.P3RCyan, modifier = Modifier.size(14.dp))
                    Text("Simpan", color = VelvetColors.P3RIce, fontSize = 11.sp, fontWeight = FontWeight.Bold)
                }
            }
        }

        // 2. Interactive 2D Saturation × Brightness (SV) Gradient Square
        val pureHueColor = remember(hue) { Color(ColorMath.hsvToArgb(hue, 1f, 1f)) }
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(132.dp)
                .clip(RoundedCornerShape(12.dp))
                .border(1.dp, VelvetColors.BorderHighlight.copy(alpha = 0.6f), RoundedCornerShape(12.dp))
                .pointerInput(hue) {
                    detectTapGestures { offset ->
                        val s = (offset.x / size.width.coerceAtLeast(1)).coerceIn(0f, 1f)
                        val v = (1f - offset.y / size.height.coerceAtLeast(1)).coerceIn(0f, 1f)
                        emitHsv(hue, s, v)
                    }
                }
                .pointerInput(hue) {
                    detectDragGestures { change, _ ->
                        change.consume()
                        val s = (change.position.x / size.width.coerceAtLeast(1)).coerceIn(0f, 1f)
                        val v = (1f - change.position.y / size.height.coerceAtLeast(1)).coerceIn(0f, 1f)
                        emitHsv(hue, s, v)
                    }
                },
        ) {
            Canvas(modifier = Modifier.matchParentSize()) {
                // Horizontal: White -> Pure Hue
                drawRect(
                    brush = Brush.horizontalGradient(
                        colors = listOf(Color.White, pureHueColor),
                    ),
                )
                // Vertical: Transparent -> Black
                drawRect(
                    brush = Brush.verticalGradient(
                        colors = listOf(Color.Transparent, Color.Black),
                    ),
                )
                // Crisp target reticle
                val cx = saturation * size.width
                val cy = (1f - value) * size.height
                drawCircle(
                    color = Color.Black.copy(alpha = 0.6f),
                    radius = 10.dp.toPx(),
                    center = Offset(cx, cy),
                    style = Stroke(width = 3.dp.toPx()),
                )
                drawCircle(
                    color = Color.White,
                    radius = 8.dp.toPx(),
                    center = Offset(cx, cy),
                    style = Stroke(width = 2.dp.toPx()),
                )
            }
        }

        // 3. 360° Hue Rainbow Bar
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(22.dp)
                .clip(RoundedCornerShape(11.dp))
                .border(1.dp, VelvetColors.BorderSubtle, RoundedCornerShape(11.dp))
                .pointerInput(saturation, value) {
                    detectTapGestures { offset ->
                        val h = (offset.x / size.width.coerceAtLeast(1)).coerceIn(0f, 1f) * 360f
                        emitHsv(h, saturation, value)
                    }
                }
                .pointerInput(saturation, value) {
                    detectDragGestures { change, _ ->
                        change.consume()
                        val h = (change.position.x / size.width.coerceAtLeast(1)).coerceIn(0f, 1f) * 360f
                        emitHsv(h, saturation, value)
                    }
                },
        ) {
            Canvas(modifier = Modifier.matchParentSize()) {
                drawRect(
                    brush = Brush.horizontalGradient(
                        colors = listOf(
                            Color(0xFFFF0000),
                            Color(0xFFFFFF00),
                            Color(0xFF00FF00),
                            Color(0xFF00FFFF),
                            Color(0xFF0000FF),
                            Color(0xFFFF00FF),
                            Color(0xFFFF0000),
                        ),
                    ),
                )
                val x = (hue / 360f).coerceIn(0f, 1f) * size.width
                drawCircle(
                    color = Color.White,
                    radius = 9.dp.toPx(),
                    center = Offset(x, size.height * 0.5f),
                )
                drawCircle(
                    color = Color(ColorMath.hsvToArgb(hue, 1f, 1f)),
                    radius = 6.dp.toPx(),
                    center = Offset(x, size.height * 0.5f),
                )
            }
        }

        // 4. Opacity Slider + Live Preview + Editable Hex Field
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            // Live color preview with opacity applied
            Box(
                modifier = Modifier
                    .size(36.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .background(Color.White)
                    .border(1.5.dp, VelvetColors.P3RCyan, RoundedCornerShape(10.dp)),
            ) {
                Box(
                    modifier = Modifier
                        .matchParentSize()
                        .background(Color(selectedColorArgb).copy(alpha = opacity.coerceIn(0.1f, 1f))),
                )
            }

            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "Opasitas: ${(opacity * 100).toInt()}%",
                    color = VelvetColors.TextSecondary,
                    fontSize = 11.sp,
                )
                Slider(
                    value = opacity.coerceIn(opacityRange.start, opacityRange.endInclusive),
                    onValueChange = onOpacityChanged,
                    valueRange = opacityRange,
                    colors = SliderDefaults.colors(
                        thumbColor = VelvetColors.P3RCyan,
                        activeTrackColor = VelvetColors.P3RCyan,
                    ),
                    modifier = Modifier.height(26.dp),
                )
            }

            OutlinedTextField(
                value = hexText,
                onValueChange = { raw ->
                    val cleaned = raw.take(7)
                    hexText = cleaned
                    ColorMath.parseHexRgb(cleaned)?.let { parsed ->
                        val hsv = ColorMath.argbToHsv(parsed)
                        if (hsv.saturation > 0.01f) hue = hsv.hue
                        saturation = hsv.saturation
                        value = hsv.value
                        onColorSelected(parsed)
                    }
                },
                singleLine = true,
                label = { Text("Hex", fontSize = 10.sp) },
                colors = OutlinedTextFieldDefaults.colors(
                    focusedBorderColor = VelvetColors.P3RCyan,
                    unfocusedBorderColor = VelvetColors.BorderSubtle,
                    focusedTextColor = Color.White,
                    unfocusedTextColor = VelvetColors.TextPrimary,
                ),
                modifier = Modifier.width(106.dp),
            )
        }
    }
}
