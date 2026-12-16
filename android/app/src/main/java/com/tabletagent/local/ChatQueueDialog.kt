package com.tabletagent.local

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun ChatQueueDialog(
    api: LocalApi,
    taskId: String,
    onDismiss: () -> Unit,
    onChanged: suspend () -> Unit,
    onRun: (JSONObject) -> Unit,
) {
    var queue by remember(taskId) { mutableStateOf<JSONObject?>(null) }
    var error by remember(taskId) { mutableStateOf("") }
    var editingId by remember(taskId) { mutableStateOf<Long?>(null) }
    var draft by remember(taskId) { mutableStateOf("") }
    var busy by remember(taskId) { mutableStateOf(false) }
    var confirmClear by remember(taskId) { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val items = queue?.optJSONArray("items")?.let { array ->
        (0 until array.length()).map { array.getJSONObject(it) }
    }.orEmpty()
    val steering = items.any { it.optBoolean("steering") }

    suspend fun perform(action: suspend () -> Unit) {
        error = ""
        try {
            action()
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (failure: Exception) {
            error = failure.message ?: "Could not update the queue"
        }
    }

    fun mutate(action: suspend () -> Unit) {
        if (busy) return
        busy = true
        scope.launch {
            try {
                perform(action)
            } finally {
                busy = false
            }
        }
    }

    suspend fun saveEdit(id: Long, steer: Boolean) {
        queue = if (steer) api.steerChatQueue(taskId, id, draft) else api.editChatQueue(taskId, id, draft)
        editingId = null
        onChanged()
    }

    LaunchedEffect(api, taskId) { perform { queue = api.chatQueue(taskId) } }
    LaunchedEffect(api, taskId, steering) {
        if (steering) perform {
            while (queue?.optJSONArray("items")?.let { array ->
                    (0 until array.length()).any { array.getJSONObject(it).optBoolean("steering") }
                } == true) {
                delay(500)
                if (!busy) {
                    val before = queue
                    val refreshed = api.chatQueue(taskId)
                    if (!busy && queue === before) queue = refreshed
                }
            }
            onChanged()
        }
    }

    AlertDialog(
        onDismissRequest = { if (!busy) onDismiss() },
        title = { Text(if (confirmClear) "Clear queued messages?" else "Queued messages") },
        text = {
            Column(
                modifier = Modifier.heightIn(max = 420.dp).verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
                if (confirmClear) {
                    Text("The current turn will continue.")
                } else {
                    Text("Steer sends a text message to the active Codex app-server turn.")
                    if (queue?.optBoolean("can_enable_app_server") == true) {
                        TextButton(enabled = !busy, onClick = {
                            mutate { api.enableCodexAppServer(); queue = api.chatQueue(taskId) }
                        }) { Text("Enable app-server for future Codex turns") }
                    }
                    if (queue != null && items.isEmpty()) Text("No queued messages.")
                    for (item in items) {
                        val id = item.getLong("id")
                        val sending = item.optBoolean("steering")
                        HorizontalDivider()
                        if (editingId == id) {
                            OutlinedTextField(
                                value = draft,
                                onValueChange = { if (it.length <= 24_000) draft = it },
                                label = { Text("Edit queued message") },
                                modifier = Modifier.fillMaxWidth(),
                                maxLines = 5,
                            )
                            FlowRow {
                                TextButton(enabled = !busy && draft.isNotBlank(), onClick = {
                                    mutate { saveEdit(id, steer = false) }
                                }) { Text("Save") }
                                if (item.optBoolean("can_steer") && queue?.optBoolean("supports_edit_and_steer") == true) {
                                    TextButton(enabled = !busy && draft.isNotBlank(), onClick = {
                                        mutate { saveEdit(id, steer = true) }
                                    }) { Text("Save & Steer") }
                                }
                                TextButton(enabled = !busy, onClick = { editingId = null }) { Text("Cancel") }
                            }
                        } else {
                            Text(item.getString("prompt"), maxLines = 4, overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.padding(top = 4.dp))
                            FlowRow {
                                TextButton(enabled = !busy && !sending, onClick = {
                                    draft = item.getString("prompt")
                                    editingId = id
                                }) { Text("Edit") }
                                TextButton(enabled = !busy && item.optBoolean("can_steer"), onClick = {
                                    mutate {
                                        queue = api.steerChatQueue(taskId, id)
                                        onChanged()
                                    }
                                }) { Text(if (sending) "Sending…" else "Steer") }
                                if (queue?.optBoolean("supports_delete_item") == true) {
                                    TextButton(enabled = !busy && !sending, onClick = {
                                        mutate {
                                            queue = api.deleteChatQueueItem(taskId, id)
                                            onChanged()
                                        }
                                    }) { Text("Delete") }
                                }
                            }
                        }
                    }
                }
            }
        },
        confirmButton = {
            TextButton(
                enabled = !busy,
                onClick = {
                    when {
                        confirmClear -> mutate { api.clearChatQueue(taskId); onChanged(); onDismiss() }
                        queue?.optBoolean("can_run") == true -> mutate {
                            onRun(api.runChatQueue(taskId))
                            onChanged()
                            onDismiss()
                        }
                        else -> onDismiss()
                    }
                },
            ) {
                Text(when {
                    confirmClear -> "Clear queue"
                    queue?.optBoolean("can_run") == true -> "Run next"
                    else -> "Close"
                })
            }
        },
        dismissButton = {
            if (confirmClear) {
                TextButton(enabled = !busy, onClick = { confirmClear = false }) { Text("Cancel") }
            } else {
                Row {
                    TextButton(enabled = !busy, onClick = { mutate { queue = api.chatQueue(taskId) } }) {
                        Text("Refresh")
                    }
                    if (items.isNotEmpty()) {
                        TextButton(enabled = !busy && !steering, onClick = { confirmClear = true }) { Text("Clear") }
                    }
                }
            }
        },
    )
}
