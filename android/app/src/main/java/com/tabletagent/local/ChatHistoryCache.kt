package com.tabletagent.local

import java.io.File
import java.io.IOException
import java.nio.file.Files
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.nio.file.StandardCopyOption.ATOMIC_MOVE
import java.nio.file.StandardCopyOption.REPLACE_EXISTING
import java.nio.file.StandardOpenOption.CREATE_NEW
import java.security.MessageDigest

internal const val CHAT_CACHE_MAX_BYTES = 512 * 1024
private const val CHAT_CACHE_MAX_FILES = 8
private const val CHAT_CACHE_MAX_AGE = 7 * 24 * 60 * 60 * 1000L

internal fun chatCacheScope(server: String, session: String): String =
    chatCacheDigest(server.trim().trimEnd('/') + "\u0000" + session)

private fun chatCacheDigest(value: String): String =
    MessageDigest.getInstance("SHA-256").digest(value.toByteArray()).joinToString("") { "%02x".format(it) }

internal class ChatHistoryCache(cacheDir: File, private val now: () -> Long = System::currentTimeMillis) {
    private val directory = File(cacheDir, "chat-history-v1")
    private val cacheName = Regex("[0-9a-f]{64}-[0-9a-f]{64}-[0-9a-f]{64}\\.(json|tmp)")
    private val scopeName = Regex("[0-9a-f]{64}")

    @Synchronized
    fun read(scope: String, project: String? = null, taskId: String? = null): String? {
        val prefix = prefix(scope, project, taskId)
        return prune().firstOrNull { it.name.startsWith(prefix) }?.let { file ->
            ioOrNull {
                file.inputStream().use { stream ->
                    val bytes = ByteArray(CHAT_CACHE_MAX_BYTES + 1)
                    var size = 0
                    while (size < bytes.size) {
                        val count = stream.read(bytes, size, bytes.size - size)
                        if (count < 0) break
                        size += count
                    }
                    if (size > CHAT_CACHE_MAX_BYTES) null else String(bytes, 0, size, Charsets.UTF_8)
                }
            }
        }
    }

    @Synchronized
    fun write(scope: String, project: String, taskId: String, content: ByteArray) {
        val name = prefix(scope, project, taskId) + "json"
        if (content.size > CHAT_CACHE_MAX_BYTES) return
        ioOrNull {
            directory.mkdir()
            if (!Files.isDirectory(directory.toPath(), NOFOLLOW_LINKS)) return@ioOrNull
            val file = File(directory, name)
            val pending = File(directory, file.nameWithoutExtension + ".tmp")
            Files.deleteIfExists(pending.toPath())
            try {
                Files.write(pending.toPath(), content, CREATE_NEW)
                Files.move(pending.toPath(), file.toPath(), ATOMIC_MOVE, REPLACE_EXISTING)
            } finally {
                Files.deleteIfExists(pending.toPath())
            }
            prune()
        }
    }

    @Synchronized
    fun remove(scope: String, project: String? = null, taskId: String? = null) {
        val prefix = prefix(scope, project, taskId)
        files().filter { it.name.startsWith(prefix) }.forEach { it.delete() }
    }

    private fun prefix(scope: String, project: String?, taskId: String?): String {
        require(scopeName.matches(scope))
        if (project == null) {
            require(taskId == null)
            return "$scope-"
        }
        val projectPrefix = "$scope-${chatCacheDigest(project)}-"
        return if (taskId == null) projectPrefix else "$projectPrefix${chatCacheDigest(taskId)}."
    }

    private fun files(): List<File> =
        if (Files.isDirectory(directory.toPath(), NOFOLLOW_LINKS)) {
            directory.listFiles { file ->
                cacheName.matches(file.name) && Files.isRegularFile(file.toPath(), NOFOLLOW_LINKS)
            }?.toList().orEmpty()
        } else emptyList()

    private fun prune(): List<File> {
        val cutoff = now() - CHAT_CACHE_MAX_AGE
        val usable = files().filter {
            val valid = it.extension == "json" && it.lastModified() >= cutoff && it.length() <= CHAT_CACHE_MAX_BYTES
            if (!valid) it.delete()
            valid
        }.sortedByDescending { it.lastModified() }
        usable.drop(CHAT_CACHE_MAX_FILES).forEach { it.delete() }
        return usable.take(CHAT_CACHE_MAX_FILES)
    }

    private inline fun <T> ioOrNull(block: () -> T): T? = try {
        block()
    } catch (_: IOException) {
        null
    }
}
