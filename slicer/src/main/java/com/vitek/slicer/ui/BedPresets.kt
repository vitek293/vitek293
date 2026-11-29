package com.vitek.slicer.ui

import com.vitek.slicer.core.BedInfo
import com.vitek.slicer.core.PrintSettings

/** Printer presets. The generated G-code targets Marlin-based firmware. */
enum class BedPreset(
    val title: String,
    val bedX: Float,
    val bedY: Float,
    val bedZ: Float,
    val nozzle: Int,
    val bed: Int,
    val hint: String,
) {
    ENDER3("Creality Ender-3 / V2", 220f, 220f, 250f, 200, 60, "Самая популярная домашняя печать"),
    ENDER5("Creality CR-10 / Ender-5", 300f, 300f, 300f, 200, 60, "Большой стол 300×300"),
    PRUSA_MK3("Prusa i3 MK3S+", 250f, 210f, 210f, 215, 60, "Стол 250×210"),
    BAMBU("Bambu / Prusa MK4", 256f, 256f, 256f, 220, 65, "256×256, Marlin-совместимый"),
    VOXELAB("Anycubic / Voxelab 220", 220f, 220f, 250f, 200, 60, "Клон Ender-3"),
    CUSTOM("Свой размер", 220f, 220f, 250f, 210, 60, "Задайте размеры стола вручную"),
}

data class PrinterConfig(
    val preset: BedPreset,
    val bedX: Float,
    val bedY: Float,
    val bedZ: Float,
    val nozzleTemp: Int,
    val bedTemp: Int,
) {
    fun bedInfo(): BedInfo = BedInfo(
        name = preset.title,
        printableMinX = 0f,
        printableMinY = 0f,
        printableMaxX = bedX,
        printableMaxY = bedY,
        printableMaxZ = bedZ,
    )

    companion object {
        fun from(preset: BedPreset) = PrinterConfig(
            preset = preset,
            bedX = preset.bedX,
            bedY = preset.bedY,
            bedZ = preset.bedZ,
            nozzleTemp = preset.nozzle,
            bedTemp = preset.bed,
        )
    }
}

/** Quality presets that map onto [PrintSettings]. */
enum class QualityPreset(
    val title: String,
    val layerHeight: Float,
    val walls: Int,
    val infill: Float,
    val speed: Float,
    val hint: String,
) {
    DRAFT("Черновик", 0.28f, 2, 0.12f, 60f, "Быстро, видны слои"),
    NORMAL("Обычное", 0.2f, 2, 0.15f, 50f, "Баланс скорости и качества"),
    FINE("Высокое", 0.12f, 3, 0.18f, 40f, "Гладкие поверхности, долго"),
    STRONG("Прочное", 0.24f, 3, 0.30f, 45f, "Больше стен и заполнения"),
}

fun buildSettings(
    printer: PrinterConfig,
    quality: QualityPreset,
    supports: Boolean,
    brimWidth: Float,
    skirtLoops: Int,
    layerOverride: Float?,
    infillOverride: Float?,
    wallsOverride: Int?,
): PrintSettings {
    val nozzle = 0.4f
    val lh = layerOverride ?: quality.layerHeight
    return PrintSettings(
        layerHeight = lh,
        firstLayerHeight = (lh * 1.2f).coerceAtLeast(0.2f),
        nozzle = nozzle,
        lineWidth = nozzle * 1.1f,
        wallCount = wallsOverride ?: quality.walls,
        infillPercent = infillOverride ?: quality.infill,
        printSpeed = quality.speed,
        firstLayerSpeed = (quality.speed * 0.4f).coerceAtLeast(15f),
        travelSpeed = 120f,
        nozzleTemp = printer.nozzleTemp,
        bedHeat = printer.bedTemp,
        retraction = 2f,
        retractionZHop = 0.2f,
        firstLayerFlow = 1.05f,
        filamentDiameter = 1.75f,
        supports = supports,
        brimWidth = brimWidth,
        fanFromLayer = 1,
        skirtLoops = skirtLoops,
        skirtGap = 3f,
    )
}
