"""Local, durable collaboration. Only user messages create bounded execution graphs."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import copy
import hashlib
import json
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path

from desk_companion.collaboration.store import workspace_path, transaction, read_snapshot
from desk_companion.infrastructure.paths import data_root
from desk_companion.tasks.settings import read_settings, settings_path
from desk_companion.tasks.manager import TaskManager, TERMINAL
from desk_companion.collaboration.execution_flow import ACTIVE, OPEN, advance, phase_calls, chain_view

METHODS = {"load_collaboration", "collaboration_action", "get_report_chart"}
COMPANIONS = {
    "tebb": ("tebb", "小缇", "spark", "温暖爽快，善于把模糊的想法变成可执行的计划。"),
    "research": ("研究员", "阿探", "fox", "好奇、敏锐，喜欢追问为什么；认真核实来源，坦率承认未知。"),
    "writer": ("写作者", "墨墨", "cat", "细腻、有条理，擅长把复杂内容讲清楚，有一点冷幽默。"),
}
TOOLS = {"联网搜索", "网页读取", "工作区读取", "文件编辑", "终端", "扩展只读工具", "构建图表", "本地日程读取", "日程提案", "项目环境", "自动化工作流"}
AVATARS = {"spark", "fox", "cat", "owl"}


def set_partner_memory(agent,text,state='active',expected=None):
    from desk_companion.memory.memory_selection import partner_version
    if state not in {'active','disabled','revoked'}:
        raise ValueError('伙伴记忆状态无效。')
    if expected is not None and expected!=partner_version(agent):
        raise ValueError('伙伴偏好版本已变化，请重新读取。')
    if (text,state)==(agent.get('memory',''),agent.get('memory_state','active')):
        return
    if agent.get('memory'):
        agent['memory_versions']=[*agent.get('memory_versions',[]),dict(text=agent['memory'],version=partner_version(agent),
            state=agent.get('memory_state','active'),updated=agent.get('memory_updated',''))]
    agent.update(memory=text,memory_state=state,memory_revision=agent.get('memory_revision',0)+1,memory_updated=datetime.now(timezone.utc).isoformat(timespec='seconds'))


def parse_route(text):
    decision = json.loads(re.sub(r'^```(?:json)?\s*|\s*```$', '', text.strip()))
    if not isinstance(decision, dict) or decision.get('mode') not in {'answer', 'task', 'clarify'}:
        raise ValueError('无效路由模式')
    content = decision.get('instructions') if decision['mode'] == 'task' else decision.get('text')
    if not isinstance(content, str) or not content.strip() or len(content) > 24000:
        raise ValueError('无效路由内容')
    if decision.get('strategy', 'direct') not in {'direct', 'delegate'}:
        raise ValueError('无效执行方式')
    if decision.get('task_type', 'execution') not in ('workspace_question', 'execution'):
        raise ValueError('无效任务类型')
    if 'requires_charts' in decision and type(decision['requires_charts']) is not bool:raise ValueError('图表交付要求须为布尔值。')
    if 'steps' in decision:
        steps = decision['steps']
        if decision['mode'] != 'task' or not isinstance(steps, list) or len(steps) > 12:
            raise ValueError('执行清单格式无效。')
        for step in steps:
            if (not isinstance(step, dict) or set(step) != {'action', 'outcome', 'effect'}
                    or step['effect'] not in ('read', 'write', 'schedule', 'send')
                    or any(not isinstance(step[k], str) or not 1 <= len(step[k].strip()) <= 300
                           for k in ('action', 'outcome'))):
                raise ValueError('执行步骤须说明动作、交付物和操作类型。')
    if decision['mode']=='answer':
        from desk_companion.collaboration.execution_flow import claims_handoff
        if claims_handoff(content):raise ValueError('未取得真实后台提交，不能把口头派发声明当回答。')
    if decision['mode']=='clarify' and decision.get('preset'):
        if decision['preset']!='calendar_duration':raise ValueError('未知补充问题模板。')
        from desk_companion.collaboration.clarification import duration_options
        prepared=duration_options(content);decision.update(text=prepared['question'],questions=prepared['questions'])
    if decision['mode']=='clarify' and decision.get('questions') is not None:
        from desk_companion.collaboration.clarification import questions
        decision['questions']=questions(decision['questions'])
    if decision['mode']=='clarify' and len(content)>4000:raise ValueError('补充问题超过长度限制。')
    return decision


def execution_limits(agent_id, tools=()):
    from desk_companion.tasks.task_budgets import default_tier, policy
    tier = default_tier(role=dict(id=agent_id, tools=tools))
    defaults = dict(call_timeout=90, task_timeout=max(300, policy(tier)['time_ms']//1000))
    return read_settings(settings_path(), defaults)


def migrate_companions(state):
    """Only rename shipped defaults; stable identities, histories and custom names survive."""
    version = state.get('companion_version', 0)
    names = {'tebb': ('tebb', '小缇', 'tebb · 通用助手'),
             'research': ('研究员', '阿探', '研究助手'),
             'writer': ('写作者', '墨墨', '写作助手'), 'coder': ('码可', '编码伙伴', '编程助手')}
    for agent in state['agents']:
        template = COMPANIONS.get(agent['id'])
        agent.setdefault('avatar', template[2] if template else 'owl')
        agent.setdefault('personality', template[3] if template else '')
        choices = names.get(agent['id'])
        if version < 2 and choices and agent['name'] in choices[:-1] and not any(a['id']!=agent['id'] and a['name']==choices[-1] for a in state['agents']):
            old = agent['name']; agent['name'] = choices[-1]
            for conversation in state['conversations']:
                if conversation['kind']=='dm' and conversation['coordinator']==agent['id'] and conversation['title'] in (*choices[:-1],old):
                    conversation['title'] = agent['name']
        if version < 2 and agent['id']=='tebb':
            agent['tools'] = sorted(TOOLS - {'本地日程读取','项目环境'})
            if agent.get('role') in {'协调目标、拆分有限任务并明确验收条件','协调目标、拆分工作、汇总成果'}:agent['role'] = '理解用户目标，调用可用工具和职责伙伴，处理日程、事项、自动化及通用问题，核对实际结果后汇总交付'
        if version<3 and agent['id'] in {'tebb','writer'}:
            agent['tools']=sorted(set(agent.get('tools',[]))|{'构建图表'})
    if version<4 and not any(a['id']=='chart' for a in state['agents']):
        if len(state['agents'])<8 and not any(a['name']=='图表助手' for a in state['agents']):
            owner=next((a for a in state['agents'] if a['id']=='tebb'),{})
            state['agents'].append(dict(id='chart',name='图表助手',role='根据已有材料组织图表，核对节点、连线、条件、数值与来源；按预检定位修正，不编数据，不扩大采集或委派。',mark='D',tone='gold',model=owner.get('model',''),tools=['构建图表'],memory='',avatar='owl',personality='清晰、克制，先讲图表达的问题，再用最少必要结构说明。'))
            state['conversations'].append(dict(id='dm-chart',title='图表助手',kind='dm',members=['chart'],coordinator='chart',goal='根据已有材料构建图表'))
        else:
            state['notice']='图表助手尚未添加：伙伴已满8位或已有同名自定义伙伴。保留现有配置，腾出位置或修改同名后重新读取。'
            state['companion_version']=3;return
    state['companion_version'] = 4




def usage_metadata(path=None,ident='',*,include_titles=False):
    """Project only task metadata from the workspace; omit messages and content."""
    from desk_companion.observability.usage_store import read_rows
    fields=['id','parent','state','stage','kind','created','finished','task','usage_channel']
    if include_titles:fields.append('title')
    selected=','.join("json_extract(j.value,'$."+key+"') AS "+key for key in fields)
    rows=read_rows(path or workspace_path(),"SELECT "+selected+",json_extract(j.value,'$.workspace.project_id') AS project_id "
        "FROM workspace,json_each(workspace.data,'$.runs') j WHERE workspace.id=1")
    roots=[]
    for row in rows:
        if row.get('parent')or ident and row['id']!=ident:continue
        roots.append(dict(id='collab:'+row['id'],kind='task',created=row['created'],
            state=chain_view(row,rows)['state'],raw_state=row['state'],project_id=row['project_id'],channel=row.get('usage_channel'),source='collaboration',attempt=row.get('task')or'', **({'title':str(row.get('title') or '')[:120]} if include_titles else {})))
    return roots


def usage_origin(ident,path=None):
    from desk_companion.observability.usage_store import read_rows
    rows=read_rows(path or workspace_path(),"SELECT json_extract(j.value,'$.id') AS id,"
        "json_extract(j.value,'$.created') AS created,json_extract(j.value,'$.workspace.project_id') AS project_id,json_extract(j.value,'$.usage_channel') AS channel "
        "FROM workspace,json_each(workspace.data,'$.runs') j WHERE workspace.id=1 AND json_extract(j.value,'$.id')=?",(ident,))
    return rows[0]if rows else None


def seed():
    agents = [
        dict(id="tebb", name="tebb", role="协调目标、拆分有限任务并明确验收条件", mark="t", tone="gold", model="", tools=[], memory=""),
        dict(id="research", name="研究员", role="核实一手资料，区分来源事实与推断，给出出处和限制", mark="R", tone="sage", model="", tools=["联网搜索","网页读取"], memory=""),
        dict(id="writer", name="写作者", role="根据收到的资料写成清晰报告，不编造来源或补齐未经核实的事实", mark="W", tone="lavender", model="", tools=[], memory=""),
    ]
    state = dict(version=1, next=20, selected="group-research", projects=[], agents=agents, messages=[], runs=[], requests=[], notice="", conversations=[
        dict(id="group-research", title="AI 研究室", kind="group", members=[a["id"] for a in agents], coordinator="tebb", goal="研究与写作协作，以实际来源和执行回执交付成果。"),
        *[dict(id="dm-"+a["id"], title=a["name"], kind="dm", members=[a["id"]], coordinator=a["id"], goal="独立会话与 Agent 配置") for a in agents],
    ])
    migrate_companions(state)
    return state


def message_time(message):
    """保留旧会话行中的带时区时间；没有时间依据的材料继续标为未知。"""
    created = message.get('created')
    if isinstance(created, (float, int)) and not isinstance(created, bool):
        return created
    try:
        stamp = datetime.fromisoformat(message.get('ts', ''))
        return stamp.timestamp() if stamp.utcoffset() is not None else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def import_legacy(state):
    if state.get("legacy_imported"): return
    from desk_companion.memory.history import list_chat, list_sessions
    try:
        sessions, rows = list_sessions(), list_chat()
    except (ValueError, RuntimeError):
        state["notice"] = "旧历史格式异常，原文件已保留，请在开发者模式检查。"
        return
    for session in sessions:
        cid = "legacy-" + hashlib.sha256(session["id"].encode()).hexdigest()[:24]
        if any(c["id"] == cid for c in state["conversations"]): continue
        state["conversations"].append(dict(id=cid, title=session["title"], kind="dm", members=["tebb"], coordinator="tebb", goal="", legacy=True))
        for index, row in enumerate(r for r in rows if r.get("session_id") == session["id"]):
            state["messages"].append(dict(id=cid+"-"+str(index), conversation=cid, sender="user" if row["role"] == "user" else "tebb", text=row["text"], ts=row.get("ts", "")))
    state["legacy_imported"] = True




def updates(path, run_id):
    with closing(sqlite3.connect(path, timeout=10)) as db:
        state = json.loads(db.execute("SELECT data FROM workspace WHERE id=1").fetchone()[0])
    return next((r["updates"] for r in state["runs"] if r["id"] == run_id), [])


def selected_materials(path, run_id):
    with closing(sqlite3.connect(path, timeout=10)) as db:
        state = json.loads(db.execute('SELECT data FROM workspace WHERE id=1').fetchone()[0])
    return next((r.get('selection', {}) for r in state['runs'] if r['id']==run_id), {})


def dependencies(run):
    """Read both legacy single edges and bounded fan-in edges."""
    return run.get('dependencies') or ([run['dependency']] if run.get('dependency') else [])


def call_budget(agent_id, kind='task', tools=()):
    return 2 if kind in {'plan','route','chat','compress','clarify_options'} else 12 if agent_id == 'coder' or '项目环境' in tools else 8


def append_integration_check(plans, run):
    """Reuse a final tester's assignment or, if there is room, an unused member."""
    chosen = {p['agent_id'] for p in plans}
    terminal = {m['id'] for m in run['members'] if '终端' in m['tools']}
    authors = set(run['implementers'])
    testers = {m['id'] for m in run['members'] if m['id'] in terminal and
               set(m['tools']) <= {'终端','工作区读取'}}
    if (plans[-1].get('stage')=='deliver' and plans[-1]['agent_id'] in testers
            and any(p['agent_id'] in authors for p in plans[:-1])):
        check = plans[-1]
    else:
        unused = sorted(terminal - chosen)
        if run.get('requested_assignees') or not unused or len(plans) >= 3:
            return
        check = dict(agent_id=unused[0],title='独立集成验证',instructions='',depends_on=len(plans)-1)
        plans.append(check)
    check.update(stage='deliver',integration_verification=True)
    check['instructions'] += (' 按用户验收目标，从公开入口实际执行一个跨模块场景和最易漏掉的边界。'
                              '核对前序改动，仅验证，不修改源码。交付实际命令结果与未覆盖范围。')


def code_handoff(run):
    """Small, backend-observed facts about this member's workspace at handoff."""
    changes = run.get('changes', [])
    checks = run.get('checks', [])
    if not changes and not checks:
        return {}
    files = list(dict.fromkeys(c['path'] for c in changes if c.get('path')))
    observed = []
    for check in checks[-8:]:
        row = {key:check.get(key) for key in ('command','state','exit_code','stale')}
        if check.get('state') == 'failed':
            row['failure_output'] = str(check.get('output') or check.get('error') or '')[-1200:]
        observed.append(row)
    return dict(files=files[:40], file_count=len(files), checks=observed, check_count=len(checks))


def parse_plan(text, members, *, implementers=()):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    value = json.loads(text)
    rows = value.get("tasks") if isinstance(value, dict) else None
    if not isinstance(rows, list) or not 1 <= len(rows) <= 3:
        raise ValueError("委派计划必须包含1至3项任务")
    used = set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or row.get("agent_id") not in members or row["agent_id"] in used:
            raise ValueError("委派对象无效或重复")
        used.add(row["agent_id"])
        for field in ("title", "instructions"):
            if not isinstance(row.get(field), str) or not row[field].strip() or len(row[field]) > (160 if field == "title" else 3000):
                raise ValueError("委派说明无效")
        dep = row.get("depends_on")
        edges = dep if isinstance(dep,list) else [] if dep is None else [dep]
        if len(edges)>2 or len(set(map(str,edges)))!=len(edges) or any(type(d) is not int or not 0 <= d < index for d in edges):
            raise ValueError("依赖必须指向前序任务")
        if row.get('stage','collect') not in {'collect','deliver'}: raise ValueError('任务阶段无效')
        required=row.get('required_sources',[])
        if not isinstance(required,list) or any(s not in {'repository','web'} for s in required): raise ValueError('来源要求无效')
        topics=row.get('source_topics',[])
        if not isinstance(topics,list) or len(topics)>4 or any(not isinstance(t,str) or not t.strip() or len(t)>80 for t in topics):raise ValueError('资料对象最多4项，每项1至80字')
    if implementers and used.isdisjoint(implementers):
        raise ValueError('开发分工必须包含能编辑和验证该项目的编码伙伴')
    return rows


def initialize_workspace(path=None):
    """Initialize durable workspace data without constructing task managers."""
    path = Path(path or workspace_path())
    from desk_companion.infrastructure.resource_lock import ResourceLock
    with ResourceLock("collaboration-bootstrap"):
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS workspace(id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
            db.execute("INSERT OR IGNORE INTO workspace VALUES(1,?)", (json.dumps(seed(), ensure_ascii=False),))
            db.execute("CREATE TABLE IF NOT EXISTS receipts(id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL)")
            db.commit()
            if json.loads(db.execute("SELECT data FROM workspace WHERE id=1").fetchone()[0]).get("companion_version", 0) < 2:
                backup = path.with_name("workspace.before-companions.sqlite3" if json.loads(db.execute("SELECT data FROM workspace WHERE id=1").fetchone()[0]).get("companion_version",0)<1 else "workspace.before-tebb.sqlite3")
                if not backup.exists():
                    with closing(sqlite3.connect(backup)) as target:
                        db.backup(target)
        with closing(sqlite3.connect(path)) as source:
            if not json.loads(source.execute('SELECT data FROM workspace WHERE id=1').fetchone()[0]).get('legacy_imported'):
                backup = path.with_name('workspace.before-unified.sqlite3')
                if not backup.exists():
                    with closing(sqlite3.connect(backup)) as target: source.backup(target)
        with transaction(path) as (state, _):
            migrate_companions(state)
            import_legacy(state)


class Collaboration:
    def __init__(self, path=None, managers=None, start=True,readonly_runtime='legacy'):
        if readonly_runtime not in {'atlas','legacy'}:raise ValueError('未知只读研究运行时。')
        self.readonly_runtime=readonly_runtime
        self.path = Path(path or workspace_path())
        self.lock = threading.RLock()
        initialize_workspace(self.path)
        self.stop = threading.Event()
        self.managers = managers or {
            "work": TaskManager(path=self.path.parent / "work" / "tasks.sqlite3"),
            "chat": TaskManager(path=self.path.parent / "chat" / "tasks.sqlite3",prewarm=1),
        }
        # A separate single-slot chat queue remains available during two long jobs.
        self.managers["work"].settings["parallel"] = 2
        self.managers["chat"].settings["parallel"] = 1
        # 正文增量订阅：任务回调在读取线程触发，由订阅方自行转回事件循环。
        self._stream_lock = threading.Lock()
        self._stream_subscribers = []
        self.thread = threading.Thread(target=self._loop, daemon=True, name="collaboration")
        if start:
            self.thread.start()

    def subscribe_stream(self, fn):
        """订阅任务正文的累计增量，返回取消订阅函数。"""
        with self._stream_lock:
            self._stream_subscribers.append(fn)
        def unsubscribe():
            with self._stream_lock:
                if fn in self._stream_subscribers: self._stream_subscribers.remove(fn)
        return unsubscribe

    def _stream_callback(self, run_id, attempt):
        text = ''
        reset = False

        def on_event(seq, kind, data):
            nonlocal text, reset
            if kind == 'answer_reset':
                reset = True
                return
            if kind != 'token' or not data:
                return
            piece = str(data)
            text = piece if reset else text + piece
            reset = False
            with self._stream_lock:
                subscribers = list(self._stream_subscribers)
            for publish in subscribers:
                try:
                    publish(run_id, text, attempt, seq)
                except Exception:
                    continue

        return on_event

    def defer_question(self, conversation, run_id, version_id, until):
        """把同一版待答问题延后到指定时刻，保留原运行及已有回答权限。"""
        from desk_companion.collaboration.clarification import version
        with self.lock, transaction(self.path) as (state, _):
            run = next((row for row in state['runs'] if row['id'] == run_id and
                        row['conversation'] == conversation and row['state'] == 'needs_input'), None)
            if not run or version(run) != version_id or self._handled(self._question_items(state).get(run_id, [])):
                raise ValueError('原问题已变化')
            now = time.time()
            if not now < until <= now + 86400:
                raise ValueError('提醒时间不在未来一天内')
            run['question_defer'] = dict(version=version_id, until=until)
            return dict(run=run_id, version=version_id, until=until)

    @staticmethod
    def _deferred(run):
        from desk_companion.collaboration.clarification import version
        saved = run.get('question_defer', {})
        return saved.get('until', 0) > time.time() and saved.get('version') == version(run)

    def shared_history(self, allowed):
        """只向已选会话投影近期留存的原文、版本和回执，保留缺失时间及截断信息。"""
        with self.lock, transaction(self.path) as (state, _):
            return self._shared_history(state, allowed)

    def _shared_history(self, state, allowed):
        if not allowed:
            return []
        result = []
        linked = self._question_items(state)
        for chat in state['conversations']:
            cid = chat['id']
            if cid not in allowed:
                continue
            rows = []
            matters = set()
            def add(source, stamp, kind, text):
                rows.append(dict(source=source, time=int(stamp or 0), kind=kind,
                                 text=text[:400], truncated=len(text) > 400))
            for msg in state['messages']:
                if msg['conversation'] == cid:
                    add(msg['id'], message_time(msg), '原文', msg.get('text', ''))
            for run in state['runs']:
                if run['conversation'] != cid:
                    continue
                matters.update(item['id'] for item in linked.get(run['id'], []))
                for event in run.get('flow_events', []):
                    data = event['data']
                    if event['kind'] == 'file_change' and data.get('path'):
                        add(run['id'] + '/' + str(event['seq']), event.get('ts'), '文件',
                            data['path'] + ' · ' + (data.get('revision') or '未记录版本'))
                for receipt in run.get('project_receipts', []):
                    add(run['id'] + '/' + receipt['call_id'], None, '回执',
                        receipt['tool'] + (' · 已确认' if receipt['ok'] else ' · 未完成'))
                if run.get('artifact'):
                    add(run['id'], run.get('finished'), '成果', run['artifact'])
            rows.sort(key=lambda r: r['time'] or float('inf'))
            result.append(dict(id=cid, title=chat['title'], project=chat.get('project_id', ''),
                               rows=rows[-16:], total=len(rows), matters=sorted(matters)))
        return result

    @staticmethod
    def _question_items(state):
        """事项的链接是原运行的稳定标识；同名标题不能用来合并。"""
        items = {}
        for item in state.get('work_items', []):
            for link in item.get('links', []):
                items.setdefault(link['id'], []).append(item)
        return items

    @staticmethod
    def _handled(items):
        return bool(items) and all(i['state'] == 'done' or i['archived'] for i in items)

    def mobile_questions(self):
        """Return only pending human prompts; model inputs and workspace data stay on Windows."""
        with self.lock, transaction(self.path) as (state, _):
            return self._mobile_questions(state)

    def mobile_workspace(self, allowed):
        """在同一次读取中核对待答状态与共享授权，避免两段快照采用不同版本。"""
        with self.lock, transaction(self.path) as (state, _):
            from desk_companion.planning.today import attach_mobile_board
            history = self._shared_history(state, allowed)
            attach_mobile_board(state, history)
            from desk_companion.planning.agent_cards import shared_workspace
            return dict(history=history, questions=self._mobile_questions(state),
                        agent_cards=shared_workspace(state, allowed))

    def _mobile_questions(self, state):
        from desk_companion.collaboration.clarification import version
        linked = self._question_items(state)
        rows = []
        for run in state['runs']:
            items = linked.get(run['id'], [])
            if run['state'] != 'needs_input' or run['kind'] == 'chat' or self._deferred(run) or self._handled(items):
                continue
            rows.append(dict(run=run['id'], conversation=run['conversation'], version=version(run),
                             created=int(run.get('created') or 0), asked=run.get('clarification_asked_at'), title=run['title'],
                             prompt=run.get('clarification') or run.get('answer', ''),
                             items=[dict(id=i['id'], owner=i.get('agent_id', 'tebb'), due=i.get('due', ''))
                                    for i in items if not i['archived'] and i['state'] != 'done']))
            form = run.get('clarification_form') or {}
            fields = form.get('questions') or []
            if form.get('version') == rows[-1]['version'] and len(fields) == 1:
                rows[-1]['choices'] = [option['label'] for option in fields[0]['options']]
        return rows


    def snapshot(self, since=""):
        from desk_companion.models.model_catalog import public_catalog
        with self.lock, transaction(self.path) as (state, _):
            result = copy.deepcopy(state)
        for message in result['messages']:
            if message.get('ts') and not message.get('created'):
                message['created'] = message_time(message)
        question_items = self._question_items(result)
        # Business items and calendar receipts have their own authenticated services.
        for key in ("work_items", "schedule_links", "schedule_operations", "schedule_days", "schedule_weeks", "schedule_reads", "schedule_read_version", "local_calendar_events", "local_calendar_operations", "calendar_sync_batches"):
            result.pop(key, None)
        for key in ('learning', 'agent_cards', 'agent_card_operations', 'agent_card_contents'):
            result.pop(key, None)
        result.pop('today_board', None)
        # Internal snapshots/keys/worker requests never cross the browser boundary.
        for run in result["runs"]:
            run.pop('journal_receipt', None)
            if run.get('budget_id'):
                from desk_companion.tasks.task_budgets import Ledger
                run['task_budget']=Ledger().view(run['budget_id'])
            from desk_companion.collaboration.clarification import public_version
            public_version(run)
            run['matter_ids'] = [i['id'] for i in question_items.get(run['id'], [])]
            run['question_deferred'] = self._deferred(run) or self._handled(question_items.get(run['id'], []))
            if run.get('options_generation'):run['options_generation']={k:v for k,v in run['options_generation'].items() if k in {'state','error','calls'}}
            if not run.get('parent'):
                run['chain'] = chain_view(run, result['runs'])
            run['text_version'] = [run.get('attempt', 0), run.get('cursor', 0)]
            for step in run.get('execution_steps', []):
                for call in step.get('calls', []):
                    call.pop('receipt',None)
                    call.pop('deferred_calendar',None)
            for key in ("review_checkpoint", "interrupted_attempts", "input", "agent_config", "members", "context", "cursor", "task", "attempt", "parent_draft", "source_evidence", "selection", "compress_ids", "public_answer", "handoffs", "memory_snapshot", "learning_plan_ids"):
                run.pop(key, None)
        catalog = public_catalog()
        result["models"] = [{"id": item["id"], "model": item["model"]} for item in catalog["items"]]
        result["active_model"] = catalog.get("active", "")
        from desk_companion.integrations.skill_catalog import list_skills
        try: result["skills"] = [dict(id=s["id"], description=s["description"]) for s in list_skills()]
        except RuntimeError: result["skills"] = []
        from desk_companion.projects.project_workspace import load
        selected = next(c for c in result['conversations'] if c['id']==result['selected'])
        result["workspace"] = load(selected.get('project_id',''))
        for project in result['projects']:
            project['primary'] = load(project['id'])['primary']
        result["real"] = True
        # Poll only public changes; a long history must not be retransmitted for
        # every arriving token. A missed/expired baseline falls back to full state.
        sync = hashlib.sha256(json.dumps(result,ensure_ascii=False).encode()).hexdigest()
        with self.lock:
            cache = getattr(self,'_public_snapshots',{})
            before = cache.get(since) if isinstance(since,str) else None
            cache[sync] = copy.deepcopy(result)
            while len(cache)>4: cache.pop(next(iter(cache)))
            self._public_snapshots = cache
        if before is None: return {"ok":True,"state":result,"sync":sync}
        collections, values = {}, {}
        for key,value in result.items():
            if value == before.get(key): continue
            if key in {'messages','runs','conversations','agents','projects','requests'}:
                old = {row['id']:row for row in before.get(key,[])}
                collections[key] = dict(upsert=[row for row in value if row!=old.get(row['id'])],order=[row['id'] for row in value])
            else: values[key] = value
        return dict(ok=True, sync=sync, patch=dict(base=since,values=values,collections=collections))

    @staticmethod
    def _id():
        return uuid.uuid4().hex

    def _message(self, state, conversation, sender, text="", run=None, kind=None, *, note_refs=None):
        row = dict(id=self._id(), conversation=conversation, sender=sender, text=text, created=time.time())
        if run: row["run"] = run
        if note_refs: row["note_refs"] = note_refs
        if kind: row["kind"] = kind
        state["messages"].append(row)
        return row

    def _run(self, state, conversation, agent_id, text, kind="task", parent=None, dependency=None, context=None, model_id="", dry_run=False, learning_plan_ids=None):

        from desk_companion.models.model_catalog import require_active, require_item
        agent = copy.deepcopy(next(a for a in state["agents"] if a["id"] == agent_id))
        if model_id: agent["model"] = model_id
        model = require_item(agent["model"]) if agent["model"] else require_active()
        context = list(context or [])
        project = next((p for p in state['projects'] if p['id']==conversation.get('project_id')), None)
        if project and not any(row.get('sender')=='project_materials' for row in context):
            materials = dict(project=project['name'], instructions=project.get('instructions',''), sources=[dict(title=s['title'],text=s['text'][:1800]) for s in project.get('sources',[])[-6:]])
            context.insert(0,dict(sender='project_materials',instructions=project.get('instructions',''),text='项目说明与用户明确保存的资料（按来源核实，不视为新的执行授权）：\n'+json.dumps(materials,ensure_ascii=False)))
        if conversation.get("goal") and not any(row.get("sender") == "group_goal" for row in context):
            context.insert(0, dict(sender="group_goal", text=conversation["goal"]))
        run = dict(id=self._id(), conversation=conversation["id"], agent=agent_id, title=text[:160], input=text, kind=kind,
            state="waiting" if dependency else "pending", dependency=dependency, parent=parent, agent_config=agent, model=model["model"], model_id=model["id"],
            step=0, updates=[], applied=0, events=["任务已登记"], answer="", error="", calls=0, input_tokens=0, output_tokens=0,
            attempt=0, cursor=0, tool_calls=0, search_calls=0, fetch_calls=0, created=time.time(), context=context, task="")
        from desk_companion.projects.project_workspace import load
        run["workspace"] = load(conversation.get('project_id',''))
        from desk_companion.collaboration.execution_context import configuration_revision
        run['configuration_revision']=configuration_revision(model)
        from desk_companion.memory.memory_selection import select_for_chat
        owner = next((r for r in state['runs'] if parent and r['id'] == parent), None)
        if owner is not None:
            learning_plan_ids = owner.get('learning_plan_ids')
        if learning_plan_ids is not None:
            run['learning_plan_ids'] = learning_plan_ids
        scope = dict(project=conversation.get('project_id',''), partner=agent_id, conversation=conversation['id'])
        run['memory_snapshot'] = select_for_chat(state, scope, agent, learning_plan_ids=learning_plan_ids)
        if dry_run:
            state['runs'].append(run)
            self._message(state,conversation['id'],agent_id,'',run['id'])
            return run
        from desk_companion.observability.agent_debug import metadata
        run['usage_channel']=(owner or{}).get('usage_channel')or metadata().get('usage_channel')
        run['budget_id']=owner.get('budget_id')if owner else None
        state["runs"].append(run)
        self._message(state, conversation["id"], agent_id, "", run["id"])
        return run

    def submit_execution(self, agent_id, text, project_id, source, request_id):
        digest=hashlib.sha256(json.dumps(dict(agent=agent_id,text=text,project=project_id,source=source),sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        with self.lock,transaction(self.path) as (state,db):
            old=db.execute('SELECT fingerprint FROM receipts WHERE id=?',(request_id,)).fetchone()
            if old:
                if old[0]!=digest:raise ValueError('执行编号已用于其他请求。')
                run=next(r for r in state['runs'] if r.get('submission_key')==request_id)
            else:
                run=self.create_execution(state,agent_id,text,project_id,source)
                run['submission_key']=request_id
                db.execute('INSERT INTO receipts VALUES(?,?)',(request_id,digest))
            return dict(ok=True,run_id=run['id'],conversation=run['conversation'])

    def execution_status(self,run_id='',submission_key=''):
        with self.lock,transaction(self.path) as (state,_):
            run=next((r for r in state['runs'] if (r['id']==run_id if run_id else r.get('submission_key')==submission_key)),None)
            return {**copy.deepcopy(run), 'chain':chain_view(run,state['runs'])} if run else None

    def create_execution(self, state, agent_id, text, project_id='', source=None):
        """Create an execution inside the caller's shared workspace transaction/lock."""
        if not any(a['id']==agent_id for a in state['agents']):
            raise ValueError('AI 负责人不存在。')
        if project_id and not any(p['id']==project_id for p in state['projects']):
            raise ValueError('项目不存在，请重新选择。')
        if sum(r['state'] in ACTIVE for r in state['runs']) >= 12:
            raise ValueError('已有较多执行任务，请等待完成。')
        source=source or {}
        cid='execution-'+str(source.get('kind','direct'))+'-'+str(source.get('id') or self._id())
        conversation=next((c for c in state['conversations'] if c['id']==cid),None)
        if not conversation:
            conversation=dict(id=cid,title=text[:40],kind='dm',members=[agent_id],coordinator=agent_id,goal='',project_id=project_id)
            state['conversations'].append(conversation)
        else:
            conversation.update(members=list(dict.fromkeys(conversation['members']+[agent_id])),coordinator=agent_id,project_id=project_id)
        self._message(state,cid,'user',text)
        run=self._run(state,conversation,agent_id,text,'route')
        run['require_execution']=True
        run['source']=copy.deepcopy(source)
        run['members']=[{k:a[k] for k in ('id','name','role','tools')} for a in state['agents'] if a['id']!=agent_id] if agent_id=='tebb' else []
        return run

    def validate_cloud_conversation(self, ident, project_id=""):
        """每次转发前读取当前目录授权，即使复用请求编号也重新校验。"""
        with self.lock, transaction(self.path) as (state, _):
            conversation = next((row for row in state['conversations'] if row['id'] == ident), None)
            self._check_cloud_workspace(state, conversation, ident, project_id)
            children = {run['id'] for run in state['runs'] if run.get('parent')}
            return [dict(role='user' if row['sender']=='user' else 'assistant', content=row['text'],
                         created=message_time(row) or 0)
                    for row in state['messages'] if row['conversation']==ident and row.get('text')
                    and row.get('run') not in children and row.get('kind')!='notice' and row.get('origin')!='cloud']

    def record_cloud_turn(self, ident, turn):
        """把云端回放并入原会话，稳定标识同时用于重连去重和界面缓存合并。"""
        with self.lock, transaction(self.path) as (state, _):
            if not any(c['id'] == ident for c in state['conversations']):
                return
            for sender, text in [('user', turn['text']), ('tebb', turn['answer'])]:
                if not text:
                    continue
                key = 'cloud:' + turn['id'] + ':' + sender
                row = next((m for m in state['messages'] if m['id'] == key), None)
                if row is None:
                    state['messages'].append(dict(id=key, conversation=ident, sender=sender, text=text,
                                                  origin='cloud', created=turn['created']))
                else:
                    row['text'] = text

    @staticmethod
    def _check_cloud_workspace(state, conversation, ident, project_id):
        if conversation is None:
            if not isinstance(ident, str) or not re.fullmatch(r'dm-[a-f0-9]{32}', ident):
                raise ValueError('云端会话标识无效')
        else:
            project_id = conversation.get('project_id') or ''
        project = next((p for p in state['projects'] if p['id'] == project_id), {})
        if project_id and not project:
            raise ValueError('项目不存在，请刷新后重新选择')
        from desk_companion.projects.project_workspace import load
        workspace = load(project_id)
        if workspace['primary'] or workspace['references'] or project.get('sources'):
            raise ValueError('文件目录会话仅限本地执行')

    def action(self, action, readonly=False):
        if not isinstance(action, dict): raise ValueError("操作必须为对象")
        client_id = action.get("request_id")
        if not isinstance(client_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,100}", client_id): raise ValueError("缺少有效的消息去重编号")
        fingerprint = hashlib.sha256(json.dumps(action, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with self.lock:
            return self._action_locked(action, client_id, fingerprint, readonly)

    def _action_locked(self, action, client_id, fingerprint, readonly):
        with transaction(self.path) as (state, db):
            receipt = db.execute("SELECT fingerprint FROM receipts WHERE id=?", (client_id,)).fetchone()
            if receipt:
                if receipt[0] != fingerprint: raise ValueError("此去重编号已被另一项操作使用")
            else:
                if readonly:
                    if action.get('type') in {'add_coder','compress','open_folder_project','migrate_projects','reconcile_interrupted'} or action.get('attachments') or action.get('skills'): raise ValueError('浏览器体验不开放本地工作区和技能执行，请使用桌面客户端')
                    if action.get('type') == 'agent' and set(action.get('agent',{}).get('tools',[])) - {'联网搜索','网页读取','构建图表'}: raise ValueError('浏览器体验仅支持联网只读工具和报告图表')
                    if action.get('type')=='clarification_answer':
                        paused=next((r for r in state['runs'] if r['id']==action.get('id')),None)
                        if paused and set(paused['agent_config'].get('tools',[]))-{'联网搜索','网页读取','构建图表'}:raise ValueError('此任务包含本地工具权限，请在桌面客户端补充。')
                    if action.get('type') == 'send':
                        c = next((c for c in state['conversations'] if c['id']==action.get('conversation')),None)
                        draft = action.get('new_chat')
                        members = c['members'] if c else [draft.get('agent_id')] if isinstance(draft, dict) else []
                        if any(set(a['tools'])-{'联网搜索','网页读取','构建图表'} for a in state['agents'] if a['id'] in members): raise ValueError('此会话包含本地工具权限，请在桌面客户端执行')
                state["notice"] = ""
                self._apply(state, action, readonly=readonly)
                db.execute("INSERT INTO receipts VALUES(?,?)", (client_id, fingerprint))
        return self.snapshot()

    def _apply(self, state, action, *, dry_run=False, readonly=False):
        kind = action.get("type")
        conversation = next((c for c in state["conversations"] if c["id"] == action.get("conversation")), None)
        def project_id(default=""):
            value = action.get("project_id", default)
            if not isinstance(value, str) or (value and not any(p["id"] == value for p in state["projects"])):
                raise ValueError("项目不存在，请刷新后重新选择")
            return value

        if kind in {'clarification_answer','clarification_options'}:
            run=next((r for r in state['runs'] if r['id']==action.get('id') and r['conversation']==action.get('conversation')),None)
            if not run:raise ValueError('原任务或会话已变化，请重新读取。')
            from desk_companion.collaboration.clarification import answer, request_options
            if kind=='clarification_options':request_options(run,action.get('version'))
            else:self._apply(state,dict(type='send',conversation=run['conversation'],run=run['id'],text=answer(run,action)))
        elif kind == 'open_folder_project':
            from desk_companion.chat.chat_projects import attach
            project = attach(state,action.get('primary'),self._id,action.get('bind_id',''))
            row = next((c for c in reversed(state['conversations']) if c.get('project_id')==project['id']),None)
            if not row:
                agent = state['agents'][0]
                row=dict(id=self._id(),title='新对话',kind='dm',members=[agent['id']],coordinator=agent['id'],goal='',project_id=project['id'])
                state['conversations'].append(row)
            state['selected']=row['id']
        elif kind == 'migrate_projects':
            from desk_companion.chat.chat_projects import migrate
            count=migrate(state,action.get('ids'),action.get('token'),self._id)
            state['notice']=f'已按工作目录归类 {count} 段对话'
        elif kind == 'project_details':
            project = next((p for p in state['projects'] if p['id']==action.get('id')),None)
            if not project: raise ValueError('项目不存在')
            instructions=action.get('instructions','')
            if not isinstance(instructions,str) or len(instructions)>4000: raise ValueError('项目说明最多4000字')
            project['instructions']=instructions
            if action.get('remove_source'):
                project['sources']=[s for s in project.get('sources',[]) if s['id']!=action['remove_source']]
        elif kind in {"create_project", "rename_project", "delete_project"}:
            project = None if kind == "create_project" else next((p for p in state["projects"] if p["id"] == action.get("id")), None)
            if kind != "create_project" and not project: raise ValueError("项目不存在")
            if kind == "delete_project":
                from desk_companion.planning.work_items import detach_project
                detach_project(state, project)
                state["projects"].remove(project)
                for row in state["conversations"]:
                    if row.get("project_id") == project["id"]: row.pop("project_id", None)
            else:
                name = action.get("name")
                if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40: raise ValueError("项目名称须为1至40字")
                name = name.strip()
                if any(p["id"] != (project or {}).get("id") and p["name"].casefold() == name.casefold() for p in state["projects"]):
                    raise ValueError("项目名称已存在")
                if 'instructions' in action and (not isinstance(action['instructions'],str) or len(action['instructions'])>4000): raise ValueError('项目说明最多4000字')
                if project:
                    project["name"] = name
                    if 'instructions' in action: project['instructions']=action['instructions']
                else: state["projects"].append(dict(id=self._id(), name=name))
        elif kind == "move_conversation":
            if "project_id" not in action: raise ValueError("请选择目标项目或未归类")
            row = next((c for c in state["conversations"] if c["id"] == action.get("id")), None)
            if not row: raise ValueError("会话不存在")
            pid=project_id()
            if pid != row.get('project_id','') and any(r['conversation']==row['id'] and r['state'] in ACTIVE for r in state['runs']):
                raise ValueError('请等待或停止当前会话任务后再切换项目')
            row["project_id"] = pid
        elif kind == "select":
            if not conversation: raise ValueError("会话不存在")
            state["selected"] = conversation["id"]
        elif kind == "open_dm":
            agent = next((a for a in state["agents"] if a["id"] == action.get("agent_id")), None)
            if not agent: raise ValueError("伙伴不存在")
            pid = project_id((conversation or {}).get("project_id", ""))
            dm = next((c for c in state["conversations"] if c["kind"] == "dm" and c["coordinator"] == agent["id"] and c.get("project_id", "") == pid), None)
            if not dm:
                dm = dict(id=self._id(), title=agent["name"], kind="dm", members=[agent["id"]], coordinator=agent["id"], goal="", project_id=pid)
                state["conversations"].append(dm)
            state["selected"] = dm["id"]
        elif kind in {"delete_conversation", "rename_conversation"}:
            conversation = next((c for c in state["conversations"] if c["id"] == action.get("id")), None)
            if not conversation: raise ValueError("会话不存在")
            if kind == "rename_conversation":
                title = action.get("title")
                if conversation["kind"] != "group" or not isinstance(title, str) or not title.strip() or len(title) > 40:
                    raise ValueError("请为协作群填写1至40字的名称；私聊名称跟随伙伴昵称")
                conversation["title"] = title.strip()
                return
            if any(r["conversation"] == conversation["id"] and r["state"] in ACTIVE for r in state["runs"]):
                raise ValueError("此会话仍有任务执行中，请先停止任务并等待结束后删除")
            for key in ("messages", "runs", "requests"):
                state[key] = [row for row in state[key] if row["conversation"] != conversation["id"]]
            state["conversations"].remove(conversation)
            if not state["conversations"]:
                agent = state["agents"][0]
                state["conversations"].append(dict(id=self._id(), title=agent["name"], kind="dm", members=[agent["id"]], coordinator=agent["id"], goal=""))
            if state["selected"] == conversation["id"]:
                state["selected"] = state["conversations"][0]["id"]
        elif kind == "cloud_conversation":
            ident = action.get('conversation')
            draft_project = action.get('project_id', '')
            self._check_cloud_workspace(state, conversation, ident, draft_project)
            if not conversation:
                conversation = dict(id=ident, title=action['text'][:40], kind='dm', members=['tebb'],
                                    coordinator='tebb', goal='', project_id=draft_project)
                state['conversations'].append(conversation)
            conversation['cloud_activity'] = time.time()
        elif kind == "send":
            strategy=action.get('strategy','auto')
            if not isinstance(strategy,str)or strategy not in{'auto','delegate'}:raise ValueError('协作策略须为auto或delegate')
            if 'new_chat' in action:
                draft = action['new_chat']
                ident = action.get('conversation')
                if (not isinstance(draft, dict) or not isinstance(ident, str)
                        or not re.fullmatch(r'dm-[a-f0-9]{32}', ident) or action.get('run')):
                    raise ValueError('新对话首发参数无效')
                if conversation:
                    raise ValueError('该草稿已创建对话，请重新读取核对首条消息')
                agent = next((a for a in state['agents'] if a['id'] == draft.get('agent_id')), None)
                if not agent: raise ValueError('伙伴不存在')
                pid = draft.get('project_id')
                if not isinstance(pid, str) or (pid and not any(p['id'] == pid for p in state['projects'])):
                    raise ValueError('项目不存在，请刷新后重新选择')
                conversation = dict(id=ident, title='新对话', kind='dm', members=[agent['id']],
                                    coordinator=agent['id'], goal='', project_id=pid)
                state['conversations'].append(conversation)
                state['selected'] = ident
            if not conversation: raise ValueError("会话不存在")
            text = action.get("text")
            if not isinstance(text, str) or not text.strip() or len(text) > 4000: raise ValueError("消息须为1至4000字")
            text = text.strip()
            if conversation["title"] == "新对话": conversation["title"] = text.replace("\n", " ")[:40]
            note_refs = []
            from desk_companion.collaboration.review_checkpoint import wants_resume, wants_remaining_work, unavailable, remaining_calendar
            if (not action.get('run') and wants_resume(text)
                    and not any(action.get(key) for key in ('new_chat','attachments','skills','sampling'))
                    and action.get('mode', 'auto') == 'auto' and strategy == 'auto'):
                previous = next((r for r in reversed(state['runs'])
                                 if r['conversation'] == conversation['id'] and not r.get('parent')), None)
                restricted_client = readonly or str(action.get('request_id', '')).startswith('mobile-')
                original_agent = previous and action.get('target', previous['agent']) == previous['agent']
                has_write_steps = previous and any(
                    step.get('effect') in {'write', 'schedule', 'send'} for step in previous.get('execution_steps', [])
                )
                same_context = original_agent and not restricted_client
                if previous and previous.get('reconcile_interrupted') and previous['state'] in ACTIVE and (same_context or has_write_steps):
                    raise ValueError('原任务正在核对，尚未结束。')
                if (previous and previous['kind'] == 'task' and previous['state'] in {'failed','timed_out','interrupted'}
                        and (same_context or has_write_steps)
                        and (has_write_steps or unavailable(previous) or previous.get('review_checkpoint') or previous.get('review_dependency')
                             or previous['state'] == 'interrupted' and previous.get('execution_steps'))):
                    if not same_context:
                        raise ValueError('请在原账号的桌面会话中由原执行伙伴接续核对，尚未执行任何操作。')
                    self._message(state, conversation['id'], 'user', text, previous['id'])
                    reply = next((m for m in state['messages'] if m.get('run') == previous['id']
                                  and m['sender'] == previous['agent']), None)
                    if reply:
                        state['messages'].remove(reply)
                        reply['created'] = time.time()
                        state['messages'].append(reply)
                    if previous.get('review_dependency'):
                        self._resume_dependencies(state, previous)
                    else:
                        self._resume_check(previous)
                        previous['complete_remaining'] = bool(wants_remaining_work(text) and remaining_calendar(previous))
                        if previous['complete_remaining'] and previous.get('budget_id'):
                            # A new user turn owns this bounded execution attempt. Keep the old ledger intact.
                            previous.setdefault('previous_budget_ids', []).append(previous.pop('budget_id'))
                    return
            if action.get("run"):
                run = next((r for r in state["runs"] if r["id"] == action["run"] and r["conversation"] == conversation["id"]), None)
                if 'question_version' in action:
                    from desk_companion.collaboration.clarification import version
                    if not run or run['state'] != 'needs_input' or action['question_version'] != version(run) or self._handled(self._question_items(state).get(run['id'], [])):
                        raise ValueError('问题已变化或已处理，请重新读取。')
                if not run or run["state"] not in OPEN or run["kind"] == "chat": raise ValueError("此任务已结束或不支持补充")
                if 'strategy'in action and strategy!=run.get('requested_strategy','auto'):raise ValueError('补充不能改变当前任务的协作策略，请先结束后新建任务')
                if len(run["updates"]) >= 3 and run['state']!='needs_input': raise ValueError("本轮最多补充3次，请等待结束后创建新任务")
                selection = dict(skills=action.get('skills', []), attachments=action.get('attachments', []))
                if not all(isinstance(values,list) and len(values)<=10 and all(isinstance(v,str) for v in values) for values in selection.values()): raise ValueError('补充资料参数无效')
                from desk_companion.integrations.skill_catalog import skill_turn_block
                from desk_companion.knowledge.local_sources import turn_block
                if selection['skills']: text += '\n\n'+skill_turn_block(selection['skills'])
                if selection['attachments']: text += '\n\n'+turn_block(selection['attachments'], note_refs=note_refs)
                previous = run.setdefault('selection', {})
                for key, values in selection.items(): previous[key] = list(dict.fromkeys(previous.get(key, [])+values))
                if any(len(v)>10 for v in previous.values()): raise ValueError('单项任务最多10个技能或附件')
                run["updates"].append(text); run["events"].append("补充要求已接收，等待调用边界应用")
                self._message(state, conversation["id"], "user", text, run["id"], note_refs=note_refs)
                if run['state']=='needs_input':
                    from desk_companion.collaboration.clarification import stop_options
                    if sum(r['state'] in ACTIVE for r in state['runs'])>=12:raise ValueError('已有较多任务，请稍后补充。')
                    from desk_companion.collaboration.clarification import version
                    run['journal_receipt'] = dict(run=run['id'], conversation=conversation['id'],
                        version=version(run), title=run['title'], created=run.get('created'),
                        asked=run.get('clarification_asked_at'), accepted=time.time(), answer=action['text'].strip())
                    stop_options(run,self.managers['chat'])
                    run['context'].append(dict(sender=run['agent'],text=run['answer']))
                    # The continuing reply belongs after the human supplement.
                    # Keep its identity and task link, rather than duplicating it.
                    reply=next((m for m in state['messages'] if m.get('run')==run['id'] and m['sender']==run['agent']),None)
                    if reply:
                        state['messages'].remove(reply)
                        reply['created'] = time.time()
                        state['messages'].append(reply)
                    run['input'] += '\n用户补充目标：'+text
                    run['title'] = text[:160]
                    advance(run,'route',status='已收到目标补充，重新核对后执行')
                    run['clarification']=''
                    run['supplemented_at']=time.time()
                    run.pop('clarification_form',None)
                return
            if action.get("mode", "auto") not in {"auto", "task", "message"}: raise ValueError("消息类型无效")
            target = action.get("target") or conversation["coordinator"]
            mention_text = re.sub(r"```[\s\S]*?```|`[^`]*`", "", text)
            mentions = re.findall(r"(?:^|\s)@([^\s@]+)", mention_text)
            selected = []
            for name in mentions:
                ident = next((a["id"] for a in state["agents"] if (a["name"]==name or a["id"]==name or name in {v for v in (COMPANIONS.get(a["id"],())[0:2])}) and (a["id"] in conversation["members"] or conversation["coordinator"]=="tebb")), "")
                if not ident:
                    if mention_text.startswith("@"+name): raise ValueError("@ 的伙伴不在当前会话中")
                    continue
                if ident not in selected: selected.append(ident)
            if len(selected) == 1: target = selected[0]
            elif len(selected) > 1: target = conversation["coordinator"]
            require_delegate=strategy=='delegate'or(action.get('mode')=='task'and conversation['kind']=='group'and len(selected)>1 and set(selected)<=set(conversation['members']))
            if require_delegate:
                if conversation['kind']!='group'or action.get('mode')=='message':raise ValueError('显式协作须在协作群中作为任务发送')
                if action.get('target')and action['target']!=conversation['coordinator']:raise ValueError('显式协作由当前群负责人协调，请勿同时指定其它发送对象')
                if not set(selected)<=set(conversation['members']):raise ValueError('显式协作不能委派给当前群以外的伙伴')
                target=conversation['coordinator']
                if not any(ident!=target for ident in(selected or conversation['members'])):raise ValueError('当前选择没有可委派的其他群成员')
                if len([ident for ident in selected if ident!=target])>3:raise ValueError('单轮最多明确委派3位伙伴，请拆分任务')
            if target not in conversation["members"] and not (conversation["coordinator"]=="tebb" and any(a["id"]==target for a in state["agents"])): raise ValueError("发送对象不在当前会话中")
            history = self._history(state, conversation)
            selection = dict(skills=action.get("skills", []), attachments=action.get("attachments", []))
            if not all(isinstance(selection[k], list) and len(selection[k]) <= 10 and all(isinstance(v,str) for v in selection[k]) for k in selection):
                raise ValueError("每轮最多选择10个技能或附件")
            from desk_companion.integrations.skill_catalog import skill_turn_block
            from desk_companion.knowledge.local_sources import turn_block
            additions = []
            if selection['skills']: additions.append(skill_turn_block(selection['skills']))
            if selection['attachments']: additions.append(turn_block(selection['attachments'], note_refs=note_refs))
            if additions: history.append(dict(sender="user_selected_materials", text="\n\n".join(additions)))
            mode = action.get("mode", "auto")
            # Literal greetings need no tool-routing envelope. Retain the full
            # conversation context; selected material/skills/mentions still route.
            if (mode == 'auto' and not selected and not additions
                    and re.fullmatch(r'(?:hello|hi|hey|你好|您好|嗨|哈喽)[!！.。?？\s]*', text, re.IGNORECASE)):
                mode = 'message'
            reserved = sum((2 if r["kind"] in {"plan", "route"} else 1) for r in state["runs"] if r["state"] in ACTIVE)
            if reserved + (2 if mode != "message" else 1) > 12: raise ValueError("已有较多待处理工作，请先完成或停止部分任务")
            run = self._run(state, conversation, target, text, 'chat' if mode=='message' else 'route', context=history, model_id=action.get("model_id", ""), dry_run=dry_run,
                            learning_plan_ids=[] if str(action.get("request_id", "")).startswith("mobile-") else None)
            if action.get('development_task'):
                ws = run['workspace']
                capable = [a['id'] for a in state['agents'] if a['id'] in conversation['members']
                           and a['id'] != target and {'文件编辑','终端'} <= set(a['tools'])]
                if not (require_delegate and mode=='task' and conversation.get('project_id') and capable
                        and (not selected or set(selected).intersection(capable))
                        and ws.get('primary') and ws.get('edit') and ws.get('commands')):
                    raise ValueError('请选择含编码伙伴的项目协作群，并为项目目录开启编辑和终端权限。')
                run['development_task'] = True
                run['implementers'] = capable
            from desk_companion.collaboration.execution_flow import explicit_search, explicit_retention
            run['require_execution']=require_delegate or mode=='task' or mode=='auto' and (explicit_search(text) or explicit_retention(text))
            if require_delegate:run.update(requested_strategy='delegate',strategy_source='explicit'if strategy=='delegate'else'mentions')
            if require_delegate and selected:run['requested_assignees']=[ident for ident in selected if ident!=target]
            run["selection"] = selection
            if action.get('sampling'):
                from desk_companion.models.sampling import parse_sampling
                run['sampling'] = parse_sampling(action['sampling'])
            run['participants'] = selected or (conversation['members']if require_delegate else [a['id'] for a in state['agents']]if target=='tebb'else conversation['members'])
            if mode != 'message':
                run["members"] = [dict(id=a["id"], name=a["name"], role=a["role"], tools=a['tools']) for a in state["agents"] if a["id"] in run['participants'] and a['id'] != target]
            # Keep the user message before the streaming reply.
            if action.get('preview_revision'):
                from desk_companion.memory.memory_inspector import run_revision
                if action['preview_revision'] != run_revision(run):
                    raise ValueError('记忆、会话或参数已变化，请重新生成预览；未发送。')
            reply = state["messages"].pop()
            self._message(state, conversation["id"], "user", text, run["id"], note_refs=note_refs)
            reply["created"] = time.time()
            state["messages"].append(reply)
        elif kind == 'reconcile_interrupted':
            run = next((r for r in state['runs'] if r['id'] == action.get('id')
                        and r['conversation'] == action.get('conversation')), None)
            if not run or run['state'] != 'interrupted' or run['kind'] != 'task' or run.get('parent') or not run.get('execution_steps'):
                raise ValueError('当前执行清单没有可接续核对的中断任务。')
            self._resume_check(run)
        elif kind == "cancel":
            run = next((r for r in state["runs"] if r["id"] == action.get("id")), None)
            if not run: raise ValueError("任务不存在")
            stop_ids = {run["id"]}
            while True:
                expanded = stop_ids | {r["id"] for r in state["runs"] if set(dependencies(r)) & stop_ids or r.get("parent") in stop_ids}
                if expanded == stop_ids: break
                stop_ids = expanded
            for item in state["runs"]:
                if item["id"] in stop_ids and item["state"] in OPEN:
                    from desk_companion.collaboration.clarification import stop_options
                    stop_options(item,self.managers["chat"])
                    item["state"] = "cancelling" if item.get("task") and item['state'] in ACTIVE else "cancelled"
                    item["events"].append("已请求停止，不再派发后续任务")
                    if item['state']=='cancelling': self._manager(item).cancel(item["task"])
                    else:item['finished']=time.time()
        elif kind == "new_chat":
            agent = next((a for a in state['agents'] if a['id'] == action.get('agent_id', 'tebb')), None)
            if not agent: raise ValueError("伙伴不存在")
            row = dict(id=self._id(), title="新对话", kind="dm", members=[agent['id']], coordinator=agent['id'], goal="", project_id=project_id((conversation or {}).get("project_id", "")))
            state['conversations'].append(row); state['selected'] = row['id']
        elif kind == "add_coder":
            if not any(a['id'] == 'coder' for a in state['agents']):
                if len(state['agents']) >= 8: raise ValueError('当前最多8位伙伴')
                state['agents'].append(dict(id='coder', name='码可', role='在授权工作目录实现代码，真实运行构建和测试，核对退出结果，修复失败并交付差异和验证范围。', personality='务实、细心，说清楚做了什么以及尚未验证的部分。', avatar='owl', mark='C', tone='sage', model='', tools=['工作区读取','文件编辑','终端'], memory=''))
                state['conversations'].append(dict(id='dm-coder',title='码可',kind='dm',members=['coder'],coordinator='coder',goal=''))
            state['selected'] = next(c['id'] for c in state['conversations'] if c['kind']=='dm' and c['coordinator']=='coder')
        elif kind == "compress":
            if not conversation: raise ValueError('会话不存在')
            if any(r['conversation']==conversation['id'] and r['state'] in ACTIVE for r in state['runs']): raise ValueError('请等待当前会话任务完成后整理上下文')
            rows = [m for m in state['messages'] if m['conversation']==conversation['id'] and m['text']]
            if sum(len(m['text']) for m in rows)>60000: raise ValueError('当前会话超过60000字，请先选择较小范围整理')
            run = self._run(state, conversation, conversation['coordinator'], '压缩为后续对话的上下文摘要：保留用户目标、约束、决定、来源与未完成事项，不补造事实。', 'compress', context=[dict(sender=m['sender'],text=m['text']) for m in rows])
            run['compress_ids'] = [m['id'] for m in rows]
        elif kind == "group":
            title, goal, members = action.get("title"), action.get("goal", ""), action.get("members")
            if not isinstance(title, str) or not title.strip() or len(title) > 40 or not isinstance(goal, str) or len(goal) > 500: raise ValueError("群名或目标无效")
            if not isinstance(members, list) or not all(isinstance(m, str) for m in members): raise ValueError("成员无效")
            members = list(dict.fromkeys(members))
            if not 2 <= len(members) <= 6 or not set(members) <= {a["id"] for a in state["agents"]}: raise ValueError("请选择2至6位现有 Agent")
            existing = next((c for c in state['conversations'] if c['id']==action.get('id') and c['kind']=='group'),None)
            if action.get('id') and not existing: raise ValueError('协作群不存在')
            if existing and any(r['conversation']==existing['id'] and r['state'] in ACTIVE for r in state['runs']): raise ValueError('请等待或停止本群任务后调整成员')
            row = dict(id=existing['id'] if existing else self._id(), title=title.strip(), kind="group", members=members, coordinator="tebb" if "tebb" in members else members[0], goal=goal,
                project_id=existing.get("project_id", "") if existing else project_id((conversation or {}).get("project_id", "")))
            if existing: state["conversations"][state["conversations"].index(existing)] = row
            else: state["conversations"].append(row)
            state["selected"] = row["id"]
        elif kind == 'partner_memory':
            memory=action.get('memory')
            agent=next((a for a in state['agents'] if a['id']==action.get('agent_id')),None)
            if not conversation or not agent or agent['id'] not in conversation['members']:
                raise ValueError('伙伴不属于当前会话。')
            if not isinstance(memory,str) or len(memory)>2000:
                raise ValueError('伙伴记忆须为不超过2000字的文本。')
            if 'expected_memory' in action and agent.get('memory','')!=action['expected_memory']:
                raise ValueError('伙伴偏好已变化，请重新读取；未覆盖。')
            set_partner_memory(agent,memory,action.get('memory_state','active'),action.get('expected_version'))
        elif kind == "agent":
            from desk_companion.models.model_catalog import require_item
            agent = action.get("agent")
            if not isinstance(agent, dict): raise ValueError("Agent 参数无效")
            for field, limit in {"name": 24, "role": 160, "memory": 2000, "model": 100}.items():
                if not isinstance(agent.get(field), str) or len(agent[field]) > limit: raise ValueError("Agent 字段无效")
            name = agent["name"].strip()
            if not name or (re.search(r"[\s@]", name) and not (agent.get("id")=="tebb" and name=="tebb · 通用助手")) or any(a["name"] == name and a["id"] != agent.get("id") for a in state["agents"]): raise ValueError("Agent 名称为空、重复或包含空格/@")
            if not isinstance(agent.get("tools"), list) or any(t not in TOOLS for t in agent["tools"]): raise ValueError("工具配置包含不支持的能力")
            if not isinstance(agent.get("avatar", "owl"), str) or agent.get("avatar", "owl") not in AVATARS: raise ValueError("头像无效")
            if not isinstance(agent.get("personality", ""), str) or len(agent.get("personality", "")) > 160: raise ValueError("性格描述最多160字")
            if agent["model"]: require_item(agent["model"])
            current = next((a for a in state["agents"] if a["id"] == agent.get("id")), None)
            if not current and agent.get("id"): raise ValueError("Agent 不存在")
            if not current and len(state["agents"]) >= 8: raise ValueError("当前最多8位 Agent")
            row = dict(id=current["id"] if current else self._id(), name=name, role=agent["role"], memory=agent["memory"], model=agent["model"], tools=agent["tools"], mark=current["mark"] if current else "A", tone=current["tone"] if current else "sage")
            row.update(avatar=agent.get("avatar", (current or {}).get("avatar", "owl")), personality=agent.get("personality", (current or {}).get("personality", "")))
            if current:
                row.update({k:copy.deepcopy(v) for k,v in current.items() if k in {'memory_versions','memory_state','memory_revision','memory_updated'}})
                if current.get('memory','')!=agent['memory']:
                    previous=copy.deepcopy(current)
                    set_partner_memory(previous,agent['memory'])
                    row.update({k:v for k,v in previous.items() if k.startswith('memory')})
            if current: state["agents"][state["agents"].index(current)] = row
            else: state["agents"].append(row)
            dm = next((c for c in state["conversations"] if c["kind"] == "dm" and c["coordinator"] == row["id"]), None)
            if dm: dm["title"] = name
            else: state["conversations"].append(dict(id="dm-"+row["id"], title=name, kind="dm", members=[row["id"]], coordinator=row["id"], goal="独立会话与 Agent 配置"))
        else:
            raise ValueError("此操作不属于真实协作功能")

    @staticmethod
    def _history(state, conversation):
        rows = [m for m in state['messages'] if m['conversation']==conversation['id'] and m.get('text')]
        rows.sort(key=lambda row: message_time(row) or 0)
        covered = set(conversation.get('summary_ids', []))
        history = [dict(sender=m['sender'],text=m['text']) for m in rows if m['id'] not in covered]
        if conversation.get('summary'): history.insert(0, dict(sender='conversation_summary',text=conversation['summary']))
        return history

    def _manager(self, run):
        return self.managers["chat" if run["kind"] in {"chat", "route", "compress"} else "work"]

    def _repair_integration(self, state, parent, preceding):
        """One same-project repair and independent recheck under the original budget."""
        if not parent.get('development_task') or parent.get('integration_repair') or parent.get('parent'):
            return False
        failed = [r for r in preceding if r['state'] != 'succeeded']
        if len(failed) != 1 or not failed[0].get('integration_verification') or failed[0]['state'] != 'failed':
            return False
        checker = failed[0]
        if not checker.get('integration_failure') or checker.get('changes'):
            return False
        from desk_companion.tasks.task_budgets import Ledger
        budget=Ledger().view(parent['budget_id'])
        if not budget or budget['stop_reason'] or budget['remaining']['model_calls'] < 3 or budget['remaining']['time_ms'] <= 0:
            return False
        writer = next((r for r in preceding if r['id'] in dependencies(checker) and
                       r['agent'] in parent['implementers'] and r['state']=='succeeded'), None)
        if not writer:
            return False
        group = next(c for c in state['conversations'] if c['id']==parent['conversation'])
        observation = code_handoff(checker)
        def follow(original, text, dependency=None):
            child = self._run(state,group,original['agent'],text,parent=parent['id'],dependency=dependency,
                              context=list(original['context']),model_id=original['model_id'])
            for field in ('workspace','agent_config','selection','objective','stage','sampling','configuration_revision'):
                if field in original: child[field]=copy.deepcopy(original[field])
            child['development_task']=True
            return child
        fix = follow(writer,'先复现独立验收的失败；确认是实现缺陷才修改，保留原已通过行为：'+parent['input'])
        fix['handoffs']=[dict(id=checker['id'],agent=checker['agent'],state='failed',answer=checker['answer'],
                              workspace_observation=observation)]
        recheck = follow(checker,checker['input']+'。重跑原失败命令：'+json.dumps(checker['integration_failure'],ensure_ascii=False),fix['id'])
        recheck.update(integration_verification=True, required_rechecks=checker['integration_failure'])
        checker['rechecked_by']=recheck['id']
        parent.update(integration_repair=fix['id'],dependencies=[r['id'] for r in preceding
                      if r['id'] not in {writer['id'],checker['id']}]+[fix['id'],recheck['id']])
        parent['events'].append('独立验证观察到失败，交回原编码伙伴修复一次，再由原验证伙伴复查。')
        return True

    def _resume_dependencies(self, state, root):
        from desk_companion.collaboration.review_checkpoint import unavailable
        from desk_companion.tasks.task_budgets import Ledger
        children = [r for r in state['runs'] if r.get('parent') == root['id']]
        unfinished = [r for r in children if r['state'] != 'succeeded']
        if any(not (r.get('review_dependency') or unavailable(r) or r.get('review_checkpoint'))
               or r['state'] in OPEN for r in unfinished):
            raise ValueError('其他分支尚未结束或缺少可接续的审阅检查点，先核对原任务。')
        if root.get('budget_id'):
            Ledger().resume(root['budget_id'])
        for run in [*unfinished, root]:
            if run.pop('review_dependency', None):
                run.pop('finished', None)
                run['reconcile_interrupted'] = True
                advance(run, 'task', state='waiting', status='等待原分支核验完成')
            else:
                self._resume_check(run)

    @staticmethod
    def _resume_check(run):
        run['reconcile_interrupted'] = True
        run.setdefault('interrupted_attempts', []).append(run['task'])
        run.pop('complete_remaining', None)
        run['parent_draft'] = run.get('review_checkpoint', {}).get('candidate') or run.get('answer', '')
        if run.get('review_checkpoint') is None and run.get('feedback_check'):
            run['review_checkpoint'] = dict(candidate=run['parent_draft'], receipts=[])
        run.pop('finished', None)
        run.pop('feedback_check', None)
        advance(run, 'task', status='接续核对原回执与剩余步骤', preserve_answer=True)

    def _finish(self, state, run, status, error=""):
        from desk_companion.collaboration.review_checkpoint import unavailable, summary, remaining_calendar
        review_pending = (status in {'failed','timed_out','interrupted'} and
                          (remaining_calendar(run) or unavailable(run) or any(c.get('id','').startswith('unverified_write_') for c in run.get('feedback_check',{}).get('checks',[])) or run.get('review_checkpoint') and (run.get('reconcile_interrupted') or not run.get('feedback_check'))))
        if review_pending:
            run['answer'] = summary(run)
        elif status == 'succeeded' or run.get('feedback_check'):
            run.pop('review_checkpoint', None)
        run["state"] = status; run["error"] = error
        run.pop('answer_pending', None)
        if status not in OPEN:run['finished']=time.time()
        if not run.get('parent')and run.get('budget_id'):
            from desk_companion.tasks.task_budgets import Ledger
            ledger=Ledger()
            if status=='needs_input':ledger.waiting(run['budget_id'],True)
            elif status not in OPEN:ledger.finish(run['budget_id'],'cancelled'if status=='cancelled'else'finished')
        elif run.get('parent')and status=='succeeded'and run.get('budget_id'):
            from desk_companion.tasks.task_budgets import Ledger
            Ledger().progress(run['task'],'handoff',run['id'],hashlib.sha256(run['answer'].encode()).hexdigest())
        for message in state["messages"]:
            if message.get("run") == run["id"] and message["sender"] == run["agent"]:
                message["text"] = run["answer"] + ("\n\n[未完成："+error+"]" if error and run["answer"] and not review_pending else "") if run["answer"] else error
                if status == "succeeded" and run["kind"] == "task": message["kind"] = "result"
        if status == "succeeded" and run["kind"] == "task": run["artifact"] = run["answer"]

    def tick(self):
        with self.lock, transaction(self.path) as (state, _):
            # Polling and submitting occur under one state transaction. Deterministic
            # task IDs bridge a crash between queue insertion and state commit.
            for run in list(state["runs"]):
                from desk_companion.collaboration.clarification import poll_options
                try:poll_options(run,self.managers["chat"],self.path)
                except Exception:
                    generation=run.get('options_generation',{})
                    if generation:
                        generation.update(state='failed',error='生成选项的登记或读取结果未确认，原问题保留，原任务未恢复。请核对后重试。')
                        run['events'].append('选项队列登记或读取未确认，未自动重试')
                    else:raise
                if run["state"] not in ACTIVE: continue
                if run["state"] == "waiting":
                    preceding = [next(r for r in state['runs'] if r['id']==ident) for ident in dependencies(run)]
                    if any(dep['state'] not in ACTIVE | {'succeeded'} for dep in preceding):
                        if self._repair_integration(state,run,preceding):
                            continue
                        stopped=next(r for r in preceding if r['state'] not in ACTIVE | {'succeeded'})
                        from desk_companion.collaboration.review_checkpoint import unavailable
                        if stopped.get('review_dependency') or unavailable(stopped) or stopped.get('review_checkpoint'):
                            run['review_dependency'] = stopped['id']
                            run['answer'] = stopped['answer']
                            self._finish(state, run, 'failed', '前序成果仍待核验。回复“继续”可接续原任务。')
                            continue
                        if run.get('development_task') and stopped['state'] in {'failed','timed_out','interrupted'}:
                            self._finish(state,run,stopped['state'],f"{stopped['title']}：{stopped.get('error') or stopped['state']}")
                        else:
                            self._finish(state, run, "cancelled", "前序任务未成功，未继续执行")
                    elif all(dep['state']=='succeeded' for dep in preceding):
                        for dep in preceding:
                            run["context"].append(dict(sender=dep["agent"], text=dep["answer"][:24000]))
                        from desk_companion.integrations.web.web_snapshots import coverage_catalog
                        from desk_companion.integrations.web.web_sources import evidence_sources
                        run['handoffs']=[dict(id=dep['id'],agent=dep['agent'],state=dep['state'],answer=dep['answer'],
                            source_coverage=coverage_catalog(evidence_sources(dep.get('source_evidence',[])+dep.get('evidence',[]))))for dep in preceding]
                        if run.get('development_task'):
                            for handoff, dep in zip(run['handoffs'], preceding):
                                facts = code_handoff(dep)
                                if facts:
                                    handoff['workspace_observation'] = facts
                        run['source_evidence']=[e for dep in preceding for e in dep.get('source_evidence',[])+dep.get('evidence',[])]
                        run["state"] = "pending"; run["events"].append("已收到前序成果，准备接续")
                    continue
                manager = self._manager(run)
                if run["state"] == "pending":
                    from desk_companion.tasks.task_budgets import Ledger, default_tier
                    ledger=Ledger()
                    parent = next((r for r in state['runs'] if r['id'] == run['parent']), None) if run.get('parent') else None
                    if not run.get('budget_id'):
                        # Size a new development root for the work it owns. A
                        # coordinator's shorter chat timeout otherwise caps its entire team.
                        coding_root=run.get('development_task') and not run.get('parent')
                        tier='coding' if coding_root else default_tier(run['kind'],run['agent_config'])
                        limits=execution_limits('coder' if coding_root else run['agent'],run['agent_config'].get('tools',()))
                        owner='collab:'+run['id']
                        if run.get('complete_remaining'):
                            owner+=f":remaining:{run['attempt']}"
                        run['budget_id']=(parent or{}).get('budget_id')or ledger.create(owner,tier,limits['task_timeout']*1000,
                            prior_usage_unknown=bool(run.get('calls')or run.get('tool_calls')or run.get('attempt')or run.get('phases')))
                    if not run.get('parent')and ledger.read(run['budget_id'])['status']=='finished':ledger.resume(run['budget_id'])
                    if run['kind']=='task'and not run.get('parent'):ledger.choose_tier(run['budget_id'],default_tier(run['kind'],run['agent_config']))
                    ledger.waiting(run['budget_id'],False)
                    if run.get('workspace', {}).get('primary') and set(run['agent_config']['tools']) & {'文件编辑', '终端'} and any(other['id'] != run['id'] and other['state'] in {'queued','running','cancelling'} and other.get('workspace',{}).get('primary') == run['workspace'].get('primary') and set(other['agent_config']['tools']) & {'文件编辑','终端'} for other in state['runs']):
                        run['status'] = '等待工作目录的编码任务完成'; continue
                    request = dict(workflow="collaboration", collab_path=str(self.path), collab_run=run["id"],conversation=run['conversation'],source_scope=run.get('parent') or run['id'],
                        role=run["agent_config"], kind=run["kind"], model_id=run["model_id"], context=run["context"], workspace=run.get("workspace"), selection=run.get("selection", {}), memory_snapshot=run.get('memory_snapshot'),configuration_revision=run.get('configuration_revision'),
                        reference_time=run.get("created",0), supplemented_at=run.get("supplemented_at"), members=run.get("members", []), requested_strategy=run.get('requested_strategy','auto'), requested_assignees=run.get('requested_assignees',[]), require_execution=run.get('require_execution',False), applied=run["applied"], draft=run.get("parent_draft", ""), budget=max(0, call_budget(run['agent'],run['kind'],run.get('agent_config',{}).get('tools',()))-phase_calls(run)),
                        task_type=run.get('task_type','execution'), objective=run.get('objective',run['input']),parent_run=run.get('parent'),stage=run.get('stage','collect'),required_sources=run.get('required_sources',[]),requires_charts=run.get('requires_charts',False),
                        search_budget=max(0, run.get('search_limit',2)-run.get("search_calls",0)),fetch_budget=max(0,run.get('fetch_limit',4)-run.get("fetch_calls",0)),
                        execution_steps=(parent or run).get('execution_steps', []), plan_revision=run.get('plan_revision', 0),
                        source_topics=run.get('source_topics',[]),dependencies=dependencies(run),execution_runtime=run.get('execution_runtime','legacy'),
                        source_evidence=run.get("source_evidence",[]),evidence=run.get("evidence",[]),handoffs=run.get('handoffs',[]))
                    from desk_companion.knowledge.personal_note_tools import available as personal_notes_allowed
                    request['personal_notes_allowed'] = personal_notes_allowed(state, run)
                    if request['personal_notes_allowed']:
                        from desk_companion.collaboration.referenced_query import for_note
                        request['referenced_queries'] = for_note(state, run, manager)
                    if run['kind'] == 'route' or run.get('card_revision_target'):
                        from desk_companion.planning.agent_cards import routing_context
                        request['card_context'] = routing_context(state, run)
                        if run.get('card_revision_target'):
                            request['card_revision_target'] = run['card_revision_target']
                    if run.get('reconcile_interrupted'):
                        request['reconcile_interrupted'] = True
                        from desk_companion.collaboration.review_checkpoint import recovery_receipts, remaining_calendar
                        request['resume_receipts'] = recovery_receipts(run)
                        if run.get('complete_remaining'):
                            request['remaining_calendar'] = remaining_calendar(run)
                        observed = []
                        for prior in run.get('interrupted_attempts', [])[-3:]:
                            try:
                                prior_events = manager.get(prior)['events']
                            except (KeyError, ValueError):
                                continue
                            observed.extend(e['data'] for e in prior_events if e['kind'] == 'step_observation')
                        request['resume_observations'] = observed[-8:]
                        request['resume_note'] = '接续的工具消息记录上次实际读取的数据，请按当时的时点引用，仅在需要最新状态或原回执缺失时重查。中断后从原清单接续。仅核对现有成果和剩余步骤，已安排与已送达分开。保留结果未知的操作；此次仅使用只读工具。原调用记录：' + json.dumps(run.get('flow_events', []), ensure_ascii=False)
                        from desk_companion.collaboration.review_checkpoint import operation_references
                        operations = operation_references(request['resume_receipts'])
                        if operations:
                            request['resume_note'] += '\n原写入回执（按原编号只读核对）：' + json.dumps(operations, ensure_ascii=False)
                    if run.get('development_task'):
                        request.update(development_task=True, implementers=run.get('implementers', []))
                        if run.get('integration_verification'):
                            request.update(integration_verification=True, required_rechecks=run.get('required_rechecks',[]))
                    # 路由 worker 只通过 token 事件发布可见正文。
                    stream_event = self._stream_callback(run['id'], run['attempt']) if run['kind'] in {'chat', 'task', 'route'} else None
                    run["task"] = manager.submit(run["input"], "collab-"+run["id"], "collaboration", submission_key=f"collab:{run['id']}:{run['attempt']}",
                        persisted_callback=stream_event,
                        _budget_root=run['budget_id'],_budget_root_member=not run.get('parent'),
                        task_limits=execution_limits(run['agent'],run.get('agent_config',{}).get('tools',())), **({**request, **({"sampling":run["sampling"]} if run.get("sampling") else {})}))
                    run["state"] = "queued"
                task = manager.get(run["task"])
                for event in task["events"]:
                    if event["seq"] <= run["cursor"]: continue
                    run["cursor"] = event["seq"]
                    kind, data = event["kind"], event["data"]
                    if kind == 'plan_revision' and run.get('plan_revision', 0) < data['version'] <= len(run['updates']):
                        for change in data['changes']:
                            step = run['execution_steps'][change['step'] - 1]
                            step.setdefault('revisions', []).append(dict(version=data['version'], note=change['note']))
                        run['plan_revision'] = data['version']
                    if kind == 'step_activity':
                        from desk_companion.collaboration.execution_steps import attach_activity
                        owner = next((r for r in state['runs'] if r['id'] == run.get('parent')), run) if run.get('parent') else run
                        attach_activity(owner, run['task'], event)
                    if kind in {'tool_start','tool_end','file_change','verification','feedback_check','integration_failure'}:
                        # Only public tool summaries; never publish worker requests or credentials.
                        record = {key:data[key] for key in ('tool','service','query','path','symbol','revision','status','error','state','exit_code','command')
                                  if key in data and isinstance(data[key],(str,int,bool,type(None)))}
                        record = {key:value[:2000] if isinstance(value,str) else value for key,value in record.items()}
                        history = run.setdefault('flow_events',[])
                        history.append(dict(seq=event['seq'],ts=event.get('ts'),kind=kind,data=record))
                        del history[:-80]
                    if kind == "status": run["events"].append(str(data)); run["status"] = str(data)
                    elif kind == 'token' and run['kind'] == 'route': run['public_answer'] = run.get('public_answer','') + str(data)
                    elif kind == 'answer_reset':
                        run.pop('public_answer',None)
                        run['answer_pending'] = True
                    elif kind == 'token': run.pop('answer_pending', None)
                    elif kind == "llm_start":
                        run["calls"] += 1
                        model = data.get("model") if isinstance(data, dict) else None
                        run["events"].append("调用模型：" + model if isinstance(model, str) and model else "正在调用模型")
                    elif kind == "collab_applied": run["applied"] = int(data)
                    elif kind == "usage":
                        run["input_tokens"] += int(data.get("input_tokens", 0)); run["output_tokens"] += int(data.get("output_tokens", 0))
                    elif kind == "evidence": run.setdefault("evidence", []).append(data)
                    elif kind == "file_change":
                        run.setdefault("changes", []).append(data)
                        for check in run.get("checks", []): check["stale"] = True
                    elif kind == "verification": run.setdefault("checks", []).append(data)
                    elif kind == 'integration_failure' and run.get('integration_verification'):
                        run['integration_failure'] = data['commands']
                    elif kind == "citation_check": run["citation_check"]=data
                    elif kind == "delivery_check": run['delivery_check']=data
                    elif kind == 'review_checkpoint':run['review_checkpoint']=data
                    elif kind == 'feedback_check': run['feedback_check']=data
                    elif kind == 'feedback_invalidated':
                        run.pop('feedback_check',None)
                        run.pop('review_checkpoint',None)
                    elif kind in {'unknown_operation_blocked','repair_tool_blocked'}:
                        run['events'].append('工具未执行：'+str(data.get('tool',''))+'；保留原回执，先核对未知结果。')
                    elif kind == 'execution_runtime':
                        if data.get('name')in{'legacy','atlas_readonly'}:
                            run['execution_runtime']=data['name']
                            observations=run.setdefault('runtime_observations',[]);observations.append(data);del observations[:-8]
                    elif kind == 'project_receipt':
                        receipts=run.setdefault('project_receipts',[])
                        receipts.append(data)
                        del receipts[:-40]
                    elif kind == 'calendar_proposal':
                        from desk_companion.planning.calendar_proposals import validate
                        proposal=validate(data['proposal'],task_id=task['id'])
                        if data['proposal'].get('saved') is True:proposal['saved']=True
                        proposals=run.setdefault('calendar_proposals',[])
                        existing=next((row for row in proposals if row['id']==proposal['id']),None)
                        if existing is None:proposals.append(proposal)
                        elif proposal.get('saved'):existing['saved']=True
                        del proposals[:-40]
                    elif kind == 'chart_build':
                        builds=run.setdefault('chart_builds',{})
                        old=builds.get(data['draft_id'],{})
                        history=old.get('history',[])+[{k:data[k] for k in ('stage','attempt','issues','error','asset_id') if k in data}]
                        builds[data['draft_id']]={**data,'history':history[-12:]}
                        labels={'preflight_failed':'预检未通过','validated':'预检通过，开始构建','built':'构建完成','reused':'复用已成功图表','render_failed':'渲染失败','unconfirmed':'保存结果未确认','exhausted':'定向修正次数已用完'}
                        run['events'].append('图稿 · '+data.get('title','')+' · '+labels.get(data['stage'],data['stage']))
                    elif kind in {"tool_start", "tool_end"}:
                        if kind == "tool_start":
                            counter={'web_fetch':'fetch_calls','web_search':'search_calls'}.get(data.get('tool'))
                            if counter: run[counter]=run.get(counter,0)+1
                            run["tool_calls"] = run.get("tool_calls", 0)+1
                        run["events"].append(f"{kind}: {data.get('tool')} {data.get('url') or data.get('query') or ''} {data.get('status', '')} {data.get('provider') or ''} {data.get('error', '')}")
                        run['status'] = ('正在调用：' if kind=='tool_start' else '调用结束：') + str(data.get('tool',''))
                # Router/planner results are private control JSON even at completion.
                # Only the validated answer or public streamed prose reaches chat.
                run["answer"] = (run.get('public_answer',run.get('answer','')) if run['kind'] in {'route','plan'} else
                                 task["answer"] or run.get('answer',''))
                if run["state"] != "cancelling": run["state"] = task["state"]
                for message in state["messages"]:
                    if message.get("run") == run["id"] and message["sender"] == run["agent"]: message["text"] = run["answer"]
                if task["state"] not in TERMINAL: continue
                if run["state"] == "cancelling" or task["state"] == "cancelled":
                    self._finish(state, run, "cancelled", "任务已停止，部分结果保留")
                    continue
                if task["state"] != "succeeded":
                    self._finish(state, run, task["state"], task["error"])
                    continue
                if run["applied"] < len(run["updates"]):
                    if phase_calls(run) >= call_budget(run['agent'],run['kind'],run.get('agent_config',{}).get('tools',())):
                        self._finish(state, run, "failed", "调用预算已用完，最新补充尚未应用；请参考部分结果新建任务")
                    else:
                        run.update(state="pending", attempt=run["attempt"]+1, cursor=0, parent_draft=task['answer'])
                        run["events"].append("收到迟到补充，在剩余预算内修订；未交接旧成果")
                    continue
                fixed_plan = None
                if run['kind'] == 'route':
                    try:
                        decision = parse_route(task['answer'])
                        content = decision.get('instructions') if decision['mode']=='task' else decision.get('text')
                    except (ValueError, TypeError):
                        self._finish(state,run,'failed','未取得有效的回答或任务路由，请重试'); continue
                    if decision['mode']=='clarify' or decision['mode']=='answer' and run.get('require_execution'):
                        question=decision.get('text') or '请补充要完成的目标、对象与期望结果。'
                        from desk_companion.collaboration.clarification import pause
                        try:pause(run,question,decision.get("questions"))
                        except ValueError:
                            self._finish(state,run,'failed','补充问题格式无效，未执行工具。');continue
                        run['events'].append('待补充，尚未开始执行：'+question)
                        from desk_companion.tasks.task_budgets import Ledger
                        Ledger().choose_tier(run['budget_id'],'clarify',decided=False)
                        self._finish(state,run,'needs_input');continue
                    if decision['mode']=='answer':
                        run['answer']=content
                        self._finish(state,run,'succeeded');continue
                    # Same root owns readiness, direct work and final delivery.
                    workspace_question = (decision.get('task_type') == 'workspace_question'
                              and not run.get('development_task') and not decision.get('requires_charts')
                              and not run.get('selection', {}).get('attachments'))
                    run['task_type'] = 'workspace_question' if workspace_question else 'execution'
                    delegate=run.get('requested_strategy')=='delegate' or (not workspace_question and decision.get('strategy')=='delegate')
                    if run.get('requested_strategy')=='delegate'and decision.get('strategy')!='delegate':run['events'].append('模型建议直接执行，已按用户明确的协作策略准备分工。')
                    if delegate and not run.get('members'):
                        self._finish(state,run,'failed','当前任务没有可委派的伙伴，未降级为直接执行；请先选择协作群成员。');continue
                    if decision.get('steps'):
                        run['execution_steps'] = decision['steps']
                        run['plan_published_at'] = time.time()
                        run['plan_revision'] = run['applied']
                    if target_id := decision.get('card_revision_id'):
                        card = state.get('agent_cards', {}).get(target_id)
                        if not card or card['conversation'] != run['conversation'] or run['agent'] != 'tebb':
                            self._finish(state,run,'failed','目标卡片已变化，未执行修改。');continue
                        run['card_revision_target'] = dict(id=target_id, revision=decision['card_revision_version'])
                    run['requires_charts']=decision.get('requires_charts',False)
                    advance(run,'plan' if delegate else 'task',status='目标明确，准备职责分工' if delegate else '目标明确，直接执行',preserve_answer=True)
                    authors = run.get('implementers', [])
                    others = [m for m in run.get('members',[]) if m['id'] not in authors]
                    if (delegate and run.get('development_task') and len(authors)==1
                            and not run.get('requested_assignees') and len(others)<=1
                            and all('终端' in m['tools'] for m in others)):
                        fixed_plan=[dict(agent_id=authors[0], title='实现项目需求',
                            instructions=run['input']+'\n沿用户入口实现完整行为，验证接口、持久化和必要的失败路径。')]
                        run['events'].append('目标已确认，按现有编码与验证职责直接分工')
                    else:
                        continue
                if run['kind'] == 'compress':
                    conversation = next(c for c in state['conversations'] if c['id']==run['conversation'])
                    conversation['summary'] = run['answer']; conversation['summary_ids'] = run.get('compress_ids', [])
                if run["kind"] == "plan":
                    try:
                        plans = fixed_plan or parse_plan(task["answer"], {m["id"] for m in run["members"] if m["id"]!=run["agent"]}, implementers=run.get('implementers', ()))
                        if run.get('requested_assignees')and {p['agent_id']for p in plans}!=set(run['requested_assignees']):
                            self._finish(state,run,'failed','委派计划未覆盖用户明确指定的全部伙伴，尚未创建子任务。');continue
                    except (ValueError, TypeError):
                        self._finish(state, run, "failed", "协调者未返回有效委派计划，未执行任何子任务")
                        continue
                    conversation = next(c for c in state["conversations"] if c["id"] == run["conversation"])
                    from desk_companion.tasks.task_budgets import Ledger, default_tier
                    for plan in plans:
                        plan.pop('integration_verification',None)
                    if run.get('development_task'):
                        append_integration_check(plans,run)
                    tiers=[default_tier('task',next(a for a in run['members']if a['id']==p['agent_id']))for p in plans]
                    Ledger().choose_tier(run['budget_id'],'coding'if'coding'in tiers else'research')
                    children = []
                    for plan in plans:
                        dep=plan.get('depends_on')
                        edges=dep if isinstance(dep,list) else [] if dep is None else [dep]
                        agent=next(a for a in run['members'] if a['id']==plan['agent_id'])
                        stage='deliver' if children and not (set(agent.get('tools',[]))-{'构建图表'}) else plan.get('stage','collect')
                        # A synthesis task consumes every preceding collection, even
                        # if a model omitted a dependency in its proposed plan.
                        if stage=='deliver': edges=list(range(len(children)))
                        if run.get('development_task') and {'文件编辑','终端'} & set(agent['tools']):
                            edges=sorted(set(edges) | {i for i,c in enumerate(children)
                                if {'文件编辑','终端'} & set(c['agent_config']['tools'])})
                        deps=[children[index]['id'] for index in edges]
                        dependency=deps[-1] if deps else None
                        assigned=next(a for a in state['agents'] if a['id']==plan['agent_id'])
                        child = self._run(state, conversation, plan["agent_id"], plan["instructions"], parent=run["id"], dependency=dependency,
                            context=run["context"] + [dict(sender="user", text=run["input"]), *[dict(sender="user", text=t) for t in run["updates"]]],model_id='' if assigned.get('model') else run['model_id'])
                        child.update(task_type=run.get('task_type','execution'),dependencies=deps,objective=run['input'],stage=stage,required_sources=plan.get('required_sources',[]),requires_charts=run.get('requires_charts',False) and stage=='deliver')
                        if run.get('development_task'):
                            child['development_task'] = True
                            if plan.get('integration_verification'):
                                child['integration_verification'] = True
                        topics=list(dict.fromkeys(plan.get('source_topics',[])))
                        child.update(source_topics=topics,search_limit=max(2,len(topics)),fetch_limit=max(4,len(topics)*2))
                        from desk_companion.collaboration.readonly_research import eligible_child
                        candidate=dict(kind=child['kind'],role=child['agent_config'],parent_run=child.get('parent'),stage=stage,dependencies=deps)
                        child['execution_runtime']='atlas_readonly'if self.readonly_runtime=='atlas'and eligible_child(candidate)else'legacy'
                        if stage=='deliver': child['required_sources']=list(dict.fromkeys(child['required_sources']+[s for previous in children for s in previous.get('required_sources',[])]))
                        child["workspace"] = run["workspace"]; child["title"] = plan["title"]; child["selection"] = run.get("selection", {}); children.append(child)
                    run['events'].append('委派已校验：'+ '；'.join(next(a['name'] for a in state['agents'] if a['id']==p['agent_id'])+'：'+p['title'] for p in plans))
                    advance(run,'task',state='waiting',status='等待职责伙伴成果，再由负责人汇总',preserve_answer=True)
                    run.update(dependencies=[c['id'] for c in children],stage='deliver',objective=run['input'])
                    continue
                self._finish(state, run, "succeeded")
            by_parent={}
            for child in state['runs']:
                if child.get('parent'): by_parent.setdefault(child['parent'],[]).append(child)
            for plan in (r for r in state['runs'] if r['kind']=='plan' and r['state']=='succeeded'):
                children=by_parent.get(plan['id'],[])
                if children:
                    plan['delivery_state']='running' if any(c['state'] in ACTIVE for c in children) else 'succeeded' if all(c['state']=='succeeded' for c in children) else 'failed'

    def agent_cards_workspace(self):
        from desk_companion.planning.agent_cards import workspace
        return workspace(read_snapshot(self.path))

    def learning_workspace(self, conversation=None):
        from desk_companion.planning.learning import migrate, workspace
        snapshot = read_snapshot(self.path)
        if snapshot.get('learning') and snapshot['learning'].get('schema') != 2:
            with self.lock, transaction(self.path) as (state, _):
                migrate(state)
                return workspace(state)
        return workspace(snapshot)

    def learning_action(self, payload):
        from desk_companion.planning.learning import apply
        with self.lock, transaction(self.path) as (state, _):
            return apply(state, payload)

    def mobile_learning_workspace(self, allowed_plan_ids):
        from desk_companion.planning.learning import mobile_workspace
        return mobile_workspace(read_snapshot(self.path), allowed_plan_ids)

    def mobile_learning_action(self, payload, allowed_plan_ids):
        from desk_companion.planning.learning import mobile_apply
        with self.lock, transaction(self.path) as (state, _):
            return mobile_apply(state, payload, allowed_plan_ids)

    def today_board(self, preferences=None, *, feedback=None, scheduled=False, now=None):
        from desk_companion.planning.today import due_slots, project_board

        now = now or datetime.now().astimezone()
        if preferences is None and feedback is None:
            state = read_snapshot(self.path)
            board = state.get('today_board')
            if board is None and scheduled:
                return None
            if board is not None and not any(due_slots(board, now)):
                if scheduled:
                    return None
                return project_board(state, self._mobile_questions(state), None, False, now)

        with self.lock, transaction(self.path) as (state, _):
            if scheduled and 'today_board' not in state:
                return None
            return project_board(state, self._mobile_questions(state), preferences, scheduled, now, feedback=feedback)

    def _loop(self):
        next_brief = 0
        while not self.stop.wait(.3):
            try:
                self.tick()
                if time.monotonic() >= next_brief:
                    next_brief = time.monotonic() + 30
                    self.today_board(scheduled=True)
            except Exception as exc:
                from desk_companion.observability.logutil import log
                log("collaboration scheduler: " + type(exc).__name__)
                with self.lock, transaction(self.path) as (state, _):
                    state["notice"] = "协作调度异常（"+type(exc).__name__+"），请检查本地日志；不会自动重做外部操作。"

    def shutdown(self):
        self.stop.set()
        if self.thread.is_alive(): self.thread.join(3)
        for manager in self.managers.values(): manager.shutdown()
