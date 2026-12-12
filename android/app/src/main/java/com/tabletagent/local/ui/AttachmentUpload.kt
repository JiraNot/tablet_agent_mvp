package com.tabletagent.local.ui

internal sealed interface AttachmentUpload {
    data object Uploading : AttachmentUpload
    data class Ready(val path: String) : AttachmentUpload
    data class Failed(val message: String) : AttachmentUpload
}

internal fun attachmentPrompt(draft: String, attachments: List<Pair<String, AttachmentUpload>>): String? {
    val text = draft.trim()
    val references = attachments.map { (type, upload) ->
        val path = (upload as? AttachmentUpload.Ready)?.path ?: return null
        when (type) {
            "image" -> "[Attachment Image: $path]"
            "video" -> "[Attachment Video: $path]"
            else -> "[Attachment File: $path]"
        }
    }.distinct().filterNot { it in text }
    return listOf(text, references.joinToString("\n")).filter(String::isNotBlank).joinToString("\n\n")
}
