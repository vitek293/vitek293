package com.vitek.slicer.core

import java.util.BitSet

/**
 * Overhang-driven supports on the same cell grid as the infill.
 *
 * A cell needs support when the layer above has material where this layer does not. Support
 * columns grow downwards and never shrink, so every column either reaches the bed or stands on
 * the model. Model cells are excluded when printing, leaving supports hugging the surface.
 */
class SupportPlanner(private val grid: LayerGrid) {

    private var supported: Array<BitSet>? = null

    /** Plans supports for all [layerCount] layers of [grid]. */
    fun compute(layerCount: Int, marginCells: Int = 1) {
        val w = grid.w
        val h = grid.h
        val cols = arrayOfNulls<BitSet>(layerCount)
        cols[layerCount - 1] = BitSet(w * h)
        for (l in layerCount - 2 downTo 0) {
            val above = grid.masks[l + 1]
            val below = grid.masks[l]
            val overhang = above.clone() as BitSet
            overhang.andNot(below)
            if (marginCells > 0 && !overhang.isEmpty) {
                var d = grid.dilate(overhang, marginCells)
                // Keep only cells that are not already model material.
                d.andNot(below)
                overhang.clear()
                overhang.or(d)
            }
            val col = (cols[l + 1] ?: BitSet(w * h)).clone() as BitSet
            col.or(overhang)
            cols[l] = col
        }
        @Suppress("UNCHECKED_CAST")
        supported = cols as Array<BitSet>
    }

    /** Cells that receive support on this layer (model area removed). */
    fun supportMask(layer: Int): BitSet {
        val s = (supported?.getOrNull(layer) ?: BitSet(grid.w * grid.h)).clone() as BitSet
        s.andNot(grid.masks.getOrNull(layer) ?: BitSet(grid.w * grid.h))
        return s
    }

    /**
     * Support infill for one layer: dense zig-zag every [rowCells] cells, alternating direction
     * from layer to layer for a stable bond.
     */
    fun supportSegments(layer: Int, rowCells: Float, diagonal: Boolean): FloatArray {
        val mask = supportMask(layer)
        if (mask.isEmpty) return FloatArray(0)
        return grid.infillSegments(mask, null, rowCells, diagonal).toArray()
    }
}
