package com.tabletagent.local.ui

fun main() {
    val draft = "Describe the screenshot"
    val path = ".agents/attachments/screen.png"
    val ready = "image" to AttachmentUpload.Ready(path)
    check(attachmentPrompt(draft, listOf("image" to AttachmentUpload.Uploading)) == null)
    check(attachmentPrompt(draft, listOf(ready, "document" to AttachmentUpload.Failed("Upload failed"))) == null)
    check(attachmentPrompt(draft, listOf(ready)) == "$draft\n\n[Attachment Image: $path]")
    check(attachmentPrompt("", listOf(ready)) == "[Attachment Image: $path]")
    check(attachmentPrompt("$draft\n[Attachment Image: $path]", listOf(ready, ready)) == "$draft\n[Attachment Image: $path]")
    check(attachmentPrompt(draft, emptyList()) == draft)
    println("6 attachment composer checks passed")
}
