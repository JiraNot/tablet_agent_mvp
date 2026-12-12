package com.tabletagent.local.ui

fun main() {
    val tests = listOf(
        "new Android upload" to {
            val source = ".agents/attachments/b3241e08-3033-4cc8-9558-55137ebdf648-screen.png"
            check(splitChatMedia("Describe this\n[Attachment Image: $source]") == listOf(
                ChatContent.Text("Describe this\n"),
                ChatContent.Image(source, "screen.png", false),
            ))
        },
        "legacy Android display name" to {
            check(splitChatMedia("[Attachment Image: รูป test.png]") == listOf(
                ChatContent.Image(".agents/attachments/____test.png", "รูป test.png", false),
            ))
        },
        "browser image attachment" to {
            val source = ".agents/attachments/paste.WEBP"
            check(splitChatMedia("[Attached: $source]") == listOf(ChatContent.Image(source, "paste.WEBP", false)))
        },
        "workspace image in prose" to {
            check(splitChatMedia("Before ![Screen](./docs/screen.png) after") == listOf(
                ChatContent.Text("Before "),
                ChatContent.Image("docs/screen.png", "Screen", false),
                ChatContent.Text(" after"),
            ))
        },
        "external images require HTTPS" to {
            val source = "https://example.com/screen.jpg"
            check(splitChatMedia("![Screen]($source)") == listOf(ChatContent.Image(source, "Screen", true)))
            val insecure = "![Screen](http://example.com/screen.jpg)"
            check(splitChatMedia(insecure) == listOf(ChatContent.Text(insecure)))
        },
        "plain text and unsafe or unsupported paths stay as text" to {
            for (input in listOf(
                "`![Screen](docs/screen.png)`",
                "![Screen](../outside.png)",
                "![Screen](/outside.png)",
                "![Screen](//example.com/screen.png)",
                "![Screen](file:///outside.png)",
                "[Attachment Image: .agents/attachments/../outside.png]",
                "[Attached: .agents/attachments/notes.txt]",
            )) check(splitChatMedia(input) == listOf(ChatContent.Text(input))) { input }
        },
        "links allow only ordinary web URLs without embedded credentials" to {
            check(chatWebUrl("https://example.com/page?q=1#anchor")?.host == "example.com")
            check(chatWebUrl("http://127.0.0.1:3000")?.port == 3000)
            for (input in listOf(
                "javascript:alert(1)", "intent://example.com", "content://example.com",
                "file:///tmp/x", "//example.com", "https:///missing-host", "https://sample@example.com",
            )) check(chatWebUrl(input) == null) { input }
        },
    )
    for ((description, test) in tests) {
        test()
        println("PASS $description")
    }
    println("${tests.size} chat content checks passed")
}
