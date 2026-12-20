"""Monitor privado do Desktop. A navegação e o envio continuam independentes."""

import asyncio
import hmac
import logging
import time
from collections import deque
from datetime import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError

from core.command_names import command_ref, instructions
from bot.desktop_ui import ACCOUNTS, HOME, body_pages, quick_keys, send_panel, styled
from bot.telegram_rich import content, edit_rich_at
from core import security
from core.consumption import risk_notice
from core.limit_display import exhausted_countdown, renewal
from core.account_desktop import AccountDesktop
from core.alert_signals import read_signals, turn_key
from core.conversation_routes import project_key
from core.desktop import Desktop
from core.desktop_alerts import activity, final_preview, live_status
from core.desktop_events import EventTail
from core.desktop_profiles import profile, workspace_label
from core.desktop_rpc import DesktopError, canonical_id
from core.telegram_settings import alerts_enabled, copy_allowed, names, preferences
from core.usage_profiles import account_emails, list_accounts, scope_for

logger = logging.getLogger(__name__)
GOALS = {"complete": "goal_done", "blocked": "blocked", "budget_limited": "budget",
         "usage_limited": "usage"}
EVENTS = {
    "goal_done": "✅ Objetivo concluído",
    "blocked": "⚠️ Objetivo bloqueado",
    "budget": "🟠 Orçamento de tokens do objetivo esgotado",
    "context": "🟠 Limite de contexto atingido",
    "usage": "🔴 Limite de uso atingido",
    "attention": "🔔 O Codex pediu sua atenção",
    "completed": "✅ Execução concluída",
    "failed": "❌ Falha na execução",
    "interrupted": "⏹ Execução interrompida",
    "resolved": "✅ Solicitação encerrada",
    "approval": "🔐 Aprovação solicitada no PC",
    "question": "❓ Pedido de resposta no PC",
}
NEXT_STEP = {
    "failed": "Confira o último registro da conversa antes de tentar novamente.",
    "interrupted": "Confira até onde o Codex avançou antes de continuar.",
    "blocked": "Revise no PC o que impede a conclusão do objetivo.",
    "budget": "Confira o orçamento de tokens do objetivo no PC.",
    "usage": "Consulte os saldos e as renovações em /limites.",
    "context": "Confira o histórico no PC antes de continuar.",
    "resolved": "O Codex não aguarda mais sua decisão para este pedido.",
    "approval": "Revise a ação no Codex Desktop antes de aprovar.",
    "question": "Abra o Codex Desktop para responder à pergunta.",
    "attention": "Confira a solicitação no Codex Desktop.",
}
BALANCE = {
    "recovered": "🟢 Cota disponível novamente",
    "weekly": "🔴 Limite semanal esgotado",
    "short": "🟠 Limite de 5h esgotado",
    "error": "⚠️ Falha na leitura dos limites\n\nDados incompletos ou indisponíveis. Vou tentar novamente.",
    "communication": "📡 Falha temporária de comunicação\n\nVou consultar os limites novamente. Não é preciso refazer o login agora.",
    "expired": "🔑 Sessão expirada ou desconectada\n\nReconecte este espaço no PC e confira /contas.",
    "identity": "🔐 Falha de autenticação ou acesso\n\nConfira a conta e o espaço em /contas. O acesso não foi confirmado.",
    "restored": "✅ Consulta de limites restabelecida",
}


def permitted(service, owner, scope, tag):
    if not alerts_enabled(service.gate, owner, scope):
        return False
    if tag in service.gate.desktop_tags(owner):
        return any(a.tag == tag for a in list_accounts(service.gate, owner, scope))
    return isinstance(service, AccountDesktop) and any(
        row.tag == tag and row.granted for row in service.routes(owner))


def link(service, owner, scope, tid, tag):
    proof = service.gate.usage_catalog_proof(owner, "alert:v1:" + scope, [project_key(service.project), tid, tag])
    return f"alert:{tid}:{proof[:20]}"


def weekly_warning(status, now):
    """Resumo do alerta, independente do painel completo de limites."""
    from core.usage_goals import fmt

    blocks = [f"📆 Saldo semanal · {fmt(status.remaining[1])}%\nPrazo · {renewal(status.target, now)}"]
    forecast = getattr(status, "forecast_until", None)
    if forecast:
        when = "" if forecast == status.target else datetime.fromtimestamp(forecast).strftime(" · %d/%m %H:%M")
        blocks[0] += f"\n🌐 Reset previsto{when} · sem confirmação"

    goal = getattr(status, "goal", None)
    delay, _, source = status.risk.partition(" · ritmo ")
    if not goal:
        return "\n\n".join(blocks + [status.risk])
    blocks.append(f"{delay}\nSobra estimada · {fmt(goal.left)} pp")
    if goal.rate is None:
        blocks.append("🟠 A janela de 5h só renova após o prazo.")
        return "\n\n".join(blocks)

    pace = ["🎯 Ritmo após renovar as 5h" if goal.start > now else "🎯 Ritmo de consumo",
            f"Meta · {fmt(goal.rate)} pp/h"]
    if goal.actual:
        speed, hours = goal.actual
        pace.append(f"Real · {fmt(speed)} pp/h")
    else:
        pace.append("Real · aguardando 2h de leituras úteis")
    blocks.append("\n".join(pace))
    details = ["📊 Metas e cálculo"]
    for h in (1, 5, 24, 48):
        until = now + h * 3600
        if goal.start < until < goal.target:
            details.append(f"Em {h}h · {fmt(goal.amount(until))} pp")
    details.append(f"Até o prazo · {fmt(goal.balance)} pp")
    if source:
        details.append(f"Previsão · ritmo {source}")
    if goal.actual:
        details.append(f"Amostra · {fmt(hours)}h nas últimas 24h")
    details.append("pp = pontos percentuais da cota semanal")
    return "\n\n".join(blocks + ["\n".join(details)])


def conversation_alert(item, event, project, preview=""):
    blocks = [f"💬 {item.name}", EVENTS[event]]
    if preview and event in ("completed", "goal_done"):
        blocks.append("📝 Prévia da resposta\n" + preview)
    elif event in NEXT_STEP:
        blocks.append(instructions(NEXT_STEP[event]))
    blocks.append("📁 " + project.name[:60])
    return "\n\n".join(blocks)


async def _reader(service, owner, tag, routes, tid):
    route = next((r for r in routes if r.tag == tag and r.granted), None)
    if route:
        probe = AccountDesktop(service.project, True, gate=service.gate, connector=service.connector,
                               outbox=service.outbox, worker=service.worker)
        await probe.choose(owner, route, thread_id=tid)
    else:
        probe = Desktop(service.project, gate=service.gate, connector=service.connector, outbox=service.outbox)
        current = await probe.accounts(owner)
        if current.active != tag:
            raise DesktopError(f"A sessão original não está acessível. Confira {command_ref('accounts')}.")
        await probe.select(owner, current)
    return probe


async def open_alert(update, context, panel, token, cursor=None, index=0):
    """Ler o turno original em uma sessão separada, sem modificar a conta ou o fixado."""
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    scope = scope_for(service.gate, owner)
    parts = token.split(":")
    if len(parts) != 3 or not canonical_id(parts[1]) or not token.isascii():
        raise DesktopError("Atalho inválido.")
    tid = parts[1]
    tags = service.gate.desktop_tags(owner)
    routes = service.routes(owner) if isinstance(service, AccountDesktop) else ()
    allowed = set(tags) | {row.tag for row in routes if row.granted}
    tag = next((t for t in allowed if hmac.compare_digest(token, link(service, owner, scope, tid, t))), None)
    if not tag or not permitted(service, owner, scope, tag):
        raise DesktopError(f"Alerta desativado ou acesso alterado. Confira {command_ref('accounts')}.")
    probe = await _reader(service, owner, tag, routes, tid)
    view, title, content, older = await probe.history(owner, tid, cursor, structured=True)
    if view.thread_id != tid or view.stamp[0] != tag or not permitted(service, owner, scope, tag):
        raise DesktopError("O acesso à conversa mudou.")
    pages = list(body_pages(content))
    index = min(index, len(pages) - 1)
    buttons = []
    if index:
        buttons.append(("Parte anterior", ("alert_page", token, cursor, index - 1)))
    if index + 1 < len(pages):
        buttons.append(("Próxima parte", ("alert_page", token, cursor, index + 1)))
    if older:
        buttons.append(("Turno anterior", ("alert_page", token, older, 0)))
    buttons.append(("🔄 Atualizar", ("alert_page", token, None, 0)))
    if getattr(service, "route", None) and service.route.tag == tag:
        buttons.append(("📌 Selecionar conversa", ("read", tid, None, 0, view)))
    context.user_data.pop("target", None)
    context.user_data.pop("editing_deadline", None)
    context.user_data.pop("editing_alias", None)
    context.user_data.pop("restored_at", None)
    await panel(update, context, f"💬 {' '.join(title.split())[:72]}\n👁 Somente leitura · {index + 1}/{len(pages)}"
                f"\n\n{pages[index].text}", buttons + [ACCOUNTS, HOME], body=pages[index])


class Alerts:
    def __init__(self, application):
        self.app = application
        self.service = application.bot_data["desktop"]
        self.reset(None)

    def reset(self, binding):
        self.binding = binding
        self.since = time.time()
        self.tails = EventTail(self.since)
        self.goals = {}
        self.blocked = set()
        self.balances = {}
        self.measured = {}
        self.observed = 0
        self.recent = {}
        self.next_quota = 300
        self.due = {}
        self.turns = {}
        self.waiting = {}
        self.approval_since = {}
        self.approval_messages = {}
        self.accounts = {}
        self.risks = {}
        self.depleted = {}
        self.capacity_samples = {}
        self.errors = {}
        self.health = {}
        self.notified = {}
        self.pending = deque(maxlen=100)
        self.next_live = 0
        self.next_delivery = 0
        self.seen_signals = {}

    def bind(self):
        gate = self.service.gate
        owner = gate.paired_user_id()
        if owner:
            scope = scope_for(gate, owner)
            if alerts_enabled(gate, owner, scope):
                from bot.i18n import select_language
                select_language(gate, owner, scope=scope)
                return owner, scope

    def enqueue(self, tag, event, item):
        now = time.monotonic()
        self.recent = {k: v for k, v in self.recent.items() if now - v < 45}
        key = (item.tid, item.turn, event)
        if key in self.recent:
            return
        self.recent[key] = now
        self.pending.append((tag, event, item))

    async def check_approvals(self, owner, scope, rows, live, allowed):
        # Ausência no proxy não prova que uma janela externa foi liberada.
        now = time.monotonic()
        confirmed = {}
        for tid, (tag, state) in live.items():
            item = rows.get(tid)
            if (state == "approval" and tag in allowed and item and item.status == "inProgress"
                    and item.tag in (None, tag) and self._current(owner, scope, tag, item)):
                key = (tid, item.turn, tag)
                confirmed[key] = self.approval_since.get(key, now)
        self.approval_since = confirmed
        for key, (mid, original) in list(self.approval_messages.items()):
            tid, turn, tag = key
            item = rows.get(tid)
            if tag not in allowed or (item and item.tag not in (None, tag)):
                del self.approval_messages[key]
                continue
            if not item or not self._current(owner, scope, tag, item):
                continue
            if (item.turn == turn and item.status not in ("completed", "failed", "interrupted")
                    and live.get(tid) not in ((tag, "active"), (tag, "question"))):
                continue
            text = conversation_alert(original, "resolved", self.service.project)
            try:
                if not await edit_rich_at(self.app.bot, owner, mid, content(text)):
                    await self.app.bot.edit_message_text(chat_id=owner, message_id=mid, text=text, **styled(text))
            except TelegramError as exc:
                logger.warning("Atualização de aprovação indisponível (%s)", type(exc).__name__)
                continue
            del self.approval_messages[key]
        for key, since in confirmed.items():
            if now - since < 5 or key in self.approval_messages:
                continue
            tid, turn, tag = key
            item = rows[tid]
            if self._current(owner, scope, tag, item):
                self.pending.appendleft((tag, "approval", item))
        if confirmed:
            self.next_live = time.monotonic() + 5

    async def conversations(self, owner, scope):
        self.pending = deque((p for p in self.pending if p[1] != "approval"), maxlen=100)
        service = self.service
        if not service.project:
            return
        rows = await asyncio.to_thread(activity, service, owner)
        allowed = set(service.gate.desktop_tags(owner))
        if isinstance(service, AccountDesktop):
            allowed.update(row.tag for row in service.routes(owner) if row.granted)
        if self.bind() != (owner, scope):
            return
        extras = await asyncio.to_thread(self.tails.poll, rows, allowed)
        latest, legacy = {}, {}
        goals = {}
        for tid, item in rows.items():
            latest[tid] = (item.turn, item.status, item.tag)
            before = self.turns.get(tid)
            changed = before != latest[tid] and (before or (item.completed and item.completed >= self.since))
            event = item.status if changed and item.status in EVENTS else None
            if item.goal:
                gid, goal, updated = item.goal
                goals[tid] = (gid, goal)
                if goal in ("active", "blocked", "usage_limited", "budget_limited") and event == "completed":
                    event = None
                if (goal in GOALS and self.goals.get(tid) != goals[tid]
                        and updated >= self.since * 1000):
                    event = GOALS[goal]
            extra = extras.get(tid)
            if extra in ("context", "usage") and event not in ("budget", "usage", "blocked", "goal_done"):
                event = extra
            elif extra and item.status == "inProgress" and not event:
                event = extra
            if (not event or (before and before[2] != item.tag) or service.outbox.pending(tid)):
                continue
            if item.tag in allowed:
                self.enqueue(item.tag, event, item)
            elif not item.tag:
                legacy[tid] = (item, event)
        self.goals = goals
        self.turns = latest
        try:
            signals = await asyncio.to_thread(read_signals, service.project)
        except Exception as exc:
            logger.debug("Sinais do Codex indisponíveis (%s)", type(exc).__name__)
            signals = {}
        probe = False
        requests = {}
        for tid, item in rows.items():
            if item.status != "inProgress":
                continue
            key = turn_key(item.turn)
            signal = signals.get(key)
            if not signal or signal[1] < int(self.since) or self.seen_signals.get(key) == signal:
                continue
            if signal[0] == "approval":
                probe = True
                self.seen_signals[key] = signal
                continue
            if item.tag in allowed:
                requests[tid] = (item.tag, signal[0])
            elif not item.tag:
                legacy.setdefault(tid, (item, signal[0]))
        if not probe and not requests and not legacy and time.monotonic() < self.next_live:
            return
        self.next_live = time.monotonic() + 30
        try:
            live = await live_status(service, owner, {tid for tid, item in rows.items()
                                     if not item.tag or item.tag in allowed}, legacy)
        except (OSError, DesktopError, ValueError, KeyError):
            live = {}
        for tid, (item, event) in legacy.items():
            if tid in live and live[tid][1] == "visible":
                if event == "question":
                    requests[tid] = (live[tid][0], event)
                else:
                    self.enqueue(live[tid][0], event, item)
        await self.check_approvals(owner, scope, rows, live, allowed)
        live.update(requests)
        waiting = {}
        for tid, (tag, event) in live.items():
            item = rows.get(tid)
            if (not item or item.status != "inProgress" or tag not in allowed or item.tag not in (None, tag)
                    or event != "question"):
                continue
            waiting[tid] = (tag, item.turn, event)
            if tid in requests:
                key = turn_key(item.turn)
                self.seen_signals[key] = signals[key]
            if waiting[tid] != self.waiting.get(tid) or tid in requests:
                self.enqueue(tag, event, item)
        self.waiting = waiting
        self.observed = time.monotonic()
        self.seen_signals = {key: value for key, value in self.seen_signals.items() if key in signals}

    async def quotas(self, owner, scope, *, scheduled=False):
        service = self.service
        gate = service.gate
        rows = list_accounts(gate, owner, scope)
        active = None
        now = time.monotonic()
        self.due = {r.tag: self.due.get(r.tag, 0) for r in rows}
        due = {tag for tag, deadline in self.due.items() if not scheduled or deadline <= now}
        if any(not row.profile_id and row.tag in due for row in rows):
            try:
                async with service.connector(allow_input=False) as rpc:
                    active = (await profile(gate, owner, rpc)).active
            except (DesktopError, OSError, ValueError):
                pass
        visible = {row.tag for row in rows if row.tag in due and (row.profile_id or row.tag == active)}
        limits = {}
        failures = {}
        await account_emails(gate, owner, scope, rows, visible, limits=limits, failures=failures,
                             active=active, desktop=service.connector)
        if self.bind() != (owner, scope):
            return
        if service.project and isinstance(service, AccountDesktop):
            try:
                await self.capacity_alert(owner, scope, rows, limits, due)
            except Exception as exc:
                logger.warning("Capacidade geral indisponível (%s)", type(exc).__name__)
        self.balances = {k:v for k,v in self.balances.items() if k in self.due}
        delivered = set()
        if self.app.bot_data.get("alerts") is self:
            try:
                from bot.reset_panel import notify
                delivered = await notify(self, owner, scope, limits)
            except Exception as exc:
                logger.warning("Aviso de reset indisponível (%s)", type(exc).__name__)
            if self.bind() != (owner, scope):
                return
        self.blocked.intersection_update(self.due)
        for mapping in (self.errors, self.health, self.notified, self.accounts):
            for removed in mapping.keys() - self.due.keys():
                del mapping[removed]
        for tag in due:
            self.due[tag] = time.monotonic() + 300
        for row in rows:
            tag = row.tag
            if tag not in visible:
                continue
            status = limits.get(tag)
            if status and 0 in status.remaining[:2]:
                self.depleted[tag] = status
            else:
                self.depleted.pop(tag, None)
            if status and status.risk and (status.eligible or status.remaining[0] == 0):
                if ((tag not in self.blocked or status.remaining[0] == 0 or status.overdue)
                        and not any(p[0] == tag and p[1] == "risk" for p in self.pending)
                        and risk_notice(gate, owner, scope, tag, status)):
                    self.pending.append((tag, "risk", None))
                self.risks[tag] = status
            else:
                self.risks.pop(tag, None)
            short, week = status.remaining[:2] if status else (None, None)
            old = self.balances.get(tag)
            if None not in (short, week):
                self.balances[tag] = (short, week)
                self.measured[tag] = time.monotonic()
            value = ("error" if None in (short, week) else
                     "weekly" if week == 0 else "short" if short == 0 else "ok")
            self.errors[tag] = self.errors.get(tag, 0) + 1 if value == "error" else 0
            if self.errors[tag]:
                self.health[tag] = failures.get(tag, "error")
                if self.errors[tag] == 1:
                    continue
            else:
                self.health[tag] = "restored"
            event = self.health[tag]
            if (event != self.notified.get(tag, "restored")
                    and (tag, event, None) not in self.pending):
                self.pending.append((tag, event, None))
            if self.errors[tag]:
                continue
            previous = self.accounts.get(tag)
            if value in ("short", "weekly"):
                self.blocked.add(tag)
                retry = min((t for v,t in zip((short, week), status.resets) if v == 0 and t),
                            default=status.retry_at)
                if retry:
                    self.due[tag] = time.monotonic() + min(300, max(30, retry - time.time() + 3))
            elif value == "ok" and tag in self.blocked and status.eligible:
                self.blocked.remove(tag)
                value = "recovered"
            unchanged = old and ((value == "short" and old[0] == 0) or (value == "weekly" and old[1] == 0))
            if (not unchanged and not (value == "recovered" and tag in delivered)
                    and value in BALANCE and value != previous and previous is not None):
                self.pending.append((tag, value, None))
            self.accounts[tag] = value
        self.next_quota = max(30, min(self.due.values(), default=time.monotonic() + 300) - time.monotonic())

    async def capacity_alert(self, owner, scope, rows, limits, due):
        from core.capacity import overview, pct
        from core.consumption import record
        from core.telegram_settings import capacity_threshold
        service = self.service
        now = time.time()
        for tag in due:
            self.capacity_samples[tag] = (now, limits.get(tag))
        self.capacity_samples = {k: pair for k, pair in self.capacity_samples.items()
                                 if k in self.due and 0 <= now-pair[0] <= 330}
        threshold = capacity_threshold(service.gate, owner, scope)
        if not threshold or self.app.bot_data.get("alerts") is not self:
            return
        key = project_key(service.project)
        values = {k: pair[1] for k, pair in self.capacity_samples.items()}
        result = overview(rows, values, key, {}, now)
        if result["low"] is None or self.bind() != (owner, scope):
            return
        # Uma notificação por episódio, mesmo após reiniciar. Margem de 5 pontos.
        with record(service.gate, owner, scope, "capacity:"+key, now) as state:
            if result["low"] > threshold+5:
                state.clear()
                return
            if result["low"] > threshold or state.get("sent") == threshold:
                return
            state["sent"] = threshold
        notify = self.app.bot_data.get("capacity_notice")
        if notify:
            notify("CAPACITY")
        five, week = (pct(row[0]) for row in result["bars"])
        text = (f"🔋 Capacidade baixa · alerta de {threshold}%\n\nUsável no projeto\n"
                f"⏳ 5h · {five}\n📆 Semanal · {week}\n\nConfira {command_ref('usage')}.")
        try:
            await send_panel(self.app.bot, text, chat_id=owner,
                             protect_content=not copy_allowed(service.gate, owner))
        except TelegramError as exc:
            logger.warning("Alerta geral não confirmado (%s)", type(exc).__name__)

    def _current(self, owner, scope, tag, item):
        return (self.bind() == (owner, scope) and self.app.bot_data.get("alerts") is self
                and self.turns.get(item.tid) == (item.turn, item.status, item.tag)
                and not self.service.outbox.pending(item.tid) and permitted(self.service, owner, scope, tag))

    async def preview(self, owner, scope, item):
        service = self.service
        if security.policy.level or not preferences(service.gate, owner, scope).get("alert_previews", False):
            return ""
        try:
            async with asyncio.timeout(4):
                routes = service.routes(owner) if isinstance(service, AccountDesktop) else ()
                probe = await _reader(service, owner, item.tag, routes, item.tid)
                if (not self._current(owner, scope, item.tag, item)
                        or not preferences(service.gate, owner, scope).get("alert_previews", False)):
                    return ""
                text = await final_preview(probe, owner, item)
                if text and (await asyncio.to_thread(activity, service, owner)).get(item.tid) == item:
                    return text
        except Exception as exc:
            # A prévia é opcional. Falhas de leitura não devem ocultar o aviso.
            logger.debug("Prévia do alerta indisponível (%s)", type(exc).__name__)
        return ""

    async def deliver(self, owner, scope):
        if time.monotonic() < self.next_delivery:
            return
        if len(self.pending) >= 5:
            self.next_delivery = time.monotonic() + 15
        for _ in range(min(5, len(self.pending))):
            tag, event, item = self.pending.popleft()
            service = self.service
            notify = False
            fallback = None
            if item:
                if not self._current(owner, scope, tag, item):
                    continue
                preview = ""
                if event in ("completed", "goal_done") and item.status == "completed" and item.tag == tag:
                    preview = await self.preview(owner, scope, item)
                    if not self._current(owner, scope, tag, item):
                        continue
                    if preview and not preferences(service.gate, owner, scope).get("alert_previews", False):
                        preview = ""
                token = link(service, owner, scope, item.tid, tag)
                text = conversation_alert(item, event, service.project, preview)
                if preview:
                    def fallback():
                        # Uma recusa do Rich Text pode chegar após mudança de permissão.
                        if not self._current(owner, scope, tag, item):
                            return None
                        current = preferences(service.gate, owner, scope)
                        if current.get("allow_copy", False) != copy:
                            return None
                        return text if current.get("alert_previews") else conversation_alert(item, event, service.project)

                keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("💬 Abrir conversa", callback_data=token)]])
            else:
                if self.bind() != (owner, scope) or self.app.bot_data.get("alerts") is not self:
                    return
                rows = list_accounts(service.gate, owner, scope)
                match = next(((i, r) for i, r in enumerate(rows, 1) if r.tag == tag), None)
                health_event = event in ("restored", "identity", "expired", "communication", "error")
                if not match or (health_event and (self.health.get(tag) != event
                        or self.notified.get(tag, "restored") == event
                        or event != "restored" and self.errors.get(tag, 0) < 2)):
                    continue
                if not health_event and event != "risk" and self.accounts.get(tag) != event:
                    continue
                number, row = match
                label = names(service.gate, owner).get(tag, f"Conta {number}")
                status = self.risks.get(tag)
                notify = event in ("risk", "recovered") and risk_notice(service.gate, owner, scope, tag, status)
                if event == "risk" and not notify:
                    continue
                if event == "risk":
                    heading = "⏰ Prazo de consumo vencido" if status.overdue else "🎯 Risco de sobrar saldo semanal"
                else:
                    heading = instructions(BALANCE[event])
                text = f"{heading}\n\n👤 {label} · {workspace_label(row.kind)}"
                if event == "restored":
                    short, week = self.balances[tag]
                    text += f"\n\n⏳ 5h · {short:g}%\n📆 Semanal · {week:g}%"
                    if not week:
                        text += "\n🔴 Limite semanal esgotado"
                    elif not short:
                        text += "\n🟠 Limite de 5h esgotado"
                if event in ("weekly", "short"):
                    status = self.depleted.get(tag)
                    if status and (detail := exhausted_countdown(status, time.time())):
                        text += "\n\n" + detail
                    if isinstance(service, AccountDesktop) and service.project:
                        from bot.desktop_usage import recommendations
                        text += "\n\n" + recommendations(service.routes(owner), self.capacity_samples, time.time(), tag)
                if notify and status.overdue:
                    stamp = datetime.fromtimestamp(status.target)
                    text += f"\nPrazo · {stamp:%d/%m %H:%M}\n\n{status.risk}"
                    if status.remaining[0] == 0:
                        text += "\n🟠 Aguarde a renovação das 5h."
                    else:
                        text += ("\n⚡ Prioridade temporária até o horário previsto." if status.forecast_until
                                 else "\n⚡ Prioridade de uso até zerar ou renovar a semana.")
                elif notify:
                    text += "\n\n" + weekly_warning(status, time.time())
                if notify and status.overdue and getattr(status, "forecast_until", None):
                    text += f"\n\n🌐 Reset previsto · {datetime.fromtimestamp(status.forecast_until):%d/%m %H:%M} · sem confirmação"
                keyboard = quick_keys([[("👤 Contas", "accounts"), ("📊 Limites", "usage")]])
            try:
                copy = copy_allowed(service.gate, owner)
                sent = await send_panel(self.app.bot, text, chat_id=owner, fallback_check=fallback,
                                 protect_content=not copy, reply_markup=keyboard)
                if not item and health_event and sent and self.bind() == (owner, scope):
                    self.notified[tag] = event
                if event == "approval" and sent:
                    self.approval_messages[item.tid, item.turn, tag] = (sent.message_id, item)
                if notify:
                    risk_notice(service.gate, owner, scope, tag, status, sent=True)
                    if self.app.bot_data.get("capacity_notice"):
                        if status.overdue:
                            notice = f"OVERDUE|{round(status.remaining[1] * 100)}"
                        else:
                            left = round(status.goal.left * 100) if getattr(status, "goal", None) else None
                            notice = "SURPLUS" if left is None else f"SURPLUS|{left}"
                        self.app.bot_data["capacity_notice"](notice)
            except TelegramError as exc:
                if event == "risk":
                    self.risks.pop(tag, None)
                logger.warning("Alerta não confirmado (%s)", type(exc).__name__)
            if self.pending:
                await asyncio.sleep(1.2)

    async def account_loop(self):
        while True:
            await asyncio.sleep(20)
            try:
                bound = self.bind()
                if not bound or bound != self.binding or getattr(self.service, "running", None):
                    continue
                await self.quotas(*bound, scheduled=True)
            except Exception as exc:
                logger.warning("Consulta de alertas de conta indisponível (%s)", type(exc).__name__)
            await asyncio.sleep(self.next_quota - 20)

    async def close_signals(self):
        if self.service.project:
            try:
                await asyncio.to_thread(read_signals, self.service.project, enabled=False)
            except Exception as exc:
                logger.debug("Encerramento dos sinais indisponível (%s)", type(exc).__name__)

    async def run(self):
        accounts = asyncio.create_task(self.account_loop())
        try:
            while True:
                await asyncio.sleep(5)
                try:
                    bound = self.bind()
                    if self.binding != bound:
                        if self.binding:
                            await self.close_signals()
                        self.reset(bound)
                    if not bound:
                        continue
                    try:
                        await self.conversations(*bound)
                    except Exception as exc:
                        logger.debug("Monitor de conversas indisponível (%s)", type(exc).__name__)
                    await self.deliver(*bound)
                except Exception as exc:
                    logger.warning("Consulta de alertas indisponível (%s)", type(exc).__name__)
        finally:
            accounts.cancel()
            await asyncio.gather(accounts, return_exceptions=True)
            await self.close_signals()


def start_alerts(application):
    monitor = Alerts(application)
    try:
        monitor.reset(monitor.bind())
    except (OSError, ValueError, DesktopError):
        logger.warning("Preferências de alertas indisponíveis.")
    application.bot_data["alerts"] = monitor
    application.bot_data["alert_task"] = asyncio.create_task(monitor.run())


async def stop_alerts(application):
    application.bot_data.pop("alerts", None)
    task = application.bot_data.pop("alert_task", None)
    if task:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
