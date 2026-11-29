# tebb 今日看板

宽屏工作台左侧保留主聊，右侧显示看板；窄窗使用单栏。工作台侧栏的「今日」和原个人资料设置入口使用同一组件。点「个人资料」仍可补充、更正、停用已有记录。「等你决定」读取 Windows 原任务的待答投影，与 Android 待答入口共用会话、运行和问题版本。点桌面卡片回到原会话。手机离线时沿用待答草稿规则。

「今日 → 偏好」分别编辑早间简报和晚间简报。「项目、内容来源与周期」里可以选一个共用的本地项目。时间线按有时间记录的原任务开始和结束排序，点击进入来源会话。早报、晚报可分别关闭，或选择每天、工作日与周末。点「推送时间」后滚动小时和分钟，点勾确认，再保存更改。关闭推送会暂停该时段在今日页的定时简报，重新开启会沿用原来的周期和时间。内容偏好最多 2000 字，可手动输入或点推荐项增删关注词。多个词用空格分开，命中任一词即保留。项目简报取最近 24 小时的事件，待答简报取生成时仍需处理的问题。没有来源时显示空状态。

首次打开后，已启动的 Windows 协作服务按本机时区检查到期简报，查看看板也会补齐当天已到时间的简报。每个账号工作区按日期、早晚时段保存一次。已生成简报保留当时的记录，下一份使用新偏好。PC 关闭时手机可查看此前缓存。Windows 重新上线后按当天情况更新。首版在看板内交付简报。

Windows 的认证 RPC `today_board` 提供当前待答、项目、时间线、简报与偏好。传入带原版本的 `preferences` 可更新设置；过期版本被拒绝。已配对手机只收到显式共享会话对应的简报和时间线行，沿用原设备密文快照及本机缓存。手机上的「今日看板」条目可以定位共享原文。

## 复验待答卡

对应 [#331](https://github.com/lkun-lea/tebb/issues/331)、[#332](https://github.com/lkun-lea/tebb/issues/332)、[#333](https://github.com/lkun-lea/tebb/issues/333)、[#334](https://github.com/lkun-lea/tebb/issues/334)。

使用 Windows 与同账号登录的独立 MuMu 测试包。任务和模型使用隔离夹具，配对、HTTPS、ECS 加密中转、答复与回执使用产品协议。首次配对使用 MuMu 可达的 Windows 地址，随后经 ECS 回复。用新的输出目录及临时二维码文件运行：

```powershell
uv run --locked python scripts/check_today_mumu.py --live --address <Windows地址> --qr "$env:TEMP/tebb-qr.png" --observation <新验收目录>
```

在 MuMu 从图片读取本次二维码，在脚本中核对并输入手机显示的配对确认码。「今日验收：评审需要多少分钟？」出现后，从原任务回复 `45min`。手机应显示「Windows 已接收」，问题卡消失。打开「已共享方案」中的原会话可见一次对应答复。脚本同时核对 Windows 原任务、原文和待答投影，并清理本机临时配对。验收后从测试包移除本次配对，删除传入模拟器的临时二维码。

要同时核对桌面组件，先启动 `pnpm --dir client exec vite --host 127.0.0.1 --port 14793`，在发送前运行下面的浏览器检查。它从同次运行的隔离观察文件提供 RPC 响应，使用产品 React 组件轮询并截图。浏览器启动与替身 RPC 独立于真实手机中转。可用 `UI_PLAYWRIGHT_CORE_PATH` 和 `UI_CHROMIUM_PATH` 指定浏览器依赖。浏览器输出「Windows 已显示原问题」后再从 MuMu 发送。

```powershell
node client/tests/today-mumu.browser.cjs <同一验收目录的绝对路径>
uv run --locked python -m unittest tests.test_today_board tests.test_mobile_status_relay_demo tests.test_local_api.LocalApiTests.test_today_board_preferences_use_authenticated_desktop_rpc
```

Android 原生仪器测试 `PersonalAgentAcceptance` 另用合成快照核对看板、早报、定位原会话和引用草稿；构建与运行方法见 [移动端验收](MOBILE_AGENT_ROADMAP.md)。


本地工作区事务由协作服务管理。普通看板访问读取 SQLite 快照，设置保存和到期简报生成在写事务中重新读取状态并核对版本或时段。上面的 test_today_board 也会用第二个连接占用写锁，验证已生成简报仍然可读。

## 学习挑战与记忆依据（#374）

Windows「今日」在当前账号空间展示一张学习卡。点「学习详情」可切换计划、看路线、提交记录和学习记忆；在主聊提出学习目标即可由 Agent 生成计划、资料和练习。没有学习产物时隐藏学习卡。比较和清单产物也会出现在来源主聊与当前账号的今日页。换会话或外观主题保留学习进度。旧计划的来源会话只用于追溯。日期使用 Windows 的本地日期。

作答和复习由学习服务独立判定。每条记录保存节点、题目、选项、日期、结果、反馈和资料 ID。「学习记忆」允许纠正结果或移除单条记录。新开启的桌面对话按节点选取最近一次有效记录，最多 12 条，可在记忆检查台核查对应来源。纠正及移除影响后续记忆选择；已发送的历史请求保留当时的快照。没有作答记录的计划不产生学习记忆。

配对手机需由 Windows 授予学习权限并明确分享具体计划，随后从手机「今日」进入学习挑战。学习计划的分享和聊天的分享分别管理。手机可看固定资料、作答、复习、改天学。服务端根据设备权限过滤每次读取、写入和重放回执；手机学习提交不会恢复暂停的协作任务。

### 隔离验收

桌面认证 RPC `learning_workspace()` 读取本空间的计划，`learning_action({payload})` 负责创建、作答、暂缓、纠正和移除。写请求带稳定的 operation_id；修改计划还需匹配 plan 与 version。SQLite 在同一事务内保存数据和操作回执。旧的会话分桶在迁移后保留计划、作答标识和重试依据。

在临时账号空间运行以下用例可以核对迁移、重复/并发、计划分享、记忆选择及纠正后的模型请求组装。

```powershell
uv run --locked python -m unittest tests.test_learning tests.test_learning_pairing tests.test_memory_inspector tests.test_today_board
pnpm --dir client exec node --test tests/learning-challenge.test.cjs tests/memory-inspector.test.cjs
```

MuMu 的隔离学习包可使用 `scripts/check_learning_mumu.py --output <截图目录>` 检查原生交互、本地加密中转与实际桌面存储。验收只使用测试包、临时库和回环端点。

### MuMu 学习关卡隔离验收

在仓库根目录、配置 Android SDK/JDK 及单一测试设备后，通过以下 PowerShell 命令生成并安装独立的 `dev.tebb.mobile.learning374` 调试包和仪器包。验收脚本使用随机配对凭据、本机密文转发和临时 SQLite 空间，不需要登录日常账户。

```powershell
.\android\gradlew.bat -p android -I (Resolve-Path scripts/learning-qa.init.gradle).Path :app:assembleDebug :app:assembleDebugAndroidTest
if ($LASTEXITCODE -ne 0) { throw "隔离包构建失败" }
$apkOutput = "android/app/build/outputs/apk"
if ((Get-Content "$apkOutput/debug/output-metadata.json" -Raw | ConvertFrom-Json).applicationId -ne "dev.tebb.mobile.learning374" -or
    (Get-Content "$apkOutput/androidTest/debug/output-metadata.json" -Raw | ConvertFrom-Json).applicationId -ne "dev.tebb.mobile.learning374.test") { throw "请核对隔离 applicationId" }
adb install -r android/app/build/outputs/apk/debug/app-debug.apk
adb install -r android/app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk
uv run --locked python scripts/check_learning_mumu.py --output output/learning-mumu
```

### 手机个人记忆

Android 从「更多 → 记忆」进入「关于你」和「日记」。账号与访客分别使用本机空间。关于你沿用手机已有的近期项目、沟通习惯、生日及画像缓存，修改画像依据后清除旧摘要。生日和日记均留在本机。每篇日记独立保存日期、正文及标识，修改个人资料不会改动旧日记。电脑与手机的陪伴日记当前分别保存。

连接独立测试设备后，可使用上方隔离构建步骤中的 APK 和仪器包，显式选中测试设备执行以下存储回归。仪器以随机测试身份核查旧字段回读、账户隔离、生日校验、重试去重、日期与正文持久化，结束后清理该测试身份。

```powershell
adb -s <测试设备> shell am instrument -w -e memoryHome true dev.tebb.mobile.learning374.test/dev.tebb.mobile.PersonalAgentAcceptance
```

新建的隔离安装还可在真实 MainActivity 上验证交互。以下命令会跳过登录，在该安装的访客空间写入两篇验收日记，并截取「关于你」与「日记」画面。仅用于专门创建的空测试安装。

```powershell
adb -s <测试设备> shell am instrument -w -e memoryUi true -e capturePages true dev.tebb.mobile.learning374.test/dev.tebb.mobile.PersonalAgentAcceptance
```
