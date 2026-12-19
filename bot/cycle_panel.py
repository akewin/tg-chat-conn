"""Painel privado e agendador dos ciclos de uso. Sem comandos de escrita em grupos."""
import asyncio
import logging
import time
from datetime import datetime, timedelta

from telegram.ext import ApplicationHandlerStop, TypeHandler

from bot.conversation_accounts import track
from bot.desktop_ui import HOME, USAGE, quick_keys, send_panel
from core import cycles, security
from core.command_names import command_ref
from core.conversation_routes import project_key
from core.desktop_rpc import DesktopError
from core.telegram_settings import _save, copy_allowed, preferences
from core.usage_profiles import scope_for

BACK = ("⏱️ Ciclos de 5h", ("cycles",))
logger = logging.getLogger(__name__)


async def show(update, context, panel, action="main", value=None, rev=None):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    if (update.effective_chat.type != "private" or update.effective_chat.id != owner
            or service.gate.paired_user_id() != owner):
        return
    if not service.allow_input:
        raise DesktopError("Ciclos disponíveis apenas no modo com envio autorizado.")
    if action == "save":
        cycles.change(service, owner, rev, *value)
    enabled, hours, rows, selected, manual, version = cycles.settings(service, owner)
    mode = ("👤 Inclusão manual · escolha as novas contas." if manual else
            "⚡ Inclusão automática · novas contas autorizadas entram sozinhas.")
    buttons = []
    if action == "confirm":
        op, arg = value
        if rev != version:
            raise DesktopError("A lista mudou. Abra os ciclos novamente.")
        target = {"manual": "Usar inclusão manual", "auto": "Usar inclusão automática",
                  "add": "Incluir conta", "remove": "Remover autorização", "hours": "Alterar agenda",
                  "start": "Ativar ciclos", "pause": "Pausar ciclos"}[op]
        detail = arg.title if op in ("add", "remove") else cycles.describe(arg if op == "hours" else hours)
        text = f"⏱️ {target}\n\n{detail}\n📁 {service.project.name}\nContas na agenda atual · {len(selected)}"
        if op in ("manual", "auto"):
            text += "\n\nA seleção atual e o estado da agenda serão mantidos. "
            text += ("Novas contas com envio autorizado entrarão automaticamente." if op == "auto"
                     else "Você escolherá cada nova conta em Gerenciar contas.")
        if op == "start":
            text += "\n\n" + mode
            text += "\n\n" + "\n".join(f"👤 {r.title}" for r in selected)
        if op in ("start", "add", "hours", "auto"):
            text += "\n\n" + cycles.CONSENT
        buttons.append(("✅ " + target, ("cycles", "save", value, rev)))
    elif action == "accounts":
        text = "👤 Gerenciar contas\n\n✅ Incluída · ➕ Fora da agenda\nToque para retirar ou incluir.\n\n" + mode
        for row in rows:
            chosen = row in selected
            buttons.append((("✅ " if chosen else "➕ ") + row.title,
                            ("cycles", "confirm", ("remove" if chosen else "add", row), version)))
    elif action == "hours":
        cmd = command_ref("cycles")
        text = (f"🕖 Agenda semanal · horário do PC\n\n{hours}\n\nEnvie {cmd} 07:00 03:00 23456 para usar "
                "segunda a sexta, das 07h às 03h do dia seguinte. Domingo é 1 e sábado é 7.")
        for label, days in (("Todos os dias", "1234567"), ("Segunda a sexta", "23456"), ("Fim de semana", "17")):
            buttons.append((label, ("cycles", "confirm", ("hours", hours[:12] + days), version)))
    else:
        lines, events = cycles.overview(service, owner, rows, selected)
        if action == "history":
            page = value or 0
            text = cycles.history(events, page)
            for label, i in (("Mais recentes", page-6), ("Mais antigas", page+6)):
                if 0 <= i < len(events):
                    buttons.append((label, ("cycles", "history", i)))
        else:
            state = "⏸ Pausada" if not enabled else ("🟢 Ativa" if cycles.period(hours, time.time()) else "🌙 Fora do horário")
            text = (f"⏱️ Ciclos automáticos de 5h\n\n{state} · {len(selected)} de {len(rows)} contas\n"
                    f"{cycles.describe(hours)}\n\n{mode}\n\n")
            text += "\n\n".join(lines[:12]) or "Nenhuma conta incluída. Confira as permissões e as exclusões."
            if len(lines) > 12:
                text += "\n\nVeja todas em Gerenciar contas."
            if selected or enabled:
                buttons.append(("⏸ Pausar" if enabled else "▶️ Ativar ciclos",
                                ("cycles", "confirm", ("pause" if enabled else "start", None), version)))
            buttons.append(("⚡ Usar inclusão automática" if manual else "👤 Usar inclusão manual",
                            ("cycles", "confirm", ("auto" if manual else "manual", None), version)))
            buttons.extend([("👤 Gerenciar contas", ("cycles", "accounts")),
                            ("🕖 Configurar horários", ("cycles", "hours")),
                            ("📊 Histórico e consumo", ("cycles", "history")),
                            ("🔄 Atualizar", ("cycles",)), USAGE])
            return await panel(update, context, text, buttons + [HOME])
    return await panel(update, context, text, buttons + [BACK, HOME])


async def command(update, context, panel, args):
    if not args:
        return await show(update, context, panel)
    service = context.bot_data["desktop"]
    rev = cycles.settings(service, update.effective_user.id)[-1]
    return await show(update, context, panel, "confirm", ("hours", cycles.parse(args)), rev)


class Tick:
    pass


def summary(service, owner, scope, selected, now):
    gate = service.gate
    key = project_key(service.project)
    prefs = preferences(gate, owner, scope)
    today = datetime.fromtimestamp(now).date()
    yesterday = today - timedelta(days=1)
    last = prefs.setdefault("cycle_summary", {}).get(key)
    if last == today.isoformat():
        return
    prefs["cycle_summary"][key] = today.isoformat()
    _save(gate, owner, scope, prefs)
    if not last or not prefs.get("alerts", True):
        return
    _, events = cycles.overview(service, owner, selected, selected)
    items = [e for e in events if datetime.fromtimestamp(e["at"]).date() == yesterday]
    if items:
        total = sum(x.get("tokens") or 0 for x in items)
        done = sum(x["result"] == "done" for x in items)
        return (f"⏱️ Ciclos · {yesterday:%d/%m}\n\n✅ Confirmados · {done}/{len(items)}\n"
                f"📊 Tokens medidos · {total}\n\nVeja o histórico em {command_ref('cycles')}.")


async def poll(app):
    data = app.bot_data
    service = data["desktop"]
    gate = service.gate
    owner = gate.paired_user_id()
    if not owner or not service.allow_input or data.get("closing") or not app.running:
        return
    security.policy.require()
    scope = scope_for(gate, owner)
    if not preferences(gate, owner, scope).get("cycles", {}).get(project_key(service.project), {}).get("enabled"):
        return
    enabled, hours, _, selected, _, rev = cycles.settings(service, owner)
    if not enabled or not selected:
        return

    def closing():
        return not app.running or data.get("closing")

    async def notify(text):
        def valid():
            security.policy.require()
            return (not closing() and scope_for(gate, owner) == scope and cycles.settings(service, owner)[-1] == rev
                    and preferences(gate, owner, scope).get("alerts", True) and text)
        if text and valid():
            await send_panel(app.bot, text, chat_id=owner, protect_content=not copy_allowed(gate, owner),
                             fallback_check=valid, reply_markup=quick_keys([[(BACK[0], "cycles")]]))

    if not cycles.period(hours, time.time()):
        return
    try:
        await notify(summary(service, owner, scope, selected, time.time()))
    except Exception as exc:
        logger.warning("Resumo de ciclos indisponível (%s)", type(exc).__name__)
    for row in selected:
        if closing() or service.running or service._lock.locked():
            return
        try:
            await notify(await cycles.execute(service, owner, row, rev, closing))
        except Exception as exc:
            logger.warning("Consulta de ciclo adiada (%s)", type(exc).__name__)


def schedule(app):
    async def run():
        try:
            await poll(app)
        finally:
            if app.running and not app.bot_data.get("closing"):
                asyncio.get_running_loop().call_later(30, app.update_queue.put_nowait, Tick())

    async def handle(item, context):
        track(context, run())
        raise ApplicationHandlerStop

    app.add_handler(TypeHandler(Tick, handle), group=-3)
    app.update_queue.put_nowait(Tick())
