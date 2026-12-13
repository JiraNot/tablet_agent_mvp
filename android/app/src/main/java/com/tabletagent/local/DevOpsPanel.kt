package com.tabletagent.local

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject
import com.tabletagent.local.ui.apkVersionLabel
import com.tabletagent.local.ui.SettingsAdvanced

@Composable
internal fun DevOpsPanel(
    api: LocalApi?,
    online: Boolean,
    apk: JSONObject?,
    downloadingApk: Boolean,
    onInstallApk: (String) -> Unit,
) {
    val scope = rememberCoroutineScope()
    var info by remember(api) { mutableStateOf<JSONObject?>(null) }
    var message by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var confirmation by remember { mutableStateOf<String?>(null) }

    fun run(action: suspend () -> String) {
        if (busy) return
        busy = true
        message = ""
        scope.launch {
            try {
                message = action()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                message = e.message ?: "Could not complete the Dev Ops action"
            } finally {
                busy = false
            }
        }
    }

    LaunchedEffect(api, online) {
        info = null
        if (api != null && online) {
            try {
                info = api.serverOps()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                message = e.message ?: "Could not load Bridge status"
            }
        }
    }

    val enabled = api != null && online && !busy
    if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
    if (message.isNotBlank()) Text(message, style = MaterialTheme.typography.bodySmall)
    OpsCard("Bridge") {
        Text(if (online) "Connected" else "Offline")
        info?.let {
            Text("Service: " + it.optString("service_state", "Unknown"))
            Text(listOf(it.optString("branch"), it.optString("head")).filter(String::isNotBlank).joinToString(" · "))
        }
        OutlinedButton(enabled = enabled, onClick = { run { info = api!!.serverOps(); "Status refreshed" } }) { Text("Refresh status") }
        Button(enabled = enabled, onClick = { confirmation = "Pull updates" }) { Text("Pull updates") }
        OutlinedButton(enabled = enabled, onClick = { confirmation = "Restart Bridge" }) { Text("Restart Bridge") }
    }
    SettingsAdvanced("Connected Android devices (ADB)") {
        val devices = info?.optJSONArray("adb_devices")
        Text(when {
            info == null -> "ADB status unavailable"
            info?.optBoolean("adb_available") != true -> "ADB unavailable on the server"
            devices == null || devices.length() == 0 -> "No ADB devices connected"
            else -> "${devices.length()} ADB device(s)"
        })
        if (devices != null) {
            for (i in 0 until devices.length()) {
                val device = devices.optJSONObject(i) ?: continue
                Text("${device.optString("model").ifBlank { device.optString("serial") }} · ${device.optString("state")}")
            }
        }
    }
    val apkPath = apk?.optString("path").orEmpty()
    if (apk != null && apkPath.isNotBlank()) {
        OpsCard("Latest APK") {
            Text(apkPath.substringAfterLast('/'))
            Text(apkVersionLabel(apk))
            Button(enabled = online && !downloadingApk, onClick = { onInstallApk(apkPath) }) {
                Text(if (downloadingApk) "Downloading…" else "Install APK on this device")
            }
        }
    }
    SettingsAdvanced("Server tool installation") {
        OutlinedButton(enabled = enabled, onClick = {
            run { api!!.serverOpsInstallToolchain(); "Android toolchain setup started" }
        }) { Text("Install JDK & Android SDK") }
        for (cli in listOf("codex", "claude", "agy", "cline", "router")) {
            val installed = info?.optJSONObject("clis")?.optBoolean(cli) == true
            OutlinedButton(enabled = enabled && !installed, onClick = {
                run { api!!.serverOpsInstallCli(cli); "Installation started for $cli" }
            }) { Text(if (installed) "$cli installed" else "Install $cli") }
        }
    }
    confirmation?.let { action ->
        AlertDialog(
            onDismissRequest = { confirmation = null },
            title = { Text(action) },
            text = { Text(if (action == "Pull updates") "Pull updates into the Bridge checkout?" else "Restarting will disconnect active clients briefly.") },
            dismissButton = { TextButton(onClick = { confirmation = null }) { Text("Cancel") } },
            confirmButton = {
                Button(enabled = enabled, onClick = {
                    confirmation = null
                    run {
                        if (action == "Pull updates") {
                            val result = api!!.serverOpsPull()
                            info = api.serverOps()
                            result.optString("output", "Updates pulled")
                        } else {
                            api!!.serverOpsRestart()
                            "Restart scheduled"
                        }
                    }
                }) { Text(action) }
            }
        )
    }
}

@Composable
private fun OpsCard(title: String, content: @Composable () -> Unit) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            content()
        }
    }
}
