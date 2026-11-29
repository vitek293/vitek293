package com.vitek.slicer.ui

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import com.vitek.slicer.core.Model3D
import com.vitek.slicer.core.ModelLoader
import java.io.File

/**
 * Opening and keeping models, outputs and settings on disk.
 *
 * Everything lives in the app's private files directory, so no storage permission is needed:
 * models picked with the system file picker are copied in, and the generated G-code is offered
 * through a FileProvider / share sheet instead of being written to shared storage.
 */
object ModelStore {

    private const val MAX_MODEL_BYTES = 400L * 1024 * 1024

    fun modelsDir(context: Context): File = File(context.filesDir, "models").apply { mkdirs() }
    fun outputDir(context: Context): File = File(context.filesDir, "gcode").apply { mkdirs() }
    fun previewsDir(context: Context): File = File(context.filesDir, "previews").apply { mkdirs() }

    /** Display name for a content:// or file:// uri. */
    fun displayName(context: Context, uri: Uri): String {
        if (uri.scheme == "content") {
            // Note: a shared file can have no name in the resolver; fall back to the uri path.
            var name: String? = null
            runCatching {
                context.contentResolver.query(uri, null, null, null, null)?.use { c ->
                    val idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    if (idx >= 0 && c.moveToFirst()) name = c.getString(idx)
                }
            }
            if (!name.isNullOrBlank()) return name!!
        }
        return uri.lastPathSegment?.substringAfterLast('/') ?: "model.stl"
    }

    fun sizeOf(context: Context, uri: Uri): Long {
        if (uri.scheme == "content") {
            runCatching {
                context.contentResolver.query(uri, null, null, null, null)?.use { c ->
                    val idx = c.getColumnIndex(OpenableColumns.SIZE)
                    if (idx >= 0 && c.moveToFirst()) return c.getLong(idx)
                }
            }
        }
        if (uri.scheme == "file") {
            return runCatching { File(uri.path!!).length() }.getOrDefault(-1L)
        }
        return -1L
    }

    /** Copies [uri] into private storage and parses it. Returns the model plus the local file. */
    fun importModel(context: Context, uri: Uri): Pair<Model3D, File> {
        val name = displayName(context, uri)
        val size = sizeOf(context, uri)
        require(size < 0 || size <= MAX_MODEL_BYTES) {
            "Файл слишком большой: ${size / (1024 * 1024)} МБ. Предел — 400 МБ"
        }
        val safeName = name.replace(Regex("[^\\p{L}\\p{N}._-]"), "_").takeLast(64)
        val target = File(modelsDir(context), "${System.currentTimeMillis()}_$safeName")
        val input = if (uri.scheme == "content") {
            context.contentResolver.openInputStream(uri)
        } else {
            File(uri.path!!).inputStream()
        } ?: error("Не удалось открыть файл")
        input.use { source ->
            target.outputStream().buffered(1 shl 20).use { out -> source.copyTo(out, 1 shl 20) }
        }
        val model = ModelLoader.read(target)
        return model to target
    }

    /** Writes a preview PNG (ARGB pixels) next to the outputs. */
    fun savePreview(context: Context, file: File, width: Int, height: Int, argb: IntArray): Boolean =
        com.vitek.slicer.core.PreviewRenderer.savePng(width, height, argb, file)

    /** G-code output file for [modelName]; keeps only the last few files to save space. */
    fun newGcodeFile(context: Context, modelName: String, profile: String): File {
        val dir = outputDir(context)
        val base = modelName.substringBeforeLast('.').replace(Regex("[^\\p{L}\\p{N}._-]"), "_").take(40)
        val stamp = java.text.SimpleDateFormat("yyyyMMdd-HHmm", java.util.Locale.US).format(java.util.Date())
        val file = File(dir, "$base-$profile-$stamp.gcode")
        // Keep at most 6 generated files.
        dir.listFiles()?.sortedByDescending { it.lastModified() }?.drop(5)?.forEach { it.delete() }
        return file
    }

    fun humanSize(bytes: Long): String = when {
        bytes >= 1024L * 1024L -> "%.1f МБ".format(bytes / (1024f * 1024f))
        bytes >= 1024L -> "%.0f КБ".format(bytes / 1024f)
        else -> "$bytes Б"
    }

    /** Preferences: printer preset, quality preset, supports and custom overrides. */
    class Settings(context: Context) {
        private val prefs = context.getSharedPreferences("slicer", Context.MODE_PRIVATE)

        var presetId: String
            get() = prefs.getString("printer", BedPreset.ENDER3.name) ?: BedPreset.ENDER3.name
            set(v) = prefs.edit().putString("printer", v).apply()
        var qualityId: String
            get() = prefs.getString("quality", QualityPreset.NORMAL.name) ?: QualityPreset.NORMAL.name
            set(v) = prefs.edit().putString("quality", v).apply()
        var supports: Boolean
            get() = prefs.getBoolean("supports", false)
            set(v) = prefs.edit().putBoolean("supports", v).apply()
        var brim: Float
            get() = prefs.getFloat("brim", 0f)
            set(v) = prefs.edit().putFloat("brim", v).apply()
        var layerHeight: Float
            get() = prefs.getFloat("layer", 0f)
            set(v) = prefs.edit().putFloat("layer", v).apply()
        var infill: Float
            get() = prefs.getFloat("infill", 0f)
            set(v) = prefs.edit().putFloat("infill", v).apply()
        var walls: Int
            get() = prefs.getInt("walls", 0)
            set(v) = prefs.edit().putInt("walls", v).apply()

        /** Sparse infill pattern chosen in the sheet; empty = the preset's default. */
        var customPatternId: String
            get() = prefs.getString("pattern", "") ?: ""
            set(v) = prefs.edit().putString("pattern", v).apply()
        var customX: Float
            get() = prefs.getFloat("cx", 220f)
            set(v) = prefs.edit().putFloat("cx", v).apply()
        var customY: Float
            get() = prefs.getFloat("cy", 220f)
            set(v) = prefs.edit().putFloat("cy", v).apply()
        var customZ: Float
            get() = prefs.getFloat("cz", 250f)
            set(v) = prefs.edit().putFloat("cz", v).apply()
        var customNozzle: Int
            get() = prefs.getInt("cn", 210)
            set(v) = prefs.edit().putInt("cn", v).apply()
        var customBed: Int
            get() = prefs.getInt("cb", 60)
            set(v) = prefs.edit().putInt("cb", v).apply()

        /** Absolute path of the model that was open last time. */
        var lastModelPath: String?
            get() = prefs.getString("lastModel", null)
            set(v) = prefs.edit().putString("lastModel", v).apply()

        // ---- OrcaSlicer / Bambu Studio profile

        private val importedPrefs = ImportedProfilePrefs(prefs)

        /** The imported Orca profile, or null when the built-in presets are used. */
        var importedProfile: ImportedProfileStore.Snapshot?
            get() = if (useImported) importedPrefs.load() else null
            set(v) {
                if (v == null) {
                    useImported = false
                    importedPrefs.clear()
                } else {
                    importedPrefs.save(v, v.name)
                    useImported = true
                }
            }

        /** Whether the imported profile is active (the built-in presets are then ignored). */
        var useImported: Boolean
            get() = prefs.getBoolean("useImported", false) && prefs.contains("ip_name")
            set(v) = prefs.edit().putBoolean("useImported", v).apply()

        /** The imported profile even when it is switched off, for display in the sheet. */
        fun storedImportedProfile(): ImportedProfileStore.Snapshot? = importedPrefs.load()

        fun printer(): PrinterConfig {
            val imported = importedProfile
            if (imported != null && imported.bedX != null && imported.bedY != null) {
                return PrinterConfig(
                    preset = BedPreset.CUSTOM,
                    bedX = imported.bedX,
                    bedY = imported.bedY,
                    bedZ = imported.bedZ ?: 250f,
                    nozzleTemp = imported.nozzleTemp,
                    bedTemp = imported.bedHeat,
                )
            }
            val preset = BedPreset.entries.firstOrNull { it.name == presetId } ?: BedPreset.ENDER3
            return if (preset == BedPreset.CUSTOM) {
                PrinterConfig(preset, customX, customY, customZ, customNozzle, customBed)
            } else PrinterConfig.from(preset)
        }

        fun quality(): QualityPreset =
            QualityPreset.entries.firstOrNull { it.name == qualityId } ?: QualityPreset.NORMAL

        fun printSettings(): com.vitek.slicer.core.PrintSettings {
            val base = buildSettings(
                printer = printer(),
                quality = quality(),
                supports = supports,
                brimWidth = brim,
                skirtLoops = 2,
                layerOverride = layerHeight.takeIf { it > 0f },
                infillOverride = infill.takeIf { it > 0f },
                wallsOverride = walls.takeIf { it > 0 },
            )
            val imported = importedProfile
            // The imported profile wins over the built-in presets, but explicit values set by hand
            // in the sheet stay on top of it.
            var result = imported?.toPrintSettings(base) ?: base
            layerHeight.takeIf { it > 0f }?.let { result = result.copy(layerHeight = it) }
            infill.takeIf { it > 0f }?.let { result = result.copy(infillPercent = it) }
            walls.takeIf { it > 0 }?.let { result = result.copy(wallCount = it) }
            // An explicitly chosen pattern beats both the preset and the imported profile.
            com.vitek.slicer.core.InfillPattern.byId(customPatternId)?.let {
                result = result.copy(infillPattern = it)
            }
            return result
        }

        /** Short human-readable summary of what will be generated. */
        fun summary(): String {
            val imported = importedProfile
            val p = printer()
            val q = quality()
            val ps = printSettings()
            val lh = ps.layerHeight
            val inf = (ps.infillPercent * 100).toInt()
            val w = ps.wallCount
            val pattern = if (ps.infillPattern != com.vitek.slicer.core.InfillPattern.RECTILINEAR) {
                " (${ps.infillPattern.title.lowercase()})"
            } else ""
            val extra = if (imported != null) " · Orca: ${imported.name.take(28)}" else ""
            return "${p.bedX.toInt()}×${p.bedY.toInt()} мм · слой ${"%.2f".format(lh)} мм · стенки $w · " +
                "заполнение $inf%$pattern" +
                (if (ps.supports) " · с опорами" else "") + (if (ps.brimWidth > 0f) " · кайма" else "") + extra
        }
    }
}
