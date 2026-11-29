package com.vitek.slicer.ui

import android.app.Application
import android.graphics.Bitmap
import android.net.Uri
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.vitek.slicer.core.BBox
import com.vitek.slicer.core.CancelledException
import com.vitek.slicer.core.Model3D
import com.vitek.slicer.core.ModelLoader
import com.vitek.slicer.core.OrcaProfileMapper
import com.vitek.slicer.core.OrcaProfileReader
import com.vitek.slicer.core.SliceException
import com.vitek.slicer.core.SliceJob
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

/** Everything the UI observes, as one immutable snapshot. */
class SlicerUiState(
    val model: Model3D? = null,
    val modelFile: File? = null,
    val loading: Boolean = false,
    val loadingMessage: String = "",
    val error: String? = null,
    val slicing: Boolean = false,
    val progress: SliceJob.Progress? = null,
    val result: SliceJob.Outcome? = null,
    val thumbnail: Bitmap? = null,
    val previewDir: File? = null,
    val placedBounds: BBox? = null,
    /** Last message about an imported Orca profile (success or failure), shown once. */
    val profileMessage: String? = null,
) {
    val hasModel: Boolean get() = model != null
    val canSlice: Boolean get() = model != null && !slicing && !loading
}

class SlicerViewModel(application: Application) : AndroidViewModel(application) {

    private val context = application.applicationContext
    val settings = ModelStore.Settings(context)

    var state by mutableStateOf(SlicerUiState())
        private set

    /** Bumped whenever settings change, so composables that read [settings] recompose. */
    var settingsVersion by mutableStateOf(0)
        private set

    private var job: SliceJob? = null

    // ------------------------------------------------------------------ opening models

    fun openModel(uri: Uri) {
        state = state.copy(loading = true, loadingMessage = "Читаем файл…", error = null, result = null)
        viewModelScope.launch {
            runCatching {
                withContext(Dispatchers.IO) { ModelStore.importModel(context, uri) }
            }.onSuccess { (model, file) ->
                finishLoading(model, file)
            }.onFailure { e ->
                state = state.copy(loading = false, error = e.message ?: "Не удалось открыть модель")
            }
        }
    }

    /** Re-opens the last model of the previous session. */
    fun restoreLastModel() {
        if (state.hasModel || state.loading) return
        val path = settings.lastModelPath ?: return
        val file = File(path)
        if (!file.exists()) {
            settings.lastModelPath = null
            return
        }
        state = state.copy(loading = true, loadingMessage = "Открываем модель…")
        viewModelScope.launch {
            runCatching {
                withContext(Dispatchers.IO) { ModelLoader.read(file) }
            }.onSuccess { model ->
                finishLoading(model, file)
            }.onFailure {
                settings.lastModelPath = null
                state = SlicerUiState()
            }
        }
    }

    private suspend fun finishLoading(model: Model3D, file: File) {
        val thumb = withContext(Dispatchers.Default) { ModelThumbnail.render(model) }
        settings.lastModelPath = file.absolutePath
        state = SlicerUiState(model = model, modelFile = file, thumbnail = thumb)
    }

    fun closeModel() {
        cancel()
        state = SlicerUiState()
        settings.lastModelPath = null
    }

    // ------------------------------------------------------------------ slicing

    fun slice() {
        val model = state.model ?: return
        if (state.slicing) return
        val printer = settings.printer()
        val printSettings = settings.printSettings()
        val outFile = ModelStore.newGcodeFile(
            context,
            state.modelFile?.name ?: "model.stl",
            settings.qualityId.lowercase(),
        )
        val previewDir = File(ModelStore.previewsDir(context), outFile.nameWithoutExtension).apply {
            deleteRecursively()
            mkdirs()
        }
        val sliceJob = SliceJob(model.mesh, printSettings, printer.bedInfo())
        job = sliceJob
        state = state.copy(slicing = true, result = null, error = null, progress = null, previewDir = previewDir)
        viewModelScope.launch {
            val outcome = runCatching {
                withContext(Dispatchers.Default) {
                    sliceJob.run(outFile, previewDir) { p ->
                        // Called from the slicing thread; snapshot state is thread-safe.
                        state = state.copy(progress = p)
                    }
                }
            }
            job = null
            outcome.onSuccess { result ->
                val thumb = sliceJob.lastPreview?.let {
                    Bitmap.createBitmap(it, SliceJob.PREVIEW_SIZE, SliceJob.PREVIEW_SIZE, Bitmap.Config.ARGB_8888)
                }
                state = state.copy(
                    slicing = false,
                    progress = null,
                    result = result,
                    previewDir = previewDir,
                    thumbnail = thumb ?: state.thumbnail,
                    placedBounds = sliceJob.placedBounds,
                )
            }.onFailure { e ->
                state = state.copy(
                    slicing = false,
                    progress = null,
                    error = when (e) {
                        is CancelledException -> "Нарезка отменена"
                        is SliceException -> e.message
                        else -> "Ошибка нарезки: ${e.message ?: e.javaClass.simpleName}"
                    },
                )
            }
        }
    }

    fun cancel() {
        job?.cancel()
    }

    // ------------------------------------------------------------------ profiles

    /**
     * Imports OrcaSlicer / Bambu Studio presets or a project 3MF. Several files can be picked at
     * once: the app then resolves the `inherits` chain between them, which is how process,
     * machine and filament presets are meant to be combined.
     */
    fun importProfiles(uris: List<Uri>) {
        if (uris.isEmpty()) return
        state = state.copy(loading = true, loadingMessage = "Читаем профиль Orca…", error = null)
        viewModelScope.launch {
            runCatching {
                withContext(Dispatchers.IO) {
                    val names = uris.map { ModelStore.displayName(context, it) }
                    // A project 3MF is a ZIP: it must not be read as text, and it already carries
                    // the fully resolved values of process + machine + filament.
                    val profile = if (uris.size == 1 && names[0].endsWith(".3mf", ignoreCase = true)) {
                        OrcaProfileReader.readProject(copyToPrivate(context, uris[0], names[0]))
                    } else {
                        val files = uris.mapIndexed { index, uri ->
                            names[index] to readText(uri, names[index])
                        }
                        OrcaProfileReader.parsePresets(files, names[0].substringBeforeLast('.'))
                    }
                    val mapping = OrcaProfileMapper.map(profile, settings.printSettings())
                    Triple(profile, mapping, ImportedProfileStore.snapshot(mapping))
                }
            }.onSuccess { (profile, mapping, snapshot) ->
                settings.importedProfile = snapshot.copy(name = profile.name)
                settingsVersion++
                val msg = buildString {
                    append("Профиль «${profile.name.take(40)}» подключён: ")
                    append("${mapping.appliedKeys.size} параметров")
                    mapping.notes.firstOrNull()?.let { append(" · "); append(it) }
                }
                state = state.copy(loading = false, profileMessage = msg)
            }.onFailure { e ->
                state = state.copy(
                    loading = false,
                    error = "Профиль не прочитан: ${e.message ?: e.javaClass.simpleName}",
                )
            }
        }
    }

    private fun readText(uri: Uri, name: String): String =
        if (uri.scheme == "content") {
            context.contentResolver.openInputStream(uri)?.use { it.readBytes().toString(Charsets.UTF_8) }
                ?: error("Не удалось прочитать $name")
        } else {
            File(uri.path!!).readText()
        }

    /**
     * Copies an imported 3MF project into app storage. Safe-name logic mirrors ModelStore: a
     * character class that keeps letters of any alphabet, digits, dot, dash and underscore.
     */
    private fun copyToPrivate(context: android.content.Context, uri: Uri, name: String): File {
        val safe = name.replace(Regex("[^\\p{L}\\p{N}._-]"), "_").takeLast(64)
        val target = File(ModelStore.modelsDir(context), "profile_$safe")
        val input = if (uri.scheme == "content") {
            context.contentResolver.openInputStream(uri)
        } else {
            File(uri.path!!).inputStream()
        } ?: error("Не удалось открыть файл профиля")
        input.use { src -> target.outputStream().buffered().use { out -> src.copyTo(out) } }
        return target
    }

    /** Switches back to the built-in printer / quality presets. */
    fun clearImportedProfile() {
        settings.importedProfile = null
        settingsVersion++
        state = state.copy(profileMessage = "Импортированный профиль отключён, снова действуют встроенные пресеты")
    }

    fun clearProfileMessage() {
        if (state.profileMessage != null) state = state.copy(profileMessage = null)
    }

    // ------------------------------------------------------------------ settings

    fun updateSettings(block: ModelStore.Settings.() -> Unit) {
        settings.block()
        settingsVersion++
    }

    fun clearError() {
        state = state.copy(error = null)
    }
}
