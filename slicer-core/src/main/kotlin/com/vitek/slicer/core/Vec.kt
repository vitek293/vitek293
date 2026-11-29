package com.vitek.slicer.core

/** Point in millimetres. */
data class Vec2(val x: Float, val y: Float) {
    operator fun plus(o: Vec2) = Vec2(x + o.x, y + o.y)
    operator fun minus(o: Vec2) = Vec2(x - o.x, y - o.y)
    operator fun times(s: Float) = Vec2(x * s, y * s)
    fun dot(o: Vec2) = x * o.x + y * o.y
    /** Z component of the 3D cross product of two XY vectors. */
    fun cross(o: Vec2) = x * o.y - y * o.x
    fun length() = kotlin.math.sqrt(x * x + y * y)
    fun dist(o: Vec2) = (this - o).length()
}

/** Point in millimetres, model space (1 unit = 1 mm). */
data class Vec3(val x: Float, val y: Float, val z: Float) {
    operator fun plus(o: Vec3) = Vec3(x + o.x, y + o.y, z + o.z)
    operator fun minus(o: Vec3) = Vec3(x - o.x, y - o.y, z - o.z)
    operator fun times(s: Float) = Vec3(x * s, y * s, z * s)
    fun dot(o: Vec3) = x * o.x + y * o.y + z * o.z
    fun cross(o: Vec3) = Vec3(
        y * o.z - z * o.y,
        z * o.x - x * o.z,
        x * o.y - y * o.x,
    )
    fun length() = kotlin.math.sqrt(x * x + y * y + z * z)
    fun normalized(): Vec3 {
        val l = length()
        return if (l < 1e-12f) Vec3(0f, 0f, 0f) else Vec3(x / l, y / l, z / l)
    }
}

/** Axis-aligned bounding box. [empty] boxes have min = +inf, max = -inf. */
class BBox {
    var minX = Float.POSITIVE_INFINITY; private set
    var minY = Float.POSITIVE_INFINITY; private set
    var minZ = Float.POSITIVE_INFINITY; private set
    var maxX = Float.NEGATIVE_INFINITY; private set
    var maxY = Float.NEGATIVE_INFINITY; private set
    var maxZ = Float.NEGATIVE_INFINITY; private set

    val isEmpty: Boolean get() = minX > maxX

    fun add(x: Float, y: Float, z: Float) {
        if (x < minX) minX = x; if (x > maxX) maxX = x
        if (y < minY) minY = y; if (y > maxY) maxY = y
        if (z < minZ) minZ = z; if (z > maxZ) maxZ = z
    }

    fun add(p: Vec3) = add(p.x, p.y, p.z)

    fun union(o: BBox): BBox {
        val b = BBox()
        b.add(this)
        b.add(o)
        return b
    }

    fun add(o: BBox) {
        if (o.isEmpty) return
        add(o.minX, o.minY, o.minZ)
        add(o.maxX, o.maxY, o.maxZ)
    }

    val sizeX: Float get() = if (isEmpty) 0f else maxX - minX
    val sizeY: Float get() = if (isEmpty) 0f else maxY - minY
    val sizeZ: Float get() = if (isEmpty) 0f else maxZ - minZ

    fun copy(): BBox {
        val b = BBox()
        b.add(this)
        return b
    }
}

/** Simple growable float list (avoids boxing of ArrayList<Float> on large meshes). */
class FloatList(initial: Int = 16) {
    var data = FloatArray(if (initial < 4) 4 else initial)
        private set
    var size = 0
        private set

    fun clear() { size = 0 }

    fun add(v: Float) {
        if (size == data.size) data = data.copyOf(data.size * 2)
        data[size++] = v
    }

    fun toArray(): FloatArray = data.copyOf(size)
}
