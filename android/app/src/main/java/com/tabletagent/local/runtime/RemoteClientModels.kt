package com.tabletagent.local.runtime

data class CliAuthState(
    val signedIn: Boolean = false,
    val label: String = "",
    val detail: String = "",
    val method: String = ""
)

data class AllCliAuthStatus(
    val codex: CliAuthState = CliAuthState(),
    val agy: CliAuthState = CliAuthState(),
    val claude: CliAuthState = CliAuthState(),
    val github: CliAuthState = CliAuthState(),
    val loaded: Boolean = true
)

data class OAuthSessionState(
    val cliType: String = "",
    val active: Boolean = false,
    val oauthUrl: String = "",
    val deviceCode: String = "",
    val statusText: String = "",
    val needsCodePaste: Boolean = false,
    val logs: List<String> = emptyList(),
    val completed: Boolean = false,
    val error: String = ""
)

data class CliVersions(
    val node: String? = null,
    val python: String? = null,
    val git: String? = null,
    val codex: String? = null,
    val agy: String? = null,
    val claude: String? = null,
    val chromium: String? = null,
    val playwright: String? = null
)

data class GitHubRepoItem(
    val fullName: String,
    val cloneUrl: String,
    val isPrivate: Boolean,
    val description: String = "",
    val name: String = fullName.substringAfterLast('/')
)
