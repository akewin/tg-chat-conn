"""Regression coverage for mobile OAuth delivery, lifecycle and account activation."""

import asyncio
import base64
import json
import tempfile
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from config import Config
from core.account_manager import AccountManager
from core.login_session import CodexLoginSession, is_oauth_callback
from bot.handlers import auth_handlers as auth


def credentials(email, token="new"):
    payload = base64.urlsafe_b64encode(json.dumps({"email": email, "name": "A_name * [test]"}).encode()).decode().rstrip("=")
    return {"auth_mode": "chatgpt", "tokens": {
        "id_token": f"header.{payload}.signature", "access_token": token, "refresh_token": "refresh-" + token,
    }}


class TestNativeLoginSession(unittest.TestCase):
    def setUp(self):
        factory = patch("core.login_session.CodexAppServerClient")
        self.factory = factory.start()
        self.addCleanup(factory.stop)
        timer = patch("core.login_session.threading.Timer")
        timer.start()
        self.addCleanup(timer.stop)
        self.client = self.factory.return_value
        self.client.process.poll.return_value = None
        query = urllib.parse.urlencode({"state": "state_with_underscores", "redirect_uri": "http://localhost:1455/auth/callback"})
        self.client.send_request.return_value = {"loginId": "login-one", "authUrl": "https://auth.openai.com/oauth/authorize?" + query}
        self.session = CodexLoginSession()
        self.addCleanup(self.session.close)

    def test_native_login_is_isolated_and_cancel_removes_listener_and_credentials(self):
        info = self.session.start()
        directory = self.factory.call_args.kwargs["codex_home"]
        self.assertNotEqual(directory, Config.CODEX_HOME)
        self.assertTrue(self.session.is_pending)
        self.assertTrue(info["auth_url"].startswith("https://chatgpt.com/"))
        self.client.send_request.assert_called_once_with("account/login/start", {"type": "chatgpt"}, timeout=20)
        self.session.close()
        self.assertFalse(directory.exists())
        self.assertFalse(self.session.is_pending)
        self.client.stop.assert_called_once()

    def test_reopening_login_keeps_the_same_url_state_and_listener(self):
        original = self.session.start()
        reopened = self.session.login_info()
        self.assertEqual(reopened["auth_url"], original["auth_url"])
        self.assertEqual(reopened["login_id"], original["login_id"])
        self.client.send_request.assert_called_once()
        self.assertEqual(self.session.state, "state_with_underscores")

    def test_local_success_url_only_finishes_after_native_authorization(self):
        self.session.start()
        with self.assertRaises(ValueError):
            self.session.finish("http://localhost:1455/success")
        expected = credentials("confirmed@example.com")
        directory = self.factory.call_args.kwargs["codex_home"]
        (directory / "auth.json").write_text(json.dumps(expected), encoding="utf-8")
        self.client.on_login_completed({"loginId": "login-one", "success": True})
        self.assertEqual(self.session.finish("http://localhost:1455/success"), expected)

    def test_success_requires_native_completion_and_reads_only_isolated_credentials(self):
        self.session.start()
        directory = self.factory.call_args.kwargs["codex_home"]
        expected = credentials("a_different_account@example.com")
        def callback(url, **kwargs):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            self.assertEqual(query["code"], ["code-with-any-prefix"])
            (directory / "auth.json").write_text(json.dumps(expected), encoding="utf-8")
            self.client.on_login_completed({"loginId": "login-one", "success": True})
            return MagicMock()
        with patch("core.login_session.urllib.request.build_opener") as opener:
            opener.return_value.open.side_effect = callback
            result = self.session.finish("http://127.0.0.1:1455/auth/callback?code=code-with-any-prefix&state=state_with_underscores")
        self.assertEqual(result, expected)
        self.assertFalse(self.session.is_pending)

    def test_wrong_state_or_host_never_reaches_listener_and_correct_link_can_still_be_used(self):
        self.session.start()
        with patch("core.login_session.urllib.request.build_opener") as opener:
            for url in ("http://localhost:1455/auth/callback?code=a&state=wrong",
                        "http://example.com:1455/auth/callback?code=a&state=state_with_underscores"):
                with self.assertRaises(ValueError):
                    self.session.finish(url)
            opener.assert_not_called()
        self.assertTrue(self.session.is_pending)

    def test_local_success_redirect_can_complete_login_without_following_external_pages(self):
        session = self.session
        factory = self.factory
        client = self.client
        expected = credentials("redirect@example.com")
        class Listener(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith("/auth/callback?"):
                    self.send_response(302)
                    self.send_header("Location", "/success")
                    self.end_headers()
                else:
                    directory = factory.call_args.kwargs["codex_home"]
                    (directory / "auth.json").write_text(json.dumps(expected), encoding="utf-8")
                    client.on_login_completed({"loginId": "login-one", "success": True})
                    self.send_response(302)
                    self.send_header("Location", "https://example.invalid/login-success")
                    self.end_headers()
            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Listener)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            redirect = f"http://127.0.0.1:{server.server_port}/auth/callback"
            self.client.send_request.return_value["authUrl"] = "https://auth.openai.com/oauth/authorize?" + urllib.parse.urlencode({
                "state": "state_with_underscores", "redirect_uri": redirect,
            })
            session.start()
            result = session.finish(redirect + "?code=one-use&state=state_with_underscores")
            self.assertEqual(result, expected)
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=2)

    def test_transport_failure_closes_pending_login_without_exposing_callback_code(self):
        self.session.start()
        with patch("core.login_session.urllib.request.build_opener") as opener:
            opener.return_value.open.side_effect = OSError("listener gone")
            with self.assertRaises(OSError):
                self.session.finish("http://localhost:1455/auth/callback?code=secret&state=state_with_underscores")
        self.assertFalse(self.session.is_pending)

    def test_expiration_and_native_rejection_do_not_leave_a_pending_login(self):
        self.session.start()
        with patch("core.login_session.time.monotonic", return_value=self.session.deadline + 1):
            with self.assertRaisesRegex(ValueError, "expirou"):
                self.session.finish("ac_unused")
        self.assertFalse(self.session.is_pending)
        self.session = CodexLoginSession()
        self.addCleanup(self.session.close)
        self.session.start()
        self.client.on_login_completed({"loginId": "login-one", "success": False})
        with self.assertRaises(RuntimeError):
            self.session.finish()
        self.assertFalse(self.session.is_pending)

    def test_callback_recognition_accepts_any_code_prefix_and_keeps_normal_text_out(self):
        self.assertTrue(is_oauth_callback("http://localhost:1455/auth/callback?code=random&state=s"))
        self.assertTrue(is_oauth_callback("http://127.0.0.1:1455/auth/callback?error=access_denied&state=s"))
        self.assertFalse(is_oauth_callback("oi"))
        self.assertFalse(is_oauth_callback("https://example.com/?code=random"))
        self.assertTrue(is_oauth_callback("Aqui está a URL: http://localhost:1455/auth/callback?code=random&state=s"))
        self.assertTrue(is_oauth_callback("http://localhost:1455/success"))


class TestAccountActivation(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        with patch("core.account_manager.ACCOUNTS_FILE", self.directory / "vault.json"), patch.object(Config, "CODEX_AUTH_FILE", self.directory / "auth.json"):
            self.manager = AccountManager()
        self.old_auth = credentials("old@example.com", "old")
        self.new_auth = credentials("new@example.com")
        self.manager.auth_file.write_text(json.dumps(self.old_auth), encoding="utf-8")
        self.manager._save_vault({"active_account": "old@example.com", "accounts": {
            email: {"email": email, "auth_data": data} for email, data in
            (("old@example.com", self.old_auth), ("new@example.com", self.new_auth))
        }})

    def test_failed_confirmation_restores_exact_auth_and_marker_without_losing_saved_accounts(self):
        before = self.manager.auth_file.read_bytes()
        client = MagicMock()
        client.read_account.side_effect = RuntimeError("workspace routing discovery unauthorized (401)")
        with self.assertRaises(RuntimeError):
            self.manager.activate_account("new@example.com", client)
        self.assertEqual(self.manager.auth_file.read_bytes(), before)
        vault = self.manager._load_vault()
        self.assertEqual(vault["active_account"], "old@example.com")
        self.assertIn("new@example.com", vault["accounts"])

    def test_reauthorizing_same_email_uses_new_credentials_instead_of_restoring_old_disk_copy(self):
        fresh = credentials("old@example.com", "fresh")
        vault = self.manager._load_vault()
        vault["accounts"]["old@example.com"]["auth_data"] = fresh
        self.manager._save_vault(vault)
        client = MagicMock()
        client.read_account.return_value = {"account": {"email": "old@example.com"}}
        self.manager.activate_account("old@example.com", client, fresh_login=True)
        self.assertEqual(json.loads(self.manager.auth_file.read_text()), fresh)

    def test_completed_login_saves_any_authorized_account_without_changing_active_login(self):
        before = self.manager.auth_file.read_bytes()
        session = MagicMock()
        session.finish.return_value = self.new_auth
        session.is_pending = False
        self.manager._login_session = session
        self.assertEqual(self.manager.process_callback("callback")["email"], "new@example.com")
        self.assertEqual(self.manager.auth_file.read_bytes(), before)
        self.assertEqual(self.manager._load_vault()["active_account"], "old@example.com")
        self.assertFalse(self.manager.has_pending_login)

    def test_cancel_button_from_previous_login_cannot_cancel_new_session(self):
        session = MagicMock(login_id="new-login")
        self.manager._login_session = session
        self.assertFalse(self.manager.cancel_pending_login("old-login"))
        session.close.assert_not_called()
        self.assertTrue(self.manager.cancel_pending_login("new-login"))
        session.close.assert_called_once()


class TestLoginHandlers(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        manager_patch = patch.object(auth, "account_manager")
        self.manager = manager_patch.start()
        self.addCleanup(manager_patch.stop)
        allowed = patch.object(Config, "is_user_allowed", return_value=True)
        allowed.start()
        self.addCleanup(allowed.stop)
        auth._auth_lock = asyncio.Lock()
        self.update = MagicMock()
        self.message = MagicMock()
        self.message.edit_text = AsyncMock()
        self.update.effective_message.reply_text = AsyncMock(return_value=self.message)
        self.update.message.delete = AsyncMock()
        self.context = MagicMock()
        self.manager.start_login_flow.return_value = {
            "login_id": "id-1", "auth_url": "https://chatgpt.com/codex/desktop-auth?authorize_url=underscores_are_ok",
        }
        self.manager.get_pending_login_info.return_value = None
        self.manager.process_callback.return_value = {"email": "any_account@example.com"}

    async def test_accounts_opens_login_url_and_does_not_activate_an_existing_account(self):
        await auth.accounts_command(self.update, self.context)
        self.manager.start_login_flow.assert_called_once()
        self.manager.list_accounts.assert_not_called()
        self.manager.activate_account.assert_not_called()
        sent = self.message.edit_text.call_args
        self.assertIn("Aguardando sua URL de autorização", sent.args[0])
        buttons = sent.kwargs["reply_markup"].inline_keyboard
        self.assertEqual(buttons[0][0].url, self.manager.start_login_flow.return_value["auth_url"])
        self.assertFalse(any((button.callback_data or "").startswith("acc:complete:") for row in buttons for button in row))

    async def test_reopening_accounts_reuses_the_outstanding_login_instead_of_invalidating_it(self):
        info = dict(self.manager.start_login_flow.return_value, expires_in=120)
        self.manager.get_pending_login_info.return_value = info
        await auth.accounts_command(self.update, self.context)
        self.manager.start_login_flow.assert_not_called()
        sent = self.message.edit_text.call_args.args[0]
        self.assertIn(info["auth_url"], sent)
        self.assertIn("2 min", sent)

    async def test_link_and_instructions_use_plain_text_even_when_urls_contain_underscores(self):
        await auth.login_command(self.update, self.context)
        sent = self.message.edit_text.call_args
        self.assertIsNone(sent.kwargs["parse_mode"])
        self.assertIn("underscores_are_ok", sent.args[0])
        self.assertIn("state=", sent.args[0])
        self.manager.cancel_pending_login.assert_not_called()

    async def test_failed_link_delivery_cancels_native_session(self):
        self.message.edit_text.side_effect = [RuntimeError("Can't parse entities"), None]
        await auth.login_command(self.update, self.context)
        self.manager.cancel_pending_login.assert_called_once()

    async def test_callback_is_consumed_and_verified_for_whichever_account_was_authorized(self):
        with patch.object(auth, "_activation_blocked", return_value=False):
            consumed = await auth.handle_oauth_callback_input(self.update, self.context,
                "http://localhost:1455/auth/callback?code=arbitrary&state=matching")
        self.assertTrue(consumed)
        self.update.message.delete.assert_awaited_once()
        self.manager.activate_account.assert_called_once_with("any_account@example.com",
            self.context.application.bot_data.get.return_value, fresh_login=True)
        self.assertFalse(auth.account_change_in_progress)
        self.assertIn("Conta ativa", self.message.edit_text.call_args.args[0])

    async def test_callback_inside_user_reply_is_extracted_and_completed_directly(self):
        url = "http://localhost:1455/auth/callback?code=arbitrary&state=matching"
        with patch.object(auth, "_activation_blocked", return_value=False):
            self.assertTrue(await auth.handle_oauth_callback_input(self.update, self.context, "URL de token:\n" + url))
        self.manager.process_callback.assert_called_once_with(url)
        self.manager.activate_account.assert_called_once()

    async def test_authorization_during_task_saves_account_and_defers_activation(self):
        with patch.object(auth, "_activation_blocked", return_value=True):
            await auth._finish_login(self.update, self.context, "callback")
        self.manager.activate_account.assert_not_called()
        self.assertIn("salva", self.message.edit_text.call_args.args[0])
        self.assertIn("/contas", self.message.edit_text.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
