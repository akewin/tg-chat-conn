"""Indicadores de fórum. O nome local nunca inclui o prefixo gerenciado pelo bot."""
import asyncio
import logging
import time

from telegram.error import BadRequest, RetryAfter
from telegram.ext import ApplicationHandlerStop, TypeHandler

from bot.selection import account_proof
from bot.topic_icons import Catalog, mode
from core import security
from core.conversation_lock import writer_in_use
from core.desktop_rpc import DesktopError
from core.desktop import check_visible
from core.telegram_settings import forums, preferences

logger = logging.getLogger(__name__)
INTERVAL = 5
EVENTS = {"approval": "🟠", "question": "🟡", "attention": "🟡", "blocked": "🟡",
          "failed": "🔴", "context": "🔴", "budget": "🔴", "usage": "🔴",
          "completed": "✅", "goal_done": "✅", "interrupted": "⚪"}


def execution(service, tid, tag, pending):
    running = service.running
    if not (running and pending and pending.state == "running" and not running[1].done()
            and running[0].thread_id == tid and running[0].client_id == pending.client_id
            and pending.owner == running[0].owner == tag):
        return None
    meter = service._executor.meter
    if (meter and meter.client == pending.client_id and meter.tid == tid
            and meter.progress and meter.progress.waiting):
        return "🟠"
    return "⚙️"


def desktop_event(monitor, tid, tag, since):
    if not monitor or time.monotonic() - monitor.observed > 20:
        return None
    turn, state, creator = monitor.turns.get(tid, (None, None, None))
    if not turn or creator not in (tag, None):
        return None
    waiting = monitor.waiting.get(tid)
    if state == "inProgress" and waiting and waiting[:2] == (tag, turn):
        return EVENTS.get(waiting[2])
    if creator != tag:
        return None
    for (thread, step, event), stamp in reversed(monitor.recent.items()):
        if (thread == tid and step == turn and stamp > since and event in EVENTS
                and event not in ("approval", "question") and time.monotonic() - stamp < 300):
            return EVENTS[event]
    return "⚙️" if state == "inProgress" else None


class TopicStatus:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.catalog = Catalog()
        self.clear()

    def clear(self):
        self.dirty = {}
        self.retry = {}
        self.usage = {}
        self.cursor = 0
        self.pause = 0

    def defer(self, exc):
        delay = exc.retry_after
        seconds = delay.total_seconds() if hasattr(delay, "total_seconds") else delay
        self.pause = time.monotonic() + max(INTERVAL, seconds)

    def touch(self, topic):
        self.dirty[topic] = True

    def limits(self, balances, stamp):
        for tag, values in balances.items():
            if stamp >= self.usage.get(tag, (0,))[0]:
                self.usage[tag] = stamp, values[:2]

    async def symbol(self, forum, topic, row, tag, monitor):
        if row.get("recovery"):
            return "⚪"
        tid = row["saved"]["thread_id"]
        session = forum.sessions.get(topic)
        if session and session.version != row["version"]:
            session = None
        pending = forum.desktop.outbox.pending(tid)
        if pending:
            return execution(forum.desktop, tid, tag, pending) or "⚪"
        event = desktop_event(monitor, tid, tag, session.acknowledged if session else 0)
        if event in ("🟠", "🟡", "⚙️"):
            return event
        stamp, balances = self.usage.get(tag, (0, ()))
        if monitor and monitor.measured.get(tag, 0) > stamp:
            stamp, balances = monitor.measured[tag], monitor.balances.get(tag, ())
        if time.monotonic() - stamp > 600:
            balances = ()
        if 0 in balances or event == "🔴":
            return "🔴"
        if event or (session and session.outcome):
            return event or session.outcome
        try:
            if await asyncio.to_thread(writer_in_use, tid):
                return "🔒"
        except (OSError, DesktopError):
            return "⚪"
        view = session and session.view
        if view and view.availability == "busy" and not view.writer_locked:
            return "🔒"
        if (view and view.availability == "available" and view.method
                and len(balances) == 2 and None not in balances):
            return "🟢"
        return "⚪"

    async def edit(self, forum, owner, group, topic, row, base, prefix, *, target_icon=None, session=None):
        """Uma única edição, omitindo nome e ícone quando não precisam mudar."""
        from bot.forum import title_hash
        from bot.topic_directory import seal
        number = str(topic)
        if (topic <= 1 or group.get("plain") or group.get("migration")
                or time.monotonic() < max(self.pause, self.retry.get(topic, 0))):
            return
        changes = {}
        if base and (session or prefix != row.get("indicator", "")):
            check_visible(base)
            name = f"{prefix} {base}" if prefix else base
            if len(name.encode("utf-16-le")) > 256:
                name, prefix = base, ""
            changes["name"] = name
        if target_icon is not None:
            changes["icon_custom_emoji_id"] = target_icon
        if not changes:
            return
        async with self.lock:
            security.policy.require()
            try:
                current = await forum.check(owner, group["key"])
            except RetryAfter as exc:
                self.defer(exc)
                return
            if (current.get("indicator_revision") != group.get("indicator_revision")
                    or current["topics"].get(number) != row or current.get("plain")):
                return
            # A preferência assinada também pode mudar pelo painel do Windows.
            prefs = preferences(forum.gate, owner, forum.scope)
            saved = forums(prefs).get(current["chat"])
            if (not saved or saved["key"] != group["key"] or saved.get("migration")
                    or saved.get("indicator_revision") != group.get("indicator_revision")
                    or prefs.get("auto_restore", True) and saved["topics"].get(number) != row):
                return
            if session:
                session.validate()
            elif prefix or target_icon not in (None, row.get("original_icon")):
                if not prefs.get("auto_restore", True) or row["saved"]["account"] not in routes(forum, owner):
                    return
            security.policy.require()
            if target_icon is not None and not row.get("icon_uncertain"):
                # Persistir a intenção antes da API. Uma queda pode ocultar uma edição já aplicada.
                row = dict(row, icon_uncertain=True)
                forum.save(owner, dict(current, topics={**current["topics"], number: row}))
            try:
                await forum.bot.edit_forum_topic(chat_id=current["chat"], message_thread_id=topic, **changes)
            except RetryAfter as exc:
                self.defer(exc)
                return
            except BadRequest as exc:
                if "not modified" not in str(exc).lower().replace("_", " "):
                    self.retry[topic] = time.monotonic() + 300
                    logger.warning("Telegram recusou a atualização do tópico.")
                    return
            except Exception as exc:
                self.retry[topic] = time.monotonic() + 30
                logger.warning("Atualização do tópico pendente (%s)", type(exc).__name__)
                return
            latest = forum.binding(owner, group["key"])
            live = latest["topics"].get(number)
            if not live or any(live.get(field) != row.get(field) for field in
                               ("version", "name_box", "original_icon", "applied_icon", "icon_uncertain")):
                return
            updated = dict(live)
            if session:
                updated.update(title_hash=title_hash(base), name_box=seal(base), from_codex=False)
            if "name" in changes:
                if prefix:
                    updated["indicator"] = prefix
                else:
                    updated.pop("indicator", None)
            if target_icon is not None:
                updated.pop("icon_uncertain", None)
                if target_icon == row["original_icon"]:
                    updated.pop("applied_icon", None)
                else:
                    updated["applied_icon"] = target_icon
            forum.save(owner, dict(latest, topics={**latest["topics"], number: updated}))
            if "name" in changes:
                forum.topic_names[topic] = base
            self.retry.pop(topic, None)

    async def step(self, forum, owner, monitor=None):
        security.policy.require()
        group = forum.load(owner)
        if not group or group.get("plain") or group.get("migration") or time.monotonic() < self.pause:
            return
        # Sem persistência do vínculo, o original não sobreviveria a um reinício.
        style = mode(group) if preferences(forum.gate, owner, forum.scope).get("auto_restore", True) else "off"
        enabled = style != "off"
        topics = {int(k): v for k, v in group["topics"].items()
                  if int(k) > 1 and (v.get("indicator") or "applied_icon" in v or v.get("icon_uncertain")
                                     or style == "title" and int(k) in forum.topic_names
                                     or style == "icon" and "original_icon" in v)}
        if not topics:
            return
        if style == "icon":
            try:
                await self.catalog.refresh(forum.bot)
            except RetryAfter as exc:
                self.defer(exc)
                return
        tags = routes(forum, owner) if enabled else {}
        if monitor and (monitor.binding != (owner, forum.scope) or monitor.service.project != forum.desktop.project):
            monitor = None
        running = forum.desktop.running
        active = {running[0].thread_id} if running and not running[1].done() else set()
        if monitor:
            active.update(monitor.waiting)
            active.update(tid for tid, (_, state, _) in monitor.turns.items() if state == "inProgress")
            active.update(tid for (tid, _, _), stamp in monitor.recent.items() if time.monotonic() - stamp < 20)
        first = [n for n, row in topics.items() if row["saved"]["thread_id"] in active]
        numbers = list(topics)
        offset = self.cursor % len(numbers)
        batch = (numbers[offset:] + numbers[:offset])[:8]
        self.cursor = offset + len(batch)
        priority = list(self.dirty)[:4]
        for topic in dict.fromkeys(first + priority + batch):
            self.dirty.pop(topic, None)
            release = forum.release_requests.get(topic)
            if release and release.request.expires > time.monotonic():
                continue
            row = topics.get(topic)
            if not row or time.monotonic() < self.retry.get(topic, 0):
                continue
            tag = tags.get(row["saved"]["account"])
            base = forum.topic_names.get(topic)
            active_style = style if tag else "off"
            if (active_style == "icon" and not self.catalog.restorable(row)
                    and not row.get("indicator")):
                continue
            symbol = await self.symbol(forum, topic, row, tag, monitor) if enabled and tag else ""
            if row.get("synced_closed") and enabled and tag:
                symbol = "📦"
            prefix = symbol if active_style == "title" else ""
            if prefix and base and len((prefix + " " + base).encode("utf-16-le")) > 256:
                prefix = ""
            target = self.catalog.target(row, active_style, symbol)
            if target is not None or (base and row.get("indicator", "") != prefix):
                await self.edit(forum, owner, group, topic, row, base, prefix, target_icon=target)
                return


def routes(forum, owner):
    return {account_proof(forum.desktop, owner, forum.scope, route): route.tag
            for route in forum.desktop.routes(owner) if route.granted}


class IndicatorTick:
    pass


def schedule_indicators(app, root):
    index = 0

    async def handle(item, context):
        nonlocal index
        try:
            security.policy.require()
            owner = root.gate.paired_user_id()
            if owner:
                root.load(owner)
                saved = forums(preferences(root.gate, owner, root.scope))
                groups = [g for g in saved.values() if not g.get("plain") and not g.get("migration")]
                if groups:
                    target = root.target(owner, groups[index % len(groups)]["chat"])
                    index += 1
                    await target.indicators.step(target, owner, app.bot_data.get("alerts"))
        except Exception as exc:
            logger.debug("Atualização de indicadores adiada (%s)", type(exc).__name__)
        finally:
            if app.running:
                asyncio.get_running_loop().call_later(INTERVAL, app.update_queue.put_nowait, IndicatorTick())
        raise ApplicationHandlerStop

    app.add_handler(TypeHandler(IndicatorTick, handle), group=-3)
    app.update_queue.put_nowait(IndicatorTick())
