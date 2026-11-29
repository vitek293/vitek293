package com.vitek.slicer.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import kotlin.test.assertFalse

/**
 * Desktop JVM tests for the slicing core. They are intentionally geometry-driven: the same
 * code runs on Android, so anything green here is green on a phone.
 */
class SlicerCoreTest {

    private fun cube(size: Float, cx: Float = 0f, cy: Float = 0f, cz: Float = 0f): Mesh {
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

    private fun signedVolume(pos: FloatArray): Double {
        var v = 0.0
        var t = 0
        while (t < pos.size) {
            val ax = pos[t].toDouble(); val ay = pos[t + 1].toDouble(); val az = pos[t + 2].toDouble()
            val bx = pos[t + 3].toDouble(); val by = pos[t + 4].toDouble(); val bz = pos[t + 5].toDouble()
            val cx = pos[t + 6].toDouble(); val cy = pos[t + 7].toDouble(); val cz = pos[t + 8].toDouble()
            v += ax * (by * cz - bz * cy) + ay * (bz * cx - bx * cz) + az * (bx * cy - by * cx)
            t += 9
        }
        return v / 6.0
    }

    @Test
    fun `welding merges vertices and keeps triangles`() {
        val w = MeshWelder.weld(cube(10f))
        assertEquals(12, w.stats.triangleCount)
        assertEquals(8, w.stats.vertexCount)
        assertTrue(signedVolume(w.pos) > 0, "outward orientation expected")
    }

    @Test
    fun `inside-out mesh is fixed`() {
        val w = MeshWelder.weld(cube(10f).inverted())
        assertTrue(signedVolume(w.pos) > 0)
    }

    @Test
    fun `slicing a cube produces a square contour`() {
        val r = Slicer(0.2f).slice(cube(10f, cz = 5f))
        assertEquals(51, r.layers.size)
        val mid = r.layers[r.layers.size / 2]
        assertEquals(1, mid.contours.size)
        val area = kotlin.math.abs(mid.contours[0].signedArea())
        assertTrue(area > 99f && area < 101f, "area=$area")
        assertTrue(polygonContains(mid.contours[0], 0f, 0f))
        assertFalse(polygonContains(mid.contours[0], 6f, 6f))
    }

    @Test
    fun `hollow box keeps its hole`() {
        val tube = hollowBox(20f, 10f, 20f)
        val r = Slicer(0.5f).slice(tube)
        val mid = r.layers[r.layers.size / 2]
        assertEquals(2, mid.contours.size)
        // Even-odd rule: the centre is inside BOTH contours (outer wall and inner wall), so it is
        // a hole. A point in the wall itself must be inside exactly one contour.
        assertEquals(2, mid.contours.count { polygonContains(it, 0f, 0f) }, "centre must be a hole")
        assertEquals(1, mid.contours.count { polygonContains(it, 8.5f, 0f) }, "wall point must be solid")
    }

    @Test
    fun `offset shrinks a square by the requested amount`() {
        val sq = Vec2Array(floatArrayOf(0f, 0f, 10f, 0f, 10f, 10f, 0f, 10f))
        val o = offsetRing(sq, 1f)
        assertEquals(1, o.size)
        val area = kotlin.math.abs(o[0].signedArea())
        assertTrue(area > 63f && area < 65f, "area=$area")
    }

    @Test
    fun `infill lines respect the area`() {
        val circle = circleRing(20f, 64)
        val f = Polygons.infillLines(listOf(circle), 0f, 0.44f, floatArrayOf(-50f, 50f, -50f, 50f))
        var total = 0.0
        var i = 0
        while (i + 3 < f.size) {
            val dx = (f.data[i + 2] - f.data[i]).toDouble()
            val dy = (f.data[i + 3] - f.data[i + 1]).toDouble()
            total += Math.hypot(dx, dy)
            i += 4
        }
        // Area πr² / spacing = π*400/0.44 ≈ 2855 mm of line.
        assertTrue(total > 2600 && total < 3100, "total=$total")
    }

    @Test
    fun `gcode has header layers and footer`() {
        val bed = BedInfo("Test", 0f, 0f, 220f, 220f, 250f)
        val file = java.io.File.createTempFile("test", ".gcode")
        val outcome = SliceJob(cube(20f), PrintSettings(layerHeight = 0.25f), bed).run(file)
        val text = file.readText()
        assertTrue(text.contains("G28"))
        assertTrue(text.contains("; layer 1"))
        assertTrue(text.contains("M84"))
        assertTrue(outcome.filamentMm > 0)
        assertTrue(outcome.layers > 1)
        file.delete()
    }

    @Test
    fun `stl readers parse binary and ascii`() {
        val mesh = cube(4f)
        val bin = StlWriter.binary(mesh)
        assertEquals(12, StlReader.read(bin, "c.stl", bin.size.toLong()).triangleCount)
        val ascii = StlWriter.ascii(mesh)
        assertEquals(12, StlReader.read(ascii.toByteArray(), "c.stl", ascii.length.toLong()).triangleCount)
    }

    @Test
    fun `obj reader triangulates quads`() {
        val obj = "v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf 1 2 3 4\n"
        val m = ObjReader.readLines(obj.lineSequence(), "q.obj")
        assertEquals(2, m.triangleCount)
    }

    @Test
    fun `3mf reader streams triangles`() {
        val xml = """
            <model><resources><object id="1"><mesh>
              <vertices>
                <vertex x="0" y="0" z="0"/><vertex x="1" y="0" z="0"/>
                <vertex x="0" y="1" z="0"/><vertex x="0" y="0" z="1"/>
              </vertices>
              <triangles>
                <triangle v1="0" v2="1" v3="2"/><triangle v1="0" v2="1" v3="3"/>
                <triangle v1="1" v2="2" v3="3"/><triangle v1="2" v2="0" v3="3"/>
              </triangles>
            </mesh></object></resources></model>
        """.trimIndent()
        assertEquals(4, ThreeMfReader.parse(xml, "t.3mf").triangleCount)
    }

    @Test
    fun `infill patterns stay inside the clip box`() {
        val sq = Vec2Array(floatArrayOf(-10f, -10f, 10f, -10f, 10f, 10f, -10f, 10f))
        val clip = floatArrayOf(-10f, 10f, -10f, 10f)
        for (pattern in InfillPattern.entries) {
            val f = Polygons.patternInfill(listOf(sq), pattern, 0, 2f, clip)
            assertTrue(f.size > 0, "$pattern produced no infill")
            var i = 0
            while (i + 3 < f.size) {
                assertTrue(f.data[i] >= -10.01f && f.data[i] <= 10.01f, "$pattern x out of box")
                assertTrue(f.data[i + 1] >= -10.01f && f.data[i + 1] <= 10.01f, "$pattern y out of box")
                i += 4
            }
        }
    }

    @Test
    fun `orca preset inheritance and mapping`() {
        val child = """
            {"type":"process","name":"My 0.20","inherits":"base",
             "layer_height":["0.2"],"wall_loops":["3"],
             "sparse_infill_pattern":["honeycomb"],"sparse_infill_density":["20%"],
             "brim_type":["no_brim"],"brim_width":["5"],
             "nozzle_temperature":["215"],"nozzle_temperature_initial_layer":["225"]}
        """.trimIndent()
        val base = """
            {"type":"process","name":"base","initial_layer_print_height":["0.3"],"line_width":["0.45"]}
        """.trimIndent()
        val profile = OrcaProfileReader.parsePresets(listOf("a.json" to child, "b.json" to base), "a")
        assertEquals("0.3", profile.value("initial_layer_print_height"))
        assertEquals("0.2", profile.value("layer_height"))
        val mapping = OrcaProfileMapper.map(profile)
        val ps = mapping.print!!
        assertEquals(0.2f, ps.layerHeight)
        assertEquals(3, ps.wallCount)
        assertEquals(InfillPattern.HONEYCOMB, ps.infillPattern)
        assertEquals(0.2f, ps.infillPercent)
        assertEquals(0f, ps.brimWidth, "no_brim must cancel the width")
        assertEquals(225, ps.nozzleTempFirstLayer)
    }

    @Test
    fun `orca project config resolves bed and filament`() {
        val text = """
            {"print_settings_id":["P"],"printable_area":["0x0","250x0","250x210","0x210"],
             "printable_height":["220"],"nozzle_diameter":["0.4"],
             "filament_flow_ratio":["0.95"],"filament_max_volumetric_speed":["8"]}
        """.trimIndent()
        val project = OrcaProfileReader.parseProjectConfig(text, "p.3mf")
        val mapping = OrcaProfileMapper.map(project)
        assertEquals(250f, mapping.printer!!.bedX)
        assertEquals(210f, mapping.printer!!.bedY)
        assertEquals(220f, mapping.printer!!.bedZ)
        assertEquals(0.95f, mapping.print!!.flowRatio)
        assertEquals(8f, mapping.print!!.maxVolumetricSpeed)
    }

    @Test
    fun `gcode honours imported temperatures and speeds`() {
        val bed = BedInfo("Test", 0f, 0f, 220f, 220f, 250f)
        val settings = PrintSettings(
            layerHeight = 0.25f, nozzleTemp = 210, bedHeat = 60,
            nozzleTempFirstLayer = 220, bedTempFirstLayer = 65,
            infillPattern = InfillPattern.GRID, flowRatio = 0.95f, fanPercent = 70,
            maxVolumetricSpeed = 5f, skirtLoops = 0,
        )
        val file = java.io.File.createTempFile("test", ".gcode")
        SliceJob(cube(20f), settings, bed).run(file)
        val text = file.readText()
        assertTrue(text.contains("M104 S220 ; first layer nozzle"))
        assertTrue(text.contains("M140 S65 ; first layer bed"))
        assertTrue(text.contains("M104 S210"), "returns to steady temperature")
        assertTrue(text.contains("M106 S178 ; fan on"), "fan duty from profile")
        assertTrue(text.contains("infill pattern: grid"))
        file.delete()
    }

    @Test
    fun `volumetric limit caps the feed rate`() {
        val s = PrintSettings(layerHeight = 0.2f, lineWidth = 0.5f, maxVolumetricSpeed = 8f)
        // 8 mm3/s over a 0.1 mm2 bead = 80 mm/s.
        assertEquals(4800, s.cappedFeedMmPerMin(6000, 0.2f * 0.5f))
        assertEquals(2400, s.cappedFeedMmPerMin(2400, 0.2f * 0.5f))
    }

    // ---------------------------------------------------------------- helpers

    private fun circleRing(r: Float, n: Int): Vec2Array {
        val pts = ArrayList<Vec2>(n)
        for (i in 0 until n) {
            val a = 2.0 * Math.PI * i / n
            pts.add(Vec2((r * Math.cos(a)).toFloat(), (r * Math.sin(a)).toFloat()))
        }
        return Vec2Array.fromPoints(pts)
    }

    private fun hollowBox(outer: Float, inner: Float, height: Float): Mesh {
        val b = MeshBuilder()
        val o = outer / 2f
        val i = inner / 2f
        fun v(x: Float, y: Float, z: Float) = Vec3(x, y, z)
        b.addQuad(v(-o, -o, 0f), v(o, -o, 0f), v(o, -o, height), v(-o, -o, height))
        b.addQuad(v(o, -o, 0f), v(o, o, 0f), v(o, o, height), v(o, -o, height))
        b.addQuad(v(o, o, 0f), v(-o, o, 0f), v(-o, o, height), v(o, o, height))
        b.addQuad(v(-o, o, 0f), v(-o, -o, 0f), v(-o, -o, height), v(-o, o, height))
        b.addQuad(v(-i, -i, 0f), v(-i, -i, height), v(i, -i, height), v(i, -i, 0f))
        b.addQuad(v(i, -i, 0f), v(i, -i, height), v(i, i, height), v(i, i, 0f))
        b.addQuad(v(i, i, 0f), v(i, i, height), v(-i, i, height), v(-i, i, 0f))
        b.addQuad(v(-i, i, 0f), v(-i, i, height), v(-i, -i, height), v(-i, -i, 0f))
        b.addQuad(v(-o, -o, 0f), v(-i, -i, 0f), v(i, -i, 0f), v(o, -o, 0f))
        b.addQuad(v(-o, o, 0f), v(o, o, 0f), v(i, i, 0f), v(-i, i, 0f))
        b.addQuad(v(-o, -o, height), v(o, -o, height), v(i, -i, height), v(-i, -i, height))
        b.addQuad(v(-o, o, height), v(-i, i, height), v(i, i, height), v(o, o, height))
        return b.build()
    }

    private fun Mesh.inverted(): Mesh {
        val out = FloatArray(pos.size)
        var i = 0
        while (i < pos.size) {
            out[i] = pos[i]; out[i + 1] = pos[i + 1]; out[i + 2] = pos[i + 2]
            out[i + 3] = pos[i + 6]; out[i + 4] = pos[i + 7]; out[i + 5] = pos[i + 8]
            out[i + 6] = pos[i + 3]; out[i + 7] = pos[i + 4]; out[i + 8] = pos[i + 5]
            i += 9
        }
        return Mesh(out)
    }
}

/** Small STL writer used only by the tests to produce reference files. */
object StlWriter {
    fun binary(mesh: Mesh): ByteArray {
        val buf = java.io.ByteArrayOutputStream(84 + mesh.triangleCount * 50)
        buf.write(ByteArray(80))
        buf.write(java.nio.ByteBuffer.allocate(4).order(java.nio.ByteOrder.LITTLE_ENDIAN)
            .putInt(mesh.triangleCount).array())
        val bb = java.nio.ByteBuffer.allocate(50).order(java.nio.ByteOrder.LITTLE_ENDIAN)
        for (t in 0 until mesh.triangleCount) {
            bb.clear()
            bb.putFloat(0f); bb.putFloat(0f); bb.putFloat(0f)   // normal
            for (k in 0 until 9) bb.putFloat(mesh.pos[t * 9 + k]) // three vertices
            bb.putShort(0)
            buf.write(bb.array())
        }
        return buf.toByteArray()
    }

    fun ascii(mesh: Mesh): String {
        val sb = StringBuilder("solid t\n")
        for (t in 0 until mesh.triangleCount) {
            sb.append("facet normal 0 0 0\nouter loop\n")
            for (k in 0 until 3) {
                val o = t * 9 + k * 3
                sb.append("vertex ${mesh.pos[o]} ${mesh.pos[o + 1]} ${mesh.pos[o + 2]}\n")
            }
            sb.append("endloop\nendfacet\n")
        }
        return sb.append("endsolid t\n").toString()
    }
}
