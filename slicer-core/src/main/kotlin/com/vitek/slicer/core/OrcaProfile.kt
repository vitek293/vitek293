package com.vitek.slicer.core

import java.io.File
import com.vitek.slicer.core.Json.asStringOrNull
import com.vitek.slicer.core.Json.asDoubleOrNull

/**
 * Reads print profiles written by OrcaSlicer and Bambu Studio.
 *
 * Two sources are supported:
 *
 *  * a preset JSON file (`process`, `machine` or `filament` type) — the format of
 *    `resources/profiles/BBL/` presets, Bambu Studio's "Export preset" and Orca's user presets;
 *  * a project 3MF (`Metadata/project_settings.config`), which is what "Save project" produces
 *    and which already contains the fully resolved values of all three presets.
 *
 * Values in these files are arrays of strings (one element per extruder), and a preset may only
 * list its *differences* from a base preset named in `inherits`. [inherits] therefore resolves the
 * chain from the files the user picked; keys missing everywhere stay at the slicer defaults.
 *
 * The mapping is intentionally partial: only settings that this slicer is able to honour are
 * imported, the rest is reported in [ImportedProfile.notes] so nothing is silently dropped.
 */
class ImportedProfile(
    val name: String,
    /** Values found for every key after the `inherits` chain was applied. */
    val values: Map<String, String>,
    /** Per-extruder arrays, when a value had more than one element. */
    val arrays: Map<String, List<String>>,
    val notes: List<String>,
    val sources: List<String>,
) {
    fun value(key: String): String? = values[key]

    fun double(key: String): Float? = values[key]?.trim()?.removeSuffix("%")?.toFloatOrNull()

    fun int(key: String): Int? = double(key)?.toInt()

    fun bool(key: String): Boolean? = when (values[key]?.trim()?.lowercase()) {
        "1", "true", "on", "yes" -> true
        "0", "false", "off", "no" -> false
        else -> null
    }

    /**
     * A value that may be per-extruder; returns the entry for [extruder] (0-based), falling back to
     * the first element. Orca stores one string per extruder for such keys.
     */
    fun perExtruder(key: String, extruder: Int = 0): String? {
        val list = arrays[key] ?: return values[key]
        return list.getOrNull(extruder) ?: list.firstOrNull()
    }

    companion object {
        /** Parses a preset JSON or a 3MF project. [name] is only used for messages. */
        fun read(file: File): ImportedProfile = OrcaProfileReader.readFile(file)
    }
}

object OrcaProfileReader {

    /** Reads any Orca/Bambu file: a profile JSON or a project 3MF. */
    fun readFile(file: File): ImportedProfile {
        val head = file.inputStream().use { input ->
            val b = ByteArray(4)
            val n = input.read(b)
            String(b, 0, maxOf(n, 1))
        }
        // 3MF is a ZIP: "PK\x03\x04".
        return if (head.startsWith("PK")) readProject(file) else readPreset(file)
    }

    /** A single preset JSON (process / machine / filament). */
    fun readPreset(file: File): ImportedProfile =
        parsePresets(listOf(file.name to file.readText()), file.nameWithoutExtension)

    // ------------------------------------------------------------------ preset JSON

    /**
     * Parses one or more preset files and flattens the `inherits` chain.
     * Files are matched by their `name` field, so the user can select a whole folder of presets.
     */
    fun parsePresets(files: List<Pair<String, String>>, fallbackName: String): ImportedProfile {
        val presets = LinkedHashMap<String, Json.Value.Obj>()
        for ((fileName, text) in files) {
            val root = Json.parse(text)
            if (root !is Json.Value.Obj) continue
            val name = root["name"].asStringOrNull()
                ?: root["inherits"].asStringOrNull()
                ?: fileName.substringBeforeLast('.')
            presets[normalize(name)] = root
        }
        if (presets.isEmpty()) throw ProfileFormatException("В файле нет JSON-объекта профиля")

        fun findPreset(key: String): Json.Value.Obj? {
            val k = normalize(key)
            presets[k]?.let { return it }
            // Fallback for renamed presets: match a name that starts or ends with the key, and only
            // accept it when it is unambiguous.
            val candidates = presets.entries.filter { (name, _) ->
                name.startsWith(k) || name.endsWith(k) || k.startsWith(name) || k.endsWith(name)
            }
            return if (candidates.size == 1) candidates[0].value else null
        }

        // Flatten chains for every preset, deepest base first.
        val notes = ArrayList<String>()
        val sources = ArrayList<String>()
        val merged = LinkedHashMap<String, String>()
        val mergedArrays = LinkedHashMap<String, List<String>>()

        fun flatten(obj: Json.Value.Obj, depth: Int, seen: MutableSet<String>) {
            if (depth > 12) return
            val parentName = obj["inherits"].asStringOrNull()
            if (!parentName.isNullOrBlank()) {
                val key = normalize(parentName)
                if (key in seen) {
                    notes.add("Цикл наследования: ${obj["name"].asStringOrNull() ?: "?"} → $parentName")
                } else {
                    val parent = findPreset(parentName)
                    if (parent != null) {
                        seen.add(key)
                        flatten(parent, depth + 1, seen)
                        val pname = parent["name"].asStringOrNull()
                        if (pname != null && pname !in sources) sources.add(pname)
                    } else {
                        notes.add("Базовый профиль «$parentName» не найден среди выбранных файлов")
                    }
                }
            }
            for ((key, value) in obj.values) {
                if (key == "inherits" || key == "name" || key == "from" || key == "instantiation" ||
                    key == "type" || key == "version" || key == "is_custom_defined" || key == "renamed_from"
                ) continue
                when (value) {
                    is Json.Value.Arr -> {
                        val list = value.items.mapNotNull { it.asStringOrNull() }
                        if (list.isEmpty()) continue
                        if (list.size > 1) mergedArrays[key] = list
                        merged[key] = list.first()
                    }
                    else -> {
                        val single = value.asStringOrNull() ?: continue
                        merged[key] = single
                        mergedArrays.remove(key)
                    }
                }
            }
        }

        // Only presets that nothing else inherits from are "roots": a base preset applied after
        // its child would overwrite the child's own values. Selecting a process, a machine and a
        // filament at once gives three roots, and those are merged in the order they were read.
        val parentNames = presets.values
            .mapNotNull { it["inherits"].asStringOrNull() }
            .map { normalize(it) }
            .toSet()
        val roots = presets.entries.filter { (name, _) -> name !in parentNames }
            .ifEmpty { presets.entries.toList() }
        for ((_, obj) in roots) {
            flatten(obj, 0, HashSet())
            val n = obj["name"].asStringOrNull()
            if (n != null) sources.add(n)
        }

        val displayName = sources.lastOrNull() ?: fallbackName
        return ImportedProfile(displayName, merged, mergedArrays, notes, sources.distinct())
    }

    // ------------------------------------------------------------------ project 3MF

    /** Reads `Metadata/project_settings.config` from a Bambu/Orca project file. */
    fun readProject(file: File): ImportedProfile {
        val zip = java.util.zip.ZipFile(file)
        zip.use { z ->
            val entry = z.getEntry("Metadata/project_settings.config")
                ?: z.entries().asSequence().firstOrNull {
                    it.name.equals("Metadata/project_settings.config", ignoreCase = true)
                }
                ?: throw ProfileFormatException(
                    "В 3MF нет настроек проекта (Metadata/project_settings.config). " +
                        "Это обычная модель, а не проект OrcaSlicer/Bambu Studio."
                )
            val text = z.getInputStream(entry).readBytes().toString(Charsets.UTF_8)
            return parseProjectConfig(text, file.nameWithoutExtension)
        }
    }

    fun parseProjectConfig(text: String, name: String): ImportedProfile {
        val root = Json.parse(text)
        if (root !is Json.Value.Obj) throw ProfileFormatException("Настройки проекта не являются JSON-объектом")
        val values = LinkedHashMap<String, String>()
        val arrays = LinkedHashMap<String, List<String>>()
        for ((key, value) in root.values) {
            when (value) {
                is Json.Value.Arr -> {
                    val list = value.items.mapNotNull { it.asStringOrNull() }
                    if (list.isEmpty()) continue
                    if (list.size > 1) arrays[key] = list
                    values[key] = list.first()
                }
                else -> value.asStringOrNull()?.let { values[key] = it }
            }
        }
        val display = values["print_settings_id"]?.ifBlank { null }
            ?: values["process_settings_id"]?.ifBlank { null }
            ?: name
        return ImportedProfile(display, values, arrays, emptyList(), listOf(name))
    }

    private fun normalize(name: String): String =
        name.trim().lowercase().replace(Regex("\\s+"), " ").removeSuffix(".json")
}

/**
 * Turns an [ImportedProfile] into the parts this slicer knows how to honour.
 *
 * The result is deliberately made of the same types the UI already edits, so an imported profile
 * behaves like hand-made settings: the user can still override any field afterwards.
 */
class OrcaMapping(
    val print: PrintSettings?,
    val printer: PrinterSetup?,
    val filament: FilamentSetup?,
    val notes: List<String>,
    val appliedKeys: List<String>,
)

class PrinterSetup(
    /** Build volume; null when the profile does not describe it. */
    val bedX: Float?,
    val bedY: Float?,
    val bedZ: Float?,
    val nozzle: Float?,
    val printerModel: String?,
)

class FilamentSetup(
    val type: String?,
    val density: Float?,
    val flowRatio: Float?,
    val maxVolumetricSpeed: Float?,
)

object OrcaProfileMapper {

    /** Keys this slicer understands; everything else is counted in the notes. */
    private val knownKeys = setOf(
        "layer_height", "initial_layer_print_height", "wall_loops", "sparse_infill_density",
        "sparse_infill_pattern", "enable_support", "brim_width", "brim_type", "skirt_loops",
        "skirt_distance", "inner_wall_speed", "outer_wall_speed", "sparse_infill_speed",
        "internal_solid_infill_speed", "support_speed", "initial_layer_speed", "travel_speed",
        "nozzle_temperature", "nozzle_temperature_initial_layer", "hot_plate_temp",
        "hot_plate_temp_initial_layer", "bed_temperature", "bed_temperature_initial_layer",
        "textured_plate_temp", "textured_plate_temp_initial_layer", "cool_plate_temp",
        "cool_plate_temp_initial_layer", "curr_bed_type", "filament_flow_ratio",
        "initial_layer_flow_ratio", "filament_max_volumetric_speed", "filament_density",
        "filament_type", "retraction_length", "z_hop", "close_fan_the_first_x_layers",
        "fan_max_speed", "printable_area", "printable_height", "printer_model", "nozzle_diameter",
        "top_shell_layers", "bottom_shell_layers", "sparse_infill_line_width", "line_width",
        "outer_wall_line_width", "inner_wall_line_width", "first_layer_line_width",
        "print_settings_id", "filament_settings_id", "printer_settings_id", "bed_shape",
        "first_layer_speed", "support_threshold_angle", "support_type",
    )

    /**
     * Builds slicer settings from [profile], starting from [base] (the UI's current settings) so
     * anything the profile does not mention keeps the user's values.
     */
    fun map(profile: ImportedProfile, base: PrintSettings? = null): OrcaMapping {
        val notes = ArrayList(profile.notes)
        val applied = ArrayList<String>()
        val v = profile

        fun has(key: String): Boolean = v.values.containsKey(key)
        fun f(key: String): Float? = v.double(key)
        fun i(key: String): Int? = v.int(key)
        fun b(key: String): Boolean? = v.bool(key)

        // ---- printer geometry
        val bed = parsePrintableArea(
            v.arrays["printable_area"]?.joinToString(",")
                ?: v.arrays["bed_shape"]?.joinToString(",")
                ?: v.values["printable_area"]
                ?: v.values["bed_shape"]
        )
        val nozzle = f("nozzle_diameter")
        val printer = PrinterSetup(
            bedX = bed?.first,
            bedY = bed?.second,
            bedZ = f("printable_height"),
            nozzle = nozzle,
            printerModel = v.values["printer_model"],
        )

        // ---- filament
        val filament = FilamentSetup(
            type = v.values["filament_type"],
            density = f("filament_density"),
            flowRatio = f("filament_flow_ratio"),
            maxVolumetricSpeed = v.perExtruder("filament_max_volumetric_speed")?.toFloatOrNull(),
        )

        // ---- print settings
        val bh = f("hot_plate_temp") ?: f("bed_temperature") ?: f("textured_plate_temp")
        val bhFirst = f("hot_plate_temp_initial_layer")
            ?: f("bed_temperature_initial_layer")
            ?: f("textured_plate_temp_initial_layer")
        val fanLayers = i("close_fan_the_first_x_layers")
        val layer = f("layer_height")
        val firstLayer = f("initial_layer_print_height")
        val pattern = InfillPattern.fromOrca(v.values["sparse_infill_pattern"])
        pattern.second?.let { notes.add(it) }

        val print = PrintSettings(
            layerHeight = layer ?: base?.layerHeight ?: 0.2f,
            firstLayerHeight = firstLayer ?: layer ?: base?.firstLayerHeight ?: 0.25f,
            nozzle = nozzle ?: base?.nozzle ?: 0.4f,
            lineWidth = f("line_width") ?: f("sparse_infill_line_width")
                ?: nozzle?.times(1.1f) ?: base?.lineWidth ?: 0.44f,
            wallCount = i("wall_loops") ?: base?.wallCount ?: 2,
            infillPercent = (f("sparse_infill_density") ?: 15f) / 100f,
            printSpeed = f("sparse_infill_speed") ?: base?.printSpeed ?: 50f,
            firstLayerSpeed = f("initial_layer_speed") ?: f("first_layer_speed")
                ?: base?.firstLayerSpeed ?: 20f,
            travelSpeed = f("travel_speed") ?: base?.travelSpeed ?: 120f,
            nozzleTemp = i("nozzle_temperature") ?: base?.nozzleTemp ?: 210,
            bedHeat = bh?.toInt() ?: base?.bedHeat ?: 60,
            retraction = f("retraction_length") ?: base?.retraction ?: 2f,
            retractionZHop = f("z_hop") ?: base?.retractionZHop ?: 0.2f,
            firstLayerFlow = f("initial_layer_flow_ratio") ?: base?.firstLayerFlow ?: 1.05f,
            supports = b("enable_support") ?: base?.supports ?: false,
            brimWidth = brimWidth(v) ?: base?.brimWidth ?: 0f,
            fanFromLayer = fanLayers ?: base?.fanFromLayer ?: 1,
            skirtLoops = i("skirt_loops") ?: base?.skirtLoops ?: 2,
            skirtGap = f("skirt_distance") ?: base?.skirtGap ?: 3f,
            infillPattern = pattern.first ?: base?.infillPattern ?: InfillPattern.RECTILINEAR,
            outerWallSpeed = f("outer_wall_speed") ?: base?.printSpeed ?: 50f,
            innerWallSpeed = f("inner_wall_speed") ?: base?.printSpeed ?: 50f,
            infillSpeed = f("sparse_infill_speed") ?: base?.printSpeed ?: 50f,
            supportSpeed = f("support_speed") ?: base?.printSpeed ?: 50f,
            flowRatio = f("filament_flow_ratio") ?: 1f,
            maxVolumetricSpeed = v.perExtruder("filament_max_volumetric_speed")?.toFloatOrNull() ?: 0f,
            fanPercent = ((f("fan_max_speed") ?: 100f).toInt()).coerceIn(0, 100),
            nozzleTempFirstLayer = i("nozzle_temperature_initial_layer") ?: i("nozzle_temperature")
                ?: base?.nozzleTemp ?: 210,
            bedTempFirstLayer = bhFirst?.toInt() ?: bh?.toInt() ?: base?.bedHeat ?: 60,
        )

        // Report what was used and what was ignored.
        for (key in knownKeys) if (has(key)) applied.add(key)
        val ignored = v.values.keys.filter { it !in knownKeys && !it.startsWith("thumbnails") }
        if (ignored.isNotEmpty()) {
            notes.add("Не перенесено параметров: ${ignored.size} (сложные настройки Orca вроде " +
                ignored.take(3).joinToString(", ") + "…)")
        }
        if (layer == null && firstLayer == null && !has("wall_loops")) {
            notes.add("Похоже, это профиль принтера без слоя и стенок — выберите также профиль процесса")
        }
        bed?.let {
            if (it.first < 60f || it.second < 60f) notes.add("Необычно маленький стол: ${it.first}×${it.second} мм")
        }
        return OrcaMapping(print, printer, filament, notes, applied.distinct())
    }

    /**
     * `printable_area` is a list of polygon points ("0x0", "256x0", "256x256", "0x256"), stored as
     * one string in a profile file but as a JSON array in a project. First takes a rectangle,
     * falls back to the bounding box of an arbitrary polygon.
     */
    fun parsePrintableArea(raw: String?): Pair<Float, Float>? {
        if (raw.isNullOrBlank()) return null
        val points = Regex("(-?\\d+(?:\\.\\d+)?)\\s*[x×,]\\s*(-?\\d+(?:\\.\\d+)?)").findAll(raw)
            .mapNotNull { m -> m.groupValues[1].toFloatOrNull()?.let { x -> m.groupValues[2].toFloat()?.let { y -> x to y } } }
            .toList()
        if (points.isEmpty()) return null
        val minX = points.minOf { it.first }
        val maxX = points.maxOf { it.first }
        val minY = points.minOf { it.second }
        val maxY = points.maxOf { it.second }
        val w = maxX - minX
        val h = maxY - minY
        if (w <= 1f || h <= 1f) return null
        return w to h
    }

    /**
     * Orca stores brim in `brim_width` only for the outer brim; `brim_type` decides whether a brim
     * exists at all. "no_brim" must therefore win over a leftover width value.
     */
    private fun brimWidth(p: ImportedProfile): Float? {
        val type = p.values["brim_type"]?.lowercase()
        if (type != null && (type == "no_brim" || type == "none" || type.startsWith("no_"))) return 0f
        return p.double("brim_width")
    }
}
