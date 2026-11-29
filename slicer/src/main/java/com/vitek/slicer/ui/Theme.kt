package com.vitek.slicer.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

val Orange = Color(0xFFF28C28)
val OrangeLight = Color(0xFFF7B455)
val OrangeDim = Color(0xFF9C6420)
val Bg = Color(0xFF0F1115)
val Card = Color(0xFF171A21)
val CardHigh = Color(0xFF1F232C)
val TextMain = Color(0xFFF2F3F5)
val TextDim = Color(0xFF9AA1AC)
val AccentBlue = Color(0xFF6E8CB0)

private val scheme = darkColorScheme(
    primary = Orange,
    onPrimary = Color(0xFF1A1205),
    primaryContainer = OrangeDim,
    secondary = OrangeLight,
    background = Bg,
    onBackground = TextMain,
    surface = Card,
    onSurface = TextMain,
    surfaceVariant = CardHigh,
    onSurfaceVariant = TextDim,
    outline = Color(0xFF3A404B),
)

@Composable
fun SlicerTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = scheme, content = content)
}
