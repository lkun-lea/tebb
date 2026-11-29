package dev.tebb.mobile

import android.content.Context
import java.util.UUID

internal fun checkPhoneMemory(context: Context) {
    val owner = "memory-qa-" + UUID.randomUUID()
    val other = "$owner-other"
    val old = context.getSharedPreferences("portrait_$owner", Context.MODE_PRIVATE)
    try {
        check(old.edit().putString("habit","简短回答").putString("summary","旧画像")
            .putString("birthday","06-18").commit())
        val store = PhoneMemoryStore(context,owner)
        check(store.facts()[MemoryField.HABIT] == "简短回答" && store.summary() == "旧画像")
        store.saveField(MemoryField.BIRTHDAY,"06-18","02-29")
        check(store.summary() == "旧画像")
        check(runCatching { store.saveField(MemoryField.BIRTHDAY,"02-29","02-30") }.isFailure)
        val first = DiaryNote("first","2026-11-28","旧日记",1)
        store.append(first)
        store.append(first)
        store.append(DiaryNote("second","2026-11-29","新日记",2))
        check(runCatching { store.append(first.copy(body="覆盖")) }.isFailure)
        store.saveField(MemoryField.HABIT,"简短回答","先给依据")
        check(store.summary().isEmpty())
        check(runCatching { store.saveField(MemoryField.HABIT,"简短回答","覆盖") }.isFailure)
        val reopened = PhoneMemoryStore(context,owner)
        check(reopened.notes().map { it.body } == listOf("新日记","旧日记"))
        check(reopened.facts()[MemoryField.BIRTHDAY] == "02-29")
        val independent = PhoneMemoryStore(context,other)
        check(independent.facts().values.all { it.isEmpty() } && independent.notes().isEmpty())
    } finally {
        for (id in listOf(owner,other)) {
            context.deleteSharedPreferences("portrait_$id")
            context.deleteSharedPreferences("memory_diary_$id")
        }
    }
}
