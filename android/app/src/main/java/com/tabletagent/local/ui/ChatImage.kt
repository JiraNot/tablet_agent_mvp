package com.tabletagent.local.ui

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.HttpURLConnection
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

internal const val MAX_CHAT_IMAGE_BYTES = 25 * 1024 * 1024

@Composable
internal fun ChatImage(image: ChatContent.Image, loadWorkspaceImage: suspend (String) -> ByteArray) {
    var attempt by remember(image) { mutableIntStateOf(if (image.remote) 0 else 1) }
    var bitmap by remember(image) { mutableStateOf<Bitmap?>(null) }
    var failed by remember(image, attempt) { mutableStateOf(false) }

    LaunchedEffect(image, loadWorkspaceImage, attempt) {
        bitmap = null
        if (attempt == 0) return@LaunchedEffect
        try {
            bitmap = withContext(Dispatchers.IO) {
                val bytes = if (image.remote) downloadExternalImage(image.source) else loadWorkspaceImage(image.source)
                decodeChatImage(bytes)
            }
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            failed = true
        }
    }

    val preview = bitmap
    when {
        preview != null -> Image(
            bitmap = preview.asImageBitmap(),
            contentDescription = image.label,
            modifier = Modifier.widthIn(max = 460.dp).heightIn(max = 360.dp),
            contentScale = ContentScale.Fit,
        )
        attempt == 0 -> TextButton(onClick = { attempt++ }) { Text("Load image · ${image.label}") }
        failed -> TextButton(onClick = { attempt++ }) { Text("Retry image · ${image.label}") }
        else -> Text("Loading image · ${image.label}", style = MaterialTheme.typography.labelSmall)
    }
}

internal fun decodeChatImage(bytes: ByteArray, maxSide: Int = 1600): Bitmap {
    val options = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeByteArray(bytes, 0, bytes.size, options)
    if (options.outWidth <= 0 || options.outHeight <= 0) throw IOException("Unsupported image")
    val longestSide = maxOf(options.outWidth, options.outHeight)
    options.inSampleSize = 1
    while (longestSide / options.inSampleSize > maxSide) options.inSampleSize *= 2
    options.inJustDecodeBounds = false
    return BitmapFactory.decodeByteArray(bytes, 0, bytes.size, options) ?: throw IOException("Invalid image")
}

private fun downloadExternalImage(source: String): ByteArray {
    val url = chatWebUrl(source)?.takeIf { it.scheme == "https" } ?: throw IOException("Invalid image URL")
    val conn = url.toURL().openConnection() as HttpURLConnection
    try {
        conn.instanceFollowRedirects = false
        conn.connectTimeout = 5000
        conn.readTimeout = 15000
        if (conn.responseCode != 200 || conn.contentType?.startsWith("image/") != true ||
            conn.contentLengthLong > MAX_CHAT_IMAGE_BYTES
        ) throw IOException("Image unavailable")
        return conn.inputStream.use { input ->
            val output = ByteArrayOutputStream()
            val buffer = ByteArray(8192)
            var count = input.read(buffer)
            while (count != -1) {
                if (output.size() + count > MAX_CHAT_IMAGE_BYTES) throw IOException("Image too large")
                output.write(buffer, 0, count)
                count = input.read(buffer)
            }
            output.toByteArray()
        }
    } finally {
        conn.disconnect()
    }
}
