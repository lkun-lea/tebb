package dev.tebb.mobile

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.material.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.UUID

@Composable
internal fun MobileMemoryHome(owner: String) {
    val context = LocalContext.current
    val store = remember(owner) { PhoneMemoryStore(context, owner) }
    var revision by remember { mutableIntStateOf(0) }
    var facts by remember { mutableStateOf<Map<MemoryField,String>>(emptyMap()) }
    var summary by remember { mutableStateOf("") }
    var notes by remember { mutableStateOf<List<DiaryNote>>(emptyList()) }
    var ready by remember { mutableStateOf(false) }
    var tab by rememberSaveable { mutableStateOf("关于你") }
    var editing by rememberSaveable { mutableStateOf<MemoryField?>(null) }
    var basis by rememberSaveable { mutableStateOf(false) }
    var value by rememberSaveable { mutableStateOf("") }
    var previous by rememberSaveable { mutableStateOf("") }
    var noteId by rememberSaveable { mutableStateOf("") }
    var day by rememberSaveable { mutableStateOf("") }
    var created by rememberSaveable { mutableLongStateOf(0L) }
    var body by rememberSaveable { mutableStateOf("") }
    var expanded by rememberSaveable { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    LaunchedEffect(store, revision) {
        try {
            val data = withContext(Dispatchers.IO) { Triple(store.facts(),store.summary(),store.notes()) }
            facts = data.first
            summary = data.second
            notes = data.third
            ready = true
        } catch (cancel: CancellationException) { throw cancel }
        catch (_: Exception) { error = "资料读取未完成，请重试。" }
    }
    fun edit(field: MemoryField) {
        previous = facts[field].orEmpty()
        value = previous
        editing = field
        error = ""
    }
    fun save(action: () -> Unit) {
        if (busy) return
        busy = true
        error = ""
        scope.launch {
            try {
                withContext(Dispatchers.IO) { action() }
                editing = null
                noteId = ""
                body = ""
                revision++
            } catch (cancel: CancellationException) { throw cancel }
            catch (failure: Exception) { error = failure.message ?: "保存未完成，请重试。" }
            finally { busy = false }
        }
    }
    BackHandler(enabled = editing != null || noteId.isNotEmpty()) {
        if (!busy) { editing = null; noteId = ""; error = "" }
    }
    TabRow(selectedTabIndex = if (tab == "关于你") 0 else 1, backgroundColor = MaterialTheme.colors.surface) {
        listOf("关于你","日记").forEach { label ->
            Tab(selected = tab == label, enabled = !busy, onClick = { tab = label; editing = null; error = "" },
                text = { Text(label) })
        }
    }
    if (error.isNotEmpty()) {
        Text(error, color = MaterialTheme.colors.error)
        if (!ready) TextButton({ error = ""; revision++ }) { Text("重新读取") }
    }
    if (!ready) return
    val field = editing
    if (tab == "关于你" && field != null) {
        WorkspaceGlassCard {
            Text(field.label, style = MaterialTheme.typography.h6)
            OutlinedTextField(value, { if (it.length <= 240) value = it }, Modifier.fillMaxWidth(),
                enabled = !busy, label = { Text(if (field == MemoryField.BIRTHDAY) "生日（月-日）" else field.label) })
            Text("你填写的资料 · 仅本机", style = MaterialTheme.typography.caption)
            Row { TextButton({ editing = null }, enabled = !busy) { Text("取消") }
                Button({ save { store.saveField(field, previous, value) } }, enabled = !busy) { Text("保存") } }
        }
    } else if (tab == "关于你") {
        val personal = listOf(MemoryField.ACTIVITY, MemoryField.HABIT).filter { !facts[it].isNullOrBlank() }
        WorkspaceGlassCard {
            if (personal.isEmpty() && summary.isBlank()) {
                Text("最近，你最想推进哪件事？", style = MaterialTheme.typography.h6)
                Text("写一句就好，以后也可以回来改。")
                Button({ edit(MemoryField.ACTIVITY) }) { Text("记一件事") }
            } else {
                Text("我对你的了解", style = MaterialTheme.typography.h6)
                Text(summary.ifBlank { personal.joinToString(" · ") { facts.getValue(it) } })
                if (summary.isNotBlank()) Text("本机缓存 · 上次生成", style = MaterialTheme.typography.caption)
                TextButton({ basis = !basis }) { Text(if (basis) "收起资料依据" else "查看资料依据") }
                if (basis) personal.forEach { Text("${it.label} · ${facts[it]}\n你填写的本机资料") }
            }
        }
        Text("个人资料", style = MaterialTheme.typography.h6)
        MemoryField.values().forEach { item ->
            WorkspaceGlassCard {
                Row(Modifier.fillMaxWidth().clickable { edit(item) }.padding(vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(item.label, style = MaterialTheme.typography.caption)
                        Text(facts[item].orEmpty().ifBlank { "未填写" })
                    }
                    Text("编辑")
                }
            }
        }
    } else {
        Text("tebb 的陪伴日记", style = MaterialTheme.typography.h6)
        Text("当前空间 · 仅在本机保存", style = MaterialTheme.typography.caption)
        if (noteId.isEmpty()) {
            Button({ noteId = UUID.randomUUID().toString(); day = memoryToday(); created = System.currentTimeMillis(); body = "" }) { Text("写一则日记") }
        } else WorkspaceGlassCard {
            OutlinedTextField(day, { day = it }, enabled = !busy, singleLine = true, label = { Text("日期（年-月-日）") })
            OutlinedTextField(body, { if (it.length <= 6000) body = it }, Modifier.fillMaxWidth(),
                enabled = !busy, label = { Text("今天想记下什么？") })
            Row { TextButton({ noteId = "" }, enabled = !busy) { Text("取消") }
                Button({ val note = DiaryNote(noteId,day,body,created); save { store.append(note) } },
                    enabled = !busy && body.isNotBlank()) { Text("保存日记") } }
        }
        if (notes.isEmpty()) WorkspaceGlassCard { Text("第一篇日记还没写下"); Text("留下一段想回看的经历。") }
        notes.forEach { note ->
            WorkspaceGlassCard {
                Column(Modifier.fillMaxWidth().clickable { expanded = if (expanded == note.id) "" else note.id }.padding(vertical = 6.dp)) {
                    Text(note.day, style = MaterialTheme.typography.caption)
                    Text(if (expanded == note.id) note.body else note.body.lineSequence().first().take(36))
                    if (expanded == note.id) Text("你写下的日记", style = MaterialTheme.typography.caption)
                }
            }
        }
    }
}
