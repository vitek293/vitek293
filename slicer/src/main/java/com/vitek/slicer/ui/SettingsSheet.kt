package com.vitek.slicer.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlin.math.roundToInt

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsSheet(viewModel: SlicerViewModel, onDismiss: () -> Unit) {
    val settings = viewModel.settings
    var version by remember { mutableIntStateOf(0) }
    fun edit(block: ModelStore.Settings.() -> Unit) {
        viewModel.updateSettings(block)
        version++
    }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        containerColor = Surface,
        contentColor = TextPrimary,
    ) {
        Column(
            Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp)
                .navigationBarsPadding()
                .imePadding(),
        ) {
            Text("Настройки печати", fontSize = 20.sp, fontWeight = FontWeight.Bold, color = TextPrimary)
            Spacer(Modifier.height(4.dp))
            Text(
                "Профиль выбирается один раз, дальше его можно менять под материал и задачу.",
                fontSize = 12.sp,
                color = TextSecondary,
            )
            Spacer(Modifier.height(20.dp))

            SectionTitle("Принтер")
            FlowRow(
                items = BedPreset.entries.map { it.title to it.name },
                selected = settings.presetId,
                onSelect = { id -> edit { presetId = id } },
            )
            val preset = BedPreset.entries.firstOrNull { it.name == settings.presetId }
            if (preset == BedPreset.CUSTOM) {
                Spacer(Modifier.height(12.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    NumberField("X, мм", settings.customX) { v -> edit { customX = v } }
                    NumberField("Y, мм", settings.customY) { v -> edit { customY = v } }
                    NumberField("Z, мм", settings.customZ) { v -> edit { customZ = v } }
                }
                Spacer(Modifier.height(10.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    NumberField("Сопло °C", settings.customNozzle.toFloat()) { v -> edit { customNozzle = v.toInt() } }
                    NumberField("Стол °C", settings.customBed.toFloat()) { v -> edit { customBed = v.toInt() } }
                }
            } else if (preset != null) {
                Spacer(Modifier.height(8.dp))
                Text(
                    "${preset.bedX.toInt()}×${preset.bedY.toInt()}×${preset.bedZ.toInt()} мм · сопло ${preset.nozzle} °C · стол ${preset.bed} °C",
                    fontSize = 11.sp,
                    color = TextSecondary,
                )
            }

            Spacer(Modifier.height(22.dp))
            SectionTitle("Качество")
            FlowRow(
                items = QualityPreset.entries.map { it.title to it.name },
                selected = settings.qualityId,
                onSelect = { id -> edit { qualityId = id } },
            )
            Spacer(Modifier.height(8.dp))
            val q = settings.quality()
            Text(
                "слой ${"%.2f".format(q.layerHeight)} мм · стенки ${q.walls} · заполнение ${(q.infill * 100).toInt()}% · ${q.speed.toInt()} мм/с",
                fontSize = 11.sp,
                color = TextSecondary,
            )

            Spacer(Modifier.height(22.dp))
            SectionTitle("Дополнительно")
            ToggleRow(
                title = "Генерировать опоры",
                subtitle = "Для нависающих элементов и мостов",
                checked = settings.supports,
            ) { edit { supports = it } }
            Spacer(Modifier.height(2.dp))
            Text("Кайма первого слоя", fontSize = 13.sp, color = TextPrimary)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Slider(
                    value = settings.brim,
                    onValueChange = { v -> edit { brim = (v * 2).roundToInt() / 2f } },
                    valueRange = 0f..10f,
                    steps = 19,
                    modifier = Modifier.weight(1f),
                    colors = SliderDefaults.colors(
                        thumbColor = Orange,
                        activeTrackColor = Orange,
                        inactiveTrackColor = SurfaceHigh,
                    ),
                )
                Spacer(Modifier.width(10.dp))
                Text(
                    if (settings.brim <= 0f) "нет" else "${"%.1f".format(settings.brim)} мм",
                    fontSize = 12.sp,
                    color = TextSecondary,
                    modifier = Modifier.width(56.dp),
                )
            }

            Spacer(Modifier.height(14.dp))
            Text("Высота слоя, мм", fontSize = 13.sp, color = TextPrimary)
            Slider(
                value = settings.layerHeight.takeIf { it > 0f } ?: q.layerHeight,
                onValueChange = { v -> edit { layerHeight = (v * 100).roundToInt() / 100f } },
                valueRange = 0.08f..0.32f,
                steps = 11,
                colors = SliderDefaults.colors(
                    thumbColor = Orange,
                    activeTrackColor = Orange,
                    inactiveTrackColor = SurfaceHigh,
                ),
            )

            Text(
                "Заполнение: ${(((settings.infill.takeIf { it > 0f } ?: q.infill)) * 100).roundToInt()}%",
                fontSize = 13.sp,
                color = TextPrimary,
            )
            Slider(
                value = settings.infill.takeIf { it > 0f } ?: q.infill,
                onValueChange = { v -> edit { infill = (v * 20).roundToInt() / 20f } },
                valueRange = 0.05f..0.6f,
                steps = 10,
                colors = SliderDefaults.colors(
                    thumbColor = Orange,
                    activeTrackColor = Orange,
                    inactiveTrackColor = SurfaceHigh,
                ),
            )

            Text(
                "Стенки: ${settings.walls.takeIf { it > 0 } ?: q.walls}",
                fontSize = 13.sp,
                color = TextPrimary,
            )
            Slider(
                value = (settings.walls.takeIf { it > 0 } ?: q.walls).toFloat(),
                onValueChange = { v -> edit { walls = v.roundToInt() } },
                valueRange = 1f..5f,
                steps = 3,
                colors = SliderDefaults.colors(
                    thumbColor = Orange,
                    activeTrackColor = Orange,
                    inactiveTrackColor = SurfaceHigh,
                ),
            )

            Spacer(Modifier.height(12.dp))
            Surface(shape = RoundedCornerShape(12.dp), color = SurfaceHigh) {
                Text(
                    "G-code совместим с Marlin (Ender-3, Prusa, Anycubic, Bambu в режиме Marlin). " +
                        "Файл сохраняется в память приложения — отправьте его на принтер через Wi-Fi, " +
                        "OctoPrint или флешку.",
                    modifier = Modifier.padding(12.dp),
                    fontSize = 11.sp,
                    color = TextSecondary,
                )
            }

            Spacer(Modifier.height(18.dp))
            Button(
                onClick = onDismiss,
                modifier = Modifier.fillMaxWidth().height(48.dp),
                shape = RoundedCornerShape(14.dp),
                colors = ButtonDefaults.buttonColors(containerColor = Orange, contentColor = Bg),
            ) {
                Icon(Icons.Default.Check, contentDescription = null, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(6.dp))
                Text("Готово", fontWeight = FontWeight.SemiBold)
            }
            Spacer(Modifier.height(16.dp))
        }
    }
}

@Composable
private fun SectionTitle(text: String) {
    Text(text.uppercase(), fontSize = 11.sp, color = OrangeLight, fontWeight = FontWeight.SemiBold)
    Spacer(Modifier.height(8.dp))
}

@Composable
private fun FlowRow(
    items: List<Pair<String, String>>,
    selected: String,
    onSelect: (String) -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        items.chunked(2).forEach { row ->
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                row.forEach { (title, id) ->
                    FilterChip(
                        selected = id == selected,
                        onClick = { onSelect(id) },
                        label = { Text(title, fontSize = 12.sp, maxLines = 1) },
                        modifier = Modifier.weight(1f),
                        shape = RoundedCornerShape(12.dp),
                        colors = FilterChipDefaults.filterChipColors(
                            selectedContainerColor = OrangeDim,
                            selectedLabelColor = TextPrimary,
                            containerColor = SurfaceHigh,
                            labelColor = TextSecondary,
                        ),
                    )
                }
                if (row.size == 1) Spacer(Modifier.weight(1f))
            }
        }
    }
}

@Composable
private fun ToggleRow(title: String, subtitle: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.weight(1f)) {
            Text(title, fontSize = 14.sp, color = TextPrimary)
            Text(subtitle, fontSize = 11.sp, color = TextSecondary)
        }
        Switch(
            checked = checked,
            onCheckedChange = onChange,
            colors = SwitchDefaults.colors(
                checkedThumbColor = Bg,
                checkedTrackColor = Orange,
                uncheckedThumbColor = TextSecondary,
                uncheckedTrackColor = SurfaceHigh,
            ),
        )
    }
}

@Composable
private fun NumberField(label: String, value: Float, onChange: (Float) -> Unit) {
    var text by remember(value) { mutableFloatStateOf(value) }
    androidx.compose.material3.OutlinedTextField(
        value = if (text == text.roundToInt().toFloat()) text.roundToInt().toString() else text.toString(),
        onValueChange = { v ->
            v.toFloatOrNull()?.let {
                text = it
                onChange(it)
            }
        },
        label = { Text(label, fontSize = 11.sp) },
        singleLine = true,
        modifier = Modifier.weight(1f),
        shape = RoundedCornerShape(12.dp),
    )
}
