"""Contratos de autorização e falhas sem tocar em perfis ou históricos reais."""

import asyncio
import os
import tempfile
import unittest
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from bot.desktop import dispatch
from bot.access import authorize
from telegram.ext import ApplicationHandlerStop
from config import Config
from core.access_key import AccessGate
from core.account_desktop import AccountDesktop
from core.conversation_lock import ConversationBusy
from core.conversation_routes import choices
from core.conversation_rpc import ConversationRPC, original_file
from core.desktop_outbox import Outbox
from core.desktop_profiles import login
from core.desktop_rpc import DesktopError
from core.usage_profiles import identify, scope_for, write_catalog
from test_desktop_usage import Account


class Server(Account):
    def __init__(self, space, root):
        super().__init__(space)
        self.data["ordinaryUsageAllowed"] = True
        self.thread = dict(id="original", sessionId="tree", modelProvider="openai", source="vscode",
                           status={"type": "notLoaded"}, updatedAt=100, cwd=str(root), name="Original")
        self.turn = {"id": "first", "status": "completed", "itemsView": "full",
                     "items": [{"type": "agentMessage", "text": "Mensagem original"}]}
        self.queue = []
        self.start_turn = AsyncMock(return_value="turn")
        self.completed = AsyncMock(return_value="completed")
        self.resume = AsyncMock(side_effect=self.load)
        self.verify_writer = MagicMock()
        self.verified_update = MagicMock(return_value=self.thread["updatedAt"])

    def load(self, thread, project):
        self.thread.update(status={"type": "idle"}, canAcceptDirectInput=True)

    async def call(self, method, params):
        if method == "thread/list":
            return {"data": [self.thread]}
        if method == "thread/read":
            return {"thread": self.thread}
        if method == "thread/turns/list":
            return {"data": [self.turn]}
        if method == "thread/queue/list":
            return {"data": self.queue}
        return await super().call(method, params)


class Accounts(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.root = Path(directory.name)

        async def cleanup():
            # O Windows pode reter a pasta por instantes depois de remover o último arquivo.
            for attempt in range(11):
                try:
                    directory.cleanup()
                    return
                except OSError as exc:
                    if getattr(exc, "winerror", None) not in (32, 145) or attempt == 10:
                        raise
                    await asyncio.sleep(.1)

        self.addAsyncCleanup(cleanup)
        self.enterContext(patch.object(Config, "TELEGRAM_BOT_TOKEN", "42:sample"))
        self.enterContext(patch("core.usage_profiles.usage_root", return_value=self.root))
        self.enterContext(patch("core.conversation_routes.registration_lock", return_value=nullcontext()))
        self.enterContext(patch("core.account_desktop.registration_lock", return_value=nullcontext()))
        self.enterContext(patch("core.account_desktop.profile_connection", self.channel))
        self.enterContext(patch("core.conversation_routes.profile_connection", self.channel))
        self.enterContext(patch("core.usage_profiles.profile_connection", self.channel))
        self.consent = self.enterContext(patch("core.conversation_routes.confirm_at_pc", return_value=True))
        self.gate = AccessGate(self.root / "pair.json")
        self.gate.pair(42, desktop_identity="owner")
        self.a, self.b = Server("A", self.root), Server("B", self.root)
        self.sessions = {"1" * 32: self.a, "2" * 32: self.b}
        self.scope = scope_for(self.gate, 42)
        entries = {}
        for key, server in self.sessions.items():
            identity = await login(server)
            entries[identify(self.gate, 42, identity)] = dict(
                profile=key, label=identity.label, kind=identity.workspace_type)
        write_catalog(self.gate, 42, self.scope, entries)
        self.writer = self.enterContext(patch("core.account_desktop.writer_in_use", return_value=False))
        self.enterContext(patch("core.account_desktop.original_file"))
        self.guard = AsyncMock()
        self.proxy = MagicMock(side_effect=AssertionError("no proxy fallback"))
        self.service = AccountDesktop(self.root, True, gate=self.gate, outbox=Outbox(self.root / "box.db"),
                                      connector=self.proxy, worker=self.channel, handoff=self.guard)
        self.addAsyncCleanup(self.service.stop_worker)

    @asynccontextmanager
    async def channel(self, key):
        yield self.sessions[key]

    async def prepare(self, index=1):
        service = self.service
        row = service.routes(42)[index]
        if not row.granted:
            await service.permission(42, row, True)
        await service.choose(42, service.routes(42)[index])
        view, _, _, _ = await service.history(42, "original")
        return view

    async def test_history_shows_read_account_and_button_then_same_thread_on_chosen_account(self):
        self.gate.register_account(42, (await login(self.a)).fingerprint, "owner")
        await self.prepare()
        self.service.route = self.service.session = None

        @asynccontextmanager
        async def local(*, allow_input):
            self.assertFalse(allow_input)
            yield self.a

        self.service.connector = local
        ctx = SimpleNamespace(bot_data={"desktop": self.service}, user_data={"selected": "original"})
        update = MagicMock(callback_query=None)
        update.effective_message.reply_text = AsyncMock()
        update.effective_user.id = 42
        update.message.text = "/refresh"
        await dispatch(update, ctx)
        reply = update.effective_message.reply_text.await_args
        self.assertIn("Leitura · Conta 1 · Pessoal", reply.args[0])
        self.assertIn("🟢 Disponível", reply.args[0])
        self.assertNotIn("target", ctx.user_data)
        button = reply.kwargs["reply_markup"].inline_keyboard[0][0]
        self.assertEqual(button.text, "Escolher conta de envio")
        query = MagicMock(data=button.callback_data, answer=AsyncMock(), edit_message_text=AsyncMock())
        update.callback_query = query
        await dispatch(update, ctx)
        for label in ("Usar Conta 2", "Verificar conversa original"):
            rows = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
            query.data = next(r[0].callback_data for r in rows if r[0].text.startswith(label))
            await dispatch(update, ctx)
        text = query.edit_message_text.await_args.args[0]
        self.assertIn("Envio · Conta 2 · Business", text)
        self.assertIn("🟢 Disponível", text)
        self.assertIn("Digite sua mensagem", text)
        self.assertEqual(ctx.user_data["target"][0].thread_id, "original")
        self.a.resume.assert_not_called()
        self.b.resume.assert_not_called()
        self.guard.assert_not_called()
        self.assertFalse(self.service.outbox.busy())

    async def test_busy_and_unknown_states_keep_history_without_a_draft_and_refresh_rechecks(self):
        await self.prepare()
        ctx = SimpleNamespace(bot_data={"desktop": self.service}, user_data={"selected": "original"})
        update = MagicMock(callback_query=None)
        update.effective_message.reply_text = AsyncMock()
        update.effective_user.id = 42
        update.message.text = "/refresh"
        await dispatch(update, ctx)
        self.assertIn("target", ctx.user_data)
        self.writer.return_value = True
        await dispatch(update, ctx)
        reply = update.effective_message.reply_text.await_args
        self.assertIn("🔒 Em uso no PC", reply.args[0])
        self.assertNotIn("target", ctx.user_data)
        button = next(row[0] for row in reply.kwargs["reply_markup"].inline_keyboard
                      if row[0].text == "Atualizar disponibilidade")
        self.writer.side_effect = DesktopError("private-path")
        query = MagicMock(data=button.callback_data, answer=AsyncMock(), edit_message_text=AsyncMock())
        update.callback_query = query
        await dispatch(update, ctx)
        notice = query.edit_message_text.await_args.args[0]
        self.assertIn("Mensagem original", notice)
        self.assertIn("Disponibilidade não confirmada", notice)
        self.assertNotIn("private-path", notice)
        self.assertNotIn("target", ctx.user_data)
        self.writer.side_effect = None
        self.writer.return_value = False
        update.callback_query = None
        await dispatch(update, ctx)
        self.assertIn("target", ctx.user_data)
        self.b.resume.assert_not_called()
        self.b.start_turn.assert_not_called()

    async def test_queued_running_or_loaded_histories_never_signal_available(self):
        await self.prepare()
        for kind, turn, queue in (("notLoaded", "completed", [{}]), ("active", "inProgress", []),
                                  ("idle", "completed", []), ("notLoaded", "inProgress", [])):
            self.b.queue = queue
            self.b.thread["status"]["type"] = kind
            self.b.turn["status"] = turn
            view, *_ = await self.service.history(42, "original")
            self.assertEqual(view.availability, "busy")
            self.assertIsNone(view.method)
        self.writer.reset_mock()
        view, *_ = await self.service.history(42, "original", cursor="old")
        self.assertIsNone(view.availability)
        self.assertIsNone(view.method)
        self.writer.assert_not_called()

    async def test_grant_is_separate_per_account_and_project(self):
        a, b = self.service.routes(42)
        with self.assertRaises(DesktopError):
            await self.service.choose(42, b)
        self.consent.return_value = False
        with self.assertRaises(DesktopError):
            await self.service.permission(42, b, True)
        self.assertEqual((a, b), self.service.routes(42))
        self.consent.return_value = True
        await self.prepare()
        self.assertFalse(self.service.routes(42)[0].granted)
        self.assertTrue(self.service.routes(42)[1].granted)
        self.assertFalse(choices(self.gate, 42, self.root.parent)[1].granted)
        self.assertEqual(self.gate.desktop_tags(42), ())
        await self.service.permission(42, self.service.route, False)
        self.assertIsNone(self.service.route)
        self.assertFalse(self.service.routes(42)[1].granted)

    async def test_changing_accounts_discards_old_destination_without_switching_desktop(self):
        old = await self.prepare(0)
        await self.prepare(1)
        with self.assertRaises(DesktopError):
            await self.service.send(42, old, "não entregar")
        self.assertFalse(self.service.outbox.busy())
        self.a.start_turn.assert_not_called()
        self.b.start_turn.assert_not_called()
        self.proxy.assert_not_called()

    async def test_changed_content_queue_or_revoked_identity_prevent_turn(self):
        view = await self.prepare()
        self.b.queue = [{}]
        with self.assertRaises(DesktopError):
            await self.service.send(42, view, "texto")
        self.b.queue.clear()
        self.b.turn["id"] = "newer"
        with self.assertRaises(DesktopError):
            await self.service.send(42, view, "texto")
        self.b.turn["id"] = "first"
        self.b.user = "another"
        with self.assertRaises(DesktopError):
            await self.service.send(42, view, "texto")
        self.assertFalse(self.service.outbox.busy())
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()

    async def test_access_expires_during_resume_without_pending_receipt(self):
        import time
        from core import security
        view = await self.prepare()
        session = security.Policy(2, int(time.time()) + 900)

        def expire(*args):
            self.b.load(*args)
            session.deadline = time.monotonic() - 1

        self.b.resume.side_effect = expire
        with patch.object(security, "policy", session), self.assertRaisesRegex(DesktopError, "expirada"):
            await self.service.send(42, view, "recusar")
        self.b.resume.assert_awaited_once()
        self.b.start_turn.assert_not_called()
        self.assertFalse(self.service.outbox.busy())

    async def test_change_between_resume_and_send_is_rejected(self):
        view = await self.prepare()

        def change(*args):
            self.b.load(*args)
            self.b.thread["sessionId"] = "wrong-tree"

        self.b.resume.side_effect = change
        with self.assertRaises(DesktopError):
            await self.service.send(42, view, "texto")
        self.b.start_turn.assert_not_called()

    async def test_stale_confirmation_is_rejected_before_normalizing_a_resumed_clock(self):
        view = await self.prepare()
        self.b.thread["updatedAt"] += 1
        with self.assertRaisesRegex(DesktopError, "/atualizar"):
            await self.service.send(42, view, "recusar")
        self.b.resume.assert_not_called()
        self.b.verified_update.assert_not_called()
        self.b.start_turn.assert_not_called()

    async def test_busy_thread_and_insufficient_quota_fail_closed(self):
        view = await self.prepare()
        self.guard.side_effect = DesktopError("Conversa em uso")
        with self.assertRaisesRegex(DesktopError, "Conversa em uso"):
            await self.service.send(42, view, "pedido")
        self.guard.side_effect = None
        self.b.data["ordinaryUsageAllowed"] = False
        with self.assertRaisesRegex(DesktopError, "Uso indisponível"):
            await self.service.send(42, view, "pedido")
        self.b.resume.assert_not_called()
        self.b.start_turn.assert_not_called()
        self.proxy.assert_not_called()

    async def test_unknown_delivery_keeps_receipt_and_blocks_retry_and_switch(self):
        view = await self.prepare()
        self.b.start_turn.side_effect = RuntimeError("private detail")
        with self.assertRaisesRegex(DesktopError, "/status"):
            await self.service.send(42, view, "texto")
        self.assertTrue(self.service.outbox.busy())
        with self.assertRaises(DesktopError):
            await self.service.send(42, view, "texto")
        with self.assertRaises(DesktopError):
            await self.service.choose(42, self.service.routes(42)[0])
        self.b.start_turn.assert_awaited_once()
        self.assertNotIn(b"texto", (self.root / "box.db").read_bytes())

    async def test_interruption_guard(self):
        view = await self.prepare()
        receipt = self.service.outbox.reserve(view.thread_id, self.service.route.tag)
        item = dict(type="userMessage", clientId=receipt.client_id, content=[])
        self.b.turn.update(status="interrupted", items=[item])
        view, *_ = await self.service.history(42, view.thread_id)

        async def review(proof=None):
            return await self.service.review_receipt(42, view, receipt, confirm=proof)

        with patch("core.account_desktop.interrupted_stamp", return_value=("proof",)) as stamp:
            proof = await review()
            for invalid in (dict(clientId="other"), dict(type="agentMessage")):
                with patch.dict(item, invalid), self.assertRaises(DesktopError):
                    await review(proof)
            self.b.queue = [{}]
            with self.assertRaises(DesktopError):
                await review(proof)
            self.b.queue = []
            stamp.return_value = ("other",)
            with self.assertRaises(DesktopError):
                await review(proof)
            self.assertTrue(self.service.outbox.busy())
            stamp.return_value = proof
            await review(proof)
            with self.assertRaises(DesktopError):
                await review(proof)
            view, *_ = await self.service.history(42, view.thread_id)
            stamp.return_value = ("changed",)
            with self.assertRaises(DesktopError):
                await self.service.send(42, view, "never")
            self.b.start_turn.assert_not_called()
            self.assertFalse(self.service.outbox.busy())

    def test_only_matching_terminal_abort_authorizes_recovery(self):
        from core.conversation_rpc import interrupted_stamp
        from uuid import uuid4
        import json
        path = self.root / "end.jsonl"
        turn_id = str(uuid4())
        payload = dict(type="turn_aborted", turn_id=turn_id, reason="interrupted")
        record = json.dumps(dict(type="event_msg", payload=payload)).encode() + b"\n"
        with patch("core.conversation_rpc.history_stamp", side_effect=lambda *a, **k: (path, 0, 1, path.stat().st_size)):
            path.write_bytes(record)
            self.assertTrue(interrupted_stamp({}, turn_id))
            with self.assertRaises(DesktopError):
                interrupted_stamp({}, str(uuid4()))
            for data in (record[:-1], record + b"{}\n", record.replace(b"turn_aborted", b"task_started")):
                path.write_bytes(data)
                with self.assertRaises(DesktopError):
                    interrupted_stamp({}, turn_id)

    async def test_status_waits_for_acceptance(self):
        view = await self.prepare()
        checking, send, sending, accept, finish = (asyncio.Event() for _ in range(5))

        async def guard(*args):
            checking.set()
            await send.wait()

        async def start(*args):
            sending.set()
            await accept.wait()
            return "turn"

        self.guard.side_effect = guard
        self.b.start_turn.side_effect = start
        async def completed(turn):
            await finish.wait()
            return "completed"

        self.b.completed.side_effect = completed
        task = asyncio.create_task(self.service.send(42, view, "teste"))
        try:
            await asyncio.wait_for(checking.wait(), 5)
            self.assertEqual(await self.service.status(42, view.thread_id), ("checking", ""))
            send.set()
            await asyncio.wait_for(sending.wait(), 5)
            self.assertEqual(await self.service.status(42, view.thread_id), ("sending", ""))
            accept.set()
            await task
            self.assertEqual(await self.service.status(42, view.thread_id), ("running", ""))
        finally:
            send.set()
            accept.set()
            finish.set()
            await task

    async def test_interruption_stage(self):
        view = await self.prepare()
        self.b.completed.side_effect = DesktopError("sensitive")
        await self.service.send(42, view, "test")
        if self.service.running:
            await self.service.running[1]
        self.assertEqual(self.service.outbox.pending(view.thread_id).state, "events")

    async def test_slow_inventory_does_not_resume_or_send(self):
        view = await self.prepare()
        self.guard.side_effect = TimeoutError()
        with self.assertRaisesRegex(DesktopError, "Nada enviado"):
            await self.service.send(42, view, "não enviar")
        self.b.resume.assert_not_called()
        self.b.start_turn.assert_not_called()
        self.assertFalse(self.service.outbox.busy())

    async def test_lost_lock_before_start_does_not_create_a_pending_delivery(self):
        view = await self.prepare()
        self.b.verify_writer.side_effect = DesktopError("Trava perdida")
        with self.assertRaisesRegex(DesktopError, "Trava perdida"):
            await self.service.send(42, view, "nunca enviar")
        self.b.resume.assert_awaited_once()
        self.b.start_turn.assert_not_called()
        self.assertFalse(self.service.outbox.busy())
        self.proxy.assert_not_called()

    async def test_lock_cancels_and_invalidates_running_session(self):
        view = await self.prepare()
        self.b.completed.side_effect = asyncio.Event().wait
        await self.service.send(42, view, "texto")
        self.assertEqual(await self.service.status(42, "original"), ("running", ""))
        update = MagicMock()
        update.message.text = "/lock"
        update.message.reply_text = AsyncMock()
        update.effective_user = SimpleNamespace(id=42, is_bot=False)
        update.effective_chat = SimpleNamespace(id=42, type="private")
        context = MagicMock(user_data={})
        context.application.bot_data = {"desktop": self.service}
        with patch("bot.access.AccessGate", return_value=self.gate), self.assertRaises(ApplicationHandlerStop):
            await authorize(update, context)
        self.assertIsNone(self.service.route)
        self.assertIsNone(self.service.running)
        with self.assertRaises(DesktopError):
            self.service.routes(42)

    async def test_telegram_selects_business_with_opaque_id_and_confirms_sharing(self):
        await self.prepare()
        self.service.route = self.service.session = None
        ctx = SimpleNamespace(bot_data={"desktop": self.service}, user_data={})
        update = MagicMock(callback_query=None)
        update.effective_message.reply_text = AsyncMock()
        update.effective_user.id = 42
        update.message.text = "/accounts"
        await dispatch(update, ctx)
        reply = update.effective_message.reply_text.await_args
        self.assertTrue(reply.kwargs["protect_content"])
        self.assertIn("Pessoal", reply.args[0])
        self.assertIn("Business", reply.args[0])
        self.assertEqual(reply.args[0].count("📧 exemplo@example.test"), 2)
        self.assertNotIn("@", str(reply.kwargs))
        self.assertNotIn("exemplo@", repr(ctx.user_data))
        button = next(r[0] for r in reply.kwargs["reply_markup"].inline_keyboard if r[0].text.startswith("Usar"))
        self.assertNotIn("@", button.callback_data)
        update.callback_query = MagicMock(data=button.callback_data, answer=AsyncMock(), edit_message_text=AsyncMock())
        await dispatch(update, ctx)
        self.assertEqual(self.service.route.kind, "business")
        update.callback_query = None
        ctx.user_data["selected"] = "original"
        update.message.text = "/refresh"
        await dispatch(update, ctx)
        update.message.text = "texto a confirmar"
        await dispatch(update, ctx)
        text = update.effective_message.reply_text.await_args.args[0]
        self.assertIn("Business", text)
        self.assertIn("contexto original", text)
        self.assertIn("Original", text)
        self.assertIn("outras conversas", text)
        self.assertNotIn("@", text)
        self.b.start_turn.assert_not_called()

    async def test_busy_confirmation_preserves_draft_for_review_without_resending(self):
        await self.prepare()
        self.b.resume.side_effect = ConversationBusy()
        ctx = SimpleNamespace(bot_data={"desktop": self.service}, user_data={"selected": "original"})
        update = MagicMock(callback_query=None)
        update.effective_user.id = 42
        update.effective_message.reply_text = AsyncMock()
        update.message.text = "/refresh"
        await dispatch(update, ctx)
        update.message.text = "rascunho"
        await dispatch(update, ctx)
        button = update.effective_message.reply_text.await_args.kwargs["reply_markup"].inline_keyboard[0][0]
        query = MagicMock(data=button.callback_data, answer=AsyncMock(), edit_message_text=AsyncMock())
        update.callback_query = query
        await dispatch(update, ctx)
        await asyncio.gather(*ctx.bot_data["reply_tasks"])
        notice = query.edit_message_text.await_args
        self.assertIn("Nada enviado", notice.args[0])
        self.assertEqual([item[0] for item in ctx.user_data["panel"][2]], ["review_draft", "read", "list"])
        self.assertNotIn("rascunho", str(ctx.user_data))
        await dispatch(update, ctx)  # O botão de envio anterior já expirou.
        self.assertTrue(query.answer.await_args.kwargs["show_alert"])
        self.b.resume.assert_awaited_once()
        self.b.start_turn.assert_not_called()
        self.assertFalse(self.service.outbox.busy())
        self.proxy.assert_not_called()

    async def test_transport_does_not_accept_arbitrary_rpc_or_other_storage(self):
        client = ConversationRPC(MagicMock())
        for method in ("account/login/start", "accountSession/switch", "command/exec", "thread/resume",
                       "thread/start", "thread/fork", "thread/queue/add", "turn/start", "account/logout"):
            with self.assertRaises(DesktopError):
                await client.call(method, {})
        client.process.stdin.write.assert_not_called()
        thread = dict(self.b.thread, id=str(uuid4()), historyMode="paginated")
        path = self.root / ("rollout-" + thread["id"] + ".jsonl")
        path.touch()
        thread["path"] = str(path)
        with self.assertRaises(DesktopError):
            original_file(thread, self.root)


class FirstTopicTurn(unittest.TestCase):
    def test_accepts_only_the_initial_read_only_settings_with_an_intact_prefix(self):
        import hashlib
        import json
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            path = project / "session.jsonl"
            prefix = b'{"type":"session_meta"}\n'
            rpc = ConversationRPC(None)
            rpc.empty_digest = hashlib.sha256(prefix).digest()
            rpc.empty_project = project
            rpc.bound = "local"
            rpc.snapshot = path, 1, 2, len(prefix), 100, "Teste"
            profile = dict(type="managed", network="restricted",
                           file_system=dict(type="restricted", entries=[dict(access="read")]))
            settings = dict(cwd=tmp, model_provider_id="openai", approval_policy="on-request",
                            permission_profile=profile)
            data = dict(type="thread_settings_applied", thread_id="local", thread_settings=settings)

            def verify(payload, before=prefix, extra=b""):
                path.write_bytes(before + json.dumps(dict(type="event_msg", payload=payload)).encode() + b"\n" + extra)
                return rpc._initial_settings((path, 1, 2, path.stat().st_size, 101, "Teste"))

            self.assertTrue(verify(data))
            self.assertFalse(verify(data, before=prefix.replace(b"meta", b"test")))
            self.assertFalse(verify(data, extra=b"{}\n"))
            self.assertFalse(verify(dict(data, thread_id="other")))
            self.assertFalse(verify(dict(data, type="user_message")))
            profile["file_system"]["entries"][0]["access"] = "write"
            self.assertFalse(verify(data))
