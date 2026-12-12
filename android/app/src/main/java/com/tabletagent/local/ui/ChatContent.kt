package com.tabletagent.local.ui

import java.net.URI

internal sealed interface ChatContent {
    data class Text(val value: String) : ChatContent
    data class Image(val source: String, val label: String, val remote: Boolean) : ChatContent
}

private const val attachmentDirectory = ".agents/attachments/"
private val imageExtensions = setOf("png", "jpg", "jpeg", "gif", "webp")
private val mediaTokens = Regex(
    """`[^`\r\n]+`|!\[([^\]\r\n]*)\]\(([^)\r\n]+)\)|\[(Attachment Image|Attached):[ \t]*([^\]\r\n]+)\]"""
)
private val uploadPrefix = Regex("^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}-")

internal fun chatWebUrl(value: String): URI? = runCatching {
    URI(value).takeIf {
        it.scheme in setOf("http", "https") && !it.host.isNullOrBlank() && it.rawUserInfo == null
    }
}.getOrNull()

internal fun splitChatMedia(text: String): List<ChatContent> = buildList {
    var start = 0
    for (token in mediaTokens.findAll(text)) {
        val image = if (token.value.startsWith("![")) {
            val label = token.groupValues[1].ifBlank { "Image" }
            val source = token.groupValues[2].trim().removeSurrounding("<", ">")
            val url = chatWebUrl(source)
            if (url?.scheme == "https") {
                ChatContent.Image(source, label, remote = true)
            } else {
                val path = source.removePrefix("./")
                if (path.substringAfterLast('.').lowercase() in imageExtensions &&
                    path.split('/').none { it.isBlank() || it == ".." || it == "." } &&
                    path.none { it in ":\\?#" || it.isISOControl() }
                ) ChatContent.Image(path, label, remote = false) else null
            }
        } else {
            val reference = token.groupValues[4].trim()
            val filename = reference.removePrefix(attachmentDirectory)
            val explicitImage = token.groupValues[3] == "Attachment Image"
            if ((explicitImage || reference.startsWith(attachmentDirectory) &&
                    filename.substringAfterLast('.').lowercase() in imageExtensions) &&
                filename.isNotBlank() && filename !in setOf(".", "..") &&
                filename.none { it in "/\\" || it.isISOControl() }
            ) {
                val savedName = filename.replace(Regex("[^a-zA-Z0-9_.-]"), "_")
                val label = filename.replaceFirst(uploadPrefix, "").ifBlank { "Image attachment" }
                ChatContent.Image(attachmentDirectory + savedName, label, remote = false)
            } else null
        }
        if (image != null) {
            if (token.range.first > start) add(ChatContent.Text(text.substring(start, token.range.first)))
            add(image)
            start = token.range.last + 1
        }
    }
    if (start < text.length) add(ChatContent.Text(text.substring(start)))
}
