package com.tabletagent.local

import android.content.Intent
import android.net.Uri
import android.util.Base64
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import java.net.URI
import java.security.MessageDigest
import java.security.SecureRandom
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONArray

internal data class AccountControls(
    val enabled: Boolean, val signedIn: Boolean, val managedGitHub: Boolean, val bridgePat: Boolean, val id: String, val open: () -> Unit,
)

private fun encode(bytes: ByteArray) =
    Base64.encodeToString(bytes, Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING)

private fun isBridgePath(url: String, origin: String, path: String): Boolean = runCatching {
    val target = URI(url)
    val server = URI(origin)
    target.scheme == "https" && server.scheme == "https" &&
        target.host != null && target.host.equals(server.host, ignoreCase = true) &&
        target.port == server.port && target.userInfo == null && target.fragment == null && target.path == path
}.getOrDefault(false)

@Composable
internal fun rememberWorkspaceAccount(
    api: LocalApi,
    config: RemoteBridgeConfig,
    callback: Uri?,
    onConsumed: () -> Unit,
    onSave: (RemoteBridgeConfig) -> Unit,
): AccountControls {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val latestConfig by rememberUpdatedState(config)
    val save by rememberUpdatedState(onSave)
    val consume by rememberUpdatedState(onConsumed)
    var enabled by remember(config.remoteUrl) { mutableStateOf(false) }
    var pairing by remember(config.remoteUrl) { mutableStateOf(false) }
    var signedIn by remember(config.remoteUrl) { mutableStateOf(false) }
    var managedGitHub by remember(config.remoteUrl) { mutableStateOf(false) }
    var bridgePat by remember(config.remoteUrl) { mutableStateOf(false) }
    var accountId by remember(config.remoteUrl) { mutableStateOf("") }
    var show by remember(config.remoteUrl) { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }
    var sessions by remember { mutableStateOf(JSONArray()) }
    var github by remember { mutableStateOf("") }
    var inputCode by remember(config.remoteUrl) { mutableStateOf("") }
    var pairingCode by remember(config.remoteUrl) { mutableStateOf("") }

    LaunchedEffect(api) {
        while (true) {
            try {
                val status = api.accountStatus()
                val wasEnabled = enabled
                pairing = status.optString("mode") == "pairing" &&
                    isBridgePath(config.remoteUrl + "/v1/auth/pairing/redeem", config.remoteUrl, "/v1/auth/pairing/redeem")
                enabled = status.optString("mode") == "oidc" || pairing
                signedIn = enabled && status.optBoolean("authenticated")
                managedGitHub = enabled && status.optBoolean("github_app")
                bridgePat = status.optBoolean("github_pat")
                accountId = status.optString("account_id").takeIf { signedIn }.orEmpty()
                if (enabled && !wasEnabled && !signedIn) show = true
            } catch (error: CancellationException) {
                throw error
            } catch (_: Exception) {
                // A temporary connection failure leaves the last observed sign-in state visible.
            }
            delay(15_000)
        }
    }

    LaunchedEffect(pairingCode) {
        if (pairingCode.isNotEmpty()) {
            delay(300_000)
            pairingCode = ""
        }
    }

    fun closeAccount() {
        show = false
        inputCode = ""
        pairingCode = ""
    }

    LaunchedEffect(callback) {
        if (callback == null) return@LaunchedEffect
        val grant = if (isBridgePath(callback.toString(), config.remoteUrl, "/auth/android/callback")) {
            callback.getQueryParameter("grant")
        } else null
        if (grant == null || config.pendingVerifier.isBlank() || config.pendingLoginUntil <= System.currentTimeMillis()) {
            consume()
            return@LaunchedEffect
        }
        show = true
        busy = true
        try {
            val session = api.accountExchange(grant, config.pendingVerifier)
            if (latestConfig.remoteUrl == config.remoteUrl) {
                save(latestConfig.copy(accountSession = session, pendingVerifier = "", pendingLoginUntil = 0))
                signedIn = true
                enabled = true
                show = false
            }
        } catch (error: CancellationException) {
            throw error
        } catch (_: Exception) {
            message = "Sign-in could not be completed. Start a new sign-in."
        } finally {
            busy = false
            consume()
        }
    }

    fun manage(action: suspend () -> Unit) {
        if (busy) return
        busy = true
        message = ""
        scope.launch {
            try {
                action()
            } catch (error: CancellationException) {
                throw error
            } catch (_: Exception) {
                message = "Could not complete the account request. Check your connection and try again."
            } finally {
                busy = false
            }
        }
    }

    LaunchedEffect(show, signedIn, api) {
        if (show && signedIn) {
            sessions = JSONArray()
            github = ""
            try {
                sessions = api.accountSessions()
                github = api.accountGitHub().optString("connect_url").takeIf {
                    val url = Uri.parse(it)
                    url.scheme == "https" && url.host == "github.com" && url.encodedUserInfo == null
                }.orEmpty()
            } catch (error: CancellationException) {
                throw error
            } catch (_: Exception) {
                message = "Account sessions could not be loaded."
            }
        }
    }

    if (show) {
        AlertDialog(
            onDismissRequest = { if (!busy) closeAccount() },
            title = { Text("OmniDev account") },
            text = {
                Column(Modifier.heightIn(max = 320.dp).verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (!signedIn && pairing) {
                        Text("Enter the one-time code from a device already paired with this Bridge.")
                        OutlinedTextField(
                            value = inputCode, onValueChange = { if (it.length <= 32) inputCode = it },
                            singleLine = true, label = { Text("One-time device code") },
                            visualTransformation = PasswordVisualTransformation(),
                        )
                    } else if (!signedIn) {
                        Text("Sign in with your workspace account in the browser.")
                    }
                    for (index in 0 until if (signedIn) sessions.length() else 0) {
                        val entry = sessions.getJSONObject(index)
                        val client = if (entry.optString("client") == "android") "Android" else "Browser"
                        val time = java.text.DateFormat.getDateTimeInstance()
                            .format(java.util.Date((entry.optDouble("created", 0.0) * 1000).toLong()))
                        Text("$client · $time")
                        if (!entry.optBoolean("current")) {
                            TextButton(enabled = !busy, onClick = { manage {
                                api.accountRevoke(entry.getString("id"))
                                sessions = api.accountSessions()
                            } }) { Text("Sign out this device") }
                        }
                    }
                    if (signedIn && github.isNotBlank()) {
                        TextButton(onClick = { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(github))) }) {
                            Text("Connect GitHub")
                        }
                    }
                    if (signedIn && pairing) {
                        TextButton(enabled = !busy, onClick = { manage {
                            pairingCode = api.accountPairingCode().getString("code")
                        } }) { Text("Add device") }
                        if (pairingCode.isNotEmpty()) {
                            SelectionContainer { Text(pairingCode) }
                            Text("Expires in 5 minutes")
                        }
                    }
                    if (message.isNotBlank()) Text(message)
                }
            },
            confirmButton = {
                Button(enabled = !busy && (signedIn || !pairing || inputCode.isNotBlank()), onClick = { manage {
                    if (signedIn) {
                        api.accountLogout()
                        if (latestConfig.remoteUrl == config.remoteUrl) {
                            save(latestConfig.copy(accountSession = "", pendingVerifier = "", pendingLoginUntil = 0))
                            signedIn = false
                            closeAccount()
                        }
                    } else if (pairing) {
                        val code = inputCode
                        inputCode = ""
                        val session = api.accountPair(code)
                        if (latestConfig.remoteUrl == config.remoteUrl) {
                            save(latestConfig.copy(accountSession = session, pendingVerifier = "", pendingLoginUntil = 0))
                            signedIn = true
                            closeAccount()
                        }
                    } else {
                        val verifier = encode(ByteArray(32).also(SecureRandom()::nextBytes))
                        val hashed = encode(MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray(Charsets.US_ASCII)))
                        val url = api.accountStart(hashed)
                        check(isBridgePath(url, config.remoteUrl, "/auth/android/start"))
                        check(latestConfig.remoteUrl == config.remoteUrl)
                        save(latestConfig.copy(pendingVerifier = verifier, pendingLoginUntil = System.currentTimeMillis() + 600_000))
                        context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                    }
                } }) { Text(if (signedIn) "Sign out" else if (pairing) "Pair device" else "Sign in") }
            },
            dismissButton = { TextButton(enabled = !busy, onClick = ::closeAccount) { Text("Close") } },
        )
    }
    return AccountControls(enabled, signedIn, managedGitHub, bridgePat, accountId) { show = true }
}
