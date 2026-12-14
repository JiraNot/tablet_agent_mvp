package com.tabletagent.local

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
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

    var adb by remember(api) { mutableStateOf<JSONObject?>(null) }
    var pairingAddress by remember { mutableStateOf("") }
    var pairingCode by remember { mutableStateOf("") }
    var connectAddress by remember { mutableStateOf("") }

    suspend fun waitForJob(key: String): String {
        repeat(90) {
            info = api!!.serverOps()
            val job = info?.optJSONObject(key) ?: return "Check Bridge status for the result"
            if (!job.optBoolean("running")) {
                val logs = job.optJSONArray("logs")
                return if (logs != null && logs.length() > 0) logs.optString(logs.length() - 1)
                else if (job.optBoolean("ok")) "Setup complete" else "Setup could not be verified"
            }
            delay(1700)
        }
        return "Setup is still running. Refresh status to check the result."
    }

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
        OutlinedButton(enabled = enabled, onClick = {
            run {
                val result = api!!.cleanBridgeTemp()
                if (!result.optBoolean("supported")) "Temp cleanup is unavailable on this server."
                else "Removed ${result.optInt("removed")} expired temp folder(s). Could not clean: ${result.optInt("failed")}."
            }
        }) { Text("Clean expired Bridge temp files") }
    }
    SettingsAdvanced("Connected Android devices (ADB)") {
        val source = adb ?: info
        val devices = source?.optJSONArray("devices") ?: source?.optJSONArray("adb_devices")
        Text(when {
            source == null -> "ADB status unavailable"
            source.optBoolean("adb_available") != true -> "ADB unavailable on the server"
            devices == null || devices.length() == 0 -> "No ADB devices connected"
            else -> "${devices.length()} ADB device(s)"
        })
        source?.optString("adb_path")?.takeIf(String::isNotBlank)?.let {
            Text(listOf("ADB", source.optString("adb_version"), it).filter(String::isNotBlank).joinToString(" · "))
        }
        source?.optString("error")?.takeIf(String::isNotBlank)?.let { Text(it) }
        OutlinedButton(enabled = enabled, onClick = {
            run { adb = api!!.serverOpsAdbDevices(); "ADB scan finished" }
        }) { Text("Scan ADB devices") }
        adb?.optJSONArray("discovered")?.let { found ->
            for (i in 0 until found.length()) {
                val endpoint = found.optString(i)
                TextButton(onClick = { connectAddress = endpoint }) { Text("Use $endpoint") }
            }
        }
        if (devices != null) {
            for (i in 0 until devices.length()) {
                val device = devices.optJSONObject(i) ?: continue
                Text("${device.optString("model").ifBlank { device.optString("serial") }} · ${device.optString("state")}")
            }
        }
        Text("Pair from the Wireless debugging pairing dialog. Then connect using the separate port on the main Wireless debugging screen.")
        OutlinedTextField(pairingAddress, { pairingAddress = it.take(32) },
            modifier = Modifier.fillMaxWidth(), label = { Text("Pairing IP:port") }, singleLine = true)
        OutlinedTextField(pairingCode, { pairingCode = it.filter { digit -> digit in '0'..'9' }.take(6) },
            modifier = Modifier.fillMaxWidth(), label = { Text("Pairing code") }, singleLine = true,
            visualTransformation = PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword))
        OutlinedButton(enabled = enabled && pairingAddress.isNotBlank() && pairingCode.length == 6, onClick = {
            val code = pairingCode
            pairingCode = ""
            run { api!!.serverOpsAdbPair(pairingAddress.trim(), code).optString("message") }
        }) { Text("Pair device") }
        OutlinedTextField(connectAddress, { connectAddress = it.take(80) },
            modifier = Modifier.fillMaxWidth(), label = { Text("Connection IP:port") }, singleLine = true)
        OutlinedButton(enabled = enabled && connectAddress.isNotBlank(), onClick = {
            run {
                val result = api!!.serverOpsAdbConnect(connectAddress.trim())
                adb = result
                result.optString("output", "ADB connection attempted")
            }
        }) { Text("Connect Wi-Fi ADB") }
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
        val ready = info?.optBoolean("android_toolchain_ready") == true
        info?.let {
            Text("JDK: " + listOf(it.optString("java_version"), it.optString("java_path"))
                .filter(String::isNotBlank).joinToString(" · ").ifBlank { "JDK 17 unavailable" })
            Text("Android SDK: " + it.optString("android_sdk").ifBlank { "Not found" })
            if (ready) Text("API 35, Build Tools and platform-tools ready")
        }
        OutlinedButton(enabled = enabled, onClick = {
            run { api!!.serverOpsInstallToolchain(); waitForJob("toolchain_job") }
        }) { Text(if (ready) "Verify existing Android toolchain" else "Set up Android toolchain") }
        for (cli in listOf("codex", "claude", "agy", "cline", "router")) {
            val installed = info?.optJSONObject("clis")?.optBoolean(cli) == true
            val detail = info?.optJSONObject("cli_details")?.optJSONObject(cli)
            if (installed && detail != null) {
                Text(listOf(cli, detail.optString("version"), detail.optString("path"))
                    .filter(String::isNotBlank).joinToString(" · "))
            }
            OutlinedButton(enabled = enabled && !installed, onClick = {
                run { api!!.serverOpsInstallCli(cli); waitForJob("cli_job") }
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
