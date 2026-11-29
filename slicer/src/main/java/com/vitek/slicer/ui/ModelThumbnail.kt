package com.vitek.slicer.ui

import android.graphics.Bitmap
import com.vitek.slicer.core.Model3D

/**
 * Fast top-view silhouette of a model for the "model card".
 * Height is used for shading, so a sphere looks like a shaded disc and a tall part is brighter
 * on top — enough to recognise the object without a real 3D renderer.
 */
object ModelThumbnail {

    fun render(model: Model3D, size: Int = 512): Bitmap? {
        val bounds = model.bounds
        if (bounds.isEmpty) return null
        val scale = size * 0.9f / maxOf(bounds.sizeX, bounds.sizeY, 1f)
        val cx = (bounds.minX + bounds.maxX) * 0.5f
        val cy = (bounds.minY + bounds.maxY) * 0.5f
        val half = size / 2f
        val px = IntArray(size * size) { 0xFF14171C.toInt() }
        val zMin = bounds.minZ
        val zSpan = maxOf(bounds.maxZ - bounds.minZ, 0.001f)

        val pos = model.mesh.pos
        val removable = model.mesh.removable
        val triCount = model.mesh.triangleCount
        for (t in 0 until triCount) {
            if (removable?.get(t) == true) continue
            val b = t * 9
            val ax = (pos[b] - cx) * scale + half
            val ay = half - (pos[b + 1] - cy) * scale
            val bx = (pos[b + 3] - cx) * scale + half
            val by = half - (pos[b + 4] - cy) * scale
            val cxp = (pos[b + 6] - cx) * scale + half
            val cyp = half - (pos[b + 7] - cy) * scale
            val f = (((pos[b + 2] + pos[b + 5] + pos[b + 8]) / 3f - zMin) / zSpan).coerceIn(0f, 1f)
            val r = (0x55 + 0xA0 * f).toInt()
            val g = (0x3C + 0x5C * f).toInt()
            val bl = (0x22 + 0x1E * f).toInt()
            fillTriangle(px, size, ax, ay, bx, by, cxp, cyp, (0xFF shl 24) or (r shl 16) or (g shl 8) or bl)
        }
        return Bitmap.createBitmap(px, size, size, Bitmap.Config.ARGB_8888)
    }

    private fun fillTriangle(
        px: IntArray,
        size: Int,
        ax: Float,
        ay: Float,
        bx: Float,
        by: Float,
        cx: Float,
        cy: Float,
        color: Int,
    ) {
        val minX = maxOf(0, minOf(ax, bx, cx).toInt())
        val maxX = minOf(size - 1, maxOf(ax, bx, cx).toInt() + 1)
        val minY = maxOf(0, minOf(ay, by, cy).toInt())
        val maxY = minOf(size - 1, maxOf(ay, by, cy).toInt() + 1)
        if (minX > maxX || minY > maxY) return
        val d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if (kotlin.math.abs(d) < 1e-6f) return
        for (y in minY..maxY) {
            val py = y + 0.5f
            for (x in minX..maxX) {
                val pxc = x + 0.5f
                val l1 = ((by - cy) * (pxc - cx) + (cx - bx) * (py - cy)) / d
                val l2 = ((cy - ay) * (pxc - cx) + (ax - cx) * (py - cy)) / d
                val l3 = 1f - l1 - l2
                if (l1 >= -0.02f && l2 >= -0.02f && l3 >= -0.02f) px[y * size + x] = color
            }
        }
    }
}
