package com.tabletagent.local.ui

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.material3.DropdownMenu
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.isSecondaryPressed
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.onLongClick
import androidx.compose.ui.semantics.semantics

@OptIn(ExperimentalFoundationApi::class)
@Composable
internal fun WorkspaceContextMenu(
    modifier: Modifier = Modifier,
    onClick: (() -> Unit)? = null,
    touchMenu: Boolean = true,
    menu: @Composable (() -> Unit) -> Unit,
    content: @Composable BoxScope.() -> Unit,
) {
    var expanded by remember { mutableStateOf(false) }
    val openMenu = { expanded = true }
    val currentOpenMenu by rememberUpdatedState(openMenu)
    val primaryGesture = if (!touchMenu) {
        Modifier
    } else if (onClick != null) {
        Modifier.combinedClickable(onClick = onClick, onLongClickLabel = "Show actions", onLongClick = openMenu)
    } else {
        Modifier
            .semantics {
                onLongClick(label = "Show actions") { currentOpenMenu(); true }
            }
            .pointerInput(Unit) { detectTapGestures(onLongPress = { currentOpenMenu() }) }
    }
    Box(
        modifier.pointerInput(Unit) {
            awaitPointerEventScope {
                while (true) {
                    val event = awaitPointerEvent(PointerEventPass.Initial)
                    if (event.type == PointerEventType.Press && event.buttons.isSecondaryPressed) {
                        event.changes.forEach { it.consume() }
                        currentOpenMenu()
                    }
                }
            }
        }.then(primaryGesture)
    ) {
        content()
        DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
            menu { expanded = false }
        }
    }
}
