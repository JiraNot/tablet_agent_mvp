package com.tabletagent.local

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

data class RepositoryClone(val folder: String, val gitUrl: String)
internal class BridgeHttpException(val status: Int, message: String) : IllegalStateException(message)

/** Defaults to the local Android bridge; supports optional Remote Bridge (e.g., Cloudflare Tunnel). */
class LocalApi(
    private val deviceToken: String,
    port: Int = 8765,
    baseUrl: String? = null,
    private val extraHeaders: Map<String, String> = emptyMap()
) {
    private val host = baseUrl?.trim()?.trimEnd('/')?.takeIf { it.isNotBlank() } ?: "http://127.0.0.1:$port"
    private fun encode(s: String) = URLEncoder.encode(s, "UTF-8")

    private fun repositoryToolPath(target: String): String {
        val project = target.substringBefore('~')
        val folder = target.substringAfter('~', "")
        val root = "/v1/projects/${encode(project)}"
        return if (folder.isEmpty()) root else "$root/repos/${encode(folder)}"
    }

    private suspend fun request(method: String, path: String, body: JSONObject? = null): JSONObject =
        withContext(Dispatchers.IO) {
            val conn = URL(host + path).openConnection() as HttpURLConnection
            try {
                conn.requestMethod = method
                conn.instanceFollowRedirects = false
                conn.connectTimeout = 5000
                conn.readTimeout = when {
                    path == "/v1/projects" && method == "POST" ->
                        180000 * (body?.optJSONArray("repositories")?.length() ?: 1)
                    path.endsWith("/attachments") && method == "POST" -> 60000
                    path.contains("/git/") && method == "POST" -> 90000
                    else -> 15000
                }
                conn.setRequestProperty("Authorization", "Bearer $deviceToken")
                conn.setRequestProperty("Accept", "application/json")
                extraHeaders.forEach { (k, v) -> if (v.isNotBlank()) conn.setRequestProperty(k, v) }
                if (body != null) {
                    conn.doOutput = true
                    conn.setRequestProperty("Content-Type", "application/json; charset=UTF-8")
                    conn.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
                }
                val code = conn.responseCode
                val raw = (if (code in 200..299) conn.inputStream else conn.errorStream)
                    ?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: "{}"
                if (code !in 200..299) {
                    val message = runCatching { JSONObject(raw).optString("error", "HTTP $code") }.getOrDefault("HTTP $code")
                    throw BridgeHttpException(code, message)
                }
                JSONObject(raw.ifBlank { "{}" })
            } finally { conn.disconnect() }
        }

    suspend fun healthInfo(): JSONObject? = withContext(Dispatchers.IO) {
        try {
            val conn = URL(host + "/health").openConnection() as HttpURLConnection
            conn.connectTimeout = 3000; conn.readTimeout = 3000
            extraHeaders.forEach { (k, v) -> if (v.isNotBlank()) conn.setRequestProperty(k, v) }
            try {
                if (conn.responseCode == 200) {
                    val raw = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
                    JSONObject(raw)
                } else null
            } finally { conn.disconnect() }
        } catch (_: Exception) { null }
    }

    suspend fun health(): Boolean = healthInfo()?.optBoolean("ok", false) == true
    suspend fun accountStatus(): JSONObject = request("GET", "/v1/auth/status")
    suspend fun accountStart(challenge: String): String =
        request("POST", "/v1/auth/android/start", JSONObject().put("challenge", challenge)).getString("authorization_url")
    suspend fun accountExchange(grant: String, verifier: String): String =
        request("POST", "/v1/auth/android/exchange", JSONObject().put("grant", grant).put("verifier", verifier)).getString("session")
    suspend fun accountSessions(): JSONArray = request("GET", "/v1/auth/sessions").getJSONArray("sessions")
    suspend fun accountRevoke(id: String) = request("DELETE", "/v1/auth/sessions/${encode(id)}")
    suspend fun accountLogout() = request("POST", "/v1/auth/logout")
    suspend fun accountGitHub(): JSONObject = request("GET", "/v1/auth/github")
    suspend fun accountPair(code: String): String =
        request("POST", "/v1/auth/pairing/redeem", JSONObject().put("code", code).put("client", "android")).getString("session")
    suspend fun accountPairingCode(): JSONObject = request("POST", "/v1/auth/pairing/code")
    suspend fun projects(): JSONArray = request("GET", "/v1/projects").getJSONArray("projects")
    suspend fun groupProjects(name: String, projects: List<String>) = request("POST", "/v1/projects/group",
        JSONObject().put("name", name).put("projects", JSONArray(projects)))
    suspend fun createProject(name: String, url: String, token: String = "") = request("POST", "/v1/projects",
        JSONObject().put("name", name).put("git_url", url).put("token", token))
    suspend fun createMultiRepositoryProject(name: String, repositories: List<RepositoryClone>, token: String = "") =
        request("POST", "/v1/projects", JSONObject()
            .put("name", name)
            .put("token", token)
            .put("repositories", JSONArray(repositories.map { repo ->
                JSONObject().put("folder", repo.folder).put("git_url", repo.gitUrl)
            })))
    suspend fun tasks(project: String, archived: Boolean = false): JSONArray =
        request("GET", "/v1/tasks?project=${encode(project)}" + if (archived) "&archived=true" else "").getJSONArray("tasks")
    suspend fun archiveConversation(taskId: String, archived: Boolean) =
        request("POST", "/v1/tasks/${encode(taskId)}/archive", JSONObject().put("archived", archived))
    suspend fun deleteConversation(taskId: String) = request("DELETE", "/v1/tasks/${encode(taskId)}")
    suspend fun agents(): JSONArray = request("GET", "/v1/agents").getJSONArray("agents")
    suspend fun startTask(project: String, prompt: String, mode: String, agent: String = "codex", model: String = "", taskId: String = "", useWorktree: Boolean = false, queueIfBusy: Boolean = false, previewRepository: String = ""): JSONObject = request("POST", "/v1/tasks",
        JSONObject().put("project", project).put("prompt", prompt).put("mode", mode).put("agent", agent).put("model", model).put("task_id", taskId).put("use_worktree", useWorktree).put("queue_if_busy", queueIfBusy).put("preview_repository", previewRepository))
    suspend fun clearChatQueue(taskId: String) = request("DELETE", "/v1/tasks/${encode(taskId)}/queue")
    suspend fun chatQueue(taskId: String) = request("GET", "/v1/tasks/${encode(taskId)}/queue")
    suspend fun deleteChatQueueItem(taskId: String, itemId: Long) =
        request("DELETE", "/v1/tasks/${encode(taskId)}/queue/$itemId")
    suspend fun editChatQueue(taskId: String, itemId: Long, prompt: String) =
        request("PUT", "/v1/tasks/${encode(taskId)}/queue/$itemId", JSONObject().put("prompt", prompt))
    suspend fun steerChatQueue(taskId: String, itemId: Long, prompt: String? = null) =
        request("POST", "/v1/tasks/${encode(taskId)}/queue/$itemId",
            JSONObject().apply { if (prompt != null) put("prompt", prompt) })
    suspend fun runChatQueue(taskId: String) = request("POST", "/v1/tasks/${encode(taskId)}/queue", JSONObject())
    suspend fun enableCodexAppServer() = request("PUT", "/v1/settings", JSONObject().put("codex_use_app_server", true))
    suspend fun eventsPage(taskId: String, after: Int): JSONObject = request("GET", "/v1/tasks/${encode(taskId)}/events?after=$after")
    suspend fun events(taskId: String, after: Int): JSONArray = eventsPage(taskId, after).getJSONArray("events")
    suspend fun sendDeviceDiagnostics(report: JSONObject): JSONObject =
        request("POST", "/v1/diagnostics/device", report).getJSONObject("report")
    suspend fun settings(): JSONObject = request("GET", "/v1/settings")
    suspend fun updateSettings(codexProotBypass: Boolean): JSONObject = request("PUT", "/v1/settings",
        JSONObject().put("codex_proot_sandbox_bypass", codexProotBypass))
    suspend fun approvals(taskId: String): JSONArray = request("GET", "/v1/tasks/${encode(taskId)}/approvals").getJSONArray("approvals")
    suspend fun pendingApprovals(): JSONArray = request("GET", "/v1/approvals/pending").getJSONArray("approvals")
    suspend fun respondApproval(taskId: String, approvalId: String, allow: Boolean): JSONObject = request("POST",
        "/v1/tasks/${encode(taskId)}/approvals/${encode(approvalId)}",
        JSONObject().put("decision", if (allow) "allow" else "deny"))
    suspend fun continueBrowserRequest(taskId: String, sequence: Long) =
        request("POST", "/v1/tasks/${encode(taskId)}/browser/continue", JSONObject().put("request_seq", sequence))
    suspend fun answerQuestion(taskId: String, sequence: Long, choice: Int?, answer: String?) =
        request("POST", "/v1/tasks/${encode(taskId)}/question", JSONObject().put("request_seq", sequence).apply {
            when {
                choice != null -> put("choice", choice)
                answer != null -> put("answer", answer)
                else -> put("cancel", true)
            }
        })
    suspend fun cancelTask(taskId: String) = request("POST", "/v1/tasks/${encode(taskId)}/cancel", JSONObject())
    suspend fun files(project: String, dir: String = "."): JSONArray = request("GET", "/v1/projects/${encode(project)}/files?path=${encode(dir)}").getJSONArray("files")
    suspend fun file(project: String, path: String): JSONObject = request("GET", "/v1/projects/${encode(project)}/file?path=${encode(path)}")
    internal suspend fun manageFile(project: String, action: String, path: String, name: String? = null): JSONObject =
        request("POST", "/v1/projects/${encode(project)}/files",
            JSONObject().put("action", action).put("path", path).put("name", name))
    suspend fun readWorkspaceImage(project: String, path: String, limit: Long): ByteArray {
        val output = ByteArrayOutputStream()
        downloadFile(project, path, maxSize = limit) { output }
        return output.toByteArray()
    }

    suspend fun downloadFile(
        project: String, path: String, expectedSize: Long? = null, maxSize: Long = Long.MAX_VALUE,
        openOutput: () -> OutputStream,
    ) =
        withContext(Dispatchers.IO) {
            val url = "$host/v1/projects/${encode(project)}/file/download?path=${encode(path)}"
            val conn = URL(url).openConnection() as HttpURLConnection
            try {
                conn.connectTimeout = 5000
                conn.readTimeout = 30000
                conn.instanceFollowRedirects = false
                conn.setRequestProperty("Authorization", "Bearer $deviceToken")
                conn.setRequestProperty("Accept-Encoding", "identity")
                extraHeaders.forEach { (key, value) ->
                    if (value.isNotBlank()) conn.setRequestProperty(key, value)
                }
                val code = conn.responseCode
                if (code != 200) {
                    val detail = conn.errorStream?.bufferedReader()?.use { it.readText() }.orEmpty()
                    val message = runCatching { JSONObject(detail).optString("error") }.getOrNull()
                    throw IOException(message?.takeIf { it.isNotBlank() } ?: "Download failed (HTTP $code)")
                }
                val contentLength = conn.getHeaderField("Content-Length")?.toLongOrNull()
                val size = expectedSize ?: contentLength
                if (size == null || size < 0 || conn.getHeaderField("Content-Disposition")?.startsWith("attachment;") != true) {
                    throw IOException("Bridge did not return a file attachment")
                }
                if (size > maxSize) throw IOException("File exceeds the download limit")
                if (contentLength != null && contentLength != size) {
                    throw IOException("File size changed before download. Refresh and try again.")
                }
                conn.inputStream.use { input ->
                    openOutput().use { output ->
                        if (input.copyTo(output, 64 * 1024) != size) {
                            throw IOException("Download was interrupted")
                        }
                    }
                }
            } finally {
                conn.disconnect()
            }
        }
    suspend fun saveFile(project: String, path: String, text: String, createDirs: Boolean = false): JSONObject =
        request("PUT", "/v1/projects/${encode(project)}/file?path=${encode(path)}",
            JSONObject().put("content", text).put("create_dirs", createDirs))
    suspend fun gitStatus(project: String): JSONObject = request("GET", "${repositoryToolPath(project)}/git/status")
    suspend fun gitDiff(project: String): JSONObject = request("GET", "${repositoryToolPath(project)}/git/diff")
    suspend fun gitCommit(project: String, message: String, userName: String = "", userEmail: String = ""): JSONObject =
        request("POST", "${repositoryToolPath(project)}/git/commit",
            JSONObject().put("message", message).put("user_name", userName).put("user_email", userEmail))
    suspend fun gitRollback(project: String, sha: String = "HEAD"): JSONObject = request("POST", "${repositoryToolPath(project)}/git/rollback", JSONObject().put("sha", sha))
    suspend fun projectInstructions(project: String): JSONObject = request("GET", "/v1/projects/${encode(project)}/instructions")
    suspend fun saveProjectInstructions(project: String, content: String): JSONObject = request("PUT", "/v1/projects/${encode(project)}/instructions", JSONObject().put("content", content))
    suspend fun runProfiles(project: String): JSONObject =
        request("GET", "/v1/projects/${encode(project)}/run-preview")
    suspend fun saveRunProfiles(project: String, profiles: JSONArray): JSONObject =
        request("PUT", "/v1/projects/${encode(project)}/run-preview", JSONObject().put("profiles", profiles))
    suspend fun startRunProfile(project: String, profile: String): JSONObject =
        request("POST", "/v1/projects/${encode(project)}/run-preview", JSONObject().put("profile", profile))
    suspend fun openPreviewLink(task: String, sequence: Long, path: String? = null): Pair<String, Boolean> {
        val target = "/v1/tasks/${encode(task)}/preview-link?seq=$sequence" +
            (path?.let { "&path=${encode(it)}" } ?: "")
        val result = request("GET", target)
        val url = result.getString("url")
        return (if (url.startsWith("/preview/")) host + url else url) to result.optBoolean("worktree")
    }
    suspend fun task(taskId: String): JSONObject = request("GET", "/v1/tasks/${encode(taskId)}")
    suspend fun previewHandoff(task: String, sequence: Long, action: String, event: JSONObject? = null): JSONObject =
        request("POST", "/v1/tasks/${encode(task)}/preview-handoff/$action",
            JSONObject().put("request_seq", sequence).apply { if (event != null) put("event", event) })

    suspend fun previewStatus(project: String): JSONObject = request("GET", "${repositoryToolPath(project)}/preview")
    suspend fun previewAccess(project: String): String = request("GET", "${repositoryToolPath(project)}/preview/access").getString("url")
    suspend fun previewStart(project: String): JSONObject = request("POST", "${repositoryToolPath(project)}/preview/start", JSONObject())
    suspend fun previewStop(project: String): JSONObject = request("POST", "${repositoryToolPath(project)}/preview/stop", JSONObject())
    suspend fun exportProject(project: String, includeEnv: Boolean = false): JSONObject = request("POST", "/v1/projects/${encode(project)}/export", JSONObject().put("include_env", includeEnv))
    suspend fun importProject(zipPath: String, name: String = ""): JSONObject = request("POST", "/v1/projects/import", JSONObject().put("zip_path", zipPath).put("name", name))
    suspend fun listApks(project: String): JSONArray = request("GET", "/v1/projects/${encode(project)}/apks").optJSONArray("apks") ?: JSONArray()
    suspend fun hermesMemory(project: String): JSONObject = request("GET", "/v1/projects/${encode(project)}/memory")
    suspend fun uploadAttachment(project: String, filename: String, base64Data: String): JSONObject =
        request("POST", "/v1/projects/${encode(project)}/attachments",
            JSONObject().put("filename", filename).put("data_b64", base64Data))

    // Phase 2 & 3: Project Management, Git & PTY Terminal
    suspend fun deleteProject(project: String): JSONObject = request("DELETE", "/v1/projects/${encode(project)}")
    suspend fun renameProject(project: String, newName: String): JSONObject = request("POST", "/v1/projects/${encode(project)}/rename", JSONObject().put("new_name", newName))
    suspend fun searchFiles(project: String, query: String, caseSensitive: Boolean = false): JSONObject =
        request("GET", "/v1/projects/${encode(project)}/search?q=${encode(query)}&case_sensitive=$caseSensitive")

    suspend fun gitBranches(project: String): JSONObject = request("GET", "${repositoryToolPath(project)}/git/branches")
    suspend fun gitCheckout(project: String, branch: String, create: Boolean = false): JSONObject =
        request("POST", "${repositoryToolPath(project)}/git/checkout", JSONObject().put("branch", branch).put("create", create))
    suspend fun gitPush(project: String, remote: String = "origin", branch: String = "", token: String = ""): JSONObject =
        request("POST", "${repositoryToolPath(project)}/git/push", JSONObject().put("remote", remote).put("branch", branch).put("token", token))
    suspend fun gitCreateAndPush(project: String, repoName: String = "", isPrivate: Boolean = true, description: String = "", token: String = "", userName: String = "", userEmail: String = ""): JSONObject =
        request("POST", "${repositoryToolPath(project)}/git/create-and-push", JSONObject().put("repo_name", repoName).put("private", isPrivate).put("description", description).put("token", token).put("user_name", userName).put("user_email", userEmail))
    suspend fun gitPull(project: String, remote: String = "origin", branch: String = "", token: String = ""): JSONObject =
        request("POST", "${repositoryToolPath(project)}/git/pull", JSONObject().put("remote", remote).put("branch", branch).put("token", token))
    suspend fun gitLog(project: String, limit: Int = 50): JSONObject =
        request("GET", "${repositoryToolPath(project)}/git/log?limit=$limit")
    suspend fun gitDiscard(project: String, path: String = "", all: Boolean = false): JSONObject =
        request("POST", "${repositoryToolPath(project)}/git/discard", JSONObject().put("path", path).put("all", all))
    suspend fun gitFileDiff(project: String, path: String): JSONObject =
        request("GET", "${repositoryToolPath(project)}/git/file-diff?path=${encode(path)}")
    suspend fun gitAiCommit(project: String): JSONObject =
        request("POST", "${repositoryToolPath(project)}/git/ai-commit", JSONObject())
    suspend fun gitCheckpoint(project: String, label: String = "apply-code"): JSONObject =
        request("POST", "${repositoryToolPath(project)}/git/checkpoint", JSONObject().put("label", label))
    suspend fun gitDraftPr(project: String, base: String = "main"): JSONObject =
        request("POST", "${repositoryToolPath(project)}/git/draft-pr", JSONObject().put("base", base))
    suspend fun gitCreatePr(project: String, title: String, body: String, head: String, base: String = "main", token: String = ""): JSONObject =
        request("POST", "${repositoryToolPath(project)}/git/create-pr", JSONObject().put("title", title).put("body", body).put("head", head).put("base", base).put("token", token))
    suspend fun gitResolveConflicts(project: String): JSONObject =
        request("POST", "${repositoryToolPath(project)}/git/resolve-conflicts", JSONObject())

    suspend fun terminalStart(project: String, cols: Int = 80, rows: Int = 24): JSONObject =
        request("POST", "${repositoryToolPath(project)}/terminal/start", JSONObject().put("cols", cols).put("rows", rows))
    suspend fun terminalInput(project: String, data: String): JSONObject =
        request("POST", "${repositoryToolPath(project)}/terminal/input", JSONObject().put("data", data))
    suspend fun terminalPoll(project: String, after: Int): JSONObject =
        request("GET", "${repositoryToolPath(project)}/terminal/poll?after=$after")
    suspend fun terminalResize(project: String, cols: Int, rows: Int): JSONObject =
        request("POST", "${repositoryToolPath(project)}/terminal/resize", JSONObject().put("cols", cols).put("rows", rows))
    suspend fun terminalStop(project: String): JSONObject =
        request("POST", "${repositoryToolPath(project)}/terminal/stop", JSONObject())

    // Worktrees & Offline Local SLM
    suspend fun listWorktrees(project: String): JSONArray =
        request("GET", "/v1/projects/${encode(project)}/worktrees").optJSONArray("worktrees") ?: JSONArray()
    suspend fun createWorktree(project: String, taskId: String): JSONObject =
        request("POST", "/v1/projects/${encode(project)}/worktrees", JSONObject().put("task_id", taskId))
    suspend fun deleteWorktree(project: String, taskId: String): JSONObject =
        request("DELETE", "/v1/projects/${encode(project)}/worktrees", JSONObject().put("task_id", taskId))
    suspend fun pruneWorktrees(project: String): JSONObject =
        request("POST", "/v1/projects/${encode(project)}/worktrees/prune", JSONObject())

    suspend fun slmStatus(): JSONObject = request("GET", "/v1/slm/status")
    suspend fun slmSetup(action: String = "check", model: String = "qwen2.5-coder-1.5b"): JSONObject =
        request("POST", "/v1/slm/setup", JSONObject().put("action", action).put("model", model))
    suspend fun slmDownload(model: String = "qwen2.5-coder-1.5b"): JSONObject =
        request("POST", "/v1/slm/download", JSONObject().put("model", model))

    // Super Suite: Templates, Audit, PWA & Attachments
    suspend fun initTemplate(project: String, templateId: String): JSONObject =
        request("POST", "/v1/templates/init", JSONObject().put("project", project).put("template_id", templateId))
    suspend fun gitAudit(project: String): JSONObject =
        request("POST", "${repositoryToolPath(project)}/git/audit", JSONObject())
    suspend fun pwaConfigure(project: String): JSONObject =
        request("POST", "/v1/projects/${encode(project)}/pwa/configure", JSONObject())
    suspend fun saveAttachment(project: String, filename: String, dataB64: String): JSONObject =
        request("POST", "/v1/projects/${encode(project)}/attachments", JSONObject().put("filename", filename).put("data_b64", dataB64))

    // Coolify API v1 Integration
    suspend fun coolifyTest(url: String, token: String): JSONObject =
        request("POST", "/v1/coolify/test", JSONObject().put("url", url).put("token", token))
    suspend fun coolifyOverview(url: String, token: String, project: String = ""): JSONObject =
        request("POST", "/v1/coolify/overview", JSONObject().put("url", url).put("token", token).put("project", project))
    suspend fun coolifyDeployments(url: String, token: String, appUuid: String): JSONObject =
        request("POST", "/v1/coolify/deployments", JSONObject().put("url", url).put("token", token).put("app_uuid", appUuid))
    suspend fun coolifyDeploymentLogs(url: String, token: String, deploymentUuid: String): JSONObject =
        request("POST", "/v1/coolify/deployment-logs", JSONObject().put("url", url).put("token", token).put("deployment_uuid", deploymentUuid))
    suspend fun coolifyDeploy(url: String, token: String, appUuid: String): JSONObject =
        request("POST", "/v1/coolify/deploy", JSONObject().put("url", url).put("token", token).put("app_uuid", appUuid))
    suspend fun coolifyLink(
        project: String,
        appUuid: String,
        appName: String = "",
        fqdn: String = "",
        gitBranch: String = "",
        buildPack: String = "",
        status: String = ""
    ): JSONObject = request(
        "POST",
        "/v1/coolify/link",
        JSONObject()
            .put("project", project)
            .put("app_uuid", appUuid)
            .put("app_name", appName)
            .put("fqdn", fqdn)
            .put("git_branch", gitBranch)
            .put("build_pack", buildPack)
            .put("status", status)
    )
    suspend fun coolifyUnlink(project: String): JSONObject =
        request("POST", "/v1/coolify/unlink", JSONObject().put("project", project))
    suspend fun coolifySync(url: String, token: String): JSONObject =
        request("POST", "/v1/coolify/sync", JSONObject().put("url", url).put("token", token))
    suspend fun coolifyCreateStaging(
        project: String,
        url: String = "",
        token: String = "",
        branch: String = "staging",
        buildPack: String = "",
        name: String = ""
    ): JSONObject = request(
        "POST",
        "/v1/coolify/create-staging",
        JSONObject()
            .put("project", project)
            .put("url", url)
            .put("token", token)
            .put("branch", branch)
            .put("build_pack", buildPack)
            .put("name", name)
    )

    // Agent Skills API
    suspend fun skills(project: String = ""): JSONObject =
        request("GET", if (project.isBlank()) "/v1/skills" else "/v1/skills?project=${encode(project)}")
    suspend fun toggleSkill(project: String, skillId: String, enabled: Boolean): JSONObject =
        request("POST", "/v1/skills/toggle", JSONObject().put("project", project).put("skill_id", skillId).put("enabled", enabled))
    suspend fun createCustomSkill(project: String, name: String, description: String, instruction: String): JSONObject =
        request("POST", "/v1/skills/custom", JSONObject().put("project", project).put("name", name).put("description", description).put("instruction", instruction))

    // MCP Servers Manager API
    suspend fun mcpServers(): JSONObject = request("GET", "/v1/mcp")
    suspend fun upsertMcpServer(
        id: String,
        name: String,
        transport: String = "stdio",
        command: String = "",
        args: List<String> = emptyList(),
        url: String = "",
        enabled: Boolean = true
    ): JSONObject = request(
        "POST",
        "/v1/mcp/upsert",
        JSONObject()
            .put("id", id)
            .put("name", name)
            .put("transport", transport)
            .put("command", command)
            .put("args", org.json.JSONArray(args))
            .put("url", url)
            .put("enabled", enabled)
    )
    suspend fun toggleMcpServer(id: String, enabled: Boolean): JSONObject =
        request("POST", "/v1/mcp/toggle", JSONObject().put("id", id).put("enabled", enabled))
    suspend fun deleteMcpServer(id: String): JSONObject =
        request("POST", "/v1/mcp/delete", JSONObject().put("id", id))

    // Docker Compose & Webhook Notifications API
    suspend fun dockerStatus(project: String): JSONObject =
        request("GET", "/v1/projects/${encode(project)}/docker")
    suspend fun dockerAction(project: String, action: String, service: String = ""): JSONObject =
        request("POST", "/v1/projects/${encode(project)}/docker/action", JSONObject().put("action", action).put("service", service))
    suspend fun dockerLogs(project: String, service: String = "", tail: Int = 120): JSONObject =
        request("GET", "/v1/projects/${encode(project)}/docker/logs?service=${encode(service)}&tail=$tail")
    suspend fun updateWebhookUrl(url: String): JSONObject =
        request("PUT", "/v1/settings", JSONObject().put("notify_webhook_url", url))
    suspend fun testWebhook(): JSONObject =
        request("POST", "/v1/settings/test-webhook", JSONObject())

    // Server Secrets, Auth Status, GitHub Repos, Server Ops & Image Gen
    suspend fun serverSecrets(): JSONObject =
        request("GET", "/v1/settings/secrets")
    suspend fun updateServerSecrets(patch: JSONObject): JSONObject =
        request("PUT", "/v1/settings/secrets", patch)
    suspend fun serverAuthStatus(): JSONObject =
        request("GET", "/v1/server/auth-status")
    suspend fun serverGithubRepos(): JSONObject =
        request("GET", "/v1/github/repos")
    suspend fun serverOps(): JSONObject =
        request("GET", "/v1/server/ops")
    suspend fun serverOpsPull(): JSONObject =
        request("POST", "/v1/server/ops/pull", JSONObject())
    suspend fun serverOpsRestart(): JSONObject =
        request("POST", "/v1/server/ops/restart", JSONObject())
    suspend fun serverOpsInstallToolchain(): JSONObject =
        request("POST", "/v1/server/ops/install-android-toolchain", JSONObject())
    suspend fun serverOpsInstallCli(cli: String): JSONObject =
        request("POST", "/v1/server/ops/install-cli", JSONObject().put("target", cli))
    suspend fun serverOpsAdbDevices(): JSONObject = request("GET", "/v1/server/ops/adb")
    suspend fun cleanBridgeTemp(): JSONObject = request("POST", "/v1/server/ops/clean-temp", JSONObject())
    suspend fun serverOpsAdbPair(target: String, code: String): JSONObject =
        request("POST", "/v1/server/ops/adb/pair", JSONObject().put("target", target).put("code", code))
    suspend fun serverOpsAdbConnect(target: String): JSONObject =
        request("POST", "/v1/server/ops/adb/connect", JSONObject().put("target", target))
    suspend fun generateImage(project: String, prompt: String, engine: String = "auto"): JSONObject =
        request("POST", "/v1/projects/${encode(project)}/images/generate", JSONObject().put("prompt", prompt).put("engine", engine))
}
