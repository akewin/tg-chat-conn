"""Leitura paginada de históricos pendentes. Nenhum recibo autoriza execução."""
import asyncio
import logging
import secrets
import time
from dataclasses import replace
from functools import partial

from telegram.ext import ApplicationHandlerStop, TypeHandler

from bot.i18n import background_language
from core.command_names import command_ref
from bot.desktop_ui import body_pages, quick_keys, styled
from bot.telegram_rich import content, send_rich
from bot.topic_recovery import binding, chain, digest, head, history_stamp, snapshot, FAILED
from bot.topic_sync import isolated
from bot.selection import account_proof
from core.desktop import Desktop, check_visible, conversation_text
from core.desktop_profiles import profile
from core.conversation_routes import verify_identity
from core.desktop_rpc import connect, DesktopError
from core.telegram_settings import forums, preferences

logger = logging.getLogger(__name__)


class WaitingAccount(DesktopError):
    """A sessão nativa difere da sessão autorizada para este tópico."""


class Changed(DesktopError):
    """O índice ou a revisão mudou desde a última página."""


def require(ok):
    if not ok:
        raise DesktopError(FAILED)


def progress(group):
    jobs = [r.get("audit", {}) for r in group["topics"].values() if r.get("recovery")]
    if not jobs:
        return []
    done = sum(bool(j.get("done")) for j in jobs)
    current = next((j for j in jobs if j.get("count") and not j.get("done")), None)
    size = 10 * done // len(jobs)
    lines = ["", "📚 Históricos · " + ("Pausado" if group.get("audit_pause") else "Verificação de origem"),
             "█" * size + "░" * (10 - size) + f" {100*done//len(jobs)}% · {done}/{len(jobs)} verificados"]
    if current:
        lines.append(f"📖 {current['count']}/{current['total']} turnos")
    waiting = sum(bool(j.get("retry")) for j in jobs)
    if waiting:
        lines.append(f"🕓 {waiting} aguardando nova tentativa · confira a conta do tópico")
    return lines + ["🔒 Envio depende da validação da conta do tópico."]


def advance(ids, old, page, stamp, limit):
    offset = old.get("count", 0)
    data = page["data"]
    require(data and len(data) <= limit and offset + len(data) <= len(ids))
    for item, expected in zip(data, ids[offset:]):
        require(item.get("itemsView") == "full" and isinstance(item.get("items"), list)
                and (item["id"], item["status"]) == expected)
    count = offset + len(data)
    cursor = page["nextCursor"]
    require((cursor is None and count == len(ids)) or
            (count < len(ids) and isinstance(cursor, str) and 0 < len(cursor) <= 2048
             and cursor != old.get("cursor")))
    return dict(stamp=stamp, count=count, total=len(ids), cursor=cursor, done=cursor is None,
                limit=min(56, limit + 2))


def restored_origin(before, tid, latest, stamp, restoration):
    """Aceitar só a mudança de horário observada na restauração desse arquivo."""
    request, restored = restoration
    original = request.check
    require(stamp == request.local_stamp and original.locked and not restored.locked
            and replace(restored, locked=True, modified=original.modified) == original
            and latest == original.view.turn_id and tid == original.view.thread_id
            and before[1] == (restored.path, *restored.file_id, restored.modified, restored.name))
    return before[0], (original.path, *original.file_id, original.modified, original.name)


async def inspect_page(forum, owner, row, *, display=False, cursor=None, activation=False, restoration=None):
    saved, marker = row["saved"], row["recovery"]
    tid = saved["thread_id"]
    old = row.get("audit", {})
    # Evitar iniciar processos autenticados para cada tópico quando o Desktop usa outro espaço.
    local = forum.desktop.isolated_topics
    if not local:
        async with connect() as proxy:
            active = await profile(forum.gate, owner, proxy)
        if not any(r.granted and r.tag == active.active and r.kind == active.workspace_type
                   and account_proof(forum.desktop, owner, forum.scope, r) == saved["account"]
                   for r in forum.desktop.routes(owner)):
            raise WaitingAccount(FAILED)
    service = await isolated(forum, owner, dict(saved, thread_id=None, tree=None))

    if local:
        service.native_topic = dict(tid=tid, fork=marker["fork"])

    async def origin():
        async with service._connection(owner) as (rpc, account):
            thread, view, anchor = await head(service, rpc, account, tid)
            require(snapshot(service, owner, forum.scope, view) == saved and anchor["fork"] == marker["fork"])
            return anchor, history_stamp(thread, reading=True)

    before = await origin()
    native = Desktop(service.project, False, gate=forum.gate, connector=partial(connect, history_page=True))
    async with (service._channel(service.route) if local else native.connector()) as rpc:
        identity_seen = await verify_identity(rpc, forum.gate, owner, service.route)
        if local:
            require(identity_seen.session == service.session)
        account = await profile(forum.gate, owner, rpc)
        require(account.number and account.active == service.route.tag and account.workspace_type == service.route.kind
                and (not local or account.session == service.session))

        async def identity():
            thread, view, anchor = await head(native, rpc, account, tid)
            require((anchor, history_stamp(thread, reading=True)) == before)
            return view.turn_id

        latest = await identity()
        ids = await chain(rpc, tid, "notLoaded")
        require(ids[0][0] == latest and any(digest(uid) == marker["turn"] for uid, _ in ids))
        # Só a restauração confirmada pode alterar o mtime sem invalidar uma auditoria.
        # Confira o arquivo atual e reconstrua a prova antiga com os mesmos IDs e estados.
        proof = before
        if restoration is not None:
            require(display and activation)
            proof = restored_origin(before, tid, latest, account.stamp, restoration)
        stamp = digest(repr((sorted(saved.items()), sorted(marker.items()), account.stamp, proof, ids)))
        if display:
            if not old.get("done") or stamp != old.get("stamp"):
                raise Changed(FAILED)
            _, turn, older = await native._read(rpc, tid, cursor)
            require((turn["id"], turn["status"]) in ids and (cursor or turn["id"] == latest))
            result = conversation_text(turn, structured=True), older
            if activation:
                result = latest, (None if local else account.session, before[1])
        else:
            limit = old.get("limit", 32)
            if stamp != old.get("stamp"):
                old = {}
            params = dict(threadId=tid, sortDirection="desc", itemsView="full", limit=limit)
            if old.get("cursor"):
                params["cursor"] = old["cursor"]
            page = await rpc.call("thread/turns/list", params)
            result = advance(ids, old, page, stamp, limit)
            del page
        require(await identity() == latest and (await profile(forum.gate, owner, rpc)).stamp == account.stamp)
    require(await origin() == before)
    return result


async def restart(forum, owner, key, topic, row):
    from bot.topic_recovery import progress_text, refresh_notice
    version = row["version"]
    require(binding(forum, owner, key, topic, version) == row)
    update(forum, owner, topic, row, {})
    if row["pin"]:
        try:
            await refresh_notice(forum, owner, key, topic, version)
        except Exception as exc:
            logger.warning("Atualização do fixado adiada (%s)", type(exc).__name__)
    latest = binding(forum, owner, key, topic, version)
    return ("🔄 A versão atual da conversa difere da última verificação. "
            "O bot precisa conferir o histórico novamente.\n\n" +
            progress_text(forum, owner, forum.group, latest))


async def show(forum, owner, key, topic, row, query, message):
    cursor, index = None, 0
    nav = forum.audit_nav
    if query:
        action = nav.get((topic, message.message_id, query.data))
        if not action or action[:2] != (key, row["version"]):
            return await query.answer(f"Abra {command_ref('history')} novamente.")
        cursor, index = action[2:]
        await query.answer("Conferindo a origem…")
    try:
        body, older = await inspect_page(forum, owner, row, display=True, cursor=cursor)
    except (DesktopError, TimeoutError, OSError, ValueError, KeyError, TypeError) as exc:
        if isinstance(exc, Changed):
            from bot.topic_recovery import report
            text = await restart(forum, owner, key, topic, row)
            return await report(forum, owner, key, topic, row, text)
        raise DesktopError("Leitura suspensa. Confira a conta vinculada e consulte /status no tópico.") from None
    pages = list(body_pages(body, 3100))
    part = pages[index]
    actions = {}
    if index:
        actions["⬅️ Parte anterior"] = cursor, index - 1
    if index + 1 < len(pages):
        actions["Parte seguinte ➡️"] = cursor, index + 1
    if older:
        actions["⏪ Turno anterior"] = older, 0
    actions["🔄 Último turno"] = None, 0
    keys = {label: "archiveview:" + secrets.token_hex(10) for label in actions}
    text = check_visible(f"📖 Histórico · {index+1}/{len(pages)}\n🔒 Somente leitura\n\n" + part.text)
    await forum.check(owner, key)
    require(binding(forum, owner, key, topic, row["version"]) == row)
    options = dict(chat_id=forum.chat, message_thread_id=topic, protect_content=forum.protect(owner),
                   reply_markup=quick_keys([[(k, v)] for k, v in keys.items()], "topic"))
    msg = await send_rich(forum.bot, content(text, part), **options)
    if msg is None:
        await forum.check(owner, key)
        require(binding(forum, owner, key, topic, row["version"]) == row)
        options["protect_content"] = forum.protect(owner)
        msg = await forum.bot.send_message(text=text, **options, **styled(text, body=part))
    require(msg.chat_id == forum.chat and msg.message_thread_id == topic)
    for label, action in actions.items():
        nav[topic, msg.message_id, "topic:" + keys[label]] = (key, row["version"], *action)
    while len(nav) > 64:
        del nav[next(iter(nav))]


def update(forum, owner, topic, row, state):
    group = forum.group
    topics = {**group["topics"], str(topic): dict(row, audit=state)}
    forum.save(owner, dict(group, topics=topics))


def candidates(groups):
    now = time.time()
    for group in groups:
        if (group.get("migration") or group.get("plain") or group.get("audit_pause")
                or (group.get("job") or {}).get("queue")):
            continue
        for number, row in group["topics"].items():
            state = row.get("audit", {})
            if row.get("recovery") and not state.get("done") and state.get("retry", 0) <= now:
                yield group, int(number), row


class AuditTick:
    pass


def schedule(app, root):
    # A tarefa só lê. O handler serializado reaplica todas as condições antes de gravar.
    waiting = {}

    async def handle(item, context):
        delay = 20
        try:
            task = app.bot_data.get("history_task")
            if task and not task.done():
                delay = 4
                return
            owner = root.gate.paired_user_id()
            if not owner or root.desktop.running or root.desktop.outbox.busy():
                return
            root.load(owner)
            prefs = preferences(root.gate, owner, root.scope)
            background_language(root.gate, root.scope, prefs)
            if not prefs.get("auto_restore", True):
                return
            groups = forums(prefs)
            if task:
                app.bot_data.pop("history_task")
                original, chat, key, topic, row, epoch = app.bot_data.pop("history_target")
                group = groups.get(chat)
                if (owner != original or not group or group["key"] != key or group.get("audit_pause")
                        or group.get("audit_epoch") != epoch):
                    return
                forum = root.target(owner, chat)
                await forum.check(owner, key)
                require(binding(forum, owner, key, topic, row["version"]) == row)
                state = task.result()
                if state.get("waiting"):
                    waiting[row["saved"]["account"]] = state["retry"]
                update(forum, owner, topic, row, state)
                total = state.get("total") or 1
                advanced = 10 * state.get("count", 0) // total > 10 * row.get("audit", {}).get("count", 0) // total
                if row.get("pin") and (state.get("done") or "audit" not in row or advanced):
                    from bot.topic_recovery import refresh_notice
                    await refresh_notice(forum, owner, key, topic, row["version"])
                delay = 4 if not state.get("retry") else 20
                return
            candidate = next((item for item in candidates(groups.values())
                              if waiting.get(item[2]["saved"]["account"], 0) <= time.time()), None)
            if candidate:
                group, topic, row = candidate
                forum = root.target(owner, group["chat"])
                await forum.check(owner, group["key"])
                require(binding(forum, owner, group["key"], topic, row["version"]) == row)
                app.bot_data["history_target"] = (owner, forum.chat, group["key"], topic, row, group.get("audit_epoch"))
                app.bot_data["history_task"] = asyncio.create_task(run_page(forum, owner, row))
                delay = 4
        except Exception as exc:
            logger.warning("Verificação de histórico adiada (%s)", type(exc).__name__)
        finally:
            if app.running:
                asyncio.get_running_loop().call_later(delay, app.update_queue.put_nowait, AuditTick())
        raise ApplicationHandlerStop

    app.add_handler(TypeHandler(AuditTick, handle), group=-3)
    app.update_queue.put_nowait(AuditTick())


async def run_page(forum, owner, row):
    try:
        return await inspect_page(forum, owner, row)
    except WaitingAccount:
        return dict(row.get("audit", {}), waiting=True, retry=int(time.time()) + 90)
    except Exception as exc:
        state = row.get("audit", {})
        logger.warning("Página de histórico adiada (%s)", type(exc).__name__)
        limit = state.get("limit", 32)
        if isinstance(exc, TimeoutError) or "muito grande" in str(exc):
            limit = max(1, limit // 2)
        return dict(state, waiting=False, limit=limit, retry=int(time.time()) + 600)
