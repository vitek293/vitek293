package com.vitek.slicer.core

import java.util.BitSet

/**
 * Rasterises every layer's filled area into cells of [cell] mm and derives infill and supports
 * from those masks.
 *
 * Working on cells makes infill exact (even-odd holes are included), lets sparse infill avoid the
 * solid top/bottom skin, and keeps the cost linear in model area instead of quadratic.
 */
class LayerGrid(
    val minX: Float,
    val minY: Float,
    val cell: Float,
    val w: Int,
    val h: Int,
    val layerCount: Int,
) {
    /** Filled cells per layer (even-odd across contours, i.e. holes are cleared). */
    val masks: Array<BitSet> = Array(layerCount) { BitSet(w * h) }

    val maxX: Float get() = minX + w * cell
    val maxY: Float get() = minY + h * cell

    fun rasterize(layer: Int, contours: List<Vec2Array>) {
        val m = masks[layer]
        for (ring in contours) {
            if (ring.size < 3) continue
            val b = ring.bounds()
            if (b[0] > b[2]) continue
            val x0 = Math.max(0, ((b[0] - minX) / cell).toInt())
            val y0 = Math.max(0, ((b[1] - minY) / cell).toInt())
            val x1 = Math.min(w - 1, ((b[2] - minX) / cell).toInt())
            val y1 = Math.min(h - 1, ((b[3] - minY) / cell).toInt())
            if (x0 > x1 || y0 > y1) continue
            for (y in y0..y1) {
                val py = minY + (y + 0.5f) * cell
                val row = y * w
                for (x in x0..x1) {
                    val px = minX + (x + 0.5f) * cell
                    if (polygonContains(ring, px, py)) m.flip(row + x)
                }
            }
        }
    }

    fun copyOf(layer: Int): BitSet = masks[layer].clone() as BitSet

    /** Erosion with a square kernel of [radius] cells. */
    fun erode(src: BitSet, radius: Int): BitSet {
        if (radius <= 0) return src.clone() as BitSet
        var cur = src.clone() as BitSet
        repeat(radius) {
            val next = cur.clone() as BitSet
            for (y in 0 until h) {
                val row = y * w
                for (x in 0 until w) {
                    val i = row + x
                    if (!cur.get(i)) continue
                    var ok = true
                    if (x == 0 || y == 0 || x == w - 1 || y == h - 1) ok = false
                    if (ok && (!cur.get(i - 1) || !cur.get(i + 1) || !cur.get(i - w) || !cur.get(i + w))) ok = false
                    if (!ok) next.clear(i)
                }
            }
            cur = next
        }
        return cur
    }

    /** Dilation with a square kernel of [radius] cells. */
    fun dilate(src: BitSet, radius: Int): BitSet {
        if (radius <= 0) return src.clone() as BitSet
        var cur = src.clone() as BitSet
        repeat(radius) {
            val next = cur.clone() as BitSet
            for (y in 0 until h) {
                val row = y * w
                for (x in 0 until w) {
                    val i = row + x
                    if (cur.get(i)) continue
                    var hit = false
                    if (x > 0 && cur.get(i - 1)) hit = true
                    if (!hit && x < w - 1 && cur.get(i + 1)) hit = true
                    if (!hit && y > 0 && cur.get(i - w)) hit = true
                    if (!hit && y < h - 1 && cur.get(i + w)) hit = true
                    if (hit) next.set(i)
                }
            }
            cur = next
        }
        return cur
    }

    /**
     * Cells that need a solid skin on [layer]: the area of the model that has no material a few
     * layers above (top surfaces) — bottoms are handled by the caller (first layers).
     */
    fun topSkin(layer: Int, lookAhead: Int, grow: Int): BitSet {
        val out = masks[layer].clone() as BitSet
        for (k in 1..lookAhead) {
            val above = masks.getOrNull(layer + k) ?: BitSet(w * h)
            var i = out.nextSetBit(0)
            while (i >= 0) {
                if (above.get(i)) out.clear(i)
                i = out.nextSetBit(i + 1)
            }
            if (out.isEmpty) break
        }
        return if (grow > 0) dilate(out, grow) else out
    }

    // ------------------------------------------------------------------ infill rows

    /**
     * Emits zig-zag infill over [mask], limited to cells that are NOT in [exclude]
     * (the solid skin), with rows every [rowCells] cells.
     *
     * Even rows run along +X, odd rows along -X so the nozzle continues where it stopped.
     * When [diagonal] is set, rows are at 45° (slope 1).
     * Segments are returned as x0,y0,x1,y1 in model coordinates.
     */
    fun infillSegments(
        mask: BitSet,
        exclude: BitSet?,
        rowCells: Float,
        diagonal: Boolean,
    ): FloatList {
        val out = FloatList(2048)
        val stepCells = rowCells.coerceAtLeast(1f)
        // Endpoints are centres of the outermost filled cells plus half a line width, so each
        // line exactly covers its cells instead of leaving gaps at the ends.
        val endPad = 0.5f * cell

        fun runAt(cellIndex: Int): Boolean =
            mask.get(cellIndex) && (exclude == null || !exclude.get(cellIndex))

        // Walk lines of cells. Horizontal: rows every `stepCells` cells. Diagonal: 45° lines
        // spaced stepCells/sqrt(2) in y, so the perpendicular distance between lines is uniform.
        var flip = false
        if (diagonal) {
            val diagStep = (stepCells / 1.4142135f).coerceAtLeast(0.5f)
            var li = 0
            while (true) {
                val c = Math.round(li * diagStep).toInt() - (h - 1)
                li++
                if (c >= w) break
                var produced = false
                var x = Math.max(0, -c)
                while (x < w && x + c < h) {
                    if (!runAt((x + c) * w + x)) { x++; continue }
                    val sx = x
                    while (x < w && x + c < h && runAt((x + c) * w + x)) x++
                    val ex = x - 1
                    if (ex > sx) {
                        val ax = minX + (sx + 0.5f) * cell - endPad * 0.7071f
                        val ay = minY + (sx + c + 0.5f) * cell - endPad * 0.7071f
                        val bx = minX + (ex + 0.5f) * cell + endPad * 0.7071f
                        val by = minY + (ex + c + 0.5f) * cell + endPad * 0.7071f
                        if (flip) {
                            out.add(bx); out.add(by); out.add(ax); out.add(ay)
                        } else {
                            out.add(ax); out.add(ay); out.add(bx); out.add(by)
                        }
                        produced = true
                    }
                }
                if (produced) flip = !flip
            }
            return out
        }
        var li = 0
        while (true) {
            val y = Math.round(li * stepCells)
            li++
            if (y >= h) break
            val row = y * w
            val yy = minY + (y + 0.5f) * cell
            var produced = false
            var x = 0
            while (x < w) {
                if (!runAt(row + x)) { x++; continue }
                val sx = x
                while (x < w && runAt(row + x)) x++
                val a = minX + (sx + 0.5f) * cell - endPad
                // Line runs to the centre of the last filled cell, plus half a line end.
                val b = minX + (x - 0.5f) * cell + endPad
                if (b - a > cell * 0.3f) {
                    if (flip) {
                        out.add(b); out.add(yy); out.add(a); out.add(yy)
                    } else {
                        out.add(a); out.add(yy); out.add(b); out.add(yy)
                    }
                    produced = true
                }
            }
            if (produced) flip = !flip
        }
        return out
    }

    /** Cells that are set in [mask] but not in [other]. */
    fun difference(mask: BitSet, other: BitSet): BitSet {
        val r = mask.clone() as BitSet
        r.andNot(other)
        return r
    }

    fun union(a: BitSet, b: BitSet): BitSet {
        val r = a.clone() as BitSet
        r.or(b)
        return r
    }

    companion object {
        fun forBounds(bounds: BBox, cell: Float, layerCount: Int): LayerGrid {
            val pad = cell * 2f
            val minX = bounds.minX - pad
            val minY = bounds.minY - pad
            val w = Math.max(4, kotlin.math.ceil((bounds.sizeX + pad * 2f) / cell).toInt())
            val h = Math.max(4, kotlin.math.ceil((bounds.sizeY + pad * 2f) / cell).toInt())
            return LayerGrid(minX, minY, cell, w, h, layerCount)
        }
    }
}
