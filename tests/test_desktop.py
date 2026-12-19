"""Contrato de sincronização. Nunca chama o Telegram ou o Codex real."""

import json
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from telegram.ext import ApplicationHandlerStop

from bot.access import authorize
from bot.desktop import build_desktop_application, chunks, dispatch, receive_reply
from config import Config
from core.access_key import AccessGate, mask_email
from core.desktop import Desktop, conversation_text
from core.desktop_outbox import Outbox
from core.desktop_profiles import login, pair_desktop, register_local, workspace_type
from core.desktop_rpc import DesktopError, LocalRPC, proxy_options


class PairingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.gate = AccessGate(Path(directory.name) / "pair.json")
        token = patch.object(Config, "TELEGRAM_BOT_TOKEN", "12345:test-token")
        token.start()
        self.addCleanup(token.stop)

    def test_email_masks_hide_short_names_and_reject_malformed_labels(self):
        for email, expected in (
            ("Exemplo@Example.test", "exe***lo@example.test"),
            ("abc123@example.test", "a***@example.test"),
            ("xa@example.test", "x***@example.test"),
            ("a@example.test", "***@example.test"),
            ("æ123456@example.test", "æ12***56@example.test"),
            ("x@example.test\nConta", None), ("abc", None), ("", None),
            ("original@@example.test", None), ("a***@example.test", None),
            ("@example.test", None), (None, None),
        ):
            with self.subTest(email=email):
                self.assertEqual(mask_email(email), expected)

    def test_legacy_labels_are_display_only_and_revoked_with_pairing(self):
        self.gate.pair(42, desktop_identity="owner")
        self.gate.register_account(42, "primary", "owner")
        self.assertEqual(self.gate.desktop_labels(42), {})
        old, tag = self.gate.desktop_accounts(42, "primary")
        self.gate.register_account(42, "primary", "owner", original_only=True, label="abc***xy@example.test")
        self.assertEqual(self.gate.desktop_accounts(42, "primary"), (old, tag))
        self.assertEqual(self.gate.desktop_labels(42), {tag: "abc***xy@example.test"})
        with self.assertRaises(ValueError):
            self.gate.desktop_labels(43)
        data = self.gate._read()
        data["desktop_labels"] = {tag: "raw@example.test", "orphan": "a***@example.test"}
        self.gate._save(data)
        self.assertEqual(self.gate.desktop_labels(42), {})
        self.gate.register_account(42, "primary", "owner", label="a***@example.test")
        self.gate.pair(42, desktop_identity="owner")
        self.assertEqual(self.gate.desktop_labels(42), {})
        self.gate.register_account(42, "primary", "owner", label="a***@example.test")
        self.gate.unpair()
        self.assertNotIn("desktop_labels", self.gate._read())

    def test_workspace_labels_skip_unknown_data_and_keep_original_authorization(self):
        self.gate.pair(42, desktop_identity="owner")
        self.gate.register_account(42, "primary", "owner")
        original = self.gate.desktop_accounts(42, "primary")
        self.assertEqual(self.gate.desktop_workspace_types(42), {})
        self.gate.register_account(42, "primary", "owner", workspace_type="personal")
        self.assertEqual(self.gate.desktop_workspace_types(42), {original[1]: "personal"})
        self.assertEqual(self.gate.desktop_accounts(42, "primary"), original)
        data = self.gate._read()
        data["desktop_workspace_types"] = {original[1]: "texto injetado", "orphan": "business"}
        self.gate._save(data)
        self.assertEqual(self.gate.desktop_workspace_types(42), {})
        self.gate.pair(42, desktop_identity="owner")
        self.assertNotIn("desktop_workspace_types", self.gate._read())

    def test_pinned_numeric_id_bot_and_desktop(self):
        self.gate.pair(42, desktop_identity="accountA")
        self.assertEqual(self.gate.paired_user_id(), 42)
        self.assertTrue(self.gate.allows_desktop(42, "accountA"))
        self.assertFalse(self.gate.allows_desktop(42, "accountB"))
        self.assertFalse(self.gate.allows_desktop(23, "accountA"))
        with self.assertRaises(ValueError):
            self.gate.pair(23)
        raw = self.gate.path.read_text()
        self.assertNotIn("accountA", raw)
        self.assertNotIn("test-token", raw)
        with patch.object(Config, "TELEGRAM_BOT_TOKEN", "different"):
            self.assertIsNone(self.gate.paired_user_id())
        self.gate.unpair()
        self.assertIsNone(self.gate.paired_user_id())
        self.assertFalse(self.gate.allows_desktop(42, "accountA"))

    def test_local_registration_needs_original_pairing_and_separates_workspaces(self):
        self.gate.pair(42, desktop_identity="owner")
        with self.assertRaises(ValueError):
            self.gate.register_account(42, "secondary", "other")
        self.assertEqual(self.gate.register_account(42, "primary","owner",original_only=True), 1)
        self.assertEqual(self.gate.register_account(42, "secondary","other"), 2)
        self.assertEqual(self.gate.register_account(42, "secondary","other"), 2)
        self.assertNotIn("secondary", self.gate.path.read_text())
        tags, unknown = self.gate.desktop_accounts(42, "elsewhere")
        self.assertNotIn(unknown, tags)
        self.gate.unpair()
        with self.assertRaises(ValueError):
            self.gate.desktop_accounts(42,"primary")

    def test_bad_id_damaged_file_and_legacy_grants_fail_closed(self):
        for user in (0, True, -2, 2**52, "42"):
            with self.assertRaises(ValueError):
                self.gate.pair(user)
        self.gate.path.write_text(json.dumps({"key": "k"*48, "authorized_user_id": 42}))
        self.assertIsNone(self.gate.paired_user_id())
        self.gate.path.write_text("{")
        self.assertIsNone(self.gate.paired_user_id())

    async def test_id_is_private_and_cannot_pair(self):
        msg = MagicMock(text="/id", reply_text=AsyncMock())
        update = SimpleNamespace(effective_user=SimpleNamespace(id=42, is_bot=False),
                                 effective_chat=SimpleNamespace(id=42, type="private"),
                                 message=msg, callback_query=None)
        context = SimpleNamespace(application=SimpleNamespace(bot_data={}), user_data={})
        with patch("bot.access.AccessGate", return_value=self.gate):
            with self.assertRaises(ApplicationHandlerStop):
                await authorize(update, context)
            reply = msg.reply_text.await_args
            self.assertIn("<code>42</code>", reply.args[0])
            self.assertIs(reply.kwargs["protect_content"], False)
            self.assertEqual(reply.kwargs["parse_mode"], "HTML")
            button = reply.kwargs["reply_markup"].to_dict()["inline_keyboard"][0][0]
            self.assertEqual(button, {"text": "Copiar ID", "copy_text": {"text": "42"}})
            self.assertFalse(self.gate.path.exists())
            update.effective_chat.type = "group"
            with self.assertRaises(ApplicationHandlerStop):
                await authorize(update, context)
            msg.reply_text.assert_awaited_once()
            self.gate.pair(42)
            update.effective_chat.type = "private"
            msg.text = "/chats"
            await authorize(update, context)
            update.effective_user.id = update.effective_chat.id = 45
            with self.assertRaises(ApplicationHandlerStop):
                await authorize(update, context)
            update.effective_user.id = update.effective_chat.id = 42
            msg.text = "/lock"
            with self.assertRaises(ApplicationHandlerStop):
                await authorize(update, context)
            self.assertIsNone(self.gate.paired_user_id())


class ExampleRPC:
    def __init__(self):
        self.calls = []
        self.active = "a"
        self.workspace_id = None
        self.workspaces = []
        self.queued = []
        self.visible = True
        self.answers = []
        self.account = {"type": "chatgpt", "email": "a@example.test", "workspaceName": "A"}
        self.thread = {"id": "t1", "source": "vscode", "cwd": str(Path.cwd()),
                       "status": {"type": "idle"}, "canAcceptDirectInput": True, "updatedAt": 100}
        self.turn = {"id": "turn1", "status": "completed", "itemsView": "full", "items": [
            {"type": "userMessage", "content": [{"type": "text", "text": "  intenção\noriginal  "}]},
            {"type": "commandExecution", "output": "private log"},
            {"type": "reasoning", "summary": "private reason"},
            {"type": "agentMessage", "text": "resposta\n" * 1000}]}

    async def call(self, method, params):
        self.calls.append((method, params))
        workspace = self.workspace_id or self.account["workspaceName"]
        if method == "account/read":
            return {"account": self.account, "userId": self.active,
                    "workspaceRouting": {"chatgptAccountId": workspace}}
        if method == "account/rateLimits/read":
            return {"accountId": workspace}
        if method == "accountSession/list":
            return {"activeSessionId": self.active, "sessions": [
                {"sessionId": self.active, "isActive": True, "userId": self.active,
                 "selectedWorkspaceAccountId": workspace, "workspaces": self.workspaces}]}
        if method == "thread/queue/list":
            return {"data": self.queued}
        if method == "thread/queue/add":
            self.queued.append({"clientUserMessageId": params["clientUserMessageId"], "id": "q"})
            return {"queuedSubmission": self.queued[-1]}
        if method == "thread/list":
            return {"data": [self.thread] if self.visible else [], "nextCursor": "next"}
        if method == "thread/read":
            return {"thread": self.thread}
        if method == "thread/turns/list":
            return {"data": [self.turn], "nextCursor": "older"}
        raise AssertionError(method)


class DesktopTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.rpc = ExampleRPC()
        bound = (await login(self.rpc)).fingerprint
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "outbox.sqlite"
        self.outbox = Outbox(self.path)
        self.gate = MagicMock()
        self.gate.usage_scope.return_value = "a" * 64
        self.gate.paired_user_id.return_value = 42
        self.gate.desktop_labels.return_value = {}
        self.gate.desktop_workspace_types.return_value = {}
        self.gate.desktop_accounts.side_effect = lambda user, key: (("A",), "A" if key == bound else "B")

        @asynccontextmanager
        async def channel(*, allow_input):
            yield self.rpc

        self.desktop = Desktop(Path.cwd(), True, gate=self.gate, connector=channel, outbox=self.outbox)

    async def test_accounts_discloses_only_verified_addresses_without_saving_them(self):
        gate = self.desktop.gate = AccessGate(self.path.with_name("accounts.json"))
        self.rpc.account["email"] = "fernanda@example.test"

        @asynccontextmanager
        async def connect():
            yield self.rpc

        with (patch.object(Config, "TELEGRAM_BOT_TOKEN", "12345:test-token"),
              patch("core.desktop_profiles.AccessGate", return_value=gate),
              patch("core.desktop_profiles.connect", connect),
              patch("builtins.input", return_value="AUTORIZAR"), patch("builtins.print")):
            await pair_desktop(42)
            await self.desktop.history(42, "t1")
            self.rpc.active = "b"
            self.rpc.account["email"] = "segunda@example.test"
            self.assertEqual(await register_local(), 2)
            self.assertEqual(await register_local(), 2)
            self.desktop.gate = AccessGate(gate.path)
            update = MagicMock(callback_query=None)
            update.effective_user.id = 42
            update.message.text = "/accounts"
            update.effective_message.reply_text = AsyncMock()
            ctx = SimpleNamespace(user_data={}, bot_data={"desktop": self.desktop})
            await dispatch(update, ctx)
            reply = update.effective_message.reply_text.await_args
            text = reply.args[0]
            self.assertIn("Contas autorizadas · 2", text)
            self.assertIn("Conta 1 · Tipo indisponível\n📧 E-mail indisponível", text)
            self.assertIn("✅ Conta 2 · Tipo indisponível · Ativa no servidor local\n📧 segunda@example.test", text)
            self.assertNotIn("fernanda@", text)
            self.assertEqual(text.count("✅"), 1)
            self.assertIn("Confirme a Conta 2", text)
            self.assertIs(reply.kwargs["protect_content"], True)
            keys = reply.kwargs["reply_markup"].inline_keyboard
            self.assertTrue(any(row[0].text == "Confirmar Conta 2" for row in keys))
            self.assertTrue(all("@" not in row[0].callback_data for row in keys))
            for raw in ("fernanda@example.test", "segunda@example.test"):
                self.assertNotIn(raw, gate.path.read_text())
                self.assertNotIn(raw, str(reply.kwargs))
                self.assertNotIn(raw, str(next(a[1] for a in ctx.user_data["panel"][2] if a[0] == "select").entries))
            self.rpc.active = "a"
            self.rpc.account["email"] = "fernanda@example.test"
            await dispatch(update, ctx)
            text = update.effective_message.reply_text.await_args.args[0]
            self.assertIn("✅ Conta 1 · Tipo indisponível · Ativa no servidor local\n📧 fernanda@example.test", text)
            self.assertNotIn("segunda@", text)
            self.assertIn("O bot está usando a Conta 1.", text)
            self.assertNotIn("thread/queue/add", dict(self.rpc.calls))

    def test_workspace_categories_are_explicit_and_never_derived_from_names(self):
        for plan in ("plus", "pro", "free", "prolite", "promax", "go"):
            self.assertEqual(workspace_type(plan), "personal")
        for plan in ("business", "team", "self_serve_business_prolite", "self_serve_business_usage_based"):
            self.assertEqual(workspace_type(plan), "business")
        self.assertEqual(workspace_type("enterprise"), "enterprise")
        self.assertEqual(workspace_type("edu"), "education")
        self.assertEqual(workspace_type("unknown", "workspace"), "organization")
        self.assertEqual(workspace_type(None, "personal"), "personal")
        self.assertIsNone(workspace_type("not-a-plan"))
        self.assertIsNone(workspace_type("plus", "workspace"))
        self.assertIsNone(workspace_type("team", "personal"))

    async def test_same_login_and_email_distinguish_personal_business_and_revoke_both(self):
        gate = self.desktop.gate = AccessGate(self.path.with_name("workspaces.json"))
        self.rpc.account.update(email="exemplo@example.test", workspaceName="nome privado", planType="plus")
        self.rpc.workspace_id = "private-id"
        self.rpc.workspaces = [{"accountId": "company-id", "kind": "workspace"},
                               {"accountId": "private-id", "kind": "personal"}]

        @asynccontextmanager
        async def connect():
            yield self.rpc

        with (patch.object(Config, "TELEGRAM_BOT_TOKEN", "12345:test-token"),
              patch("core.desktop_profiles.AccessGate", return_value=gate),
              patch("core.desktop_profiles.connect", connect),
              patch("builtins.input", return_value="AUTORIZAR"), patch("builtins.print") as output):
            await pair_desktop(42)
            first = await self.desktop.accounts(42)
            self.assertEqual(await self.desktop.select(42, first), 1)
            old, *_ = await self.desktop.history(42, "t1")
            self.rpc.workspace_id = "company-id"
            self.rpc.account["planType"] = "team"
            self.assertIsNone((await self.desktop.accounts(42)).number)
            self.assertEqual(await register_local(), 2)
            self.assertIn("Business", str(output.call_args_list))
            self.desktop.gate = AccessGate(gate.path)
            second = await self.desktop.accounts(42)
            self.assertNotEqual(first.stamp, second.stamp)
            self.assertEqual(second.number, 2)
            update = MagicMock(callback_query=None)
            update.effective_user.id = 42
            update.effective_message.reply_text = AsyncMock()
            update.message.text = "/accounts"
            ctx = SimpleNamespace(user_data={}, bot_data={"desktop": self.desktop})
            await dispatch(update, ctx)
            text = update.effective_message.reply_text.await_args.args[0]
            self.assertIn("Conta 1 · Pessoal", text)
            self.assertIn("✅ Conta 2 · Business · Ativa no servidor local\n📧 exemplo@example.test", text)
            self.assertEqual(text.count("✅"), 1)
            self.assertNotIn("exemplo@example.test", gate.path.read_text())
            for raw in ("nome privado", "company-id", "private-id"):
                self.assertNotIn(raw, text)
                self.assertNotIn(raw, gate.path.read_text())
            self.assertEqual(await self.desktop.select(42, second), 2)
            with self.assertRaises(DesktopError):
                await self.desktop.send(42, old, "rascunho pessoal")
            from bot.desktop import show_history
            await show_history(update, ctx, "t1")
            update.message.text = "teste"
            await dispatch(update, ctx)
            self.assertIn("Enviar à Conta 2 · Business", update.effective_message.reply_text.await_args.args[0])
            self.rpc.workspace_id = "private-id"
            self.rpc.account["planType"] = "plus"
            update.message.text = "/accounts"
            await dispatch(update, ctx)
            text = update.effective_message.reply_text.await_args.args[0]
            self.assertIn("✅ Conta 1 · Pessoal · Ativa no servidor local\n📧 exemplo@example.test", text)
            self.assertIn("Conta 2 · Business", text)
            self.assertNotIn("thread/queue/add", dict(self.rpc.calls))
            self.assertTrue(all(not p["refreshWorkspaceMetadata"] for m, p in self.rpc.calls
                                if m == "accountSession/list"))
            gate.unpair()
            self.assertNotIn("desktop_workspace_types", gate._read())

    async def test_unauthorized_login_never_appears_in_account_list(self):
        self.rpc.active = "b"
        self.rpc.account["email"] = "unknown@example.test"
        self.gate.desktop_accounts.side_effect = lambda *_: (("A", "C"), "B")
        self.gate.desktop_labels.return_value = {"A": "abc***xy@example.test"}
        update = MagicMock(callback_query=None)
        update.message.text = "/accounts"
        update.effective_user.id = 42
        update.effective_message.reply_text = AsyncMock()
        await dispatch(update, SimpleNamespace(user_data={}, bot_data={"desktop": self.desktop}))
        reply = update.effective_message.reply_text.await_args
        text = reply.args[0]
        self.assertIn("Conta 1 · Tipo indisponível", text)
        self.assertIn("Conta 2 · Tipo indisponível", text)
        self.assertNotIn("@", text)
        self.assertIn("não está autorizada", text)
        self.assertNotIn("✅", text)
        self.assertNotIn("unk", text)
        self.assertNotIn("Confirmar Conta", str(reply))

    async def test_accounts_pagination_keeps_active_and_handles_equal_masks(self):
        tags = tuple(str(i) for i in range(11))
        self.gate.desktop_accounts.side_effect = lambda *_: (tags, tags[10])
        self.gate.desktop_labels.return_value = dict.fromkeys(tags, "a***@example.test")
        self.rpc.account["email"] = "aa@example.test"
        update = MagicMock(callback_query=None)
        update.message.text = "/accounts"
        update.effective_user.id = 42
        update.effective_message.reply_text = AsyncMock()
        ctx = SimpleNamespace(user_data={}, bot_data={"desktop": self.desktop})
        await dispatch(update, ctx)
        reply = update.effective_message.reply_text.await_args
        self.assertIn("A Conta 11 está ativa no servidor local.", reply.args[0])
        self.assertIn("Conta 2 ·", reply.args[0])
        more = next(r[0] for r in reply.kwargs["reply_markup"].inline_keyboard if r[0].text == "Mais contas")
        update.callback_query = MagicMock(data=more.callback_data, answer=AsyncMock(), edit_message_text=AsyncMock())
        await dispatch(update, ctx)
        reply = update.callback_query.edit_message_text.await_args
        self.assertIn("✅ Conta 11 · Tipo indisponível · Ativa no servidor local\n📧 aa@example.test", reply.args[0])
        keys = reply.kwargs["reply_markup"].inline_keyboard
        back = next(row[0] for row in keys if row[0].text == "Contas anteriores")
        update.callback_query = MagicMock(data=back.callback_data, answer=AsyncMock(), edit_message_text=AsyncMock())
        await dispatch(update, ctx)
        text = update.callback_query.edit_message_text.await_args.args[0]
        self.assertEqual(text.count("E-mail indisponível"), 6)
        self.assertNotIn("@", text)
        self.assertIn("A Conta 11 está ativa no servidor local.", text)

    async def test_reopens_original_history_with_full_items_and_cursors(self):
        names, cursor = await self.desktop.chats(42, "page")
        self.assertEqual((names[0][0], cursor), ("t1", "next"))
        self.assertTrue(dict(self.rpc.calls)["thread/list"]["useStateDbOnly"])
        self.assertEqual(dict(self.rpc.calls)["thread/list"]["cursor"], "page")
        rev, _, text, cursor = await self.desktop.history(42, "t1", "before")
        self.assertEqual((rev.turn_id, cursor), ("turn1", "older"))
        self.assertEqual(text, "Você\n  intenção\noriginal  \n\nCodex\n" + "resposta\n" * 1000)
        self.assertEqual(dict(self.rpc.calls)["thread/turns/list"]["itemsView"], "full")
        self.assertEqual(dict(self.rpc.calls)["thread/turns/list"]["cursor"], "before")
        self.assertNotIn("thread/resume", dict(self.rpc.calls))
        self.assertNotIn("thread/start", dict(self.rpc.calls))

    def test_reject_summary_and_avoid_unicode_loss(self):
        with self.assertRaises(DesktopError):
            conversation_text({"itemsView": "summary"})
        message = ("🚀 pt-BR\n " * 2000) + "fim  "
        pages = list(chunks(message))
        self.assertEqual("".join(pages), message)
        self.assertTrue(all(len(p.encode("utf-16-le")) <= 6600 for p in pages))

    async def test_sensitive_visible_content_and_full_secret_titles_are_blocked(self):
        with patch.object(Config, "TELEGRAM_BOT_TOKEN", "fake-bot-token"):
            self.rpc.turn["items"][-1]["text"] = "não transmitir fake-bot-token"
            with self.assertRaises(DesktopError):
                await self.desktop.history(42, "t1")
            self.rpc.thread["name"] = "http://localhost/auth/callback?code=abc&state=xyz"
            with self.assertRaises(DesktopError):
                await self.desktop.chats(42)

    async def test_block_unknown_state_mismatched_or_finished_turn_and_approvals(self):
        for state, status, direct, flags in (
                ("notLoaded", "interrupted", True, []), ("notLoaded", "completed", True, []),
                ("idle", "completed", None, []), ("idle", "inProgress", True, []),
                ("active", "completed", True, []), ("active", "inProgress", True, ["waitingOnApproval"])):
            with self.subTest(state=state, status=status):
                self.rpc.thread.update(status={"type": state, "activeFlags": flags}, canAcceptDirectInput=direct)
                self.rpc.turn.update(status=status)
                rev, *_ = await self.desktop.history(42, "t1")
                self.assertIsNone(rev.method)
                with self.assertRaises(DesktopError):
                    await self.desktop.send(42, rev, "nada")
        self.assertFalse(any(k.startswith("turn/") for k, _ in self.rpc.calls))

    async def test_recheck_project_identity_and_revision_before_writing(self):
        rev, *_ = await self.desktop.history(42, "t1")
        self.rpc.thread["updatedAt"] += 1
        with self.assertRaises(DesktopError):
            await self.desktop.send(42, rev, "outdated")
        self.rpc.thread["cwd"] = str(Path.cwd().parent)
        with self.assertRaises(DesktopError):
            await self.desktop.history(42, "t1")
        self.rpc.account["workspaceName"] = "B"
        with self.assertRaises(DesktopError):
            await self.desktop.chats(42)
        self.assertFalse(any(k.startswith("turn/") for k, _ in self.rpc.calls))

    async def test_queue_never_resumes_cold_thread_or_overrides_permissions(self):
        self.rpc.thread.update(status={"type": "notLoaded"}, canAcceptDirectInput=None)
        self.rpc.turn["status"] = "interrupted"
        rev, *_ = await self.desktop.history(42, "t1")
        self.desktop.allow_input = False
        with self.assertRaises(DesktopError):
            await self.desktop.send(42, rev, "nada")
        self.desktop.allow_input = True
        client = await self.desktop.send(42, rev, "texto exato")
        self.assertEqual(self.rpc.calls[-1], ("thread/queue/add", {
            "threadId": "t1", "clientUserMessageId": client,
            "input": [{"type": "text", "text": "texto exato"}]}))
        self.assertEqual(await self.desktop.status(42, "t1"), ("queued", ""))
        self.assertFalse(any(name in ("thread/resume","turn/start","turn/steer") for name, _ in self.rpc.calls))

    async def test_unknown_delivery_survives_restart_and_correlates_exact_turn(self):
        rev, *_ = await self.desktop.history(42, "t1")
        original = self.rpc.call
        async def lost(method, params):
            result = await original(method, params)
            if method == "thread/queue/add":
                raise TimeoutError
            return result
        self.rpc.call = lost
        with self.assertRaises(TimeoutError):
            await self.desktop.send(42, rev, "mensagem-secreta")
        self.assertNotIn(b"mensagem-secreta", self.path.read_bytes())
        self.rpc.queued.clear()
        self.desktop.outbox = Outbox(self.path)
        with self.assertRaises(DesktopError):
            await self.desktop.send(42, rev, "mensagem-secreta")
        self.assertEqual(sum(method=="thread/queue/add" for method, _ in self.rpc.calls), 1)
        self.assertEqual(await self.desktop.status(42, "t1"), ("unknown",""))
        self.rpc.turn["items"][0]["clientId"] = self.outbox.pending("t1").client_id
        self.rpc.turn["items"][-1]["text"] = "texto original"
        self.rpc.turn["status"] = "inProgress"
        self.assertEqual(await self.desktop.status(42, "t1"), ("running",""))
        self.rpc.turn["status"] = "completed"
        self.assertEqual(await self.desktop.status(42, "t1"), ("completed","texto original"))
        self.assertFalse(self.outbox.busy())

    async def test_confirmed_local_recovery_refuses_active_queue_and_never_resubmits(self):
        old, *_ = await self.desktop.history(42, "t1")
        request = await self.desktop.send(42, old, "incerto")
        with self.assertRaises(DesktopError):
            await self.desktop.acknowledge(42, "t1", request)
        self.rpc.queued.clear()
        self.rpc.thread["status"] = {"type": "active"}
        with self.assertRaises(DesktopError):
            await self.desktop.acknowledge(42, "t1", request)
        self.rpc.thread["status"] = {"type": "idle"}
        with self.assertRaises(DesktopError):
            await self.desktop.acknowledge(42, "t1", "outro")
        self.assertTrue(self.outbox.busy())
        await self.desktop.acknowledge(42, "t1", request)
        self.assertFalse(self.outbox.busy())
        self.assertEqual(sum(m == "thread/queue/add" for m, _ in self.rpc.calls), 1)

    async def test_switch_identity_checks_visibility_and_invalidates_prior_confirmation(self):
        self.gate.desktop_accounts.side_effect = lambda user, key: (("A","B"), self.rpc.active.upper())
        old, *_ = await self.desktop.history(42, "t1")
        self.rpc.active = "b"
        with self.assertRaises(DesktopError):
            await self.desktop.history(42, "t1")
        account_b = await self.desktop.accounts(42)
        self.assertEqual(await self.desktop.select(42, account_b), 2)
        with self.assertRaises(DesktopError):
            await self.desktop.send(42, old, "desatualizado")
        current, _, content, _ = await self.desktop.history(42, "t1", previous=old)
        self.assertEqual((current.thread_id,current.turn_id),(old.thread_id,old.turn_id))
        self.assertIn("intenção\noriginal",content)
        self.rpc.visible = False
        with self.assertRaises(DesktopError):
            await self.desktop.history(42, "t1", previous=old)
        with self.assertRaises(DesktopError):
            await self.desktop.send(42, current, "não enviar")
        self.rpc.active = "a"
        with self.assertRaises(DesktopError):
            await self.desktop.select(42, account_b)
        self.assertEqual(await self.desktop.select(42, await self.desktop.accounts(42)), 1)
        self.assertNotIn("thread/queue/add", dict(self.rpc.calls))

    async def test_early_refresh_keeps_original_link_but_drops_draft_on_account_change(self):
        from bot.desktop import safe_dispatch, show_history
        self.gate.desktop_accounts.side_effect = lambda user, key: (("A", "B"), self.rpc.active.upper())
        update = MagicMock(callback_query=None)
        update.effective_user.id = 42
        update.effective_message.reply_text = AsyncMock()
        context = SimpleNamespace(user_data={}, bot_data={"desktop": self.desktop})
        await show_history(update, context, "t1")
        original = context.user_data["link"]
        self.assertIn("target", context.user_data)
        self.rpc.active = "b"
        update.message.text = "/refresh"
        await safe_dispatch(update, context)
        self.assertNotIn("target", context.user_data)
        self.assertIs(context.user_data["link"], original)
        update.message.text = "/accounts"
        await dispatch(update, context)
        def button(markup, name):
            return next(row[0].callback_data for row in markup.inline_keyboard if row[0].text == name)
        markup = update.effective_message.reply_text.await_args.kwargs["reply_markup"]
        query = MagicMock(data=button(markup, "Confirmar Conta 2"),
                          answer=AsyncMock(), edit_message_text=AsyncMock())
        update.callback_query = query
        await dispatch(update, context)
        markup = query.edit_message_text.await_args.kwargs["reply_markup"]
        query.data = button(markup, "Verificar conversa original")
        await dispatch(update, context)
        current = context.user_data["link"]
        self.assertEqual((current.number, current.thread_id), (2, original.thread_id))
        self.assertNotIn("thread/queue/add", dict(self.rpc.calls))

    async def test_confirmed_switch_can_use_same_native_conversation_and_return(self):
        self.gate.desktop_accounts.side_effect = lambda user, key: (("A","B"), self.rpc.active.upper())
        first, *_ = await self.desktop.history(42, "t1")
        self.rpc.active = "b"
        self.assertEqual(await self.desktop.select(42, await self.desktop.accounts(42)), 2)
        second, *_ = await self.desktop.history(42, "t1", previous=first)
        receipt = await self.desktop.send(42, second, "texto da segunda conta")
        self.assertEqual(dict(self.rpc.calls)["thread/queue/add"]["threadId"], first.thread_id)
        self.rpc.queued.clear()
        self.rpc.turn["items"][0]["clientId"] = receipt
        self.rpc.turn["items"][-1]["text"] = "Resposta na mesma conversa"
        self.assertEqual(await self.desktop.status(42, "t1", receipt),
                         ("completed", "Resposta na mesma conversa"))
        self.rpc.active = "a"
        await self.desktop.select(42, await self.desktop.accounts(42))
        again, _, content, _ = await self.desktop.history(42, "t1", previous=second)
        self.assertEqual(again.thread_id, first.thread_id)
        self.assertIn("Resposta na mesma conversa", content)

    async def test_unknown_login_and_cross_account_pending_are_rejected(self):
        rev, *_ = await self.desktop.history(42, "t1")
        await self.desktop.send(42, rev, "olá")
        self.rpc.active = "b"
        with self.assertRaises(DesktopError):
            await self.desktop.select(42, await self.desktop.accounts(42))
        self.gate.desktop_accounts.side_effect = lambda *_: (("A","B"),"B")
        with self.assertRaises(DesktopError):
            await self.desktop.select(42, await self.desktop.accounts(42))

    async def test_only_explicit_confirmed_reply_returns_to_matching_chat(self):
        service = MagicMock()
        service.gate.paired_user_id.return_value = 42
        service.status = AsyncMock(side_effect=[("queued", ""),("completed","resposta única")])
        msg = MagicMock(edit_text=AsyncMock())
        with patch("bot.desktop.asyncio.sleep", new=AsyncMock()):
            await receive_reply(service, 42, "t1", "req", msg)
        service.status.assert_awaited_with(42, "t1", "req")
        msg.edit_text.assert_awaited_once()
        self.assertIn("resposta única", msg.edit_text.await_args.args[0])
        service.status = AsyncMock(return_value=("completed", "oculto"))
        service.gate.paired_user_id.return_value = None
        with patch("bot.desktop.asyncio.sleep", new=AsyncMock()):
            await receive_reply(service, 42, "t1", "req", msg)
        msg.edit_text.assert_awaited_once()

    async def test_repeated_confirmation_after_timeout_never_replays(self):
        self.desktop.send = AsyncMock(side_effect=TimeoutError)
        update = MagicMock(callback_query=None)
        update.effective_user.id = 42
        update.message.text = "/chats"
        update.effective_message.reply_text = AsyncMock()
        context = SimpleNamespace(user_data={}, bot_data={"desktop": self.desktop})
        await dispatch(update, context)
        self.assertIs(update.effective_message.reply_text.await_args.kwargs["protect_content"], True)
        markup = update.effective_message.reply_text.await_args.kwargs["reply_markup"]
        update.callback_query = MagicMock(data=markup.inline_keyboard[0][0].callback_data,
                                          answer=AsyncMock(), edit_message_text=AsyncMock())
        query = update.callback_query
        await dispatch(update, context)
        update.callback_query = None
        update.message.text = "continue"
        await dispatch(update, context)
        self.desktop.send.assert_not_awaited()
        query.data = update.effective_message.reply_text.await_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data
        update.callback_query = query
        correct = query.data
        query.data = "pc:old:0"
        await dispatch(update, context)
        self.desktop.send.assert_not_awaited()
        query.data = correct
        with self.assertRaises(TimeoutError):
            await dispatch(update, context)
        await dispatch(update, context)
        self.desktop.send.assert_awaited_once()

    async def test_proxy_handshake_advertises_native_queue_support(self):
        from wsproto.events import AcceptConnection
        async def events():
            yield AcceptConnection()
        client = LocalRPC(MagicMock())
        client._send = AsyncMock()
        client.events = events()
        client.call = AsyncMock(return_value={"codexHome": str(Path.home() / ".codex")})
        await client._handshake()
        self.assertIs(client.call.await_args.args[1]["capabilities"]["experimentalApi"], True)

    async def test_transport_forbids_other_methods(self):
        for allow in (True, False):
            client = LocalRPC(MagicMock(), allow_input=allow)
            for method in ["thread/resume", "thread/fork", "thread/compact/start", "account/login/start",
                           "account/logout", "accountSession/switch", "thread/start", "command/exec",
                           "turn/start", "turn/steer", "thread/queue/add"]:
                with self.assertRaises(DesktopError):
                    await client.call(method, {})
            client.process.stdin.write.assert_not_called()

    def test_proxy_does_not_inherit_credentials(self):
        with patch("pathlib.Path.is_file", return_value=True), patch("pathlib.Path.exists", return_value=True):
            command, env = proxy_options()
        self.assertEqual(command[1:4], ["app-server", "proxy", "--sock"])
        self.assertNotIn("TELEGRAM_BOT_TOKEN", env)
        self.assertNotIn("CODEX_HOME", env)
        self.assertNotIn("OPENAI_API_KEY", env)

    def test_desktop_is_separate_from_isolated_login_handlers(self):
        app = build_desktop_application("1234:test", self.desktop)
        commands = set().union(*(getattr(h, "commands", set()) for h in app.handlers[0]))
        self.assertIn("refresh", commands)
        self.assertTrue({"accounts","status"}.issubset(commands))
        self.assertFalse(commands.intersection({"login", "new", "cd", "bankedreset"}))
