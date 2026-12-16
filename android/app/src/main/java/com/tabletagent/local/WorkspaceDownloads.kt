package com.tabletagent.local

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

internal data class WorkspaceApkInstaller(val downloading: Boolean, val launch: (String) -> Unit)

@Composable
internal fun rememberWorkspaceApkInstaller(
    api: LocalApi,
    project: String,
    detectedApks: List<JSONObject>,
    onApksChanged: (List<JSONObject>) -> Unit,
): WorkspaceApkInstaller {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val selectedProject by rememberUpdatedState(project)
    var downloadingApk by remember { mutableStateOf(false) }
    var apkInstallError by remember { mutableStateOf("") }
    var pendingApkPath by rememberSaveable { mutableStateOf("") }
    var pendingApkProject by rememberSaveable { mutableStateOf("") }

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
                if (project == selectedProject) onApksChanged(currentApks)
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
    return WorkspaceApkInstaller(downloadingApk, launchInstallApk)
}

@Composable
internal fun rememberWorkspaceFileDownload(
    api: LocalApi,
    selectedProject: String,
    notify: (Throwable) -> Unit,
    onDownloaded: (String) -> Unit,
): (String) -> Unit {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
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
                    onDownloaded("Downloaded ${path.substringAfterLast('/')}")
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

    return { path ->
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
}
