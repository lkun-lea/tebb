package dev.tebb.mobile

import android.app.Instrumentation
import android.os.Bundle
import android.os.SystemClock
import android.view.accessibility.AccessibilityNodeInfo

/** Exercise the actual guest workspace in an explicitly isolated test installation. */
internal fun Instrumentation.checkMemoryNavigation(capture: (String) -> Unit) {
    require(targetContext.packageName.endsWith(".memory352") || targetContext.packageName.endsWith(".learning374"))
    fun nodes(): List<AccessibilityNodeInfo> = buildList {
        fun visit(node: AccessibilityNodeInfo?) {
            if (node == null) return
            add(node)
            for (n in 0 until node.childCount) visit(node.getChild(n))
        }
        visit(uiAutomation.rootInActiveWindow)
    }
    fun locate(label: String, scroll: Boolean = false): AccessibilityNodeInfo {
        val end = SystemClock.elapsedRealtime() + 30000
        var tries = 0
        do {
            val all = nodes()
            all.firstOrNull { it.text?.toString() == label || it.contentDescription?.toString() == label }?.let { return it }
            if (scroll && tries++ % 4 == 2) all.firstOrNull { it.isScrollable }?.performAction(AccessibilityNodeInfo.ACTION_SCROLL_FORWARD)
            SystemClock.sleep(200)
        } while (SystemClock.elapsedRealtime() < end)
        error("未找到 $label")
    }
    fun click(label: String, scroll: Boolean = false) {
        var n: AccessibilityNodeInfo? = locate(label, scroll)
        while (n != null) {
            if (n.isClickable && n.performAction(AccessibilityNodeInfo.ACTION_CLICK)) {
                SystemClock.sleep(350)
                return
            }
            n = n.parent
        }
        error("无法点击 $label")
    }
    fun fill(index: Int, text: String) {
        val end = SystemClock.elapsedRealtime() + 30000
        var found: AccessibilityNodeInfo? = null
        while (found == null && SystemClock.elapsedRealtime() < end) {
            found = nodes().filter { it.isEditable }.getOrNull(index)
            if (found == null) SystemClock.sleep(250)
        }
        val field = requireNotNull(found) { "缺少输入框 $index" }
        check(field.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT,
            Bundle().apply { putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text) }))
        SystemClock.sleep(250)
    }
    val legacy = PhoneMemoryStore(targetContext,"")
    legacy.append(DiaryNote("qa-legacy", "2026-11-28", "昨天记录了显存带宽。", 1))
    click("跳过登录")
    click("更多")
    click("记忆",true)
    locate("最近，你最想推进哪件事？")
    capture("memory-empty")
    click("记一件事")
    fill(0,"整理显存读写实验记录")
    click("保存",true)
    click("查看资料依据")
    locate("整理显存读写实验记录")
    capture("memory-about")
    click("日记")
    check(nodes().none { it.text?.toString()=="写一则日记" })
    capture("memory-diary-list")
    click("昨天记录了显存带宽。",true)
    locate("你写下的日记",true)
    capture("memory-diary")
    click("返回日记列表")
    click("关于你")
    click("沟通偏好", true)
    fill(0, "先给依据")
    click("保存", true)
    val reopened = PhoneMemoryStore(targetContext,"")
    check(reopened.notes().map { it.body } == listOf("昨天记录了显存带宽。"))
    check(reopened.facts()[MemoryField.HABIT] == "先给依据")
}
