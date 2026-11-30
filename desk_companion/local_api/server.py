"""Loopback FastAPI HTTP/SSE service with temporary legacy WS compatibility."""
from __future__ import annotations

import argparse
import asyncio
import json
import hmac
import os
import threading

from websockets.exceptions import ConnectionClosed

from desk_companion.infrastructure.runtime_instance import InstanceInUse, INSTANCE_EXIT_CODE
from desk_companion.models.sampling import parse_sampling
from desk_companion.local_api.host import HeadlessApp

# 白名单：bridge 上可无头调用的数据方法。窗口/UI 类（close_bubble/fit_card/
# open_url/ask_today/ask_logs/close_board/send_chat）与流式（send_board_chat）不在此。
RPC_METHODS = frozenset({
    'account_session', 'account_action', 'mobile_pairing',
    'personalization_status', 'personalization_action',
    "development_team",
    "execution_inspect", "agent_evaluation", "agent_self_test",
    'read_calendar_proposal',
    'calendar_reminder_status','calendar_reminder_scan','calendar_reminder_settings','calendar_reminder_claim','calendar_reminder_ack',
    'task_completion_prepare','task_completion_confirm','task_completion_status','task_completion_inspect',
    "load_work_board", "change_work_item", "tebb_operation", "workflow_authoring", "project_operation", "project_environments_ui", "check_automation_execution",
    "load_schedule", "change_schedule", "load_schedule_week", "load_schedule_month", "inspect_schedule_event",
    "load_local_calendar", "change_local_calendar", "calendar_sync_step",
    "agent_cards_workspace", "learning_workspace", "learning_action", "today_board", "load_collaboration", "collaboration_action", "project_workspace", "save_collaboration_note", "prepare_notebook_source", "get_report_chart",
    "terminal_status", "terminal_start", "terminal_list", "terminal_read", "terminal_input", "terminal_cancel", "terminal_dismiss",
    "terminal_files", "terminal_import_files", "terminal_preview_file",
    "load_video_login", "save_video_login", "clear_video_login",
    "list_video_tasks", "start_video_task", "continue_video_task",
    "load_video_settings", "save_video_settings", "list_task_videos", "export_task_video",
    "load_wiki_connection", "save_wiki_connection",
    "load_onboarding", "complete_onboarding", "save_onboarding_progress", "report_pet_status", "check_updates",
    "load_pet_preferences", "save_pet_preferences",
    "list_agent_tasks", "get_agent_task", "cancel_agent_task", "continue_agent_task", "save_agent_task_settings", "load_task_progress",
    "list_debug_calls", "get_debug_call", "set_debug_recording", "explain_debug_call", "load_context_debug", "save_context_capacity", "memory_debug", "verify_model_output_limit", "load_model_output_limit",
    "load_board", "delete_agenda", "delete_task", "create_agenda", "load_log_errors", "load_skills",
    "load_persona", "save_persona",
    "load_model", "save_model", "test_model",
    "load_model_network", "save_model_network", "load_search_settings", "save_search_settings", "test_search",
    "load_models", "save_model_entry", "delete_model_entry", "use_model",
    "load_usage", "load_personal_usage", "load_chat_log", "load_memory", "load_companion_diary", "set_companion_diary_consent", "compress_context",
    "add_fact", "update_fact", "delete_fact", "delete_memory_turn",
    "connection_status", "github_account_dialog", "load_feishu", "feishu_login", "feishu_logout",
    "load_feishu_agent", "start_feishu_agent", "stop_feishu_agent",
    "list_feishu_agent_profiles", "save_feishu_agent_settings",
    "update_feishu_agent_credentials", "check_feishu_agent_connection",
    "load_github",
    "generate_week_review",
    "write_today_summary_doc", "write_week_review_doc",
    "list_feishu_docs", "list_mcp_tools", "load_composer_options",
    "load_knowledge", "save_knowledge", "download_knowledge", "delete_model",
    "add_knowledge", "delete_knowledge", "rebuild_knowledge", "ask_knowledge", "material_operation",
    "pick_local_sources", "stage_local_sources", "read_local_source", "cancel_local_source_request",
    "load_notebook", "new_notebook", "save_notebook_note", "write_personal_note", "delete_notebook_note",
    "export_notebook_markdown", "export_notebook_feishu", "summarize_notebook",
    "open_notebook_file", "reveal_notebook_file", "delete_notebook_file",
    "new_chat_session", "switch_chat_session", "clear_chat",
    "list_automation_jobs", "save_automation_job", "automation_workflow",
    "delete_automation_job", "run_automation_job",
    "load_news", "save_news_settings", "check_news_targets", "run_news",
})

TOKEN = ""
HOST: HeadlessApp | None = None
SHUTDOWN: asyncio.Event | None = None


def _health(connection, request):
    if request.path == "/shutdown":
        authorization = request.headers.get("Authorization", "")
        if not TOKEN or not hmac.compare_digest(authorization.encode(), f"Bearer {TOKEN}".encode()):
            return connection.respond(401, "bad token\n")
        if SHUTDOWN is None:
            return connection.respond(503, "shutdown unavailable\n")
        SHUTDOWN.set()
        response = connection.respond(200, "shutting down\n")
        response.headers["Cache-Control"] = "no-store"
        return response
    # 非 WS 的普通 HTTP：健康检查与已认证的静态资源
    if request.path == "/health":
        return connection.respond(200, "ok\n")
    if request.path.startswith("/pet-assets/"):
        return _pet_asset(connection, request.path)
    if request.path.startswith("/news-cover/"):
        return _news_cover(connection, request.path)
    if request.path.startswith("/ws") or request.path.startswith("/collaboration?") or request.path.startswith("/stream"):
        return None
    return connection.respond(404, "not found\n")


def _news_cover(connection, path):
    from urllib.parse import parse_qs, urlsplit
    from websockets.asyncio.server import Response
    from websockets.datastructures import Headers
    from desk_companion.content.news.service import run_path
    parts = urlsplit(path)
    token = parse_qs(parts.query).get("token", [""])[0]
    if not TOKEN or not hmac.compare_digest(token.encode(), TOKEN.encode()):
        return connection.respond(401, "bad token\n")
    try:
        file = run_path(parts.path.removeprefix("/news-cover/")).with_suffix(".png")
        body = file.read_bytes()
    except (OSError, ValueError):
        return connection.respond(404, "cover not found\n")
    headers = Headers()
    headers["Content-Type"] = "image/png"
    headers["Content-Length"] = str(len(body))
    headers["Cache-Control"] = "no-store"
    headers["Access-Control-Allow-Origin"] = "*"
    return Response(200, "OK", headers, body)


def read_pet_asset(request_path: str):
    from urllib.parse import unquote, urlsplit
    from desk_companion.infrastructure.paths import asset_root
    path = urlsplit(request_path).path.removeprefix("/pet-assets/")
    token, _, relative = path.partition("/")
    if not TOKEN or token != TOKEN:
        raise PermissionError("素材请求的 token 不对。")
    root = asset_root().resolve()
    target = (root / unquote(relative)).resolve()
    if not target.is_relative_to(root) or not target.is_file() or target.suffix.lower() not in {
        ".js", ".json", ".png", ".jpg", ".jpeg", ".webp", ".moc3", ".wasm", ".wav", ".mp3", ".ogg"
    }:
        raise FileNotFoundError("找不到形象素材。")
    return target


def _pet_asset(connection, request_path: str):
    from websockets.asyncio.server import Response
    from websockets.datastructures import Headers
    try:
        path = read_pet_asset(request_path)
    except PermissionError as exc:
        return connection.respond(401, str(exc))
    except (FileNotFoundError, ValueError, OSError):
        return connection.respond(404, "asset not found\n")
    body = path.read_bytes()
    headers = Headers()
    # Windows 注册表可能将 .js 标记成 text/plain；跨源脚本会被浏览器拒绝。
    # 素材类型固定，不能使用受注册表影响的 mimetypes.guess_type。
    headers["Content-Type"] = {
        ".js": "application/javascript; charset=utf-8", ".json": "application/json; charset=utf-8",
        ".wasm": "application/wasm", ".png": "image/png", ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg", ".webp": "image/webp", ".wav": "audio/wav",
        ".mp3": "audio/mpeg", ".ogg": "audio/ogg",
    }.get(path.suffix.lower(), "application/octet-stream")
    headers["Content-Length"] = str(len(body))
    headers["Access-Control-Allow-Origin"] = "*"
    headers["X-Content-Type-Options"] = "nosniff"
    headers["Cache-Control"] = "no-store"
    return Response(200, "OK", headers, body)




def _dispatch(method: str, args: dict, preview=False) -> dict:
    # 按白名单派发到 Bridge。不在白名单直接失败，不静默兜底。
    if method not in RPC_METHODS:
        return {"ok": False, "error": f"方法不允许或不存在：{method}"}
    if method == 'mobile_pairing':
        if preview:
            return {"ok": False, "error": "配对需要桌面授权"}
        try:
            return {"ok": True, "result": HOST.bridge.mobile_pairing(**args)}
        except (ValueError, OSError, RuntimeError) as exc:
            return {"ok": False, "error": str(exc)}
    if method in {'agent_cards_workspace', 'learning_workspace', 'learning_action'} and preview:
        return {'ok': False, 'error': '学习记录需要桌面授权'}
    if method in {'load_companion_diary', 'set_companion_diary_consent'} and preview:
        return {'ok': False, 'error': '陪伴日记需要当前桌面工作区授权'}
    if method == 'today_board' and preview:
        return {"ok": False, "error": "个人看板需要桌面工作区"}
    if method == 'collaboration_action' and preview:
        try: return {'ok': True, 'result': HOST.collaboration.action(args.get('action'), readonly=True)}
        except Exception as exc: return {'ok': False, 'error': str(exc)}
    fn = getattr(HOST.bridge, method, None)
    if fn is None:
        return {"ok": False, "error": f"Bridge 无此方法：{method}"}
    try:
        target = fn
        def fn(**kwargs):
            from desk_companion.observability.agent_debug import context
            with context(session=HOST.state.session_id, channel="backend",usage_channel="local"):
                return target(**kwargs)
        if method.startswith(("account_","personalization_","terminal_","project_","calendar_reminder_","task_completion_")) or method in {"connection_status", "github_account_dialog", "load_personal_usage","load_onboarding", "complete_onboarding", "save_onboarding_progress", "tebb_operation", "workflow_authoring", "check_automation_execution","load_local_calendar", "change_local_calendar", "calendar_sync_step", "load_schedule", "change_schedule", "load_schedule_week", "load_schedule_month", "inspect_schedule_event", "load_work_board", "change_work_item", "compress_context", "load_chat_log", "load_memory", "load_companion_diary", "set_companion_diary_consent",
                      "load_notebook", "new_notebook", "save_notebook_note", "write_personal_note", "delete_notebook_note",
                      "export_notebook_markdown", "export_notebook_feishu", "open_notebook_file",
                      "reveal_notebook_file", "delete_notebook_file",
                      "summarize_notebook",
                      "load_knowledge", "save_knowledge", "download_knowledge", "delete_model",
                      "add_knowledge", "delete_knowledge", "rebuild_knowledge", "ask_knowledge", "material_operation",
                      "load_board", "create_agenda", "delete_agenda", "delete_task", "read_calendar_proposal",
                      "generate_week_review", "write_today_summary_doc", "write_week_review_doc",
                      "list_automation_jobs", "save_automation_job", "delete_automation_job", "run_automation_job", "automation_workflow",
                      "execution_inspect", "agent_evaluation", "agent_self_test", "development_team", "agent_cards_workspace", "learning_workspace", "learning_action", "today_board", "load_collaboration", "collaboration_action", "get_report_chart", "project_workspace", "check_updates", "list_agent_tasks", "get_agent_task", "cancel_agent_task", "continue_agent_task", "save_agent_task_settings", "load_task_progress",
                      "list_debug_calls", "get_debug_call", "set_debug_recording", "explain_debug_call", "load_context_debug", "save_context_capacity", "memory_debug",
                      "load_model_network", "save_model_network", "load_search_settings", "save_search_settings", "test_search",
                      "load_video_settings", "save_video_settings", "list_task_videos", "export_task_video",
                      "load_wiki_connection", "save_wiki_connection",
                      "load_news", "save_news_settings", "check_news_targets", "run_news",
                      "load_feishu_agent", "start_feishu_agent", "stop_feishu_agent",
                      "list_feishu_agent_profiles", "save_feishu_agent_settings",
                      "update_feishu_agent_credentials", "check_feishu_agent_connection",
                      "pick_local_sources", "stage_local_sources", "read_local_source", "cancel_local_source_request", "list_feishu_docs"}:
            result = fn(**args) if args else fn()
        else:
            # 桌面数据操作仍串行；Agent 的共享写入也与界面修改互斥。
            with HOST.turn_lock:
                mutating = {"add_fact", "update_fact", "delete_fact", "delete_memory_turn", "clear_chat"}
                if method in mutating:
                    from desk_companion.infrastructure.resource_lock import WRITES
                    with WRITES:
                        result = fn(**args) if args else fn()
                else:
                    result = fn(**args) if args else fn()
        return {"ok": True, "result": result}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


async def _handler(ws):
    from urllib.parse import parse_qs, urlsplit
    req_path = ws.request.path if ws.request else ""
    parts = urlsplit(req_path)
    from desk_companion.collaboration.collaboration_access import preview_allowed
    from desk_companion.collaboration.service import METHODS as COLLABORATION_METHODS
    preview = parts.path == "/collaboration"
    stream = parts.path == "/stream"
    token = parse_qs(parts.query).get("token", [""])[0]
    origin = ws.request.headers.get("Origin", "") if ws.request else ""
    desktop_token = not TOKEN or hmac.compare_digest(token.encode(), TOKEN.encode())
    if preview:
        authorized = preview_allowed(token, origin)
    elif stream:
        authorized = desktop_token or preview_allowed(token, origin)
    else:
        authorized = parts.path == "/ws" and desktop_token
    if not authorized:
        await ws.close(code=4401, reason="bad token")
        return
    if stream:
        await _handle_stream(ws, None if desktop_token else lambda: preview_allowed(token, origin))
        return
    async for raw in ws:
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            await ws.send(json.dumps({"type": "error", "data": "非法 JSON"}))
            continue
        mtype = msg.get("type")
        if preview and (not preview_allowed(token, origin) or mtype != "rpc" or msg.get("method") not in COLLABORATION_METHODS):
            await ws.send(json.dumps({"type": "error", "data": "此浏览器连接仅允许有效期内的协作聊天操作。"}))
            continue
        if mtype == "rpc":
            method = str(msg.get("method", ""))
            args = msg.get("args") or {}
            # 数据方法可能有阻塞 IO（飞书/GitHub），丢线程池不堵事件循环
            res = await asyncio.to_thread(_dispatch, method, args, preview)
            try:
                await ws.send(json.dumps({"type": "rpc_result", "id": msg.get("id"), "result": res}))
            except ConnectionClosed:
                return  # The operation finished; a disconnected caller must read its result again.
        elif mtype == "chat":
            await _handle_chat(ws, msg)
        elif mtype == "notebook":
            await _handle_notebook(ws, msg)
        elif mtype == "work_board_subscribe":
            await _watch_work_board(ws)
            return
        else:
            await ws.send(json.dumps({"type": "error", "data": f"未知消息类型：{mtype}"}))


async def _watch_work_board(ws) -> None:
    loop = asyncio.get_running_loop()
    changed = asyncio.Event()

    def notify():
        try:
            loop.call_soon_threadsafe(changed.set)
        except RuntimeError:
            pass  # The connection's loop has already closed.

    async def send():
        while True:
            await changed.wait()
            changed.clear()
            await ws.send('{"type":"work_board_changed"}')

    unsubscribe = HOST.work_board.subscribe_changes(notify)
    changed.set()  # Subscribe before telling the page to read the initial snapshot.
    sender = asyncio.create_task(send())
    try:
        await ws.wait_closed()
    finally:
        unsubscribe()
        sender.cancel()
        await asyncio.gather(sender, return_exceptions=True)


async def _handle_stream(ws, preview_allowed=None) -> None:
    # 协作正文推送：任务回调在读取线程触发，转回事件循环后按 run 合并为最新累计文本。
    loop = asyncio.get_running_loop()
    pending: dict[str, tuple[str, int, int]] = {}
    wake = asyncio.Event()
    closed = False

    def queue_text(run_id, text, attempt, seq):
        previous = pending.get(run_id)
        if previous and (attempt, seq) <= previous[1:]:
            return
        pending[run_id] = text, attempt, seq
        wake.set()

    def publish(run_id, text, attempt, seq):
        if closed: return
        try: loop.call_soon_threadsafe(queue_text, run_id, text, attempt, seq)
        except RuntimeError:
            pass  # 事件循环已关闭，任务本身的写入不受影响。

    def mark_closed():
        nonlocal closed
        closed = True
        wake.set()

    async def watch_close():
        await ws.wait_closed()
        loop.call_soon_threadsafe(mark_closed)

    off = HOST.collaboration.subscribe_stream(publish)
    watcher = asyncio.create_task(watch_close())
    try:
        while True:
            await wake.wait()
            if closed: break
            wake.clear()
            frames = list(pending.items())
            pending.clear()
            for run_id, (text, attempt, seq) in frames:
                if preview_allowed is not None and not preview_allowed():
                    await ws.close(code=4401, reason="preview token expired")
                    return
                await ws.send(json.dumps({"type": "run_text", "data": {
                    "run": run_id, "text": text, "version": [attempt, seq],
                }}, ensure_ascii=False))
    except ConnectionClosed:
        pass
    finally:
        closed = True
        watcher.cancel()
        off()


async def _handle_chat(ws, msg: dict) -> None:
    # 流式对话：agent.run 阻塞跑在线程池，deltas 经线程安全队列回推 WS。
    try:
        sampling = parse_sampling(msg.get("sampling"))
    except RuntimeError as exc:
        await ws.send(json.dumps({"type": "error", "data": str(exc)}))
        return
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    session_id = HOST.state.session_id

    def delta_sink(piece: str) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, ("token", piece))

    def think_sink(piece: str) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, ("think", piece))

    def status_sink(text: str) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, ("status", text))

    def run() -> None:
        try:
            def knowledge_sink(payload: dict) -> None:
                loop.call_soon_threadsafe(
                    queue.put_nowait,
                    ("knowledge", json.dumps(payload, ensure_ascii=False)),
                )

            def callback(kind, data):
                if kind in {"token", "status", "think", "knowledge", "calendar_proposal", "done", "error"}:
                    if kind in {"knowledge","calendar_proposal"}:
                        data = json.dumps(data, ensure_ascii=False)
                    loop.call_soon_threadsafe(queue.put_nowait, (kind, data))
            task_id = HOST.tasks.submit(str(msg.get("text", "")), session_id,
                                        chips=msg.get("chips"), sampling=sampling,
                                        model_id=str(msg.get("model_id") or ""), knowledge=bool(msg.get("knowledge")),
                                        callback=callback)
            loop.call_soon_threadsafe(queue.put_nowait, ("task", task_id))
        except Exception as exc:
            loop.call_soon_threadsafe(queue.put_nowait, ("error", f"{type(exc).__name__}: {exc}"))

    asyncio.get_running_loop().run_in_executor(None, run)
    while True:
        kind, data = await queue.get()
        await ws.send(json.dumps({"type": kind, "data": data}))
        if kind in ("done", "error"):
            break


async def _handle_notebook(ws, msg: dict) -> None:
    try:
        sampling = parse_sampling(msg.get("sampling"))
    except RuntimeError as exc:
        await ws.send(json.dumps({"type": "error", "data": str(exc)}))
        return
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    connected = threading.Event()
    connected.set()

    def publish(kind, data):
        if connected.is_set():
            try:
                loop.call_soon_threadsafe(queue.put_nowait, (kind, data))
            except RuntimeError:
                pass  # A closed event loop cannot receive results; model cleanup still runs.

    def delta_sink(piece: str) -> None:
        publish('token', piece)

    def status_sink(text: str) -> None:
        publish('status', text)

    def run() -> None:
        try:
            from desk_companion.observability.agent_debug import context
            with context(session=str(msg.get("session_id") or ""), channel="notebook"):
                found = HOST.notebooks.run_notebook(
                    str(msg.get("session_id") or ""),
                    str(msg.get("text") or ""),
                    msg.get("doc_ids") if isinstance(msg.get("doc_ids"), list) else [],
                    sampling,
                    delta_sink,
                    status_sink,
                )
            if found['ok']:
                publish('done', json.dumps(dict(answer=found['answer'], cites=found['cites']), ensure_ascii=False))
            else:
                publish('error', found)
        except Exception as exc:
            publish('error', f'{type(exc).__name__}: {exc}')

    asyncio.get_running_loop().run_in_executor(None, run)
    try:
        while True:
            kind, data = await queue.get()
            frame = dict(type=kind, data=data)
            if kind == 'error' and isinstance(data, dict):
                frame.update(data=data['error'], result=data)
            await ws.send(json.dumps(frame, ensure_ascii=False))
            if kind in ('done', 'error'):
                break
    except ConnectionClosed:
        return
    finally:
        connected.clear()


async def scheduled_jobs(host, shutdown, pairing=None):
    """无头客户端也驱动本地定时器，不依赖旧宠物窗口 tick。"""
    async def periodic(action, interval=5):
        while not shutdown.is_set():
            try:await asyncio.to_thread(action)
            except Exception as exc:
                import logging
                logging.getLogger(__name__).warning('后台定时扫描未完成：%s',type(exc).__name__)
            try:await asyncio.wait_for(shutdown.wait(),interval)
            except asyncio.TimeoutError:pass
    from desk_companion.knowledge.wiki_sources import tick as wiki_tick
    actions = [lambda: wiki_tick(cancelled=shutdown.is_set), host.automation.tick, host.calendar_reminders.tick, host.personalization.tick]
    if pairing is not None:
        actions.extend([pairing.restore, pairing.relay_tick])
    await asyncio.gather(periodic(lambda: host.tick_companion_diary(shutdown.is_set), 60), *(periodic(action) for action in actions))


async def index_historical_calls(shutdown):
    from desk_companion.observability.agent_debug import backfill_summaries
    while not shutdown.is_set():
        try:
            if await asyncio.to_thread(backfill_summaries) < 100:
                return
        except Exception:
            import logging
            logging.getLogger(__name__).exception('历史调用索引将在下次启动时继续')
            return
        await asyncio.sleep(0.1)


async def main() -> None:
    global TOKEN, HOST, SHUTDOWN
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    auth = parser.add_mutually_exclusive_group()
    auth.add_argument("--token", default="")
    auth.add_argument("--token-file", help="Read the private RPC token from a service credential file")
    parser.add_argument("--resume-collaboration", action="store_true",
                        help="Start the persistent task scheduler without waiting for a desktop client")
    args = parser.parse_args()
    from desk_companion.observability.agent_debug import configure_process
    configure_process({"channel": "backend"})
    import secrets
    if args.token_file:
        from pathlib import Path
        TOKEN = Path(args.token_file).read_text(encoding='ascii').strip()
        if len(TOKEN) < 32 or not TOKEN.isprintable() or any(c.isspace() for c in TOKEN):
            parser.error("invalid RPC token file")
    else:
        TOKEN = args.token or secrets.token_urlsafe(32)
    os.environ["DESK_TERMINAL_PORT"] = str(args.port)
    os.environ["DESK_TERMINAL_TOKEN"] = TOKEN
    from desk_companion.infrastructure.runtime_instance import acquire_runtime
    acquire_runtime()
    HOST = HeadlessApp()
    SHUTDOWN = asyncio.Event()
    asyncio.create_task(asyncio.to_thread(HOST.feishu_agent.autostart))
    indexing = asyncio.create_task(index_historical_calls(SHUTDOWN))
    scheduler = asyncio.create_task(scheduled_jobs(HOST, SHUTDOWN, HOST.mobile_pairing))
    project_cleanup=None
    try:
        from types import SimpleNamespace
        from desk_companion.local_api.http_api import listening
        backend = SimpleNamespace(TOKEN=TOKEN, HOST=HOST, SHUTDOWN=SHUTDOWN,
                                  _dispatch=_dispatch, _pet_asset=_pet_asset, _news_cover=_news_cover, _handler=_handler)
        async with listening(backend, args.port, legacy=True):
            if args.resume_collaboration:
                # 云端重启后主动恢复调度，手机和电脑都可以保持离线。
                _ = HOST.collaboration
            print(f'local_api ready on 127.0.0.1:{args.port}', flush=True)
            await SHUTDOWN.wait()
    finally:
        SHUTDOWN.set()
        if HOST._mobile_pairing is not None:
            HOST._mobile_pairing.discovery.close()
            HOST._mobile_pairing.close()
        evaluation_cleanup=asyncio.create_task(asyncio.to_thread(HOST.bridge.shutdown_evaluations))
        HOST.personalization.request_stop()
        profile_cleanup=asyncio.create_task(asyncio.to_thread(HOST.personalization.shutdown))
        HOST.calendar_reminders.stop()
        if project_cleanup is None and HOST._project_environments is not None:
            HOST._project_environments.closed=True
            project_cleanup=asyncio.create_task(asyncio.to_thread(HOST._project_environments.shutdown))
        HOST.automation.stop()
        from desk_companion.knowledge.local_sources import cancel_all
        cancel_all()
        await asyncio.gather(scheduler, indexing)
        if HOST._tasks is not None:
            HOST._tasks.shutdown()
        if HOST._collaboration is not None:
            await asyncio.to_thread(HOST._collaboration.shutdown)
        from desk_companion.projects.terminal import manager
        await asyncio.to_thread(manager().shutdown)
        await asyncio.to_thread(HOST.feishu_agent.stop, False)
        evaluation_result=await evaluation_cleanup
        if not evaluation_result['complete']:
            import logging
            logging.getLogger(__name__).warning('评测资源仍在收尾，保留批次与未确认记录。')
        profile_result=await profile_cleanup
        if not profile_result['complete']:
            import logging
            logging.getLogger(__name__).warning('个人资料同步仍有待核对操作，已保留原账号回执。')
        if project_cleanup is not None:
            result=await project_cleanup
            if not result['ok']:
                import logging
                logging.getLogger(__name__).warning('项目退出清理尚未确认，保留原环境记录供下次核对。')


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    except InstanceInUse as exc:
        print(str(exc), flush=True)
        raise SystemExit(INSTANCE_EXIT_CODE)
