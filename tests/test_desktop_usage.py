"""Testes de limites sem logins reais, credenciais ou tráfego externo."""

import asyncio
import json
import tempfile
import time
import unittest
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, MagicMock, patch

from bot.desktop import build_desktop_application, dispatch, show_accounts
from bot.desktop_usage import pages, usage_command
from config import Config
from core.access_key import AccessGate
from core.desktop_profiles import login, profile
from core.desktop_rpc import DesktopError, LocalRPC
from core.desktop_usage import availability, collect_usage, format_limits, local_usage, order_key
from core.usage_profiles import catalog_path, enroll, identify, list_accounts, scope_for, write_catalog
from core.usage_rpc import EnrollmentRPC, UsageRPC, open_login, process_options, profile_path


def snapshot(space):
    now = int(time.time())
    return {
        "accountId": space,
        "rateLimitsByLimitId": {"codex": {
            "planType": "plus" if space == "A" else "team",
            "primary": {"windowDurationMins": 10080, "usedPercent": 75, "resetsAt": now + 100000},
            "secondary": {"windowDurationMins": 300, "usedPercent": 20 if space == "A" else 55,
                          "resetsAt": now + 3600},
        }},
        "rateLimits": {"primary": {"windowDurationMins": 300, "usedPercent": 10}},
        "rateLimitResetCredits": {"availableCount": int(space == "A"), "credits": ["private"]},
    }


class Account:
    def __init__(self, space, user="usr", email="exemplo@example.test"):
        self.user, self.email = user, email
        self.space = space
        self.data = snapshot(space)
        self.wait = AsyncMock()
        self.sign_in = AsyncMock()

    async def call(self, method, params):
        if method == "account/read":
            return {"account": {"email": self.email, "type": "chatgpt",
                                "planType": "plus" if self.space == "A" else "team"},
                    "userId": self.user, "workspaceRouting": {"chatgptAccountId": self.space}}
        if method == "accountSession/list":
            return {"activeSessionId": "sid", "sessions": [
                {"sessionId": "sid", "isActive": True, "userId": self.user,
                 "selectedWorkspaceAccountId": self.space}]}
        if method == "account/rateLimits/read" and params in ({"excludeResetCreditDetails": True}, {"excludeResetCreditDetails": False}):
            await self.wait()
            return self.data
        raise AssertionError(method)


class UsageTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.root = Path(directory.name)

        async def cleanup():
            # Mesmo tratamento da retenção transitória do Windows nos testes de conversas.
            for attempt in range(11):
                try:
                    directory.cleanup()
                    return
                except OSError as exc:
                    if getattr(exc, "winerror", None) not in (32, 145) or attempt == 10:
                        raise
                    await asyncio.sleep(.1)

        self.addAsyncCleanup(cleanup)
        self.enterContext(patch.object(Config, "TELEGRAM_BOT_TOKEN", "123:test"))
        self.enterContext(patch("core.usage_profiles.usage_root", return_value=self.root))
        self.enterContext(patch("core.usage_profiles.login_destinations",
                                return_value={"edge": "Edge InPrivate", "copy": "Copiar link no PC"}))
        self.enterContext(patch("bot.desktop_usage.login_destinations",
                                return_value={"edge": "Edge InPrivate", "copy": "Copiar link no PC"}))
        self.gate = AccessGate(self.root / "pair.json")
        self.personal, self.business = Account("A"), Account("B")
        self.servers = {"a" * 32: self.personal, "b" * 32: self.business}
        self.enterContext(patch("core.usage_profiles.profile_connection", self.channel))
        self.gate.pair(42, desktop_identity="owner")
        self.scope = scope_for(self.gate, 42)
        self.gate.register_account(42, (await login(self.personal)).fingerprint, "owner")
        self.catalog = {identify(self.gate, 42, await login(server)): {"profile": key}
                        for key, server in self.servers.items()}
        write_catalog(self.gate, 42, self.scope, self.catalog)
        self.desktop = MagicMock(side_effect=AssertionError("unexpected Desktop"))
        self.data = {"desktop": SimpleNamespace(gate=self.gate, connector=self.desktop)}
        self.message = SimpleNamespace(reply_text=AsyncMock())
        self.update = SimpleNamespace(effective_user=SimpleNamespace(id=42, is_bot=False),
                                      effective_chat=SimpleNamespace(id=42, type="private"),
                                      callback_query=None, effective_message=self.message)
        self.context = SimpleNamespace(bot_data=self.data, user_data={"selected": "untouched"})

    @asynccontextmanager
    async def channel(self, key):
        yield self.servers[key]

    async def collect(self, timeout=2):
        return await collect_usage(self.gate, 42, self.scope, desktop=self.desktop,
                                   isolated=self.channel, timeout=timeout)

    async def test_parallel_same_email_distinct_workspaces_without_desktop(self):
        barrier = asyncio.Barrier(2)
        self.personal.wait.side_effect = self.business.wait.side_effect = barrier.wait
        a, b = await self.collect()
        self.desktop.assert_not_called()
        self.assertIn("Conta 1 · Pessoal", a)
        self.assertIn("Conta 2 · Business", b)
        self.assertIn("Só limites", b)
        for body, value, resets in ((a, 80, 1), (b, 45, 0)):
            self.assertIn("Sessão de limites", body)
            self.assertNotIn("@", body)
            self.assertIn(f"5h · {value}%", body)
            self.assertIn("Semanal · 25%", body)
            self.assertIn(f"Resets bancados · {resets}", body)
            self.assertNotIn("private", body)
        self.assertEqual(len(self.gate.desktop_tags(42)), 1)

    async def test_second_user_in_same_business_preserves_both_sessions(self):
        other = Account("B", user="other", email="terceiro@example.test")
        other.data["rateLimitsByLimitId"]["codex"]["secondary"]["usedPercent"] = 1

        @asynccontextmanager
        async def channel(key, *, enroll=False):
            if enroll:
                self.assertNotIn(key, self.servers)
                self.servers[key] = other
            yield self.servers[key]

        with patch("core.usage_profiles.registration_lock", return_value=nullcontext()), \
                patch("core.usage_profiles.profile_connection", channel), \
                patch("core.usage_profiles.retire_profile") as retire, \
                patch("core.usage_profiles.confirm_at_pc", return_value=True):
            await enroll(self.gate, 42, self.scope, from_telegram=True)
            retire.assert_not_called()
        a, b, c = await self.collect()
        self.assertIn("Pessoal", a)
        self.assertIn("Conta 2 · Business", b)
        self.assertIn("45%", b)
        self.assertIn("Conta 3 · Business", c)
        self.assertNotIn("@", a + b + c)
        self.assertIn("99%", c)
        self.assertEqual(len(self.gate.desktop_tags(42)), 1)

    def test_availability_precedence_bars_and_countdown_boundary(self):
        data = snapshot("A")
        limits = data["rateLimitsByLimitId"]["codex"]
        weekly, short = limits["primary"], limits["secondary"]
        now = 1000000
        weekly.update(resetsAt=now + 48 * 3600, usedPercent=100)
        short.update(resetsAt=now + 9300)
        for used in (12, 100):
            short["usedPercent"] = used
            text = format_limits(data, now)
            self.assertIn("🔴 Limite semanal esgotado · renova em 2d", text)
            self.assertIn("5h · renova em 2h 35min", text)
            self.assertNotIn("5h", availability(data, now).compact)
            self.assertEqual(availability(data, now).remaining[2], "2d")
            self.assertNotIn("%", text)
        weekly["usedPercent"] = 20
        text = format_limits(data, now)
        self.assertIn("🟠 Limite 5h esgotado · renova em 2h 35min", text)
        self.assertIn("Semanal · renova em 2d", text)
        self.assertIn("Semanal · renova em 2d", availability(data, now).compact)
        self.assertEqual(availability(data, now).remaining[2], "2h35")
        short["usedPercent"] = 31
        text = format_limits(data, now)
        self.assertIn("🟢 Disponível", text)
        self.assertIn("▰▰▰▰▰▰▰▰▱▱", text)
        self.assertIn("Semanal · 80% disponível · renova em 2d", text)
        report = availability(data, now - 1)
        self.assertEqual(report.text.count("renova em"), 2)
        self.assertEqual(report.compact.count("renova em"), 2)
        self.assertEqual(report.relative.count("renova em"), 2)
        self.assertEqual(report.text.count(" ("), 2)
        self.assertNotIn(" (", report.relative)
        short["usedPercent"] = None
        self.assertIn("⚪", format_limits(data, now))

    def test_renewal_starts_a_line_with_time_and_date(self):
        from datetime import datetime
        from bot.limit_cards import limit_card
        now = int(datetime(2026, 12, 14, 13, 47).timestamp())
        data = snapshot("A")
        windows = data["rateLimitsByLimitId"]["codex"]
        windows["secondary"].update(usedPercent=0, resetsAt=now+16380)
        windows["primary"].update(usedPercent=10, resetsAt=int(datetime(2026, 12, 19, 2, 13).timestamp()))
        card = limit_card(availability(data, now), now)
        page, = pages(["Empresa · Business\nSessão de limites\n" + card])
        self.assertIn("⏳ 5h · 100% disponível\n████████████████████\nRenova em 4h 33min (14/12 18:20)", page)
        self.assertIn("📆 Semanal · 90% disponível\n██████████████████░░\nRenova em 4d 12h 26min (19/12 02:13)", page)

    def test_priority_uses_48h_week_and_only_available_unexpired_credits(self):
        data = snapshot("A")
        now = 1000000
        weekly = data["rateLimitsByLimitId"]["codex"]["primary"]
        weekly.update(usedPercent=25, resetsAt=now + 30 * 3600)
        urgent = availability(data, now)
        self.assertEqual(urgent.priority[1], -6)
        weekly["usedPercent"] = 80
        later = availability(data, now)
        self.assertLess(urgent.priority, later.priority)
        data["rateLimitResetCredits"].update(availableCount=2, credits=[
            {"status": "consumed", "expiresAt": now + 100},
            {"status": "available", "expiresAt": now - 1},
            {"status": "available", "expiresAt": now + 14400},
            {"status": "available", "expiresAt": now + 3600, "id": "private"}])
        credit = availability(data, now)
        self.assertNotIn("private", credit.text)
        self.assertIn("primeiro expira em 1h", credit.text)
        self.assertLess(credit.priority, urgent.priority)
        weekly["usedPercent"] = 100
        self.assertLess(later.priority, availability(data, now).priority)
        self.assertLess(order_key("Água", later, False), order_key("Casa", urgent, False))

    def test_duration_mapping_null_zero_and_other_buckets(self):
        data = snapshot("A")
        data["rateLimitsByLimitId"]["codex"]["secondary"]["resetsAt"] = 4600
        self.assertIn("em 1h (", format_limits(data, 1000))
        self.assertIn("5h · aguardando atualização", format_limits(data, 5000))
        data["rateLimitResetCredits"] = None
        data["rateLimitsByLimitId"]["codex"]["secondary"]["usedPercent"] = None
        report = format_limits(data, 1000)
        self.assertIn("Resets bancados · indisponível", report)
        self.assertIn("5h · indisponível", report)
        self.assertIn("Semanal · 25%", report)
        data["rateLimitsByLimitId"] = {}
        data["rateLimits"]["limitId"] = "other"
        self.assertNotIn("%", format_limits(data, 0))

    async def test_expired_login_and_unavailable_credit_count(self):
        from core.usage_rpc import LoginRequired
        self.personal.wait.side_effect = LoginRequired()
        self.business.data["rateLimitResetCredits"] = {"availableCount": None}
        a, b = await self.collect()
        self.assertIn("Reconecte", a)
        self.assertNotIn("%", a)
        self.assertIn("Resets bancados · indisponível", b)

    async def test_timeout_does_not_hide_other_account(self):
        self.personal.wait.side_effect = asyncio.Event().wait
        a, b = await self.collect(timeout=0.2)
        self.assertIn("demorou", a)
        self.assertIn("45%", b)

    async def test_wrong_workspace_and_login_change_rejected(self):
        self.personal.data["accountId"] = "B"
        self.assertNotIn("%", (await self.collect())[0])
        self.personal.data["accountId"] = "A"
        self.personal.wait.side_effect = lambda: setattr(self.personal, "space", "B")
        self.assertNotIn("%", (await self.collect())[0])
        self.personal.wait.reset_mock()
        self.assertNotIn("%", (await self.collect())[0])
        self.personal.wait.assert_not_called()

    async def test_proxy_only_reads_known_account_without_its_own_profile(self):
        write_catalog(self.gate, 42, self.scope, {})
        self.desktop.side_effect = lambda **kwargs: self.channel("b" * 32)
        self.assertNotIn("%", (await self.collect())[0])
        self.business.wait.assert_not_called()
        self.desktop.assert_called_once_with(allow_input=False)
        self.desktop.side_effect = lambda **kwargs: self.channel("a" * 32)
        body = (await self.collect())[0]
        self.assertIn("80%", body)
        self.assertIn("Servidor de conversas", body)

    async def test_lock_and_same_user_repair_invalidate_results(self):
        self.personal.wait.side_effect = self.gate.unpair
        with self.assertRaises(DesktopError):
            await self.collect()
        self.gate.pair(42, desktop_identity="owner")
        new = scope_for(self.gate, 42)
        self.assertNotEqual(new, self.scope)
        self.assertFalse(list_accounts(self.gate, 42, new))
        with self.assertRaises(DesktopError):
            scope_for(self.gate, 43)

    async def test_deny_on_pc_and_confirm_after_reopening_profile(self):
        write_catalog(self.gate, 42, self.scope, {})
        opened = []

        @asynccontextmanager
        async def connection(key, *, enroll=False):
            opened.append((key, enroll))
            yield self.business

        with patch("core.usage_profiles.registration_lock", return_value=nullcontext()), \
                patch("core.usage_profiles.profile_connection", connection), \
                patch("core.usage_profiles.confirm_at_pc", side_effect=[False, True, True]):
            with self.assertRaises(DesktopError):
                await enroll(self.gate, 42, self.scope, from_telegram=True, destination="copy")
            self.assertEqual(opened, [])
            await enroll(self.gate, 42, self.scope, from_telegram=True, destination="copy")
            self.business.sign_in.assert_awaited_once_with("copy", on_copied=None)
        first, second = opened
        self.assertEqual(second, (first[0], False))
        self.assertTrue(first[1])
        self.assertEqual(len(self.gate.desktop_tags(42)), 1)
        self.assertIsNone(list_accounts(self.gate, 42, self.scope)[1].number)
        self.assertNotIn("exemplo@", json.dumps([p.read_text() for p in self.root.glob("*.json")]))

    async def test_local_login_prompt_defaults_to_browser_and_requires_opt_in_for_clipboard(self):
        with (patch("core.access_key.AccessGate", return_value=self.gate),
              patch("core.desktop_usage.login_destinations",
                    return_value={"edge": "Edge InPrivate", "copy": "Copiar link no PC"}),
              patch("core.usage_profiles.enroll", return_value=(next(iter(self.catalog)), "personal")) as add,
              patch("builtins.input", side_effect=["2", "n", "C", "", "2", "s"]),
              patch("builtins.print") as output):
            for _ in range(2):
                with self.assertRaises(DesktopError):
                    await local_usage(add=True)
                add.assert_not_awaited()
            await local_usage(add=True)
            self.assertEqual(add.await_args.kwargs["destination"], "edge")
            await local_usage(add=True)
            self.assertEqual(add.await_args.kwargs["destination"], "copy")
            await add.await_args.kwargs["on_copied"]()
            self.assertIn("Link copiado", str(output.call_args_list))
            self.assertNotIn("@", str(output.call_args_list))

    async def test_rpc_rejects_logins_resets_threads_and_unspecified_limit_params(self):
        for rpc in (UsageRPC(MagicMock()), LocalRPC(MagicMock())):
            for method in ("account/login/start", "account/logout", "accountSession/switch",
                           "account/rateLimits/read", "account/rateLimitResetCredits/redeem", "thread/queue/add"):
                with self.assertRaises(DesktopError):
                    await rpc.call(method, {})
            rpc.process.stdin.write.assert_not_called()
        with self.assertRaises(DesktopError):
            open_login("https://auth.openai.com.invalid/authorize")
        with self.assertRaises(DesktopError):
            profile_path("../escape")

    async def test_private_browser_and_app_server_do_not_inherit_bot_secrets(self):
        env = {"ProgramFiles": str(self.root), "TELEGRAM_BOT_TOKEN": "fake",
               "OPENAI_API_KEY": "fake", "CODEX_HOME": "wrong", "CODEX_SQLITE_HOME": "wrong"}
        with patch.dict("os.environ", env, clear=True), patch("pathlib.Path.is_file", return_value=True), \
                patch("core.usage_rpc.subprocess.Popen") as launch, patch("pathlib.Path.home", return_value=self.root):
            open_login("https://auth.openai.com/oauth/authorize")
            browser = launch.call_args
            self.assertIn("--inprivate", browser.args[0])
            self.assertNotIn("CODEX_HOME", browser.kwargs["env"])
            command, process = process_options(self.root)
            self.assertIn('cli_auth_credentials_store="keyring"', command)
            for values in (process, browser.kwargs["env"]):
                self.assertNotIn("TELEGRAM_BOT_TOKEN", values)
                self.assertNotIn("OPENAI_API_KEY", values)
            self.assertEqual(process["CODEX_HOME"], str(self.root))
            self.assertEqual(process["CODEX_SQLITE_HOME"], str(self.root))

    async def test_unrelated_login_callback_cannot_complete_enrollment(self):
        rpc = EnrollmentRPC(MagicMock())
        rpc._request = AsyncMock(side_effect=[{"account": None}, {"authUrl": "private", "loginId": "first"}])
        rpc._receive = AsyncMock(return_value={"method": "account/login/completed",
                                              "params": {"loginId": "another", "success": True}})
        with patch("core.usage_rpc.open_login", return_value=None) as browser, self.assertRaises(DesktopError) as failure:
            await rpc.sign_in()
        browser.assert_called_once_with("private", "edge")
        self.assertNotIn("private", str(failure.exception))

    async def test_owner_only_single_use_add_and_protected_output(self):
        with patch("bot.desktop_usage.collect_usage", return_value=["limites"]), \
                patch("bot.desktop_usage.enroll", return_value=(next(iter(self.catalog)), "personal")) as add:
            await usage_command(self.update, self.context)
            await self.data["usage_task"]
            options = self.message.reply_text.await_args.kwargs
            self.assertTrue(options["protect_content"])
            callbacks = [b.callback_data for row in options["reply_markup"].inline_keyboard for b in row]
            self.assertEqual(callbacks, ["nav:usage_detail", "nav:usage", "nav:usage_alpha", "nav:charts", "nav:capacity", "nav:accounts", "nav:home"])
            selected = await profile(self.gate, 42, self.personal, include_labels=True)
            self.data["desktop"].accounts = AsyncMock(return_value=selected)
            self.data["desktop"].selected = selected.stamp
            await show_accounts(self.update, self.context)
            keys = self.message.reply_text.await_args.kwargs["reply_markup"].inline_keyboard
            key = next(key for row in keys for key in row if key.text == "➕ Adicionar conta")
            query = self.update.callback_query = MagicMock(data=key.callback_data, answer=AsyncMock(),
                                                          edit_message_text=AsyncMock())
            await dispatch(self.update, self.context)
            add.assert_not_called()
            destinations = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
            query.data = next(b.callback_data for row in destinations for b in row if "Copiar link" in b.text)
            self.assertNotIn("http", str(destinations))
            self.assertNotIn("copy", query.data)
            self.update.effective_chat.type = "group"
            await usage_command(self.update, self.context, enrollment_scope=self.scope, destination="copy")
            add.assert_not_called()
            self.update.effective_chat.type = "private"
            await dispatch(self.update, self.context)
            await self.data["usage_task"]
            await dispatch(self.update, self.context)
            add.assert_awaited_once_with(self.gate, 42, self.scope, from_telegram=True, destination="copy",
                                         on_copied=ANY)
            self.assertIn("Conta 1 · Pessoal", self.message.reply_text.await_args.args[0])
            await add.await_args.kwargs["on_copied"]()
            self.assertIn("Link copiado no PC", self.message.reply_text.await_args.args[0])
            self.assertTrue(self.message.reply_text.await_args.kwargs["protect_content"])
            self.assertNotIn("@", self.message.reply_text.await_args.args[0])
            self.assertNotIn("http", self.message.reply_text.await_args.args[0])
            self.assertEqual(self.context.user_data, {"selected": "untouched"})
            self.assertTrue(self.update.callback_query.answer.await_args.kwargs["show_alert"])

    def test_desktop_commands_and_message_size(self):
        app = build_desktop_application("1234:test", self.data["desktop"])
        commands = set().union(*(getattr(h, "commands", set()) for h in app.handlers[0]))
        self.assertTrue({"usage", "quota"}.issubset(commands))
        self.assertFalse(commands.intersection({"login", "bankedreset"}))
        for part in pages(["😀" * 250] * 30):
            self.assertLessEqual(len(part.encode("utf-16-le")), 8192)


    def test_catalog_tampering_and_replay_fail_closed(self):
        path = catalog_path(self.scope)
        original = path.read_bytes()
        modified = json.loads(original)
        modified["entries"].clear()
        path.write_text(json.dumps(modified))
        with self.assertRaises(DesktopError):
            list_accounts(self.gate, 42, self.scope)
        self.gate.pair(42, desktop_identity="owner")
        scope = scope_for(self.gate, 42)
        catalog_path(scope).write_bytes(original)
        with self.assertRaises(DesktopError):
            list_accounts(self.gate, 42, scope)

    async def test_cancel_final_prompt_does_not_replace_previous_profile(self):
        before = list_accounts(self.gate, 42, self.scope)
        opened = []

        @asynccontextmanager
        async def connection(key, *, enroll=False):
            opened.append(key)
            yield self.business

        with patch("core.usage_profiles.registration_lock", return_value=nullcontext()), \
                patch("core.usage_profiles.profile_connection", connection), \
                patch("core.usage_profiles.retire_profile") as retire, \
                patch("core.usage_profiles.confirm_at_pc", side_effect=[True, False]):
            with self.assertRaises(DesktopError):
                await enroll(self.gate, 42, self.scope, from_telegram=True)
            retire.assert_awaited_once_with(opened[0])
            self.assertNotIn(opened[0], self.servers)
        self.assertEqual(before, list_accounts(self.gate, 42, self.scope))

    async def test_expired_button_and_lock_block_enrollment(self):
        self.data["usage_panel"] = (42, self.scope, "nonce", -1000)
        self.update.callback_query = SimpleNamespace(data="usage:nonce:add", answer=AsyncMock())
        with patch("bot.desktop_usage.enroll") as add:
            await usage_command(self.update, self.context)
            self.assertIn("expirado", self.update.callback_query.answer.await_args.args[0])
            self.gate.unpair()
            await usage_command(self.update, self.context)
            self.assertNotIn("usage_task", self.data)
            add.assert_not_called()

    async def test_accounts_distinguish_access_to_conversations_from_limits(self):
        selected = await profile(self.gate, 42, self.personal, include_labels=True)
        self.data["desktop"].accounts = AsyncMock(return_value=selected)
        self.data["desktop"].selected = selected.stamp
        entry = self.catalog[identify(self.gate, 42, await login(self.business))]
        entry.update(label="exe***lo@example.test", kind="business")
        write_catalog(self.gate, 42, self.scope, self.catalog)
        await show_accounts(self.update, self.context)
        body = self.message.reply_text.await_args.args[0]
        self.assertIn("Pessoal · Ativa no servidor local", body)
        self.assertIn("Conta 2 · Business · Só limites\n📧 exemplo@example.test", body)
        self.assertEqual(body.count("exemplo@example.test"), 2)
        self.assertNotIn("Confirmar Conta 2", str(self.message.reply_text.await_args))

    async def test_revocation_during_collection_prevents_delivery(self):
        async def revoke(*args, **kwargs):
            self.gate.unpair()
            return ["confidential"]

        with patch("bot.desktop_usage.collect_usage", side_effect=revoke):
            await usage_command(self.update, self.context)
            await self.data["usage_task"]
        self.message.reply_text.assert_not_called()
