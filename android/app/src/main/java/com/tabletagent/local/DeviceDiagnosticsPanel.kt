package com.tabletagent.local

import android.content.ActivityNotFoundException
import android.net.Uri
import android.os.Build
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.FilterChip
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.unit.dp
import com.tabletagent.local.ui.openBrowserTab
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

internal enum class CheckResult(val id: String, val label: String) {
    PASS("pass", "Pass"),
    FAIL("fail", "Fail"),
    NOT_TESTED("not_tested", "Not tested"),
}

internal enum class DeviceCheck(val id: String, val label: String, val instruction: String = "") {
    BRIDGE("bridge", "Bridge connection"),
    AUTH("authenticated_api", "Authenticated API"),
    EVENTS("task_events", "Read task events"),
    BROWSER("browser_return", "Return from browser", "Open the test page and come back to OmniDev."),
    TYPING("split_typing", "Typing in split screen", "Use split screen and enter text in the chat composer."),
    INSTALL("apk_install", "APK installer", "Open the Android installer from an APK card. You can cancel it after it appears."),
}

internal class DeviceDiagnosticsState {
    private val results = mutableStateMapOf<DeviceCheck, CheckResult>()
    internal var reportId by mutableStateOf("")
        private set

    internal fun report(): JSONObject = JSONObject()
        .put("version_name", BuildConfig.VERSION_NAME)
        .put("version_code", BuildConfig.VERSION_CODE)
        .put("android_api", Build.VERSION.SDK_INT)
        .put("checks", JSONObject().apply {
            DeviceCheck.entries.forEach { put(it.id, (results[it] ?: CheckResult.NOT_TESTED).id) }
        })

    internal fun result(check: DeviceCheck): CheckResult = results[check] ?: CheckResult.NOT_TESTED

    internal fun setResult(check: DeviceCheck, result: CheckResult) {
        results[check] = result
        reportId = ""
    }

    internal fun recordSubmission(id: String) {
        reportId = id
    }
}

@Composable
internal fun DeviceDiagnosticsPanel(
    state: DeviceDiagnosticsState,
    api: LocalApi?,
    task: String,
    remoteUrl: String,
) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val clipboard = LocalClipboardManager.current
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }

    Text("Check this device", style = MaterialTheme.typography.titleLarge)
    Text("Version ${BuildConfig.VERSION_NAME} · Build ${BuildConfig.VERSION_CODE} · Android API ${Build.VERSION.SDK_INT}")
    if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
    if (message.isNotEmpty()) Text(message, style = MaterialTheme.typography.bodySmall)
    if (state.reportId.isNotEmpty()) Text("Report reference: ${state.reportId}", style = MaterialTheme.typography.bodySmall)

    DiagnosticGroup("Automatic checks") {
        for (check in DeviceCheck.entries.filter { it.instruction.isEmpty() }) {
            Text("${check.label}: ${state.result(check).label}")
        }
        if (task.isBlank()) Text("Open an existing conversation to test event retrieval.", style = MaterialTheme.typography.bodySmall)
        Button(enabled = api != null && !busy, onClick = {
            val client = api ?: return@Button
            busy = true
            scope.launch {
                try {
                    val health = probe { if (client.health()) CheckResult.PASS else CheckResult.FAIL }
                    state.setResult(DeviceCheck.BRIDGE, health)
                    val authorized = if (health == CheckResult.PASS) {
                        probe { client.agents(); CheckResult.PASS }
                    } else CheckResult.NOT_TESTED
                    state.setResult(DeviceCheck.AUTH, authorized)
                    val events = if (authorized == CheckResult.PASS && task.isNotBlank()) {
                        probe {
                            val page = client.eventsPage(task, 0).optJSONArray("events")
                            when {
                                page == null -> CheckResult.FAIL
                                page.length() == 0 -> CheckResult.NOT_TESTED
                                else -> CheckResult.PASS
                            }
                        }
                    } else CheckResult.NOT_TESTED
                    state.setResult(DeviceCheck.EVENTS, events)
                    message = if (CheckResult.FAIL in listOf(health, authorized, events))
                        "Checks completed with failures" else "Checks completed"
                } finally {
                    busy = false
                }
            }
        }) { Text("Run connection checks") }
    }

    DiagnosticGroup("Confirm on this device") {
        val remote = Uri.parse(remoteUrl)
        val testUrl = remote.takeIf {
            it.scheme == "https" && !it.host.isNullOrBlank() && it.encodedUserInfo == null && it.encodedQuery == null
        }?.buildUpon()?.appendPath("health")?.fragment(null)?.build()

        for (check in DeviceCheck.entries.filter { it.instruction.isNotEmpty() }) {
            Text(check.label, style = MaterialTheme.typography.titleSmall)
            Text(check.instruction, style = MaterialTheme.typography.bodySmall)
            if (check == DeviceCheck.BROWSER && testUrl != null) {
                OutlinedButton(onClick = {
                    try {
                        openBrowserTab(context, testUrl)
                    } catch (_: ActivityNotFoundException) {
                        message = "No browser is available on this device."
                    }
                }) { Text("Open test page") }
            }
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                for (result in CheckResult.entries) {
                    FilterChip(selected = state.result(check) == result, enabled = !busy,
                        onClick = { state.setResult(check, result) }, label = { Text(result.label) })
                }
            }
        }
    }

    DiagnosticGroup("Report") {
        Text("Sends the version, Android API, and check results shown here.", style = MaterialTheme.typography.bodySmall)
        OutlinedButton(onClick = {
            clipboard.setText(AnnotatedString(state.report().toString(2)))
            message = "Report copied"
        }) { Text("Copy report") }
        Button(enabled = api != null && !busy, onClick = {
            busy = true
            scope.launch {
                try {
                    state.recordSubmission(api!!.sendDeviceDiagnostics(state.report()).getString("report_id"))
                    message = "Report sent"
                } catch (e: CancellationException) {
                    throw e
                } catch (_: Exception) {
                    message = "Could not send the report. Check the Bridge connection or copy the report."
                } finally {
                    busy = false
                }
            }
        }) { Text("Send report to Bridge") }
    }
}

private suspend fun probe(action: suspend () -> CheckResult): CheckResult = try {
    action()
} catch (e: CancellationException) {
    throw e
} catch (_: Exception) {
    CheckResult.FAIL
}

@Composable
private fun DiagnosticGroup(title: String, content: @Composable () -> Unit) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium)
            content()
        }
    }
}
