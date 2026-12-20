"""Histórico privado de recargas e avisos por tipo."""
import asyncio
import time
from core.command_names import command_ref
from bot.desktop_ui import HOME, send_panel, quick_keys
from core.consumption import record
from core.desktop_rpc import DesktopError
from core.reset_history import DEFAULT, LABELS, claim, describe, gain
from core.telegram_settings import preferences, copy_allowed, _save
from core.token_history import accounts
from core.usage_profiles import scope_for, verify_scope
from core.usage_goals import fmt


def enabled(settings):
    return set(settings.get("reset_alerts", DEFAULT)).intersection(LABELS)


async def show(update, context, panel, action="list", scope=None, page=0, kind=None, value=None):
    gate = context.bot_data["desktop"].gate
    owner = update.effective_user.id
    if (update.effective_chat.type != "private" or update.effective_chat.id != owner
            or gate.paired_user_id() != owner):
        return
    scope = scope or scope_for(gate, owner)
    verify_scope(gate, owner, scope)
    settings = preferences(gate, owner, scope)
    if action == "settings":
        chosen = enabled(settings)
        if kind is not None:
            if kind not in LABELS or type(value) is not bool or (kind in chosen) == value:
                raise DesktopError(f"Preferência alterada. Abra {command_ref('resets')}.")
            (chosen.add if value else chosen.discard)(kind)
            settings["reset_alerts"] = sorted(chosen)
            _save(gate, owner, scope, settings)
        buttons = [(("🔔 " if k in chosen else "🔕 ") + label,
                    ("resets", "settings", scope, 0, k, k not in chosen)) for k,label in LABELS.items()]
        text = "🔔 Avisos de resets\n\nToque para alternar cada tipo. Os avisos dependem dos alertas gerais."
        if not settings.get("alerts", True):
            text += "\n\n🔕 Alertas gerais desativados em Permissões."
        return await panel(update, context, text, buttons + [("🔄 Histórico", ("resets",)), HOME])
    labels = accounts(gate, owner, scope)
    now = time.time()
    events = []
    for tag, label in labels.items():
        with record(gate, owner, scope, tag, now) as state:
            events.extend((e, label) for e in state.get("resets", []))
    events.sort(key=lambda pair: pair[0]["at"], reverse=True)
    total = sum(gain(e) for e, _ in events)
    lines = [f"🔄 Resets · 90 dias\n{len(events)} registros · +{fmt(total)} pp semanais observados",
             "Inclui renovações normais. Horários de detecção no PC."]
    lines.extend(f"👤 {label}\n{describe(e)}" for e,label in events[page:page+5])
    if not events:
        lines.append("Ainda não há mudanças registradas. A primeira consulta estabelece o saldo inicial.")
    buttons = [(label, ("resets", "list", scope, i)) for label,i in
               (("⬅️ Mais recentes",page-5),("Mais antigos ➡️",page+5)) if 0 <= i < len(events)]
    buttons += [("📊 Resets · 90 dias", ("chart","open",scope,12)),
                ("📈 Evolução do saldo", ("chart","open",scope,13)),
                ("🔔 Configurar avisos", ("resets","settings",scope)), HOME]
    return await panel(update, context, "\n\n".join(lines), buttons)


def renewal_messages(label, status, events, selected, previous):
    five, week = status.remaining[:2]
    balances = f"⏳ 5h · {five:g}% disponível\n📆 Semanal · {week:g}% disponível"
    if not five or not week:
        reason = "limites esgotados" if not five and not week else (
            "limite semanal esgotado" if not week else "limite de 5h esgotado")
        from core.limit_display import exhausted_countdown
        availability = "🔒 Conta indisponível · " + reason + "\n" + exhausted_countdown(status, time.time())
    elif getattr(status, "frozen", False):
        availability = "❄️ Saldo semanal reservado"
    elif status.eligible:
        availability = "✅ Conta disponível para uso"
    else:
        availability = "⚪ Uso ainda não confirmado pelo Codex"
    details = [describe(e) for e in events if set(e["kinds"]) - {"short", "weekly"}]
    for i, (kind, title) in enumerate((("short", "🟢 Limite de 5h renovado"),
                                       ("weekly", "🔵 Limite semanal renovado"))):
        # Sem amostra persistida, só inferir a recuperação ao sair de zero.
        if kind in selected and (any(kind in e["kinds"] for e in events) or
                (not events and previous and previous[i] == 0 and status.remaining[i] > 0)):
            yield f"{title}\n\n👤 {label}\n\n{balances}\n\n{availability}"
    if details:
        yield (f"👤 {label}\n\n" + "\n\n".join(details[-4:]) +
               f"\n\n{balances}\n\n{availability}\n\nHistórico completo em {command_ref('resets')}.")


async def notify(monitor, owner, scope, limits):
    gate = monitor.service.gate
    labels = accounts(gate, owner, scope)
    delivered = set()
    next_send = 0
    for tag, label in labels.items():
        status = limits.get(tag)
        if not status or None in status.remaining[:2]:
            continue
        returning = tag in monitor.blocked and all(v > 0 for v in status.remaining[:2])
        if monitor.bind() != (owner, scope):
            break
        settings = preferences(gate, owner, scope)
        now = time.time()
        selected = enabled(settings)
        with record(gate, owner, scope, tag, now) as state:
            events = claim(state, now, selected)
            note = getattr(status, "reserve_note", "")
            old = state.get("reserve_alert")
            phase = "frozen" if status.frozen else "holding" if status.reserved else "free"
            if note:
                state["reserve_alert"] = phase
            else:
                state.pop("reserve_alert", None)
        messages = list(renewal_messages(label, status, events, selected, monitor.balances.get(tag)))
        if note and old != phase and (phase == "frozen" or old == "frozen" or old == "holding" and phase == "free"):
            if settings.get("alerts", True) and (notice := monitor.app.bot_data.get("capacity_notice")):
                notice("RESERVED" if status.frozen else "RELEASED")
            heading = "❄️ Conta reservada" if status.frozen else "🔓 Saldo liberado"
            messages.append(f"{heading}\n\n👤 {label}\nSemanal · {status.remaining[1]:g}%\n{note}")
        for text in messages:
            if next_send > time.monotonic():
                await asyncio.sleep(next_send - time.monotonic())
            if monitor.bind() != (owner, scope) or accounts(gate, owner, scope) != labels:
                return delivered
            current = preferences(gate, owner, scope)
            if not current.get("alerts", True) or enabled(current) != selected:
                return delivered
            if returning and status.eligible and not text.startswith(("🟢", "🔵")):
                text = "🟢 Cota disponível novamente\n\n" + text
            await send_panel(monitor.app.bot, text, chat_id=owner, protect_content=not copy_allowed(gate, owner),
                             reply_markup=quick_keys([[("👤 Contas", "accounts"), ("📊 Limites", "usage")]]))
            delivered.add(tag)
            next_send = time.monotonic() + 1.1
    return delivered
