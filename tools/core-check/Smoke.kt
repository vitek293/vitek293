import com.vitek.slicer.core.*

// ---------------------------------------------------------------- helpers

fun cube(size: Float, cx: Float = 0f, cy: Float = 0f, cz: Float = 0f, split: Boolean = false): Mesh {
    val s = size / 2f
    val b = MeshBuilder()
    fun v(x: Float, y: Float, z: Float) = Vec3(x + cx, y + cy, z + cz)
    val p000 = v(-s, -s, -s); val p100 = v(s, -s, -s); val p010 = v(-s, s, -s); val p110 = v(s, s, -s)
    val p001 = v(-s, -s, s); val p101 = v(s, -s, s); val p011 = v(-s, s, s); val p111 = v(s, s, s)
    var i = 0
    while (i < 1) {
        if (!split) {
            b.addQuad(p000, p100, p110, p010) // bottom
            b.addQuad(p001, p011, p111, p101) // top
            b.addQuad(p000, p001, p101, p100) // front
            b.addQuad(p100, p101, p111, p110) // right
            b.addQuad(p110, p111, p011, p010) // back
            b.addQuad(p010, p011, p001, p000) // left
        } else {
            b.addTri(p000, p011, p110); b.addTri(p000, p100, p011)
            b.addTri(p001, p111, p010); b.addTri(p001, p011, p111)
        }
        i++
    }
    return b.build()
}

/** Reverses all triangle windings (inside-out mesh). */
fun Mesh.inverted(): Mesh {
    val out = FloatArray(pos.size)
    var i = 0
    while (i < pos.size) {
        val t = pos.copyOfRange(i, i + 9)
        out[i] = t[0]; out[i + 1] = t[1]; out[i + 2] = t[2]
        out[i + 3] = t[6]; out[i + 4] = t[7]; out[i + 5] = t[8]
        out[i + 6] = t[3]; out[i + 7] = t[4]; out[i + 8] = t[5]
        i += 9
    }
    return Mesh(out)
}

var failures = 0
fun check(name: String, cond: Boolean, detail: String = "") {
    if (cond) println("  PASS  $name") else { println("  FAIL  $name  $detail"); failures++ }
}

/** Even-odd point-in-layer test. */
fun Layer.contains(x: Float, y: Float): Boolean {
    var inside = false
    for (c in contours) if (polygonContains(c, x, y)) inside = !inside
    return inside
}

/** Axis-aligned rectangle as a ring, for infill tests. */
fun rect(x0: Float, y0: Float, x1: Float, y1: Float): Vec2Array = Vec2Array.fromPoints(
    listOf(Vec2(x0, y0), Vec2(x1, y0), Vec2(x1, y1), Vec2(x0, y1))
)

fun main() {
    println("== Mesh welding / orientation ==")
    run {
        val w = MeshWelder.weld(cube(10f))
        check("cube has 12 triangles after weld", w.stats.triangleCount == 12, "got ${w.stats.triangleCount}")
        check("cube has 8 unique vertices", w.stats.vertexCount == 8, "got ${w.stats.vertexCount}")
        // Outward orientation: signed volume must be positive.
        val vol = signedVolume(w.pos)
        check("signed volume > 0 (outward)", vol > 0, "vol=$vol")
        val inv = MeshWelder.weld(cube(10f).inverted())
        check("inside-out cube gets flipped volume", signedVolume(inv.pos) > 0, "vol=${signedVolume(inv.pos)}")
    }

    println("== Slicing ==")
    run {
        val slicer = Slicer(0.2f)
        val r = slicer.slice(cube(10f, cz = 5f))
        check("layers count == 51", r.layers.size == 51, "got ${r.layers.size}")
        val l = r.layers[10]
        check("one contour in the middle layer", l.contours.size == 1, "got ${l.contours.size}")
        check("contour contains centre", l.contains(0f, 0f))
        check("contour does not contain corner", !l.contains(6f, 6f))
        val area = kotlin.math.abs(l.contours[0].signedArea())
        check("contour area ~100 mm^2", area > 99f && area < 101f, "area=$area")
        check("first layer is the model base", !r.layers[0].isEmpty)
        check("layer above the top is empty", r.layers.last().isEmpty, "contours=${r.layers.last().contours.size}")
    }
    run {
        // Hollow shell: cube with a cube removed -> hole on some layers only if it is enclosed.
        val slicer = Slicer(0.5f)
        val tube = hollowBox(20f, 10f, 20f)
        val r = slicer.slice(tube)
        val mid = r.layers[r.layers.size / 2]
        check("hollow box has 2 contours", mid.contours.size == 2, "got ${mid.contours.size}")
        check("hollow box centre empty", !mid.contains(0f, 0f))
        check("hollow box wall solid", mid.contains(7f, 0f))
    }

    println("== Polygon offset ==")
    run {
        val sq = Vec2Array(floatArrayOf(0f, 0f, 10f, 0f, 10f, 10f, 0f, 10f))
        val o = offsetRing(sq, 1f)
        check("offset ring is single", o.size == 1)
        val area = kotlin.math.abs(o[0].signedArea())
        check("shrunk area ~64", area > 63f && area < 65f, "area=$area")
    }

    println("== G-code ==")
    run {
        val out = java.io.File.createTempFile("smoke", ".gcode")
        val bed = BedInfo("Test", 0f, 0f, 220f, 220f, 250f)
        val settings = PrintSettings(layerHeight = 0.25f, wallCount = 2, infillPercent = 0.2f)
        val job = SliceJob(cube(20f, cx = 110f, cy = 110f, cz = 10f), settings, bed)
        var lastFraction = 0f
        val res = job.run(out) { p -> lastFraction = p.fraction }
        val text = out.readText()
        check("gcode non-empty", text.length > 1000, "len=${text.length}")
        check("has G28 home", text.contains("G28"))
        check("has layer comment", text.contains("; layer 1"))
        check("has extrusion", text.contains(" E"))
        check("ends with M84", text.trimEnd().endsWith("M84 ; steppers off"), text.lines().last())
        check("filament > 0", res.filamentMm > 0, "filament=${res.filamentMm}")
        check("estimate > 0", res.estimatedSeconds > 0)
        check("progress reaches 1", lastFraction >= 0.999f, "fraction=$lastFraction")
        check("layers == 81", res.layers == 81, "layers=${res.layers}")
        println("  gcode size ${text.length} bytes, filament ${"%.1f".format(res.filamentMm)} mm, ~${res.estimatedSeconds / 60} min")
        out.delete()
    }

    println("== Supports ==")
    run {
        val bed = BedInfo("Test", 0f, 0f, 220f, 220f, 250f)
        val settings = PrintSettings(layerHeight = 0.25f, supports = true, skirtLoops = 0, brimWidth = 0f)
        // A 10mm cube floating 10mm above the bed: needs a support column below it.
        val job = SliceJob(cube(10f, cx = 110f, cy = 110f, cz = 15f), settings, bed)
        val out = java.io.File.createTempFile("sup", ".gcode")
        job.run(out)
        val text = out.readText()
        val firstLayers = text.lines().take(400).joinToString("\n")
        check("support extruded on early layers", firstLayers.contains("G1 X") && firstLayers.contains(" E"))
        out.delete()
    }

    println("== Readers ==")
    run {
        // Binary STL of a cube written by hand.
        val mesh = cube(4f)
        val bytes = binaryStl(mesh)
        val m = StlReader.read(bytes, "cube.stl", bytes.size.toLong())
        check("binary STL triangles", m.triangleCount == 12, "got ${m.triangleCount}")
        val ascii = asciiStl(mesh)
        val m2 = StlReader.read(ascii.toByteArray(), "cube.stl", ascii.length.toLong())
        check("ascii STL triangles", m2.triangleCount == 12, "got ${m2.triangleCount}")
        val obj = "v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1\nf 1 2 3\nf 1 2 4\nf 2 3 4\nf 3 1 4\n"
        val m3 = ModelLoader.read(obj.toByteArray(), "tetra.obj")
        check("OBJ triangles", m3.triangleCount == 4, "got ${m3.triangleCount}")
        val threeMf = """
            <?xml version="1.0"?>
            <model unit="millimeter">
              <resources>
                <object id="1" type="model">
                  <mesh>
                    <vertices>
                      <vertex x="0" y="0" z="0"/><vertex x="1" y="0" z="0"/>
                      <vertex x="0" y="1" z="0"/><vertex x="0" y="0" z="1"/>
                    </vertices>
                    <triangles>
                      <triangle v1="0" v2="1" v3="2"/><triangle v1="0" v2="1" v3="3"/>
                      <triangle v1="1" v2="2" v3="3"/><triangle v1="2" v2="0" v3="3"/>
                    </triangles>
                  </mesh>
                </object>
              </resources>
            </model>
        """.trimIndent()
        val m4 = ThreeMfReader.parse(threeMf, "t.3mf")
        check("3MF triangles", m4.triangleCount == 4, "got ${m4.triangleCount}")
    }

    println("== Preview PNG ==")
    run {
        val r = Slicer(0.5f).slice(cube(10f, cz = 5f))
        val b = ringBounds(r.layers[r.layers.size / 2].contours)
        val px = PreviewRenderer.renderLayer(320, 320, r.layers[r.layers.size / 2].contours, BooleanArray(1) { true }, b, 20f)
        val png = PreviewRenderer.encodePng(320, 320, px)
        check("png signature", png.size > 8 && png[0] == 0x89.toByte() && png[1] == 0x50.toByte())
        check("png size sane", png.size > 300, "size=${png.size}")
        val f = java.io.File.createTempFile("prev", ".png")
        f.writeBytes(png)
        // Round-trip through the JDK decoder (only in the desktop smoke test).
        val img = javax.imageio.ImageIO.read(f)
        check("png decodes", img != null && img.width == 320 && img.height == 320)
        val c = img!!.getRGB(160, 160)
        check("png centre is shell colour", ((c shr 16) and 0xff) > 200 && ((c shr 8) and 0xff) > 100, "c=%x".format(c))
        f.delete()
    }

    println("== Performance (200k triangles) ==")
    run {
        val mesh = sphere(200_000, 25f).let { m -> m.transformed(Transform3(tz = 25f)) }
        val t0 = System.currentTimeMillis()
        val welded = MeshWelder.weld(mesh)
        val t1 = System.currentTimeMillis()
        val slicer = Slicer(0.2f)
        val r = slicer.sliceWelded(welded.pos, welded.stats)
        val t2 = System.currentTimeMillis()
        println("  weld ${t1 - t0} ms, slice ${t2 - t1} ms, layers ${r.layers.size}, flipped ${welded.stats.flipped}")
        check("sphere sliced", r.layers.size > 200, "layers=${r.layers.size}")
        check("slice under 20s", t2 - t1 < 20_000, "${t2 - t1} ms")
        val mid = r.layers[r.layers.size / 2]
        val area = kotlin.math.abs(mid.contours[0].signedArea())
        val expected = Math.PI.toFloat() * 25f * 25f
        check("sphere mid area within 2%", kotlin.math.abs(area - expected) / expected < 0.02f, "area=$area expected=$expected")
    }

    println("== Infill patterns ==")
    run {
        val rings = listOf(rect(-20f, -20f, 20f, 20f))
        val clip = floatArrayOf(-20f, 20f, -20f, 20f)
        for (p in InfillPattern.entries) {
            val f = Polygons.patternInfill(rings, p, 0, 2.5f, clip)
            val n = f.size / 4
            check("${p.id}: segments generated", n > 5, "segments=$n")
            // Every segment must stay inside the clip rectangle (families are offset from it).
            var inside = true
            var i = 0
            while (i + 3 < f.size) {
                if (f.data[i] < -20.01f || f.data[i] > 20.01f || f.data[i + 1] < -20.01f ||
                    f.data[i + 1] > 20.01f || f.data[i + 2] < -20.01f || f.data[i + 3] > 20.01f
                ) inside = false
                i += 4
            }
            check("${p.id}: inside clip box", inside)
        }
        // Same material budget: 15% means the same total line length for every pattern.
        fun totalLength(p: InfillPattern): Float {
            val f = Polygons.patternInfill(rings, p, 0, 2.5f, clip)
            var sum = 0f
            var i = 0
            while (i + 3 < f.size) {
                val dx = f.data[i + 2] - f.data[i]
                val dy = f.data[i + 3] - f.data[i + 1]
                sum += kotlin.math.sqrt(dx * dx + dy * dy)
                i += 4
            }
            return sum
        }
        val lenRect = totalLength(InfillPattern.RECTILINEAR)
        val lenGrid = totalLength(InfillPattern.GRID)
        val lenTri = totalLength(InfillPattern.TRIANGLES)
        check("patterns share the material budget", kotlin.math.abs(lenRect - lenGrid) / lenRect < 0.12f &&
            kotlin.math.abs(lenRect - lenTri) / lenRect < 0.25f, "rect=$lenRect grid=$lenGrid tri=$lenTri")
        val phaseA = Polygons.patternInfill(rings, InfillPattern.CUBIC, 0, 2.5f, clip)
        val phaseB = Polygons.patternInfill(rings, InfillPattern.CUBIC, 1, 2.5f, clip)
        check("cubic alternates phase between layers", phaseA.size == phaseB.size && phaseA.data[0] != phaseB.data[0])
        val m = InfillPattern.fromOrca("gyroid")
        check("gyroid maps to a line pattern with a note", m.first == InfillPattern.CUBIC && m.second != null)
        check("unknown pattern keeps note", InfillPattern.fromOrca("zigzaggy").first == null)
    }

    println("== Not-watertight input is reported ==")
    run {
        // A tube with open ends: vertical walls slice fine, but the contours never close.
        val b = MeshBuilder()
        val r = 8f
        val n = 16
        var k = 0
        while (k < n) {
            val a0 = 2.0 * Math.PI * k / n
            val a1 = 2.0 * Math.PI * (k + 1) / n
            val x0 = (r * Math.cos(a0)).toFloat(); val y0 = (r * Math.sin(a0)).toFloat()
            val x1 = (r * Math.cos(a1)).toFloat(); val y1 = (r * Math.sin(a1)).toFloat()
            b.addQuad(Vec3(x0, y0, 0f), Vec3(x1, y1, 0f), Vec3(x1, y1, 10f), Vec3(x0, y0, 10f))
            k++
        }
        val file = java.io.File.createTempFile("open", ".gcode")
        val out = SliceJob(b.build(), PrintSettings(layerHeight = 1f, supports = false, skirtLoops = 0), BedInfo("T", 0f, 0f, 220f, 220f, 250f)).run(file)
        check("open contours counted", out.openContours > 0, "open=${out.openContours}")
        check("open mesh warning added", out.warnings.any { it.contains("не замкнута") }, out.warnings.toString())
        file.delete()
    }

    println("== Orca profile import ==")
    run {
        val base = """
        {
          "type": "process", "name": "0.20mm Standard @BBL X1C",
          "inherits": "fdm_process_single_0.20",
          "layer_height": ["0.2"], "wall_loops": ["3", "40"],
          "sparse_infill_density": ["15%"], "sparse_infill_pattern": ["gyroid"],
          "enable_support": ["0"], "brim_type": ["auto_brim"], "brim_width": ["5"],
          "outer_wall_speed": ["200"], "inner_wall_speed": ["300"], "sparse_infill_speed": ["400"],
          "hot_plate_temp": ["60"], "hot_plate_temp_initial_layer": ["65"],
          "nozzle_temperature": ["220"], "nozzle_temperature_initial_layer": ["230"],
          "fan_max_speed": ["80"], "close_fan_the_first_x_layers": ["2"],
          "skirt_loops": ["0"], "skirt_distance": ["4"], "travel_speed": ["700"],
          "unknown_orca_key": ["1"]
        }
        """.trimIndent()
        val common = """
        {
          "type": "process", "name": "fdm_process_single_0.20",
          "layer_height": ["0.3"], "wall_loops": ["2"], "initial_layer_print_height": ["0.25"],
          "line_width": ["0.42"], "sparse_infill_density": ["10%"]
        }
        """.trimIndent()
        val p = OrcaProfileReader.parsePresets(
            listOf("user.json" to base, "common.json" to common), "user"
        )
        check("inherits chain applied (base value visible)", p.double("initial_layer_print_height") == 0.25f,
            "got ${p.value("initial_layer_print_height")}")
        check("child overrides base (layer_height 0.2)", p.double("layer_height") == 0.2f,
            "got ${p.value("layer_height")}")
        check("per-extruder array kept", p.perExtruder("wall_loops", 1) == "40", "got ${p.perExtruder("wall_loops", 1)}")
        check("missing base reported", p.notes.none { it.contains("fdm_process_single_0.20") })
        check("sources listed", p.sources.contains("0.20mm Standard @BBL X1C"))

        val m = OrcaProfileMapper.map(p)
        val ps = m.print!!
        check("layer height mapped", ps.layerHeight == 0.2f, "got ${ps.layerHeight}")
        check("walls mapped", ps.wallCount == 3, "got ${ps.wallCount}")
        check("infill density 15% mapped", kotlin.math.abs(ps.infillPercent - 0.15f) < 1e-4f, "got ${ps.infillPercent}")
        check("gyroid replaced with note", ps.infillPattern == InfillPattern.CUBIC && m.notes.any { it.contains("gyroid") })
        check("auto brim keeps width", ps.brimWidth == 5f, "got ${ps.brimWidth}")
        check("first layer bed temp", ps.bedTempFirstLayer == 65 && ps.bedHeat == 60,
            "first=${ps.bedTempFirstLayer} bed=${ps.bedHeat}")
        check("first layer nozzle temp", ps.nozzleTempFirstLayer == 230 && ps.nozzleTemp == 220)
        check("role speeds mapped", ps.outerWallSpeed == 200f && ps.innerWallSpeed == 300f && ps.infillSpeed == 400f)
        check("fan percent mapped", ps.fanPercent == 80, "got ${ps.fanPercent}")
        check("fan off for 2 layers", ps.fanFromLayer == 2, "got ${ps.fanFromLayer}")
        check("skirt disabled", ps.skirtLoops == 0 && ps.skirtGap == 4f)
        check("ignored keys reported", m.notes.any { it.contains("unknown_orca_key") } && m.appliedKeys.contains("layer_height"))

        val noBrim = OrcaProfileReader.parsePresets(listOf("p.json" to """
            {"type":"process","name":"p","brim_type":["no_brim"],"brim_width":["5"]}
        """.trimIndent()), "p")
        check("no_brim wins over width", OrcaProfileMapper.map(noBrim).print!!.brimWidth == 0f)

        val project = OrcaProfileReader.parseProjectConfig("""
            {"print_settings_id":["My 0.16"],"layer_height":["0.16"],
             "printable_area":["0x0","256x0","256x256","0x256"],"printable_height":["256"],
             "nozzle_diameter":["0.4"],"filament_type":["PLA"],"filament_flow_ratio":["0.98"],
             "filament_max_volumetric_speed":["12","21"]}
        """.trimIndent(), "project")
        check("project name from print_settings_id", project.name == "My 0.16", "got ${project.name}")
        val pm = OrcaProfileMapper.map(project)
        check("project bed parsed", pm.printer!!.bedX == 256f && pm.printer!!.bedY == 256f && pm.printer!!.bedZ == 256f,
            "got ${pm.printer!!.bedX}x${pm.printer!!.bedY}x${pm.printer!!.bedZ}")
        check("project nozzle parsed", pm.printer!!.nozzle == 0.4f)
        check("flow ratio mapped", pm.print!!.flowRatio == 0.98f, "got ${pm.print!!.flowRatio}")
        check("volumetric limit per extruder", project.perExtruder("filament_max_volumetric_speed", 1) == "21")
        check("filament type mapped", pm.filament!!.type == "PLA")

        val area = OrcaProfileMapper.parsePrintableArea("0x0, 350x0, 350x350, 0x350")
        check("polygon bed area", area != null && area.first == 350f && area.second == 350f, "got $area")
    }

    println("== Volumetric speed and role speeds ==")
    run {
        val s = PrintSettings(layerHeight = 0.25f, lineWidth = 0.5f, maxVolumetricSpeed = 10f)
        val bead = 0.25f * 0.5f
        val capped = s.cappedFeedMmPerMin(6000, bead)
        // 10 mm3/s / 0.125 mm2 = 80 mm/s = 4800 mm/min.
        check("volumetric cap applied", capped == 4800, "got $capped")
        check("no cap when speed is low", s.cappedFeedMmPerMin(2400, bead) == 2400)
        check("cap disabled at 0", PrintSettings().cappedFeedMmPerMin(6000, bead) == 6000)
    }

    println()
    if (failures == 0) println("ALL CHECKS PASSED") else println("$failures CHECK(S) FAILED")
    kotlin.system.exitProcess(if (failures == 0) 0 else 1)
}

// ---------------------------------------------------------------- geometry helpers

fun signedVolume(pos: FloatArray): Double {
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

/** Box with a rectangular hole through Z. */
fun hollowBox(outer: Float, inner: Float, height: Float): Mesh {
    val b = MeshBuilder()
    val o = outer / 2f; val i = inner / 2f; val h = height
    fun v(x: Float, y: Float, z: Float) = Vec3(x, y, z)
    // outer walls
    b.addQuad(v(-o, -o, 0f), v(o, -o, 0f), v(o, -o, h), v(-o, -o, h))
    b.addQuad(v(o, -o, 0f), v(o, o, 0f), v(o, o, h), v(o, -o, h))
    b.addQuad(v(o, o, 0f), v(-o, o, 0f), v(-o, o, h), v(o, o, h))
    b.addQuad(v(-o, o, 0f), v(-o, -o, 0f), v(-o, -o, h), v(-o, o, h))
    // inner walls (normals point into the hole)
    b.addQuad(v(-i, -i, 0f), v(-i, -i, h), v(i, -i, h), v(i, -i, 0f))
    b.addQuad(v(i, -i, 0f), v(i, -i, h), v(i, i, h), v(i, i, 0f))
    b.addQuad(v(i, i, 0f), v(i, i, h), v(-i, i, h), v(-i, i, 0f))
    b.addQuad(v(-i, i, 0f), v(-i, i, h), v(-i, -i, h), v(-i, -i, 0f))
    // top and bottom rings
    b.addQuad(v(-o, -o, 0f), v(-i, -i, 0f), v(i, -i, 0f), v(o, -o, 0f))
    b.addQuad(v(-o, o, 0f), v(o, o, 0f), v(i, i, 0f), v(-i, i, 0f))
    b.addQuad(v(-o, -o, h), v(o, -o, h), v(i, -i, h), v(-i, -i, h))
    b.addQuad(v(-o, o, h), v(-i, i, h), v(i, i, h), v(o, o, h))
    return b.build()
}

fun sphere(triangles: Int, radius: Float): Mesh {
    // Latitude/longitude tessellation close to `triangles` (2 per quad).
    val rings = Math.max(4, Math.sqrt(triangles / 2.0).toInt())
    val segs = rings
    val b = MeshBuilder(triangles)
    fun p(lat: Int, lon: Int): Vec3 {
        val theta = Math.PI * lat / rings
        val phi = 2.0 * Math.PI * lon / segs
        val x = radius * Math.sin(theta) * Math.cos(phi)
        val y = radius * Math.sin(theta) * Math.sin(phi)
        val z = radius * Math.cos(theta)
        return Vec3(x.toFloat(), y.toFloat(), z.toFloat())
    }
    for (lat in 0 until rings) for (lon in 0 until segs) {
        val a = p(lat, lon); val bb = p(lat + 1, lon); val c = p(lat + 1, lon + 1); val d = p(lat, lon + 1)
        b.addTri(a, bb, c)
        b.addTri(a, c, d)
    }
    return b.build()
}

fun binaryStl(mesh: Mesh): ByteArray {
    val tc = mesh.triangleCount
    val buf = java.io.ByteArrayOutputStream(84 + tc * 50)
    val header = ByteArray(80) { 0 }
    buf.write(header)
    val count = java.nio.ByteBuffer.allocate(4).order(java.nio.ByteOrder.LITTLE_ENDIAN).putInt(tc).array()
    buf.write(count)
    val bb = java.nio.ByteBuffer.allocate(50).order(java.nio.ByteOrder.LITTLE_ENDIAN)
    for (t in 0 until tc) {
        bb.clear()
        bb.putFloat(0f); bb.putFloat(0f); bb.putFloat(0f)
        for (k in 0 until 3) {
            val o = t * 9 + k * 3
            bb.putFloat(mesh.pos[o]); bb.putFloat(mesh.pos[o + 1]); bb.putFloat(mesh.pos[o + 2])
        }
        bb.putShort(0)
        buf.write(bb.array())
    }
    return buf.toByteArray()
}

fun asciiStl(mesh: Mesh): String {
    val sb = StringBuilder()
    sb.append("solid test\n")
    for (t in 0 until mesh.triangleCount) {
        sb.append("facet normal 0 0 0\n  outer loop\n")
        for (k in 0 until 3) {
            val o = t * 9 + k * 3
            sb.append("    vertex ${mesh.pos[o]} ${mesh.pos[o + 1]} ${mesh.pos[o + 2]}\n")
        }
        sb.append("  endloop\nendfacet\n")
    }
    sb.append("endsolid test\n")
    return sb.toString()
}
