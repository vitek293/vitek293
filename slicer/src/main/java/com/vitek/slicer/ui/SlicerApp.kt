package com.vitek.slicer.ui

import android.content.Intent
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.Print
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Share
import androidx.compose.material.icons.filled.Tune
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.asImageBitmap
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.FileProvider
import androidx.lifecycle.viewmodel.compose.viewModel
import com.vitek.slicer.MainActivity
import java.io.File

private val CardShape = RoundedCornerShape(20.dp)

@Composable
fun SlicerApp(initialUri: Uri?, viewModel: SlicerViewModel = viewModel()) {
    val context = LocalContext.current
    val state = viewModel.state
    var showSettings by remember { mutableStateOf(false) }
    var autoOpened by remember { mutableStateOf(false) }

    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        uri?.let { viewModel.openModel(it) }
    }

    LaunchedEffect(Unit) {
        // First fill: a file shared with the app wins over the last session's model.
        val pending = initialUri ?: MainActivity.pendingUri.also { MainActivity.pendingUri = null }
        if (pending != null) {
            viewModel.openModel(pending)
        } else {
            viewModel.restoreLastModel()
        }
        autoOpened = true
    }

    BoxWithConstraints(Modifier.fillMaxSize().background(Bg)) {
        val wide = maxWidth >= 840.dp
        Column(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {
            TopBar(
                modelName = state.modelFile?.name,
                hasModel = state.hasModel,
                onOpen = { picker.launch(arrayOf("*/*")) },
                onSettings = { showSettings = true },
                onClose = { viewModel.closeModel() },
            )
            state.profileMessage?.let { msg ->
                LaunchedEffect(msg) {
                    kotlinx.coroutines.delay(6000)
                    viewModel.clearProfileMessage()
                }
                Column(Modifier.padding(bottom = 8.dp)) {
                    Surface(shape = RoundedCornerShape(12.dp), color = CardHigh) {
                        Text(
                            msg,
                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                            fontSize = 11.sp,
                            color = OrangeLight,
                        )
                    }
                }
            }
            if (wide) {
                Row(Modifier.fillMaxSize().padding(bottom = 16.dp), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    Column(Modifier.weight(1.1f).fillMaxHeight(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        ModelCard(state, onOpen = { picker.launch(arrayOf("*/*")) }, modifier = Modifier.weight(1f))
                    }
                    Column(
                        Modifier.weight(1f).fillMaxHeight().verticalScroll(rememberScrollState()),
                        verticalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        // Settings summary and the main action, stacked. On tablets this column
                        // stays scrollable so long results never push the button off screen.
                        SettingsCard(viewModel, onDetails = { showSettings = true })
                        ActionCard(state, viewModel, onOpen = { picker.launch(arrayOf("*/*")) })
                    }
                }
            } else {
                Column(
                    Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(bottom = 24.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    ModelCard(state, onOpen = { picker.launch(arrayOf("*/*")) }, modifier = Modifier.height(260.dp))
                    SettingsCard(viewModel, onDetails = { showSettings = true })
                    ActionCard(state, viewModel, onOpen = { picker.launch(arrayOf("*/*")) })
                }
            }
        }
        state.error?.let { message ->
            ErrorBanner(message, onDismiss = { viewModel.clearError() })
        }
        if (showSettings) {
            SettingsSheet(
                viewModel = viewModel,
                onDismiss = { showSettings = false },
            )
        }
        if (!autoOpened && state.loading) {
            Box(Modifier.fillMaxSize().background(Bg.copy(alpha = 0.9f)), contentAlignment = Alignment.Center) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    CircularProgressIndicator(color = Orange)
                    Spacer(Modifier.height(12.dp))
                    Text(state.loadingMessage.ifEmpty { "Загрузка…" }, color = TextDim)
                }
            }
        }
    }
}

@Composable
private fun TopBar(
    modelName: String?,
    hasModel: Boolean,
    onOpen: () -> Unit,
    onSettings: () -> Unit,
    onClose: () -> Unit,
) {
    Row(
        Modifier.fillMaxWidth().padding(top = 14.dp, bottom = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text("ОртоСлайсер", fontSize = 24.sp, fontWeight = FontWeight.Bold, color = TextMain)
            Text(
                modelName ?: "STL · OBJ · 3MF → G-code, всё на телефоне",
                fontSize = 12.sp,
                color = TextDim,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        if (hasModel) {
            IconButton(onClick = onClose) {
                Icon(Icons.Default.Close, contentDescription = "Закрыть модель", tint = TextDim)
            }
        }
        IconButton(onClick = onSettings) {
            Icon(Icons.Default.Settings, contentDescription = "Настройки", tint = TextMain)
        }
        Spacer(Modifier.width(4.dp))
        Button(
            onClick = onOpen,
            shape = RoundedCornerShape(14.dp),
            colors = ButtonDefaults.buttonColors(containerColor = Orange, contentColor = Bg),
        ) {
            Icon(Icons.Default.Add, contentDescription = null, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(6.dp))
            Text("Открыть", fontWeight = FontWeight.SemiBold)
        }
    }
}

@Composable
private fun ModelCard(state: SlicerUiState, onOpen: () -> Unit, modifier: Modifier = Modifier) {
    Surface(
        modifier = modifier.fillMaxWidth().clip(CardShape).clickable { onOpen() },
        shape = CardShape,
        color = Card,
    ) {
        Box(Modifier.fillMaxSize()) {
            val thumb = state.thumbnail
            if (thumb != null) {
                Image(
                    bitmap = thumb.asImageBitmap(),
                    contentDescription = state.modelFile?.name,
                    modifier = Modifier.fillMaxSize().clip(CardShape),
                    contentScale = ContentScale.Fit,
                )
            }
            if (!state.hasModel) {
                Column(
                    Modifier.fillMaxSize().padding(24.dp),
                    verticalArrangement = Arrangement.Center,
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Icon(
                        Icons.Default.Add,
                        contentDescription = null,
                        tint = Orange,
                        modifier = Modifier.size(48.dp),
                    )
                    Spacer(Modifier.height(12.dp))
                    Text("Откройте 3D-модель", fontSize = 18.sp, fontWeight = FontWeight.SemiBold, color = TextMain)
                    Spacer(Modifier.height(6.dp))
                    Text(
                        "STL, OBJ или 3MF — файл из «Загрузок», мессенджера или флешки",
                        fontSize = 13.sp,
                        color = TextDim,
                        textAlign = TextAlign.Center,
                    )
                }
            } else {
                ModelInfo(state, Modifier.align(Alignment.BottomStart))
            }
            if (state.loading) {
                Box(Modifier.fillMaxSize().background(Card.copy(alpha = 0.75f)), contentAlignment = Alignment.Center) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        CircularProgressIndicator(color = Orange)
                        Spacer(Modifier.height(10.dp))
                        Text(state.loadingMessage.ifEmpty { "Загрузка…" }, color = TextMain, fontSize = 13.sp)
                    }
                }
            }
        }
    }
}

@Composable
private fun ModelInfo(state: SlicerUiState, modifier: Modifier = Modifier) {
    val model = state.model ?: return
    val b = model.bounds
    val bounds = state.placedBounds ?: b
    Surface(
        modifier = modifier.padding(12.dp),
        shape = RoundedCornerShape(14.dp),
        color = Bg.copy(alpha = 0.78f),
    ) {
        Column(Modifier.padding(horizontal = 14.dp, vertical = 10.dp)) {
            Text(
                state.modelFile?.name ?: model.name,
                fontSize = 14.sp,
                fontWeight = FontWeight.SemiBold,
                color = TextMain,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Spacer(Modifier.height(4.dp))
            Text(
                "${model.format} · ${model.triangleCount} треугольников",
                fontSize = 11.sp,
                color = TextDim,
            )
            Text(
                "${fmt(b.sizeX)}×${fmt(b.sizeY)}×${fmt(b.sizeZ)} мм",
                fontSize = 11.sp,
                color = TextDim,
            )
            if (state.result != null) {
                Text(
                    "На столе: ${fmt(bounds.minX)}…${fmt(bounds.maxX)} × ${fmt(bounds.minY)}…${fmt(bounds.maxY)} мм",
                    fontSize = 11.sp,
                    color = OrangeLight,
                )
            }
        }
    }
}

private fun fmt(v: Float) = if (v >= 100f) "%.0f".format(v) else "%.1f".format(v)

@Composable
private fun SettingsCard(viewModel: SlicerViewModel, onDetails: () -> Unit) {
    // Reading settingsVersion keeps this card in sync with the sheet.
    val version = viewModel.settingsVersion
    val summary = remember(version) { viewModel.settings.summary() }
    val printer = remember(version) { viewModel.settings.printer() }
    val quality = remember(version) { viewModel.settings.quality() }
    Surface(
        modifier = Modifier.fillMaxWidth().clip(CardShape).clickable { onDetails() },
        shape = CardShape,
        color = Card,
    ) {
        Column(Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Default.Tune, contentDescription = null, tint = Orange, modifier = Modifier.size(20.dp))
                Spacer(Modifier.width(8.dp))
                Text("Профиль печати", fontSize = 15.sp, fontWeight = FontWeight.SemiBold, color = TextMain)
                Spacer(Modifier.weight(1f))
                Text("изменить", fontSize = 12.sp, color = OrangeLight)
            }
            Spacer(Modifier.height(10.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                val imported = remember(version) { viewModel.settings.importedProfile }
                if (imported != null) {
                    Chip("Orca: ${imported.name.take(20)}")
                } else {
                    Chip(printer.preset.title)
                    Chip(quality.title)
                }
                if (viewModel.settings.supports) Chip("опоры")
                if (viewModel.settings.brim > 0f) Chip("кайма")
            }
            Spacer(Modifier.height(10.dp))
            Text(summary, fontSize = 12.sp, color = TextDim)
        }
    }
}

@Composable
fun Chip(text: String) {
    Surface(shape = RoundedCornerShape(10.dp), color = CardHigh) {
        Text(
            text,
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
            fontSize = 11.sp,
            color = TextMain,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun ActionCard(state: SlicerUiState, viewModel: SlicerViewModel, onOpen: () -> Unit) {
    val context = LocalContext.current
    Surface(modifier = Modifier.fillMaxWidth(), shape = CardShape, color = Card) {
        Column(Modifier.padding(16.dp)) {
            if (state.slicing) {
                val p = state.progress
                Text(
                    p?.stage ?: "Нарезка…",
                    fontSize = 14.sp,
                    fontWeight = FontWeight.SemiBold,
                    color = TextMain,
                )
                Spacer(Modifier.height(10.dp))
                LinearProgressIndicator(
                    progress = { p?.fraction ?: 0f },
                    modifier = Modifier.fillMaxWidth().height(8.dp).clip(RoundedCornerShape(4.dp)),
                    color = Orange,
                    trackColor = CardHigh,
                )
                Spacer(Modifier.height(8.dp))
                Text(
                    buildString {
                        p?.let {
                            append("${(it.fraction * 100).toInt()}%")
                            if (it.estimatedSeconds > 0) append(" · осталось ~${duration(it.estimatedSeconds)}")
                            if (it.filamentMm > 0) append(" · ${"%.1f".format(it.filamentMm / 1000f)} м филамента")
                        }
                    },
                    fontSize = 12.sp,
                    color = TextDim,
                )
                Spacer(Modifier.height(12.dp))
                OutlinedButton(onClick = { viewModel.cancel() }, modifier = Modifier.fillMaxWidth()) {
                    Text("Отменить")
                }
            } else {
                val result = state.result
                Button(
                    onClick = { if (state.hasModel) viewModel.slice() else onOpen() },
                    enabled = state.canSlice || !state.hasModel,
                    modifier = Modifier.fillMaxWidth().height(52.dp),
                    shape = RoundedCornerShape(14.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = Orange, contentColor = Bg),
                ) {
                    Icon(if (state.hasModel) Icons.Default.Print else Icons.Default.Add, contentDescription = null)
                    Spacer(Modifier.width(8.dp))
                    Text(
                        if (state.hasModel) "Нарезать и сохранить G-code" else "Выбрать модель",
                        fontSize = 15.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                }
                if (result != null) {
                    Spacer(Modifier.height(14.dp))
                    LayerPreviewStrip(state.previewDir)
                    Spacer(Modifier.height(10.dp))
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Default.CheckCircle, contentDescription = null, tint = Color(0xFF77C46B), modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("G-code готов", fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = TextMain)
                    }
                    Spacer(Modifier.height(6.dp))
                    Text(
                        "${result.layers} слоёв · ${"%.1f".format(result.filamentMm / 1000f)} м филамента · ~${duration(result.estimatedSeconds)} печати",
                        fontSize = 12.sp,
                        color = TextDim,
                    )
                    result.warnings.firstOrNull()?.let {
                        Spacer(Modifier.height(4.dp))
                        Text(it, fontSize = 11.sp, color = OrangeLight)
                    }
                    Spacer(Modifier.height(12.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Button(
                            onClick = { shareGcode(context, result.gcodeFile) },
                            modifier = Modifier.weight(1f),
                            shape = RoundedCornerShape(12.dp),
                            colors = ButtonDefaults.buttonColors(containerColor = CardHigh, contentColor = TextMain),
                        ) {
                            Icon(Icons.Default.Share, contentDescription = null, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("Отправить")
                        }
                        OutlinedButton(
                            onClick = { openGcode(context, result.gcodeFile) },
                            modifier = Modifier.weight(1f),
                            shape = RoundedCornerShape(12.dp),
                        ) {
                            Icon(Icons.Default.Description, contentDescription = null, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("Открыть")
                        }
                    }
                    Spacer(Modifier.height(6.dp))
                    Text(
                        result.gcodeFile.name + " · " + ModelStore.humanSize(result.gcodeFile.length()),
                        fontSize = 11.sp,
                        color = TextDim,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
        }
    }
}

/**
 * Horizontal filmstrip of the generated layer previews. Tapping a tile opens it full screen.
 * Files are plain PNGs written by the slicing core, so this is just disk → bitmap decoding.
 */
@Composable
private fun LayerPreviewStrip(previewDir: File?) {
    if (previewDir == null) return
    var files by remember(previewDir) { mutableStateOf(emptyList<File>()) }
    var opened by remember(previewDir) { mutableStateOf<android.graphics.Bitmap?>(null) }
    var openedName by remember(previewDir) { mutableStateOf("") }
    LaunchedEffect(previewDir) {
        files = withContext(Dispatchers.IO) {
            previewDir.listFiles { f -> f.extension == "png" }
                ?.sortedBy { it.name } ?: emptyList()
        }
    }
    if (files.isEmpty()) return
    Column {
        Text("Слои", fontSize = 12.sp, color = TextDim, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.height(8.dp))
        androidx.compose.foundation.lazy.LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            androidx.compose.foundation.lazy.items(files.size) { index ->
                val file = files[index]
                var bitmap by remember(file) { mutableStateOf<android.graphics.Bitmap?>(null) }
                LaunchedEffect(file) {
                    bitmap = withContext(Dispatchers.IO) {
                        runCatching { android.graphics.BitmapFactory.decodeFile(file.absolutePath) }.getOrNull()
                    }
                }
                Column(Modifier.width(92.dp)) {
                    Surface(
                        modifier = Modifier.size(92.dp).clip(RoundedCornerShape(10.dp))
                            .clickable {
                                opened = bitmap
                                openedName = file.name
                            },
                        shape = RoundedCornerShape(10.dp),
                        color = Bg,
                    ) {
                        bitmap?.let {
                            Image(
                                bitmap = it.asImageBitmap(),
                                contentDescription = file.name,
                                modifier = Modifier.fillMaxSize(),
                                contentScale = ContentScale.Crop,
                            )
                        }
                    }
                    Spacer(Modifier.height(4.dp))
                    Text(
                        "слой " + (file.nameWithoutExtension.substringAfterLast('_').toIntOrNull()?.plus(1) ?: "?"),
                        fontSize = 10.sp,
                        color = TextDim,
                    )
                }
            }
        }
    }
    opened?.let { bmp ->
        androidx.compose.material3.AlertDialog(
            onDismissRequest = { opened = null },
            confirmButton = {
                androidx.compose.material3.TextButton(onClick = { opened = null }) { Text("Закрыть") }
            },
            title = { Text(openedName, fontSize = 12.sp, color = TextDim) },
            text = {
                Image(
                    bitmap = bmp.asImageBitmap(),
                    contentDescription = null,
                    modifier = Modifier.fillMaxWidth(),
                    contentScale = ContentScale.Fit,
                )
            },
        )
    }
}

private fun duration(seconds: Int): String {
    if (seconds < 60) return "$seconds с"
    val m = seconds / 60
    if (m < 60) return "$m мин"
    return "${m / 60} ч ${m % 60} мин"
}

private fun shareGcode(context: android.content.Context, file: File) {
    val uri = FileProvider.getUriForFile(context, context.packageName + ".files", file)
    val intent = Intent(Intent.ACTION_SEND).apply {
        type = "text/x.gcode"
        putExtra(Intent.EXTRA_STREAM, uri)
        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    }
    context.startActivity(Intent.createChooser(intent, "Отправить G-code"))
}

private fun openGcode(context: android.content.Context, file: File) {
    val uri = FileProvider.getUriForFile(context, context.packageName + ".files", file)
    val intent = Intent(Intent.ACTION_VIEW).apply {
        setDataAndType(uri, "text/plain")
        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    }
    runCatching { context.startActivity(intent) }
}

@Composable
private fun ErrorBanner(message: String, onDismiss: () -> Unit) {
    Box(Modifier.fillMaxSize().padding(24.dp), contentAlignment = Alignment.BottomCenter) {
        Surface(shape = RoundedCornerShape(14.dp), color = Color(0xFF3A1F1F)) {
            Row(Modifier.padding(horizontal = 16.dp, vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(message, color = Color(0xFFFFC9C9), fontSize = 13.sp, modifier = Modifier.widthIn(max = 420.dp))
                Spacer(Modifier.width(12.dp))
                Text(
                    "OK",
                    color = OrangeLight,
                    fontWeight = FontWeight.Bold,
                    modifier = Modifier.clickable { onDismiss() }.padding(6.dp),
                )
            }
        }
    }
}
