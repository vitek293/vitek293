package com.vitek.slicer.core

import java.io.File
import java.util.zip.CRC32
import java.util.zip.Deflater
import kotlin.math.abs

/**
 * Rasterises layers into ARGB buffers and writes PNG files.
 *
 * Deliberately avoids java.awt.Graphics2D and javax.imageio: neither exists on Android, and
 * the previews must be produced by the very same code on the phone and in desktop tests.
 */
object PreviewRenderer {

    class Palette(
        val background: Int = 0xFF111318.toInt(),
        val shell: Int = 0xFFF28C28.toInt(),
        val infill: Int = 0xFFF7B455.toInt(),
        val grid: Int = 0xFF2A2F38.toInt(),
    )

    val default = Palette()

    /** Fills [rings] (even-odd) into an image of [width]x[height]. */
    fun renderLayer(
        width: Int,
        height: Int,
        rings: List<Vec2Array>,
        filledFlags: BooleanArray,
        bounds: FloatArray,
        scale: Float,
        palette: Palette = default,
    ): IntArray {
        val px = IntArray(width * height) { palette.background }
        if (width <= 2 || height <= 2 || rings.isEmpty()) return px
        val cx = (bounds[0] + bounds[2]) * 0.5f
        val cy = (bounds[1] + bounds[3]) * 0.5f
        val ox = width * 0.5f
        val oy = height * 0.5f

        // Scanline coverage: for every pixel row collect crossings of all filled rings.
        val edges = ArrayList<FloatArray>()
        var edgeCount = 0
        for (i in rings.indices) {
            if (filledFlags.getOrNull(i) == false) continue
            val r = rings[i]
            val n = r.size
            if (n < 3) continue
            for (k in 0 until n) {
                val j = (k + 1) % n
                edges.add(
                    floatArrayOf(
                        ox + (r.data[k * 2] - cx) * scale, oy - (r.data[k * 2 + 1] - cy) * scale,
                        ox + (r.data[j * 2] - cx) * scale, oy - (r.data[j * 2 + 1] - cy) * scale,
                    )
                )
                edgeCount++
            }
        }
        if (edgeCount == 0) return px
        val xs = FloatArray(edgeCount)
        for (y in 0 until height) {
            val scanY = y + 0.5f
            var n = 0
            for (e in edges) {
                val ya = e[1]
                val yb = e[3]
                if ((ya <= scanY && yb > scanY) || (yb <= scanY && ya > scanY)) {
                    val t = (scanY - ya) / (yb - ya)
                    xs[n++] = e[0] + (e[2] - e[0]) * t
                }
            }
            if (n < 2) continue
            java.util.Arrays.sort(xs, 0, n)
            var i = 0
            val row = y * width
            while (i + 1 < n) {
                val x0 = Math.round(xs[i]).coerceIn(0, width - 1)
                val x1 = Math.round(xs[i + 1]).coerceIn(0, width - 1)
                for (x in x0 until x1) px[row + x] = palette.shell
                i += 2
            }
        }
        return px
    }

    /**
     * Isometric-ish stack of all layers: every layer is drawn as a tile lifted by a fraction of
     * a pixel, blended from dark (bottom) to bright (top).
     */
    fun renderStack(
        width: Int,
        height: Int,
        layers: List<Layer>,
        palette: Palette = default,
        maxTiles: Int = 80,
    ): IntArray {
        val px = IntArray(width * height) { palette.background }
        val nonEmpty = layers.filter { it.contours.isNotEmpty() }
        if (nonEmpty.isEmpty()) return px
        val allRings = nonEmpty.flatMap { it.contours }
        val b = ringBounds(allRings)
        if (b[0] > b[2]) return px
        val cx = (b[0] + b[2]) * 0.5f
        val cy = (b[1] + b[3]) * 0.5f
        val scale = minOf(width * 0.86f / maxOf(b[2] - b[0], 1f), height * 0.86f / maxOf(b[3] - b[1], 1f))
        val ox = width * 0.5f
        val oy = height * 0.5f
        val stride = Math.max(1, nonEmpty.size / maxTiles)
        var i = 0
        var shown = 0
        val total = nonEmpty.size
        while (i < total) {
            val layer = nonEmpty[i]
            val t = if (total <= 1) 1f else i.toFloat() / (total - 1)
            // Lift tiles towards the top of the image a little (fake height) and blend colour.
            val lift = (t - 0.5f) * height * 0.06f
            val col = blend(palette.infill, palette.shell, t)
            fillRings(px, width, height, layer.contours, ox, oy + lift, cx, cy, scale, col)
            i += stride
            shown++
        }
        if (shown == 0) fillRings(px, width, height, nonEmpty[0].contours, ox, oy, cx, cy, scale, palette.shell)
        return px
    }

    private fun fillRings(
        px: IntArray,
        width: Int,
        height: Int,
        rings: List<Vec2Array>,
        ox: Float,
        oy: Float,
        cx: Float,
        cy: Float,
        scale: Float,
        color: Int,
    ) {
        val edges = ArrayList<FloatArray>(rings.size * 16)
        for (r in rings) {
            val n = r.size
            if (n < 3) continue
            for (k in 0 until n) {
                val j = (k + 1) % n
                edges.add(
                    floatArrayOf(
                        ox + (r.data[k * 2] - cx) * scale, oy - (r.data[k * 2 + 1] - cy) * scale,
                        ox + (r.data[j * 2] - cx) * scale, oy - (r.data[j * 2 + 1] - cy) * scale,
                    )
                )
            }
        }
        if (edges.isEmpty()) return
        val xs = FloatArray(edges.size)
        val r = (color shr 16) and 0xff
        val g = (color shr 8) and 0xff
        val bcol = color and 0xff
        for (y in 0 until height) {
            val scanY = y + 0.5f
            var n = 0
            for (e in edges) {
                val ya = e[1]
                val yb = e[3]
                if ((ya <= scanY && yb > scanY) || (yb <= scanY && ya > scanY)) {
                    val t = (scanY - ya) / (yb - ya)
                    xs[n++] = e[0] + (e[2] - e[0]) * t
                }
            }
            if (n < 2) continue
            java.util.Arrays.sort(xs, 0, n)
            var i = 0
            val row = y * width
            while (i + 1 < n) {
                val x0 = Math.round(xs[i]).coerceIn(0, width - 1)
                val x1 = Math.round(xs[i + 1]).coerceIn(0, width - 1)
                for (x in x0 until x1) {
                    px[row + x] = (0xff shl 24) or (r shl 16) or (g shl 8) or bcol
                }
                i += 2
            }
        }
    }

    private fun blend(a: Int, b: Int, t: Float): Int {
        val ar = (a shr 16) and 0xff; val ag = (a shr 8) and 0xff; val ab = a and 0xff
        val br = (b shr 16) and 0xff; val bg = (b shr 8) and 0xff; val bb = b and 0xff
        val r = (ar + (br - ar) * t).toInt()
        val g = (ag + (bg - ag) * t).toInt()
        val bl = (ab + (bb - ab) * t).toInt()
        return (0xff shl 24) or (r shl 16) or (g shl 8) or bl
    }

    // ------------------------------------------------------------------ PNG

    /** Encodes an ARGB buffer as a PNG (RGBA8, filter 0) using java.util.zip.Deflater. */
    fun encodePng(width: Int, height: Int, argb: IntArray): ByteArray {
        val stride = width * 4 + 1
        val raw = ByteArray(stride * height)
        var o = 0
        for (y in 0 until height) {
            raw[o++] = 0 // filter type: none
            for (x in 0 until width) {
                val c = argb[y * width + x]
                raw[o++] = ((c shr 16) and 0xff).toByte()
                raw[o++] = ((c shr 8) and 0xff).toByte()
                raw[o++] = (c and 0xff).toByte()
                raw[o++] = 0xff.toByte()
            }
        }
        val deflater = Deflater(6)
        deflater.setInput(raw)
        deflater.finish()
        val chunk = ByteArray(1 shl 16)
        val z = java.io.ByteArrayOutputStream(raw.size / 3)
        while (!deflater.finished()) {
            val n = deflater.deflate(chunk)
            z.write(chunk, 0, n)
        }
        deflater.end()
        val compressed = z.toByteArray()

        val out = java.io.ByteArrayOutputStream(compressed.size + 128)
        out.write(byteArrayOf(0x89.toByte(), 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A))
        val ihdr = java.io.ByteArrayOutputStream(13)
        writeInt(ihdr, width)
        writeInt(ihdr, height)
        ihdr.write(8)   // bit depth
        ihdr.write(6)   // colour type: RGBA
        ihdr.write(0)   // compression
        ihdr.write(0)   // filter
        ihdr.write(0)   // interlace
        writeChunk(out, "IHDR", ihdr.toByteArray())
        writeChunk(out, "IDAT", compressed)
        writeChunk(out, "IEND", ByteArray(0))
        return out.toByteArray()
    }

    fun savePng(width: Int, height: Int, argb: IntArray, file: File): Boolean = try {
        file.parentFile?.mkdirs()
        file.writeBytes(encodePng(width, height, argb))
        true
    } catch (e: Exception) {
        false
    }

    private fun writeInt(out: java.io.ByteArrayOutputStream, v: Int) {
        out.write((v ushr 24) and 0xff)
        out.write((v ushr 16) and 0xff)
        out.write((v ushr 8) and 0xff)
        out.write(v and 0xff)
    }

    private fun writeChunk(out: java.io.ByteArrayOutputStream, type: String, data: ByteArray) {
        writeInt(out, data.size)
        val t = type.toByteArray(Charsets.US_ASCII)
        out.write(t)
        out.write(data)
        val crc = CRC32()
        crc.update(t)
        crc.update(data)
        writeInt(out, crc.value.toInt())
    }

    /** Max deviation helper used by the tests. */
    fun maxDiff(a: Int, b: Int): Int = abs(((a shr 16) and 0xff) - ((b shr 16) and 0xff))
}
