package com.tabletagent.local

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

internal data class ChatHistorySnapshot(
    val project: String,
    val task: JSONObject,
    val cursor: Int,
    val events: List<JSONObject>,
) {
    fun encode(): ByteArray {
        val summary = JSONObject()
        for (key in listOf("id", "prompt", "agent", "mode", "status", "updated_at", "queued_count")) {
            task.opt(key)?.let { summary.put(key, if (key == "prompt") it.toString().take(2048) else it) }
        }
        val snapshot = JSONObject().put("project", project).put("task", summary).put("cursor", cursor)
        var remaining = CHAT_CACHE_MAX_BYTES - snapshot.toString().toByteArray().size - 32
        val recent = ArrayDeque<JSONObject>()
        for (event in events.asReversed()) {
            val seq = event.optInt("seq")
            val kind = event.optString("kind")
            if (seq !in 1..cursor || kind !in cachedKinds) continue
            val entry = JSONObject().put("seq", seq).put("kind", kind)
                .put("message", event.optString("message"))
            val size = entry.toString().toByteArray().size + 1
            if (recent.size == 200) break
            if (size > remaining) continue
            recent.addFirst(entry)
            remaining -= size
        }
        return snapshot.put("events", JSONArray(recent)).toString().toByteArray()
    }

    companion object {
        private val cachedKinds = setOf(
            "user", "message", "error", "plan.artifact", "coolify_report",
            "user.question", "question.cancelled", "browser.request",
            "preview.handoff", "preview.dismissed", "preview.link",
        )

        fun decode(raw: String?): ChatHistorySnapshot? {
            if (raw == null) return null
            return try {
                val json = JSONObject(raw)
                val task = json.getJSONObject("task")
                val project = json.getString("project")
                val cursor = json.getInt("cursor")
                val events = json.getJSONArray("events")
                if (project.isBlank() || task.optString("id").isBlank() || cursor <= 0) return null
                ChatHistorySnapshot(project, task, cursor, List(events.length()) { events.getJSONObject(it) })
            } catch (_: JSONException) {
                null
            }
        }
    }
}
