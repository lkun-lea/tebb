"""Account-scoped read-only mirror of authorized Feishu Wiki spaces."""

from collections import deque
from contextlib import closing
import hashlib
import json
import sqlite3
import threading
import time

from desk_companion.infrastructure.paths import data_root
from desk_companion.integrations.feishu.feishu_access import connection_id
from desk_companion.integrations.feishu.feishu_auth import verified_user_identity
from desk_companion.integrations.feishu.wiki_connection import cli

_lock = threading.Lock()
_next = {}
_status = {}
_catalog = {}
_last_sync = {}


def principal():
    session = connection_id()
    if not session:
        raise PermissionError("当前 tebb 账号未连接飞书")
    try:
        identity = verified_user_identity()
    except RuntimeError:
        from desk_companion.integrations.feishu.feishu_auth import feishu_status

        status = feishu_status(timeout=8)
        if status.get("token_expired"):
            raise PermissionError("飞书用户授权已过期，请重新授权") from None
        raise
    fingerprint = hashlib.sha256(
        json.dumps([identity[k] for k in ("brand", "app_id", "open_id")]).encode()
    ).hexdigest()
    # A machine-wide CLI login can switch without a tebb logout. A connection
    # generation may only ever read the principal it first verified.
    from desk_companion.infrastructure.resource_lock import ResourceLock
    from desk_companion.infrastructure.storage import atomic_write

    path = data_root() / "memory" / "wiki_sources" / "connection.json"
    with ResourceLock("wiki-source-identity"):
        pin = json.loads(path.read_text("utf8")) if path.exists() else {}
        if pin.get("session") == session and pin.get("principal") != fingerprint:
            raise PermissionError("本机飞书用户已切换，请在当前 tebb 账号重新授权")
        if pin.get("session") != session and connection_id() == session:
            atomic_write(path, {"session": session, "principal": fingerprint})
    if connection_id() != session:
        raise PermissionError("飞书账号已切换")
    return session, fingerprint


def database(key):
    folder = data_root() / "memory" / "wiki_sources"
    folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(folder / (key + ".sqlite3"), timeout=15)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS spaces(id TEXT PRIMARY KEY,title TEXT NOT NULL,label TEXT DEFAULT '',task TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS docs(node TEXT PRIMARY KEY,space TEXT,title TEXT,object TEXT,version TEXT,digest TEXT,body TEXT);
        CREATE TABLE IF NOT EXISTS paused(space TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS meta(last_sync INTEGER, unreadable INTEGER);
        CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(title,body,tokenize='trigram');
    """)
    return db


def pages(command, field):
    cursor = ""
    seen = set()
    while True:
        args = command + (["--page-token", cursor] if cursor else [])
        page = cli({}, args, timeout=30)
        rows = page[field]
        if not isinstance(rows, list) or not isinstance(page.get("has_more"), bool):
            raise ValueError("飞书分页字段缺失")
        yield from rows
        if not page["has_more"]:
            return
        cursor = page.get("page_token")
        if not cursor or cursor in seen:
            raise ValueError("飞书分页未完成")
        seen.add(cursor)


def body(token):
    # Empty published documents are valid and may later acquire content.
    result = cli(
        {},
        [
            "docs",
            "+fetch",
            "--doc",
            token,
            "--doc-format",
            "markdown",
            "--detail",
            "simple",
        ],
    )
    text = result["document"]["content"]
    if not isinstance(text, str):
        raise ValueError("飞书正文缺少内容字段")
    return text


def sync(db, discovered=None, check=None):
    spaces, nodes = set(), set()
    unavailable = 0
    for space in (
        discovered
        if discovered is not None
        else pages(["wiki", "+space-list"], "spaces")
    ):
        sid, title = space["space_id"], space["name"]
        if not sid or not title:
            raise ValueError("知识空间缺少标识或标题")
        if sid in spaces:
            continue
        spaces.add(sid)
        db.execute(
            "INSERT INTO spaces(id,title) VALUES(?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title",
            (sid, title),
        )
        if db.execute("SELECT 1 FROM paused WHERE space=?", (sid,)).fetchone():
            continue
        parents = deque([""])
        visited = set()
        while parents:
            if check:
                check()
            parent = parents.popleft()
            args = ["wiki", "+node-list", "--space-id", sid]
            if parent:
                args += ["--parent-node-token", parent]
            for row in pages(args, "nodes"):
                node = row["node_token"]
                if not node or str(row["space_id"]) != sid:
                    raise ValueError("节点归属未核实")
                if node in visited:
                    continue
                visited.add(node)
                if row["has_child"] and row["node_type"] != "shortcut":
                    parents.append(node)
                if row["obj_type"] != "docx":
                    continue
                if check:
                    check()
                obj, name = row["obj_token"], row["title"]
                version = str(row.get("obj_edit_time") or "")
                old = db.execute(
                    "SELECT rowid,* FROM docs WHERE node=?", (node,)
                ).fetchone()
                # Recheck read permission even for identical metadata.
                try:
                    content = body(obj)
                except Exception as exc:
                    from desk_companion.integrations.feishu.feishu_connection import (
                        classify,
                    )

                    if classify(exc).kind not in {"permission"}:
                        raise
                    unavailable += 1
                    continue
                nodes.add(node)
                digest = hashlib.sha256(content.encode()).hexdigest()
                if old and (
                    old["space"],
                    old["title"],
                    old["object"],
                    old["digest"],
                ) == (sid, name, obj, digest):
                    continue
                if old:
                    db.execute("DELETE FROM search WHERE rowid=?", (old["rowid"],))
                db.execute(
                    "INSERT OR REPLACE INTO docs VALUES(?,?,?,?,?,?,?)",
                    (node, sid, name, obj, version, digest, content),
                )
                db.execute(
                    "INSERT INTO search(rowid,title,body) SELECT rowid,title,body FROM docs WHERE node=?",
                    (node,),
                )
    for row in db.execute("SELECT node,rowid FROM docs").fetchall():
        if row["node"] not in nodes:
            db.execute("DELETE FROM search WHERE rowid=?", (row["rowid"],))
            db.execute("DELETE FROM docs WHERE node=?", (row["node"],))
    for row in db.execute("SELECT id FROM spaces").fetchall():
        if row["id"] not in spaces:
            db.execute("DELETE FROM spaces WHERE id=?", (row["id"],))
    db.execute("DELETE FROM meta")
    db.execute("INSERT INTO meta VALUES(?,?)", (int(time.time()), unavailable))


def tick(force=False, cancelled=None):
    session = connection_id()
    if not session or (not force and time.monotonic() < _next.get(session, 0)):
        return
    if not _lock.acquire(blocking=False):
        return
    try:
        _status[session] = "正在同步"
        verified, key = principal()
        if verified != session:
            raise PermissionError()
        spaces = list(pages(["wiki", "+space-list"], "spaces"))
        catalog = {s["space_id"]: s["name"] for s in spaces}
        if not all(catalog) or not all(catalog.values()):
            raise ValueError("空间信息不完整")
        if principal() != (session, key):
            raise PermissionError()
        _catalog[session] = (key, catalog)
        with closing(database(key)) as db, db:

            def check():
                if connection_id() != session or (cancelled and cancelled()):
                    raise InterruptedError()

            sync(db, spaces, check)
            if principal() != (session, key):
                raise PermissionError()
        _last_sync[session] = int(time.time())
        _status[session] = "已同步"
        _next[session] = time.monotonic() + 600
    except Exception as exc:
        from desk_companion.integrations.feishu.feishu_connection import classify

        reason = classify(exc).kind
        if isinstance(exc, PermissionError):
            reason = (
                str(exc)
                if str(exc)
                in {
                    "飞书用户授权已过期，请重新授权",
                    "本机飞书用户已切换，请在当前 tebb 账号重新授权",
                }
                else "请重新连接当前飞书账号"
            )
        elif isinstance(exc, (ValueError, KeyError)):
            reason = "远端字段不完整"
        _status[session] = (
            "同步未完成，已暂停正文检索。请核对用户授权及网络连接（" + reason + "）"
        )
        _next[session] = time.monotonic() + 60
    finally:
        _lock.release()


def operation(payload):
    action = payload["action"]
    session = connection_id()
    if action == "wiki_refresh":
        threading.Thread(target=tick, args=(True,), daemon=True).start()
    status = _status.get(session, "等待授权后同步" if not session else "等待同步")
    result = dict(
        ok=True, status=status, last_sync=_last_sync.get(session), spaces=[], matches=[]
    )
    if not session or session not in _catalog:
        return result
    verified, key = principal()
    if verified != session:
        raise PermissionError("账号已切换")
    pinned, catalog = _catalog[session]
    if key != pinned:
        raise PermissionError("账号身份已变化")
    if status != "已同步":
        if action in {"wiki_pause", "wiki_resume", "wiki_label"}:
            raise RuntimeError("请在同步完成后修改范围")
        result["spaces"] = [
            dict(id=sid, title=name, documents=None) for sid, name in catalog.items()
        ]
        return result
    with closing(database(key)) as db, db:
        if (
            action in {"wiki_pause", "wiki_resume", "wiki_label"}
            and payload.get("space_id") not in catalog
        ):
            raise ValueError("空间不在当前授权范围")
        if action == "wiki_pause":
            sid = payload["space_id"]
            db.execute("INSERT OR IGNORE INTO paused VALUES(?)", (sid,))
            db.execute(
                "DELETE FROM search WHERE rowid IN (SELECT rowid FROM docs WHERE space=?)",
                (sid,),
            )
            db.execute("DELETE FROM docs WHERE space=?", (sid,))
        elif action == "wiki_resume":
            db.execute("DELETE FROM paused WHERE space=?", (payload["space_id"],))
            _next[session] = 0
        if action == "wiki_label":
            db.execute(
                "UPDATE spaces SET label=?,task=? WHERE id=?",
                (
                    str(payload.get("label", ""))[:200],
                    str(payload.get("task", ""))[:200],
                    payload["space_id"],
                ),
            )
        result["spaces"] = [
            dict(r)
            for r in db.execute(
                "SELECT s.*,EXISTS(SELECT 1 FROM paused WHERE space=s.id) AS paused,count(d.node) AS documents FROM spaces s LEFT JOIN docs d ON s.id=d.space GROUP BY s.id ORDER BY s.title,s.id"
            )
        ]
        meta = db.execute("SELECT * FROM meta").fetchone()
        if meta:
            result.update(dict(meta))
        term = str(payload.get("query", "")).strip()[:200]
        if term:
            args = []
            where = []
            for field in ("space_id", "task"):
                if payload.get(field):
                    where.append(("s.id" if field == "space_id" else "s.task") + "=?")
                    args.append(payload[field])
            if len(term) >= 3:
                where.append(
                    "d.rowid IN (SELECT rowid FROM search WHERE search MATCH ?)"
                )
                args.append('"' + term.replace('"', '""') + '"')
            else:
                where.append("(instr(d.body,?)>0 OR instr(d.title,?)>0)")
                args.extend([term, term])
            sql = (
                "SELECT d.node,d.space,d.title,d.body,s.title AS space_title FROM docs d JOIN spaces s ON s.id=d.space WHERE "
                + " AND ".join(where)
                + " LIMIT 20"
            )
            for row in db.execute(sql, args):
                hit = dict(row)
                content = hit.pop("body")
                pos = max(0, content.casefold().find(term.casefold()) - 80)
                result["matches"].append({**hit, "excerpt": content[pos : pos + 500]})
    return result
