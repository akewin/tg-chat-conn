"""Escolha de executor por vínculo. O perfil local nunca recebe uma fila solta."""
import asyncio
import secrets
import time
from types import SimpleNamespace

from core.command_names import command_ref, instructions
from bot.desktop_ui import quick_keys, styled
from bot.telegram_rich import content, send_rich
from bot.selection import restore_snapshot, snapshot
from bot.topic_recovery import digest
from core.conversation_lock import writer_in_use
from core.conversation_routes import verify_identity
from core.desktop_rpc import DesktopError
from core import security

STALE = "Essa confirmação venceu. Use /modo novamente."
FIXED = "🔒 Conta fixa no Desktop. Volte ao modo isolado em /modo antes de trocar a conta."


async def probe(forum, owner, row, *, confirm=False):
    saved = row["saved"]
    service = forum.desktop.topic_session(None)
    tid = saved["thread_id"]
    async with asyncio.timeout(60):
        await restore_snapshot(service, owner, forum.scope, dict(saved, thread_id=None, tree=None), private=False)
        if not service.route:
            raise DesktopError(instructions(STALE))
        service.exclusive(owner, tid, enforce=True)
        async with service.connector(allow_input=False) as rpc:
            identity = await verify_identity(rpc, forum.gate, owner, service.route)
            await service._visible(rpc, tid)
            thread = (await rpc.call("thread/read", {"threadId": tid, "includeTurns": False}))["thread"]
            view = SimpleNamespace(thread_id=thread["id"], session=thread["sessionId"],
                                   provider=thread["modelProvider"])
            fork = digest(thread.get("forkedFromId") or "")
            marker = row.get("recovery") or row.get("native_topic")
            if (not service._in_scope(thread) or thread.get("archived") or thread.get("attachedToThreadId")
                    or snapshot(service, owner, forum.scope, view) != saved
                    or marker and marker["fork"] != fork
                    or await verify_identity(rpc, forum.gate, owner, service.route) != identity):
                raise DesktopError(instructions(STALE))
        mode = dict(session=identity.session, fork=fork)
        if confirm:
            # O proxy e o executor em stdio podem enxergar logins diferentes.
            # Nem mesmo uma leitura de turnos é necessária para comparar os dois.
            service.configure_topic(dict(row, desktop_mode=mode))
            async with service._connection(owner) as (native, _):
                await service._visible(native, tid)
                actual = (await native.call("thread/read", {"threadId": tid, "includeTurns": False}))["thread"]
                if (not service._in_scope(actual) or actual.get("attachedToThreadId")
                        or actual.get("sessionId") != view.session or actual.get("modelProvider") != view.provider):
                    raise DesktopError(instructions(STALE))
                service._native_stamp(actual, native)
        return mode, service.route.title


async def handle(forum, owner, group, topic, query):
    key, row = group["key"], group["topics"][str(topic)]
    version = row["version"]
    destination = None if group.get("plain") else topic
    current = row.get("desktop_mode")

    async def check():
        await forum.check(owner, key)
        security.policy.require()
        if forum.binding(owner, key, topic, version) != row:
            raise DesktopError(instructions(STALE))

    async def post(text, buttons=None):
        await check()
        options = dict(chat_id=group["chat"], message_thread_id=destination,
                       reply_markup=quick_keys(buttons, "topic") if buttons else None)
        sent = await send_rich(forum.bot, content(text), protect_content=forum.protect(owner), **options)
        if sent is not None:
            return sent
        await check()
        return await forum.bot.send_message(text=text, protect_content=forum.protect(owner), **options, **styled(text))

    await check()
    if query:
        menu = forum.mode_menus.get(topic)
        if (not menu or menu[:4] != (key, version, query.message.message_id, query.data)
                or menu[4] < time.monotonic()):
            return await query.answer(instructions(STALE), show_alert=True)
        del forum.mode_menus[topic]
        await query.answer()
    else:
        forum.mode_menus.pop(topic, None)
    if row.get("priority") or row.get("exhausted"):
        return await post(f"📌 Selecione uma conta fixa em {command_ref('account')} antes de ativar o modo integrado.")
    if not current:
        try:
            mode, title = await probe(forum, owner, row, confirm=bool(query))
        except (DesktopError, OSError, TimeoutError, KeyError, ValueError):
            return await post("🛡 Modo isolado\n\n🔒 O perfil local não confirmou a conta, o espaço ou a "
                              f"conversa deste tópico. Confira {command_ref('account')} e tente {command_ref('mode')} novamente.")
    else:
        mode = None

    if not query:
        code = "mode:" + secrets.token_hex(12)
        if current:
            text = ("🖥 Integrado ao Desktop\n\nUsa o perfil local e a conta fixa deste tópico. "
                    "Ao voltar ao modo isolado, o executor usará o login separado da mesma conta.")
            label = "🛡 Voltar ao isolado"
        else:
            text = (f"🛡 Modo isolado\n\n🖥 Integrar este tópico ao perfil local do Desktop?\n"
                    f"👤 {title}\n📁 {forum.desktop.project.name}\n\n"
                    "O envio usará esse login local e o histórico original. A conta ficará fixa. "
                    "As permissões e confirmações do Telecode continuam valendo.")
            label = "🖥 Confirmar integração"
        text += ("\n\n🔒 Se o PC mantiver a trava, aguarde a liberação. "
                 f"Use {command_ref('watch')} para receber um aviso. Nenhum pedido será enviado automaticamente.")
        sent = await post(text, [[(label, code)]])
        if sent.chat_id == group["chat"] and sent.message_thread_id == destination:
            forum.mode_menus[topic] = (key, version, sent.message_id, "topic:" + code, time.monotonic() + 120, mode)
        return

    if mode != menu[5] or time.monotonic() >= menu[4]:
        return await post(instructions(STALE))
    await check()
    if (forum.desktop.running or forum.desktop.outbox.pending(row["saved"]["thread_id"]) or topic in forum.release_requests
            or topic in forum.release_watches or getattr(forum.sessions.get(topic), "watching", False)):
        return await post(f"⏳ Conclua a operação em andamento e use {command_ref('mode')} novamente.")
    updated = dict(row, version=secrets.token_hex(12))
    if mode:
        updated["desktop_mode"] = mode
    else:
        del updated["desktop_mode"]
    forum.save(owner, dict(forum.group, topics={**forum.group["topics"], str(topic): updated}))
    old = forum.sessions.pop(topic, None)
    if old:
        old.clear()
    row, version = updated, updated["version"]
    text = "🖥 Integrado ao Desktop · conta fixa" if mode else "🛡 Modo isolado"
    try:
        busy = await asyncio.to_thread(writer_in_use, row["saved"]["thread_id"])
    except (DesktopError, OSError):
        busy = True
    if busy or row.get("recovery"):
        return await post(text + "\n\n🔒 Envio pendente de liberação ou verificação. Confira /status.",
                          [[("🔔 Avisar quando livre", "notify:" + version)]])
    await post(text + f"\n\nConfira {command_ref('refresh')} antes de enviar. Confirmações anteriores foram canceladas.")
