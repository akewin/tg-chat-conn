"""Histórico, fixado e confirmações locais a um único tópico autorizado."""

import asyncio
import logging
import secrets
import time
from dataclasses import replace

from telegram import ReplyParameters
from telegram.error import BadRequest

from core.command_names import command_ref, instructions
from bot.conversation_accounts import track
from bot.desktop_panels import PAGE_TTL
from bot.limit_cards import limit_card
from bot.telegram_rich import content as rich_content, edit_rich_at, send_rich
from bot.desktop_ui import body_pages, quick_keys, styled
from bot.activity_icons import result_heading
from bot.private_menu import AUTO_INTERVAL, RUNNING_ACTION, can_release, pin_card, pin_state, selected_limits
from bot.selection import restore_snapshot, snapshot
from core.desktop import check_visible
from core.desktop_rpc import DesktopError

logger = logging.getLogger(__name__)


class Topic:
    def __init__(self, forum, owner, group, topic, row):
        self.forum, self.owner, self.topic = forum, owner, topic
        self.destination = None if group.get("plain") else topic
        self.key, self.chat = group["key"], group["chat"]
        self.scope, self.version, self.saved = forum.scope, row["version"], row["saved"]
        self.tid = self.saved["thread_id"]
        self.service = forum.desktop.topic_session(self.guard_send)
        self.service.configure_topic(row)
        self.bot = forum.bot
        self.view = self.name = self.pending = None
        self.pin_lock = asyncio.Lock()
        self.last_pin = self.pinned = None
        self.latest = self.next_auto = 0
        self.navigation = {}
        self.receipt_panel = None
        self.watching = False
        self.stop_short_watch = False
        self.interaction = 0
        self.automatic_from = None
        self.outcome = None
        self.acknowledged = 0

    def use(self, route, session, view, name):
        self.service.route, self.service.session = route, session
        self.view, self.name = view, " ".join(name.split())
        self.validate()

    def validate(self):
        row = self.forum.binding(self.owner, self.key, self.topic, self.version)
        if (not self.service.route or self.view.stamp != (self.service.route.tag, self.service.session)
                or row.get("desktop_mode") != self.service.desktop_mode
                or not self.service.desktop_mode and row.get("native_topic") != self.service.native_topic
                or row["saved"] != self.saved
                or snapshot(self.service, self.owner, self.scope, self.view) != self.saved):
            raise DesktopError(f"Vínculo alterado. Confira {command_ref('topics')}.")
        return row

    async def guard_send(self):
        row = await self.guard()
        if row.get("follow_global"):
            from core.conversation_routes import global_route
            if self.service.route != global_route(self.service, self.owner):
                raise DesktopError("Conta global alterada. Revise o envio.")

    async def guard(self):
        await self.forum.check(self.owner, self.key)
        return self.validate()

    async def restore(self):
        if not self.view:
            async with asyncio.timeout(75):
                view, title = await restore_snapshot(self.service, self.owner, self.scope, self.saved, private=False)
            self.use(self.service.route, self.service.session, view, title)
        self.validate()

    async def read(self, cursor=None):
        self.validate()
        view, title, body, older = await self.service.history(
            self.owner, self.tid, cursor, previous=self.view, structured=True)
        self.use(self.service.route, self.service.session, view, title)
        return body, older

    async def post(self, text, *, keyboard=None, body=None, reply=None, silent=False, limits=False, pin=False):
        await self.guard()
        check_visible(text)
        options = dict(chat_id=self.chat, message_thread_id=self.destination, reply_markup=keyboard,
                       protect_content=self.forum.protect(self.owner), disable_notification=silent,
                       reply_parameters=ReplyParameters(message_id=reply, allow_sending_without_reply=False) if reply else None)
        html = body.html if pin else rich_content(text, body, limits=limits)
        msg = await send_rich(self.bot, html, **options) if html else None
        if msg is None:
            if html:
                await self.guard()
                options["protect_content"] = self.forum.protect(self.owner)
            msg = await self.bot.send_message(text=text, **options, **styled(text, body=body))
        if msg.chat_id != self.chat or (self.destination is not None and msg.message_thread_id != self.destination):
            raise DesktopError("Destino do Telegram não confirmado.")
        return msg.message_id

    def follows_title(self, row):
        from bot.forum import title_hash
        if not self.destination or row.get("custom_name"):
            return False
        # Antes da opção de status, renomear no Telegram preservava o hash do Codex.
        original = self.forum.topic_names.get(self.topic)
        previous = row.get("title_hash")
        if previous:
            return not original or title_hash(original) == previous
        return not original and self.service.exclusive(self.owner, self.tid, enforce=True)

    async def pin(self, balances=None, *, force=False, started=None, automatic=False):
        now = time.monotonic()
        started = now if started is None else started
        if automatic and now < self.next_auto:
            if self.last_pin and self.last_pin[-1] == RUNNING_ACTION and self.last_balances:
                await self.pin(self.last_balances, started=started)
            await asyncio.sleep(max(0, self.next_auto - time.monotonic()))
        async with self.pin_lock:
            if started < self.latest or (automatic and time.monotonic() < self.next_auto):
                return
            self.validate()
            # A leitura feita com um recibo pendente não consulta a trava.
            if self.view.availability is None and not self.service.running and not self.service.outbox.pending(self.tid):
                await self.read()
            if balances is None:
                limits = await selected_limits(self.service, self.owner, self.scope, self.view, self.service.route)
                balances = limits.remaining if limits else (None, None)
            from bot.forum import title_forum, title_hash
            row = self.validate()
            indicators = self.forum.indicators
            if self.destination:
                indicators.touch(self.topic)
                indicators.limits({self.service.route.tag: balances}, started)
            if row.get("title_hash") != title_hash(self.name) and self.follows_title(row):
                group = self.forum.group
                from bot.topic_icons import mode
                icon = row.get("indicator", "") if mode(group) == "title" else ""
                await indicators.edit(self.forum, self.owner, group, self.topic, row,
                                      title_forum(self.name), icon, session=self)
            locked, action = pin_state(self.service, self.view, self.service.route, balances, topic=True)
            body = pin_card(self.service, self.owner, self.scope, self.view, self.service.route,
                            self.name, balances, locked=locked, running=action == RUNNING_ACTION)
            text = body.text
            keyboard = quick_keys([[action]], "topic")
            mid = self.validate()["pin"]
            self.latest = started
            if automatic:
                self.next_auto = time.monotonic() + AUTO_INTERVAL
            if mid and (force or self.last_pin != (mid, text, action)):
                await self.guard()
                try:
                    if not await edit_rich_at(self.bot, self.chat, mid, body.html, keyboard):
                        await self.guard()
                        await self.bot.edit_message_text(chat_id=self.chat, message_id=mid, text=text,
                                                         reply_markup=keyboard, **styled(text, body=body))
                except BadRequest as exc:
                    reason = str(exc).lower()
                    if "message to edit not found" in reason:
                        mid = None
                    elif "message is not modified" not in reason:
                        raise
            if not mid:
                mid = await self.post(text, keyboard=keyboard, body=body, silent=True, pin=True)
                row = self.validate()
                group = self.forum.group
                topics = {**group["topics"], str(self.topic): dict(row, pin=mid)}
                self.forum.save(self.owner, dict(group, topics=topics))
            self.last_pin = mid, text, action
            self.last_balances = balances
            if force or self.pinned != mid:
                await self.guard()
                await self.bot.pin_chat_message(chat_id=self.chat, message_id=mid, disable_notification=True)
                self.pinned = mid

    async def show(self, cursor=None, index=0):
        content, older = await self.read(cursor)
        pages = list(body_pages(content, 3100))
        index = min(index, len(pages) - 1)
        body = pages[index]
        state = "🟢 Disponível · Codex verificado ao confirmar o envio" if self.view.method == "turn/start" else (
            "🔒 Em uso no PC" if self.view.availability == "busy" else "⚪ Leitura")
        if self.service.outbox.pending(self.tid):
            state = "🔒 Recibo pendente · confira /status"
        header = (f"💬 {self.name[:70]}\n👤 {self.service.route.title}\n{state}\n"
                  f"📖 {'Histórico' if cursor else 'Último turno'} · {index + 1}/{len(pages)}")
        buttons = []
        actions = {}
        if index:
            actions["prev"] = ("Parte anterior", cursor, index - 1)
        if index + 1 < len(pages):
            actions["next"] = ("Próxima parte", cursor, index + 1)
        if older:
            actions["older"] = ("Turno anterior", older, 0)
        nonce = secrets.token_hex(8)
        for key, item in actions.items():
            buttons.append([(item[0], nonce + ":" + key)])
        buttons.append([("🔄 Último turno", nonce + ":latest"), ("📨 Status", nonce + ":status")])
        if not cursor and self.view.availability == "busy":
            buttons.append([("🔔 Avisar quando livre", "notify:" + self.version)])
        mid = await self.post(header + "\n\n" + body.text, keyboard=quick_keys(buttons, "topic"), body=body)
        self.navigation[mid] = nonce, actions
        if len(self.navigation) > 16:
            del self.navigation[next(iter(self.navigation))]
        if not cursor:
            await self.pin()

    def clear_confirmation(self):
        if self.pending and self.pending[2] is not None:
            self.clear()

    async def blocked(self, *, watching=False):
        from bot.release_watch import blocked
        row = await self.guard()
        return await blocked(self.forum, self.owner, self.forum.group, self.topic, row, self.view.status,
                             cancelled=lambda: watching and (self.stop_short_watch or self.topic in self.forum.release_requests))

    async def status(self):
        from bot.desktop import STATUS

        if not self.service.running:
            await self.read()
        state, answer = await self.service.status(self.owner, self.tid)
        if state == "interrupted":
            await self.read()
        limits = await selected_limits(self.service, self.owner, self.scope, self.view, self.service.route)
        details = limit_card(limits, dates=False, compact=True) if limits else "⚪ Limites indisponíveis"
        if self.service.outbox.pending(self.tid):
            availability = "🔒 Envio pendente nesta conversa"
        elif self.view.method == "turn/start" and not self.service.running:
            availability = "🟢 Conversa livre"
        else:
            availability = "🔒 Envio indisponível no momento"
        result = STATUS[state]
        if state == "none":
            result = instructions(self.service.outbox.delivery_note(self.scope, self.tid)) or result
        if state == "none" and self.pending and self.pending[2] is None:
            result = "📝 Nada enviado. Use Revisar rascunho na mensagem anterior."
        text = f"💬 {self.name[:70]}\n👤 {self.service.route.title}\n{availability}\n\n📨 {result}\n\n📊 Limites da conta\n{details}"
        if self.service.desktop_mode:
            text = f"🖥 Integrado ao Desktop · {command_ref('mode')}\n" + text
        if self.view.availability == "busy":
            from core.lock_diagnostics import diagnosis
            text += "\n\n" + await diagnosis(self.tid, self.view.status)
        from bot.limit_cards import status_metrics
        from bot.prompt_panel import topic_menu
        text += "\n\n" + status_metrics(self.service, self.owner, self.scope, self.view, self.service.route.tag)
        await topic_menu(self, text, [("🤖 Modelo", (self.view, 0, None, None)),
                                      ("⚡ Esforço", (self.view, 0, None, "levels"))], limits=True)
        if answer:
            await self.answer(answer)
        if not self.pending and state in ("completed", "failed") and self.validate().get("priority"):
            selected = await self.prioritize(after_reply=True)
            if selected is not self:
                await selected.post("⚡ Próximo pedido · " + selected.service.route.title)
                return
        await self.pin(limits.remaining if limits else (None, None))
        if not self.service.running:
            from bot.topic_receipt import offer
            await offer(self, state)

    async def answer(self, answer):
        pages = iter(body_pages([("Codex", answer)], 3200))
        body = next(pages)
        suffix = f"\n\nUse {command_ref('refresh')} para ler as demais partes." if next(pages, None) else ""
        await self.post(body.text + suffix, body=body)

    def clear(self):
        if self.pending:
            self.pending[-1].cancel()
            self.pending = None

    async def prioritize(self, *, after_reply=False):
        if not self.validate().get("priority") or self.service.exclusive(self.owner, self.tid, enforce=True):
            return self
        expected, interaction = self.view, self.interaction
        try:
            async with asyncio.timeout(45):
                row = self.validate()
                follow = row.get("follow_global", False)
                if follow and after_reply:
                    return self
                exhausted = row.get("exhausted", False)
                result = await self.service.replacement(self.owner, expected, priority=not exhausted,
                                                        exhausted=exhausted, after_reply=after_reply, follow=follow)
        except TimeoutError:
            raise DesktopError(f"Tempo esgotado ao verificar a prioridade. Confira {command_ref('usage')} e {command_ref('refresh')}.") from None
        if not result:
            return self
        route, view, name, balances, _ = result
        await self.guard()
        if follow:
            from core.conversation_routes import global_route
            if route != global_route(self.service, self.owner):
                raise DesktopError("Conta global alterada. Revise a conversa.")
        if self.pending or self.view != expected or self.watching or self.interaction != interaction:
            raise DesktopError(f"Conversa alterada. Use {command_ref('refresh')}.")
        probe = self.service.topic_session(None)
        probe.route, probe.session = route, view.stamp[1]
        saved = snapshot(probe, self.owner, self.scope, view)
        updated = self.forum.set_priority(self.owner, self.key, self.topic, self.version, True, saved=saved, exhausted=exhausted)
        updated.use(route, probe.session, view, name)
        if after_reply:
            updated.automatic_from = self.service.route.title
            updated.outcome = self.outcome
            updated.acknowledged = self.acknowledged
        updated.next_auto, updated.pinned = self.next_auto, self.pinned
        try:
            await updated.pin(balances, automatic=after_reply)
        except Exception as exc:
            logger.warning("Fixado da nova conta pendente (%s)", type(exc).__name__)
        return updated

    async def draft(self, message, delivery):
        text = check_visible(message.text)
        if not text.strip():
            return
        await self.read()
        if self.view.method != "turn/start" or self.service.outbox.pending(self.tid) or self.service.running:
            return await self.hold(text, message.message_id, delivery, busy=self.view.availability == "busy")
        selected = await self.prioritize()
        await selected.confirm(text, message.message_id, changed=selected is not self, delivery=delivery)

    async def hold(self, text, source, delivery, *, busy, reason=None):
        interaction = self.interaction
        reason = reason or (await self.blocked() if busy else "Consulte envios pendentes em /status.")
        if interaction != self.interaction or time.monotonic() - delivery.started >= PAGE_TTL:
            return
        nonce = secrets.token_hex(12)
        buttons = [[("📝 Revisar rascunho", nonce + ":review"), ("Cancelar", nonce + ":cancel")]]
        mid = await self.post("🔒 Nada enviado\n\n" + reason +
                              "\n\n📝 Revise o rascunho em até 10 min desde a mensagem original.",
                              keyboard=quick_keys(buttons, "topic"), reply=source)
        if interaction == self.interaction:
            self.keep(nonce, mid, None, text, source, delivery)

    async def confirm(self, text, source, *, changed, delivery):
        from core.prompt_usage import title
        from core.project_access import MODES, indicator
        notice = ("🌐 Conta global\n\n" if self.validate().get("follow_global") else
                  "⚡ A prioridade mudou. Confira a nova conta.\n\n" if changed else
                  "🔄 Ao esgotar\n\n" if self.validate().get("exhausted") else
                  "⚡ Prioridade automática\n\n" if self.validate().get("priority") else "")
        if self.service.exclusive(self.owner, self.tid):
            notice = "🔒 Conversa exclusiva desta conta\n\n"
        access = indicator(self.service)
        if self.service.desktop_mode:
            access = MODES[self.view.desktop_access]
            notice = "🖥 Integrado ao Desktop · conta fixa\n\n" + notice
        from core.telegram_settings import live_notice
        tracking = live_notice(self.service.gate, self.owner, self.scope)
        nonce = secrets.token_hex(12)
        mid = await self.post(
            f"{notice}📨 Confirmar envio?\n{access}\n\n👤 {self.service.route.title}\n💬 {self.name[:70]}\n\n"
            f"🧠 {title(self.view.preference or self.view.model_pair)}\n\n"
            f"{tracking}A mensagem respondida e o contexto original serão enviados a essa conta. "
            "Mantenha a conversa livre no PC.",
            keyboard=quick_keys([[("✅ Enviar", nonce + ":send"), ("Cancelar", nonce + ":cancel")]], "topic"),
            reply=source)
        self.keep(nonce, mid, self.view, text, source, delivery)

    def keep(self, nonce, mid, view, text, source, delivery):
        self.clear()
        self.pending = (nonce, mid, view, text, source, delivery,
                        asyncio.get_running_loop().call_later(
                            max(0, PAGE_TTL - (time.monotonic() - delivery.started)), self.clear))

    async def progress(self, mid, text, body=None):
        await self.guard()
        html = rich_content(text, body)
        if html:
            if await edit_rich_at(self.bot, self.chat, mid, html):
                return
            await self.guard()
        await self.bot.edit_message_text(chat_id=self.chat, message_id=mid, text=text, **styled(text, body=body))

    async def submit(self, view, text, mid, context, *, source, delivery, protected=False):
        from bot.desktop import STATUS

        client = None
        try:
            interaction = self.interaction
            await self.guard()
            from bot.project_review import reviewer
            route = self.service.route
            from core.conversation_lock import ConversationBusy
            from core.account_desktop import PreparationError
            try:
                from bot.reliable_delivery import preparing, publish, ticket
                async with preparing(self.service, view, lambda value: self.progress(mid, value)):
                    client = await self.service.send(self.owner, view, text, review=reviewer(context, self.name, self),
                                                     ticket=ticket(self.service, self.owner, view, delivery, self))
            except PreparationError as exc:
                if self.service.outbox.pending(self.tid):
                    raise
                reason = str(exc)
                try:
                    await self.progress(mid, f"🔒 Nada enviado · {self.name[:70]}\n👤 {route.title}\n\n{reason}")
                except Exception:
                    logger.warning("Falha ao atualizar a confirmação do tópico.")
                if source is None:
                    from bot.topic_receipt import offer
                    await self.read()
                    return await offer(self, "none")
                if not self.pending and self.view.thread_id == view.thread_id:
                    await self.hold(text, source, delivery, busy=False, reason=reason)
                return
            except ConversationBusy:
                # O executor só devolve ConversationBusy antes de tentar turn/start.
                if self.interaction != interaction or self.pending or self.service.outbox.pending(self.tid):
                    raise
                await self.progress(mid, "🔒 O PC assumiu a conversa antes do envio. Nada enviado.")
                if source is None:
                    return await self.post(await self.blocked())
                if self.interaction == interaction:
                    await self.hold(text, source, delivery, busy=True)
                return
            running = self.service.running
            if running and running[0].client_id == client:
                from bot.live_progress import follow, started
                try:
                    async with asyncio.timeout(3):
                        await self.progress(mid, *started(route.title, topic=True))
                except Exception:
                    logger.info("Atualização visual indisponível.")
                if self.last_pin and not running[1].done():
                    try:
                        async with asyncio.timeout(2):
                            await self.pin(self.last_balances)
                    except Exception as exc:
                        logger.warning("Fixado ocupado indisponível (%s)", type(exc).__name__)
                await follow(self.service, client, running[1], self.owner, route, view, mid,
                             topic=self, protected=protected)
                await asyncio.shield(running[1])
            await self.guard()
            pending_receipt = self.service.outbox.pending(self.tid)
            state, answer = await self.service.status(self.owner, self.tid, client, expected=view)
            if answer:
                await publish(self.service, self.owner, view, client, answer, topic=self)
            from bot.prompt_panel import meter_for
            from bot.live_progress import receipt
            meter = meter_for(self.service, client)
            if meter and meter.tid != self.tid:
                meter = None
            note = delivery.report(route.title)
            if answer:
                await self.service.finish_metrics(self.owner, meter)
            self.outcome = {"completed": "✅", "failed": "🔴"}.get(state)
            self.forum.indicators.touch(self.topic)
            heading = result_heading(state, answer)
            if state == "interrupted" and pending_receipt and pending_receipt.client_id == client:
                from bot.topic_receipt import STAGES
                if pending_receipt.state in STAGES:
                    note += "\nÚltima verificação · " + STAGES[pending_receipt.state]
            if state != "completed" or not answer:
                note += "\n" + instructions(STATUS[state])
            else:
                note += "\n🟢 Digite a próxima mensagem para revisar."
            try:
                await self.progress(mid, *receipt(meter, heading, note))
            except Exception:
                logger.warning("Não foi possível encerrar o painel do tópico.")
            await self.read()
            if state in ("uncertain", "unknown", "interrupted") and self.interaction == interaction:
                from bot.topic_receipt import offer
                await offer(self, state)
            context.bot_data.pop("account_display", None)
            selected = self
            if (state != "interrupted" and self.interaction == interaction and self.validate().get("priority")
                    and not self.pending and not self.service.outbox.pending(self.tid)
                    and not self.service.running):
                try:
                    selected = await self.prioritize(after_reply=True)
                except (TimeoutError, OSError, DesktopError) as exc:
                    logger.warning("Prioridade a verificar no próximo pedido (%s)", type(exc).__name__)
            if selected is self:
                await self.pin(automatic=True)
            else:
                notice = "⚡ Próximo pedido · " + selected.service.route.title
                await selected.progress(mid, *receipt(meter, heading, "\n\n".join(filter(None, (note, notice)))))
        except Exception as exc:
            logger.warning("Envio do tópico interrompido (%s)", type(exc).__name__)
            if self.last_pin and self.last_pin[-1] == RUNNING_ACTION and not self.service.running:
                try:
                    await self.pin(self.last_balances)
                except Exception:
                    logger.warning("Não foi possível encerrar o indicador de execução do tópico.")
            if self.scope == self.forum.scope:
                journal = self.service.outbox
                row = journal.delivery(client) if client else None
                if row and row["stage"] == "sent":
                    return  # Falha posterior no painel não altera uma entrega confirmada.
                note = journal.delivery_note(self.scope, self.tid, client=client) if row else ""
                if note:
                    await self.forum.topic_notice(self.owner, self, instructions(note))
                else:
                    await self.forum.topic_notice(self.owner, self, "O bot não confirmou o resultado do envio.")

    async def watch_release(self):
        from bot.topic_release import assist_keys
        from bot.conversation_release import POLL_SECONDS, WATCH_SECONDS
        from core.conversation_release import check_release, still_locked
        try:
            await self.guard()
            await self.read()
            view = self.view
            if can_release(self.service, view):
                check = await check_release(self.service, self.owner, view)
                if check.locked:
                    await self.post("🔒 Em uso no PC\n\nVou acompanhar a trava por até 2 minutos. "
                                    "Se a sessão estiver ociosa, prepare a liberação antes de arquivar.",
                                    keyboard=assist_keys(self.version))
                    end = time.monotonic() + WATCH_SECONDS
                    while time.monotonic() < end and await asyncio.to_thread(still_locked, check):
                        if self.stop_short_watch or self.topic in self.forum.release_requests:
                            return
                        await asyncio.sleep(POLL_SECONDS)
                        self.validate()
                    if self.stop_short_watch or self.topic in self.forum.release_requests:
                        return
                    await self.guard()
                    await check_release(self.service, self.owner, view, check)
                await self.read()
            if self.stop_short_watch:
                return
            await self.pin()
            if self.view.method == "turn/start" and not self.service.outbox.pending(self.tid):
                await self.post("🟢 Conversa livre no PC. Confira o saldo no fixado antes de enviar.")
            elif self.view.availability == "busy":
                await self.post(await self.blocked(watching=True))
            else:
                await self.post(f"⚪ Envio indisponível. Confira /status e tente {command_ref('refresh')} após a conclusão da tarefa.")
        except DesktopError as exc:
            from core.conversation_release import LINKED, ACTIVE
            if str(exc) in (LINKED, instructions(ACTIVE)) and not self.stop_short_watch:
                return await self.post(str(exc) + "\n\n" + await self.blocked(watching=True))
            await self.post(f"🔒 Liberação interrompida\n\n{exc}\n\nNão arquive agora. Confira /status.")
        finally:
            self.watching = False

    async def click(self, context, query, message):
        confirmed = time.monotonic()
        data = query.data
        mid = message.message_id
        menu = getattr(self, "model_menu", None)
        if menu and menu[0] == mid and data.startswith("topic:" + menu[1] + ":"):
            self.model_menu = None
            self.clear()
            index = data.split(":")[-1]
            if index.isdigit() and int(index) < len(menu[3]) and time.monotonic()-menu[2] <= PAGE_TTL:
                await query.answer()
                from bot.prompt_panel import selector
                return await selector(context, self.owner, self, menu[3][int(index)][1])
            return await query.answer(f"Use {command_ref('model')} novamente.")
        pinned = mid == self.validate()["pin"]
        if pinned and data == "topic:watch":
            if self.watching:
                return await query.answer("Já estou acompanhando esta conversa.")
            if not can_release(self.service, self.view):
                await query.answer("Atualizando a disponibilidade…")
                await self.read()
                if self.view.availability == "busy":
                    return await self.post(await self.blocked())
                return await self.pin()
            await query.answer("Conferindo a trava do PC…")
            self.clear_confirmation()
            self.stop_short_watch = False
            self.watching = True
            track(context, self.watch_release())
            return
        if pinned and data == "topic:account":
            from bot.group_commands import account
            await query.answer()
            self.clear()
            return await account(self, context)
        if pinned and data in ("topic:open", "topic:status"):
            self.clear_confirmation()
            await query.answer()
            return await (self.status() if data == "topic:status" else self.show())
        if self.pending and self.pending[1] == mid:
            nonce, _, view, text, source, delivery, _ = self.pending
            self.clear()
            if data == f"topic:{nonce}:cancel":
                await query.answer("Envio cancelado.")
                await self.progress(mid, "🚫 Envio cancelado.")
                return
            original = message.reply_to_message
            action = "review" if view is None else "send"
            if (data == f"topic:{nonce}:{action}" and time.monotonic() - delivery.started <= PAGE_TTL
                    and original and original.message_id == source and original.chat_id == self.chat
                    and (self.destination is None or original.message_thread_id == self.destination) and original.from_user
                    and original.from_user.id == self.owner and original.text == text):
                await query.answer("Verificando a conversa…")
                if view is None:
                    return await self.draft(original, delivery)
                await self.read()
                if (view != self.view or view.preference != self.view.preference
                        or view.model_pair != self.view.model_pair or view.desktop_access != self.view.desktop_access
                        or self.service.outbox.pending(self.tid) or self.service.running):
                    await self.progress(mid, "🔄 Conversa alterada. Nada enviado. Revise a nova confirmação.")
                    return await self.draft(original, delivery)
                selected = await self.prioritize()
                if selected is not self:
                    await selected.progress(mid, "⚡ Conta alterada. Nada enviado. Confirme a nova conta.")
                    return await selected.confirm(text, source, changed=True, delivery=delivery)
                await self.progress(mid, "⏳ Verificando a conversa. Acompanhe em /status.")
                track(context, self.submit(view, text, mid, context, source=source, delivery=replace(delivery, confirmed=confirmed),
                                           protected=bool(getattr(message, "has_protected_content", False))))
                return
        if mid in self.navigation and isinstance(data, str):
            nonce, actions = self.navigation[mid]
            if data.startswith(f"topic:{nonce}:"):
                self.clear_confirmation()
                key = data.split(":")[-1]
                await query.answer()
                if key in actions:
                    return await self.show(*actions[key][1:])
                if key in ("status", "latest"):
                    return await (self.status() if key == "status" else self.show())
                return
        await query.answer(f"Botão expirado ou mensagem alterada. Use {command_ref('refresh')}.", show_alert=True)

    async def handle(self, context, message, query, command):
        started = time.monotonic()
        self.interaction += 1
        self.acknowledged = time.monotonic()
        self.outcome = None
        self.forum.indicators.touch(self.topic)
        if query and (query.data or "").startswith("topic:receipt:"):
            from bot.topic_receipt import click
            await self.restore()
            return await click(self, context, query, message.message_id)
        self.receipt_panel = None
        if query and (query.data or "").startswith("topic:acct:"):
            from bot.group_commands import account
            return await account(self, context, query)
        if not query and command == "/account":
            from bot.group_commands import account
            self.clear()
            return await account(self, context)
        await self.restore()
        if query:
            return await self.click(context, query, message)
        if command in ("/status", "/refresh", "/history"):
            self.clear_confirmation()
        else:
            self.clear()
        if command in ("/model", "/effort"):
            from bot.prompt_panel import selector
            await self.read()
            parts = message.text.split(maxsplit=1)
            return await selector(context, self.owner, self,
                                  effort=(parts[1] if len(parts) > 1 else "") if command == "/effort" else None)
        if command == "/usage":
            now = time.monotonic()
            if now < getattr(self, "usage_due", 0):
                return await self.post("⏳ Aguarde um minuto entre consultas de limites deste vínculo.")
            self.usage_due = now + 60
            limits = await selected_limits(self.service, self.owner, self.scope, self.view, self.service.route)
            details = limit_card(limits) if limits else "⚪ Limites indisponíveis. Confira a sessão no privado."
            await self.post(f"🔋 {self.service.route.title}\n\n{details}", limits=True)
            return await self.pin(limits.remaining if limits else (None, None))
        if command == "/status":
            return await self.status()
        if command in ("/refresh", "/history"):
            return await self.show()
        from bot.turn_report import Delivery
        delivery = Delivery(self.automatic_from or self.service.route.title, started)
        self.automatic_from = None
        await self.draft(message, delivery)
