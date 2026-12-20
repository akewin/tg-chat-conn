"""Supergrupo sintético, sem rede, diálogos do Windows ou mensagens reais."""

import asyncio
import time
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from telegram.error import NetworkError
from telegram.ext import ApplicationHandlerStop

import test_desktop_menu as menu
from bot.desktop import build_desktop_application
from bot.forum import Forum, inspect_group, title_forum
from bot.selection import remember
from core.desktop_rpc import DesktopError
from core.telegram_settings import preferences


class PersonalForum(unittest.IsolatedAsyncioTestCase):
    channel = menu.TelegramMenu.channel
    prepare = menu.TelegramMenu.prepare
    command = menu.TelegramMenu.command
    click = menu.TelegramMenu.click
    keys = staticmethod(menu.TelegramMenu.keys)
    enter = menu.TelegramMenu.enter

    async def asyncSetUp(self):
        await menu.TelegramMenu.asyncSetUp(self)
        self.bot.id = 900
        self.bot.username = "synthetic_bot"
        self.info = NS(id=-100222, title="Trabalho", type="supergroup", is_forum=True, username=None,
                       active_usernames=(), linked_chat_id=None, location=None)
        self.bot.get_chat.return_value = self.info
        self.bot.get_chat_member_count.return_value = 2
        self.bot.get_chat_member.side_effect = lambda chat, uid: NS(
            user=NS(id=uid), status="creator" if uid == 42 else "administrator",
            can_manage_topics=True, can_pin_messages=True)
        self.bot.create_forum_topic.return_value = NS(message_thread_id=12)
        self.bot.get_forum_topic_icon_stickers.return_value = [
            NS(emoji=e, custom_emoji_id=str(i), is_animated=True, is_video=False)
            for i, e in enumerate(("💬", "⚡️", "❓", "✍️", "💻", "❗️", "✅", "🔎", "☕️"), 1)]
        self.pc = self.enterContext(patch("bot.forum.confirm_at_pc", return_value=True))
        self.forum = self.data["forum"] = Forum(self.bot, self.service)
        self.sent = {}

        async def send(**options):
            mid = len(self.sent) + 200
            self.sent[mid] = options
            return NS(message_id=mid, chat_id=options["chat_id"], message_thread_id=options.get("message_thread_id"))

        self.bot.send_message.side_effect = send
        self.addAsyncCleanup(self.drain)

    async def drain(self):
        tasks = list(self.data.get("reply_tasks", ()))
        if tasks:
            await asyncio.gather(*tasks)

    def incoming(self, text, *, topic=12, uid=42, chat=-100222, query=None):
        msg = NS(chat_id=chat, message_id=111, message_thread_id=topic, is_topic_message=bool(topic),
                 text=text, date=datetime.now(timezone.utc), sender_chat=None, from_user=NS(id=uid),
                 forward_origin=None, is_automatic_forward=False, via_bot=None, left_chat_member=None,
                 new_chat_members=())
        return NS(effective_chat=NS(id=chat, type="supergroup"), effective_user=NS(id=uid, is_bot=False),
                  message=None if query else msg, callback_query=query, effective_message=msg,
                  chat_member=None, my_chat_member=None)

    async def dispatch_group(self, update):
        with self.assertRaises(ApplicationHandlerStop):
            await self.forum.intercept(update, self.ctx)

    async def group(self, text, **kwargs):
        update = self.incoming(text, **kwargs)
        await self.dispatch_group(update)
        return update.effective_message

    async def callback(self, mid, data, original=None, **kwargs):
        query = NS(data=data, answer=AsyncMock())
        update = self.incoming("", query=query, **kwargs)
        msg = query.message = update.effective_message
        msg.message_id, msg.from_user, msg.reply_to_message = mid, NS(id=900), original
        await self.dispatch_group(update)
        return query

    async def admin(self, page=None):
        page = page or await self.command("/topicos")
        return await self.click(self.keys(page)["⚙️ Administrar grupo"])

    async def new_topic(self, page=None):
        page = page or await self.command("/topicos")
        return await self.click(self.keys(page)["➕ Novo tópico"])

    async def group_settings(self, page=None, section="🛡 Segurança do grupo"):
        return await self.click(self.keys(await self.admin(page))[section])

    async def authorize(self):
        await self.group("/vincular@synthetic_bot", topic=None)
        page = await self.command("/topicos")
        await self.click(self.keys(page)["🔐 Autorizar no PC"])
        self.assertIsNotNone(self.forum.group)
        self.pc.assert_called_once()

    async def create(self):
        await self.authorize()
        await self.enter()
        page = await self.command("/topicos")
        preview = await self.click(self.keys(await self.new_topic(page))["➕ Criar tópico da conversa"])
        self.bot.create_forum_topic.assert_not_called()
        confirm = self.keys(preview)["Criar tópico"]
        result = await self.click(confirm)
        self.assertIn("vinculado", result.args[0])
        await self.click(confirm)
        self.bot.create_forum_topic.assert_awaited_once_with(chat_id=-100222, name="Original")
        return self.forum.sessions[12]

    async def indicator_mode(self, choice):
        from bot.topic_icons import MODES, mode
        page = await self.group_settings(section="🎨 Status · " + MODES[mode(self.forum.group)])
        return await self.click(self.keys(page)[MODES[choice]])

    async def icon_batch(self, count):
        await self.create()
        group = self.forum.group
        row = dict(group["topics"]["12"])
        row.pop("original_icon")
        topics = {str(i): dict(row, version=str(i), saved=dict(row["saved"], thread_id=f"test-{i}"))
                  for i in range(100, 100 + count)}
        topics["12"] = dict(group["topics"]["12"], original_icon="999")
        self.forum.save(42, dict(group, topics=topics))
        self.forum.topic_names.update({int(k): f"Chat {k}" for k in topics})
        page = await self.group_settings(section="🎨 Status · Ícone oficial")
        return await self.click(self.keys(page)["🎨 Configurar ícones em lote"])

    async def test_icon_batch_cross_page_exceptions_and_gradual_updates(self):
        page = await self.icon_batch(104)
        self.assertIn("Selecionados · 104 de 104", page.args[0])
        page = await self.click(self.keys(page)["🛡 Selecionar exceções"])
        self.assertIn("Página 1 de 13", page.args[0])
        page = await self.click(self.keys(page)["✅ 1. Chat 100"])
        page = await self.click(self.keys(page)["➡️ Próximos"])
        page = await self.click(self.keys(page)["✅ 9. Chat 108"])
        page = await self.click(self.keys(page)["⬅️ Anteriores"])
        self.assertIn("🛡 1. Chat 100", self.keys(page))
        page = await self.click(self.keys(page)["📋 Revisar seleção"])
        self.assertIn("Exceções · 2", page.args[0])
        self.assertNotIn("original_icon", self.forum.group["topics"]["101"])
        await self.click(self.keys(page)["✅ Confirmar balão padrão · 102"])
        rows = preferences(self.gate, 42, self.scope)["forum"]["topics"]
        self.assertEqual(sum(r.get("original_icon") == "" for r in rows.values()), 102)
        self.assertEqual(rows["12"]["original_icon"], "999")
        for n in ("100", "108"):
            self.assertNotIn("original_icon", rows[n])
        self.bot.edit_forum_topic.assert_not_called()
        with patch("bot.topic_status.writer_in_use", return_value=False):
            await self.forum.indicators.step(self.forum, 42)
            self.assertEqual(self.bot.edit_forum_topic.await_count, 1)
            await self.forum.indicators.step(self.forum, 42)
            self.assertEqual(self.bot.edit_forum_topic.await_count, 2)
        for call in self.bot.edit_forum_topic.await_args_list:
            self.assertNotIn(call.kwargs["message_thread_id"], (12, 100, 108))

    async def test_icon_batch_cancel_all_and_stale_original(self):
        page = await self.icon_batch(1)
        page = await self.click(self.keys(page)["🛡 Selecionar exceções"])
        page = await self.click(self.keys(page)["✅ 1. Chat 100"])
        page = await self.click(self.keys(page)["📋 Revisar seleção"])
        self.assertFalse(any("Confirmar" in k for k in self.keys(page)))
        page = await self.click(self.keys(page)["❌ Cancelar"])
        self.assertNotIn("original_icon", self.forum.group["topics"]["100"])
        page = await self.click(self.keys(page)["🎨 Configurar ícones em lote"])
        self.forum.remember_icon(42, 100, NS(icon_custom_emoji_id="999"))
        with self.assertRaises(DesktopError):
            await self.click(self.keys(page)["✅ Confirmar balão padrão · 1"])
        self.assertEqual(self.forum.group["topics"]["100"]["original_icon"], "999")
        self.bot.edit_forum_topic.assert_not_called()

    async def test_icon_batch_rejects_new_member_before_confirmation(self):
        page = await self.icon_batch(2)
        self.bot.get_chat_member_count.return_value = 3
        with self.assertRaises(DesktopError):
            await self.click(self.keys(page)["✅ Confirmar balão padrão · 2"])
        self.bot.edit_forum_topic.assert_not_called()
        self.assertIsNone(self.forum.group)

    async def test_icon_catalog_prefers_animated_and_normalizes_variation_selectors(self):
        from bot.topic_icons import Catalog
        catalog = Catalog()
        catalog.load([NS(emoji="⚡", custom_emoji_id="10", is_animated=False, is_video=False),
                      NS(emoji="⚡️", custom_emoji_id="20", is_animated=True, is_video=False),
                      NS(emoji="💻", custom_emoji_id="21", is_animated=False, is_video=False)])
        self.assertEqual(catalog.selected, {"⚙️": ("⚡", "20"), "🔒": ("💻", "21")})
        self.assertIsNone(catalog.target({}, "icon", "⚙️"))
        self.assertIsNone(catalog.target({"original_icon": "999"}, "icon", "⚙️"))
        self.assertIsNone(catalog.target({"original_icon": ""}, "icon", "🟠"))
        self.assertEqual(catalog.target({"original_icon": "10"}, "icon", "⚙️"), "20")

    async def test_icon_default_deduplicates_and_restores_balloon_after_restart(self):
        from bot.topic_icons import mode
        topic = await self.create()
        await topic.pin((56, 20))
        self.assertEqual(mode(self.forum.group), "icon")
        with patch("bot.topic_status.writer_in_use", return_value=False):
            await self.forum.indicators.step(self.forum, 42)
            await self.forum.indicators.step(self.forum, 42)
        self.bot.edit_forum_topic.assert_awaited_once_with(chat_id=self.info.id, message_thread_id=12,
                                                          icon_custom_emoji_id="1")
        self.bot.get_forum_topic_icon_stickers.assert_awaited_once()
        self.forum = self.data["forum"] = Forum(self.bot, self.service)
        self.forum.load(42)
        await self.indicator_mode("off")
        await self.forum.indicators.step(self.forum, 42)
        self.bot.edit_forum_topic.assert_awaited_with(chat_id=self.info.id, message_thread_id=12,
                                                     icon_custom_emoji_id="")
        self.assertNotIn("applied_icon", self.forum.group["topics"]["12"])
        self.assertEqual(self.forum.group["topics"]["12"]["original_icon"], "")

    async def test_icon_native_title_native_atomic_and_custom_restore(self):
        self.bot.create_forum_topic.return_value.icon_custom_emoji_id = "9"
        await self.create()
        with patch("bot.topic_status.writer_in_use", return_value=True):
            await self.forum.indicators.step(self.forum, 42)
            self.assertEqual(self.bot.edit_forum_topic.await_args.kwargs["icon_custom_emoji_id"], "5")
            await self.indicator_mode("title")
            await self.forum.indicators.step(self.forum, 42)
            self.bot.edit_forum_topic.assert_awaited_with(chat_id=self.info.id, message_thread_id=12,
                                                         name="🔒 Original", icon_custom_emoji_id="9")
            page = await self.indicator_mode("icon")
            self.assertIn("⚡  Executando", page.args[0])
            await self.forum.indicators.step(self.forum, 42)
            self.bot.edit_forum_topic.assert_awaited_with(chat_id=self.info.id, message_thread_id=12,
                                                         name="Original", icon_custom_emoji_id="5")
            self.assertEqual(self.bot.edit_forum_topic.await_count, 3)
            await self.indicator_mode("off")
            await self.forum.indicators.step(self.forum, 42)
            self.bot.edit_forum_topic.assert_awaited_with(chat_id=self.info.id, message_thread_id=12,
                                                         icon_custom_emoji_id="9")

    async def test_icon_preserves_external_changes_and_out_of_catalog_emoji(self):
        await self.create()
        await self.forum.indicators.step(self.forum, 42)
        self.bot.edit_forum_topic.reset_mock()
        for uid in (900, 43, 42):
            event = self.incoming(None, uid=uid)
            event.message.forum_topic_edited = NS(icon_custom_emoji_id="999")
            await self.dispatch_group(event)
            original = self.forum.group["topics"]["12"]["original_icon"]
            self.assertEqual(original, "999" if uid == 42 else "")
        await self.forum.indicators.step(self.forum, 42)
        self.bot.edit_forum_topic.assert_not_called()
        event = self.incoming(None)
        event.message.forum_topic_edited = NS(name="📁 Meu título", icon_custom_emoji_id="9")
        await self.dispatch_group(event)
        with patch("bot.topic_status.writer_in_use", return_value=True):
            await self.forum.indicators.step(self.forum, 42)
        self.assertEqual(self.forum.topic_name(12), "📁 Meu título")
        self.assertNotIn("name", self.bot.edit_forum_topic.await_args.kwargs)
        await self.indicator_mode("off")
        await self.forum.indicators.step(self.forum, 42)
        self.assertEqual(self.bot.edit_forum_topic.await_args.kwargs["icon_custom_emoji_id"], "9")

    async def test_icon_uncertain_failure_recovered_without_catalog(self):
        await self.create()
        self.bot.edit_forum_topic.side_effect = NetworkError("offline")
        await self.forum.indicators.step(self.forum, 42)
        self.assertTrue(self.forum.group["topics"]["12"]["icon_uncertain"])
        self.bot.edit_forum_topic.side_effect = None
        self.forum = self.data["forum"] = Forum(self.bot, self.service)
        self.forum.load(42)
        self.bot.get_forum_topic_icon_stickers.side_effect = NetworkError("offline")
        await self.indicator_mode("off")
        await self.forum.indicators.step(self.forum, 42)
        self.bot.edit_forum_topic.assert_awaited_with(chat_id=self.info.id, message_thread_id=12,
                                                     icon_custom_emoji_id="")
        self.assertNotIn("icon_uncertain", self.forum.group["topics"]["12"])

    async def test_icon_legacy_unknown_waits_for_explicit_confirmation(self):
        await self.create()
        group = self.forum.group
        row = dict(group["topics"]["12"])
        del row["original_icon"]
        self.forum.save(42, dict(group, topics={"12": row}))
        await self.forum.indicators.step(self.forum, 42)
        self.bot.edit_forum_topic.assert_not_called()
        page = await self.command("/topicos")
        choices = await self.click(self.keys(page)["🛠 Gerenciar vínculos"])
        action = next(v for k, v in self.keys(choices).items() if k.startswith("💬 Original · "))
        page = await self.click(action)
        preview = await self.click(self.keys(page)["🎨 Registrar balão padrão"])
        self.assertNotIn("original_icon", self.forum.group["topics"]["12"])
        await self.click(self.keys(preview)["✅ Sim, usa o balão padrão"])
        self.assertEqual(self.forum.group["topics"]["12"]["original_icon"], "")
        await self.forum.indicators.step(self.forum, 42)
        self.bot.edit_forum_topic.assert_awaited_once()

    async def test_icon_pauses_without_persistence_and_restores_last_change(self):
        from core.telegram_settings import save_selection
        await self.create()
        await self.forum.indicators.step(self.forum, 42)
        self.bot.edit_forum_topic.assert_awaited_once()
        save_selection(self.gate, 42, self.scope, None, enabled=False)
        self.forum.pause_sync()
        await self.forum.indicators.step(self.forum, 42)
        self.bot.edit_forum_topic.assert_awaited_with(chat_id=self.info.id, message_thread_id=12,
                                                     icon_custom_emoji_id="")
        await self.forum.indicators.step(self.forum, 42)
        self.assertEqual(self.bot.edit_forum_topic.await_count, 2)
        self.assertFalse(preferences(self.gate, 42, self.scope)["forum"]["topics"])

    async def test_icon_old_mode_confirmation_rejected_after_switch(self):
        await self.create()
        key = self.forum.group["key"]
        await self.indicator_mode("off")
        with self.assertRaises(DesktopError):
            await self.forum.menu(self.update, self.ctx, "topics_indicators", key, None, "title")
        self.assertEqual(self.forum.group["indicator_mode"], "off")

    async def test_icon_catalog_failure_and_unauthorized_group_do_not_write(self):
        await self.create()
        self.bot.get_forum_topic_icon_stickers.side_effect = NetworkError("offline")
        await self.forum.indicators.step(self.forum, 42)
        await self.forum.indicators.step(self.forum, 42)
        self.bot.get_forum_topic_icon_stickers.assert_awaited_once()
        self.bot.edit_forum_topic.assert_not_called()
        self.forum.indicators.catalog.until = 0
        self.bot.get_forum_topic_icon_stickers.side_effect = None
        self.bot.get_chat_member_count.return_value = 3
        with self.assertRaises(DesktopError):
            await self.forum.indicators.step(self.forum, 42)
        self.bot.edit_forum_topic.assert_not_called()

    async def test_status_names_follow_lock_quota_and_finish_without_duplicate_edits(self):
        topic = await self.create()
        await self.indicator_mode("title")
        indicators = self.forum.indicators
        await topic.pin((90, 60))
        with patch("bot.topic_status.writer_in_use", return_value=False) as writer:
            await indicators.step(self.forum, 42)
            self.bot.edit_forum_topic.assert_awaited_once_with(
                chat_id=self.info.id, message_thread_id=12, name="🟢 Original")
            await indicators.step(self.forum, 42)
            self.assertEqual(self.bot.edit_forum_topic.await_count, 1)
            writer.return_value = True
            await indicators.step(self.forum, 42)
            self.assertEqual(self.bot.edit_forum_topic.await_args.kwargs["name"], "🔒 Original")
            writer.return_value = False
            await topic.pin((50, 0))
            await indicators.step(self.forum, 42)
            self.assertEqual(self.bot.edit_forum_topic.await_args.kwargs["name"], "🔴 Original")
            await topic.pin((50, 70))
            topic.outcome = "✅"
            await indicators.step(self.forum, 42)
            self.assertEqual(self.bot.edit_forum_topic.await_args.kwargs["name"], "✅ Original")
            await self.group("/status")
            self.assertIsNone(topic.outcome)
        self.assertEqual(self.forum.topic_name(12), "Original")

    async def test_status_opt_out_restores_manual_name_and_survives_restart(self):
        import os
        if os.name != "nt":
            self.skipTest("DPAPI do Windows")
        topic = await self.create()
        await self.indicator_mode("title")
        update = self.incoming(None)
        update.message.forum_topic_edited = NS(name="✅ Minha  equipe")
        await self.dispatch_group(update)
        await topic.pin((50, 70))
        with patch("bot.topic_status.writer_in_use", return_value=False):
            await self.forum.indicators.step(self.forum, 42)
        self.assertEqual(self.bot.edit_forum_topic.await_args.kwargs["name"], "🟢 ✅ Minha  equipe")
        self.assertNotIn("Minha", str(preferences(self.gate, 42, self.scope)))
        self.forum = self.data["forum"] = Forum(self.bot, self.service)
        self.forum.load(42)
        page = await self.indicator_mode("off")
        self.assertIn("Emoji no título", self.keys(page))
        await self.forum.indicators.step(self.forum, 42)
        self.assertEqual(self.bot.edit_forum_topic.await_args.kwargs["name"], "✅ Minha  equipe")
        self.assertNotIn("indicator", self.forum.group["topics"]["12"])
        self.forum = self.data["forum"] = Forum(self.bot, self.service)
        await self.forum.indicators.step(self.forum, 42)
        self.assertEqual(self.bot.edit_forum_topic.await_count, 2)
        self.assertFalse(self.forum.group["indicators"])
        await self.indicator_mode("title")
        self.assertTrue(self.forum.group["indicators"])

    async def test_status_does_not_edit_unknown_long_migrating_or_insecure_topics(self):
        await self.create()
        await self.indicator_mode("title")
        indicators = self.forum.indicators
        self.forum.topic_names.clear()
        await indicators.step(self.forum, 42)
        self.forum.remember_name(42, 12, "A" * 128, edited=True)
        await indicators.step(self.forum, 42)
        self.forum.remember_name(42, 12, "B", edited=True)
        saved = self.forum.group
        self.forum.save(42, dict(saved, migration={"chat": self.info.id}))
        await indicators.step(self.forum, 42)
        self.forum.save(42, saved)
        with patch("bot.topic_status.security.policy.require", side_effect=DesktopError("locked")):
            with self.assertRaises(DesktopError):
                await indicators.step(self.forum, 42)
        self.bot.get_chat_member_count.return_value = 3
        with self.assertRaises(DesktopError):
            await indicators.step(self.forum, 42)
        self.bot.edit_forum_topic.assert_not_called()
        self.assertIsNone(self.forum.group)

    async def test_status_rechecks_binding_and_honours_rate_limit(self):
        from telegram.error import RetryAfter
        await self.create()
        indicators = self.forum.indicators
        self.bot.edit_forum_topic.side_effect = RetryAfter(30)
        with patch("bot.topic_status.writer_in_use", return_value=True):
            await indicators.step(self.forum, 42)
            await indicators.step(self.forum, 42)
            self.assertEqual(self.bot.edit_forum_topic.await_count, 1)
            self.assertNotIn("indicator", self.forum.group["topics"]["12"])
            indicators.pause = 0
            previous = self.forum.check

            async def change(owner, key):
                group = await previous(owner, key)
                self.forum.save(owner, dict(group, topics={}))
                return self.forum.group

            with patch.object(self.forum, "check", change):
                await indicators.step(self.forum, 42)
            self.assertEqual(self.bot.edit_forum_topic.await_count, 1)

    async def test_status_execution_and_desktop_events_are_scoped(self):
        from bot.topic_status import desktop_event, execution
        topic = await self.create()
        tid, tag = topic.tid, topic.service.route.tag
        receipt = NS(thread_id=tid, owner=tag, client_id="a", state="running")
        executor = NS(meter=NS(tid=tid, client="a", progress=NS(waiting="")))
        service = NS(_executor=executor, running=(receipt, NS(done=lambda: False)))
        self.assertIsNone(execution(service, "other", tag, receipt))
        self.assertIsNone(execution(service, tid, "other", receipt))
        self.assertEqual(execution(service, tid, tag, receipt), "⚙️")
        executor.meter.progress.waiting = "Aguardando aprovação"
        self.assertEqual(execution(service, tid, tag, receipt), "🟠")
        now = time.monotonic()
        monitor = NS(observed=now, turns={tid: ("t", "inProgress", tag)},
                     waiting={tid: (tag, "t", "question")}, recent={})
        self.assertEqual(desktop_event(monitor, tid, tag, 0), "🟡")
        self.assertIsNone(desktop_event(monitor, tid, "other", 0))
        monitor.waiting.clear()
        monitor.turns[tid] = ("t", "completed", tag)
        monitor.recent[tid, "t", "completed"] = now
        self.assertEqual(desktop_event(monitor, tid, tag, 0), "✅")
        self.assertIsNone(desktop_event(monitor, tid, tag, now + 1))

    async def test_status_tick_is_serialized_and_disabled_per_group(self):
        from bot.topic_status import schedule_indicators
        from core.telegram_settings import save_forum
        await self.create()
        other = dict(self.forum.group, chat=-100999, key="another", indicators=False)
        save_forum(self.gate, 42, self.scope, other)
        handlers = []
        app = NS(running=False, update_queue=asyncio.Queue(), bot_data={},
                 add_handler=lambda handler, group: handlers.append(handler))
        schedule_indicators(app, self.forum)
        tick = await app.update_queue.get()
        with patch("bot.topic_status.writer_in_use", return_value=True):
            for _ in range(2):
                with self.assertRaises(ApplicationHandlerStop):
                    await handlers[0].callback(tick, self.ctx)
        self.bot.edit_forum_topic.assert_awaited_once_with(
            chat_id=self.info.id, message_thread_id=12, icon_custom_emoji_id="5")
        self.assertFalse(self.forum.children[-100999].group["indicators"])

    async def test_status_does_not_cancel_release_or_replace_original_user_emoji(self):
        await self.create()
        await self.indicator_mode("title")
        self.forum.remember_name(42, 12, "🟢 Projeto", edited=True)
        self.forum.release_requests[12] = NS(request=NS(expires=time.monotonic()+90))
        await self.forum.indicators.step(self.forum, 42)
        self.bot.edit_forum_topic.assert_not_called()
        self.forum.release_requests.clear()
        with patch("bot.topic_status.writer_in_use", return_value=True):
            await self.forum.indicators.step(self.forum, 42)
        self.assertEqual(self.bot.edit_forum_topic.await_args.kwargs["name"], "🔒 🟢 Projeto")
        self.forum.remember_name(42, 12, "🔒 🟢 Meu projeto", edited=True)
        await self.indicator_mode("off")
        await self.forum.indicators.step(self.forum, 42)
        self.assertEqual(self.bot.edit_forum_topic.await_args.kwargs["name"], "🟢 Meu projeto")

    async def desktop_button(self):
        await self.group("/modo")
        mid = max(self.sent)
        return mid, self.sent[mid]["reply_markup"].inline_keyboard[0][0].callback_data

    async def test_desktop_mode_confirmation_scoped_restart_and_revert(self):
        from bot.release_watch import matches
        from bot.topic_recovery import digest
        topic = await self.create()
        self.assertIsNone(topic.service.desktop_mode)
        await self.group("/acompanhar")
        mode = dict(session="a"*64, fork=digest(""))
        with (patch("bot.topic_mode.probe", return_value=(mode, "Teste")),
              patch("bot.topic_mode.writer_in_use", return_value=True)):
            mid, button = await self.desktop_button()
            await self.callback(mid, button, uid=123)
            await self.callback(mid, button, topic=21)
            self.assertNotIn("desktop_mode", topic.validate())
            await self.callback(mid, button)
            group = self.forum.group
            row = group["topics"]["12"]
            self.assertEqual(row["desktop_mode"], mode)
            self.assertNotEqual(topic.version, row["version"])
            self.assertTrue(matches(group, next(iter(self.watches().values()))))
            with self.assertRaises(DesktopError):
                topic.validate()
            with self.assertRaises(DesktopError):
                self.forum.set_priority(42, topic.key, 12, row["version"], True)
            stale = await self.callback(mid, button)
            self.assertIn("venceu", stale.answer.await_args.args[0])
            self.forum = Forum(self.bot, self.service)
            current = self.forum.session(42, self.forum.load(42), 12)
            self.assertEqual(current.service.desktop_mode, mode)
            self.assertIsNone(self.service.desktop_mode)
            await self.group("/account")
            self.assertIn("Conta fixa", self.sent[max(self.sent)]["text"])
            await self.callback(*await self.desktop_button())
            self.assertNotIn("desktop_mode", self.forum.group["topics"]["12"])
            self.assertTrue(matches(self.forum.group, next(iter(self.watches().values()))))
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()

    async def test_desktop_mode_rejects_changed_login_and_busy_outbox(self):
        topic = await self.create()
        first = dict(session="a"*64, fork="b"*64)
        second = dict(first, session="c"*64)
        with patch("bot.topic_mode.probe", side_effect=[(first, "A"), (second, "A")]):
            await self.callback(*await self.desktop_button())
        self.assertNotIn("desktop_mode", topic.validate())
        with patch("bot.topic_mode.probe", return_value=(first, "A")):
            mid, button = await self.desktop_button()
            receipt = self.service.outbox.reserve(topic.tid, topic.service.route.tag)
            await self.callback(mid, button)
            self.assertEqual(self.service.outbox.pending(topic.tid), receipt)
        self.assertNotIn("desktop_mode", topic.validate())
        self.b.start_turn.assert_not_called()

    async def test_desktop_mode_rejects_expired_security_session(self):
        from core import security
        topic = await self.create()
        mode = dict(session="a"*64, fork="b"*64)
        with patch("bot.topic_mode.probe", return_value=(mode, "A")):
            mid, button = await self.desktop_button()
            with patch.object(security.policy, "expired", return_value=True):
                await self.callback(mid, button)
        self.assertNotIn("desktop_mode", topic.validate())
        self.b.start_turn.assert_not_called()

    async def test_desktop_mode_checks_real_binding_against_local_reader(self):
        from contextlib import asynccontextmanager
        from bot.topic_mode import probe
        from bot.topic_recovery import digest

        @asynccontextmanager
        async def local(*, allow_input):
            self.assertFalse(allow_input)
            yield self.b

        topic = await self.create()
        self.service.connector = local
        row = topic.validate()
        mode, name = await probe(self.forum, 42, row)
        self.assertEqual(mode, dict(session=topic.service.session, fork=digest("")))
        self.assertEqual(name, topic.service.route.title)
        with patch.dict(self.b.thread, sessionId="other"), self.assertRaises(DesktopError):
            await probe(self.forum, 42, row)
        with patch.object(self.b, "space", "wrong"), self.assertRaises(DesktopError):
            await probe(self.forum, 42, row)
        self.b.start_turn.assert_not_called()

    async def test_desktop_mode_headless_draft_confirms_only_on_native_channel(self):
        from contextlib import asynccontextmanager
        await self.create()

        @asynccontextmanager
        async def local(*, allow_input):
            self.assertFalse(allow_input)
            yield self.b

        @asynccontextmanager
        async def native(tid, channel=None, *, project):
            self.assertEqual((tid, project), ("original", self.service.project))
            self.b.native_tid = tid
            self.b.isolated, self.b.integrated = False, True
            yield self.b

        self.service.connector = local
        self.b._request = AsyncMock(return_value={"data": [], "nextCursor": None})
        with (patch("core.account_desktop.native_connection", native),
              patch("core.account_desktop.history_stamp", return_value=("stable",)),
              patch("core.conversation_routes.confirm_at_pc", side_effect=AssertionError("GUI")),
              patch("bot.topic_mode.writer_in_use", return_value=True)):
            await self.callback(*await self.desktop_button())
            self.assertIn("desktop_mode", self.forum.group["topics"]["12"])
            self.writer.return_value = True
            busy = await self.group("busy")
            topic = self.forum.sessions[12]
            nonce, mid, view, *_ = topic.pending
            self.assertIsNone(view)
            self.assertNotIn("✅ Enviar",
                             [b.text for row in self.sent[mid]["reply_markup"].inline_keyboard for b in row])
            await self.callback(mid, f"topic:{nonce}:send", busy)
            self.b.start_turn.assert_not_called()
            self.assertFalse(self.service.outbox.busy())
            self.writer.return_value = False
            msg = await self.group("texto original")
            nonce, mid, *_ = topic.pending
            self.assertIn("Integrado ao Desktop", self.sent[mid]["text"])
            self.b.start_turn.assert_not_called()
            await self.callback(mid, f"topic:{nonce}:send", msg)
            await self.drain()
            self.b.start_turn.assert_awaited_once()
            self.assertEqual(self.b.start_turn.await_args.args[-1], "texto original")
            self.b._request.assert_awaited_once_with("mcpServerStatus/list", {})

    async def test_model_in_topic(self):
        self.b.models = AsyncMock(return_value={"data":[dict(model="example", supportedReasoningEfforts=[
            dict(reasoningEffort="low")])]})
        topic = await self.create()
        await self.group("/model")
        for index in range(2):
            mid = list(self.sent)[-1]
            await self.callback(mid, self.sent[mid]["reply_markup"].inline_keyboard[0][0].callback_data)
        self.assertEqual(topic.view.preference, ("example", "low", "fixed"))
        self.b.models.return_value["data"][0]["supportedReasoningEfforts"].append(dict(reasoningEffort="max"))
        await self.group("/esforco max 1x")
        self.assertEqual(topic.view.preference, ("example", "max", "once"))
        await self.group("/effort")
        mid = list(self.sent)[-1]
        await self.callback(mid, self.sent[mid]["reply_markup"].inline_keyboard[0][0].callback_data)
        self.assertEqual(topic.view.preference, ("example", "low", "fixed"))
        self.b.start_turn.assert_not_called()

    async def test_topic_pin_watch_rechecks_original_without_sending(self):
        topic = await self.create()
        mid = topic.validate()["pin"]
        self.writer.return_value = True
        await self.group("/refresh")
        call = self.bot.edit_message_text.await_args
        self.assertIn("🟢🔒", call.kwargs["text"])
        self.assertEqual(self.keys(call), {"🔓 Liberar": "topic:watch"})
        async def inspect(service, owner, view, previous=None):
            self.assertEqual(view.thread_id, topic.tid)
            self.writer.return_value = False
            return NS(locked=previous is None)
        with patch("core.conversation_release.check_release", side_effect=inspect) as verify, \
                patch("core.conversation_release.still_locked", return_value=False):
            await self.callback(mid+99, "topic:watch")
            verify.assert_not_called()
            await self.callback(mid, "topic:watch")
            await self.drain()
            self.assertEqual(verify.await_count, 2)
        self.assertFalse(topic.watching)
        self.assertNotIn("🔒", self.bot.edit_message_text.await_args.kwargs["text"])
        self.assertIn("Conversa livre", list(self.sent.values())[-1]["text"])
        self.b.start_turn.assert_not_called()

    async def test_release_from_topic_revalidates_binding_and_restores_once(self):
        topic = await self.create()
        self.writer.return_value = True
        check = NS(locked=True, name="Original", view=topic.view)
        request = NS(check=check, expires=time.monotonic()+180)

        async def restore(service, owner, actual, *, guard):
            self.assertIs(request, actual)
            self.assertEqual(service.route, topic.service.route)
            await guard()
            self.writer.return_value = False
            return NS(locked=False, view=check.view)

        with (patch("bot.topic_release.check_release", return_value=check),
              patch("bot.topic_release.prepare_restore", return_value=request),
              patch("bot.topic_release.restore_confirmed", side_effect=restore) as restored):
            await self.group("/liberar")
            mid = max(self.sent)
            self.assertIn("Arquivar", self.sent[mid]["text"])
            data = self.sent[mid]["reply_markup"].inline_keyboard[0][0].callback_data
            await self.callback(mid+1, data)
            await self.callback(mid, data, uid=7)
            restored.assert_not_awaited()
            await self.callback(mid, data)
            self.assertIn("Conversa disponível", self.sent[max(self.sent)]["text"])
            await self.callback(mid, data)
            restored.assert_awaited_once()
        self.assertFalse(self.forum.release_requests)
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()

    async def test_release_cancel_and_rebind_invalidate_confirmation(self):
        topic = await self.create()
        self.writer.return_value = True
        check = NS(locked=True, name="Original", view=topic.view)
        with (patch("bot.topic_release.check_release", return_value=check),
              patch("bot.topic_release.prepare_restore",
                    side_effect=lambda *_: NS(check=check, expires=time.monotonic() + 180)),
              patch("bot.topic_release.restore_confirmed") as restored):
            for action in ("cancel", "expire", "rebind"):
                await self.group("/liberar")
                mid = max(self.sent)
                buttons = self.sent[mid]["reply_markup"].inline_keyboard
                if action == "cancel":
                    await self.callback(mid, buttons[1][0].callback_data)
                elif action == "expire":
                    self.forum.release_requests[12].request.expires = time.monotonic() - 1
                else:
                    self.forum.set_priority(42, topic.key, topic.topic, topic.version, True)
                await self.callback(mid, buttons[0][0].callback_data)
                self.assertNotIn(12, self.forum.release_requests)
            restored.assert_not_awaited()
        self.b.start_turn.assert_not_called()

    async def test_release_recovered_topic_requires_revalidation_before_activation(self):
        from bot.history_audit import update
        from bot.selection import restore_snapshot
        from dataclasses import replace
        await self.reserve_pending()
        row = self.forum.group["topics"]["12"]
        update(self.forum, 42, 12, row, dict(done=True, total=1, count=1))
        self.broken = False
        self.writer.return_value = True

        async def read(service, *args, **kw):
            self.assertEqual(service.native_topic["tid"], row["saved"]["thread_id"])
            service.native_topic, marker = None, service.native_topic
            try:
                return await restore_snapshot(service, *args, **kw)
            finally:
                service.native_topic = marker

        async def inspect(service, owner, view):
            return NS(locked=True, name="Original", view=view)

        async def prepare(service, owner, check):
            return NS(check=check, expires=time.monotonic()+180)

        async def restore(service, owner, req, *, guard):
            await guard()
            return NS(locked=False, view=replace(req.check.view, writer_locked=False))

        with (patch("bot.topic_release.restore_snapshot", side_effect=read),
              patch("bot.topic_release.check_release", side_effect=inspect),
              patch("bot.topic_release.prepare_restore", side_effect=prepare),
              patch("bot.topic_release.restore_confirmed", side_effect=restore),
              patch("bot.topic_recovery.recover", return_value="Reverificação pendente") as recover):
            await self.group("/liberar")
            mid = max(self.sent)
            data = self.sent[mid]["reply_markup"].inline_keyboard[0][0].callback_data
            await self.callback(mid, data)
            recover.assert_awaited_once()
            request, result = recover.await_args.kwargs["restoration"]
            self.assertEqual(request.check.view.thread_id, result.view.thread_id)
            self.assertIn("recovery", self.forum.group["topics"]["12"])
            self.assertIn("Reverificação pendente", self.sent[max(self.sent)]["text"])
        self.b.start_turn.assert_not_called()

    async def poll_watch(self, locked=False, due=None):
        from bot.release_watch import poll
        app = NS(user_data={42: self.ctx.user_data}, bot_data=self.data, bot=self.bot)
        with patch("bot.release_watch.writer_in_use", return_value=locked):
            await poll(app, self.forum, {} if due is None else due)

    def watches(self):
        return preferences(self.gate, 42, self.scope).get("release_watches", {})

    async def test_auto_watch_linked_pin_and_release_single_notice_with_draft(self):
        from core.conversation_release import LINKED
        session = await self.create()
        self.writer.return_value = True
        with (patch("core.lock_diagnostics.diagnosis", return_value="Codex Desktop · Worktree ausente"),
              patch("core.conversation_release.check_release", side_effect=DesktopError(LINKED)),
              patch("bot.topic_release.check_release", side_effect=DesktopError(LINKED))):
            source = await self.group("texto privado")
            nonce, mid = session.pending[:2]
            self.assertIn("Worktree ausente", self.sent[mid]["text"])
            self.assertEqual(len(self.watches()), 1)
            self.assertNotIn("texto privado", repr(self.watches()))
            await self.group("/status")
            await self.group("/liberar")
            self.assertIn("Não arquive", self.sent[max(self.sent)]["text"])
            await self.callback(session.validate()["pin"], "topic:watch")
            await self.drain()
            self.assertEqual(session.pending[:2], (nonce, mid))
            self.assertEqual(len(self.watches()), 1)
            self.assertFalse(self.forum.release_requests)
        await self.poll_watch(True)
        self.writer.return_value = False
        await self.poll_watch()
        await self.poll_watch()
        self.assertFalse(self.watches())
        notices = [msg for msg in self.sent.values() if "🟢 Conversa disponível" in msg["text"]]
        self.assertEqual(len(notices), 1)
        self.assertIn("Revisar rascunho", notices[0]["text"])
        self.assertEqual(notices[0]["message_thread_id"], 12)
        await self.callback(mid, f"topic:{nonce}:review", source)
        self.assertIsNotNone(session.pending[2])
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()

    async def interrupted_topic(self):
        session = await self.create()
        receipt = session.service.outbox.reserve(session.tid, session.service.route.tag)
        self.b.turn.update(status="interrupted", items=[dict(type="userMessage", clientId=receipt.client_id,
                           content=[dict(type="text", text="pedido anterior")])])
        self.enterContext(patch("core.account_desktop.interrupted_stamp", return_value=("abort",)))
        await self.group("/status")
        return session

    def receipt_key(self, action):
        mid = max(self.sent)
        for row in self.sent[mid]["reply_markup"].inline_keyboard:
            for key in row:
                if key.callback_data.endswith(":" + action):
                    return mid, key.callback_data
        self.fail("Botão ausente " + action)

    async def test_locked_interruption_closes_only_local_receipt(self):
        session = await self.interrupted_topic()
        with patch("core.account_desktop.writer_in_use", return_value=True), \
                patch("core.conversation_release.check_idle_receipt") as idle:
            await self.group("/status")
            await self.callback(*self.receipt_key("review"))
            self.assertIsNotNone(self.sent[max(self.sent)]["reply_markup"], self.sent[max(self.sent)]["text"])
            idle.side_effect = DesktopError("Fila ocupada")
            await self.callback(*self.receipt_key("close"))
            self.assertTrue(session.service.outbox.busy())
            idle.side_effect = None
            await self.group("/status")
            await self.callback(*self.receipt_key("review"))
            await self.callback(*self.receipt_key("close"))
            self.assertFalse(session.service.outbox.busy())
            self.assertTrue(session.view.writer_locked)
            self.assertIsNone(session.view.method)
            self.b.start_turn.assert_not_called()
            self.b.resume.assert_not_called()

    async def test_private_fallback_identifies_conversation_group_and_account(self):
        session = await self.create()
        with patch.object(session, "handle", side_effect=DesktopError("Falha de teste")), \
                patch.object(session, "post", side_effect=TimeoutError()):
            await self.group("/status")
            notice = self.sent[max(self.sent)]
            self.assertEqual(notice["chat_id"], 42)
            for field in ("Original", "Trabalho", session.service.route.title, "Falha de teste"):
                self.assertIn(field, notice["text"])
            count = len(self.sent)
            await self.group("/status")
            self.assertEqual(count, len(self.sent))

    async def test_error_stays_with_target_and_is_deduplicated(self):
        session = await self.create()
        with patch.object(session, "handle", side_effect=DesktopError("Verificação pendente")):
            await self.group("/status")
            notice = self.sent[max(self.sent)]
            self.assertEqual(notice["message_thread_id"], 12)
            self.assertIn("Original", notice["text"])
            self.assertIn(session.service.route.title, notice["text"])
            self.assertIn("Verificação pendente", notice["text"])
            before = len(self.sent)
            await self.group("/status")
            self.assertEqual(before, len(self.sent))

    async def test_background_recovery_only_after_delay_never_resubmits(self):
        from bot.topic_receipt import recover_pending
        session = await self.interrupted_topic()
        box = session.service.outbox
        receipt = box.pending(session.tid)
        box.mark(receipt, "client_timeout")
        self.forum = Forum(self.bot, self.service)
        due = {}
        await recover_pending(self.forum, due)
        self.assertTrue(box.busy())
        due[receipt.client_id] = 0
        with patch("core.conversation_release.check_idle_receipt"):
            await recover_pending(self.forum, due)
        self.assertFalse(box.busy())
        self.receipt_key("continue")
        sent = len(self.sent)
        await recover_pending(self.forum, due)
        self.assertEqual(sent, len(self.sent))
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()

    async def test_auto_recovery_after_restart_does_not_send(self):
        session = await self.interrupted_topic()
        box = session.service.outbox
        box.mark(box.pending(session.tid), "clients")
        self.forum = Forum(self.bot, self.service)
        with patch("core.conversation_release.check_idle_receipt") as idle:
            idle.side_effect = DesktopError("Objetivo pendente")
            await self.group("/status")
            self.assertTrue(box.busy())
            idle.side_effect = None
            await self.group("/status")
            self.assertFalse(box.busy())
            self.receipt_key("continue")
            self.b.start_turn.assert_not_called()
            self.b.resume.assert_not_called()

    async def test_expired_review_renews_without_action(self):
        session = await self.interrupted_topic()
        key = self.receipt_key("review")
        state = session.receipt_panel
        session.receipt_panel = (*state[:2], state[2] - 121, *state[3:])
        await self.callback(*key)
        self.assertNotEqual(key, self.receipt_key("review"))
        self.assertTrue(session.service.outbox.busy())
        self.b.start_turn.assert_not_called()

    async def test_interruption_receipt(self):
        from bot.topic_receipt import CONTINUE
        session = await self.interrupted_topic()
        review = self.receipt_key("review")
        await self.callback(*review, uid=999)
        await self.callback(*review, topic=13)
        self.assertTrue(session.service.outbox.busy())
        await self.callback(*review)
        close = self.receipt_key("close")
        self.assertTrue(session.service.outbox.busy())
        await self.callback(*close)
        self.assertFalse(session.service.outbox.busy())
        await self.callback(*close)
        await self.callback(*self.receipt_key("read"))
        self.assertIn("pedido anterior", self.sent[max(self.sent)]["text"])
        await self.group("/status")
        await self.callback(*self.receipt_key("continue"))
        self.b.start_turn.assert_not_called()
        send = self.receipt_key("send")
        self.assertIn(CONTINUE, self.sent[send[0]]["text"])
        await self.callback(*send)
        await self.drain()
        self.b.start_turn.assert_awaited_once()
        self.assertEqual(self.b.start_turn.await_args.args[-1], CONTINUE)
        await self.callback(*send)
        self.b.start_turn.assert_awaited_once()

    async def test_missing_receipt_is_manual_and_never_resends(self):
        session = await self.create()
        session.service.outbox.reserve(session.tid, session.service.route.tag)
        self.enterContext(patch("core.account_desktop.history_stamp", return_value=("original",)))
        await self.group("/status")
        await self.callback(*self.receipt_key("review"))
        self.assertIn("Entrega não localizada", self.sent[max(self.sent)]["text"])
        await self.callback(*self.receipt_key("cancel"))
        self.assertTrue(session.service.outbox.busy())
        await self.group("/status")
        await self.callback(*self.receipt_key("review"))
        await self.callback(*self.receipt_key("close"))
        self.assertFalse(session.service.outbox.busy())
        self.b.start_turn.assert_not_called()

    async def test_interruption_after_restart_rejects_expired_and_replaced_receipts(self):
        session = await self.interrupted_topic()
        old = self.receipt_key("review")
        self.forum = Forum(self.bot, self.service)
        await self.callback(*old)
        await self.group("/status")
        session = self.forum.sessions[12]
        await self.callback(*self.receipt_key("review"))
        close = self.receipt_key("close")
        state = session.receipt_panel
        session.receipt_panel = (*state[:2], state[2] - 121, *state[3:])
        await self.callback(*close)
        box = session.service.outbox
        self.assertTrue(box.busy())
        await self.group("/status")
        await self.callback(*self.receipt_key("review"))
        close = self.receipt_key("close")
        box.finish(box.pending(session.tid))
        other = box.reserve(session.tid, session.service.route.tag)
        await self.callback(*close)
        self.assertEqual(box.pending(session.tid), other)
        self.b.start_turn.assert_not_called()

    async def test_interruption_race(self):
        session = await self.interrupted_topic()
        await self.callback(*self.receipt_key("review"))
        self.writer.return_value = True
        await self.callback(*self.receipt_key("close"))
        self.assertTrue(session.service.outbox.busy())
        self.writer.return_value = False
        await self.group("/status")
        await self.callback(*self.receipt_key("review"))
        self.b.turn["id"] = "changed"
        await self.callback(*self.receipt_key("close"))
        self.assertTrue(session.service.outbox.busy())
        self.b.start_turn.assert_not_called()

    async def test_cancel_during_diagnosis(self):
        session = await self.create()
        self.writer.return_value = True

        async def cancel(*args):
            await self.group("/cancelar_aviso")
            return "Codex Desktop"

        with patch("core.lock_diagnostics.diagnosis", side_effect=cancel):
            await session.blocked(watching=True)
        self.assertTrue(session.stop_short_watch)
        self.assertFalse(self.watches())

    async def test_writer_race_before_start_preserves_only_review(self):
        from core.conversation_lock import ConversationBusy
        session = await self.create()
        source = await self.group("somente revisar")
        nonce, mid = session.pending[:2]
        self.b.resume.side_effect = ConversationBusy()
        await self.callback(mid, f"topic:{nonce}:send", source)
        await self.drain()
        self.assertTrue(self.watches())
        self.assertIsNone(session.pending[2])
        self.assertEqual(session.pending[3], source.text)
        self.assertNotEqual(session.pending[0], nonce)
        self.assertFalse(self.service.outbox.busy())
        self.b.start_turn.assert_not_called()

    async def test_auto_watch_disabled_still_allows_review(self):
        from core.telegram_settings import save_selection
        session = await self.create()
        save_selection(self.gate, 42, self.scope, None, enabled=False)
        self.writer.return_value = True
        await self.group("aguarde")
        self.assertFalse(self.watches())
        self.assertIn("Aviso desativado", self.sent[session.pending[1]]["text"])
        self.assertIsNone(session.pending[2])
        self.b.start_turn.assert_not_called()

    async def test_auto_watch_cancel_does_not_restart_on_status(self):
        await self.create()
        self.writer.return_value = True
        await self.group("aguarde")
        self.assertTrue(self.watches())
        await self.group("/cancelar_aviso")
        await self.group("/status")
        self.assertFalse(self.watches())
        self.b.start_turn.assert_not_called()

    async def test_watch_tick_restarts_after_error(self):
        from bot.release_watch import schedule, WatchTick
        handlers = []
        app = NS(running=True, update_queue=asyncio.Queue(), add_handler=lambda h, group: handlers.append(h))
        schedule(app, self.forum)
        first = app.update_queue.get_nowait()
        self.assertIsInstance(first, WatchTick)
        with patch("bot.release_watch.poll", side_effect=DesktopError("temporary")) as poll:
            with self.assertRaises(ApplicationHandlerStop):
                await handlers[0].callback(first, self.ctx)
            await self.drain()
            poll.assert_awaited_once()
        self.assertIsInstance(await asyncio.wait_for(app.update_queue.get(), 9), WatchTick)

    async def test_watch_private_restart_and_single_notice(self):
        self.writer.return_value = True
        page = await self.enter()
        page = await self.click(self.keys(page)["🔔 Avisar quando livre"])
        self.assertIn("Cancelar acompanhamento", str(self.keys(page)))
        self.assertEqual(len(self.watches()), 1)
        self.assertNotIn("Mensagem original", str(self.watches()))
        self.forum = Forum(self.bot, self.service)
        await self.poll_watch(True)
        self.writer.return_value = False
        await self.poll_watch()
        self.assertFalse(self.watches())
        self.assertEqual(self.sent[max(self.sent)]["chat_id"], 42)
        self.assertIn("Conversa disponível", self.sent[max(self.sent)]["text"])
        count = len(self.sent)
        await self.poll_watch()
        self.assertEqual(count, len(self.sent))
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()

    async def test_watch_group_restart_busy_then_free(self):
        topic = await self.create()
        await self.group("/acompanhar")
        await self.group("/acompanhar")
        self.assertEqual(len(self.watches()), 1)
        self.forum = Forum(self.bot, self.service)
        size = len(self.sent)
        due = {}
        await self.poll_watch(True, due)
        await self.poll_watch(False, due)
        self.assertEqual(size, len(self.sent))
        self.writer.return_value = True
        await self.poll_watch()
        self.assertEqual(size, len(self.sent))
        self.writer.return_value = False
        await self.poll_watch()
        self.assertFalse(self.watches())
        msg = self.sent[max(self.sent)]
        self.assertEqual((msg["chat_id"], msg["message_thread_id"]), (topic.chat, 12))
        self.assertIn("Conversa disponível", msg["text"])
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()

    async def test_watch_rebind_cancel_and_old_button(self):
        topic = await self.create()
        await self.group("/acompanhar")
        mid = max(self.sent)
        key = self.sent[mid]["reply_markup"].inline_keyboard[0][0].callback_data
        await self.callback(mid, key, uid=7)
        self.assertTrue(self.watches())
        await self.callback(mid, key)
        self.assertFalse(self.watches())
        await self.group("/acompanhar")
        await self.callback(mid, key)
        self.assertTrue(self.watches())
        self.forum.set_priority(42, topic.key, topic.topic, topic.version, True)
        await self.poll_watch()
        self.assertFalse(self.watches())
        self.b.start_turn.assert_not_called()

    async def test_watch_recovery_waits_for_audit_and_cancellation(self):
        from bot.history_audit import update
        await self.reserve_pending()
        await self.group("/acompanhar")
        with patch("bot.topic_recovery.recover", return_value="pending") as recover:
            await self.poll_watch()
            recover.assert_not_awaited()
            row = self.forum.group["topics"]["12"]
            update(self.forum, 42, 12, row, dict(done=True, count=1, total=1))
            await self.poll_watch()
            recover.assert_awaited_once()
            self.assertIn("watch", recover.await_args.kwargs)
            self.assertTrue(self.watches())
        await self.group("/cancelar_aviso")
        self.assertFalse(self.watches())
        self.b.start_turn.assert_not_called()

    async def test_locked_watch_revalidates_stale_history_without_activating(self):
        from bot.history_audit import update, Changed
        from unittest.mock import PropertyMock
        await self.reserve_pending()
        row = self.forum.group["topics"]["12"]
        update(self.forum, 42, 12, row, dict(done=True, total=382, count=382))
        await self.group("/acompanhar")
        with (patch.object(type(self.service), "isolated_topics", new_callable=PropertyMock, return_value=True),
              patch("bot.history_audit.inspect_page", side_effect=Changed("mudou")) as inspect,
              patch("bot.topic_recovery.recover") as activate):
            await self.poll_watch(locked=True)
            inspect.assert_awaited_once()
            activate.assert_not_called()
        updated = self.forum.group["topics"]["12"]
        self.assertEqual(updated["audit"], {})
        self.assertIn("recovery", updated)
        self.assertTrue(self.watches())
        self.b.start_turn.assert_not_called()

    async def test_watch_unavailable_group_never_receives_notice(self):
        await self.create()
        await self.group("/acompanhar")
        baseline = len(self.sent)
        self.bot.get_chat.side_effect = NetworkError("offline")
        with self.assertRaises(NetworkError):
            await self.poll_watch()
        self.assertTrue(self.watches())
        self.bot.get_chat.side_effect = None
        self.bot.get_chat_member_count.return_value = 3
        with self.assertRaises(DesktopError):
            await self.poll_watch()
        await self.poll_watch()
        self.assertFalse(self.watches())
        self.assertEqual(baseline, len(self.sent))

    async def test_watch_failed_delivery_retries_only_notice(self):
        await self.create()
        await self.group("/acompanhar")
        original = self.bot.send_message.side_effect
        self.bot.send_message.side_effect = NetworkError("offline")
        with self.assertRaises(NetworkError):
            await self.poll_watch()
        self.assertTrue(self.watches())
        self.bot.send_message.side_effect = original
        await self.poll_watch()
        self.assertFalse(self.watches())
        self.assertIn("Conversa disponível", self.sent[max(self.sent)]["text"])
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()

    async def test_watch_outbox_pauses_without_loading_history(self):
        session = await self.create()
        await self.group("/acompanhar")
        other = self.service.outbox.reserve("another", "tag")
        receipt = self.service.outbox.reserve(session.tid, session.service.route.tag)
        with patch("bot.release_watch.restore_snapshot") as history:
            await self.poll_watch()
            history.assert_not_called()
        self.assertTrue(self.watches())
        self.service.outbox.finish(receipt)
        await self.poll_watch()
        self.assertFalse(self.watches())
        self.assertEqual(self.service.outbox.pending("another"), other)

    async def test_watch_cancel_while_checking(self):
        from bot.selection import restore_snapshot
        await self.create()
        await self.group("/acompanhar")

        async def cancel(*args, **kwargs):
            result = await restore_snapshot(*args, **kwargs)
            await self.group("/cancelar_aviso")
            return result

        with patch("bot.release_watch.restore_snapshot", side_effect=cancel), self.assertRaises(DesktopError):
            await self.poll_watch()
        self.assertFalse(self.watches())
        self.assertIn("encerrado", self.sent[max(self.sent)]["text"])
        self.b.start_turn.assert_not_called()

    async def test_watch_verified_topic_auto_activation(self):
        from bot.history_audit import update
        from core.account_desktop import AccountDesktop
        from dataclasses import replace
        await self.reserve_pending()
        row = self.forum.group["topics"]["12"]
        update(self.forum, 42, 12, row, dict(done=True, total=1, count=1))
        self.broken = False
        with patch("bot.topic_recovery.writer_in_use", return_value=True):
            source = await self.group("revisar depois")
        self.assertEqual(len(self.forum.held_reviews), 1)
        self.assertNotIn("revisar depois", str(self.watches()))
        await self.group("/acompanhar")
        history = AccountDesktop.history

        async def read(service, *args, **kwargs):
            service.native_topic, marker = None, service.native_topic
            try:
                view, name, body, older = await history(service, *args, **kwargs)
                return replace(view, native_revision=("session", "file")), name, body, older
            finally:
                service.native_topic = marker

        with (patch("bot.history_audit.inspect_page", return_value=(self.b.turn["id"], ("session", "file"))),
              patch("bot.topic_recovery.writer_in_use", return_value=False),
              patch.object(AccountDesktop, "history", read)):
            await self.poll_watch()
        self.assertFalse(self.watches())
        active = self.forum.group["topics"]["12"]
        self.assertNotIn("recovery", active)
        self.assertEqual(active["saved"], row["saved"])
        self.assertEqual(active["native_topic"]["tid"], row["saved"]["thread_id"])
        self.assertFalse(self.forum.held_reviews)
        session = self.forum.sessions[12]
        nonce, mid, view, text, *_ = session.pending
        self.assertIsNone(view)
        self.assertEqual(text, source.text)
        source.text = "editado"
        await self.callback(mid, f"topic:{nonce}:review", source)
        self.assertIsNone(session.pending)
        self.assertIn("Conversa disponível", self.sent[max(self.sent)]["text"])
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()

    async def test_watch_private_commands_after_restart(self):
        await self.enter()
        await self.command("/acompanhar")
        self.assertTrue(self.watches())
        self.ctx.user_data.pop("panel")
        await self.command("/cancelar_aviso")
        self.assertFalse(self.watches())

    async def test_watch_stops_when_restore_disabled(self):
        from core.telegram_settings import save_selection
        await self.create()
        await self.group("/acompanhar")
        save_selection(self.gate, 42, self.scope, None, enabled=False)
        self.assertFalse(self.watches())

    async def test_release_command_never_skips_pending_history(self):
        await self.reserve_pending()
        with patch("bot.topic_release.prepare_restore") as prepare:
            await self.group("/liberar")
            prepare.assert_not_called()
        self.assertIn("Verificação do histórico", self.sent[max(self.sent)]["text"])
        self.b.start_turn.assert_not_called()

    async def test_group_copy_is_separate_confirmed_and_reversible(self):
        await self.create()
        page = await self.command("/topicos")
        ask = await self.click(self.keys(await self.group_settings(page))["📋 Cópia no grupo · Protegida"])
        self.assertTrue(self.forum.protect(42))
        page = await self.click(self.keys(ask)["✅ Confirmar cópia"])
        await self.group("/help")
        self.assertFalse(list(self.sent.values())[-1]["protect_content"])
        from core import security
        with patch.object(security, "policy", security.Policy(1)):
            await self.group("/help")
            self.assertTrue(list(self.sent.values())[-1]["protect_content"])
        self.assertFalse(self.forum.protect(42))
        self.assertNotIn("allow_copy", preferences(self.service.gate, 42, self.forum.scope))
        ask = await self.click(self.keys(page)["📋 Cópia no grupo · Permitida"])
        await self.click(self.keys(ask)["🔒 Confirmar proteção"])
        self.assertTrue(self.forum.protect(42))

    async def test_private_setup_pin_and_durable_separate_selection(self):
        app = build_desktop_application("1234:test", self.service)
        self.assertIn("forum", app.bot_data)
        self.assertIn(-2, app.handlers)
        self.assertIn("🗂 Tópicos", self.keys(await self.command("/menu")))
        with patch("bot.topic.send_rich", return_value=None) as rich:
            session = await self.create()
        sent, = [call for call in rich.await_args_list if call.kwargs.get("disable_notification")]
        self.assertIn("<details><summary>👤 " + session.service.route.name, sent.args[1])
        self.assertTrue(sent.kwargs["protect_content"])
        self.assertEqual(sent.kwargs["message_thread_id"], 12)
        mid = self.forum.group["topics"]["12"]["pin"]
        pin = self.sent[mid]
        self.assertTrue(pin["protect_content"])
        self.assertEqual(pin["message_thread_id"], 12)
        self.assertIn("Original", pin["text"])
        self.assertLessEqual(len(pin["text"].splitlines()), 2)
        self.assertEqual(sum(map(len, pin["reply_markup"].inline_keyboard)), 1)
        self.assertNotIn("Mensagem original", pin["text"])
        self.bot.pin_chat_message.assert_awaited_with(chat_id=-100222, message_id=mid, disable_notification=True)
        await self.prepare(0)
        self.forum = self.data["forum"] = Forum(self.bot, self.service)
        await self.callback(mid, "topic:open")
        self.assertEqual(self.forum.sessions[12].service.route, session.service.route)
        self.assertNotEqual(self.service.route, session.service.route)
        self.assertIn("Mensagem original", list(self.sent.values())[-1]["text"])
        self.assertEqual(self.data["desktop"].route.number, 1)
        self.assertNotIn("Mensagem original", str(preferences(self.gate, 42, self.scope)))
        self.assertEqual(self.ctx.user_data["selected"], "original")

    async def test_no_admin_forward_general_other_group_or_stolen_callback(self):
        session = await self.create()
        baseline = len(self.sent)
        await self.group("/accounts")
        await self.group("/lock")
        await self.group("/status", topic=None)
        await self.group("/refresh", topic=34)
        await self.group("/refresh", uid=43)
        await self.group("/refresh", chat=-999)
        await self.group("/status@other_bot")
        update = self.incoming("texto")
        update.message.forward_origin = True
        await self.dispatch_group(update)
        await self.callback(22, "nav:accounts")
        self.assertEqual(baseline, len(self.sent))
        self.assertEqual(42, self.gate.paired_user_id())
        self.assertIsNone(session.pending)

    async def test_only_two_members_private_forum_creator_and_admin(self):
        for field, bad in [("username", "public"), ("active_usernames", ("public",)),
                           ("linked_chat_id", 888), ("is_forum", False), ("location", True)]:
            with patch.object(self.info, field, bad), self.assertRaises(DesktopError):
                await inspect_group(self.bot, 42, -100222)
        for uid, field in [(42, "status"), (900, "can_manage_topics"), (900, "can_pin_messages")]:
            normal = self.bot.get_chat_member.side_effect

            def changed(chat, user):
                member = normal(chat, user)
                if user == uid:
                    setattr(member, field, False)
                return member

            with patch.object(self.bot, "get_chat_member", AsyncMock(side_effect=changed)), self.assertRaises(DesktopError):
                await inspect_group(self.bot, 42, -100222)
        self.assertLessEqual(len(title_forum("🌱" * 130).encode("utf-16-le")), 256)

    async def test_denied_at_pc_and_membership_change_during_approval(self):
        for decision in [False, True]:
            self.forum.prompt_at = -100
            await self.group("/vincular", topic=None)

            def choose(*args):
                if decision:
                    self.bot.get_chat_member_count.return_value = 3
                return decision

            self.pc.side_effect = choose
            with self.assertRaises(DesktopError):
                await self.forum.authorize_group(42, self.forum.request)
            self.assertIsNone(self.forum.group)
        self.bot.create_forum_topic.assert_not_called()

    async def test_group_revocation_invalidates_draft_and_restart(self):
        session = await self.create()
        await self.group("não enviar")
        self.assertIsNotNone(session.pending)
        update = self.incoming("")
        update.chat_member = NS(new_chat_member=NS(user=NS(id=99)))
        await self.dispatch_group(update)
        self.assertIsNone(Forum(self.bot, self.service).load(42))
        with self.assertRaises(DesktopError):
            await session.guard()
        self.b.start_turn.assert_not_called()

    async def test_no_post_when_member_count_or_network_changes(self):
        session = await self.create()
        baseline = len(self.sent)
        self.bot.get_chat.side_effect = NetworkError("offline")
        with self.assertRaises(NetworkError):
            await session.answer("nenhuma resposta")
        self.bot.get_chat.side_effect = None
        self.bot.get_chat_member_count.return_value = 3
        with self.assertRaises(DesktopError):
            await session.answer("nenhuma resposta")
        self.assertEqual(baseline, len(self.sent))
        self.assertIsNone(self.forum.load(42))

    async def test_topic_pin_edits_own_rich_message_with_updated_nickname(self):
        from core.telegram_settings import rename
        from core.usage_profiles import list_accounts
        session = await self.create()
        account = next(row for row in list_accounts(self.gate, 42, self.scope)
                       if row.tag == session.service.route.tag)
        rename(self.gate, 42, self.scope, account, "Oficina")
        with patch("bot.topic.edit_rich_at", return_value=True) as edit:
            await session.pin((73, 80))
        args = edit.await_args.args
        self.assertEqual(args[1:3], (session.chat, session.pinned))
        self.assertIn("<summary>👤 Oficina", args[3])
        self.assertIn("Tokens em 24h", args[3])
        self.assertEqual(sum(map(len, args[4].inline_keyboard)), 1)

    async def test_confirmed_topic_only_animates_while_worker_is_live(self):
        from core.desktop_outbox import Receipt
        session = await self.create()
        receipt = Receipt("job", session.service.route.tag, session.tid, "running")
        worker = asyncio.get_running_loop().create_future()
        with patch.object(session.service.outbox, "pending", return_value=receipt), \
                patch.object(session.service._executor, "running", (receipt, worker)), \
                patch("bot.topic.edit_rich_at", return_value=True) as edit:
            await session.pin((73, 80))
            args = edit.await_args.args
            self.assertIn(">⚙️</tg-emoji>", args[3])
            self.assertEqual(args[4].inline_keyboard[0][0].callback_data, "topic:status")
            await session.pin((73, 80))
            edit.assert_awaited_once()
            worker.set_result(None)
            await session.pin((73, 80))
            self.assertEqual(edit.await_count, 2)
            self.assertNotIn("tg-emoji", edit.await_args.args[3])
            self.assertIn("🔒", edit.await_args.args[3])

    async def test_inventory_failure_preserves_draft_and_requires_review(self):
        from core.conversation_lock import ClientCheckError
        session = await self.create()
        original = await self.group("oi")
        nonce, mid, *_ = session.pending
        with patch.object(session.service, "handoff", side_effect=ClientCheckError("client_version")):
            await self.callback(mid, f"topic:{nonce}:send", original)
            await self.drain()
        self.assertFalse(session.service.outbox.busy())
        self.assertIn("não validada", self.sent[max(self.sent)]["text"])
        self.assertEqual(session.pending[2:4], (None, "oi"))
        await self.group("/status")
        nonce, mid, *_ = session.pending
        await self.callback(mid, f"topic:{nonce}:review", original)
        self.assertIsNotNone(session.pending[2])
        self.b.start_turn.assert_not_called()

    async def test_pending_receipt_elsewhere_allows_restore_status_and_confirm(self):
        first = await self.create()
        box = first.service.outbox
        other = box.reserve("other", "another-account")
        self.forum = Forum(self.bot, self.service)
        await self.group("/status")
        self.assertIn("Limites da conta", self.sent[max(self.sent)]["text"])
        self.assertEqual(self.sent[max(self.sent)]["message_thread_id"], 12)
        await self.group("/usage")
        self.assertEqual(self.sent[max(self.sent)]["message_thread_id"], 12)
        original = await self.group("teste isolado")
        session = self.forum.sessions[12]
        nonce, mid, view, *_ = session.pending
        self.assertEqual(view.method, "turn/start")
        await self.callback(mid, f"topic:{nonce}:send", original)
        await self.drain()
        self.b.start_turn.assert_awaited_once()
        self.assertEqual(box.pending("other"), other)

    async def test_two_topics_distinct_accounts_and_pins_and_existing_topic(self):
        first = await self.create()
        self.a.thread.update(id="other", sessionId="separate", name="Outra")
        await self.prepare_other()
        await self.group("/vincular", topic=33)
        page = await self.command("/topicos")
        preview = await self.click(self.keys(page)["🔗 Vincular ao tópico solicitado"])
        await self.click(self.keys(preview)["Vincular ao tópico solicitado"])
        second = self.forum.sessions[33]
        self.assertIsNot(first.service, second.service)
        self.assertIs(first.service._lock, second.service._lock)
        self.assertIs(first.service._executor, second.service._executor)
        self.assertNotEqual(first.pinned, second.pinned)
        for session in (first, second):
            self.assertIn("👤 " + session.service.route.name, self.sent[session.pinned]["text"])
        self.assertNotEqual(first.tid, second.tid)
        await self.group("/refresh")
        self.assertIn("Conta 2", list(self.sent.values())[-1]["text"])
        await self.group("/refresh", topic=33)
        self.assertIn("Conta 1", list(self.sent.values())[-1]["text"])
        self.bot.edit_message_text.reset_mock()
        await self.forum.refresh_usage(42, self.scope, {second.service.route.tag: (45, 75)}, time.monotonic())
        self.assertEqual(self.bot.edit_message_text.await_args.kwargs["message_id"], second.pinned)
        self.assertIn("45% / 75%", self.bot.edit_message_text.await_args.kwargs["text"])
        self.bot.create_forum_topic.assert_awaited_once()

    async def prepare_other(self):
        await self.service.permission(42, self.service.routes(42)[0], True)
        await self.service.choose(42, self.service.routes(42)[0])
        await self.click(self.keys(await self.command("/chats"))["Outra"])

    async def test_topic_review_rejects_wrong_topic_and_member_change(self):
        from bot.project_review import reviewer
        from core import project_access, security
        session = await self.create()
        service = session.service
        path = self.root / "demo.py"
        path.write_text("first")
        self.enterContext(patch.object(project_access, "INSTALLED", True))
        self.enterContext(patch.object(security, "policy", security.Policy(audit=security.Audit(self.root/"audit.db"))))
        project_access.configure(self.gate, self.root, 2)
        run = project_access.Execution(service, 42, service.route, session.view,
                                       reviewer(self.ctx, session.name, session), "job")
        run.rpc = self.b
        active = NS(thread_id=session.tid, client_id="job")
        with patch.object(service._executor, "running", (active, None)):
            task = asyncio.create_task(run(dict(op="replace", path="demo.py", old="first", text="next")))
            self.addCleanup(task.cancel)
            async with asyncio.timeout(4):
                while not self.data.get("project_reviews") and not task.done():
                    await asyncio.sleep(.01)
            if task.done():
                await task
            key, entry = next(iter(self.data["project_reviews"].items()))
            data = f"review:{key}:yes"
            await self.callback(entry[1], data, topic=33)
            await self.callback(entry[1], data, uid=99)
            self.assertFalse(entry[3].done())
            self.bot.get_chat_member_count.return_value = 3
            await self.callback(entry[1], data)
            with self.assertRaises(DesktopError):
                await asyncio.wait_for(task, 3)
            self.assertEqual(path.read_text(), "first")

    async def test_single_use_confirmation_scoped_to_topic_and_original_turn(self):
        session = await self.create()
        original = await self.group("continuar")
        nonce, mid, *_ = session.pending
        data = f"topic:{nonce}:send"
        await self.callback(mid, data, original, topic=33)
        await self.callback(mid, data, original, uid=123)
        self.b.start_turn.assert_not_called()
        await self.callback(mid, data, original)
        await self.drain()
        await self.callback(mid, data, original)
        self.b.start_turn.assert_awaited_once()
        self.assertEqual(self.b.start_turn.await_args.args[0], "original")
        self.assertEqual(self.b.start_turn.await_args.args[-1], "continuar")
        self.a.start_turn.assert_not_called()
        self.assertIsNone(session.pending)

    async def test_edited_draft_busy_head_change_and_duplicate_attempt(self):
        session = await self.create()
        self.writer.return_value = True
        held = await self.group("aguarde")
        nonce, mid, view, *_ = session.pending
        self.assertIsNone(view)
        self.writer.return_value = False
        await self.callback(mid, f"topic:{nonce}:review", held)
        self.assertIsNotNone(session.pending[2])
        self.assertEqual(session.pending[3], "aguarde")
        self.b.start_turn.assert_not_called()
        await self.callback(mid, f"topic:{nonce}:send", held)
        self.b.start_turn.assert_not_called()
        for changed in ["edit", "turn", "cancel"]:
            original = await self.group("não enviar")
            nonce, mid, *_ = session.pending
            if changed == "edit":
                original.text = "alteração"
            if changed == "turn":
                self.b.thread["updatedAt"] += 1
            data = f"topic:{nonce}:"
            await self.callback(mid, data + ("cancel" if changed == "cancel" else "send"), original)
            await self.drain()
            await self.callback(mid, data + "send", original)
            self.b.start_turn.assert_not_called()
            self.assertFalse(self.service.outbox.busy())

    async def test_group_change_after_resume_prevents_start_turn(self):
        session = await self.create()
        original = await self.group("não enviar")
        nonce, mid, *_ = session.pending

        def change(thread, project):
            self.b.load(thread, project)
            self.bot.get_chat_member_count.return_value = 3

        self.b.resume.side_effect = change
        await self.callback(mid, f"topic:{nonce}:send", original)
        await self.drain()
        self.b.resume.assert_awaited_once()
        self.b.start_turn.assert_not_called()
        self.assertIsNone(self.forum.group)
        self.assertFalse(self.service.outbox.busy())

    async def test_wrong_tree_repair_and_restore_disabled(self):
        session = await self.create()
        self.b.thread["sessionId"] = "outra"
        with self.assertRaises(DesktopError):
            await session.read()
        remember(self.ctx, 42, enabled=False)
        self.assertFalse(Forum(self.bot, self.service).load(42)["topics"])
        self.gate.pair(42, desktop_identity="owner")
        self.assertIsNone(self.forum.load(42))
        with self.assertRaises(DesktopError):
            await session.guard()

    async def test_rebind_account_reuses_pin_and_invalidates_confirmation(self):
        first = await self.create()
        await self.group("antigo")
        old = first.pending
        await self.prepare(0)
        await self.command("/refresh")
        page = await self.command("/topicos")
        page = await self.click(self.keys(page)["🛠 Gerenciar vínculos"])
        page = await self.click(next(v for k, v in self.keys(page).items() if k.startswith("💬 Original · ")))
        preview = await self.click(self.keys(page)["👤 Atualizar conta"])
        await self.click(self.keys(preview)["Vincular ao tópico · Original"])
        second = self.forum.sessions[12]
        self.assertIsNot(first, second)
        self.assertEqual(second.pinned, first.pinned)
        self.assertEqual(second.service.route.number, 1)
        self.assertIsNone(first.pending)
        await self.callback(old[1], f"topic:{old[0]}:send")
        with self.assertRaises(DesktopError):
            await first.guard()
        self.a.start_turn.assert_not_called()
        self.b.start_turn.assert_not_called()
        page = await self.command("/topicos")
        page = await self.click(self.keys(page)["🛠 Gerenciar vínculos"])
        page = await self.click(next(v for k, v in self.keys(page).items() if k.startswith("💬 Original · ")))
        preview = await self.click(self.keys(page)["🔓 Desvincular tópico"])
        await self.click(self.keys(preview)["Desvincular"])
        with self.assertRaises(DesktopError):
            await second.guard()
        self.assertEqual({}, Forum(self.bot, self.service).load(42)["topics"])

    async def test_revoking_account_blocks_history_and_temporary_persistence(self):
        from bot.selection import forget_route
        session = await self.create()
        route = session.service.route
        remember(self.ctx, 42, enabled=False)
        self.assertFalse(Forum(self.bot, self.service).load(42)["topics"])
        remember(self.ctx, 42, enabled=True)
        self.assertIn("12", Forum(self.bot, self.service).load(42)["topics"])
        await self.service.permission(42, route, False)
        forget_route(self.service, 42, route)
        with self.assertRaises(DesktopError):
            await session.read()
        self.assertNotIn("selection", preferences(self.gate, 42, self.scope))

    async def test_real_update_shape_and_paginated_history(self):
        from telegram import Update
        await self.create()
        self.b.turn["items"][0]["text"] = "início " + "🐱" * 2100 + " fim"
        update = Update.de_json({"update_id": 54, "message": {
            "message_id": 400, "date": int(time.time()), "text": "/refresh",
            "from": {"id": 42, "is_bot": False, "first_name": "D"},
            "chat": {"id": -100222, "type": "supergroup", "is_forum": True},
            "message_thread_id": 12, "is_topic_message": True}}, None)
        await self.dispatch_group(update)
        mid = max(self.sent)
        self.assertIn("início", self.sent[mid]["text"])
        key = self.sent[mid]["reply_markup"].inline_keyboard[0][0]
        await self.callback(mid, key.callback_data)
        self.assertIn(" fim", self.sent[max(self.sent)]["text"])

    async def test_completed_reply_only_in_original_topic(self):
        from core.telegram_settings import set_copy
        session = await self.create()
        set_copy(self.gate, 42, self.scope, True)

        async def complete(tid, client, text):
            self.b.turn["items"] = [
                {"type": "userMessage", "clientId": client, "content": [{"type": "text", "text": text}]},
                {"type": "agentMessage", "phase": "final_answer", "text": "Resposta exclusiva"}]
            return "new-turn"

        self.b.start_turn.side_effect = complete
        original = await self.group("concluir")
        nonce, mid, *_ = session.pending
        await self.callback(mid, f"topic:{nonce}:send", original)
        await self.drain()
        replies = [m for m in self.sent.values() if "Resposta exclusiva" in m["text"]]
        self.assertEqual(len(replies), 1)
        self.assertEqual(replies[0]["chat_id"], -100222)
        self.assertEqual(replies[0]["message_thread_id"], 12)
        self.assertTrue(replies[0]["protect_content"])
        self.assertFalse(self.service.outbox.busy())

    async def test_plain_group_one_conversation_no_topic_creation(self):
        self.info.is_forum = False
        self.info.type = "group"
        update = self.incoming("/vincular", topic=None)
        update.effective_chat.type = "group"
        await self.dispatch_group(update)
        await self.click(self.keys(await self.command("/topicos"))["🔐 Autorizar no PC"])
        await self.enter()
        preview = await self.click(self.keys(await self.command("/topicos"))["🔗 Vincular conversa ao grupo"])
        await self.click(self.keys(preview)["Vincular conversa ao grupo"])
        self.bot.create_forum_topic.assert_not_called()
        self.assertEqual(list(self.forum.group["topics"]), ["1"])
        self.assertIsNone(list(self.sent.values())[-1]["message_thread_id"])
        page = await self.command("/topicos")
        self.assertFalse(any("Desvincular" in k for k in self.keys(page)))
        safety = await self.click(self.keys(page)["🛡 Segurança do grupo"])
        self.assertIn("🔓 Desvincular grupo", self.keys(safety))
        preview = await self.click(self.keys(safety)["🔓 Desvincular conversa"])
        self.assertIn("Desvincular conversa do grupo", preview.args[0])
        self.assertIn("1", self.forum.group["topics"])
        await self.group("/refresh", topic=None)
        self.assertIn("Mensagem original", list(self.sent.values())[-1]["text"])
        self.bot.get_chat_member_count.return_value = 3
        await self.group("/refresh", topic=None)
        self.assertIsNone(self.forum.group)

    async def test_two_groups_same_topic_id_independent_and_revoke_one(self):
        first = await self.create()
        self.info.id = -100333
        await self.group("/vincular", chat=-100333, topic=None)
        await self.click(self.keys(await self.command("/topicos"))["🔐 Autorizar no PC"])
        preview = await self.click(self.keys(await self.new_topic())["➕ Criar tópico da conversa"])
        await self.click(self.keys(preview)["Criar tópico"])
        second = self.forum.children[-100333].sessions[12]
        self.assertIsNot(first, second)
        self.assertNotEqual(first.key, second.key)
        self.assertEqual(first.service._executor, second.service._executor)
        self.assertEqual(list(self.sent.values())[-1]["chat_id"], -100333)
        self.forum = self.data["forum"] = Forum(self.bot, self.service)
        await self.group("/refresh", chat=-100333)
        self.assertEqual(list(self.sent.values())[-1]["chat_id"], -100333)
        self.bot.get_chat_member_count.return_value = 3
        await self.group("/refresh", chat=-100333)
        self.assertIsNone(self.forum.children[-100333].group)
        self.info.id = -100222
        self.bot.get_chat_member_count.return_value = 2
        await self.group("/refresh")
        self.assertEqual(list(self.sent.values())[-1]["chat_id"], -100222)
        self.assertIn("Mensagem original", list(self.sent.values())[-1]["text"])

    async def test_router_uses_signed_project_after_private_project_switch(self):
        await self.create()
        other = self.service.topic_session(None)
        other.project = self.service.project / "outro"
        other.project.mkdir()
        root = Forum(self.bot, other)
        self.assertIsNone(root.load(42))
        routed = root.target(42, -100222)
        self.assertEqual(routed.desktop.project, self.service.project)
        self.assertIs(routed.desktop._executor, other._executor)
        self.assertIs(routed.desktop.outbox, other.outbox)
        self.assertIsNone(other.route)
        self.assertEqual(routed.load(42)["chat"], -100222)
        with self.assertRaises(DesktopError):
            Forum(self.bot, other, -100222).load(42)
        with self.assertRaises(DesktopError):
            root.save(42, self.forum.group)
        self.assertEqual(self.forum.load(42)["chat"], -100222)

    async def test_search_and_single_use_link(self):
        await self.authorize()
        self.b.thread["name"] = "Ações simples"
        page = await self.command("/topicos")
        await self.click(self.keys(await self.new_topic(page))["🔎 Buscar conversa"])
        page = await self.command("ACOES")
        page = await self.click(self.keys(page)["▫️ Ações simples · original"])
        page = await self.click(self.keys(page)["Revisar seleção (1)"])
        self.bot.create_forum_topic.assert_not_called()
        confirm = self.keys(page)["Criar tópico"]
        await self.click(confirm)
        await self.click(confirm)
        self.bot.create_forum_topic.assert_awaited_once()
        self.b.start_turn.assert_not_called()
        self.assertNotIn("selected", self.ctx.user_data)

    async def test_search_cross_page_only_project_roots(self):
        original = self.b.call
        async def pages(method, params):
            if method != "thread/list":
                return await original(method, params)
            if params.get("cursor"):
                return dict(data=[self.b.thread])
            return dict(nextCursor="more", data=[dict(self.b.thread, **changes) for changes in
                (dict(cwd=str(self.root.parent)), dict(source="subagent"), dict(parentThreadId="root"),
                 dict(ephemeral=True), dict(archived=True), dict(name="Outra"))])
        with patch.object(self.b, "call", pages):
            rows, cursor = await self.service.topic_candidates(42, "original")
            self.assertEqual(rows, [("original", "Original", None)])
            self.assertIsNone(cursor)

    async def test_assist_durable_one_use_and_title_change(self):
        from bot.topic_sync import scan, respond
        await self.authorize()
        self.b.thread.update(createdAt=1)
        baseline = len(self.sent)
        await scan(self.forum, 42)
        self.assertEqual(len(self.sent), baseline)
        self.b.thread.update(createdAt=int(time.time())+1)
        await scan(self.forum, 42)
        await scan(self.forum, 42)
        self.assertEqual(len(self.sent), baseline+1)
        notice = list(self.sent.values())[-1]
        self.assertEqual(notice["chat_id"], 42)
        data = notice["reply_markup"].inline_keyboard[0][0].callback_data
        self.bot.create_forum_topic.assert_not_called()
        root = Forum(self.bot, self.service)
        await respond(root, 42, data)
        with self.assertRaises(DesktopError):
            await respond(root, 42, data)
        self.bot.create_forum_topic.assert_awaited_once()
        session = root.sessions[12]
        self.b.thread["name"] = "Novo nome"
        await session.read()
        await session.pin((50, 90))
        self.bot.edit_forum_topic.assert_awaited_once_with(chat_id=-100222, message_thread_id=12, name="Novo nome")
        self.assertNotIn("Novo nome", str(preferences(self.gate, 42, self.scope)))

    async def test_automatic_is_bound_to_profile_and_no_retry_after_timeout(self):
        from bot.topic_sync import scan
        await self.authorize()
        page = await self.command("/topicos")
        page = await self.click(self.keys(await self.admin(page))["⚙️ Sincronização · Assistida"])
        page = await self.click(self.keys(page)["Automática"])
        self.assertNotIn("sync", self.forum.group)
        await self.click(self.keys(page)["Confirmar"])
        await self.prepare(0)
        self.b.thread.update(createdAt=int(time.time())+1, name="Outro perfil")
        self.bot.create_forum_topic.side_effect = NetworkError("timeout")
        await scan(self.forum, 42)
        await scan(self.forum, 42)
        self.bot.create_forum_topic.assert_awaited_once_with(chat_id=-100222, name="Outro perfil")
        self.assertEqual(self.service.route.number, 1)
        self.assertFalse(self.forum.group["topics"])

    async def test_automatic_refuses_extra_member(self):
        from bot.topic_sync import scan, configure
        await self.authorize()
        configure(self.forum, 42, self.forum.group["key"], "auto", self.service)
        self.b.thread.update(createdAt=int(time.time())+1)
        self.bot.get_chat_member_count.return_value = 3
        with self.assertRaises(DesktopError):
            await scan(self.forum, 42)
        self.bot.create_forum_topic.assert_not_called()
        self.assertIsNone(self.forum.group)

    async def test_batch_after_32_and_partial_failure(self):
        from bot.topic_sync import preview, apply_batch
        await self.authorize()
        rows = {str(i+100): dict(saved=dict(thread_id=str(i), account="unknown"), version="test")
                for i in range(32)}
        self.forum.save(42, dict(self.forum.group, topics=rows))
        page = await self.command("/topicos")
        self.assertIn("➡️ Próximos", self.keys(page))
        page = await self.click(self.keys(page)["🛠 Gerenciar vínculos"])
        self.assertEqual(sum(k.startswith("💬") for k in self.keys(page)), 8)
        self.assertFalse(any("Desvincular" in k for k in self.keys(page)))
        key = self.forum.group["key"]
        with self.assertRaises(DesktopError):
            await preview(self.forum, 42, self.service, ["original"]*2)
        original = self.b.call
        async def many(method, params):
            if method == "thread/list":
                return dict(data=[dict(self.b.thread, id=k) for k in ("original","two","three")])
            if method == "thread/read":
                return dict(thread=dict(self.b.thread, id=params["threadId"]))
            return await original(method, params)
        with patch.object(self.b, "call", many):
            batch = await preview(self.forum, 42, self.service, ["original","two","three"])
            self.bot.create_forum_topic.side_effect = [NS(message_thread_id=12), NetworkError("timeout")]
            result = await apply_batch(self.forum, 42, self.service, key, batch)
            self.assertIn("interrompido", result)
            self.assertEqual(self.bot.create_forum_topic.await_count, 2)
            self.assertEqual(len(self.forum.group["topics"]), 33)

    async def test_manual_timeout_not_retried_by_auto_sync(self):
        from bot.topic_sync import scan, configure, preview, apply_batch
        await self.authorize()
        key = self.forum.group["key"]
        configure(self.forum, 42, key, "auto", self.service)
        self.b.thread.update(createdAt=int(time.time())+1)
        self.bot.create_forum_topic.side_effect = NetworkError("lost")
        batch = await preview(self.forum, 42, self.service, ["original"])
        await apply_batch(self.forum, 42, self.service, key, batch)
        await scan(Forum(self.bot, self.service), 42)
        self.bot.create_forum_topic.assert_awaited_once()

    async def test_sync_ignored_and_manual_mode(self):
        from bot.topic_sync import scan, configure, respond
        await self.authorize()
        key = self.forum.group["key"]
        self.b.thread.update(createdAt=int(time.time())+1)
        await scan(self.forum, 42)
        notice = list(self.sent.values())[-1]
        ignore = notice["reply_markup"].inline_keyboard[0][1].callback_data
        await respond(self.forum, 42, ignore)
        count = len(self.sent)
        await scan(self.forum, 42)
        configure(self.forum, 42, key, "manual", None)
        await scan(self.forum, 42)
        self.assertEqual(len(self.sent), count)
        self.bot.create_forum_topic.assert_not_called()

    async def plain_origin(self):
        self.info.is_forum = False
        await self.authorize()
        await self.enter()
        page = await self.command("/topicos")
        review = await self.click(self.keys(page)["🔗 Vincular conversa ao grupo"])
        await self.click(self.keys(review)["Vincular conversa ao grupo"])
        self.info.is_forum = True
        return self.forum.group["topics"]["1"]["saved"]

    async def migration_confirmation(self, number):
        page = await self.command("/topicos")
        buttons = self.keys(page)
        actions = self.ctx.user_data["panel"][2]
        pick = next(value for label, value in buttons.items()
                    if label.startswith("💬 ") and actions[int(value.split(":")[-1])][-1] == str(number))
        review = await self.click(pick)
        return self.keys(review)["✅ Confirmar migração"]

    async def test_convert_plain_preserves_account_after_restart_and_rejects_replay(self):
        saved = await self.plain_origin()
        await self.group("/refresh", topic=45)
        self.assertIn("migration", self.forum.group)
        self.assertFalse(self.bot.create_forum_topic.called)
        notice = list(self.sent.values())[-1]
        self.assertEqual(notice["chat_id"], 42)
        button = notice["reply_markup"].inline_keyboard[0][0].callback_data
        self.assertIn("Migrar grupo", (await self.click(button)).args[0])
        self.data["forum"] = self.forum = Forum(self.bot, self.service)
        await self.prepare(0)
        token = await self.migration_confirmation(1)
        await self.click(token)
        await self.click(token)
        self.bot.create_forum_topic.assert_awaited_once()
        self.assertEqual(self.forum.group["topics"]["12"]["saved"], saved)
        self.assertEqual(self.forum.group["sync"], "assist")
        with self.assertRaises(DesktopError):
            await self.click(button)
        self.assertEqual(self.service.route.number, 1)
        self.assertEqual(self.forum.sessions[12].service.route.number, 2)
        self.assertEqual(list(self.sent.values())[-1]["message_thread_id"], 12)
        self.b.start_turn.assert_not_called()

    async def test_convert_back_choose_one_and_discard_old_callbacks(self):
        old = await self.create()
        self.a.thread.update(id="other", sessionId="separate", name="Outra")
        await self.prepare_other()
        await self.group("/vincular", topic=33)
        page = await self.command("/topicos")
        preview = await self.click(self.keys(page)["🔗 Vincular ao tópico solicitado"])
        await self.click(self.keys(preview)["Vincular ao tópico solicitado"])
        saved = self.forum.group["topics"]["33"]["saved"]
        self.info.is_forum = False
        await self.click(await self.migration_confirmation(33))
        self.assertEqual(list(self.forum.group["topics"]), ["1"])
        self.assertEqual(self.forum.group["topics"]["1"]["saved"], saved)
        self.assertIsNone(list(self.sent.values())[-1]["message_thread_id"])
        with self.assertRaises(DesktopError):
            old.validate()
        self.bot.delete_forum_topic.assert_not_called()

    async def test_changed_id_requires_pc_and_keeps_origin_on_denial(self):
        saved = await self.plain_origin()
        self.enterContext(patch("bot.group_migration.confirm_at_pc", self.pc))
        new_id = -100555
        update = self.incoming("", chat=new_id, topic=None)
        update.message.migrate_from_chat_id = self.info.id
        self.info.id = new_id
        await self.dispatch_group(update)
        self.pc.return_value = False
        with self.assertRaises(DesktopError):
            await self.click(await self.migration_confirmation(1))
        self.assertEqual(self.forum.chat, -100222)
        self.bot.create_forum_topic.assert_not_called()
        self.pc.return_value = True
        await self.click(await self.migration_confirmation(1))
        fresh = Forum(self.bot, self.service).load(42)
        self.assertEqual(fresh["chat"], new_id)
        self.assertEqual(fresh["topics"]["12"]["saved"], saved)
        self.assertEqual(self.forum.chat, new_id)
        from telegram import BotCommandScopeChatMember
        self.bot.delete_my_commands.assert_any_await(scope=BotCommandScopeChatMember(-100222, 42))
        self.assertEqual(self.bot.set_my_commands.await_args.kwargs["scope"], BotCommandScopeChatMember(new_id, 42))

    async def test_conversion_blocks_pending_and_rechecks_members_and_title(self):
        saved = await self.plain_origin()
        token = await self.migration_confirmation(1)
        receipt = self.service.outbox.reserve("other", "tag")
        with self.assertRaises(DesktopError):
            await self.click(token)
        self.service.outbox.finish(receipt)
        token = await self.migration_confirmation(1)
        self.b.thread["name"] = "Mudou"
        with self.assertRaises(DesktopError):
            await self.click(token)
        token = await self.migration_confirmation(1)
        self.bot.get_chat_member_count.return_value = 3
        with self.assertRaises(DesktopError):
            await self.click(token)
        self.assertEqual(self.forum.group["topics"]["1"]["saved"], saved)
        self.bot.create_forum_topic.assert_not_called()

    async def test_uncertain_creation_does_not_repeat(self):
        await self.plain_origin()
        self.bot.create_forum_topic.side_effect = NetworkError("timeout")
        with self.assertRaises(DesktopError):
            await self.click(await self.migration_confirmation(1))
        self.data["forum"] = self.forum = Forum(self.bot, self.service)
        page = await self.command("/topicos")
        self.assertIn("Criação incerta", page.args[0])
        review = await self.click(self.keys(page)["⚙️ Configurar manualmente"])
        await self.click(self.keys(review)["✅ Confirmar migração"])
        self.bot.create_forum_topic.assert_awaited_once()
        self.assertFalse(self.forum.group["topics"])

    async def test_migration_rejects_destination_reserved_by_other_project(self):
        from bot.group_migration import reserve
        from core.telegram_settings import save_forum
        await self.plain_origin()
        other = dict(chat=-100778, project="b"*64, key="other", topics={})
        save_forum(self.gate, 42, self.scope, other)
        with self.assertRaises(DesktopError):
            reserve(self.forum, 42, other["chat"])
        self.assertNotIn("migration", self.forum.group)
        reserve(self.forum, 42, -100777)
        with self.assertRaises(DesktopError):
            save_forum(self.gate, 42, self.scope, dict(other, chat=-100777))
        self.bot.create_forum_topic.assert_not_called()

    async def test_group_menu_member_only_help_and_revocation(self):
        from telegram import BotCommandScopeChatMember
        scope = BotCommandScopeChatMember(self.info.id, 42)
        await self.authorize()
        from bot.i18n import GROUP_COMMANDS, menu
        self.assertEqual(self.bot.set_my_commands.await_count, 3)
        for code in ("pt", "en", ""):
            kwargs = dict(language_code=code) if code else {}
            self.bot.set_my_commands.assert_any_await(menu(GROUP_COMMANDS, code or "pt"), scope=scope, **kwargs)
        args = self.bot.set_my_commands.await_args
        self.assertEqual({c.command for c in args.args[0]},
                         {"modo", "atualizar", "historico", "status", "limites", "modelo", "esforco", "conta",
                          "vincular", "ajuda", "liberar", "acompanhar", "cancelar_aviso"})
        before = len(self.sent)
        for cmd in ("/account", "/usage", "/help"):
            await self.group(cmd, uid=43)
        self.assertEqual(len(self.sent), before)
        await self.group("/help@synthetic_bot", topic=None)
        help_msg = list(self.sent.values())[-1]
        self.assertTrue(help_msg["protect_content"])
        self.assertIn("/limites", help_msg["text"])
        self.assertNotIn("/contas", help_msg["text"])
        en = self.incoming("/ajuda@synthetic_bot", topic=None)
        en.effective_user.language_code = "en-US"
        await self.dispatch_group(en)
        self.assertIn("/usage", list(self.sent.values())[-1]["text"])
        self.assertNotIn("/accounts", help_msg["text"])
        self.forum = self.data["forum"] = Forum(self.bot, self.service)
        page = await self.command("/topicos")
        self.assertEqual(self.bot.set_my_commands.await_count, 6)
        review = await self.click(self.keys(await self.group_settings(page))["🔓 Desvincular grupo"])
        await self.click(self.keys(review)["Desvincular"])
        self.assertEqual(self.bot.delete_my_commands.await_count, 3)
        self.bot.delete_my_commands.assert_any_await(scope=scope)
        for code in ("pt", "en"):
            self.bot.delete_my_commands.assert_any_await(scope=scope, language_code=code)

    async def test_usage_is_local_and_rate_limited(self):
        session = await self.create()
        limits = NS(text="5h · 77% disponível", remaining=(77, 61))
        with patch("bot.topic.selected_limits", AsyncMock(return_value=limits)) as get:
            await self.group("/usage@synthetic_bot")
            msg = list(self.sent.values())[-1]
            self.assertEqual(msg["message_thread_id"], 12)
            self.assertIn("77%", msg["text"])
            self.assertIn(session.service.route.title, msg["text"])
            self.assertNotIn("@", msg["text"])
            await self.group("/usage")
            get.assert_awaited_once_with(session.service, 42, self.scope, session.view, session.service.route)
            self.assertIn("Aguarde", list(self.sent.values())[-1]["text"])

    async def test_request_uses_topic_creation_message(self):
        await self.authorize()
        await self.enter()
        update = self.incoming("/vincular", topic=33)
        update.message.reply_to_message = NS(message_id=33, chat_id=self.info.id,
                                             forum_topic_created=NS(name="Equipe Azul"))
        await self.dispatch_group(update)
        page = await self.command("/topicos")
        preview = await self.click(self.keys(page)["🔗 Vincular ao tópico · Equipe Azul"])
        self.assertIn("Vincular ao tópico · Equipe Azul", self.keys(preview))

    async def test_directory_search_and_filter_across_104_topics(self):
        from bot.telegram_rich import content
        await self.create()
        row = self.forum.group["topics"]["12"]
        topics = {}
        for i in range(104):
            num = 100+i
            saved = dict(row["saved"], thread_id=f"item-{i}")
            topics[str(num)] = dict(version=str(i), saved=saved, pin=None)
            self.forum.topic_names[num] = f"Ações de revisão {i}" if i >= 94 else f"Conversa {i}"
        topics["203"].update(recovery={"turn": "a"}, audit=dict(count=102, total=1529, retry=1234))
        self.forum.save(42, dict(self.forum.group, topics=topics))
        page = await self.command("/topicos")
        html = content(page.args[0])
        self.assertIn("Página 1 de 13", page.args[0])
        self.assertIn("<table bordered striped>", html)
        self.assertIn("102/1529 turnos", html.split("<details>")[1])
        self.assertIn("aguardando nova tentativa", html.split("<details>")[0])
        self.assertNotIn("🔓 Desvincular grupo", self.keys(page))
        await self.click(self.keys(page)["🔎 Pesquisar"])
        page = await self.command("REVISAO acoes")
        self.assertIn("10 de 104", page.args[0])
        page = await self.click(self.keys(page)["➡️ Próximos"])
        self.assertIn("Página 2 de 2", page.args[0])
        self.assertIn("Ações de revisão 103", page.args[0])
        self.assertLessEqual(len(page.kwargs["reply_markup"].inline_keyboard), 8)
        choices = await self.click(self.keys(page)["🛠 Gerenciar vínculos"])
        self.assertFalse(any("Desvincular" in k for k in self.keys(choices)))
        item = await self.click(next(v for k, v in self.keys(choices).items() if "revisão 103" in k))
        self.assertIn("Ações de revisão 103", item.args[0])
        self.assertNotIn("👤 Atualizar conta", self.keys(item))
        self.assertIn("🔓 Desvincular tópico", self.keys(item))
        page = await self.click(self.keys(item)["↩️ Voltar à lista"])
        self.assertIn("Página 2 de 2", page.args[0])
        self.assertIn("10 de 104", page.args[0])
        choices = await self.click(self.keys(page)["🎛 Filtros"])
        accounts = await self.click(self.keys(choices)["👤 Por conta"])
        page = await self.click(self.keys(accounts)[self.service.route.title])
        self.assertIn("10 de 104", page.args[0])
        choices = await self.click(self.keys(page)["🎛 Filtros"])
        result = await self.click(self.keys(choices)["📚 Histórico pendente"])
        self.assertIn("1 de 104", result.args[0])
        self.assertIn("Ações de revisão 103", result.args[0])
        self.assertNotIn("Ações de revisão 102", result.args[0])
        page = await self.click(self.keys(result)["✖️ Limpar filtros"])
        choices = await self.click(self.keys(page)["🎛 Filtros"])
        with patch("bot.topic_directory.writer_in_use", side_effect=lambda tid: tid == "item-101"):
            result = await self.click(self.keys(choices)["🔒 Em uso"])
        self.assertIn("1 de 104", result.args[0])
        self.assertIn("Ações de revisão 101", result.args[0])
        self.b.start_turn.assert_not_called()

    async def test_directory_stale_item_cannot_manage_replacement(self):
        await self.create()
        page = await self.command("/topicos")
        choices = await self.click(self.keys(page)["🛠 Gerenciar vínculos"])
        action = next(v for k, v in self.keys(choices).items() if k.startswith("💬 Original · "))
        group = self.forum.group
        row = dict(group["topics"]["12"], version="replacement")
        self.forum.save(42, dict(group, topics={"12": row}))
        with self.assertRaises(DesktopError):
            await self.click(action)
        self.assertEqual(self.forum.load(42)["topics"]["12"], row)

    async def test_directory_links_only_visible_group_topics(self):
        self.info.id = -1000000000222
        await self.group("/vincular", topic=None, chat=self.info.id)
        page = await self.command("/topicos")
        await self.click(self.keys(page)["🔐 Autorizar no PC"])
        await self.enter()
        page = await self.command("/topicos")
        preview = await self.click(self.keys(await self.new_topic(page))["➕ Criar tópico da conversa"])
        await self.click(self.keys(preview)["Criar tópico"])
        page = await self.command("/topicos")
        links = await self.click(self.keys(page)["↗️ Abrir tópico"])
        rows = links.kwargs["reply_markup"].inline_keyboard
        self.assertEqual(rows[0][0].url, "https://t.me/c/222/12")
        self.assertIsNone(rows[0][0].callback_data)
        self.assertEqual(len(rows), 2)
        self.b.start_turn.assert_not_called()

    async def test_directory_legacy_titles_from_bound_account_only(self):
        await self.create()
        group = self.forum.group
        row = dict(group["topics"]["12"])
        row.pop("name_box", None)
        self.forum.save(42, dict(group, topics={"12": row}))
        self.forum = self.data["forum"] = Forum(self.bot, self.service)
        self.ctx.user_data.clear()
        page = await self.command("/topicos")
        route = self.service.route
        original = self.b.call
        async def metadata(method, params):
            self.assertNotIn(method, ("thread/read", "thread/turns/list", "turn/start"))
            return await original(method, params)
        page = await self.group_settings(page, "📚 Históricos e nomes")
        with patch.object(self.b, "call", side_effect=metadata):
            page = await self.click(self.keys(page)["🔄 Buscar nomes no Codex"])
        self.assertIn("💬 Original", page.args[0])
        self.assertEqual(route, self.service.route)
        self.assertNotIn("Original", str(preferences(self.gate, 42, self.scope)))
        self.assertEqual(self.forum.group["topics"]["12"]["saved"], row["saved"])
        self.b.start_turn.assert_not_called()

    async def test_directory_encrypted_rename_survives_restart(self):
        import os
        if os.name != "nt":
            self.skipTest("DPAPI do Windows")
        await self.create()
        update = self.incoming(None)
        update.message.forum_topic_edited = NS(name="Equipe Azul & <teste>")
        await self.dispatch_group(update)
        self.assertNotIn("Equipe Azul", str(preferences(self.gate, 42, self.scope)))
        self.forum = self.data["forum"] = Forum(self.bot, self.service)
        page = await self.command("/topicos")
        self.assertIn("💬 Equipe Azul & <teste>", page.args[0])
        from bot.telegram_rich import content
        self.assertIn("Equipe Azul &amp; &lt;teste&gt;", content(page.args[0]))
        self.assertFalse(self.forum.sessions)

    async def test_renamed_topic_across_panels(self):
        await self.create()
        update = self.incoming(None)
        update.message.forum_topic_edited = NS(name="Equipe   Azul")
        await self.dispatch_group(update)
        page = await self.command("/topicos")
        self.assertIn("💬 Equipe Azul", page.args[0])
        self.assertIn("Conversa · Original", page.args[0])
        await self.group("/account")
        message = list(self.sent.values())[-1]
        self.assertEqual(message["chat_id"], self.info.id)
        self.assertIn("💬 Equipe Azul", message["text"])
        self.assertNotIn("Tópico 12", message["text"])
        self.forum.reset()
        self.assertFalse(self.forum.topic_names)

    async def test_account_scoped_private_confirmation(self):
        first = await self.create()
        await self.service.permission(42, self.service.routes(42)[0], True)
        saved = self.forum.group["topics"]["12"]["saved"]
        original = self.service.route
        await self.group("/account")
        group = list(self.sent.values())[-1]
        self.assertEqual(group["chat_id"], self.info.id)
        self.assertNotIn("@", group["text"])
        code = self.private_account_code()
        page = await self.click(code)
        review = await self.click(self.keys(page)[self.service.routes(42)[0].title])
        self.assertIs(first, self.forum.sessions[12])
        confirm = self.keys(review)["✅ Confirmar troca"]
        await self.click(confirm)
        await self.click(confirm)
        self.assertEqual(self.service.route, original)
        self.assertEqual(self.forum.sessions[12].service.route.number, 1)
        updated = self.forum.group["topics"]["12"]["saved"]
        self.assertEqual(updated["tree"], saved["tree"])
        self.assertNotEqual(updated["account"], saved["account"])
        with self.assertRaises(DesktopError):
            await self.click(code)
        self.a.start_turn.assert_not_called()
        self.b.start_turn.assert_not_called()

    async def test_plain_menu_and_group_lock(self):
        from telegram import BotCommandScopeChatMember
        from bot.access import authorize
        await self.plain_origin()
        self.info.is_forum = False
        await self.group("/account", topic=None)
        self.assertIsNone(list(self.sent.values())[-1]["message_thread_id"])
        self.update.callback_query = None
        self.message.text = "/lock"
        with patch("bot.access.AccessGate", return_value=self.gate), self.assertRaises(ApplicationHandlerStop):
            await authorize(self.update, self.ctx)
        self.bot.delete_my_commands.assert_any_await(scope=BotCommandScopeChatMember(self.info.id, 42))

    async def test_local_unpair_removes_group_menu(self):
        import run
        from telegram import BotCommandScopeChatMember
        await self.authorize()
        with patch.object(run, "AccessGate", return_value=self.gate), patch("telegram.Bot", return_value=AsyncMock()) as bot:
            await run.unpair_local()
            bot.return_value.__aenter__.return_value.delete_my_commands.assert_any_await(
                scope=BotCommandScopeChatMember(self.info.id, 42))
        self.assertIsNone(self.gate.paired_user_id())

    async def test_menu_retry_only_for_verified_owner(self):
        self.bot.set_my_commands.side_effect = NetworkError("offline")
        await self.authorize()
        self.bot.set_my_commands.side_effect = None
        await self.command("/topicos")
        self.bot.set_my_commands.assert_awaited_once()
        self.forum.menu_due = 0
        await self.command("/topicos")
        self.assertEqual(self.bot.set_my_commands.await_count, 4)
        self.bot.get_chat_member_count.return_value = 3
        await self.group("/help")
        self.assertIsNone(self.forum.group)
        self.assertEqual(self.bot.delete_my_commands.await_count, 3)

    async def priority_menu(self):
        await self.group("/account")
        return await self.click(self.private_account_code())

    def private_account_code(self):
        return f"ga:{self.info.id}:12:{self.forum.sessions[12].version}"

    async def topic_button(self, label):
        mid = max(self.sent)
        code = self.keys(NS(kwargs=self.sent[mid]))[label]
        await self.callback(mid, code)
        return mid, code

    async def test_global_topic_opt_in_and_reconfirm(self):
        from core.telegram_settings import global_account, set_global_account
        original = await self.create()
        await self.service.permission(42, self.service.routes(42)[0], True)
        a, b = self.service.routes(42)
        set_global_account(self.gate, 42, a, None)
        self.assertIs(await original.prioritize(), original)
        await self.group("/conta")
        await self.topic_button("🌐 Seguir global")
        await self.topic_button("✅ Seguir global")
        source = await self.group("teste")
        selected = self.forum.sessions[12]
        self.assertEqual(selected.service.route, a)
        self.assertEqual(selected.saved["tree"], original.saved["tree"])
        nonce, mid = selected.pending[:2]
        set_global_account(self.gate, 42, b, global_account(self.gate, 42, self.scope))
        await self.callback(mid, "topic:" + nonce + ":send", source)
        changed = self.forum.sessions[12]
        self.assertEqual(changed.service.route, b)
        self.assertIsNotNone(changed.pending)
        self.a.start_turn.assert_not_called()
        self.b.start_turn.assert_not_called()
        await self.group("/conta")
        await self.topic_button("📌 Manter a conta atual")
        self.assertFalse(self.forum.group["topics"]["12"].get("follow_global"))

    async def test_local_switch_on_exhaustion_and_fixed(self):
        first = await self.create()
        await self.service.permission(42, self.service.routes(42)[0], True)
        await self.group("/account")
        text = self.sent[max(self.sent)]["text"]
        self.assertIn("✅ Modo atual\n📌 Conta fixa", text)
        self.assertIn("A cada pedido, escolhe a conta mais prioritária com saldo.", text)
        self.assertIn("Só troca se o saldo de 5h ou semanal zerar.", text)
        await self.topic_button("🔄 Trocar ao esgotar")
        mid, code = await self.topic_button("✅ Ativar nesta conversa")
        row = self.forum.group["topics"]["12"]
        self.assertTrue(row["exhausted"])
        await self.callback(mid, code)
        self.assertEqual(row, self.forum.group["topics"]["12"])
        await self.group("com saldo")
        self.assertEqual(self.forum.sessions[12].service.route.number, 2)
        self.b.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 100
        await self.group("sem saldo")
        self.assertEqual(self.forum.sessions[12].service.route.number, 1)
        self.assertEqual(self.forum.sessions[12].saved["tree"], first.saved["tree"])
        await self.group("/account")
        text = self.sent[max(self.sent)]["text"]
        self.assertIn("✅ Modo atual\n🔄 Trocar ao esgotar", text)
        self.assertLess(text.index("📌 Manter a conta atual"), text.index("⚡ Sempre usar"))
        await self.topic_button("📌 Manter a conta atual")
        self.assertFalse(self.forum.group["topics"]["12"]["priority"])
        self.assertEqual(self.service.route.number, 2)
        self.a.start_turn.assert_not_called()
        self.b.start_turn.assert_not_called()

    async def test_local_manual_account_and_replay(self):
        first = await self.create()
        await self.service.permission(42, self.service.routes(42)[0], True)
        count = len(self.sent)
        await self.group("/account")
        self.assertEqual(len(self.sent), count + 1)
        await self.topic_button(self.service.routes(42)[0].title)
        mid, code = await self.topic_button("✅ Confirmar troca")
        updated = self.forum.sessions[12]
        self.assertEqual(updated.service.route.number, 1)
        self.assertEqual(updated.saved["tree"], first.saved["tree"])
        await self.callback(mid, code)
        self.assertIs(self.forum.sessions[12], updated)
        self.assertEqual(self.service.route.number, 2)

    async def test_priority_topic_sorts_granted_accounts_before_paging(self):
        from core.usage_profiles import read_catalog, write_catalog
        await self.create()
        await self.service.permission(42, self.service.routes(42)[0], True)
        catalog = read_catalog(self.gate, 42, self.scope)
        server = self.sessions["3"*32] = menu.fixtures.Server("B", self.root)
        server.user = "third"
        identity = await menu.fixtures.login(server)
        tag = menu.fixtures.identify(self.gate, 42, identity)
        catalog[tag] = dict(profile="3"*32, label=identity.label, kind=identity.workspace_type)
        write_catalog(self.gate, 42, self.scope, catalog)
        await self.service.permission(42, self.service.routes(42)[2], True)
        self.data["account_order"] = self.scope, False
        server.data["rateLimitsByLimitId"]["codex"]["primary"]["resetsAt"] = int(time.time()) + 1200
        buttons = list(self.keys(await self.priority_menu()))
        first, _, third = self.service.routes(42)
        self.assertLess(buttons.index(third.title), buttons.index(first.title))
        self.assertEqual(self.forum.sessions[12].service.route.number, 2)

    async def test_priority_topic_isolated_and_reconfirms(self):
        first = await self.create()
        await self.service.permission(42, self.service.routes(42)[0], True)
        original = first.saved
        self.a.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 1
        page = await self.priority_menu()
        review = await self.click(self.keys(page)["⚡ Sempre usar a mais prioritária"])
        await self.click(self.keys(review)["✅ Ativar nesta conversa"])
        await self.group("/conta")
        self.assertIn("✅ Modo atual\n⚡ Sempre usar a mais prioritária", self.sent[max(self.sent)]["text"])
        source = await self.group("pedido")
        selected = self.forum.sessions[12]
        self.assertEqual(selected.saved["tree"], original["tree"])
        self.assertEqual(selected.service.route.number, 1)
        self.assertEqual(self.service.route.number, 2)
        self.assertTrue(preferences(self.gate, 42, self.scope)["forum"]["topics"]["12"]["priority"])
        nonce, mid = selected.pending[:2]
        self.a.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 99
        await self.callback(mid, "topic:" + nonce + ":send", source)
        new = self.forum.sessions[12]
        self.assertEqual(new.service.route.number, 2)
        self.assertIsNotNone(new.pending)
        self.assertIn("prioridade mudou", self.sent[new.pending[1]]["text"])
        self.assertIsNone(selected.pending)
        self.a.start_turn.assert_not_called()
        self.b.start_turn.assert_not_called()
        await self.click(self.keys(await self.priority_menu())["📌 Manter a conta atual"])
        self.assertFalse(self.forum.group["topics"]["12"]["priority"])

    async def test_priority_after_topic_reply_preserves_single_send(self):
        await self.create()
        await self.service.permission(42, self.service.routes(42)[0], True)
        self.a.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 95
        review = await self.click(self.keys(await self.priority_menu())["⚡ Sempre usar a mais prioritária"])
        await self.click(self.keys(review)["✅ Ativar nesta conversa"])
        original = await self.group("teste")
        session = self.forum.sessions[12]
        nonce, mid = session.pending[:2]

        async def complete(tid, client, text):
            self.b.turn["items"] = [
                {"type": "userMessage", "clientId": client, "content": [{"type": "text", "text": text}]},
                {"type": "agentMessage", "phase": "final_answer", "text": "Resposta do pedido"}]
            self.a.turn.update(self.b.turn)
            self.a.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 1
            self.b.thread["status"] = {"type": "notLoaded"}
            self.b.thread.pop("canAcceptDirectInput", None)
            return "new-turn"

        self.b.start_turn.side_effect = complete
        await self.callback(mid, f"topic:{nonce}:send", original)
        await self.drain()
        self.assertEqual(self.forum.sessions[12].service.route.number, 1)
        self.assertEqual(self.service.route.number, 2)
        self.assertEqual(sum("Resposta do pedido" in m["text"] for m in self.sent.values()), 1)
        self.b.start_turn.assert_awaited_once()
        self.a.start_turn.assert_not_called()

    async def test_group_account_other_tree_rejected(self):
        first = await self.create()
        await self.service.permission(42, self.service.routes(42)[0], True)
        self.a.thread["sessionId"] = "different"
        await self.group("/account")
        page = await self.click(self.private_account_code())
        with self.assertRaises(DesktopError):
            await self.click(self.keys(page)[self.service.routes(42)[0].title])
        self.assertIs(self.forum.sessions[12], first)
        self.a.start_turn.assert_not_called()

    async def test_migration_permission_notice_retry_and_recovery(self):
        from bot.group_migration import notify
        saved = await self.plain_origin()
        original = self.bot.get_chat_member.side_effect
        def missing(chat, uid):
            row = original(chat, uid)
            if uid == self.bot.id:
                row.can_pin_messages = row.can_manage_topics = False
            return row
        self.bot.get_chat_member.side_effect = missing
        await self.group("/refresh", topic=17)
        notice = list(self.sent.values())[-1]
        self.assertEqual(notice["chat_id"], 42)
        self.assertTrue(notice["protect_content"])
        for label in ("Fixar mensagens", "Gerenciar tópicos", "Administradores", "/topicos"):
            self.assertIn(label, notice["text"])
        count = len(self.sent)
        await notify(self.forum, 42)
        self.assertEqual(len(self.sent), count)
        page = await self.click(notice["reply_markup"].inline_keyboard[0][0].callback_data)
        retry = self.keys(page)["🔄 Verificar permissões"]
        self.assertEqual(self.forum.group["topics"]["1"]["saved"], saved)
        self.bot.create_forum_topic.assert_not_called()
        self.bot.get_chat_member.side_effect = original
        page = await self.click(retry)
        self.assertIn("Migrar grupo", page.args[0])
        await notify(self.forum, 42)
        await notify(self.forum, 42)
        self.assertEqual(len(self.sent), count+1)
        self.bot.create_forum_topic.assert_not_called()

    async def test_topic_card_identifies_topic_and_creation(self):
        await self.create()
        page = await self.command("/topicos")
        self.assertIn("1 tópico vinculado", page.args[0])
        self.assertIn("\n\n💬 Original\n👤 Conta 2", page.args[0])
        self.assertNotIn("ID do tópico", page.args[0])
        picker = await self.click(self.keys(await self.new_topic(page))["🔎 Buscar conversa"])
        self.assertIn("Cada uma terá seu próprio tópico", picker.args[0])
        self.assertIn("🕓 Listar recentes", self.keys(picker))

    async def test_missing_admin_without_permission_attributes(self):
        await self.plain_origin()
        original = self.bot.get_chat_member.side_effect
        self.bot.get_chat_member.side_effect = lambda chat, uid: (
            NS(user=NS(id=uid), status="member") if uid == self.bot.id else original(chat, uid))
        page = await self.command("/topicos")
        self.assertIn("Adicionar como administrador", page.args[0])
        self.assertIn("Gerenciar tópicos", page.args[0])
        self.assertIn("migration", self.forum.group)
        self.bot.create_forum_topic.assert_not_called()

    async def test_default_and_reverse_settings_are_independent(self):
        await self.create()
        first = self.forum.group["topics"]["12"]
        page = await self.command("/topicos")
        self.assertIn("Trabalho", page.args[0])
        self.assertNotIn("-100222", page.args[0])
        page = await self.click(self.keys(await self.admin(page))["👤 Conta padrão do grupo"])
        page = await self.click(self.keys(page)[self.service.routes(42)[1].title])
        await self.click(self.keys(page)["✅ Usar como padrão"])
        page = await self.click(self.keys(await self.admin())["⚙️ Sincronização · Assistida"])
        page = await self.click(self.keys(page)["📲 Novos tópicos → Codex"])
        page = await self.click(self.keys(page)["Automática"])
        await self.click(self.keys(page)["Confirmar"])
        self.assertEqual(self.forum.group["reverse"], "auto")
        self.assertEqual(self.forum.group["sync"], "assist")
        self.assertEqual(self.forum.group["topics"]["12"], first)

    async def exclusive_fixture(self):
        from contextlib import asynccontextmanager
        from core.telegram_settings import rename
        await self.authorize()
        await self.service.permission(42, self.service.routes(42)[0], True)
        from core.usage_profiles import list_accounts
        self.accounts = list_accounts(self.gate, 42, self.scope)
        for server, account, nick in zip((self.a, self.b), self.accounts, ("Casa", "Trabalho")):
            rename(self.gate, 42, self.scope, account, nick)
            original = server.call

            async def empty(method, params, original=original):
                if method == "thread/turns/list":
                    return dict(data=[])
                return await original(method, params)
            self.enterContext(patch.object(server, "call", empty))

        async def create(project, name, reserve):
            self.assertEqual(project, self.root)
            server = {"Casa":self.a, "Trabalho":self.b}[name]
            tid = "new-" + name
            server.thread.update(id=tid, sessionId=tid, name=name)
            reserve(tid)
            return tid

        self.native = NS(create_topic_thread=AsyncMock(side_effect=create))

        @asynccontextmanager
        async def connector(*, allow_input):
            self.assertTrue(allow_input)
            yield self.native

        self.service.connector = connector

    async def exclusive_page(self, group=True):
        parent = await self.admin() if group else await self.command("/chats")
        button = "🔒 Tópicos exclusivos por conta" if group else "🔒 Conversas exclusivas"
        return await self.click(self.keys(parent)[button])

    async def test_exclusive_batch_reopen_and_locked_actions(self):
        from bot.exclusive import bind
        from bot.group_commands import choose
        await self.exclusive_fixture()
        selected = self.service.route
        self.bot.create_forum_topic.side_effect = [NS(message_thread_id=12), NS(message_thread_id=13)]
        page = await self.exclusive_page()
        review = await self.click(self.keys(page)["➕ Todas as contas restantes · 2"])
        self.native.create_topic_thread.assert_not_called()
        code = self.keys(review)["✅ Criar ou vincular tópicos"]
        result = await self.click(code)
        self.assertIn("Vinculados · 2", result.args[0])
        self.assertIsNone(await self.click(code))
        self.assertEqual(self.service.route, selected)
        self.assertEqual({c.kwargs["name"] for c in self.bot.create_forum_topic.await_args_list}, {"Casa","Trabalho"})
        self.forum = self.data["forum"] = Forum(self.bot, self.service)
        group = self.forum.load(42)
        for number in (12,13):
            session = self.forum.session(42, group, number)
            await session.restore()
            row = session.service.route
            self.assertEqual(session.tid, "new-" + row.name)
            self.assertFalse(await bind(self.forum, 42, group["key"], row, row.title))
            await self.group("/account", topic=number)
            self.assertIn("Conversa exclusiva", list(self.sent.values())[-1]["text"])
            with self.assertRaises(DesktopError):
                self.forum.set_priority(42, group["key"], number, session.version, True)
            with self.assertRaises(DesktopError):
                await choose(self.update, self.ctx, self.info.id, number, session.version)
        self.assertEqual(self.native.create_topic_thread.await_count, 2)
        self.assertEqual(self.bot.create_forum_topic.await_count, 2)
        self.a.start_turn.assert_not_called()
        self.b.start_turn.assert_not_called()

    async def test_exclusive_private_locked_on_exhaustion_and_other_route(self):
        from core.telegram_settings import set_switch, rename
        from bot.conversation_accounts import uses_priority
        await self.exclusive_fixture()
        page = await self.exclusive_page(False)
        review = await self.click(self.keys(page)["Criar · Casa · Pessoal"])
        history = await self.click(self.keys(review)["✅ Criar ou abrir no privado"])
        self.assertIn("Exclusiva desta conta", history.args[0])
        self.assertNotIn("⚡ Sempre usar a mais prioritária", self.keys(history))
        view = self.ctx.user_data["link"]
        route = self.service.route
        set_switch(self.gate, 42, self.scope, route.project_key, True)
        self.a.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 100
        self.assertIsNone(await self.service.replacement(42, view))
        with self.assertRaises(DesktopError):
            uses_priority(self.service, 42, view, True)
        rename(self.gate, 42, self.scope, self.accounts[0], "Novo")
        await self.service.choose(42, self.service.routes(42)[1])
        with self.assertRaisesRegex(DesktopError, "exclusiva"):
            await self.service.history(42, view.thread_id)
        with self.assertRaisesRegex(DesktopError, "exclusiva"):
            await self.service.send(42, view, "proibido")
        self.assertFalse(self.service.outbox.busy())
        again = await self.exclusive_page(False)
        review = await self.click(self.keys(again)["Abrir · Novo · Pessoal"])
        await self.click(self.keys(review)["✅ Criar ou abrir no privado"])
        self.assertEqual(self.ctx.user_data["link"].thread_id, view.thread_id)
        self.assertEqual((await self.service.topic_candidates(42))[0], [])
        self.native.create_topic_thread.assert_awaited_once()
        self.b.start_turn.assert_not_called()

    async def test_exclusive_alias_renames_original_and_topic_with_retry(self):
        from bot.exclusive import bind, sync_names
        from bot.account_names import finish_alias
        from bot.desktop_panels import panel
        await self.exclusive_fixture()
        row = self.service.routes(42)[0]
        key = self.forum.group["key"]
        await bind(self.forum, 42, key, row, row.title)
        saved = self.forum.group["topics"]["12"]["saved"]

        async def apply(project, tid, name, guard):
            guard()
            self.assertEqual(tid, saved["thread_id"])
            self.assertEqual(project, self.root)
            self.a.thread["name"] = name

        self.native.rename_exclusive = AsyncMock(side_effect=apply)
        self.bot.edit_forum_topic.side_effect = NetworkError("offline")
        await finish_alias(self.update, self.ctx, panel, self.scope, self.accounts[0], "Nova Casa")
        self.assertEqual(self.a.thread["name"], "Nova Casa")
        self.assertTrue(preferences(self.gate, 42, self.scope)["exclusive_renames"])
        self.bot.edit_forum_topic.side_effect = None
        self.forum = Forum(self.bot, self.service)
        self.assertFalse(await sync_names(self.forum, 42))
        self.bot.edit_forum_topic.assert_awaited_with(chat_id=self.info.id, message_thread_id=12, name="Nova Casa")
        self.assertIn("Nova Casa", self.bot.edit_message_text.await_args.kwargs["text"])
        self.assertEqual(saved, self.forum.group["topics"]["12"]["saved"])
        self.native.rename_exclusive.assert_awaited_once()
        self.assertFalse(await sync_names(self.forum, 42))
        self.assertEqual(self.bot.edit_forum_topic.await_count, 2)
        self.a.start_turn.assert_not_called()
        self.b.start_turn.assert_not_called()

    async def test_status_exclusive_manual_name_wins_over_alias(self):
        from bot.exclusive import bind, sync_names
        from core.telegram_settings import rename
        await self.exclusive_fixture()
        route = self.service.routes(42)[0]
        await bind(self.forum, 42, self.forum.group["key"], route, route.title)
        self.forum.remember_name(42, 12, "Meu título", edited=True)
        rename(self.gate, 42, self.scope, self.accounts[0], "Outro")
        self.native.rename_exclusive = AsyncMock(side_effect=lambda project, tid, name, guard:
                                                 self.a.thread.update(name=name))
        self.assertFalse(await sync_names(self.forum, 42))
        self.assertEqual(self.a.thread["name"], "Outro")
        self.assertEqual(self.forum.topic_name(12), "Meu título")
        self.bot.edit_forum_topic.assert_not_called()

    async def test_exclusive_rename_waits_until_idle_and_uses_latest_alias(self):
        from bot.exclusive import prepare, sync_names
        from core.telegram_settings import rename
        await self.exclusive_fixture()
        row = self.service.routes(42)[0]
        await prepare(self.service, 42, row, row.title)
        self.writer.return_value = True
        rename(self.gate, 42, self.scope, self.accounts[0], "Outra")
        self.native.rename_exclusive = AsyncMock()
        self.assertTrue(await sync_names(self.forum, 42))
        self.native.rename_exclusive.assert_not_called()
        self.writer.return_value = False
        rename(self.gate, 42, self.scope, self.accounts[0], None)
        self.native.rename_exclusive.side_effect = lambda project, tid, name, guard: self.a.thread.update(name=name)
        self.assertFalse(await sync_names(self.forum, 42))
        self.assertEqual(self.a.thread["name"], "Conta 1")
        self.bot.edit_forum_topic.assert_not_called()

    async def test_exclusive_uncertain_telegram_does_not_duplicate(self):
        from bot.exclusive import bind
        await self.exclusive_fixture()
        row = self.service.routes(42)[0]
        key = self.forum.group["key"]
        self.bot.create_forum_topic.side_effect = NetworkError("offline")
        with self.assertRaises(NetworkError):
            await bind(self.forum, 42, key, row, row.title)
        with self.assertRaisesRegex(DesktopError, "incerta"):
            await bind(self.forum, 42, key, row, row.title)
        self.native.create_topic_thread.assert_awaited_once()
        self.bot.create_forum_topic.assert_awaited_once()

    async def test_exclusive_unconfirmed_creation_is_not_retried(self):
        from bot.exclusive import prepare
        await self.exclusive_fixture()
        route = self.service.routes(42)[0]
        self.native.create_topic_thread.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            await prepare(self.service, 42, route, route.title)
        with self.assertRaisesRegex(DesktopError, "sem ID"):
            await prepare(self.service, 42, route, route.title)
        self.native.create_topic_thread.assert_awaited_once()

    async def test_reverse_assist_create_replay_and_reopen(self):
        from bot.topic_origin import respond
        from bot.topic_sync import configure
        await self.authorize()
        key = self.forum.group["key"]
        configure(self.forum, 42, key, "manual", self.service)
        update = self.incoming(None)
        update.message.forum_topic_created = NS(name="Uma ideia")
        await self.dispatch_group(update)
        prompt = list(self.sent.values())[-1]
        self.assertEqual(prompt["chat_id"], 42)
        yes = prompt["reply_markup"].inline_keyboard[0][0].callback_data
        self.assertFalse(self.forum.group["topics"])
        self.b.thread.update(id="new", sessionId="new", name="Uma ideia")
        original = self.b.call

        async def empty(method, params):
            if method in ("thread/list", "thread/turns/list"):
                return dict(data=[])
            return await original(method, params)

        async def create(project, name, reserve):
            self.assertEqual(project, self.root)
            self.assertEqual(name, "Uma ideia")
            reserve("new")
            return "new"

        from contextlib import asynccontextmanager
        native = NS(create_topic_thread=AsyncMock(side_effect=create))

        @asynccontextmanager
        async def connector(*, allow_input):
            self.assertTrue(allow_input)
            yield native

        self.service.connector = connector
        with patch.object(self.b, "call", empty):
            result = await respond(self.forum, 42, yes)
            self.assertIn("vinculado", result)
            with self.assertRaises(DesktopError):
                await respond(self.forum, 42, yes)
            self.forum = self.data["forum"] = Forum(self.bot, self.service)
            await self.dispatch_group(update)
            await self.group("/refresh")
            self.assertIn("primeira mensagem", list(self.sent.values())[-1]["text"])
            self.assertNotIn("Uma ideia", str(preferences(self.gate, 42, self.scope)))
            self.assertEqual(native.create_topic_thread.await_count, 1)
            self.b.start_turn.assert_not_called()
            self.bot.create_forum_topic.assert_not_called()

    async def test_reverse_auto_owner_only_and_no_double_creation(self):
        from bot.topic_sync import configure
        await self.authorize()
        configure(self.forum, 42, self.forum.group["key"], "manual", self.service, reverse="auto")
        with patch("bot.topic_origin.create", AsyncMock(return_value="ok")) as create:
            for uid, number, title in [(43, 13, "X"), (42, 14, "Outro"), (42, 14, "Outro"), (42, 15, "Original")]:
                update = self.incoming(None, uid=uid, topic=number)
                update.message.forum_topic_created = NS(name=title)
                await self.dispatch_group(update)
            create.assert_awaited_once()
            self.assertEqual(create.await_args.args[3:5], (14, "Outro"))
            self.assertIn("semelhante", list(self.sent.values())[-1]["text"])
            self.bot.get_chat_member_count.return_value = 3
            update = self.incoming(None, topic=16)
            update.message.forum_topic_created = NS(name="Outro")
            await self.dispatch_group(update)
            self.assertIsNone(self.forum.group)
            create.assert_awaited_once()

    async def test_import_pages_collisions_and_changed_title(self):
        from bot.topic_sync import configure
        from bot.topic_import import plan, enqueue, step
        await self.create()
        key = self.forum.group["key"]
        configure(self.forum, 42, key, "assist", self.service)
        self.forum.save(42, dict(self.forum.group, uncertain=["lost"]))
        many = [(str(i), f"Nome {i}", 1) for i in range(50)]
        with patch.object(self.service, "topic_candidates", AsyncMock(side_effect=[
                (many, "next"), ([*many, ("original", "Original", 1), ("lost", "Lost", 1)], None)])):
            rows, summary = await plan(self.forum, 42, self.service, key)
        self.assertEqual(len(rows), 50)
        self.assertIn("Para conferir · 1", summary)
        self.assertIn("Já vinculadas · 1", summary)
        enqueue(self.forum, 42, key, self.forum.group["sync_account"], rows)
        with patch("bot.topic_import.preview", AsyncMock(return_value=[({}, "Alterado", None)])):
            await step(self.forum, 42)
        self.assertEqual(self.forum.group["job"]["skipped"], 1)
        self.assertEqual(len(self.forum.group["job"]["queue"]), 49)
        self.assertEqual(self.bot.create_forum_topic.await_count, 1)

    def test_import_progress_is_checked_count_not_created(self):
        from bot.topic_import import progress
        job = dict(total=102, queue=dict.fromkeys(range(46)), done=28, skipped=0,
                   paused=False, pending=dict.fromkeys(range(28)))
        text = progress(job)
        self.assertIn("55%", text)
        self.assertIn("56 de 102", text)
        self.assertIn("Tópicos criados · 28", text)
        self.assertIn("Pendências · 28", text)
        self.assertIn("Na fila · 46", text)
        self.assertNotIn("Itens do lote", text)
        almost = progress(dict(job, total=500, queue={"last":1}))
        self.assertIn("99%", almost)
        self.assertNotIn("100%", almost)

    async def test_import_live_notice_and_read_only_refresh(self):
        from bot.topic_sync import configure
        from bot.topic_import import step
        await self.authorize()
        key = self.forum.group["key"]
        configure(self.forum, 42, key, "manual", self.service)
        page = await self.click(self.keys(await self.admin())["📥 Importar conversas existentes"])
        start = await self.click(self.keys(page)["📥 Importar todas (1)"], mid=778)
        self.assertIn("Atualização automática", start.args[0])
        self.assertEqual(self.forum.load(42)["job"]["mid"], 778)
        page = await self.click(self.keys(await self.admin())["📥 Gerenciar importação"])
        before = self.forum.load(42)["job"]
        page = await self.click(self.keys(page)["🔄 Atualizar progresso"])
        self.assertEqual(before, self.forum.load(42)["job"])
        self.bot.create_forum_topic.assert_not_called()
        await step(self.forum, 42)
        report = self.bot.edit_message_text.await_args.kwargs
        self.assertEqual((report["chat_id"], report["message_id"]), (42, 778))
        self.assertIn("Concluída · 100%", report["text"])
        self.assertTrue(report["entities"])
        page = await self.click(self.keys(page)["🔄 Atualizar progresso"])
        self.assertIn("já foi encerrado", page.args[0])
        self.assertFalse(self.forum.load(42).get("job"))
        self.bot.create_forum_topic.assert_awaited_once()

    async def test_import_replaces_deleted_or_unprotected_notice(self):
        from bot.topic_import import report
        from telegram.error import BadRequest
        await self.authorize()
        job = dict(total=2, queue={"next":"x"}, done=1, skipped=0, paused=False, mid=999, protected=True)
        self.bot.edit_message_text.side_effect = BadRequest("Message to edit not found")
        new = await report(self.forum, 42, job)
        self.assertNotEqual(new["mid"], 999)
        self.assertTrue(self.sent[new["mid"]]["protect_content"])
        self.assertTrue(self.sent[new["mid"]]["disable_notification"])
        self.bot.edit_message_text.reset_mock()
        fresh = await report(self.forum, 42, dict(new, protected=False))
        self.bot.edit_message_text.assert_not_called()
        self.assertNotEqual(fresh["mid"], new["mid"])
        self.assertEqual(self.sent[fresh["mid"]]["chat_id"], 42)

    async def test_import_panel_pause_resume_timeout_and_restart(self):
        from bot.topic_sync import configure
        from bot.topic_import import step, plan, control
        await self.authorize()
        key = self.forum.group["key"]
        configure(self.forum, 42, key, "manual", self.service)
        page = await self.click(self.keys(await self.admin())["📥 Importar conversas existentes"])
        self.bot.create_forum_topic.assert_not_called()
        await self.click(self.keys(page)["📥 Importar todas (1)"])
        page = await self.click(self.keys(await self.admin())["📥 Gerenciar importação"])
        await self.click(self.keys(page)["⏸ Pausar"])
        await step(self.forum, 42)
        self.bot.create_forum_topic.assert_not_called()
        self.forum = self.data["forum"] = Forum(self.bot, self.service)
        page = await self.click(self.keys(await self.admin())["📥 Gerenciar importação"])
        await self.click(self.keys(page)["▶️ Retomar"])
        self.bot.create_forum_topic.side_effect = NetworkError("timeout")
        await step(self.forum, 42)
        job = self.forum.group["job"]
        self.assertTrue(job["paused"])
        control(self.forum, 42, key, job["token"], "resume")
        await step(self.forum, 42)
        self.assertIsNone(self.forum.group.get("job"))
        self.assertFalse((await plan(self.forum, 42, self.service, key))[0])
        self.bot.create_forum_topic.assert_awaited_once()

    async def test_import_missing_history_and_retry(self):
        from bot.topic_sync import configure
        from bot.topic_import import step, enqueue, plan, control, progress
        from core.conversation_rpc import ConversationRPC, MissingHistory
        from core.desktop_rpc import DesktopError
        error = ConversationRPC.response_error(None, "thread/turns/list", "invalid history for id missing source rollout")
        self.assertIsInstance(error, MissingHistory)
        self.assertNotIsInstance(ConversationRPC.response_error(None, "thread/turns/list", "access denied"), MissingHistory)
        await self.authorize()
        key = self.forum.group["key"]
        configure(self.forum, 42, key, "manual", self.service)
        rows, _ = await plan(self.forum, 42, self.service, key)
        enqueue(self.forum, 42, key, self.forum.group["sync_account"], [("missing", "Teste"), *rows])
        with patch("bot.topic_import.preview", side_effect=error):
            await step(self.forum, 42)
        self.assertFalse(self.forum.group["job"]["paused"])
        await step(self.forum, 42)
        self.bot.create_forum_topic.assert_awaited_once()
        job = self.forum.group["job"]
        self.assertIn("Concluída com pendências", progress(job))
        page = await self.click(self.keys(await self.admin())["📥 Gerenciar importação"])
        detail = await self.click(self.keys(page)["🔎 Ver pendências"])
        self.assertIn("Posições no lote sem arquivo de origem", detail.args[0])
        self.assertTrue(detail.args[0].endswith("\n1"))
        page = await self.click(self.keys(detail)["⬅️ Progresso"])
        self.assertIn("🔄 Tentar novamente apenas as pendentes", self.keys(page))
        control(self.forum, 42, key, job["token"], "retry")
        self.assertEqual(list(self.forum.group["job"]["queue"]), ["missing"])
        with patch("bot.topic_import.preview", side_effect=DesktopError("denied")):
            await step(self.forum, 42)
        self.assertTrue(self.forum.group["job"]["paused"])
        self.bot.create_forum_topic.assert_awaited_once()

    async def test_unlinked_busy_topic_uses_metadata_and_blocks_send(self):
        await self.authorize()
        original = self.b.call

        async def read(method, params):
            if method == "thread/turns/list":
                self.assertEqual(params["itemsView"], "notLoaded")
                return dict(data=[dict(self.b.turn, itemsView="notLoaded", items=[])], nextCursor=None)
            return await original(method, params)

        with patch("bot.topic_sync.occupied", return_value=True), patch.object(self.b, "call", read):
            page = await self.click(self.keys(await self.new_topic())["🔍 Conversas não vinculadas"])
            self.assertIn("Em uso no PC", page.args[0])
            page = await self.click(next(v for k, v in self.keys(page).items() if k.startswith("▫️")))
            page = await self.click(self.keys(page)["Revisar seleção (1)"])
            self.assertIn("envio bloqueado", page.args[0])
            self.bot.create_forum_topic.assert_not_called()
            button = self.keys(page)["Criar tópico"]
            await self.click(button)
            row = self.forum.load(42)["topics"]["12"]
            self.assertIn("recovery", row)
            self.assertEqual(row["saved"]["thread_id"], "original")
            await self.group("teste")
            self.b.start_turn.assert_not_called()
            page = await self.click(self.keys(await self.new_topic())["🔍 Conversas não vinculadas"])
            self.assertIn("não vinculadas · 0", page.args[0])
            self.bot.create_forum_topic.assert_awaited_once()

    async def reserve_pending(self):
        from bot.topic_sync import configure
        from bot.topic_import import step, enqueue, plan
        from core.conversation_rpc import MissingHistory
        await self.authorize()
        key = self.forum.group["key"]
        configure(self.forum, 42, key, "manual", self.service)
        rows, _ = await plan(self.forum, 42, self.service, key)
        enqueue(self.forum, 42, key, self.forum.group["sync_account"], rows)
        self.broken = True
        original = self.b.call

        async def read(method, params):
            if method == "thread/turns/list":
                if params["itemsView"] == "notLoaded":
                    return dict(data=[dict(self.b.turn, itemsView="notLoaded", items=[])], nextCursor=None)
                if self.broken:
                    raise MissingHistory("missing")
                return dict(data=[self.b.turn], nextCursor=None)
            return await original(method, params)
        self.b.call = read
        self.enterContext(patch("bot.topic_recovery.history_stamp", return_value=("file", 1)))
        await step(self.forum, 42)
        page = await self.click(self.keys(await self.admin())["📥 Gerenciar importação"])
        page = await self.click(self.keys(page)["🔒 Criar tópicos das pendentes"])
        self.bot.create_forum_topic.assert_not_called()
        self.assertIn("envio continuará bloqueado", page.args[0])
        await self.click(self.keys(page)["✅ Criar tópicos bloqueados"])
        await step(self.forum, 42)
        self.bot.create_forum_topic.assert_awaited_once()
        row = self.forum.load(42)["topics"]["12"]
        self.assertIn("recovery", row)
        mid = row["pin"]
        msg = self.sent[mid]
        self.assertTrue(msg["protect_content"])
        self.assertIn("envio bloqueado", msg["text"])
        self.assertNotIn("Mensagem original", str(msg))
        self.assertEqual(msg["reply_markup"].inline_keyboard[0][0].text, "🔄 Recuperar")
        return mid, msg["reply_markup"].inline_keyboard[0][0].callback_data

    async def test_recovery_panels_keep_same_revision_and_reject_stale_actions(self):
        from bot.history_audit import update
        await self.reserve_pending()
        row = self.forum.group["topics"]["12"]
        state = dict(done=True, count=1526, total=1526, stamp="a"*64)
        update(self.forum, 42, 12, row, state)
        with patch("bot.topic_recovery.diagnosis", return_value="Leitura pronta"):
            await self.group("/status")
            first = max(self.sent)
            button = self.sent[first]["reply_markup"].inline_keyboard[1][0].callback_data
            await self.group("/topicos@synthetic_bot")
            await self.group("/refresh")
            self.assertIn("Leitura pronta", self.sent[max(self.sent)]["text"])
            self.assertGreater(max(self.sent), first)
        with patch("bot.topic_recovery.attempt", return_value=("Trava", False)) as attempt:
            await self.callback(first, button)
            attempt.assert_awaited_once()
            self.forum.recovery_due.clear()
            update(self.forum, 42, 12, row, dict(state, stamp="b"*64))
            await self.callback(first, button)
            attempt.assert_awaited_once()
            self.assertIn("Liberar envio", self.sent[max(self.sent)]["reply_markup"].inline_keyboard[1][0].text)
        self.b.start_turn.assert_not_called()

    async def test_changed_recovery_shows_progress_until_rechecked(self):
        from bot.history_audit import update, Changed
        mid, button = await self.reserve_pending()
        row = self.forum.group["topics"]["12"]
        update(self.forum, 42, 12, row, dict(done=True, count=1526, total=1526))
        with (patch("bot.topic_recovery.writer_in_use", return_value=False),
              patch("bot.history_audit.inspect_page", side_effect=Changed("mudou"))):
            await self.callback(mid, button)
        pin = self.bot.edit_message_text.await_args.kwargs
        self.assertEqual(pin["message_id"], mid)
        self.assertIn("Progresso", pin["reply_markup"].inline_keyboard[0][0].text)
        self.assertIn("novamente", self.sent[max(self.sent)]["text"])
        self.assertEqual(self.forum.group["topics"]["12"]["audit"], {})
        update(self.forum, 42, 12, row, dict(count=222, total=1529, retry=int(time.time())+375))
        with patch("bot.topic_recovery.recover") as recover:
            await self.callback(mid, button)
            await self.group("/topicos")
            msg = self.sent[max(self.sent)]
            self.assertIn("222 de 1.529", msg["text"])
            self.assertIn("Nova tentativa", msg["text"])
            self.assertEqual(msg["message_thread_id"], 12)
            self.assertNotIn("/topicos", msg["text"])
            progress = msg["reply_markup"].inline_keyboard[0][0].callback_data
            await self.callback(max(self.sent), progress)
            await self.group("/refresh")
            self.assertIn("222 de 1.529", self.sent[max(self.sent)]["text"])
            recover.assert_not_awaited()
        self.b.resume.assert_not_called()
        self.b.start_turn.assert_not_called()

    async def test_topics_command_in_group_guides_owner_without_admin(self):
        await self.create()
        previous = len(self.sent)
        await self.group("/topicos", uid=43)
        await self.group("/topicos@another_bot")
        self.assertEqual(len(self.sent), previous)
        await self.group("/topicos")
        msg = self.sent[max(self.sent)]
        self.assertIn("conversa privada", msg["text"])
        self.assertNotIn("reply_markup", msg)
        self.b.start_turn.assert_not_called()

    async def test_background_history_requires_live_read_and_never_unlocks(self):
        from bot.history_audit import candidates, schedule, AuditTick
        await self.reserve_pending()
        app = NS(bot_data={}, update_queue=asyncio.Queue(), running=False, add_handler=lambda h, group: handlers.append(h))
        handlers = []
        schedule(app, self.forum)
        async def tick():
            try:
                await handlers[0].callback(AuditTick(), self.ctx)
            except ApplicationHandlerStop:
                pass
        with patch("bot.history_audit.inspect_page", return_value=dict(done=True, total=1, count=1)):
            await tick()
            await app.bot_data["history_task"]
            await tick()
        self.forum = self.data["forum"] = Forum(self.bot, self.service)
        group = self.forum.load(42)
        self.assertTrue(group["topics"]["12"]["audit"]["done"])
        self.assertFalse(list(candidates([group])))
        with patch("bot.topic_recovery.writer_in_use", side_effect=DesktopError("synthetic")):
            await self.group("pedido")
        self.assertFalse(self.forum.sessions)
        self.assertFalse(self.watches())
        mid = max(self.sent)
        self.assertIn("Trava não confirmada", self.sent[mid]["text"])
        self.assertTrue(self.sent[mid]["reply_markup"].inline_keyboard)
        with patch("bot.topic_recovery.writer_in_use", return_value=False):
            await self.group("pedido")
        self.assertFalse(self.forum.sessions)
        self.assertFalse(self.watches())
        mid = max(self.sent)
        keyboard = self.sent[mid]["reply_markup"].inline_keyboard
        self.assertEqual([b[0].text for b in keyboard], ["📖 Abrir histórico", "🔓 Liberar envio", "🔍 Ver diagnóstico"])
        with patch("bot.topic_recovery.diagnosis", return_value="diagnóstico") as diagnostic:
            await self.callback(mid+1, keyboard[2][0].callback_data)
            diagnostic.assert_not_awaited()
            await self.callback(mid, keyboard[2][0].callback_data)
            diagnostic.assert_awaited_once()
        with patch("bot.history_audit.inspect_page", return_value=([("Você", "Texto recuperado")], None)):
            await self.group("/history")
        msg = list(self.sent.values())[-1]
        self.assertIn("Texto recuperado", msg["text"])
        self.assertTrue(msg["protect_content"])
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()

    async def test_release_distinguishes_active_idle_and_unknown(self):
        from bot.topic_recovery import probe
        from bot.history_audit import update
        await self.reserve_pending()
        row = self.forum.group["topics"]["12"]
        update(self.forum, 42, 12, row, dict(done=True, total=1, count=1))
        row = self.forum.group["topics"]["12"]
        with (patch("core.desktop_rpc.connect") as connect,
              patch("core.conversation_routes.verify_identity", new_callable=AsyncMock),
              patch("bot.topic_recovery.writer_in_use", return_value=True)):
            rpc = connect.return_value.__aenter__.return_value
            for kind, expected, label in (("active", "active", "Tarefa ativa"),
                                          ("idle", "locked", "ocioso"),
                                          ("notLoaded", "locked", "não confirmou a atividade")):
                rpc.call = AsyncMock(return_value={"thread": {"id": row["saved"]["thread_id"],
                                                               "status": {"type": kind}}})
                text, state = await probe(self.forum, 42, row)
                self.assertEqual(state, expected)
                self.assertIn(label, text)
                rpc.call.assert_awaited_once_with("thread/read", {"threadId": row["saved"]["thread_id"],
                                                                 "includeTurns": False})

    async def test_release_waits_for_writer_then_revalidates(self):
        from bot.history_audit import update
        mid, button = await self.reserve_pending()
        row = self.forum.group["topics"]["12"]
        update(self.forum, 42, 12, row, dict(done=True, total=1, count=1))
        with (patch("bot.topic_recovery.writer_in_use", side_effect=[True, True, False, False]),
              patch("bot.topic_recovery.probe", return_value=("Trava", "locked")),
              patch("bot.topic_recovery.recover", return_value="Revalidado") as recover,
              patch("bot.conversation_release.POLL_SECONDS", 0.01),
              patch("bot.conversation_release.WATCH_SECONDS", 1)):
            await self.callback(mid, button)
            await self.callback(mid, button)
            recover.assert_not_awaited()
            await asyncio.gather(*list(self.data["reply_tasks"]))
            recover.assert_awaited_once()
        self.assertFalse(self.forum.release_watches)
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()

    def test_source_name_requires_same_group_title_hash(self):
        import json
        import tempfile
        from pathlib import Path
        from bot.forum import title_hash
        from bot.topic_recovery import indexed_name
        with tempfile.TemporaryDirectory() as root, patch.object(Path, "home", return_value=Path(root).resolve()):
            index = Path.home() / ".codex" / "session_index.jsonl"
            index.parent.mkdir()
            index.write_text(json.dumps(dict(id="parent", thread_name="Origem")), encoding="utf8")
            self.assertEqual(indexed_name("parent", title_hash("Origem")), "Origem")
            self.assertIsNone(indexed_name("parent", title_hash("Outro")))
            self.assertIsNone(indexed_name("other", title_hash("Origem")))

    async def test_changed_history_restarts_audit_with_watch(self):
        from bot.history_audit import Changed, update
        from core.telegram_settings import preferences
        mid, button = await self.reserve_pending()
        row = self.forum.group["topics"]["12"]
        update(self.forum, 42, 12, row, dict(done=True, total=1, count=1))
        with (patch("bot.topic_recovery.writer_in_use", return_value=False),
              patch("bot.history_audit.inspect_page", side_effect=Changed("changed"))):
            await self.callback(mid, button)
        self.assertEqual(self.forum.group["topics"]["12"]["audit"], {})
        watches = preferences(self.forum.gate, 42, self.forum.scope)["release_watches"]
        self.assertEqual(len(watches), 1)
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()

    async def test_source_busy_registers_one_persistent_watch_without_sending(self):
        from core.history_sources import SourceBusy
        from bot.history_audit import update
        from core.telegram_settings import preferences
        mid, button = await self.reserve_pending()
        row = self.forum.group["topics"]["12"]
        update(self.forum, 42, 12, row, dict(done=True, total=1, count=1))
        with (patch("bot.topic_recovery.writer_in_use", return_value=False),
              patch("bot.history_audit.inspect_page", side_effect=SourceBusy("other"))):
            for i in range(2):
                self.forum.recovery_due.clear()
                await self.callback(mid, button)
                watches = preferences(self.forum.gate, 42, self.forum.scope)["release_watches"]
                self.assertEqual(len(watches), 1)
                if not i:
                    first = watches
                self.assertEqual(first, watches)
        self.assertIn("recovery", self.forum.group["topics"]["12"])
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()

    async def test_release_stops_on_reset(self):
        from bot.history_audit import update
        mid, button = await self.reserve_pending()
        row = self.forum.group["topics"]["12"]
        update(self.forum, 42, 12, row, dict(done=True, total=1, count=1))
        with (patch("bot.topic_recovery.writer_in_use", return_value=True),
              patch("bot.topic_recovery.probe", return_value=("Trava", "locked")),
              patch("bot.topic_recovery.recover") as recover,
              patch("bot.conversation_release.POLL_SECONDS", 0.01)):
            await self.callback(mid, button)
            self.assertIn(12, self.forum.release_watches)
            self.forum.reset()
            await asyncio.gather(*list(self.data["reply_tasks"]))
            recover.assert_not_awaited()

    @patch("bot.topic_recovery.writer_in_use", return_value=False)
    async def test_verified_native_activation_rejects_changed_file(self, writer):
        from dataclasses import replace
        from bot.history_audit import update
        mid, button = await self.reserve_pending()
        row = self.forum.group["topics"]["12"]
        update(self.forum, 42, 12, row, dict(done=True, total=1, count=1))
        self.broken = False
        from core.account_desktop import AccountDesktop
        history = AccountDesktop.history

        async def read(service, *args, **kw):
            service.native_topic, marker = None, service.native_topic
            try:
                view, name, body, older = await history(service, *args, **kw)
                return replace(view, native_revision=("session", "file")), name, body, older
            finally:
                service.native_topic = marker

        with patch("bot.history_audit.inspect_page") as inspect, patch.object(AccountDesktop, "history", read):
            inspect.return_value = self.b.turn["id"], ("session", "other")
            await self.callback(mid, button)
            self.assertIn("recovery", self.forum.group["topics"]["12"])
            self.forum.recovery_due.clear()
            inspect.return_value = self.b.turn["id"], ("session", "file")
            await self.callback(mid, button)
            activated = self.forum.group["topics"]["12"]
            self.assertEqual(activated["native_topic"]["tid"], "original")
            self.assertNotIn("recovery", activated)
            self.b.start_turn.assert_not_called()
            self.b.resume.assert_not_called()

    async def test_pause_and_resume_history(self):
        from bot.history_audit import candidates
        await self.reserve_pending()
        page = await self.command("/topicos")
        page = await self.click(self.keys(await self.group_settings(page, "📚 Históricos e nomes"))["⏸ Pausar leitura"])
        self.assertFalse(list(candidates([self.forum.load(42)])))
        await self.click(self.keys(page)["▶️ Retomar leitura"])
        self.assertEqual(len(list(candidates([self.forum.load(42)]))), 1)

    async def test_pending_blocks_until_recovery_across_restart(self):
        mid, button = await self.reserve_pending()
        self.forum = self.data["forum"] = Forum(self.bot, self.service)
        for text in ("pedido", "/model", "/account", "/refresh"):
            await self.group(text)
        self.assertFalse(self.forum.sessions)
        await self.callback(mid, button)
        self.assertIn("continua bloqueado", list(self.sent.values())[-1]["text"])
        self.broken = False
        self.forum.recovery_due.clear()
        await self.callback(mid+1, button)
        await self.callback(mid, button, uid=43)
        self.assertIn("recovery", self.forum.load(42)["topics"]["12"])
        await self.callback(mid, button)
        row = self.forum.load(42)["topics"]["12"]
        self.assertNotIn("recovery", row)
        self.assertEqual(row["pin"], mid)
        self.assertEqual(row["saved"]["thread_id"], "original")
        self.assertIn("confirmado", list(self.sent.values())[-1]["text"])
        self.assertNotIn("Mensagem original", str(self.sent))
        await self.callback(mid, button)
        await self.group("pedido novo")
        self.assertTrue(self.forum.sessions[12].pending)
        self.forum.sessions[12].clear()
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()
        self.bot.create_forum_topic.assert_awaited_once()

    async def test_pending_refuses_different_tree_turn_file_and_lock(self):
        mid, button = await self.reserve_pending()
        self.broken = False
        for obj, change in [(self.b.thread, dict(sessionId="another")), (self.b.thread, dict(forkedFromId="other")),
                            (self.b.turn, dict(id="other")), (self.b.turn, dict(itemsView="summary"))]:
            with patch.dict(obj, change):
                self.forum.recovery_due.clear()
                await self.callback(mid, button)
                self.assertIn("recovery", self.forum.load(42)["topics"]["12"])
        with patch("bot.topic_recovery.history_stamp", side_effect=[1, 2]):
            self.forum.recovery_due.clear()
            await self.callback(mid, button)
        self.writer.return_value = True
        self.forum.recovery_due.clear()
        await self.callback(mid, button)
        self.assertIn("recovery", self.forum.load(42)["topics"]["12"])
        self.assertFalse(self.forum.sessions)
        self.b.start_turn.assert_not_called()

    async def test_pending_rejects_truncated_or_looping_pages(self):
        from bot.topic_recovery import chain
        rpc = AsyncMock()
        item = dict(id="first", status="completed", itemsView="full", items=[])
        for result in (dict(data=[item]), dict(data=[item], nextCursor="repeat"),
                       dict(data=[item, item], nextCursor=None), dict(data=[], nextCursor=None)):
            rpc.call.return_value = result
            with self.assertRaises(DesktopError):
                await chain(rpc, "original", "full")

    async def test_import_succeeds_without_reimport_or_echo(self):
        from bot.topic_sync import configure, scan, detached
        from bot.topic_import import step, enqueue, plan
        await self.authorize()
        key = self.forum.group["key"]
        configure(self.forum, 42, key, "auto", self.service, reverse="auto")
        self.b.thread["createdAt"] = int(time.time()) + 1
        rows, _ = await plan(self.forum, 42, self.service, key)
        enqueue(self.forum, 42, key, self.forum.group["sync_account"], rows)
        await scan(self.forum, 42)
        self.bot.create_forum_topic.assert_not_called()
        await step(self.forum, 42)
        self.assertEqual(self.forum.group["topics"]["12"]["saved"]["thread_id"], "original")
        self.assertIsNone(self.forum.group.get("job"))
        self.assertIn("Concluída", list(self.sent.values())[-1]["text"])
        self.assertFalse((await plan(self.forum, 42, self.service, key))[0])
        self.forum.save(42, detached(self.forum.group, "12"))
        self.assertFalse((await plan(self.forum, 42, self.service, key))[0])
        await scan(self.forum, 42)
        self.bot.create_forum_topic.assert_awaited_once()
        self.b.start_turn.assert_not_called()
