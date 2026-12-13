package com.tabletagent.local

import android.content.Context
import androidx.compose.runtime.mutableStateMapOf
import kotlin.reflect.KProperty
import org.json.JSONArray

internal class ChatDrafts(context: Context) {
    private val preferences = context.getSharedPreferences("omnidev_chat_drafts", Context.MODE_PRIVATE)
    private val drafts = mutableStateMapOf<String, String>()

    fun conversation(project: String, task: String, account: String = ""): Draft {
        val key = JSONArray()
        if (account.isNotEmpty()) key.put(account)
        return Draft(key.put(project).put(task).toString())
    }

    inner class Draft(private val key: String) {
        var text: String
            get() = drafts[key] ?: preferences.getString(key, "").orEmpty()
            set(value) {
                drafts[key] = value
                val edit = preferences.edit()
                if (value.isEmpty()) edit.remove(key) else edit.putString(key, value)
                edit.apply()
            }

        operator fun getValue(owner: Any?, property: KProperty<*>): String = text
        operator fun setValue(owner: Any?, property: KProperty<*>, value: String) { text = value }
    }
}
