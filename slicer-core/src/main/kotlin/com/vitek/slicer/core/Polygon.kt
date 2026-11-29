package com.vitek.slicer.core

/**
 * Even-odd nesting of a layer's polygons.
 *
 * A polygon is filled (contains material) when it is not inside an odd number of other
 * polygons. Holes therefore contain no material, and islands inside holes are filled again.
 */
fun evenOddFilled(contours: List<Vec2Array>): BooleanArray {
    val n = contours.size
    val filled = BooleanArray(n) { true }
    if (n <= 1) return filled
    for (i in 0 until n) {
        val pi = contours[i]
        if (pi.size < 3) { filled[i] = false; continue }
        // A vertex of pi cannot be strictly inside pi itself, so one vertex is a safe sample.
        val px = pi.data[0]
        val py = pi.data[1]
        var depth = 0
        for (j in 0 until n) {
            if (i == j) continue
            if (contours[j].size >= 3 && polygonContains(contours[j], px, py)) depth++
        }
        filled[i] = depth % 2 == 0
    }
    return filled
}

/**
 * Offsets a ring by [delta] towards the *inside of the material*.
 *
 * Slicer convention: every ring runs so that the material lies on its left, therefore outer
 * contours are counter-clockwise and holes are clockwise. Moving every vertex by
 * `delta * leftNormal` shrinks filled areas by delta and grows holes by delta, which is
 * exactly "offset into the material" for perimeters.
 *
 * Negative [delta] moves away from the material (used for support margins).
 */
fun offsetRing(ring: Vec2Array, delta: Float, mitreLimit: Float = 4f): List<Vec2Array> {
    val n = ring.size
    if (n < 3 || delta == 0f) return listOf(ring)
    val out = ArrayList<Vec2>(n + 1)
    for (i in 0 until n) {
        val prev = ring.get((i - 1 + n) % n)
        val cur = ring.get(i)
        val next = ring.get((i + 1) % n)
        val d0 = cur - prev
        val d1 = next - cur
        val l0 = d0.length()
        val l1 = d1.length()
        if (l0 < 1e-6f || l1 < 1e-6f) continue
        // Left normals (rotate the direction by +90°).
        val n0 = Vec2(-d0.y / l0, d0.x / l0)
        val n1 = Vec2(-d1.y / l1, d1.x / l1)
        val bis = n0 + n1
        val bisLen = bis.length()
        if (bisLen < 1e-6f) {
            out.add(cur + n1 * delta)
            continue
        }
        val bisUnit = bis * (1f / bisLen)
        val cosHalf = bisUnit.dot(n1)
        var m = 1f / if (kotlin.math.abs(cosHalf) > 1e-3f) cosHalf else 1e-3f
        if (m > mitreLimit) m = mitreLimit
        if (m < -mitreLimit) m = -mitreLimit
        out.add(cur + bisUnit * (delta * m))
    }
    if (out.size < 3) return emptyList()
    val cleaned = cleanRing(Vec2Array.fromPoints(out), 0.0005f) ?: return emptyList()
    if (kotlin.math.abs(cleaned.signedArea()) < 1e-5f) return emptyList()
    return listOf(cleaned)
}

/** Offsets every filled ring of a layer into the material by [distance]. */
fun offsetLayerRings(contours: List<Vec2Array>, filled: BooleanArray, distance: Float): List<Vec2Array> {
    val out = ArrayList<Vec2Array>(contours.size)
    for (i in contours.indices) {
        if (!filled[i]) continue
        if (distance == 0f) { out.add(contours[i]); continue }
        out.addAll(offsetRing(contours[i], distance))
    }
    return out
}

/** Drops rings with (almost) zero area and repeated points; null if the ring is degenerate. */
fun cleanRing(ring: Vec2Array, eps: Float): Vec2Array? {
    val n = ring.size
    if (n < 3) return null
    val pts = ArrayList<Vec2>(n)
    val eps2 = eps * eps
    for (i in 0 until n) {
        val p = ring.get(i)
        if (pts.isEmpty()) { pts.add(p); continue }
        val q = pts[pts.size - 1]
        val dx = p.x - q.x
        val dy = p.y - q.y
        if (dx * dx + dy * dy > eps2) pts.add(p)
    }
    if (pts.size >= 2) {
        val f = pts[0]
        val l = pts[pts.size - 1]
        val dx = f.x - l.x
        val dy = f.y - l.y
        if (dx * dx + dy * dy <= eps2) pts.removeAt(pts.size - 1)
    }
    if (pts.size < 3) return null
    return Vec2Array.fromPoints(pts)
}

/** Inclusive ring bounds: [minX, minY, maxX, maxY]. */
fun ringBounds(rings: List<Vec2Array>): FloatArray {
    var minX = Float.POSITIVE_INFINITY
    var minY = Float.POSITIVE_INFINITY
    var maxX = Float.NEGATIVE_INFINITY
    var maxY = Float.NEGATIVE_INFINITY
    for (r in rings) {
        val b = r.bounds()
        if (b[0] < minX) minX = b[0]
        if (b[1] < minY) minY = b[1]
        if (b[2] > maxX) maxX = b[2]
        if (b[3] > maxY) maxY = b[3]
    }
    return floatArrayOf(minX, minY, maxX, maxY)
}

/**
 * Horizontal scanline fill with the even-odd rule.
 * Returns for every row of the [yStart]..[yEnd] range (step [rowStep]) the sorted x spans.
 */
fun scanlineSpans(
    rings: List<Vec2Array>,
    yStart: Float,
    yEnd: Float,
    rowStep: Float,
): List<FloatArray> {
    val rows = ArrayList<FloatArray>()
    // Pre-collect edges for speed.
    var edgeCount = 0
    for (r in rings) edgeCount += r.size
    val x0 = FloatArray(edgeCount)
    val y0 = FloatArray(edgeCount)
    val x1 = FloatArray(edgeCount)
    val y1 = FloatArray(edgeCount)
    var e = 0
    for (r in rings) {
        val n = r.size
        for (i in 0 until n) {
            val j = (i + 1) % n
            x0[e] = r.data[i * 2]; y0[e] = r.data[i * 2 + 1]
            x1[e] = r.data[j * 2]; y1[e] = r.data[j * 2 + 1]
            e++
        }
    }
    val xs = FloatArray(edgeCount)
    var y = yStart
    while (y <= yEnd + 1e-6f) {
        var n = 0
        for (i in 0 until edgeCount) {
            val ya = y0[i]
            val yb = y1[i]
            if ((ya <= y && yb > y) || (yb <= y && ya > y)) {
                val t = (y - ya) / (yb - ya)
                xs[n++] = x0[i] + (x1[i] - x0[i]) * t
            }
        }
        if (n >= 2) {
            java.util.Arrays.sort(xs, 0, n)
            val spans = FloatArray(n)
            var m = 0
            var i = 0
            while (i + 1 < n) {
                val a = xs[i]
                val b = xs[i + 1]
                if (b - a > 1e-5f) {
                    spans[m * 2] = a
                    spans[m * 2 + 1] = b
                    m++
                }
                i += 2
            }
            rows.add(if (m == 0) FloatArray(0) else spans.copyOf(m * 2))
        } else {
            rows.add(FloatArray(0))
        }
        y += rowStep
    }
    return rows
}
