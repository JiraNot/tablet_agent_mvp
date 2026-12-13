package com.tabletagent.local.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import org.json.JSONObject

internal data class ChatQuestion(
    val sequence: Long,
    val question: String,
    val options: List<String>,
    val recommended: Int,
    val reason: String,
) {
    companion object {
        fun fromEvent(event: JSONObject): ChatQuestion? = runCatching {
            val data = JSONObject(event.getString("message"))
            val options = data.getJSONArray("options")
            ChatQuestion(
                event.getLong("seq"),
                data.getString("question"),
                List(options.length()) { options.getString(it) },
                data.optInt("recommended", -1),
                data.optString("reason"),
            )
        }.getOrNull()
    }
}

@Composable
internal fun UserQuestionCard(
    taskId: String,
    question: ChatQuestion,
    enabled: Boolean,
    onAnswer: (Long, Int?, String?) -> Unit,
) {
    var selected by rememberSaveable(taskId, question.sequence) { mutableStateOf<Int?>(null) }
    var custom by rememberSaveable(taskId, question.sequence) { mutableStateOf("") }
    Card(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp)) {
        Column(Modifier.padding(12.dp)) {
            Column(
                Modifier.fillMaxWidth().heightIn(max = 220.dp).verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(question.question, style = MaterialTheme.typography.titleMedium)
                Column(Modifier.selectableGroup()) {
                    question.options.forEachIndexed { index, label ->
                        Row(
                            Modifier.fillMaxWidth()
                                .heightIn(min = 48.dp)
                                .selectable(selected == index, enabled = enabled, role = Role.RadioButton) {
                                    selected = index
                                    custom = ""
                                }
                                .padding(vertical = 4.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            RadioButton(selected = selected == index, onClick = null, enabled = enabled)
                            Column {
                                Text(label)
                                if (question.recommended == index) {
                                    Text(
                                        question.reason.takeIf { it.isNotBlank() }
                                            ?.let { "Recommended · $it" } ?: "Recommended",
                                        style = MaterialTheme.typography.bodySmall,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    )
                                }
                            }
                        }
                    }
                }
                OutlinedTextField(
                    value = custom,
                    onValueChange = {
                        if (it.length <= 2000) {
                            custom = it
                            selected = null
                        }
                    },
                    enabled = enabled,
                    label = { Text(if (question.options.isEmpty()) "Your answer" else "Or write your own answer") },
                    maxLines = 3,
                    modifier = Modifier.fillMaxWidth(),
                )
            }
            Row(Modifier.align(Alignment.End), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TextButton(onClick = { onAnswer(question.sequence, null, null) }, enabled = enabled) {
                    Text("Cancel question")
                }
                Button(
                    onClick = { onAnswer(question.sequence, selected, custom.trim().takeIf { selected == null }) },
                    enabled = enabled && (selected != null || custom.isNotBlank()),
                ) {
                    Text("Send answer")
                }
            }
        }
    }
}
