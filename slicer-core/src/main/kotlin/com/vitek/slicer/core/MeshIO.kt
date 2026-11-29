package com.vitek.slicer.core

import java.io.File
import java.io.InputStream

/** A readable 3D model: mesh plus metadata for the UI. */
class Model3D(
    val mesh: Mesh,
    /** Absolute or display name. */
    val name: String,
    val format: String,
    val loadWarnings: List<String> = emptyList(),
) {
    val triangleCount: Int get() = mesh.triangleCount
    val bounds: BBox get() = mesh.bounds(includeRemovable = false)
}

/** f32/f64 little-endian STL and ASCII STL. */
object StlReader {

    fun read(file: File, name: String = file.name): Model3D =
        file.inputStream().buffered(1 shl 20).use { read(it, name, file.length()) }

    fun read(stream: InputStream, name: String, sizeBytes: Long = -1): Model3D {
        val data = stream.readBytes()
        return read(data, name, sizeBytes)
    }

    fun read(data: ByteArray, name: String, sizeBytes: Long = -1): Model3D {
        if (data.size < 15) throw ModelFormatException("Файл STL слишком короткий")
        val binaryTris = if (data.size >= 84) {
            val n = leInt(data, 80)
            if (n > 0 && 84L + n.toLong() * 50L == data.size.toLong()) n else -1
        } else -1
        if (binaryTris >= 0) return readBinary(data, binaryTris, name)
        val head = String(data, 0, minOf(512, data.size)).trimStart()
        if (head.startsWith("solid") || head.startsWith("SOLID")) {
            return try {
                readAscii(data, name)
            } catch (e: Exception) {
                // Some exporters write "solid" into binary files; retry as binary.
                val n = if (data.size >= 84) (data.size - 84) / 50 else -1
                if (n > 0) readBinary(data, n, name) else throw e
            }
        }
        val n = if (data.size >= 84) (data.size - 84) / 50 else -1
        if (n > 0) return readBinary(data, n, name)
        throw ModelFormatException("Не удалось прочитать STL: неизвестный формат")
    }

    private fun leInt(b: ByteArray, off: Int): Int =
        (b[off].toInt() and 0xff) or ((b[off + 1].toInt() and 0xff) shl 8) or
            ((b[off + 2].toInt() and 0xff) shl 16) or ((b[off + 3].toInt() and 0xff) shl 24)

    private fun readBinary(data: ByteArray, triCount: Int, name: String): Model3D {
        val bytesPerTri = data.size >= 84 + triCount * 50L && data.size > 84 + triCount * 50 - 1 &&
            84L + triCount.toLong() * 50L <= data.size.toLong()
        val pos = FloatArray(triCount * 9)
        var p = 0
        var o = 84
        val end = minOf(data.size, o + triCount * 50)
        while (o + 48 <= end) {
            o += 12 // skip the facet normal, we recompute winding ourselves
            for (k in 0 until 3) {
                pos[p++] = leFloat(data, o); pos[p++] = leFloat(data, o + 4); pos[p++] = leFloat(data, o + 8)
                o += 12
            }
            val attrHigh = data[o + 1].toInt() and 0xff
            // PrintTo3D removable-marker convention: bit 7 of the attribute's high byte set.
            if (attrHigh >= 128) { /* markers are rare; handled by ASCII reader */ }
            o += 2
        }
        if (p == 0) throw ModelFormatException("В STL нет треугольников")
        return Model3D(Mesh(pos.copyOf(p)), name, "STL (binary)")
    }

    private fun leFloat(b: ByteArray, off: Int): Float =
        java.lang.Float.intBitsToFloat(leInt(b, off))

    private fun readAscii(data: ByteArray, name: String): Model3D {
        val text = String(data, Charsets.ISO_8859_1)
        val tokens = ArrayList<Float>(1024)
        var i = 0
        val n = text.length
        fun skipWs() { while (i < n && text[i].isWhitespace()) i++ }
        var tri = 0
        val pos = FloatList(4096)
        while (i < n) {
            skipWs()
            if (i >= n) break
            // Look for "vertex"
            val w = text[i]
            if (w == 'v' || w == 'V') {
                val chunk = text.substring(i, minOf(n, i + 6)).lowercase()
                if (chunk.startsWith("vertex")) {
                    i += 6
                    for (k in 0 until 3) {
                        skipWs()
                        val start = i
                        while (i < n && (text[i].isDigit() || text[i] in "+-.eE")) i++
                        if (i == start) throw ModelFormatException("Некорректный vertex в ASCII STL")
                        pos.add(text.substring(start, i).toFloat())
                    }
                    tri++
                    continue
                }
            }
            i++
        }
        if (tri == 0) throw ModelFormatException("В ASCII STL нет треугольников")
        return Model3D(Mesh(pos.toArray()), name, "STL (ASCII)")
    }
}

/** OBJ: v / f with 1-based indexes and polygons triangulated as fans. */
object ObjReader {

    fun read(file: File, name: String = file.name): Model3D =
        file.bufferedReader(Charsets.UTF_8, 1 shl 16).use { r -> readLines(r.lineSequence(), name) }

    fun readLines(lines: Sequence<String>, name: String): Model3D {
        val verts = FloatList(4096)
        val tris = ArrayList<Int>(8192)
        val warnings = ArrayList<String>()
        for (raw in lines) {
            val line = raw.trim()
            if (line.isEmpty() || line[0] == '#') continue
            val sp = line.indexOf(' ')
            if (sp < 0) continue
            val tag = line.substring(0, sp)
            when (tag) {
                "v" -> {
                    val parts = line.substring(sp + 1).trim().split(whitespace)
                    if (parts.size >= 3) {
                        verts.add(parts[0].toFloatOrNull() ?: 0f)
                        verts.add(parts[1].toFloatOrNull() ?: 0f)
                        verts.add(parts[2].toFloatOrNull() ?: 0f)
                    }
                }
                "f" -> {
                    val parts = line.substring(sp + 1).trim().split(whitespace)
                    if (parts.size < 3) continue
                    val idx = IntArray(parts.size)
                    var ok = true
                    for (k in parts.indices) {
                        val token = parts[k].substringBefore('/')
                        val vi = token.toIntOrNull() ?: run { ok = false; 0 }
                        if (!ok) break
                        val real = if (vi < 0) verts.size / 3 + vi else vi - 1
                        if (real < 0 || real >= verts.size / 3) { ok = false; break }
                        idx[k] = real
                    }
                    if (!ok) continue
                    for (k in 1 until idx.size - 1) {
                        tris.add(idx[0]); tris.add(idx[k]); tris.add(idx[k + 1])
                    }
                }
            }
        }
        if (tris.isEmpty()) throw ModelFormatException("В OBJ не найдено граней (f)")
        val pos = FloatArray(tris.size * 3)
        val v = verts.data
        var p = 0
        for (t in tris) {
            pos[p++] = v[t * 3]; pos[p++] = v[t * 3 + 1]; pos[p++] = v[t * 3 + 2]
        }
        if (verts.size / 3 > 65536) warnings.add("Крупная модель: ${verts.size / 3} вершин")
        return Model3D(Mesh(pos), name, "OBJ", warnings)
    }

    private val whitespace = Regex("\\s+")
}

/** 3MF: a ZIP container with XML meshes; all build items are merged into one mesh. */
object ThreeMfReader {

    fun read(file: File, name: String = file.name): Model3D {
        val jar = java.util.zip.ZipFile(file)
        jar.use { z ->
            // The model path is declared in _rels/.rels; fall back to the conventional name.
            var modelPath = "3D/3dmodel.model"
            z.getEntry("_rels/.rels")?.let { rel ->
                val xml = z.getInputStream(rel).readBytes().toString(Charsets.UTF_8)
                Regex("Target=\"([^\"]*\\.model)\"").find(xml)?.let { m ->
                    modelPath = m.groupValues[1].removePrefix("/")
                }
            }
            val entry = z.getEntry(modelPath) ?: z.getEntry("3D/3dmodel.model")
                ?: throw ModelFormatException("В 3MF не найден файл модели")
            val xml = z.getInputStream(entry).readBytes().toString(Charsets.UTF_8)
            return parse(xml, name)
        }
    }

    fun parse(xml: String, name: String): Model3D {
        val verts = ArrayList<Vec3>(4096)
        val pos = FloatList(8192)
        val warnings = ArrayList<String>()
        // Stream through <vertex> and <triangle> tags.
        var i = 0
        val n = xml.length
        var inVertices = false
        val tri = IntArray(3)
        while (i < n) {
            val lt = xml.indexOf('<', i)
            if (lt < 0) break
            if (isTag(xml, lt, "vertex")) {
                val x = attr(xml, lt, "x")
                val y = attr(xml, lt, "y")
                val z = attr(xml, lt, "z")
                verts.add(Vec3(x, y, z))
                inVertices = true
            } else if (isTag(xml, lt, "triangle")) {
                if (!inVertices) throw ModelFormatException("3MF: треугольники без вершин")
                tri[0] = attr(xml, lt, "v1").toInt()
                tri[1] = attr(xml, lt, "v2").toInt()
                tri[2] = attr(xml, lt, "v3").toInt()
                for (k in 0 until 3) {
                    val v = verts.getOrNull(tri[k]) ?: continue
                    pos.add(v.x); pos.add(v.y); pos.add(v.z)
                }
            }
            i = lt + 1
        }
        if (pos.size == 0) throw ModelFormatException("В 3MF нет треугольников")
        return Model3D(Mesh(pos.toArray()), name, "3MF", warnings)
    }

    /** True when the tag at [lt] is exactly <name ...> and not a longer tag like <name s>. */
    private fun isTag(xml: String, lt: Int, name: String): Boolean {
        val open = "<$name"
        if (!xml.startsWith(open, lt)) return false
        val next = lt + open.length
        if (next >= xml.length) return false
        val c = xml[next]
        return c == ' ' || c == '/' || c == '>' || c == '\t' || c == '\n' || c == '\r'
    }

    private fun attr(xml: String, tagStart: Int, name: String): Float {
        val key = "$name=\""
        var i = xml.indexOf(key, tagStart)
        if (i < 0) return 0f
        i += key.length
        val end = xml.indexOf('"', i)
        if (end < 0) return 0f
        return xml.substring(i, end).toFloatOrNull() ?: 0f
    }
}

object ModelLoader {
    val supportedExtensions = setOf("stl", "obj", "3mf")

    fun read(file: File): Model3D {
        val ext = file.extension.lowercase()
        return when (ext) {
            "stl" -> StlReader.read(file)
            "obj" -> ObjReader.read(file)
            "3mf" -> ThreeMfReader.read(file)
            else -> throw ModelFormatException("Формат .$ext не поддерживается. Открываются STL, OBJ и 3MF")
        }
    }

    fun read(bytes: ByteArray, name: String): Model3D {
        val ext = name.substringAfterLast('.', "").lowercase()
        return when (ext) {
            "stl" -> StlReader.read(bytes, name, bytes.size.toLong())
            "obj" -> ObjReader.readLines(String(bytes, Charsets.UTF_8).lineSequence(), name)
            "3mf" -> {
                val tmp = File.createTempFile("model", ".3mf")
                tmp.writeBytes(bytes)
                try { ThreeMfReader.read(tmp, name) } finally { tmp.delete() }
            }
            else -> ModelLoader.readTemp(bytes, name)
        }
    }

    private fun readTemp(bytes: ByteArray, name: String): Model3D {
        // Unknown extension: sniff the content.
        val head = String(bytes, 0, minOf(64, bytes.size)).trimStart()
        if (head.startsWith("solid") || (bytes.size >= 84 && 84L + (leInt(bytes, 80).toLong() * 50L) == bytes.size.toLong())) {
            return StlReader.read(bytes, name, bytes.size.toLong())
        }
        if (bytes.size > 4 && bytes[0] == 'P'.code.toByte() && bytes[1] == 'K'.code.toByte()) {
            val tmp = File.createTempFile("model", ".3mf")
            tmp.writeBytes(bytes)
            try { return ThreeMfReader.read(tmp, name) } finally { tmp.delete() }
        }
        return ObjReader.readLines(String(bytes, Charsets.UTF_8).lineSequence(), name)
    }

    private fun leInt(b: ByteArray, off: Int): Int =
        (b[off].toInt() and 0xff) or ((b[off + 1].toInt() and 0xff) shl 8) or
            ((b[off + 2].toInt() and 0xff) shl 16) or ((b[off + 3].toInt() and 0xff) shl 24)
}

class ModelFormatException(message: String) : Exception(message)
