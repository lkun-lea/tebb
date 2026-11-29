package dev.tebb.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.background
import androidx.compose.ui.graphics.Color
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

private fun JSONArray.objects() = List(length()) { getJSONObject(it) }

@Composable
internal fun SharedLearningEntry(owner: String) {
    val context = LocalContext.current
    val device = PairingClient.approved(context)?.pairedId
    PairedLearningButton(owner,device) { id,body ->
        val current = requireNotNull(PairingClient.approved(context)) { "配对已断开" }
        check(current.pairedId == device && owner == MobileAccount.owner)
        current.create("learning.study",id,JSONObject(body.toString()))
    }
}

@Composable
internal fun PairedLearningButton(owner:String,device:String?,submit:(String,JSONObject)->JSONObject) {
    var open by remember(owner,device) { mutableStateOf(false) }
    if (device == null) return
    key(owner, device) {
        var data by remember { mutableStateOf<JSONObject?>(null) }
        var busy by remember { mutableStateOf(true) }
        var notice by remember { mutableStateOf("") }
        var command by remember { mutableStateOf(UUID.randomUUID().toString() to JSONObject().put("type","list")) }
        fun send(body: JSONObject) {
            busy = true
            val id = if (body.optString("type") == "list") UUID.randomUUID()
                else UUID.nameUUIDFromBytes(JSONArray().put(owner).put(device)
                    .put(body.getString("plan")).put(body.getInt("version")).put(body.getString("node"))
                    .put(body.getString("type")).put(body.optString("question")).put(body.optInt("choice",-1))
                    .toString().toByteArray(Charsets.UTF_8))
            command = id.toString() to body
        }
        LaunchedEffect(command) {
            try {
                val (id,body) = command
                val result = withContext(Dispatchers.IO) { submit(id,body) }
                data = result.getJSONObject("learning")
                notice = if (body.optString("type")=="defer") "已记下改天学习" else ""
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { data=null; notice=e.message ?: "请刷新学习记录" }
            finally { busy=false }
        }
        LaunchedEffect(command, busy) {
            if (!busy && (data != null || !open)) {
                kotlinx.coroutines.delay(30000)
                send(JSONObject().put("type","list"))
            }
        }
        if (!open) {
            val plans = data?.optJSONArray("plans")
            if (plans != null && plans.length() > 0) {
                Column {
                    plans.objects().forEach { plan ->
                        Text(plan.getString("title"), style = MaterialTheme.typography.subtitle1)
                    }
                    TextButton({ open = true }) { Text("学习挑战　›") }
                }
            }
        } else AlertDialog(shape=RoundedCornerShape(18.dp), onDismissRequest={open=false}, title={Text("学习挑战")}, text={
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement=Arrangement.spacedBy(6.dp)) {
                if (busy) Text("等待电脑回执…")
                if (notice.isNotBlank()) Text(notice)
                val plans=data?.getJSONArray("plans")?.objects().orEmpty()
                if(data!=null && plans.isEmpty()) Text("电脑尚未共享学习计划")
                for(plan in plans) LearningPlanPanel(plan, data!!.getString("day"), busy, ::send)
            }
        }, confirmButton={TextButton({open=false}) { Text("关闭") }}, dismissButton={
            TextButton({send(JSONObject().put("type","list"))},enabled=!busy){Text("刷新")}
        })
    }
}

@Composable
internal fun LearningPlanPanel(plan: JSONObject, day:String, busy:Boolean, send:(JSONObject)->Unit) {
    val nodes=plan.getJSONArray("nodes").objects()
    var idx by remember(plan.getString("id")) { mutableIntStateOf(0) }
    val node=nodes[idx]
    val id=node.getString("id")
    val attempts=plan.getJSONArray("attempts").objects().filter{it.optString("node")==id}
    val passed=attempts.any{it.optBoolean("passed") && it.optString("question")==node.getJSONObject("question").optString("id")}
    val q=node.getJSONObject(if(passed) "review" else "question")
    val done=attempts.any{it.optBoolean("passed") && it.optString("date")==day && it.optString("question")==q.optString("id")}
    fun action(kind:String)=JSONObject().put("type",kind).put("plan",plan.getString("id")).put("version",plan.getInt("version")).put("node",id)
    val history=plan.getJSONArray("attempts").objects()
    val dates=history.groupingBy { it.getString("date") }.eachCount()
    val format=java.text.SimpleDateFormat("yyyy-MM-dd",java.util.Locale.ROOT)
    val cursor=java.util.Calendar.getInstance().apply { time=requireNotNull(format.parse(day)) }
    fun shift(offset:Int):String {
        val d=cursor.clone() as java.util.Calendar
        d.add(java.util.Calendar.DATE,offset)
        return format.format(d.time)
    }
    var offset=if(day in dates) 0 else -1
    var streak=0
    while(shift(offset) in dates) { streak++; offset-- }
    var records by remember(plan.getString("id")) { mutableStateOf(false) }
    val colors = MaterialTheme.colors
    val content = colors.onSurface
    val muted = content.copy(alpha=.76f)
    val success = if(colors.isLight) Color(0xff186742) else Color(0xff9bdeb3)
    val reviewInk = if(colors.isLight) Color(0xff694695) else Color(0xffd5b9fd)
    val attention = if(colors.isLight) Color(0xff844600) else Color(0xffefc37c)
    Column(Modifier.fillMaxWidth().background(content.copy(alpha=.07f),RoundedCornerShape(12.dp)).padding(12.dp)) {
        Text(plan.getString("title"),color=content,style=MaterialTheme.typography.h6)
        Text("连续 ${streak} 天  ·  已掌握 ${history.filter{it.optBoolean("passed")}.distinctBy{it.getString("node")}.size} 项",color=success)
        Text("近七天提交",color=muted)
        Row(Modifier.fillMaxWidth(),horizontalArrangement=Arrangement.SpaceBetween) {
            for(i in -6..0) {
                val d=shift(i)
                val n=dates[d] ?: 0
                Column {
                    Text(d.takeLast(2)+"日",style=MaterialTheme.typography.caption,color=muted)
                    Text("${n}次",style=MaterialTheme.typography.caption,color=if(n>0)success else muted)
                }
            }
        }
        TextButton({records=!records}) { Text(if(records)"收起提交记录" else "查看提交记录（${history.size}）",color=reviewInk) }
        if(records && history.isEmpty()) Text("暂无作答",color=muted)
        if(records) for(attempt in history.asReversed()) {
            val name=nodes.firstOrNull{it.optString("id")==attempt.optString("node")}?.optString("title").orEmpty()
            val ok=attempt.optBoolean("passed")
            Text(attempt.optString("date")+" · "+name+if(ok)" · ✓ 通过" else " · ! 待巩固", color=if(ok)success else attention)
        }
    }
    for (group in nodes.indices.chunked(4)) Row(Modifier.fillMaxWidth()) {
        for (i in group) TextButton({idx=i},modifier=Modifier.weight(1f),enabled=!busy && idx!=i) {
            Text(nodes[i].getString("title"),style=MaterialTheme.typography.caption)
        }
    }
    Text(if(passed) "记忆复习" else "每日挑战",style=MaterialTheme.typography.subtitle2)
    Text(q.getString("prompt"))
    q.optJSONArray("branches")?.let { Text("A　${it.getInt(0)} 秒　╲\n　　　　　　　 合并结果\nB　${it.getInt(1)} 秒　╱") }
    val options=q.getJSONArray("choices")
    if (!done) for(i in 0 until options.length()) OutlinedButton({send(action("answer").put("question",q.getString("id")).put("choice",i))},enabled=!busy){Text(options.getString(i))}
    attempts.lastOrNull()?.let { Text(it.optString("date")+" · "+it.optString("correction").ifBlank { it.optString("feedback") }) }
    val uri=LocalUriHandler.current
    for(s in node.getJSONArray("sources").objects()) TextButton({uri.openUri(s.getString("url"))}){Text(s.getString("title")+" ↗")}
    if(!done) TextButton({send(action("defer"))},enabled=!busy && plan.optJSONObject("deferred")?.optString(id)!=day){ Text("改天学") }
}
