"""Limites independentes do envio. O cadastro só começa no menu de contas."""

import asyncio
import logging
import time

from core.command_names import command_ref
from bot.limit_cards import limit_card
from bot.telegram_rich import DIVIDER, EXPAND, content, reply_rich
from bot.private_menu import pin_target, refresh_pin
from bot.desktop_ui import ACCOUNTS, HOME, order_button, ordering, quick_keys, styled
from core.conversation_routes import project_key
from core.desktop_profiles import workspace_label
from core.desktop_rpc import DesktopError
from core.desktop_usage import collect_usage
from core.login_clipboard import COPY_SECONDS
from core.telegram_settings import copy_allowed, names, registered_name, usage_detailed, switch_enabled
from core.usage_profiles import enroll, scope_for, verify_scope
from core.usage_rpc import login_destinations

logger = logging.getLogger(__name__)
PROMPT_INTERVAL = 30


async def respond(message, gate, owner, text, keyboard=None, *, limits=False):
    protect = not copy_allowed(gate, owner)
    if await reply_rich(message, content(text, limits=limits), protect, keyboard):
        return
    if limits:
        # Sem Rich Text o botão Detalhado dá acesso aos mesmos dados.
        divider = f"\n\n{DIVIDER}\n\n"
        text = divider.join(part.partition(EXPAND)[0].rstrip() for part in text.split(divider))
    await message.reply_text(text, protect_content=protect, reply_markup=keyboard, **styled(text))


def _badges(service, owner, scope, project, context, rows):
    if not project or not rows:
        return {}
    routes = service.routes(owner)
    limits = {tag: status for tag, status, _ in rows if status}
    active = service.route if service.route in routes else None
    badges = {}
    ranked = service.ranked_alternatives(routes, None, limits)
    if ranked:
        badges[ranked[0].tag] = "⚡ Prioridade de uso"
    if active:
        badges[active.tag] = "⭐ Selecionada" + (" · ⚡ Prioridade" if active.tag in badges else "")
        view = context.user_data.get("link") if context else None
        if (switch_enabled(service.gate, owner, scope, project)
                and not (view and service.exclusive(owner, view.thread_id))):
            other = next((r for r in ranked if r != active), None)
            if other:
                badges[other.tag] = "🔜 Próxima conta" + (" · ⚡ Prioridade" if other.tag in badges else "")
    return badges


def _overview(overview, detailed):
    full = overview.get("text", "")
    if detailed or not overview.get("bars"):
        return full
    from core.capacity import pct
    valid, total = overview["readings"]
    coverage = "1 conta" if total == 1 else f"{valid} de {total} contas"
    lines = [f"Saldo médio · {coverage}"]
    five, week = overview["bars"]
    for label, a, b in (("Disponível", sum(five[:2]), sum(week[:2])),
                        ("Usável agora", five[0], week[0]), ("Consumido", five[2], week[2])):
        lines.append(f"{label} · 5h {pct(a)} · semanal {pct(b)}")
    for line in full.splitlines():
        if line.startswith(("⚠", "Sem capacidade", "Primeiro expira", "🎟")) and line != "🎟 Resets bancados · 0":
            lines.extend(["", line])
    return "\n".join(lines) + EXPAND + "Capacidade e previsões\n" + full


def _card(block, row, badges, detailed):
    name, origin, error = block.split("\n", 2)
    tag, status, now = row
    access = "🔒 Só limites" if origin.endswith("Só limites") else ""
    if origin == "Servidor de conversas":
        access = origin
    if not status:
        return "\n".join(filter(None, ["⚪ " + name, access, error.removeprefix("⚪ ")]))
    full = limit_card(status, now, show_pace=detailed)
    state, _, rest = full.partition("\n")
    icon, _, label = state.partition(" ")
    lines = [icon + " " + name, badges.get(tag), access]
    if icon != "🟢" or detailed:
        lines.append(label)
    header = "\n".join(filter(None, lines))
    if detailed:
        return header + "\n\n" + rest.strip()
    preview = limit_card(status, now, compact=True, dates=False)
    # O aviso é sempre visível. Não o repetir dentro da seção recolhida.
    expanded = rest.removesuffix("\n\n" + status.risk) if status.risk else rest
    return header + "\n" + preview.partition("\n")[2] + EXPAND + "Detalhes e metas\n" + expanded.strip()


def pages(blocks, priority=True, summary="", *, rows=(), badges=None, detailed=True):
    body = time.strftime("📊 Limites do Codex\n🕒 %d/%m · %H:%M (PC)")
    body += "   " + ("⚡ Prioridade" if priority else "🔤 Apelido")
    if summary:
        body += "\n\n" + summary
    divider = f"\n\n{DIVIDER}\n\n"
    for index, block in enumerate(blocks):
        if rows:
            block = _card(block, rows[index], badges or {}, detailed)
        if len((body + divider + block).encode("utf-16-le")) > 7600:
            yield body
            body = "📊 Limites do Codex · continuação"
        body += divider + block
    yield body


async def show_login_options(update, context, panel, scope):
    verify_scope(context.bot_data["desktop"].gate, update.effective_user.id, scope)
    options = login_destinations()
    buttons = [(("📋 " if key == "copy" else "🕶 " if key.startswith("private_") else "🌐 ") + name,
                ("enroll", scope, key)) for key, name in options.items()]
    hint = "" if any(k.startswith("private_") for k in options) else (
        "\n\nModo anônimo indisponível para o navegador padrão. Use Copiar link no PC.")
    await panel(update, context, "➕ Adicionar conta\n\nOnde quer fazer o login?\n\n"
                "As primeiras opções usam o navegador normal e podem aproveitar um login existente. Confira a conta no PC. "
                "Confirme no Windows. O link fica no computador.\n\n"
                "O cadastro libera apenas a consulta de limites." + hint, buttons + [ACCOUNTS, HOME])


async def top_command(update, context):
    await usage_command(update, context, mode="top3")


def recommendations(routes, samples, now, excluded=None):
    from core.account_desktop import AccountDesktop
    from core.limit_display import renewal
    limits = {tag: s for tag, (stamp, s) in samples.items()
              if tag != excluded and s and not s.frozen and 0 <= now - stamp <= 330
              and all(not end or end > now for end in s.resets)}
    picks = AccountDesktop.ranked_alternatives(routes, None, limits)[:3]
    lines = []
    for i, row in enumerate(picks, 1):
        s = limits[row.tag]
        short, week = s.remaining[:2]
        target = s.target or s.resets[1]
        if s.overdue:
            reason = "prazo vencido"
        elif s.expiry and now < s.expiry <= now + 48 * 3600:
            reason = "reset bancado expira " + renewal(s.expiry, now).split(" (")[0]
        elif target and target > now:
            label = "prazo" if s.target and s.target != s.resets[1] else "renova"
            reason = label + " " + renewal(target, now).split(" (")[0]
        else:
            reason = f"{short:g}% nas 5h"
        lines.append(f"{i}. {row.title} · {week:g}% · {reason}")
    if not lines:
        return "⚪ Nenhuma conta elegível confirmada. Consulte /limites."
    return "🏆 Recomendadas · saldo semanal\n" + "\n".join(lines)


async def show_usage(message, data, owner, scope, *, destination=None, context=None, mode=None):
    data.pop("account_display", None)
    service = data["desktop"]
    gate = service.gate
    back = quick_keys([[("👤 Contas", "accounts"), ("🏠 Menu", "home")]])
    try:
        verify_scope(gate, owner, scope)
        if destination:
            prompt = ("Aguarde o aviso de cópia antes de colar o link no PC. A cópia substituirá a anterior."
                      if destination == "copy" else "Confira a conta e escolha o espaço na janela aberta no PC.")
            await respond(message, gate, owner, "🔐 Confirme no PC em até 90 segundos\n\n"
                          f"{prompt}\n\nConfira o cadastro no computador. Não envie códigos, senhas ou links aqui.")
            verify_scope(gate, owner, scope)

            async def copied():
                verify_scope(gate, owner, scope)
                await respond(message, gate, owner, "📋 Link copiado no PC\n\n"
                              f"Cole na barra de endereço de uma janela deste PC em até {COPY_SECONDS} segundos. "
                              "Não compartilhe o link.")

            tag, kind = await enroll(gate, owner, scope, from_telegram=True, destination=destination, on_copied=copied)
            name = registered_name(gate, owner, scope, tag)
            verify_scope(gate, owner, scope)
            await respond(message, gate, owner, f"✅ Conta conectada para limites\n\n👤 {name} · {workspace_label(kind)}\n\n"
                          "Em Contas, escolha um apelido e autorize o projeto para enviar mensagens.", back)
            return
        project = project_key(service.project) if hasattr(type(service), "routes") else None
        priority = ordering(data, scope)
        target = pin_target(context, owner) if context else None
        started = time.monotonic()
        detailed = False if mode == "top3" else usage_detailed(gate, owner, scope, mode)
        balances, overview, rows = {}, {}, []
        blocks = await collect_usage(gate, owner, scope, desktop=service.connector, project_ref=project,
                                     nicknames=names(gate, owner), priority=priority, balances=balances, overview_data=overview,
                                     report_rows=rows)
        if mode == "top3":
            verify_scope(gate, owner, scope)
            samples = {tag: (stamp, status) for tag, status, stamp in rows}
            text = recommendations(service.routes(owner), samples, time.time())
            await respond(message, gate, owner, text, back)
            return
        if overview:
            data["capacity"] = (scope, service.project, time.monotonic(), overview["compact"])
        else:
            data.pop("capacity", None)
        badges = _badges(service, owner, scope, project, context, rows)
        parts = list(pages(blocks, priority, _overview(overview, detailed), rows=rows, badges=badges, detailed=detailed))
        for part in parts[:-1]:
            verify_scope(gate, owner, scope)
            await respond(message, gate, owner, part, limits=True)
        verify_scope(gate, owner, scope)
        toggle = ("📋 Compacto", "usage_compact") if detailed else ("📊 Detalhado", "usage_detail")
        keyboard = quick_keys([[toggle, ("🔄 Atualizar limites", "usage")], [order_button(priority, "usage")],
                               [("📈 Gráficos de consumo", "charts"), ("🔔 Alerta geral", "capacity")],
                               *([[("⏱️ Ciclos de 5h", "cycles")]] if getattr(service, "allow_input", False) else []),
                               [("👤 Contas", "accounts"), ("🏠 Menu", "home")]])
        await respond(message, gate, owner, parts[-1], keyboard, limits=True)
        if target and target[2] in balances:
            verify_scope(gate, owner, scope)
            await refresh_pin(context, owner, target=target, started=started, balances=balances[target[2]])
        if "forum" in data:
            await data["forum"].refresh_usage(owner, scope, balances, started)
    except Exception as exc:
        logger.warning("Operação de limites interrompida (%s)", type(exc).__name__)
        try:
            verify_scope(gate, owner, scope)
        except DesktopError:
            return
        notice = str(exc) if isinstance(exc, DesktopError) else "Operação indisponível. Confira o PC."
        await respond(message, gate, owner, "⚠️ Não foi possível concluir\n\n" + notice, back)


async def usage_command(update, context, *, enrollment_scope=None, destination=None, mode=None):
    user, chat = update.effective_user, update.effective_chat
    if not user or user.is_bot or not chat or chat.type != "private" or chat.id != user.id:
        return
    data = context.bot_data
    try:
        from bot.i18n import select_language
        scope = scope_for(data["desktop"].gate, user.id)
        select_language(data["desktop"].gate, user.id, user, scope)
    except DesktopError:
        return
    query = update.callback_query
    add = enrollment_scope is not None
    if query and isinstance(query.data, str) and query.data.startswith("usage:"):
        # Painéis de versões anteriores não autorizam abrir um login.
        if not query.data.endswith(":refresh"):
            await query.answer(f"Botão expirado. O cadastro agora fica em {command_ref('accounts')}.", show_alert=True)
            return
        await query.answer()
    if add and enrollment_scope != scope:
        raise DesktopError(f"O pareamento mudou. Abra {command_ref('accounts')} novamente.")
    if (add and destination not in login_destinations()) or (not add and destination is not None):
        raise DesktopError(f"Escolha novamente o destino em {command_ref('accounts')}.")
    now = time.monotonic()
    current = data.get("usage_task")
    if current and not current.done():
        await respond(update.effective_message, data["desktop"].gate, user.id, "⏳ Já há uma consulta ou cadastro em andamento.")
        return
    if add:
        if now - data.get("usage_prompt", -PROMPT_INTERVAL) < PROMPT_INTERVAL:
            raise DesktopError("Aguarde 30 segundos antes de outro cadastro.")
        if getattr(data["desktop"], "running", None) or (
                hasattr(type(data["desktop"]), "routes") and data["desktop"].outbox.busy()):
            raise DesktopError("Conclua o envio em /status antes de conectar uma conta.")
        data["usage_prompt"] = now
    tasks = data.setdefault("reply_tasks", set())
    task = asyncio.create_task(show_usage(update.effective_message, data, user.id, scope, destination=destination, context=context, mode=mode))
    data["usage_task"] = task
    tasks.add(task)

    def finished(done):
        tasks.discard(done)
        if data.get("usage_task") is done:
            data.pop("usage_task")
        if not done.cancelled() and (error := done.exception()):
            logger.warning("Resposta de limites indisponível (%s)", type(error).__name__)

    task.add_done_callback(finished)
