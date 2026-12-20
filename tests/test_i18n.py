"""Perfis e bot simulados. Nenhuma publicação na API do Telegram."""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

from telegram import BotCommandScopeChat, BotCommandScopeChatMember
from telegram.error import NetworkError
from telegram.ext import ApplicationHandlerStop

import test_forum as fixtures
from bot.access import authorize
from bot.desktop import build_desktop_application
from bot.i18n import (DESKTOP_COMMANDS, ISOLATED_COMMANDS, GROUP_COMMANDS, LANGUAGES,
                      aliases, canonical, help_text, locale, menu, preference)
from bot.private_menu import register_private
from bot.tg_bot import build_application
from core.desktop_rpc import DesktopError
from core.telegram_settings import set_language


class Catalog(unittest.TestCase):
    def test_locale_and_legacy(self):
        for code, expected in (("pt-BR", "pt"), ("en_US", "en"), ("EN", "en"), (None, "pt"), ("it", "pt")):
            self.assertEqual(locale("auto", NS(language_code=code)), expected)
            self.assertEqual(locale("pt", NS(language_code=code)), "pt")
        self.assertEqual(canonical("/quota"), "/usage")
        self.assertEqual(canonical("/LIMITES@TeleBot", "telebot"), "/usage")
        self.assertEqual(canonical("/lock@other", "telebot"), "/")
        self.assertEqual(canonical("Texto com /contas"), "Texto com /contas")
        self.assertEqual(set(aliases("usage")), {"limites", "usage", "quota"})

    def test_menus_are_unambiguous_and_valid(self):
        for keys in (DESKTOP_COMMANDS, ISOLATED_COMMANDS, GROUP_COMMANDS):
            for lang in LANGUAGES:
                entries = menu(keys, lang)
                self.assertEqual(len({c.command for c in entries}), len(keys))
                self.assertLessEqual(len(entries), 100)
                for command, key in zip(entries, keys):
                    self.assertRegex(command.command, r"^[a-z0-9_]{1,32}$")
                    self.assertTrue(0 < len(command.description) <= 256)
                    self.assertEqual(canonical("/" + command.command), "/" + key)
                    self.assertIn("/" + command.command + " · ", help_text(keys, lang))
        self.assertFalse(set(GROUP_COMMANDS) & {"lock", "accounts", "language", "topics", "security"})

    def test_read_only_help_has_no_sending_instructions(self):
        keys = tuple(k for k in DESKTOP_COMMANDS if k not in ("release", "watch", "unwatch", "model", "effort", "topics", "cycles"))
        for lang in LANGUAGES:
            text = help_text(keys, lang)
            self.assertNotRegex(text, r"/(release|liberar|topicos|topics|cycles|ciclos)|confirme|confirm")

    def test_isolated_handlers_keep_original_commands_and_arguments(self):
        with patch("bot.tg_bot.register_stream_callbacks"):
            app = build_application("123456:TEST", Mock())
        handlers = [h for h in app.handlers[0] if hasattr(h, "commands")]
        for key in (*ISOLATED_COMMANDS, "cancel", "sessions"):
            if key not in ("lock", "id"):
                self.assertTrue(any(set(aliases(key)) <= h.commands for h in handlers), key)
        for name in ("quota", "cancel", "cancel_login", "sessions", "voice", "cd", "bankedreset"):
            self.assertTrue(any(name in h.commands for h in handlers), name)


class Hybrid(unittest.IsolatedAsyncioTestCase):
    channel = fixtures.PersonalForum.channel
    prepare = fixtures.PersonalForum.prepare
    asyncSetUp = fixtures.PersonalForum.asyncSetUp
    drain = fixtures.PersonalForum.drain
    command = fixtures.PersonalForum.command
    click = fixtures.PersonalForum.click
    keys = staticmethod(fixtures.PersonalForum.keys)
    incoming = fixtures.PersonalForum.incoming
    group = fixtures.PersonalForum.group
    dispatch_group = fixtures.PersonalForum.dispatch_group

    async def test_isolated_commands_without_desktop_access(self):
        from bot.language import language_panel
        from bot.tg_bot import help_command
        from core.telegram_settings import isolated_epoch, isolated_language
        from core.usage_profiles import scope_for

        self.gate.pair(42)
        self.ctx.bot_data.clear()
        self.ctx.bot_data["private_commands"] = ISOLATED_COMMANDS
        epoch = isolated_epoch(self.gate, 42)
        with patch("bot.access.AccessGate", return_value=self.gate):
            self.message.text = "/idioma en"
            await authorize(self.update, self.ctx)
        await language_panel(self.update, self.ctx, self.gate, "en")
        self.assertEqual(isolated_language(self.gate, 42, epoch), "en")
        for call in self.bot.set_my_commands.await_args_list:
            self.assertEqual(call.kwargs["scope"], BotCommandScopeChat(42))
        self.assertEqual(self.bot.set_my_commands.await_args.args[0], menu(ISOLATED_COMMANDS, "en"))
        with patch("core.access_key.AccessGate", return_value=self.gate):
            await help_command(self.update, self.ctx)
        self.assertIn("/projects", self.message.reply_text.await_args.args[0])
        with self.assertRaises(DesktopError):
            scope_for(self.gate, 42)
        self.gate.pair(42)
        with self.assertRaises(DesktopError):
            isolated_language(self.gate, 42, epoch, "pt")
        self.assertEqual(isolated_language(self.gate, 42, isolated_epoch(self.gate, 42)), "auto")

    async def test_desktop_handler_aliases(self):
        app = build_desktop_application("123456:TEST", self.service)
        handlers = [h for h in app.handlers[0] if hasattr(h, "commands")]
        for key in (*DESKTOP_COMMANDS, "start"):
            if key not in ("id", "lock"):
                self.assertTrue(any(set(aliases(key)) <= h.commands for h in handlers), key)
        self.assertEqual((await self.command("/conversas")).args[0], (await self.command("/chats")).args[0])
        self.assertIn("Minhas contas", (await self.command("/contas")).args[0])
        self.assertIn("Telecode AI", (await self.command("/iniciar")).args[0])

    async def test_private_language_persists_and_old_button_cannot_override_new_pairing(self):
        self.update.effective_user.language_code = "en-GB"
        self.assertIn("/consumption", (await self.command("/ajuda")).args[0])
        page = await self.click("nav:language")
        self.assertIn("Automatic", page.args[0])
        result = await self.click(self.keys(page)["Português"])
        self.assertIn("✓ Português", result.args[0])
        self.assertEqual(preference(self.gate, 42, self.scope), "pt")
        self.assertIn("/limites", (await self.command("/help")).args[0])
        self.ctx.user_data.clear()
        self.bot.set_my_commands.reset_mock()
        await register_private(self.bot, self.gate)
        for call in self.bot.set_my_commands.await_args_list:
            self.assertEqual(call.args[0], menu(DESKTOP_COMMANDS, "pt"))
        self.ctx.user_data["target"] = object()
        await self.command("/language auto")
        self.assertNotIn("target", self.ctx.user_data)
        self.assertIn("/usage", (await self.command("/ajuda")).args[0])
        await self.command("/idioma es")
        self.assertEqual(preference(self.gate, 42, self.scope), "auto")
        self.gate.pair(42, desktop_identity="owner")
        with self.assertRaises(DesktopError):
            set_language(self.gate, 42, self.scope, "en")
        self.assertEqual(preference(self.gate, 42, self.gate.usage_scope(42)), "auto")

    async def test_instructions_follow_preference_not_alias_typed(self):
        from core.command_names import command_ref, instructions
        self.update.effective_user.language_code = "en-US"
        await self.command("/idioma pt")
        page = await self.command("/security")
        self.assertIn("/desparear", page.args[0])
        self.assertNotIn("/lock", page.args[0])
        self.assertEqual(instructions("Use /refresh."), "Use /atualizar.")
        self.assertEqual(command_ref("accounts"), "/contas")
        await self.command("/language en")
        self.assertIn("/lock", (await self.command("/seguranca")).args[0])
        self.assertEqual(instructions("Use /atualizar."), "Use /refresh.")
        self.assertEqual(command_ref("accounts"), "/accounts")

    async def test_background_locale_follows_owner_until_new_pairing(self):
        from bot.i18n import select_language
        self.update.effective_user.language_code = "en-US"
        await self.command("/menu")
        self.assertEqual(select_language(self.gate, 42), "en")
        self.gate.pair(42, desktop_identity="owner")
        self.assertEqual(select_language(self.gate, 42), "pt")

    async def test_group_language_follows_owner_no_admin_or_foreign_bot(self):
        await self.group("/link@wrong_bot", topic=None)
        self.assertIsNone(self.forum.request)
        await self.group("/link@synthetic_bot", topic=None)
        page = await self.command("/topics")
        await self.click(self.keys(page)["🔐 Autorizar no PC"])
        self.assertIsNotNone(self.forum.group)
        self.bot.set_my_commands.reset_mock()
        await self.command("/idioma en")
        calls = self.bot.set_my_commands.await_args_list
        self.assertEqual(len(calls), 6)
        for call in calls:
            scope = call.kwargs["scope"]
            self.assertIn(scope, (BotCommandScopeChat(42), BotCommandScopeChatMember(self.info.id, 42)))
            keys = GROUP_COMMANDS if isinstance(scope, BotCommandScopeChatMember) else DESKTOP_COMMANDS
            self.assertEqual(call.args[0], menu(keys, "en"))
        before = len(self.sent)
        for cmd in ("/ajuda@another_bot", "/accounts", "/contas", "/desparear", "/idioma pt", "/language"):
            await self.group(cmd)
        await self.group("/ajuda", uid=43)
        self.assertEqual(len(self.sent), before)
        self.assertEqual(self.gate.paired_user_id(), 42)
        await self.group("/ajuda")
        text = list(self.sent.values())[-1]["text"]
        self.assertIn("Group commands", text)
        self.assertNotIn("/accounts", text)
        self.assertEqual(preference(self.gate, 42, self.scope), "en")

    async def test_revoke_during_registration_clears_all_variants(self):
        async def revoke(*args, **kwargs):
            self.gate.unpair()
        self.bot.set_my_commands.side_effect = revoke
        self.assertIsNone(await register_private(self.bot, self.gate))
        self.bot.set_my_commands.assert_awaited_once()
        self.assertEqual(self.bot.delete_my_commands.await_count, 3)
        for call in self.bot.delete_my_commands.await_args_list:
            self.assertEqual(call.kwargs["scope"], BotCommandScopeChat(42))
        self.bot.set_chat_menu_button.assert_not_called()

    async def test_admin_only_in_private_even_for_portuguese_alias(self):
        with patch("bot.access.AccessGate", return_value=self.gate):
            for command in ("/desparear@wrong_bot", "/lock@another_bot"):
                self.message.text = command
                with self.assertRaises(ApplicationHandlerStop):
                    await authorize(self.update, self.ctx)
                self.assertEqual(self.gate.paired_user_id(), 42)
            self.message.text = "/desparear"
            self.bot.delete_my_commands.side_effect = [NetworkError("offline"), True, True]
            with self.assertRaises(ApplicationHandlerStop):
                await authorize(self.update, self.ctx)
            self.assertIsNone(self.gate.paired_user_id())
            self.assertEqual(self.bot.delete_my_commands.await_count, 3)
