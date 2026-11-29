package com.vitek.slicer.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

val Orange = Color(0xFFF28C28)
val OrangeLight = Color(0xFFF7B455)
val OrangeDim = Color(0xFF9C6420)
val Bg = Color(0xFF0F1115)
val Surface = Color(0xFF171A21)
val SurfaceHigh = Color(0xFF1F232C)
val TextPrimary = Color(0xFFF2F3F5)
val TextSecondary = Color(0xFF9AA1AC)
val AccentBlue = Color(0xFF6E8CB0)

private val scheme = darkColorScheme(
    primary = Orange,
    onPrimary = Color(0xFF1A1205),
    primaryContainer = OrangeDim,
    secondary = OrangeLight,
    background = Bg,
    onBackground = TextPrimary,
    surface = Surface,
    onSurface = TextPrimary,
    surfaceVariant = SurfaceHigh,
    onSurfaceVariant = TextSecondary,
    outline = Color(0xFF3A404B),
)

@Composable
fun SlicerTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = scheme, content = content)
}
