package com.tabletagent.local

import android.graphics.BitmapFactory
import android.util.Base64
import androidx.compose.foundation.Image
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

private data class RunService(
    val repository: String,
    val included: Boolean = false,
    val health: String = "/",
    val after: Set<String> = emptySet(),
)

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun RunProfilesDialog(api: LocalApi, project: String, onClose: () -> Unit, onPreview: (String) -> Unit) {
    var data by remember { mutableStateOf(JSONObject()) }
    var services by remember { mutableStateOf<List<RunService>>(emptyList()) }
    var name by remember { mutableStateOf("") }
    var selected by remember { mutableIntStateOf(-1) }
    var message by remember { mutableStateOf("") }
    var expanded by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var logs by remember { mutableStateOf<Pair<String, String>?>(null) }
    val scope = rememberCoroutineScope()
    val profiles = data.optJSONArray("profiles") ?: JSONArray()
    fun edit(index: Int, snapshot: JSONObject = data) {
        selected = index
        val profile = snapshot.optJSONArray("profiles")?.optJSONObject(index)
        name = profile?.optString("name").orEmpty()
        val configured = profile?.optJSONArray("services") ?: JSONArray()
        val repos = snapshot.optJSONObject("repositories") ?: JSONObject()
        services = repos.keys().asSequence().map { repo ->
            val entry = (0 until configured.length()).asSequence().mapNotNull(configured::optJSONObject)
                .firstOrNull { it.optString("repository") == repo }
            val dependencies = entry?.optJSONArray("after") ?: JSONArray()
            RunService(repo, entry != null, entry?.optString("health_path") ?: "/",
                (0 until dependencies.length()).map(dependencies::getString).toSet())
        }.toList()
    }
    fun action(operation: suspend () -> Unit) {
        if (busy) return
        scope.launch {
            busy = true
            message = ""
            try { operation() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { message = e.message ?: "Run & Preview request failed" }
            finally { busy = false }
        }
    }
    LaunchedEffect(project) {
        var first = true
        while (true) {
            try {
                data = api.runProfiles(project)
                if (first) edit(-1, data)
                first = false
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { if (first) message = e.message ?: "Could not load run profiles" }
            delay(1800)
        }
    }

    Dialog(onDismissRequest = onClose, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.widthIn(max = 720.dp).fillMaxWidth(0.96f).fillMaxHeight(0.93f), shape = MaterialTheme.shapes.large) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Run & Preview", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge)
                    TextButton(onClick = onClose) { Text("Close") }
                }
                Column(Modifier.weight(1f).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Box {
                            OutlinedButton(onClick = { expanded = true }) {
                                Text(profiles.optJSONObject(selected)?.optString("name") ?: "New profile")
                            }
                            DropdownMenu(expanded, { expanded = false }) {
                                DropdownMenuItem(text = { Text("New profile") }, onClick = { expanded = false; edit(-1) })
                                for (index in 0 until profiles.length()) {
                                    DropdownMenuItem(text = { Text(profiles.getJSONObject(index).getString("name")) },
                                        onClick = { expanded = false; edit(index) })
                                }
                            }
                        }
                        OutlinedButton(enabled = !busy && name.isNotBlank(), onClick = {
                            action {
                                val rows = JSONArray()
                                services.filter { it.included }.forEach { service ->
                                    rows.put(JSONObject().put("repository", service.repository)
                                        .put("health_path", service.health.trim()).put("after", JSONArray(service.after.toList())))
                                }
                                val index = if (selected < 0) profiles.length() else selected
                                val next = JSONArray(profiles.toString()).put(index, JSONObject().put("name", name.trim()).put("services", rows))
                                data = api.saveRunProfiles(project, next)
                                edit(index)
                            }
                        }) { Text("Save profile") }
                        Button(enabled = !busy && selected >= 0, onClick = {
                            action {
                                api.startRunProfile(project, profiles.getJSONObject(selected).getString("name"))
                                data = api.runProfiles(project)
                            }
                        }) { Text("Run profile") }
                    }
                    OutlinedTextField(name, { name = it.take(60) }, label = { Text("Profile name") }, singleLine = true)
                    if (message.isNotBlank()) Text(message, color = MaterialTheme.colorScheme.error)
                    val run = data.optJSONObject("run")
                    if (run != null) Text("${run.optString("profile")} · ${run.optString("status")}")
                    services.forEachIndexed { index, service ->
                        val repo = service.repository
                        val target = if (repo.isEmpty()) project else "$project~$repo"
                        fun update(changed: RunService) {
                            services = services.toMutableList().apply { this[index] = changed }
                        }
                        OutlinedCard(Modifier.fillMaxWidth()) {
                            Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                                Text(repo.ifBlank { project }, style = MaterialTheme.typography.titleMedium)
                                val process = data.optJSONObject("repositories")?.optJSONObject(repo)?.optString("status").orEmpty()
                                val result = run?.optJSONObject("services")?.optString(repo).orEmpty()
                                Text(listOf(process, result).filter { it.isNotBlank() }.joinToString(" · "))
                                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                    OutlinedButton(enabled = !busy, onClick = { action { api.previewStart(target); data = api.runProfiles(project) } }) { Text("Run") }
                                    OutlinedButton(enabled = !busy, onClick = { action { api.previewStop(target); data = api.runProfiles(project) } }) { Text("Stop") }
                                    OutlinedButton(enabled = !busy, onClick = { action {
                                        val output = api.previewStatus(target).optJSONArray("logs") ?: JSONArray()
                                        logs = repo to (0 until output.length()).joinToString("\n", transform = output::getString)
                                    } }) { Text("Logs") }
                                    OutlinedButton(onClick = { onPreview(repo) }) { Text("Preview") }
                                }
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Checkbox(service.included, { update(service.copy(included = it)) })
                                    Text("Include in profile")
                                }
                                if (service.included) {
                                    OutlinedTextField(service.health, { update(service.copy(health = it)) },
                                        label = { Text("Health check path") }, singleLine = true)
                                    services.filter { it.repository != repo }.forEach { other ->
                                        Row(verticalAlignment = Alignment.CenterVertically) {
                                            Checkbox(other.repository in service.after, { checked ->
                                                update(service.copy(after = if (checked) service.after + other.repository else service.after - other.repository))
                                            })
                                            Text("Wait for ${other.repository}")
                                        }
                                    }
                                }
                                if (logs?.first == repo) Text(logs?.second.orEmpty().ifBlank { "No output yet." })
                            }
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun SharedPreviewDialog(api: LocalApi, task: String, sequence: Long, onClose: () -> Unit) {
    var frame by remember { mutableStateOf<ImageBitmap?>(null) }
    var message by remember { mutableStateOf("Connecting to shared Preview…") }
    var text by remember { mutableStateOf("") }
    var controls by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    suspend fun requestFrame(event: JSONObject): Boolean {
        if (!controls || busy) return false
        busy = true
        return try {
            val result = api.previewHandoff(task, sequence, "input", event)
            val jpeg = Base64.decode(result.getString("image"), Base64.DEFAULT)
            frame = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size)?.asImageBitmap()
            message = "You control this tab. AI is waiting."
            true
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = e.message ?: "Could not reach the shared tab"; false }
        finally { busy = false }
    }

    LaunchedEffect(task, sequence) {
        try {
            api.previewHandoff(task, sequence, "take")
            controls = true
            while (true) {
                requestFrame(JSONObject().put("kind", "frame"))
                delay(1500)
            }
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = e.message ?: "Could not open the shared tab" }
    }

    fun event(kind: String, parameters: JSONObject.() -> Unit) {
        scope.launch { requestFrame(JSONObject().put("kind", kind).apply(parameters)) }
    }
    fun finish(action: String) {
        scope.launch {
            try {
                api.previewHandoff(task, sequence, action)
                onClose()
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { message = e.message ?: "Request failed" }
        }
    }

    Dialog(onDismissRequest = onClose, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.widthIn(max = 850.dp).fillMaxWidth(0.97f).fillMaxHeight(0.96f), shape = MaterialTheme.shapes.large) {
            Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Shared Preview", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge)
                    TextButton(onClick = onClose) { Text("Back to chat") }
                }
                Text(message, style = MaterialTheme.typography.bodySmall)
                Column(Modifier.weight(1f).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    frame?.let { image ->
                        Image(image, "Live tab on the Bridge", Modifier.fillMaxWidth().aspectRatio(1.5f)
                            .pointerInput(task, sequence) {
                                detectTapGestures { point ->
                                    event("tap") {
                                        put("x", (point.x / size.width).coerceIn(0f, 1f).toDouble())
                                        put("y", (point.y / size.height).coerceIn(0f, 1f).toDouble())
                                    }
                                }
                            })
                    }
                    if (controls) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            OutlinedTextField(text, { text = it.take(512) }, Modifier.weight(1f), label = { Text("Text for selected field") })
                            TextButton(enabled = !busy && text.isNotBlank(), onClick = {
                                scope.launch {
                                    if (requestFrame(JSONObject().put("kind", "text").put("text", text))) text = ""
                                }
                            }) { Text("Type") }
                        }
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                            listOf("Tab", "Enter", "Backspace").forEach { key ->
                                OutlinedButton(enabled = !busy, onClick = { event("key") { put("key", key) } }) { Text(key) }
                            }
                            listOf("Scroll up" to -340, "Scroll down" to 340).forEach { (label, dy) ->
                                OutlinedButton(enabled = !busy, onClick = {
                                    event("scroll") { put("x", 0.5); put("y", 0.5); put("dy", dy) }
                                }) { Text(label) }
                            }
                        }
                    }
                }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (controls) Button(enabled = !busy, onClick = { finish("return") }) { Text("Return control to AI") }
                    OutlinedButton(enabled = !busy, onClick = { finish("dismiss") }) { Text("Dismiss handoff") }
                }
            }
        }
    }
}
