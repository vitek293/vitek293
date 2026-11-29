package com.vitek.slicer.core

/**
 * A layer contour: a list of closed polygons. Even-odd nesting gives holes (a hole is a
 * polygon fully inside another polygon that is itself filled).
 */
class Layer(val z: Float, val contours: List<Vec2Array>) {
    val isEmpty: Boolean get() = contours.isEmpty()
}

/** Compact polygon: flat x/y pairs, implicitly closed (last point connects back to first). */
class Vec2Array(val data: FloatArray) {
    val size: Int get() = data.size / 2

    fun x(i: Int) = data[i * 2]
    fun y(i: Int) = data[i * 2 + 1]
    fun get(i: Int) = Vec2(data[i * 2], data[i * 2 + 1])

    /** Signed area; positive = counter-clockwise in model space. */
    fun signedArea(): Float {
        var a = 0.0
        val n = size
        for (i in 0 until n) {
            val j = (i + 1) % n
            a += data[i * 2].toDouble() * data[j * 2 + 1] - data[j * 2].toDouble() * data[i * 2 + 1]
        }
        return (a * 0.5).toFloat()
    }

    /** Bounding box as [minX, minY, maxX, maxY]. */
    fun bounds(): FloatArray {
        var minX = Float.POSITIVE_INFINITY; var minY = Float.POSITIVE_INFINITY
        var maxX = Float.NEGATIVE_INFINITY; var maxY = Float.NEGATIVE_INFINITY
        val n = size
        for (i in 0 until n) {
            val x = data[i * 2]; val y = data[i * 2 + 1]
            if (x < minX) minX = x; if (x > maxX) maxX = x
            if (y < minY) minY = y; if (y > maxY) maxY = y
        }
        return floatArrayOf(minX, minY, maxX, maxY)
    }

    companion object {
        fun fromPoints(points: List<Vec2>): Vec2Array {
            val a = FloatArray(points.size * 2)
            for (i in points.indices) {
                a[i * 2] = points[i].x
                a[i * 2 + 1] = points[i].y
            }
            return Vec2Array(a)
        }
    }
}

/** Point-in-polygon (ray casting, even-odd). Boundary points are unspecified. */
fun polygonContains(p: Vec2Array, x: Float, y: Float): Boolean {
    var inside = false
    val n = p.size
    var j = n - 1
    for (i in 0 until n) {
        val xi = p.data[i * 2]; val yi = p.data[i * 2 + 1]
        val xj = p.data[j * 2]; val yj = p.data[j * 2 + 1]
        if ((yi > y) != (yj > y)) {
            val xCross = (xj - xi) * (y - yi) / (yj - yi) + xi
            if (x < xCross) inside = !inside
        }
        j = i
    }
    return inside
}

/**
 * Slices a (welded, outward-oriented) mesh into horizontal contours.
 *
 * Implementation: each triangle-plane intersection produces a directed segment (inside is
 * always on the left); segments are chained head-to-tail into closed polygons. Segments that
 * cannot be chained within a layer are discarded (this only happens for non-manifold input).
 */
class Slicer(
    /** Layers are placed at z = 0, layerHeight, 2*layerHeight, … */
    val layerHeight: Float,
    /** Sewing tolerance in mm; segments closer than this are considered connected. */
    val tolerance: Float = 0.002f,
) {

    class Result(
        val layers: List<Layer>,
        val minZ: Float,
        val maxZ: Float,
        val openSegments: Int,
    )

    fun slice(mesh: Mesh, timeBudgetMs: Long = 0): Result {
        val welded = MeshWelder.weld(mesh)
        return sliceWelded(welded.pos, welded.stats, timeBudgetMs)
    }

    fun sliceWelded(pos: FloatArray, stats: MeshWelder.Stats, timeBudgetMs: Long = 0): Result {
        val triCount = stats.triangleCount
        if (triCount == 0) return Result(emptyList(), 0f, 0f, 0)

        // Drop triangles whose normal is (almost) horizontal: they never change the crossing
        // pattern inside a layer and only bloat the per-layer bucket lists.
        val zMin = FloatArray(triCount)
        val zMax = FloatArray(triCount)
        val keep = BooleanArray(triCount)
        var minZ = Float.POSITIVE_INFINITY
        var maxZ = Float.NEGATIVE_INFINITY
        val invLh = 1f / layerHeight
        for (t in 0 until triCount) {
            val b = t * 9
            val z0 = pos[b + 2]; val z1 = pos[b + 5]; val z2 = pos[b + 8]
            val lo = minOf(z0, z1, z2)
            val hi = maxOf(z0, z1, z2)
            zMin[t] = lo
            zMax[t] = hi
            if (hi <= lo + 1e-6f) continue
            if (lo < minZ) minZ = lo
            if (hi > maxZ) maxZ = hi
            keep[t] = true
        }
        if (minZ > maxZ) return Result(emptyList(), 0f, 0f, 0)

        val layerCount = kotlin.math.floor(maxZ / layerHeight).toInt() + 1
        // Bucket triangles by the layers they can touch.
        val start = IntArray(layerCount + 2)
        for (t in 0 until triCount) {
            if (!keep[t]) continue
            val a = kotlin.math.max(0, kotlin.math.floor(zMin[t] * invLh).toInt())
            val b = kotlin.math.min(kotlin.math.floor(zMax[t] * invLh).toInt(), layerCount - 1)
            if (a > b) continue
            for (l in a..b) start[l + 1]++
        }
        for (l in 0 until layerCount + 1) start[l + 1] += start[l]
        val bucket = IntArray(start[layerCount + 1])
        val fill = start.copyOf()
        for (t in 0 until triCount) {
            if (!keep[t]) continue
            val a = kotlin.math.max(0, kotlin.math.floor(zMin[t] * invLh).toInt())
            val b = kotlin.math.min(kotlin.math.floor(zMax[t] * invLh).toInt(), layerCount - 1)
            if (a > b) continue
            for (l in a..b) bucket[fill[l]++] = t
        }

        val layers = ArrayList<Layer>(layerCount)
        var openTotal = 0
        val seg = FloatList(4096)

        for (l in 0 until layerCount) {
            if (timeBudgetMs > 0 && System.currentTimeMillis() % 64L == 0L) {
                // Coarse progress hook is handled by the caller; nothing to do here.
            }
            val z = l * layerHeight
            seg.clear()
            for (idx in start[l] until start[l + 1]) {
                val t = bucket[idx]
                val b = t * 9
                val z0 = pos[b + 2]; val z1 = pos[b + 5]; val z2 = pos[b + 8]
                val zMinT = zMin[t]; val zMaxT = zMax[t]
                if (z < zMinT || z > zMaxT) continue
                // Collect crossings of the three edges with z (half-open rule on the lower vertex).
                var sx = 0f; var sy = 0f
                var ex = 0f; var ey = 0f
                var count = 0
                for (e in 0 until 3) {
                    val ia = e
                    val ib = (e + 1) % 3
                    val za = pos[b + ia * 3 + 2]
                    val zb = pos[b + ib * 3 + 2]
                    if ((za <= z && zb > z) || (zb <= z && za > z)) {
                        val ta = (z - za) / (zb - za)
                        val x = pos[b + ia * 3] + (pos[b + ib * 3] - pos[b + ia * 3]) * ta
                        val y = pos[b + ia * 3 + 1] + (pos[b + ib * 3 + 1] - pos[b + ia * 3 + 1]) * ta
                        if (count == 0) { sx = x; sy = y } else { ex = x; ey = y }
                        count++
                    }
                }
                if (count != 2) continue
                // Direction of the segment: the material is on the left. Cross product of the
                // triangle's XY projection tells which way the intersection runs.
                val ax = pos[b]; val ay = pos[b + 1]
                val bx = pos[b + 3]; val by = pos[b + 4]
                val cx = pos[b + 6]; val cy = pos[b + 7]
                val area2 = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
                if (area2 < 0f) {
                    seg.add(ex); seg.add(ey); seg.add(sx); seg.add(sy)
                } else {
                    seg.add(sx); seg.add(sy); seg.add(ex); seg.add(ey)
                }
            }
            val (contours, open) = chain(seg)
            openTotal += open
            layers.add(Layer(z, contours))
        }
        return Result(layers, minZ, maxZ, openTotal)
    }

    /** Chains directed segments into closed polygons; also reports the open ones that were dropped. */
    private fun chain(seg: FloatList): Pair<List<Vec2Array>, Int> {
        val n = seg.size / 4
        if (n == 0) return emptyList<Vec2Array>() to 0
        val used = BooleanArray(n)
        val cell = tolerance * 2f
        val grid = HashMap<Long, MutableList<Int>>(n * 2)
        fun cellKey(x: Float, y: Float): Long {
            val cx = kotlin.math.floor(x / cell).toLong()
            val cy = kotlin.math.floor(y / cell).toLong()
            return (cx and 0xffffffffL) shl 32 or (cy and 0xffffffffL)
        }
        for (i in 0 until n) {
            grid.getOrPut(cellKey(seg.data[i * 4], seg.data[i * 4 + 1])) { ArrayList(4) }.add(i)
        }
        val tol2 = tolerance * tolerance

        fun findNext(x: Float, y: Float): Int {
            val cx = kotlin.math.floor(x / cell).toLong()
            val cy = kotlin.math.floor(y / cell).toLong()
            var best = -1
            var bestD = Float.MAX_VALUE
            for (dx in -1..1) for (dy in -1..1) {
                val list = grid[((cx + dx) and 0xffffffffL) shl 32 or ((cy + dy) and 0xffffffffL)] ?: continue
                for (i in list) {
                    if (used[i]) continue
                    val ddx = seg.data[i * 4] - x
                    val ddy = seg.data[i * 4 + 1] - y
                    val d = ddx * ddx + ddy * ddy
                    if (d <= tol2 && d < bestD) { bestD = d; best = i }
                }
            }
            return best
        }

        val out = ArrayList<Vec2Array>()
        var openCount = 0
        val pts = FloatList(256)
        for (start in 0 until n) {
            if (used[start]) continue
            pts.clear()
            var cur = start
            used[cur] = true
            pts.add(seg.data[cur * 4]); pts.add(seg.data[cur * 4 + 1])
            var endX = seg.data[cur * 4 + 2]
            var endY = seg.data[cur * 4 + 3]
            var closed = false
            var guard = 0
            while (guard++ < n + 1) {
                val firstX = seg.data[start * 4]
                val firstY = seg.data[start * 4 + 1]
                val dx = endX - firstX; val dy = endY - firstY
                if (pts.size >= 6 && dx * dx + dy * dy <= tol2) { closed = true; break }
                val next = findNext(endX, endY)
                if (next < 0) break
                used[next] = true
                endX = seg.data[next * 4 + 2]
                endY = seg.data[next * 4 + 3]
                pts.add(seg.data[next * 4]); pts.add(seg.data[next * 4 + 1])
            }
            if (!closed) { openCount++; continue }
            if (pts.size >= 6) out.add(Vec2Array(simplify(pts.toArray(), tolerance * 0.5f)))
        }
        return out to openCount
    }

    private companion object {
        /** Removes duplicate and collinear points. */
        fun simplify(data: FloatArray, eps: Float): FloatArray {
            val n = data.size / 2
            if (n < 3) return data
            val out = FloatArray(data.size)
            var w = 0
            for (i in 0 until n) {
                val x = data[i * 2]; val y = data[i * 2 + 1]
                if (w >= 2) {
                    val px = out[w * 2 - 2]; val py = out[w * 2 - 1]
                    val dx = x - px; val dy = y - py
                    if (dx * dx + dy * dy < eps * eps) continue
                }
                out[w * 2] = x; out[w * 2 + 1] = y
                w++
            }
            // Close: last point equals first -> drop it.
            if (w >= 2) {
                val dx = out[0] - out[w * 2 - 2]; val dy = out[1] - out[w * 2 - 1]
                if (dx * dx + dy * dy < eps * eps) w--
            }
            if (w < 3) return FloatArray(0)
            return out.copyOf(w * 2)
        }
    }
}
