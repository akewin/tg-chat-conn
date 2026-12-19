"""Conciliação de tópicos. O índice local só propõe mudanças ao conector."""
import asyncio
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

from telegram.error import BadRequest, RetryAfter

from bot.forum import TOPICS, title_forum, title_hash
from bot.selection import snapshot
from bot.topic_directory import seal
from bot.topic_sync import isolated
from core import security
from core.conversation_lock import writer_in_use
from core.desktop_rpc import DesktopError
from core.telegram_settings import forums, preferences

STALE = "Vínculo ou sessão alterados. Confira /topicos."
GRACE = 300


def index(project, tids):
    root = Path.home() / ".codex"
    path = root / "state_5.sqlite"
    if path.resolve(strict=True) != path or path.stat().st_nlink != 1:
        raise DesktopError(STALE)
    rows = {}
    project = project.resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        for tid in tids:
            row = db.execute("SELECT archived, name, cwd FROM threads WHERE id=?", (tid,)).fetchone()
            if row is None:
                rows[tid] = ("missing", None)
            elif row[0] in (0, 1) and row[2]:
                # O SQLite mantém o prefixo longo do Windows que o RPC remove.
                cwd = Path(row[2])
                if not cwd.is_absolute() or cwd.drive[-2:] != project.drive[-2:]:
                    continue
                try:
                    if cwd.samefile(project):
                        rows[tid] = ("archive" if row[0] else "active", row[1])
                except OSError:
                    continue
    return rows


def follows(forum, topic, row):
    original = forum.topic_names.get(topic)
    return (not row.get("custom_name") and row.get("title_hash")
            and (not original or title_hash(original) == row["title_hash"]))


def idle(forum, topic, row):
    req = forum.release_requests.get(topic)
    session = forum.sessions.get(topic)
    return (not (req and req.request.expires > time.monotonic())
            and not (session and (session.pending or session.service.running))
            and not forum.desktop.running and not forum.desktop.outbox.pending(row["saved"]["thread_id"]))


def guard(forum, owner, group, topic, row):
    security.policy.require()
    prefs = preferences(forum.gate, owner, forum.scope)
    current = forums(prefs).get(group["chat"])
    if (not prefs.get("auto_restore", True) or not current or current != forum.load(owner)
            or current["key"] != group["key"] or current.get("migration") or current.get("plain")
            or topic <= 1 or current["topics"].get(str(topic)) != row or not idle(forum, topic, row)):
        raise DesktopError(STALE)
    return current


async def verify(forum, owner, group, topic, row, expected):
    saved = row["saved"]
    tid = saved["thread_id"]
    guard(forum, owner, group, topic, row)
    service = await isolated(forum, owner, dict(saved, thread_id=None, tree=None))
    async with service._connection(owner) as (rpc, account):
        if expected[0] == "missing":
            # Ausência nas duas listagens não comprova exclusão.
            for archived in (False, True):
                cursor, seen = None, set()
                while True:
                    page = await service._list(rpc, cursor, limit=100, archived=archived)
                    if any(x["id"] == tid for x in page["data"]):
                        raise DesktopError(STALE)
                    cursor = page.get("nextCursor")
                    if not cursor:
                        break
                    if cursor in seen:
                        raise DesktopError(STALE)
                    seen.add(cursor)
        else:
            await service._visible(rpc, tid, archived=expected[0] == "archive")
            thread = (await rpc.call("thread/read", {"threadId": tid, "includeTurns": False}))["thread"]
            view = SimpleNamespace(thread_id=tid, session=thread.get("sessionId"), provider=thread.get("modelProvider"))
            if (thread.get("id") != tid or not service._in_scope(thread) or not view.session or not view.provider
                    or snapshot(service, owner, forum.scope, view) != saved
                    or expected[1] and thread.get("name") != expected[1]):
                raise DesktopError(STALE)
    await forum.check(owner, group["key"])
    if (await asyncio.to_thread(index, service.project, [tid])).get(tid) != expected:
        raise DesktopError(STALE)
    if expected[0] != "active" and await asyncio.to_thread(writer_in_use, tid):
        raise DesktopError(STALE)
    return guard(forum, owner, group, topic, row)


def store(forum, owner, group, topic, row, **changes):
    current = guard(forum, owner, group, topic, row)
    updated = dict(row, **changes)
    forum.save(owner, dict(current, topics={**current["topics"], str(topic): updated}))
    return updated


async def change(forum, owner, group, topic, row, expected):
    state, name = expected
    await verify(forum, owner, group, topic, row, expected)
    args = dict(chat_id=group["chat"], message_thread_id=topic)
    if state == "missing":
        await forum.private(owner, f"⚠️ Sessão não localizada\n\n🗂 {forum.group_name}\n💬 {forum.topic_name(topic)}"
                            "\n\nConfira no Desktop. O tópico foi preservado. Use /topicos → Gerenciar vínculos para revisar.")
        store(forum, owner, group, topic, row, missing_notice=secrets.token_hex(12))
        return
    if state == "archive":
        try:
            await forum.bot.close_forum_topic(**args)
        except BadRequest as exc:
            if "topic_not_modified" not in str(exc).lower().replace(" ", "_"):
                raise
            # Não assumir propriedade de um fechamento manual.
            store(forum, owner, group, topic, row, manual_closed=True)
            return
        store(forum, owner, group, topic, row, synced_closed=True, missing_notice=False)
        await forum.private(owner, f"📦 Conversa arquivada\n🗂 {forum.group_name}\n💬 {forum.topic_name(topic)}\n\nTópico fechado. Mensagens preservadas.")
    elif row.get("synced_closed"):
        try:
            await forum.bot.reopen_forum_topic(**args)
        except BadRequest as exc:
            if "topic_not_modified" not in str(exc).lower().replace(" ", "_"):
                raise
        store(forum, owner, group, topic, row, synced_closed=False, missing_notice=False)
        forum.indicators.touch(topic)
    elif name and follows(forum, topic, row) and title_hash(name) != row["title_hash"]:
        title = title_forum(name)
        prefix = row.get("indicator")
        label = f"{prefix} {title}" if prefix else title
        if len(label.encode("utf-16-le")) > 256:
            label, prefix = title, ""
        try:
            await forum.bot.edit_forum_topic(**args, name=label)
        except BadRequest as exc:
            if "not modified" not in str(exc).lower().replace("_", " "):
                raise
        store(forum, owner, group, topic, row, title_hash=title_hash(title), name_box=seal(title),
              from_codex=False, indicator=prefix or "", missing_notice=False)
        forum.topic_names[topic] = title
        if topic in forum.sessions:
            forum.sessions[topic].name = title
    else:
        store(forum, owner, group, topic, row, missing_notice=False)


async def step(forum, owner):
    group = forum.load(owner)
    now = time.monotonic()
    if (not group or group.get("plain") or group.get("migration") or not group["topics"]
            or now < getattr(forum, "life_pause", 0)):
        return
    rows = await asyncio.to_thread(index, forum.desktop.project,
                                   [r["saved"]["thread_id"] for r in group["topics"].values()])
    pending = getattr(forum, "life_pending", {})
    forum.life_pending = {}
    candidates = []
    for number, row in group["topics"].items():
        topic = int(number)
        item = rows.get(row["saved"]["thread_id"])
        if topic <= 1 or not item or not idle(forum, topic, row):
            continue
        state, name = item
        if state == "archive" and (row.get("synced_closed") or row.get("manual_closed")):
            continue
        if state == "missing" and row.get("missing_notice"):
            continue
        if state == "active" and not (row.get("synced_closed") or row.get("missing_notice") or
                name and follows(forum, topic, row) and title_hash(name) != row["title_hash"]):
            continue
        key = (group["key"], number, row["version"], state)
        if state != "active":
            started = forum.life_pending[key] = pending.get(key, now)
            if now - started < GRACE:
                continue
        candidates.append((topic, row, item))
    if candidates:
        pos = getattr(forum, "life_cursor", 0) % len(candidates)
        forum.life_cursor = pos + 1
        try:
            async with forum.indicators.lock:
                await change(forum, owner, group, *candidates[pos])
        except RetryAfter as exc:
            delay = exc.retry_after
            forum.life_pause = now + (delay.total_seconds() if hasattr(delay, "total_seconds") else delay)
            raise


async def review(forum, update, context, action, key, topic, version, token):
    from bot.desktop_panels import panel
    from bot.topic_sync import detached
    owner = update.effective_user.id
    row = forum.binding(owner, key, topic, version)
    group = forum.group
    args = key, topic, version, token
    if not token or token != row.get("missing_notice") or topic <= 1 or group.get("plain"):
        raise DesktopError(STALE)
    target = f"🗂 {forum.group_name}\n💬 {forum.topic_name(topic)}\n🔎 Final · {row['saved']['thread_id'][-8:]}"
    if action == "topics_life_review":
        return await panel(update, context, f"⚠️ Sessão não localizada\n\n{target}\n\n"
                           "Ausência não confirma exclusão. Confira o Desktop antes de decidir.",
                           [("Manter como está", TOPICS[1]),
                            ("📦 Confirmei a exclusão · fechar tópico", ("topics_life_close", *args)),
                            ("🔓 Desvincular", ("topics_remove", key, topic, version)),
                            ("🗑 Excluir tópico…", ("topics_life_warn", *args)), TOPICS])
    if action == "topics_life_warn":
        return await panel(update, context, f"🗑 Excluir definitivamente?\n\n{target}\n\n"
                           "Todas as mensagens deste tópico serão apagadas do Telegram. Não há como desfazer. "
                           "Isso não exclui uma conversa no Codex.",
                           [("Cancelar", TOPICS[1]), ("Excluir tópico e mensagens", ("topics_life_delete", *args))])
    if action not in ("topics_life_close", "topics_life_delete"):
        raise DesktopError(STALE)
    if action == "topics_life_delete":
        admin = await forum.bot.get_chat_member(group["chat"], forum.bot.id)
        if getattr(admin, "can_delete_messages", False) is not True:
            raise DesktopError("O bot precisa da permissão de excluir mensagens. Nada apagado.")
    await verify(forum, owner, group, topic, row, ("missing", None))
    params = dict(chat_id=group["chat"], message_thread_id=topic)
    if action == "topics_life_close":
        if not row.get("synced_closed") and not row.get("manual_closed"):
            await forum.bot.close_forum_topic(**params)
            store(forum, owner, group, topic, row, manual_closed=True)
        text = "📦 Tópico fechado. Mensagens preservadas."
    else:
        await forum.bot.delete_forum_topic(**params)
        current = guard(forum, owner, group, topic, row)
        forum.save(owner, detached(current, str(topic)))
        if topic in forum.sessions:
            forum.sessions.pop(topic).clear()
        forum.topic_names.pop(topic, None)
        forum.linked_titles.pop(topic, None)
        text = "Tópico excluído do Telegram."
    await panel(update, context, text, [TOPICS])
