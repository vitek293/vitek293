package com.vitek.slicer.ui

import android.content.Context
import com.vitek.slicer.core.InfillPattern
import com.vitek.slicer.core.OrcaMapping
import com.vitek.slicer.core.PrintSettings

/**
 * The OrcaSlicer / Bambu Studio profile the user imported, kept apart from the hand-made preset.
 *
 * The imported values are *stored as found* instead of being folded into the sheet's sliders: an
 * imported profile stays a separate, switchable thing ("профиль Orca"), so the user can compare it
 * with the built-in presets and turn it off again without losing either.
 */
object ImportedProfileStore {

    /** Everything worth keeping after the mapping. Only fields that can be persisted. */
    data class Snapshot(
        val name: String,
        val layerHeight: Float,
        val firstLayerHeight: Float,
        val lineWidth: Float,
        val wallCount: Int,
        val infillPercent: Float,
        val infillPatternId: String,
        val printSpeed: Float,
        val firstLayerSpeed: Float,
        val travelSpeed: Float,
        val outerWallSpeed: Float,
        val innerWallSpeed: Float,
        val infillSpeed: Float,
        val supportSpeed: Float,
        val nozzleTemp: Int,
        val bedHeat: Int,
        val nozzleTempFirstLayer: Int,
        val bedTempFirstLayer: Int,
        val retraction: Float,
        val zHop: Float,
        val firstLayerFlow: Float,
        val flowRatio: Float,
        val maxVolumetricSpeed: Float,
        val fanPercent: Int,
        val fanFromLayer: Int,
        val supports: Boolean,
        val brimWidth: Float,
        val skirtLoops: Int,
        val skirtGap: Float,
        val bedX: Float?,
        val bedY: Float?,
        val bedZ: Float?,
        val nozzle: Float?,
        val printerModel: String?,
        val filamentType: String?,
        val filamentDensity: Float?,
        val notes: List<String>,
        val appliedCount: Int,
        val ignoredCount: Int,
    ) {
        /** The imported profile as slicer settings; other fields are taken from [base]. */
        fun toPrintSettings(base: PrintSettings): PrintSettings = base.copy(
            layerHeight = layerHeight,
            firstLayerHeight = firstLayerHeight,
            lineWidth = lineWidth,
            wallCount = wallCount,
            infillPercent = infillPercent,
            infillPattern = InfillPattern.byId(infillPatternId) ?: base.infillPattern,
            printSpeed = infillSpeed,
            firstLayerSpeed = firstLayerSpeed,
            travelSpeed = travelSpeed,
            outerWallSpeed = outerWallSpeed,
            innerWallSpeed = innerWallSpeed,
            infillSpeed = infillSpeed,
            supportSpeed = supportSpeed,
            nozzleTemp = nozzleTemp,
            bedHeat = bedHeat,
            nozzleTempFirstLayer = nozzleTempFirstLayer,
            bedTempFirstLayer = bedTempFirstLayer,
            retraction = retraction,
            retractionZHop = zHop,
            firstLayerFlow = firstLayerFlow,
            flowRatio = flowRatio,
            maxVolumetricSpeed = maxVolumetricSpeed,
            fanPercent = fanPercent,
            fanFromLayer = fanFromLayer,
            supports = supports,
            brimWidth = brimWidth,
            skirtLoops = skirtLoops,
            skirtGap = skirtGap,
        )
    }

    /** Number of profile keys that were found but have no equivalent in this slicer. */
    private fun ignoredKeys(mapping: OrcaMapping): Int {
        val note = mapping.notes.firstOrNull { it.startsWith("Не перенесено параметров:") } ?: return 0
        val digits = note.filter { it.isDigit() }
        return digits.take(4).toIntOrNull() ?: 0
    }

    /** One-line description of what the imported profile will print like. */
    fun describe(s: Snapshot): String = buildString {
        append("слой ${"%.2f".format(s.layerHeight)} мм · стенки ${s.wallCount} · ")
        append("заполнение ${(s.infillPercent * 100).toInt()}%")
        append(" (${InfillPattern.byId(s.infillPatternId)?.title ?: s.infillPatternId})")
        append(" · сопло ${s.nozzleTemp}/${s.nozzleTempFirstLayer} °C")
        if (s.flowRatio != 1f) append(" · поток ${"%.2f".format(s.flowRatio)}")
        if (s.maxVolumetricSpeed > 0f) append(" · лимит ${"%.0f".format(s.maxVolumetricSpeed)} мм³/с")
    }

    fun snapshot(mapping: OrcaMapping): Snapshot {
        val p = mapping.print ?: PrintSettings()
        val printer = mapping.printer
        val filament = mapping.filament
        return Snapshot(
            name = "",
            layerHeight = p.layerHeight,
            firstLayerHeight = p.firstLayerHeight,
            lineWidth = p.lineWidth,
            wallCount = p.wallCount,
            infillPercent = p.infillPercent,
            infillPatternId = p.infillPattern.id,
            printSpeed = p.printSpeed,
            firstLayerSpeed = p.firstLayerSpeed,
            travelSpeed = p.travelSpeed,
            outerWallSpeed = p.outerWallSpeed,
            innerWallSpeed = p.innerWallSpeed,
            infillSpeed = p.infillSpeed,
            supportSpeed = p.supportSpeed,
            nozzleTemp = p.nozzleTemp,
            bedHeat = p.bedHeat,
            nozzleTempFirstLayer = p.nozzleTempFirstLayer,
            bedTempFirstLayer = p.bedTempFirstLayer,
            retraction = p.retraction,
            retractionZHop = p.retractionZHop,
            firstLayerFlow = p.firstLayerFlow,
            flowRatio = p.flowRatio,
            maxVolumetricSpeed = p.maxVolumetricSpeed,
            fanPercent = p.fanPercent,
            fanFromLayer = p.fanFromLayer,
            supports = p.supports,
            brimWidth = p.brimWidth,
            skirtLoops = p.skirtLoops,
            skirtGap = p.skirtGap,
            bedX = printer?.bedX,
            bedY = printer?.bedY,
            bedZ = printer?.bedZ,
            nozzle = printer?.nozzle,
            printerModel = printer?.printerModel,
            filamentType = filament?.type,
            filamentDensity = filament?.density,
            notes = mapping.notes,
            appliedCount = mapping.appliedKeys.size,
            ignoredCount = ignoredKeys(mapping),
        )
    }
}

/**
 * Serialises [ImportedProfileStore.Snapshot] into the preferences, because there is no JSON
 * library in the app and the shape is fixed.
 */
class ImportedProfilePrefs(private val prefs: android.content.SharedPreferences) {

    fun save(snapshot: ImportedProfileStore.Snapshot, name: String) {
        prefs.edit().apply {
            putString(KEY_NAME, name)
            putFloat("ip_lh", snapshot.layerHeight)
            putFloat("ip_flh", snapshot.firstLayerHeight)
            putFloat("ip_lw", snapshot.lineWidth)
            putInt("ip_walls", snapshot.wallCount)
            putFloat("ip_infill", snapshot.infillPercent)
            putString("ip_pattern", snapshot.infillPatternId)
            putFloat("ip_pspeed", snapshot.printSpeed)
            putFloat("ip_fspeed", snapshot.firstLayerSpeed)
            putFloat("ip_tspeed", snapshot.travelSpeed)
            putFloat("ip_ospeed", snapshot.outerWallSpeed)
            putFloat("ip_ispeed", snapshot.innerWallSpeed)
            putFloat("ip_nspeed", snapshot.infillSpeed)
            putFloat("ip_sspeed", snapshot.supportSpeed)
            putInt("ip_nt", snapshot.nozzleTemp)
            putInt("ip_bt", snapshot.bedHeat)
            putInt("ip_nt1", snapshot.nozzleTempFirstLayer)
            putInt("ip_bt1", snapshot.bedTempFirstLayer)
            putFloat("ip_retract", snapshot.retraction)
            putFloat("ip_zhop", snapshot.retractionZHop)
            putFloat("ip_flow1", snapshot.firstLayerFlow)
            putFloat("ip_flow", snapshot.flowRatio)
            putFloat("ip_vol", snapshot.maxVolumetricSpeed)
            putInt("ip_fan", snapshot.fanPercent)
            putInt("ip_fanlayer", snapshot.fanFromLayer)
            putBoolean("ip_support", snapshot.supports)
            putFloat("ip_brim", snapshot.brimWidth)
            putInt("ip_skirt", snapshot.skirtLoops)
            putFloat("ip_skirtgap", snapshot.skirtGap)
            putFloat("ip_bedx", snapshot.bedX ?: -1f)
            putFloat("ip_bedy", snapshot.bedY ?: -1f)
            putFloat("ip_bedz", snapshot.bedZ ?: -1f)
            putFloat("ip_nozzle", snapshot.nozzle ?: -1f)
            putString("ip_model", snapshot.printerModel)
            putString("ip_ftype", snapshot.filamentType)
            putFloat("ip_fdens", snapshot.filamentDensity ?: -1f)
            putString("ip_notes", snapshot.notes.joinToString("\u0001"))
            putInt("ip_applied", snapshot.appliedCount)
            putInt("ip_ignored", snapshot.ignoredCount)
        }.apply()
    }

    fun load(): ImportedProfileStore.Snapshot? {
        val name = prefs.getString(KEY_NAME, null) ?: return null
        fun f(key: String) = prefs.getFloat(key, 0f)
        fun nullableF(key: String) = prefs.getFloat(key, -1f).takeIf { it >= 0f }
        return ImportedProfileStore.Snapshot(
            name = name,
            layerHeight = f("ip_lh"),
            firstLayerHeight = f("ip_flh"),
            lineWidth = f("ip_lw"),
            wallCount = prefs.getInt("ip_walls", 2),
            infillPercent = f("ip_infill"),
            infillPatternId = prefs.getString("ip_pattern", null) ?: "rectilinear",
            printSpeed = f("ip_pspeed"),
            firstLayerSpeed = f("ip_fspeed"),
            travelSpeed = f("ip_tspeed"),
            outerWallSpeed = f("ip_ospeed"),
            innerWallSpeed = f("ip_ispeed"),
            infillSpeed = f("ip_nspeed"),
            supportSpeed = f("ip_sspeed"),
            nozzleTemp = prefs.getInt("ip_nt", 210),
            bedHeat = prefs.getInt("ip_bt", 60),
            nozzleTempFirstLayer = prefs.getInt("ip_nt1", 210),
            bedTempFirstLayer = prefs.getInt("ip_bt1", 60),
            retraction = f("ip_retract"),
            zHop = f("ip_zhop"),
            firstLayerFlow = f("ip_flow1"),
            flowRatio = f("ip_flow"),
            maxVolumetricSpeed = f("ip_vol"),
            fanPercent = prefs.getInt("ip_fan", 100),
            fanFromLayer = prefs.getInt("ip_fanlayer", 1),
            supports = prefs.getBoolean("ip_support", false),
            brimWidth = f("ip_brim"),
            skirtLoops = prefs.getInt("ip_skirt", 2),
            skirtGap = f("ip_skirtgap"),
            bedX = nullableF("ip_bedx"),
            bedY = nullableF("ip_bedy"),
            bedZ = nullableF("ip_bedz"),
            nozzle = nullableF("ip_nozzle"),
            printerModel = prefs.getString("ip_model", null),
            filamentType = prefs.getString("ip_ftype", null),
            filamentDensity = nullableF("ip_fdens"),
            notes = prefs.getString("ip_notes", "")?.split('\u0001')?.filter { it.isNotBlank() } ?: emptyList(),
            appliedCount = prefs.getInt("ip_applied", 0),
            ignoredCount = prefs.getInt("ip_ignored", 0),
        )
    }

    fun clear() {
        prefs.edit().remove(KEY_NAME).apply()
    }

    companion object {
        private const val KEY_NAME = "ip_name"
    }
}
