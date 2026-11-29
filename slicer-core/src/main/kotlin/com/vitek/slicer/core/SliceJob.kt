package com.vitek.slicer.core

import java.io.File
import kotlin.math.ceil
import kotlin.math.max
import kotlin.math.min

/**
 * Turns a mesh into a printable G-code file.
 *
 * The mesh is sliced once, then the file is streamed layer by layer. Perimeters, infill, brim,
 * skirt and supports are generated from the layer contours; nothing keeps per-layer state except
 * the support grid, so memory stays flat on a phone.
 *
 * All coordinates written are offsets in the bed's plane: the model is shifted so that
 * [offsetX], [offsetY] become its own origin and its lowest point touches z = 0.
 */
class SliceJob(
    private val mesh: Mesh,
    private val settings: PrintSettings,
    private val bed: BedInfo,
    private val offsetX: Float = 0f,
    private val offsetY: Float = 0f,
    /** Prints only the first N layers; 0 = all. */
    private val maxLayers: Int = 0,
) {

    class Progress(
        val fraction: Float,
        val stage: String,
        val layer: Int,
        val layerCount: Int,
        val estimatedSeconds: Int = 0,
        val filamentMm: Double = 0.0,
    )

    class Outcome(
        val gcodeFile: File,
        val layers: Int,
        val filamentMm: Double,
        val estimatedSeconds: Int,
        val triangleCount: Int,
        val openContours: Int,
        val warnings: List<String>,
    )

    @Volatile
    var cancelled = false
        private set

    fun cancel() { cancelled = true }

    /** Thumbnail of the last sampled layer (ARGB, PREVIEW_SIZE²), for the UI. */
    var lastPreview: IntArray? = null
        private set

    /** Bounding box of the model as it will be printed (after centring), for the UI. */
    var placedBounds: BBox? = null
        private set

    /** XY offset that was applied to put the model on the bed. */
    var placedOffsetX: Float = 0f
        private set
    var placedOffsetY: Float = 0f
        private set



    fun run(
        gcodeFile: File,
        previewDir: File? = null,
        onProgress: (Progress) -> Unit = {},
    ): Outcome {
        if (cancelled) throw CancelledException()
        val warnings = ArrayList<String>()
        onProgress(Progress(0.01f, "Подготовка модели", 0, 0))

        val raw = mesh.bounds(includeRemovable = false)
        if (raw.isEmpty) throw SliceException("В модели нет геометрии")
        val zShift = -raw.minZ
        // Placement: the caller passes the model's XY offset on the bed. When it is left at 0
        // the model is auto-centred, which is what the UI wants by default.
        val placeX = if (offsetX == 0f && offsetY == 0f) {
            (bed.printableMinX + bed.printableMaxX) * 0.5f - (raw.minX + raw.maxX) * 0.5f
        } else offsetX
        val placeY = if (offsetX == 0f && offsetY == 0f) {
            (bed.printableMinY + bed.printableMaxY) * 0.5f - (raw.minY + raw.maxY) * 0.5f
        } else offsetY
        val moved = mesh.transformed(Transform3(tx = placeX, ty = placeY, tz = zShift))
        placedBounds = moved.bounds(includeRemovable = false)
        placedOffsetX = placeX
        placedOffsetY = placeY

        val lh = settings.layerHeight
        val result = Slicer(lh).slice(moved)
        if (result.layers.isEmpty()) throw SliceException("Модель не пересекает слои — проверьте размеры и высоту слоя")
        if (result.openSegments > 0) {
            warnings.add(
                "Модель не замкнута: ${result.openSegments} разрыв(а) контуров. " +
                    "Стенки в этих местах могут не сомкнуться — проверьте модель в ремонте меша."
            )
        }

        var layerCount = result.layers.size
        if (maxLayers > 0 && layerCount > maxLayers) {
            layerCount = maxLayers
            warnings.add("Быстрый режим: печатаются только первые $maxLayers слоёв")
        }
        onProgress(Progress(0.06f, "Нарезано слоёв: $layerCount", 0, layerCount))

        // ---- supports live on a coarse cell grid (2 mm cells are plenty for support shapes)
        val supportCell = maxOf(settings.lineWidth * 2f, 1.5f)
        val grid = LayerGrid.forBounds(moved.bounds(includeRemovable = false), supportCell, layerCount)
        for (i in 0 until layerCount) grid.rasterize(i, result.layers[i].contours)
        val planner = if (settings.supports) {
            SupportPlanner(grid).also { it.compute(layerCount) }
        } else null
        val clipBox = clipBoxOf(moved.bounds(includeRemovable = false), bed)
        val infillAngleStep = 1.5707964f // 90° between layers
        // A layer needs a solid top skin when the layer above shrinks noticeably. The coarse
        // mask grid is enough to detect this cheaply.
        val topSkinCells = BooleanArray(layerCount)
        run {
            val lookAhead = Math.max(1, Math.round(0.6f / lh))
            for (i in 0 until layerCount) {
                val top = i + lookAhead
                if (top >= layerCount) { topSkinCells[i] = true; continue }
                val here = grid.masks[i]
                val above = grid.masks[top]
                var diff = 0
                var idx = here.nextSetBit(0)
                while (idx >= 0) {
                    if (!above.get(idx)) { diff++; if (diff > SOLID_SKIN_CELLS) break }
                    idx = here.nextSetBit(idx + 1)
                }
                topSkinCells[i] = diff > SOLID_SKIN_CELLS
            }
        }

        val writer = GCodeWriter.open(gcodeFile, settings, bed)
        val lw = settings.lineWidth
        // The thumbnail is rendered at the model's waistline: the middle layer, which shows both
        // walls and infill at full size (top layers are just a dot).
        val previewLayer = if (layerCount > 4) layerCount / 2 else layerCount - 1

        // Toolpath previews are rendered from the actual extrusion moves.
        var raster: ToolpathRaster? = null
        var rasterLayer = -1
        var toolColor = COL_SHELL
        val modelBounds = moved.bounds(includeRemovable = false)
        val previewBox = floatArrayOf(modelBounds.minX, modelBounds.minY, modelBounds.maxX, modelBounds.maxY)
        val previewScale = PREVIEW_SIZE * 0.92f / maxOf(modelBounds.sizeX, modelBounds.sizeY, 0.5f)
        if (previewDir != null) {
            writer.extrusionListener = { x0, y0, x1, y1 ->
                raster?.line(x0, y0, x1, y1, toolColor)
            }
        }

        for (li in 0 until layerCount) {
            if (cancelled) {
                writer.finish()
                throw CancelledException()
            }
            if (li % 4 == 0 || li == layerCount - 1) {
                val f = 0.06f + 0.92f * (li + 1) / layerCount
                onProgress(Progress(f, "Слой ${li + 1} из $layerCount", li + 1, layerCount, writer.estimateSeconds, writer.filamentUsed))
            }

            val layer = result.layers[li]
            val thickness = if (li == 0) settings.firstLayerHeight else lh
            writer.startLayer(li * lh + thickness * 0.5f, li)
            writer.setFan(li >= settings.fanFromLayer)

            val contours = layer.contours
            val filledFlags = evenOddFilled(contours)
            val filledRings = ArrayList<Vec2Array>()
            for (ci in contours.indices) if (filledFlags[ci]) filledRings.add(contours[ci])

            if (previewDir != null && li == previewLayer) {
                raster = ToolpathRaster(PREVIEW_SIZE, PREVIEW_SIZE, previewBox, previewScale)
                rasterLayer = li
            }

            if (filledRings.isNotEmpty()) {
                toolColor = COL_SHELL
                // ---- first layer extras
                if (li == 0 && settings.skirtLoops > 0) {
                    toolColor = COL_SKIRT
                    skirt(writer, filledRings)
                    toolColor = COL_SHELL
                }
                if (li == 0 && settings.brimWidth > 0f) {
                    toolColor = COL_SKIRT
                    brim(writer, filledRings)
                    toolColor = COL_SHELL
                }

                // ---- perimeters
                val shells = arrayOfNulls<List<Vec2Array>>(settings.wallCount + 1)
                for (k in 0..settings.wallCount) {
                    shells[k] = offsetLayerRings(contours, filledFlags, k * lw)
                }
                var flip = li % 2 == 1
                for (k in settings.wallCount downTo 1) {
                    val rings = shells[k]
                    if (rings.isNullOrEmpty()) continue
                    // Outermost wall is the surface, so it gets its own (usually slower) speed.
                    val speed = if (k == 1) settings.outerWallSpeed else settings.innerWallSpeed
                    if (li > 0) writer.setRoleSpeed(speed)
                    printRings(writer, rings, flip)
                    flip = !flip
                }
                // Restore the general speed for anything printed after the walls.
                if (li > 0) writer.setRoleSpeed(settings.printSpeed)

                // ---- infill: sample lines over the interior after the walls
                if (settings.infillPercent > 0f) {
                    toolColor = COL_INFILL
                    val interior = offsetLayerRings(contours, filledFlags, settings.wallCount * lw)
                    if (interior.isNotEmpty()) {
                        val solid = li < BOTTOM_SKIN_MIN || topSkinCells[li]

                        if (solid) {
                            // Bottom/top skin: two perpendicular passes, chained to minimise travel.
                            val segs = Polygons.solidInfill(
                                interior, lw, clipBox,
                                floatArrayOf(0f, infillAngleStep / 2f),
                            )
                            printSegments(writer, segs.toArray())
                        } else {
                            val spacing = lw / settings.infillPercent.coerceIn(0.03f, 1f)
                            val segs = Polygons.patternInfill(
                                interior, settings.infillPattern, li, spacing, clipBox,
                            )
                            printSegments(writer, segs.toArray())
                        }
                    }
                    toolColor = COL_SHELL
                }
            }

            // ---- supports
            if (planner != null) {
                val segs = planner.supportSegments(li, 1f, li % 2 == 1)
                if (segs.isNotEmpty()) {
                    toolColor = COL_SUPPORT
                    writer.setRoleSpeed(settings.supportSpeed)
                    printSegments(writer, segs)
                    writer.setRoleSpeed(settings.printSpeed)
                    toolColor = COL_SHELL
                }
            }

            // ---- the preview of the sampled layer is complete now: save it and stop drawing
            if (previewDir != null && raster != null && rasterLayer == li) {
                lastPreview = raster.pixels
                raster.save(File(previewDir, "layer_%04d.png".format(li)))
                raster.save(File(previewDir, "thumbnail.png"))
                raster = null
            }
        }

        if (cancelled) {
            writer.finish()
            throw CancelledException()
        }
        writer.setFan(false)
        writer.finish()
        onProgress(Progress(1f, "Готово", layerCount, layerCount, writer.estimateSeconds, writer.filamentUsed))
        return Outcome(
            gcodeFile = gcodeFile,
            layers = layerCount,
            filamentMm = writer.filamentUsed,
            estimatedSeconds = writer.estimateSeconds,
            triangleCount = mesh.triangleCount,
            openContours = result.openSegments,
            warnings = warnings,
        )
    }

    // ------------------------------------------------------------------ primitives

    /**
     * Limits for generated infill, in absolute bed coordinates. The model is placed on the bed
     * before slicing, so this just keeps a model that is too big from sending the nozzle past
     * the printable area.
     */
    private fun clipBoxOf(bounds: BBox, bed: BedInfo): FloatArray {
        val minX = max(bounds.minX, bed.printableMinX)
        val minY = max(bounds.minY, bed.printableMinY)
        val maxX = min(bounds.maxX, bed.printableMaxX)
        val maxY = min(bounds.maxY, bed.printableMaxY)
        return floatArrayOf(minX, maxX, minY, maxY)
    }

    private fun printRings(writer: GCodeWriter, rings: List<Vec2Array>, startReversed: Boolean) {
        var reversed = startReversed
        for (ring in rings) {
            if (ring.size < 3) continue
            val n = ring.size
            if (!reversed) {
                writer.travelTo(ring.data[0], ring.data[1])
                for (i in 1 until n) writer.extrudeTo(ring.data[i * 2], ring.data[i * 2 + 1])
                writer.extrudeTo(ring.data[0], ring.data[1])
            } else {
                writer.travelTo(ring.data[(n - 1) * 2], ring.data[(n - 1) * 2 + 1])
                for (i in n - 2 downTo 0) writer.extrudeTo(ring.data[i * 2], ring.data[i * 2 + 1])
                writer.extrudeTo(ring.data[(n - 1) * 2], ring.data[(n - 1) * 2 + 1])
            }
            reversed = !reversed
        }
    }

    private fun printSegments(writer: GCodeWriter, segments: FloatArray) {
        var i = 0
        while (i + 3 < segments.size) {
            writer.travelTo(segments[i], segments[i + 1])
            writer.extrudeTo(segments[i + 2], segments[i + 3])
            i += 4
        }
    }

    private fun brim(writer: GCodeWriter, filled: List<Vec2Array>) {
        val loops = ceil(settings.brimWidth / settings.lineWidth).toInt()
        for (k in 1..loops) {
            val rings = ArrayList<Vec2Array>(filled.size)
            for (r in filled) rings.addAll(offsetRing(r, -k * settings.lineWidth))
            if (rings.isEmpty()) break
            printRings(writer, rings, k % 2 == 0)
        }
    }

    private fun skirt(writer: GCodeWriter, filled: List<Vec2Array>) {
        for (k in 1..settings.skirtLoops) {
            val dist = settings.skirtGap + (k - 1) * settings.lineWidth
            val rings = ArrayList<Vec2Array>(filled.size)
            for (r in filled) rings.addAll(offsetRing(r, -dist))
            if (rings.isEmpty()) continue
            printRings(writer, rings, false)
        }
    }

    companion object {
        const val PREVIEW_SIZE = 320
        /** Number of coarse cells whose top disappearance marks a layer as a top skin layer. */
        private const val SOLID_SKIN_CELLS = 4
        /** Top skin thickness, mm. */
        private const val TOP_SKIN_MM = 0.8f
        /** Number of layers printed solid at the bottom. */
        private const val BOTTOM_SKIN_MIN = 3
        private const val COL_SHELL = 0xFFF28C28.toInt()
        private const val COL_INFILL = 0xFFF7B455.toInt()
        private const val COL_SUPPORT = 0xFF6E8CB0.toInt()
        private const val COL_SKIRT = 0xFF77A86B.toInt()
    }
}

class SliceException(message: String) : Exception(message)
class CancelledException : Exception("Отменено")
