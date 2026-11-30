"""P1：本地 API 的无头 host。

普通/知识问答委托 ConversationService；模型/人设 RPC 直接使用共享配置服务。
普通会话与只读记忆 RPC 使用 ChatSessionService，记忆编辑使用 MemoryEditingService。
手动压缩使用 ContextCompressionService；笔记读写、生成、导出及文件 RPC 使用 NotebookService。
知识库八入口使用 KnowledgeService；今日看板四入口使用 BoardService。
周复盘三入口使用 WeeklyReviewService；自动化配置与调度由 AutomationService 拥有。
独立组装业务服务，不导入旧 App 或窗口模块。任务 worker 不导入此宿主。
"""
from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Callable

from desk_companion.chat.assistant_settings import AssistantSettingsService
from desk_companion.automation.automation_service import AutomationService
from desk_companion.planning.board_service import BoardService
from desk_companion.local_api.bridge import Bridge
from desk_companion.chat.chat_sessions import ChatSessionService
from desk_companion.memory.context_compression import ContextCompressionService
from desk_companion.chat.conversation import ConversationService
from desk_companion.knowledge.knowledge_service import KnowledgeService
from desk_companion.memory.memory_editing import MemoryEditingService
from desk_companion.knowledge.notebook_service import NotebookService
from desk_companion.infrastructure.state import load_state
from desk_companion.content.weekly_review import WeeklyReviewService
from desk_companion.planning.work_board import WorkBoardService
from desk_companion.planning.scheduling import SchedulingService
from desk_companion.planning.calendar_reminders import CalendarReminderService
from desk_companion.integrations.feishu.feishu_task_completion import FeishuTaskCompletionService


class HeadlessApp:
    """后台组合根；业务状态由服务拥有，任务与协作按需创建。"""

    def __init__(self) -> None:
        self.turn_lock = threading.RLock()
        from desk_companion.accounts.service import AccountService
        self.accounts = AccountService()
        from desk_companion.accounts.personalization import PersonalizationService
        self.personalization = PersonalizationService(self.accounts, scopes=self._personalization_scopes)
        self._tasks = None
        self._tasks_lock = threading.Lock()
        # 坐标仅供旧桌面使用；已有坐标照读，后台不读取显示器。
        self.state = load_state(0, 0)
        self.conversation = ConversationService(self.state)
        self.assistant_settings = AssistantSettingsService(self.conversation)
        self.chat_sessions = ChatSessionService(self.conversation,
            mutation_guard=self._session_mutation_guard, reservation_guard=self._session_reservation)
        self.memory_editing = MemoryEditingService(self.chat_sessions)
        self.context_compression = ContextCompressionService(self.chat_sessions,
            start_guard=self._compression_start_guard)
        self.notebooks = NotebookService(self.chat_sessions, start_guard=self._notebook_start_guard)
        self.knowledge_service = KnowledgeService(self.chat_sessions, start_guard=self._knowledge_start_guard)
        self.board_service = BoardService()
        self.weekly_review = WeeklyReviewService(self.chat_sessions, start_guard=self._review_start_guard)
        self.automation = AutomationService(review=self.weekly_review, tasks=lambda: self.tasks, execution=lambda: self.collaboration,
            busy=lambda: self.conversation.running)
        self.bridge = Bridge(self)
        self.work_board = WorkBoardService()
        self.scheduling = SchedulingService(self.work_board)
        self.calendar_reminders=CalendarReminderService.for_work_board(self.work_board)
        self.task_completion=FeishuTaskCompletionService()
        from desk_companion.planning.calendar_proposals import CalendarProposalService, proposal_task
        self.calendar_proposals=CalendarProposalService(self.work_board,self.scheduling,proposal_task)
        from desk_companion.integrations.feishu.feishu_agent import FeishuAgent
        self.feishu_agent = FeishuAgent(self, task_backed=True)
        self._collaboration = None
        self._collaboration_lock = threading.Lock()
        self._project_environments = None
        self._project_environments_lock = threading.Lock()
        self._mobile_pairing = None
        self._mobile_pairing_lock = threading.Lock()

    def tick_companion_diary(self, stopped):
        def active():
            return not stopped() and self.accounts.workspace_active()
        if active():
            from desk_companion.memory.companion_diary import run_due
            run_due(active=active)

    @property
    def mobile_pairing(self):
        with self._mobile_pairing_lock:
            if self._mobile_pairing is None:
                from desk_companion.infrastructure.paths import data_root
                from desk_companion.local_api.mobile_pairing import MobilePairing
                account = self.accounts.runtime.key
                self._mobile_pairing = MobilePairing(data_root() / 'memory' / 'pairing' / account, account,
                    self.accounts.mobile_active, lambda: self.collaboration, self.accounts.mobile_lease, self._mobile_relay_headers, self.scheduling.local)
            return self._mobile_pairing

    def _mobile_relay_headers(self):
        with self.accounts.cloud_client() as cloud:
            return cloud.chat_authorization()

    @property
    def project_environments(self):
        with self._project_environments_lock:
            if self._project_environments is None:
                from desk_companion.projects.project_environments import ProjectEnvironmentService
                from desk_companion.infrastructure.paths import data_root
                self._project_environments=ProjectEnvironmentService(data_root()/'memory'/'project-environments',
                                                                    owner_active=self._project_task_active)
            return self._project_environments

    def _personalization_scopes(self):
        from desk_companion.memory.memory_inspector import read_state
        state = read_state(self.collaboration)
        return [dict(scope='project', id=p['id'], label='项目 · '+p.get('name', p.get('title','项目')))
                for p in state['projects']] + [dict(scope='companion', id=a['id'], label='伙伴 · '+a['name'])
                for a in state['agents']]

    def _project_task_active(self,task_id):
        if self._collaboration is None:return False
        for manager in self._collaboration.managers.values():
            try:
                task=manager.get(task_id)
                if task:return task['state'] in {'queued','running'}
            except (ValueError,KeyError):continue
        return False

    @property
    def tasks(self):
        with self._tasks_lock:
            if self._tasks is None:
                from desk_companion.tasks.manager import TaskManager
                self._tasks = TaskManager()
            return self._tasks

    @property
    def agent(self):
        return self.conversation.agent

    @agent.setter
    def agent(self, value):
        self.conversation.agent = value

    @property
    def _agent_running(self):
        return self.conversation.running

    def engage_model(self, model_id=""):
        return self.conversation.engage_model(model_id)

    @property
    def collaboration(self):
        with self._collaboration_lock:
            if self._collaboration is None:
                from desk_companion.collaboration.service import Collaboration
                self._collaboration = Collaboration()
            return self._collaboration

    @contextmanager
    def _session_mutation_guard(self, session_id):
        with self.tasks.session_mutation_guard(session_id):
            yield

    def _session_reservation(self, session_id):
        return self.tasks.reserve_session(session_id)

    @contextmanager
    def _compression_start_guard(self):
        if not self.turn_lock.acquire(blocking=False):
            raise RuntimeError('助手正在处理其他操作，完成后再压缩上下文。')
        try:
            yield
        finally:
            self.turn_lock.release()

    @contextmanager
    def _notebook_start_guard(self):
        if not self.turn_lock.acquire(blocking=False):
            raise RuntimeError('助手正在处理其他操作，完成或停止后再修改笔记。')
        try:
            with self.tasks.cv:
                with self.tasks.db() as db:
                    pending = db.execute("SELECT 1 FROM tasks WHERE channel='notebook' AND state IN ('queued','running','cancelling') LIMIT 1").fetchone()
                if pending or any(c['session'].startswith('notebook-') for c in self.tasks.active.values()):
                    raise RuntimeError('笔记任务尚未结束或仍在收尾，请先等待或取消。')
                yield
        finally:
            self.turn_lock.release()

    @contextmanager
    def _knowledge_start_guard(self):
        if not self.turn_lock.acquire(blocking=False):
            raise RuntimeError('助手正在处理其他操作，完成或停止后再操作知识库。')
        try:
            yield
        finally:
            self.turn_lock.release()

    @contextmanager
    def _review_start_guard(self):
        if not self.turn_lock.acquire(blocking=False):
            raise RuntimeError('助手正在处理其他操作，完成或停止后再操作周复盘。')
        try:
            yield
        finally:
            self.turn_lock.release()

    def ui(self, fn) -> None:
        # 无头：没有窗口队列，直接同步执行
        fn()

    def on_llm_delta(self, piece: str) -> None:
        self.conversation.on_llm_delta(piece)

    def on_stream_status(self, text: str) -> None:
        self.conversation.on_stream_status(text)

    def run_channel_chat(self, text: str, session_id: str, chips: dict, knowledge: bool = False) -> str:
        """飞书有独立历史，桌面选中的线程在本轮结束后恢复。"""
        task_id = self.tasks.submit(text, session_id, "feishu", chips=chips, knowledge=knowledge)
        task = self.tasks.wait(task_id)
        if task["state"] != "succeeded":
            return task["error"] + ("\n\n" + task["answer"] if task["answer"] else "")
        return task["answer"]

    def run_chat(
        self,
        text: str,
        chips: dict | None,
        delta_sink: Callable[[str], None],
        status_sink: Callable[[str], None],
        sampling: dict,
        think_sink: Callable[[str], None],
        model_id: str = "",
        knowledge: bool = False,
        knowledge_sink: Callable[[dict], None] | None = None,
        resume_note: str = "",
    ) -> str:
        return self.conversation.run_chat(text, chips, delta_sink, status_sink, sampling,
            think_sink, model_id, knowledge, knowledge_sink, resume_note)

    def _last_usage_pair(self) -> tuple[int, int]:
        return self.conversation.last_usage_pair()
