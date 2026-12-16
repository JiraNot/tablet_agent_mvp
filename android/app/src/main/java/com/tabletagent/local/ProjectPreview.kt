package com.tabletagent.local

import android.annotation.SuppressLint
import android.graphics.Bitmap
import android.graphics.Canvas
import android.net.Uri
import android.util.Base64
import android.view.MotionEvent
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.Checkbox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import java.io.ByteArrayOutputStream
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONObject
import org.json.JSONTokener

internal class WorkspacePreview {
    var status by mutableStateOf("stopped")
        private set
    var url by mutableStateOf("")
        private set
    var logs by mutableStateOf(emptyList<String>())
        private set
    private var renewAt = 0L
    private var lastAutoOpenedProject = ""
    var change: (Boolean) -> Unit = {}

    fun reset() {
        status = "stopped"
        url = ""
        logs = emptyList()
        renewAt = 0L
    }

    suspend fun update(
        response: JSONObject,
        api: LocalApi,
        target: String,
        project: String,
        remoteUrl: String,
        accountMode: Boolean,
        canApply: () -> Boolean,
        autoOpen: () -> Unit,
    ) {
        if (!canApply()) return
        val previous = status
        status = response.optString("status", "stopped")
        val upstream = response.optString("url", "")
        if (previous != "running" && status == "running" && lastAutoOpenedProject != project) {
            autoOpen()
        }
        url = when {
            status != "running" -> ""
            upstream.isNotBlank() && accountMode -> {
                val now = android.os.SystemClock.elapsedRealtime()
                if (previous == "running" && url.isNotBlank() && now < renewAt) {
                    url
                } else {
                    val access = try { api.previewAccess(target) }
                    catch (cancelled: CancellationException) { throw cancelled }
                    catch (_: Exception) { "" }
                    if (!canApply()) return
                    renewAt = now + 20 * 60_000
                    access
                }
            }
            upstream.isNotBlank() && remoteUrl.isNotBlank() ->
                "$remoteUrl/preview/${java.net.URLEncoder.encode(target, "UTF-8")}/"
            else -> upstream
        }
        logs = response.optJSONArray("logs")?.let { values ->
            List(values.length()) { values.getString(it) }
        }.orEmpty()
    }

    fun markAutoOpened(project: String) {
        lastAutoOpenedProject = project
    }
}

@Composable
internal fun rememberWorkspacePreview(
    api: LocalApi,
    target: String,
    project: String,
    remoteUrl: String,
    accountMode: Boolean,
    online: Boolean,
    tab: Int,
    onAutoOpen: () -> Unit,
    onError: (Throwable) -> Unit,
): WorkspacePreview {
    val preview = remember { WorkspacePreview() }
    val scope = rememberCoroutineScope()
    val currentTarget by rememberUpdatedState(target)
    val currentTab by rememberUpdatedState(tab)
    suspend fun applyStatus(response: JSONObject) {
        preview.update(response, api, target, project, remoteUrl, accountMode,
            canApply = { target == currentTarget },
            autoOpen = {
                if (currentTab == 0) {
                    preview.markAutoOpened(project)
                    onAutoOpen()
                }
            })
    }
    preview.change = { start ->
        scope.launch {
            runCatching { if (start) api.previewStart(target) else api.previewStop(target) }
                .onSuccess { applyStatus(it) }
                .onFailure(onError)
        }
    }
    LaunchedEffect(api, target, remoteUrl, online, accountMode) {
        preview.reset()
        if (target.isNotBlank() && online) {
            while (isActive) {
                runCatching { api.previewStatus(target) }.onSuccess { applyStatus(it) }
                delay(if (preview.status != "stopped" || currentTab == 1 || currentTab == 2) 2_500L else 12_000L)
            }
        }
    }
    return preview
}

internal class ProjectPreviewSession {
    var sequence by mutableStateOf(0L)
    var worktree by mutableStateOf(false)
    var repository = ""
    var bookmark: PreviewBookmark? = null
}

internal data class PreviewBookmark(val sequence: Long, val path: String, val scrollY: Int)

private fun previewPath(url: String?): String? {
    val path = url?.let { Uri.parse(it).encodedPath } ?: return null
    if (path.startsWith("/_omnidev/")) return null
    val relative = if (path.startsWith("/preview/")) "/" + path.substringAfter("/preview/").substringAfter('/', "") else path
    return relative.takeIf { it.matches(Regex("/(?!/)[A-Za-z0-9_./~-]{0,180}")) &&
        "//" !in it && it.split('/').none { component -> component.startsWith('.') } }
}

@Composable
internal fun ChatProjectPreview(
    session: ProjectPreviewSession,
    api: LocalApi,
    task: String,
    project: String,
    width: Modifier,
    refreshTick: Int,
    onWebViewCreated: (WebView) -> Unit,
    onBackToChat: () -> Unit,
    onError: (Throwable) -> Unit,
    onReport: (String) -> Unit,
) {
    val sequence = session.sequence
    val bookmark = remember(sequence) { session.bookmark?.takeIf { it.sequence == sequence } }
    var url by remember(sequence) { mutableStateOf("") }
    LaunchedEffect(api, task, sequence) {
        try {
            val (entry, worktree) = api.openPreviewLink(task, sequence, bookmark?.path)
            session.worktree = worktree
            url = entry
        } catch (failure: CancellationException) {
            throw failure
        } catch (failure: Exception) {
            session.sequence = 0
            onError(failure)
            onBackToChat()
        }
    }
    if (url.isNotBlank()) {
        ProjectPreviewContent(url, api, task, bookmark, width, refreshTick, onWebViewCreated,
            onClose = { path, y ->
                if (path != null) session.bookmark = PreviewBookmark(sequence, path, y)
                session.sequence = 0
                onBackToChat()
            },
            onReport = { details, screenshot ->
                val attachment = screenshot?.let {
                    val path = api.uploadAttachment(project, "preview-${System.currentTimeMillis()}.jpg", it).getString("path")
                    "[Attachment Image: $path]\n"
                }.orEmpty()
                onReport(attachment + details)
            }, onError = onError)
    } else {
        Text("Loading the live website…", Modifier.padding(12.dp))
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ProjectPreviewContent(
    url: String,
    api: LocalApi,
    task: String,
    bookmark: PreviewBookmark?,
    width: Modifier,
    refreshTick: Int,
    onWebViewCreated: (WebView) -> Unit,
    onClose: (String?, Int) -> Unit,
    onReport: suspend (String, String?) -> Unit,
    onError: (Throwable) -> Unit,
) {
    key(url) {
        var webView by remember { mutableStateOf<WebView?>(null) }
        var canGoBack by remember { mutableStateOf(false) }
        var autoReload by remember { mutableStateOf(false) }
        var picking by remember { mutableStateOf(false) }
        var includeImage by remember { mutableStateOf(false) }
        var submitting by remember { mutableStateOf(false) }
        var pendingScroll by remember { mutableStateOf(bookmark?.scrollY) }
        var resumeScroll by remember { mutableStateOf(bookmark?.scrollY) }
        var lastBuild by remember { mutableStateOf<Double?>(null) }
        val scope = rememberCoroutineScope()
        val close = { onClose(previewPath(webView?.url), webView?.scrollY ?: 0) }
        LaunchedEffect(autoReload, webView, task) {
            val view = webView ?: return@LaunchedEffect
            if (!autoReload) { lastBuild = null; return@LaunchedEffect }
            while (true) {
                val status = try { api.task(task) } catch (cancelled: CancellationException) { throw cancelled }
                catch (_: Exception) { null }
                if (status != null) {
                    val updated = status.optDouble("updated_at")
                    if (lastBuild != null && updated != lastBuild && status.optString("mode") == "build" && status.optString("status") == "COMPLETED") {
                        view.evaluateJavascript("Boolean(window.__omnidevPreviewEdited)") { edited ->
                            if (autoReload && !picking && !submitting && edited != "true" && webView === view) {
                                pendingScroll = view.scrollY
                                view.reload()
                            }
                        }
                    }
                    lastBuild = updated
                }
                delay(3000)
            }
        }
        var handledRefresh by remember { mutableStateOf(refreshTick) }
        LaunchedEffect(refreshTick, webView) {
            val view = webView ?: return@LaunchedEffect
            if (handledRefresh != refreshTick) {
                handledRefresh = refreshTick
                pendingScroll = view.scrollY
                view.reload()
            }
        }
        BackHandler { if (canGoBack) webView?.goBack() else close() }
        Column(Modifier.fillMaxSize()) {
            FlowRow(Modifier.padding(horizontal = 8.dp)) {
                TextButton(onClick = { webView?.goBack() }, enabled = canGoBack) { Text("Back") }
                TextButton(onClick = { autoReload = !autoReload }) {
                    Text(if (autoReload) "Auto reload on" else "Auto reload off")
                }
                TextButton(onClick = { picking = !picking }, enabled = webView != null && !submitting) {
                    Text(if (picking) "Cancel selection" else "Report issue")
                }
                TextButton(onClick = close) { Text("Back to chat") }
            }
            if (picking) FlowRow {
                Text("Tap the element to add an issue to your chat draft")
                Checkbox(checked = includeImage, onCheckedChange = { includeImage = it })
                Text("Attach screenshot")
            }
            Box(Modifier.weight(1f).fillMaxSize(), contentAlignment = Alignment.TopCenter) {
                LocalPreview(url, width.fillMaxSize(), onWebViewCreated = { view ->
                    webView = view
                    onWebViewCreated(view)
                    view.setOnTouchListener(if (!picking) null else android.view.View.OnTouchListener { _, event ->
                        if (event.action == MotionEvent.ACTION_UP && !submitting) {
                            picking = false
                            submitting = true
                            val x = (event.x / view.width.coerceAtLeast(1)).coerceIn(0f, 1f)
                            val y = (event.y / view.height.coerceAtLeast(1)).coerceIn(0f, 1f)
                            val screenshot = if (includeImage) previewScreenshot(view) else null
                            view.evaluateJavascript("""
                                (() => {
                                  const parts = [];
                                  for (let el = document.elementFromPoint(innerWidth * $x, innerHeight * $y);
                                       el && el !== document.body && parts.length < 4; el = el.parentElement) {
                                    const peers = [...el.parentElement.children].filter(node => node.tagName === el.tagName);
                                    parts.unshift(el.tagName.toLowerCase() + ':nth-of-type(' + (peers.indexOf(el) + 1) + ')');
                                  }
                                  return {element: parts.join(' > ') || 'body', errors: window.__omnidevPreviewErrors || 0};
                                })()
                            """.trimIndent()) { result ->
                                scope.launch {
                                    try {
                                        val details = runCatching { JSONTokener(result).nextValue() as? JSONObject }.getOrNull()
                                        val element = details?.optString("element")?.takeIf { it.matches(Regex("[a-z0-9(): >-]{1,250}")) } ?: "page"
                                        val path = previewPath(view.url) ?: "/"
                                        val errors = details?.optInt("errors")?.coerceIn(0, 999) ?: 0
                                        onReport("Preview issue on $path\nElement: $element\nBrowser errors observed: $errors", screenshot)
                                        close()
                                    } catch (failure: CancellationException) { throw failure }
                                    catch (failure: Exception) { onError(failure) }
                                    finally { submitting = false }
                                }
                            }
                        }
                        true
                    })
                }, onNavigationChanged = { canGoBack = it }, onPageFinished = { view ->
                    if (bookmark?.path == previewPath(view.url) && resumeScroll != null) {
                        pendingScroll = resumeScroll
                        resumeScroll = null
                    }
                    pendingScroll?.let { target ->
                        view.evaluateJavascript("window.scrollTo(0, $target / devicePixelRatio)", null)
                        pendingScroll = null
                    }
                    view.evaluateJavascript("""
                        (() => {
                          if (window.__omnidevPreviewTracking) return;
                          window.__omnidevPreviewTracking = true;
                          window.__omnidevPreviewErrors = 0;
                          addEventListener('input', () => { window.__omnidevPreviewEdited = true; }, true);
                          addEventListener('error', () => { window.__omnidevPreviewErrors++; }, true);
                          addEventListener('unhandledrejection', () => { window.__omnidevPreviewErrors++; });
                        })()
                    """.trimIndent(), null)
                })
            }
        }
    }
}

private fun previewScreenshot(view: WebView): String? {
    if (view.width <= 0 || view.height <= 0) return null
    val scale = minOf(1f, 960f / maxOf(view.width, view.height))
    val bitmap = Bitmap.createBitmap((view.width * scale).toInt().coerceAtLeast(1),
        (view.height * scale).toInt().coerceAtLeast(1), Bitmap.Config.ARGB_8888)
    return try {
        view.draw(Canvas(bitmap).apply { scale(scale, scale) })
        ByteArrayOutputStream().use { bytes ->
            bitmap.compress(Bitmap.CompressFormat.JPEG, 75, bytes)
            Base64.encodeToString(bytes.toByteArray(), Base64.NO_WRAP)
        }
    } finally { bitmap.recycle() }
}

private fun Uri.webOrigin(): Triple<String?, String?, Int> =
    Triple(scheme, host, if (port != -1) port else if (scheme == "https") 443 else 80)

@SuppressLint("SetJavaScriptEnabled")
@Composable
internal fun LocalPreview(
    url: String,
    modifier: Modifier = Modifier,
    onWebViewCreated: ((WebView) -> Unit)? = null,
    onNavigationChanged: ((Boolean) -> Unit)? = null,
    onPageFinished: ((WebView) -> Unit)? = null,
) {
    val context = LocalContext.current
    val config = remember(context) { SecureRemoteBridge.load(context) }
    val target = remember(url) { Uri.parse(url) }
    val token = config.remoteToken.ifBlank { SecureDeviceToken.get(context) }
    val navigationChanged by rememberUpdatedState(onNavigationChanged)
    val pageFinished by rememberUpdatedState(onPageFinished)
    val headers = remember(token, config, target) {
        val server = Uri.parse(config.remoteUrl.ifBlank { "http://127.0.0.1:8765" })
        buildMap {
            if (config.accountSession.isNotBlank() || target.webOrigin() != server.webOrigin()) return@buildMap
            if (token.isNotBlank()) put("Authorization", "Bearer $token")
            if (config.cfClientId.isNotBlank()) put("CF-Access-Client-Id", config.cfClientId)
            if (config.cfClientSecret.isNotBlank()) put("CF-Access-Client-Secret", config.cfClientSecret)
        }
    }
    AndroidView(modifier = modifier, factory = { viewContext ->
        WebView(viewContext).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.allowFileAccess = false
            settings.allowContentAccess = false
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
                    request.isForMainFrame && request.url.webOrigin() != target.webOrigin()

                override fun doUpdateVisitedHistory(view: WebView, url: String, isReload: Boolean) {
                    navigationChanged?.invoke(view.canGoBack())
                }

                override fun onPageFinished(view: WebView, url: String) {
                    pageFinished?.invoke(view)
                }
            }
            onWebViewCreated?.invoke(this)
            loadUrl(url, headers)
        }
    }, onRelease = { it.destroy() }, update = { onWebViewCreated?.invoke(it) })
}
