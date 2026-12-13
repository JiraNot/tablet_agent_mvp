package com.tabletagent.local.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.ExpandLess
import androidx.compose.material.icons.filled.ExpandMore
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

internal enum class WorkspaceSettingsSection(val title: String, val description: String) {
    Connection("Connection", "Bridge and device setup"),
    Account("Account & security", "Sessions, GitHub and permissions"),
    Agents("AI & tools", "Agent sign-in and models"),
    Projects("Projects", "Instructions and repository checks"),
    Server("Server & diagnostics", "Updates, tools and device checks"),
}

@Composable
internal fun WorkspaceSettingsLayout(
    section: WorkspaceSettingsSection,
    onSelect: (WorkspaceSettingsSection) -> Unit,
    onClose: () -> Unit,
    content: @Composable () -> Unit,
) {
    var showCategories by rememberSaveable { mutableStateOf(section == WorkspaceSettingsSection.Connection) }

    BoxWithConstraints(Modifier.fillMaxSize()) {
        val wide = maxWidth >= 760.dp
        val back: () -> Unit = {
            if (wide || showCategories) onClose() else showCategories = true
        }
        BackHandler(onBack = back)
        Column(Modifier.fillMaxSize()) {
            Row(
                Modifier.fillMaxWidth().padding(bottom = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                IconButton(onClick = back) {
                    Icon(Icons.AutoMirrored.Filled.ArrowBack, if (wide || showCategories) "Back to workspace" else "Settings categories")
                }
                Text("Settings", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.SemiBold)
            }
            HorizontalDivider()
            Row(Modifier.fillMaxSize()) {
                if (wide || showCategories) {
                    val nav = if (wide) Modifier.width(240.dp) else Modifier.fillMaxWidth()
                    Column(
                        nav.fillMaxHeight().verticalScroll(rememberScrollState()).padding(12.dp),
                        verticalArrangement = Arrangement.spacedBy(5.dp),
                    ) {
                        WorkspaceSettingsSection.entries.forEach { entry ->
                            val current = entry == section
                            Surface(
                                onClick = {
                                    showCategories = false
                                    onSelect(entry)
                                },
                                color = if (current && wide) MaterialTheme.colorScheme.secondaryContainer else MaterialTheme.colorScheme.surface,
                                contentColor = if (current && wide) MaterialTheme.colorScheme.onSecondaryContainer else MaterialTheme.colorScheme.onSurface,
                                shape = MaterialTheme.shapes.medium,
                                modifier = Modifier.fillMaxWidth().semantics { selected = current && wide },
                            ) {
                                Row(
                                    Modifier.heightIn(min = 56.dp).padding(horizontal = 12.dp, vertical = 8.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Column(Modifier.weight(1f)) {
                                        Text(entry.title, style = MaterialTheme.typography.labelLarge)
                                        Text(entry.description, style = MaterialTheme.typography.bodySmall)
                                    }
                                    if (!wide) Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, null)
                                }
                            }
                        }
                    }
                }
                if (wide) VerticalDivider()
                if (wide || !showCategories) {
                    val scroll = key(section) { rememberScrollState() }
                    Column(
                        Modifier.weight(1f).fillMaxHeight().verticalScroll(scroll).padding(horizontal = 20.dp, vertical = 16.dp),
                        verticalArrangement = Arrangement.spacedBy(14.dp),
                    ) {
                        Text(section.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
                        key(section) { content() }
                    }
                }
            }
        }
    }
}

@Composable
internal fun SettingsAdvanced(title: String, content: @Composable () -> Unit) {
    var expanded by rememberSaveable { mutableStateOf(false) }
    Surface(shape = MaterialTheme.shapes.medium, color = MaterialTheme.colorScheme.surface, modifier = Modifier.fillMaxWidth()) {
        Column {
            Surface(
                onClick = { expanded = !expanded },
                color = MaterialTheme.colorScheme.surface,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Row(
                    Modifier.heightIn(min = 48.dp).padding(horizontal = 12.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(title, Modifier.weight(1f), style = MaterialTheme.typography.labelLarge)
                    Icon(
                        if (expanded) Icons.Default.ExpandLess else Icons.Default.ExpandMore,
                        if (expanded) "Collapse" else "Expand",
                    )
                }
            }
            if (expanded) {
                Column(Modifier.padding(horizontal = 12.dp, vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    content()
                }
            }
        }
    }
}
