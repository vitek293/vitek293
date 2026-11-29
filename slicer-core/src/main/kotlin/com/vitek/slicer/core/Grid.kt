package com.vitek.slicer.core

/**
 * Uniform cell grid over the model footprint.
 * Each cell is split in two triangles (diagonal from bottom-left to top-right) so that a
 * segment inside one cell can be clipped exactly against a triangle outline.
 */
class CellGrid(
    minX: Float,
    minY: Float,
    val cell: Float,
    val w: Int,
    val h: Int,
) {
    val minX = minX
    val minY = minY
    val maxX = minX + w * cell
    val maxY = minY + h * cell

    fun cellIndex(x: Float, y: Float): Int {
        val cx = ((x - minX) / cell).toInt()
        val cy = ((y - minY) / cell).toInt()
        if (cx < 0 || cy < 0 || cx >= w || cy >= h) return -1
        return cy * w + cx
    }

    fun cellX(i: Int) = minX + (i % w + 0.5f) * cell
    fun cellY(i: Int) = minY + (i / w + 0.5f) * cell

    /** Marks cells whose centre is inside the ring. */
    fun rasterizeRing(ring: Vec2Array, target: BooleanArray) {
        val b = ring.bounds()
        if (b[0] > b[2]) return
        val x0 = Math.max(0, ((b[0] - minX) / cell).toInt())
        val y0 = Math.max(0, ((b[1] - minY) / cell).toInt())
        val x1 = Math.min(w - 1, ((b[2] - minX) / cell).toInt())
        val y1 = Math.min(h - 1, ((b[3] - minY) / cell).toInt())
        for (y in y0..y1) {
            val py = minY + (y + 0.5f) * cell
            val row = y * w
            for (x in x0..x1) {
                val px = minX + (x + 0.5f) * cell
                if (polygonContains(ring, px, py)) target[row + x] = true
            }
        }
    }

    fun rasterizeEvenOdd(rings: List<Vec2Array>, target: BooleanArray) {
        for (r in rings) if (r.size >= 3) rasterizeRing(r, target)
    }

    /**
     * Clips the segment a->b so that only the part inside the cell is kept.
     * Returns null when the segment misses the cell.
     */
    fun clipToCell(ax: Float, ay: Float, bx: Float, by: Float, cellIndex: Int): FloatArray? {
        val x0 = minX + (cellIndex % w) * cell
        val y0 = minY + (cellIndex / w) * cell
        val x1 = x0 + cell
        val y1 = y0 + cell
        // Liang–Barsky against the four walls.
        var t0 = 0f
        var t1 = 1f
        val dx = bx - ax
        val dy = by - ay
        fun clip(p: Float, q: Float): Boolean {
            if (p == 0f) return q >= 0f
            val r = q / p
            if (p < 0f) {
                if (r > t1) return false
                if (r > t0) t0 = r
            } else {
                if (r < t0) return false
                if (r < t1) t1 = r
            }
            return true
        }
        if (!clip(-dx, ax - x0)) return null
        if (!clip(dx, x1 - ax)) return null
        if (!clip(-dy, ay - y0)) return null
        if (!clip(dy, y1 - ay)) return null
        if (t1 - t0 < 1e-7f) return null
        val sx = ax + dx * t0
        val sy = ay + dy * t0
        val ex = ax + dx * t1
        val ey = ay + dy * t1
        val mx = (sx + ex) * 0.5f
        val my = (sy + ey) * 0.5f
        // Inside the cell rectangle and on the correct side of the diagonal (higher triangle).
        if (mx - x0 + my - y0 > cell) return null
        return floatArrayOf(sx, sy, ex, ey)
    }
}
