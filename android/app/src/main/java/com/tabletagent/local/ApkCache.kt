package com.tabletagent.local

import java.io.File
import java.nio.file.Files

private const val PENDING_APK_MAX_AGE_MS = 24 * 60 * 60 * 1_000L
private val pendingApkName = Regex("install_[0-9]+\\.apk")

internal fun cleanExpiredApkDownloads(cache: File, now: Long = System.currentTimeMillis()) {
    val cutoff = now - PENDING_APK_MAX_AGE_MS
    cache.listFiles()?.forEach { file ->
        if (pendingApkName.matches(file.name) && !Files.isSymbolicLink(file.toPath())
            && file.isFile && file.lastModified() in 1L..cutoff
        ) {
            file.delete()
        }
    }
}
