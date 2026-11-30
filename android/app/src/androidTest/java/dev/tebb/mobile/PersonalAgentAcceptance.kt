package dev.tebb.mobile

import android.app.Activity
import android.app.Instrumentation
import android.content.Intent
import android.os.Bundle
import android.os.SystemClock
import android.view.accessibility.AccessibilityNodeInfo
import androidx.activity.compose.setContent
import org.json.JSONArray
import org.json.JSONObject

/** 在隔离安装的手机验收包中，用实际 Compose 页面核对来源、项目关联和纠正。 */
class PersonalAgentAcceptance : Instrumentation() {
    private var learning = false
    private var live = false

    private var diaryUi = false
    private var memoryUi = false
    private var memoryHome = false
    private var capturePages = false
    private fun capturePage(name: String) {
        if (!capturePages) return
        waitForIdleSync()
        val image = requireNotNull(uiAutomation.takeScreenshot())
        try {
            java.io.File(targetContext.cacheDir, "qa342-$name.png").outputStream().use {
                check(image.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it))
            }
        } finally { image.recycle() }
    }

    override fun onCreate(arguments: Bundle?) {
        diaryUi = arguments?.getString("diaryUi") == "true"
        memoryUi = arguments?.getString("memoryUi") == "true"
        memoryHome = arguments?.getString("memoryHome") == "true"
        learning = arguments?.getString("learning") == "true"
        capturePages = arguments?.getString("capturePages") == "true"
        super.onCreate(arguments)
        live = arguments?.getString("live") == "true"
        start()
    }

    private fun findText(node: AccessibilityNodeInfo?, value: String): AccessibilityNodeInfo? {
        if (node == null) return null
        if (node.text?.toString() == value || node.contentDescription?.toString() == value) return node
        for (i in 0 until node.childCount) findText(node.getChild(i), value)?.let { return it }
        return null
    }

    private fun waitFor(value: String): AccessibilityNodeInfo {
        val deadline = SystemClock.elapsedRealtime() + if (learning || diaryUi) 60000 else 8000
        do {
            findText(uiAutomation.rootInActiveWindow, value)?.let { return it }
            SystemClock.sleep(100)
        } while (SystemClock.elapsedRealtime() < deadline)
        error("未找到控件：$value")
    }

    private fun tap(value: String) {
        var node: AccessibilityNodeInfo? = waitFor(value)
        while (node != null) {
            if (node.isClickable && node.performAction(AccessibilityNodeInfo.ACTION_CLICK)) return
            node = node.parent
        }
        error("控件不可点击：$value")
    }

    private fun fixtureRelay(fixture: JSONObject) = PairedRelay(fixture) { path, body ->
                    java.net.Socket("127.0.0.1",fixture.getInt("port")).use { socket ->
                        socket.soTimeout = 10000
                        val request = JSONObject().put("key",fixture.getString("access")).put("path",path)
                        if (body != null) request.put("body",body)
                        socket.getOutputStream().write((request.toString()+"\n").toByteArray())
                        JSONObject(socket.getInputStream().bufferedReader().readLine())
                    }
                }

    override fun onStart() {
        val report = Bundle()
        var activity: Activity? = null
        try {
            if (memoryHome) {
                checkPhoneMemory(targetContext)
                report.putString("stream", "PASS memory home storage")
                finish(Activity.RESULT_OK, report)
                return
            }
            val intent = Intent().setClassName(targetContext, "dev.tebb.mobile.MainActivity").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            val screen = startActivitySync(intent) as MainActivity
            activity = screen
            if (diaryUi) {
                val fixture = JSONObject(java.io.File(targetContext.cacheDir,"diary-fixture.json").readText())
                val rows = fixture.getJSONObject("list").getJSONArray("rows")
                val entry = rows.getJSONObject(0)
                val detail = fixture.getJSONObject("detail")
                val relay = fixtureRelay(fixture)
                runOnMainSync { screen.setContent { WorkspaceTheme {
                    androidx.compose.material.Surface { androidx.compose.foundation.layout.Column {
                        DiaryCards(emptyList(),true) { action, request ->
                            relay.create(action,java.util.UUID.randomUUID().toString(),request)
                        }
                    } }
                } } }
                waitFor(entry.getString("summary")); capturePage("diary-generated-list")
                tap(entry.getString("title"))
                waitFor(detail.getString("body")); waitFor("记录依据")
                capturePage("diary-generated-detail")
                report.putString("stream","PASS generated diary list and full entry")
                finish(Activity.RESULT_OK,report); return
            }
            if (memoryUi) {
                checkMemoryNavigation(::capturePage)
                report.putString("stream", "PASS memory home navigation")
                finish(Activity.RESULT_OK, report)
                return
            }
            if (learning) {
                val file = java.io.File(targetContext.cacheDir, "learning-qa.json")
                val fixture = JSONObject(file.readText())
                val relay = fixtureRelay(fixture)
                fun send(body: JSONObject,id: String) = relay.create("learning.study",id,JSONObject(body.toString())).getJSONObject("learning")
                val sample=send(JSONObject().put("type","list"),java.util.UUID.randomUUID().toString())
                val plan=sample.getJSONArray("plans").getJSONObject(0)
                val choice=plan.getJSONArray("nodes").getJSONObject(0).getJSONObject("question").getJSONArray("choices").getString(0)
                val dark=androidx.compose.runtime.mutableStateOf(false)
                runOnMainSync {
                    screen.setContent {
                        WorkspaceThemeFor(dark.value) {
                            androidx.compose.runtime.key("paired-workspace") {
                                val page=androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf("事项") }
                                MobileWorkspace(page.value,{ page.value=it },ChatUiState(ComposerState()),"qa",true,{},{_,_->},{},
                                    learningEntry={ PairedLearningButton("qa",fixture.getString("id")) { id,body ->
                                    val result=send(body,id)
                                    if(body.optString("type")=="answer") check(send(body,id).getJSONArray("plans").getJSONObject(0).getJSONArray("attempts").length()==1)
                                    JSONObject().put("learning",result)
                                } },connect={})
                            }
                        }
                    }
                }
                tap("今日")
                waitFor("学习挑战　›")
                tap("学习挑战　›")
                tap(choice)
                waitFor("查看提交记录（1）")
                SystemClock.sleep(1000)
                capturePage("learning-light")
                runOnMainSync { dark.value=true }
                waitForIdleSync()
                SystemClock.sleep(1300)
                capturePage("learning-dark")
                tap("关闭")
                waitFor("学习挑战　›")
                waitFor("今天还没有新的待答任务。")
                SystemClock.sleep(1200)
                capturePage("learning-today")
                report.putString("stream", "PASS 学习节点、题目和原生选项提交")
                finish(Activity.RESULT_OK, report)
                return
            }
            val now = System.currentTimeMillis()/1000
            fun plan(id: String, title: String, project: String, time: Long) =
                JSONObject().put("id", id).put("title", title).put("project", project).put("total", 1)
                    .put("rows", JSONArray().put(JSONObject().put("kind", "原文").put("source", "证据-$id")
                        .put("time", time).put("text", "原文-$title")))
            val archived = plan("archive", "夏季方案", "历史", now-100L*86400)
            val rows = JSONArray().put(archived).put(plan("a", "中转设计", "tebb", now)).put(plan("b", "配对讨论", "tebb", now-60))
                .put(plan("c", "报销讨论", "费用", now-120))
            rows.getJSONObject(1).put("today", JSONObject().put("date", "2026-11-26")
                .put("sections", JSONObject().put("morning", JSONArray().put(JSONObject().put("title","复核中转设计")))))
            val invite = JSONObject().put("owner","fixture").put("host","192.168.1.1").put("port",1234)
                .put("pin","0".repeat(64)).put("v",2).put("id","fixture-device")
            val isolated = object : android.content.ContextWrapper(targetContext) {
                override fun getSharedPreferences(name: String?, mode: Int) =
                    super.getSharedPreferences("instrumentation-cache-" + name, mode)
            }
            val paired = PairingClient(invite)
            val cachedAt = now * 1000 - 120_000
            paired.cache(isolated,DeviceSnapshot(cachedAt,emptyList(),rows.toString()))
            check(PairingClient(JSONObject(invite.toString()).put("owner","other")).cached(isolated) == null)
            val saved = checkNotNull(paired.cached(isolated))
            check(saved.time == cachedAt)
            paired.clearCache(isolated)
            check(paired.cached(isolated) == null)
            val owner = "fixture-" + java.util.UUID.randomUUID()
            val draft = java.util.concurrent.atomic.AtomicReference("")
            runOnMainSync {
                screen.setContent { SharedPlanCard(owner, "测试电脑", saved.history, "Windows 缓存 · 已离线", true) { draft.set(it) } }
            }
            tap("已共享方案")
            tap("夏季方案")
            waitFor("Windows 缓存 · 已离线")
            waitFor("原文-夏季方案")
            tap("关闭")
            tap("用这些会话推荐下一步")
            tap("继续 · 中转设计")
            waitFor("原文-中转设计")
            check(findText(uiAutomation.rootInActiveWindow,"同项目 · 报销讨论") == null)
            tap("同项目 · 配对讨论")
            waitFor("原文-配对讨论")
            tap("引用到本地草稿")
            waitFor("已共享方案")
            waitForIdleSync()
            check("证据-b" in draft.get() && "原文-配对讨论" in draft.get()) { "引用的原文与当前会话不一致" }
            tap("继续 · 中转设计")
            tap("这不是当前工作")
            waitFor("继续 · 配对讨论")
            check(findText(uiAutomation.rootInActiveWindow,"继续 · 中转设计") == null)
            runOnMainSync {
                val pairing = PairingViewModel(screen.application, androidx.lifecycle.SavedStateHandle())
                screen.setContent {
                    androidx.compose.material.MaterialTheme(colors = androidx.compose.material.darkColors()) {
                        PairingPanel(pairing, onSignOut = {}, onDecode = {})
                    }
                }
            }
            waitFor("刷新电脑状态")
            waitFor("扫码配对 Windows")
            waitFor("从图片识别配对码")
            val review = PendingQuestion(QuestionKey(owner,"v1"), "评审安排", "评审多久？", "dm-tebb", "windows", choices = listOf("15 分钟", "30 分钟"))
            val received = java.util.concurrent.atomic.AtomicReference("")
            val submitted = java.util.concurrent.CountDownLatch(1)
            runOnMainSync {
                screen.setContent {
                    JournalScreen(ChatUiState(ComposerState(pending=listOf(review)), historySnapshot=saved.history), true, {}) { key, answer ->
                        check(key == review.key)
                        received.set(answer)
                        submitted.countDown()
                    }
                }
            }
            waitFor("早报")
            tap("复核中转设计")
            waitFor("原文-中转设计")
            tap("返回手记")
            capturePage("pending-question")
            tap("15 分钟")
            waitForIdleSync()
            runOnMainSync { screen.setContent { androidx.compose.material.Text("离开手记") } }
            waitFor("离开手记")
            runOnMainSync {
                screen.setContent {
                    JournalScreen(ChatUiState(ComposerState(pending=listOf(review)), historySnapshot=saved.history), true, {}) { key, answer ->
                        check(key == review.key)
                        received.set(answer)
                        submitted.countDown()
                    }
                }
            }
            val enabledDeadline = SystemClock.elapsedRealtime() + 5000
            while (!waitFor("回复原任务").isEnabled && SystemClock.elapsedRealtime() < enabledDeadline) {
                SystemClock.sleep(100)
            }
            check(waitFor("回复原任务").isEnabled) { "选中时长后提交按钮仍未启用" }
            tap("回复原任务")
            waitForIdleSync()
            check(submitted.await(5, java.util.concurrent.TimeUnit.SECONDS) && received.get() == "15 分钟") { "本地阅读器未提交选中的时长" }
            runOnMainSync { screen.setContent { WorkspaceEntry("agent.request", owner, saved.history) {} } }
            tap("选择已共享会话")
            tap("中转设计")
            waitFor("想让伙伴做什么？")
            runOnMainSync { screen.setContent { WorkspaceEntry("note.create", owner, saved.history) {} } }
            waitFor("新增笔记")
            waitFor("正文")
            check(generateSequence(waitFor("保存到电脑")) { it.parent }.any { !it.isEnabled }) { "未配对时不能写入电脑" }
            runOnMainSync { screen.setContent { WorkspaceEntry("calendar.create", owner, saved.history) {} } }
            waitFor("查看最近新增的日程")
            runOnMainSync {
                screen.setContent {
                    val page = androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf("今日") }
                    WorkspaceTheme { MobileWorkspace(page.value, { page.value = it }, ChatUiState(ComposerState()), owner,
                        true, {}, { _, _ -> }, {}, connect={}) }
                }
            }
            tap("更多")
            waitFor("我的电脑")
            waitFor("工作区")
            capturePage("workspace")
            tap("日程")
            waitFor("新增日程")
            capturePage("calendar")
            tap("新增日程")
            waitFor("查看最近新增的日程")
            capturePage("calendar-editor")
            tap("返回日程")
            tap("返回更多")
            tap("笔记")
            tap("新增笔记")
            waitFor("正文")
            tap("返回笔记")
            tap("返回更多")
            tap("知识库")
            tap("让伙伴处理资料")
            waitFor("请先在电脑共享一个会话")
            if (live) {
                val url = java.net.URL("https://8.136.145.17/cloud/v1/device-snapshot?device=" + "0".repeat(32) + "&stream=windows")
                val http = url.openConnection() as javax.net.ssl.HttpsURLConnection
                try {
                    http.connectTimeout = 10000
                    http.readTimeout = 10000
                    http.instanceFollowRedirects = false
                    check(http.responseCode == 401) { "真实 ECS 未拒绝匿名读取" }
                } finally { http.disconnect() }
            }
            report.putString("stream", "PASS 缓存时间、账号隔离、离线旧方案、来源、授权、同项目、排除干扰、引用、纠正\n")
            finish(Activity.RESULT_OK, report)
        } catch (e: Exception) {
            report.putString("stream", "FAIL " + e.toString() + "\n")
            finish(Activity.RESULT_CANCELED, report)
        } finally {
            activity?.let { runOnMainSync { it.finish() } }
        }
    }
}
