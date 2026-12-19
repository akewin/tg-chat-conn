"""Configuração de nomes, separada do fluxo de texto das conversas."""

import time
from dataclasses import replace

from core import reset_plan
from core.command_names import command_ref
from core.consumption import configure, current, describe
from bot.desktop_ui import ACCOUNTS, HOME
from bot.private_menu import refresh_pin
from core.desktop_profiles import workspace_label
from core.desktop_rpc import DesktopError
from core.telegram_settings import names, rename
from core.usage_profiles import account_emails, list_accounts, scope_for, verify_scope

PAGE_SIZE = 7
EDIT_SECONDS = 300


def account_tools(service, owner):
    try:
        scope = scope_for(service.gate, owner)
    except DesktopError:
        return []
    return [("➕ Adicionar conta", ("login_options", scope)), ("✏️ Apelidos", ("aliases",)),
            ("🎯 Prazos de consumo", ("deadlines",))]


async def show_aliases(update, context, panel, page=0, *, deadlines=False):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    scope = scope_for(service.gate, owner)
    rows = list_accounts(service.gate, owner, scope)
    labels = names(service.gate, owner)
    last = max(0, (len(rows) - 1) // PAGE_SIZE)
    page = min(last, page)
    action = "deadlines" if deadlines else "aliases"
    buttons = []
    for i, row in enumerate(rows[page * PAGE_SIZE: (page + 1) * PAGE_SIZE], page * PAGE_SIZE + 1):
        label = labels.get(row.tag, f"Conta {i}")
        title = f"{label} · {workspace_label(row.kind)}"
        buttons.append((title[:64], ("deadline" if deadlines else "alias_edit", scope, row)))
    if page:
        buttons.append(("Anteriores", (action, page - 1)))
    if page < last:
        buttons.append(("Próximas", (action, page + 1)))
    buttons.extend([ACCOUNTS, HOME])
    if deadlines:
        event = reset_plan.read(service.gate, owner, scope)
        buttons.insert(0, ("🌐 Reset geral", ("reset_plan", scope, event, "menu")))
        return await panel(update, context, "🎯 Prazos de consumo\n\n🌐 " + reset_plan.summary(event)
                           + "\n\nEscolha uma conta ou defina uma meta temporária para todas. "
                           "O prazo muda a prioridade sem alterar a renovação real nem gerar consumo.", buttons)
    notice = ("Escolha uma conta para definir, alterar ou remover o nome curto." if rows
              else f"Cadastre uma conta em {command_ref('accounts')} para escolher um nome curto.")
    await panel(update, context, "✏️ Apelidos das contas\n\n" + notice, buttons)


async def start_alias(update, context, panel, scope, row):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    verify_scope(service.gate, owner, scope)
    rows = list_accounts(service.gate, owner, scope)
    if row not in rows:
        raise DesktopError(f"O cadastro mudou. Abra {command_ref('accounts')} novamente.")
    emails = await account_emails(service.gate, owner, scope, rows, {row.tag},
                                  active=row.tag, desktop=service.connector)
    verify_scope(service.gate, owner, scope)
    alias = names(service.gate, owner).get(row.tag)
    buttons = [("Cancelar", ("aliases",))]
    if alias:
        buttons.insert(0, ("Remover apelido", ("alias_remove", scope, row)))
    await panel(update, context, "✏️ Apelido da conta\n\n"
                f"📧 {emails.get(row.tag) or 'E-mail indisponível'}\n"
                f"👤 Tipo · {workspace_label(row.kind)}\n"
                f"🏷️ Apelido atual · {alias or 'Sem apelido'}"
                "\n\nDigite o novo apelido em até 5 minutos. Use de 1 a 20 caracteres, começando com uma letra."
                "\n\nO apelido também será usado na conversa exclusiva e nos tópicos dela."
                "\nNenhum prompt será enviado.", buttons)
    context.user_data["editing_alias"] = scope, row, time.monotonic() + EDIT_SECONDS


async def finish_alias(update, context, panel, scope, row, text=None):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    try:
        alias = rename(service.gate, owner, scope, row, text)
    except DesktopError as exc:
        await panel(update, context, f"⚠️ Apelido não alterado\n\n{exc}",
                    [("Escolher conta", ("aliases",)), ACCOUNTS])
        return
    selected = getattr(service, "route", None)
    if selected and selected.tag == row.tag:
        service.route = replace(selected, nickname=alias)
    pending = False
    forum = context.bot_data.get("forum")
    if forum:
        from bot.exclusive import sync_names
        pending = await sync_names(forum, owner, tag=row.tag, state=context.user_data)
    await refresh_pin(context, owner)
    status = f"✅ Apelido salvo\n\n👤 {alias}" if alias else "✅ Apelido removido\n\n👤 Nome padrão"
    note = "\n\n⏳ Título pendente. Vou tentar novamente quando a conversa estiver livre." if pending else ""
    await panel(update, context, f"{status} · {workspace_label(row.kind)}{note}",
                [("✏️ Outros apelidos", ("aliases",)), ACCOUNTS, HOME])


async def shared_deadline(update, context, panel, scope, expected, action, stamp=None, minutes=0):
    gate = context.bot_data["desktop"].gate
    owner = update.effective_user.id
    cancel = ("Cancelar", ("deadlines",))
    try:
        rows = list_accounts(gate, owner, scope)
        if expected != reset_plan.read(gate, owner, scope):
            raise DesktopError(reset_plan.STALE)
        header = f"🌐 Reset geral · {len(rows)} contas ativas\n\n"
        if action == "menu":
            buttons = [("📅 Definir previsão", ("reset_plan", scope, expected, "edit"))]
            if expected:
                buttons.append(("Remover previsão", ("reset_plan", scope, expected, "remove")))
            return await panel(update, context, header + reset_plan.summary(expected)
                               + "\n\nVale em todos os projetos, inclusive para contas ativadas até o horário previsto. "
                               "A meta individual mais próxima continua valendo. Nenhum crédito será usado.",
                               buttons + [("Voltar", ("deadlines",))])
        if action == "edit":
            await panel(update, context, header + "Envie a data no horário do PC (DD/MM/AAAA HH:MM) ou acrescente UTC. "
                        "Também pode colar o alerta com “Codex reset by Dec 20, 00:00 UTC”.\n\n"
                        "Responda em até 5 minutos. O bot não abre links nem envia o aviso ao Codex.", [cancel])
            context.user_data["editing_deadline"] = scope, None, "shared", expected, time.monotonic() + EDIT_SECONDS
            return
        if action == "remove" and expected:
            return await panel(update, context, header + "Remover a previsão geral? As metas individuais continuam intactas.",
                               [("Confirmar remoção", ("reset_plan", scope, expected, "save")), cancel])
        if action == "review":
            now = time.time()
            if isinstance(stamp, str):
                stamp = reset_plan.parse_time(stamp, now)
            event = dict(until=stamp, target=stamp-minutes*60)
            buttons = [("✅ Aplicar a todas", ("reset_plan", scope, expected, "save", stamp, minutes))]
            for margin in (0, 30, 60, 120):
                if stamp - margin*60 > now:
                    label = f"Antecipar {margin} min" if margin else "Sem margem"
                    buttons.append((("✓ " if minutes == margin else "") + label,
                                    ("reset_plan", scope, expected, "review", stamp, margin)))
            return await panel(update, context, header + reset_plan.summary(event)
                               + time.strftime("\nHorário UTC · %d/%m/%Y %H:%M", time.gmtime(stamp))
                               + "\n\n⚠️ Previsão sem garantia. A meta termina no horário previsto, mesmo sem reset. "
                               "A renovação real e as metas individuais ficam preservadas.", buttons + [cancel])
        if action != "save":
            raise DesktopError(reset_plan.STALE)
        event = reset_plan.save(gate, owner, scope, expected, stamp, minutes)
        context.bot_data.pop("account_display", None)
        context.bot_data.pop("capacity", None)
        result = "✅ Prioridade atualizada\n\n" + reset_plan.summary(event) + f"\n\nConfira {command_ref('usage')}."
    except DesktopError as exc:
        result = "⚠️ Nada alterado\n\n" + str(exc)
    return await panel(update, context, result, [("🎯 Prazos de consumo", ("deadlines",)), ACCOUNTS, HOME])


async def deadline_menu(update, context, panel, scope, row, mode=None, expected=None):
    gate = context.bot_data["desktop"].gate
    owner = update.effective_user.id
    rows = list_accounts(gate, owner, scope)
    if row not in rows:
        raise DesktopError(f"A conta mudou. Abra {command_ref('accounts')} novamente.")
    plan = current(gate, owner, scope, row.tag)
    label = names(gate, owner).get(row.tag, f"Conta {rows.index(row)+1}")
    header = f"🎯 {label} · {workspace_label(row.kind)}\nPrazo atual · {describe(plan)}\n\n"
    if mode is None:
        options = [("📅 Data fixa", ("deadline", scope, row, "fixed", plan)),
                   ("🔁 Antecipação recorrente", ("deadline", scope, row, "lead", plan))]
        if plan:
            options.append(("Remover prazo", ("deadline", scope, row, "off", plan)))
        return await panel(update, context, header + "Vale o prazo mais próximo entre sua meta e a renovação semanal.",
                           options + [("Voltar", ("deadlines",)), ACCOUNTS])
    if mode == "off":
        return await finish_deadline(update, context, panel, scope, row, mode, expected, "")
    if plan != expected:
        raise DesktopError(f"O prazo mudou. Abra {command_ref('accounts')} novamente.")
    hint = ("Digite a data e a hora no formato DD/MM/AAAA HH:MM, no horário do PC. "
            "Para recuperar um prazo vencido, repita a última data registrada neste ciclo."
            if mode == "fixed" else "Digite o número de horas antes de cada renovação semanal (1 a 167). Exemplo: 24.")
    await panel(update, context, header + hint + "\nResponda em até 5 minutos. Esse texto não será enviado ao Codex.",
                [("Cancelar", ("deadlines",))])
    context.user_data["editing_deadline"] = scope, row, mode, plan, time.monotonic() + EDIT_SECONDS


async def finish_deadline(update, context, panel, scope, row, mode, expected, text):
    if mode == "shared":
        return await shared_deadline(update, context, panel, scope, expected, "review", text)
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    try:
        plan = configure(service.gate, owner, scope, row, expected, mode, text)
        context.bot_data.pop("account_display", None)
        rows = list_accounts(service.gate, owner, scope)
        label = names(service.gate, owner).get(row.tag, f"Conta {rows.index(row)+1}" if row in rows else "Conta")
        result = (f"✅ Prioridade atualizada\n\n👤 {label} · {workspace_label(row.kind)}\n"
                  f"🎯 {describe(plan)}\n\nConfira a previsão em {command_ref('usage')}.")
    except DesktopError as exc:
        result = "⚠️ Nada alterado\n\n" + str(exc)
    await panel(update, context, result, [("🎯 Prazos de consumo", ("deadlines",)), ACCOUNTS, HOME])
