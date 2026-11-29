# 主聊生成的今日卡片

桌面调用 `agent_cards_workspace()`，返回 `{cards: [...]}`，按更新时间倒序。每张卡有 `id`、`conversation`、`run`、`revision`、ISO 8601 UTC `updated_at`、`kind`、`title`、`summary` 和 `items`。条目包含稳定的 `id`、`label`、`detail` 和 `basis`。已读网页依据另含 `source_url`。学习路线的 `plan_id` 指向原学习与作答接口。清单引用运行中的具体步骤时，条目另有 `step_number` 和运行回执的 `status`。工具返回表示该次调用结束，业务完成仍由对应业务回执确定。

工作任务通过 `agent_cards_list` 定位当前会话的产物，通过 `agent_card_save` 建立或按卡号与版本更新。服务端从真实运行和当前执行任务核对会话、账号存储、资料及操作。卡片内容和操作记录在同一事务保存。学习定义与卡片同时提交；保留已作答或延期节点，继续复用学习记忆的原始证据。手机加密同步的 `agent_cards` 列表只包含已共享会话的比较与清单。学习资料沿用独立的逐计划授权。
