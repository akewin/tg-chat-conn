"""Avisos de disponibilidade. Nenhum pedido contém texto ou permissão para criar um turno."""
import asyncio
import logging
from dataclasses import dataclass, field
import secrets
import time

from telegram.ext import ApplicationHandlerStop, TypeHandler

from bot.i18n import background_language
from core.command_names import command_ref, instructions
from bot.conversation_accounts import track
from bot.desktop_ui import quick_keys
from bot.selection import restore_snapshot, snapshot
from core import security
from core.conversation_lock import writer_in_use
from core.conversation_routes import project_key
from core.desktop_rpc import DesktopError
from core.telegram_settings import forums, preferences, save_watch
from core.usage_profiles import scope_for

logger = logging.getLogger(__name__)
ACTIVE = ("🔔 Acompanhamento ativo\n\nVou avisar quando a conversa original estiver livre e verificada, "
          "mesmo após reiniciar o bot.\n\nAguarde a liberação pelo PC sem arquivar. "
          "Nenhuma mensagem será reenviada.\n\nUse /atualizar para conferir ou /cancelar_aviso para parar.")
STOPPED = "🔕 Acompanhamento encerrado. Nenhuma mensagem foi enviada ao Codex."
STALE = "O vínculo ou o pedido mudou. Use /atualizar."


def change(service, owner, saved, *, group=None, topic=None, cancel=False, nonce=None):
    security.policy.require()
    scope = scope_for(service.gate, owner)
    key = f'{group["chat"]}:{topic}' if group else "private:" + saved["thread_id"]
    values = preferences(service.gate, owner, scope)
    old = values.get("release_watches", {}).get(key)
    item = dict(key=key, saved=saved, project=project_key(service.project))
    if group:
        row = group["topics"][str(topic)]
        if forums(values).get(group["chat"]) != group:
            raise DesktopError(instructions(STALE))
        item.update(chat=group["chat"], group=group["key"], topic=topic, version=row["version"])
    if cancel:
        if nonce and (not old or old["nonce"] != nonce):
            raise DesktopError(instructions(STALE))
        if old:
            save_watch(service.gate, owner, scope, key, old, None)
        return None
    if old and all(old.get(k) == v for k, v in item.items()):
        return old["nonce"]
    item["nonce"] = secrets.token_hex(12)
    save_watch(service.gate, owner, scope, key, old, item)
    return item["nonce"]


@dataclass(frozen=True, repr=False)
class HeldReview:
    source: int
    text: str = field(repr=False)
    started: float


def hold_for_recovery(forum, owner, topic, row, message, started):
    from bot.desktop_panels import PAGE_TTL
    from core.desktop import check_visible
    key = f"{forum.chat}:{topic}"
    item = preferences(forum.gate, owner, forum.scope).get("release_watches", {}).get(key)
    if (not item or item["saved"] != row["saved"] or item["version"] != row["version"]
            or not matches(forum.group, item)):
        return False
    nonce = item["nonce"]
    held = HeldReview(message.message_id, check_visible(message.text), started)
    forum.held_reviews[nonce] = held

    def expire():
        current = forum.held_reviews.get(nonce)
        if current and current.started == started:
            forum.held_reviews.pop(nonce, None)

    asyncio.get_running_loop().call_later(max(0, PAGE_TTL - (time.monotonic() - started)), expire)
    return True


def automatic(service, owner, saved, *, group=None, topic=None):
    """Somente após ação do usuário. Uma consulta de status nunca reativa um aviso cancelado."""
    if not saved or not saved.get("thread_id"):
        raise DesktopError(instructions(STALE))
    if not preferences(service.gate, owner, scope_for(service.gate, owner)).get("auto_restore", True):
        return "🔕 Aviso desativado · ative a retomada em Permissões no privado."
    change(service, owner, saved, group=group, topic=topic)
    return f"🔔 Vou avisar quando estiver livre e verificada. Para parar, use {command_ref('unwatch')}."


async def blocked(forum, owner, group, topic, row, status=None, *, cancelled=None):
    from core.lock_diagnostics import diagnosis
    detail = await diagnosis(row["saved"]["thread_id"], status)
    current = await forum.check(owner, group["key"])
    if current != group or forum.binding(owner, group["key"], topic, row["version"]) != row:
        raise DesktopError(instructions(STALE))
    if cancelled and cancelled():
        return STOPPED
    notice = automatic(forum.desktop, owner, row["saved"], group=current, topic=topic)
    return detail + "\n\nNão arquive a conversa.\n" + notice


async def private(update, context, panel, view, nonce=None, *, cancel=False):
    owner = update.effective_user.id
    service = context.bot_data["desktop"]
    if not service.route:
        raise DesktopError(f"Selecione uma conta autorizada em {command_ref('accounts')} e abra a conversa em {command_ref('chats')}.")
    if (not view or context.user_data.get("link") is not view
            or context.user_data.get("selected") != view.thread_id
            or view.stamp != (service.route.tag, service.session)):
        raise DesktopError(instructions(STALE))
    context.user_data.pop("target", None)
    saved = snapshot(service, owner, scope_for(service.gate, owner), view)
    token = change(service, owner, saved, cancel=cancel or bool(nonce), nonce=nonce)
    buttons = [("🔄 Verificar agora", ("read", view.thread_id, None, 0, view))]
    if token:
        buttons.append(("🔕 Cancelar acompanhamento", ("cancel_notify", view, token)))
    await panel(update, context, instructions(ACTIVE) if token else STOPPED, buttons)


async def group_request(forum, owner, group, topic, query, command):
    row = group["topics"][str(topic)]
    cancel = command == "/unwatch"
    nonce = None
    if query:
        cancel = query.data.startswith("topic:unwatch:")
        if cancel:
            nonce = query.data.split(":")[-1]
            if len(nonce) != 24:
                return await query.answer(instructions(STALE))
        elif query.data != "topic:notify:" + row["version"]:
            return await query.answer(instructions(STALE))
        await query.answer()
    previous = preferences(forum.gate, owner, forum.scope).get("release_watches", {}).get(f"{forum.chat}:{topic}")
    token = change(forum.desktop, owner, row["saved"], group=group, topic=topic, cancel=cancel, nonce=nonce)
    if cancel and previous:
        forum.held_reviews.pop(previous["nonce"], None)
    if token:
        forum.release_requests.pop(topic, None)
    forum.release_watches.pop(topic, None)
    forum.recovery_due.pop(topic, None)
    if topic in forum.sessions:
        forum.sessions[topic].stop_short_watch = True
    keyboard = quick_keys([[("🔕 Cancelar acompanhamento", "unwatch:" + token)]], "topic") if token else None
    await forum.check(owner, group["key"])
    if forum.binding(owner, group["key"], topic, row["version"]) != row:
        raise DesktopError(instructions(STALE))
    from bot.desktop_ui import styled
    from bot.telegram_rich import content, send_rich
    text = instructions(ACTIVE) if token else STOPPED
    options = dict(chat_id=forum.chat, message_thread_id=None if group.get("plain") else topic, reply_markup=keyboard)
    if not await send_rich(forum.bot, content(text), protect_content=forum.protect(owner), **options):
        await forum.check(owner, group["key"])
        if forum.binding(owner, group["key"], topic, row["version"]) != row:
            raise DesktopError(instructions(STALE))
        await forum.bot.send_message(text=text, protect_content=forum.protect(owner), **options, **styled(text))


def matches(group, item):
    row = (group or {}).get("topics", {}).get(str(item["topic"]))
    return (row and group["key"] == item["group"] and group["project"] == item["project"]
            and row["saved"] == item["saved"] and row["version"] in (item["version"], item["nonce"]))


def require_current(forum, owner, item):
    security.policy.require()
    values = preferences(forum.gate, owner, forum.scope)
    if (forum.gate.paired_user_id() != owner or not values.get("auto_restore", True)
            or values.get("release_watches", {}).get(item["key"]) != item
            or project_key(forum.desktop.project) != item["project"]
            or forum.desktop.running or forum.desktop.outbox.pending(item["saved"]["thread_id"])):
        raise DesktopError(instructions(STALE))
    if "chat" in item:
        current = forums(values).get(item["chat"])
        if not matches(current, item) or current.get("migration") or current != forum.group:
            raise DesktopError(instructions(STALE))


async def inspect(app, root, owner, item):
    from bot.topic_recovery import recover
    from bot.desktop_ui import send_panel
    from core.telegram_settings import copy_allowed

    saved = item["saved"]
    tid = saved["thread_id"]
    topic = item.get("topic")
    forum = root.target(owner, item["chat"]) if topic else root
    forum.load(owner)
    require_current(forum, owner, item)
    if topic:
        group = await forum.check(owner, item["group"])
        row = group["topics"][str(topic)]
        if row.get("recovery"):
            if not row.get("audit", {}).get("done") or group.get("audit_pause"):
                return
            await recover(forum, owner, item["group"], topic, row["version"], watch=item)
            require_current(forum, owner, item)
            row = forum.group["topics"][str(topic)]
            if row.get("recovery"):
                return
    service = forum.desktop.topic_session(None)
    if topic:
        service.configure_topic(row)
    started = time.monotonic()
    view, title = await restore_snapshot(service, owner, forum.scope, saved, private=False)
    if not service.route or view.method != "turn/start" or view.availability != "available":
        return
    require_current(forum, owner, item)
    if topic:
        await forum.check(owner, item["group"])
        require_current(forum, owner, item)
        session = forum.session(owner, forum.group, topic)
        if session.pending and session.pending[2] is not None:
            return  # Não substituir uma confirmação que já autoriza o próximo turno.
        session.use(service.route, service.session, view, title)
        await session.pin(force=True, started=started)
    else:
        state = app.user_data.get(owner, {})
        previous = state.get("link")
        if (previous and previous.thread_id == tid and previous.stamp == view.stamp
                and snapshot(root.desktop, owner, root.scope, previous) == saved and not state.get("target")):
            state.update(link=view, active_name=title, restored_at=int(time.time()))
            await app.bot_data["active_pin"].update(owner, view, title, started=started)
    if await asyncio.to_thread(writer_in_use, tid):
        return
    require_current(forum, owner, item)
    if snapshot(service, owner, forum.scope, view) != saved:
        return
    if topic:
        held = session.pending and session.pending[2] is None
    else:
        actions = state.get("panel", (None, None, []))[2]
        held = previous and previous.thread_id == tid and actions and actions[0][0] == "review_draft"
    tip = ("📝 Toque em Revisar rascunho no painel anterior se ainda estiver válido. Nada foi enviado."
           if held else "Confira o último turno e o saldo antes de enviar. " +
           (f"Use {command_ref('refresh')} neste tópico." if topic else f"Abra a conversa em {command_ref('chats')}."))
    text = f"🟢 Conversa disponível\n\n💬 {title[:90]}\n👤 {service.route.title}\n\n{tip}"
    if topic:
        from bot.desktop_panels import PAGE_TTL
        from bot.turn_report import Delivery
        from telegram.error import BadRequest
        draft = forum.held_reviews.get(item["nonce"])
        if (draft and not session.pending and session.version == item["nonce"]
                and time.monotonic() - draft.started < PAGE_TTL):
            nonce = secrets.token_hex(12)
            keyboard = quick_keys([[("📝 Revisar rascunho", nonce + ":review"),
                                    ("Cancelar", nonce + ":cancel")]], "topic")
            try:
                mid = await session.post(text + "\n\n📝 Revise o pedido original antes de confirmar.",
                                         keyboard=keyboard, reply=draft.source)
            except BadRequest as exc:
                if "reply" not in str(exc).lower():
                    raise
                await session.post(text)
            else:
                session.keep(nonce, mid, None, draft.text, draft.source, Delivery(service.route.title, draft.started))
        else:
            await session.post(text)
        forum.held_reviews.pop(item["nonce"], None)
    else:
        await send_panel(app.bot, text, chat_id=owner, protect_content=not copy_allowed(root.gate, owner))
    save_watch(forum.gate, owner, forum.scope, item["key"], item, None)


async def check_locked_history(root, owner, item):
    """Uma trava não autoriza ativação. Revalidar só a prova de leitura."""
    from bot.history_audit import Changed, inspect_page, restart

    forum = root.target(owner, item["chat"])
    forum.load(owner)
    require_current(forum, owner, item)
    group = await forum.check(owner, item["group"])
    number = item["topic"]
    row = group["topics"][str(number)]
    if (not forum.desktop.isolated_topics or group.get("audit_pause")
            or not row.get("recovery") or not row.get("audit", {}).get("done")):
        return
    try:
        await inspect_page(forum, owner, row, display=True, activation=True)
    except Changed:
        current = await forum.check(owner, item["group"])
        require_current(forum, owner, item)
        if not current.get("audit_pause") and current["topics"].get(str(number)) == row:
            await restart(forum, owner, item["group"], number, row)


async def poll(app, root, due):
    security.policy.require()
    owner = root.gate.paired_user_id()
    if not owner or root.desktop.running:
        return
    root.load(owner)
    values = preferences(root.gate, owner, root.scope)
    background_language(root.gate, root.scope, values)
    watches = values.get("release_watches", {})
    if not values.get("auto_restore", True) or not watches:
        due.clear()
        return
    active = {item["nonce"] for item in watches.values()}
    for key in set(due) - active - {("audit", nonce) for nonce in active}:
        del due[key]
    groups = forums(values)
    now = time.monotonic()
    for item in sorted(watches.values(), key=lambda w: due.get(w["nonce"], 0)):
        nonce = item["nonce"]
        if due.get(nonce, 0) > now:
            break
        due[nonce] = now + 60
        if root.desktop.outbox.pending(item["saved"]["thread_id"]):
            continue
        if "chat" in item:
            group = groups.get(item["chat"])
            if not matches(group, item):
                save_watch(root.gate, owner, root.scope, item["key"], item, None)
                continue
            if group.get("migration"):
                continue
        if await asyncio.to_thread(writer_in_use, item["saved"]["thread_id"]):
            due[nonce] = now + 12
            audit = ("audit", nonce)
            if "chat" in item and due.get(audit, 0) <= now:
                row = group["topics"][str(item["topic"])]
                if (row.get("recovery") and row.get("audit", {}).get("done")
                        and not group.get("audit_pause") and not app.bot_data.get("history_task")):
                    due[audit] = now + 300
                    async with asyncio.timeout(100):
                        await check_locked_history(root, owner, item)
                    break
            continue
        async with asyncio.timeout(150):
            await inspect(app, root, owner, item)
        break


class WatchTick:
    pass


def schedule(app, root):
    due, receipts = {}, {}

    async def run():
        try:
            from bot.topic_receipt import recover_pending
            if app.running and not app.bot_data.get("closing"):
                await recover_pending(root, receipts)
        except Exception as exc:
            logger.info("Revisão automática adiada (%s)", type(exc).__name__)
        try:
            await poll(app, root, due)
        except Exception as exc:
            logger.info("Aviso de liberação adiado (%s)", type(exc).__name__)
        finally:
            if app.running:
                asyncio.get_running_loop().call_later(6, app.update_queue.put_nowait, WatchTick())

    async def handle(item, context):
        track(context, run())
        raise ApplicationHandlerStop

    app.add_handler(TypeHandler(WatchTick, handle), group=-3)
    app.update_queue.put_nowait(WatchTick())
