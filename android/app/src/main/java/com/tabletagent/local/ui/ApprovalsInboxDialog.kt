package com.tabletagent.local.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedCard
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import com.tabletagent.local.LocalApi
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
internal fun ApprovalRequestTarget(target: String) {
    Text(
        text = target,
        style = MaterialTheme.typography.bodySmall,
        fontFamily = FontFamily.Monospace,
        modifier = Modifier.fillMaxWidth()
            .heightIn(max = 112.dp)
            .verticalScroll(rememberScrollState())
    )
}

@Composable
internal fun ApprovalsInboxDialog(api: LocalApi, onDismiss: () -> Unit, onDecision: (String, String) -> Unit) {
    val scope = rememberCoroutineScope()
    var rows by remember { mutableStateOf(emptyList<JSONObject>()) }
    var busy by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf("") }

    fun refresh(decisionRow: JSONObject? = null, allow: Boolean = false) {
        if (busy) return
        busy = true
        status = ""
        scope.launch {
            try {
                if (decisionRow != null) {
                    val result = api.respondApproval(decisionRow.getString("task_id"), decisionRow.getString("id"), allow)
                    status = if (result.optString("status") == "ALLOWED") "Request allowed." else "Request denied."
                    rows = rows.filterNot { it.optString("id") == decisionRow.optString("id") }
                    onDecision(decisionRow.getString("task_id"), decisionRow.getString("id"))
                }
                val pending = api.pendingApprovals()
                rows = (0 until pending.length()).map { pending.getJSONObject(it) }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                status = error.message ?: "Unable to check approvals."
            } finally {
                busy = false
            }
        }
    }

    LaunchedEffect(api) { refresh() }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Pending approvals") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (busy) Text("Checking pending approvals…")
                if (status.isNotEmpty()) Text(status, color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (!busy && rows.isEmpty() && status.isEmpty()) Text("No pending approvals.")
                LazyColumn(
                    modifier = Modifier.fillMaxWidth().heightIn(max = 360.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    items(rows, key = { it.getString("id") }) { row ->
                        OutlinedCard(Modifier.fillMaxWidth()) {
                            Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                Text(row.getString("project"), style = MaterialTheme.typography.titleSmall)
                                val type = row.getString("type").replace('_', ' ')
                                Text(listOf(type, row.optString("agent"), row.optString("mode")).joinToString(" · "))
                                ApprovalRequestTarget(row.optString("target"))
                                Row(
                                    Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End)
                                ) {
                                    OutlinedButton(enabled = !busy, onClick = { refresh(row) }) { Text("Deny") }
                                    Button(enabled = !busy, onClick = { refresh(row, allow = true) }) { Text("Allow") }
                                }
                            }
                        }
                    }
                }
            }
        },
        dismissButton = { TextButton(enabled = !busy, onClick = { refresh() }) { Text("Refresh") } },
        confirmButton = { TextButton(onClick = onDismiss) { Text("Close") } },
    )
}
