package com.vitek.slicer

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import com.vitek.slicer.ui.SlicerApp
import com.vitek.slicer.ui.SlicerTheme

class MainActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            SlicerTheme {
                SlicerApp(initialUri = intent?.uri)
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        // A model opened from a file manager while the app is running.
        intent.uri?.let { pendingUri = it }
    }

    companion object {
        /** Uri delivered by onNewIntent; the UI picks it up on the next frame. */
        var pendingUri: Uri? = null
    }
}
