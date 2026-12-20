"""Contas que o Telegram pode usar para executar conversas do projeto."""

import asyncio
import logging
import time

from core.command_names import command_ref
from bot.account_names import account_tools
from bot.desktop_ui import ACCOUNTS, HOME, PRIVACY, USAGE, NAV, account_status, account_summary, edit, order_button, ordering, quick_keys, send_panel
from bot.selection import forget_route, remember, snapshot
from bot.telegram_rich import DIVIDER
from bot.private_menu import after_turn, pin_target, refresh_pin
from core.conversation_lock import ConversationBusy
from core.conversation_routes import global_route, project_key, verify_route
from core.telegram_settings import copy_allowed, priority_thread, set_switch, switch_enabled
from core.desktop_profiles import workspace_label
from core.desktop_rpc import DesktopError
from core.limit_display import order_key
from core.usage_profiles import account_emails, list_accounts, scope_for, verify_scope

logger = logging.getLogger(__name__)


def track(context, coroutine):
    tasks = context.bot_data.setdefault("reply_tasks", set())
    task = asyncio.create_task(coroutine)
    tasks.add(task)

    def finished(done):
        tasks.discard(done)
        if not done.cancelled() and (error := done.exception()):
            logger.warning("Operação de conversa encerrada (%s)", type(error).__name__)

    task.add_done_callback(finished)


PRIORITY_ON = "⚡ Sempre usar a mais prioritária"
PRIORITY_OFF = "📌 Manter a conta atual"
PRIORITY_INFO = (
    "A cada pedido, o bot compara as contas autorizadas neste projeto com saldo nas duas janelas. "
    "Após a resposta, outra conta pode assumir a prioridade.\n\n"
    "O histórico original poderá ser compartilhado com a conta exibida ao confirmar o envio. "
    "Se a conta mudar antes do envio, você confirma de novo."
)


async def ranked_routes(context, service, owner, scope, rows):
    accounts = list_accounts(service.gate, owner, scope)
    key = (owner, scope, service.project, tuple(rows), tuple(accounts))
    saved = context.bot_data.get("account_display")
    if not saved or saved[0] != key:
        saved = context.bot_data["account_display"] = (key, {})
    limits = {}
    emails = await account_emails(service.gate, owner, scope, accounts,
                                  {row.tag for row in rows}, limits=limits, display_cache=saved[1])
    if rows != service.routes(owner):
        raise DesktopError(f"A lista de contas mudou. Abra {command_ref('accounts')} novamente.")
    return emails, limits


async def ranked_granted(context, forum, owner):
    rows = forum.desktop.routes(owner)
    _, limits = await ranked_routes(context, forum.desktop, owner, forum.scope, rows)
    return sorted((r for r in rows if r.granted),
                  key=lambda r: (order_key(r.name, limits.get(r.tag), True), r.number))


def uses_priority(service, owner, view, enabled=None, *, follow=False):
    row = service.route
    if not row or not view or view.stamp != (row.tag, service.session):
        if enabled is not None:
            raise DesktopError(f"A conta mudou. Use {command_ref('refresh')}.")
        return False
    return priority_thread(service.gate, owner, row.scope, row.project_key,
                           snapshot(service, owner, row.scope, view), enabled, follow=follow)


async def global_menu(update, context, panel, page=0, previous=None, selected=None, confirmed=False):
    from core.telegram_settings import global_account, global_ref, set_global_account
    service, owner = context.bot_data["desktop"], update.effective_user.id
    gate = service.gate
    scope = scope_for(gate, owner)
    ref = global_account(gate, owner, scope)
    rows = service.routes(owner)
    current = next((r for r in rows if global_ref(gate, owner, r) == ref), None)
    name = current.title if current else "Indisponível" if ref else "Não definida"
    text = f"🌐 Conta global\n\n👤 Atual · {name}"
    if selected:
        row, label = selected
        verify_route(gate, owner, service.project, row, require_grant=False)
        if previous != ref or label != row.title:
            raise DesktopError("Seleção alterada. Confira a conta global.")
        if confirmed:
            set_global_account(gate, owner, row, ref)
            return await panel(update, context, f"🌐 Conta global · {label}\n\n"
                               "Vale no próximo pedido das conversas que seguem o padrão.", [ACCOUNTS, HOME])
        return await panel(update, context, text + f"\n\nUsar {label} como conta global?\n\n"
                           "Somente conversas marcadas em qualquer projeto seguirão esta conta. "
                           "O próximo envio poderá compartilhar o histórico original. Sem autorização no projeto, o envio será bloqueado.",
                           [("✅ Definir conta global", ("global_account", page, ref, selected, True)), ACCOUNTS])
    text += ("\n\nMarque 🌐 Seguir global na conversa privada ou use " + command_ref("account") +
             " no tópico. Contas fixas e outros modos ficam como estão.")
    buttons = [(r.title, ("global_account", page, ref, (r, r.title))) for r in rows[page*6:page*6+6] if r != current]
    if page:
        buttons.append(("⬅️ Anteriores", ("global_account", page-1)))
    if (page+1)*6 < len(rows):
        buttons.append(("➡️ Próximas", ("global_account", page+1)))
    return await panel(update, context, text, buttons + [ACCOUNTS, HOME])


async def follow_setting(update, context, panel, view, selected=None):
    service, owner = context.bot_data["desktop"], update.effective_user.id
    target = global_route(service, owner)
    if (context.user_data.get("link") != view or context.user_data.get("selected") != view.thread_id
            or not service.route or view.stamp != (service.route.tag, service.session) or service.running
            or service.outbox.pending(view.thread_id) or uses_priority(service, owner, view, follow=True)):
        raise DesktopError("Conversa alterada ou ocupada.")
    back = ("🔄 Voltar à conversa", ("read", view.thread_id, None, 0, view))
    context.user_data.pop("target", None)
    if selected is None:
        return await panel(update, context, f"🌐 Seguir global · {target.title}\n\n"
                           "O próximo envio poderá compartilhar o histórico com esta conta. "
                           "Mudanças no padrão global também valem para esta conversa.",
                           [("✅ Seguir global", ("follow_global", view, (target, target.title))), back])
    if selected != (target, target.title):
        raise DesktopError("Conta global alterada. Confira novamente.")
    uses_priority(service, owner, view, True, follow=True)
    return await panel(update, context, f"🌐 Seguindo a conta global · {target.title}", [back, ACCOUNTS])


async def priority_setting(update, context, panel, view, enabled, confirmed=False):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    state = context.user_data
    if (state.get("link") != view or state.get("selected") != view.thread_id
            or service.running or service.outbox.pending(view.thread_id) or uses_priority(service, owner, view) == enabled):
        raise DesktopError("Seleção alterada ou envio pendente. Confira /status.")
    state.pop("target", None)
    back = ("🔄 Voltar à conversa", ("read", view.thread_id, None, 0, view))
    if enabled and not confirmed:
        return await panel(update, context, f"💬 {state['active_name'][:70]}\n\n{PRIORITY_INFO}",
                           [("✅ Ativar nesta conversa", ("priority", view, True, True)), back])
    was_global = uses_priority(service, owner, view, follow=True)
    uses_priority(service, owner, view, enabled)
    text = ("⚡ Prioridade automática ativa. A conta será conferida antes do próximo envio." if enabled else
            f"📌 Prioridade automática desativada. Volta a valer a regra do projeto em {command_ref('accounts')}.")
    if was_global:
        text = "📌 Esta conversa deixou de seguir a conta global. Volta a valer a regra do projeto."
    return await panel(update, context, text, [back, ACCOUNTS])


async def show_routes(update, context, page, panel, *, permissions=False):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    rows = service.routes(owner)
    selected = service.route if service.route in rows else None
    scope = scope_for(service.gate, owner)
    previous = context.user_data.get("link")
    priority = bool(previous) or ordering(context.bot_data, scope)
    limits = {}
    if not permissions and rows:
        emails, limits = await ranked_routes(context, service, owner, scope, rows)
        rows = sorted(rows, key=lambda row: (order_key(row.name, limits.get(row.tag), priority), row.number))
    last = max(0, (len(rows) - 1) // 6)
    page = min(page or 0, last)
    visible = rows[page * 6:page * 6 + 6]
    lines = ["🔐 Permissões do projeto" if permissions else "👤 Minhas contas",
             "📁 " + service.project.name[:60], "",
             "Confirme as alterações no PC." if permissions else (
                 f"✅ Envio pelo Telegram · {selected.title}" if selected else "Escolha uma conta para enviar mensagens.")]
    if not permissions:
        project = project_key(service.project)
        enabled = switch_enabled(service.gate, owner, scope, project)
        lines.extend(["", account_summary([row.tag for row in rows], limits), ""])
        active = uses_priority(service, owner, previous) if selected else False
        lines.append("🔁 Troca automática · " + ("ativa" if enabled else "desativada") + " · ao esgotar no projeto")
        if active:
            lines.extend(["", "💬 " + context.user_data.get("active_name", "")[:60],
                          "🌐 Seguir global" if uses_priority(service, owner, previous, follow=True) else
                          "⚡ Prioridade automática · antes e depois de cada pedido"])
        elif enabled and not (previous and service.exclusive(owner, previous.thread_id)):
            if selected:
                candidates = service.ranked_alternatives(rows, selected, limits)
                prediction = candidates[0].title if candidates else "Nenhuma disponível"
            else:
                prediction = "Escolha a conta atual"
            lines.append(f"⏭️ Próxima conta · {prediction}")
        lines.extend(["", "⚡ Prioridade de uso" if priority else "🔤 Ordem por apelido"])
        if last:
            lines.append(f"Página {page+1} de {last+1}")
    buttons = []
    for row in visible:
        if not permissions:
            lines.extend(["", DIVIDER])
        lines.extend(["", ("✅ " if selected == row else "🔹 ") + row.title])
        if not permissions:
            lines.append("📧 " + emails.get(row.tag, "E-mail indisponível"))
        lines.append("Conversas e limites" if row.granted else "Só limites · requer autorização no PC")
        if not permissions:
            lines.extend(["", account_status(limits.get(row.tag))])
        if permissions:
            verb = "Revogar" if row.granted else "Autorizar"
            buttons.append((f"{verb} {row.name} · {workspace_label(row.kind)}", ("permission", row, not row.granted)))
        elif row.granted:
            if selected != row:
                buttons.append((f"Usar {row.name} · {workspace_label(row.kind)}", ("choose", row)))
        else:
            buttons.append((f"Autorizar {row.name} no PC", ("permission", row, True)))
    action = "permissions" if permissions else "accounts"
    if page:
        buttons.append(("Anteriores", (action, page - 1)))
    if page < last:
        buttons.append(("Próximas", (action, page + 1)))
    if permissions:
        return await panel(update, context, "\n".join(lines), buttons + [PRIVACY, ACCOUNTS, HOME])
    if rows:
        lines.extend(["", DIVIDER])
        lines.append("\nO envio pode compartilhar o contexto original com o espaço escolhido. "
                     "A conta do Desktop continua a mesma.")
    else:
        lines.append("\nToque em Adicionar conta e conclua o login no PC.")
    if previous and selected:
        if service.exclusive(owner, previous.thread_id):
            lines.extend(["", "🔒 Conversa exclusiva · a conta não pode ser alterada."])
            buttons = [button for button in buttons if button[1][0] != "choose"]
        elif previous.stamp == (selected.tag, service.session):
            buttons.insert(0, (PRIORITY_OFF if active else PRIORITY_ON, ("priority", previous, not active)))
        buttons.append(("Verificar conversa original", ("read", previous.thread_id, None, 0, previous)))
    toggle = "⏸ Desativar troca automática" if enabled else "🔁 Ativar troca automática"
    buttons.append((toggle, ("switch", scope, project, not enabled)))
    from bot.account_lifecycle import archived_routes
    archived = archived_routes(service, owner)
    if archived:
        lines.insert(2, f"📦 Arquivadas · {len(archived)}")
    if rows and not previous:
        label, key = order_button(priority, "accounts")
        buttons.append((label, NAV[key]))
    buttons.extend([("➕ Adicionar conta", ("login_options", scope)),
                    ("⚙️ Opções de contas", ("account_options", page))])
    buttons.extend([("🔄 Atualizar contas", ("accounts",)), USAGE, HOME])
    await panel(update, context, "\n".join(lines), buttons)


async def account_options(update, context, panel, page):
    from bot.account_lifecycle import archived_routes
    from bot.exclusive import PRIVATE
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    rows = service.routes(owner)
    archived = archived_routes(service, owner)
    buttons = [button for button in account_tools(service, owner) if button[1][0] != "login_options"]
    if rows:
        buttons.append(("🌐 Conta global", ("global_account",)))
        buttons.append(("⏱️ Ciclos de 5h", ("cycles",)))
        buttons.extend([PRIVATE, ("🔐 Permissões do projeto", ("permissions", 0))])
    if rows or archived:
        buttons.append(("🗃 Gerenciar contas", ("lifecycle",)))
    if archived:
        buttons.append(("📦 Arquivadas", ("lifecycle", "list", True)))
    return await panel(update, context,
        f"⚙️ Opções de contas\n📁 {service.project.name[:60]}\n\n"
        f"👤 Ativas · {len(rows)}\n📦 Arquivadas · {len(archived)}\n\n"
        "Em Gerenciar contas, escolha o perfil para arquivar ou remover." if rows or archived else
        f"⚙️ Opções de contas\n\nAdicione uma conta em {command_ref('accounts')} para começar.",
        buttons + [("↩️ Voltar às contas", ("accounts", page)), HOME])


async def switch_setting(update, context, panel, action, scope, key, enabled):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    verify_scope(service.gate, owner, scope)
    if project_key(service.project) != key:
        raise DesktopError(f"O projeto mudou. Abra {command_ref('accounts')}.")
    if enabled and action == "switch":
        return await panel(update, context,
                           f"🔁 Ativar troca automática?\n\n📁 {service.project.name[:60]}\n\n"
                           "Ao esgotar 5h ou semanal, o bot procura outra conta autorizada neste projeto "
                           "pela prioridade de uso. O histórico original pode ser compartilhado com a nova "
                           "conta ao confirmar o envio.\n\n"
                           "O bot não repete pedidos, não usa resets e mantém a conta do Desktop.",
                           [("✅ Ativar neste projeto", ("switch_confirm", scope, key, True)), ACCOUNTS])
    set_switch(service.gate, owner, scope, key, enabled)
    return await show_routes(update, context, 0, panel)


async def permission_prompt(service, owner, row, grant, message):
    try:
        await service.permission(owner, row, grant)
        if not grant:
            forget_route(service, owner, row)
        text = (f"Conversas autorizadas. Use {command_ref('accounts')} e escolha a conta."
                if grant else "Autorização retirada. Os limites continuam disponíveis.")
    except Exception as exc:
        text = str(exc) if isinstance(exc, DesktopError) else "Não foi possível confirmar a permissão no PC."
    verify_scope(service.gate, owner, row.scope)
    await edit(message, "🔐 Permissões do projeto\n\n" + text,
               gate=service.gate, owner=owner, reply_markup=quick_keys([[("👤 Contas", "accounts"), ("🏠 Menu", "home")]]))


async def handle_route(update, context, action, args, panel):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    row = args[0]
    previous = context.user_data.get("link")
    name = context.user_data.get("active_name")
    context.user_data.clear()
    if previous:
        context.user_data["link"] = previous
        context.user_data["selected"] = previous.thread_id
        context.user_data["active_name"] = name
    if action == "permission":
        verify_route(service.gate, owner, service.project, row, require_grant=False)
        now = time.monotonic()
        if now - context.bot_data.get("permission_time", -30) < 30:
            raise DesktopError("Aguarde 30 segundos antes de solicitar outra autorização.")
        context.bot_data["permission_time"] = now
        message = await panel(update, context, f"🔐 Confirme no PC\n\n👤 {row.title}\n📁 {service.project.name[:60]}\n\n"
                              "Confira a conta e o projeto em até 90 segundos.")
        track(context, permission_prompt(service, owner, row, args[1], message))
        return
    if previous and service.exclusive(owner, previous.thread_id):
        raise DesktopError(f"🔒 Conta fixa. Abra outra conversa em {command_ref('chats')} para mudar de conta.")
    priority_was_active = uses_priority(service, owner, previous)
    await service.choose(owner, row, thread_id=previous.thread_id if previous else None)
    if priority_was_active:
        priority_thread(service.gate, owner, row.scope, row.project_key,
                        snapshot(service, owner, row.scope, previous), False)
    remember(context, owner)
    await refresh_pin(context, owner)
    buttons = [("Conversas", ("list", None)), ACCOUNTS, HOME]
    if previous:
        buttons.insert(0, ("Verificar conversa original", ("read", previous.thread_id, None, 0, previous)))
    step = ("Toque em Verificar conversa original para voltar à conversa e conferir a disponibilidade."
            if previous else "Toque em Conversas e escolha a que deseja continuar.")
    if priority_was_active:
        step = "Prioridade automática desativada nesta conversa.\n\n" + step
    await panel(update, context, f"✅ Conta de envio selecionada\n\n👤 {row.title}\n📁 {service.project.name[:60]}\n\n"
                f"{step}\nDesktop e VS Code podem ficar abertos em outras conversas.", buttons)


async def auto_switch(context, owner, revision, *, interaction=None):
    service = context.bot_data["desktop"]
    state = context.user_data
    source = service.route
    priority = uses_priority(service, owner, revision)
    follow = priority and uses_priority(service, owner, revision, follow=True)
    if follow and interaction is not None:
        return None
    try:
        async with asyncio.timeout(45):
            result = await service.replacement(owner, revision, after_reply=interaction is not None,
                                               priority=priority, follow=follow)
    except TimeoutError:
        raise DesktopError(f"Tempo esgotado ao conferir contas. Nada enviado. Use {command_ref('refresh')}.") from None
    if not result or (interaction is not None and context.bot_data.get("interaction") is not interaction):
        return None
    row, view, title, balances, reason = result
    if (state.get("link") != revision or state.get("selected") != view.thread_id
            or priority != uses_priority(service, owner, revision)
            or follow != uses_priority(service, owner, revision, follow=True)):
        raise DesktopError(f"A conversa mudou. Use {command_ref('refresh')}.")
    service.route, service.session = row, view.stamp[1]
    previous = state.copy()
    try:
        state.clear()
        state.update(link=view, active_name=title, selected=view.thread_id)
        if "continuous" in previous:
            from bot.private_draft import destination
            state["continuous"] = destination(service, owner, view)
            if interaction is not None:
                state["automatic_from"] = source.title
        remember(context, owner)
    except Exception:
        service.route, service.session = source, revision.stamp[1]
        state.clear()
        state.update(previous)
        raise
    await refresh_pin(context, owner, target=pin_target(context, owner), balances=balances)
    verify_scope(service.gate, owner, row.scope)
    if reason == "global":
        return f"🌐 Conta global\n{source.title} → {row.title}"
    if reason == "reservado":
        return f"❄️ Reserva semanal atingida\n{source.title} → {row.title}"
    if reason == "priority":
        return f"⚡ Prioridade de uso\n{source.title} → {row.title}"
    return f"🔁 Limite {reason} atingido\n{source.title} → {row.title}"


async def send_selected(service, owner, row, revision, text, message, automatic, receive, on_busy, context,
                        interaction=None, delivery=None):
    try:
        verify_route(service.gate, owner, service.project, row)
        if service.route != row:
            raise DesktopError(f"Conta alterada. Verifique {command_ref('accounts')}.")
        target = pin_target(context, owner)
        from bot.project_review import reviewer
        from bot.reliable_delivery import preparing, ticket
        target_ticket = ticket(service, owner, revision, delivery) if automatic and delivery else None
        async with preparing(service, revision, lambda value: edit(message, value, gate=service.gate, owner=owner)):
            client_id = await service.send(owner, revision, text, ticket=target_ticket,
                                           review=reviewer(context, context.user_data.get("active_name")))
    except Exception as exc:
        verify_scope(service.gate, owner, row.scope)
        from core.account_desktop import PreparationError
        if isinstance(exc, PreparationError):
            return await on_busy("🔒 Nada enviado\n\n" + str(exc), preparing=True)
        if isinstance(exc, ConversationBusy):
            return await on_busy(str(exc))
        error = str(exc) if isinstance(exc, DesktopError) else "Confira /status antes de repetir."
        await edit(message, "⚠️ Envio não concluído\n\n" + error, gate=service.gate, owner=owner)
        return
    verify_scope(service.gate, owner, row.scope)
    running = service.running
    worker = running[1] if running and running[0].client_id == client_id else None
    try:
        from bot.live_progress import follow, receipt, started
        opening, body = started(row.title)
        try:
            async with asyncio.timeout(3):
                updated = await edit(message, opening, body=body, gate=service.gate, owner=owner)
        except Exception:
            updated = None
        if target and worker and not worker.done():
            pin = context.bot_data["active_pin"]
            cached = pin.last_balances
            if cached and cached[:3] == (row.scope, revision.thread_id, revision.stamp):
                try:
                    async with asyncio.timeout(2):
                        await refresh_pin(context, owner, target=target, balances=cached[3])
                except Exception:
                    logger.info("Atualização do fixado adiada até a resposta.")
        from bot.prompt_panel import meter_for
        await follow(service, client_id, worker, owner, row, revision, updated or message)
        context.bot_data.pop("account_display", None)
        if automatic:
            await receive(service, owner, revision.thread_id, client_id, updated or message,
                          delivery, row.title)
        else:
            meter = meter_for(service, client_id)
            if meter and meter.tid != revision.thread_id:
                meter = None
            if delivery or (meter and (meter.previous or meter.live)):
                verify_scope(service.gate, owner, row.scope)
                verify_route(service.gate, owner, service.project, row)
                report = delivery.report(row.title) + "\n" if delivery else ""
                value, body = receipt(meter, note=report + "Confira a resposta em /status.")
                await edit(updated or message, value, gate=service.gate, owner=owner, body=body)
    finally:
        if target and not asyncio.current_task().cancelling():
            balances = await after_turn(context, owner, target, worker)
            from core.weekly_reserve import may_hold
            if (automatic and not service.outbox.pending(revision.thread_id)
                    and (not target_ticket or service.outbox.delivery(client_id)["stage"] in ("sent", "closed"))
                    and interaction is not None and context.bot_data.get("interaction") is interaction
                    and pin_target(context, owner) == target
                    and ((balances and (0 in balances[:2] or may_hold(service, owner, row, balances)))
                         or uses_priority(service, owner, revision))):
                try:
                    # O fixado pode ter acabado de verificar o turno da resposta.
                    current = context.user_data["link"]
                    if (current.thread_id, current.session, current.provider, current.stamp) != (
                            revision.thread_id, revision.session, revision.provider, revision.stamp):
                        raise DesktopError(f"A conversa mudou. Use {command_ref('refresh')}.")
                    notice = await auto_switch(context, owner, current, interaction=interaction)
                except DesktopError:
                    notice = None
                if notice and context.bot_data.get("interaction") is interaction:
                    await send_panel(context.bot, notice + "\n\nPróxima mensagem · digite aqui para revisar.", chat_id=owner,
                                     protect_content=not copy_allowed(service.gate, owner))
