package com.tabletagent.local

import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.Settings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.HelpOutline
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import com.tabletagent.local.runtime.AllCliAuthStatus
import com.tabletagent.local.runtime.CliAuthState
import com.tabletagent.local.runtime.CliVersions
import com.tabletagent.local.runtime.ProviderKeySummary
import com.tabletagent.local.runtime.SecureSecrets
import com.tabletagent.local.ui.AionClaudeAgentPane
import com.tabletagent.local.ui.AionClaudeSidebar
import com.tabletagent.local.ui.ClaudeCodeTopBar
import com.tabletagent.local.ui.CodeEditorWithLineNumbers
import com.tabletagent.local.ui.CoolifyDialog
import com.tabletagent.local.ui.ApprovalsInboxDialog
import com.tabletagent.local.ui.ApprovalRequestTarget
import com.tabletagent.local.ui.GitHubUnifiedAccountCard
import com.tabletagent.local.ui.SkillsDialog
import com.tabletagent.local.ui.HapticFeedbackHelper
import com.tabletagent.local.ui.HermesMemoryDialog
import com.tabletagent.local.ui.InteractivePtyTerminal
import com.tabletagent.local.ui.McpManagerDialog
import com.tabletagent.local.ui.OfficialCliCard
import com.tabletagent.local.ui.PhaseStepperBar
import com.tabletagent.local.ui.ProviderApiKeysCard
import com.tabletagent.local.ui.aionClaudeDarkScheme
import com.tabletagent.local.ui.aionClaudeLightScheme
import com.tabletagent.local.runtime.NetworkMonitor
import com.tabletagent.local.ui.StylusDrawingOverlay
import com.tabletagent.local.ui.InspectElementBottomSheet
import com.tabletagent.local.ui.InspectorJsHelper
import com.tabletagent.local.ui.InspectedElement
import com.tabletagent.local.ui.KeyboardAccessoryBar
import com.tabletagent.local.ui.StarterTemplatesDialog
import com.tabletagent.local.ui.SecurityAuditDialog
import com.tabletagent.local.ui.SettingsAdvanced
import com.tabletagent.local.ui.WorkspaceSettingsLayout
import com.tabletagent.local.ui.WorkspaceSettingsSection
import com.tabletagent.local.ui.WorkspaceContextMenu
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

class MainActivity : ComponentActivity() {
    private var accountCallback by mutableStateOf<Uri?>(null)
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.TIRAMISU) {
            if (checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
                requestPermissions(arrayOf(android.Manifest.permission.POST_NOTIFICATIONS), 101)
            }
        }
        val initToken = intent?.getStringExtra("SET_TOKEN")?.trim()
        if (!initToken.isNullOrBlank()) {
            SecureDeviceToken.save(this, initToken)
        }
        NetworkMonitor.start(this)
        accountCallback = intent?.data
        setContent { MaterialTheme(colorScheme = lightColorScheme()) {
            TabletAgentApp(accountCallback, onAccountCallbackConsumed = { accountCallback = null })
        } }
    }

    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        if (intent.data != null) {
            accountCallback = intent.data
            return
        }
        val t = intent.getStringExtra("SET_TOKEN")?.trim()
        if (!t.isNullOrBlank()) {
            SecureDeviceToken.save(this, t)
            recreate()
        }
    }
}

private fun JSONArray.objects(): List<JSONObject> = (0 until length()).map { getJSONObject(it) }

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TabletAgentApp(accountCallback: Uri? = null, onAccountCallbackConsumed: () -> Unit = {}) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var token by remember { mutableStateOf(SecureDeviceToken.get(context)) }
    var remoteConfig by remember { mutableStateOf(SecureRemoteBridge.load(context)) }
    val activeToken = remember(token, remoteConfig) {
        remoteConfig.accountSession.ifBlank { remoteConfig.remoteToken.ifBlank { token } }
    }
    val bridgePort = 8765
    val api = remember(activeToken, remoteConfig) {
        val headers = buildMap {
            if (remoteConfig.cfClientId.isNotBlank()) put("CF-Access-Client-Id", remoteConfig.cfClientId)
            if (remoteConfig.cfClientSecret.isNotBlank()) put("CF-Access-Client-Secret", remoteConfig.cfClientSecret)
        }
        LocalApi(
            deviceToken = activeToken,
            port = bridgePort,
            baseUrl = remoteConfig.remoteUrl.takeIf { it.isNotBlank() },
            extraHeaders = headers
        )
    }
    val account = rememberWorkspaceAccount(api, remoteConfig, accountCallback, onAccountCallbackConsumed) { updated ->
        SecureRemoteBridge.save(context, updated)
        remoteConfig = updated
    }
    var bridgeRuntime by remember { mutableStateOf("") }
    var tab by rememberSaveable { mutableIntStateOf(0) }
    var darkTheme by rememberSaveable { mutableStateOf(false) }
    var sidebarOpen by rememberSaveable { mutableStateOf(true) }
    var isNewChatMode by rememberSaveable { mutableStateOf(false) }
    var splitRatio by rememberSaveable { mutableFloatStateOf(0.50f) }
    var cloningProject by remember { mutableStateOf(false) }
    var online by remember { mutableStateOf(false) }
    var projects by remember { mutableStateOf<List<JSONObject>>(emptyList()) }
    var selectedProject by rememberSaveable { mutableStateOf("") }
    var showArchivedConversations by remember(selectedProject) { mutableStateOf(false) }
    var archivedConversations by remember(selectedProject) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var conversationChangeInProgress by remember { mutableStateOf(false) }
    val repositories = projects.firstOrNull { it.optString("name") == selectedProject }
        ?.optJSONArray("repositories")
        ?.let { names -> List(names.length()) { names.getString(it) } }
        .orEmpty()
    var repoSelection by remember(selectedProject) { mutableStateOf("") }
    val repoFolder = repoSelection.takeIf { it in repositories } ?: repositories.firstOrNull().orEmpty()
    val toolProject = if (repoFolder.isEmpty()) selectedProject else "$selectedProject~$repoFolder"
    val activeToolProject by rememberUpdatedState(toolProject)
    var tasks by remember { mutableStateOf<List<JSONObject>>(emptyList()) }
    var selectedTask by rememberSaveable { mutableStateOf("") }
    var events by remember { mutableStateOf<List<JSONObject>>(emptyList()) }
    var liveStream by remember { mutableStateOf<JSONObject?>(null) }
    var approvals by remember { mutableStateOf<List<JSONObject>>(emptyList()) }
    var eventCursor by remember { mutableIntStateOf(0) }
    val chatHistoryCache = remember(context) { ChatHistoryCache(context.cacheDir) }
    val historyScope = remember(remoteConfig.remoteUrl, activeToken, account.enabled, account.signedIn) {
        activeToken.takeIf { it.isNotBlank() && (!account.enabled || account.signedIn) }
            ?.let { chatCacheScope(remoteConfig.remoteUrl, it) }
    }
    var displayedHistoryScope by remember { mutableStateOf<String?>(null) }
    var restoredRecentChat by remember(historyScope) { mutableStateOf(false) }
    var hasCachedHistory by remember(historyScope, selectedProject, selectedTask) { mutableStateOf(false) }
    var reloadHistory by remember(historyScope, selectedProject, selectedTask) { mutableStateOf(false) }
    var previewUrl by remember { mutableStateOf("") }
    var previewRenewAt by remember { mutableLongStateOf(0L) }
    var previewState by remember { mutableStateOf("stopped") }
    var previewLogs by remember { mutableStateOf<List<String>>(emptyList()) }
    var files by remember { mutableStateOf<List<JSONObject>>(emptyList()) }
    var filesProject by remember { mutableStateOf("") }
    var fileDir by rememberSaveable { mutableStateOf(".") }
    var filesDir by remember { mutableStateOf("") }
    var filesRefresh by remember { mutableIntStateOf(0) }
    var fileRequest by remember { mutableIntStateOf(0) }
    var fileName by remember { mutableStateOf("") }
    var fileBody by remember { mutableStateOf("") }
    var error by remember { mutableStateOf("") }
    val notify: (Throwable) -> Unit = { 
        if (it !is kotlin.coroutines.cancellation.CancellationException) {
            error = it.message ?: it.javaClass.simpleName 
        }
    }
    var createDialog by remember { mutableStateOf(false) }
    var groupDialog by remember { mutableStateOf(false) }
    var showTemplatesDialog by remember { mutableStateOf(false) }
    var isLaunchingTemplate by remember { mutableStateOf(false) }
    val isInternetConnected by NetworkMonitor.isOnline.collectAsState()
    var previousCloudAgent by rememberSaveable { mutableStateOf("codex") }
    val deviceDiagnostics = remember(api) { DeviceDiagnosticsState() }
    var settingsSection by rememberSaveable { mutableStateOf(WorkspaceSettingsSection.Connection) }
    var settingsReturnTab by rememberSaveable { mutableIntStateOf(0) }

    fun openSettings(section: WorkspaceSettingsSection = WorkspaceSettingsSection.Connection) {
        if (tab != 4) settingsReturnTab = tab
        settingsSection = section
        tab = 4
    }
    var gitReviewInitialTab by remember { mutableIntStateOf(0) }
    var gitRevision by remember { mutableIntStateOf(0) }
    var commitStatus by remember(api, toolProject, online, selectedTask) { mutableStateOf<JSONObject?>(null) }
    val taskStatusForGit = tasks.firstOrNull { it.optString("id") == selectedTask }?.optString("status")
    LaunchedEffect(api, toolProject, online, selectedTask, taskStatusForGit, gitRevision) {
        commitStatus = null
        if (online && toolProject.isNotBlank() && taskStatusForGit == "COMPLETED") {
            while (isActive) {
                commitStatus = try {
                    api.gitStatus(toolProject)
                } catch (e: kotlinx.coroutines.CancellationException) {
                    throw e
                } catch (_: Exception) {
                    null
                }
                delay(5_000)
            }
        }
    }
    var gitReviewDialog by remember { mutableStateOf(false) }
    var showCoolifyDialog by remember { mutableStateOf(false) }
    var showApprovalsInbox by remember { mutableStateOf(false) }
    var showSkillsDialog by remember { mutableStateOf(false) }
    var showMcpDialog by remember { mutableStateOf(false) }
    var showSlmManagerDialog by remember { mutableStateOf(false) }
    var pickerExpanded by remember { mutableStateOf(false) }
    val chatDrafts = remember(context) { ChatDrafts(context) }
    val draftAccount = if (account.enabled) account.id.ifBlank { "account-pending" } else ""
    var prompt by chatDrafts.conversation(selectedProject, selectedTask, draftAccount)
    LaunchedEffect(account.enabled, account.signedIn) {
        if (account.enabled && !account.signedIn) {
            projects = emptyList()
            tasks = emptyList()
            events = emptyList()
            approvals = emptyList()
            archivedConversations = emptyList()
            selectedProject = ""
            selectedTask = ""
            fileBody = ""
            fileName = ""
            previewUrl = ""
            previewState = "stopped"
        }
    }
    var mode by rememberSaveable { mutableStateOf("plan") }
    var availableAgents by remember { mutableStateOf<List<JSONObject>>(emptyList()) }
    var selectedAgent by rememberSaveable { mutableStateOf("codex") }
    var selectedModel by rememberSaveable { mutableStateOf("default") }

    LaunchedEffect(isInternetConnected) {
        if (!isInternetConnected) {
            if (selectedAgent != "local_slm") {
                previousCloudAgent = selectedAgent
                selectedAgent = "local_slm"
                selectedModel = "qwen2.5-coder-1.5b"
            }
        } else {
            if (selectedAgent == "local_slm" && previousCloudAgent != "local_slm") {
                selectedAgent = previousCloudAgent
                selectedModel = "default"
            }
        }
    }
    val isRuntimeReady = remember(remoteConfig, online) { online && remoteConfig.remoteUrl.isNotBlank() }
    var cliVersions by remember { mutableStateOf<CliVersions?>(null) }
    var installingCli by remember { mutableStateOf<String?>(null) }
    var cliAuthStatus by remember { mutableStateOf(AllCliAuthStatus()) }
    var keySummary by remember { mutableStateOf(SecureSecrets.getSummary(context)) }
    var authBusy by remember { mutableStateOf(false) }
    var detectedApks by remember(selectedProject, api) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var downloadingApk by remember { mutableStateOf(false) }
    var apkInstallError by remember { mutableStateOf("") }
    var pendingApkPath by rememberSaveable { mutableStateOf("") }
    var pendingApkProject by rememberSaveable { mutableStateOf("") }
    var hermesMemoryData by remember { mutableStateOf<JSONObject?>(null) }
    var showHermesMemoryDialog by remember { mutableStateOf(false) }
    var showGitHubSignInDialog by remember { mutableStateOf(false) }
    var showImageGenDialog by remember { mutableStateOf(false) }
    var cliSignInDialogTarget by remember { mutableStateOf<String?>(null) }
    var autoOpenedPreviewProject by remember { mutableStateOf("") }

    val refreshServerAuthAndSecrets: suspend () -> Unit = {
        runCatching {
            val auth = api.serverAuthStatus()
            val codexObj = auth.optJSONObject("codex") ?: JSONObject()
            val claudeObj = auth.optJSONObject("claude") ?: JSONObject()
            val agyObj = auth.optJSONObject("agy") ?: JSONObject()
            val ghObj = auth.optJSONObject("github") ?: JSONObject()
            cliAuthStatus = AllCliAuthStatus(
                codex = CliAuthState(
                    signedIn = codexObj.optBoolean("signed_in", false),
                    label = codexObj.optString("label", "Codex CLI"),
                    detail = codexObj.optString("detail", "")
                ),
                agy = CliAuthState(
                    signedIn = agyObj.optBoolean("signed_in", false),
                    label = agyObj.optString("label", "AGY CLI"),
                    detail = agyObj.optString("detail", "")
                ),
                claude = CliAuthState(
                    signedIn = claudeObj.optBoolean("signed_in", false),
                    label = claudeObj.optString("label", "Claude CLI"),
                    detail = claudeObj.optString("detail", "")
                ),
                github = CliAuthState(
                    signedIn = ghObj.optBoolean("signed_in", false),
                    label = ghObj.optString("label", "GitHub"),
                    detail = ghObj.optString("detail", "")
                ),
                loaded = true
            )
        }
        runCatching {
            val sec = api.serverSecrets()
            val keysObj = sec.optJSONObject("keys") ?: JSONObject()
            val localSum = SecureSecrets.getSummary(context)
            keySummary = localSum.copy(
                openAiConfigured = localSum.openAiConfigured || (keysObj.optJSONObject("OPENAI_API_KEY")?.optBoolean("configured") == true),
                openAiHint = localSum.openAiHint.ifBlank { keysObj.optJSONObject("OPENAI_API_KEY")?.optString("hint", "") ?: "" },
                anthropicConfigured = localSum.anthropicConfigured || (keysObj.optJSONObject("ANTHROPIC_API_KEY")?.optBoolean("configured") == true),
                anthropicHint = localSum.anthropicHint.ifBlank { keysObj.optJSONObject("ANTHROPIC_API_KEY")?.optString("hint", "") ?: "" },
                geminiConfigured = localSum.geminiConfigured || (keysObj.optJSONObject("GEMINI_API_KEY")?.optBoolean("configured") == true),
                geminiHint = localSum.geminiHint.ifBlank { keysObj.optJSONObject("GEMINI_API_KEY")?.optString("hint", "") ?: "" },
                githubConfigured = localSum.githubConfigured || (keysObj.optJSONObject("GITHUB_TOKEN")?.optBoolean("configured") == true),
                githubHint = localSum.githubHint.ifBlank { keysObj.optJSONObject("GITHUB_TOKEN")?.optString("hint", "") ?: "" },
                githubUser = sec.optString("github_user", "").ifBlank { localSum.githubUser },
                githubEmail = sec.optString("github_email", "").ifBlank { localSum.githubEmail },
                coolifyConfigured = localSum.coolifyConfigured || (keysObj.optJSONObject("COOLIFY_TOKEN")?.optBoolean("configured") == true),
                coolifyUrl = sec.optString("coolify_url", "").ifBlank { localSum.coolifyUrl },
                coolifyTokenHint = localSum.coolifyTokenHint.ifBlank { keysObj.optJSONObject("COOLIFY_TOKEN")?.optString("hint", "") ?: "" }
            )
        }
        runCatching {
            val ops = api.serverOps()
            val clis = ops.optJSONObject("clis") ?: JSONObject()
            val details = ops.optJSONObject("cli_details")
            fun installed(name: String): String? = if (clis.optBoolean(name)) {
                details?.optJSONObject(name)?.optString("version").orEmpty()
                    .ifBlank { "Installed on server · version unavailable" }
            } else null
            cliVersions = CliVersions(
                git = ops.optString("git_version").ifBlank { "Git" },
                codex = installed("codex"),
                agy = installed("agy"),
                claude = installed("claude"),
            )
        }
    }
    LaunchedEffect(online, activeToken, remoteConfig.remoteUrl) {
        if (online && activeToken.isNotBlank()) {
            refreshServerAuthAndSecrets()
        }
    }

    LaunchedEffect(Unit) {
        withContext(Dispatchers.IO) { cleanExpiredApkDownloads(context.cacheDir) }
    }

    fun downloadAndInstallApk(project: String, apkPath: String) {
        if (downloadingApk) return
        val advertisedApk = detectedApks.firstOrNull { it.optString("path") == apkPath }
        downloadingApk = true
        scope.launch {
            try {
                val currentApks = api.listApks(project).objects().sortedByDescending { it.optDouble("updated_at", 0.0) }
                if (project == selectedProject) detectedApks = currentApks
                val latestApk = currentApks.firstOrNull()
                val versionChanged = advertisedApk != null && listOf("version_name", "version_code").any { field ->
                    !advertisedApk.isNull(field) && advertisedApk.optString(field) != latestApk?.optString(field)
                }
                if (latestApk == null || latestApk.optString("path") != apkPath || versionChanged) {
                    throw java.io.IOException("The available APK changed. Select Install APK again after the list refreshes.")
                }
                val expectedSize = latestApk.optLong("size_bytes").takeIf { it > 0 }
                    ?: throw java.io.IOException("The APK is empty. Rebuild it, then try again.")
                val targetFile = withContext(Dispatchers.IO) {
                    val pending = java.io.File.createTempFile("install_", ".apk", context.cacheDir)
                    val latest = java.io.File(context.cacheDir, "install_latest.apk")
                    try {
                        api.downloadFile(project, apkPath, expectedSize) { pending.outputStream() }
                        val packageInfo = context.packageManager.getPackageArchiveInfo(pending.path, 0)
                            ?: throw java.io.IOException("Android could not read this APK. Rebuild the app and try again.")
                        val expectedCode = latestApk.optLong("version_code", -1)
                        val expectedName = latestApk.optString("version_name", "")
                        if ((expectedCode >= 0 && androidx.core.content.pm.PackageInfoCompat.getLongVersionCode(packageInfo) != expectedCode)
                            || (expectedName.isNotBlank() && !latestApk.isNull("version_name") && packageInfo.versionName != expectedName)
                        ) {
                            throw java.io.IOException("The APK version changed during download. Refresh and try again.")
                        }
                        if (packageInfo.packageName == context.packageName) {
                            val installed = context.packageManager.getPackageInfo(context.packageName, 0)
                            val archiveCode = androidx.core.content.pm.PackageInfoCompat.getLongVersionCode(packageInfo)
                            val installedCode = androidx.core.content.pm.PackageInfoCompat.getLongVersionCode(installed)
                            if (archiveCode < installedCode) {
                                throw java.io.IOException("This APK is Build $archiveCode. Build $installedCode is already installed.")
                            }
                        }
                        if (!pending.renameTo(latest)) throw java.io.IOException("Could not save the downloaded APK")
                        latest
                    } finally {
                        pending.delete()
                    }
                }
                val uri = androidx.core.content.FileProvider.getUriForFile(
                    context, "${context.packageName}.fileprovider", targetFile
                )
                val intent = Intent(Intent.ACTION_VIEW).apply {
                    setDataAndType(uri, "application/vnd.android.package-archive")
                    clipData = ClipData.newRawUri("APK", uri)
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                }
                if (project == selectedProject) context.startActivity(intent)
            } catch (e: ActivityNotFoundException) {
                apkInstallError = "Android's package installer is unavailable. Save the APK from Files and open it in your file manager."
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: Exception) {
                apkInstallError = e.message ?: "The APK could not be downloaded or opened."
            } finally {
                downloadingApk = false
            }
        }
    }
    val apkInstallSettings = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        val project = pendingApkProject
        val path = pendingApkPath
        pendingApkProject = ""
        pendingApkPath = ""
        if (path.isNotBlank() && project == selectedProject) {
            if (context.packageManager.canRequestPackageInstalls()) downloadAndInstallApk(project, path)
            else apkInstallError = "Allow OmniDev Tablet to install apps in Android's Install unknown apps settings, then try again."
        }
    }
    val launchInstallApk: (String) -> Unit = install@{ apkPath ->
        if (downloadingApk || pendingApkPath.isNotEmpty() || selectedProject.isBlank() || apkPath.isBlank()) return@install
        if (context.packageManager.canRequestPackageInstalls()) {
            downloadAndInstallApk(selectedProject, apkPath)
        } else {
            pendingApkProject = selectedProject
            pendingApkPath = apkPath
            try {
                apkInstallSettings.launch(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.fromParts("package", context.packageName, null)))
            } catch (e: ActivityNotFoundException) {
                pendingApkProject = ""
                pendingApkPath = ""
                apkInstallError = "Android could not open install permissions. Look for Install unknown apps in device settings."
            }
        }
    }
    if (apkInstallError.isNotEmpty()) {
        AlertDialog(
            onDismissRequest = { apkInstallError = "" },
            title = { Text("Can't install APK") },
            text = { Text(apkInstallError) },
            confirmButton = { TextButton(onClick = { apkInstallError = "" }) { Text("OK") } }
        )
    }

    val doExportProject: () -> Unit = {
        scope.launch {
            runCatching {
                val res = api.exportProject(selectedProject, false)
                val path = res.optString("zip_path")
                val bytes = res.optLong("size_bytes", 0)
                val mb = String.format(java.util.Locale.US, "%.1f MB", bytes / (1024.0 * 1024.0))
                error = "Project exported: $path ($mb)"
            }.onFailure { notify(it) }
        }
    }

    val doViewMemory: () -> Unit = {
        scope.launch {
            runCatching {
                val mem = api.hermesMemory(selectedProject)
                hermesMemoryData = mem
                showHermesMemoryDialog = true
            }.onFailure { notify(it) }
        }
    }

    val imageProject = selectedProject
    val uploadAttachmentHandler: suspend (String, String) -> String? = remember(api, imageProject) {
        { fname, base64 ->
            api.uploadAttachment(imageProject, fname, base64).optString("path").takeIf(String::isNotBlank)
        }
    }

    val loadWorkspaceImage: suspend (String) -> ByteArray = remember(api, imageProject) {
        { path -> api.readWorkspaceImage(imageProject, path, 25L * 1024L * 1024L) }
    }

    val applyCodeHandler: (String, String) -> Unit = { path, code ->
        scope.launch {
            runCatching {
                if (repositories.isEmpty()) {
                    api.gitCheckpoint(selectedProject, "apply-to-file")
                } else {
                    val folder = path.substringBefore('/')
                    if (folder in repositories) api.gitCheckpoint("$selectedProject~$folder", "apply-to-file")
                }
                api.saveFile(selectedProject, path, code, createDirs = true)
            }.onSuccess {
                error = "Applied code to $path (Git checkpoint saved)"
            }.onFailure { notify(it) }
        }
    }

    val openFileInWorkspaceHandler: (String) -> Unit = { path ->
        scope.launch {
            runCatching { api.file(selectedProject, path) }
                .onSuccess {
                    fileName = path
                    fileBody = it.optString("content", "")
                    tab = 3
                }
                .onFailure { notify(it) }
        }
    }

    suspend fun submitChatPrompt(textToSend: String, checkCoolify: Boolean = false): Boolean {
        val cleanText = textToSend.trim()
        val project = selectedProject
        if (cleanText.isBlank() || !online || activeToken.isBlank() || project.isBlank()) return false

        val originalConversation = selectedTask
        val draft = chatDrafts.conversation(project, originalConversation, draftAccount)
        val originalDraft = draft.text
        val taskMode = if (checkCoolify) "plan" else mode
        val response = try {
            api.startTask(
                project, cleanText, taskMode, selectedAgent,
                if (selectedModel == "default") "" else selectedModel,
                if (isNewChatMode) "" else originalConversation,
                queueIfBusy = !checkCoolify && originalConversation.isNotBlank(),
                previewRepository = repoFolder,
            )
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            notify(e)
            return false
        }

        val taskId = response.getString("id")
        if (!checkCoolify && draft.text == originalDraft) draft.text = ""
        if (selectedProject == project && selectedTask == originalConversation) {
            if (checkCoolify && originalConversation.isBlank() && draft.text.isNotBlank()) {
                val reportDraft = chatDrafts.conversation(project, taskId, draftAccount)
                if (reportDraft.text.isBlank()) {
                    reportDraft.text = draft.text
                    draft.text = ""
                }
            }
            selectedTask = taskId
            isNewChatMode = false
            error = ""
        }
        if (response.optBoolean("queued")) {
            Toast.makeText(context, "Message queued", Toast.LENGTH_SHORT).show()
        } else {
            runCatching { AgentForegroundService.start(context, taskId, project, taskMode.uppercase(), cleanText) }
                .onFailure { notify(it) }
        }
        scope.launch {
            runCatching { api.tasks(project).objects() }.onSuccess { refreshed ->
                if (selectedProject == project) tasks = refreshed
            }.onFailure { notify(it) }
        }
        return true
    }
    val sendPromptHandler: suspend (String) -> Boolean = { submitChatPrompt(it) }
    var queueDialogTask by remember(selectedProject, selectedTask) { mutableStateOf("") }
    if (queueDialogTask.isNotEmpty()) {
        val taskId = queueDialogTask
        val project = selectedProject
        ChatQueueDialog(
            api = api,
            taskId = taskId,
            onDismiss = { queueDialogTask = "" },
            onChanged = {
                val refreshed = api.tasks(project).objects()
                if (selectedProject == project) tasks = refreshed
            },
            onRun = { task ->
                AgentForegroundService.start(context, taskId, project, task.optString("mode").uppercase(), "Run queued message")
            },
        )
    }

    var continuingBrowserRequest by remember { mutableStateOf(false) }
    var answeringQuestion by remember { mutableStateOf(false) }
    val onAnswerQuestion: (Long, Int?, String?) -> Unit = { seq, choice, answer ->
        if (online && selectedTask.isNotBlank() && !answeringQuestion) {
            val taskId = selectedTask
            val project = selectedProject
            answeringQuestion = true
            scope.launch {
                try {
                    val task = api.answerQuestion(taskId, seq, choice, answer)
                    if (choice != null || answer != null) {
                        AgentForegroundService.start(context, taskId, project, task.optString("mode").uppercase(), "Continue after answer")
                    }
                    val refreshed = api.tasks(project).objects()
                    if (selectedProject == project) tasks = refreshed
                } catch (e: Exception) {
                    notify(e)
                } finally {
                    answeringQuestion = false
                }
            }
        }
    }
    var showRunProfiles by rememberSaveable { mutableStateOf(false) }
    var sharedPreviewSequence by rememberSaveable { mutableLongStateOf(0) }
    var sharedPreviewTask by rememberSaveable { mutableStateOf("") }
    val previewLinkTask by rememberUpdatedState(selectedTask)
    var previewLinkUrl by remember(selectedTask) { mutableStateOf("") }
    val openPreviewLink: (Long) -> Unit = { sequence ->
        val task = selectedTask
        scope.launch {
            runCatching { api.openPreviewLink(task, sequence) }
                .onSuccess { if (previewLinkTask == task) previewLinkUrl = it }
                .onFailure { if (previewLinkTask == task) notify(it) }
        }
    }
    val onSharedPreview: (Long) -> Unit = { seq ->
        sharedPreviewTask = selectedTask
        sharedPreviewSequence = seq
    }
    val onBrowserContinue: (Long) -> Unit = { seq ->
        if (online && selectedTask.isNotBlank() && !continuingBrowserRequest) {
            val taskId = selectedTask
            val project = selectedProject
            continuingBrowserRequest = true
            scope.launch {
                try {
                    val task = api.continueBrowserRequest(taskId, seq)
                    AgentForegroundService.start(context, taskId, project, task.optString("mode").uppercase(), "Continue after browser step")
                    if (selectedProject == project) tasks = api.tasks(project).objects()
                } catch (e: Exception) {
                    notify(e)
                } finally {
                    continuingBrowserRequest = false
                }
            }
        }
    }

    LaunchedEffect(selectedProject, showArchivedConversations, activeToken) {
        val project = selectedProject
        if (showArchivedConversations && project.isNotBlank() && activeToken.isNotBlank()) {
            runCatching { api.tasks(project, archived = true).objects() }
                .onSuccess { if (selectedProject == project) archivedConversations = it }
                .onFailure { if (it !is kotlinx.coroutines.CancellationException) notify(it) }
        }
    }

    fun manageConversation(taskId: String, archived: Boolean?) {
        val project = selectedProject
        if (conversationChangeInProgress || project.isBlank()) return
        conversationChangeInProgress = true
        scope.launch {
            try {
                if (archived == null) api.deleteConversation(taskId) else api.archiveConversation(taskId, archived)
                if (archived != false) historyScope?.let { owner ->
                    withContext(Dispatchers.IO) { chatHistoryCache.remove(owner, project, taskId) }
                }
                if (selectedProject != project) return@launch
                if (selectedTask == taskId) {
                    selectedTask = ""
                    isNewChatMode = true
                    events = emptyList()
                    eventCursor = 0
                    liveStream = null
                    approvals = emptyList()
                }
                val visible = api.tasks(project).objects()
                val archivedRows = if (showArchivedConversations) api.tasks(project, archived = true).objects() else emptyList()
                if (selectedProject == project) {
                    tasks = visible
                    if (showArchivedConversations) archivedConversations = archivedRows
                }
            } catch (cancelled: kotlinx.coroutines.CancellationException) {
                throw cancelled
            } catch (failure: Exception) {
                notify(failure)
            } finally {
                conversationChangeInProgress = false
            }
        }
    }

    fun respondToChatApproval(approvalId: String, allow: Boolean) {
        val taskId = selectedTask
        if (approvals.none { it.optString("id") == approvalId && it.optString("task_id") == taskId }) return
        scope.launch {
            runCatching {
                api.respondApproval(taskId, approvalId, allow)
                val updated = api.approvals(taskId).objects()
                if (selectedTask == taskId) approvals = updated
            }.onFailure { notify(it) }
        }
    }

    val proceedPlanHandler: () -> Unit = {
        if (online && activeToken.isNotBlank() && selectedProject.isNotBlank() && selectedTask.isNotBlank()) {
            mode = "build"
            val execPrompt = "Proceed with the approved plan and implement all steps."
            scope.launch {
                try {
                    val t = api.startTask(
                        selectedProject,
                        execPrompt,
                        "build",
                        selectedAgent,
                        if (selectedModel == "default") "" else selectedModel,
                        selectedTask
                    )
                    val taskId = t.getString("id")
                    selectedTask = taskId
                    isNewChatMode = false
                    AgentForegroundService.start(context, taskId, selectedProject, "BUILD", execPrompt)
                    error = ""
                    tasks = api.tasks(selectedProject).objects()
                } catch (e: Exception) { notify(e) }
            }
        }
    }

    val retryLastPromptHandler: () -> Unit = {
        val lastPrompt = events.lastOrNull {
            it.optString("kind") == "user"
        }?.optString("message", "")
            ?.ifBlank { null }
            ?: tasks.firstOrNull { it.optString("id") == selectedTask }?.optString("prompt", "")
            ?: ""
        if (lastPrompt.isNotBlank() && online && activeToken.isNotBlank() && selectedProject.isNotBlank()) {
            scope.launch {
                try {
                    val continueTid = if (isNewChatMode) "" else selectedTask
                    val t = api.startTask(
                        selectedProject,
                        lastPrompt,
                        mode,
                        selectedAgent,
                        if (selectedModel == "default") "" else selectedModel,
                        continueTid
                    )
                    val taskId = t.getString("id")
                    selectedTask = taskId
                    isNewChatMode = false
                    AgentForegroundService.start(context, taskId, selectedProject, mode.uppercase(), lastPrompt)
                    error = ""
                    tasks = api.tasks(selectedProject).objects()
                } catch (e: Exception) { notify(e) }
            }
        }
    }

    LaunchedEffect(Unit) {
        if (remoteConfig.remoteUrl.isBlank()) {
            tab = 4
        }
    }

    // Reconnect/poll on-device: throttled and non-mutating on identical snapshots to prevent scroll lag.
    var pollTick by remember { mutableIntStateOf(0) }
    var lastTasksRaw by remember { mutableStateOf("") }
    var lastProjectsRaw by remember { mutableStateOf("") }
    var lastApprovalsRaw by remember { mutableStateOf("") }
    val activeRunningTasks = remember { mutableSetOf<String>() }
    val notifiedCompletedTasks = remember { mutableSetOf<String>() }
    val notifiedApprovalIds = remember { mutableSetOf<String>() }
    LaunchedEffect(historyScope, api, selectedProject, selectedTask, reloadHistory) {
        val owner = historyScope
        val project = selectedProject
        val taskId = selectedTask
        if (displayedHistoryScope != owner) {
            val previous = displayedHistoryScope
            displayedHistoryScope = owner
            online = false
            projects = emptyList()
            tasks = emptyList()
            events = emptyList()
            approvals = emptyList()
            liveStream = null
            lastProjectsRaw = ""
            if (previous != null) {
                withContext(Dispatchers.IO) { chatHistoryCache.remove(previous) }
                if (selectedProject == project && selectedTask == taskId && project.isNotBlank()) {
                    selectedProject = ""
                    selectedTask = ""
                    return@LaunchedEffect
                }
            }
        }
        if (!reloadHistory) events = emptyList()
        liveStream = null
        approvals = emptyList()
        eventCursor = 0
        val restoreRecent = !restoredRecentChat && !isNewChatMode && project.isBlank() && taskId.isBlank()
        restoredRecentChat = true
        if (owner != null && !reloadHistory && (restoreRecent || (project.isNotBlank() && taskId.isNotBlank()))) {
            val snapshot = withContext(Dispatchers.IO) {
                ChatHistorySnapshot.decode(chatHistoryCache.read(owner, project.ifBlank { null }, taskId.ifBlank { null }))
            }
            if (selectedProject != project || selectedTask != taskId) return@LaunchedEffect
            if (snapshot != null) {
                val snapshotTask = snapshot.task.optString("id")
                if (restoreRecent && !isNewChatMode) {
                    selectedProject = snapshot.project
                    selectedTask = snapshotTask
                    return@LaunchedEffect
                }
                if (snapshot.project == project && snapshotTask == taskId) {
                    if (tasks.none { it.optString("id") == taskId }) tasks = listOf(snapshot.task)
                    events = snapshot.events
                    eventCursor = snapshot.cursor
                    hasCachedHistory = true
                }
            }
        }
        pollTick = 0
        lastTasksRaw = ""
        lastApprovalsRaw = ""
        var lastEventTaskVersion = ""
        var lastEventCheck = 0L
        var savedCursor = 0
        var savedTaskVersion = ""
        while (isActive) {
            val healthObj = api.healthInfo()
            val isOnline = healthObj != null
            if (!isOnline || owner == null) online = isOnline
            val rt = healthObj?.optString("runtime", "") ?: ""
            if (bridgeRuntime != rt) bridgeRuntime = rt
            if (isOnline && owner != null) {
                try {
                    if (availableAgents.isEmpty() || pollTick % 10 == 0) {
                        runCatching {
                            val arr = api.agents()
                            val refreshed = arr.objects()
                            if (availableAgents.map { it.toString() } != refreshed.map { it.toString() }) {
                                availableAgents = refreshed
                            }
                        }
                    }
                    if (projects.isEmpty() || pollTick % 6 == 0) {
                        val projArr = api.projects()
                        val projRaw = projArr.toString()
                        if (projRaw != lastProjectsRaw) {
                            lastProjectsRaw = projRaw
                            projects = projArr.objects()
                        }
                        if (project.isNotBlank() && projects.none { it.optString("name") == project }) {
                            withContext(Dispatchers.IO) { chatHistoryCache.remove(owner, project) }
                            if (selectedProject != project || selectedTask != taskId) return@LaunchedEffect
                            selectedProject = projects.firstOrNull()?.optString("name").orEmpty()
                            selectedTask = ""
                            return@LaunchedEffect
                        }
                        if (selectedProject.isBlank() && projects.isNotEmpty()) {
                            selectedProject = projects.first().getString("name")
                            return@LaunchedEffect
                        }
                    }
                    if (selectedProject.isNotBlank()) {
                        if (pollTick % 5 == 0) {
                            runCatching { api.listApks(selectedProject).objects().sortedByDescending { it.optDouble("updated_at", 0.0) } }
                                .onSuccess { detectedApks = it }
                        }
                        val tasksArr = api.tasks(selectedProject)
                        if (selectedProject != project || selectedTask != taskId) return@LaunchedEffect
                        online = true
                        val tasksRaw = tasksArr.toString()
                        if (tasksRaw != lastTasksRaw) {
                            lastTasksRaw = tasksRaw
                            tasks = tasksArr.objects()
                        }
                        val activeTask = tasks.firstOrNull {
                            it.optString("status") in listOf("QUEUED", "PLANNING", "WAITING_APPROVAL", "EXECUTING", "VERIFYING", "REPAIRING")
                        }
                        if (!isNewChatMode && selectedTask.isBlank() && tasks.isNotEmpty()) {
                            selectedTask = (activeTask ?: tasks.first()).optString("id")
                            return@LaunchedEffect
                        }
                        if (activeTask != null) {
                            val atid = activeTask.optString("id")
                            if (atid.isNotBlank()) activeRunningTasks.add(atid)
                            AgentForegroundService.update(
                                context,
                                atid,
                                activeTask.optString("status"),
                                activeTask.optString("prompt")
                            )
                        } else if (tasks.isNotEmpty() && tasks.all { it.optString("status") in listOf("PLANNED", "COMPLETED", "NEEDS_VERIFICATION", "FAILED", "CANCELLED", "BLOCKED_SETUP", "INTERRUPTED") }) {
                            AgentForegroundService.stop(context)
                        }

                        // Check for task completion alerts and haptic feedback
                        for (t in tasks) {
                            val tid = t.optString("id")
                            val tStatus = t.optString("status")
                            if (tid in activeRunningTasks && tStatus in listOf("PLANNED", "COMPLETED", "NEEDS_VERIFICATION", "FAILED")) {
                                if (tid !in notifiedCompletedTasks) {
                                    notifiedCompletedTasks.add(tid)
                                    activeRunningTasks.remove(tid)
                                    AgentForegroundService.notifyTaskCompleted(context, selectedProject, tid, tStatus, t.optString("prompt"))
                                }
                            }
                        }

                        val chatTask = tasks.firstOrNull { it.optString("id") == taskId }
                        if (taskId.isNotBlank() && chatTask == null) {
                            withContext(Dispatchers.IO) { chatHistoryCache.remove(owner, project, taskId) }
                            if (selectedProject != project || selectedTask != taskId) return@LaunchedEffect
                            selectedTask = ""
                            return@LaunchedEffect
                        }
                        val taskVersion = chatTask?.let {
                            "${it.optString("status")}:${it.optString("updated_at")}:${it.optInt("queued_count")}"
                        }.orEmpty()
                        val activeChat = activeTask?.optString("id") == taskId
                        val now = android.os.SystemClock.elapsedRealtime()
                        if (chatTask != null && (activeChat || taskVersion != lastEventTaskVersion ||
                                now - lastEventCheck >= 60_000L)) {
                            val eventTask = selectedTask
                            val eventProject = selectedProject
                            var keepPaging = true
                            while (keepPaging) {
                                val page = api.eventsPage(eventTask, eventCursor)
                                if (selectedTask != eventTask || selectedProject != eventProject) return@LaunchedEffect
                                if (reloadHistory && hasCachedHistory) {
                                    events = emptyList()
                                    hasCachedHistory = false
                                }
                                val fresh = page.optJSONArray("events")?.objects() ?: emptyList()
                                val gap = page.optBoolean("gap_detected", false)
                                val prefix = if (gap) {
                                    listOf(JSONObject().put("seq", -1).put("kind", "log").put("message", "Event history gap detected after reconnect; showing retained events."))
                                } else emptyList()
                                if (fresh.isNotEmpty() || gap) {
                                    if (fresh.isNotEmpty()) {
                                        eventCursor = fresh.last().optInt("seq", eventCursor)
                                    }
                                    val merged = events + prefix + fresh
                                    events = if (merged.size > 600) {
                                        val importantKinds = setOf("user", "message", "thought", "reasoning", "error", "coolify_report", "user.question", "question.cancelled", "browser.request", "plan.artifact", "preview.handoff", "preview.dismissed", "preview.link")
                                        val important = merged.filter { it.optString("kind").lowercase() in importantKinds }
                                        val others = merged.filter { it.optString("kind").lowercase() !in importantKinds }.takeLast(250)
                                        (important + others).sortedBy { it.optInt("seq", 0) }
                                    } else {
                                        merged
                                    }
                                }
                                liveStream = page.optJSONObject("live_stream")
                                keepPaging = page.optBoolean("has_more", false) && fresh.isNotEmpty()
                            }
                            if (eventCursor > 0 && (eventCursor != savedCursor || taskVersion != savedTaskVersion)) {
                                val snapshot = ChatHistorySnapshot(eventProject, chatTask, eventCursor, events)
                                withContext(Dispatchers.IO) {
                                    chatHistoryCache.write(owner, eventProject, eventTask, snapshot.encode())
                                }
                                savedCursor = snapshot.cursor
                                savedTaskVersion = taskVersion
                            }
                            val checkApprovals = activeChat || taskVersion != lastEventTaskVersion
                            lastEventTaskVersion = taskVersion
                            lastEventCheck = now
                            if (checkApprovals) {
                                runCatching {
                                    val appArr = api.approvals(eventTask)
                                    if (selectedTask != eventTask || selectedProject != eventProject) return@runCatching
                                    val appRaw = appArr.toString()
                                    if (appRaw != lastApprovalsRaw) {
                                        lastApprovalsRaw = appRaw
                                        approvals = appArr.objects()
                                        for (app in approvals) {
                                            val aid = app.optString("id")
                                            if (aid.isNotBlank() && aid !in notifiedApprovalIds) {
                                                notifiedApprovalIds.add(aid)
                                                val actDesc = app.optString("action", app.optString("command", "Agent action confirmation required"))
                                                AgentForegroundService.notifyApprovalRequired(context, selectedProject, selectedTask, actDesc)
                                            }
                                        }
                                    }
                                }
                            }
                        } else if (chatTask == null && approvals.isNotEmpty()) {
                            approvals = emptyList()
                        }
                    } else online = true
                } catch (e: kotlinx.coroutines.CancellationException) {
                    throw e
                } catch (e: Exception) {
                    if (e is BridgeHttpException && e.status in listOf(401, 403)) {
                        online = false
                        tasks = emptyList()
                        events = emptyList()
                        approvals = emptyList()
                        liveStream = null
                        eventCursor = 0
                        hasCachedHistory = false
                        lastTasksRaw = ""
                        lastEventTaskVersion = ""
                        savedCursor = 0
                        withContext(Dispatchers.IO) { chatHistoryCache.remove(owner) }
                    }
                    error = e.message ?: "API error"
                }
            }
            pollTick++
            val hasRunningTask = tasks.any {
                it.optString("status") in listOf("QUEUED", "PLANNING", "WAITING_APPROVAL", "EXECUTING", "VERIFYING", "REPAIRING")
            }
            if (!hasRunningTask && liveStream != null) liveStream = null
            delay(if (hasRunningTask) 700L else 12_000L)
        }
    }
    suspend fun updatePreview(target: String, response: JSONObject) {
        if (target != activeToolProject) return
        val previousState = previewState
        previewState = response.optString("status", "stopped")
        if (previousState != "running" && previewState == "running" && tab == 0 && autoOpenedPreviewProject != selectedProject) {
            autoOpenedPreviewProject = selectedProject
            tab = 1
        }
        val url = response.optString("url", "")
        previewUrl = if (url.isNotBlank() && account.enabled) {
            if (previousState == "running" && previewUrl.isNotBlank() && android.os.SystemClock.elapsedRealtime() < previewRenewAt) {
                previewUrl
            } else {
                val access = runCatching { api.previewAccess(target) }.getOrDefault("")
                if (target != activeToolProject) return
                previewRenewAt = android.os.SystemClock.elapsedRealtime() + 20 * 60_000
                access
            }
        } else if (url.isNotBlank() && remoteConfig.remoteUrl.isNotBlank()) {
            "${remoteConfig.remoteUrl}/preview/${java.net.URLEncoder.encode(target, "UTF-8")}/"
        } else url
        previewLogs = response.optJSONArray("logs")?.let { logs ->
            List(logs.length()) { logs.getString(it) }
        }.orEmpty()
    }

    fun changePreview(start: Boolean) {
        val target = toolProject
        scope.launch {
            runCatching {
                if (start) api.previewStart(target) else api.previewStop(target)
            }.onSuccess { updatePreview(target, it) }.onFailure { notify(it) }
        }
    }

    LaunchedEffect(toolProject, activeToken, remoteConfig, online, account.enabled) {
        updatePreview(toolProject, JSONObject())
        if (toolProject.isNotBlank() && activeToken.isNotBlank() && online) {
            while (isActive) {
                runCatching { api.previewStatus(toolProject) }
                    .onSuccess { updatePreview(toolProject, it) }
                delay(if (previewState == "running" || tab == 1) 2_500L else 12_000L)
            }
        }
    }

    LaunchedEffect(tab, selectedProject, fileDir, filesRefresh, activeToken) {
        val project = selectedProject
        val dir = fileDir
        if (tab == 3 && activeToken.isNotBlank() && project.isNotBlank()) {
            runCatching { api.files(project, dir).objects() }
                .onSuccess { files = it; filesProject = project; filesDir = dir }
                .onFailure { notify(it) }
        }
    }

    var downloadProject by rememberSaveable { mutableStateOf("") }
    var downloadPath by rememberSaveable { mutableStateOf("") }
    val saveFilePicker = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val destination = result.data?.data
        val project = downloadProject
        val path = downloadPath
        downloadProject = ""
        downloadPath = ""
        if (result.resultCode == Activity.RESULT_OK && destination != null && project.isNotEmpty() && path.isNotEmpty()) {
            scope.launch {
                val resolver = context.contentResolver
                try {
                    api.downloadFile(project, path) {
                        resolver.openOutputStream(destination) ?: throw java.io.IOException("Cannot save to this location")
                    }
                    error = "Downloaded ${path.substringAfterLast('/')}"
                } catch (failure: Exception) {
                    withContext(Dispatchers.IO + kotlinx.coroutines.NonCancellable) {
                        runCatching { android.provider.DocumentsContract.deleteDocument(resolver, destination) }
                    }
                    if (failure is kotlin.coroutines.cancellation.CancellationException) throw failure
                    notify(failure)
                }
            }
        }
    }

    fun downloadWorkspaceFile(path: String) {
        val name = path.substringAfterLast('/')
        val extension = name.substringAfterLast('.', "").lowercase()
        val type = if (extension == "apk") "application/vnd.android.package-archive"
        else android.webkit.MimeTypeMap.getSingleton().getMimeTypeFromExtension(extension) ?: "application/octet-stream"
        downloadProject = selectedProject
        downloadPath = path
        val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            this.type = type
            putExtra(Intent.EXTRA_TITLE, name)
        }
        runCatching { saveFilePicker.launch(intent) }.onFailure {
            downloadProject = ""
            downloadPath = ""
            notify(it)
        }
    }
    LaunchedEffect(online, token, bridgePort, keySummary.coolifyConfigured) {
        if (online && activeToken.isNotBlank() && keySummary.coolifyConfigured) {
            val cUrl = SecureSecrets.getKey(context, SecureSecrets.KEY_COOLIFY_URL)
            val cTok = SecureSecrets.getKey(context, SecureSecrets.KEY_COOLIFY_TOKEN)
            if (cUrl.isNotBlank() && cTok.isNotBlank()) {
                runCatching { api.coolifySync(cUrl, cTok) }
            }
        }
    }

    MaterialTheme(colorScheme = if (darkTheme) aionClaudeDarkScheme() else aionClaudeLightScheme()) {
        val view = androidx.compose.ui.platform.LocalView.current
        if (!view.isInEditMode) {
            val bgColor = MaterialTheme.colorScheme.surface
            SideEffect {
                val window = (view.context as? android.app.Activity)?.window
                if (window != null) {
                    val controller = androidx.core.view.WindowCompat.getInsetsController(window, view)
                    controller.isAppearanceLightStatusBars = !darkTheme
                    controller.isAppearanceLightNavigationBars = !darkTheme
                }
            }
        }
        Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
            BoxWithConstraints(Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.safeDrawing)) {
                val shellWidth = maxWidth
                val dockSidebar = shellWidth >= 900.dp
                val shortWorkspace = maxHeight < 510.dp
                var drawerOpen by rememberSaveable { mutableStateOf(false) }
                val sidebarVisible = if (dockSidebar) sidebarOpen else drawerOpen
                val renderSidebar: @Composable () -> Unit = {
                    AionClaudeSidebar(
                        projects = projects,
                        selectedProject = selectedProject,
                        onSelectProject = { name ->
                            drawerOpen = false
                            selectedProject = name; selectedTask = ""; isNewChatMode = false
                            events = emptyList(); eventCursor = 0; fileDir = "."; fileName = ""
                        },
                        onNewProject = { drawerOpen = false; createDialog = true },
                        onOpenTemplates = { drawerOpen = false; showTemplatesDialog = true },
                        onDeleteProject = { name ->
                            scope.launch {
                                runCatching {
                                    api.deleteProject(name)
                                    historyScope?.let { owner ->
                                        withContext(Dispatchers.IO) { chatHistoryCache.remove(owner, name) }
                                    }
                                    val projArr = api.projects()
                                    lastProjectsRaw = projArr.toString()
                                    projects = projArr.objects()
                                    if (selectedProject == name) {
                                        selectedProject = projects.firstOrNull()?.optString("name") ?: ""
                                        selectedTask = ""
                                        events = emptyList()
                                        liveStream = null
                                        eventCursor = 0
                                        fileDir = "."
                                        fileName = ""
                                    }
                                    error = "Deleted project $name"
                                }.onFailure { notify(it) }
                            }
                        },
                        tasks = if (showArchivedConversations) archivedConversations else tasks,
                        selectedTask = selectedTask,
                        isNewChatMode = isNewChatMode,
                        onNewChat = {
                            drawerOpen = false; selectedTask = ""; isNewChatMode = true; events = emptyList(); eventCursor = 0; tab = 0
                        },
                        onSelectTask = { tid ->
                            drawerOpen = false; selectedTask = tid; isNewChatMode = false
                            if (tab > 1) tab = 0
                        },
                        showArchivedConversations = showArchivedConversations,
                        onToggleArchivedConversations = { showArchivedConversations = !showArchivedConversations },
                        onArchiveConversation = { manageConversation(it, !showArchivedConversations) },
                        onDeleteConversation = { manageConversation(it, null) },
                        darkTheme = darkTheme,
                        onToggleTheme = { darkTheme = !darkTheme },
                        onOpenSettings = { drawerOpen = false; openSettings() }
                    )
                }
                Row(Modifier.fillMaxSize()) {
                val sidebarDocked = dockSidebar && sidebarOpen && tab != 4
                if (sidebarDocked) renderSidebar()
                val workspaceWidth = shellWidth - if (sidebarDocked) 232.dp else 0.dp
                val displayTab = if (tab == 1 && !canSplitWorkspace(workspaceWidth.value - 24)) 2 else tab
                Column(Modifier.weight(1f).fillMaxHeight()) {
                    val activeTaskObj = tasks.firstOrNull { it.optString("id") == selectedTask }
                    if (tab != 4) ClaudeCodeTopBar(
                        sidebarOpen = sidebarVisible,
                        onToggleSidebar = {
                            if (dockSidebar) sidebarOpen = !sidebarOpen else drawerOpen = !drawerOpen
                        },
                        showSplit = canSplitWorkspace(workspaceWidth.value - 24),
                        shortWorkspace = shortWorkspace,
                        compactTools = workspaceWidth < 690.dp,
                        selectedProject = selectedProject,
                        currentTask = activeTaskObj,
                        isNewChatMode = isNewChatMode,
                        online = online,
                        bridgePort = bridgePort,
                        workspaceView = displayTab,
                        onSelectWorkspaceView = { nextView ->
                            if (nextView == 4) openSettings() else tab = nextView
                            if (nextView in 1..2) sidebarOpen = false
                        },
                        onOpenGit = { gitReviewInitialTab = 0; gitReviewDialog = true },
                        onOpenDevOps = { openSettings(WorkspaceSettingsSection.Server) },
                        onOpenApprovals = { showApprovalsInbox = true },
                        onOpenCoolify = { showCoolifyDialog = true },
                        onOpenSkills = { showSkillsDialog = true },
                        onOpenMcp = { showMcpDialog = true },
                        onOpenSlm = { showSlmManagerDialog = true },
                        onOpenImageGen = { showImageGenDialog = true },
                        apks = detectedApks,
                        downloadingApk = downloadingApk,
                        onInstallApk = launchInstallApk,
                        onExportProject = doExportProject,
                        onViewMemory = doViewMemory
                    )
                    if (tab != 4 && account.enabled) {
                        TextButton(onClick = account.open, modifier = Modifier.align(Alignment.End)) {
                            Text(if (account.signedIn) "Account" else "Sign in to OmniDev")
                        }
                    }
                    Column(Modifier.fillMaxSize().padding(horizontal = 12.dp, vertical = 8.dp)) {
                        if (tab != 4 && repositories.isNotEmpty()) {
                            var repositoryMenu by remember { mutableStateOf(false) }
                            Box {
                                TextButton(onClick = { repositoryMenu = true }) { Text("Repository · $repoFolder") }
                                DropdownMenu(expanded = repositoryMenu, onDismissRequest = { repositoryMenu = false }) {
                                    repositories.forEach { folder ->
                                        DropdownMenuItem(
                                            text = { Text(folder) },
                                            onClick = {
                                                repoSelection = folder
                                                repositoryMenu = false
                                            }
                                        )
                                    }
                                }
                            }
                        }
                        if (error.isNotBlank()) {
                            LaunchedEffect(error) {
                                kotlinx.coroutines.delay(4500)
                                error = ""
                            }
                            Surface(color = MaterialTheme.colorScheme.errorContainer, shape = MaterialTheme.shapes.small) {
                                Row(Modifier.fillMaxWidth().padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
                                    Text(error, Modifier.weight(1f), style = MaterialTheme.typography.bodySmall)
                                    IconButton(onClick = { error = "" }, modifier = Modifier.size(28.dp)) { Icon(Icons.Default.Close, null) }
                                }
                            }
                            Spacer(Modifier.height(6.dp))
                        }
                        val createOrCloneHandler: (String, String) -> Unit = { name, gitUrl ->
                            scope.launch {
                                cloningProject = true
                                error = if (gitUrl.isNotBlank()) "Cloning $gitUrl into $name…" else "Creating workspace $name…"
                                val ghToken = if (account.bridgePat) "" else SecureSecrets.getKey(context, SecureSecrets.KEY_GITHUB)
                                runCatching { api.createProject(name.trim(), gitUrl.trim(), ghToken) }
                                    .onSuccess {
                                        val projArr = api.projects()
                                        lastProjectsRaw = projArr.toString()
                                        projects = projArr.objects()
                                        selectedProject = name.trim()
                                        selectedTask = ""
                                        events = emptyList()
                                        eventCursor = 0
                                        error = if (gitUrl.isNotBlank()) "Cloned $name successfully" else "Created project $name"
                                    }
                                    .onFailure { notify(it) }
                                cloningProject = false
                            }
                        }
                        when (displayTab) {
                            0 -> AionClaudeAgentPane(
                                prompt = prompt, onPrompt = { prompt = it },
                                mode = mode, onMode = { mode = it },
                                agents = availableAgents, selectedAgent = selectedAgent, onSelectAgent = { selectedAgent = it },
                                selectedModel = selectedModel, onSelectModel = { selectedModel = it },
                                cliAuthStatus = cliAuthStatus, isEmbeddedRuntime = false,
                                selectedProject = selectedProject, projects = projects,
                                onSelectProject = { name ->
                                    selectedProject = name; selectedTask = ""; events = emptyList(); eventCursor = 0; fileDir = "."; fileName = ""
                                },
                                onCreateOrCloneProject = createOrCloneHandler,
                                onGroupLocalProjects = { groupDialog = true },
                                onSignInGitHub = { showGitHubSignInDialog = true },
                                onLoadGithubRepos = {
                                    val arr = api.serverGithubRepos().optJSONArray("repos") ?: org.json.JSONArray()
                                    (0 until arr.length()).map { idx ->
                                        val o = arr.getJSONObject(idx)
                                        com.tabletagent.local.runtime.GitHubRepoItem(
                                            fullName = o.optString("full_name"),
                                            cloneUrl = o.optString("clone_url"),
                                            isPrivate = o.optBoolean("private", false),
                                            description = o.optString("description", "")
                                        )
                                    }
                                },
                                cloningProject = cloningProject,
                                onOpenSettings = { openSettings() },
                                tasks = tasks, selectedTask = selectedTask,
                                isNewChatMode = isNewChatMode,
                                onNewChat = { selectedTask = ""; isNewChatMode = true; events = emptyList(); eventCursor = 0 },
                                events = events, approvals = approvals.filter { it.optString("task_id") == selectedTask },
                                onLoadFullHistory = if (hasCachedHistory && !reloadHistory) ({ reloadHistory = true }) else null,
                                liveStream = liveStream,
                                canRun = online && historyScope != null && selectedProject.isNotBlank(),
                                onCancel = {
                                    scope.launch {
                                        runCatching {
                                            api.cancelTask(selectedTask)
                                            AgentForegroundService.stop(context)
                                            tasks = api.tasks(selectedProject).objects()
                                        }.onFailure { notify(it) }
                                    }
                                },
                                onApprove = { respondToChatApproval(it, allow = true) },
                                onDeny = { respondToChatApproval(it, allow = false) },
                                gitStatus = commitStatus,
                                onCommitClick = { gitReviewInitialTab = 0; gitReviewDialog = true },
                                onPushClick = { gitReviewInitialTab = 1; gitReviewDialog = true },
                                apks = detectedApks,
                                downloadingApk = downloadingApk,
                                onInstallApk = launchInstallApk,
                                onExportProject = doExportProject,
                                onViewMemory = doViewMemory,
                                onUploadAttachment = uploadAttachmentHandler,
                                loadWorkspaceImage = loadWorkspaceImage,
                                onApplyCode = applyCodeHandler,
                                onRetryLastPrompt = retryLastPromptHandler,
                                onOpenFileInWorkspace = openFileInWorkspaceHandler,
                                onProceedPlan = proceedPlanHandler,
                                onBrowserContinue = onBrowserContinue,
                                onSharedPreview = onSharedPreview,
                                onPreviewLink = openPreviewLink,
                                continuingBrowserRequest = continuingBrowserRequest,
                                onAnswerQuestion = onAnswerQuestion,
                                answeringQuestion = answeringQuestion,
                                loadSkills = { api.skills(it).optJSONArray("skills")?.objects().orEmpty() },
                                onSendPrompt = sendPromptHandler,
                                onOpenChatQueue = { queueDialogTask = it },
                                onOpenCoolifyReport = { showCoolifyDialog = true },
                            )
                            1 -> BoxWithConstraints(Modifier.fillMaxSize()) {
                                val density = LocalDensity.current
                                val totalWidthPx = with(density) { maxWidth.toPx().coerceAtLeast(1f) }
                                val minRatio = splitMinRatio(maxWidth.value)
                                val ratio = splitRatio.coerceIn(minRatio, 1f - minRatio)
                                Row(Modifier.fillMaxSize()) {
                                    Box(Modifier.weight(ratio).fillMaxHeight()) {
                                        AionClaudeAgentPane(
                                            prompt = prompt, onPrompt = { prompt = it },
                                            mode = mode, onMode = { mode = it },
                                            agents = availableAgents, selectedAgent = selectedAgent, onSelectAgent = { selectedAgent = it },
                                            selectedModel = selectedModel, onSelectModel = { selectedModel = it },
                                            cliAuthStatus = cliAuthStatus, isEmbeddedRuntime = false,
                                            selectedProject = selectedProject, projects = projects,
                                            onSelectProject = { name ->
                                                selectedProject = name; selectedTask = ""; events = emptyList(); eventCursor = 0; fileDir = "."; fileName = ""
                                            },
                                            onCreateOrCloneProject = createOrCloneHandler,
                                            onGroupLocalProjects = { groupDialog = true },
                                            onSignInGitHub = { showGitHubSignInDialog = true },
                                            onLoadGithubRepos = {
                                                val arr = api.serverGithubRepos().optJSONArray("repos") ?: org.json.JSONArray()
                                                (0 until arr.length()).map { idx ->
                                                    val o = arr.getJSONObject(idx)
                                                    com.tabletagent.local.runtime.GitHubRepoItem(
                                                        fullName = o.optString("full_name"),
                                                        cloneUrl = o.optString("clone_url"),
                                                        isPrivate = o.optBoolean("private", false),
                                                        description = o.optString("description", "")
                                                    )
                                                }
                                            },
                                            cloningProject = cloningProject,
                                            onOpenSettings = { openSettings() },
                                            tasks = tasks, selectedTask = selectedTask,
                                            isNewChatMode = isNewChatMode,
                                            onNewChat = { selectedTask = ""; isNewChatMode = true; events = emptyList(); eventCursor = 0 },
                                            events = events, approvals = approvals.filter { it.optString("task_id") == selectedTask },
                                            onLoadFullHistory = if (hasCachedHistory && !reloadHistory) ({ reloadHistory = true }) else null,
                                            liveStream = liveStream,
                                            canRun = online && historyScope != null && selectedProject.isNotBlank(),
                                            onCancel = {
                                                scope.launch {
                                                    runCatching {
                                                        api.cancelTask(selectedTask)
                                                        AgentForegroundService.stop(context)
                                                        tasks = api.tasks(selectedProject).objects()
                                                    }.onFailure { notify(it) }
                                                }
                                            },
                                            onApprove = { respondToChatApproval(it, allow = true) },
                                            onDeny = { respondToChatApproval(it, allow = false) },
                                            gitStatus = commitStatus,
                                            onCommitClick = { gitReviewInitialTab = 0; gitReviewDialog = true },
                                            onPushClick = { gitReviewInitialTab = 1; gitReviewDialog = true },
                                            apks = detectedApks,
                                            downloadingApk = downloadingApk,
                                            onInstallApk = launchInstallApk,
                                            onExportProject = doExportProject,
                                            onViewMemory = doViewMemory,
                                            onUploadAttachment = uploadAttachmentHandler,
                                            loadWorkspaceImage = loadWorkspaceImage,
                                            onApplyCode = applyCodeHandler,
                                            onRetryLastPrompt = retryLastPromptHandler,
                                            onOpenFileInWorkspace = openFileInWorkspaceHandler,
                                            onProceedPlan = proceedPlanHandler,
                                            onBrowserContinue = onBrowserContinue,
                                            onSharedPreview = onSharedPreview,
                                            onPreviewLink = openPreviewLink,
                                            continuingBrowserRequest = continuingBrowserRequest,
                                            onAnswerQuestion = onAnswerQuestion,
                                            answeringQuestion = answeringQuestion,
                                            loadSkills = { api.skills(it).optJSONArray("skills")?.objects().orEmpty() },
                                            onSendPrompt = sendPromptHandler,
                                            onOpenChatQueue = { queueDialogTask = it },
                                            onOpenCoolifyReport = { showCoolifyDialog = true },
                                        )
                                    }

                                    // Draggable Split Divider Handle
                                    Box(
                                        contentAlignment = Alignment.Center,
                                        modifier = Modifier
                                            .fillMaxHeight()
                                            .width(16.dp)
                                            .pointerInput(totalWidthPx, minRatio) {
                                                detectHorizontalDragGestures { change, dragAmount ->
                                                    change.consume()
                                                    splitRatio = (splitRatio.coerceIn(minRatio, 1f - minRatio) + dragAmount / totalWidthPx).coerceIn(minRatio, 1f - minRatio)
                                                }
                                            }
                                    ) {
                                        Box(
                                            Modifier
                                                .fillMaxHeight()
                                                .width(1.dp)
                                                .background(MaterialTheme.colorScheme.outlineVariant)
                                        )
                                        Surface(
                                            color = MaterialTheme.colorScheme.surfaceVariant,
                                            shape = RoundedCornerShape(50),
                                            border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline),
                                            modifier = Modifier.width(6.dp).height(44.dp)
                                        ) {}
                                    }

                                    Box(Modifier.weight(1f - ratio).fillMaxHeight()) {
                                        PreviewScreen(
                                            url = previewUrl, status = previewState, logs = previewLogs,
                                            onRunProfiles = { showRunProfiles = true },
                                            project = selectedProject, api = api,
                                            onSendPromptWithSketch = { instr, b64 ->
                                                tab = 0
                                                prompt = instr
                                                scope.launch {
                                                    runCatching {
                                                        val fn = "sketch_${System.currentTimeMillis()}.jpg"
                                                        api.saveAttachment(selectedProject, fn, b64)
                                                        prompt = "Attached sketch annotation ($fn):\n$instr"
                                                    }
                                                }
                                            },
                                            onSendPromptWithInspect = { instr ->
                                                tab = 0
                                                prompt = instr
                                            },
                                            onStart = { changePreview(true) },
                                            onStop = { changePreview(false) },
                                            enabled = online && selectedProject.isNotBlank()
                                        )
                                    }
                                }
                            }
                            2 -> PreviewScreen(
                                url = previewUrl, status = previewState, logs = previewLogs,
                                            onRunProfiles = { showRunProfiles = true },
                                project = selectedProject, api = api,
                                onSendPromptWithSketch = { instr, b64 ->
                                    tab = 0
                                    prompt = instr
                                    scope.launch {
                                        runCatching {
                                            val fn = "sketch_${System.currentTimeMillis()}.jpg"
                                            api.saveAttachment(selectedProject, fn, b64)
                                            prompt = "Attached sketch annotation ($fn):\n$instr"
                                        }
                                    }
                                },
                                onSendPromptWithInspect = { instr ->
                                    tab = 0
                                    prompt = instr
                                },
                                onStart = { changePreview(true) },
                                onStop = { changePreview(false) },
                                enabled = online && selectedProject.isNotBlank()
                            )
                            3 -> key(selectedProject) {
                                FilesScreen(
                                    if (filesProject == selectedProject && filesDir == fileDir) files else emptyList(),
                                    fileDir, fileName, fileBody, project = selectedProject, api = api,
                                    onFolder = { fileDir = it; fileRequest++ },
                                    onDownload = ::downloadWorkspaceFile,
                                    onFile = { path ->
                                        val project = selectedProject
                                        val request = ++fileRequest
                                        scope.launch {
                                            runCatching { api.file(project, path) }
                                                .onSuccess {
                                                    if (selectedProject == project && fileRequest == request) {
                                                        fileName = path
                                                        fileBody = it.optString("content")
                                                    }
                                                }
                                                .onFailure { notify(it) }
                                        }
                                    },
                                    onInvalidated = { path ->
                                        fileRequest++
                                        if (fileName == path || fileName.startsWith("$path/")) {
                                            fileName = ""
                                            fileBody = ""
                                        }
                                    },
                                    onRefresh = { filesRefresh++ },
                                    onMessage = { error = it },
                                    onError = { notify(it) },
                                )
                            }
                            4 -> SettingsScreen(
                    section = settingsSection,
                    deviceDiagnostics = deviceDiagnostics,
                    diagnosticTask = selectedTask,
                    onSelectSection = { settingsSection = it },
                    onClose = { tab = settingsReturnTab },
                    account = account,
                    latestApk = detectedApks.firstOrNull(),
                    onInstallApk = launchInstallApk,
                    downloadingApk = downloadingApk,
                    online = online,
                    agents = availableAgents,
                    selectedProject = selectedProject,
                    api = api,
                    cliVersions = cliVersions,
                    installingCli = installingCli,
                    onInstallCli = { cliName ->
                        scope.launch {
                            installingCli = cliName
                            runCatching { api.serverOpsInstallCli(cliName.lowercase()) }
                                .onSuccess {
                                    error = "Installing $cliName CLI on server…"
                                    var finishedLogs = ""
                                    for (i in 0 until 40) {
                                        kotlinx.coroutines.delay(1500)
                                        val ops = runCatching { api.serverOps() }.getOrNull() ?: continue
                                        val cjob = ops.optJSONObject("cli_job")
                                        val running = cjob?.optBoolean("running", false) ?: false
                                        val logsArr = cjob?.optJSONArray("logs")
                                        if (logsArr != null && logsArr.length() > 0) {
                                            finishedLogs = logsArr.optString(logsArr.length() - 1, "")
                                        }
                                        if (!running) break
                                    }
                                    refreshServerAuthAndSecrets()
                                    if (finishedLogs.isNotBlank()) error = finishedLogs
                                }
                                .onFailure { notify(it) }
                            installingCli = null
                        }
                    },
                    cliAuthStatus = cliAuthStatus,
                    keySummary = keySummary,
                    authBusy = authBusy,
                    onSignInCli = { cliName ->
                        if (cliName == "GitHub") {
                            showGitHubSignInDialog = true
                        } else {
                            cliSignInDialogTarget = cliName
                        }
                    },
                    onSignOutCli = { cliName ->
                        if (cliName == "GitHub") {
                            scope.launch {
                                SecureSecrets.saveKey(context, SecureSecrets.KEY_GITHUB, "")
                                runCatching { api.updateServerSecrets(JSONObject().put("GITHUB_TOKEN", "")) }
                                refreshServerAuthAndSecrets()
                                error = "Disconnected GitHub token"
                            }
                        }
                    },
                    onSaveProviderKey = { envName, value ->
                        SecureSecrets.saveKey(context, envName, value)
                        keySummary = SecureSecrets.getSummary(context)
                        scope.launch {
                            val mappedKey = if (envName == SecureSecrets.KEY_COOLIFY_TOKEN) "COOLIFY_TOKEN" else envName
                            runCatching { api.updateServerSecrets(JSONObject().put(mappedKey, value)) }
                                .onSuccess { refreshServerAuthAndSecrets() }
                                .onFailure { notify(it) }
                        }
                        error = "Saved $envName"
                    },
                    onRefreshKeySummary = {
                        keySummary = SecureSecrets.getSummary(context)
                        scope.launch { refreshServerAuthAndSecrets() }
                    },
                    remoteConfig = remoteConfig,
                    onSaveRemoteConfig = { updated ->
                        SecureRemoteBridge.save(context, updated)
                        if (updated.remoteToken.isNotBlank()) {
                            SecureDeviceToken.save(context, updated.remoteToken)
                            token = updated.remoteToken
                        }
                        remoteConfig = updated
                        error = if (updated.remoteUrl.isNotBlank()) "Connected config saved: ${updated.remoteUrl}" else "Cleared Remote Server URL"
                    },
                    notify = notify
                )
                5 -> key(toolProject) {
                    InteractivePtyTerminal(project = toolProject, api = api)
                }
            }
                    }
                }
                }
                if (!dockSidebar && drawerOpen && tab != 4) {
                    androidx.activity.compose.BackHandler { drawerOpen = false }
                    Box(
                        Modifier.matchParentSize().background(MaterialTheme.colorScheme.scrim.copy(alpha = 0.45f))
                            .clickable(onClickLabel = "Close projects and conversations") { drawerOpen = false }
                    )
                    renderSidebar()
                }
            }
        }
    if (showRunProfiles && selectedProject.isNotBlank()) {
        RunProfilesDialog(api, selectedProject, onClose = { showRunProfiles = false }, onPreview = { repo ->
            repoSelection = repo
            showRunProfiles = false
            tab = 2
        })
    }
    if (previewLinkUrl.isNotBlank()) {
        androidx.compose.ui.window.Dialog(onDismissRequest = { previewLinkUrl = "" },
            properties = androidx.compose.ui.window.DialogProperties(usePlatformDefaultWidth = false)) {
            Surface(Modifier.fillMaxWidth(0.98f).fillMaxHeight(0.96f), shape = MaterialTheme.shapes.large) {
                Column {
                    Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text("Project Preview", Modifier.weight(1f), style = MaterialTheme.typography.titleMedium)
                        TextButton(onClick = { previewLinkUrl = "" }) { Text("Back to chat") }
                    }
                    key(previewLinkUrl) { LocalPreview(previewLinkUrl, Modifier.fillMaxWidth().weight(1f)) }
                }
            }
        }
    }
    if (sharedPreviewSequence > 0 && sharedPreviewTask == selectedTask) {
        SharedPreviewDialog(api, sharedPreviewTask, sharedPreviewSequence, onClose = { sharedPreviewSequence = 0 })
    }
    if (createDialog) {
        var dialogTab by remember { mutableIntStateOf(0) }
        var name by remember { mutableStateOf("") }
        var gitUrl by remember { mutableStateOf("") }
        var repositoriesInput by remember { mutableStateOf("") }
        var userRepos by remember { mutableStateOf<List<com.tabletagent.local.runtime.GitHubRepoItem>>(emptyList()) }
        var loadingRepos by remember { mutableStateOf(false) }
        var repoSearch by remember { mutableStateOf("") }
        var isCloning by remember { mutableStateOf(false) }
        var cloneError by remember { mutableStateOf("") }
        val ghSignedIn = cliAuthStatus.github.signedIn

        LaunchedEffect(dialogTab, ghSignedIn) {
            if (dialogTab == 0 && ghSignedIn) {
                loadingRepos = true
                cloneError = ""
                runCatching {
                    val arr = api.serverGithubRepos().optJSONArray("repos") ?: org.json.JSONArray()
                    (0 until arr.length()).map { idx ->
                        val o = arr.getJSONObject(idx)
                        com.tabletagent.local.runtime.GitHubRepoItem(
                            fullName = o.optString("full_name"),
                            cloneUrl = o.optString("clone_url"),
                            isPrivate = o.optBoolean("private", false),
                            description = o.optString("description", "")
                        )
                    }
                }.onSuccess { userRepos = it }
                    .onFailure { cloneError = it.message ?: "Failed to load GitHub repositories" }
                loadingRepos = false
            } else {
                loadingRepos = false
            }
        }

        AlertDialog(
            onDismissRequest = { createDialog = false },
            title = { Text("Open or Clone Project") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                    TextButton(onClick = { createDialog = false; groupDialog = true }, enabled = !isCloning) {
                        Text("Group existing Git projects")
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        FilterChip(
                            selected = dialogTab == 0,
                            onClick = { dialogTab = 0 },
                            label = { Text("Your GitHub Repos") },
                            leadingIcon = { Icon(Icons.Default.CloudDownload, null, Modifier.size(16.dp)) }
                        )
                        FilterChip(
                            selected = dialogTab == 1,
                            onClick = { dialogTab = 1 },
                            label = { Text("GitHub URL / New") },
                            leadingIcon = { Icon(Icons.Default.CreateNewFolder, null, Modifier.size(16.dp)) }
                        )
                    }

                    if (dialogTab == 0) {
                        if (!ghSignedIn) {
                            Surface(
                                color = MaterialTheme.colorScheme.surfaceVariant,
                                shape = RoundedCornerShape(10.dp),
                                modifier = Modifier.fillMaxWidth()
                            ) {
                                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                    Text("Sign in to GitHub to browse & clone your repositories", style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold)
                                    Text("Authorize once via GitHub Device OAuth to see both your public and private repositories.", style = MaterialTheme.typography.bodySmall)
                                    Button(onClick = {
                                        createDialog = false
                                        showGitHubSignInDialog = true
                                    }) {
                                        Icon(Icons.Default.Login, null, Modifier.size(16.dp))
                                        Spacer(Modifier.width(6.dp))
                                        Text("Sign in to GitHub")
                                    }
                                }
                            }
                        } else {
                            OutlinedTextField(
                                value = repoSearch,
                                onValueChange = { repoSearch = it },
                                label = { Text("Search ${cliAuthStatus.github.label} repos") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth()
                            )
                            if (loadingRepos) {
                                LinearProgressIndicator(Modifier.fillMaxWidth())
                            }
                            val filtered = userRepos.filter {
                                repoSearch.isBlank() || it.fullName.contains(repoSearch, ignoreCase = true)
                            }
                            Column(
                                modifier = Modifier.fillMaxWidth().heightIn(max = 220.dp).verticalScroll(rememberScrollState()),
                                verticalArrangement = Arrangement.spacedBy(4.dp)
                            ) {
                                filtered.forEach { repo ->
                                    Surface(
                                        onClick = {
                                            val safeName = repo.name.replace(Regex("[^a-zA-Z0-9._-]"), "_")
                                            name = safeName
                                            gitUrl = repo.cloneUrl
                                            dialogTab = 1
                                        },
                                        color = MaterialTheme.colorScheme.surfaceVariant,
                                        shape = RoundedCornerShape(8.dp),
                                        modifier = Modifier.fillMaxWidth()
                                    ) {
                                        Row(Modifier.padding(10.dp), verticalAlignment = Alignment.CenterVertically) {
                                            Icon(if (repo.isPrivate) Icons.Default.Lock else Icons.Default.Public, null, Modifier.size(16.dp), tint = MaterialTheme.colorScheme.primary)
                                            Spacer(Modifier.width(8.dp))
                                            Column(Modifier.weight(1f)) {
                                                Text(repo.fullName, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold)
                                                if (repo.description.isNotBlank()) {
                                                    Text(repo.description, style = MaterialTheme.typography.labelSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                                }
                                            }
                                            Text("Select", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary, fontWeight = FontWeight.Bold)
                                        }
                                    }
                                }
                            }
                        }
                    } else {
                        if (cloneError.isNotBlank()) {
                            Surface(
                                color = MaterialTheme.colorScheme.errorContainer,
                                shape = RoundedCornerShape(8.dp),
                                modifier = Modifier.fillMaxWidth()
                            ) {
                                Row(
                                    modifier = Modifier.padding(10.dp),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    Icon(Icons.Default.ErrorOutline, null, tint = MaterialTheme.colorScheme.error, modifier = Modifier.size(20.dp))
                                    Spacer(Modifier.width(8.dp))
                                    Text(
                                        cloneError,
                                        style = MaterialTheme.typography.bodySmall,
                                        color = MaterialTheme.colorScheme.onErrorContainer,
                                        modifier = Modifier.weight(1f)
                                    )
                                }
                            }
                        }
                        OutlinedTextField(
                            value = gitUrl,
                            onValueChange = { url ->
                                gitUrl = url
                                cloneError = ""
                                val clean = url.trim().removeSuffix("/").removeSuffix(".git")
                                val derived = clean.substringAfterLast('/')
                                if (derived.isNotBlank() && !derived.contains("github.com") && !derived.contains(':')) {
                                    name = derived.replace(Regex("[^a-zA-Z0-9._-]"), "_")
                                }
                            },
                            label = { Text("GitHub Repository URL or owner/repo") },
                            placeholder = { Text("https://github.com/owner/repo or owner/repo") },
                            maxLines = 2,
                            modifier = Modifier.fillMaxWidth()
                        )
                        OutlinedTextField(
                            value = name,
                            onValueChange = { input ->
                                cloneError = ""
                                name = input.replace(' ', '-').replace(Regex("[^a-zA-Z0-9._-]"), "_")
                            },
                            label = { Text("Project folder name") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                        )
                        OutlinedTextField(
                            value = repositoriesInput,
                            onValueChange = { repositoriesInput = it; cloneError = "" },
                            label = { Text("Multiple repositories (optional)") },
                            placeholder = { Text("frontend owner/frontend\napi owner/api\nshared owner/shared") },
                            supportingText = { Text("One folder and GitHub URL per line. Leave the single URL blank.") },
                            minLines = 2,
                            maxLines = 3,
                            modifier = Modifier.fillMaxWidth()
                        )
                    }
                }
            },
            confirmButton = {
                if (dialogTab == 1) {
                    Button(
                        onClick = {
                            scope.launch {
                                isCloning = true
                                cloneError = ""
                                runCatching {
                                    val lines = repositoriesInput.lineSequence().map { it.trim() }.filter { it.isNotEmpty() }.toList()
                                    val clones = lines.map { line ->
                                        val fields = line.split(Regex("\\s+"))
                                        require(fields.size == 2) { "Enter one folder and Git URL per line." }
                                        RepositoryClone(fields[0], fields[1])
                                    }
                                    require(clones.isEmpty() || (clones.size in 2..10 && gitUrl.isBlank())) {
                                        "Enter 2–10 repositories and leave the single Git URL blank."
                                    }
                                    val ghToken = if (account.bridgePat) "" else SecureSecrets.getKey(context, SecureSecrets.KEY_GITHUB)
                                    if (clones.isEmpty()) api.createProject(name.trim(), gitUrl.trim(), ghToken)
                                    else api.createMultiRepositoryProject(name.trim(), clones, ghToken)
                                }
                                    .onSuccess {
                                        selectedProject = name.trim()
                                        createDialog = false
                                        projects = api.projects().objects()
                                    }
                                    .onFailure { err ->
                                        cloneError = err.message ?: "Failed to create or clone project"
                                        notify(err)
                                    }
                                isCloning = false
                            }
                        },
                        enabled = name.isNotBlank() && !isCloning
                    ) {
                        if (isCloning) {
                            CircularProgressIndicator(modifier = Modifier.size(16.dp), strokeWidth = 2.dp, color = MaterialTheme.colorScheme.onPrimary)
                            Spacer(Modifier.width(8.dp))
                            Text(if (gitUrl.isNotBlank()) "Cloning…" else "Creating…")
                        } else {
                            Text(if (gitUrl.isNotBlank()) "Clone & Open" else "Create Project")
                        }
                    }
                }
            },
            dismissButton = { TextButton(onClick = { createDialog = false }, enabled = !isCloning) { Text("Cancel") } }
        )
    }
    if (groupDialog) {
        val localProjects = projects.filter { it.optBoolean("git") && (it.optJSONArray("repositories")?.length() ?: 0) == 0 }
            .map { it.getString("name") }
        GroupProjectsDialog(
            projects = localProjects,
            onDismiss = { groupDialog = false },
            onMove = { name, sources ->
                val workspace = api.groupProjects(name, sources)
                projects = (projects.filterNot { it.optString("name") in sources } + workspace)
                    .sortedBy { it.optString("name") }
                lastProjectsRaw = ""
                groupDialog = false
                selectedProject = name
                selectedTask = ""
                isNewChatMode = true
                tasks = emptyList()
                events = emptyList()
                eventCursor = 0
                fileDir = "."
                fileName = ""
            }
        )
    }
    if (showImageGenDialog) {
        var imgPrompt by remember { mutableStateOf("") }
        var imgEngine by remember { mutableStateOf("auto") }
        var genBusy by remember { mutableStateOf(false) }
        var genStatus by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { if (!genBusy) showImageGenDialog = false },
            title = { Text("Generate Project Image") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                    Text(
                        "Generate a PNG asset inside $selectedProject using Codex image_gen or Antigravity agy.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    OutlinedTextField(
                        value = imgPrompt,
                        onValueChange = { imgPrompt = it },
                        label = { Text("Image prompt (e.g. modern SaaS hero illustration)") },
                        minLines = 3,
                        maxLines = 5,
                        modifier = Modifier.fillMaxWidth()
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        listOf("auto", "codex", "agy").forEach { eng ->
                            FilterChip(
                                selected = imgEngine == eng,
                                onClick = { imgEngine = eng },
                                label = { Text(eng) }
                            )
                        }
                    }
                    if (genStatus.isNotBlank()) {
                        Text(genStatus, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary)
                    }
                }
            },
            confirmButton = {
                Button(
                    enabled = !genBusy && selectedProject.isNotBlank() && imgPrompt.isNotBlank(),
                    onClick = {
                        genBusy = true
                        genStatus = "Generating image on server..."
                        scope.launch {
                            runCatching { api.generateImage(selectedProject, imgPrompt.trim(), imgEngine) }
                                .onSuccess { res ->
                                    val path = res.optString("path", "")
                                    if (path.isNotBlank()) {
                                        prompt = if (prompt.isBlank()) "Use generated image [$path]($path)" else "$prompt\nGenerated image: [$path]($path)"
                                    }
                                    showImageGenDialog = false
                                    error = if (path.isNotBlank()) "Image generated: $path" else "Image generated"
                                }
                                .onFailure { e -> genStatus = "Error: ${e.message ?: "Failed"}" }
                            genBusy = false
                        }
                    }
                ) {
                    Text(if (genBusy) "Generating…" else "Generate")
                }
            },
            dismissButton = {
                TextButton(onClick = { showImageGenDialog = false }, enabled = !genBusy) { Text("Close") }
            }
        )
    }

    if (showGitHubSignInDialog) {
        var patInput by remember { mutableStateOf("") }
        var userInput by remember { mutableStateOf(keySummary.githubUser) }
        var emailInput by remember { mutableStateOf(keySummary.githubEmail) }
        var savingGh by remember { mutableStateOf(false) }
        var ghErr by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { if (!savingGh) showGitHubSignInDialog = false },
            title = { Text("Configure GitHub PAT") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                    Text(
                        "Save a fine-grained personal access token with access to the intended repositories on your Bridge. Web and Android share this connection.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    OutlinedButton(
                        onClick = {
                            runCatching {
                                context.startActivity(
                                    android.content.Intent(
                                        android.content.Intent.ACTION_VIEW,
                                        android.net.Uri.parse("https://github.com/settings/personal-access-tokens/new")
                                    )
                                )
                            }
                        },
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Icon(Icons.Default.OpenInBrowser, null, Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Open GitHub Token Generator")
                    }
                    OutlinedTextField(
                        value = patInput,
                        onValueChange = { patInput = it; ghErr = "" },
                        label = { Text("GitHub Token (ghp_... / github_pat_...)") },
                        singleLine = true,
                        visualTransformation = PasswordVisualTransformation(),
                        modifier = Modifier.fillMaxWidth()
                    )
                    OutlinedTextField(
                        value = userInput,
                        onValueChange = { userInput = it },
                        label = { Text("Git Author Name (optional)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    OutlinedTextField(
                        value = emailInput,
                        onValueChange = { emailInput = it },
                        label = { Text("Git Author Email (optional)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    if (ghErr.isNotBlank()) {
                        Text(ghErr, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.error)
                    }
                }
            },
            confirmButton = {
                Button(
                    enabled = !savingGh && patInput.isNotBlank(),
                    onClick = {
                        savingGh = true
                        ghErr = ""
                        scope.launch {
                            val tok = patInput.trim()
                            if (!account.bridgePat) SecureSecrets.saveKey(context, SecureSecrets.KEY_GITHUB, tok)
                            if (userInput.isNotBlank()) SecureSecrets.saveKey(context, SecureSecrets.KEY_GITHUB_USER, userInput.trim())
                            if (emailInput.isNotBlank()) SecureSecrets.saveKey(context, SecureSecrets.KEY_GITHUB_EMAIL, emailInput.trim())
                            val patch = JSONObject().put("GITHUB_TOKEN", tok)
                            if (userInput.isNotBlank()) patch.put("GITHUB_USER", userInput.trim())
                            if (emailInput.isNotBlank()) patch.put("GITHUB_EMAIL", emailInput.trim())
                            runCatching { api.updateServerSecrets(patch) }
                                .onSuccess {
                                    refreshServerAuthAndSecrets()
                                    showGitHubSignInDialog = false
                                    error = "GitHub connected & synced to bridge server"
                                }
                                .onFailure { e -> ghErr = e.message ?: "Failed to sync GitHub token" }
                            savingGh = false
                        }
                    }
                ) {
                    Text(if (savingGh) "Connecting…" else "Connect & Sync")
                }
            },
            dismissButton = {
                TextButton(onClick = { showGitHubSignInDialog = false }, enabled = !savingGh) { Text("Cancel") }
            }
        )
    }

    if (cliSignInDialogTarget != null) {
        val target = cliSignInDialogTarget ?: ""
        val authCmd = when (target.lowercase()) {
            "codex" -> "codex login"
            "claude" -> "claude"
            "agy" -> "agy auth login"
            else -> target.lowercase()
        }
        AlertDialog(
            onDismissRequest = { cliSignInDialogTarget = null },
            title = { Text("Authenticate $target CLI") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        "$target runs on your Linux/WSL2 bridge server. Open the Linux Terminal tab and run `$authCmd`, or save a provider key in Settings → AI & tools.",
                        style = MaterialTheme.typography.bodySmall
                    )
                }
            },
            confirmButton = {
                Button(onClick = {
                    cliSignInDialogTarget = null
                    tab = 5
                }) { Text("Open Linux Terminal") }
            },
            dismissButton = {
                TextButton(onClick = { cliSignInDialogTarget = null }) { Text("Close") }
            }
        )
    }

    if (showTemplatesDialog) {
        StarterTemplatesDialog(
            onDismiss = { showTemplatesDialog = false },
            isCreating = isLaunchingTemplate,
            onLaunchTemplate = { tName, tmplId ->
                scope.launch {
                    isLaunchingTemplate = true
                    runCatching {
                        api.initTemplate(tName, tmplId)
                    }.onSuccess {
                        showTemplatesDialog = false
                        val projArr = api.projects()
                        projects = projArr.objects()
                        selectedProject = tName
                        selectedTask = ""
                        events = emptyList()
                        runCatching { api.previewStart(tName) }
                        error = "Initialized template $tmplId for $tName"
                    }.onFailure { notify(it) }
                    isLaunchingTemplate = false
                }
            }
        )
    }
    if (gitReviewDialog && selectedProject.isNotBlank()) {
        key(toolProject) {
            GitReviewDialog(
                project = toolProject,
                api = api,
                workspaceAccount = account.enabled,
                managedGitHub = account.managedGitHub,
                bridgePat = account.bridgePat,
                onDismiss = { gitReviewDialog = false; gitRevision += 1 },
                initialTab = gitReviewInitialTab,
                onStatusChanged = { gitRevision += 1 },
                onCommitted = { error = "Changes committed locally" },
                notify = notify,
                onAutoFixPrompt = { fixPrompt ->
                    tab = 0
                    prompt = fixPrompt
                }
            )
        }
    }
    if (showHermesMemoryDialog && selectedProject.isNotBlank()) {
        HermesMemoryDialog(
            project = selectedProject,
            memory = hermesMemoryData,
            onDismiss = { showHermesMemoryDialog = false }
        )
    }
    if (showSlmManagerDialog) {
        SlmManagerDialog(
            api = api,
            onDismiss = { showSlmManagerDialog = false },
            notify = notify
        )
    }
    if (showApprovalsInbox) {
        ApprovalsInboxDialog(api, onDismiss = { showApprovalsInbox = false }) { taskId, approvalId ->
            if (taskId == selectedTask) approvals = approvals.filterNot { it.optString("id") == approvalId }
        }
    }
    if (showCoolifyDialog) {
        CoolifyDialog(
            api = api,
            selectedProject = selectedProject,
            onDismiss = { showCoolifyDialog = false },
            onOpenSettings = {
                showCoolifyDialog = false
                tab = 4
            },
            onCheckInChat = {
                showCoolifyDialog = false
                tab = 0
                scope.launch { submitChatPrompt("/coolify", checkCoolify = true) }
            },
            onSendDeployPrompt = { deployPrompt ->
                showCoolifyDialog = false
                tab = 0
                prompt = deployPrompt
            }
        )
    }
    if (showSkillsDialog) {
        SkillsDialog(
            api = api,
            selectedProject = selectedProject,
            onDismiss = { showSkillsDialog = false },
            onInsertSlashCommand = { slashCmd ->
                tab = 0
                prompt = if (prompt.isBlank()) slashCmd else "$slashCmd$prompt"
            }
        )
    }
    if (showMcpDialog) {
        McpManagerDialog(
            api = api,
            onDismiss = { showMcpDialog = false }
        )
    }
    }
}

@Composable
private fun GroupProjectsDialog(
    projects: List<String>,
    onDismiss: () -> Unit,
    onMove: suspend (String, List<String>) -> Unit
) {
    val scope = rememberCoroutineScope()
    var name by remember { mutableStateOf("") }
    var selected by remember { mutableStateOf(emptySet<String>()) }
    var reviewing by remember { mutableStateOf(false) }
    var moving by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    val sources = projects.filter { it in selected }
    val destination = name.trim()

    AlertDialog(
        onDismissRequest = { if (!moving) onDismiss() },
        title = { Text(if (reviewing) "Move Git checkouts?" else "Group existing Git projects") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (reviewing) {
                    Column(Modifier.heightIn(max = 200.dp).verticalScroll(rememberScrollState())) {
                        sources.forEach { Text("$it → $destination/$it") }
                    }
                    Text("Git branches and local changes move with each checkout. Existing conversations stay under their original project names.")
                } else {
                    OutlinedTextField(
                        value = name,
                        onValueChange = { name = it },
                        label = { Text("New workspace name") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    Text("Select 2–10 Git projects on this Bridge.")
                    if (projects.isEmpty()) Text("No standalone Git projects available.")
                    Column(Modifier.heightIn(max = 240.dp).verticalScroll(rememberScrollState())) {
                        projects.forEach { project ->
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Checkbox(
                                    checked = project in selected,
                                    enabled = project in selected || sources.size < 10,
                                    onCheckedChange = { checked -> selected = if (checked) selected + project else selected - project }
                                )
                                Text(project)
                            }
                        }
                    }
                }
                if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
            }
        },
        confirmButton = {
            Button(
                enabled = !moving && sources.size in 2..10 && destination.isNotEmpty(),
                onClick = {
                    if (reviewing) {
                        moving = true
                        error = ""
                        scope.launch {
                            runCatching { onMove(destination, sources) }
                                .onFailure { error = it.message ?: "Could not move the Git checkouts" }
                            moving = false
                        }
                    } else reviewing = true
                }
            ) { Text(if (moving) "Moving…" else if (reviewing) "Move repositories" else "Review move") }
        },
        dismissButton = {
            TextButton(enabled = !moving, onClick = {
                if (reviewing) { reviewing = false; error = "" } else onDismiss()
            }) { Text(if (reviewing) "Back" else "Cancel") }
        }
    )
}

@Composable
private fun AgentScreen(prompt: String, onPrompt: (String) -> Unit, mode: String, onMode: (String) -> Unit,
                        agents: List<JSONObject> = emptyList(), selectedAgent: String = "codex", onSelectAgent: (String) -> Unit = {},
                        selectedModel: String = "default", onSelectModel: (String) -> Unit = {},
                        cliAuthStatus: AllCliAuthStatus = AllCliAuthStatus(),
                        isEmbeddedRuntime: Boolean = false,
                        onOpenSettings: () -> Unit = {},
                        tasks: List<JSONObject>, selectedTask: String, onSelectTask: (String) -> Unit,
                        events: List<JSONObject>, approvals: List<JSONObject> = emptyList(),
                        canRun: Boolean, onSend: () -> Unit, onCancel: () -> Unit,
                        onApprove: (String) -> Unit = {}, onDeny: (String) -> Unit = {},
                        onCommitClick: () -> Unit = {}) {
    Column(Modifier.fillMaxSize()) {
        val pendingApproval = approvals.firstOrNull { it.optString("status") == "PENDING" }
        if (pendingApproval != null) {
            Surface(
                color = MaterialTheme.colorScheme.tertiaryContainer,
                shape = MaterialTheme.shapes.medium,
                modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)
            ) {
                Column(Modifier.padding(10.dp)) {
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
                    Spacer(Modifier.height(6.dp))
                    Row(horizontalArrangement = Arrangement.End, modifier = Modifier.fillMaxWidth()) {
                        OutlinedButton(onClick = { onDeny(pendingApproval.optString("id")) }) {
                            Text("Deny")
                        }
                        Spacer(Modifier.width(8.dp))
                        Button(onClick = { onApprove(pendingApproval.optString("id")) }) {
                            Text("Approve")
                        }
                    }
                }
            }
        }
        Text("Describe what to build", style = MaterialTheme.typography.titleMedium)
        Spacer(Modifier.height(4.dp))
        val presets = listOf(
            Triple("✨ Feature", "build", "Build a feature that "),
            Triple("🔨 Fix Error", "build", "Fix the following issue or error: "),
            Triple("🎨 UI Polish", "build", "Polish the user interface, styling, and tablet responsiveness for "),
            Triple("⚡ Refactor", "plan", "Review and refactor code structure for "),
            Triple("🔒 Audit", "plan", "Audit workspace for security vulnerabilities and misconfigurations in "),
            Triple("🧪 Run Tests", "build", "Run test suites and verify build output with evidence")
        )
        Row(
            Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text("Presets:", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
            presets.forEach { (label, targetMode, template) ->
                SuggestionChip(
                    onClick = {
                        onMode(targetMode)
                        onPrompt(template)
                    },
                    label = { Text(label, style = MaterialTheme.typography.labelSmall) }
                )
            }
        }
        Spacer(Modifier.height(4.dp))
        val rawAgents = if (agents.isNotEmpty()) agents.map {
            Triple(it.optString("name"), it.optString("display_name"), it.optBoolean("available", true))
        } else listOf(
            Triple("codex", "Codex CLI", true),
            Triple("claude", "Claude Code", true),
            Triple("antigravity", "Antigravity CLI (agy)", true)
        )

        val visibleAgents = rawAgents.filter { (name, _, avail) ->
            val signedIn = when (name) {
                "codex" -> cliAuthStatus.codex.signedIn
                "claude" -> cliAuthStatus.claude.signedIn
                "antigravity" -> cliAuthStatus.agy.signedIn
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

        Row(
            Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text("Agent:", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
            if (visibleAgents.isEmpty()) {
                if (isEmbeddedRuntime && !cliAuthStatus.loaded) {
                    Text("Checking signed-in agents...", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.outline)
                } else {
                    SuggestionChip(
                        onClick = onOpenSettings,
                        label = { Text("No signed-in agent — Sign in in Settings", style = MaterialTheme.typography.labelSmall) }
                    )
                }
            } else {
                visibleAgents.forEach { (name, label, _) ->
                    FilterChip(
                        selected = selectedAgent == name,
                        onClick = {
                            onSelectAgent(name)
                            onSelectModel("default")
                        },
                        label = { Text(label) },
                        leadingIcon = if (selectedAgent == name) {
                            { Icon(Icons.Default.Check, null, Modifier.size(14.dp)) }
                        } else null
                    )
                }
            }
        }
        val isSelectedVisible = visibleAgents.any { it.first == selectedAgent }
        val currAgentObj = if (isSelectedVisible) agents.firstOrNull { it.optString("name") == selectedAgent } else null
        val models = currAgentObj?.optJSONArray("models")?.let { arr -> (0 until arr.length()).map { arr.getString(it) } } ?: emptyList()
        if (models.size > 1) {
            Spacer(Modifier.height(4.dp))
            Row(
                Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text("Model:", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
                models.forEach { m ->
                    FilterChip(
                        selected = selectedModel == m,
                        onClick = { onSelectModel(m) },
                        label = { Text(m) }
                    )
                }
            }
        }
        var attachment by rememberSaveable { mutableStateOf("") }
        var showAttachDialog by remember { mutableStateOf(false) }

        if (attachment.isNotBlank()) {
            Spacer(Modifier.height(4.dp))
            InputChip(
                selected = true,
                onClick = { attachment = "" },
                label = { Text("📎 $attachment", style = MaterialTheme.typography.labelSmall) },
                trailingIcon = { Icon(Icons.Default.Close, null, Modifier.size(14.dp)) }
            )
        }

        Spacer(Modifier.height(6.dp))
        OutlinedTextField(prompt, onPrompt, modifier = Modifier.fillMaxWidth().heightIn(min = 115.dp),
            placeholder = { Text("Describe a feature, bug, or improvement…") }, maxLines = 5)
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            FilterChip(selected = mode == "plan", onClick = { onMode("plan") }, label = { Text("Plan only") })
            Spacer(Modifier.width(8.dp))
            FilterChip(selected = mode == "build", onClick = { onMode("build") }, label = { Text("Build") })
            Spacer(Modifier.width(8.dp))
            OutlinedButton(
                onClick = { showAttachDialog = true },
                contentPadding = PaddingValues(horizontal = 8.dp, vertical = 4.dp)
            ) {
                Icon(Icons.Default.AttachFile, null, Modifier.size(16.dp))
                Spacer(Modifier.width(4.dp))
                Text(if (attachment.isBlank()) "Attach" else "Change", style = MaterialTheme.typography.labelSmall)
            }
            Spacer(Modifier.weight(1f))
            Button(
                onClick = {
                    if (attachment.isNotBlank() && !prompt.contains("[Attachment: $attachment]")) {
                        onPrompt("$prompt\n\n[Attachment: $attachment]")
                    }
                    onSend()
                },
                enabled = canRun && prompt.isNotBlank() && isSelectedVisible
            ) {
                Icon(Icons.AutoMirrored.Filled.Send, null, Modifier.size(17.dp))
                Spacer(Modifier.width(5.dp))
                Text("Run ${selectedAgent.replaceFirstChar { it.uppercase() }}")
            }
        }
        if (showAttachDialog) {
            var tempPath by remember { mutableStateOf(attachment) }
            AlertDialog(
                onDismissRequest = { showAttachDialog = false },
                title = { Text("Attach Workspace File") },
                text = {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(
                            "Privacy Warning: File contents will be added to the agent context. Never attach files containing secrets, API keys, or private tokens.",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.error
                        )
                        OutlinedTextField(
                            value = tempPath,
                            onValueChange = { tempPath = it },
                            label = { Text("Workspace relative path") },
                            placeholder = { Text("package.json or src/index.ts") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                        )
                    }
                },
                confirmButton = {
                    TextButton(onClick = {
                        attachment = tempPath.trim()
                        showAttachDialog = false
                    }) { Text("Confirm Attachment") }
                },
                dismissButton = {
                    TextButton(onClick = { showAttachDialog = false }) { Text("Cancel") }
                }
            )
        }
        HorizontalDivider()
        Spacer(Modifier.height(8.dp))
        val currentTask = tasks.firstOrNull { it.optString("id") == selectedTask }
        val currentTaskStatus = currentTask?.optString("status") ?: ""
        if (selectedTask.isNotBlank() && currentTaskStatus.isNotBlank()) {
            PhaseStepperBar(
                state = currentTaskStatus,
                modifier = Modifier.padding(bottom = 8.dp),
                onCommitClick = onCommitClick
            )
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Tasks", style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
            Text("${tasks.size} recent", style = MaterialTheme.typography.labelSmall)
        }
        // Separate task list from event stream, tuned for touch rather than an IDE editor.
        LazyColumn(Modifier.weight(.45f).fillMaxWidth()) {
            items(tasks, key = { it.optString("id") }) { task ->
                val id = task.optString("id")
                Surface(onClick = { onSelectTask(id) }, color = if (id == selectedTask) MaterialTheme.colorScheme.secondaryContainer else MaterialTheme.colorScheme.surface,
                    shape = MaterialTheme.shapes.medium) {
                    Column(Modifier.fillMaxWidth().padding(10.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text(task.optString("status"), style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold,
                                color = if (task.optString("status") == "FAILED") MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary)
                            Spacer(Modifier.width(8.dp))
                            Text(task.optString("mode").uppercase(), style = MaterialTheme.typography.labelSmall)
                        }
                        Text(task.optString("prompt"), style = MaterialTheme.typography.bodySmall, maxLines = 2)
                        if (task.optString("error").isNotBlank()) Text(task.optString("error"), color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.labelSmall)
                    }
                }
                HorizontalDivider()
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Agent activity", style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
            if (selectedTask.isNotEmpty()) TextButton(onClick = onCancel) { Text("Cancel") }
        }
        LazyColumn(Modifier.weight(.55f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            items(events, key = { it.optInt("seq") }) { event ->
                val kind = event.optString("kind").lowercase()
                val msg = event.optString("message")
                Surface(
                    shape = MaterialTheme.shapes.small,
                    color = when (kind) {
                        "message" -> MaterialTheme.colorScheme.secondaryContainer
                        "error" -> MaterialTheme.colorScheme.errorContainer
                        "verification" -> MaterialTheme.colorScheme.tertiaryContainer
                        "tool" -> MaterialTheme.colorScheme.surfaceVariant
                        "approval", "approval_resolved" -> MaterialTheme.colorScheme.surfaceVariant
                        else -> MaterialTheme.colorScheme.surface
                    },
                    tonalElevation = 1.dp,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(Modifier.padding(8.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            val (icon, color) = when (kind) {
                                "message" -> Pair(Icons.Default.SmartToy, MaterialTheme.colorScheme.primary)
                                "error" -> Pair(Icons.Default.Error, MaterialTheme.colorScheme.error)
                                "verification" -> Pair(Icons.Default.CheckCircle, MaterialTheme.colorScheme.tertiary)
                                "tool" -> Pair(Icons.Default.Build, MaterialTheme.colorScheme.secondary)
                                "approval", "approval_resolved" -> Pair(Icons.Default.Security, MaterialTheme.colorScheme.primary)
                                else -> Pair(Icons.Default.Info, MaterialTheme.colorScheme.outline)
                            }
                            Icon(icon, null, Modifier.size(14.dp), tint = color)
                            Spacer(Modifier.width(6.dp))
                            Text(kind.uppercase(), style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold, color = color)
                        }
                        Spacer(Modifier.height(3.dp))
                        Text(msg, style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }
    }
}

@Composable
private fun PreviewScreen(
    url: String,
    status: String,
    logs: List<String> = emptyList(),
    project: String = "",
    api: LocalApi? = null,
    onStart: () -> Unit,
    onRunProfiles: () -> Unit,
    onStop: () -> Unit,
    onSendPromptWithSketch: ((instruction: String, imageB64: String) -> Unit)? = null,
    onSendPromptWithInspect: ((instruction: String) -> Unit)? = null,
    enabled: Boolean
) {
    var refreshTick by remember { mutableIntStateOf(0) }
    var viewportMode by rememberSaveable { mutableStateOf("full") }
    var toolbarCollapsed by rememberSaveable { mutableStateOf(false) }
    var showLogs by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val context = LocalContext.current

    // Super Suite: Stylus, Inspector, and PWA Export states
    var isDrawingMode by remember { mutableStateOf(false) }
    var isInspectMode by remember { mutableStateOf(false) }
    var inspectedElement by remember { mutableStateOf<InspectedElement?>(null) }
    var webViewRef by remember { mutableStateOf<WebView?>(null) }
    var showPwaSuccessDialog by remember { mutableStateOf(false) }
    var isConfiguringPwa by remember { mutableStateOf(false) }

    BoxWithConstraints(Modifier.fillMaxSize()) {
    val compactPreview = maxWidth < 560.dp
    Column(Modifier.fillMaxSize()) {
        TextButton(onClick = onRunProfiles, enabled = project.isNotBlank()) { Text("Run & Preview") }
        Surface(
            color = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.7f),
            shape = RoundedCornerShape(10.dp),
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
            modifier = Modifier.fillMaxWidth()
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.fillMaxWidth().then(if (compactPreview) Modifier.horizontalScroll(rememberScrollState()) else Modifier).padding(horizontal = 8.dp, vertical = 4.dp)
            ) {
                // Status Dot
                Box(
                    Modifier
                        .size(8.dp)
                        .clip(CircleShape)
                        .background(
                            if (status == "running") MaterialTheme.colorScheme.tertiary
                            else MaterialTheme.colorScheme.outline
                        )
                )
                Spacer(Modifier.width(6.dp))

                // Start / Stop Icon Button
                if (status == "stopped") {
                    FilledTonalIconButton(
                        onClick = onStart,
                        enabled = enabled,
                        modifier = Modifier.size(30.dp)
                    ) {
                        Icon(Icons.Default.PlayArrow, contentDescription = "Start dev server", modifier = Modifier.size(16.dp))
                    }
                } else {
                    FilledTonalIconButton(
                        onClick = onStop,
                        enabled = enabled,
                        colors = IconButtonDefaults.filledTonalIconButtonColors(
                            containerColor = MaterialTheme.colorScheme.errorContainer,
                            contentColor = MaterialTheme.colorScheme.error
                        ),
                        modifier = Modifier.size(30.dp)
                    ) {
                        Icon(Icons.Default.Stop, contentDescription = "Stop dev server", modifier = Modifier.size(16.dp))
                    }
                }

                Spacer(Modifier.width(4.dp))

                // Reload Icon Button
                IconButton(
                    onClick = { refreshTick++ },
                    enabled = url.isNotBlank(),
                    modifier = Modifier.size(30.dp)
                ) {
                    Icon(Icons.Default.Refresh, contentDescription = "Reload", modifier = Modifier.size(16.dp))
                }

                // Super Suite 1: Stylus Drawing Mode Button
                FilledTonalIconButton(
                    onClick = {
                        isDrawingMode = !isDrawingMode
                        if (isDrawingMode) isInspectMode = false
                    },
                    enabled = url.isNotBlank(),
                    colors = IconButtonDefaults.filledTonalIconButtonColors(
                        containerColor = if (isDrawingMode) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surface,
                        contentColor = if (isDrawingMode) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant
                    ),
                    modifier = Modifier.size(30.dp)
                ) {
                    Icon(Icons.Default.Draw, contentDescription = "Draw on Preview", modifier = Modifier.size(16.dp))
                }

                Spacer(Modifier.width(2.dp))

                // Super Suite 2: Click-to-Inspect Mode Button
                FilledTonalIconButton(
                    onClick = {
                        isInspectMode = !isInspectMode
                        if (isInspectMode) isDrawingMode = false
                        webViewRef?.evaluateJavascript(
                            if (isInspectMode) InspectorJsHelper.INJECT_INSPECTOR_SCRIPT else InspectorJsHelper.REMOVE_INSPECTOR_SCRIPT,
                            null
                        )
                    },
                    enabled = url.isNotBlank(),
                    colors = IconButtonDefaults.filledTonalIconButtonColors(
                        containerColor = if (isInspectMode) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surface,
                        contentColor = if (isInspectMode) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant
                    ),
                    modifier = Modifier.size(30.dp)
                ) {
                    Icon(Icons.Default.FindInPage, contentDescription = "Click to Inspect", modifier = Modifier.size(16.dp))
                }

                Spacer(Modifier.width(2.dp))

                // Super Suite 7: 1-Click PWA Fullscreen Exporter Button
                IconButton(
                    onClick = {
                        scope.launch {
                            isConfiguringPwa = true
                            runCatching {
                                api?.pwaConfigure(project)
                            }.onSuccess {
                                showPwaSuccessDialog = true
                            }
                            isConfiguringPwa = false
                        }
                    },
                    enabled = url.isNotBlank() && !isConfiguringPwa,
                    modifier = Modifier.size(30.dp)
                ) {
                    if (isConfiguringPwa) {
                        CircularProgressIndicator(modifier = Modifier.size(14.dp), strokeWidth = 2.dp)
                    } else {
                        Icon(Icons.Default.InstallMobile, contentDescription = "Export as PWA", modifier = Modifier.size(16.dp))
                    }
                }

                if (!toolbarCollapsed && !compactPreview) {
                    Spacer(Modifier.width(6.dp))
                    Text(
                        if (url.isNotBlank()) url else "npm run dev ($status)",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f)
                    )
                } else if (!compactPreview) {
                    Spacer(Modifier.weight(1f))
                }

                // Responsive Viewport Icon Pill
                Surface(
                    color = MaterialTheme.colorScheme.surface,
                    shape = RoundedCornerShape(8.dp),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier.padding(2.dp)
                    ) {
                        listOf(
                            Triple("full", Icons.Default.DesktopWindows, "Full width"),
                            Triple("tablet", Icons.Default.TabletMac, "Tablet (768dp)"),
                            Triple("mobile", Icons.Default.PhoneAndroid, "Phone (375dp)")
                        ).forEach { (modeKey, icon, desc) ->
                            val selected = viewportMode == modeKey
                            Surface(
                                onClick = { viewportMode = modeKey },
                                color = if (selected) MaterialTheme.colorScheme.primaryContainer else Color.Transparent,
                                shape = RoundedCornerShape(6.dp),
                                modifier = Modifier.size(28.dp)
                            ) {
                                Box(contentAlignment = Alignment.Center) {
                                    Icon(
                                        icon,
                                        contentDescription = desc,
                                        tint = if (selected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                                        modifier = Modifier.size(15.dp)
                                    )
                                }
                            }
                        }
                    }
                }

                Spacer(Modifier.width(4.dp))

                // Collapse / Expand toggle
                IconButton(
                    onClick = { toolbarCollapsed = !toolbarCollapsed },
                    modifier = Modifier.size(28.dp)
                ) {
                    Icon(
                        if (toolbarCollapsed) Icons.Default.UnfoldMore else Icons.Default.UnfoldLess,
                        contentDescription = "Toggle preview toolbar",
                        modifier = Modifier.size(16.dp)
                    )
                }
            }
        }

        Spacer(Modifier.height(6.dp))
        if (url.startsWith("http://") || url.startsWith("https://")) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
                val previewMod = when (viewportMode) {
                    "tablet" -> Modifier.width(768.dp).fillMaxHeight()
                    "mobile" -> Modifier.width(375.dp).fillMaxHeight()
                    else -> Modifier.fillMaxSize()
                }
                key(url, refreshTick) {
                    LocalPreview(
                        url = url,
                        modifier = previewMod,
                        onWebViewCreated = { wv ->
                            webViewRef = wv
                            wv.webChromeClient = object : android.webkit.WebChromeClient() {
                                override fun onConsoleMessage(consoleMessage: android.webkit.ConsoleMessage?): Boolean {
                                    val msg = consoleMessage?.message() ?: return false
                                    if (msg.startsWith("__OMNI_INSPECT__:")) {
                                        val jsonStr = msg.removePrefix("__OMNI_INSPECT__:")
                                        runCatching {
                                            val obj = JSONObject(jsonStr)
                                            inspectedElement = InspectedElement(
                                                tag = obj.optString("tag", ""),
                                                id = obj.optString("id", ""),
                                                classes = obj.optString("classes", ""),
                                                htmlSnippet = obj.optString("htmlSnippet", ""),
                                                computedText = obj.optString("computedText", "")
                                            )
                                        }
                                        return true
                                    }
                                    return super.onConsoleMessage(consoleMessage)
                                }
                            }
                        }
                    )
                }

                // Super Suite 1: Stylus Drawing Canvas Overlay
                if (isDrawingMode) {
                    StylusDrawingOverlay(
                        targetView = webViewRef,
                        onCancel = { isDrawingMode = false },
                        onApplySketch = { b64, instruction ->
                            isDrawingMode = false
                            onSendPromptWithSketch?.invoke(instruction, b64)
                        }
                    )
                }
            }
        } else {
            Surface(
                color = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.35f),
                shape = RoundedCornerShape(12.dp),
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                modifier = Modifier.fillMaxSize()
            ) {
                Column(
                    modifier = Modifier.fillMaxSize(),
                    verticalArrangement = Arrangement.Center,
                    horizontalAlignment = Alignment.CenterHorizontally
                ) {
                    Icon(
                        Icons.Default.Devices,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.size(32.dp)
                    )
                    Spacer(Modifier.height(8.dp))
                    Text("No local preview running", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
                    Spacer(Modifier.height(4.dp))
                    Text("Tap ▶ above to start npm run dev", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }

        // Super Suite 2: Bottom Sheet for Inspected Element
        if (inspectedElement != null) {
            InspectElementBottomSheet(
                element = inspectedElement,
                onDismiss = { inspectedElement = null },
                onModifyWithAi = { instruction ->
                    onSendPromptWithInspect?.invoke(instruction)
                }
            )
        }

        // Super Suite 7: PWA Configured Dialog
        if (showPwaSuccessDialog) {
            AlertDialog(
                onDismissRequest = { showPwaSuccessDialog = false },
                icon = { Icon(Icons.Default.InstallMobile, null, tint = MaterialTheme.colorScheme.primary) },
                title = { Text("PWA Configured") },
                text = {
                    Text("manifest.json and service worker caching are installed in public/. You can launch and install this app as a standalone fullscreen PWA on your tablet.")
                },
                confirmButton = {
                    Button(
                        onClick = {
                            showPwaSuccessDialog = false
                            val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url))
                            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                            context.startActivity(intent)
                        }
                    ) {
                        Text("Open Fullscreen")
                    }
                },
                dismissButton = {
                    TextButton(onClick = { showPwaSuccessDialog = false }) { Text("Close") }
                }
            )
        }
        if (logs.isNotEmpty()) {
            Surface(
                color = Color(0xFF0F172A),
                shape = RoundedCornerShape(8.dp),
                border = BorderStroke(1.dp, Color(0xFF1E293B)),
                modifier = Modifier.fillMaxWidth().padding(top = 4.dp)
            ) {
                Column(modifier = Modifier.padding(8.dp)) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                        modifier = Modifier.fillMaxWidth().clickable { showLogs = !showLogs }
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            Icon(Icons.Default.Terminal, null, tint = Color(0xFF38BDF8), modifier = Modifier.size(14.dp))
                            Text("Dev Server Logs (${logs.size} lines)", fontSize = 11.sp, fontWeight = FontWeight.Bold, color = Color.White)
                        }
                        Text(if (showLogs) "Hide" else "Show", fontSize = 10.sp, color = Color(0xFF94A3B8))
                    }
                    if (showLogs) {
                        Spacer(Modifier.height(6.dp))
                        LazyColumn(modifier = Modifier.fillMaxWidth().heightIn(max = 140.dp)) {
                            items(logs.takeLast(60)) { logLine ->
                                Text(logLine, fontSize = 10.sp, fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace, color = Color(0xFFE2E8F0))
                            }
                        }
                    }
                }
            }
        }
    }
    }
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
private fun LocalPreview(
    url: String,
    modifier: Modifier = Modifier,
    onWebViewCreated: ((WebView) -> Unit)? = null
) {
    val ctx = LocalContext.current
    val remoteCfg = remember { SecureRemoteBridge.load(ctx) }
    val tok = remoteCfg.remoteToken.ifBlank { SecureDeviceToken.get(ctx) }
    val allowedHost = remember(url, remoteCfg.remoteUrl) {
        runCatching { android.net.Uri.parse(url).host }.getOrNull()
            ?: runCatching { android.net.Uri.parse(remoteCfg.remoteUrl).host }.getOrNull()
            ?: "127.0.0.1"
    }
    val headers = remember(tok, remoteCfg, url) {
        val target = Uri.parse(url)
        val server = Uri.parse(remoteCfg.remoteUrl)
        buildMap {
            if (remoteCfg.accountSession.isNotBlank() ||
                (remoteCfg.remoteUrl.isNotBlank() && (target.host != server.host || target.scheme != server.scheme || target.port != server.port))) {
                return@buildMap
            }
            if (tok.isNotBlank()) put("Authorization", "Bearer $tok")
            if (remoteCfg.cfClientId.isNotBlank()) put("CF-Access-Client-Id", remoteCfg.cfClientId)
            if (remoteCfg.cfClientSecret.isNotBlank()) put("CF-Access-Client-Secret", remoteCfg.cfClientSecret)
        }
    }
    AndroidView(modifier = modifier, factory = { context ->
        WebView(context).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.allowFileAccess = false
            settings.allowContentAccess = false
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView?, request: android.webkit.WebResourceRequest?): Boolean {
                    val host = request?.url?.host ?: return true
                    return host != "127.0.0.1" && host != "localhost" && host != allowedHost
                }
            }
            onWebViewCreated?.invoke(this)
            loadUrl(url, headers)
        }
    }, update = { wv ->
        onWebViewCreated?.invoke(wv)
    })
}

private enum class FileAction(val wireName: String, val title: String) {
    OpenEnv("open_env", ".env"),
    CreateFile("create_file", "New file"),
    CreateFolder("create_folder", "New folder"),
    Rename("rename", "Rename"),
    Delete("delete", "Delete")
}

private data class FileActionRequest(val action: FileAction, val path: String)

private fun canSplitWorkspace(width: Float) = width >= 736f

private fun splitMinRatio(width: Float) = (360f / (width - 16f)).coerceIn(0.26f, 0.5f)

private fun isEnvironmentPath(path: String) = path.split('/').any {
    it.equals(".env", ignoreCase = true) || it.startsWith(".env.", ignoreCase = true)
}

@Composable
private fun FilesScreen(
    files: List<JSONObject>,
    dir: String,
    selected: String,
    body: String,
    project: String,
    api: LocalApi,
    onFolder: (String) -> Unit,
    onFile: (String) -> Unit,
    onDownload: (String) -> Unit,
    onInvalidated: (String) -> Unit,
    onRefresh: () -> Unit,
    onMessage: (String) -> Unit,
    onError: (Throwable) -> Unit
) {
    var openTabs by rememberSaveable { mutableStateOf(if (selected.isNotBlank()) listOf(selected) else emptyList()) }
    var activeTab by rememberSaveable { mutableStateOf(selected) }
    var splitTab by rememberSaveable { mutableStateOf<String?>(null) }
    var isSplitView by rememberSaveable { mutableStateOf(false) }
    var showExplorer by rememberSaveable { mutableStateOf(true) }
    val tabBodies = remember { mutableStateMapOf<String, String>() }
    val scope = rememberCoroutineScope()
    var compactEditor by rememberSaveable { mutableStateOf(selected.isNotBlank()) }
    var maskSecrets by remember(activeTab) { mutableStateOf(true) }
    var fileAction by remember(dir) { mutableStateOf<FileActionRequest?>(null) }
    var entryName by remember { mutableStateOf("") }
    var changingEntry by remember { mutableStateOf(false) }
    val currentDir by rememberUpdatedState(dir)
    var searchQuery by rememberSaveable { mutableStateOf("") }
    var searchResults by remember { mutableStateOf<List<JSONObject>>(emptyList()) }

    // Sync incoming selected file with openTabs
    LaunchedEffect(selected, body) {
        if (selected.isNotBlank()) {
            if (!openTabs.contains(selected)) {
                openTabs = openTabs + selected
            }
            activeTab = selected
            compactEditor = true
            tabBodies[selected] = body
        }
    }

    fun openFileInTab(path: String) {
        compactEditor = true
        if (path in tabBodies) activeTab = path else onFile(path)
    }

    fun closeTab(path: String, invalidate: Boolean = true) {
        val nextTabs = openTabs.filter { it != path }
        if (invalidate) onInvalidated(path)
        openTabs = nextTabs
        tabBodies.remove(path)
        if (activeTab == path) {
            activeTab = nextTabs.lastOrNull() ?: ""
        }
        if (splitTab == path) {
            splitTab = nextTabs.firstOrNull { it != activeTab }
        }
    }

    fun saveTabContent(path: String, content: String) {
        if (project.isBlank() || path.isBlank() || path !in tabBodies) return
        scope.launch {
            runCatching { api.saveFile(project, path, content) }
                .onSuccess { onMessage("Saved $path") }
                .onFailure(onError)
        }
    }

    fun manageEntry(action: FileAction, path: String, name: String? = null) {
        if (changingEntry || project.isBlank()) return
        changingEntry = true
        val origin = dir
        scope.launch {
            try {
                val result = api.manageFile(project, action.wireName, path, name)
                if (action == FileAction.Rename || action == FileAction.Delete) {
                    onInvalidated(path)
                    openTabs.filter { it == path || it.startsWith("$path/") }.forEach { closeTab(it, invalidate = false) }
                }
                onRefresh()
                if (origin == currentDir && (action == FileAction.CreateFile || action == FileAction.OpenEnv)) {
                    openFileInTab(result.getString("path"))
                }
            } catch (ex: kotlinx.coroutines.CancellationException) {
                throw ex
            } catch (ex: Exception) {
                onError(ex)
            } finally {
                changingEntry = false
            }
        }
    }

    fun chooseAction(action: FileAction, path: String = "") {
        entryName = if (action == FileAction.Rename) path.substringAfterLast('/') else ""
        fileAction = FileActionRequest(action, path)
    }

    fileAction?.let { request ->
        val deleting = request.action == FileAction.Delete
        val newName = entryName.trim()
        val validName = newName.isNotEmpty() && '/' !in newName && newName !in listOf(".", "..")
        AlertDialog(
            onDismissRequest = { fileAction = null },
            title = { Text(request.action.title) },
            text = {
                if (deleting) {
                    Text("Delete ${request.path}? Only empty folders can be deleted.")
                } else {
                    OutlinedTextField(entryName, { entryName = it }, singleLine = true, label = { Text("Name") })
                }
            },
            confirmButton = {
                TextButton(enabled = deleting || validName, onClick = {
                    fileAction = null
                    when (request.action) {
                        FileAction.Delete -> manageEntry(request.action, request.path)
                        FileAction.Rename -> if (newName != request.path.substringAfterLast('/')) {
                            manageEntry(request.action, request.path, newName)
                        }
                        else -> manageEntry(request.action, if (dir == ".") newName else "$dir/$newName")
                    }
                }) { Text(if (deleting) "Delete" else "Confirm") }
            },
            dismissButton = { TextButton(onClick = { fileAction = null }) { Text("Cancel") } }
        )
    }

    BoxWithConstraints(Modifier.fillMaxSize()) {
    val wide = maxWidth >= 650.dp
    val showFileList = showExplorer && wide || !wide && (!compactEditor || activeTab.isBlank())
    val canSplitEditors = maxWidth - (if (showFileList) 276.dp else 0.dp) >= 620.dp
    Column(Modifier.fillMaxSize()) {
        // Multi-Tab Bar & Split-View Controls
        Surface(
            color = MaterialTheme.colorScheme.surfaceVariant,
            modifier = Modifier.fillMaxWidth().padding(bottom = 6.dp),
            shape = RoundedCornerShape(8.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 6.dp, vertical = 4.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                // Explorer Toggle
                FilledTonalButton(
                    onClick = { if (wide) showExplorer = !showExplorer else compactEditor = !compactEditor },
                    contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp),
                    modifier = Modifier.height(30.dp)
                ) {
                    Icon(if (showExplorer) Icons.Default.FolderOpen else Icons.Default.Folder, null, Modifier.size(14.dp))
                    Spacer(Modifier.width(4.dp))
                    Text(if (!wide && showFileList && activeTab.isNotBlank()) "Editor" else if (wide && showExplorer) "Hide Files" else "Files", fontSize = 11.sp)
                }

                Spacer(Modifier.width(6.dp))

                // Scrollable Open Tabs
                Row(
                    modifier = Modifier.weight(1f).horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    openTabs.forEach { tabPath ->
                        val isCurrent = tabPath == activeTab
                        val fname = tabPath.substringAfterLast('/')
                        Surface(
                            shape = RoundedCornerShape(6.dp),
                            color = if (isCurrent) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surface,
                            border = BorderStroke(1.dp, if (isCurrent) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outlineVariant),
                            modifier = Modifier.clickable {
                                openFileInTab(tabPath)
                            }
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(4.dp)
                            ) {
                                Icon(
                                    when {
                                        fname.endsWith(".json") -> Icons.Default.DataObject
                                        fname.startsWith(".env") -> Icons.Default.VpnKey
                                        else -> Icons.Default.Description
                                    },
                                    null,
                                    Modifier.size(13.dp),
                                    tint = if (isCurrent) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant
                                )
                                Text(
                                    fname,
                                    fontSize = 11.sp,
                                    fontWeight = if (isCurrent) FontWeight.Bold else FontWeight.Normal,
                                    color = if (isCurrent) MaterialTheme.colorScheme.onPrimaryContainer else MaterialTheme.colorScheme.onSurface
                                )
                                Box(
                                    modifier = Modifier.size(16.dp).clickable { closeTab(tabPath) },
                                    contentAlignment = Alignment.Center
                                ) {
                                    Icon(Icons.Default.Close, "Close tab", Modifier.size(11.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                            }
                        }
                    }
                }

                Spacer(Modifier.width(6.dp))

                // Split View Toggle Button
                if (canSplitEditors) FilledTonalButton(
                    onClick = {
                        isSplitView = !isSplitView
                        if (isSplitView && splitTab == null) {
                            splitTab = openTabs.firstOrNull { it != activeTab } ?: activeTab
                        }
                    },
                    contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp),
                    modifier = Modifier.height(30.dp),
                    colors = ButtonDefaults.filledTonalButtonColors(
                        containerColor = if (isSplitView) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surface,
                        contentColor = if (isSplitView) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface
                    )
                ) {
                    Icon(Icons.Default.VerticalSplit, null, Modifier.size(14.dp))
                    Spacer(Modifier.width(4.dp))
                    Text(if (isSplitView) "Split ON" else "Split", fontSize = 11.sp)
                }
            }
        }

        // Main Editor Body
        val secondPath = splitTab ?: openTabs.firstOrNull { it != activeTab }.orEmpty()
        Row(Modifier.weight(1f).fillMaxWidth()) {
            // Collapsible Left File Explorer Drawer
            if (showFileList) {
                Column((if (wide) Modifier.width(260.dp) else Modifier.weight(1f)).fillMaxHeight().padding(end = if (wide) 8.dp else 0.dp)) {
                    // Global Search (Grep)
                    if (project.isNotBlank()) {
                        OutlinedTextField(
                            value = searchQuery,
                            onValueChange = { q ->
                                searchQuery = q
                                if (q.isNotBlank()) {
                                    scope.launch {
                                        runCatching {
                                            val res = api.searchFiles(project, q)
                                            val arr = res.optJSONArray("matches")
                                            searchResults = if (arr != null) (0 until arr.length()).map { arr.getJSONObject(it) } else emptyList()
                                        }
                                    }
                                } else {
                                    searchResults = emptyList()
                                }
                            },
                            placeholder = { Text("Search files...", fontSize = 11.sp) },
                            singleLine = true,
                            leadingIcon = { Icon(Icons.Default.Search, null, Modifier.size(14.dp)) },
                            trailingIcon = {
                                if (searchQuery.isNotEmpty()) {
                                    IconButton(onClick = { searchQuery = ""; searchResults = emptyList() }) {
                                        Icon(Icons.Default.Close, null, Modifier.size(12.dp))
                                    }
                                }
                            },
                            modifier = Modifier.fillMaxWidth().height(46.dp),
                            textStyle = MaterialTheme.typography.bodySmall
                        )
                        if (searchResults.isNotEmpty()) {
                            Surface(
                                color = MaterialTheme.colorScheme.surfaceVariant,
                                shape = RoundedCornerShape(6.dp),
                                modifier = Modifier.fillMaxWidth().heightIn(max = 120.dp).padding(vertical = 4.dp)
                            ) {
                                LazyColumn(modifier = Modifier.padding(4.dp)) {
                                    items(searchResults) { match ->
                                        val f = match.optString("file")
                                        val line = match.optInt("line", 1)
                                        Row(
                                            modifier = Modifier.fillMaxWidth().clickable { openFileInTab(f) }.padding(vertical = 2.dp),
                                            horizontalArrangement = Arrangement.spacedBy(4.dp)
                                        ) {
                                            Text("$f:$line", fontWeight = FontWeight.Bold, fontSize = 10.sp, color = MaterialTheme.colorScheme.primary)
                                            Text(match.optString("snippet"), fontSize = 10.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                        }
                                    }
                                }
                            }
                        }
                    }

                    Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState())) {
                        TextButton(enabled = !changingEntry && project.isNotBlank(), onClick = {
                            val path = if (dir == ".") ".env" else "$dir/.env"
                            manageEntry(FileAction.OpenEnv, path)
                        }) { Text(".env") }
                        TextButton(enabled = !changingEntry && project.isNotBlank(), onClick = {
                            chooseAction(FileAction.CreateFile)
                        }) { Text("New file") }
                        TextButton(enabled = !changingEntry && project.isNotBlank(), onClick = {
                            chooseAction(FileAction.CreateFolder)
                        }) { Text("New folder") }
                    }

                    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth().padding(top = 4.dp)) {
                        Text(dir, style = MaterialTheme.typography.labelSmall, modifier = Modifier.weight(1f), maxLines = 1)
                        if (dir != ".") {
                            TextButton(
                                onClick = { onFolder(dir.substringBeforeLast('/', ".").ifBlank { "." }) },
                                contentPadding = PaddingValues(horizontal = 4.dp, vertical = 0.dp)
                            ) { Text("← Up", fontSize = 10.sp) }
                        }
                    }

                    LazyColumn(Modifier.weight(1f).fillMaxWidth()) {
                        items(files, key = { it.optString("path") }) { f ->
                            val isDir = f.optBoolean("directory")
                            val path = f.optString("path")
                            val clipboard = LocalClipboardManager.current
                            val open = { if (isDir) onFolder(path) else openFileInTab(path) }
                            var actionsOpen by remember { mutableStateOf(false) }
                            val fileMenu: @Composable (() -> Unit) -> Unit = { dismiss ->
                                DropdownMenuItem(text = { Text("Copy path") }, onClick = {
                                    clipboard.setText(AnnotatedString(path))
                                    dismiss()
                                })
                                if (!isEnvironmentPath(path)) {
                                    DropdownMenuItem(text = { Text("Rename") }, enabled = !changingEntry, onClick = {
                                        dismiss()
                                        chooseAction(FileAction.Rename, path)
                                    })
                                }
                                DropdownMenuItem(text = { Text("Delete") }, enabled = !changingEntry, onClick = {
                                    dismiss()
                                    chooseAction(FileAction.Delete, path)
                                })
                                if (f.optBoolean("downloadable")) {
                                    DropdownMenuItem(text = { Text("Download") }, onClick = {
                                        dismiss()
                                        onDownload(path)
                                    })
                                }
                            }
                            WorkspaceContextMenu(
                                modifier = Modifier.fillMaxWidth(),
                                onClick = open,
                                menu = fileMenu
                            ) {
                                Row(
                                    Modifier.fillMaxWidth().padding(vertical = 6.dp, horizontal = 4.dp),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    Icon(if (isDir) Icons.Default.Folder else Icons.Default.Description, null, Modifier.size(15.dp),
                                        tint = if (isDir) Color(0xFFFBBF24) else MaterialTheme.colorScheme.primary)
                                    Spacer(Modifier.width(6.dp))
                                    Text(f.optString("name"), modifier = Modifier.weight(1f), fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                    if (f.optBoolean("downloadable")) {
                                        IconButton(onClick = { onDownload(path) }) {
                                            Icon(Icons.Default.Download, "Download ${f.optString("name")}")
                                        }
                                    }
                                    Box {
                                        IconButton(onClick = { actionsOpen = true }) {
                                            Icon(Icons.Default.MoreVert, "Actions for ${f.optString("name")}")
                                        }
                                        DropdownMenu(expanded = actionsOpen, onDismissRequest = { actionsOpen = false }) {
                                            fileMenu { actionsOpen = false }
                                        }
                                    }
                                }
                            }
                            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.3f))
                        }
                    }
                }
                if (wide) {
                    VerticalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                    Spacer(Modifier.width(8.dp))
                }
            }

            // Code Editors: Single View or Split View
            if (wide || !showFileList) {
            if (activeTab.isBlank() && openTabs.isEmpty()) {
                Box(Modifier.weight(1f).fillMaxHeight(), contentAlignment = Alignment.Center) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Icon(Icons.Default.Code, null, modifier = Modifier.size(48.dp), tint = MaterialTheme.colorScheme.outlineVariant)
                        Spacer(Modifier.height(8.dp))
                        Text("Select a file from the explorer or search to edit", style = MaterialTheme.typography.bodyMedium)
                    }
                }
            } else if (!canSplitEditors || !isSplitView || secondPath.isBlank() || isEnvironmentPath(activeTab) || isEnvironmentPath(secondPath)) {
                // Single Full Width Editor Pane
                val currentContent = tabBodies[activeTab].orEmpty()
                val isEnv = isEnvironmentPath(activeTab)
                Column(Modifier.weight(1f).fillMaxHeight()) {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(bottom = 4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Text(activeTab, Modifier.weight(1f), style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            if (isEnv) {
                                TextButton(onClick = { maskSecrets = !maskSecrets }) {
                                    Icon(if (maskSecrets) Icons.Default.Visibility else Icons.Default.VisibilityOff, null, Modifier.size(14.dp))
                                    Spacer(Modifier.width(4.dp))
                                    Text(if (maskSecrets) "Edit values" else "Hide values", fontSize = 11.sp)
                                }
                            }
                            Button(
                                enabled = !isEnv || !maskSecrets,
                                onClick = { saveTabContent(activeTab, currentContent) },
                                contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
                                modifier = Modifier.height(30.dp)
                            ) {
                                Icon(Icons.Default.Save, null, Modifier.size(13.dp))
                                Spacer(Modifier.width(4.dp))
                                Text("Save", fontSize = 11.sp)
                            }
                        }
                    }
                    val displayValue = if (isEnv && maskSecrets) "# Values hidden. Select Edit values." else currentContent

                    CodeEditorWithLineNumbers(
                        value = displayValue,
                        onValueChange = { newVal ->
                            if (!isEnv || !maskSecrets) {
                                tabBodies[activeTab] = newVal
                            }
                        },
                        filePath = activeTab,
                        readOnly = isEnv && maskSecrets,
                        modifier = Modifier.weight(1f).fillMaxWidth()
                    )
                    if (!isEnv || !maskSecrets) KeyboardAccessoryBar(
                        onInsertText = { insertText ->
                            val current = tabBodies[activeTab] ?: body
                            val updated = current + insertText
                            tabBodies[activeTab] = updated
                        }
                    )
                }
            } else {
                // 2-Column Split-View Side-by-Side Editors
                val pane1Content = tabBodies[activeTab].orEmpty()
                val pane2Path = secondPath
                val pane2Content = tabBodies[pane2Path] ?: ""

                Row(Modifier.weight(1f).fillMaxHeight(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    // Pane 1 (Left)
                    Column(Modifier.weight(1f).fillMaxHeight()) {
                        Row(
                            modifier = Modifier.fillMaxWidth().padding(bottom = 4.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween
                        ) {
                            Text("Pane 1: ${activeTab.substringAfterLast('/')}", fontWeight = FontWeight.Bold, fontSize = 12.sp, color = MaterialTheme.colorScheme.primary)
                            Button(
                                onClick = { saveTabContent(activeTab, pane1Content) },
                                contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp),
                                modifier = Modifier.height(28.dp)
                            ) { Text("Save", fontSize = 10.sp) }
                        }
                        CodeEditorWithLineNumbers(
                            value = pane1Content,
                            onValueChange = { newVal ->
                                tabBodies[activeTab] = newVal
                            },
                            filePath = activeTab,
                            modifier = Modifier.fillMaxSize()
                        )
                    }

                    VerticalDivider(color = MaterialTheme.colorScheme.outlineVariant)

                    // Pane 2 (Right)
                    Column(Modifier.weight(1f).fillMaxHeight()) {
                        Row(
                            modifier = Modifier.fillMaxWidth().padding(bottom = 4.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween
                        ) {
                            Text("Pane 2: ${pane2Path.substringAfterLast('/')}", fontWeight = FontWeight.Bold, fontSize = 12.sp, color = Color(0xFF38BDF8))
                            Button(
                                onClick = { saveTabContent(pane2Path, pane2Content) },
                                contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp),
                                modifier = Modifier.height(28.dp)
                            ) { Text("Save", fontSize = 10.sp) }
                        }
                        CodeEditorWithLineNumbers(
                            value = pane2Content,
                            onValueChange = { newVal ->
                                tabBodies[pane2Path] = newVal
                            },
                            filePath = pane2Path,
                            modifier = Modifier.fillMaxSize()
                        )
                    }
                }
            }
        }
        }
    }
    }
}

@Composable
private fun SettingsScreen(
    section: WorkspaceSettingsSection,
    deviceDiagnostics: DeviceDiagnosticsState,
    diagnosticTask: String,
    onSelectSection: (WorkspaceSettingsSection) -> Unit,
    onClose: () -> Unit,
    account: AccountControls,
    latestApk: JSONObject?,
    onInstallApk: (String) -> Unit,
    downloadingApk: Boolean,
    online: Boolean,
    agents: List<JSONObject> = emptyList(),
    selectedProject: String = "",
    api: LocalApi? = null,
    cliVersions: CliVersions? = null,
    installingCli: String? = null,
    onInstallCli: (String) -> Unit = {},
    cliAuthStatus: AllCliAuthStatus = AllCliAuthStatus(),
    keySummary: ProviderKeySummary = ProviderKeySummary(),
    authBusy: Boolean = false,
    onSignInCli: (String) -> Unit = {},
    onSignOutCli: (String) -> Unit = {},
    onSaveProviderKey: (String, String) -> Unit = { _, _ -> },
    onRefreshKeySummary: () -> Unit = {},
    remoteConfig: RemoteBridgeConfig = RemoteBridgeConfig(),
    onSaveRemoteConfig: (RemoteBridgeConfig) -> Unit = {},
    notify: (Throwable) -> Unit = {}
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var instructionContent by remember { mutableStateOf("") }
    var instructionFile by remember { mutableStateOf("AGENTS.md") }
    var instructionProject by remember { mutableStateOf("") }
    var loadingInstructions by remember { mutableStateOf(false) }
    var codexProotBypass by remember { mutableStateOf(false) }
    var savingSecurity by remember { mutableStateOf(false) }

    LaunchedEffect(selectedProject, section, online) {
        if (section == WorkspaceSettingsSection.Projects && selectedProject.isNotBlank() && api != null) {
            loadingInstructions = true
            instructionProject = ""
            runCatching {
                val res = api.projectInstructions(selectedProject)
                instructionFile = res.optString("file", "AGENTS.md")
                instructionContent = res.optString("content", "")
                instructionProject = selectedProject
            }.onFailure { notify(it) }
            loadingInstructions = false
        }
        if (section == WorkspaceSettingsSection.Account && online && api != null) {
            runCatching {
                val s = api.settings()
                codexProotBypass = s.optBoolean("codex_proot_sandbox_bypass", false)
            }
        }
    }

    WorkspaceSettingsLayout(section, onSelectSection, onClose) {
        when (section) {
            WorkspaceSettingsSection.Connection -> {
                Surface(
                    color = MaterialTheme.colorScheme.primaryContainer,
                    shape = RoundedCornerShape(10.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Default.CloudDone, null, tint = MaterialTheme.colorScheme.onPrimaryContainer, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(8.dp))
                            Text(
                                "Bridge connection",
                                style = MaterialTheme.typography.titleSmall,
                                fontWeight = FontWeight.Bold,
                                color = MaterialTheme.colorScheme.onPrimaryContainer,
                                modifier = Modifier.weight(1f)
                            )
                            Surface(
                                color = if (online) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error,
                                shape = RoundedCornerShape(4.dp)
                            ) {
                                Text(
                                    if (online) "CONNECTED" else "OFFLINE",
                                    modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
                                    style = MaterialTheme.typography.labelSmall,
                                    color = if (online) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onError,
                                    fontWeight = FontWeight.Bold
                                )
                            }
                        }
                        Text(
                            if (remoteConfig.remoteUrl.isNotBlank()) "Server: ${remoteConfig.remoteUrl}" else "Enter your Remote Bridge URL (Cloudflare Tunnel / WSL2) below.",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onPrimaryContainer
                        )
                    }
                }

                // Remote Dev Server (Cloudflare Tunnel / WSL2)
                var rEnabled by remember(remoteConfig) { mutableStateOf(remoteConfig.enabled) }
                var rUrl by remember(remoteConfig) { mutableStateOf(remoteConfig.remoteUrl) }
                var rToken by remember(remoteConfig) { mutableStateOf(remoteConfig.remoteToken) }
                var rCfId by remember(remoteConfig) { mutableStateOf(remoteConfig.cfClientId) }
                var rCfSecret by remember(remoteConfig) { mutableStateOf(remoteConfig.cfClientSecret) }
                var rStatus by remember { mutableStateOf<String?>(null) }
                var rTesting by remember { mutableStateOf(false) }

                Surface(
                    color = MaterialTheme.colorScheme.surfaceVariant,
                    shape = RoundedCornerShape(10.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                            Icon(Icons.Default.Cloud, null, tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(20.dp))
                            Spacer(Modifier.width(10.dp))
                            Column(Modifier.weight(1f)) {
                                Text(
                                    "Remote Dev Server (Cloudflare Tunnel / WSL2)",
                                    style = MaterialTheme.typography.titleSmall,
                                    fontWeight = FontWeight.Bold
                                )
                                Text(
                                    if (remoteConfig.enabled && remoteConfig.remoteUrl.isNotBlank()) "Active: ${remoteConfig.remoteUrl}" else "Set the HTTPS address of your Bridge",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            }
                            Switch(checked = rEnabled, onCheckedChange = { rEnabled = it })
                        }
                        OutlinedTextField(
                            value = rUrl,
                            onValueChange = { rUrl = it },
                            label = { Text("Remote Bridge URL (e.g. https://bridge.example.com)") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                        )
                        rStatus?.let {
                            Text(it, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary)
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedButton(
                                enabled = !rTesting && rUrl.isNotBlank(),
                                onClick = {
                                    rTesting = true
                                    rStatus = "Testing connection..."
                                    scope.launch {
                                        val testApi = LocalApi(
                                            deviceToken = remoteConfig.accountSession.takeIf {
                                                rUrl.trim().trimEnd('/') == remoteConfig.remoteUrl
                                            }.orEmpty().ifBlank { rToken.trim() },
                                            baseUrl = rUrl.trim(),
                                            extraHeaders = buildMap {
                                                if (rCfId.isNotBlank()) put("CF-Access-Client-Id", rCfId.trim())
                                                if (rCfSecret.isNotBlank()) put("CF-Access-Client-Secret", rCfSecret.trim())
                                            }
                                        )
                                        rStatus = runCatching {
                                            if (testApi.healthInfo()?.optBoolean("ok") != true) error("Bridge unavailable")
                                            val status = runCatching { testApi.accountStatus() }.getOrNull()
                                            when {
                                                status?.optBoolean("authenticated") == true -> "Connected and signed in"
                                                status?.optString("mode") in setOf("oidc", "pairing") -> "Connected. Save the address to sign in or pair."
                                                else -> {
                                                    testApi.projects()
                                                    "Connected and authenticated"
                                                }
                                            }
                                        }.getOrElse { "Check the Bridge URL or access settings" }
                                        rTesting = false
                                    }
                                }
                            ) { Text(if (rTesting) "Testing..." else "Test") }
                            Button(
                                onClick = {
                                    onSaveRemoteConfig(
                                        remoteConfig.copy(
                                            enabled = rEnabled,
                                            remoteUrl = rUrl.trim().trimEnd('/'),
                                            remoteToken = rToken.trim(),
                                            cfClientId = rCfId.trim(),
                                            cfClientSecret = rCfSecret.trim(),
                                            accountSession = remoteConfig.accountSession.takeIf { rUrl.trim().trimEnd('/') == remoteConfig.remoteUrl }.orEmpty(),
                                            pendingVerifier = remoteConfig.pendingVerifier.takeIf { rUrl.trim().trimEnd('/') == remoteConfig.remoteUrl }.orEmpty(),
                                            pendingLoginUntil = remoteConfig.pendingLoginUntil.takeIf { rUrl.trim().trimEnd('/') == remoteConfig.remoteUrl } ?: 0,
                                        )
                                    )
                                    rStatus = "Bridge settings saved"
                                }
                            ) { Text("Save Remote Config") }
                        }
                        if (account.enabled) {
                            TextButton(onClick = account.open) { Text(if (account.signedIn) "Account and devices" else "Sign in or pair this device") }
                        }
                        SettingsAdvanced("Cloudflare Access and device token") {
                            OutlinedTextField(
                                value = rToken,
                                onValueChange = { rToken = it },
                                label = { Text("Server Device Token") },
                                singleLine = true,
                                visualTransformation = androidx.compose.ui.text.input.PasswordVisualTransformation(),
                                modifier = Modifier.fillMaxWidth()
                            )
                            Column(verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                                OutlinedTextField(
                                    value = rCfId,
                                    onValueChange = { rCfId = it },
                                    label = { Text("CF-Access-Client-Id (optional)") },
                                    singleLine = true,
                                    modifier = Modifier.fillMaxWidth()
                                )
                                OutlinedTextField(
                                    value = rCfSecret,
                                    onValueChange = { rCfSecret = it },
                                    label = { Text("CF-Access-Client-Secret (optional)") },
                                    singleLine = true,
                                    visualTransformation = androidx.compose.ui.text.input.PasswordVisualTransformation(),
                                    modifier = Modifier.fillMaxWidth()
                                )
                            }
                        }
                    }
                }

            }

            WorkspaceSettingsSection.Account -> {
                if (account.enabled) {
                    Button(onClick = account.open) { Text("Manage account and devices") }
                }
                GitHubUnifiedAccountCard(
                    authState = cliAuthStatus.github,
                    summary = keySummary,
                    gitVersion = cliVersions?.git ?: "Git",
                    busy = installingCli != null || authBusy,
                    onSignIn = { onSignInCli("GitHub") },
                    onSignOut = { onSignOutCli("GitHub") }
                )
                SettingsAdvanced("Execution policy") {
                    Surface(
                        color = if (codexProotBypass) MaterialTheme.colorScheme.errorContainer else MaterialTheme.colorScheme.surfaceVariant,
                        shape = RoundedCornerShape(10.dp),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp)
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text(
                                    "Codex Build in Embedded PRoot (Disable Linux Bubblewrap Sandbox)",
                                    style = MaterialTheme.typography.labelLarge,
                                    fontWeight = FontWeight.Bold,
                                    color = if (codexProotBypass) MaterialTheme.colorScheme.onErrorContainer else MaterialTheme.colorScheme.onSurface
                                )
                                Text(
                                    "Opt-in (OFF by default): Passes --sandbox danger-full-access ONLY for Codex Build inside PRoot; Plan remains read-only.",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = if (codexProotBypass) MaterialTheme.colorScheme.onErrorContainer else MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            }
                            Spacer(Modifier.width(8.dp))
                            Switch(
                                checked = codexProotBypass,
                                enabled = online && api != null && !savingSecurity,
                                onCheckedChange = { checked ->
                                    if (api == null) return@Switch
                                    savingSecurity = true
                                    scope.launch {
                                        runCatching { api.updateSettings(checked) }
                                            .onSuccess { res ->
                                                codexProotBypass = res.optBoolean("codex_proot_sandbox_bypass", checked)
                                                notify(Throwable(if (codexProotBypass) "Enabled Codex Build PRoot opt-in" else "Restored default Codex sandbox"))
                                            }
                                            .onFailure { notify(it) }
                                        savingSecurity = false
                                    }
                                }
                            )
                        }
                    }
                }
            }

            WorkspaceSettingsSection.Agents -> {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    OfficialCliCard(
                        title = "OpenAI Codex CLI",
                        subtitle = cliVersions?.codex ?: "Official Codex CLI",
                        authState = cliAuthStatus.codex,
                        isInstalled = cliVersions?.codex != null,
                        isInstalling = installingCli == "Codex",
                        anyInstalling = installingCli != null || authBusy,
                        onSignIn = { onSignInCli("Codex") },
                        onSignOut = { onSignOutCli("Codex") },
                        onInstallOrUpdate = { onInstallCli("Codex") }
                    )

                    OfficialCliCard(
                        title = "Google Antigravity CLI",
                        subtitle = cliVersions?.agy ?: "Official Antigravity CLI (agy)",
                        authState = cliAuthStatus.agy,
                        isInstalled = cliVersions?.agy != null,
                        isInstalling = installingCli == "AGY",
                        anyInstalling = installingCli != null || authBusy,
                        onSignIn = { onSignInCli("AGY") },
                        onSignOut = { onSignOutCli("AGY") },
                        onInstallOrUpdate = { onInstallCli("AGY") }
                    )

                    OfficialCliCard(
                        title = "Anthropic Claude Code",
                        subtitle = cliVersions?.claude ?: "Official Claude Code CLI",
                        authState = cliAuthStatus.claude,
                        isInstalled = cliVersions?.claude != null,
                        isInstalling = installingCli == "Claude",
                        anyInstalling = installingCli != null || authBusy,
                        onSignIn = { onSignInCli("Claude") },
                        onSignOut = { onSignOutCli("Claude") },
                        onInstallOrUpdate = { onInstallCli("Claude") }
                    )

                    SettingsAdvanced("Provider API keys") {
                        ProviderApiKeysCard(
                            summary = keySummary,
                            busy = authBusy,
                            onSaveKey = onSaveProviderKey
                        )
                    }

                    if (agents.isNotEmpty()) {
                        Row(
                            modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text("Bridge Adapters:", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
                            agents.forEach { a ->
                                val display = a.optString("display_name")
                                val avail = a.optBoolean("available", false)
                                Surface(
                                    color = MaterialTheme.colorScheme.surfaceVariant,
                                    shape = RoundedCornerShape(6.dp)
                                ) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp)
                                    ) {
                                        Box(
                                            Modifier.size(6.dp).clip(CircleShape).background(
                                                if (avail) MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.outline
                                            )
                                        )
                                        Spacer(Modifier.width(5.dp))
                                        Text(display, style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Medium)
                                    }
                                }
                            }
                        }
                    }
                }
            }

            WorkspaceSettingsSection.Projects -> {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        "Per-Project Instructions ($instructionFile)",
                        style = MaterialTheme.typography.titleSmall,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.weight(1f)
                    )
                    if (selectedProject.isNotBlank()) {
                        Button(
                            enabled = !loadingInstructions && instructionProject == selectedProject,
                            onClick = {
                                if (api != null && instructionProject == selectedProject) {
                                    val project = selectedProject
                                    val content = instructionContent
                                    scope.launch {
                                        runCatching {
                                            api.saveProjectInstructions(project, content)
                                        }.onSuccess { notify(Throwable("Saved $instructionFile")) }
                                         .onFailure { notify(it) }
                                    }
                                }
                            },
                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
                            modifier = Modifier.height(30.dp)
                        ) {
                            Icon(Icons.Default.Save, null, Modifier.size(14.dp))
                            Spacer(Modifier.width(4.dp))
                            Text("Save", style = MaterialTheme.typography.labelSmall)
                        }
                    }
                }
                if (selectedProject.isBlank()) {
                    Text("Select a project from the sidebar to inspect or edit instructions.", style = MaterialTheme.typography.bodySmall)
                } else if (loadingInstructions) {
                    CircularProgressIndicator(Modifier.padding(12.dp).size(20.dp))
                } else if (instructionProject != selectedProject) {
                    Text("Could not load project instructions.", style = MaterialTheme.typography.bodySmall)
                } else {
                    OutlinedTextField(
                        value = instructionContent,
                        onValueChange = { instructionContent = it },
                        label = { Text("$selectedProject / $instructionFile (auto-injected into prompts)") },
                        placeholder = { Text("# Project Guidelines\n- Build: npm run build\n- Test: npm test") },
                        modifier = Modifier.fillMaxWidth().heightIn(min = 140.dp),
                        textStyle = MaterialTheme.typography.bodySmall,
                        maxLines = 8
                    )
                }
            }

            WorkspaceSettingsSection.Server -> {
                Text(
                    "OmniDev Tablet ${BuildConfig.VERSION_NAME} · Build ${BuildConfig.VERSION_CODE}",
                    style = MaterialTheme.typography.labelLarge,
                )
                DevOpsPanel(api, online, latestApk, downloadingApk, onInstallApk)
                SettingsAdvanced("Check this device") {
                    DeviceDiagnosticsPanel(deviceDiagnostics, api, diagnosticTask, remoteConfig.remoteUrl)
                    // Background Survival & Battery Optimization Card
                    val pm = remember(context) { context.getSystemService(android.content.Context.POWER_SERVICE) as? android.os.PowerManager }
                    var ignoringBattery by remember {
                        mutableStateOf(
                            if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.M) {
                                pm?.isIgnoringBatteryOptimizations(context.packageName) == true
                            } else true
                        )
                    }
                    Surface(
                        color = MaterialTheme.colorScheme.surfaceVariant,
                        shape = RoundedCornerShape(10.dp),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.padding(12.dp)
                        ) {
                            Icon(
                                Icons.Default.BatteryChargingFull,
                                null,
                                tint = if (ignoringBattery) MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.primary,
                                modifier = Modifier.size(20.dp)
                            )
                            Spacer(Modifier.width(10.dp))
                            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                Text(
                                    "Background Survival & Battery",
                                    style = MaterialTheme.typography.titleSmall,
                                    fontWeight = FontWeight.Bold
                                )
                                Text(
                                    if (ignoringBattery) "Unrestricted background execution enabled (WakeLock + Foreground Service active)"
                                    else "Battery optimization active — HUAWEI/Android may pause long tasks when screen is off",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = if (ignoringBattery) MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            }
                            Spacer(Modifier.width(8.dp))
                            FilledTonalButton(
                                onClick = {
                                    if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.M) {
                                        val intent = Intent(
                                            android.provider.Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                                            Uri.parse("package:${context.packageName}")
                                        )
                                        runCatching { context.startActivity(intent) }.onFailure {
                                            runCatching {
                                                context.startActivity(Intent(android.provider.Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
                                            }
                                        }
                                        ignoringBattery = pm?.isIgnoringBatteryOptimizations(context.packageName) == true
                                    }
                                },
                                contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
                                modifier = Modifier.height(32.dp)
                            ) {
                                Text(if (ignoringBattery) "Allowed" else "Allow Unrestricted", style = MaterialTheme.typography.labelSmall)
                            }
                        }
                    }
                }
                SettingsAdvanced("Webhooks and Coolify") {
                    // Server Webhook Notifications (ntfy / Discord / Telegram)
                    var whUrl by remember { mutableStateOf("") }
                    var whHint by remember { mutableStateOf("") }
                    var whStatus by remember { mutableStateOf<String?>(null) }
                    LaunchedEffect(online, api) {
                        if (online && api != null) {
                            runCatching { api.settings() }.onSuccess { s ->
                                whHint = if (s.optBoolean("notify_webhook_configured", false)) {
                                    "Configured (${s.optString("notify_webhook_hint", "active")})"
                                } else "Not configured"
                            }
                        }
                    }
                    Surface(
                        color = MaterialTheme.colorScheme.surfaceVariant,
                        shape = RoundedCornerShape(10.dp),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Icon(Icons.Default.Notifications, null, tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(20.dp))
                                Spacer(Modifier.width(10.dp))
                                Column(Modifier.weight(1f)) {
                                    Text("Webhook Notifications (ntfy / Discord / Telegram)", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
                                    Text(whHint.ifBlank { "Notify phone/tablet when tasks complete or need approval" }, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                            }
                            OutlinedTextField(
                                value = whUrl,
                                onValueChange = { whUrl = it },
                                label = { Text("Webhook URL (leave blank + Save to clear)") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth()
                            )
                            whStatus?.let { Text(it, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary) }
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                Button(
                                    enabled = online && api != null,
                                    onClick = {
                                        scope.launch {
                                            runCatching { api?.updateWebhookUrl(whUrl.trim()) }
                                                .onSuccess { res ->
                                                    whHint = if (res?.optBoolean("notify_webhook_configured", false) == true) "Configured (${res.optString("notify_webhook_hint", "active")})" else "Not configured"
                                                    whUrl = ""
                                                    whStatus = "Webhook saved"
                                                }
                                                .onFailure { whStatus = it.message ?: "Failed" }
                                        }
                                    }
                                ) { Text("Save Webhook") }
                                OutlinedButton(
                                    enabled = online && api != null,
                                    onClick = {
                                        scope.launch {
                                            runCatching { api?.testWebhook() }
                                                .onSuccess { whStatus = "Test notification sent" }
                                                .onFailure { whStatus = it.message ?: "Test failed" }
                                        }
                                    }
                                ) { Text("Test") }
                            }
                        }
                    }
                    // Coolify Integration Settings Card
                    var coolifyUrlInput by remember(keySummary.coolifyUrl) { mutableStateOf(keySummary.coolifyUrl) }
                    var coolifyTokenInput by remember { mutableStateOf("") }
                    var coolifyBusy by remember { mutableStateOf(false) }
                    var coolifyTestResult by remember { mutableStateOf("") }
                    Surface(
                        color = MaterialTheme.colorScheme.surfaceVariant,
                        shape = RoundedCornerShape(10.dp),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Icon(Icons.Default.RocketLaunch, null, tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(18.dp))
                                Spacer(Modifier.width(8.dp))
                                Text("Coolify Deployment Integration", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
                                Spacer(Modifier.weight(1f))
                                Surface(
                                    color = if (keySummary.coolifyConfigured) MaterialTheme.colorScheme.tertiaryContainer else MaterialTheme.colorScheme.surface,
                                    shape = RoundedCornerShape(6.dp)
                                ) {
                                    Text(
                                        if (keySummary.coolifyConfigured) "Configured (${keySummary.coolifyTokenHint})" else "Not Configured",
                                        style = MaterialTheme.typography.labelSmall,
                                        color = if (keySummary.coolifyConfigured) MaterialTheme.colorScheme.onTertiaryContainer else MaterialTheme.colorScheme.onSurfaceVariant,
                                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp)
                                    )
                                }
                            }
                            Text(
                                "Connect your Coolify v4 instance so the agent can inspect project deployments & redacted error logs without exposing your API token.",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                            OutlinedTextField(
                                value = coolifyUrlInput,
                                onValueChange = { coolifyUrlInput = it },
                                label = { Text("Coolify URL (e.g. https://coolify.example.com)") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth()
                            )
                            OutlinedTextField(
                                value = coolifyTokenInput,
                                onValueChange = { coolifyTokenInput = it },
                                label = { Text(if (keySummary.coolifyConfigured) "API Token (leave blank to keep ${keySummary.coolifyTokenHint})" else "Coolify API Token (Bearer)") },
                                singleLine = true,
                                visualTransformation = PasswordVisualTransformation(),
                                modifier = Modifier.fillMaxWidth()
                            )
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                                Button(
                                    enabled = !coolifyBusy && coolifyUrlInput.isNotBlank(),
                                    onClick = {
                                        val u = coolifyUrlInput.trim().trimEnd('/')
                                        val t = coolifyTokenInput.trim()
                                        SecureSecrets.saveKey(context, SecureSecrets.KEY_COOLIFY_URL, u)
                                        if (t.isNotBlank()) {
                                            SecureSecrets.saveKey(context, SecureSecrets.KEY_COOLIFY_TOKEN, t)
                                            coolifyTokenInput = ""
                                        }
                                        onRefreshKeySummary()
                                        coolifyTestResult = "Saved locally; syncing to server..."
                                        if (api != null && online) {
                                            scope.launch {
                                                val patch = JSONObject().put("COOLIFY_URL", u)
                                                if (t.isNotBlank()) patch.put("COOLIFY_TOKEN", t)
                                                runCatching { api.updateServerSecrets(patch) }
                                                    .onSuccess {
                                                        onRefreshKeySummary()
                                                        coolifyTestResult = "Saved & synced to bridge server"
                                                    }
                                                    .onFailure { e -> coolifyTestResult = "Saved locally (server sync: ${e.message})" }
                                            }
                                        } else {
                                            coolifyTestResult = "Saved to Android KeyStore"
                                        }
                                    }
                                ) {
                                    Text("Save Coolify")
                                }
                                OutlinedButton(
                                    enabled = !coolifyBusy && api != null && online && coolifyUrlInput.isNotBlank(),
                                    onClick = {
                                        val u = coolifyUrlInput.trim().trimEnd('/')
                                        val t = coolifyTokenInput.trim().ifBlank {
                                            SecureSecrets.getKey(context, SecureSecrets.KEY_COOLIFY_TOKEN)
                                        }
                                        if (t.isBlank()) {
                                            coolifyTestResult = "Enter or save an API token first"
                                            return@OutlinedButton
                                        }
                                        coolifyBusy = true
                                        coolifyTestResult = "Testing connection..."
                                        scope.launch {
                                            runCatching { api!!.coolifyTest(u, t) }
                                                .onSuccess { res ->
                                                    val ver = res.optString("version", "ok")
                                                    coolifyTestResult = "Connected! Coolify $ver"
                                                }
                                                .onFailure { e ->
                                                    coolifyTestResult = "Error: ${e.message ?: e.javaClass.simpleName}"
                                                }
                                            coolifyBusy = false
                                        }
                                    }
                                ) {
                                    Text("Test Connection")
                                }
                            }
                            if (coolifyTestResult.isNotBlank()) {
                                Text(
                                    coolifyTestResult,
                                    style = MaterialTheme.typography.labelSmall,
                                    color = if (coolifyTestResult.startsWith("Connected") || coolifyTestResult.startsWith("Saved"))
                                        MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.error
                                )
                            }
                        }
                    }
                }
                SettingsAdvanced("Workflow guide") {
                    Text("Use Plan to review proposed changes before starting a Build.")
                    Text("Open Split view to follow the chat and live preview side by side.")
                }
            }
        }
    }
}

@Composable
fun GitReviewDialog(
    project: String,
    api: LocalApi,
    onDismiss: () -> Unit,
    onCommitted: () -> Unit,
    notify: (Throwable) -> Unit,
    onAutoFixPrompt: ((String) -> Unit)? = null,
    initialTab: Int = 0,
    onStatusChanged: () -> Unit = {},
    workspaceAccount: Boolean = false,
    managedGitHub: Boolean = false,
    bridgePat: Boolean = false,
) {
    val scope = rememberCoroutineScope()
    val dialogCtx = LocalContext.current
    var selectedTab by remember { mutableStateOf(initialTab) } // 0: Changes, 1: Branches & Sync, 2: History, 3: Worktrees
    var loading by remember { mutableStateOf(true) }
    var statusObj by remember { mutableStateOf<JSONObject?>(null) }
    var diffText by remember { mutableStateOf("") }
    var selectedFileDiff by remember { mutableStateOf<String?>(null) }
    var commitMessage by remember { mutableStateOf("") }
    var committing by remember { mutableStateOf(false) }
    var aiGenerating by remember { mutableStateOf(false) }
    var branches by remember { mutableStateOf<List<String>>(emptyList()) }
    var currentBranch by remember { mutableStateOf("") }
    var showNewBranchDialog by remember { mutableStateOf(false) }
    var newBranchName by remember { mutableStateOf("") }
    var showAuditDialog by remember { mutableStateOf(false) }
    var auditLoading by remember { mutableStateOf(false) }
    var auditResult by remember { mutableStateOf<JSONObject?>(null) }
    var showPushDialog by remember { mutableStateOf(false) }
    var pushing by remember { mutableStateOf(false) }
    var pulling by remember { mutableStateOf(false) }
    var pullResult by remember { mutableStateOf<String?>(null) }
    var logCommits by remember { mutableStateOf<List<JSONObject>>(emptyList()) }
    var worktrees by remember { mutableStateOf<List<JSONObject>>(emptyList()) }
    var rollbackTargetSha by remember { mutableStateOf<String?>(null) }
    var showDiscardAllConfirm by remember { mutableStateOf(false) }
    var originUrl by remember { mutableStateOf("") }
    var hasOriginRemote by remember { mutableStateOf(false) }
    var newRepoName by remember(project) { mutableStateOf(project.substringAfter('~')) }
    var isPrivateRepo by remember { mutableStateOf(true) }
    var newRepoDesc by remember(project) { mutableStateOf("Created with Tablet Agent Studio") }
    var createNewRepoMode by remember { mutableStateOf(false) }
    var hasConflicts by remember { mutableStateOf(false) }
    var conflictedFiles by remember { mutableStateOf<List<String>>(emptyList()) }
    var resolvingConflicts by remember { mutableStateOf(false) }

    var showPrDialog by remember { mutableStateOf(false) }
    var draftingPr by remember { mutableStateOf(false) }
    var creatingPr by remember { mutableStateOf(false) }
    var prHeadBranch by remember { mutableStateOf("") }
    var prBaseBranch by remember { mutableStateOf("main") }
    var prTitle by remember { mutableStateOf("") }
    var prBody by remember { mutableStateOf("") }
    var showPrSuccessDialog by remember { mutableStateOf(false) }
    var createdPrUrl by remember { mutableStateOf("") }
    var gitBanner by remember { mutableStateOf<Pair<Boolean, String>?>(null) }

    fun refresh() {
        loading = true
        scope.launch {
            try {
                val st = api.gitStatus(project)
                val df = api.gitDiff(project)
                val br = api.gitBranches(project)
                val lg = api.gitLog(project, 40)
                val wt = if ('~' in project) JSONArray() else api.listWorktrees(project)
                statusObj = st
                diffText = df.optString("diff", "")
                currentBranch = br.optString("current", st.optString("branch", "HEAD"))
                val arrBr = br.optJSONArray("branches")
                if (arrBr != null) branches = (0 until arrBr.length()).map { arrBr.getString(it) }
                val arrLg = lg.optJSONArray("commits")
                if (arrLg != null) logCommits = (0 until arrLg.length()).map { arrLg.getJSONObject(it) }
                worktrees = (0 until wt.length()).map { wt.getJSONObject(it) }
                val arrRem = br.optJSONArray("remotes")
                hasOriginRemote = arrRem != null && (0 until arrRem.length()).any { arrRem.getString(it) == "origin" }
                originUrl = br.optString("origin_url", "")
                if (!hasOriginRemote && !bridgePat && !workspaceAccount) {
                    createNewRepoMode = true
                }
                val hasConf = st.optBoolean("has_conflicts", false)
                val confArr = st.optJSONArray("conflicted_files")
                hasConflicts = hasConf
                conflictedFiles = if (confArr != null) (0 until confArr.length()).map { confArr.getString(it) } else emptyList()
            } catch (e: Exception) {
                notify(e)
            } finally {
                loading = false
            }
        }
    }

    LaunchedEffect(project) {
        refresh()
    }

    AlertDialog(
        onDismissRequest = onDismiss,
        modifier = Modifier.fillMaxWidth(0.92f).fillMaxHeight(0.88f),
        title = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Default.History, null, Modifier.size(24.dp), tint = Color(0xFF3B82F6))
                    Spacer(Modifier.width(8.dp))
                    Text("Git Control Center", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    Spacer(Modifier.width(8.dp))
                    Surface(
                        color = MaterialTheme.colorScheme.primaryContainer,
                        shape = RoundedCornerShape(12.dp)
                    ) {
                        Text(
                            currentBranch.ifBlank { "HEAD" },
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp),
                            style = MaterialTheme.typography.labelSmall,
                            fontWeight = FontWeight.Bold,
                            color = MaterialTheme.colorScheme.onPrimaryContainer
                        )
                    }
                    Spacer(Modifier.weight(1f))
                    IconButton(onClick = { refresh() }, modifier = Modifier.size(32.dp)) {
                        Icon(Icons.Default.Refresh, contentDescription = "Refresh", modifier = Modifier.size(18.dp))
                    }
                }

                TabRow(
                    selectedTabIndex = selectedTab,
                    containerColor = MaterialTheme.colorScheme.surfaceContainerHighest,
                    contentColor = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.clip(RoundedCornerShape(8.dp))
                ) {
                    val clean = statusObj?.optBoolean("clean", true) ?: true
                    val uncommittedCount = statusObj?.optInt("uncommitted_count", 0) ?: 0
                    Tab(
                        selected = selectedTab == 0,
                        onClick = { selectedTab = 0 },
                        text = {
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                                Icon(Icons.Default.EditNote, contentDescription = null, modifier = Modifier.size(16.dp))
                                Text("Changes", fontSize = 12.sp, fontWeight = if (selectedTab == 0) FontWeight.Bold else FontWeight.Normal)
                                if (!clean && uncommittedCount > 0) {
                                    Badge(containerColor = Color(0xFFF59E0B), contentColor = Color.Black) { Text("$uncommittedCount") }
                                }
                            }
                        }
                    )
                    Tab(
                        selected = selectedTab == 1,
                        onClick = { selectedTab = 1 },
                        text = {
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                                Icon(Icons.Default.CallSplit, contentDescription = null, modifier = Modifier.size(16.dp))
                                Text("Branches & Sync", fontSize = 12.sp, fontWeight = if (selectedTab == 1) FontWeight.Bold else FontWeight.Normal)
                            }
                        }
                    )
                    Tab(
                        selected = selectedTab == 2,
                        onClick = { selectedTab = 2 },
                        text = {
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                                Icon(Icons.Default.History, contentDescription = null, modifier = Modifier.size(16.dp))
                                Text("History (${logCommits.size})", fontSize = 12.sp, fontWeight = if (selectedTab == 2) FontWeight.Bold else FontWeight.Normal)
                            }
                        }
                    )
                    if ('~' !in project) Tab(
                        selected = selectedTab == 3,
                        onClick = { selectedTab = 3 },
                        text = {
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                                Icon(Icons.Default.AccountTree, contentDescription = null, modifier = Modifier.size(16.dp))
                                Text("Worktrees (${worktrees.size})", fontSize = 12.sp, fontWeight = if (selectedTab == 3) FontWeight.Bold else FontWeight.Normal)
                            }
                        }
                    )
                }

                gitBanner?.let { (isSuccess, msg) ->
                    val bannerBg = if (isSuccess) MaterialTheme.colorScheme.tertiaryContainer else MaterialTheme.colorScheme.errorContainer
                    val bannerFg = if (isSuccess) MaterialTheme.colorScheme.onTertiaryContainer else MaterialTheme.colorScheme.onErrorContainer
                    Surface(
                        color = bannerBg,
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp)
                        ) {
                            Icon(
                                if (isSuccess) Icons.Default.CheckCircle else Icons.Default.Error,
                                contentDescription = null,
                                tint = bannerFg,
                                modifier = Modifier.size(16.dp)
                            )
                            Spacer(Modifier.width(8.dp))
                            Text(
                                msg,
                                color = bannerFg,
                                fontSize = 11.sp,
                                fontWeight = FontWeight.Medium,
                                modifier = Modifier.weight(1f),
                                maxLines = 2,
                                overflow = TextOverflow.Ellipsis
                            )
                            IconButton(onClick = { gitBanner = null }, modifier = Modifier.size(22.dp)) {
                                Icon(Icons.Default.Close, contentDescription = "Dismiss", tint = bannerFg, modifier = Modifier.size(14.dp))
                            }
                        }
                    }
                }
            }
        },
        text = {
            if (loading) {
                Box(Modifier.fillMaxWidth().height(240.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator()
                }
            } else {
                val clean = statusObj?.optBoolean("clean", true) ?: true
                val filesArr = statusObj?.optJSONArray("files")
                val filesList = if (filesArr != null) (0 until filesArr.length()).map { filesArr.getJSONObject(it) } else emptyList()

                Box(Modifier.fillMaxSize()) {
                    when (selectedTab) {
                        0 -> {
                            // --- TAB 0: Changes & Staging ---
                            Column(
                                modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()),
                                verticalArrangement = Arrangement.spacedBy(10.dp)
                            ) {
                                // Action Bar
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                                ) {
                                    FilledTonalButton(
                                        onClick = {
                                            aiGenerating = true
                                            scope.launch {
                                                try {
                                                    val res = api.gitAiCommit(project)
                                                    commitMessage = res.optString("message", "feat: update project files")
                                                } catch (e: Exception) {
                                                    gitBanner = false to (e.message ?: "AI Commit Msg failed")
                                                    notify(e)
                                                } finally {
                                                    aiGenerating = false
                                                }
                                            }
                                        },
                                        enabled = !aiGenerating && !clean,
                                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                                        modifier = Modifier.height(32.dp)
                                    ) {
                                        Icon(Icons.Default.AutoAwesome, null, Modifier.size(14.dp), tint = Color(0xFFA855F7))
                                        Spacer(Modifier.width(4.dp))
                                        Text(if (aiGenerating) "Generating…" else "✨ AI Auto-Commit Msg", fontSize = 11.sp, fontWeight = FontWeight.Bold)
                                    }

                                    Spacer(Modifier.weight(1f))

                                    if (!clean) {
                                        OutlinedButton(
                                            onClick = { showDiscardAllConfirm = true },
                                            colors = ButtonDefaults.outlinedButtonColors(contentColor = Color(0xFFEF4444)),
                                            contentPadding = PaddingValues(horizontal = 8.dp, vertical = 4.dp),
                                            modifier = Modifier.height(32.dp)
                                        ) {
                                            Icon(Icons.Default.DeleteSweep, null, Modifier.size(14.dp))
                                            Spacer(Modifier.width(4.dp))
                                            Text("Discard All", fontSize = 11.sp)
                                        }
                                    }
                                }

                                if (filesList.isNotEmpty()) {
                                    Text("Modified Files (${filesList.size}):", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
                                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                        filesList.forEach { fObj ->
                                            val st = fObj.optString("status", "M")
                                            val fName = fObj.optString("file", "")
                                            Surface(
                                                color = if (selectedFileDiff == fName) MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.4f) else MaterialTheme.colorScheme.surfaceVariant,
                                                shape = RoundedCornerShape(6.dp),
                                                modifier = Modifier.fillMaxWidth().clickable {
                                                    if (selectedFileDiff == fName) {
                                                        selectedFileDiff = null
                                                    } else {
                                                        selectedFileDiff = fName
                                                        scope.launch {
                                                            try {
                                                                val fDiff = api.gitFileDiff(project, fName)
                                                                diffText = fDiff.optString("diff", "")
                                                            } catch (e: Exception) {
                                                                notify(e)
                                                            }
                                                        }
                                                    }
                                                }
                                            ) {
                                                Row(
                                                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 6.dp),
                                                    verticalAlignment = Alignment.CenterVertically
                                                ) {
                                                    val badgeColor = when {
                                                        st.contains("M") -> Color(0xFFF59E0B)
                                                        st.contains("A") || st.contains("?") -> Color(0xFF10B981)
                                                        st.contains("D") -> Color(0xFFEF4444)
                                                        else -> Color(0xFF6B7280)
                                                    }
                                                    Surface(color = badgeColor.copy(alpha = 0.2f), shape = RoundedCornerShape(4.dp)) {
                                                        Text(st.trim().ifBlank { "?" }, modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp), color = badgeColor, fontSize = 10.sp, fontWeight = FontWeight.Bold)
                                                    }
                                                    Spacer(Modifier.width(8.dp))
                                                    Text(fName, fontSize = 12.sp, fontFamily = FontFamily.Monospace, modifier = Modifier.weight(1f))
                                                    IconButton(
                                                        onClick = {
                                                            scope.launch {
                                                                try {
                                                                    api.gitDiscard(project, fName)
                                                                    refresh()
                                                                } catch (e: Exception) {
                                                                    notify(e)
                                                                }
                                                            }
                                                        },
                                                        modifier = Modifier.size(24.dp)
                                                    ) {
                                                        Icon(Icons.Default.Close, contentDescription = "Discard file", modifier = Modifier.size(14.dp), tint = Color(0xFFEF4444))
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }

                                Text(
                                    if (selectedFileDiff != null) "Diff for $selectedFileDiff:" else "Unified Project Diff:",
                                    style = MaterialTheme.typography.labelSmall,
                                    fontWeight = FontWeight.Bold
                                )

                                Surface(
                                    color = MaterialTheme.colorScheme.surfaceContainerHighest,
                                    shape = RoundedCornerShape(8.dp),
                                    modifier = Modifier.fillMaxWidth().heightIn(min = 140.dp, max = 260.dp)
                                ) {
                                    val lines = diffText.ifBlank { "No changes detected in working tree." }.split("\n")
                                    Column(modifier = Modifier.padding(8.dp).verticalScroll(rememberScrollState())) {
                                        lines.forEach { line ->
                                            val lineColor = when {
                                                line.startsWith("+") && !line.startsWith("+++") -> Color(0xFF22C55E)
                                                line.startsWith("-") && !line.startsWith("---") -> Color(0xFFEF4444)
                                                line.startsWith("@@") -> Color(0xFF06B6D4)
                                                else -> MaterialTheme.colorScheme.onSurface
                                            }
                                            Text(
                                                text = line,
                                                color = lineColor,
                                                fontSize = 11.sp,
                                                fontFamily = FontFamily.Monospace,
                                                lineHeight = 15.sp
                                            )
                                        }
                                    }
                                }

                                FilledTonalButton(
                                    onClick = {
                                        showAuditDialog = true
                                        auditLoading = true
                                        scope.launch {
                                            runCatching { api.gitAudit(project) }
                                                .onSuccess { auditResult = it }
                                                .onFailure { notify(it) }
                                            auditLoading = false
                                        }
                                    },
                                    modifier = Modifier.fillMaxWidth()
                                ) {
                                    Icon(Icons.Default.Security, null, modifier = Modifier.size(16.dp))
                                    Spacer(Modifier.width(6.dp))
                                    Text("🛡️ Run AI Pre-Commit & Security Audit")
                                }

                                if (!clean) {
                                    OutlinedTextField(
                                        value = commitMessage,
                                        onValueChange = { commitMessage = it },
                                        label = { Text("Commit message (Conventional Commits)") },
                                        placeholder = { Text("feat: describe verified changes") },
                                        modifier = Modifier.fillMaxWidth(),
                                        maxLines = 3
                                    )
                                }
                            }
                        }

                        1 -> {
                            // --- TAB 1: Branches & Remote Sync ---
                            Column(
                                modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()),
                                verticalArrangement = Arrangement.spacedBy(12.dp)
                            ) {
                                // Active Branch & Sync Card
                                Card(
                                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainer),
                                    modifier = Modifier.fillMaxWidth()
                                ) {
                                    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                        Row(verticalAlignment = Alignment.CenterVertically) {
                                            Icon(Icons.Default.CallSplit, null, tint = Color(0xFF3B82F6), modifier = Modifier.size(20.dp))
                                            Spacer(Modifier.width(8.dp))
                                            Column {
                                                Text("Current Branch: $currentBranch", fontWeight = FontWeight.Bold, fontSize = 14.sp)
                                                Text("Remote tracking: origin/$currentBranch", fontSize = 11.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                            }
                                        }

                                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                            val ctx = LocalContext.current
                                            FilledTonalButton(
                                                onClick = {
                                                    pulling = true
                                                    scope.launch {
                                                        try {
                                                            val ghToken = if (bridgePat) "" else SecureSecrets.getKey(ctx, SecureSecrets.KEY_GITHUB)
                                                            val res = api.gitPull(project, "origin", currentBranch, ghToken)
                                                            val isConf = res.optBoolean("has_conflicts", false)
                                                            if (isConf) {
                                                                hasConflicts = true
                                                                val confArr = res.optJSONArray("conflicted_files")
                                                                if (confArr != null) conflictedFiles = (0 until confArr.length()).map { confArr.getString(it) }
                                                                pullResult = "⚠️ Merge conflicts detected in ${conflictedFiles.size} file(s)"
                                                                HapticFeedbackHelper.vibrateAlert(ctx)
                                                            } else {
                                                                pullResult = res.optString("output", "Pull complete")
                                                                HapticFeedbackHelper.vibrateSuccess(ctx)
                                                            }
                                                            refresh()
                                                        } catch (e: Exception) {
                                                            gitBanner = false to (e.message ?: "Pull failed")
                                                            notify(e)
                                                        } finally {
                                                            pulling = false
                                                        }
                                                    }
                                                },
                                                enabled = !pulling,
                                                modifier = Modifier.weight(1f)
                                            ) {
                                                Icon(Icons.Default.CloudDownload, contentDescription = null, modifier = Modifier.size(16.dp))
                                                Spacer(Modifier.width(6.dp))
                                                Text(if (pulling) "Pulling…" else "↓ Pull Remote")
                                            }

                                            Button(
                                                onClick = { showPushDialog = true },
                                                colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF2563EB)),
                                                modifier = Modifier.weight(1f)
                                            ) {
                                                Icon(if (hasOriginRemote) Icons.Default.CloudUpload else Icons.Default.AddCircle, contentDescription = null, modifier = Modifier.size(16.dp))
                                                Spacer(Modifier.width(6.dp))
                                                Text(if (hasOriginRemote) "↑ Push Remote" else "🚀 Create & Push GitHub")
                                            }
                                        }

                                        // 1-Click Create PR Button
                                        Button(
                                            onClick = {
                                                draftingPr = true
                                                scope.launch {
                                                    try {
                                                        val draft = api.gitDraftPr(project, "main")
                                                        prHeadBranch = draft.optString("head", currentBranch)
                                                        prBaseBranch = draft.optString("base", "main")
                                                        prTitle = draft.optString("title", "")
                                                        prBody = draft.optString("body", "")
                                                        showPrDialog = true
                                                    } catch (e: Exception) {
                                                        notify(e)
                                                    } finally {
                                                        draftingPr = false
                                                    }
                                                }
                                            },
                                            colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF7C3AED)),
                                            modifier = Modifier.fillMaxWidth().height(36.dp),
                                            enabled = !draftingPr
                                        ) {
                                            Icon(Icons.Default.CallMerge, contentDescription = null, modifier = Modifier.size(16.dp))
                                            Spacer(Modifier.width(6.dp))
                                            Text(if (draftingPr) "Drafting PR with AI…" else "🔀 Create Pull Request", fontSize = 12.sp, fontWeight = FontWeight.Bold)
                                        }

                                        // AI Auto-Resolve Conflict Warning Card
                                        if (hasConflicts) {
                                            val ctx = LocalContext.current
                                            Surface(
                                                color = Color(0xFF450A0A),
                                                shape = RoundedCornerShape(8.dp),
                                                border = BorderStroke(1.dp, Color(0xFFDC2626)),
                                                modifier = Modifier.fillMaxWidth()
                                            ) {
                                                Column(modifier = Modifier.padding(10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                                        Icon(Icons.Default.Warning, null, tint = Color(0xFFF87171), modifier = Modifier.size(18.dp))
                                                        Spacer(Modifier.width(6.dp))
                                                        Text("Merge Conflicts Detected (${conflictedFiles.size} files)", color = Color(0xFFFEE2E2), fontWeight = FontWeight.Bold, fontSize = 12.sp)
                                                    }
                                                    if (conflictedFiles.isNotEmpty()) {
                                                        Text(conflictedFiles.joinToString(", "), color = Color(0xFFFCA5A5), fontSize = 11.sp, fontFamily = FontFamily.Monospace)
                                                    }
                                                    Button(
                                                        onClick = {
                                                            resolvingConflicts = true
                                                            scope.launch {
                                                                try {
                                                                    val res = api.gitResolveConflicts(project)
                                                                    HapticFeedbackHelper.vibrateSuccess(ctx)
                                                                    pullResult = "✅ All conflicts resolved & auto-committed: ${res.optString("commit_sha")}"
                                                                    hasConflicts = false
                                                                    conflictedFiles = emptyList()
                                                                    refresh()
                                                                } catch (e: Exception) {
                                                                    HapticFeedbackHelper.vibrateError(ctx)
                                                                    notify(e)
                                                                } finally {
                                                                    resolvingConflicts = false
                                                                }
                                                            }
                                                        },
                                                        colors = ButtonDefaults.buttonColors(containerColor = Color(0xFFDC2626)),
                                                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
                                                        modifier = Modifier.height(32.dp),
                                                        enabled = !resolvingConflicts
                                                    ) {
                                                        Icon(Icons.Default.AutoAwesome, null, modifier = Modifier.size(14.dp))
                                                        Spacer(Modifier.width(6.dp))
                                                        Text(if (resolvingConflicts) "Resolving Conflicts via AI…" else "✨ AI Auto-Resolve Conflicts", fontSize = 11.sp, fontWeight = FontWeight.Bold)
                                                    }
                                                }
                                            }
                                        }

                                        if (pullResult != null) {
                                            Surface(color = Color(0xFF064E3B), shape = RoundedCornerShape(6.dp), modifier = Modifier.fillMaxWidth()) {
                                                Text(pullResult!!, color = Color(0xFF6EE7B7), fontSize = 11.sp, fontFamily = FontFamily.Monospace, modifier = Modifier.padding(8.dp))
                                            }
                                        }
                                    }
                                }

                                // Branch Switcher Section
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    Text("Local Branches (${branches.size}):", fontWeight = FontWeight.Bold, style = MaterialTheme.typography.titleSmall)
                                    Spacer(Modifier.weight(1f))
                                    Button(
                                        onClick = { showNewBranchDialog = true },
                                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                                        modifier = Modifier.height(30.dp)
                                    ) {
                                        Icon(Icons.Default.Add, null, Modifier.size(14.dp))
                                        Spacer(Modifier.width(4.dp))
                                        Text("New Branch", fontSize = 11.sp)
                                    }
                                }

                                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                    branches.forEach { bName ->
                                        val isCurrent = bName == currentBranch
                                        Surface(
                                            color = if (isCurrent) Color(0xFF1E3A8A).copy(alpha = 0.4f) else MaterialTheme.colorScheme.surfaceVariant,
                                            shape = RoundedCornerShape(8.dp),
                                            border = if (isCurrent) BorderStroke(1.dp, Color(0xFF3B82F6)) else null,
                                            modifier = Modifier.fillMaxWidth()
                                        ) {
                                            Row(
                                                modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                                                verticalAlignment = Alignment.CenterVertically
                                            ) {
                                                Icon(
                                                    if (isCurrent) Icons.Default.CheckCircle else Icons.Default.CallSplit,
                                                    null,
                                                    tint = if (isCurrent) Color(0xFF3B82F6) else MaterialTheme.colorScheme.onSurfaceVariant,
                                                    modifier = Modifier.size(16.dp)
                                                )
                                                Spacer(Modifier.width(8.dp))
                                                Text(bName, fontWeight = if (isCurrent) FontWeight.Bold else FontWeight.Normal, fontSize = 13.sp, modifier = Modifier.weight(1f))
                                                if (!isCurrent) {
                                                    FilledTonalButton(
                                                        onClick = {
                                                            scope.launch {
                                                                runCatching { api.gitCheckout(project, bName) }
                                                                    .onSuccess { refresh() }
                                                                    .onFailure { notify(it) }
                                                            }
                                                        },
                                                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 2.dp),
                                                        modifier = Modifier.height(28.dp)
                                                    ) {
                                                        Text("Switch", fontSize = 11.sp)
                                                    }
                                                } else {
                                                    Surface(color = Color(0xFF1D4ED8), shape = RoundedCornerShape(4.dp)) {
                                                        Text("Active", color = Color.White, fontSize = 10.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp))
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        2 -> {
                            // --- TAB 2: Commit History Timeline ---
                            Column(
                                modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()),
                                verticalArrangement = Arrangement.spacedBy(8.dp)
                            ) {
                                if (logCommits.isEmpty()) {
                                    Text("No commit history available.", style = MaterialTheme.typography.bodyMedium)
                                } else {
                                    logCommits.forEach { cObj ->
                                        val hash = cObj.optString("hash", "")
                                        val author = cObj.optString("author", "")
                                        val relTime = cObj.optString("relative_time", "")
                                        val msg = cObj.optString("message", "")

                                        Surface(
                                            color = MaterialTheme.colorScheme.surfaceVariant,
                                            shape = RoundedCornerShape(8.dp),
                                            modifier = Modifier.fillMaxWidth()
                                        ) {
                                            Row(
                                                modifier = Modifier.padding(10.dp),
                                                verticalAlignment = Alignment.CenterVertically
                                            ) {
                                                Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                                                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                                        Surface(color = Color(0xFF374151), shape = RoundedCornerShape(4.dp)) {
                                                            Text(hash, color = Color(0xFF93C5FD), fontSize = 11.sp, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.Bold, modifier = Modifier.padding(horizontal = 6.dp, vertical = 1.dp))
                                                        }
                                                        Text(author, fontSize = 11.sp, fontWeight = FontWeight.Medium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                                        Text("• $relTime", fontSize = 10.sp, color = MaterialTheme.colorScheme.outline)
                                                    }
                                                    Text(msg, fontSize = 12.sp, fontWeight = FontWeight.Normal)
                                                }

                                                OutlinedButton(
                                                    onClick = { rollbackTargetSha = hash },
                                                    colors = ButtonDefaults.outlinedButtonColors(contentColor = Color(0xFFF59E0B)),
                                                    contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp),
                                                    modifier = Modifier.height(28.dp)
                                                ) {
                                                    Icon(Icons.Default.Undo, null, Modifier.size(13.dp))
                                                    Spacer(Modifier.width(3.dp))
                                                    Text("Rollback", fontSize = 10.sp)
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        3 -> {
                            // --- TAB 3: Agent Worktrees (Parallel Workspaces) ---
                            Column(
                                modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()),
                                verticalArrangement = Arrangement.spacedBy(10.dp)
                            ) {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    Text("Multi-Agent Parallel Worktrees:", fontWeight = FontWeight.Bold, style = MaterialTheme.typography.titleSmall)
                                    Spacer(Modifier.weight(1f))
                                    FilledTonalButton(
                                        onClick = {
                                            scope.launch {
                                                try {
                                                    api.pruneWorktrees(project)
                                                    refresh()
                                                } catch (e: Exception) {
                                                    notify(e)
                                                }
                                            }
                                        },
                                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp),
                                        modifier = Modifier.height(28.dp)
                                    ) {
                                        Text("Prune Stale", fontSize = 11.sp)
                                    }
                                }

                                Text(
                                    "Worktrees allow multiple AI agents to work on isolated git branches simultaneously without stepping on each other's files.",
                                    fontSize = 11.sp,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )

                                if (worktrees.isEmpty()) {
                                    Text("No worktrees created. Tasks currently run in base project.", style = MaterialTheme.typography.bodySmall)
                                } else {
                                    worktrees.forEach { wtObj ->
                                        val path = wtObj.optString("path", "")
                                        val br = wtObj.optString("branch", "")
                                        val isBase = wtObj.optBoolean("is_base", false)

                                        Surface(
                                            color = if (isBase) MaterialTheme.colorScheme.surfaceVariant else Color(0xFF1E293B),
                                            shape = RoundedCornerShape(8.dp),
                                            modifier = Modifier.fillMaxWidth()
                                        ) {
                                            Row(
                                                modifier = Modifier.padding(10.dp),
                                                verticalAlignment = Alignment.CenterVertically
                                            ) {
                                                Icon(if (isBase) Icons.Default.Folder else Icons.Default.AccountTree, null, tint = if (isBase) Color(0xFF3B82F6) else Color(0xFF10B981), modifier = Modifier.size(18.dp))
                                                Spacer(Modifier.width(8.dp))
                                                Column(modifier = Modifier.weight(1f)) {
                                                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                                        Text(if (isBase) "Base Workspace" else "Agent Worktree: $br", fontWeight = FontWeight.Bold, fontSize = 12.sp)
                                                        if (isBase) {
                                                            Surface(color = Color(0xFF2563EB).copy(alpha = 0.2f), shape = RoundedCornerShape(4.dp)) {
                                                                Text("PRIMARY", color = Color(0xFF60A5FA), fontSize = 9.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(horizontal = 4.dp, vertical = 1.dp))
                                                            }
                                                        }
                                                    }
                                                    Text(path, fontSize = 10.sp, color = MaterialTheme.colorScheme.outline, maxLines = 1)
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
        },
        confirmButton = {
            if (selectedTab == 0) {
                val isClean = statusObj?.optBoolean("clean", true) ?: true
                if (!isClean) {
                    Button(
                        onClick = {
                            committing = true
                            scope.launch {
                                try {
                                    val ghUser = SecureSecrets.getKey(dialogCtx, SecureSecrets.KEY_GITHUB_USER)
                                    val ghEmail = SecureSecrets.getKey(dialogCtx, SecureSecrets.KEY_GITHUB_EMAIL)
                                    val cRes = api.gitCommit(project, commitMessage.trim(), ghUser, ghEmail)
                                    val sha = cRes.optString("sha", "").take(7)
                                    HapticFeedbackHelper.vibrateSuccess(dialogCtx)
                                    gitBanner = true to if (sha.isNotBlank()) "✅ Committed ($sha): ${commitMessage.trim()}" else "✅ Committed changes successfully!"
                                    commitMessage = ""
                                    refresh()
                                    onStatusChanged()
                                    onCommitted()
                                } catch (e: Exception) {
                                    HapticFeedbackHelper.vibrateError(dialogCtx)
                                    gitBanner = false to (e.message ?: "Commit failed")
                                    notify(e)
                                } finally {
                                    committing = false
                                }
                            }
                        },
                        enabled = !committing && commitMessage.isNotBlank()
                    ) {
                        Text(if (committing) "Committing…" else "Commit Changes")
                    }
                }
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) { Text("Close") }
        }
    )

    if (showDiscardAllConfirm) {
        AlertDialog(
            onDismissRequest = { showDiscardAllConfirm = false },
            title = { Text("Discard All Changes?") },
            text = { Text("This will revert all modified files and remove untracked files in the working directory. This action cannot be undone.") },
            confirmButton = {
                Button(
                    onClick = {
                        showDiscardAllConfirm = false
                        scope.launch {
                            try {
                                api.gitDiscard(project, all = true)
                                refresh()
                            } catch (e: Exception) {
                                notify(e)
                            }
                        }
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFFEF4444))
                ) { Text("Discard Everything") }
            },
            dismissButton = {
                TextButton(onClick = { showDiscardAllConfirm = false }) { Text("Cancel") }
            }
        )
    }

    if (rollbackTargetSha != null) {
        val targetSha = rollbackTargetSha!!
        AlertDialog(
            onDismissRequest = { rollbackTargetSha = null },
            title = { Text("Rollback to Commit $targetSha?") },
            text = { Text("This will hard-reset your working tree and branch HEAD to commit $targetSha. Uncommitted changes will be discarded.") },
            confirmButton = {
                Button(
                    onClick = {
                        rollbackTargetSha = null
                        scope.launch {
                            try {
                                api.gitRollback(project, targetSha)
                                refresh()
                                notify(Throwable("Rolled back successfully to $targetSha"))
                            } catch (e: Exception) {
                                notify(e)
                            }
                        }
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFFF59E0B))
                ) { Text("Confirm Rollback") }
            },
            dismissButton = {
                TextButton(onClick = { rollbackTargetSha = null }) { Text("Cancel") }
            }
        )
    }

    if (showNewBranchDialog) {
        AlertDialog(
            onDismissRequest = { showNewBranchDialog = false },
            title = { Text("Create New Git Branch") },
            text = {
                OutlinedTextField(
                    value = newBranchName,
                    onValueChange = { newBranchName = it },
                    label = { Text("Branch name") },
                    placeholder = { Text("feature/my-new-feature") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
            },
            confirmButton = {
                Button(
                    onClick = {
                        val name = newBranchName.trim()
                        if (name.isNotBlank()) {
                            scope.launch {
                                runCatching { api.gitCheckout(project, name, create = true) }
                                    .onSuccess {
                                        showNewBranchDialog = false
                                        newBranchName = ""
                                        refresh()
                                    }
                                    .onFailure { notify(it) }
                            }
                        }
                    },
                    enabled = newBranchName.isNotBlank()
                ) { Text("Create & Switch") }
            },
            dismissButton = {
                TextButton(onClick = { showNewBranchDialog = false }) { Text("Cancel") }
            }
        )
    }

    if (showPushDialog) {
        val ctx = LocalContext.current
        val hasDeviceGitHub = !bridgePat && !workspaceAccount && SecureSecrets.hasKey(ctx, SecureSecrets.KEY_GITHUB)
        val hasServerGitHub = if (workspaceAccount && !bridgePat) managedGitHub else statusObj?.optBoolean("github_auth_configured") == true
        val hasGh = hasDeviceGitHub || hasServerGitHub
        val originTracking = statusObj?.optJSONObject("origin_tracking")?.takeIf { it.optString("branch") == currentBranch }
        val originAhead = originTracking?.optInt("ahead") ?: 0
        val originBehind = originTracking?.optInt("behind") ?: 0
        val needsIntegration = !createNewRepoMode && originBehind > 0
        val ghUser = SecureSecrets.getKey(ctx, SecureSecrets.KEY_GITHUB_USER)
        var pushError by remember(showPushDialog) { mutableStateOf("") }

        AlertDialog(
            onDismissRequest = { if (!pushing) showPushDialog = false },
            title = {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Icon(
                        if (createNewRepoMode) Icons.Default.AddCircle else Icons.Default.CloudUpload,
                        contentDescription = null,
                        tint = Color(0xFF2563EB)
                    )
                    Text(if (createNewRepoMode) "Create & Push GitHub Repo" else "Push Branch to GitHub")
                }
            },
            text = {
                Column(
                    modifier = Modifier.fillMaxWidth().verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    if (hasGh) {
                        Surface(
                            color = Color(0xFF10B981).copy(alpha = 0.15f),
                            shape = RoundedCornerShape(4.dp)
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp)
                            ) {
                                Icon(Icons.Default.CheckCircle, null, tint = Color(0xFF10B981), modifier = Modifier.size(14.dp))
                                Text(
                                    if (bridgePat) "GitHub connected with the Bridge PAT"
                                    else if (hasDeviceGitHub) "GitHub account: @${ghUser.ifBlank { "authorized" }}"
                                    else "GitHub is configured on the Bridge",
                                    fontSize = 11.sp, fontWeight = FontWeight.Bold, color = Color(0xFF10B981)
                                )
                            }
                        }
                    } else {
                        Surface(
                            color = MaterialTheme.colorScheme.errorContainer.copy(alpha = 0.5f),
                            shape = RoundedCornerShape(4.dp)
                        ) {
                            Text("Connect GitHub in Settings → Account & security.", fontSize = 11.sp, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp))
                        }
                    }

                    if (createNewRepoMode) {
                        Text(
                            "Creates a new repository under your GitHub account (@$ghUser) and pushes all project files to it.",
                            fontSize = 11.sp,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )

                        OutlinedTextField(
                            value = newRepoName,
                            onValueChange = { newRepoName = it },
                            label = { Text("Repository Name") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                        )

                        OutlinedTextField(
                            value = newRepoDesc,
                            onValueChange = { newRepoDesc = it },
                            label = { Text("Description (Optional)") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                        )

                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.fillMaxWidth().clickable { isPrivateRepo = !isPrivateRepo }
                        ) {
                            Checkbox(checked = isPrivateRepo, onCheckedChange = { isPrivateRepo = it })
                            Spacer(Modifier.width(4.dp))
                            Column {
                                Text("Private Repository (Recommended)", fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                                Text("Only you can access this repo.", fontSize = 10.sp, color = MaterialTheme.colorScheme.outline)
                            }
                        }

                        if (hasOriginRemote) {
                            TextButton(onClick = { createNewRepoMode = false }) {
                                Text("← Push to existing remote ($originUrl)", fontSize = 11.sp)
                            }
                        }
                    } else {
                        Text("Branch: ${currentBranch.ifBlank { "HEAD" }} -> origin", fontWeight = FontWeight.Bold, fontSize = 13.sp)
                        if (originUrl.isNotBlank()) {
                            Text("Remote: $originUrl", fontSize = 11.sp, color = MaterialTheme.colorScheme.outline, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        }
                        if (originTracking != null) {
                            Text("Local commits to push: $originAhead · Remote commits to integrate: $originBehind")
                            Text("Compared with the last fetched origin/$currentBranch.", style = MaterialTheme.typography.bodySmall)
                        }
                        if (needsIntegration) {
                            if (originAhead > 0) {
                                Text("Your commits are saved locally. This branch and origin/$currentBranch have diverged.")
                            }
                            Text(
                                "Open Branches & Sync and use Pull Remote. Resolve any merge conflicts before pushing.",
                                color = MaterialTheme.colorScheme.error
                            )
                        }
                        Text("Pushes strictly over secure loopback authorization. Force-push is disabled.", fontSize = 11.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)

                        if (!workspaceAccount && !bridgePat) TextButton(
                            onClick = {
                                newRepoName = project
                                createNewRepoMode = true
                            }
                        ) {
                            Icon(Icons.Default.Add, null, modifier = Modifier.size(14.dp))
                            Spacer(Modifier.width(4.dp))
                            Text("Create & Push to a New GitHub Repo instead", fontSize = 11.sp)
                        }
                    }

                    if (pushError.isNotBlank()) {
                        Surface(
                            color = MaterialTheme.colorScheme.errorContainer,
                            shape = RoundedCornerShape(6.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Text(
                                pushError,
                                color = MaterialTheme.colorScheme.onErrorContainer,
                                fontSize = 11.sp,
                                modifier = Modifier.padding(8.dp)
                            )
                        }
                    }
                }
            },
            confirmButton = {
                Button(
                    onClick = {
                        pushing = true
                        pushError = ""
                        scope.launch {
                            try {
                                val ghToken = if (bridgePat || workspaceAccount) "" else SecureSecrets.getKey(ctx, SecureSecrets.KEY_GITHUB)
                                if (createNewRepoMode) {
                                    val ghEmail = SecureSecrets.getKey(ctx, SecureSecrets.KEY_GITHUB_EMAIL)
                                    val res = api.gitCreateAndPush(project, newRepoName, isPrivateRepo, newRepoDesc, ghToken, ghUser, ghEmail)
                                    showPushDialog = false
                                    onStatusChanged()
                                    refresh()
                                    HapticFeedbackHelper.vibrateSuccess(ctx)
                                    val urlMsg = res.optString("html_url", res.optString("repo_name"))
                                    gitBanner = true to "✅ Created & Pushed: $urlMsg"
                                    notify(Throwable("Created & Pushed: $urlMsg"))
                                } else {
                                    val res = api.gitPush(project, "origin", currentBranch, token = ghToken)
                                    showPushDialog = false
                                    onStatusChanged()
                                    refresh()
                                    HapticFeedbackHelper.vibrateSuccess(ctx)
                                    val br = res.optString("branch", currentBranch)
                                    gitBanner = true to "✅ Pushed branch '$br' to origin successfully!"
                                    notify(Throwable("Pushed successfully: $br"))
                                    // If pushed branch is not main/master, prompt to create PR
                                    if (currentBranch != "main" && currentBranch != "master") {
                                        runCatching {
                                            val draft = api.gitDraftPr(project, "main")
                                            prHeadBranch = draft.optString("head", currentBranch)
                                            prBaseBranch = draft.optString("base", "main")
                                            prTitle = draft.optString("title", "")
                                            prBody = draft.optString("body", "")
                                            showPrDialog = true
                                        }
                                    }
                                }
                            } catch (e: Exception) {
                                HapticFeedbackHelper.vibrateError(ctx)
                                val errMsg = e.message ?: "Push failed"
                                pushError = errMsg
                                gitBanner = false to errMsg
                                notify(e)
                            } finally {
                                pushing = false
                            }
                        }
                    },
                    enabled = !pushing && hasGh && !needsIntegration &&
                        (!bridgePat || hasOriginRemote) && (!createNewRepoMode || newRepoName.isNotBlank()),
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF2563EB))
                ) {
                    if (pushing) {
                        CircularProgressIndicator(color = Color.White, modifier = Modifier.size(16.dp), strokeWidth = 2.dp)
                        Spacer(Modifier.width(6.dp))
                        Text(if (createNewRepoMode) "Creating & Pushing…" else "Pushing…")
                    } else {
                        Icon(if (createNewRepoMode) Icons.Default.CloudUpload else Icons.Default.Upload, null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text(if (createNewRepoMode) "Create Repo & Push" else "Confirm Push")
                    }
                }
            },
            dismissButton = {
                TextButton(
                    onClick = {
                        showPushDialog = false
                        if (needsIntegration) selectedTab = 1
                    },
                    enabled = !pushing
                ) { Text(if (needsIntegration) "Back to Branches & Sync" else "Cancel") }
            }
        )
    }

    if (showPrDialog) {
        val ctx = LocalContext.current
        var prError by remember(showPrDialog) { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { if (!creatingPr) showPrDialog = false },
            title = {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Icon(Icons.Default.CallMerge, contentDescription = null, tint = Color(0xFF8B5CF6))
                    Text("Create Pull Request", fontWeight = FontWeight.Bold)
                }
            },
            text = {
                Column(
                    modifier = Modifier.fillMaxWidth().verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        Surface(color = Color(0xFF7C3AED).copy(alpha = 0.2f), shape = RoundedCornerShape(4.dp)) {
                            Text(prHeadBranch.ifBlank { currentBranch }, color = Color(0xFFA78BFA), fontSize = 11.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp))
                        }
                        Text("➔", color = MaterialTheme.colorScheme.outline, fontSize = 12.sp)
                        Surface(color = Color(0xFF374151), shape = RoundedCornerShape(4.dp)) {
                            Text(prBaseBranch.ifBlank { "main" }, color = Color(0xFF93C5FD), fontSize = 11.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp))
                        }
                    }

                    OutlinedTextField(
                        value = prTitle,
                        onValueChange = { prTitle = it },
                        label = { Text("PR Title") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )

                    OutlinedTextField(
                        value = prBody,
                        onValueChange = { prBody = it },
                        label = { Text("PR Description (Markdown)") },
                        modifier = Modifier.fillMaxWidth().heightIn(min = 120.dp, max = 220.dp),
                        textStyle = MaterialTheme.typography.bodySmall.copy(fontFamily = FontFamily.Monospace)
                    )

                    if (prError.isNotBlank()) {
                        Surface(
                            color = MaterialTheme.colorScheme.errorContainer,
                            shape = RoundedCornerShape(6.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Text(
                                prError,
                                color = MaterialTheme.colorScheme.onErrorContainer,
                                fontSize = 11.sp,
                                modifier = Modifier.padding(8.dp)
                            )
                        }
                    }
                }
            },
            confirmButton = {
                Button(
                    onClick = {
                        creatingPr = true
                        prError = ""
                        scope.launch {
                            try {
                                val ghToken = if (bridgePat) "" else SecureSecrets.getKey(ctx, SecureSecrets.KEY_GITHUB)
                                val res = api.gitCreatePr(project, prTitle, prBody, prHeadBranch, prBaseBranch, ghToken)
                                HapticFeedbackHelper.vibrateSuccess(ctx)
                                createdPrUrl = res.optString("pr_url", "")
                                showPrDialog = false
                                showPrSuccessDialog = true
                            } catch (e: Exception) {
                                HapticFeedbackHelper.vibrateError(ctx)
                                val errMsg = e.message ?: "PR creation failed"
                                prError = errMsg
                                gitBanner = false to errMsg
                                notify(e)
                            } finally {
                                creatingPr = false
                            }
                        }
                    },
                    enabled = !creatingPr && prTitle.isNotBlank(),
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF7C3AED))
                ) {
                    if (creatingPr) {
                        CircularProgressIndicator(color = Color.White, modifier = Modifier.size(16.dp), strokeWidth = 2.dp)
                        Spacer(Modifier.width(6.dp))
                    }
                    Text(if (creatingPr) "Creating PR…" else "🚀 Submit Pull Request")
                }
            },
            dismissButton = {
                TextButton(onClick = { showPrDialog = false }, enabled = !creatingPr) { Text("Cancel") }
            }
        )
    }

    if (showPrSuccessDialog) {
        val ctx = LocalContext.current
        AlertDialog(
            onDismissRequest = { showPrSuccessDialog = false },
            title = {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Icon(Icons.Default.CheckCircle, null, tint = Color(0xFF10B981))
                    Text("Pull Request Created!")
                }
            },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Your Pull Request has been opened successfully on GitHub.")
                    if (createdPrUrl.isNotBlank()) {
                        Surface(
                            color = MaterialTheme.colorScheme.surfaceVariant,
                            shape = RoundedCornerShape(6.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Text(createdPrUrl, fontSize = 11.sp, fontFamily = FontFamily.Monospace, color = MaterialTheme.colorScheme.primary, modifier = Modifier.padding(8.dp))
                        }
                    }
                }
            },
            confirmButton = {
                Button(
                    onClick = {
                        showPrSuccessDialog = false
                        if (createdPrUrl.isNotBlank()) {
                            runCatching {
                                val intent = Intent(Intent.ACTION_VIEW, android.net.Uri.parse(createdPrUrl)).apply {
                                    flags = Intent.FLAG_ACTIVITY_NEW_TASK
                                }
                                ctx.startActivity(intent)
                            }
                        }
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF10B981))
                ) {
                    Icon(Icons.Default.OpenInBrowser, null, modifier = Modifier.size(16.dp))
                    Spacer(Modifier.width(6.dp))
                    Text("View on GitHub")
                }
            },
            dismissButton = {
                TextButton(onClick = { showPrSuccessDialog = false }) { Text("Done") }
            }
        )
    }

    if (showAuditDialog) {
        SecurityAuditDialog(
            project = project,
            auditResult = auditResult,
            loading = auditLoading,
            onDismiss = { showAuditDialog = false },
            onAutoFixWithAi = { fixPrompt ->
                showAuditDialog = false
                onDismiss()
                onAutoFixPrompt?.invoke(fixPrompt)
            }
        )
    }
}

@Composable
fun SlmManagerDialog(
    api: LocalApi,
    onDismiss: () -> Unit,
    notify: (Throwable) -> Unit
) {
    val scope = rememberCoroutineScope()
    var slmData by remember { mutableStateOf<JSONObject?>(null) }
    var loading by remember { mutableStateOf(true) }
    var downloadingKey by remember { mutableStateOf<String?>(null) }
    var testPrompt by remember { mutableStateOf("Write a Kotlin function to reverse a string") }
    var testResult by remember { mutableStateOf<String?>(null) }
    var runningTest by remember { mutableStateOf(false) }

    suspend fun refresh() {
        try {
            val res = api.slmStatus()
            slmData = res
            val dlProgress = res.optJSONObject("download_progress")
            if (dlProgress != null && dlProgress.optString("status") == "downloading") {
                downloadingKey = dlProgress.optString("model")
            } else if (dlProgress != null && (dlProgress.optString("status") == "completed" || dlProgress.optString("status") == "failed")) {
                downloadingKey = null
            }
        } catch (e: Exception) {
            notify(e)
        } finally {
            loading = false
        }
    }

    LaunchedEffect(Unit) {
        refresh()
        while (isActive) {
            delay(1500)
            if (downloadingKey != null) {
                runCatching { refresh() }
            }
        }
    }

    AlertDialog(
        onDismissRequest = onDismiss,
        modifier = Modifier.fillMaxWidth(0.92f).fillMaxHeight(0.85f),
        title = {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Icon(Icons.Default.Memory, contentDescription = null, tint = Color(0xFF10B981))
                    Text("Offline Local AI (llama.cpp ARM64)", fontWeight = FontWeight.Bold, fontSize = 16.sp)
                }
                val isInstalled = slmData?.optBoolean("installed", false) ?: false
                Surface(
                    shape = RoundedCornerShape(12.dp),
                    color = if (isInstalled) Color(0xFF10B981).copy(alpha = 0.15f) else Color(0xFFEF4444).copy(alpha = 0.15f)
                ) {
                    Text(
                        text = if (isInstalled) "● Engine Ready" else "● Engine Missing",
                        color = if (isInstalled) Color(0xFF10B981) else Color(0xFFEF4444),
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp)
                    )
                }
            }
        },
        text = {
            if (loading && slmData == null) {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(modifier = Modifier.size(32.dp))
                }
            } else {
                val data = slmData
                val installedModels = (0 until (data?.optJSONArray("models")?.length() ?: 0)).map {
                    data!!.getJSONArray("models").getString(it)
                }
                val availableList = data?.optJSONArray("available_to_download")?.objects() ?: emptyList()
                val dlProgress = data?.optJSONObject("download_progress")

                Column(
                    modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(14.dp)
                ) {
                    Card(
                        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.5f)),
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Column(Modifier.padding(10.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Text("100% Offline Device Intelligence", fontWeight = FontWeight.SemiBold, fontSize = 12.sp)
                            Text(
                                "Runs locally on this tablet via llama.cpp ARM64 with glibc-compat in PRoot. Zero internet needed for inference, zero API fees, complete privacy.",
                                fontSize = 11.sp,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                    }

                    Text("Available GGUF Models (Qwen 2.5 Coder):", fontWeight = FontWeight.Bold, fontSize = 13.sp)

                    availableList.forEach { item ->
                        val key = item.optString("key")
                        val name = item.optString("name")
                        val size = item.optString("size")
                        val speed = item.optString("speed")
                        val isDownloaded = installedModels.any { it.contains(key.replace("qwen2.5-coder-", "")) || it.contains(key) }
                        val isCurrentDownloading = downloadingKey == key

                        Card(
                            shape = RoundedCornerShape(10.dp),
                            border = BorderStroke(1.dp, if (isDownloaded) Color(0xFF10B981).copy(alpha = 0.5f) else MaterialTheme.colorScheme.outlineVariant),
                            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.SpaceBetween
                                ) {
                                    Column(modifier = Modifier.weight(1f)) {
                                        Text(name, fontWeight = FontWeight.Bold, fontSize = 13.sp)
                                        Text("Size: $size • Speed: $speed", fontSize = 11.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                    }
                                    if (isDownloaded) {
                                        Surface(
                                            shape = RoundedCornerShape(6.dp),
                                            color = Color(0xFF10B981).copy(alpha = 0.15f)
                                        ) {
                                            Row(
                                                modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                                                verticalAlignment = Alignment.CenterVertically,
                                                horizontalArrangement = Arrangement.spacedBy(4.dp)
                                            ) {
                                                Icon(Icons.Default.CheckCircle, contentDescription = null, tint = Color(0xFF10B981), modifier = Modifier.size(14.dp))
                                                Text("Downloaded", color = Color(0xFF10B981), fontSize = 11.sp, fontWeight = FontWeight.Bold)
                                            }
                                        }
                                    } else {
                                        Button(
                                            onClick = {
                                                downloadingKey = key
                                                scope.launch {
                                                    runCatching { api.slmDownload(key) }
                                                        .onFailure { notify(it); downloadingKey = null }
                                                }
                                            },
                                            enabled = downloadingKey == null,
                                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
                                            colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF2563EB))
                                        ) {
                                            Icon(Icons.Default.Download, contentDescription = null, modifier = Modifier.size(14.dp))
                                            Spacer(Modifier.width(4.dp))
                                            Text(if (isCurrentDownloading) "Downloading…" else "Download", fontSize = 11.sp)
                                        }
                                    }
                                }

                                if (isCurrentDownloading && dlProgress != null) {
                                    val pct = dlProgress.optInt("percent", 0)
                                    val dlMb = dlProgress.optDouble("downloaded_mb", 0.0)
                                    val totalMb = dlProgress.optDouble("total_mb", 0.0)
                                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                        LinearProgressIndicator(
                                            progress = { (pct / 100f).coerceIn(0f, 1f) },
                                            modifier = Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(3.dp)),
                                            color = Color(0xFF2563EB)
                                        )
                                        Text(
                                            "$pct% ($dlMb / $totalMb MB)",
                                            fontSize = 11.sp,
                                            color = MaterialTheme.colorScheme.onSurfaceVariant
                                        )
                                    }
                                }
                            }
                        }
                    }

                    Spacer(Modifier.height(4.dp))
                    Text("Instant On-Device Test:", fontWeight = FontWeight.Bold, fontSize = 13.sp)
                    OutlinedTextField(
                        value = testPrompt,
                        onValueChange = { testPrompt = it },
                        label = { Text("Prompt for Local SLM") },
                        modifier = Modifier.fillMaxWidth(),
                        maxLines = 3
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.End
                    ) {
                        Button(
                            onClick = {
                                runningTest = true
                                testResult = null
                                scope.launch {
                                    try {
                                        val p = testPrompt.trim()
                                        val res = api.startTask("tablet_agent_mvp", p, "plan", agent = "slm")
                                        val taskId = res.optString("id")
                                        testResult = "Task started: $taskId. Model running locally on tablet CPU!"
                                    } catch (e: Exception) {
                                        testResult = "Error: ${e.message}"
                                    } finally {
                                        runningTest = false
                                    }
                                }
                            },
                            enabled = !runningTest && installedModels.isNotEmpty(),
                            colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF10B981))
                        ) {
                            if (runningTest) {
                                CircularProgressIndicator(modifier = Modifier.size(14.dp), color = Color.White)
                                Spacer(Modifier.width(6.dp))
                            }
                            Text(if (installedModels.isEmpty()) "Download a model first" else "Run Test Inference")
                        }
                    }

                    if (testResult != null) {
                        Surface(
                            shape = RoundedCornerShape(8.dp),
                            color = MaterialTheme.colorScheme.surfaceVariant,
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Text(
                                text = testResult ?: "",
                                modifier = Modifier.padding(10.dp),
                                fontSize = 12.sp,
                                fontFamily = FontFamily.Monospace
                            )
                        }
                    }
                }
            }
        },
        confirmButton = {
            Button(onClick = onDismiss) { Text("Close") }
        }
    )
}

