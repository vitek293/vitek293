package com.vitek.slicer.core

import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sqrt

/**
 * Polygon toolkit for perimeters and infill.
 *
 * Everything a sane slicer does per layer lives here: resampling, clipping a polygon to a
 * rectangle, thinning points, and infill generation by sampling parallel or 45° lines and
 * clipping them against the walls. Unlike grid-based infill this does not depend on the model
 * being axis-aligned, produces long straight lines on rectangular parts and still handles holes
 * (even-odd).
 */
object Polygons {

    /**
     * Resamples [ring] so that no segment is longer than [maxSegment] mm. The ring is started in
     * the middle of its longest segment, so a ring cut from a coarse mesh does not get an extra
     * short segment at its original vertex.
     */
    fun resample(ring: Vec2Array, maxSegment: Float): Vec2Array? {
        val n = ring.size
        if (n < 3) return null
        var startEdge = 0
        var longest = 0f
        for (i in 0 until n) {
            val d = ring.get(i).dist(ring.get((i + 1) % n))
            if (d > longest) { longest = d; startEdge = i }
        }
        val startPoint = run {
            val a = ring.get(startEdge)
            val b = ring.get((startEdge + 1) % n)
            Vec2((a.x + b.x) * 0.5f, (a.y + b.y) * 0.5f)
        }
        val pts = ArrayList<Vec2>(n * 2)
        pts.add(startPoint)
        for (k in 1..n) {
            val a = ring.get((startEdge + k) % n)
            val b = ring.get((startEdge + k + 1) % n)
            // The half edge from the start point to the first vertex.
            val from = if (k == 1) startPoint else a
            val len = from.dist(b)
            if (len > maxSegment) {
                val steps = ceil(len / maxSegment).toInt()
                for (q in 1 until steps) {
                    val t = q.toFloat() / steps
                    pts.add(Vec2(from.x + (b.x - from.x) * t, from.y + (b.y - from.y) * t))
                }
            }
            if (k < n) pts.add(b)
        }
        if (pts.size < 3) return null
        return Vec2Array.fromPoints(pts)
    }

    /**
     * Clips [ring] to the axis-aligned rectangle [x0,y0,x1,y1] (even-odd result may contain
     * several rings, with slits at holes as usual for Sutherland–Hodgman).
     */
    fun clipToRect(ring: Vec2Array, x0: Float, y0: Float, x1: Float, y1: Float): List<Vec2Array> {
        var pts: MutableList<Vec2> = ArrayList(ring.size + 8)
        for (i in 0 until ring.size) pts.add(ring.get(i))
        pts = clipEdge(pts, 0, x0)
        if (pts.size < 3) return emptyList()
        pts = clipEdge(pts, 1, y0)
        if (pts.size < 3) return emptyList()
        pts = clipEdge(pts, 2, x1)
        if (pts.size < 3) return emptyList()
        pts = clipEdge(pts, 3, y1)
        if (pts.size < 3) return emptyList()
        val out = cleanRing(Vec2Array.fromPoints(pts), 0.002f) ?: return emptyList()
        return listOf(out)
    }

    private fun clipEdge(pts: MutableList<Vec2>, edge: Int, value: Float): MutableList<Vec2> {
        if (pts.isEmpty()) return pts
        val out = ArrayList<Vec2>(pts.size + 4)
        fun inside(p: Vec2): Boolean = when (edge) {
            0 -> p.x >= value
            1 -> p.y >= value
            2 -> p.x <= value
            else -> p.y <= value
        }
        fun intersect(a: Vec2, b: Vec2): Vec2 {
            return when (edge) {
                0, 2 -> {
                    val t = (value - a.x) / (b.x - a.x)
                    Vec2(value, a.y + (b.y - a.y) * t)
                }
                else -> {
                    val t = (value - a.y) / (b.y - a.y)
                    Vec2(a.x + (b.x - a.x) * t, value)
                }
            }
        }
        val n = pts.size
        for (i in 0 until n) {
            val cur = pts[i]
            val prev = pts[(i - 1 + n) % n]
            val curIn = inside(cur)
            val prevIn = inside(prev)
            if (curIn) {
                if (!prevIn) out.add(intersect(prev, cur))
                out.add(cur)
            } else if (prevIn) {
                out.add(intersect(prev, cur))
            }
        }
        return out
    }

    /**
     * Infill of [rings] along lines of [angle] (radians) spaced [spacing] mm apart.
     * Lines are clipped with the even-odd rule, so holes are respected. Returns flat
     * x0,y0,x1,y1 quadruples, ordered so consecutive lines alternate direction.
     */
    fun infillLines(
        rings: List<Vec2Array>,
        angle: Float,
        spacing: Float,
        clipBox: FloatArray,
        /** Shifts the line grid along its normal by this fraction of [spacing] (0..1). */
        phase: Float = 0f,
        /** Stop this many spacings before the far edge: keeps families from crossing at the border. */
        trim: Float = 0f,
    ): FloatList {
        val out = FloatList(1024)
        if (rings.isEmpty() || spacing <= 0f) return out
        val cs = kotlin.math.cos(angle)
        val sn = kotlin.math.sin(angle)
        // Work in a rotated frame: u along the lines, v across them.
        fun u(p: Vec2) = p.x * cs + p.y * sn
        fun v(p: Vec2) = -p.x * sn + p.y * cs

        var vMin = Float.POSITIVE_INFINITY
        var vMax = Float.NEGATIVE_INFINITY
        var uMin = Float.POSITIVE_INFINITY
        var uMax = Float.NEGATIVE_INFINITY
        for (r in rings) {
            for (i in 0 until r.size) {
                val p = r.get(i)
                val uu = u(p)
                val vv = v(p)
                if (uu < uMin) uMin = uu
                if (uu > uMax) uMax = uu
                if (vv < vMin) vMin = vv
                if (vv > vMax) vMax = vv
            }
        }
        if (vMin > vMax) return out
        // Restrict to the printable clip box: [minX, maxX, minY, maxY] in model space, rotated
        // into the (u, v) frame of the infill lines.
        if (clipBox.size >= 4) {
            val corners = floatArrayOf(
                clipBox[0], clipBox[2], clipBox[1], clipBox[2],
                clipBox[1], clipBox[3], clipBox[0], clipBox[3],
            )
            var cu0 = Float.POSITIVE_INFINITY; var cu1 = Float.NEGATIVE_INFINITY
            var cv0 = Float.POSITIVE_INFINITY; var cv1 = Float.NEGATIVE_INFINITY
            var i = 0
            while (i < 8) {
                val uu = corners[i] * cs + corners[i + 1] * sn
                val vv = -corners[i] * sn + corners[i + 1] * cs
                if (uu < cu0) cu0 = uu; if (uu > cu1) cu1 = uu
                if (vv < cv0) cv0 = vv; if (vv > cv1) cv1 = vv
                i += 2
            }
            if (cu0 > cu1 || cv0 > cv1) return out
            vMin = max(vMin, cv0)
            vMax = min(vMax, cv1)
            uMin = max(uMin, cu0)
            uMax = min(uMax, cu1)
        }

        val edges = ArrayList<FloatArray>(rings.sumOf { it.size })
        for (r in rings) {
            val n = r.size
            for (i in 0 until n) {
                val a = r.get(i)
                val b = r.get((i + 1) % n)
                edges.add(floatArrayOf(u(a), v(a), u(b), v(b)))
            }
        }
        val xs = ArrayList<Float>(16)
        var line = floor(vMin / spacing - phase).toInt()
        val lastLine = ceil(vMax / spacing - phase).toInt()
        var flip = false
        while (line <= lastLine) {
            val vv = (line + phase) * spacing
            line++
            xs.clear()
            for (e in edges) {
                val va = e[1]
                val vb = e[3]
                if ((va <= vv && vb > vv) || (vb <= vv && va > vv)) {
                    val t = (vv - va) / (vb - va)
                    xs.add(e[0] + (e[2] - e[0]) * t)
                }
            }
            if (xs.size < 2) continue
            xs.sort()
            val segments = ArrayList<Float>(xs.size)
            var i = 0
            while (i + 1 < xs.size) {
                var a = xs[i]
                var b = xs[i + 1]
                i += 2
                a = max(a, uMin)
                b = min(b, uMax)
                if (trim > 0f) {
                    val t = trim * spacing
                    if (b - a > 2f * t) { a += t; b -= t } else { continue }
                }
                if (b - a > spacing * 0.25f) {
                    segments.add(a)
                    segments.add(b)
                }
            }
            if (segments.isEmpty()) continue
            if (flip) {
                var j = segments.size - 2
                while (j >= 0) {
                    val a = segments[j]
                    val b = segments[j + 1]
                    out.add(a * cs - vv * sn); out.add(a * sn + vv * cs)
                    out.add(b * cs - vv * sn); out.add(b * sn + vv * cs)
                    j -= 2
                }
            } else {
                var j = 0
                while (j < segments.size) {
                    val a = segments[j]
                    val b = segments[j + 1]
                    out.add(a * cs - vv * sn); out.add(a * sn + vv * cs)
                    out.add(b * cs - vv * sn); out.add(b * sn + vv * cs)
                    j += 2
                }
            }
            flip = !flip
        }
        return out
    }

    /**
     * Solid infill: lines in both directions, chained into the shortest path by connecting the
     * end of each line to the nearest remaining start (cheap nearest-neighbour ordering).
     * Avoids the long travels a simple back-and-forth produces on round or irregular shapes.
     */
    fun solidInfill(rings: List<Vec2Array>, spacing: Float, clipBox: FloatArray, angles: FloatArray): FloatList {
        val pieces = ArrayList<FloatArray>()
        for (a in angles) {
            val f = infillLines(rings, a, spacing, clipBox)
            var i = 0
            while (i + 3 < f.size) {
                pieces.add(floatArrayOf(f.data[i], f.data[i + 1], f.data[i + 2], f.data[i + 3]))
                i += 4
            }
        }
        val out = FloatList(pieces.size * 4)
        val used = BooleanArray(pieces.size)
        if (pieces.isEmpty()) return out
        var cx = pieces[0][0]
        var cy = pieces[0][1]
        var remaining = pieces.size
        while (remaining > 0) {
            var best = -1
            var bestD = Double.MAX_VALUE
            var bestRev = false
            for (i in pieces.indices) {
                if (used[i]) continue
                val p = pieces[i]
                val d0 = dist2(cx, cy, p[0], p[1])
                val d1 = dist2(cx, cy, p[2], p[3])
                if (d0 < bestD) { bestD = d0; best = i; bestRev = false }
                if (d1 < bestD) { bestD = d1; best = i; bestRev = true }
            }
            if (best < 0) break
            val p = pieces[best]
            used[best] = true
            remaining--
            if (bestRev) {
                out.add(p[2]); out.add(p[3]); out.add(p[0]); out.add(p[1])
                cx = p[0]; cy = p[1]
            } else {
                out.add(p[0]); out.add(p[1]); out.add(p[2]); out.add(p[3])
                cx = p[2]; cy = p[3]
            }
        }
        return out
    }

    /**
     * Sparse infill for [pattern] on [layer]. The material budget is shared between the line
     * families of the pattern, so 15% stays 15% whether one or three families are used.
     *
     * Families after the first are trimmed by a quarter of a spacing at both ends: at the
     * borders they would otherwise run exactly along the first family and over-extrude.
     */
    fun patternInfill(
        rings: List<Vec2Array>,
        pattern: InfillPattern,
        layer: Int,
        spacing: Float,
        clipBox: FloatArray,
    ): FloatList {
        val out = FloatList(1024)
        val angles = pattern.angles(layer)
        if (angles.isEmpty() || rings.isEmpty()) return out
        val familySpacing = spacing * angles.size
        val phase = pattern.phase(layer)
        val rad = Math.PI.toFloat() / 180f
        for ((k, deg) in angles.withIndex()) {
            val f = infillLines(
                rings, deg * rad, familySpacing, clipBox, phase,
                trim = if (k == 0) 0f else 0.25f,
            )
            var i = 0
            while (i < f.size) { out.add(f.data[i]); i++ }
        }
        return out
    }

    private fun dist2(ax: Float, ay: Float, bx: Float, by: Float): Double {
        val dx = (ax - bx).toDouble()
        val dy = (ay - by).toDouble()
        return dx * dx + dy * dy
    }

    /** Removes points that are closer than [minDist] to each other or almost collinear. */
    fun thin(ring: Vec2Array, minDist: Float, collinearEps: Float = 0.02f): Vec2Array {
        val n = ring.size
        if (n < 3) return ring
        val pts = ArrayList<Vec2>(n)
        val min2 = minDist * minDist
        for (i in 0 until n) {
            val p = ring.get(i)
            if (pts.isNotEmpty()) {
                val q = pts[pts.size - 1]
                val dx = p.x - q.x
                val dy = p.y - q.y
                if (dx * dx + dy * dy < min2) continue
            }
            pts.add(p)
        }
        if (pts.size >= 3) {
            val out = ArrayList<Vec2>(pts.size)
            for (i in pts.indices) {
                val prev = pts[(i - 1 + pts.size) % pts.size]
                val cur = pts[i]
                val next = pts[(i + 1) % pts.size]
                val d1 = cur - prev
                val d2 = next - cur
                val l1 = d1.length()
                val l2 = d2.length()
                if (l1 > 1e-6f && l2 > 1e-6f) {
                    val cross = d1.cross(d2) / (l1 * l2)
                    val distToPrev = prev.dist(cur)
                    if (abs(cross) < collinearEps && distToPrev < minDist * 4f) continue
                }
                out.add(cur)
            }
            if (out.size >= 3) return Vec2Array.fromPoints(out)
        }
        return ring
    }

    /** Offset into the material, mitred, with the result thinned to a sane vertex count. */
    fun inset(ring: Vec2Array, distance: Float, minDist: Float): List<Vec2Array> {
        val r = resample(ring, max(minDist * 2f, 0.5f)) ?: return listOf(ring)
        val off = offsetRing(r, distance)
        return off.map { thin(it, minDist) }
    }

    /**
     * Converts flat x0,y0,x1,y1 quadruples into a path order that chains consecutive segments
     * when the end of one is close to the start of the next; the caller prints them anyway.
     */
    fun bounds(rings: List<Vec2Array>): FloatArray = ringBounds(rings)

    /** Rounds a coordinate for compact output. */
    fun r2(v: Float): Float = (v * 100f).roundToInt() / 100f
}
