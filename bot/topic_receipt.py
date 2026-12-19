"""Recibo de um único tópico. Só o botão final autoriza um novo turno."""
import asyncio
import secrets
import time

from bot.conversation_accounts import track
from bot.desktop_ui import quick_keys
from bot.turn_report import CONTINUE, Delivery
from core.desktop_rpc import DesktopError

STALE = "O recibo ou a conversa mudou. Use /status."
STAGES = {
    "client_exit": "O executor não apareceu na consulta do Windows",
    "client_timeout": "O Windows demorou mais de 12 segundos para listar os processos",
    "client_path": "O Windows não confirmou o caminho de um processo do Codex",
    "client_inventory": "Inventário de processos indisponível após nova consulta",
    "client_version": "Versão do Codex ainda não validada",
    "client_io": "Falha ao consultar processos ou ler um executável",
    "client_launch": "O Windows não iniciou a consulta dos processos do Codex",
    "client_missing": "Um executável do Codex não foi encontrado durante a verificação",
    "client_denied": "O Windows negou acesso a um executável do Codex",
    "client_sharing": "Outro processo bloqueou a leitura de um executável do Codex",
    "client_changed": "Um executável do Codex mudou durante a verificação",
    "client_read": "O Windows não conseguiu ler um executável do Codex",
    "clients": "Verificação dos processos do Codex",
    "writer": "Conferência da trava e do histórico",
    "proxy": "Consulta das conversas abertas no PC",
    "identity": "Validação da conta ou do acesso",
    "events": "Leitura dos eventos do turno",
    "rpc_closed": "Canal do Codex encerrado antes da confirmação",
    "rpc_turn": "Evento final de outro turno",
    "rpc_invalid": "Evento inválido ou grande demais",
    "rpc_request": "O Codex pediu uma interação não suportada pelo executor",
    "cancelled": "Acompanhamento cancelado ou prazo esgotado",
    "session": "Alteração de sessão durante o turno",
}


async def recover_pending(root, due):
    """Revalidar um único recibo aceito por rodada, sem repetir o pedido."""
    from core import security
    from core.telegram_settings import forums, preferences
    security.policy.require()
    service = root.desktop
    owner = root.gate.paired_user_id()
    if not owner or service.running or service._lock.locked():
        return
    if not service.outbox.busy():
        due.clear()
        return
    root.load(owner)
    prefs = preferences(root.gate, owner, root.scope)
    if not prefs.get("auto_restore", True):
        return
    targets = {}
    for chat, group in forums(prefs).items():
        if not group.get("migration"):
            for number, row in group["topics"].items():
                if not row.get("recovery"):
                    targets.setdefault(row["saved"]["thread_id"], []).append((chat, int(number), row))
    receipts = [r for r in service.outbox.matching(targets) if r.accepted and len(targets[r.thread_id]) == 1]
    for key in set(due) - {r.client_id for r in receipts}:
        del due[key]
    now = time.monotonic()
    for receipt in receipts:
        if now < due.setdefault(receipt.client_id, now + 30):
            continue
        due[receipt.client_id] = now + 300
        chat, number, row = targets[receipt.thread_id][0]
        forum = root.target(owner, chat)
        group = forum.load(owner)
        if not group or group["topics"].get(str(number)) != row:
            return
        topic = forum.session(owner, group, number)
        recent = topic.receipt_panel and now - topic.receipt_panel[2] <= 120
        if topic.pending or topic.watching or recent or number in forum.release_requests:
            due[receipt.client_id] = now + 30
            continue
        interaction = topic.interaction
        async with asyncio.timeout(150):
            await forum.check(owner, group["key"])
            await topic.restore()
            await topic.guard()
            if (topic.interaction != interaction or topic.tid != receipt.thread_id
                    or not preferences(root.gate, owner, root.scope).get("auto_restore", True)):
                return
            if not await topic.service.recover_interruption(owner, receipt):
                return
            if topic.interaction != interaction:
                return
            await topic.read()
            detail = STAGES.get(receipt.state, "")
            note = ("\nÚltima verificação · " + detail) if detail else ""
            await topic.post(f"⏸ {topic.name[:70]}\n👤 {topic.service.route.title}\n\n"
                             "Interrupção confirmada. Recibo encerrado sem repetir o pedido. Confira /status." + note)
            await topic.pin(force=True)
            if topic.interaction == interaction and topic.view.method == "turn/start":
                await offer(topic, "interrupted")
        return


async def panel(topic, text, actions, receipt=None, proof=None, *, delivery=None):
    nonce = secrets.token_hex(12)
    start, view, interaction = time.monotonic(), topic.view, topic.interaction
    keyboard = quick_keys([[(label, nonce + ":" + key)] for key, label in actions.items()], "topic:receipt")
    mid = await topic.post(text, keyboard=keyboard)
    if interaction == topic.interaction and view is topic.view:
        topic.receipt_panel = (mid, nonce, start, view, receipt, proof, actions, delivery)


async def offer(topic, state):
    receipt = topic.service.outbox.pending(topic.tid)
    if receipt and state in ("uncertain", "unknown"):
        stage = STAGES.get(receipt.state)
        detail = ("\n\nÚltima falha registrada · " + stage) if stage else ""
        await panel(topic, "🧾 Recibo pendente\n\nVou verificar se o turno terminou e se a fila está vazia. "
                    "Nenhuma mensagem será reenviada." + detail,
                    {"review": "🔎 Verificar recibo"}, receipt)
    elif not receipt and topic.view.abort_stamp and topic.view.method == "turn/start":
        if topic.pending:
            return await topic.post("📝 Há um rascunho neste tópico. Revise ou cancele o rascunho antes de continuar.")
        await panel(topic, "⏸ Turno interrompido\n\nO pedido original continua no histórico. "
                    "Você pode conferir o texto e digitar uma correção ou preparar uma continuação.",
                    {"continue": "🔄 Continuar tarefa", "read": "📝 Revisar pedido"})


async def click(topic, context, query, mid):
    saved = topic.receipt_panel
    if not saved or saved[0] != mid or time.monotonic() - saved[2] > 120:
        # Nunca executar o callback vencido. Recriar só ações de leitura/revisão.
        await query.answer("Painel antigo. Vou consultar o estado atual.")
        if time.monotonic() - getattr(topic, "receipt_refresh", -100) < 10:
            return
        topic.receipt_refresh = time.monotonic()
        await topic.guard()
        await topic.read()
        if topic.service.outbox.pending(topic.tid):
            return await offer(topic, "unknown")
        if topic.view.abort_stamp and topic.view.method == "turn/start":
            return await offer(topic, "none")
        return await topic.post("🔄 A conversa mudou. Confira /status. Nenhum pedido foi reenviado.")
    _, nonce, start, view, receipt, proof, actions, delivery = saved
    key = query.data.split(":")[-1]
    if (key not in actions or query.data != f"topic:receipt:{nonce}:{key}"
            or time.monotonic() - start > 120):
        return await query.answer(STALE, show_alert=True)
    topic.receipt_panel = None
    await query.answer()
    if key == "cancel":
        return await topic.post("Cancelado. Nada enviado ao Codex.")
    service = topic.service
    if service.running:
        raise DesktopError("Ainda há uma execução em andamento. Use /status.")
    await topic.guard()
    await topic.read()
    if (view != topic.view or view.preference != topic.view.preference
            or view.model_pair != topic.view.model_pair or view.desktop_access != topic.view.desktop_access
            or service.outbox.pending(topic.tid) != receipt):
        raise DesktopError(STALE)
    label = f"💬 {topic.name[:70]}\n👤 {service.route.title}"
    if time.monotonic() - start > 120:
        raise DesktopError(STALE)
    if key in ("review", "close"):
        missing = view.status == ("notLoaded", "completed") and receipt.state == "unknown"
        if missing and (await service.status(topic.owner, topic.tid, receipt.client_id))[0] != "unknown":
            raise DesktopError(STALE)
        try:
            stamp = await service.review_receipt(topic.owner, topic.view, receipt, confirm=proof)
        except DesktopError as exc:
            return await topic.post(f"🔒 Recibo preservado\n\n{exc}\n\nNenhum pedido foi repetido.")
        if key == "review" and missing:
            return await panel(topic, f"⚠️ Entrega não localizada\n{label}\n\n"
                               "A fila está vazia. Confira o histórico no PC antes de encerrar o recibo local. "
                               "O pedido pode ter sido executado. Nenhum texto será reenviado.",
                               {"close": "Conferi no PC · encerrar recibo", "cancel": "Cancelar"}, receipt, stamp)
        if key == "review":
            return await panel(topic, f"⏸ Interrupção confirmada\n{label}\n\n"
                               "Fila vazia. Pode haver trabalho parcial. "
                               "Encerrar remove apenas o recibo local. A trava do PC continua valendo para envios.",
                               {"close": "✅ Encerrar recibo", "cancel": "Cancelar"}, receipt, stamp)
        await topic.post("✅ Recibo encerrado\n\nHistórico preservado. Nada reenviado.")
        await topic.read()
        if topic.view.turn_id != view.turn_id or topic.view.status != view.status:
            return await topic.post("O último turno mudou. Confira /status antes de continuar.")
        await topic.pin(force=True)
        return await offer(topic, "none")
    if key == "read":
        return await topic.show()
    if not view.abort_stamp or view.method != "turn/start" or service.outbox.pending(topic.tid) or topic.pending:
        raise DesktopError(STALE)
    if key == "continue":
        from core.project_access import indicator, MODES
        from core.prompt_usage import title
        access = MODES[view.desktop_access] if service.desktop_mode else indicator(service)
        return await panel(topic, f"🔄 Confirmar continuação?\n{label}\n{access}\n"
                           f"🧠 {title(view.preference or view.model_pair)}\n\n"
                           f"Vou enviar esta instrução com o contexto original à conta indicada.\n\n{CONTINUE}",
                           {"send": "✅ Enviar continuação", "cancel": "Cancelar"},
                           delivery=Delivery(service.route.title))
    if key == "send" and delivery:
        selected = await topic.prioritize()
        if selected is not topic:
            await selected.post(f"⚡ Conta alterada · {selected.service.route.title}\nNada enviado. Revise a continuação.")
            await offer(selected, "none")
            return
        if time.monotonic() - start > 120 or topic.view != view or topic.pending:
            raise DesktopError(STALE)
        await topic.progress(mid, "⏳ Verificando a conversa original. Acompanhe em /status.")
        track(context, topic.submit(view, CONTINUE, mid, context, source=None,
                                    delivery=delivery, protected=topic.forum.protect(topic.owner)))
