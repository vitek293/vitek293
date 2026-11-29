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
                withContext(Dispatchers.IO) {
                    val imported = ModelStore.importModel(context, uri)
                    imported
                }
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

    // ------------------------------------------------------------------ settings

    fun updateSettings(block: ModelStore.Settings.() -> Unit) {
        settings.block()
        settingsVersion++
    }

    fun clearError() {
        state = state.copy(error = null)
    }
}
