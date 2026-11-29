package com.vitek.slicer.core

/**
 * Triangle soup in millimetres, model space (removable supports use raw values).
 *
 * @param pos  flat xyz triples, 3 vertices per triangle, in triangle order
 * @param removable  per-triangle "support/removal" marker (PrintTo3D convention).
 *                   Markers keep their raw coordinates. They are not printed and are not
 *                   auto-oriented.
 */
class Mesh(
    val pos: FloatArray,
    val removable: BooleanArray? = null,
) {
    val triangleCount: Int get() = pos.size / 9

    fun bounds(includeRemovable: Boolean = true): BBox {
        val b = BBox()
        val tc = triangleCount
        for (t in 0 until tc) {
            if (includeRemovable || removable == null || !removable[t]) {
                val base = t * 9
                b.add(pos[base], pos[base + 1], pos[base + 2])
                b.add(pos[base + 3], pos[base + 4], pos[base + 5])
                b.add(pos[base + 6], pos[base + 7], pos[base + 8])
            }
        }
        return b
    }
}

/** Accumulates triangles into a [Mesh]. */
class MeshBuilder(initialTriangles: Int = 256) {
    private val pos = FloatList(initialTriangles * 9)

    val triangleCount: Int get() = pos.size / 9

    fun addTri(a: Vec3, b: Vec3, c: Vec3) {
        pos.add(a.x); pos.add(a.y); pos.add(a.z)
        pos.add(b.x); pos.add(b.y); pos.add(b.z)
        pos.add(c.x); pos.add(c.y); pos.add(c.z)
    }

    /** Adds the quad a-b-c-d (in order) as two triangles. */
    fun addQuad(a: Vec3, b: Vec3, c: Vec3, d: Vec3) {
        addTri(a, b, c)
        addTri(a, c, d)
    }

    fun build(): Mesh = Mesh(pos.toArray())
}

/**
 * Welds coincident vertices and makes the surface consistently oriented outwards.
 *
 * STL and OBJ files are triangle soups: vertices repeat, normals are unreliable or
 * inconsistent, and some exporters produce inside-out solids. A slicer needs a consistent
 * winding to decide "inside" vs "outside" of every layer, so the mesh is normalised once.
 */
object MeshWelder {

    class Stats(
        val inputTriangles: Int,
        val vertexCount: Int,
        val triangleCount: Int,
        val flipped: Int,
        val degenerate: Int,
    )

    class Welded(
        val pos: FloatArray,
        val stats: Stats,
    )

    fun weld(mesh: Mesh): Welded = weld(mesh.pos, mesh.removable)

    fun weld(srcIn: FloatArray, removableIn: BooleanArray? = null): Welded {
        // "Removable" triangles (PrintTo3D support markers) are not part of the printed model:
        // drop them before welding so they cannot break the orientation of the real surface.
        var src = srcIn
        var removable = removableIn
        if (removableIn != null) {
            var count = 0
            for (i in removableIn.indices) if (!removableIn[i]) count++
            if (count == 0) return Welded(FloatArray(0), Stats(srcIn.size / 9, 0, 0, 0, srcIn.size / 9))
            if (count != removableIn.size) {
                val filtered = FloatArray(count * 9)
                val flags = BooleanArray(count)
                var w = 0
                for (t in removableIn.indices) {
                    if (removableIn[t]) continue
                    System.arraycopy(srcIn, t * 9, filtered, w * 9, 9)
                    w++
                }
                src = filtered
                removable = flags
            }
        }
        val triCount = src.size / 9
        if (triCount == 0) return Welded(FloatArray(0), Stats(0, 0, 0, 0, 0))

        // Bounding box of printable (non-removable) geometry, for quantisation offsets.
        var minX = Float.POSITIVE_INFINITY; var minY = Float.POSITIVE_INFINITY; var minZ = Float.POSITIVE_INFINITY
        var maxX = Float.NEGATIVE_INFINITY; var maxY = Float.NEGATIVE_INFINITY; var maxZ = Float.NEGATIVE_INFINITY
        for (t in 0 until triCount) {
            for (k in 0 until 3) {
                val b = t * 9 + k * 3
                val x = src[b]; val y = src[b + 1]; val z = src[b + 2]
                if (!x.isFinite() || !y.isFinite() || !z.isFinite()) continue
                if (x < minX) minX = x; if (x > maxX) maxX = x
                if (y < minY) minY = y; if (y > maxY) maxY = y
                if (z < minZ) minZ = z; if (z > maxZ) maxZ = z
            }
        }
        if (minX > maxX) return Welded(FloatArray(0), Stats(triCount, 0, 0, 0, triCount))

        val ox = Math.floor(minX.toDouble())
        val oy = Math.floor(minY.toDouble())
        val oz = Math.floor(minZ.toDouble())

        // 21 bits per axis; if the model is too large for that resolution the tolerance is relaxed.
        val maxCells = 2_000_000.0
        var tol = 0.001f
        val extent = maxOf(maxX - minX, maxY - minY, maxZ - minZ).toDouble()
        if (extent / tol > maxCells) tol = (extent / maxCells).toFloat() + 1e-6f
        val inv = 1.0 / tol

        val map = HashMap<Long, Int>(triCount * 3)
        val vertPos = FloatList(triCount * 9)
        val vid = IntArray(triCount * 3)
        var vertexCount = 0
        var degenerate = 0

        val keep = BooleanArray(triCount)
        var keptCount = 0

        for (t in 0 until triCount) {
            var bad = false
            for (k in 0 until 3) {
                val b = t * 9 + k * 3
                val x = src[b]; val y = src[b + 1]; val z = src[b + 2]
                if (!x.isFinite() || !y.isFinite() || !z.isFinite()) { bad = true; break }
                val qx = Math.round((x - ox) * inv)
                val qy = Math.round((y - oy) * inv)
                val qz = Math.round((z - oz) * inv)
                val key = (qx shl 42) or (qy shl 21) or qz
                val existing = map[key]
                if (existing != null) {
                    vid[t * 3 + k] = existing
                } else {
                    val id = vertexCount++
                    map[key] = id
                    vertPos.add(x); vertPos.add(y); vertPos.add(z)
                    vid[t * 3 + k] = id
                }
            }
            if (bad) { degenerate++; continue }
            val v0 = vid[t * 3]; val v1 = vid[t * 3 + 1]; val v2 = vid[t * 3 + 2]
            if (v0 == v1 || v1 == v2 || v0 == v2) { degenerate++; continue }
            if (area2(vertPos.data, v0, v1, v2) < 1e-9f) { degenerate++; continue }
            keep[t] = true
            keptCount++
        }
        if (keptCount == 0) return Welded(FloatArray(0), Stats(triCount, vertexCount, 0, 0, degenerate))

        // Compact kept triangles; removable markers travel with their triangles untouched.
        val remKeep = BooleanArray(keptCount)
        val triIds = IntArray(keptCount * 3)
        var w = 0
        for (t in 0 until triCount) {
            if (!keep[t]) continue
            triIds[w * 3] = vid[t * 3]
            triIds[w * 3 + 1] = vid[t * 3 + 1]
            triIds[w * 3 + 2] = vid[t * 3 + 2]
            remKeep[w] = removable != null && removable[t]
            w++
        }

        val flip = orient(triIds, vertPos.data, keptCount, remKeep)
        val out = FloatArray(keptCount * 9)
        var flipped = 0
        var p = 0
        for (t in 0 until keptCount) {
            val a = triIds[t * 3]
            val b = if (flip[t]) triIds[t * 3 + 2] else triIds[t * 3 + 1]
            val c = if (flip[t]) triIds[t * 3 + 1] else triIds[t * 3 + 2]
            if (flip[t]) flipped++
            out[p++] = vertPos.data[a * 3]; out[p++] = vertPos.data[a * 3 + 1]; out[p++] = vertPos.data[a * 3 + 2]
            out[p++] = vertPos.data[b * 3]; out[p++] = vertPos.data[b * 3 + 1]; out[p++] = vertPos.data[b * 3 + 2]
            out[p++] = vertPos.data[c * 3]; out[p++] = vertPos.data[c * 3 + 1]; out[p++] = vertPos.data[c * 3 + 2]
        }
        return Welded(out, Stats(triCount, vertexCount, keptCount, flipped, degenerate))
    }

    private fun area2(p: FloatArray, a: Int, b: Int, c: Int): Float {
        val ax = p[a * 3]; val ay = p[a * 3 + 1]; val az = p[a * 3 + 2]
        val ux = p[b * 3] - ax; val uy = p[b * 3 + 1] - ay; val uz = p[b * 3 + 2] - az
        val vx = p[c * 3] - ax; val vy = p[c * 3 + 1] - ay; val vz = p[c * 3 + 2] - az
        val cx = uy * vz - uz * vy
        val cy = uz * vx - ux * vz
        val cz = ux * vy - uy * vx
        return cx * cx + cy * cy + cz * cz
    }

    /**
     * Propagates a consistent winding across each connected component, then flips whole
     * components whose signed volume is negative (inside-out solids). Returns flip flags.
     */
    private fun orient(ids: IntArray, verts: FloatArray, triCount: Int, removable: BooleanArray): BooleanArray {
        val flip = BooleanArray(triCount)
        if (triCount == 0) return flip

        // Edge -> up to two incident triangles.
        val edgeA = HashMap<Long, Int>(triCount * 2)
        val edgeB = HashMap<Long, Int>(triCount * 2)
        fun ek(u: Int, v: Int): Long {
            val lo = if (u < v) u else v
            val hi = if (u < v) v else u
            return (lo.toLong() shl 32) or (hi.toLong() and 0xffffffffL)
        }
        for (t in 0 until triCount) {
            if (removable[t]) continue
            for (e in 0 until 3) {
                val u = ids[t * 3 + e]
                val v = ids[t * 3 + (e + 1) % 3]
                val k = ek(u, v)
                if (edgeA.containsKey(k)) {
                    if (!edgeB.containsKey(k)) edgeB[k] = t
                } else {
                    edgeA[k] = t
                }
            }
        }

        val visited = BooleanArray(triCount)
        val comp = ArrayList<Int>()
        val stack = IntArray(triCount)

        fun directedContainsEdge(t: Int, u: Int, v: Int): Boolean {
            for (e in 0 until 3) {
                val a = ids[t * 3 + e]
                val b = ids[t * 3 + (e + 1) % 3]
                if (a == u && b == v) return true
            }
            return false
        }

        for (start in 0 until triCount) {
            if (visited[start] || removable[start]) continue
            comp.clear()
            var sp = 0
            stack[sp++] = start
            visited[start] = true
            while (sp > 0) {
                val t = stack[--sp]
                comp.add(t)
                for (e in 0 until 3) {
                    val u = ids[t * 3 + e]
                    val v = ids[t * 3 + (e + 1) % 3]
                    val k = ek(u, v)
                    val n1 = edgeA[k] ?: continue
                    val n2 = edgeB[k]
                    for (n in intArrayOf(n1, n2 ?: -1)) {
                        if (n < 0 || n == t || visited[n]) continue
                        // Neighbour must traverse the shared edge in the opposite direction.
                        if (directedContainsEdge(n, u, v)) flip[n] = !flip[n]
                        visited[n] = true
                        stack[sp++] = n
                    }
                }
            }

            // Signed volume of the component with the winding computed above.
            var vol = 0.0
            for (t in comp) {
                val a = ids[t * 3]
                val aFlip = flip[t]
                val b = if (aFlip) ids[t * 3 + 2] else ids[t * 3 + 1]
                val c = if (aFlip) ids[t * 3 + 1] else ids[t * 3 + 2]
                val ax = verts[a * 3].toDouble(); val ay = verts[a * 3 + 1].toDouble(); val az = verts[a * 3 + 2].toDouble()
                val bx = verts[b * 3].toDouble(); val by = verts[b * 3 + 1].toDouble(); val bz = verts[b * 3 + 2].toDouble()
                val cx = verts[c * 3].toDouble(); val cy = verts[c * 3 + 1].toDouble(); val cz = verts[c * 3 + 2].toDouble()
                vol += ax * (by * cz - bz * cy) + ay * (bz * cx - bx * cz) + az * (bx * cy - by * cx)
            }
            if (vol < 0.0) {
                for (t in comp) flip[t] = !flip[t]
            }
        }
        return flip
    }
}

/** Affine transform: rotation/scale matrix plus translation; used for orientation and centring. */
class Transform3(
    val m: FloatArray = floatArrayOf(1f, 0f, 0f, 0f, 1f, 0f, 0f, 0f, 1f),
    val tx: Float = 0f,
    val ty: Float = 0f,
    val tz: Float = 0f,
) {
    fun apply(x: Float, y: Float, z: Float): Vec3 = Vec3(
        m[0] * x + m[1] * y + m[2] * z + tx,
        m[3] * x + m[4] * y + m[5] * z + ty,
        m[6] * x + m[7] * y + m[8] * z + tz,
    )

    companion object {
        fun identity() = Transform3()

        /** Rotation of +90° around Z: a printer-friendly pose for models exported "lying down". */
        fun rotateZ90() = Transform3(floatArrayOf(0f, -1f, 0f, 1f, 0f, 0f, 0f, 0f, 1f))

        fun scale(s: Float) = Transform3(floatArrayOf(s, 0f, 0f, 0f, s, 0f, 0f, 0f, s))

        fun translate(x: Float, y: Float, z: Float) = Transform3(tx = x, ty = y, tz = z)
    }
}

fun Mesh.transformed(tr: Transform3): Mesh {
    val out = FloatArray(pos.size)
    var i = 0
    while (i < pos.size) {
        val p = tr.apply(pos[i], pos[i + 1], pos[i + 2])
        out[i] = p.x; out[i + 1] = p.y; out[i + 2] = p.z
        i += 3
    }
    return Mesh(out, removable?.copyOf())
}
