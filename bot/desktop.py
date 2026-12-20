"""Interface do histórico do PC, sem os comandos do perfil isolado."""

import asyncio
import logging
import time
from dataclasses import replace

from telegram import Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, TypeHandler, filters

from core.command_names import command_ref, instructions
from bot.i18n import select_language, aliases, canonical, locale, preference, help_text
from bot.language import language_panel
from bot.activity_icons import result_heading
from bot.access import authorize
from bot.forum import Forum, TOPICS
from bot.desktop_alerts import open_alert, start_alerts, stop_alerts
from bot.account_names import account_tools, deadline_menu, finish_deadline, finish_alias, show_aliases, start_alias
from bot.desktop_panels import PAGE_TTL, panel, take_action
from bot.private_draft import Draft, destination, hold, latest, validate
from bot.turn_report import CONTINUE, Delivery
from bot.limit_cards import limit_card
from bot.telegram_rich import DIVIDER, content as rich_content, reply_rich
from bot.desktop_ui import ACCOUNTS, CHATS, HELP, HOME, PRIVACY, USAGE, NAV, account_status, account_summary, body_pages, edit, order_button, ordering, send_panel, styled
from bot.selection import fresh_target, remember
from bot.private_menu import ActivePin, can_release, recheck_pin, DESKTOP_COMMANDS, pin_target, refresh_pin, selected_limits
from core import security
from core.telegram_settings import copy_allowed, names, preferences, set_alert_previews, set_alerts, set_copy
from bot.conversation_accounts import PRIORITY_OFF, PRIORITY_ON, priority_setting, uses_priority
from bot.conversation_accounts import auto_switch, handle_route, send_selected, show_routes, switch_setting, track
from bot.conversation_release import handle_release
from core.account_desktop import AccountDesktop
from bot.desktop_usage import show_login_options, usage_command
from core.desktop_profiles import workspace_label
from core.desktop_rpc import DesktopError
from core.limit_display import order_key
from core.usage_profiles import account_emails, list_accounts, scope_for, verify_scope

logger = logging.getLogger(__name__)
ACCOUNTS_PER_PAGE = 6


def chunks(text, limit=3300):
    """O Telegram conta unidades UTF-16. Não cortar emojis, descartar espaços ou resumir."""
    if not text:
        yield ""
    for part in body_pages([("", text)], limit):
        yield part.text


async def show_home(update, context):
    service = context.bot_data["desktop"]
    context.user_data.pop("target", None)
    title = context.user_data.get("active_name")
    lines = ["🏠 Telecode AI", "📁 " + (service.project.name[:60] if service.project else "Codex Desktop"), ""]
    owner = update.effective_user.id
    lang = locale(preference(service.gate, owner, scope_for(service.gate, owner)), update.effective_user)
    buttons = [CHATS, ACCOUNTS, USAGE, HELP, PRIVACY, ("✨ Novidades", ("changes",)),
               ("🌐 Language" if lang == "en" else "🌐 Idioma", ("language",))]
    if "forum" in context.bot_data:
        buttons.insert(1, TOPICS)
    if isinstance(service, AccountDesktop):
        if service.route and service.route in service.routes(update.effective_user.id):
            lines.append(f"👤 Envio · {service.route.name} · {workspace_label(service.route.kind)}")
        else:
            lines.append("👤 Escolha uma conta em Contas para enviar mensagens.")
    if title and context.user_data.get("selected"):
        lines.extend(["", "💬 " + " ".join(title.split())[:75]])
        buttons.insert(0, ("▶️ Retomar conversa", ("current",)))
    else:
        lines.extend(["", "Abra Conversas para escolher um histórico do PC."])
    await panel(update, context, "\n".join(lines), buttons)


async def show_privacy(update, context, section=None):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    scope = scope_for(service.gate, owner)
    settings = preferences(service.gate, owner, scope)
    enabled = not security.policy.level and settings.get("allow_copy", False)
    alerts = settings.get("alerts", True)
    previews = not security.policy.level and settings.get("alert_previews", False)
    preview_status = "👁 Prévias ativadas" if previews else "🙈 Prévias desativadas"
    preview_action = "🙈 Desativar prévias" if previews else "👁 Ativar prévias"
    alert_status = "🔔 Alertas ativos" if alerts else "🔕 Alertas desativados"
    alert_action = "🔕 Desativar alertas" if alerts else "🔔 Ativar alertas"
    restore = settings.get("auto_restore", True)
    resume_status = "🟢 Retomada automática ativa" if restore else "⚪ Retomada automática desativada"
    resume_action = "⏸ Desativar retomada" if restore else "▶️ Ativar retomada"
    status = "🟢 Cópia permitida" if enabled else "🔒 Cópia bloqueada"
    action = "🔒 Bloquear cópia" if enabled else "📋 Permitir cópia e encaminhamento"
    desktop = isinstance(service, AccountDesktop)
    if section == "alerts":
        buttons = [(alert_action, ("set_alerts", scope, not alerts))]
        if not security.policy.level:
            buttons.append((preview_action, ("set_alert_previews", scope, not previews)))
        if desktop:
            buttons.append(("🔔 Avisos de resets", ("resets", "settings", scope)))
        return await panel(update, context,
            f"🔔 Alertas do Desktop\n\n{alert_status}\n"
            "Avisos de contas e conversas do projeto, mesmo com outra conversa aberta. "
            "Responda às perguntas e aprove ações no PC.\n\n"
            f"{preview_status}\n"
            "Permite incluir até 180 caracteres da resposta final nos alertas privados de conversas "
            "autorizadas. O trecho pode aparecer na tela bloqueada.",
            buttons + [PRIVACY, HOME])
    monitor = settings.get("monitor", True)
    live_info = "🧠 Acompanhamento em tempo real · " + ("ativo" if monitor else "desativado")
    if section == "monitor" and desktop:
        buttons = [("⏸ Desativar acompanhamento" if monitor else "▶️ Ativar acompanhamento",
                    ("monitor", scope, not monitor))]
        live_info += "\n\nAtividade, duração e tokens no privado e nos tópicos."
        if monitor:
            summaries = not security.policy.level and settings.get("live_summaries", True)
            live_info += "\n\nResumos do Codex · " + ("quando disponíveis" if summaries else "ocultos")
            if not security.policy.level:
                buttons.append(("🙈 Ocultar resumos" if summaries else "💭 Mostrar resumos",
                                ("live_summaries", scope, not summaries)))
        return await panel(update, context, live_info, buttons + [PRIVACY, HOME])
    buttons = [("🛡 Central de Segurança", ("security",)),
               ("🔔 Alertas do Desktop", ("privacy_alerts",))]
    if desktop:
        buttons.extend([("🧠 Acompanhamento", ("privacy_monitor",)),
                        ("🔐 Permissões do projeto", ("permissions", None))])
    else:
        live_info = ""
    buttons.append((resume_action, ("set_restore", scope, not restore)))
    if security.policy.level:
        status += " pela Central de Segurança"
    else:
        buttons.append((action, ("set_copy", scope, not enabled)))
        if desktop:
            private = settings.get("private_reviews", False)
            buttons.append(("🔐 Aprovações · " + ("Só privado" if private else "No tópico"),
                            ("set_review", scope, not private)))
    await panel(update, context,
                f"🔐 Permissões do Telegram\n\n{alert_status}\n{preview_status}\n"
                f"{live_info}\n\n{resume_status}\n"
                "Ao reiniciar, o bot verifica a conta e a conversa antes de retomá-las. "
                "Desativar apaga as seleções salvas, inclusive as dos tópicos, e mantém a sessão atual.\n\n"
                f"{status}\n\n"
                "A cópia libera também o encaminhamento de todos os painéis privados, inclusive e-mails "
                f"em {command_ref('accounts')} e na edição de apelidos, alertas, confirmações e o fixado."
                f"\n\nCada grupo tem sua própria permissão de cópia em {command_ref('topics')}.\n\n"
                f"Mensagens antigas não mudam. Reabra o painel ou use {command_ref('refresh')}.",
                buttons + [("🔄 Reabrir conversa", ("current",)), HOME])


async def show_help(update, context):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    lang = locale(preference(service.gate, owner, scope_for(service.gate, owner)), update.effective_user)
    keys = context.bot_data.get("private_commands", DESKTOP_COMMANDS)
    await panel(update, context, help_text(keys, lang), [CHATS, ACCOUNTS, PRIVACY, HOME])


async def show_chats(update, context, cursor=None):
    service = context.bot_data["desktop"]
    context.user_data.pop("target", None)
    chats, older = await service.chats(update.effective_user.id, cursor)
    current = context.user_data.get("selected")
    buttons = []
    locked = {}
    if isinstance(service, AccountDesktop):
        from core.telegram_settings import exclusive_chats, exclusive_key
        owner = update.effective_user.id
        bindings = exclusive_chats(service.gate, owner, scope_for(service.gate, owner))
        locked = {tid: ref for ref, tid in bindings.items() if tid}
    for tid, name in chats:
        action = ("read", tid, None, 0)
        label = " ".join(name.split())[:56 if tid in locked else 60]
        if tid in locked:
            label = "🔒 " + label
            if not service.route or exclusive_key(service.route) != locked[tid]:
                action = ("exclusive", None)
        buttons.append((("📌 " if tid == current else "") + label, action))
    if isinstance(service, AccountDesktop) and not cursor:
        from bot.exclusive import PRIVATE
        buttons.insert(0, PRIVATE)
    if older:
        buttons.append(("Mais conversas ›", ("list", older)))
    if cursor:
        buttons.append(("« Primeiras conversas", ("list", None)))
    if current:
        buttons.append(("🔄 Retomar conversa ativa", ("current",)))
        buttons.append(("📨 Consultar envio", ("active_status",)))
    buttons.append(HOME)
    text = ("💬 Conversas do PC\n\nEscolha uma conversa para ler as mensagens originais."
            if chats else "💬 Conversas do PC\n\nNenhuma conversa disponível neste projeto.")
    await panel(update, context, text, buttons)


async def show_history(update, context, tid, cursor=None, index=0, previous=None, *, release=False):
    service = context.bot_data["desktop"]
    context.user_data.pop("target", None)
    link = context.user_data.get("link")
    if previous is None and link and link.thread_id == tid:
        previous = link
    revision, name, content, older = await service.history(
        update.effective_user.id, tid, cursor, previous=previous, structured=True)
    context.user_data.clear()
    context.user_data["link"] = revision
    name = " ".join(name.split())
    context.user_data["active_name"] = name
    pages = list(body_pages(content))
    index = min(index, len(pages) - 1)
    context.user_data["selected"] = tid
    remember(context, update.effective_user.id)
    if release and isinstance(service, AccountDesktop) and can_release(service, revision):
        return await handle_release(update, context, "free_pc", (revision,), panel)
    if (release and isinstance(service, AccountDesktop) and service.route
            and revision.availability == "busy"):
        from bot.release_watch import automatic
        from bot.selection import snapshot
        from core.lock_diagnostics import diagnosis
        owner = update.effective_user.id
        detail = await diagnosis(tid, revision.status)
        saved = snapshot(service, owner, scope_for(service.gate, owner), revision)
        return await panel(update, context, detail + "\n\nNão arquive a conversa.\n" +
                           automatic(service, owner, saved), [("Atualizar conversa", ("read", tid, None, 0))])
    receipt = service.outbox.pending(tid)
    account_mode = isinstance(service, AccountDesktop)
    choose_account = account_mode and not service.route
    account_name = names(service.gate, update.effective_user.id).get(revision.stamp[0], f"Conta {revision.number}")
    label = f"{account_name} · {workspace_label(revision.workspace_type)}"
    title = f"💬 {name[:70]}\n👤 {label}"
    mode = "Somente leitura"
    buttons = []
    if account_mode:
        role = "Leitura" if choose_account else "Envio"
        title = f"💬 {name[:70]}\n👤 {role} · {label}"
    if receipt:
        mode = "Há um envio em acompanhamento. Use /status."
    elif cursor:
        mode = "Histórico · volte ao turno mais recente para continuar."
    elif account_mode:
        if revision.availability == "busy":
            if service.route:
                context.user_data["continuous"] = destination(service, update.effective_user.id, revision)
            mode = "🔒 Em uso no PC\nConclua o trabalho no PC e toque em Atualizar disponibilidade."
            if can_release(service, revision):
                mode = "🔒 Em uso no PC\nO último turno terminou. Toque em Liberar conversa do PC para conferir a trava."
                buttons.append(("🔓 Liberar conversa do PC", ("free_pc", revision)))
            if service.route:
                buttons.append(("🔔 Avisar quando livre", ("notify_pc", revision)))
        elif revision.availability != "available":
            mode = f"⚪ Disponibilidade não confirmada\nConfira a conversa no PC e use {command_ref('refresh')}."
        elif choose_account:
            mode = "🟢 Disponível\nPara continuar, toque em Escolher conta de envio."
        elif revision.method == "turn/start":
            mode = "🟢 Disponível\nDigite sua mensagem para revisão. Ao confirmar, o bot verificará o Codex no PC."
            if revision.abort_stamp:
                mode = "⏸ Turno interrompido. Confira o pedido abaixo. Você pode digitar uma correção ou continuar."
                buttons.append(("🔄 Continuar tarefa", ("continue_task", revision)))
            context.user_data["target"] = (revision, name, time.monotonic())
            context.user_data["continuous"] = destination(service, update.effective_user.id, revision)
        if choose_account and revision.availability == "available":
            buttons.append(("Escolher conta de envio", ("accounts",)))
    elif service.allow_input and revision.method:
        context.user_data["target"] = (revision, name, time.monotonic())
        mode = "Envie texto para revisar antes de confirmar na fila do Codex."
    elif service.allow_input:
        mode = "Entrada indisponível. Confira o estado da conversa no PC."
    if receipt:
        buttons.append(("Consultar envio", ("status", tid)))
    if index:
        buttons.append(("Parte anterior", ("read", tid, cursor, index - 1)))
    if index + 1 < len(pages):
        buttons.append(("Próxima parte", ("read", tid, cursor, index + 1)))
    if older:
        buttons.append(("Turno anterior", ("read", tid, older, 0)))
    refresh = "Atualizar disponibilidade" if account_mode and not cursor else "Atualizar e ir ao mais recente"
    buttons.append((refresh, ("read", tid, None, 0)))
    if account_mode and service.exclusive(update.effective_user.id, tid):
        title += "\n🔒 Exclusiva desta conta"
    elif account_mode and not choose_account and not cursor and not receipt:
        active = uses_priority(service, update.effective_user.id, revision)
        buttons.append((PRIORITY_OFF if active else PRIORITY_ON, ("priority", revision, not active)))
        from core.telegram_settings import global_account
        if active and uses_priority(service, update.effective_user.id, revision, follow=True):
            title += "\n🌐 Seguir global"
        else:
            if active:
                title += "\n⚡ Prioridade automática"
            if global_account(service.gate, update.effective_user.id, service.route.scope):
                buttons.append(("🌐 Seguir global", ("follow_global", revision)))
    if not choose_account:
        buttons.append(ACCOUNTS)
    elif revision.availability != "available":
        buttons.append(("Escolher conta de envio", ("accounts",)))
    if "forum" in context.bot_data and service.route:
        buttons.append(("🗂 Criar ou vincular tópico", ("topics",)))
    buttons.extend([CHATS, HOME])
    where = "Histórico" if cursor else "Último turno"
    body = pages[index]
    await panel(update, context, f"{title}\n\n{mode}\n\n📖 {where} · {index + 1}/{len(pages)}\n\n{body.text}",
                buttons, body=body)
    await refresh_pin(context, update.effective_user.id)


async def show_accounts(update, context, page=None):
    service = context.bot_data["desktop"]
    context.user_data.pop("target", None)
    if isinstance(service, AccountDesktop):
        return await show_routes(update, context, page, panel)
    owner = update.effective_user.id
    scope = scope_for(service.gate, owner)
    account = await service.accounts(owner)
    verify_scope(service.gate, owner, scope)
    number = account.number
    # Os espaços só de limites não recebem um número de autorização de conversas.
    labels = names(service.gate, owner)
    account_name = labels.get(account.active, f"Conta {number}")
    try:
        accounts = list_accounts(service.gate, owner, scope)
    except (DesktopError, OSError, ValueError, TypeError):
        accounts = ()  # Preservar o menu se o cadastro de limites estiver indisponível.
    extra = tuple(row for row in accounts if row.number is None)
    count = len(account.tags)
    last = (count + len(extra) - 1) // ACCOUNTS_PER_PAGE
    tags = account.tags + tuple(row.tag for row in extra)
    entries = account.entries + tuple((None, row.kind) for row in extra)
    priority = ordering(context.bot_data, scope)
    limits = {}
    emails = await account_emails(service.gate, owner, scope, accounts, set(tags), limits=limits,
                                  active=account.active, desktop=service.connector) if accounts else {}
    indices = sorted(range(len(tags)), key=lambda i: order_key(labels.get(tags[i], f"Conta {i+1}"),
                                                              limits.get(tags[i]), priority))
    if page is None:
        page = 0
    page = min(page, last)
    start = page * ACCOUNTS_PER_PAGE
    visible = indices[start:start + ACCOUNTS_PER_PAGE]
    verify_scope(service.gate, owner, scope)
    lines = [f"👤 Contas autorizadas · {count} para conversas", account_summary(tags, limits)]
    if extra:
        lines.append(f"Só limites · {len(extra)}")
    buttons = []
    for i in visible:
        email, category = entries[i]
        index = i + 1
        tag = tags[index - 1]
        title = labels.get(tag, f"Conta {index}")
        row = f"{title} · {workspace_label(category)}"
        if index > count:
            row += " · Só limites"
        lines.extend(["", DIVIDER, "", f"✅ {row} · Ativa no servidor local" if index == number else "🔹 " + row,
                      "📧 " + (email or emails.get(tag) or "E-mail indisponível"), "", account_status(limits.get(tag))])
    lines.extend(["", DIVIDER])
    label, key = order_button(priority, "accounts")
    buttons.append((label, NAV[key]))
    if last:
        lines.append(f"\nPágina {page + 1} de {last + 1}")
        if page:
            buttons.append(("Contas anteriores", ("accounts", page - 1)))
        if page < last:
            buttons.append(("Mais contas", ("accounts", page + 1)))
    lines.append("")
    if number:
        if number - 1 not in visible:
            lines.append(f"A {account_name} está ativa no servidor local.")
        if service.selected == account.stamp:
            lines.append(f"O bot está usando a {account_name}.")
            previous = context.user_data.get("link")
            if previous:
                buttons.append(("Verificar conversa original", ("read", previous.thread_id, None, 0, previous)))
        else:
            lines.append(f"Confirme a {account_name} para usá-la no Telegram.")
            buttons.append((f"Confirmar {account_name}", ("select", replace(account, entries=()))))
    else:
        lines.append("A conta ativa no servidor local ainda não está autorizada. Use registrar_conta.cmd no PC.")
    if any(entries[i][1] is None for i in visible if i < count):
        lines.append("Para atualizar um cadastro antigo, selecione o espaço no PC e execute registrar_conta.cmd.")
    lines.append("\nO servidor de conversas pode usar uma conta diferente da janela do Codex.")
    buttons.extend(account_tools(service, owner))
    lines.append("Para trocar, conclua os envios pendentes, selecione a conta no PC e toque em Verificar conta.")
    buttons.extend([("Verificar conta", ("accounts",)), USAGE, HOME])
    await panel(update, context, "\n".join(lines), buttons)


STATUS = {
    "none": "Nenhum envio pendente para esta conversa.",
    "queued": "Na fila original. Se a conversa estiver fechada, abra-a no PC.",
    "checking": "🔎 Verificando a conversa e os processos do Codex. O pedido ainda não foi enviado.",
    "sending": "📤 Enviando ao Codex. Aguardando confirmação de recebimento.",
    "running": "O Codex está respondendo.",
    "delivering": "Verificando o resultado e a entrega no destino original. Consulte /history.",
    "unknown": "Ainda não foi possível localizar o envio. Confira o PC antes de repetir.",
    "uncertain": "⏸ Interrupção sem resposta final. O recibo continua pendente. Confira /status antes de repetir o pedido.",
    "completed": "Resposta recebida. Use /atualizar para abrir o turno completo.",
    "interrupted": "⏸ Turno interrompido. Recibo encerrado. Nada reenviado. Confira o pedido antes de continuar.",
    "failed": "O turno falhou. Confira o PC antes de tentar de novo.",
}


async def show_status(update, context, tid):
    state, answer = await context.bot_data["desktop"].status(update.effective_user.id, tid)
    context.user_data.pop("target", None)
    buttons = [("Abrir conversa", ("read", tid, None, 0))]
    if state in ("unknown", "uncertain"):
        pending = context.bot_data["desktop"].outbox.pending(tid)
        if pending:
            buttons.append(("Revisar recibo local", ("review", tid, pending.client_id)))
    if state in ("checking", "sending", "queued", "running", "uncertain", "unknown"):
        buttons.insert(0, ("Consultar envio", ("status", tid)))
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    view = context.user_data.get("link")
    title = context.user_data.get("active_name")
    header = ""
    target = None
    if view and title and tid == view.thread_id == context.user_data.get("selected"):
        scope = scope_for(service.gate, owner)
        route = getattr(service, "route", None)
        target = pin_target(context, owner)
        started = time.monotonic()
        try:
            limits = await selected_limits(service, owner, scope, view, route)
        except (DesktopError, OSError, ValueError):
            limits = None
        verify_scope(service.gate, owner, scope)
        if route != getattr(service, "route", None) or target != pin_target(context, owner):
            raise DesktopError("A conta mudou. Consulte /status novamente.")
        account = route.title if route else (
            names(service.gate, owner).get(view.stamp[0], f"Conta {view.number}") +
            " · " + workspace_label(view.workspace_type))
        role = "Envio" if route else "Leitura"
        details = limit_card(limits, dates=False, compact=True) if limits else "⚪ Limites indisponíveis"
        note = service.outbox.delivery_note(scope, tid) if state == "none" else ""
        header = (f"💬 {title[:70]}\n👤 {role} · {account}\n\n📨 {instructions(note or STATUS[state])}\n\n"
                  f"📊 Limites da conta\n{details}")
        if route:
            from bot.limit_cards import status_metrics
            header += "\n\n" + status_metrics(service, owner, scope, view, route.tag)
            buttons[:0] = [("🤖 Modelo", ("model",)), ("⚡ Esforço", ("effort",))]
        cached = context.bot_data.get("capacity")
        if cached and cached[:2] == (scope, service.project) and 0 <= time.monotonic()-cached[2] < 300:
            header += "\n\n" + cached[3] + " · última consulta"
        else:
            header += f"\n\n📊 Saldo geral · consulte {command_ref('usage')}"
        balances = limits.remaining if limits else (None, None)
        if target:
            await recheck_pin(context, owner, target)
            if target != pin_target(context, owner):
                raise DesktopError("A seleção mudou. Consulte /status novamente.")
            view = context.user_data["link"]
    actions = context.user_data.get("panel", (None, None, []))[2]
    if header and isinstance(service, AccountDesktop) and route:
        if view.availability == "busy" or (actions and actions[0][0] == "review_draft"):
            from core.lock_diagnostics import diagnosis
            header += "\n\n" + await diagnosis(tid, view.status)
            verify_scope(service.gate, owner, scope)
            if route != service.route or target != pin_target(context, owner):
                raise DesktopError("A seleção mudou. Consulte /status novamente.")
        if actions and actions[0][0] == "review_draft":
            _, original, draft = actions[0]
            validate(context, owner, original, draft)
            buttons.insert(0, ("📝 Revisar rascunho", actions[0]))
    # Reservar espaço para o cabeçalho e a navegação de uma resposta longa.
    room = 4000 - len(header.encode("utf-16-le")) // 2
    text, body = result_text(state, answer, limit=min(2900, room) if header else 3300)
    if header:
        text = header + ("\n\n" + text if body else "")
    await panel(update, context, text, buttons + [CHATS, HOME], body=body, limits=bool(header))
    if target:
        await refresh_pin(context, owner, target=target, started=started, balances=balances)
        if (not (actions and actions[0][0] == "review_draft")
                and state in ("completed", "failed", "interrupted") and isinstance(service, AccountDesktop)
                and pin_target(context, owner) == target and uses_priority(service, owner, view)):
            current = context.user_data["link"]
            try:
                notice = await auto_switch(context, owner, current, interaction=context.bot_data.get("interaction"))
            except (DesktopError, OSError):
                logger.warning("Prioridade a verificar no próximo pedido.")
                return
            if notice:
                await send_panel(context.bot, notice + "\n\nPróxima mensagem · digite aqui para revisar.", chat_id=owner,
                                 protect_content=not copy_allowed(service.gate, owner))


def result_text(state, answer, *, limit=3300):
    if not answer:
        return result_heading(state, answer) + "\n\n" + instructions(STATUS[state]), None
    parts = body_pages([("Codex", answer)], limit)
    first = next(parts)
    suffix = f"\n\nUse {command_ref('refresh')} para ler as demais partes." if next(parts, None) else ""
    return first.text + suffix, first


async def receive_reply(service, user_id, tid, client_id, message, delivery=None, used=None):
    """Uma resposta, apenas para o envio confirmado no chat privado. Nunca varrer outras conversas."""
    try:
        async with asyncio.timeout(150):
            # O executor de contas já terminou quando follow devolve o controle.
            wait = delivery is None
            while True:
                if wait:
                    await asyncio.sleep(5)
                wait = True
                if delivery and delivery.view:
                    state, answer = await service.status(user_id, tid, client_id, expected=delivery.view)
                else:
                    state, answer = await service.status(user_id, tid, client_id)
                if state == "none":
                    return
                if state in ("completed", "failed", "interrupted"):
                    if service.gate.paired_user_id() == user_id:
                        from bot.prompt_panel import meter_for
                        meter = meter_for(service, client_id)
                        if meter and meter.tid != tid:
                            meter = None
                        text, body = result_text(state, answer)
                        from bot.live_progress import receipt
                        delivered = bool(delivery and delivery.view and body is not None)
                        if delivered:
                            from bot.reliable_delivery import publish
                            await publish(service, user_id, delivery.view, client_id, answer, message=message)
                        report = delivery.report(used) if delivery else ""
                        if delivered:
                            await service.finish_metrics(user_id, meter)
                        if (delivery or meter) and body is None:
                            text, body = receipt(meter, result_heading(state, answer),
                                                 "\n".join(filter(None, (report, instructions(STATUS[state])))))
                            await edit(message, text, gate=service.gate, owner=user_id, body=body)
                            return
                        if (delivery or (meter and (meter.live or meter.previous))) and body is not None:
                            security.policy.require()
                            protect = not copy_allowed(service.gate, user_id)
                            # Remover o resumo transitório da confirmação, inclusive com cópia bloqueada.
                            try:
                                if protect == bool(getattr(message, "has_protected_content", None)):
                                    heading = result_heading(state, answer)
                                    note = instructions(STATUS[state]) if state != "completed" else ""
                                    if delivery and state == "completed":
                                        note = "🟢 Digite a próxima mensagem para revisar."
                                    end_text, end_body = receipt(meter, heading, "\n".join(filter(None, (report, note))))
                                    await edit(message, end_text, body=end_body, gate=service.gate, owner=user_id)
                            except Exception:
                                logger.warning("Não foi possível encerrar o painel ao vivo.")
                            if delivered:
                                return
                            security.policy.require()
                            if service.gate.paired_user_id() != user_id:
                                return
                            protect = not copy_allowed(service.gate, user_id)
                            if not await reply_rich(message, rich_content(text, body), protect):
                                security.policy.require()
                                if service.gate.paired_user_id() == user_id:
                                    await message.reply_text(text, protect_content=not copy_allowed(service.gate, user_id),
                                                             **styled(text, body=body))
                            return
                        if body is not None and copy_allowed(service.gate, user_id):
                            if not await reply_rich(message, rich_content(text, body), False):
                                await message.reply_text(text, protect_content=False, **styled(text, body=body))
                            if not getattr(message, "has_protected_content", None):
                                await edit(message, f"✅ Resposta recebida\n\nUse {command_ref('refresh')} para rever o turno completo.",
                                           gate=service.gate, owner=user_id)
                        else:
                            await edit(message, text, gate=service.gate, owner=user_id, body=body)
                    return
    except Exception as exc:
        logger.warning("Recebimento interrompido (%s)", type(exc).__name__)
        if delivery and delivery.view:
            try:
                security.policy.require()
                scope = scope_for(service.gate, user_id)
                notice = service.outbox.delivery_note(scope, tid, client=client_id)
                if not notice:
                    notice = "⏳ Verificação pendente. Consulte /status antes de repetir."
                await edit(message, instructions(notice), gate=service.gate, owner=user_id)
            except Exception:
                logger.info("Aviso de entrega disponível em /status.")


async def prepare_draft(update, context, revision, draft, *, refresh=True, send=False):
    owner = update.effective_user.id
    service = context.bot_data["desktop"]
    state = context.user_data
    validate(context, owner, revision, draft)
    if refresh:
        revision = await latest(update, context, revision, draft)
        if not revision:
            return
    notice = await auto_switch(context, owner, revision)
    if notice:
        revision = state["link"]
        draft = replace(draft, destination=destination(service, owner, revision))
    validate(context, owner, revision, draft)
    state["continuous"] = draft.destination
    if send and not notice:
        return revision, draft
    await confirm_account(update, context, revision, draft, state["active_name"], notice)


async def confirm_account(update, context, revision, draft, name, notice=None):
    service = context.bot_data["desktop"]
    row = service.route
    if not row or revision.stamp != (row.tag, service.session):
        raise DesktopError("A seleção mudou. Reabra a conversa.")
    from core.prompt_usage import title
    from core.project_access import indicator
    from core.telegram_settings import live_notice
    tracking = live_notice(service.gate, update.effective_user.id, row.scope)
    if not notice and draft.delivery.origin != row.title:
        notice = f"🔄 Troca automática · {draft.delivery.origin} → {row.title}"
    if service.exclusive(update.effective_user.id, revision.thread_id, enforce=True):
        notice = "🔒 Conversa exclusiva desta conta" + ("\n" + notice if notice else "")
    instruction = ("🔄 Instrução de continuação\n" + CONTINUE + "\n\n") if draft.abort_stamp else ""
    prefix = indicator(service) + "\n" + (notice + "\n\n" if notice else "") + "🧠 " + title(revision.preference or revision.model_pair) + "\n"
    return await panel(update, context,
        f"{prefix}📨 Confirmar envio?\n\n👤 {row.title}\n📁 {service.project.name[:60]}\n💬 {name[:70]}\n\n"
        f"{instruction}{tracking}O contexto original poderá ser compartilhado com esta conta e espaço. "
        "Confira o texto acima. Deixe esta conversa livre no PC até a resposta. "
        "Desktop e VS Code podem continuar abertos em outras conversas.",
        [("Enviar e receber esta resposta", ("send_reply", revision, draft)),
         ("Enviar e consultar manualmente", ("send", revision, draft)),
         ("Cancelar", ("read", revision.thread_id, None, 0))])


async def dispatch(update, context):
    started = time.monotonic()
    context.bot_data["interaction"] = object()
    query = update.callback_query
    user_id = update.effective_user.id
    select_language(context.bot_data["desktop"].gate, user_id, update.effective_user)
    if query:
        context.user_data.pop("topic_search", None)
    if query and query.data == "nav:capacity":
        from core.telegram_settings import THRESHOLDS, capacity_threshold
        await query.answer()
        gate = context.bot_data["desktop"].gate
        scope = scope_for(gate, user_id)
        context.user_data.pop("target", None)
        current = capacity_threshold(gate, user_id, scope)
        return await panel(update, context, "🔔 Capacidade utilizável\n\nAvisar quando 5h ou semanal chegar "
                           "ao percentual escolhido. Requer alertas do Desktop ativos e leituras completas.",
                           [(("✓ " if v == current else "") + (f"{v}%" if v else "Desativado"),
                             ("capacity_set", scope, v)) for v in THRESHOLDS] + [HOME])
    if query and isinstance(query.data, str) and query.data.startswith("ga:") and "forum" in context.bot_data:
        from bot.group_commands import choose
        await query.answer()
        context.user_data.pop("editing_deadline", None)
        context.user_data.pop("editing_alias", None)
        _, chat, topic, version = query.data.split(":")
        return await choose(update, context, int(chat), int(topic), version)
    if query and isinstance(query.data, str) and query.data.startswith("migrate:") and "forum" in context.bot_data:
        from bot.group_migration import open_notice
        await query.answer()
        context.user_data.pop("editing_deadline", None)
        context.user_data.pop("editing_alias", None)
        return await open_notice(update, context, query.data)
    if query and isinstance(query.data, str) and query.data.startswith("origin:") and "forum" in context.bot_data:
        from bot.topic_origin import respond
        await query.answer()
        context.user_data.pop("target", None)
        result = await respond(context.bot_data["forum"], user_id, query.data)
        return await panel(update, context, result, [HOME])
    if query and isinstance(query.data, str) and query.data.startswith("suggest:"):
        from bot.topic_sync import respond
        await query.answer()
        context.user_data.pop("target", None)
        result = await respond(context.bot_data["forum"], user_id, query.data)
        return await panel(update, context, result, [HOME])
    if query and isinstance(query.data, str) and query.data.startswith("alert:"):
        await query.answer()
        return await open_alert(update, context, panel, query.data)
    if query:
        value = await take_action(update, context)
        if not value:
            return
        action, *args = value
        service = context.bot_data["desktop"]
        if action == "language":
            return await language_panel(update, context, service.gate, *args)
        if action == "security" or (security.policy.level and action in ("set_copy", "set_alert_previews")):
            from core.project_access import indicator
            return await panel(update, context, security.policy.describe() + "\n\nProjeto · " +
                               indicator(context.bot_data["desktop"]), [PRIVACY, HOME])
        if action == "cycles":
            from bot.cycle_panel import show
            return await show(update, context, panel, *args)
        if action == "resets":
            from bot.reset_panel import show
            return await show(update, context, panel, *args)
        if action in ("privacy_alerts", "privacy_monitor"):
            return await show_privacy(update, context, action.removeprefix("privacy_"))
        if action == "live_summaries":
            from core.telegram_settings import set_live_summaries
            set_live_summaries(service.gate, user_id, *args)
            return await show_privacy(update, context, "monitor")
        if action == "monitor":
            from core.telegram_settings import set_monitor
            set_monitor(service.gate, user_id, *args)
            return await show_privacy(update, context, "monitor")
        if action == "capacity_set":
            from core.telegram_settings import capacity_threshold
            value = capacity_threshold(service.gate, user_id, *args)
            return await panel(update, context, f"🔔 Alerta geral · {value}%" if value else
                               "Alerta geral desativado.", [HOME])
        if action == "order":
            action, priority = args
            context.bot_data["account_order"] = scope_for(service.gate, user_id), priority
            args = []
        if action == "group_account" and "forum" in context.bot_data:
            from bot.group_commands import choose
            return await choose(update, context, *args)
        if action.startswith("topics") and "forum" in context.bot_data:
            return await context.bot_data["forum"].menu(update, context, action, *args)
        if action in ("model", "effort"):
            from bot.prompt_panel import selector
            return await selector(context, user_id, action=args, update=update, effort="" if action == "effort" else None)
        if action == "changes":
            from pathlib import Path
            releases = (Path(__file__).resolve().parents[1] / "CHANGELOG.md").read_text(encoding="utf-8").split("\n## ")[1:]
            index = args[0] if args else 0
            title, body = releases[index].strip().split("\n", 1)
            badge = "✨ Última versão" if not index else "📖 Histórico"
            text = badge + " · Telecode AI\n\n🔹 " + title + "\n\n" + instructions(body.strip()).replace("- ", "• ").replace("\n", "\n\n")
            buttons = [(label, ("changes", i)) for label, i in
                       (("⬅️ Mais recente", index-1), ("Anterior ➡️", index+1)) if 0 <= i < len(releases)]
            return await panel(update, context, text, buttons + [HOME])
        if action == "home":
            return await show_home(update, context)
        if action == "alert_page":
            return await open_alert(update, context, panel, *args)
        if action == "set_review":
            from core.telegram_settings import set_private_reviews
            set_private_reviews(service.gate, user_id, *args)
            return await show_privacy(update, context)
        if action == "set_alert_previews":
            set_alert_previews(service.gate, user_id, *args)
            return await show_privacy(update, context, "alerts")
        if action in ("privacy", "set_copy", "set_restore", "set_alerts"):
            if action == "set_alerts":
                set_alerts(service.gate, user_id, *args)
                await stop_alerts(context.application)
                if args[1]:
                    start_alerts(context.application)
            if action == "set_restore":
                remember(context, user_id, scope=args[0], enabled=args[1])
            if action == "set_copy":
                set_copy(service.gate, user_id, *args)
                await refresh_pin(context, user_id)
            return await show_privacy(update, context, "alerts" if action == "set_alerts" else None)
        if action == "help":
            return await show_help(update, context)
        if action in ("current", "active_status"):
            tid = context.user_data.get("selected")
            if not tid:
                return await show_chats(update, context)
            if action == "active_status":
                return await show_status(update, context, tid)
            return await show_history(update, context, tid)
        if action == "reserve":
            from bot.reserve_menu import menu as reserve_menu
            return await reserve_menu(update, context, panel, *args)
        if action == "reset_plan":
            from bot.account_names import shared_deadline
            return await shared_deadline(update, context, panel, *args)
        if action == "deadlines":
            return await show_aliases(update, context, panel, *args, deadlines=True)
        if action == "deadline":
            return await deadline_menu(update, context, panel, *args)
        if action == "aliases":
            return await show_aliases(update, context, panel, *args)
        if action == "alias_edit":
            return await start_alias(update, context, panel, *args)
        if action == "alias_remove":
            return await finish_alias(update, context, panel, *args)
        if action == "login_options":
            return await show_login_options(update, context, panel, args[0])
        if action == "enroll":
            return await usage_command(update, context, enrollment_scope=args[0], destination=args[1])
        if action == "exclusive" and isinstance(service, AccountDesktop):
            from bot.exclusive import menu
            return await menu(update, context, *args)
        if action in ("global_account", "follow_global") and isinstance(service, AccountDesktop):
            from bot.conversation_accounts import global_menu, follow_setting
            callback = global_menu if action == "global_account" else follow_setting
            return await callback(update, context, panel, *args)
        if action == "priority" and isinstance(service, AccountDesktop):
            return await priority_setting(update, context, panel, *args)
        if action in ("switch", "switch_confirm") and isinstance(service, AccountDesktop):
            return await switch_setting(update, context, panel, action, *args)
        if action == "permissions" and isinstance(service, AccountDesktop):
            return await show_routes(update, context, args[0], panel, permissions=True)
        if action == "list":
            return await show_chats(update, context, *args)
        if action == "continue_task" and isinstance(service, AccountDesktop):
            view = args[0]
            if not view.abort_stamp or context.user_data.get("link") is not view or not service.route:
                raise DesktopError("A seleção mudou. Confira /status.")
            draft = Draft(CONTINUE, Delivery(service.route.title), destination(service, user_id, view), view.abort_stamp)
            return await prepare_draft(update, context, view, draft)
        if action == "read":
            return await show_history(update, context, *args)
        if action in ("notify_pc", "cancel_notify"):
            from bot.release_watch import private
            return await private(update, context, panel, *args)
        if action in ("free_pc", "confirm_pc", "check_pc", "assist_pc", "restore_pc"):
            return await handle_release(update, context, action, args, panel)
        if action == "lifecycle" and isinstance(service, AccountDesktop):
            from bot.account_lifecycle import manage_accounts
            return await manage_accounts(update, context, panel, *args)
        if action == "account_options" and isinstance(service, AccountDesktop):
            from bot.conversation_accounts import account_options
            return await account_options(update, context, panel, *args)
        if action == "accounts":
            return await show_accounts(update, context, *args)
        if action in ("charts", "chart"):
            from bot.usage_charts import charts
            return await charts(update, context, panel, *args)
        if action == "usage":
            return await usage_command(update, context, mode=args[0] if args else None)
        if action in ("permission", "choose"):
            return await handle_route(update, context, action, args, panel)
        if action == "select":
            number = await context.bot_data["desktop"].select(user_id, args[0])
            remember(context, user_id)
            previous = context.user_data.get("link")
            context.user_data.pop("target", None)
            buttons = [("Conversas", ("list", None))]
            if previous:
                buttons.insert(0, ("Verificar conversa original", ("read", previous.thread_id, None, 0, previous)))
            kind = workspace_label(args[0].workspace_type)
            label = names(service.gate, user_id).get(args[0].active, f"Conta {number}")
            return await panel(update, context, f"✅ {label} selecionada · {kind}\n\n"
                               "O histórico só será aberto se o Codex permitir.", buttons)
        if action == "review" and isinstance(service, AccountDesktop) and service.route:
            tid, client_id = args
            receipt = service.outbox.pending(tid)
            if not receipt or receipt.client_id != client_id or context.user_data.get("selected") != tid:
                raise DesktopError("Recibo alterado. Confira /status.")
            view, name, *_ = await service.history(user_id, tid, previous=context.user_data.get("link"))
            if view.status[1] == "interrupted":
                proof = await service.review_receipt(user_id, view, receipt)
                return await panel(update, context,
                    f"⏸ Interrupção confirmada\n💬 {name[:70]}\n👤 {service.route.title}\n\n"
                    "Pode haver trabalho parcial. Encerrar remove só o recibo local. Nada será reenviado.",
                    [("✅ Encerrar recibo", ("release", view, receipt, proof)), ("Voltar", ("status", tid))])
        if action == "review":
            return await panel(update, context,
                "🧾 Revisar recibo\n\nConfira no PC se o envio saiu da fila e se a execução acabou. "
                "Encerrar o recibo libera novos envios e não altera a conversa. "
                "Repetir o mesmo pedido pode duplicar o trabalho.",
                [("Voltar", ("status", args[0])), ("Conferi no PC, encerrar recibo", ("release", *args))])
        if action == "release" and len(args) == 3 and isinstance(service, AccountDesktop):
            view, receipt, proof = args
            if context.user_data.get("selected") != view.thread_id:
                raise DesktopError("Conversa alterada. Confira /status.")
            await service.review_receipt(user_id, view, receipt, confirm=proof)
            return await panel(update, context, "✅ Recibo encerrado. Nada reenviado.",
                               [("📝 Revisar pedido", ("read", view.thread_id, None, 0, view))])
        if action == "release":
            await context.bot_data["desktop"].acknowledge(user_id, *args)
            return await panel(update, context, "✅ Recibo local encerrado\n\nNenhum pedido reenviado.",
                               [("Atualizar", ("read", args[0], None, 0))])
        if action == "status":
            return await show_status(update, context, *args)
        if action in ("send", "send_reply", "review_draft"):
            # take_action já consumiu o botão. Revisar nunca inicia um turno.
            revision, text = args
            if isinstance(service, AccountDesktop):
                if not isinstance(text, Draft):
                    raise DesktopError("Confirmação inválida. Nada enviado.")
                ready = await prepare_draft(update, context, revision, text, send=action != "review_draft")
                if not ready:
                    return
                revision, draft = ready
                row = service.route
                message = await panel(update, context, f"🔎 Verificando a conversa\n\n👤 {row.title}\n\n"
                                      "A primeira verificação do Codex pode levar até 5 min.")
                checking = context.user_data["panel"]

                async def on_busy(notice, *, preparing=False):
                    # Uma resposta tardia não deve invalidar um painel mais recente.
                    if context.user_data.get("panel") is not checking:
                        return await edit(message, notice, gate=service.gate, owner=user_id)
                    await recheck_pin(context, user_id, pin_target(context, user_id))
                    if context.user_data.get("panel") is not checking:
                        return
                    await refresh_pin(context, user_id)
                    if context.user_data.get("panel") is not checking:
                        return
                    current = context.user_data.get("link")
                    await hold(update, context, current, draft, notice, preparing=preparing)

                track(context, send_selected(service, user_id, row, revision, draft.text, message,
                                             action == "send_reply", receive_reply, on_busy, context,
                                             context.bot_data["interaction"],
                                             replace(draft.delivery, confirmed=started, view=revision)))
                return
            name = context.user_data.get("active_name")
            context.user_data.clear()
            context.user_data.update(active_name=name, selected=revision.thread_id, link=revision)
            client_id = await service.send(user_id, revision, text)
            notice = f"Mensagem aceita na fila da conversa original. Use /status ou {command_ref('refresh')} para consultar."
            if action == "send_reply":
                notice += "\nAguardando esta resposta por até 2 min 30 s."
            message = await panel(update, context, notice, [("Consultar envio", ("status", revision.thread_id))])
            if action == "send_reply":
                tasks = context.bot_data.setdefault("reply_tasks", set())
                task = asyncio.create_task(receive_reply(service, user_id, revision.thread_id, client_id, message))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
            return
        return

    text = update.message.text or ""
    parts = text.split(maxsplit=1)
    username = getattr(context.bot, "username", None) if parts and parts[0].startswith("/") and "@" in parts[0] else None
    cmd = canonical(parts[0], username) if parts else ""
    ready_at = context.bot_data.get("ready_at")
    if ready_at and not cmd.startswith("/") and update.message.date.timestamp() <= ready_at:
        return await panel(update, context, "🔄 Nada enviado\n\nMensagem anterior à inicialização. Confira /status.", [CHATS, HOME])
    search = context.user_data.pop("topic_search", None)
    if search and not cmd.startswith("/"):
        key, proof, until = search
        context.user_data.pop("panel", None)
        if time.monotonic() > until:
            raise DesktopError("Pesquisa expirada. Nada enviado ao Codex.")
        from bot.topic_directory import Browse
        action = "topics_dir_query" if isinstance(proof, Browse) else "topics_pick_query"
        return await context.bot_data["forum"].menu(update, context, action, key, proof, text.strip())
    deadline = context.user_data.pop("editing_deadline", None)
    if deadline and not cmd.startswith("/"):
        context.user_data.pop("panel", None)
        context.user_data.pop("target", None)
        if time.monotonic() > deadline[-1]:
            return await panel(update, context, "⌛ Prazo de edição expirado. Nada enviado ao Codex.", [ACCOUNTS])
        return await finish_deadline(update, context, panel, *deadline[:-1], text)
    editing = context.user_data.pop("editing_alias", None)
    if editing and not cmd.startswith("/"):
        scope, row, expires = editing
        context.user_data.pop("panel", None)
        context.user_data.pop("target", None)
        if time.monotonic() > expires:
            return await panel(update, context, "⌛ Edição encerrada\n\nEscolha a conta novamente. Nada enviado ao Codex.",
                               [ACCOUNTS, HOME])
        return await finish_alias(update, context, panel, scope, row, text)
    if cmd == "/language":
        return await language_panel(update, context, context.bot_data["desktop"].gate,
                                    parts[1].strip().lower() if len(parts) > 1 else None)
    if cmd == "/topics" and "forum" in context.bot_data:
        return await context.bot_data["forum"].menu(update, context)
    if cmd in ("/model", "/effort"):
        from bot.prompt_panel import selector
        return await selector(context, user_id, update=update,
                              effort=(parts[1] if len(parts) > 1 else "") if cmd == "/effort" else None)
    if cmd == "/security":
        from core.project_access import indicator
        return await panel(update, context, security.policy.describe() + "\n\nProjeto · " +
                           indicator(context.bot_data["desktop"]), [PRIVACY, HOME])
    if cmd == "/cycles":
        from bot.cycle_panel import command
        return await command(update, context, panel, parts[1] if len(parts) > 1 else "")
    if cmd == "/resets":
        from bot.reset_panel import show
        return await show(update, context, panel)
    if cmd == "/performance":
        security.policy.require()
        service = context.bot_data["desktop"]
        scope = scope_for(service.gate, user_id)
        return await panel(update, context, service.outbox.performance(scope), [HOME])
    if cmd == "/consumption":
        from bot.usage_charts import charts
        return await charts(update, context, panel)
    if cmd == "/accounts":
        return await show_accounts(update, context)
    if cmd == "/help":
        context.user_data.pop("target", None)
        return await show_help(update, context)
    if cmd in ("/start", "/menu"):
        return await show_home(update, context)
    if cmd == "/chats":
        return await show_chats(update, context)
    tid = context.user_data.get("selected")
    if cmd in ("/watch", "/unwatch") and tid and "forum" in context.bot_data:
        from bot.release_watch import private
        return await private(update, context, panel, context.user_data.get("link"),
                             cancel=cmd == "/unwatch")
    if cmd == "/release" and tid:
        actions = context.user_data.get("panel", (None, None, []))[2]
        if actions and actions[0][0] == "review_draft":
            return await prepare_draft(update, context, *actions[0][1:])
        return await show_history(update, context, tid, release=True)
    if cmd == "/status" and tid:
        return await show_status(update, context, tid)
    if cmd in ("/refresh", "/history") and tid:
        return await show_history(update, context, tid)
    if cmd.startswith("/") or not text.strip():
        return await panel(update, context, "💬 Escolha uma conversa\n\nAbra o histórico para continuar ou atualizar.",
                           [CHATS, HOME])
    service = context.bot_data["desktop"]
    state = context.user_data
    target = state.pop("target", None)
    if isinstance(service, AccountDesktop) and service.route:
        from core.desktop import check_visible
        check_visible(text)
        state.pop("panel", None)
        delivery = Delivery(state.pop("automatic_from", service.route.title), started)
        if not target and state.get("continuous") and tid and state.get("link"):
            draft = Draft(text, delivery, state["continuous"])
            return await prepare_draft(update, context, state["link"], draft)
    if not target:
        target = await fresh_target(update, context, user_id)
    if target and isinstance(service, AccountDesktop) and service.route:
        view, _, opened = target
        draft = Draft(text, delivery, destination(service, user_id, view))
        return await prepare_draft(update, context, view, draft,
                                   refresh=time.monotonic() - opened > PAGE_TTL)
    if not target or time.monotonic() - target[2] > PAGE_TTL or isinstance(service, AccountDesktop):
        if isinstance(service, AccountDesktop) and tid:
            if not service.route:
                return await panel(update, context, "👤 Nada enviado\n\nEscolha a conta para continuar esta conversa.",
                                   [("Escolher conta de envio", ("accounts",))])
            return await panel(update, context, "🔄 Nada enviado\n\nAtualize a conversa antes de digitar de novo.",
                               [("Atualizar disponibilidade", ("read", tid, None, 0))])
        return await panel(update, context, "💬 Nada enviado\n\nAbra uma conversa e confira a conta antes de digitar.", [CHATS, HOME])
    revision, name, _ = target
    label = names(service.gate, user_id).get(revision.stamp[0], f"Conta {revision.number}")
    await panel(update, context,
                f"📨 Enviar à {label} · {workspace_label(revision.workspace_type)} · {name[:70]}?\n"
                "O Codex usará o histórico original quando a conversa estiver livre ou for reaberta no PC. "
                "Confira o texto acima e mantenha esta conta ativa até a conclusão.",
                [("Enviar e receber esta resposta", ("send_reply", revision, text)),
                 ("Enviar e consultar manualmente", ("send", revision, text)),
                 ("Cancelar", ("read", tid, None, 0))])


async def safe_dispatch(update, context):
    try:
        await dispatch(update, context)
    except Exception as exc:
        context.user_data.pop("target", None)
        context.user_data.pop("panel", None)
        logger.warning("Operação do Desktop não concluída (%s)", type(exc).__name__)
        notice = str(exc) if isinstance(exc, DesktopError) else "Não foi possível confirmar a operação local."
        text = "⚠️ Não foi possível concluir\n\n" + notice + "\n\nConfira /status antes de repetir qualquer envio."
        gate = context.bot_data["desktop"].gate
        protect = not copy_allowed(gate, update.effective_user.id)
        if not await reply_rich(update.effective_message, rich_content(text), protect):
            await update.effective_message.reply_text(text, protect_content=protect, **styled(text))


def build_desktop_application(token, desktop):
    # Atualizações em série evitam que dois toques consumam a mesma confirmação.
    from bot.security import SecureBot, screen
    app = Application.builder().bot(SecureBot(token)).concurrent_updates(False).build()
    app.add_handler(TypeHandler(Update, screen), group=-3)
    app.bot_data["desktop"] = desktop
    sending = isinstance(desktop, AccountDesktop) and desktop.allow_input
    app.bot_data["private_commands"] = tuple(key for key in DESKTOP_COMMANDS
                                              if sending or key not in ("top3", "cycles", "topics", "model", "effort", "watch", "unwatch", "release"))
    app.bot_data["active_pin"] = ActivePin(app.bot, desktop)
    if sending:
        forum = app.bot_data["forum"] = Forum(app.bot, desktop)
        from bot.topic_sync import schedule
        schedule(app, forum)
        from bot.topic_status import schedule_indicators
        schedule_indicators(app, forum)
        from bot.history_audit import schedule as schedule_history
        schedule_history(app, forum)
        from bot.release_watch import schedule as schedule_watches
        schedule_watches(app, forum)
        from bot.cycle_panel import schedule as schedule_cycles
        schedule_cycles(app)
        app.add_handler(TypeHandler(Update, forum.intercept), group=-2)
        app.add_handler(CommandHandler(aliases("topics"), safe_dispatch))
    app.add_handler(TypeHandler(Update, authorize), group=-1)
    from bot.project_review import decide
    app.add_handler(CallbackQueryHandler(decide, pattern=r"^review:[a-f0-9]{32}:(yes|no|next|renew)$"))
    if sending:
        from bot.desktop_usage import top_command
        app.add_handler(CommandHandler(aliases("top3"), top_command))
    app.add_handler(CommandHandler(aliases("usage"), usage_command))
    app.add_handler(CallbackQueryHandler(usage_command, pattern=r"^usage:"))
    app.add_handler(CallbackQueryHandler(safe_dispatch, pattern=r"^(?:pc|nav|pin|alert|suggest|origin|migrate|ga):"))
    regular = [key for key in DESKTOP_COMMANDS if key not in ("topics", "usage", "top3", "id", "lock")]
    app.add_handler(CommandHandler(aliases("start", *regular), safe_dispatch))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, safe_dispatch))
    async def stop_replies(application):
        monitor = application.bot_data.pop("delivery_task", None)
        if monitor:
            monitor.cancel()
            await asyncio.gather(monitor, return_exceptions=True)
        history = application.bot_data.pop("history_task", None)
        if history:
            history.cancel()
            await asyncio.gather(history, return_exceptions=True)
        await stop_alerts(application)
        stats = application.bot_data.pop("stats_task", None)
        if stats:
            stats.cancel()
            await asyncio.gather(stats, return_exceptions=True)
        tasks = list(application.bot_data.get("reply_tasks", ()))
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if isinstance(desktop, AccountDesktop):
            await desktop.stop_worker()

    app.post_stop = stop_replies
    return app
