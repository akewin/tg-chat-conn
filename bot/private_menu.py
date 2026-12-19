"""Comandos privados e uma única mensagem de atalhos da conversa ativa."""

import asyncio
import logging
import time
import unicodedata

from telegram import BotCommandScopeChat, BotCommandScopeDefault, MenuButtonCommands, MenuButtonDefault
from telegram.error import BadRequest, TelegramError

from bot.command_menus import clear, publish, variants
from bot.i18n import DESKTOP_COMMANDS, ISOLATED_COMMANDS, preference
from bot.activity_icons import GEAR, animated
from bot.desktop_ui import Body, _units, quick_keys, styled
from bot.telegram_rich import edit_rich_at, literal, send_rich
from core import security
from core.desktop_rpc import DesktopError
from core.telegram_settings import isolated_epoch, isolated_language, preferences, save_pin
from core.usage_profiles import account_emails, list_accounts, scope_for, verify_scope

logger = logging.getLogger(__name__)


async def register_private(bot, gate, commands=DESKTOP_COMMANDS):
    owner = gate.paired_user_id()
    try:
        # Remover listas públicas de versões antigas, inclusive traduções.
        for options in variants(BotCommandScopeDefault()):
            if await bot.get_my_commands(**options):
                await bot.delete_my_commands(**options)
        if not owner or gate.paired_user_id() != owner:
            return None
        isolated = commands == ISOLATED_COMMANDS
        binding = isolated_epoch if isolated else scope_for
        epoch = binding(gate, owner)
        scope = BotCommandScopeChat(owner)
        language = (isolated_language if isolated else preference)(gate, owner, epoch)

        def check():
            if binding(gate, owner) != epoch:
                raise DesktopError("Pareamento alterado.")

        try:
            await publish(bot, scope, commands, language, check)
            await bot.set_chat_menu_button(chat_id=owner, menu_button=MenuButtonCommands())
        finally:
            try:
                check()
            except DesktopError:
                await clear(bot, scope)
                raise
        return owner
    except (TelegramError, DesktopError, OSError) as exc:
        logger.warning("Registro privado de comandos incompleto (%s)", type(exc).__name__)
        return None


def saved_pin(gate, owner):
    try:
        return preferences(gate, owner, scope_for(gate, owner))["pin"]
    except (OSError, DesktopError, ValueError, TypeError):
        return None


async def remove_private(bot, owner, message_id):
    if not owner:
        return
    try:
        await clear(bot, BotCommandScopeChat(owner))
        await bot.set_chat_menu_button(chat_id=owner, menu_button=MenuButtonDefault())
    except TelegramError as exc:
        logger.warning("Não foi possível retirar as sugestões (%s)", type(exc).__name__)
    if message_id:
        try:
            await bot.unpin_chat_message(chat_id=owner, message_id=message_id)
        except TelegramError as exc:
            logger.warning("Não foi possível desafixar o painel (%s)", type(exc).__name__)
        try:
            await bot.edit_message_text(chat_id=owner, message_id=message_id,
                                        text="🔐 Telecode AI · acesso revogado", reply_markup=None)
        except TelegramError as exc:
            logger.warning("Não foi possível retirar os atalhos (%s)", type(exc).__name__)


def can_release(service, view):
    return (view.availability == "busy" and view.writer_locked and not view.method
            and view.status in (("notLoaded", "completed"), ("idle", "completed"))
            and service.allow_input and not service.running and not service.outbox.pending(view.thread_id))


RUNNING_ACTION = ("📊 Progresso", "status")


def pin_state(service, view, route, balances, *, topic=False):
    if not view:
        return False, ("💬 Conversas", "chats")
    pending = service.outbox.pending(view.thread_id)
    if pending:
        running = getattr(service, "running", None)
        # O executor é compartilhado. Uma trava ou um recibo antigo não prova execução.
        if (running and route and not running[1].done() and pending.state == "running"
                and running[0].client_id == pending.client_id and pending.owner == route.tag
                and running[0].thread_id == view.thread_id and running[0].owner == route.tag):
            return True, RUNNING_ACTION
        return True, ("📨 Ver envio", "status")
    check = "open" if topic else "current"
    if view.availability == "busy":
        if can_release(service, view):
            return True, (("🔓 Liberar", "watch") if topic else ("🔓 Liberar", "release"))
        return True, ("🔄 Verificar", check)
    if hasattr(service, "route") and (not route or 0 in balances[:2]):
        return False, (("👤 Conta", "account") if topic else ("👤 Contas", "accounts"))
    if not view.method or view.availability == "unknown" or None in balances[:2]:
        return False, ("⚪ Verificar", check)
    return False, ("💬 Abrir", check)


def _percent(value):
    return "—" if value is None else f"{value:g}%".replace(".", ",")


def pin_text(name, balances, *, locked=False, running=False):
    short, week = balances[:2]
    wait = balances[2] if len(balances) > 2 else "—"
    if week == 0:
        prefix = f"🔴 7d 0% · {wait}"
    elif short == 0 and week is not None:
        prefix = f"🟠 5h 0% · {wait}"
    else:
        icon = "⚪" if short is None or week is None else "🟢"
        prefix = f"{icon} {_percent(short)} / {_percent(week)}"
    if running or locked:
        prefix = prefix[0] + (GEAR if running else "🔒") + prefix[1:]
    prefix += " · "
    title = unicodedata.normalize("NFC", " ".join(name.split()))
    room = max(2, 32 - len(prefix))
    if len(title) > room:
        title = title[:room - 1].rstrip().rstrip("\u200d") + "…"
    return prefix + title


def pin_card(service, owner, scope, view, route, name, balances, *, locked=False, running=False):
    """A conta vem do vínculo da conversa, inclusive nos tópicos."""
    from core.prompt_usage import pin_metrics

    header = pin_text(name, balances, locked=locked, running=running)
    tag = route.tag if route else view.stamp[0]
    labels = preferences(service.gate, owner, scope)["names"]
    number = route.number if route else view.number
    account = labels.get(tag, f"Conta {number}")
    summary = f"👤 {account}" if route else f"👤 {account} · Leitura"
    heading = literal(header)
    if running:
        heading = heading.replace(GEAR, animated(GEAR), 1)
    html = f"<p><b>{heading}</b></p>"
    count = percent = "—"
    if getattr(view, "model_pair", None):
        model, count, percent = pin_metrics(service, owner, scope, view, tag)
        summary += " · " + model
        html += (f"<details><summary>{literal(summary)}</summary>"
                 f"<p>⚡ Tokens em 24h · <b>{literal(count)}</b>"
                 f"<br>📆 Variação semanal · {literal(percent)}</p></details>")
    else:
        html += f"<p>{literal(summary)}</p>"

    # Sem Rich Text, um toque no spoiler revela os valores medidos.
    text = header + "\n" + summary
    spans = [("bold", 0, _units(header))]
    if count != "—" or percent != "—":
        text += " · "
        start = _units(text)
        text += f"24h {count} tk · Δ7d {percent}"
        spans.append(("spoiler", start, _units(text)))
    return Body(text, tuple(spans), html)


async def selected_limits(service, owner, scope, view, route):
    tag = route.tag if route else view.stamp[0]
    limits = {}
    rows = list_accounts(service.gate, owner, scope)
    if route and route not in service.routes(owner):
        return None
    await account_emails(service.gate, owner, scope, rows, {tag}, limits=limits,
                         active=view.stamp[0], desktop=service.connector)
    return limits.get(tag)


async def _balances(service, owner, scope, view, route):
    status = await selected_limits(service, owner, scope, view, route)
    return status.remaining if status else (None, None)


AUTO_INTERVAL = 30


def pin_target(context, owner):
    service = context.bot_data["desktop"]
    view = context.user_data.get("link")
    if not view or not context.bot_data.get("active_pin"):
        return None
    route = getattr(service, "route", None)
    return (scope_for(service.gate, owner), view.thread_id,
            route.tag if route else view.stamp[0],
            service.session if route else view.stamp[1])


async def refresh_pin(context, owner, *, target=None, balances=None, started=None, automatic=False):
    pin = context.bot_data.get("active_pin")
    view = context.user_data.get("link")
    title = context.user_data.get("active_name")
    if pin and view and title:
        if target is not None and pin_target(context, owner) != target:
            return
        return await pin.update(owner, view, title, target=target, balances=balances, started=started, automatic=automatic)


async def recheck_pin(context, owner, target):
    """Revalidar a conversa selecionada sem criar alvo de envio ou consumir recibos."""
    service = context.bot_data["desktop"]
    previous = context.user_data.get("link")
    if (not target or pin_target(context, owner) != target or not hasattr(service, "route")
            or service.running or service.outbox.pending(previous.thread_id)):
        return
    try:
        view, name, _, _ = await service.history(owner, previous.thread_id, previous=previous, structured=True)
    except (DesktopError, OSError, TimeoutError):
        from dataclasses import replace
        view = replace(previous, availability="unknown", method=None, writer_locked=False)
        name = context.user_data.get("active_name")
    if context.user_data.get("link") is previous and pin_target(context, owner) == target:
        context.user_data.update(link=view, active_name=name)


async def after_turn(context, owner, target, worker):
    """Esperar o término sem consumir o recibo de entrega manual."""
    if not target:
        return
    if worker:
        await asyncio.shield(worker)
    pin = context.bot_data["active_pin"]
    if pin_target(context, owner) != target:
        return
    started = time.monotonic()
    pin.pending_auto = started
    delay = pin.next_auto - started
    if delay > 0:
        # Retirar a animação sem fazer outra consulta de limites durante o intervalo.
        if pin.last and pin.last[-1] == RUNNING_ACTION and pin.last_balances:
            await refresh_pin(context, owner, target=target, balances=pin.last_balances[3], started=started)
        await asyncio.sleep(max(0, pin.next_auto - time.monotonic()))
    if pin.pending_auto == started:
        if worker and started >= pin.latest:
            await recheck_pin(context, owner, target)
        return await refresh_pin(context, owner, target=target, started=started, automatic=True)


class ActivePin:
    """O painel fixado nunca recebe mensagens do histórico, rascunhos ou confirmações."""

    def __init__(self, bot, service):
        self.bot, self.service = bot, service
        self.last = self.pinned = self.release_view = None
        self.last_balances = None
        self.lock = asyncio.Lock()
        self.pending_auto = None
        self.next_auto = 0
        self.latest = 0
        self.generation = 0

    def accepts(self, owner, message):
        mid = saved_pin(self.service.gate, owner)
        return bool(mid and message and message.chat_id == owner and message.message_id == mid)

    async def update(self, owner, view=None, name=None, *, target=None, balances=None,
                     started=None, automatic=False):
        # Uma consulta iniciada antes de outra atualização não deve sobrescrevê-la.
        started = time.monotonic() if started is None else started
        if started < self.latest:
            return
        self.generation += 1
        generation = self.generation
        async with self.lock:
            if generation != self.generation or started < self.latest:
                return
            if automatic:
                if time.monotonic() < self.next_auto:
                    return
                self.next_auto = time.monotonic() + AUTO_INTERVAL
            self.latest = started
            return await self._render(owner, view, name, target, balances, generation)

    async def _render(self, owner, view, name, target, supplied, generation):
        gate = self.service.gate
        try:
            scope = scope_for(gate, owner)
            settings = preferences(gate, owner, scope)
            mid = settings["pin"]
            if not view and not mid:
                return
            body = None
            route = getattr(self.service, "route", None)
            balances = (None, None)
            if view:
                try:
                    if target and (scope != target[0] or view.thread_id != target[1]
                                   or (route.tag if route else view.stamp[0]) != target[2]
                                   or (self.service.session if route else view.stamp[1]) != target[3]):
                        return
                    if supplied is not None:
                        balances = supplied
                    else:
                        balances = await _balances(self.service, owner, scope, view, route)
                except (DesktopError, ValueError, OSError):
                    logger.info("Saldos do fixado indisponíveis.")
                verify_scope(gate, owner, scope)
                if generation != self.generation or route != getattr(self.service, "route", None):
                    return
                locked, action = pin_state(self.service, view, route, balances)
                body = pin_card(self.service, owner, scope, view, route, name, balances,
                                locked=locked, running=action == RUNNING_ACTION)
                text = body.text
            else:
                text = "Telecode AI"
                _, action = pin_state(self.service, view, route, balances)
            # Fixados anteriores à 1.5.1 eram sempre protegidos. Uma edição
            # não troca a proteção. Substituir apenas o atalho assinado deste bot.
            settings = preferences(gate, owner, scope)
            if settings["pin"] != mid:
                return
            copyable = not security.policy.level and settings.get("allow_copy", False)
            old = None
            if view and mid and settings.get("pin_copy", False) != copyable:
                old, mid = mid, None
            key = (scope, mid, text, action)
            keyboard = quick_keys([[action]], "pin")
            options = dict(chat_id=owner, reply_markup=keyboard)

            def still_current():
                current = preferences(gate, owner, scope)
                return (generation == self.generation and current["pin"] == settings["pin"]
                        and route == getattr(self.service, "route", None)
                        and copyable == (not security.policy.level and current.get("allow_copy", False)))

            if mid and key != self.last:
                try:
                    if not body or not await edit_rich_at(self.bot, owner, mid, body.html, keyboard):
                        if not still_current():
                            return
                        await self.bot.edit_message_text(message_id=mid, text=text, **options, **styled(text, body=body))
                except BadRequest as exc:
                    reason = str(exc).lower()
                    if "message to edit not found" in reason:
                        mid = None
                        if not still_current():
                            return
                        save_pin(gate, owner, scope, None)
                        settings["pin"] = None
                    elif "message is not modified" not in reason:
                        raise
            if not mid and view:
                if not still_current():
                    return
                options.update(protect_content=not copyable, disable_notification=True)
                message = await send_rich(self.bot, body.html, **options)
                if message is None:
                    if not still_current():
                        return
                    message = await self.bot.send_message(text=text, **options, **styled(text, body=body))
                mid = message.message_id
                if old:
                    verify_scope(gate, owner, scope)
                    await self.bot.pin_chat_message(chat_id=owner, message_id=mid, disable_notification=True)
                    self.pinned = scope, mid
                save_pin(gate, owner, scope, mid, copyable=copyable)
                if old and old != mid:
                    verify_scope(gate, owner, scope)
                    await self.bot.unpin_chat_message(chat_id=owner, message_id=old)
            self.last = (scope, mid, text, action)
            self.release_view = view if action[1] == "release" else None
            self.last_balances = (scope, view.thread_id, view.stamp, balances) if view else None
            if view and (scope, mid) != self.pinned:
                verify_scope(gate, owner, scope)
                await self.bot.pin_chat_message(chat_id=owner, message_id=mid, disable_notification=True)
                self.pinned = scope, mid
            return balances
        except (TelegramError, DesktopError, OSError, ValueError) as exc:
            logger.warning("Atalhos fixados indisponíveis (%s)", type(exc).__name__)
