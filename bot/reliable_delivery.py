"""Entrega automática pelo recibo original, sem repetir turn/start."""
import asyncio
import hmac
import logging
import time
from contextlib import asynccontextmanager

from telegram.error import RetryAfter

from bot.desktop_ui import styled
from bot.selection import snapshot
from bot.telegram_rich import content, reply_rich, send_rich
from core import security
from core.desktop_rpc import DesktopError
from core.telegram_settings import copy_allowed, forums, preferences
from core.usage_profiles import scope_for, verify_scope

logger = logging.getLogger(__name__)


def signature(gate, owner, scope, saved, destination, cid, started):
    return gate.usage_catalog_proof(owner, "delivery:v1:" + scope, [cid, started, saved, destination])


def address(topic):
    return [topic.key, topic.chat, topic.topic, topic.version] if topic else None


def ticket(service, owner, view, delivery, topic=None):
    scope = service.route.scope
    saved = snapshot(service, owner, scope, view)
    dest = address(topic)
    start = time.time() - max(0, time.monotonic() - delivery.confirmed) if delivery and delivery.confirmed else time.time()
    return scope, start, lambda cid, at: signature(service.gate, owner, scope, saved, dest, cid, at)


def matches(service, owner, scope, row, saved, dest):
    if not saved or not saved.get("thread_id") or service.outbox._key(saved["thread_id"]) != row["thread"]:
        return False
    expected = signature(service.gate, owner, scope, saved, dest, row["client"], row["started"])
    return hmac.compare_digest(row["proof"], expected)


@asynccontextmanager
async def posting(box, cid):
    """Somente uma recusa explícita por limite permite nova tentativa de publicação."""
    box.claim(cid)
    try:
        yield
    except RetryAfter as exc:
        retry = exc.retry_after
        seconds = retry.total_seconds() if hasattr(retry, "total_seconds") else retry
        box.outcome(cid, "ready", max(5, seconds + 1))
        raise
    except BaseException:
        box.outcome(cid, "uncertain")
        raise
    else:
        box.outcome(cid, "sent")


async def publish(service, owner, view, cid, answer, *, topic=None, bot=None, message=None, current=None):
    from bot.desktop import result_text
    from core.desktop import check_visible
    check_visible(answer)
    scope = service.route.scope
    box = service.outbox
    row = box.delivery(cid)

    async def guard():
        if topic:
            await topic.guard()
        security.policy.require()
        verify_scope(service.gate, owner, scope)
        if (not row or not view or view.stamp != (service.route.tag, service.session)
                or not matches(service, owner, scope, row, snapshot(service, owner, scope, view), address(topic))
                or (current and not current())):
            raise DesktopError("Destino da resposta alterado. Confira /status.")
        service._check(owner, service.route)
        service.exclusive(owner, view.thread_id, enforce=True)

    await guard()
    if message is not None and message.chat_id != owner:
        raise DesktopError("Conversa privada alterada.")
    text, body = result_text("completed", answer, limit=3200)
    if not body:
        raise DesktopError("Resposta final indisponível.")
    html = content(text, body)
    if topic:
        options = dict(chat_id=topic.chat, message_thread_id=topic.destination,
                       protect_content=topic.forum.protect(owner))
        bot = topic.bot
    else:
        options = dict(chat_id=owner, protect_content=not copy_allowed(service.gate, owner))
    async with posting(box, cid):
        if message is not None:
            result = await reply_rich(message, html, options["protect_content"])
        else:
            result = await send_rich(bot, html, **options)
        if result is None:
            await guard()
            options["protect_content"] = topic.forum.protect(owner) if topic else not copy_allowed(service.gate, owner)
            if message is not None:
                result = await message.reply_text(text, protect_content=options["protect_content"], **styled(text, body=body))
            else:
                result = await bot.send_message(text=text, **options, **styled(text, body=body))
        if (result is None or result.chat_id != options["chat_id"]
                or (topic and topic.destination is not None and result.message_thread_id != topic.destination)):
            raise DesktopError("Entrega não confirmada.")


def destination(app, owner, scope, row):
    service = app.bot_data["desktop"]
    prefs = preferences(service.gate, owner, scope)
    saved = prefs.get("selection")
    if prefs.get("auto_restore", True) and matches(service, owner, scope, row, saved, None):
        return saved, None
    for group in forums(prefs).values():
        if group.get("migration"):
            continue
        for key, binding in group["topics"].items():
            if binding.get("recovery"):
                continue
            dest = [group["key"], group["chat"], int(key), binding["version"]]
            if matches(service, owner, scope, row, binding.get("saved"), dest):
                return binding["saved"], dest
    return None, None


async def recover(app, owner, scope, row):
    from bot.topic import Topic
    from bot.selection import restore_snapshot
    security.policy.require()
    service = app.bot_data["desktop"]
    saved, dest = destination(app, owner, scope, row)
    if not saved or service.running:
        return
    topic = None
    if dest:
        key, chat, number, version = dest
        forum = app.bot_data["forum"].target(owner, chat)
        group = await forum.check(owner, key)
        binding = forum.binding(owner, key, number, version)
        topic = Topic(forum, owner, group, number, binding)
        await topic.restore()
        service, view = topic.service, topic.view
    else:
        # Nunca trocar a seleção privada durante a recuperação.
        service = service.topic_session(None)
        view, _ = await restore_snapshot(service, owner, scope, saved)
    cid = row["client"]
    if not service.route or service.route.tag != row["account"] or not view:
        return
    state, answer = await service.status(owner, view.thread_id, cid, expected=view)
    if state == "completed" and answer:
        def current():
            return not app.bot_data.get("closing") and destination(app, owner, scope, row) == (saved, dest)
        await publish(service, owner, view, cid, answer, topic=topic, bot=app.bot, current=current)


async def poll(app):
    service = app.bot_data["desktop"]
    owner = service.gate.paired_user_id()
    if not owner or service.running or service._lock.locked() or app.bot_data.get("closing"):
        return
    security.policy.require()
    scope = scope_for(service.gate, owner)
    box = service.outbox
    for row in box.backlog(scope):
        cid = row["client"]
        if cid in box.live:
            continue
        box.recovering(cid)
        try:
            async with asyncio.timeout(100):
                await recover(app, owner, scope, row)
        finally:
            box.defer(cid, min(300, 10 * 2 ** min(row["attempts"], 5)))
        break


def warm_binary():
    # Só pré-calcular o hash. Inventário, PID e autorização são conferidos no envio.
    from core.conversation_lock import _validated_build
    from core.desktop_rpc import windows_server
    try:
        _validated_build(windows_server())
    except Exception:
        logger.info("Validação do executável adiada até o envio.")


async def monitor(app):
    await asyncio.to_thread(warm_binary)
    while True:
        await asyncio.sleep(10)
        if not app.running:
            continue
        try:
            await poll(app)
        except Exception as exc:
            logger.info("Entrega adiada (%s)", type(exc).__name__)


@asynccontextmanager
async def preparing(service, view, update):
    """A visualização não decide a autorização e nunca repete a operação."""
    async def show():
        last = ""
        while True:
            await asyncio.sleep(5)
            running = service.running
            if not running or running[0].thread_id != view.thread_id:
                return
            detail = getattr(service._executor, "detail", "")
            if not detail or detail == last:
                continue
            try:
                async with asyncio.timeout(4):
                    await update("⏳ Preparando envio\n\n" + detail + "\nAcompanhe em /status.")
                last = detail
            except Exception:
                return

    task = asyncio.create_task(show())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
