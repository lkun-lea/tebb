package dev.tebb.mobile

import android.content.Context
import android.content.SharedPreferences
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

internal enum class MemoryField(val key: String, val label: String) {
    ACTIVITY("activity", "近期项目"), HABIT("habit", "沟通偏好"), BIRTHDAY("birthday", "生日")
}

internal data class DiaryNote(val id: String, val day: String, val body: String, val created: Long)

internal class PhoneMemoryStore(context: Context, owner: String) {
    // Keep the original account/guest names and keys, including cached summaries.
    private val portrait = context.getSharedPreferences("portrait_$owner", Context.MODE_PRIVATE)
    private val diary = context.getSharedPreferences("memory_diary_$owner", Context.MODE_PRIVATE)

    fun facts(): Map<MemoryField, String> = MemoryField.values().associateWith { portrait.getString(it.key, "").orEmpty() }
    fun summary(): String = portrait.getString("summary", "").orEmpty()

    fun saveField(field: MemoryField, previous: String, value: String) = synchronized(portrait) {
        check(portrait.getString(field.key, "").orEmpty() == previous) { "资料已在其他窗口更新，请重新打开。" }
        val text = value.trim()
        if (previous == text) return@synchronized
        if (field == MemoryField.BIRTHDAY && text.isNotEmpty()) {
            require(validDay("2000-$text")) { "请填写有效月日，例如 06-18。" }
        }
        val edit = portrait.edit().putString(field.key, text)
        if (field != MemoryField.BIRTHDAY) edit.remove("summary")
        persist(edit)
    }

    fun notes(): List<DiaryNote> = diary.all.map { (id, stored) ->
        val note = JSONObject(stored as String)
        DiaryNote(id, note.getString("day"), note.getString("body"), note.getLong("created"))
    }.sortedWith(compareByDescending<DiaryNote> { it.day }.thenByDescending { it.created })

    fun append(note: DiaryNote) = synchronized(diary) {
        require(validDay(note.day) && note.body.isNotBlank() && note.body.length <= 6000) { "请填写有效日期和日记正文。" }
        val encoded = JSONObject().put("day", note.day).put("body", note.body.trim()).put("created", note.created).toString()
        val previous = diary.getString(note.id, null)
        check(previous == null || previous == encoded) { "这篇日记已经保存，请重新打开查看。" }
        persist(diary.edit().putString(note.id, encoded))
    }

    private fun persist(editor: SharedPreferences.Editor) {
        check(editor.commit()) { "本机保存未完成，请重试。" }
    }
}

internal fun memoryToday(): String = SimpleDateFormat("yyyy-MM-dd", Locale.ROOT).format(Date())
private fun validDay(text: String): Boolean {
    if (!Regex("""\d{4}-\d{2}-\d{2}""").matches(text)) return false
    val format = SimpleDateFormat("yyyy-MM-dd", Locale.ROOT).apply { isLenient = false }
    return runCatching { format.format(requireNotNull(format.parse(text))) == text }.getOrDefault(false)
}
