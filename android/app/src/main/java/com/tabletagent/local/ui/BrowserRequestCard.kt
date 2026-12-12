package com.tabletagent.local.ui

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import org.json.JSONObject

@Composable
internal fun BrowserRequestCard(event: JSONObject, enabled: Boolean, onContinue: (Long) -> Unit) {
    val sequence = event.optLong("seq")
    val request = remember(event) {
        runCatching { JSONObject(event.getString("message")) }.getOrNull()
    } ?: return
    val host = request.optString("host")
    val uri = Uri.parse(request.optString("url"))
    if (sequence <= 0 || uri.scheme != "https" || host.isBlank() || uri.encodedAuthority != host
        || uri.encodedQuery != null || uri.encodedFragment != null
    ) return
    val context = LocalContext.current
    var launchError by remember(sequence) { mutableStateOf(false) }
    Card(Modifier.fillMaxWidth().padding(top = 8.dp)) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Text("Action on website", style = MaterialTheme.typography.titleSmall)
            Text(host, color = MaterialTheme.colorScheme.primary)
            Text("Complete the website step, then return to continue. Your browser session stays on this device.",
                style = MaterialTheme.typography.bodySmall)
            Button(onClick = {
                launchError = false
                try {
                    openBrowserTab(context, uri)
                } catch (_: ActivityNotFoundException) {
                    launchError = true
                }
            }) { Text("Open on tablet") }
            if (launchError) Text("No browser is available.", color = MaterialTheme.colorScheme.error)
            OutlinedButton(enabled = enabled, onClick = { onContinue(sequence) }) {
                Text("Done · Continue")
            }
        }
    }
}

internal fun openBrowserTab(context: Context, uri: Uri) {
    val intent = Intent(Intent.ACTION_VIEW, uri).addCategory(Intent.CATEGORY_BROWSABLE)
    // Custom Tabs intent contract. Browsers without support open a normal tab.
    val extras = Bundle()
    extras.putBinder("android.support.customtabs.extra.SESSION", null)
    context.startActivity(intent.putExtras(extras))
}
