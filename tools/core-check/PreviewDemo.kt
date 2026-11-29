import com.vitek.slicer.core.*
import java.io.File

/** Slices a few sample models and writes toolpath previews for visual inspection. */
fun main(args: Array<String>) {
    val dir = File(args.getOrElse(0) { "/tmp/preview_out" })
    dir.mkdirs()
    val bed = BedInfo("Test", 0f, 0f, 220f, 220f, 250f)
    val models = mapOf(
        "sphere" to sphereWithTopFlat(),
        "torus" to torus(40f, 14f),
        "cube" to cube(40f, cx = 40f, cy = 40f, cz = 20f),
    )
    for ((name, mesh) in models) {
        val settings = PrintSettings(layerHeight = 0.3f, wallCount = 2, infillPercent = 0.18f, skirtLoops = 1, brimWidth = 0f)
        val out = File(dir, "$name.gcode")
        val job = SliceJob(mesh, settings, bed)
        val res = job.run(out, previewDir = dir)
        val f = File(dir, "preview_$name.png")
        File(dir, "thumbnail.png").copyTo(f, overwrite = true)
        println("$name: layers=${res.layers} tris=${res.triangleCount} filament=${"%.1f".format(res.filamentMm)}mm time=${res.estimatedSeconds / 60}min gcode=${out.length() / 1024}KB")
    }
}

fun cube(size: Float, cx: Float = 0f, cy: Float = 0f, cz: Float = 0f): Mesh {
    val s = size / 2f
    val b = MeshBuilder()
    fun v(x: Float, y: Float, z: Float) = Vec3(x + cx, y + cy, z + cz)
    val p000 = v(-s, -s, -s); val p100 = v(s, -s, -s); val p010 = v(-s, s, -s); val p110 = v(s, s, -s)
    val p001 = v(-s, -s, s); val p101 = v(s, -s, s); val p011 = v(-s, s, s); val p111 = v(s, s, s)
    b.addQuad(p000, p100, p110, p010)
    b.addQuad(p001, p011, p111, p101)
    b.addQuad(p000, p001, p101, p100)
    b.addQuad(p100, p101, p111, p110)
    b.addQuad(p110, p111, p011, p010)
    b.addQuad(p010, p011, p001, p000)
    return b.build()
}

fun torus(R: Float, r: Float): Mesh {
    val b = MeshBuilder(8192)
    val nu = 64
    val nv = 24
    fun p(u: Int, v: Int): Vec3 {
        val au = 2.0 * Math.PI * u / nu
        val av = 2.0 * Math.PI * v / nv
        val x = (R + r * Math.cos(av)) * Math.cos(au)
        val y = (R + r * Math.cos(av)) * Math.sin(au)
        val z = r * Math.sin(av)
        return Vec3(x.toFloat(), y.toFloat(), (z + 40f).toFloat())
    }
    for (u in 0 until nu) for (v in 0 until nv) {
        val a = p(u, v); val bq = p(u + 1, v); val c = p(u + 1, v + 1); val d = p(u, v + 1)
        b.addTri(a, bq, c)
        b.addTri(a, c, d)
    }
    return b.build()
}

fun sphereWithTopFlat(): Mesh {
    val b = MeshBuilder(4096)
    val rings = 24
    val segs = 32
    val R = 20f
    fun p(lat: Int, lon: Int): Vec3 {
        val theta = Math.PI * lat / rings
        val phi = 2.0 * Math.PI * lon / segs
        return Vec3((R * Math.sin(theta) * Math.cos(phi)).toFloat(), (R * Math.sin(theta) * Math.sin(phi)).toFloat(), (R * Math.cos(theta)).toFloat())
    }
    for (lat in 0 until rings) for (lon in 0 until segs) {
        val a = p(lat, lon); val bb = p(lat + 1, lon); val c = p(lat + 1, lon + 1); val d = p(lat, lon + 1)
        b.addTri(a, bb, c)
        b.addTri(a, c, d)
    }
    return b.build()
}
