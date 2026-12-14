package com.tabletagent.local

import java.io.File
import java.nio.file.Files

fun main() {
    val cache = Files.createTempDirectory("apk-cache-test").toFile()
    try {
        val now = System.currentTimeMillis()
        val old = now - 25 * 60 * 60 * 1_000L
        val names = listOf("install_123.apk", "install_latest.apk", "project.apk", "install_demo.apk")
        for (name in names) {
            File(cache, name).apply { writeText("fixture"); check(setLastModified(old)) }
        }
        val recent = File(cache, "install_456.apk").apply { writeText("new") }
        val link = File(cache, "install_789.apk")
        Files.createSymbolicLink(link.toPath(), File(cache, "project.apk").toPath())
        cleanExpiredApkDownloads(cache, now)
        check(!File(cache, names.first()).exists())
        check(names.drop(1).all { File(cache, it).exists() })
        check(recent.exists())
        check(Files.isSymbolicLink(link.toPath()))
        println("APK temp cleanup preserves current APKs, unrelated files, and symlinks")
    } finally {
        cache.deleteRecursively()
    }
}
