package dev.tebb.mobile

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.material.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.util.UUID

internal data class DiaryCard(val id:String, val day:String, val title:String, val summary:String, val localBody:String?=null)

@Composable
internal fun MobileDiary(owner:String, notes:List<DiaryNote>) {
    val context=LocalContext.current
    val device=PairingClient.approved(context)?.takeIf { it.usesRelay && owner==MobileAccount.owner }?.pairedId
    key(owner,device) {
        DiaryCards(notes,device!=null) { action,body ->
            val current=requireNotNull(PairingClient.approved(context)) { "配对已断开" }
            check(owner==MobileAccount.owner && device==current.pairedId) { "配对账号已变化" }
            current.create(action,UUID.randomUUID().toString(),body)
        }
    }
}

@Composable
internal fun DiaryCards(notes:List<DiaryNote>, paired:Boolean, request:(String,JSONObject)->JSONObject) {
    val local=remember(notes) { notes.map {
        DiaryCard("local:"+it.id,it.day,it.body.lineSequence().first().take(36),it.body.take(80),it.body)
    } }
    var remote by remember { mutableStateOf(emptyList<DiaryCard>()) }
    var limit by remember { mutableIntStateOf(20) }
    var total by remember { mutableIntStateOf(0) }
    var selected by remember { mutableStateOf<DiaryCard?>(null) }
    var body by remember { mutableStateOf("") }
    var quotes by remember { mutableStateOf(emptyList<String>()) }
    var error by remember { mutableStateOf("") }
    var loaded by remember { mutableStateOf(!paired) }
    var revision by remember { mutableIntStateOf(0) }
    val current=selected
    LaunchedEffect(current,paired,revision,limit) {
        error=""; body=""; quotes=emptyList()
        if (!paired || current?.localBody!=null) return@LaunchedEffect
        try {
            while(true) {
                if(current==null) {
                    val rows=mutableListOf<DiaryCard>()
                    var count:Int
                    do {
                        val result=withContext(Dispatchers.IO){request("diary.list",JSONObject().put("offset",rows.size))}
                        count=result.getInt("total")
                        val page=result.getJSONArray("rows")
                        for(i in 0 until page.length()) {
                            val e=page.getJSONObject(i)
                            rows.add(DiaryCard(e.getString("id"),e.getString("day"),e.getString("title"),e.getString("summary")))
                        }
                        if(page.length()==0) break
                    } while(rows.size<minOf(limit,count))
                    remote=rows.distinctBy { it.id }; total=count; loaded=true
                } else {
                    val result=withContext(Dispatchers.IO){request("diary.read",JSONObject().put("entry",current.id))}
                    body=result.getString("body")
                    val refs=result.getJSONArray("quotes")
                    quotes=List(refs.length()){refs.getString(it)}
                }
                delay(30000)
            }
        } catch(cancel:CancellationException){throw cancel}
        catch(failure:Exception){remote=emptyList();body="";quotes=emptyList();total=0;loaded=true;error=failure.message?:"未能读取电脑日记"}
    }
    BackHandler(enabled=current!=null){selected=null}
    Text("tebb 的陪伴日记",style=MaterialTheme.typography.h6)
    if(error.isNotEmpty()) {
        Text(error,color=MaterialTheme.colors.error)
        TextButton({revision++}){Text("重新读取")}
    }
    if(current!=null) {
        TextButton({selected=null}){Text("返回日记列表")}
        if(current.localBody!=null || body.isNotBlank()) WorkspaceGlassCard {
            Text(current.day,style=MaterialTheme.typography.caption)
            Text(current.title,style=MaterialTheme.typography.h6)
            Text(current.localBody?:body)
            if(current.localBody!=null) Text("你写下的日记",style=MaterialTheme.typography.caption)
            else if(quotes.isNotEmpty()){
                Text("记录依据",style=MaterialTheme.typography.subtitle2)
                quotes.forEach{Text(it)}
            }
        } else if(error.isEmpty()) Text("正在读取正文…")
        return
    }
    val entries=(remote+local).sortedByDescending { it.day }
    if(entries.isEmpty() && error.isEmpty()) WorkspaceGlassCard {
        Text(if(loaded)"暂无陪伴日记" else "正在读取日记…")
        if(loaded) Text("配对电脑生成并共享的记录会出现在这里。")
    }
    for(entry in entries) {
        Column(Modifier.fillMaxWidth().glassSurface(22.dp).clickable { selected=entry }.padding(18.dp),
            verticalArrangement=Arrangement.spacedBy(6.dp)){
            Text(entry.day+" · "+if(entry.localBody!=null)"本机手写" else "tebb 记录",style=MaterialTheme.typography.caption)
            Text(entry.title,style=MaterialTheme.typography.h6)
            if(entry.summary!=entry.title)Text(entry.summary,maxLines=3,overflow=androidx.compose.ui.text.style.TextOverflow.Ellipsis)
        }
    }
    if(remote.size<total) TextButton({limit+=20}){Text("更多日记")}
}
