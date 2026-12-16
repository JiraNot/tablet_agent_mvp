package com.tabletagent.local.ui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowForward
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.isAltPressed
import androidx.compose.ui.input.key.isCtrlPressed
import androidx.compose.ui.input.key.isMetaPressed
import androidx.compose.ui.input.key.isShiftPressed
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.tabletagent.local.runtime.AllCliAuthStatus
import com.tabletagent.local.runtime.GitHubRepoItem
import android.app.Activity
import android.graphics.Bitmap
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.OpenableColumns
import android.speech.RecognizerIntent
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.TextFieldValue
import java.util.Locale
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.Dispatchers
import org.json.JSONObject

private sealed interface AttachmentSource {
    data class PickedFile(val uri: Uri) : AttachmentSource
}

private data class AttachmentItem(
    val name: String,
    val type: String,
    val upload: AttachmentUpload,
    val id: String = java.util.UUID.randomUUID().toString(),
    val source: AttachmentSource? = null,
    val thumbnail: Bitmap? = null,
)

private class AttachmentReadError(message: String) : Exception(message)

fun aionClaudeLightScheme(): ColorScheme = lightColorScheme(
    primary = Color(0xFF2563EB),
    onPrimary = Color(0xFFFFFFFF),
    primaryContainer = Color(0xFFDBEAFE),
    onPrimaryContainer = Color(0xFF1E3A8A),
    secondary = Color(0xFF0F172A),
    onSecondary = Color(0xFFFFFFFF),
    secondaryContainer = Color(0xFFF1F5F9),
    onSecondaryContainer = Color(0xFF0F172A),
    tertiary = Color(0xFF059669),
    onTertiary = Color(0xFFFFFFFF),
    tertiaryContainer = Color(0xFFECFDF5),
    onTertiaryContainer = Color(0xFF065F46),
    background = Color(0xFFF8FAFC),
    onBackground = Color(0xFF0F172A),
    surface = Color(0xFFFFFFFF),
    onSurface = Color(0xFF0F172A),
    surfaceVariant = Color(0xFFF1F5F9),
    onSurfaceVariant = Color(0xFF334155),
    surfaceContainerLowest = Color(0xFFFFFFFF),
    surfaceContainerLow = Color(0xFFF8FAFC),
    surfaceContainer = Color(0xFFF1F5F9),
    surfaceContainerHigh = Color(0xFFE2E8F0),
    surfaceContainerHighest = Color(0xFFCBD5E1),
    outline = Color(0xFFCBD5E1),
    outlineVariant = Color(0xFFE2E8F0),
    error = Color(0xFFDC2626),
    errorContainer = Color(0xFFFEF2F2),
    onErrorContainer = Color(0xFF991B1B)
)

fun aionClaudeDarkScheme(): ColorScheme = darkColorScheme(
    primary = Color(0xFF3B82F6),
    onPrimary = Color(0xFFFFFFFF),
    primaryContainer = Color(0xFF1E3A8A),
    onPrimaryContainer = Color(0xFFDBEAFE),
    secondary = Color(0xFFE2E8F0),
    onSecondary = Color(0xFF0F172A),
    secondaryContainer = Color(0xFF1E2433),
    onSecondaryContainer = Color(0xFFF1F5F9),
    tertiary = Color(0xFF10B981),
    onTertiary = Color(0xFF052E16),
    tertiaryContainer = Color(0xFF064E3B),
    onTertiaryContainer = Color(0xFFA7F3D0),
    background = Color(0xFF0F172A),
    onBackground = Color(0xFFF8FAFC),
    surface = Color(0xFF171B26),
    onSurface = Color(0xFFF8FAFC),
    surfaceVariant = Color(0xFF1E2433),
    onSurfaceVariant = Color(0xFF94A3B8),
    surfaceContainerLowest = Color(0xFF0B0F19),
    surfaceContainerLow = Color(0xFF131824),
    surfaceContainer = Color(0xFF171B26),
    surfaceContainerHigh = Color(0xFF1E2433),
    surfaceContainerHighest = Color(0xFF283044),
    outline = Color(0xFF334155),
    outlineVariant = Color(0xFF252D3D),
    error = Color(0xFFF87171),
    errorContainer = Color(0xFF3B1219),
    onErrorContainer = Color(0xFFFECACA)
)

private data class PresetAssistantCard(
    val title: String,
    val subtitle: String,
    val mode: String,
    val promptTemplate: String,
    val icon: ImageVector,
    val badgeColor: Color
)

private data class ToolCallRow(
    val name: String,
    val status: String
)

private data class TraceLineRow(
    val kind: String,
    val message: String
)

private sealed interface ChatTurnItem {
    val key: String
    data class ToolBatch(
        val id: String,
        val summaryTitle: String,
        val latestStatusLabel: String,
        val isToolBatch: Boolean,
        val toolRows: List<ToolCallRow>,
        val traceRows: List<TraceLineRow>
    ) : ChatTurnItem {
        override val key: String = "tools-$id"
    }
    data class UserTurn(val seq: Int, val text: String) : ChatTurnItem {
        override val key: String = "user-$seq"
    }
    data class MessageTurn(val seq: Int, val text: String, val lineCount: Int) : ChatTurnItem {
        override val key: String = "msg-$seq"
    }
    data class CoolifyReport(val seq: Int, val text: String) : ChatTurnItem {
        override val key: String = "coolify-$seq"
    }
    data class PreviewLink(val seq: Long, val repository: String, val path: String) : ChatTurnItem {
        override val key: String = "preview-link-$seq"
    }
    data class ThoughtTurn(val seq: Int, val text: String) : ChatTurnItem {
        override val key: String = "thought-$seq"
    }
    data class VerifyGroup(val id: String, val headline: String, val extraLines: List<String>) : ChatTurnItem {
        override val key: String = "verify-$id"
    }
    data class ErrorTurn(val seq: Int, val text: String) : ChatTurnItem {
        override val key: String = "err-$seq"
    }
}

private fun groupEventsIntoChatTurns(events: List<JSONObject>): List<ChatTurnItem> {
    val result = mutableListOf<ChatTurnItem>()
    val pendingTools = mutableListOf<JSONObject>()
    val pendingVerifies = mutableListOf<Pair<Int, String>>()

    fun flushTools() {
        if (pendingTools.isNotEmpty()) {
            val firstSeq = pendingTools.first().optInt("seq", result.size)
            val toolRows = mutableListOf<ToolCallRow>()
            val traceRows = mutableListOf<TraceLineRow>()
            for (ev in pendingTools) {
                val k = ev.optString("kind").lowercase()
                val m = ev.optString("message", "")
                if (k == "tool") {
                    val tName = m.substringBefore(":").trim()
                    val tRes = m.substringAfter(":", "done").trim()
                    toolRows.add(ToolCallRow(tName, tRes))
                } else {
                    traceRows.add(TraceLineRow(k.uppercase(), m))
                }
            }
            val toolCount = toolRows.size
            val summaryTitle = when {
                toolCount == 1 -> "Used ${toolRows.first().name}"
                toolCount > 1 -> {
                    val names = toolRows.map { it.name }.distinct().take(3)
                    "Used $toolCount tools (${names.joinToString(", ")})"
                }
                else -> "Session trace (${traceRows.size} steps)"
            }
            val latestEv = pendingTools.last()
            val latestKind = latestEv.optString("kind", "").lowercase()
            val latestMsg = latestEv.optString("message", "")
            val latestStatus = if (latestKind == "tool") {
                latestMsg.substringAfter(":", "done").trim().take(18)
            } else {
                "completed"
            }
            result.add(
                ChatTurnItem.ToolBatch(
                    id = "$firstSeq",
                    summaryTitle = summaryTitle,
                    latestStatusLabel = latestStatus,
                    isToolBatch = toolCount > 0,
                    toolRows = toolRows,
                    traceRows = traceRows
                )
            )
            pendingTools.clear()
        }
    }

    fun flushVerifies() {
        if (pendingVerifies.isNotEmpty()) {
            val firstSeq = pendingVerifies.first().first
            val lines = pendingVerifies.flatMap { it.second.lines() }.filter { it.isNotBlank() }
            result.add(
                ChatTurnItem.VerifyGroup(
                    id = "$firstSeq",
                    headline = lines.lastOrNull { it.contains("success", true) || it.contains("Tasks:", true) || it.contains("Verified", true) || it.contains("FAILED", true) }
                        ?: lines.firstOrNull()
                        ?: "Verification completed",
                    extraLines = lines
                )
            )
            pendingVerifies.clear()
        }
    }

    for (ev in events) {
        val kind = ev.optString("kind").lowercase()
        val seq = ev.optInt("seq", 0)
        val msg = ev.optString("message", "").trim()
        when (kind) {
            "tool", "status", "log", "thread" -> {
                flushVerifies()
                pendingTools.add(ev)
            }
            "verification" -> {
                flushTools()
                if (msg.isNotEmpty()) pendingVerifies.add(seq to msg)
            }
            "user" -> {
                flushTools()
                flushVerifies()
                if (msg.isNotEmpty()) result.add(ChatTurnItem.UserTurn(seq, msg))
            }
            "message" -> {
                flushTools()
                flushVerifies()
                if (msg.isNotEmpty()) {
                    result.add(ChatTurnItem.MessageTurn(seq, msg, msg.count { it == '\n' } + 1))
                }
            }
            "preview.link" -> {
                flushTools()
                flushVerifies()
                runCatching { JSONObject(msg) }.getOrNull()?.let { link ->
                    result.add(ChatTurnItem.PreviewLink(ev.optLong("seq"), link.optString("repository"), link.optString("path")))
                }
            }
            "coolify_report" -> {
                flushTools()
                flushVerifies()
                if (msg.isNotEmpty()) result.add(ChatTurnItem.CoolifyReport(seq, msg))
            }
            "thought", "reasoning" -> {
                flushTools()
                flushVerifies()
                if (msg.isNotEmpty()) {
                    result.add(ChatTurnItem.ThoughtTurn(seq, msg))
                }
            }
            "error" -> {
                flushTools()
                flushVerifies()
                if (msg.isNotEmpty()) result.add(ChatTurnItem.ErrorTurn(seq, msg))
            }
            "browser.request", "user.question", "question.cancelled" -> {
                flushTools()
                flushVerifies()
            }
            else -> {
                flushVerifies()
                pendingTools.add(ev)
            }
        }
    }
    flushTools()
    flushVerifies()
    return result
}

@Composable
fun AionClaudeSidebar(
    projects: List<JSONObject>,
    selectedProject: String,
    onSelectProject: (String) -> Unit,
    onNewProject: () -> Unit,
    onOpenTemplates: () -> Unit = {},
    onDeleteProject: (String) -> Unit = {},
    tasks: List<JSONObject>,
    selectedTask: String,
    isNewChatMode: Boolean,
    onNewChat: () -> Unit,
    onSelectTask: (String) -> Unit,
    showArchivedConversations: Boolean,
    onToggleArchivedConversations: () -> Unit,
    onArchiveConversation: (String) -> Unit,
    onDeleteConversation: (String) -> Unit,
    darkTheme: Boolean,
    onToggleTheme: () -> Unit,
    onOpenSettings: () -> Unit,
    modifier: Modifier = Modifier
) {
    val isOnline by com.tabletagent.local.runtime.NetworkMonitor.isOnline.collectAsState()
    Surface(
        color = MaterialTheme.colorScheme.surfaceVariant,
        modifier = modifier.fillMaxHeight().width(232.dp)
    ) {
        Column(
            modifier = Modifier.fillMaxSize().padding(horizontal = 10.dp, vertical = 10.dp)
        ) {
            // Brand Header (Claude Code UI + AionUI style)
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.fillMaxWidth().padding(horizontal = 4.dp, vertical = 2.dp)
            ) {
                Surface(
                    color = MaterialTheme.colorScheme.onSurface,
                    shape = RoundedCornerShape(9.dp),
                    modifier = Modifier.size(30.dp)
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            Icons.Default.AutoAwesome,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.surface,
                            modifier = Modifier.size(16.dp)
                        )
                    }
                }
                Spacer(Modifier.width(8.dp))
                Column(Modifier.weight(1f)) {
                    Text(
                        "OmniDev Tablet",
                        style = MaterialTheme.typography.titleSmall,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1
                    )
                    if (!isOnline) {
                        Text(
                            "✈️ Offline (Local SLM)",
                            style = MaterialTheme.typography.labelSmall,
                            color = Color(0xFFD97706),
                            fontWeight = FontWeight.Bold,
                            maxLines = 1
                        )
                    } else {
                        Text(
                            "Agentic AI Studio",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            maxLines = 1
                        )
                    }
                }
                IconButton(onClick = onOpenTemplates, modifier = Modifier.size(28.dp)) {
                    Icon(
                        Icons.Default.Bolt,
                        contentDescription = "Starter Templates",
                        modifier = Modifier.size(17.dp),
                        tint = MaterialTheme.colorScheme.primary
                    )
                }
                IconButton(onClick = onNewProject, modifier = Modifier.size(28.dp)) {
                    Icon(
                        Icons.Default.CreateNewFolder,
                        contentDescription = "New project",
                        modifier = Modifier.size(17.dp),
                        tint = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }
            Spacer(Modifier.height(8.dp))

            // "+ New Session / New Chat" primary dark button (like Claude Code UI & AionUI)
            Button(
                onClick = onNewChat,
                colors = ButtonDefaults.buttonColors(
                    containerColor = if (darkTheme) MaterialTheme.colorScheme.primary else Color(0xFF111827),
                    contentColor = Color.White
                ),
                shape = RoundedCornerShape(10.dp),
                contentPadding = PaddingValues(horizontal = 12.dp, vertical = 8.dp),
                modifier = Modifier.fillMaxWidth()
            ) {
                Icon(Icons.Default.Add, contentDescription = null, modifier = Modifier.size(16.dp))
                Spacer(Modifier.width(6.dp))
                Text("New Session", style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.weight(1f))
            }

            Spacer(Modifier.height(10.dp))

            // Projects Section (tightened spacing)
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.fillMaxWidth().padding(horizontal = 4.dp)
            ) {
                Text(
                    "Projects",
                    style = MaterialTheme.typography.labelSmall,
                    fontWeight = FontWeight.SemiBold,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.weight(1f)
                )
                Text(
                    "${projects.size}",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
            Spacer(Modifier.height(3.dp))

            var pendingDeleteProject by remember { mutableStateOf<String?>(null) }

            Column(Modifier.heightIn(max = 140.dp).verticalScroll(rememberScrollState())) {
                projects.forEach { proj ->
                    val name = proj.optString("name")
                    val isSelected = name == selectedProject
                    val bgMod = if (isSelected) {
                        Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(6.dp))
                            .background(MaterialTheme.colorScheme.surface)
                    } else {
                        Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(6.dp))
                    }
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = bgMod
                            .clickable { onSelectProject(name) }
                            .padding(start = 8.dp, end = 4.dp, top = 3.dp, bottom = 3.dp)
                    ) {
                        Icon(
                            if (isSelected) Icons.Default.Folder else Icons.Default.FolderOpen,
                            contentDescription = null,
                            modifier = Modifier.size(13.dp),
                            tint = if (isSelected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        Spacer(Modifier.width(6.dp))
                        Text(
                            name,
                            style = MaterialTheme.typography.labelMedium,
                            fontWeight = if (isSelected) FontWeight.Bold else FontWeight.Medium,
                            color = if (isSelected) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurfaceVariant,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f)
                        )
                        IconButton(
                            onClick = { pendingDeleteProject = name },
                            modifier = Modifier.size(22.dp)
                        ) {
                            Icon(
                                Icons.Default.DeleteOutline,
                                contentDescription = "Delete $name",
                                modifier = Modifier.size(13.dp),
                                tint = MaterialTheme.colorScheme.error.copy(alpha = if (isSelected) 0.85f else 0.5f)
                            )
                        }
                    }
                }
            }

            pendingDeleteProject?.let { targetProj ->
                AlertDialog(
                    onDismissRequest = { pendingDeleteProject = null },
                    icon = { Icon(Icons.Default.DeleteOutline, contentDescription = null, tint = MaterialTheme.colorScheme.error) },
                    title = { Text("Delete Project?") },
                    text = { Text("Delete \"$targetProj\" and all its local workspace files? This action cannot be undone.") },
                    confirmButton = {
                        Button(
                            onClick = {
                                pendingDeleteProject = null
                                onDeleteProject(targetProj)
                            },
                            colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error)
                        ) {
                            Text("Delete")
                        }
                    },
                    dismissButton = {
                        TextButton(onClick = { pendingDeleteProject = null }) { Text("Cancel") }
                    }
                )
            }

            Spacer(Modifier.height(10.dp))

            var pendingDeleteConversation by remember(selectedProject, showArchivedConversations) { mutableStateOf<JSONObject?>(null) }
            pendingDeleteConversation?.let { task ->
                AlertDialog(
                    onDismissRequest = { pendingDeleteConversation = null },
                    title = { Text("Delete conversation?") },
                    text = { Text("The conversation, its events and approvals will be permanently deleted.") },
                    confirmButton = {
                        TextButton(onClick = {
                            pendingDeleteConversation = null
                            onDeleteConversation(task.getString("id"))
                        }) { Text("Delete", color = MaterialTheme.colorScheme.error) }
                    },
                    dismissButton = { TextButton(onClick = { pendingDeleteConversation = null }) { Text("Cancel") } },
                )
            }
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.fillMaxWidth().padding(horizontal = 4.dp)
            ) {
                Text(
                    if (showArchivedConversations) "Archived" else "Conversations",
                    style = MaterialTheme.typography.labelSmall,
                    fontWeight = FontWeight.SemiBold,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.weight(1f)
                )
                if (tasks.isNotEmpty()) {
                    Text(
                        "${tasks.size}",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                IconButton(onClick = onToggleArchivedConversations, modifier = Modifier.size(40.dp), enabled = selectedProject.isNotBlank()) {
                    Icon(
                        if (showArchivedConversations) Icons.Default.ChatBubbleOutline else Icons.Default.Archive,
                        if (showArchivedConversations) "Show conversations" else "Show archived conversations",
                        modifier = Modifier.size(18.dp),
                    )
                }
            }
            Spacer(Modifier.height(3.dp))

            LazyColumn(
                modifier = Modifier.weight(1f).fillMaxWidth(),
                verticalArrangement = Arrangement.spacedBy(2.dp)
            ) {
                items(
                    items = tasks,
                    key = { it.optString("id") },
                    contentType = { "sidebar_task" }
                ) { task ->
                    val id = task.optString("id")
                    val isSelected = !isNewChatMode && id == selectedTask
                    val status = task.optString("status", "")
                    val agent = task.optString("agent", "codex")
                    val promptText = task.optString("prompt", "Session").replace("\n", " ").trim()
                    val rowMod = if (isSelected) {
                        Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(8.dp))
                            .background(MaterialTheme.colorScheme.surface)
                            .border(1.dp, MaterialTheme.colorScheme.outlineVariant, RoundedCornerShape(8.dp))
                    } else {
                        Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(8.dp))
                    }

                    val rowContent: @Composable () -> Unit = { Column(
                        modifier = rowMod
                            .clickable(enabled = !showArchivedConversations) { onSelectTask(id) }
                            .padding(horizontal = 8.dp, vertical = 5.dp)
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(
                                Icons.Default.ChatBubbleOutline,
                                contentDescription = null,
                                modifier = Modifier.size(13.dp),
                                tint = if (isSelected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant
                            )
                            Spacer(Modifier.width(6.dp))
                            Text(
                                promptText.ifEmpty { "Untitled task" },
                                style = MaterialTheme.typography.bodySmall,
                                fontWeight = if (isSelected) FontWeight.SemiBold else FontWeight.Normal,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.weight(1f)
                            )
                        }
                        Spacer(Modifier.height(2.dp))
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            val dotColor = when (status) {
                                "COMPLETED", "PLANNED" -> MaterialTheme.colorScheme.tertiary
                                "FAILED", "CANCELLED" -> MaterialTheme.colorScheme.error
                                "EXECUTING", "PLANNING", "VERIFYING" -> MaterialTheme.colorScheme.primary
                                else -> MaterialTheme.colorScheme.onSurfaceVariant
                            }
                            Box(
                                Modifier.size(6.dp).clip(CircleShape).background(dotColor)
                            )
                            Spacer(Modifier.width(5.dp))
                            Text(
                                "$agent · $status",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.weight(1f)
                            )
                            Text(
                                task.optString("mode", "build").uppercase(),
                                style = MaterialTheme.typography.labelSmall,
                                fontSize = 9.sp,
                                color = MaterialTheme.colorScheme.onSecondaryContainer,
                                modifier = Modifier
                                    .clip(RoundedCornerShape(4.dp))
                                    .background(MaterialTheme.colorScheme.secondaryContainer)
                                    .padding(horizontal = 5.dp, vertical = 1.dp)
                            )
                        }
                    } }
                    if (status in setOf("PLANNED", "COMPLETED", "NEEDS_VERIFICATION", "FAILED", "CANCELLED", "BLOCKED_SETUP", "INTERRUPTED")) {
                        ConversationSwipeRow(
                            archived = showArchivedConversations,
                            onArchive = { onArchiveConversation(id) },
                            onDelete = { pendingDeleteConversation = task },
                            content = rowContent,
                        )
                    } else rowContent()
                }
            }

            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant, modifier = Modifier.padding(vertical = 8.dp))

            // Footer: Settings + Dark/Light Mode Switch
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.fillMaxWidth()
            ) {
                Surface(
                    onClick = onOpenSettings,
                    color = Color.Transparent,
                    shape = RoundedCornerShape(10.dp),
                    modifier = Modifier.weight(1f)
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 8.dp)
                    ) {
                        Icon(
                            Icons.Default.Settings,
                            contentDescription = "Settings",
                            modifier = Modifier.size(17.dp),
                            tint = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        Spacer(Modifier.width(8.dp))
                        Text(
                            "Settings",
                            style = MaterialTheme.typography.bodySmall,
                            fontWeight = FontWeight.Medium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                }
                FilledTonalIconButton(
                    onClick = onToggleTheme,
                    modifier = Modifier.size(34.dp)
                ) {
                    Icon(
                        if (darkTheme) Icons.Default.LightMode else Icons.Default.DarkMode,
                        contentDescription = "Toggle theme",
                        modifier = Modifier.size(17.dp)
                    )
                }
            }
        }
    }
}

@Composable
fun ClaudeCodeTopBar(
    sidebarOpen: Boolean,
    onToggleSidebar: () -> Unit,
    showSplit: Boolean = true,
    compactTools: Boolean = false,
    shortWorkspace: Boolean = false,
    selectedProject: String,
    currentTask: JSONObject?,
    isNewChatMode: Boolean,
    online: Boolean,
    bridgePort: Int,
    workspaceView: Int,
    onSelectWorkspaceView: (Int) -> Unit,
    onOpenGit: () -> Unit,
    onOpenDevOps: () -> Unit = {},
    onOpenApprovals: () -> Unit = {},
    onOpenCoolify: () -> Unit = {},
    onOpenSkills: () -> Unit = {},
    onOpenMcp: () -> Unit = {},
    onOpenSlm: () -> Unit = {},
    onOpenImageGen: () -> Unit = {},
    apks: List<JSONObject> = emptyList(),
    downloadingApk: Boolean = false,
    onInstallApk: (String) -> Unit = {},
    onExportProject: () -> Unit = {},
    onViewMemory: () -> Unit = {},
    onUploadAttachment: (suspend (String, String) -> String?)? = null,
    onApplyCode: ((filename: String, code: String) -> Unit)? = null,
    liveStream: JSONObject? = null,
    onRetryLastPrompt: (() -> Unit)? = null,
    onOpenFileInWorkspace: ((String) -> Unit)? = null,
    onProceedPlan: (() -> Unit)? = null,
    onSendPrompt: ((String) -> Unit)? = null
) {
    Surface(
        color = MaterialTheme.colorScheme.surface,
        modifier = Modifier.fillMaxWidth()
    ) {
        Column {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = if (shortWorkspace) 4.dp else 10.dp)
            ) {
                IconButton(onClick = onToggleSidebar, modifier = Modifier.size(34.dp)) {
                    Icon(
                        if (sidebarOpen) Icons.Default.MenuOpen else Icons.Default.Menu,
                        contentDescription = "Toggle Sidebar",
                        modifier = Modifier.size(20.dp)
                    )
                }
                Spacer(Modifier.width(8.dp))
                IconButton(onClick = onOpenApprovals, enabled = online, modifier = Modifier.size(40.dp)) {
                    Icon(Icons.Default.Rule, "Pending approvals", modifier = Modifier.size(20.dp))
                }
                Column(Modifier.weight(1f)) {
                    val title = if (isNewChatMode || currentTask == null) {
                        "New Session"
                    } else {
                        currentTask.optString("prompt", "Session").replace("\n", " ").trim()
                    }
                    Text(
                        title,
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box(
                            Modifier.size(7.dp).clip(CircleShape).background(
                                if (online) MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.error
                            )
                        )
                        Spacer(Modifier.width(5.dp))
                        val sub = if (currentTask != null && !isNewChatMode) {
                            "${selectedProject.ifEmpty { "workspace" }} · ${currentTask.optString("agent", "codex")} · ${currentTask.optString("id").take(8)}"
                        } else {
                            "${selectedProject.ifEmpty { "workspace" }} · Embedded PRoot (:$bridgePort)"
                        }
                        Text(
                            sub,
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis
                        )
                    }
                }

                Spacer(Modifier.width(8.dp))

                // Compact Top-Right Controls: [ Single Cycling View Button (Chat ⇄ Split ⇄ Preview) | 📁 Files | 🌿 Git ]
                var viewMenuExpanded by remember { mutableStateOf(false) }
                val (currentViewLabel, currentViewIcon) = when (workspaceView) {
                    1 -> "Split" to Icons.Default.VerticalSplit
                    2 -> "Preview" to Icons.Default.Visibility
                    3 -> "Files" to Icons.Default.FolderOpen
                    4 -> "Settings" to Icons.Default.Settings
                    else -> "Chat" to Icons.Default.ChatBubbleOutline
                }

                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp)
                ) {
                    // Single compact cycling View Pill (Tap to cycle Chat -> Split -> Preview, or tap arrow for menu)
                    Box {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier
                                .clip(RoundedCornerShape(8.dp))
                                .background(MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.55f))
                                .border(1.dp, MaterialTheme.colorScheme.primary.copy(alpha = 0.3f), RoundedCornerShape(8.dp))
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                modifier = Modifier
                                    .clickable {
                                        val next = when (workspaceView) {
                                            0 -> if (showSplit) 1 else 2
                                            1 -> 2
                                            2 -> 0
                                            else -> 0
                                        }
                                        onSelectWorkspaceView(next)
                                    }
                                    .padding(start = 8.dp, end = 4.dp, top = 5.dp, bottom = 5.dp)
                            ) {
                                Icon(
                                    currentViewIcon,
                                    contentDescription = currentViewLabel,
                                    modifier = Modifier.size(13.dp),
                                    tint = MaterialTheme.colorScheme.primary
                                )
                                Spacer(Modifier.width(4.dp))
                                Text(
                                    currentViewLabel,
                                    style = MaterialTheme.typography.labelSmall,
                                    fontWeight = FontWeight.Bold,
                                    color = MaterialTheme.colorScheme.primary
                                )
                            }
                            Box(
                                contentAlignment = Alignment.Center,
                                modifier = Modifier
                                    .clickable { viewMenuExpanded = true }
                                    .padding(horizontal = 4.dp, vertical = 5.dp)
                            ) {
                                Icon(
                                    Icons.Default.ArrowDropDown,
                                    contentDescription = "Select view",
                                    modifier = Modifier.size(14.dp),
                                    tint = MaterialTheme.colorScheme.primary
                                )
                            }
                        }
                        DropdownMenu(
                            expanded = viewMenuExpanded,
                            onDismissRequest = { viewMenuExpanded = false }
                        ) {
                            listOf(
                                Triple(0, "Chat View", Icons.Default.ChatBubbleOutline),
                                Triple(1, "Split (Chat + Preview)", Icons.Default.VerticalSplit),
                                Triple(2, "Full Preview", Icons.Default.Visibility),
                                Triple(3, "Quick Files", Icons.Default.FolderOpen),
                                Triple(5, "Linux PTY Terminal", Icons.Default.Terminal),
                                Triple(6, "Visual UI Canvas", Icons.Default.DashboardCustomize)
                            ).filter { showSplit || it.first != 1 }.forEach { (idx, label, icon) ->
                                DropdownMenuItem(
                                    leadingIcon = { Icon(icon, null, Modifier.size(16.dp)) },
                                    text = { Text(label, style = MaterialTheme.typography.bodySmall) },
                                    onClick = {
                                        onSelectWorkspaceView(idx)
                                        viewMenuExpanded = false
                                    }
                                )
                            }
                            DropdownMenuItem(
                                leadingIcon = { Icon(Icons.Default.Bolt, null, Modifier.size(16.dp)) },
                                text = { Text("Dev Ops") },
                                onClick = { viewMenuExpanded = false; onOpenDevOps() }
                            )
                        }
                    }

                    if (compactTools && (selectedProject.isNotBlank() || apks.isNotEmpty())) {
                        var toolsOpen by remember { mutableStateOf(false) }
                        Box {
                            IconButton(onClick = { toolsOpen = true }) {
                                Icon(Icons.Default.MoreVert, "Workspace tools")
                            }
                            DropdownMenu(expanded = toolsOpen, onDismissRequest = { toolsOpen = false }) {
                                val actions = buildList<Pair<String, () -> Unit>> {
                                    if (selectedProject.isNotBlank()) {
                                        add("Git" to onOpenGit)
                                        add("Coolify" to onOpenCoolify)
                                        add("Skills" to onOpenSkills)
                                        add("MCP" to onOpenMcp)
                                        add("Offline SLM" to onOpenSlm)
                                        add("Generate image" to onOpenImageGen)
                                        add("Hermes Memory" to onViewMemory)
                                        add("Export .zip" to onExportProject)
                                    }
                                    if (apks.isNotEmpty() && !downloadingApk) {
                                        add("Install APK" to { onInstallApk(apks.first().optString("path")) })
                                    }
                                }
                                actions.forEach { (label, action) ->
                                    DropdownMenuItem(text = { Text(label) }, onClick = {
                                        toolsOpen = false
                                        action()
                                    })
                                }
                            }
                        }
                    } else if (!compactTools) {
                    // Compact Icon Button for Quick Files
                    Box(
                        contentAlignment = Alignment.Center,
                        modifier = Modifier
                            .size(28.dp)
                            .clip(RoundedCornerShape(7.dp))
                            .background(
                                if (workspaceView == 3) MaterialTheme.colorScheme.primaryContainer
                                else MaterialTheme.colorScheme.surfaceVariant
                            )
                            .clickable { onSelectWorkspaceView(if (workspaceView == 3) 0 else 3) }
                    ) {
                        Icon(
                            Icons.Default.FolderOpen,
                            contentDescription = "Files",
                            modifier = Modifier.size(14.dp),
                            tint = if (workspaceView == 3) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }

                    // Compact Icon Button for Linux PTY Terminal
                    Box(
                        contentAlignment = Alignment.Center,
                        modifier = Modifier
                            .size(28.dp)
                            .clip(RoundedCornerShape(7.dp))
                            .background(
                                if (workspaceView == 5) MaterialTheme.colorScheme.primaryContainer
                                else MaterialTheme.colorScheme.surfaceVariant
                            )
                            .clickable { onSelectWorkspaceView(if (workspaceView == 5) 0 else 5) }
                    ) {
                        Icon(
                            Icons.Default.Terminal,
                            contentDescription = "Terminal",
                            modifier = Modifier.size(14.dp),
                            tint = if (workspaceView == 5) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }

                    // Compact Icon Button for Git Review & Commit
                    if (selectedProject.isNotBlank()) {
                        Box(
                            contentAlignment = Alignment.Center,
                            modifier = Modifier
                                .size(28.dp)
                                .clip(RoundedCornerShape(7.dp))
                                .background(MaterialTheme.colorScheme.surfaceVariant)
                                .clickable { onOpenGit() }
                        ) {
                            Icon(
                                Icons.Default.Commit,
                                contentDescription = "Git",
                                modifier = Modifier.size(14.dp),
                                tint = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }

                        // Compact Icon Button for Coolify Deployments
                        Box(
                            contentAlignment = Alignment.Center,
                            modifier = Modifier
                                .size(28.dp)
                                .clip(RoundedCornerShape(7.dp))
                                .background(MaterialTheme.colorScheme.surfaceVariant)
                                .clickable { onOpenCoolify() }
                        ) {
                            Icon(
                                Icons.Default.RocketLaunch,
                                contentDescription = "Coolify",
                                modifier = Modifier.size(14.dp),
                                tint = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }

                        // Compact Icon Button for Agent Skills
                        Box(
                            contentAlignment = Alignment.Center,
                            modifier = Modifier
                                .size(28.dp)
                                .clip(RoundedCornerShape(7.dp))
                                .background(MaterialTheme.colorScheme.surfaceVariant)
                                .clickable { onOpenSkills() }
                        ) {
                            Icon(
                                Icons.Default.AutoAwesome,
                                contentDescription = "Skills",
                                modifier = Modifier.size(14.dp),
                                tint = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }

                        // Compact Icon Button for MCP Servers
                        Box(
                            contentAlignment = Alignment.Center,
                            modifier = Modifier
                                .size(28.dp)
                                .clip(RoundedCornerShape(7.dp))
                                .background(MaterialTheme.colorScheme.surfaceVariant)
                                .clickable { onOpenMcp() }
                        ) {
                            Icon(
                                Icons.Default.Hub,
                                contentDescription = "MCP",
                                modifier = Modifier.size(14.dp),
                                tint = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }

                        // Compact Icon Button for Offline SLM
                        Box(
                            contentAlignment = Alignment.Center,
                            modifier = Modifier
                                .size(28.dp)
                                .clip(RoundedCornerShape(7.dp))
                                .background(MaterialTheme.colorScheme.surfaceVariant)
                                .clickable { onOpenSlm() }
                        ) {
                            Icon(
                                Icons.Default.Memory,
                                contentDescription = "Offline SLM",
                                modifier = Modifier.size(14.dp),
                                tint = Color(0xFF10B981)
                            )
                        }

                        // Compact Icon Button for AI Image Generation
                        Box(
                            contentAlignment = Alignment.Center,
                            modifier = Modifier
                                .size(28.dp)
                                .clip(RoundedCornerShape(7.dp))
                                .background(MaterialTheme.colorScheme.surfaceVariant)
                                .clickable { onOpenImageGen() }
                        ) {
                            Icon(
                                Icons.Default.Image,
                                contentDescription = "Generate Image",
                                modifier = Modifier.size(14.dp),
                                tint = Color(0xFFEC4899)
                            )
                        }

                        // Hermes Episodic Memory Ledger Button
                        Box(
                            contentAlignment = Alignment.Center,
                            modifier = Modifier
                                .size(28.dp)
                                .clip(RoundedCornerShape(7.dp))
                                .background(MaterialTheme.colorScheme.surfaceVariant)
                                .clickable { onViewMemory() }
                        ) {
                            Icon(
                                Icons.Default.Psychology,
                                contentDescription = "Hermes Memory",
                                modifier = Modifier.size(15.dp),
                                tint = MaterialTheme.colorScheme.primary
                            )
                        }

                        // Export Project .zip Button
                        Box(
                            contentAlignment = Alignment.Center,
                            modifier = Modifier
                                .size(28.dp)
                                .clip(RoundedCornerShape(7.dp))
                                .background(MaterialTheme.colorScheme.surfaceVariant)
                                .clickable { onExportProject() }
                        ) {
                            Icon(
                                Icons.Default.Archive,
                                contentDescription = "Export .zip",
                                modifier = Modifier.size(14.dp),
                                tint = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                    }

                    // 1-Click Install APK button if APK detected in project
                    if (apks.isNotEmpty()) {
                        val firstApk = apks.first()
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier
                                .clip(RoundedCornerShape(7.dp))
                                .background(MaterialTheme.colorScheme.tertiaryContainer)
                                .clickable(enabled = !downloadingApk) { onInstallApk(firstApk.optString("path")) }
                                .padding(horizontal = 7.dp, vertical = 5.dp)
                        ) {
                            Icon(
                                Icons.Default.Android,
                                contentDescription = null,
                                modifier = Modifier.size(13.dp),
                                tint = MaterialTheme.colorScheme.tertiary
                            )
                            Spacer(Modifier.width(4.dp))
                            Text(
                                if (downloadingApk) "Downloading…" else "Install APK",
                                style = MaterialTheme.typography.labelSmall,
                                fontWeight = FontWeight.Bold,
                                color = MaterialTheme.colorScheme.onTertiaryContainer
                            )
                        }
                    }
                    }
                }
            }
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
        }
    }
}

private fun getFileNameFromUri(context: Context, uri: Uri): String {
    var result: String? = null
    if (uri.scheme == "content") {
        try {
            context.contentResolver.query(uri, null, null, null, null)?.use { cursor ->
                if (cursor.moveToFirst()) {
                    val idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    if (idx != -1) {
                        result = cursor.getString(idx)
                    }
                }
            }
        } catch (_: Exception) {}
    }
    if (result.isNullOrBlank()) {
        result = uri.lastPathSegment
    }
    return result ?: "attachment_${System.currentTimeMillis()}"
}

private fun readAttachment(context: Context, uri: Uri): ByteArray {
    val stream = context.contentResolver.openInputStream(uri) ?: throw AttachmentReadError("Cannot open file")
    return stream.use { input ->
        val output = java.io.ByteArrayOutputStream()
        val buffer = ByteArray(8192)
        var count = input.read(buffer)
        while (count != -1) {
            if (output.size() + count > MAX_CHAT_IMAGE_BYTES) throw AttachmentReadError("File exceeds 25 MB")
            output.write(buffer, 0, count)
            count = input.read(buffer)
        }
        output.toByteArray()
    }
}

@Composable
private fun AttachmentChipsRow(
    attachments: List<AttachmentItem>,
    imageInputSupported: Boolean?,
    onRetry: (AttachmentItem) -> Unit,
    onRemove: (AttachmentItem) -> Unit,
    modifier: Modifier = Modifier,
) {
    if (attachments.isEmpty()) return
    Column(modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(vertical = 4.dp),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            attachments.forEach { item ->
                val icon = when (item.type) {
                    "image" -> Icons.Default.Image
                    "video" -> Icons.Default.VideoLibrary
                    "document" -> Icons.Default.Description
                    else -> Icons.Default.FolderOpen
                }
                val error = item.upload as? AttachmentUpload.Failed
                Surface(
                    color = MaterialTheme.colorScheme.surfaceVariant,
                    shape = RoundedCornerShape(12.dp),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        modifier = Modifier.padding(start = 8.dp),
                    ) {
                        val thumbnail = item.thumbnail
                        if (thumbnail != null) {
                            Image(
                                bitmap = thumbnail.asImageBitmap(), contentDescription = null,
                                modifier = Modifier.size(34.dp).clip(RoundedCornerShape(6.dp)),
                                contentScale = ContentScale.Crop,
                            )
                        } else {
                            Icon(icon, contentDescription = null, modifier = Modifier.size(20.dp))
                        }
                        Column(Modifier.widthIn(max = 150.dp)) {
                            Text(item.name, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelMedium)
                            Text(
                                when (item.upload) {
                                    AttachmentUpload.Uploading -> "Uploading…"
                                    is AttachmentUpload.Ready -> if (item.source == null && item.type == "workspace") "Workspace file" else "Uploaded"
                                    is AttachmentUpload.Failed -> item.upload.message
                                },
                                style = MaterialTheme.typography.labelSmall,
                                color = if (error != null) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                        if (error != null) {
                            IconButton(onClick = { onRetry(item) }) {
                                Icon(Icons.Default.Refresh, contentDescription = "Retry upload for ${item.name}")
                            }
                        }
                        IconButton(onClick = { onRemove(item) }) {
                            Icon(Icons.Default.Close, contentDescription = "Remove ${item.name}", modifier = Modifier.size(18.dp))
                        }
                    }
                }
            }
        }
        if (attachments.any { it.type == "image" }) {
            val message = when (imageInputSupported) {
                null -> "This Bridge has not confirmed image input support. Update Bridge to send images to the agent."
                false -> "This agent receives the image as a file reference. Select Codex for image input."
                true -> null
            }
            if (message != null) Text(
                message,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(bottom = 4.dp),
            )
        }
    }
}

@Composable
private fun QuickAttachmentDialog(
    onDismiss: () -> Unit,
    onPickImage: () -> Unit,
    onPickVideo: () -> Unit,
    onPickDoc: () -> Unit,
    onPickWorkspace: () -> Unit
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(
                    Icons.Default.AttachFile,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.size(20.dp)
                )
                Spacer(Modifier.width(8.dp))
                Text("Attach Files & Media", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            }
        },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                Text(
                    "Select media or documents from tablet storage or choose a file from the workspace:",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                Spacer(Modifier.height(4.dp))

                // 1. Photos & Images
                Surface(
                    onClick = { onPickImage(); onDismiss() },
                    shape = RoundedCornerShape(12.dp),
                    color = MaterialTheme.colorScheme.surfaceVariant,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp)
                    ) {
                        Surface(
                            shape = CircleShape,
                            color = Color(0xFF3B82F6).copy(alpha = 0.15f),
                            modifier = Modifier.size(36.dp)
                        ) {
                            Box(contentAlignment = Alignment.Center) {
                                Icon(Icons.Default.Image, contentDescription = null, tint = Color(0xFF3B82F6), modifier = Modifier.size(20.dp))
                            }
                        }
                        Spacer(Modifier.width(12.dp))
                        Column {
                            Text("Photos & Images", style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.SemiBold)
                            Text("Select one or more images", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }

                // 2. Videos
                Surface(
                    onClick = { onPickVideo(); onDismiss() },
                    shape = RoundedCornerShape(12.dp),
                    color = MaterialTheme.colorScheme.surfaceVariant,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp)
                    ) {
                        Surface(
                            shape = CircleShape,
                            color = Color(0xFF8B5CF6).copy(alpha = 0.15f),
                            modifier = Modifier.size(36.dp)
                        ) {
                            Box(contentAlignment = Alignment.Center) {
                                Icon(Icons.Default.VideoLibrary, contentDescription = null, tint = Color(0xFF8B5CF6), modifier = Modifier.size(20.dp))
                            }
                        }
                        Spacer(Modifier.width(12.dp))
                        Column {
                            Text("Video Clips", style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.SemiBold)
                            Text("Screen recordings, UI bugs, animations (.mp4, .mkv)", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }

                // 3. Documents
                Surface(
                    onClick = { onPickDoc(); onDismiss() },
                    shape = RoundedCornerShape(12.dp),
                    color = MaterialTheme.colorScheme.surfaceVariant,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp)
                    ) {
                        Surface(
                            shape = CircleShape,
                            color = Color(0xFF10B981).copy(alpha = 0.15f),
                            modifier = Modifier.size(36.dp)
                        ) {
                            Box(contentAlignment = Alignment.Center) {
                                Icon(Icons.Default.Description, contentDescription = null, tint = Color(0xFF10B981), modifier = Modifier.size(20.dp))
                            }
                        }
                        Spacer(Modifier.width(12.dp))
                        Column {
                            Text("Documents & Files", style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.SemiBold)
                            Text("Specifications, logs, configs (.pdf, .txt, .json, .md)", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }

                // 4. Workspace File
                Surface(
                    onClick = { onPickWorkspace(); onDismiss() },
                    shape = RoundedCornerShape(12.dp),
                    color = MaterialTheme.colorScheme.surfaceVariant,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp)
                    ) {
                        Surface(
                            shape = CircleShape,
                            color = Color(0xFFF59E0B).copy(alpha = 0.15f),
                            modifier = Modifier.size(36.dp)
                        ) {
                            Box(contentAlignment = Alignment.Center) {
                                Icon(Icons.Default.FolderOpen, contentDescription = null, tint = Color(0xFFF59E0B), modifier = Modifier.size(20.dp))
                            }
                        }
                        Spacer(Modifier.width(12.dp))
                        Column {
                            Text("Project Workspace File", style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.SemiBold)
                            Text("Relative file path in current project workspace", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = onDismiss) { Text("Close") }
        }
    )
}

internal fun apkVersionLabel(apk: JSONObject): String {
    val parts = buildList {
        apk.optString("version_name", "").takeIf { !apk.isNull("version_name") && it.isNotBlank() }
            ?.let { add("Version $it") }
        apk.optLong("version_code", -1).takeIf { it >= 0 }?.let { add("Build $it") }
    }
    return parts.joinToString(" · ").ifEmpty { "APK version unavailable" }
}

@Composable
@OptIn(ExperimentalLayoutApi::class)
fun AionClaudeAgentPane(
    prompt: String,
    onPrompt: (String) -> Unit,
    mode: String,
    onMode: (String) -> Unit,
    agents: List<JSONObject>,
    selectedAgent: String,
    onSelectAgent: (String) -> Unit,
    selectedModel: String,
    onSelectModel: (String) -> Unit,
    cliAuthStatus: AllCliAuthStatus,
    isEmbeddedRuntime: Boolean,
    selectedProject: String,
    projects: List<JSONObject>,
    onSelectProject: (String) -> Unit,
    onCreateOrCloneProject: (name: String, gitUrl: String) -> Unit = { _, _ -> },
    onGroupLocalProjects: () -> Unit = {},
    onSignInGitHub: () -> Unit = {},
    onLoadGithubRepos: (suspend () -> List<GitHubRepoItem>)? = null,
    cloningProject: Boolean = false,
    onOpenSettings: () -> Unit,
    tasks: List<JSONObject>,
    selectedTask: String,
    isNewChatMode: Boolean,
    onNewChat: () -> Unit,
    events: List<JSONObject>,
    approvals: List<JSONObject>,
    onLoadFullHistory: (() -> Unit)? = null,
    canRun: Boolean,
    onCancel: () -> Unit,
    onApprove: (String) -> Unit,
    onDeny: (String) -> Unit,
    onCommitClick: () -> Unit,
    onPushClick: () -> Unit = {},
    gitStatus: JSONObject? = null,
    apks: List<JSONObject> = emptyList(),
    downloadingApk: Boolean = false,
    onInstallApk: (String) -> Unit = {},
    onExportProject: () -> Unit = {},
    onViewMemory: () -> Unit = {},
    onUploadAttachment: (suspend (String, String) -> String?)? = null,
    loadWorkspaceImage: suspend (String) -> ByteArray,
    onApplyCode: ((filename: String, code: String) -> Unit)? = null,
    liveStream: JSONObject? = null,
    onRetryLastPrompt: (() -> Unit)? = null,
    onOpenFileInWorkspace: ((String) -> Unit)? = null,
    onProceedPlan: (() -> Unit)? = null,
    onSharedPreview: (Long) -> Unit = {},
    onPreviewLink: (Long, String) -> Unit = { _, _ -> },
    onBrowserContinue: (Long) -> Unit = {},
    continuingBrowserRequest: Boolean = false,
    onAnswerQuestion: (Long, Int?, String?) -> Unit,
    answeringQuestion: Boolean,
    loadSkills: suspend (String) -> List<JSONObject>,
    onSendPrompt: suspend (String) -> Boolean,
    onOpenChatQueue: (String) -> Unit,
    onOpenCoolifyReport: () -> Unit = {}
) {
    val rawAgents = if (agents.isNotEmpty()) agents.map {
        Triple(it.optString("name"), it.optString("display_name"), it.optBoolean("available", true))
    } else listOf(
        Triple("codex", "Codex CLI", true),
        Triple("claude", "Claude Code", true),
        Triple("antigravity", "Antigravity CLI (agy)", true),
        Triple("slm", "Local SLM (Offline)", true)
    )

    val visibleAgents = rawAgents.filter { (name, _, avail) ->
        val signedIn = when (name) {
            "codex" -> cliAuthStatus.codex.signedIn
            "claude" -> cliAuthStatus.claude.signedIn
            "antigravity" -> cliAuthStatus.agy.signedIn
            "slm" -> true
            else -> false
        }
        avail && (!isEmbeddedRuntime || (cliAuthStatus.loaded && signedIn))
    }

    LaunchedEffect(visibleAgents, selectedAgent) {
        if (visibleAgents.isNotEmpty() && visibleAgents.none { it.first == selectedAgent }) {
            onSelectAgent(visibleAgents.first().first)
            onSelectModel("default")
        }
    }

    val isSelectedVisible = visibleAgents.any { it.first == selectedAgent }
    val currAgentObj = if (isSelectedVisible) agents.firstOrNull { it.optString("name") == selectedAgent } else null
    val models = currAgentObj?.optJSONArray("models")?.let { arr -> (0 until arr.length()).map { arr.getString(it) } } ?: listOf("default")
    val selectedAgentDisplay = visibleAgents.firstOrNull { it.first == selectedAgent }?.second ?: selectedAgent

    val context = LocalContext.current
    val composerFocus = remember { FocusRequester() }
    var editorValue by remember(selectedProject, selectedTask) { mutableStateOf(TextFieldValue(prompt, TextRange(prompt.length))) }
    val promptValue = editorValue.takeIf { it.text == prompt } ?: TextFieldValue(prompt, TextRange(prompt.length))
    val insertSkill: (String) -> Unit = { command ->
        val draft = "$command "
        editorValue = TextFieldValue(draft, TextRange(draft.length))
        onPrompt(draft)
        composerFocus.requestFocus()
    }
    val attachmentDrafts = remember { mutableMapOf<Pair<String, String>, MutableState<List<AttachmentItem>>>() }
    var attachments by attachmentDrafts.getOrPut(selectedProject to selectedTask) { mutableStateOf(emptyList()) }
    var sendingPrompt by remember(selectedProject, selectedTask) { mutableStateOf(false) }
    val imageInputSupported = agents.firstOrNull { it.optString("name") == selectedAgent }
        ?.opt("supports_image_input") as? Boolean
    val readyPrompt = remember(prompt, attachments) {
        attachmentPrompt(prompt, attachments.map { it.type to it.upload })
    }
    val sendEnabled = canRun && !sendingPrompt && !readyPrompt.isNullOrBlank() && isSelectedVisible
    val updatePromptEditor: (TextFieldValue) -> Unit = { value ->
        editorValue = value
        if (value.text != prompt) onPrompt(value.text)
    }
    var showQuickAttachDialog by remember { mutableStateOf(false) }
    var showWorkspaceFileDialog by remember { mutableStateOf(false) }
    var modelMenuExpanded by remember { mutableStateOf(false) }
    var projectMenuExpanded by remember { mutableStateOf(false) }
    var agentMenuExpanded by remember { mutableStateOf(false) }
    var applyCodeData by remember { mutableStateOf<Pair<String, String>?>(null) }
    val scope = rememberCoroutineScope()

    fun updateAttachment(id: String, update: (AttachmentItem) -> AttachmentItem) {
        attachments = attachments.map { if (it.id == id) update(it) else it }
    }

    suspend fun uploadPickedAttachment(item: AttachmentItem) {
        val source = item.source ?: return
        if (attachments.none { it.id == item.id }) return
        updateAttachment(item.id) { it.copy(upload = AttachmentUpload.Uploading) }
        try {
            val bytes = withContext(Dispatchers.IO) {
                when (source) {
                    is AttachmentSource.PickedFile -> readAttachment(context, source.uri)
                }.also {
                    if (it.isEmpty()) throw AttachmentReadError("File is empty")
                    if (it.size > MAX_CHAT_IMAGE_BYTES) throw AttachmentReadError("File exceeds 25 MB")
                }
            }
            if (item.type == "image" && item.thumbnail == null) {
                val thumbnail = withContext(Dispatchers.Default) {
                    runCatching { decodeChatImage(bytes, maxSide = 128) }.getOrNull()
                }
                updateAttachment(item.id) { it.copy(thumbnail = thumbnail) }
            }
            if (attachments.none { it.id == item.id }) return
            val base64 = withContext(Dispatchers.Default) {
                android.util.Base64.encodeToString(bytes, android.util.Base64.NO_WRAP)
            }
            val uploadName = "${item.id}-${item.name.takeLast(180)}"
            val path = checkNotNull(onUploadAttachment?.invoke(uploadName, base64))
            updateAttachment(item.id) { it.copy(upload = AttachmentUpload.Ready(path), source = null) }
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            val message = (e as? AttachmentReadError)?.message ?: "Upload failed"
            updateAttachment(item.id) { it.copy(upload = AttachmentUpload.Failed(message)) }
        }
    }

    fun uploadAttachment(item: AttachmentItem) {
        scope.launch { uploadPickedAttachment(item) }
    }

    fun attachPickedFiles(uris: List<Uri>, type: String) {
        if (uris.isEmpty()) return
        val items = uris.map { uri ->
            val name = runCatching { getFileNameFromUri(context, uri) }.getOrDefault("Attachment")
            val mime = runCatching { context.contentResolver.getType(uri) }.getOrNull()
            AttachmentItem(
                name = name,
                type = if (mime?.startsWith("image/") == true) "image" else type,
                upload = AttachmentUpload.Uploading,
                source = AttachmentSource.PickedFile(uri),
            )
        }
        attachments = attachments + items
        scope.launch {
            for (item in items) uploadPickedAttachment(item)
        }
    }

    val imagePicker = rememberLauncherForActivityResult(ActivityResultContracts.GetMultipleContents()) { uris ->
        attachPickedFiles(uris, "image")
    }

    val videoPicker = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri: Uri? ->
        uri?.let { attachPickedFiles(listOf(it), "video") }
    }

    val docPicker = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri: Uri? ->
        uri?.let { attachPickedFiles(listOf(it), "document") }
    }

    val speechLauncher = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { res ->
        if (res.resultCode == Activity.RESULT_OK) {
            val matches = res.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)
            if (!matches.isNullOrEmpty()) {
                val spoken = matches[0].trim()
                if (spoken.isNotBlank()) {
                    onPrompt(if (prompt.isBlank()) spoken else "$prompt $spoken")
                }
            }
        }
    }

    val onVoiceInput = {
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, Locale.getDefault())
            putExtra(RecognizerIntent.EXTRA_PROMPT, "Speak your prompt for OmniDev...")
        }
        try {
            speechLauncher.launch(intent)
        } catch (_: Exception) {
            Toast.makeText(context, "Voice recognition not available on device", Toast.LENGTH_SHORT).show()
        }
    }

    val doSendWithAttachments = {
        val finalPrompt = readyPrompt
        if (sendEnabled && !sendingPrompt && !finalPrompt.isNullOrBlank()) {
            val submitted = attachments
            sendingPrompt = true
            scope.launch {
                try {
                    if (onSendPrompt(finalPrompt)) {
                        val sentIds = submitted.mapTo(mutableSetOf()) { it.id }
                        attachments = attachments.filterNot { it.id in sentIds }
                    }
                } finally {
                    sendingPrompt = false
                }
            }
        }
    }
    val composerKeys = Modifier.onPreviewKeyEvent { event ->
        if ((event.key != Key.Enter && event.key != Key.NumPadEnter) ||
            event.isCtrlPressed || event.isAltPressed || event.isMetaPressed || promptValue.composition != null
        ) {
            return@onPreviewKeyEvent false
        }
        if (event.type == KeyEventType.KeyDown && event.nativeKeyEvent.repeatCount == 0) {
            if (event.isShiftPressed) {
                val selection = promptValue.selection
                val multiline = promptValue.text.replaceRange(selection.min, selection.max, "\n")
                updatePromptEditor(TextFieldValue(multiline, TextRange(selection.min + 1)))
            } else {
                doSendWithAttachments()
            }
        }
        true
    }
    val composerKeyboard = KeyboardOptions(imeAction = ImeAction.Send)
    val composerActions = KeyboardActions(onSend = { doSendWithAttachments() })

    if (showQuickAttachDialog) {
        QuickAttachmentDialog(
            onDismiss = { showQuickAttachDialog = false },
            onPickImage = { imagePicker.launch("image/*") },
            onPickVideo = { videoPicker.launch("video/*") },
            onPickDoc = { docPicker.launch("*/*") },
            onPickWorkspace = { showWorkspaceFileDialog = true }
        )
    }

    if (showWorkspaceFileDialog) {
        var tempPath by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { showWorkspaceFileDialog = false },
            title = { Text("Attach Workspace File") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("File contents will be added to the agent context.", style = MaterialTheme.typography.bodySmall)
                    OutlinedTextField(
                        value = tempPath,
                        onValueChange = { tempPath = it },
                        label = { Text("Workspace relative path") },
                        placeholder = { Text("package.json or src/App.tsx") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        modifier = Modifier.horizontalScroll(rememberScrollState())
                    ) {
                        listOf("package.json", "README.md", "src/App.tsx", "src/index.ts").forEach { quickFile ->
                            Surface(
                                onClick = {
                                    attachments = attachments + AttachmentItem(name = quickFile.substringAfterLast('/'), type = "workspace", upload = AttachmentUpload.Ready(quickFile))
                                    showWorkspaceFileDialog = false
                                },
                                shape = RoundedCornerShape(8.dp),
                                color = MaterialTheme.colorScheme.surfaceVariant,
                                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)
                            ) {
                                Text(
                                    quickFile,
                                    style = MaterialTheme.typography.labelSmall,
                                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                                    color = MaterialTheme.colorScheme.primary
                                )
                            }
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    val p = tempPath.trim()
                    if (p.isNotBlank()) {
                        attachments = attachments + AttachmentItem(name = p.substringAfterLast('/'), type = "workspace", upload = AttachmentUpload.Ready(p))
                    }
                    showWorkspaceFileDialog = false
                }) { Text("Confirm Attachment") }
            },
            dismissButton = {
                TextButton(onClick = { showWorkspaceFileDialog = false }) { Text("Cancel") }
            }
        )
    }

    applyCodeData?.let { (filename, code) ->
        ApplyToFileConfirmDialog(
            initialFilename = filename,
            code = code,
            onDismiss = { applyCodeData = null },
            onConfirm = { targetPath ->
                onApplyCode?.invoke(targetPath, code)
                applyCodeData = null
            }
        )
    }

    val currentTask = tasks.firstOrNull { it.optString("id") == selectedTask }
    val queuedCount = currentTask?.optInt("queued_count") ?: 0

    if (isNewChatMode || selectedTask.isBlank() || currentTask == null) {
        // =========================================================================
        // STATE A: AionUI "Hi, what's your plan for today?" Home Composer View
        // =========================================================================
        val presets = remember {
            listOf(
                PresetAssistantCard("Feature Builder", "Scaffold new components, pages & routes", "build", "Build a feature that ", Icons.Default.Bolt, Color(0xFFF97316)),
                PresetAssistantCard("Fix & Debug", "Diagnose and repair build or runtime errors", "build", "Fix the following issue or error: ", Icons.Default.Build, Color(0xFFEF4444)),
                PresetAssistantCard("UI & UX Polish", "Improve styling, layout & responsiveness", "build", "Polish the user interface, styling, and tablet responsiveness for ", Icons.Default.Palette, Color(0xFF8B5CF6)),
                PresetAssistantCard("Architecture Plan", "Read-only implementation plan & test strategy", "plan", "Review and refactor code structure for ", Icons.Default.Map, Color(0xFF3B82F6)),
                PresetAssistantCard("Security Audit", "Inspect workspace for vulnerabilities & secrets", "plan", "Audit workspace for security vulnerabilities and misconfigurations in ", Icons.Default.Security, Color(0xFF10B981)),
                PresetAssistantCard("Verify & Run Tests", "Execute npm build/test and report evidence", "build", "Run test suites and verify build output with evidence", Icons.Default.Verified, Color(0xFF06B6D4))
            )
        }

        Box(
            modifier = Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background),
            contentAlignment = Alignment.TopCenter
        ) {
            Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                modifier = Modifier
                    .widthIn(max = 680.dp)
                    .fillMaxWidth()
                    .verticalScroll(rememberScrollState())
                    .padding(horizontal = 20.dp, vertical = 28.dp)
            ) {
                Text(
                    "Hi, what's your plan for today?",
                    style = MaterialTheme.typography.headlineSmall,
                    fontWeight = FontWeight.Bold,
                    color = MaterialTheme.colorScheme.onBackground,
                    textAlign = TextAlign.Center
                )

                Spacer(Modifier.height(14.dp))

                // AionUI Segmented Agent Pill Bar
                Surface(
                    color = MaterialTheme.colorScheme.surfaceVariant,
                    shape = RoundedCornerShape(50),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier.padding(4.dp).horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(4.dp)
                    ) {
                        if (visibleAgents.isEmpty()) {
                            val label = if (isEmbeddedRuntime && !cliAuthStatus.loaded) {
                                "Checking signed-in agents..."
                            } else {
                                "No signed-in agent — Sign in via Settings"
                            }
                            Surface(
                                onClick = onOpenSettings,
                                color = MaterialTheme.colorScheme.surface,
                                shape = RoundedCornerShape(50)
                            ) {
                                Text(
                                    label,
                                    style = MaterialTheme.typography.labelMedium,
                                    modifier = Modifier.padding(horizontal = 14.dp, vertical = 7.dp)
                                )
                            }
                        } else {
                            visibleAgents.forEach { (name, label, _) ->
                                val selected = name == selectedAgent
                                val badgeColor = when (name) {
                                    "codex" -> Color(0xFF10B981)
                                    "antigravity" -> Color(0xFF3B82F6)
                                    "claude" -> Color(0xFFD97706)
                                    else -> MaterialTheme.colorScheme.primary
                                }
                                Surface(
                                    onClick = {
                                        onSelectAgent(name)
                                        onSelectModel("default")
                                    },
                                    color = if (selected) MaterialTheme.colorScheme.surface else Color.Transparent,
                                    shape = RoundedCornerShape(50),
                                    shadowElevation = if (selected) 2.dp else 0.dp
                                ) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 7.dp)
                                    ) {
                                        Box(
                                            Modifier.size(8.dp).clip(CircleShape).background(badgeColor)
                                        )
                                        Spacer(Modifier.width(7.dp))
                                        Text(
                                            label,
                                            style = MaterialTheme.typography.labelLarge,
                                            fontWeight = if (selected) FontWeight.Bold else FontWeight.Medium,
                                            color = if (selected) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurfaceVariant
                                        )
                                    }
                                }
                            }
                        }
                    }
                }

                Spacer(Modifier.height(14.dp))

                // =========================================================================
                // Codex / ChatGPT Agent Workspace Selector Card (Local | GitHub Repos | Clone URL)
                // =========================================================================
                val context = androidx.compose.ui.platform.LocalContext.current
                var workspacePickerTab by rememberSaveable { mutableIntStateOf(0) }
                var workspacePickerExpanded by rememberSaveable { mutableStateOf(true) }
                var userRepos by remember { mutableStateOf<List<GitHubRepoItem>>(emptyList()) }
                var loadingRepos by remember { mutableStateOf(false) }
                var repoError by remember { mutableStateOf("") }
                var repoSearch by rememberSaveable { mutableStateOf("") }
                var cloneUrlEntry by rememberSaveable { mutableStateOf("") }
                var cloneFolderEntry by rememberSaveable { mutableStateOf("") }

                LaunchedEffect(workspacePickerTab, cliAuthStatus.github.signedIn) {
                    if (workspacePickerTab == 1 && cliAuthStatus.github.signedIn && onLoadGithubRepos != null) {
                        loadingRepos = true
                        repoError = ""
                        runCatching { onLoadGithubRepos() }
                            .onSuccess { userRepos = it }
                            .onFailure { repoError = it.message ?: "Failed to load GitHub repositories" }
                        loadingRepos = false
                    } else if (workspacePickerTab == 1) {
                        loadingRepos = false
                        repoError = ""
                    }
                }

                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(16.dp))
                        .background(MaterialTheme.colorScheme.surface)
                        .border(1.dp, MaterialTheme.colorScheme.outlineVariant, RoundedCornerShape(16.dp))
                        .padding(12.dp)
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Icon(
                            Icons.Default.FolderSpecial,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.size(18.dp)
                        )
                        Spacer(Modifier.width(8.dp))
                        Column(Modifier.weight(1f)) {
                            Text(
                                "Choose a project or GitHub repository",
                                style = MaterialTheme.typography.labelLarge,
                                fontWeight = FontWeight.Bold
                            )
                            Text(
                                if (selectedProject.isNotBlank()) "Active workspace: $selectedProject"
                                else "Select a local workspace or clone from GitHub to start coding",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }

                        // 3 Mode Pills: [ Local | GitHub Repos | Clone URL ]
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(4.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            listOf(
                                Triple(0, "Local (${projects.size})", Icons.Default.Folder),
                                Triple(1, "GitHub Repos", Icons.Default.CloudDownload),
                                Triple(2, "Clone URL / New", Icons.Default.Link)
                            ).forEach { (idx, label, icon) ->
                                val active = workspacePickerTab == idx && workspacePickerExpanded
                                Row(
                                    verticalAlignment = Alignment.CenterVertically,
                                    modifier = Modifier
                                        .clip(RoundedCornerShape(8.dp))
                                        .background(
                                            if (active) MaterialTheme.colorScheme.primaryContainer
                                            else MaterialTheme.colorScheme.surfaceVariant
                                        )
                                        .clickable {
                                            if (workspacePickerTab == idx) {
                                                workspacePickerExpanded = !workspacePickerExpanded
                                            } else {
                                                workspacePickerTab = idx
                                                workspacePickerExpanded = true
                                            }
                                        }
                                        .padding(horizontal = 8.dp, vertical = 5.dp)
                                ) {
                                    Icon(
                                        icon,
                                        contentDescription = null,
                                        modifier = Modifier.size(13.dp),
                                        tint = if (active) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant
                                    )
                                    Spacer(Modifier.width(4.dp))
                                    Text(
                                        label,
                                        style = MaterialTheme.typography.labelSmall,
                                        fontWeight = if (active) FontWeight.Bold else FontWeight.Medium,
                                        color = if (active) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant
                                    )
                                }
                            }
                        }
                    }

                    if (workspacePickerExpanded) {
                        Spacer(Modifier.height(10.dp))
                        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                        Spacer(Modifier.height(10.dp))

                        when (workspacePickerTab) {
                            0 -> {
                                // Tab 0: Local Projects Grid + Quick New Folder
                                Row(
                                    modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    projects.forEach { proj ->
                                        val name = proj.optString("name")
                                        val isSelected = name == selectedProject
                                        val hasGit = proj.optBoolean("git", false)
                                        Row(
                                            verticalAlignment = Alignment.CenterVertically,
                                            modifier = Modifier
                                                .clip(RoundedCornerShape(10.dp))
                                                .background(
                                                    if (isSelected) MaterialTheme.colorScheme.primaryContainer
                                                    else MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.7f)
                                                )
                                                .border(
                                                    1.dp,
                                                    if (isSelected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outlineVariant,
                                                    RoundedCornerShape(10.dp)
                                                )
                                                .clickable { onSelectProject(name) }
                                                .padding(horizontal = 12.dp, vertical = 8.dp)
                                        ) {
                                            Icon(
                                                if (isSelected) Icons.Default.CheckCircle else Icons.Default.Folder,
                                                contentDescription = null,
                                                tint = if (isSelected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                                                modifier = Modifier.size(15.dp)
                                            )
                                            Spacer(Modifier.width(6.dp))
                                            Text(
                                                name,
                                                style = MaterialTheme.typography.labelMedium,
                                                fontWeight = if (isSelected) FontWeight.Bold else FontWeight.Medium,
                                                color = if (isSelected) MaterialTheme.colorScheme.onPrimaryContainer else MaterialTheme.colorScheme.onSurface
                                            )
                                            if (hasGit) {
                                                Spacer(Modifier.width(5.dp))
                                                Text(
                                                    "git",
                                                    style = MaterialTheme.typography.labelSmall,
                                                    fontSize = 9.sp,
                                                    color = MaterialTheme.colorScheme.tertiary,
                                                    modifier = Modifier
                                                        .clip(RoundedCornerShape(4.dp))
                                                        .background(MaterialTheme.colorScheme.tertiaryContainer)
                                                        .padding(horizontal = 4.dp, vertical = 1.dp)
                                                )
                                            }
                                        }
                                    }

                                    // Button to switch to Clone URL / New Project
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        modifier = Modifier
                                            .clip(RoundedCornerShape(10.dp))
                                            .border(1.dp, MaterialTheme.colorScheme.outline, RoundedCornerShape(10.dp))
                                            .clickable { workspacePickerTab = 2 }
                                            .padding(horizontal = 10.dp, vertical = 8.dp)
                                    ) {
                                        Icon(Icons.Default.Add, null, modifier = Modifier.size(14.dp), tint = MaterialTheme.colorScheme.primary)
                                        Spacer(Modifier.width(4.dp))
                                        Text("New / Clone", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.primary)
                                    }
                                }
                                if (projects.count { it.optBoolean("git") } >= 2) {
                                    TextButton(onClick = onGroupLocalProjects) { Text("Group existing Git projects") }
                                }
                            }

                            1 -> {
                                // Tab 1: GitHub User Repositories (like ChatGPT Codex repo selector)
                                if (!cliAuthStatus.github.signedIn) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .clip(RoundedCornerShape(10.dp))
                                            .background(MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.6f))
                                            .padding(12.dp)
                                    ) {
                                        Icon(Icons.Default.AccountCircle, null, tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(22.dp))
                                        Spacer(Modifier.width(10.dp))
                                        Column(Modifier.weight(1f)) {
                                            Text("Connect your GitHub Account", style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold)
                                            Text("Sign in once via GitHub Device OAuth to browse and clone your public & private repositories directly.", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                        }
                                        Spacer(Modifier.width(8.dp))
                                        Button(
                                            onClick = onSignInGitHub,
                                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
                                            modifier = Modifier.height(32.dp)
                                        ) {
                                            Icon(Icons.Default.Login, null, modifier = Modifier.size(14.dp))
                                            Spacer(Modifier.width(5.dp))
                                            Text("Sign in to GitHub", style = MaterialTheme.typography.labelSmall)
                                        }
                                    }
                                } else {
                                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                            Box(
                                                contentAlignment = Alignment.CenterStart,
                                                modifier = Modifier
                                                    .weight(1f)
                                                    .height(32.dp)
                                                    .clip(RoundedCornerShape(8.dp))
                                                    .background(MaterialTheme.colorScheme.surfaceVariant)
                                                    .padding(horizontal = 10.dp)
                                            ) {
                                                if (repoSearch.isEmpty()) {
                                                    Text("Search your GitHub repositories (${cliAuthStatus.github.label})…", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                                }
                                                BasicTextField(
                                                    value = repoSearch,
                                                    onValueChange = { repoSearch = it },
                                                    singleLine = true,
                                                    textStyle = MaterialTheme.typography.bodySmall.copy(color = MaterialTheme.colorScheme.onSurface),
                                                    cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
                                                    modifier = Modifier.fillMaxWidth()
                                                )
                                            }
                                            if (loadingRepos || cloningProject) {
                                                CircularProgressIndicator(modifier = Modifier.size(18.dp), strokeWidth = 2.dp)
                                            }
                                        }

                                        if (repoError.isNotBlank()) {
                                            Text(repoError, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.error)
                                        }

                                        val filteredRepos = remember(userRepos, repoSearch) {
                                            if (repoSearch.isBlank()) userRepos
                                            else userRepos.filter {
                                                it.fullName.contains(repoSearch, ignoreCase = true) ||
                                                    it.description.contains(repoSearch, ignoreCase = true)
                                            }
                                        }

                                        if (!loadingRepos && filteredRepos.isEmpty()) {
                                            Text("No matching repositories found.", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                        } else {
                                            Column(
                                                modifier = Modifier.fillMaxWidth().heightIn(max = 170.dp).verticalScroll(rememberScrollState()),
                                                verticalArrangement = Arrangement.spacedBy(4.dp)
                                            ) {
                                                filteredRepos.forEach { repo ->
                                                    val alreadyLocal = projects.any { it.optString("name").equals(repo.name, ignoreCase = true) }
                                                    Row(
                                                        verticalAlignment = Alignment.CenterVertically,
                                                        modifier = Modifier
                                                            .fillMaxWidth()
                                                            .clip(RoundedCornerShape(8.dp))
                                                            .background(MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.55f))
                                                            .clickable(enabled = !cloningProject) {
                                                                if (alreadyLocal) {
                                                                    onSelectProject(repo.name)
                                                                } else {
                                                                    val safeName = repo.name.replace(Regex("[^a-zA-Z0-9._-]"), "_")
                                                                    onCreateOrCloneProject(safeName, repo.cloneUrl)
                                                                }
                                                            }
                                                            .padding(horizontal = 10.dp, vertical = 6.dp)
                                                    ) {
                                                        Icon(
                                                            if (repo.isPrivate) Icons.Default.Lock else Icons.Default.Public,
                                                            contentDescription = null,
                                                            tint = if (repo.isPrivate) MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.primary,
                                                            modifier = Modifier.size(14.dp)
                                                        )
                                                        Spacer(Modifier.width(8.dp))
                                                        Column(Modifier.weight(1f)) {
                                                            Row(verticalAlignment = Alignment.CenterVertically) {
                                                                Text(repo.fullName, style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                                                Spacer(Modifier.width(6.dp))
                                                                Text(
                                                                    if (repo.isPrivate) "PRIVATE" else "PUBLIC",
                                                                    style = MaterialTheme.typography.labelSmall,
                                                                    fontSize = 9.sp,
                                                                    color = if (repo.isPrivate) MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.onSurfaceVariant
                                                                )
                                                            }
                                                            if (repo.description.isNotBlank()) {
                                                                Text(repo.description, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                                            }
                                                        }
                                                        Spacer(Modifier.width(8.dp))
                                                        Text(
                                                            if (alreadyLocal) "Open Local" else if (cloningProject) "Cloning…" else "Clone & Open",
                                                            style = MaterialTheme.typography.labelSmall,
                                                            fontWeight = FontWeight.Bold,
                                                            color = if (alreadyLocal) MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.primary
                                                        )
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }

                            2 -> {
                                // Tab 2: Clone from any GitHub HTTPS URL or Create Empty Local Project
                                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                                        modifier = Modifier.fillMaxWidth()
                                    ) {
                                        // GitHub URL box
                                        Box(
                                            contentAlignment = Alignment.CenterStart,
                                            modifier = Modifier
                                                .weight(1.4f)
                                                .height(34.dp)
                                                .clip(RoundedCornerShape(8.dp))
                                                .background(MaterialTheme.colorScheme.surfaceVariant)
                                                .border(1.dp, MaterialTheme.colorScheme.outlineVariant, RoundedCornerShape(8.dp))
                                                .padding(horizontal = 10.dp)
                                        ) {
                                            if (cloneUrlEntry.isEmpty()) {
                                                Text(
                                                    "https://github.com/owner/repo.git (or leave blank for new project)",
                                                    style = MaterialTheme.typography.labelSmall,
                                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                                    maxLines = 1,
                                                    overflow = TextOverflow.Ellipsis
                                                )
                                            }
                                            BasicTextField(
                                                value = cloneUrlEntry,
                                                onValueChange = { url ->
                                                    cloneUrlEntry = url
                                                    val derived = url.trim().removeSuffix("/").removeSuffix(".git").substringAfterLast('/')
                                                    if (derived.isNotBlank() && !derived.contains("github.com")) {
                                                        cloneFolderEntry = derived.replace(Regex("[^a-zA-Z0-9._-]"), "_")
                                                    }
                                                },
                                                singleLine = true,
                                                textStyle = MaterialTheme.typography.bodySmall.copy(color = MaterialTheme.colorScheme.onSurface),
                                                cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
                                                modifier = Modifier.fillMaxWidth()
                                            )
                                        }

                                        // Folder name box
                                        Box(
                                            contentAlignment = Alignment.CenterStart,
                                            modifier = Modifier
                                                .weight(0.75f)
                                                .height(34.dp)
                                                .clip(RoundedCornerShape(8.dp))
                                                .background(MaterialTheme.colorScheme.surfaceVariant)
                                                .border(1.dp, MaterialTheme.colorScheme.outlineVariant, RoundedCornerShape(8.dp))
                                                .padding(horizontal = 10.dp)
                                        ) {
                                            if (cloneFolderEntry.isEmpty()) {
                                                Text("Folder name", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1)
                                            }
                                            BasicTextField(
                                                value = cloneFolderEntry,
                                                onValueChange = { cloneFolderEntry = it },
                                                singleLine = true,
                                                textStyle = MaterialTheme.typography.bodySmall.copy(color = MaterialTheme.colorScheme.onSurface),
                                                cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
                                                modifier = Modifier.fillMaxWidth()
                                            )
                                        }

                                        Button(
                                            onClick = {
                                                val targetName = cloneFolderEntry.trim()
                                                val targetUrl = cloneUrlEntry.trim()
                                                if (targetName.isNotBlank()) {
                                                    onCreateOrCloneProject(targetName, targetUrl)
                                                    cloneUrlEntry = ""
                                                    cloneFolderEntry = ""
                                                    workspacePickerTab = 0
                                                }
                                            },
                                            enabled = cloneFolderEntry.isNotBlank() && !cloningProject,
                                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
                                            modifier = Modifier.height(34.dp)
                                        ) {
                                            Text(
                                                when {
                                                    cloningProject -> "Cloning…"
                                                    cloneUrlEntry.isNotBlank() -> "Clone & Open"
                                                    else -> "Create Project"
                                                },
                                                style = MaterialTheme.typography.labelSmall,
                                                fontWeight = FontWeight.Bold
                                            )
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                Spacer(Modifier.height(12.dp))

                // Android App Builder & 1-Click APK Installer Ready Card
                if (apks.isNotEmpty()) {
                    val firstApk = apks.first()
                    Surface(
                        color = MaterialTheme.colorScheme.tertiaryContainer,
                        shape = RoundedCornerShape(14.dp),
                        border = BorderStroke(1.dp, MaterialTheme.colorScheme.tertiary.copy(alpha = 0.5f)),
                        modifier = Modifier.fillMaxWidth().padding(bottom = 10.dp)
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.padding(horizontal = 14.dp, vertical = 9.dp)
                        ) {
                            Icon(Icons.Default.Android, contentDescription = null, tint = MaterialTheme.colorScheme.tertiary, modifier = Modifier.size(24.dp))
                            Spacer(Modifier.width(10.dp))
                            Column(Modifier.weight(1f)) {
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Text(
                                        "Android Build Ready",
                                        style = MaterialTheme.typography.labelMedium,
                                        fontWeight = FontWeight.Bold,
                                        color = MaterialTheme.colorScheme.onTertiaryContainer
                                    )
                                    Spacer(Modifier.width(6.dp))
                                    Text(
                                        "TEST BUILD",
                                        style = MaterialTheme.typography.labelSmall,
                                        fontSize = 9.sp,
                                        fontWeight = FontWeight.Bold,
                                        color = MaterialTheme.colorScheme.tertiary,
                                        modifier = Modifier
                                            .clip(RoundedCornerShape(4.dp))
                                            .background(MaterialTheme.colorScheme.surface)
                                            .padding(horizontal = 4.dp, vertical = 1.dp)
                                    )
                                }
                                Text(apkVersionLabel(firstApk), style = MaterialTheme.typography.labelMedium)
                                val mb = String.format(java.util.Locale.US, "%.1f MB", firstApk.optLong("size_bytes", 0) / (1024.0 * 1024.0))
                                Text(
                                    "${firstApk.optString("path")} · $mb",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = MaterialTheme.colorScheme.onTertiaryContainer.copy(alpha = 0.8f),
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis
                                )
                            }
                            Spacer(Modifier.width(10.dp))
                            Button(
                                onClick = { onInstallApk(firstApk.optString("path")) },
                                enabled = !downloadingApk,
                                colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.tertiary),
                                contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
                                modifier = Modifier.height(34.dp)
                            ) {
                                Icon(Icons.Default.Download, null, modifier = Modifier.size(15.dp))
                                Spacer(Modifier.width(5.dp))
                                Text(if (downloadingApk) "Downloading…" else "1-Click Install", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
                            }
                        }
                    }
                }

                if (queuedCount > 0) {
                    TextButton(onClick = { onOpenChatQueue(selectedTask) }, enabled = canRun) {
                        Text("$queuedCount queued · Manage")
                    }
                }
                // AionUI Unified Rounded Composer Card
                Surface(
                    color = MaterialTheme.colorScheme.surface,
                    shape = RoundedCornerShape(20.dp),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline),
                    shadowElevation = 2.dp,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(Modifier.padding(14.dp)) {
                        OutlinedTextField(
                            value = promptValue,
                            onValueChange = updatePromptEditor,
                            placeholder = {
                                Text(
                                    "$selectedAgentDisplay — Send a message, attach files, or build in ${selectedProject.ifEmpty { "project" }}...",
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            },
                            colors = OutlinedTextFieldDefaults.colors(
                                focusedBorderColor = Color.Transparent,
                                unfocusedBorderColor = Color.Transparent,
                                focusedContainerColor = Color.Transparent,
                                unfocusedContainerColor = Color.Transparent
                            ),
                            modifier = Modifier.fillMaxWidth().heightIn(min = 96.dp).focusRequester(composerFocus).then(composerKeys),
                            keyboardOptions = composerKeyboard,
                            keyboardActions = composerActions,
                            maxLines = 6
                        )

                        SlashSkillSuggestions(prompt, selectedProject, loadSkills, insertSkill)

                        AttachmentChipsRow(
                            attachments = attachments,
                            imageInputSupported = imageInputSupported,
                            onRetry = ::uploadAttachment,
                            onRemove = { att -> attachments = attachments - att }
                        )

                        // Integrated Bottom Bar inside Composer Card (like AionUI homepage.png)
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                modifier = Modifier.weight(1f).horizontalScroll(rememberScrollState())
                            ) {
                                FilledTonalIconButton(
                                    onClick = { showQuickAttachDialog = true },
                                    modifier = Modifier.size(32.dp)
                                ) {
                                    Icon(Icons.Default.Add, contentDescription = "Attach", modifier = Modifier.size(16.dp))
                                }

                                Spacer(Modifier.width(8.dp))

                                // Project selector pill inside composer footer
                                Box {
                                    Surface(
                                        onClick = { projectMenuExpanded = true },
                                        color = MaterialTheme.colorScheme.surfaceVariant,
                                        shape = RoundedCornerShape(8.dp)
                                    ) {
                                        Row(
                                            verticalAlignment = Alignment.CenterVertically,
                                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp)
                                        ) {
                                            Icon(
                                                Icons.Default.FolderOpen,
                                                contentDescription = null,
                                                modifier = Modifier.size(14.dp),
                                                tint = MaterialTheme.colorScheme.onSurfaceVariant
                                            )
                                            Spacer(Modifier.width(5.dp))
                                            Text(
                                                selectedProject.ifEmpty { "Select project" },
                                                style = MaterialTheme.typography.labelSmall,
                                                color = MaterialTheme.colorScheme.onSurfaceVariant
                                            )
                                            Icon(
                                                Icons.Default.ArrowDropDown,
                                                contentDescription = null,
                                                modifier = Modifier.size(14.dp),
                                                tint = MaterialTheme.colorScheme.onSurfaceVariant
                                            )
                                        }
                                    }
                                    DropdownMenu(
                                        expanded = projectMenuExpanded,
                                        onDismissRequest = { projectMenuExpanded = false }
                                    ) {
                                        projects.forEach { obj ->
                                            val name = obj.optString("name")
                                            DropdownMenuItem(
                                                text = { Text(name) },
                                                onClick = {
                                                    onSelectProject(name)
                                                    projectMenuExpanded = false
                                                }
                                            )
                                        }
                                    }
                                }

                                Spacer(Modifier.weight(1f))

                                // Aion Mid-Conversation Agent Switcher Dropdown Pill
                                Box {
                                    Surface(
                                        onClick = { agentMenuExpanded = true },
                                        color = MaterialTheme.colorScheme.surfaceVariant,
                                        shape = RoundedCornerShape(8.dp)
                                    ) {
                                        Row(
                                            verticalAlignment = Alignment.CenterVertically,
                                            modifier = Modifier.padding(horizontal = 9.dp, vertical = 5.dp)
                                        ) {
                                            Icon(
                                                Icons.Default.SmartToy,
                                                contentDescription = null,
                                                modifier = Modifier.size(13.dp),
                                                tint = MaterialTheme.colorScheme.primary
                                            )
                                            Spacer(Modifier.width(4.dp))
                                            Text(
                                                when (selectedAgent) {
                                                    "codex" -> "Codex"
                                                    "claude" -> "Claude"
                                                    "antigravity" -> "Antigravity"
                                                    "slm" -> "Local SLM"
                                                    else -> selectedAgent
                                                },
                                                style = MaterialTheme.typography.labelSmall,
                                                fontWeight = FontWeight.SemiBold
                                            )
                                            Icon(
                                                Icons.Default.ArrowDropDown,
                                                contentDescription = null,
                                                modifier = Modifier.size(14.dp)
                                            )
                                        }
                                    }
                                    DropdownMenu(
                                        expanded = agentMenuExpanded,
                                        onDismissRequest = { agentMenuExpanded = false }
                                    ) {
                                        visibleAgents.forEach { (aName, aDisplay, _) ->
                                            DropdownMenuItem(
                                                text = {
                                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                                        Text(
                                                            aDisplay,
                                                            fontWeight = if (aName == selectedAgent) FontWeight.Bold else FontWeight.Normal
                                                        )
                                                        if (aName == selectedAgent) {
                                                            Spacer(Modifier.width(6.dp))
                                                            Text("active", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary)
                                                        }
                                                    }
                                                },
                                                onClick = {
                                                    onSelectAgent(aName)
                                                    onSelectModel("default")
                                                    agentMenuExpanded = false
                                                }
                                            )
                                        }
                                    }
                                }

                                Spacer(Modifier.width(6.dp))

                                // Model Dropdown Pill
                                Box {
                                    Surface(
                                        onClick = { modelMenuExpanded = true },
                                        color = MaterialTheme.colorScheme.surfaceVariant,
                                        shape = RoundedCornerShape(8.dp)
                                    ) {
                                        Row(
                                            verticalAlignment = Alignment.CenterVertically,
                                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp)
                                        ) {
                                            Icon(
                                                Icons.Default.Memory,
                                                contentDescription = null,
                                                modifier = Modifier.size(13.dp),
                                                tint = MaterialTheme.colorScheme.primary
                                            )
                                            Spacer(Modifier.width(5.dp))
                                            Text(
                                                selectedModel,
                                                style = MaterialTheme.typography.labelSmall,
                                                fontWeight = FontWeight.SemiBold
                                            )
                                            Icon(
                                                Icons.Default.ArrowDropDown,
                                                contentDescription = null,
                                                modifier = Modifier.size(14.dp)
                                            )
                                        }
                                    }
                                    DropdownMenu(
                                        expanded = modelMenuExpanded,
                                        onDismissRequest = { modelMenuExpanded = false }
                                    ) {
                                        models.forEach { m ->
                                            DropdownMenuItem(
                                                text = {
                                                    Text(
                                                        m,
                                                        fontWeight = if (m == selectedModel) FontWeight.Bold else FontWeight.Normal
                                                    )
                                                },
                                                onClick = {
                                                    onSelectModel(m)
                                                    modelMenuExpanded = false
                                                }
                                            )
                                        }
                                    }
                                }

                                Spacer(Modifier.width(6.dp))

                                // Mode Toggle Pill (Build vs Plan)
                                Surface(
                                    onClick = { onMode(if (mode == "build") "plan" else "build") },
                                    color = if (mode == "build") MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.secondaryContainer,
                                    shape = RoundedCornerShape(8.dp)
                                ) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp)
                                    ) {
                                        Icon(
                                            if (mode == "build") Icons.Default.Build else Icons.Default.Description,
                                            contentDescription = null,
                                            modifier = Modifier.size(13.dp),
                                            tint = if (mode == "build") MaterialTheme.colorScheme.onPrimaryContainer else MaterialTheme.colorScheme.onSecondaryContainer
                                        )
                                        Spacer(Modifier.width(4.dp))
                                        Text(
                                            if (mode == "build") "Build" else "Plan",
                                            style = MaterialTheme.typography.labelSmall,
                                            fontWeight = FontWeight.Bold,
                                            color = if (mode == "build") MaterialTheme.colorScheme.onPrimaryContainer else MaterialTheme.colorScheme.onSecondaryContainer
                                        )
                                    }
                                }

                                Spacer(Modifier.width(8.dp))

                                // Voice Input Button
                                IconButton(
                                    onClick = { onVoiceInput() },
                                    modifier = Modifier
                                        .size(36.dp)
                                        .clip(CircleShape)
                                        .background(MaterialTheme.colorScheme.surfaceVariant)
                                ) {
                                    Icon(
                                        Icons.Default.Mic,
                                        contentDescription = "Voice Input",
                                        tint = MaterialTheme.colorScheme.primary,
                                        modifier = Modifier.size(18.dp)
                                    )
                                }

                                Spacer(Modifier.width(6.dp))
                            }
                            Spacer(Modifier.width(6.dp))

                            // Circular Send Button
                            IconButton(
                                onClick = { doSendWithAttachments() },
                                enabled = sendEnabled,
                                modifier = Modifier
                                    .size(36.dp)
                                    .clip(CircleShape)
                                    .background(
                                        if (sendEnabled) MaterialTheme.colorScheme.primary
                                        else MaterialTheme.colorScheme.surfaceVariant
                                    )
                            ) {
                                Icon(
                                    Icons.Default.ArrowUpward,
                                    contentDescription = "Run",
                                    tint = if (sendEnabled) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurfaceVariant,
                                    modifier = Modifier.size(18.dp)
                                )
                            }
                        }
                    }
                }

                Spacer(Modifier.height(22.dp))

                Text(
                    "Select an assistant preset to start a task",
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )

                Spacer(Modifier.height(12.dp))

                // 2-column / 3-column AionUI Preset Assistant Cards
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    presets.chunked(2).forEach { rowItems ->
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            rowItems.forEach { item ->
                                Surface(
                                    onClick = {
                                        onMode(item.mode)
                                        onPrompt(item.promptTemplate)
                                    },
                                    color = MaterialTheme.colorScheme.surface,
                                    shape = RoundedCornerShape(14.dp),
                                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                                    modifier = Modifier.weight(1f)
                                ) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        modifier = Modifier.padding(12.dp)
                                    ) {
                                        Surface(
                                            color = item.badgeColor.copy(alpha = 0.14f),
                                            shape = RoundedCornerShape(10.dp),
                                            modifier = Modifier.size(36.dp)
                                        ) {
                                            Box(contentAlignment = Alignment.Center) {
                                                Icon(
                                                    item.icon,
                                                    contentDescription = null,
                                                    tint = item.badgeColor,
                                                    modifier = Modifier.size(18.dp)
                                                )
                                            }
                                        }
                                        Spacer(Modifier.width(10.dp))
                                        Column(Modifier.weight(1f)) {
                                            Text(
                                                item.title,
                                                style = MaterialTheme.typography.labelLarge,
                                                fontWeight = FontWeight.Bold,
                                                maxLines = 1,
                                                overflow = TextOverflow.Ellipsis
                                            )
                                            Text(
                                                item.subtitle,
                                                style = MaterialTheme.typography.bodySmall,
                                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                                maxLines = 1,
                                                overflow = TextOverflow.Ellipsis
                                            )
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    } else {
        // =========================================================================
        // STATE B: Claude Code UI Conversational Chat & Structured Tool View
        // =========================================================================
        val currentTaskStatus = currentTask.optString("status", "")
        val taskPrompt = currentTask.optString("prompt", "")
        val taskAgent = currentTask.optString("agent", "codex")
        val taskMode = currentTask.optString("mode", "build")
        val isRunning = currentTaskStatus in listOf("QUEUED", "PLANNING", "WAITING_APPROVAL", "EXECUTING", "VERIFYING", "REPAIRING")
        val pendingApproval = approvals.firstOrNull { it.optString("status") == "PENDING" }
        val interaction = events.lastOrNull {
            it.optString("kind") in setOf("browser.request", "user.question", "user", "question.cancelled", "preview.handoff", "preview.dismissed")
        }
        val question = remember(interaction, currentTaskStatus) {
            if (currentTaskStatus == "NEEDS_VERIFICATION" && interaction?.optString("kind") == "user.question") {
                ChatQuestion.fromEvent(interaction)
            } else null
        }

        BoxWithConstraints(Modifier.fillMaxSize()) {
        val compactChat = maxWidth < 520.dp
        val shortChat = maxHeight < 380.dp
        Column(
            modifier = Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)
        ) {
            val hasPlanActions = currentTaskStatus == "PLANNED" && !isRunning
            // Plan Ready Action Card (Artifact + Proceed & Build)
            val planActions: @Composable () -> Unit = {
                val planArtifactPath = remember(events) {
                    events.lastOrNull { it.optString("kind") == "plan.artifact" }
                        ?.optString("message", "")
                        ?.ifBlank { null }
                }
                Surface(
                    color = MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.45f),
                    shape = RoundedCornerShape(12.dp),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.primary.copy(alpha = 0.4f)),
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp)
                ) {
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalArrangement = Arrangement.spacedBy(4.dp),
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                    ) {
                        Column(if (compactChat) Modifier.fillMaxWidth() else Modifier.weight(1f)) {
                            Text(
                                "Plan Ready to Implement",
                                style = MaterialTheme.typography.labelMedium,
                                fontWeight = FontWeight.Bold,
                                color = MaterialTheme.colorScheme.onSurface
                            )
                            if (planArtifactPath != null) {
                                Text(
                                    planArtifactPath,
                                    style = MaterialTheme.typography.labelSmall,
                                    fontFamily = FontFamily.Monospace,
                                    color = MaterialTheme.colorScheme.primary,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                    modifier = Modifier.clickable(enabled = onOpenFileInWorkspace != null) {
                                        onOpenFileInWorkspace?.invoke(planArtifactPath)
                                    }
                                )
                            }
                        }
                        if (planArtifactPath != null && onOpenFileInWorkspace != null) {
                            OutlinedButton(
                                onClick = { onOpenFileInWorkspace(planArtifactPath) },
                                contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                                modifier = Modifier.height(30.dp)
                            ) {
                                Icon(Icons.Default.Description, null, modifier = Modifier.size(13.dp))
                                Spacer(Modifier.width(4.dp))
                                Text("Artifact", style = MaterialTheme.typography.labelSmall)
                            }
                        }
                        OutlinedButton(
                            onClick = {
                                if (prompt.isBlank()) onPrompt("Revise plan: ")
                            },
                            contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                            modifier = Modifier.height(30.dp)
                        ) {
                            Text("Revise", style = MaterialTheme.typography.labelSmall)
                        }
                        if (onProceedPlan != null) {
                            Button(
                                onClick = { onProceedPlan() },
                                contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
                                modifier = Modifier.height(30.dp)
                            ) {
                                Icon(Icons.Default.PlayArrow, null, modifier = Modifier.size(14.dp))
                                Spacer(Modifier.width(4.dp))
                                Text("Proceed & Build", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
                            }
                        }
                    }
                }
            }


            // Top Compact Workflow Stepper & Approval Banner
            Column(Modifier.padding(horizontal = 14.dp, vertical = 8.dp)) {
                PhaseStepperBar(
                    state = currentTaskStatus,
                    onCommitClick = onCommitClick,
                    onPushClick = onPushClick,
                    gitStatus = gitStatus,
                    waitingForAnswer = question != null,
                )

                if (onLoadFullHistory != null) {
                    TextButton(onClick = onLoadFullHistory, enabled = canRun) { Text("Load full history") }
                }

                if (interaction?.optString("kind") == "preview.handoff") {
                    val sequence = interaction.optLong("seq")
                    OutlinedButton(
                        enabled = canRun && !isRunning && sequence > 0,
                        onClick = { onSharedPreview(sequence) },
                    ) { Text("Take control of shared Preview") }
                }

                val browserEvent = interaction
                if (browserEvent?.optString("kind") == "browser.request") {
                    val canContinue = currentTaskStatus in setOf("PLANNED", "COMPLETED", "NEEDS_VERIFICATION", "FAILED", "BLOCKED_SETUP")
                    BrowserRequestCard(
                        browserEvent,
                        enabled = canContinue && !continuingBrowserRequest && canRun,
                        onContinue = onBrowserContinue,
                    )
                }

                if (pendingApproval != null) {
                    Spacer(Modifier.height(6.dp))
                    Surface(
                        color = MaterialTheme.colorScheme.tertiaryContainer,
                        shape = RoundedCornerShape(12.dp),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Column(Modifier.padding(12.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Icon(Icons.Default.Security, null, tint = MaterialTheme.colorScheme.onTertiaryContainer)
                                Spacer(Modifier.width(8.dp))
                                Text(
                                    "Approval Required: ${pendingApproval.optString("type")}",
                                    style = MaterialTheme.typography.titleSmall,
                                    fontWeight = FontWeight.Bold,
                                    color = MaterialTheme.colorScheme.onTertiaryContainer
                                )
                            }
                            Spacer(Modifier.height(4.dp))
                            ApprovalRequestTarget(pendingApproval.optString("target"))
                            Spacer(Modifier.height(8.dp))
                            Row(horizontalArrangement = Arrangement.End, modifier = Modifier.fillMaxWidth()) {
                                OutlinedButton(onClick = { onDeny(pendingApproval.optString("id")) }) { Text("Deny") }
                                Spacer(Modifier.width(8.dp))
                                Button(onClick = { onApprove(pendingApproval.optString("id")) }) { Text("Approve") }
                            }
                        }
                    }
                }
            }

            // Conversational Chat & Accordion Tool Stream
            val groupedTurns = remember(events) { groupEventsIntoChatTurns(events) }
            val listState = rememberLazyListState()
            val lastEventSeq = events.lastOrNull()?.optInt("seq", 0) ?: 0
            val userTurnCount = remember(groupedTurns) { groupedTurns.count { it is ChatTurnItem.UserTurn } }
            val liveKind = liveStream?.optString("kind", "") ?: ""
            val liveText = liveStream?.optString("text", "") ?: ""
            val hasLivePreviewCard = isRunning && liveText.isNotBlank() && (liveKind == "message" || liveKind == "thought")
            val canScrollDown by remember { derivedStateOf { listState.canScrollForward } }
            val lastChatItem = groupedTurns.size + (if (hasLivePreviewCard) 1 else 0) + (if (shortChat && hasPlanActions) 1 else 0)
            val scrollScope = rememberCoroutineScope()

            LaunchedEffect(userTurnCount) {
                if (userTurnCount > 0 && groupedTurns.isNotEmpty()) {
                    listState.scrollToItem(lastChatItem)
                }
            }
            LaunchedEffect(lastEventSeq, liveText.length) {
                if (isRunning && groupedTurns.isNotEmpty() && !listState.isScrollInProgress) {
                    val isNearBottom = listState.layoutInfo.visibleItemsInfo.lastOrNull()?.index?.let {
                        it >= groupedTurns.size - 2
                    } ?: true
                    if (isNearBottom) {
                        listState.scrollToItem(lastChatItem)
                    }
                }
            }

            Box(modifier = Modifier.weight(1f).fillMaxWidth()) {
            LazyColumn(
                state = listState,
                modifier = Modifier.fillMaxSize().padding(horizontal = 16.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
                contentPadding = PaddingValues(vertical = 10.dp)
            ) {
                // 1. Right-aligned Royal Blue User Message Bubble + "U" avatar
                item(key = "user-prompt-${currentTask.optString("id")}", contentType = "user_prompt") {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.End,
                        verticalAlignment = Alignment.Bottom
                    ) {
                        Surface(
                            color = MaterialTheme.colorScheme.primary,
                            shape = RoundedCornerShape(18.dp, 18.dp, 4.dp, 18.dp),
                            modifier = Modifier.widthIn(max = 520.dp)
                        ) {
                            UserMessageContent(taskPrompt, taskMode, taskAgent, loadWorkspaceImage)
                        }
                        Spacer(Modifier.width(8.dp))
                        Surface(
                            color = MaterialTheme.colorScheme.primary,
                            shape = CircleShape,
                            modifier = Modifier.size(30.dp)
                        ) {
                            Box(contentAlignment = Alignment.Center) {
                                Text(
                                    "U",
                                    style = MaterialTheme.typography.labelMedium,
                                    fontWeight = FontWeight.Bold,
                                    color = MaterialTheme.colorScheme.onPrimary
                                )
                            }
                        }
                    }
                }

                // 2. Grouped Chat & Collapsible Accordion Tool Cards
                items(
                    items = groupedTurns,
                    key = { it.key },
                    contentType = { turn ->
                        when (turn) {
                            is ChatTurnItem.ToolBatch -> "tool_batch"
                            is ChatTurnItem.UserTurn -> "user_turn"
                            is ChatTurnItem.MessageTurn -> "message"
                            is ChatTurnItem.CoolifyReport -> "coolify_report"
                            is ChatTurnItem.PreviewLink -> "preview_link"
                            is ChatTurnItem.ThoughtTurn -> "thought"
                            is ChatTurnItem.VerifyGroup -> "verify"
                            is ChatTurnItem.ErrorTurn -> "error"
                        }
                    }
                ) { turn ->
                    val agentInitial = taskAgent.firstOrNull()?.uppercase() ?: "A"
                    val agentTitle = taskAgent.replaceFirstChar { it.uppercase() }

                    when (turn) {
                        is ChatTurnItem.ToolBatch -> {
                            ToolBatchAccordionCard(
                                batch = turn,
                                isTaskRunning = isRunning && turn == groupedTurns.lastOrNull(),
                                onOpenFileInWorkspace = onOpenFileInWorkspace
                            )
                        }

                        is ChatTurnItem.UserTurn -> {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.End,
                                verticalAlignment = Alignment.Bottom
                            ) {
                                Surface(
                                    color = MaterialTheme.colorScheme.primary,
                                    shape = RoundedCornerShape(18.dp, 18.dp, 4.dp, 18.dp),
                                    modifier = Modifier
                                        .widthIn(max = 520.dp)
                                ) {
                                    UserMessageContent(turn.text, taskMode, taskAgent, loadWorkspaceImage)
                                }
                                Spacer(Modifier.width(8.dp))
                                Box(
                                    contentAlignment = Alignment.Center,
                                    modifier = Modifier
                                        .size(30.dp)
                                        .clip(CircleShape)
                                        .background(MaterialTheme.colorScheme.primary)
                                ) {
                                    Text(
                                        "U",
                                        style = MaterialTheme.typography.labelMedium,
                                        fontWeight = FontWeight.Bold,
                                        color = MaterialTheme.colorScheme.onPrimary
                                    )
                                }
                            }
                        }

                        is ChatTurnItem.MessageTurn -> {
                            StreamingAssistantMessageCard(
                                turn = turn,
                                agentInitial = agentInitial,
                                agentTitle = agentTitle,
                                isLatestAndRunning = isRunning && turn == groupedTurns.lastOrNull(),
                                loadWorkspaceImage = loadWorkspaceImage,
                                onApplyCode = { fname, code -> applyCodeData = Pair(fname, code) }
                            )
                        }

                        is ChatTurnItem.PreviewLink -> {
                            OutlinedCard(Modifier.fillMaxWidth()) {
                                Column(Modifier.padding(12.dp)) {
                                    Text(turn.repository.ifBlank { selectedProject }, style = MaterialTheme.typography.titleSmall)
                                    Text(turn.path, style = MaterialTheme.typography.bodySmall)
                                    TextButton(enabled = turn.seq > 0, onClick = { onPreviewLink(turn.seq, turn.repository) }) {
                                        Text("Open in Run & Preview")
                                    }
                                }
                            }
                        }

                        is ChatTurnItem.CoolifyReport -> {
                            OutlinedCard(Modifier.fillMaxWidth()) {
                                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                    Text("Coolify", style = MaterialTheme.typography.titleSmall)
                                    Text(turn.text, style = MaterialTheme.typography.bodyMedium)
                                    TextButton(onClick = onOpenCoolifyReport) { Text("Open Coolify") }
                                }
                            }
                        }

                        is ChatTurnItem.ThoughtTurn -> {
                            ThoughtAccordionCard(turn = turn)
                        }

                        is ChatTurnItem.VerifyGroup -> {
                            VerificationAccordionCard(group = turn)
                        }

                        is ChatTurnItem.ErrorTurn -> {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(start = 34.dp)
                                    .clip(RoundedCornerShape(10.dp))
                                    .background(MaterialTheme.colorScheme.errorContainer)
                                    .border(1.dp, MaterialTheme.colorScheme.error.copy(alpha = 0.5f), RoundedCornerShape(10.dp))
                                    .padding(10.dp)
                            ) {
                                Icon(
                                    Icons.Default.Error,
                                    contentDescription = null,
                                    tint = MaterialTheme.colorScheme.error,
                                    modifier = Modifier.size(16.dp)
                                )
                                Spacer(Modifier.width(8.dp))
                                Text(
                                    turn.text,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onErrorContainer,
                                    modifier = Modifier.weight(1f)
                                )
                                if (onRetryLastPrompt != null && !isRunning) {
                                    Spacer(Modifier.width(8.dp))
                                    TextButton(
                                        onClick = { onRetryLastPrompt() },
                                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp),
                                        modifier = Modifier.height(28.dp)
                                    ) {
                                        Icon(
                                            Icons.Default.Refresh,
                                            contentDescription = null,
                                            modifier = Modifier.size(13.dp),
                                            tint = MaterialTheme.colorScheme.error
                                        )
                                        Spacer(Modifier.width(4.dp))
                                        Text(
                                            "Retry",
                                            style = MaterialTheme.typography.labelSmall,
                                            fontWeight = FontWeight.Bold,
                                            color = MaterialTheme.colorScheme.error
                                        )
                                    }
                                }
                            }
                        }
                    }
                }

                // 3. Live Streaming Delta Preview & Activity Pill when task is actively running
                if (hasLivePreviewCard) {
                    item(key = "live-delta-preview", contentType = "live_delta") {
                        if (liveKind == "thought") {
                            ThoughtAccordionCard(turn = ChatTurnItem.ThoughtTurn(-999, liveText))
                        } else {
                            StreamingAssistantMessageCard(
                                turn = ChatTurnItem.MessageTurn(-999, liveText, liveText.count { it == '\n' } + 1),
                                agentInitial = taskAgent.firstOrNull()?.uppercase() ?: "A",
                                agentTitle = taskAgent.replaceFirstChar { it.uppercase() },
                                isLatestAndRunning = false,
                                loadWorkspaceImage = loadWorkspaceImage,
                                onApplyCode = null
                            )
                        }
                    }
                }
                if (isRunning) {
                    item(key = "live-streaming-indicator", contentType = "streaming_indicator") {
                        val liveStatusMsg = if (liveKind == "status" && liveText.isNotBlank()) liveText
                        else events.lastOrNull()?.optString("message", "") ?: ""
                        LiveStreamingIndicatorPill(
                            status = currentTaskStatus,
                            agentName = taskAgent.replaceFirstChar { it.uppercase() },
                            latestEvent = liveStatusMsg
                        )
                    }
                }
                if (shortChat && hasPlanActions) item(key = "compact-plan-actions") { planActions() }
            }

            if (canScrollDown) {
                Surface(
                    onClick = {
                        scrollScope.launch {
                            listState.animateScrollToItem(lastChatItem)
                        }
                    },
                    shape = RoundedCornerShape(50),
                    color = MaterialTheme.colorScheme.primaryContainer,
                    shadowElevation = 4.dp,
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.primary.copy(alpha = 0.35f)),
                    modifier = Modifier.align(Alignment.BottomEnd).padding(end = 18.dp, bottom = 12.dp)
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp)
                    ) {
                        Icon(Icons.Default.ArrowDownward, contentDescription = "Jump to latest", modifier = Modifier.size(14.dp), tint = MaterialTheme.colorScheme.primary)
                        Spacer(Modifier.width(4.dp))
                        Text("Latest", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.primary)
                    }
                }
            }
            }

            if (!shortChat && hasPlanActions) planActions()

            // Android App Builder Ready Card in active chat thread
            if (!shortChat && apks.isNotEmpty()) {
                val firstApk = apks.first()
                Surface(
                    color = MaterialTheme.colorScheme.tertiaryContainer,
                    shape = RoundedCornerShape(12.dp),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.tertiary.copy(alpha = 0.5f)),
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp)
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp)
                    ) {
                        Icon(Icons.Default.Android, contentDescription = null, tint = MaterialTheme.colorScheme.tertiary, modifier = Modifier.size(20.dp))
                        Spacer(Modifier.width(8.dp))
                        Column(Modifier.weight(1f)) {
                            Text(
                                "Android Build Ready",
                                style = MaterialTheme.typography.labelMedium,
                                fontWeight = FontWeight.Bold,
                                color = MaterialTheme.colorScheme.onTertiaryContainer
                            )
                            Text(apkVersionLabel(firstApk), style = MaterialTheme.typography.labelMedium)
                            val mb = String.format(java.util.Locale.US, "%.1f MB", firstApk.optLong("size_bytes", 0) / (1024.0 * 1024.0))
                            Text(
                                "${firstApk.optString("path")} · $mb",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onTertiaryContainer.copy(alpha = 0.8f),
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis
                            )
                        }
                        Spacer(Modifier.width(8.dp))
                        Button(
                            onClick = { onInstallApk(firstApk.optString("path")) },
                            enabled = !downloadingApk,
                            colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.tertiary),
                            contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                            modifier = Modifier.height(30.dp)
                        ) {
                            Icon(Icons.Default.Download, null, modifier = Modifier.size(13.dp))
                            Spacer(Modifier.width(4.dp))
                            Text(if (downloadingApk) "Downloading…" else "1-Click Install", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
                        }
                    }
                }
            }

            // Chat composer with a full-width editor above the controls.
            if (queuedCount > 0) {
                TextButton(onClick = { onOpenChatQueue(selectedTask) }, enabled = canRun) {
                    Text("$queuedCount queued · Manage")
                }
            }
            if (question != null) UserQuestionCard(selectedTask, question, canRun && !answeringQuestion, onAnswerQuestion)
            else Surface(
                color = MaterialTheme.colorScheme.surface,
                tonalElevation = 1.dp,
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(Modifier.fillMaxWidth()) {
                    SlashSkillSuggestions(prompt, selectedProject, loadSkills, insertSkill, Modifier.padding(horizontal = 12.dp))
                    if (attachments.isNotEmpty()) {
                        AttachmentChipsRow(
                            attachments = attachments,
                            imageInputSupported = imageInputSupported,
                            onRetry = ::uploadAttachment,
                            onRemove = { att -> attachments = attachments - att },
                            modifier = Modifier.padding(horizontal = 14.dp, vertical = 2.dp)
                        )
                    }
                    Surface(
                        color = MaterialTheme.colorScheme.surface,
                        shape = RoundedCornerShape(20.dp),
                        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline),
                        modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp)
                    ) {
                        Column(Modifier.padding(horizontal = 8.dp, vertical = 5.dp)) {
                            BasicTextField(
                                value = promptValue,
                                onValueChange = updatePromptEditor,
                                keyboardOptions = composerKeyboard,
                                keyboardActions = composerActions,
                                textStyle = MaterialTheme.typography.bodyMedium.copy(color = MaterialTheme.colorScheme.onSurface),
                                cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
                                maxLines = 5,
                                modifier = Modifier.fillMaxWidth().focusRequester(composerFocus).then(composerKeys),
                                decorationBox = { innerTextField ->
                                    Box(
                                        modifier = Modifier.fillMaxWidth().heightIn(min = if (shortChat) 32.dp else 44.dp).padding(horizontal = 4.dp, vertical = 6.dp),
                                        contentAlignment = Alignment.CenterStart
                                    ) {
                                        if (prompt.isEmpty()) {
                                            Text(
                                                "Ask $selectedAgentDisplay…",
                                                style = MaterialTheme.typography.bodyMedium,
                                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                                maxLines = 1,
                                                overflow = TextOverflow.Ellipsis
                                            )
                                        }
                                        innerTextField()
                                    }
                                }
                            )
                            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                                Row(
                                    modifier = Modifier.weight(1f).horizontalScroll(rememberScrollState()),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    // Attach File Icon
                                    Box(
                                        contentAlignment = Alignment.Center,
                                        modifier = Modifier
                                            .size(28.dp)
                                            .clip(CircleShape)
                                            .clickable { showQuickAttachDialog = true }
                                    ) {
                                        Icon(
                                            Icons.Default.AttachFile,
                                            contentDescription = "Attach file",
                                            tint = if (attachments.isNotEmpty()) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                                            modifier = Modifier.size(16.dp)
                                        )
                                    }

                                    Spacer(Modifier.width(4.dp))

                                    // Embedded Mode Chip (Plan / Build) inside chat box
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        modifier = Modifier
                                            .clip(RoundedCornerShape(50))
                                            .background(MaterialTheme.colorScheme.surfaceVariant)
                                            .clickable { onMode(if (mode == "build") "plan" else "build") }
                                            .padding(horizontal = 8.dp, vertical = 4.dp)
                                    ) {
                                        Box(
                                            Modifier.size(6.dp).clip(CircleShape).background(
                                                if (mode == "build") MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.tertiary
                                            )
                                        )
                                        Spacer(Modifier.width(4.dp))
                                        Text(
                                            if (mode == "build") "Build" else "Plan",
                                            style = MaterialTheme.typography.labelSmall,
                                            fontWeight = FontWeight.SemiBold,
                                            color = MaterialTheme.colorScheme.onSurface
                                        )
                                    }

                                    Spacer(Modifier.width(4.dp))

                                    // Embedded Model Selector Chip inside chat box
                                    Box {
                                        Row(
                                            verticalAlignment = Alignment.CenterVertically,
                                            modifier = Modifier
                                                .clip(RoundedCornerShape(50))
                                                .background(MaterialTheme.colorScheme.surfaceVariant)
                                                .clickable { modelMenuExpanded = true }
                                                .padding(horizontal = 8.dp, vertical = 4.dp)
                                        ) {
                                            Icon(
                                                Icons.Default.Memory,
                                                contentDescription = null,
                                                modifier = Modifier.size(11.dp),
                                                tint = MaterialTheme.colorScheme.primary
                                            )
                                            Spacer(Modifier.width(3.dp))
                                            Text(
                                                selectedModel,
                                                style = MaterialTheme.typography.labelSmall,
                                                fontWeight = FontWeight.Medium,
                                                maxLines = 1,
                                                overflow = TextOverflow.Ellipsis,
                                                modifier = Modifier.widthIn(max = 96.dp)
                                            )
                                            Icon(Icons.Default.ArrowDropDown, null, Modifier.size(13.dp))
                                        }
                                        DropdownMenu(
                                            expanded = modelMenuExpanded,
                                            onDismissRequest = { modelMenuExpanded = false }
                                        ) {
                                            models.forEach { m ->
                                                DropdownMenuItem(
                                                    text = { Text(m) },
                                                    onClick = {
                                                        onSelectModel(m)
                                                        modelMenuExpanded = false
                                                    }
                                                )
                                            }
                                        }
                                    }

                                    Spacer(Modifier.width(4.dp))

                                    // Aion Mid-Conversation Agent Switcher Chip inside chat box
                                    Box {
                                        Row(
                                            verticalAlignment = Alignment.CenterVertically,
                                            modifier = Modifier
                                                .clip(RoundedCornerShape(50))
                                                .background(MaterialTheme.colorScheme.surfaceVariant)
                                                .clickable { agentMenuExpanded = true }
                                                .padding(horizontal = 8.dp, vertical = 4.dp)
                                        ) {
                                            Icon(
                                                Icons.Default.SmartToy,
                                                contentDescription = null,
                                                modifier = Modifier.size(11.dp),
                                                tint = MaterialTheme.colorScheme.primary
                                            )
                                            Spacer(Modifier.width(3.dp))
                                            Text(
                                                when (selectedAgent) {
                                                    "codex" -> "Codex"
                                                    "claude" -> "Claude"
                                                    "antigravity" -> "Antigravity"
                                                    "slm" -> "Local SLM"
                                                    else -> selectedAgent
                                                },
                                                style = MaterialTheme.typography.labelSmall,
                                                fontWeight = FontWeight.SemiBold,
                                                maxLines = 1,
                                                overflow = TextOverflow.Ellipsis
                                            )
                                            Icon(Icons.Default.ArrowDropDown, null, Modifier.size(13.dp))
                                        }
                                        DropdownMenu(
                                            expanded = agentMenuExpanded,
                                            onDismissRequest = { agentMenuExpanded = false }
                                        ) {
                                            visibleAgents.forEach { (aName, aDisplay, _) ->
                                                DropdownMenuItem(
                                                    text = {
                                                        Row(verticalAlignment = Alignment.CenterVertically) {
                                                            Text(
                                                                aDisplay,
                                                                fontWeight = if (aName == selectedAgent) FontWeight.Bold else FontWeight.Normal
                                                            )
                                                            if (aName == selectedAgent) {
                                                                Spacer(Modifier.width(6.dp))
                                                                Text("active", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary)
                                                            }
                                                        }
                                                    },
                                                    onClick = {
                                                        onSelectAgent(aName)
                                                        onSelectModel("default")
                                                        agentMenuExpanded = false
                                                    }
                                                )
                                            }
                                        }
                                    }
                                }
                                Spacer(Modifier.width(6.dp))
                                if (isRunning) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        modifier = Modifier
                                            .clip(RoundedCornerShape(50))
                                            .background(MaterialTheme.colorScheme.errorContainer)
                                            .clickable { onCancel() }
                                            .padding(horizontal = 9.dp, vertical = 4.dp)
                                    ) {
                                        Icon(
                                            Icons.Default.Stop,
                                            contentDescription = "Cancel",
                                            tint = MaterialTheme.colorScheme.error,
                                            modifier = Modifier.size(13.dp)
                                        )
                                        Spacer(Modifier.width(3.dp))
                                        Text(
                                            "Stop",
                                            style = MaterialTheme.typography.labelSmall,
                                            fontWeight = FontWeight.Bold,
                                            color = MaterialTheme.colorScheme.error
                                        )
                                    }
                                    Spacer(Modifier.width(4.dp))
                                }

                                // Voice Prompt Mic Button
                                Box(
                                    contentAlignment = Alignment.Center,
                                    modifier = Modifier
                                        .size(30.dp)
                                        .clip(CircleShape)
                                        .background(MaterialTheme.colorScheme.surfaceVariant)
                                        .clickable { onVoiceInput() }
                                ) {
                                    Icon(
                                        Icons.Default.Mic,
                                        contentDescription = "Voice Prompt",
                                        tint = MaterialTheme.colorScheme.primary,
                                        modifier = Modifier.size(16.dp)
                                    )
                                }
                                Spacer(Modifier.width(4.dp))

                                Box(
                                    contentAlignment = Alignment.Center,
                                    modifier = Modifier
                                        .size(30.dp)
                                        .clip(CircleShape)
                                        .background(
                                            if (sendEnabled) MaterialTheme.colorScheme.primary
                                            else MaterialTheme.colorScheme.surfaceVariant
                                        )
                                        .clickable(enabled = sendEnabled) {
                                            doSendWithAttachments()
                                        }
                                ) {
                                    Icon(
                                        Icons.AutoMirrored.Filled.Send,
                                        contentDescription = if (isRunning) "Queue message" else "Send",
                                        tint = if (sendEnabled) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurfaceVariant,
                                        modifier = Modifier.size(14.dp)
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    }
}

@Composable
private fun SlashSkillSuggestions(
    prompt: String,
    project: String,
    loadSkills: suspend (String) -> List<JSONObject>,
    onSelect: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val command = prompt.trimStart()
    if (!command.startsWith('/') || command.any(Char::isWhitespace)) return
    val query = command.drop(1)
    var skills by remember(project) { mutableStateOf<List<JSONObject>?>(null) }
    var failed by remember(project) { mutableStateOf(false) }
    LaunchedEffect(project) {
        try {
            skills = loadSkills(project)
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (_: Exception) {
            failed = true
        }
    }
    val matches = skills.orEmpty().filter { skill ->
        val slash = skill.optString("slash")
        slash.startsWith('/') && (slash.drop(1).contains(query, ignoreCase = true) ||
            skill.optString("name").contains(query, ignoreCase = true))
    }
    if (matches.isEmpty()) {
        Text(
            when {
                failed -> "Could not load Skills from the Bridge"
                skills == null -> "Loading Skills…"
                else -> "No matching Skills"
            },
            modifier = modifier.padding(vertical = 4.dp),
            style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
    } else {
        Row(
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            modifier = modifier.fillMaxWidth().horizontalScroll(rememberScrollState())
        ) {
            for (skill in matches) {
                val slash = skill.getString("slash")
                SuggestionChip(onClick = { onSelect(slash) }, label = { Text(slash) })
            }
        }
    }
}

@Composable
private fun ToolBatchAccordionCard(
    batch: ChatTurnItem.ToolBatch,
    isTaskRunning: Boolean,
    onOpenFileInWorkspace: ((String) -> Unit)? = null
) {
    var expanded by rememberSaveable(batch.id) { mutableStateOf(false) }
    val statusLabel = if (isTaskRunning) "running" else batch.latestStatusLabel
    val isBusy = isTaskRunning || statusLabel.contains("progress", ignoreCase = true)

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(start = 34.dp)
            .clip(RoundedCornerShape(8.dp))
            .background(MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.42f))
            .border(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.50f), RoundedCornerShape(8.dp))
            .clickable { expanded = !expanded }
            .padding(horizontal = 8.dp, vertical = 4.dp)
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier.fillMaxWidth()
        ) {
            Icon(
                if (batch.isToolBatch) Icons.Default.Build else Icons.Default.Terminal,
                contentDescription = null,
                tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.75f),
                modifier = Modifier.size(12.dp)
            )
            Spacer(Modifier.width(6.dp))
            Text(
                batch.summaryTitle,
                style = MaterialTheme.typography.labelSmall,
                fontSize = 11.sp,
                fontWeight = FontWeight.Normal,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f)
            )
            Spacer(Modifier.width(6.dp))
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.padding(horizontal = 4.dp, vertical = 1.dp)
            ) {
                Icon(
                    if (isBusy) Icons.Default.Sync else Icons.Default.Check,
                    contentDescription = null,
                    tint = if (isBusy) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.75f),
                    modifier = Modifier.size(10.dp)
                )
                Spacer(Modifier.width(3.dp))
                Text(
                    statusLabel,
                    style = MaterialTheme.typography.labelSmall,
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Normal,
                    color = if (isBusy) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.8f),
                    maxLines = 1
                )
            }
            Spacer(Modifier.width(2.dp))
            Icon(
                if (expanded) Icons.Default.ExpandLess else Icons.Default.ExpandMore,
                contentDescription = null,
                tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.7f),
                modifier = Modifier.size(14.dp)
            )
        }

        if (expanded) {
            Column(
                modifier = Modifier.fillMaxWidth().padding(top = 6.dp),
                verticalArrangement = Arrangement.spacedBy(4.dp)
            ) {
                HorizontalDivider(color = MaterialTheme.colorScheme.primary.copy(alpha = 0.18f))
                batch.toolRows.forEach { row ->
                    val filePathMatch = remember(row.name) {
                        if (row.name.startsWith("file_change")) {
                            Regex("`([^`]+)`").find(row.name)?.groupValues?.getOrNull(1)?.trim()
                        } else null
                    }
                    val canOpenFile = !filePathMatch.isNullOrBlank() && onOpenFileInWorkspace != null
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(6.dp))
                            .background(MaterialTheme.colorScheme.surface.copy(alpha = 0.72f))
                            .then(
                                if (canOpenFile) Modifier.clickable { onOpenFileInWorkspace?.invoke(filePathMatch!!) }
                                else Modifier
                            )
                            .padding(horizontal = 8.dp, vertical = 4.dp)
                    ) {
                        Icon(
                            if (canOpenFile) Icons.Default.Description else Icons.Default.Code,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.size(12.dp)
                        )
                        Spacer(Modifier.width(6.dp))
                        Text(
                            row.name,
                            style = MaterialTheme.typography.labelMedium,
                            fontFamily = FontFamily.Monospace,
                            fontWeight = FontWeight.SemiBold,
                            color = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.weight(1f),
                            maxLines = 3,
                            overflow = TextOverflow.Ellipsis
                        )
                        Spacer(Modifier.width(6.dp))
                        if (canOpenFile) {
                            Icon(
                                Icons.Default.OpenInNew,
                                contentDescription = "Open file",
                                tint = MaterialTheme.colorScheme.primary.copy(alpha = 0.75f),
                                modifier = Modifier.size(12.dp)
                            )
                            Spacer(Modifier.width(6.dp))
                        }
                        Text(
                            row.status,
                            style = MaterialTheme.typography.labelSmall,
                            fontFamily = FontFamily.Monospace,
                            color = MaterialTheme.colorScheme.tertiary,
                            maxLines = 1
                        )
                    }
                }
                batch.traceRows.forEach { trace ->
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier.padding(horizontal = 4.dp, vertical = 1.dp)
                    ) {
                        Box(
                            Modifier.size(5.dp).clip(CircleShape).background(MaterialTheme.colorScheme.outline)
                        )
                        Spacer(Modifier.width(6.dp))
                        Text(
                            "${trace.kind}: ${trace.message}",
                            style = MaterialTheme.typography.labelSmall,
                            fontFamily = FontFamily.Monospace,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun ThoughtAccordionCard(turn: ChatTurnItem.ThoughtTurn) {
    var expanded by rememberSaveable("thought-${turn.seq}") { mutableStateOf(false) }
    val previewLine = turn.text.lines().firstOrNull { it.isNotBlank() }?.take(90) ?: "Agent reasoning"
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(start = 34.dp)
            .clip(RoundedCornerShape(10.dp))
            .background(MaterialTheme.colorScheme.secondaryContainer.copy(alpha = 0.4f))
            .border(1.dp, MaterialTheme.colorScheme.secondary.copy(alpha = 0.3f), RoundedCornerShape(10.dp))
            .clickable { expanded = !expanded }
            .padding(horizontal = 10.dp, vertical = 7.dp)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(
                Icons.Default.Psychology,
                contentDescription = null,
                tint = MaterialTheme.colorScheme.secondary,
                modifier = Modifier.size(15.dp)
            )
            Spacer(Modifier.width(8.dp))
            Text(
                if (expanded) "Thinking / Reasoning" else "Thought: $previewLine",
                style = MaterialTheme.typography.labelMedium,
                fontWeight = FontWeight.Medium,
                color = MaterialTheme.colorScheme.onSecondaryContainer,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f)
            )
            Icon(
                if (expanded) Icons.Default.ExpandLess else Icons.Default.ExpandMore,
                contentDescription = null,
                tint = MaterialTheme.colorScheme.secondary,
                modifier = Modifier.size(16.dp)
            )
        }
        if (expanded) {
            Spacer(Modifier.height(6.dp))
            HorizontalDivider(color = MaterialTheme.colorScheme.secondary.copy(alpha = 0.2f))
            Spacer(Modifier.height(6.dp))
            Text(
                turn.text,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSecondaryContainer.copy(alpha = 0.9f),
                lineHeight = 18.sp
            )
        }
    }
}

@Composable
private fun VerificationAccordionCard(group: ChatTurnItem.VerifyGroup) {
    var expanded by rememberSaveable(group.id) { mutableStateOf(false) }
    val hasExtra = group.extraLines.isNotEmpty()

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(start = 34.dp)
            .clip(RoundedCornerShape(10.dp))
            .background(MaterialTheme.colorScheme.tertiaryContainer.copy(alpha = 0.65f))
            .border(1.dp, MaterialTheme.colorScheme.tertiary.copy(alpha = 0.4f), RoundedCornerShape(10.dp))
            .clickable(enabled = hasExtra) { expanded = !expanded }
            .padding(horizontal = 10.dp, vertical = 7.dp)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(
                Icons.Default.Verified,
                contentDescription = null,
                tint = MaterialTheme.colorScheme.tertiary,
                modifier = Modifier.size(15.dp)
            )
            Spacer(Modifier.width(8.dp))
            Text(
                group.headline,
                style = MaterialTheme.typography.labelMedium,
                fontFamily = FontFamily.Monospace,
                fontWeight = FontWeight.SemiBold,
                color = MaterialTheme.colorScheme.onTertiaryContainer,
                maxLines = if (expanded) 4 else 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f)
            )
            if (hasExtra) {
                Spacer(Modifier.width(6.dp))
                Text(
                    if (expanded) "Hide" else "+${group.extraLines.size} lines",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.tertiary,
                    fontWeight = FontWeight.Bold
                )
                Icon(
                    if (expanded) Icons.Default.ExpandLess else Icons.Default.ExpandMore,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.tertiary,
                    modifier = Modifier.size(16.dp)
                )
            }
        }
        if (expanded && hasExtra) {
            Column(Modifier.padding(top = 6.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                HorizontalDivider(color = MaterialTheme.colorScheme.tertiary.copy(alpha = 0.25f))
                group.extraLines.forEach { line ->
                    Text(
                        line,
                        style = MaterialTheme.typography.bodySmall,
                        fontFamily = FontFamily.Monospace,
                        color = MaterialTheme.colorScheme.onTertiaryContainer
                    )
                }
            }
        }
    }
}

@Composable
private fun MessageContextMenu(
    text: String,
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit,
) {
    val clipboard = LocalClipboardManager.current
    var showSelection by remember(text) { mutableStateOf(false) }
    WorkspaceContextMenu(modifier = modifier, touchMenu = false, menu = { dismiss ->
        DropdownMenuItem(text = { Text("Select text") }, enabled = text.isNotBlank(), onClick = {
            showSelection = true
            dismiss()
        })
        DropdownMenuItem(text = { Text("Copy message") }, enabled = text.isNotBlank(), onClick = {
            clipboard.setText(AnnotatedString(text))
            dismiss()
        })
    }) { SelectionContainer { content() } }
    if (showSelection) SelectMessageText(text) { showSelection = false }
}

@Composable
private fun SelectMessageText(text: String, onDismiss: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Select text") },
        text = {
            OutlinedTextField(
                value = text, onValueChange = {}, readOnly = true,
                modifier = Modifier.fillMaxWidth(), maxLines = 12,
            )
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("Done") } },
    )
}

@Composable
private fun UserMessageContent(
    text: String, mode: String, agent: String, loadWorkspaceImage: suspend (String) -> ByteArray,
) {
    MessageContextMenu(text) {
        Column(Modifier.padding(horizontal = 14.dp, vertical = 10.dp)) {
            ChatMediaText(text, MaterialTheme.colorScheme.onPrimary, MaterialTheme.colorScheme.onPrimary, loadWorkspaceImage)
            Spacer(Modifier.height(4.dp))
            Text(
                "${mode.uppercase()} · $agent",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onPrimary.copy(alpha = 0.8f),
                modifier = Modifier.align(Alignment.End)
            )
        }
    }
}

@Composable
private fun StreamingAssistantMessageCard(
    turn: ChatTurnItem.MessageTurn,
    agentInitial: String,
    agentTitle: String,
    isLatestAndRunning: Boolean,
    loadWorkspaceImage: suspend (String) -> ByteArray,
    onApplyCode: ((filename: String, code: String) -> Unit)? = null
) {
    val fullText = turn.text
    var revealedLength by remember(turn.seq, fullText) {
        mutableIntStateOf(if (isLatestAndRunning) 0 else fullText.length)
    }
    LaunchedEffect(turn.seq, fullText, isLatestAndRunning) {
        if (!isLatestAndRunning) {
            revealedLength = fullText.length
        } else {
            val step = maxOf(8, fullText.length / 22)
            while (revealedLength < fullText.length) {
                delay(16L)
                revealedLength = minOf(fullText.length, revealedLength + step)
            }
        }
    }
    val displayText = if (revealedLength >= fullText.length) fullText else fullText.substring(0, revealedLength) + " ▍"
    val isLongText = fullText.length > 520 || turn.lineCount > 10
    var showSelection by remember(turn.seq) { mutableStateOf(false) }
    if (showSelection) SelectMessageText(fullText) { showSelection = false }
    var expandedText by rememberSaveable(turn.seq) {
        mutableStateOf(splitChatMedia(fullText).any { it is ChatContent.Image })
    }

    Column(Modifier.fillMaxWidth()) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(
                contentAlignment = Alignment.Center,
                modifier = Modifier
                    .size(24.dp)
                    .clip(CircleShape)
                    .background(Color(0xFF334155))
            ) {
                Text(
                    agentInitial,
                    style = MaterialTheme.typography.labelSmall,
                    fontWeight = FontWeight.Bold,
                    color = Color.White
                )
            }
            Spacer(Modifier.width(8.dp))
            Text(
                agentTitle,
                style = MaterialTheme.typography.titleSmall,
                fontWeight = FontWeight.Bold
            )
            if (isLatestAndRunning && revealedLength < fullText.length) {
                Spacer(Modifier.width(8.dp))
                Text(
                    "streaming…",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.primary
                )
            }
            Spacer(Modifier.weight(1f))
            if (fullText.isNotBlank()) {
                Icon(
                    Icons.Default.TextFields,
                    contentDescription = "Select text",
                    modifier = Modifier.clickable { showSelection = true }.padding(6.dp).size(15.dp),
                    tint = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                val clipboard = LocalClipboardManager.current
                var copiedMsg by remember(turn.key) { mutableStateOf(false) }
                LaunchedEffect(copiedMsg) {
                    if (copiedMsg) {
                        kotlinx.coroutines.delay(1500)
                        copiedMsg = false
                    }
                }
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier
                        .clip(RoundedCornerShape(6.dp))
                        .clickable {
                            clipboard.setText(AnnotatedString(fullText))
                            copiedMsg = true
                        }
                        .padding(horizontal = 6.dp, vertical = 2.dp)
                ) {
                    Icon(
                        if (copiedMsg) Icons.Default.Check else Icons.Default.ContentCopy,
                        contentDescription = "Copy response",
                        modifier = Modifier.size(13.dp),
                        tint = if (copiedMsg) MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    if (copiedMsg) {
                        Spacer(Modifier.width(4.dp))
                        Text(
                            "Copied",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.tertiary
                        )
                    }
                }
            }
        }
        Spacer(Modifier.height(4.dp))
        MessageContextMenu(
            fullText,
            modifier = Modifier
                .fillMaxWidth()
                .padding(start = 32.dp)
                .clip(RoundedCornerShape(12.dp))
                .background(MaterialTheme.colorScheme.surface)
                .border(1.dp, MaterialTheme.colorScheme.outlineVariant, RoundedCornerShape(12.dp))
                .padding(11.dp)
        ) {
            Column {
                if (isLatestAndRunning) {
                    Text(
                        text = displayText + if ((System.currentTimeMillis() / 400) % 2 == 0L) " ▌" else "",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurface
                    )
                } else {
                    val collapsed = isLongText && !expandedText
                    val markdown = if (collapsed) displayText.lineSequence().take(8).joinToString("\n").take(900) else displayText
                    MarkdownAssistantContent(
                        markdown = markdown,
                        onApplyCode = if (collapsed) null else onApplyCode,
                        loadWorkspaceImage = loadWorkspaceImage,
                    )
                }
                if (isLongText && !isLatestAndRunning) {
                    Spacer(Modifier.height(6.dp))
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier
                            .clip(RoundedCornerShape(6.dp))
                            .clickable { expandedText = !expandedText }
                            .padding(vertical = 2.dp, horizontal = 4.dp)
                    ) {
                        Text(
                            if (expandedText) "Show less" else "Show full response (${turn.lineCount} lines)",
                            style = MaterialTheme.typography.labelSmall,
                            fontWeight = FontWeight.Bold,
                            color = MaterialTheme.colorScheme.primary
                        )
                        Icon(
                            if (expandedText) Icons.Default.ExpandLess else Icons.Default.ExpandMore,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.size(15.dp)
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun LiveStreamingIndicatorPill(
    status: String,
    agentName: String,
    latestEvent: String
) {
    val transition = rememberInfiniteTransition(label = "stream_pulse")
    val alpha by transition.animateFloat(
        initialValue = 0.35f,
        targetValue = 1.0f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 700, easing = LinearEasing),
            repeatMode = RepeatMode.Reverse
        ),
        label = "pulse_alpha"
    )

    Surface(
        color = MaterialTheme.colorScheme.surfaceVariant,
        shape = RoundedCornerShape(50),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.primary.copy(alpha = 0.35f)),
        modifier = Modifier.padding(start = 36.dp)
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp)
        ) {
            Box(
                Modifier
                    .size(8.dp)
                    .clip(CircleShape)
                    .background(MaterialTheme.colorScheme.primary.copy(alpha = alpha))
            )
            Spacer(Modifier.width(8.dp))
            Text(
                "$agentName is ${status.lowercase()}…",
                style = MaterialTheme.typography.labelMedium,
                fontWeight = FontWeight.SemiBold,
                color = MaterialTheme.colorScheme.primary
            )
            if (latestEvent.isNotBlank()) {
                Spacer(Modifier.width(8.dp))
                Text(
                    latestEvent.replace("\n", " ").take(42),
                    style = MaterialTheme.typography.labelSmall,
                    fontFamily = FontFamily.Monospace,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            }
        }
    }
}

@Composable
fun HermesMemoryDialog(
    project: String,
    memory: JSONObject?,
    onDismiss: () -> Unit
) {
    val provenPatterns = memory?.optJSONArray("proven_patterns")?.let { arr ->
        (0 until arr.length()).map { arr.getString(it) }
    } ?: emptyList()
    val pastFixes = memory?.optJSONArray("past_fixes")?.let { arr ->
        (0 until arr.length()).map { arr.getString(it) }
    } ?: emptyList()
    val knownPitfalls = memory?.optJSONArray("known_pitfalls")?.let { arr ->
        (0 until arr.length()).map { arr.getString(it) }
    } ?: emptyList()

    AlertDialog(
        onDismissRequest = onDismiss,
        title = {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Default.Psychology, contentDescription = null, tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(24.dp))
                Spacer(Modifier.width(8.dp))
                Column {
                    Text("Hermes Episodic Memory Ledger", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                    Text("$project · .agents/memory.md", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        },
        text = {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(max = 420.dp)
                    .verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                Text(
                    "Shared episodic ledger across all agents (Codex, Antigravity, Claude Code). Injected automatically into agent prompt context on every task turn.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )

                // Section 1: Proven Patterns
                Surface(
                    color = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.5f),
                    shape = RoundedCornerShape(10.dp),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(Modifier.padding(10.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Default.CheckCircle, null, tint = MaterialTheme.colorScheme.tertiary, modifier = Modifier.size(15.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("Proven Patterns (${provenPatterns.size})", style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold)
                        }
                        Spacer(Modifier.height(4.dp))
                        if (provenPatterns.isEmpty()) {
                            Text("No proven patterns recorded yet.", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        } else {
                            provenPatterns.forEach { p ->
                                Text("• $p", style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(vertical = 2.dp))
                            }
                        }
                    }
                }

                // Section 2: Past Fixes
                Surface(
                    color = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.5f),
                    shape = RoundedCornerShape(10.dp),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(Modifier.padding(10.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Default.Build, null, tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(15.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("Past Fixes (${pastFixes.size})", style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold)
                        }
                        Spacer(Modifier.height(4.dp))
                        if (pastFixes.isEmpty()) {
                            Text("No repair fixes recorded yet.", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        } else {
                            pastFixes.forEach { f ->
                                Text("• $f", style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(vertical = 2.dp))
                            }
                        }
                    }
                }

                // Section 3: Known Pitfalls
                Surface(
                    color = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.5f),
                    shape = RoundedCornerShape(10.dp),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(Modifier.padding(10.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Default.Warning, null, tint = MaterialTheme.colorScheme.error, modifier = Modifier.size(15.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("Known Pitfalls (${knownPitfalls.size})", style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold)
                        }
                        Spacer(Modifier.height(4.dp))
                        if (knownPitfalls.isEmpty()) {
                            Text("No known pitfalls recorded yet.", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        } else {
                            knownPitfalls.forEach { p ->
                                Text("• $p", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(vertical = 2.dp))
                            }
                        }
                    }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = onDismiss) {
                Text("Close", fontWeight = FontWeight.Bold)
            }
        }
    )
}
