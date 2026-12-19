"""Liberação assistida restrita ao vínculo atual. Nenhum texto é enviado ao Codex."""
import secrets
import time
from dataclasses import dataclass

from core.command_names import command_ref, instructions
from bot.desktop_ui import quick_keys, styled
from bot.forum import STALE
from bot.private_menu import can_release
from bot.selection import restore_snapshot, snapshot
from bot.telegram_rich import content, send_rich
from core.conversation_release import check_release, prepare_restore, restore_confirmed, RestoreRequest
from core.desktop import check_visible
from core.desktop_rpc import DesktopError
from core.telegram_settings import forums, preferences


@dataclass(frozen=True, repr=False)
class Pending:
    row: dict
    key: str
    message: int
    nonce: str
    request: RestoreRequest


def assist_keys(version, rows=None):
    return quick_keys([*(rows or []), [("🔔 Avisar quando livre", "notify:" + version)],
                       [("📦 Preparar liberação pelo PC", "release:prepare:" + version)]], "topic")


async def handle_release(forum, owner, group, topic, query, message):
    from bot.topic_recovery import recover, report

    row = group["topics"][str(topic)]
    key, version, saved = group["key"], row["version"], row["saved"]
    destination = None if group.get("plain") else topic
    pending = forum.release_requests.get(topic)
    confirming = False
    if query:
        if query.data == "topic:release:prepare:" + version:
            await query.answer("Conferindo a conversa…")
        else:
            if (not pending or pending.row != row or pending.key != key or pending.message != message.message_id
                    or query.data not in ("topic:release:ok:" + pending.nonce, "topic:release:cancel:" + pending.nonce)):
                return await query.answer(f"Pedido inválido. Se já arquivou, restaure pelo PC. Caso contrário, use {command_ref('release')}.")
            forum.release_requests.pop(topic)
            if query.data.startswith("topic:release:cancel:"):
                return await query.answer("Cancelado. Se já arquivou, restaure pelo PC.", show_alert=True)
            confirming = True
            await query.answer("Conferindo a restauração…")

    async def guard():
        current = await forum.check(owner, key)
        actual = forums(preferences(forum.gate, owner, forum.scope)).get(forum.chat)
        if (current != actual or current["topics"].get(str(topic)) != row
                or current.get("plain", False) != group.get("plain", False)):
            raise DesktopError(instructions(STALE))

    async def post(text, keyboard=None):
        check_visible(text)
        options = dict(chat_id=forum.chat, message_thread_id=destination, reply_markup=keyboard)
        await guard()
        msg = await send_rich(forum.bot, content(text), protect_content=forum.protect(owner), **options)
        if msg is None:
            await guard()
            msg = await forum.bot.send_message(text=text, protect_content=forum.protect(owner), **styled(text), **options)
        if msg.chat_id != forum.chat or (destination is not None and msg.message_thread_id != destination):
            raise DesktopError(instructions(STALE))
        return msg.message_id

    if not confirming and pending:
        return await post("⏳ Liberação em andamento\n\nConfirme ou cancele no painel anterior deste tópico.")
    forum.release_watches.pop(topic, None)
    forum.recovery_due.pop(topic, None)
    if row.get("recovery") and not row.get("audit", {}).get("done"):
        from bot.topic_recovery import progress_text
        return await report(forum, owner, key, topic, row, progress_text(forum, owner, group, row))
    if topic in forum.sessions:
        forum.sessions[topic].clear_confirmation()
    async def monitor(view, prefix=""):
        from bot.release_watch import blocked
        return await post(prefix + await blocked(forum, owner, group, topic, row, view.status))

    restored = view = None
    try:
        await guard()
        service = forum.desktop.topic_session(None)
        service.configure_topic(row)
        if row.get("recovery"):
            service.native_topic = dict(tid=saved["thread_id"], fork=row["recovery"]["fork"])
        # Uma conversa arquivada não aparece na listagem normal. Revalide primeiro
        # a sessão de envio e depois a árvore assinada, antes da única escrita.
        if confirming:
            request = pending.request
            if time.monotonic() > request.expires:
                raise DesktopError("Confirmação expirada.")
            await restore_snapshot(service, owner, forum.scope, dict(saved, thread_id=None, tree=None), private=False)
            if snapshot(service, owner, forum.scope, request.check.view) != saved:
                raise DesktopError(instructions(STALE))
            restored = await restore_confirmed(service, owner, request, guard=guard)
            if restored.locked:
                return await post("🔒 Conversa restaurada, mas ocupada novamente. Confira /status.")
        else:
            view, _ = await restore_snapshot(service, owner, forum.scope, saved, private=False)
            if can_release(service, view):
                check = await check_release(service, owner, view)
                if check.locked:
                    request = await prepare_restore(service, owner, check)
                    nonce = secrets.token_hex(12)
                    keyboard = quick_keys([[("✅ Já arquivei · restaurar", "release:ok:" + nonce)],
                                           [("Cancelar", "release:cancel:" + nonce)],
                                           [("🔔 Aguardar sem arquivar", "notify:" + version)]], "topic")
                    name = " ".join(check.name.split())
                    text = (f"📦 Liberação pelo PC\n\n💬 {name}\n📁 {service.project.name}\n👤 {service.route.title}\n\n"
                            "1. No Codex Desktop, confira a conversa e o projeto. Se houver dúvida, tarefa, "
                            "terminal ativo, fila ou conversa vinculada, cancele.\n\n"
                            "2. Se estiver ociosa, escolha ⋯ → Arquivar só nessa conversa. "
                            "A posição na barra lateral pode mudar.\n\n"
                            "3. Em até 3 minutos, confirme abaixo para restaurar o mesmo ID e verificar o histórico. "
                            "Se expirar, desarquive pelo PC.")
                    mid = await post(text, keyboard)
                    forum.release_requests[topic] = Pending(row, key, mid, nonce, request)
                    return
            elif view.availability == "busy":
                return await monitor(view)
            elif view.availability != "available" or view.method != "turn/start":
                return await post("🔒 Aguarde a conclusão das tarefas e confira /status. Não arquive agora.")

        await guard()
        if row.get("recovery"):
            proof = (request, restored) if restored else None
            result = await recover(forum, owner, key, topic, version, restoration=proof)
            if restored:
                result = "📂 Conversa restaurada pelo Codex.\n\n" + result
            return await report(forum, owner, key, topic, row, result)
        session = forum.session(owner, group, topic)
        view, title = await restore_snapshot(service, owner, forum.scope, saved, private=False)
        await guard()
        if restored and view.turn_id != restored.view.turn_id:
            return await post(f"🔒 O último turno mudou. Confira {command_ref('refresh')} antes de enviar.")
        session.use(service.route, service.session, view, title)
        await session.pin(force=True)
        if view.method == "turn/start" and view.availability == "available" and not service.outbox.pending(view.thread_id):
            return await session.post("🟢 Conversa disponível\n\nConfira a conta e o saldo no fixado. "
                                      "Digite sua mensagem para iniciar um novo envio.")
        return await session.post(f"🔒 A conversa mudou ou continua ocupada. Confira {command_ref('refresh')} antes de enviar.")
    except (DesktopError, TimeoutError, OSError, ValueError, KeyError, TypeError) as exc:
        reason = str(exc) if isinstance(exc, DesktopError) else "Não foi possível confirmar a sessão."
        from core.conversation_release import LINKED, ACTIVE
        if not confirming and view and reason in (LINKED, instructions(ACTIVE)):
            return await monitor(view, reason + "\n\n")
        tip = (f"Se continuar arquivada, restaure pelo PC e use {command_ref('refresh')}." if confirming
               else "Não arquive agora. Confira /status.")
        await post(f"🔒 Liberação sem confirmação\n\n{reason}\n\n{tip}")
