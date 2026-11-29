package com.vitek.slicer.core

import kotlin.math.abs

/**
 * Draws extruded segments into an ARGB image.
 *
 * SliceJob feeds it every real extrusion move, so the thumbnails show the true toolpaths
 * (walls, infill, supports, brim) just like a desktop slicer preview.
 */
class ToolpathRaster(
    val width: Int,
    val height: Int,
    bounds: FloatArray,
    private val scale: Float,
    private val background: Int = 0xFF111318.toInt(),
) {
    val pixels = IntArray(width * height) { background }
    private val cx = (bounds[0] + bounds[2]) * 0.5f
    private val cy = (bounds[1] + bounds[3]) * 0.5f
    private val ox = width * 0.5f
    private val oy = height * 0.5f

    fun px(x: Float): Float = ox + (x - cx) * scale
    fun py(y: Float): Float = oy - (y - cy) * scale

    fun line(x0f: Float, y0f: Float, x1f: Float, y1f: Float, color: Int) {
        var x0 = Math.round(px(x0f))
        var y0 = Math.round(py(y0f))
        val x1 = Math.round(px(x1f))
        val y1 = Math.round(py(y1f))
        val dx = abs(x1 - x0)
        val dy = -abs(y1 - y0)
        val sx = if (x0 < x1) 1 else -1
        val sy = if (y0 < y1) 1 else -1
        var err = dx + dy
        var guard = 0
        while (guard++ < width * height + 4) {
            if (x0 in 0 until width && y0 in 0 until height) pixels[y0 * width + x0] = color
            if (x0 == x1 && y0 == y1) break
            val e2 = 2 * err
            if (e2 >= dy) { err += dy; x0 += sx }
            if (e2 <= dx) { err += dx; y0 += sy }
        }
    }

    fun fillAll(color: Int) {
        java.util.Arrays.fill(pixels, color)
    }

    fun save(file: java.io.File): Boolean = PreviewRenderer.savePng(width, height, pixels, file)
}
