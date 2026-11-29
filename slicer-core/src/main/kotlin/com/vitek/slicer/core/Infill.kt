package com.vitek.slicer.core

/**
 * Sparse infill patterns, named after their OrcaSlicer / PrusaSlicer counterparts.
 *
 * Every pattern here is built from straight line families, which is what a phone-sized slicer can
 * generate quickly and reliably. True 3D patterns (gyroid, lightning) have no exact 2D cross
 * section made of lines; they are mapped onto the closest line pattern and the user is told about
 * it, see [fromOrca].
 */
enum class InfillPattern(
    /** Same id as in OrcaSlicer / PrusaSlicer profiles where one exists. */
    val id: String,
    val title: String,
    val detail: String,
) {
    RECTILINEAR("rectilinear", "Прямые", "Классика: линии, каждый слой повёрнут на 90°"),
    ALIGNED("alignedrectilinear", "Прямые ровно", "Все слои в одном направлении — прочнее по оси"),
    GRID("grid", "Сетка", "Две перпендикулярные семьи линий в каждом слое"),
    TRIANGLES("triangles", "Треугольники", "Три направления под 60° — жёстче на сдвиг"),
    HONEYCOMB("honeycomb", "Соты", "Три семейства линий со сдвигом — шестиугольная сетка"),
    CUBIC("cubic", "Кубик", "Диагональная сетка, фаза меняется каждый слой"),
    ;

    /** Directions of the line families for [layer], in degrees. */
    fun angles(layer: Int): FloatArray = when (this) {
        RECTILINEAR -> if (layer % 2 == 0) floatArrayOf(0f) else floatArrayOf(90f)
        ALIGNED -> floatArrayOf(0f)
        GRID -> floatArrayOf(0f, 90f)
        TRIANGLES -> floatArrayOf(0f, 60f, 120f)
        HONEYCOMB -> floatArrayOf(0f, 60f, 120f)
        CUBIC -> floatArrayOf(45f, 135f)
    }

    /**
     * Offset of the line grid in fractions of the spacing. Alternating the phase between layers is
     * what makes [CUBIC] and [HONEYCOMB] interlock instead of repeating the same scan lines.
     */
    fun phase(layer: Int): Float = when (this) {
        CUBIC -> if (layer % 2 == 0) 0f else 0.5f
        HONEYCOMB -> (layer % 3) / 3f
        else -> 0f
    }

    /** Relative line spacing factor: more families need wider spacing for the same material use. */
    val families: Int get() = angles(0).size

    companion object {
        fun byId(id: String?): InfillPattern? =
            if (id.isNullOrBlank()) null else entries.firstOrNull { it.id.equals(id, true) }

        /**
         * Maps a pattern name from an OrcaSlicer / PrusaSlicer profile. Returns the pattern and an
         * optional note when the original cannot be reproduced exactly.
         */
        fun fromOrca(name: String?): Pair<InfillPattern?, String?> {
            val key = name?.trim()?.lowercase() ?: return null to null
            return when (key) {
                "rectilinear", "line", "zigzag", "crosszag", "lockedzag", "supportcubic" ->
                    RECTILINEAR to null
                "alignedrectilinear" -> ALIGNED to null
                "grid" -> GRID to null
                "triangles", "tri-hexagon", "crosshatch", "lateral-lattice", "tpmsd" ->
                    TRIANGLES to null
                "honeycomb", "3dhoneycomb", "lateral-honeycomb" -> HONEYCOMB to null
                "cubic", "adaptivecubic", "quartercubic" -> CUBIC to null
                "gyroid" -> CUBIC to "gyroid — объёмный паттерн, в 2D заменён на «кубик»"
                "lightning" -> RECTILINEAR to "lightning — объёмный паттерн, заменён на прямые линии"
                else -> null to "неизвестный паттерн «$name», оставлены прямые линии"
            }
        }
    }
}
