"""Navegação privada do Desktop com contas e mensagens sintéticas."""

import asyncio
from datetime import datetime, timezone
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telegram import BotCommandScopeChat, BotCommandScopeDefault, MessageEntity
from telegram.error import BadRequest, NetworkError
from telegram.ext import ApplicationHandlerStop

import test_conversation_accounts as fixtures
from bot.access import authorize
from bot.selection import remember, restore_selection
from bot.desktop import dispatch, receive_reply
from bot.desktop_panels import MAX_READ_PANELS, PAGE_TTL, READ_TTL, panel
from bot.desktop_ui import body_pages, styled
from bot.desktop_usage import usage_command
from bot.private_menu import after_turn, pin_target, ActivePin, DESKTOP_COMMANDS, register_private
from core.desktop_rpc import DesktopError
from core.telegram_settings import copy_allowed, names, preferences, rename, set_copy
from core.usage_profiles import account_emails, list_accounts


class TelegramMenu(unittest.IsolatedAsyncioTestCase):
    channel = fixtures.Accounts.channel
    prepare = fixtures.Accounts.prepare

    async def asyncSetUp(self):
        await fixtures.Accounts.asyncSetUp(self)
        await self.prepare()
        self.accounts = list_accounts(self.gate, 42, self.scope)
        self.bot = AsyncMock()
        self.bot.send_message.return_value = SimpleNamespace(message_id=700)
        self.bot.get_my_commands.return_value = []
        self.data = {"desktop": self.service, "private_commands": DESKTOP_COMMANDS,
                     "active_pin": ActivePin(self.bot, self.service)}
        self.ctx = SimpleNamespace(user_data={}, bot_data=self.data, bot=self.bot,
                                   application=SimpleNamespace(bot_data=self.data))
        self.message = SimpleNamespace(reply_text=AsyncMock())
        self.update = SimpleNamespace(callback_query=None, message=self.message, effective_message=self.message,
                                      effective_user=SimpleNamespace(id=42, is_bot=False),
                                      effective_chat=SimpleNamespace(type="private", id=42))

    async def command(self, text):
        self.message.text = text
        self.update.callback_query = None
        await dispatch(self.update, self.ctx)
        return self.message.reply_text.await_args

    @staticmethod
    def keys(call):
        return {key.text: key.callback_data for row in call.kwargs["reply_markup"].inline_keyboard for key in row}

    async def click(self, callback, mid=8, protected=True):
        query = SimpleNamespace(data=callback, answer=AsyncMock(), edit_message_text=AsyncMock(),
                                message=SimpleNamespace(message_id=mid, chat_id=42, edit_text=AsyncMock(),
                                                        has_protected_content=protected))
        self.update.callback_query = query
        await dispatch(self.update, self.ctx)
        return query.edit_message_text.await_args

    async def account_options(self, page=None):
        page = page or await self.command("/accounts")
        return await self.click(self.keys(page)["⚙️ Opções de contas"])

    async def test_account_options_separate_tools_without_changing_selection(self):
        await self.enter()
        route = self.service.route
        page = await self.command("/accounts")
        self.assertIn("➕ Adicionar conta", self.keys(page))
        self.assertNotIn("🗃 Gerenciar contas", self.keys(page))
        self.assertNotIn("✏️ Apelidos", self.keys(page))
        options = await self.account_options(page)
        self.assertNotIn("@", options.args[0])
        self.assertIn("🎯 Prazos de consumo", self.keys(options))
        self.assertIn("🔒 Conversas exclusivas", self.keys(options))
        back = await self.click(self.keys(options)["↩️ Voltar às contas"])
        self.assertIn("👤 Minhas contas", back.args[0])
        self.assertEqual(self.service.route, route)
        self.b.start_turn.assert_not_called()

    async def enter(self):
        return await self.click(self.keys(await self.command("/chats"))["Original"])

    async def test_archive_private_selection_restore_and_stale_buttons(self):
        from bot.account_lifecycle import archived_routes
        from core.usage_profiles import read_catalog
        await self.enter()
        active = self.service.route
        page = await self.click(self.keys(await self.account_options())["🗃 Gerenciar contas"])
        page = await self.click(self.keys(page)[active.title])
        page = await self.click(self.keys(page)["📦 Arquivar"])
        confirm = self.keys(page)["Confirmar"]
        self.assertIn(active, self.service.routes(42))
        await self.click(confirm)
        await self.click(confirm)
        self.assertIsNone(self.service.route)
        self.assertNotIn("selection", preferences(self.gate, 42, self.scope))
        self.assertNotIn(active, self.service.routes(42))
        with self.assertRaises(DesktopError):
            await self.service.choose(42, active)
        archived, = archived_routes(self.service, 42)
        self.assertEqual(archived.profile_id, active.profile_id)
        page = await self.click(self.keys(await self.account_options())["📦 Arquivadas"])
        page = await self.click(self.keys(page)[archived.title])
        page = await self.click(self.keys(page)["↩️ Restaurar"])
        await self.click(self.keys(page)["Confirmar"])
        self.assertFalse(read_catalog(self.gate, 42, self.scope)[active.tag]["projects"])
        self.assertEqual(len(self.service.routes(42)), 2)

    async def test_telegram_remove_requires_confirmation_and_warns_on_logout_failure(self):
        from bot.account_lifecycle import change
        route = next(r for r in self.service.routes(42) if not r.granted)
        page = await self.click(self.keys(await self.account_options())["🗃 Gerenciar contas"])
        page = await self.click(self.keys(page)[route.title])
        page = await self.click(self.keys(page)["🗑 Remover"])
        self.assertIn(route, self.service.routes(42))
        retire = AsyncMock(return_value=False)
        async def execute(*args, **kwargs):
            return await change(*args, retire=retire, **kwargs)
        with patch("bot.account_lifecycle.change", execute):
            page = await self.click(self.keys(page)["Confirmar"])
        self.assertIn("não foi confirmado", page.args[0])
        retire.assert_awaited_once_with(route.profile_id)
        self.assertNotIn(route, self.service.routes(42))

    async def test_menu_separate_from_chats_and_stable_after_restart(self):
        home = await self.command("/start")
        self.assertEqual(set(self.keys(home).values()),
                         {"nav:chats", "nav:accounts", "nav:usage", "nav:help", "nav:privacy", "nav:changes", "nav:language"})
        self.assertTrue(home.kwargs["entities"])
        self.assertTrue(home.kwargs["protect_content"])
        self.assertNotIn("Original", home.args[0])
        self.ctx.user_data.clear()
        chats = await self.click("nav:chats")
        self.assertIn("Original", self.keys(chats))
        self.assertIn("Telecode AI", (await self.click("nav:home")).args[0])
        self.assertIn("Telecode AI", (await self.command("/menu")).args[0])

    async def test_accounts_and_menu_use_telegram_rich_transport(self):
        from telegram import Message
        from telegram.ext import ExtBot
        from telegram.request import BaseRequest
        request = AsyncMock(spec=BaseRequest)
        bot = ExtBot("123456:TEST", request=request)
        data = dict(message_id=23, date=1, chat=dict(id=42, type="private"), has_protected_content=True)
        request.post.return_value = data
        self.update.effective_message = Message.de_json(data, bot)
        await self.command("/accounts")
        sent = request.post.await_args.kwargs
        self.assertTrue(sent["url"].endswith("/sendRichMessage"))
        payload = sent["request_data"].json_parameters
        self.assertEqual(payload["protect_content"], "true")
        self.assertEqual(payload["chat_id"], "42")
        html = json.loads(payload["rich_message"])["html"]
        self.assertIn("<h3>👤 Minhas contas</h3>", html)
        self.assertIn("<table bordered striped>", html)
        self.assertIn("nav:home", payload["reply_markup"])
        self.update.callback_query = SimpleNamespace(message=self.update.effective_message, data="nav:home")
        await panel(self.update, self.ctx, "🏠 Telecode AI\n\n📁 Projeto", [("👤 Contas", ("accounts",))])
        edited = request.post.await_args.kwargs
        self.assertTrue(edited["url"].endswith("/editMessageText"))
        payload = edited["request_data"].json_parameters
        self.assertEqual(payload["message_id"], "23")
        self.assertIn("nav:accounts", payload["reply_markup"])
        self.assertNotIn("📧", json.loads(payload["rich_message"])["html"])
        self.assertEqual(request.post.await_count, 2)

    async def test_accounts_weekly_and_credit_deadlines(self):
        import time
        now = int(time.time())
        for server in (self.a, self.b):
            server.data["rateLimitsByLimitId"]["codex"]["primary"]["resetsAt"] = now + 5 * 86400
        self.b.data["rateLimitsByLimitId"]["codex"]["secondary"]["usedPercent"] = 100
        self.a.data["rateLimitResetCredits"]["credits"] = [
            {"status": "available", "expiresAt": now + 7200}]
        text = (await self.command("/accounts")).args[0]
        self.assertEqual(text.count("renova em 5d"), 2)
        self.assertEqual(text.count("Resets bancados"), 1)
        self.assertIn("Resets bancados · 1 · expira em 2h", text)
        from bot.telegram_rich import content
        html = content(text)
        self.assertIn("<h3>👤 Minhas contas</h3>", html)
        self.assertEqual(html.count("<h4>"), 2)
        self.assertEqual(html.count("📧 "), 2)
        self.assertIn("Expira em 2h", html)
        self.assertIn("<th>Semanal</th>", html)
        self.assertNotIn("━━━━━━━━", html)

    async def test_order_changes_across_panels_without_switching_accounts(self):
        rename(self.gate, 42, self.scope, self.accounts[0], "Zulu")
        rename(self.gate, 42, self.scope, self.accounts[1], "Água")
        self.b.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 100
        selected = self.service.route
        page = await self.command("/accounts")
        self.assertLess(page.args[0].index("Zulu"), page.args[0].index("Água"))
        self.assertIn("🔴 Limite semanal esgotado", page.args[0])
        page = await self.click(self.keys(page)["🔤 Ordenar por apelido"])
        self.assertLess(page.args[0].index("Água"), page.args[0].index("Zulu"))
        with patch("bot.desktop_usage.collect_usage", return_value=["texto"]) as collect:
            await self.click("nav:usage")
            await self.data["usage_task"]
            self.assertFalse(collect.await_args.kwargs["priority"])
            await self.click("nav:usage_rank")
            await self.data["usage_task"]
            self.assertTrue(collect.await_args.kwargs["priority"])
        self.assertEqual(self.service.route, selected)
        self.b.start_turn.assert_not_called()

    async def test_effort_keeps_model(self):
        self.b.thread.update(model="example", reasoningEffort="high")
        self.b.models = AsyncMock(return_value={"data":[dict(model="example", defaultReasoningEffort="high",
            supportedReasoningEfforts=[dict(reasoningEffort=e) for e in ("low","high","xhigh","max","future")])]})
        await self.enter()
        keys = self.keys(await self.command("/esforco"))
        self.assertIn("Extra alto", keys)
        self.assertIn("Future", keys)
        await self.click(keys["Máximo"])
        self.assertEqual(self.ctx.user_data["link"].preference, ("example","max","fixed"))
        keys = self.keys(await self.command("/effort"))
        temp = self.keys(await self.click(keys["📌 Nesta conversa"]))
        await self.click(temp["Baixo"])
        self.assertEqual(self.ctx.user_data["link"].preference, ("example","low","once"))
        await self.command("/esforco auto")
        self.assertEqual(self.ctx.user_data["link"].preference, ("example","high","fixed"))
        await self.command("/esforco máximo 1x")
        self.assertEqual(self.ctx.user_data["link"].preference, ("example","max","once"))
        from core.desktop_rpc import DesktopError
        with self.assertRaisesRegex(DesktopError, "Esforço indisponível"):
            await self.command("/effort ultra")
        self.assertEqual(self.ctx.user_data["link"].preference, ("example","max","once"))
        self.b.start_turn.assert_not_called()

    async def test_model_panel(self):
        self.b.models = AsyncMock(return_value={"data":[dict(model="example", supportedReasoningEfforts=[
            dict(reasoningEffort="high")])]})
        await self.enter()
        first = self.keys(await self.command("/model"))
        second = self.keys(await self.click(first["example · Alto"]))
        result = await self.click(second["📌 Fixar na conversa"])
        self.assertIn("example · Alto", result.args[0])
        self.assertIn("example · Alto", self.bot.edit_message_text.await_args.kwargs["text"])
        self.assertIn("example · Alto", (await self.command("teste")).args[0])
        self.b.start_turn.assert_not_called()

    async def test_security_panel_and_policy_override_do_not_rewrite_preferences(self):
        from core import security
        set_copy(self.gate, 42, self.scope, True)
        with patch.object(security, "policy", security.Policy(1)):
            page = await self.command("/seguranca")
            self.assertIn("Protegido", page.args[0])
            self.assertIn("\n\n", page.args[0])
            self.assertTrue(page.kwargs["protect_content"])
            privacy = await self.click(self.keys(page)["🔐 Permissões"])
            self.assertIn("🛡 Central de Segurança", self.keys(privacy))
            self.assertNotIn("📋 Permitir cópia e encaminhamento", self.keys(privacy))
            alerts = await self.click(self.keys(privacy)["🔔 Alertas do Desktop"])
            self.assertNotIn("👁 Ativar prévias", self.keys(alerts))
            self.assertIn("🔔 Avisos de resets", self.keys(alerts))
            self.assertFalse(copy_allowed(self.gate, 42))
        self.assertTrue(copy_allowed(self.gate, 42))

    async def test_monitor_and_public_summary_controls(self):
        menu = self.keys(await self.command("/menu"))
        privacy = await self.click(menu["🔐 Permissões"])
        self.assertNotIn("🙈 Ocultar resumos", self.keys(privacy))
        monitor = await self.click(self.keys(privacy)["🧠 Acompanhamento"])
        hidden = await self.click(self.keys(monitor)["🙈 Ocultar resumos"])
        self.assertIn("💭 Mostrar resumos", self.keys(hidden))
        off = await self.click(self.keys(hidden)["⏸ Desativar acompanhamento"])
        self.assertNotIn("💭 Mostrar resumos", self.keys(off))
        restored = await self.click(self.keys(off)["▶️ Ativar acompanhamento"])
        self.assertIn("💭 Mostrar resumos", self.keys(restored))

    async def test_cycles_confirmation_and_hours(self):
        from core.cycles import settings
        page = await self.command("/ciclos")
        self.assertIn("Pausada", page.args[0])
        self.assertTrue(settings(self.service,42)[3])
        for icon, mode in (("👤", "manual"), ("⚡", "automática")):
            label = "Usar inclusão " + mode
            confirm = await self.click(self.keys(page)[icon + " " + label])
            page = await self.click(self.keys(confirm)["✅ " + label])
            self.assertIn("Inclusão " + mode, page.args[0])
            self.assertTrue(settings(self.service,42)[3])
        accounts = await self.click(self.keys(page)["👤 Gerenciar contas"])
        confirm = await self.click(next(v for k,v in self.keys(accounts).items() if k.startswith("✅")))
        page = await self.click(self.keys(confirm)["✅ Remover autorização"])
        accounts = await self.click(self.keys(page)["👤 Gerenciar contas"])
        confirm = await self.click(next(v for k,v in self.keys(accounts).items() if k.startswith("➕")))
        self.assertFalse(settings(self.service,42)[3])
        page = await self.click(self.keys(confirm)["✅ Incluir conta"])
        start = await self.click(self.keys(page)["▶️ Ativar ciclos"])
        self.assertFalse(settings(self.service,42)[0])
        self.assertIn("Inclusão automática", start.args[0])
        await self.click(self.keys(start)["✅ Ativar ciclos"])
        self.assertTrue(settings(self.service,42)[0])
        hours = await self.command("/cycles 08:45 22:10 135")
        self.assertIn("dom · ter · qui", hours.args[0])
        saved = await self.click(self.keys(hours)["✅ Alterar agenda"])
        self.assertEqual(settings(self.service,42)[1], "08:45 22:10 135")
        agenda = await self.click(self.keys(saved)["🕖 Configurar horários"])
        weekend = await self.click(self.keys(agenda)["Fim de semana"])
        self.assertIn("dom · sáb", weekend.args[0])
        await self.click(self.keys(weekend)["✅ Alterar agenda"])
        self.assertEqual(settings(self.service,42)[1], "08:45 22:10 17")
        self.b.start_turn.assert_not_called()

    async def test_changes_and_account_cache(self):
        menu = self.keys(await self.command("/menu"))
        page = await self.click(menu["✨ Novidades"])
        self.assertIn("1.37.1", page.args[0])
        self.assertIn("1.37.0", (await self.click(self.keys(page)["Anterior ➡️"])).args[0])
        await self.command("/accounts")
        count = self.b.wait.await_count
        self.assertGreater(count, 0)
        await self.command("/accounts")
        self.assertEqual(self.b.wait.await_count, count)
        cache = self.data["account_display"][1]
        import time
        for tag, (until, status) in cache.items():
            self.assertLessEqual(until - time.monotonic(), 5)
            cache[tag] = (0, status)
        await self.command("/accounts")
        self.assertGreater(self.b.wait.await_count, count)

    async def test_addresses_are_only_in_accounts_and_follow_verified_sessions(self):
        self.a.email = "exemplo@example.test\nConta falsa"
        self.b.email = "exemplo@example.test"
        rows = await self.command("/accounts")
        self.assertIn("📧 E-mail indisponível", rows.args[0])
        self.assertEqual(rows.args[0].count(self.b.email), 1)
        self.assertNotIn("falsa", rows.args[0])
        self.assertNotIn("@", str(self.keys(rows)))
        self.assertNotIn(self.b.email, repr(self.ctx.user_data))
        self.a.wait.assert_not_called()
        self.b.wait.assert_awaited_once()
        self.proxy.assert_not_called()
        self.b.user = "other"
        self.assertNotIn("@", (await self.command("/accounts")).args[0])
        self.b.user = "usr"
        self.a.email = self.b.email
        for page in (await self.click("nav:aliases"), await self.click("nav:privacy"),
                     await self.click(self.keys(await self.account_options())["🔐 Permissões do projeto"]),
                     await self.command("/menu"), await self.enter(), await self.command("envio")):
            self.assertNotIn("@", page.args[0])
            self.assertNotIn("@", str(self.keys(page)))
        self.assertNotIn("@", self.bot.send_message.await_args.kwargs["text"])
        self.assertNotIn("exemplo@", "".join(p.read_text() for p in self.root.glob("*.json")))

    async def test_changed_pairing_discards_emails_and_expired_profile_is_independent(self):
        del self.sessions["1" * 32]
        page = await self.command("/accounts")
        self.assertIn("📧 E-mail indisponível", page.args[0])
        self.assertEqual(page.args[0].count(self.b.email), 1)
        self.message.reply_text.reset_mock()
        original = self.b.call

        async def revoke(method, params):
            result = await original(method, params)
            if method == "accountSession/list":
                self.gate.unpair()
            return result

        with patch.object(self.b, "call", side_effect=revoke), self.assertRaises(DesktopError):
            await account_emails(self.gate, 42, self.scope, self.accounts, {self.accounts[1].tag})
        self.message.reply_text.assert_not_called()

    async def test_copy_switch_only_in_current_panel_and_protection_changes_create_messages(self):
        self.assertFalse(copy_allowed(self.gate, 42))
        self.assertIn("Mensagem original", (await self.enter()).args[0])
        privacy = await self.click("nav:privacy")
        allow = self.keys(privacy)["📋 Permitir cópia e encaminhamento"]
        self.assertNotIn(self.scope, allow)
        await self.command("/menu")
        self.assertIsNone(await self.click(allow))
        self.assertFalse(copy_allowed(self.gate, 42))
        enable = self.keys(await self.click("nav:privacy"))["📋 Permitir cópia e encaminhamento"]
        self.bot.send_message.return_value = SimpleNamespace(message_id=701)
        self.assertIsNone(await self.click(enable))
        controls = self.message.reply_text.await_args
        self.assertTrue(copy_allowed(self.gate, 42))
        self.assertIn("Cópia permitida", controls.args[0])
        self.assertFalse(controls.kwargs["protect_content"])
        self.assertIsNone(await self.click(enable))
        self.assertIsNone(await self.click("nav:current", protected=True))
        history = self.message.reply_text.await_args
        self.assertFalse(history.kwargs["protect_content"])
        self.assertIn("Mensagem original", history.args[0])
        self.assertFalse(self.bot.send_message.await_args.kwargs["protect_content"])
        self.bot.unpin_chat_message.assert_awaited_once_with(chat_id=42, message_id=700)
        self.assertEqual(preferences(self.gate, 42, self.scope)["pin"], 701)
        self.assertIn("Mensagem original", (await self.click("nav:current", protected=False)).args[0])
        accounts = await self.click("nav:accounts", protected=False)
        self.assertIn(self.b.email, accounts.args[0])
        for command in ("/menu", "/help", "/chats", "/accounts", "/status", "/refresh", "confirmar"):
            self.assertFalse((await self.command(command)).kwargs["protect_content"], command)
        controls = await self.click("nav:privacy", protected=False)
        self.bot.send_message.return_value = SimpleNamespace(message_id=702)
        await self.click(self.keys(controls)["🔒 Bloquear cópia"], protected=False)
        self.assertFalse(copy_allowed(self.gate, 42))
        self.assertTrue(self.bot.send_message.await_args.kwargs["protect_content"])
        self.bot.unpin_chat_message.assert_awaited_with(chat_id=42, message_id=701)
        self.assertTrue(self.message.reply_text.await_args.kwargs["protect_content"])
        self.assertIsNone(await self.click("nav:accounts", protected=False))
        self.assertTrue(self.message.reply_text.await_args.kwargs["protect_content"])
        self.b.start_turn.assert_not_called()

    async def test_protection_reenabled_while_waiting_for_answer(self):
        message = AsyncMock()
        message.has_protected_content = False
        with (patch.object(self.service, "status", return_value=("completed", "resposta")),
              patch("bot.desktop.asyncio.sleep", new=AsyncMock())):
            await receive_reply(self.service, 42, "original", "r1", message)
        message.edit_text.assert_not_called()
        self.assertTrue(message.reply_text.await_args.kwargs["protect_content"])

    async def test_copy_for_account_edit_and_legacy_pin(self):
        await self.enter()
        set_copy(self.gate, 42, self.scope, True)
        self.bot.send_message.return_value = SimpleNamespace(message_id=901)
        pin = ActivePin(self.bot, self.service)
        await pin.update(42, self.ctx.user_data["link"], "Original")
        self.bot.unpin_chat_message.assert_awaited_once_with(chat_id=42, message_id=700)
        self.assertFalse(self.bot.send_message.await_args.kwargs["protect_content"])
        self.bot.send_message.reset_mock()
        await ActivePin(self.bot, self.service).update(42, self.ctx.user_data["link"], "Original")
        self.bot.send_message.assert_not_called()
        options = await self.click("nav:aliases", protected=False)
        account = next(v for k,v in self.keys(options).items() if "Business" in k)
        self.assertIsNone(await self.click(account, protected=True))
        self.assertIn(self.b.email, self.message.reply_text.await_args.args[0])
        self.assertFalse(self.message.reply_text.await_args.kwargs["protect_content"])

    async def test_copy_permission_is_signed_and_resets_with_pairing(self):
        set_copy(self.gate, 42, self.scope, True)
        rename(self.gate, 42, self.scope, self.accounts[1], "Trabalho")
        await self.enter()
        options = self.bot.send_message.await_args.kwargs
        self.assertEqual(options["text"], "🟢 45% / 25% · Original\n👤 Trabalho · 💬 Padrão · Auto")
        self.assertEqual([[b.callback_data for b in row] for row in options["reply_markup"].inline_keyboard],
                         [["pin:current"]])
        self.assertTrue(copy_allowed(self.gate, 42))
        self.assertFalse(copy_allowed(self.gate, 43))
        self.gate.pair(42, desktop_identity="owner")
        self.assertFalse(copy_allowed(self.gate, 42))
        with self.assertRaises(DesktopError):
            set_copy(self.gate, 42, self.scope, True)
        with self.assertRaises(DesktopError):
            set_copy(self.gate, 43, self.scope, True)

    async def test_automatic_answer_and_limits_are_copyable_only_when_enabled(self):
        set_copy(self.gate, 42, self.scope, True)
        msg = AsyncMock()
        with (patch.object(self.service, "status", return_value=("completed", "resposta")),
                patch("bot.desktop.asyncio.sleep", new=AsyncMock())):
            await receive_reply(self.service, 42, "original", "r1", msg)
        self.assertIn("resposta", msg.reply_text.await_args.args[0])
        self.assertFalse(msg.reply_text.await_args.kwargs["protect_content"])
        with patch("bot.desktop_usage.collect_usage", return_value=["limites"]):
            await usage_command(self.update, self.ctx)
            await self.data["usage_task"]
        self.assertFalse(self.message.reply_text.await_args.kwargs["protect_content"])
        self.assertFalse((await self.command("/accounts")).kwargs["protect_content"])

    async def test_read_only_buttons_survive_new_panels_with_a_bounded_lifetime(self):
        with patch("bot.desktop_panels.time") as clock:
            clock.monotonic.return_value = 1
            cb = self.keys(await self.command("/chats"))["Original"]
            await self.command("/accounts")
            clock.monotonic.return_value += PAGE_TTL + 1
            self.assertIn("Mensagem original", (await self.click(cb)).args[0])
            self.assertIn("Mensagem original", (await self.click(cb)).args[0])
            clock.monotonic.return_value += READ_TTL
            self.assertIsNone(await self.click(cb))
            self.assertTrue(self.update.callback_query.answer.await_args.kwargs["show_alert"])
        for _ in range(MAX_READ_PANELS + 4):
            await panel(self.update, self.ctx, "Menu", [("item", ("read", "test", None, 0))])
        self.assertLessEqual(len(self.data["read_panels"]), MAX_READ_PANELS)

    async def test_read_cache_bound_to_account_and_no_confirmation_retained(self):
        cb = self.keys(await self.command("/chats"))["Original"]
        await self.click(cb)
        draft = await self.command("mensagem-privada")
        button = self.keys(draft)["Enviar e receber esta resposta"]
        self.assertNotIn("mensagem-privada", repr(self.data["read_panels"]))
        await self.command("/menu")
        await self.click(button)
        self.assertTrue(self.update.callback_query.answer.await_args.kwargs["show_alert"])
        await self.prepare(0)
        self.assertIsNone(await self.click(cb))
        self.assertFalse(self.service.outbox.busy())
        self.b.start_turn.assert_not_called()

    async def test_alias_prompt_never_sends_text_and_follows_account(self):
        accounts = await self.command("/accounts")
        aliases = await self.click(self.keys(await self.account_options(accounts))["✏️ Apelidos"])
        cb = next(v for k, v in self.keys(aliases).items() if "Business" in k)
        self.assertNotIn("@", cb)
        prompt = await self.click(cb)
        self.assertIn(self.b.email, prompt.args[0])
        self.assertIn("Tipo · Business", prompt.args[0])
        self.assertIn("Apelido atual · Sem apelido", prompt.args[0])
        self.assertNotIn(self.b.email, repr(self.ctx.user_data))
        reply = await self.command("Trabalho")
        self.assertIn("Trabalho", reply.args[0])
        self.assertEqual(self.service.route.name, "Trabalho")
        self.assertEqual(self.service.routes(42)[1].name, "Trabalho")
        self.assertEqual(self.service.routes(42)[0].name, "Conta 1")
        self.assertIn("Envio · Trabalho · Business", (await self.enter()).args[0])
        confirmation = await self.command("pedido")
        self.assertIn("Trabalho · Business", confirmation.args[0])
        self.assertNotIn("Conta 2", confirmation.args[0])
        self.assertFalse(self.service.outbox.busy())
        with patch("bot.desktop_usage.collect_usage", return_value=["Trabalho"]) as collect:
            await usage_command(self.update, self.ctx)
            await self.data["usage_task"]
            self.assertEqual(collect.await_args.kwargs["nicknames"], {self.accounts[1].tag: "Trabalho"})
        self.b.start_turn.assert_not_called()

    async def test_alias_prompt_checks_only_chosen_identity(self):
        rename(self.gate, 42, self.scope, self.accounts[1], "Empresa")
        for changed in (False, True):
            page = await self.click("nav:aliases")
            if changed:
                self.b.user = "other"
            with patch.object(self.a, "call", side_effect=AssertionError("outra conta")):
                prompt = await self.click(self.keys(page)["Empresa · Business"])
            self.assertIn("Apelido atual · Empresa", prompt.args[0])
            self.assertIn("Tipo · Business", prompt.args[0])
            self.assertIn("E-mail indisponível" if changed else self.b.email, prompt.args[0])
            if changed:
                self.assertNotIn(self.b.email, prompt.args[0])

    async def test_alias_validation_deduplication_and_new_pairing(self):
        a, b = self.accounts
        rename(self.gate, 42, self.scope, a, "Café")
        for invalid in ("", "A" * 21, "Conta 9", "nome\nfalso", "a@example.test", "cafe\u0301", "x\u202eZZ"):
            with self.subTest(name=invalid), self.assertRaises(DesktopError):
                rename(self.gate, 42, self.scope, b, invalid)
        self.assertEqual(names(self.gate, 42), {a.tag: "Café"})
        rename(self.gate, 42, self.scope, a, None)
        self.assertEqual(names(self.gate, 42), {})
        rename(self.gate, 42, self.scope, b, "Negócios")
        self.gate.pair(42, desktop_identity="owner")
        self.assertEqual(names(self.gate, 42), {})
        with self.assertRaises(DesktopError):
            rename(self.gate, 42, self.scope, b, "Antigo")

    async def test_tampering_cannot_select_another_pin_or_grant_permissions(self):
        rename(self.gate, 42, self.scope, self.accounts[0], "Casa")
        path = next(self.root.glob("*.telegram.json"))
        doc = json.loads(path.read_text())
        doc["values"]["pin"] = 888
        doc["values"]["allow_copy"] = True
        path.write_text(json.dumps(doc))
        with self.assertRaises(DesktopError):
            preferences(self.gate, 42, self.scope)
        self.assertFalse(copy_allowed(self.gate, 42))
        self.assertEqual(list_accounts(self.gate, 42, self.scope), self.accounts)
        self.assertFalse(self.data["active_pin"].accepts(42, SimpleNamespace(message_id=888, chat_id=42)))

    async def test_commands_private_and_lock_revokes_them(self):
        self.bot.get_my_commands.return_value = ["legacy"]
        await register_private(self.bot, self.gate)
        from bot.i18n import menu
        self.assertEqual(self.bot.delete_my_commands.await_count, 3)
        self.assertEqual(self.bot.set_my_commands.await_count, 3)
        for code in ("pt", "en", ""):
            kwargs = dict(language_code=code) if code else {}
            self.bot.delete_my_commands.assert_any_await(scope=BotCommandScopeDefault(), **kwargs)
            self.bot.set_my_commands.assert_any_await(menu(DESKTOP_COMMANDS, code or "pt"),
                                                       scope=BotCommandScopeChat(42), **kwargs)
        self.assertEqual(self.bot.set_chat_menu_button.await_args.kwargs["chat_id"], 42)
        await self.enter()
        self.update.callback_query = None
        self.message.text = "/lock"
        with patch("bot.access.AccessGate", return_value=self.gate), self.assertRaises(ApplicationHandlerStop):
            await authorize(self.update, self.ctx)
        self.bot.delete_my_commands.assert_awaited_with(scope=BotCommandScopeChat(42))
        for code in ("pt", "en"):
            self.bot.delete_my_commands.assert_any_await(scope=BotCommandScopeChat(42), language_code=code)
        self.bot.unpin_chat_message.assert_awaited_once_with(chat_id=42, message_id=700)
        self.bot.unpin_all_chat_messages.assert_not_called()
        self.assertNotIn("read_panels", self.data)
        self.assertIsNone(self.gate.paired_user_id())
        await register_private(self.bot, self.gate)
        self.assertEqual(self.bot.set_my_commands.await_count, 3)

    async def test_pin_unique_protected_and_never_edited_into_transcript(self):
        await self.enter()
        self.bot.pin_chat_message.assert_awaited_once_with(chat_id=42, message_id=700, disable_notification=True)
        self.assertTrue(self.bot.send_message.await_args.kwargs["protect_content"])
        self.assertNotIn("Mensagem original", self.bot.send_message.await_args.kwargs["text"])
        self.assertIsNone(await self.click("pin:current", mid=700))
        self.assertIn("Mensagem original", self.message.reply_text.await_args.args[0])
        self.update.callback_query.edit_message_text.assert_not_awaited()
        self.bot.send_message.assert_awaited_once()
        await self.data["active_pin"].update(42, self.ctx.user_data["link"], "Outro título")
        self.bot.edit_message_text.assert_awaited_once()
        self.assertEqual(self.bot.edit_message_text.await_args.kwargs["message_id"], 700)
        self.assertIsNone(await self.click("pin:current", mid=701))
        self.assertTrue(self.update.callback_query.answer.await_args.kwargs["show_alert"])
        restored = ActivePin(self.bot, self.service)
        await restored.update(42)
        self.assertNotIn("Outro título", self.bot.edit_message_text.await_args.kwargs["text"])
        self.bot.send_message.assert_awaited_once()
        record = json.loads(next(self.root.glob("*.telegram.json")).read_text())
        self.assertEqual(record["values"]["selection"].pop("thread_id"), "original")
        raw = json.dumps(record)
        for private in ("Original", "original", "Outro título", "Mensagem", "tree\": \"tree", "sid", "2" * 32):
            self.assertNotIn(private, raw)

    async def test_status_only_reads_selected_account_and_reuses_limits(self):
        await self.enter()
        self.a.wait.reset_mock()
        self.b.wait.reset_mock()
        self.b.data["rateLimitsByLimitId"]["codex"]["secondary"]["usedPercent"] = 67
        reply = await self.command("/status")
        self.assertIn("💬 Original", reply.args[0])
        self.assertIn("Envio · Conta 2 · Business", reply.args[0])
        self.assertIn("Nenhum envio pendente", reply.args[0])
        self.assertIn("5h · 33%", reply.args[0])
        self.assertIn("Semanal · 25%", reply.args[0])
        self.assertNotIn("@", reply.args[0])
        self.assertNotRegex(reply.args[0], r"\d\d/\d\d \d\d:\d\d")
        self.a.wait.assert_not_called()
        self.b.wait.assert_awaited_once()
        self.assertEqual(self.bot.edit_message_text.await_args.kwargs["text"], "🟢 33% / 25% · Original\n👤 Conta 2 · 💬 Padrão · Auto")

    async def test_release_from_private_pin_requires_current_view_and_confirmation(self):
        self.writer.return_value = True
        await self.enter()
        pin = self.bot.send_message.await_args
        self.assertIn("🟢🔒", pin.kwargs["text"])
        self.assertEqual(self.keys(pin), {"🔓 Liberar": "pin:release"})
        view = self.ctx.user_data["link"]
        check = SimpleNamespace(view=view, name="Original", locked=True)
        with patch("bot.conversation_release.check_release", return_value=check) as verify:
            await self.click("pin:release", mid=701)
            verify.assert_not_awaited()
            await self.click("pin:release", mid=700)
            verify.assert_awaited_once_with(self.service, 42, view, None)
            self.assertIn("Confirmar e acompanhar", self.keys(self.message.reply_text.await_args))
            self.writer.return_value = False
            await self.command("/refresh")
            self.assertEqual(self.keys(self.bot.edit_message_text.await_args), {"💬 Abrir": "pin:current"})
            await self.click("pin:release", mid=700)
            verify.assert_awaited_once()
        self.b.start_turn.assert_not_called()

    async def test_status_updates_lock_and_completed_release_refreshes_pin(self):
        await self.enter()
        self.writer.return_value = True
        with patch("core.lock_diagnostics.diagnosis", return_value="Trava de escrita · Codex Desktop"):
            current = await self.command("/status")
        self.assertIn("Trava de escrita · Codex Desktop", current.args[0])
        self.assertIn("🟢🔒", self.bot.edit_message_text.await_args.kwargs["text"])
        view = self.ctx.user_data["link"]
        check = SimpleNamespace(view=view, name="Original", locked=False)
        self.writer.return_value = False
        with patch("bot.conversation_release.check_release", return_value=check):
            await self.click("pin:release", mid=700)
        self.assertNotIn("🔒", self.bot.edit_message_text.await_args.kwargs["text"])
        self.assertEqual(self.ctx.user_data["link"].availability, "available")
        self.assertNotIn("target", self.ctx.user_data)
        self.b.start_turn.assert_not_called()

    def test_short_pin_buttons_keep_actions(self):
        from bot.private_menu import pin_state
        service = SimpleNamespace(route=True, outbox=SimpleNamespace(pending=lambda tid: False))
        view = SimpleNamespace(thread_id="id", method="turn/start", availability="available")
        for topic in (False, True):
            check = "open" if topic else "current"
            for current, balances, action in (
                (None, (None, None), ("💬 Conversas", "chats")),
                (view, (70, 65), ("💬 Abrir", check)),
                (view, (None, 65), ("⚪ Verificar", check)),
                (view, (0, 65), ("👤 Conta", "account") if topic else ("👤 Contas", "accounts")),
            ):
                self.assertEqual(pin_state(service, current, True, balances, topic=topic), (False, action))
        service.outbox.pending = lambda tid: True
        self.assertEqual(pin_state(service, view, True, (70, 65)), (True, ("📨 Ver envio", "status")))

    async def test_running_pin_matches_receipt_worker_and_account_only(self):
        from bot.private_menu import RUNNING_ACTION, pin_state, pin_text
        from core.desktop_outbox import Receipt
        from dataclasses import replace
        await self.enter()
        view = self.ctx.user_data["link"]
        route = self.service.route
        pin = self.data["active_pin"]
        receipt = Receipt("job", route.tag, view.thread_id, "running")
        worker = asyncio.get_running_loop().create_future()
        executor = self.service._executor
        self.addCleanup(setattr, executor, "running", None)
        with patch.object(self.service.outbox, "pending", return_value=receipt) as pending, \
                patch("bot.private_menu.edit_rich_at", return_value=True) as edit:
            executor.running = receipt, worker
            for topic in (True, False):
                self.assertEqual(pin_state(self.service, view, route, (50, 60), topic=topic), (True, RUNNING_ACTION))
            self.assertEqual(len(pin_text("a"*60, (50, 60), running=True)), 32)
            await pin.update(42, view, "Original", balances=(50, 60))
            self.assertIn(">⚙️</tg-emoji>", edit.await_args.args[3])
            self.assertEqual(edit.await_args.args[4].inline_keyboard[0][0].callback_data, "pin:status")
            for wrong in (replace(receipt, client_id="later"), replace(receipt, owner="other"),
                          replace(receipt, thread_id="elsewhere")):
                executor.running = wrong, worker
                self.assertNotEqual(pin_state(self.service, view, route, (50, 60))[1], RUNNING_ACTION)
            executor.running = receipt, worker
            pending.return_value = replace(receipt, state="unknown")
            self.assertNotEqual(pin_state(self.service, view, route, (50, 60))[1], RUNNING_ACTION)
            pending.return_value = receipt
            worker.set_result(None)
            await pin.update(42, view, "Original", balances=(50, 60))
            self.assertNotIn("tg-emoji", edit.await_args.args[3])
            self.assertIn("🔒", edit.await_args.args[3])
            self.assertEqual(edit.await_count, 2)

    async def test_rich_pin_shows_alias_and_folds_usage_with_one_button(self):
        rename(self.gate, 42, self.scope, self.accounts[1], "Estúdio")
        metrics = ("🛠 gpt-6.1-terra · Alto", "287.685", "≈0%")
        with patch("core.prompt_usage.pin_metrics", return_value=metrics), \
                patch("bot.private_menu.send_rich", return_value=SimpleNamespace(message_id=700)) as send, \
                patch("bot.private_menu.edit_rich_at", return_value=True) as edit:
            await self.enter()
            html = send.await_args.args[1]
            options = send.await_args.kwargs
            self.assertTrue(options["protect_content"] and options["disable_notification"])
            self.assertEqual(options["chat_id"], 42)
            self.assertEqual(self.keys(send.await_args), {"💬 Abrir": "pin:current"})
            self.assertIn("<details><summary>👤 Estúdio · 🛠 gpt-6.1-terra · Alto</summary>", html)
            self.assertNotIn("287.685", html.split("</summary>")[0])
            self.assertIn("287.685", html.split("</summary>")[1])
            self.assertNotIn("@", html)
            rename(self.gate, 42, self.scope, self.accounts[1], "Outra")
            await self.data["active_pin"].update(42, self.ctx.user_data["link"], "A & B <teste>", balances=(73, 80))
            self.assertEqual(edit.await_args.args[1:3], (42, 700))
            self.assertIn("A &amp; B &lt;teste&gt;", edit.await_args.args[3])
            self.assertIn("👤 Outra", edit.await_args.args[3])
            send.assert_awaited_once()
            self.bot.edit_message_text.assert_not_called()
            self.bot.send_message.assert_not_called()

    async def test_pin_fallback_hides_only_measurement_in_utf16(self):
        with patch("core.prompt_usage.pin_metrics", return_value=("🛠 Modelo · Alto", "287.685", "≈0%")):
            await self.enter()
        options = self.bot.send_message.await_args.kwargs
        text = options["text"]
        self.assertEqual(len(text.splitlines()), 2)
        self.assertIn("👤 Conta 2 · 🛠 Modelo · Alto", text)
        spoiler, = [e for e in options["entities"] if e.type == "spoiler"]
        part = text.encode("utf-16-le")[2*spoiler.offset:2*(spoiler.offset+spoiler.length)]
        self.assertEqual(part.decode("utf-16-le"), "24h 287.685 tk · Δ7d ≈0%")

    async def test_pin_read_only_uses_its_own_name_and_no_email(self):
        from bot.private_menu import pin_card
        rename(self.gate, 42, self.scope, self.accounts[0], "Leitor")
        view = SimpleNamespace(stamp=(self.accounts[0].tag, "seat"), number=1, model_pair=None)
        body = pin_card(self.service, 42, self.scope, view, None, "Projeto", (40, 30))
        self.assertEqual(body.text.splitlines()[1], "👤 Leitor · Leitura")
        self.assertNotIn("@", body.text + body.html)
        self.assertNotIn("<details>", body.html)

    async def test_pin_rechecks_copy_permission_before_fallback(self):
        async def refuse(*args, **kwargs):
            set_copy(self.gate, 42, self.scope, False)
            return None

        set_copy(self.gate, 42, self.scope, True)
        with patch("bot.private_menu.send_rich", side_effect=refuse) as rich:
            await self.enter()
        rich.assert_awaited_once()
        self.bot.send_message.assert_not_called()
        self.bot.pin_chat_message.assert_not_called()

    def test_dynamic_pin(self):
        from bot.private_menu import pin_text
        for pair, icon in [((0, 5), "🟠"), ((2, 0), "🔴"), ((None, None), "⚪"), ((5, 5), "🟢")]:
            locked = pin_text("A"*50, pair, locked=True)
            self.assertTrue(locked.startswith(icon + "🔒"))
            self.assertEqual(len(locked), 32)
        self.assertEqual(pin_text("Ações simples", (82, 64)), "🟢 82% / 64% · Ações simples")
        self.assertEqual(pin_text("Ações simples", (0, 64, "2h35")), "🟠 5h 0% · 2h35 · Ações simples")
        self.assertEqual(pin_text("Teste", (0, 0, "2d3h")), "🔴 7d 0% · 2d3h · Teste")
        for pair in ((100, 100), (1, 2), (None, 40)):
            self.assertEqual(len(pin_text("A" * 80, pair)), 32)

    async def test_usage_mode_is_private_persistent_and_preserves_route(self):
        from core.desktop_usage import collect_usage
        route = self.service.route
        async def collect(*args, **kwargs):
            return await collect_usage(*args, **kwargs, isolated=self.channel)

        async def open_usage(action):
            await self.click(action)
            await self.data["usage_task"]
            return self.message.reply_text.await_args

        with patch("bot.desktop_usage.collect_usage", side_effect=collect):
            compact = await open_usage("nav:usage")
            self.assertIn("Saldo médio", compact.args[0])
            self.assertIn("⭐ Selecionada", compact.args[0])
            self.assertIn("⚡ Prioridade", compact.args[0])
            self.assertNotIn("🔜", compact.args[0])
            self.assertNotIn("Sessão de limites", compact.args[0])
            self.assertNotIn("Metas acumuladas", compact.args[0])
            self.assertNotIn("▸", compact.args[0])
            full = await open_usage(self.keys(compact)["📊 Detalhado"])
            self.assertTrue(preferences(self.gate, 42, self.scope)["usage_detailed"])
            self.assertIn("Capacidade geral", full.args[0])
            self.assertIn("Renova em", full.args[0])
            self.assertNotIn("@", full.args[0])
            self.assertIn("📋 Compacto", self.keys(await open_usage("nav:usage")))
            await open_usage(self.keys(full)["📋 Compacto"])
            self.assertFalse(preferences(self.gate, 42, self.scope)["usage_detailed"])
        self.assertEqual(self.service.route, route)

    async def test_usage_prediction_matches_switch_and_respects_exclusivity(self):
        from core.desktop_usage import collect_usage
        await self.enable_switch()
        await self.enter()

        async def collect(*args, **kwargs):
            return await collect_usage(*args, **kwargs, isolated=self.channel)

        async def display():
            await usage_command(self.update, self.ctx)
            await self.data["usage_task"]
            return self.message.reply_text.await_args.args[0]

        with patch("bot.desktop_usage.collect_usage", side_effect=collect):
            report = await display()
            self.assertIn("🔜 Próxima conta", report)
            self.assertIn("Conta 1", report.split("🔜")[0].split("━━━━")[-1])
            with patch.object(self.service, "exclusive", return_value=True):
                self.assertNotIn("🔜", await display())
            self.a.data["ordinaryUsageAllowed"] = False
            self.assertNotIn("🔜", await display())
        self.assertEqual(self.service.route.number, 2)

    async def test_usage_updates_active_pin_without_duplicate_reads_or_edits(self):
        await self.enter()
        self.b.data["rateLimitsByLimitId"]["codex"]["secondary"]["usedPercent"] = 70
        from core.desktop_usage import collect_usage

        async def collect(*args, **kwargs):
            return await collect_usage(*args, **kwargs, isolated=self.channel)

        with patch("bot.desktop_usage.collect_usage", side_effect=collect), patch("bot.private_menu._balances") as read:
            for _ in range(2):
                await usage_command(self.update, self.ctx)
                await self.data["usage_task"]
            read.assert_not_called()
        self.bot.edit_message_text.assert_awaited_once()
        self.assertEqual(self.bot.edit_message_text.await_args.kwargs["text"], "🟢 30% / 25% · Original\n👤 Conta 2 · 💬 Padrão · Auto")
        self.assertEqual(self.b.wait.await_count, 3)
        self.assertEqual(self.a.wait.await_count, 2)

    async def test_automatic_updates_wait_for_completion_coalesce_and_ignore_old_selection(self):
        await self.enter()
        target = pin_target(self.ctx, 42)
        worker = asyncio.get_running_loop().create_future()
        with patch("bot.private_menu._balances", return_value=(8, 9)) as read:
            waiting = asyncio.create_task(after_turn(self.ctx, 42, target, worker))
            await asyncio.sleep(0)
            read.assert_not_called()
            worker.set_result(None)
            await waiting
            self.assertIn("🟢 8% / 9%", self.bot.edit_message_text.await_args.kwargs["text"])
            with patch("bot.private_menu.asyncio.sleep", new=AsyncMock()) as delay:
                await after_turn(self.ctx, 42, target, None)
                delay.assert_awaited_once()
                self.assertGreater(delay.await_args.args[0], 0)
            read.assert_awaited_once()
            await self.prepare(0)
            await after_turn(self.ctx, 42, target, None)
            read.assert_awaited_once()

    async def test_automatic_delivery_refreshes_after_response_and_does_not_repeat_send(self):
        await self.enter()
        draft = await self.command("pedido")
        received = asyncio.Event()

        async def receive(*args):
            received.set()

        async def read(*args):
            self.assertTrue(received.is_set())
            self.assertIsNone(self.service.running)
            return 40, 18

        with patch("bot.desktop.receive_reply", side_effect=receive), patch("bot.private_menu._balances", side_effect=read):
            await self.click(self.keys(draft)["Enviar e receber esta resposta"])
            await asyncio.gather(*self.data["reply_tasks"])
        self.assertIn("🟢🔒 40% / 18%", self.bot.edit_message_text.await_args.kwargs["text"])
        self.b.start_turn.assert_awaited_once()

    async def test_switch_updates_balance_and_old_usage_cannot_replace_it(self):
        await self.prepare(0)
        await self.enter()
        old = pin_target(self.ctx, 42)
        accounts = await self.command("/accounts")
        await self.click(next(value for key, value in self.keys(accounts).items() if key.startswith("Usar Conta 2")))
        self.assertEqual(self.bot.edit_message_text.await_args.kwargs["text"], "🟢 45% / 25% · Original\n👤 Conta 2 · 💬 Padrão · Auto")
        from bot.private_menu import refresh_pin
        await refresh_pin(self.ctx, 42, target=old, balances=(1, 2))
        self.bot.edit_message_text.assert_awaited_once()

    async def test_manual_delivery_refreshes_pin_without_consuming_receipt(self):
        await self.enter()
        draft = await self.command("pedido")
        with patch("bot.private_menu._balances", return_value=(31, 12)) as read:
            await self.click(self.keys(draft)["Enviar e consultar manualmente"])
            await asyncio.gather(*self.data["reply_tasks"])
            read.assert_awaited_once()
        self.assertIn("🟢🔒 31% / 12%", self.bot.edit_message_text.await_args.kwargs["text"])
        self.assertTrue(self.service.outbox.busy())
        self.assertEqual(self.b.start_turn.await_count, 1)

    async def test_pin_changes_action_without_changing_title_or_balance(self):
        from dataclasses import replace
        await self.enter()
        pin = self.data["active_pin"]
        view = self.ctx.user_data["link"]
        await pin.update(42, replace(view, availability="busy"), "Original")
        options = self.bot.edit_message_text.await_args.kwargs
        self.assertEqual(options["text"], self.bot.send_message.await_args.kwargs["text"].replace("🟢", "🟢🔒"))
        self.assertEqual(list(self.keys(self.bot.edit_message_text.await_args)), ["🔄 Verificar"])
        with patch.object(self.service.outbox, "pending", return_value=True):
            await pin.update(42, view, "Original")
        self.assertEqual(list(self.keys(self.bot.edit_message_text.await_args).values()), ["pin:status"])
        self.b.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 100
        await pin.update(42, view, "Original")
        self.assertIn("🔴 7d 0%", self.bot.edit_message_text.await_args.kwargs["text"])
        self.assertEqual(list(self.keys(self.bot.edit_message_text.await_args).values()), ["pin:accounts"])
        self.b.data["accountId"] = "wrong"
        await pin.update(42, view, "Título " * 40)
        text = self.bot.edit_message_text.await_args.kwargs["text"]
        self.assertTrue(text.startswith("⚪ — / — · "))
        first, detail = text.split("\n")
        self.assertTrue(first.endswith("…"))
        self.assertLessEqual(len(first), 32)
        self.assertEqual(detail, "👤 Conta 2 · 💬 Padrão · Auto")
        self.assertNotIn("24h — tk", detail)
        self.bot.send_message.assert_awaited_once()

    async def test_pin_recreated_only_when_missing_not_on_network_failure(self):
        pin = self.data["active_pin"]
        view = await self.prepare()
        await pin.update(42, view, "Um")
        self.bot.edit_message_text.side_effect = NetworkError("timeout")
        await pin.update(42, view, "Dois")
        self.bot.send_message.assert_awaited_once()
        self.bot.edit_message_text.side_effect = BadRequest("Message to edit not found")
        self.bot.send_message.return_value = SimpleNamespace(message_id=701)
        await pin.update(42, view, "Dois")
        self.assertEqual(self.bot.send_message.await_count, 2)
        self.assertEqual(preferences(self.gate, 42, self.scope)["pin"], 701)

    def test_styles_use_utf16_and_preserve_untrusted_text(self):
        body, = body_pages([("Você", "  <b>& texto\n\nCodex\n**"), ("Codex", "**Resposta**")])
        self.assertIn("  <b>& texto\n\nCodex\n**", body.text)
        text = "💬 Projeto\n🟢 Disponível\n\n" + body.text
        result = styled(text, body=body)
        self.assertIsNone(result["parse_mode"])
        raw = text.encode("utf-16-le")
        labels = [raw[2*e.offset:2*(e.offset+e.length)].decode("utf-16-le") for e in result["entities"]
                  if e.type == MessageEntity.BOLD]
        self.assertEqual(labels, ["💬 Projeto", "🟢 Disponível", "👤 Você", "🤖 Codex", "Resposta"])

    def test_multi_page_code_keeps_all_characters_and_utf16_boundaries(self):
        code = "texto 😀 <a> & **literal**\n" * 250
        parts = list(body_pages([("Codex", "\x60\x60\x60txt\n" + code + "\x60\x60\x60\nFim")]))
        self.assertGreater(len(parts), 1)
        self.assertEqual("".join(p.text for p in parts), "🤖 Codex\n" + code + "Fim")
        formatted = []
        for part in parts:
            raw = part.text.encode("utf-16-le")
            self.assertLessEqual(len(raw), 6600)
            for kind, start, end in part.spans:
                if kind == MessageEntity.PRE:
                    formatted.append(raw[2*start:2*end].decode("utf-16-le"))
        self.assertEqual("".join(formatted), code)

    async def restart(self):
        await self.service.stop_worker()
        self.data.pop("read_panels", None)
        self.data["active_pin"] = ActivePin(self.bot, self.service)
        self.ctx.application.user_data = {42: self.ctx.user_data}
        await restore_selection(self.ctx.application, 42)
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()
        self.proxy.assert_not_called()

    async def test_restart_revalidates_latest_and_requires_new_confirmation(self):
        await self.enter()
        draft = await self.command("rascunho antigo")
        stale = self.keys(draft)["Enviar e receber esta resposta"]
        self.assertNotIn("rascunho antigo", next(self.root.glob("*.telegram.json")).read_text())
        self.b.thread.update(name="Título atual", updatedAt=120)
        self.b.turn["id"] = "latest"
        await self.restart()
        state = self.ctx.user_data
        self.assertEqual(set(state), {"link", "selected", "active_name", "restored_at"})
        self.assertEqual(state["link"].turn_id, "latest")
        self.assertEqual(self.service.route.number, 2)
        self.assertIn("Título atual", self.bot.edit_message_text.await_args.kwargs["text"])
        self.assertIsNone(await self.click(stale))
        self.message.date = datetime.fromtimestamp(state["restored_at"] - 1, timezone.utc)
        self.assertIn("Nada enviado", (await self.command("atrasada")).args[0])
        self.message.date = datetime.fromtimestamp(state["restored_at"] + 1, timezone.utc)
        self.assertIn("Confirmar envio", (await self.command("nova")).args[0])
        self.b.start_turn.assert_not_called()

    async def test_restart_permission_forgets_and_can_be_reenabled(self):
        await self.enter()
        page = await self.click("nav:privacy")
        page = await self.click(self.keys(page)["⏸ Desativar retomada"])
        self.assertIn("▶️ Ativar retomada", self.keys(page))
        self.assertEqual(self.ctx.user_data["selected"], "original")
        await self.command("/refresh")
        self.assertNotIn("selection", preferences(self.gate, 42, self.scope))
        await self.restart()
        self.assertFalse(self.ctx.user_data)
        self.assertIsNone(self.service.route)
        await self.prepare()
        await self.enter()
        page = await self.click("nav:privacy")
        await self.click(self.keys(page)["▶️ Ativar retomada"])
        await self.restart()
        self.assertEqual(self.ctx.user_data["selected"], "original")

    async def test_restart_pending_or_busy_is_read_only(self):
        await self.enter()
        self.writer.return_value = True
        await self.restart()
        self.assertEqual(self.ctx.user_data["link"].availability, "busy")
        self.writer.return_value = False
        receipt = self.service.outbox.reserve("original", self.service.route.tag)
        await self.restart()
        self.assertIsNone(self.ctx.user_data["link"].method)
        self.message.date = datetime.fromtimestamp(self.ctx.user_data["restored_at"] + 2, timezone.utc)
        self.assertIn("Nada enviado", (await self.command("outra")).args[0])
        self.assertEqual(self.service.outbox.pending("original"), receipt)
        self.b.start_turn.assert_not_called()

    async def test_restart_rejects_session_change_before_history(self):
        await self.enter()
        original = self.b.call

        async def changed(method, params):
            result = await original(method, params)
            if method == "accountSession/list":
                result["activeSessionId"] = result["sessions"][0]["sessionId"] = "different"
            return result

        self.b.call = changed
        with patch.object(self.service, "history") as read:
            await self.restart()
            read.assert_not_called()
        self.assertIsNone(self.service.route)
        self.assertFalse(self.ctx.user_data)

    async def test_restart_rejects_wrong_tree_and_revocation(self):
        await self.enter()
        row = self.service.route
        self.b.thread["sessionId"] = "other"
        await self.restart()
        self.assertIsNone(self.service.route)
        self.assertFalse(self.ctx.user_data)
        self.b.thread["sessionId"] = "tree"
        await self.service.permission(42, row, False)
        await self.restart()
        self.assertIsNone(self.service.route)
        self.assertFalse(self.ctx.user_data)

    async def test_restart_account_only_and_new_pair(self):
        remember(self.ctx, 42)
        await self.restart()
        self.assertEqual(self.service.route.number, 2)
        self.assertFalse(self.ctx.user_data)
        await self.enter()
        self.gate.unpair()
        self.gate.pair(42, desktop_identity="owner")
        await self.restart()
        self.assertIsNone(self.service.route)
        self.assertFalse(self.ctx.user_data)

    async def test_restart_rejects_tampered_selection(self):
        await self.enter()
        path = next(self.root.glob("*.telegram.json"))
        path.write_text(path.read_text().replace("original", "forged"))
        with patch.object(self.service, "choose") as choose:
            await self.restart()
            choose.assert_not_called()
        self.assertFalse(self.ctx.user_data)

    async def test_restart_wrong_project_never_opens_profile(self):
        await self.enter()
        self.service.project = self.root.parent
        with patch.object(self.service, "choose") as choose:
            await self.restart()
            choose.assert_not_called()
        self.assertFalse(self.ctx.user_data)

    async def test_restart_with_real_application_and_changed_turn(self):
        from bot.desktop import build_desktop_application
        await self.enter()
        await self.service.stop_worker()
        app = build_desktop_application("42:sample", self.service)
        app.bot_data["active_pin"] = ActivePin(self.bot, self.service)
        await restore_selection(app, 42)
        self.ctx.user_data = app.user_data[42]
        self.ctx.bot_data = app.bot_data
        self.message.date = datetime.fromtimestamp(self.ctx.user_data["restored_at"] + 1, timezone.utc)
        self.b.turn["id"] = "another"
        self.assertIn("Nada enviado", (await self.command("nova")).args[0])
        self.b.start_turn.assert_not_called()

    async def enable_switch(self, grant=True):
        if grant:
            await self.service.permission(42, self.service.routes(42)[0], True)
        menu = await self.command("/accounts")
        self.assertIn("Troca automática · desativada", menu.args[0])
        self.assertNotIn("Próxima conta", menu.args[0])
        prompt = await self.click(self.keys(menu)["🔁 Ativar troca automática"])
        button = self.keys(prompt)["✅ Ativar neste projeto"]
        enabled = await self.click(button)
        self.assertIn("Troca automática · ativa", enabled.args[0])
        self.assertIsNone(await self.click(button))
        return enabled

    async def test_summary_counts_balances_separately_from_grants(self):
        self.b.data["rateLimitsByLimitId"]["codex"]["secondary"]["usedPercent"] = 100
        page = (await self.command("/accounts")).args[0]
        self.assertIn("Total · 2", page)
        self.assertIn("Disponíveis · 1", page)
        self.assertIn("Esgotadas · 1", page)
        self.assertNotIn("Não verificadas", page)
        self.a.user = "other"
        page = (await self.command("/accounts")).args[0]
        self.assertIn("Disponíveis · 0", page)
        self.assertIn("Esgotadas · 1", page)
        self.assertIn("Não verificadas · 1", page)

    async def test_private_global_account(self):
        from core.conversation_routes import global_route
        from core.desktop_rpc import DesktopError
        from core.telegram_settings import set_global_account, global_account
        await self.service.permission(42, self.service.routes(42)[0], True)
        a, b = self.service.routes(42)
        await self.enter()
        page = await self.click(self.keys(await self.account_options())["🌐 Conta global"])
        review = await self.click(self.keys(page)[a.title])
        await self.click(self.keys(review)["✅ Definir conta global"])
        self.assertEqual(global_route(self.service, 42), a)
        self.assertEqual(self.service.route, b)
        ask = await self.click(self.keys(await self.command("/refresh"))["🌐 Seguir global"])
        await self.click(self.keys(ask)["✅ Seguir global"])
        await self.command("pedido")
        self.assertEqual(self.service.route, a)
        view = self.ctx.user_data["link"]
        self.service._check_private_global(42, a, view)
        set_global_account(self.gate, 42, b, global_account(self.gate, 42, self.scope))
        with self.assertRaises(DesktopError):
            self.service._check_private_global(42, a, view)
        await self.service.permission(42, b, False)
        with self.assertRaises(DesktopError):
            await self.service.replacement(42, view, priority=True, follow=True)
        self.a.start_turn.assert_not_called()
        self.b.start_turn.assert_not_called()

    async def enable_priority(self):
        await self.service.permission(42, self.service.routes(42)[0], True)
        prompt = await self.click(self.keys(await self.enter())["⚡ Sempre usar a mais prioritária"])
        code = self.keys(prompt)["✅ Ativar nesta conversa"]
        result = await self.click(code)
        self.assertIsNone(await self.click(code))
        return await self.click(self.keys(result)["🔄 Voltar à conversa"])

    async def test_priority_scope_order_and_reconfirmation(self):
        from core.telegram_settings import priority_thread
        self.data["account_order"] = self.scope, False
        self.a.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 95
        page = await self.enable_priority()
        self.assertIn("📌 Manter a conta atual", self.keys(page))
        settings = preferences(self.gate, 42, self.scope)
        for field in ("thread_id", "tree"):
            saved = dict(settings["selection"], **{field: "different"})
            self.assertFalse(priority_thread(self.gate, 42, self.scope, self.service.route.project_key, saved))
        rows = (await self.command("/accounts")).args[0]
        self.assertIn("⚡ Prioridade de uso", rows)
        self.assertLess(rows.index("✅ Conta 2"), rows.index("🔹 Conta 1"))
        await self.restart()
        self.message.date = datetime.fromtimestamp(self.data["ready_at"] + 1, timezone.utc)
        await self.command("/refresh")
        draft = await self.command("pedido")
        self.a.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 1
        confirm = self.keys(draft)["Enviar e consultar manualmente"]
        review = await self.click(confirm)
        self.assertIn("⚡ Prioridade de uso", review.args[0])
        self.assertEqual(self.service.route.number, 1)
        self.assertIsNone(await self.click(confirm))
        self.a.start_turn.assert_not_called()
        self.b.start_turn.assert_not_called()
        await self.click(self.keys(await self.command("/accounts"))["📌 Manter a conta atual"])
        self.assertFalse(preferences(self.gate, 42, self.scope)["priority_threads"])

    async def test_priority_skips_wrong_tree_and_unverified_balance(self):
        self.a.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 1
        self.a.thread["sessionId"] = "another"
        await self.enable_priority()
        self.assertIn("Conta 2", (await self.command("pedido")).args[0])
        self.b.data["rateLimitsByLimitId"]["codex"]["secondary"]["usedPercent"] = 100
        await self.command("/refresh")
        with self.assertRaises(DesktopError):
            await self.command("outro")
        self.assertEqual(self.service.route.number, 2)
        self.a.start_turn.assert_not_called()
        self.b.start_turn.assert_not_called()

    async def test_priority_manual_status_preserves_answer(self):
        await self.enable_priority()
        self.a.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 1
        with patch.object(self.service, "status", return_value=("completed", "Resposta preservada")):
            answer = await self.command("/status")
        self.assertIn("Resposta preservada", answer.args[0])
        self.assertIn("Prioridade de uso", self.bot.send_message.await_args.kwargs["text"])
        self.assertEqual(self.service.route.number, 1)
        self.a.start_turn.assert_not_called()
        self.b.start_turn.assert_not_called()

    async def test_priority_after_reply_with_balance(self):
        self.a.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 95
        await self.enable_priority()
        draft = await self.command("pedido")

        async def receive(service, owner, tid, client, message, delivery, used):
            if service.running:
                await service.running[1]
            service.outbox.finish(service.outbox.pending(tid))
            self.b.thread["status"] = {"type": "notLoaded"}
            self.b.thread.pop("canAcceptDirectInput", None)
            self.a.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 1
            self.a.turn["id"] = self.b.turn["id"] = "completed"

        with patch("bot.desktop.receive_reply", side_effect=receive):
            await self.click(self.keys(draft)["Enviar e receber esta resposta"])
            await asyncio.gather(*self.data["reply_tasks"])
        self.assertEqual(self.service.route.number, 1)
        self.assertIn("Prioridade de uso", self.bot.send_message.await_args.kwargs["text"])
        self.assertNotIn("/refresh", self.bot.send_message.await_args.kwargs["text"])
        self.assertNotIn("/atualizar", self.bot.send_message.await_args.kwargs["text"])
        next_page = await self.command("Boa noite")
        self.assertIn("Enviar e receber esta resposta", self.keys(next_page))
        self.assertIn(self.service.route.title, next_page.args[0])
        self.assertIn("Troca automática", next_page.args[0])
        next_draft = self.ctx.user_data["panel"][2][0][2]
        self.assertEqual(next_draft.text, "Boa noite")
        self.assertIn("Troca automática", next_draft.delivery.report(self.service.route.title))
        self.b.start_turn.assert_awaited_once()
        self.a.start_turn.assert_not_called()

    async def test_private_interrupted_turn_requires_an_explicit_new_confirmation(self):
        from bot.turn_report import CONTINUE
        await self.enter()
        view = self.ctx.user_data["link"]
        receipt = self.service.outbox.reserve(view.thread_id, self.service.route.tag)
        self.b.turn.update(status="interrupted", items=[dict(type="userMessage", clientId=receipt.client_id,
                           content=[dict(type="text", text="pedido anterior")])])
        with patch("core.account_desktop.interrupted_stamp", return_value=("original",)) as stamp:
            status = await self.command("/status")
            review = await self.click(self.keys(status)["Revisar recibo local"])
            self.assertTrue(self.service.outbox.busy())
            done = await self.click(self.keys(review)["✅ Encerrar recibo"])
            self.assertFalse(self.service.outbox.busy())
            page = await self.click(self.keys(done)["📝 Revisar pedido"])
            confirm = await self.click(self.keys(page)["🔄 Continuar tarefa"])
            self.assertIn(CONTINUE, confirm.args[0])
            self.b.start_turn.assert_not_called()
            stamp.return_value = ("changed",)
            with self.assertRaises(DesktopError):
                await self.click(self.keys(confirm)["Enviar e consultar manualmente"])
            self.b.start_turn.assert_not_called()

    async def test_literal_prompt(self):
        await self.enter()
        prompt = "  continue\n\n  ação 🚀  "
        prepared = await self.command(prompt)
        await self.click(self.keys(prepared)["Enviar e consultar manualmente"])
        await asyncio.gather(*self.data["reply_tasks"])
        self.b.start_turn.assert_awaited_once()
        self.assertEqual(self.b.start_turn.await_args.args[0], "original")
        self.assertEqual(self.b.start_turn.await_args.args[-1], prompt)

    async def test_next_message_while_busy_survives_until_explicit_consent(self):
        await self.enter()
        await self.command("inicial")
        with patch("core.account_desktop.writer_in_use", return_value=True):
            waiting = await self.command("Tudo bem?")
        self.assertNotIn("Enviar e receber esta resposta", self.keys(waiting))
        self.assertIn("Vou avisar", waiting.args[0])
        self.assertTrue(preferences(self.gate, 42, self.scope)["release_watches"])
        review = self.keys(await self.command("/status"))["📝 Revisar rascunho"]
        prepared = await self.click(review)
        self.assertIsNone(await self.click(review))
        self.b.start_turn.assert_not_called()
        await self.click(self.keys(prepared)["Enviar e consultar manualmente"])
        await asyncio.gather(*self.data["reply_tasks"])
        self.b.start_turn.assert_awaited_once()
        self.assertEqual(self.b.start_turn.await_args.args[-1], "Tudo bem?")

    async def test_changed_turn_requires_review_and_preserves_the_prompt(self):
        await self.enter()
        draft = await self.command("texto sem duplicar")
        old = self.keys(draft)["Enviar e receber esta resposta"]
        self.b.turn["id"] = "other-turn"
        review = await self.click(old)
        self.assertIn("A conversa mudou", review.args[0])
        self.assertNotIn("texto sem duplicar", repr(self.ctx.user_data))
        self.assertNotIn("Enviar e receber esta resposta", self.keys(review))
        self.assertIsNone(await self.click(old))
        confirmation = await self.click(self.keys(review)["📝 Revisar rascunho"])
        self.b.start_turn.assert_not_called()
        await self.click(self.keys(confirmation)["Enviar e consultar manualmente"])
        await asyncio.gather(*self.data["reply_tasks"])
        self.b.start_turn.assert_awaited_once()
        self.assertEqual(self.b.start_turn.await_args.args[-1], "texto sem duplicar")

    async def test_expired_target_reopens_but_old_draft_cannot_send(self):
        from bot.desktop_panels import expire_panel
        await self.enter()
        view, name, _ = self.ctx.user_data["target"]
        self.ctx.user_data["target"] = (view, name, -1000)
        first = await self.command("primeiro")
        nonce = self.ctx.user_data["panel"][0]
        second = await self.command("segundo")
        expire_panel(self.ctx.user_data, nonce)
        self.assertIsNone(await self.click(self.keys(first)["Enviar e receber esta resposta"]))
        expire_panel(self.ctx.user_data, self.ctx.user_data["panel"][0])
        self.assertIsNone(await self.click(self.keys(second)["Enviar e receber esta resposta"]))
        self.b.start_turn.assert_not_called()

    async def test_switch_weekly_at_draft_preserves_original_and_restart(self):
        await self.enable_switch()
        self.b.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 100
        await self.enter()
        reply = await self.command("texto privado")
        self.assertIn("Limite semanal atingido", reply.args[0])
        self.assertIn("Conta 2 · Business → Conta 1 · Pessoal", reply.args[0])
        self.assertIn("Confirmar envio?", reply.args[0])
        self.assertEqual(self.service.route.number, 1)
        self.assertEqual(self.ctx.user_data["link"].stamp[0], self.service.route.tag)
        self.assertEqual(self.ctx.user_data["selected"], "original")
        self.assertIn("80% / 25%", self.bot.edit_message_text.await_args.kwargs["text"])
        self.a.start_turn.assert_not_called()
        self.a.resume.assert_not_called()
        await self.restart()
        self.assertEqual(self.service.route.number, 1)
        self.assertIn("⏸ Desativar troca automática", self.keys(await self.command("/accounts")))

    async def test_switch_5h_at_confirmation_requires_fresh_consent(self):
        await self.enable_switch()
        await self.enter()
        draft = await self.command("pedido")
        self.assertNotIn("atingido", draft.args[0])
        self.b.data["rateLimitsByLimitId"]["codex"]["secondary"]["usedPercent"] = 100
        send = self.keys(draft)["Enviar e consultar manualmente"]
        new = await self.click(send)
        self.assertIn("Limite de 5h atingido", new.args[0])
        self.assertIsNone(await self.click(send))
        self.a.start_turn.assert_not_called()
        self.b.start_turn.assert_not_called()
        await self.click(self.keys(new)["Enviar e consultar manualmente"])
        await asyncio.gather(*self.data["reply_tasks"])
        self.a.start_turn.assert_awaited_once()
        self.assertEqual(self.a.start_turn.await_args.args[0], "original")
        self.assertEqual(self.a.start_turn.await_args.args[-1], "pedido")
        self.b.start_turn.assert_not_called()

    async def test_switch_only_authorized_accounts_and_no_unverified_destinations(self):
        await self.enable_switch(grant=False)
        self.b.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 100
        await self.enter()
        self.a.wait.reset_mock()
        with self.assertRaisesRegex(DesktopError, "Nenhuma outra"):
            await self.command("pedido")
        self.a.wait.assert_not_called()
        await self.service.permission(42, self.service.routes(42)[0], True)
        for field, key, value in (
            (self.a.data, "ordinaryUsageAllowed", False),
            (self.a.thread, "sessionId", "outra"),
            (self.a.thread, "updatedAt", 101),
            (self.a.data["rateLimitsByLimitId"]["codex"]["secondary"], "usedPercent", 100),
            (self.a.data["rateLimitsByLimitId"]["codex"]["primary"], "usedPercent", None),
        ):
            with patch.dict(field, {key: value}):
                await self.command("/refresh")
                with self.assertRaisesRegex(DesktopError, "Nenhuma outra"):
                    await self.command("pedido")
                self.assertEqual(self.service.route.number, 2)
        await self.command("/refresh")
        self.writer.return_value = True
        with self.assertRaisesRegex(DesktopError, "Nenhuma outra"):
            await self.command("pedido")
        self.a.resume.assert_not_called()
        self.b.start_turn.assert_not_called()
        self.proxy.assert_not_called()

    async def test_switch_disabled_or_pending_never_changes_destination(self):
        enabled = await self.enable_switch()
        await self.enter()
        self.b.data["rateLimitsByLimitId"]["codex"]["secondary"]["usedPercent"] = 100
        receipt = self.service.outbox.reserve("original", self.service.route.tag)
        with self.assertRaisesRegex(DesktopError, "pendente"):
            await self.command("pedido")
        self.service.outbox.finish(receipt)
        self.assertIsNone(await self.click(self.keys(enabled)["⏸ Desativar troca automática"]))
        page = await self.command("/accounts")
        await self.click(self.keys(page)["⏸ Desativar troca automática"])
        await self.command("/refresh")
        with patch.object(self.service, "_quota") as quota:
            self.assertIn("Conta 2 · Business", (await self.command("pedido")).args[0])
            quota.assert_not_called()
        self.assertEqual(self.service.route.number, 2)

    async def test_switch_after_reply_never_replays(self):
        await self.enable_switch()
        await self.enter()
        draft = await self.command("pedido")

        async def receive(service, owner, tid, client, message, delivery, used):
            if service.running:
                await service.running[1]
            service.outbox.finish(service.outbox.pending(tid))
            self.b.thread["status"] = {"type": "notLoaded"}
            self.b.thread.pop("canAcceptDirectInput", None)
            self.b.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 100
            self.a.turn["id"] = self.b.turn["id"] = "completed"

        with patch("bot.desktop.receive_reply", side_effect=receive):
            await self.click(self.keys(draft)["Enviar e receber esta resposta"])
            await asyncio.gather(*self.data["reply_tasks"])
        self.assertEqual(self.service.route.number, 1)
        self.assertEqual(self.ctx.user_data["link"].turn_id, "completed")
        self.assertIn("Limite semanal", self.bot.send_message.await_args.kwargs["text"])
        self.b.start_turn.assert_awaited_once()
        self.a.start_turn.assert_not_called()

    async def test_summary_all_pages_and_switch_by_priority_not_display_order(self):
        import time
        from core.usage_profiles import read_catalog
        catalog = read_catalog(self.gate, 42, self.scope)
        for i in range(3, 8):
            server = fixtures.Server("B", self.root)
            server.user = f"seat-{i}"
            profile = str(i) * 32
            self.sessions[profile] = server
            identity = await fixtures.login(server)
            tag = fixtures.identify(self.gate, 42, identity)
            catalog[tag] = dict(profile=profile, label=identity.label, kind=identity.workspace_type)
        fixtures.write_catalog(self.gate, 42, self.scope, catalog)
        await self.service.permission(42, self.service.routes(42)[6], True)
        self.sessions["7" * 32].data["rateLimitsByLimitId"]["codex"]["primary"]["resetsAt"] = int(time.time()) + 600
        self.b.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 100
        page = await self.enable_switch()
        alpha = await self.click(self.keys(page)["🔤 Ordenar por apelido"])
        last = await self.click(self.keys(alpha)["Próximas"])
        for panel in (alpha, last):
            self.assertIn("Total · 7", panel.args[0])
            self.assertIn("⏭️ Próxima conta · Conta 7 · Business", panel.args[0])
            self.assertIn("Disponíveis · 6", panel.args[0])
            self.assertIn("Esgotadas · 1", panel.args[0])
            from bot.telegram_rich import content
            overview, cards = content(panel.args[0]).split("<hr/>", 1)
            self.assertIn("Próxima conta</b> · Conta 7 · Business", overview)
            self.assertIn("Envio pelo Telegram", overview)
            self.assertIn("<h4>", cards)
        await self.enter()
        await self.command("novo")
        self.assertEqual(self.service.route.number, 7)

    async def test_late_switch_does_not_replace_intervening_selection(self):
        from bot.conversation_accounts import auto_switch
        await self.enable_switch()
        await self.enter()
        old = self.data["interaction"]
        self.b.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 100
        self.a.wait.side_effect = lambda: self.data.update(interaction=object())
        notice = await auto_switch(self.ctx, 42, self.ctx.user_data["link"], interaction=old)
        self.assertIsNone(notice)
        self.assertEqual(self.service.route.number, 2)
        self.assertIn("target", self.ctx.user_data)

    async def test_next_account_preview_requires_grant_and_verified_balance(self):
        page = await self.enable_switch(grant=False)
        self.assertIn("Próxima conta · Nenhuma disponível", page.args[0])
        await self.service.permission(42, self.service.routes(42)[0], True)
        rename(self.gate, 42, self.scope, list_accounts(self.gate, 42, self.scope)[0], "Casa")
        self.a.wait.reset_mock()
        self.assertIn("Próxima conta · Casa · Pessoal", (await self.command("/accounts")).args[0])
        self.a.wait.assert_awaited_once()
        self.assertEqual(self.service.route.number, 2)
        self.a.data["ordinaryUsageAllowed"] = False
        # A previsão é visual e pode refletir a leitura anterior durante cinco segundos.
        self.assertIn("Próxima conta · Casa · Pessoal", (await self.command("/accounts")).args[0])
        self.data.pop("account_display")
        self.assertIn("Próxima conta · Nenhuma disponível", (await self.command("/accounts")).args[0])
        self.a.data["ordinaryUsageAllowed"] = True
        self.a.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 100
        self.data.pop("account_display")
        self.assertIn("Próxima conta · Nenhuma disponível", (await self.command("/accounts")).args[0])
        await self.service.stop_worker()
        self.assertIn("Próxima conta · Escolha a conta atual", (await self.command("/accounts")).args[0])
