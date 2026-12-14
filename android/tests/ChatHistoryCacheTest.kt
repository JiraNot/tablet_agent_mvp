package com.tabletagent.local

import java.io.File
import java.nio.file.Files

fun main() {
    val cacheDir = Files.createTempDirectory("chat-history-test").toFile()
    try {
        var clock = System.currentTimeMillis()
        val scope = chatCacheScope("https://bridge.example/", "fixture-session")
        val otherAccount = chatCacheScope("https://bridge.example", "another-fixture-session")
        val otherBridge = chatCacheScope("https://other.example", "fixture-session")
        val cache = ChatHistoryCache(cacheDir) { clock }
        check(scope == chatCacheScope("https://bridge.example", "fixture-session"))
        check(cache.read(scope) == null)
        val project = "project"
        cache.write(scope, project, "../some-task", "ข้อความล่าสุด".toByteArray())
        check(cache.read(scope, project, "../some-task") == "ข้อความล่าสุด")
        check(cache.read(scope, "another-project", "../some-task") == null)
        check(cache.read(otherAccount) == null)
        check(cache.read(otherBridge) == null)
        check(cacheDir.listFiles()?.single()?.name == "chat-history-v1")
        cache.write(scope, project, "../some-task", ByteArray(CHAT_CACHE_MAX_BYTES + 1))
        check(cache.read(scope, project, "../some-task") == "ข้อความล่าสุด")
        cache.write(scope, project, "../some-task", "updated".toByteArray())
        check(ChatHistoryCache(cacheDir).read(scope) == "updated")
        cache.remove(scope, project, "../some-task")
        check(cache.read(scope) == null)
        cache.write(scope, project, "first", "fixture".toByteArray())
        cache.write(otherAccount, project, "second", "outside scope".toByteArray())
        cache.remove(scope, project)
        check(cache.read(scope) == null)
        check(cache.read(otherAccount, project) == "outside scope")
        cache.remove(otherAccount)

        val managed = File(cacheDir, "chat-history-v1")
        val unrelated = File(managed, "unrelated.json").apply { writeText("preserve") }
        val link = File(managed, "$scope-${"0".repeat(64)}-${"0".repeat(64)}.json")
        Files.createSymbolicLink(link.toPath(), unrelated.toPath())
        for (number in 1..9) {
            cache.write(scope, project, "task-$number", "chat $number".toByteArray())
            cache.read(scope, project, "task-$number")
            managed.listFiles()?.filter { it.name != unrelated.name && !Files.isSymbolicLink(it.toPath()) }
                ?.filter { it.readText() == "chat $number" }?.forEach { check(it.setLastModified(clock + number)) }
        }
        check(cache.read(scope) == "chat 9")
        check(cache.read(scope, project, "task-1") == null)
        check(cache.read(scope, project, "task-2") == "chat 2")
        clock += 8 * 24 * 60 * 60 * 1000L
        check(cache.read(scope) == null)
        check(unrelated.readText() == "preserve")
        check(Files.isSymbolicLink(link.toPath()))
        println("Chat cache persistence, isolation, byte cap, task removal, expiry, and symlink protection passed")
    } finally {
        cacheDir.deleteRecursively()
    }
}
