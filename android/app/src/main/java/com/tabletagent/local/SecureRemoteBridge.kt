package com.tabletagent.local

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import org.json.JSONObject
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

data class RemoteBridgeConfig(
    val enabled: Boolean = false,
    val remoteUrl: String = "",
    val remoteToken: String = "",
    val cfClientId: String = "",
    val cfClientSecret: String = "",
    val accountSession: String = "",
    val pendingVerifier: String = "",
    val pendingLoginUntil: Long = 0,
)

/** Hardware-encrypted storage for optional Remote Bridge (Cloudflare Tunnel / WSL2). */
object SecureRemoteBridge {
    private const val ALIAS = "tablet_agent_remote_bridge_cfg"
    private const val STORE = "tablet_agent_remote_bridge_prefs"

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val found = store.getKey(ALIAS, null) as? SecretKey
        if (found != null) return found
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(
                ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return generator.generateKey()
    }

    fun save(context: Context, config: RemoteBridgeConfig) {
        val payload = JSONObject()
            .put("enabled", config.enabled)
            .put("remoteUrl", config.remoteUrl.trim().trimEnd('/'))
            .put("remoteToken", config.remoteToken.trim())
            .put("cfClientId", config.cfClientId.trim())
            .put("cfClientSecret", config.cfClientSecret.trim())
            .put("accountSession", config.accountSession)
            .put("pendingVerifier", config.pendingVerifier)
            .put("pendingLoginUntil", config.pendingLoginUntil)
            .toString()
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val ct = cipher.doFinal(payload.toByteArray(Charsets.UTF_8))
        context.getSharedPreferences(STORE, Context.MODE_PRIVATE).edit()
            .putString("iv", Base64.encodeToString(cipher.iv, Base64.NO_WRAP))
            .putString("data", Base64.encodeToString(ct, Base64.NO_WRAP))
            .apply()
    }

    fun load(context: Context): RemoteBridgeConfig {
        return try {
            val prefs = context.getSharedPreferences(STORE, Context.MODE_PRIVATE)
            val iv = prefs.getString("iv", null) ?: return RemoteBridgeConfig()
            val data = prefs.getString("data", null) ?: return RemoteBridgeConfig()
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, Base64.decode(iv, Base64.NO_WRAP)))
            val raw = String(cipher.doFinal(Base64.decode(data, Base64.NO_WRAP)), Charsets.UTF_8)
            val obj = JSONObject(raw)
            RemoteBridgeConfig(
                enabled = obj.optBoolean("enabled", false),
                remoteUrl = obj.optString("remoteUrl", ""),
                remoteToken = obj.optString("remoteToken", ""),
                cfClientId = obj.optString("cfClientId", ""),
                cfClientSecret = obj.optString("cfClientSecret", ""),
                accountSession = obj.optString("accountSession"),
                pendingVerifier = obj.optString("pendingVerifier"),
                pendingLoginUntil = obj.optLong("pendingLoginUntil"),
            )
        } catch (_: Exception) {
            RemoteBridgeConfig()
        }
    }
}
