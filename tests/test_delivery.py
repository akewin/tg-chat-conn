"""Falhas sintéticas de entrega. Nenhuma conexão com o Telegram ou modelo."""
import asyncio
from types import SimpleNamespace
import time
import unittest
from unittest.mock import patch

from telegram.error import RetryAfter, TimedOut

import test_forum as fixtures
from bot.reliable_delivery import poll, publish, ticket
from bot.selection import remember
from bot.turn_report import Delivery
from core.desktop_outbox import Outbox
from core.desktop_rpc import DesktopError


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    base = fixtures.PersonalForum
    channel, prepare, command, click, enter = base.channel, base.prepare, base.command, base.click, base.enter
    keys = staticmethod(base.keys)
    create, authorize, new_topic = base.create, base.authorize, base.new_topic
    group, dispatch_group, incoming = base.group, base.dispatch_group, base.incoming
    drain, callback = base.drain, base.callback

    async def asyncSetUp(self):
        await self.base.asyncSetUp(self)
        self.app = SimpleNamespace(bot=self.bot, bot_data=self.data)
        self.box = self.service.outbox

    def complete(self, cid):
        self.b.turn.update(id="answer", status="completed", items=[
            dict(type="userMessage", clientId=cid, text="pedido sintético"),
            dict(type="agentMessage", phase="commentary", text="comentário intermediário"),
            dict(type="agentMessage", phase="final_answer", text="resposta final única")])

    async def reserve(self, topic=None):
        if not topic:
            await self.enter()
            remember(self.ctx, 42)
        service = topic.service if topic else self.service
        self.view = topic.view if topic else self.ctx.user_data["link"]
        prepared = ticket(service, 42, self.view, Delivery("teste"), topic)
        receipt = self.box.reserve(self.view.thread_id, service.route.tag, ticket=prepared)
        self.box.mark(receipt, "running")
        self.complete(receipt.client_id)
        self.bot.send_message.reset_mock()
        return receipt

    def restart(self):
        self.service.outbox = self.box = Outbox(self.box.path)

    async def test_restart_before_history_reads_only_that_turn(self):
        r = await self.reserve()
        self.restart()
        await poll(self.app)
        await poll(self.app)
        self.assertEqual(self.box.delivery(r.client_id)["stage"], "sent")
        self.bot.send_message.assert_awaited_once()
        options = self.bot.send_message.await_args.kwargs
        self.assertEqual(options["chat_id"], 42)
        self.assertIn("resposta final única", options["text"])
        self.assertNotIn("intermediário", options["text"])
        self.assertFalse(self.box.busy())
        self.assertIn("Recuperados em segundo plano · 1", self.box.performance(self.scope))
        for value in ("pedido sintético", "resposta final", r.thread_id, self.scope):
            self.assertNotIn(value.encode(), self.box.path.read_bytes())
        self.b.start_turn.assert_not_called()

    async def test_status_and_restart_after_receipt_do_not_duplicate(self):
        r = await self.reserve()
        self.assertEqual(await self.service.status(42, r.thread_id), ("delivering", ""))
        self.assertFalse(self.box.busy())
        self.restart()
        await poll(self.app)
        await poll(self.app)
        self.bot.send_message.assert_awaited_once()
        self.b.start_turn.assert_not_called()

    async def test_group_restart_only_original_topic(self):
        topic = await self.create()
        r = await self.reserve(topic)
        self.restart()
        await poll(self.app)
        self.assertEqual(self.box.delivery(r.client_id)["stage"], "sent")
        options = self.bot.send_message.await_args.kwargs
        self.assertEqual((options["chat_id"], options["message_thread_id"]), (-100222, 12))
        self.b.start_turn.assert_not_called()

    async def test_group_permission_changed_blocks_delivery(self):
        topic = await self.create()
        r = await self.reserve(topic)
        self.bot.get_chat_member_count.return_value = 3
        with self.assertRaises(DesktopError):
            await poll(self.app)
        self.assertFalse(any("resposta final" in c.kwargs.get("text", "") for c in self.bot.send_message.await_args_list))
        self.assertEqual(self.box.delivery(r.client_id)["stage"], "waiting")

    async def test_timeout_after_post_never_replays(self):
        r = await self.reserve()
        self.bot.send_message.side_effect = TimedOut()
        with self.assertRaises(TimedOut):
            await poll(self.app)
        self.restart()
        await poll(self.app)
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.box.delivery(r.client_id)["stage"], "uncertain")
        self.assertIn("não confirmada", self.box.delivery_note(self.scope, r.thread_id))
        self.b.start_turn.assert_not_called()

    async def test_private_delivery_and_realistic_timings(self):
        from unittest.mock import AsyncMock
        from bot.desktop import receive_reply
        r = await self.reserve()
        start = self.box.delivery(r.client_id)["started"]
        message = SimpleNamespace(chat_id=42, has_protected_content=True, edit_text=AsyncMock(),
                                  reply_text=AsyncMock(return_value=SimpleNamespace(chat_id=42)))
        with patch("core.delivery_journal.time.time", return_value=start+2):
            self.box.timing(r.client_id)
        with patch("core.delivery_journal.time.time", return_value=start+9):
            self.box.timing(r.client_id, completed=True)
        with patch("core.delivery_journal.time.time", return_value=start+10):
            await receive_reply(self.service, 42, r.thread_id, r.client_id, message, Delivery("teste", view=self.view))
            message.reply_text.assert_awaited_once()
            self.assertTrue(message.reply_text.await_args.kwargs["protect_content"])
            report = self.box.performance(self.scope)
            for value in ("Preparação · 2,0s", "Codex · 7,0s", "Entrega · 1,0s", "Total · 10,0s"):
                self.assertIn(value, report)
            self.assertIn("Recuperados em segundo plano · 0", report)
        self.b.start_turn.assert_not_called()

    async def test_expired_security_session_blocks_recovery(self):
        r = await self.reserve()
        with patch("core.security.policy.expired", return_value=True):
            with self.assertRaises(DesktopError):
                await poll(self.app)
        self.assertEqual(self.box.delivery(r.client_id)["stage"], "waiting")
        self.bot.send_message.assert_not_called()

    async def test_uncertain_crash_keeps_single_claim(self):
        r = await self.reserve()
        self.box.finish(r, answer=True)
        self.box.claim(r.client_id)
        self.restart()
        await poll(self.app)
        self.bot.send_message.assert_not_called()
        with self.assertRaises(DesktopError):
            self.box.claim(r.client_id)

    async def test_limit_refusal_respects_retry_after(self):
        r = await self.reserve()
        self.bot.send_message.side_effect = RetryAfter(45)
        with self.assertRaises(RetryAfter):
            await poll(self.app)
        self.assertGreaterEqual(self.box.delivery(r.client_id)["retry"], time.time()+44)
        self.assertEqual(self.box.delivery(r.client_id)["stage"], "ready")
        self.bot.send_message.side_effect = None
        self.bot.send_message.return_value = SimpleNamespace(chat_id=42, message_id=701)
        await poll(self.app)
        self.bot.send_message.assert_awaited_once()
        with patch("core.delivery_journal.time.time", return_value=time.time()+60):
            await poll(self.app)
        self.assertEqual(self.box.delivery(r.client_id)["stage"], "sent")
        self.b.start_turn.assert_not_called()

    async def test_changed_tree_or_mixed_turn_blocks_delivery(self):
        r = await self.reserve()
        with patch.dict(self.b.thread, sessionId="changed"):
            with self.assertRaises(DesktopError):
                await self.service.status(42, r.thread_id, r.client_id, expected=self.view)
        self.b.turn["items"].append(dict(type="userMessage", clientId="other"))
        with self.assertRaises(DesktopError):
            await poll(self.app)
        self.assertTrue(self.box.busy())
        self.assertEqual(self.box.delivery(r.client_id)["stage"], "waiting")
        self.bot.send_message.assert_not_called()

    async def test_wrong_turn_or_changed_selection_never_delivers(self):
        r = await self.reserve()
        self.complete("another")
        await poll(self.app)
        self.assertEqual(self.box.delivery(r.client_id)["stage"], "waiting")
        self.complete(r.client_id)
        remember(self.ctx, 42, enabled=False)
        with patch("core.delivery_journal.time.time", return_value=time.time()+90):
            await poll(self.app)
        self.assertEqual(self.box.delivery(r.client_id)["stage"], "waiting")
        self.bot.send_message.assert_not_called()

    async def test_only_one_claim_and_scoped_performance(self):
        r = await self.reserve()
        self.box.timing(r.client_id)
        self.box.timing(r.client_id, completed=True)
        self.box.finish(r, answer=True)

        async def send():
            await publish(self.service, 42, self.view, r.client_id, "test", bot=self.bot)

        results = await asyncio.gather(send(), send(), return_exceptions=True)
        self.assertEqual(sum(isinstance(e, DesktopError) for e in results), 1)
        self.bot.send_message.assert_awaited_once()
        self.assertNotIn("P95", self.box.performance("outro"))
        panel = (await self.command("/desempenho")).args[0]
        self.assertIn("P95", panel)
        self.assertIn("Aceitos pelo Telegram · 1", panel)
        self.assertNotIn(r.client_id, panel)
        self.assertNotIn(r.thread_id, panel)

    async def test_foreground_private_failure_before_publication_recovers(self):
        from bot.desktop import receive_reply
        from unittest.mock import AsyncMock
        r = await self.reserve()
        message = SimpleNamespace(chat_id=42, has_protected_content=True, edit_text=AsyncMock(), reply_text=AsyncMock())
        with patch.object(self.service, "status", side_effect=TimeoutError):
            await receive_reply(self.service, 42, r.thread_id, r.client_id, message, Delivery("teste", view=self.view))
        message.edit_text.assert_awaited_once()
        message.reply_text.assert_not_called()
        await poll(self.app)
        self.bot.send_message.assert_awaited_once()
        self.b.start_turn.assert_not_called()

    async def test_expired_and_tampered_destination_are_not_retried(self):
        from contextlib import closing
        r = await self.reserve()
        with patch("core.delivery_journal.time.time", return_value=time.time()+3601):
            await poll(self.app)
            self.assertIn("Prazo de recuperação encerrado · 1", self.box.performance(self.scope))
        with closing(self.box._db()) as db:
            db.execute("UPDATE delivery SET proof='alterado' WHERE client=?", (r.client_id,))
        await poll(self.app)
        self.bot.send_message.assert_not_called()
        self.b.start_turn.assert_not_called()

    async def test_priority_probes_overlap_and_do_not_send(self):
        view = await self.prepare(0)
        arrived = set()
        both = asyncio.Event()
        original = self.service._quota

        async def concurrent(owner, route, now):
            arrived.add(route.tag)
            if len(arrived) == 2:
                both.set()
            await asyncio.wait_for(both.wait(), 2)
            return await original(owner, route, now)

        with patch.object(self.service, "_quota", side_effect=concurrent):
            await self.service.replacement(42, view, priority=True)
        self.assertEqual(len(arrived), 2)
        self.a.start_turn.assert_not_called()
        self.b.start_turn.assert_not_called()

    async def test_pending_panel_uses_current_turn_not_draft(self):
        topic = await self.create()
        original = await self.group("pedido")
        nonce, mid, *_ = topic.pending

        async def start(tid, cid, text):
            self.b.turn["id"] = "new-turn"
            return "new-turn"

        self.b.start_turn.side_effect = start
        await self.callback(mid, f"topic:{nonce}:send", original)
        await self.drain()
        self.assertEqual(topic.receipt_panel[3].turn_id, "new-turn")
        self.assertTrue(self.box.busy())
        self.b.start_turn.assert_awaited_once()

    async def test_confirmed_group_answer_precedes_metrics(self):
        topic = await self.create()
        original = await self.group("pedido")
        nonce, mid, *_ = topic.pending

        async def start(tid, cid, text):
            self.complete(cid)
            return "answer"

        self.b.start_turn.side_effect = start
        async def metrics(*args):
            self.assertTrue(any("resposta final única" in x.get("text", "") for x in self.sent.values()))

        with patch.object(topic.service, "finish_metrics", side_effect=metrics) as post:
            await self.callback(mid, f"topic:{nonce}:send", original)
            await self.drain()
            post.assert_awaited_once()
        self.b.start_turn.assert_awaited_once()
        self.assertEqual(sum("resposta final única" in x.get("text", "") for x in self.sent.values()), 1)
        self.assertIn("Aceitos pelo Telegram · 1", self.box.performance(self.scope))
