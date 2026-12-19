"""Liberação de uma conversa sem sessão, Telegram ou histórico reais."""

import asyncio
import os
import sqlite3
import tempfile
import unittest
from contextlib import asynccontextmanager, closing, nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from telegram.ext import ApplicationHandlerStop

from bot.access import authorize
from bot.desktop import dispatch, show_history
from core.account_desktop import AccountDesktop, ExecutionIdentity
from core.conversation_release import ACTIVE, CHANGED, UNKNOWN, check_release
from core.conversation_rpc import ConversationRPC
from core.desktop_outbox import Outbox
from core.desktop_rpc import DesktopError, LocalRPC
from test_conversation_accounts import Server


class Fixture(Server):
    goal = {"goal": None}

    async def call(self, method, params):
        if method == "thread/goal/get":
            return self.goal
        return await super().call(method, params)


class Release(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=base))
        home = base / ".codex"
        self.tid = str(uuid4())
        self.path = home / "sessions/2026/11/04" / f"rollout-test-{self.tid}.jsonl"
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b"historico original")
        self.index = home / "state_5.sqlite"
        with closing(sqlite3.connect(self.index, isolation_level=None)) as db:
            db.executescript("""
                CREATE TABLE threads (id, rollout_path, archived, daybreak_enabled, attached_thread_parent_id);
                CREATE TABLE thread_spawn_edges (parent_thread_id,child_thread_id);
                CREATE TABLE thread_attachments (thread_id,identity_key,payload);
            """)
            db.execute("INSERT INTO threads VALUES (?,?,0,0,NULL)", (self.tid, str(self.path)))
        self.rpc = Fixture("B", base)
        self.rpc.thread.update(id=self.tid, historyMode="paginated", path=str(self.path))
        self.gate = MagicMock()
        self.gate.paired_user_id.return_value = 42
        self.gate.usage_scope.return_value = "a" * 64
        self.enterContext(patch("core.usage_profiles.usage_root", return_value=base))
        self.gate.desktop_accounts.return_value = (("tag",), "tag")
        self.writer = MagicMock(return_value=True)
        for module in ("account_desktop", "conversation_release"):
            self.enterContext(patch(f"core.{module}.writer_in_use", self.writer))
        self.enterContext(patch("bot.conversation_release.POLL_SECONDS", .01))

        @asynccontextmanager
        async def local(*, allow_input):
            self.assertFalse(allow_input)
            yield self.rpc

        self.service = AccountDesktop(base, True, gate=self.gate, outbox=Outbox(base / "test.sqlite"),
                                      connector=local)
        self.data = {"selected": self.tid}
        self.ctx = SimpleNamespace(bot_data={"desktop": self.service}, user_data=self.data)
        self.update = MagicMock(callback_query=None)
        self.update.effective_user.id = 42
        self.update.effective_user.is_bot = False
        self.update.effective_chat = SimpleNamespace(id=42, type="private")
        self.update.effective_message.reply_text = AsyncMock()
        self.update.message.text = "/refresh"
        self.query = MagicMock(answer=AsyncMock(), edit_message_text=AsyncMock())
        await dispatch(self.update, self.ctx)
        self.view = self.data["link"]
        self.addAsyncCleanup(self.cleanup_tasks)

    async def cleanup_tasks(self):
        tasks = list(self.ctx.bot_data.get("reply_tasks", ()))
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.rpc.resume.assert_not_awaited()
        self.rpc.start_turn.assert_not_awaited()

    def button(self, label):
        msg = self.query.edit_message_text.await_args or self.update.effective_message.reply_text.await_args
        button = next(row[0] for row in msg.kwargs["reply_markup"].inline_keyboard if row[0].text == label)
        self.assertNotIn(self.tid, button.callback_data)
        self.assertNotIn("Original", button.callback_data)
        return button.callback_data

    async def press(self, label):
        self.query.data = self.button(label)
        self.update.callback_query = self.query
        await dispatch(self.update, self.ctx)
        return self.query.edit_message_text.await_args.args[0]

    async def confirm(self):
        msg = await self.press("🔓 Liberar conversa do PC")
        self.assertIn("60 segundos", msg)
        self.assertNotIn("target", self.data)
        return await self.press("Confirmar e acompanhar")

    async def test_verified_release_preserves_original_and_rechecks_before_continuing(self):
        self.assertIn("Aguardando", await self.confirm())
        self.assertNotIn("target", self.data)
        self.writer.return_value = False
        await asyncio.wait_for(asyncio.gather(*self.ctx.bot_data["reply_tasks"]), 2)
        self.assertIn("🟢 Disponível", self.query.edit_message_text.await_args.args[0])
        self.assertNotIn("target", self.data)
        self.writer.return_value = True
        self.assertIn("🔒 Em uso", await self.press("Continuar conversa original"))
        self.assertNotIn("target", self.data)
        self.assertEqual(self.path.read_bytes(), b"historico original")
        self.assertTrue(all(call.args == (self.tid,) for call in self.writer.call_args_list))

    async def test_private_release_command_is_never_a_prompt(self):
        self.update.message.text = "/liberar"
        await dispatch(self.update, self.ctx)
        self.assertIn("Liberar conversa do PC?", self.update.effective_message.reply_text.await_args.args[0])
        self.assertNotIn("target", self.data)

    async def test_cancel_and_old_confirmation_cannot_restart(self):
        await self.press("🔓 Liberar conversa do PC")
        expired = self.button("Confirmar e acompanhar")
        await self.press("Cancelar")
        self.query.data = expired
        await dispatch(self.update, self.ctx)
        self.assertTrue(self.query.answer.await_args.kwargs["show_alert"])
        self.assertFalse(self.ctx.bot_data.get("reply_tasks"))

    async def test_confirmation_expires(self):
        with patch("bot.conversation_release.CONFIRM_SECONDS", -1):
            self.assertIn("expirada", await self.confirm())
        self.assertFalse(self.ctx.bot_data.get("reply_tasks"))

    async def test_intervening_turn_or_queued_message_blocks_confirmation(self):
        await self.press("🔓 Liberar conversa do PC")
        self.rpc.turn["status"] = "inProgress"
        self.assertIn(ACTIVE, await self.press("Confirmar e acompanhar"))
        self.rpc.turn["status"] = "completed"
        self.rpc.queue = [{}]
        await self.press("Atualizar conversa")
        self.assertIn(ACTIVE, await self.press("🔓 Liberar conversa do PC"))
        self.assertFalse(self.ctx.bot_data.get("reply_tasks"))

    async def test_refuse_silent_change_even_same_size_and_time(self):
        await self.press("🔓 Liberar conversa do PC")
        info = self.path.stat()
        self.path.write_bytes(b"historico alterado")
        os.utime(self.path, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.assertEqual(self.path.stat().st_size, info.st_size)
        self.assertIn(CHANGED, await self.press("Confirmar e acompanhar"))
        self.assertNotIn("target", self.data)

    async def test_goals_links_and_unknown_index_fail_closed(self):
        for value in ({"goal": {"status": "active"}}, {}, {"goal": False}):
            self.rpc.goal = value
            with self.assertRaisesRegex(DesktopError, "atividade"):
                await check_release(self.service, 42, self.view)
        self.rpc.goal = {"goal": None}
        for key in ("attachedToThreadId", "forkedFromId"):
            self.rpc.thread[key] = "other"
            with self.assertRaisesRegex(DesktopError, "vínculo"):
                await check_release(self.service, 42, self.view)
            del self.rpc.thread[key]
        with closing(sqlite3.connect(self.index, isolation_level=None)) as db:
            for sql in ("INSERT INTO thread_spawn_edges VALUES (?,'other')",
                        "INSERT INTO thread_spawn_edges VALUES ('other',?)",
                        "INSERT INTO threads VALUES ('child',NULL,0,0,?)",
                        "INSERT INTO thread_attachments VALUES (?,'other','{}')",
                        "INSERT INTO thread_attachments VALUES ('parent','other',?)"):
                db.execute("BEGIN")
                db.execute(sql, (self.tid,))
                db.commit()
                with self.assertRaisesRegex(DesktopError, "vínculo"):
                    await check_release(self.service, 42, self.view)
                db.execute("DELETE FROM thread_spawn_edges")
                db.execute("DELETE FROM thread_attachments")
                db.execute("DELETE FROM threads WHERE id='child'")
            db.execute("DROP TABLE thread_spawn_edges")
        self.assertIn(UNKNOWN, await self.press("🔓 Liberar conversa do PC"))

    async def test_busy_outbox_and_changed_session(self):
        other = self.service.outbox.reserve("other", "tag")
        await check_release(self.service, 42, self.view)
        self.assertEqual(self.service.outbox.pending("other"), other)
        self.service.outbox.finish(other)
        receipt = self.service.outbox.reserve(self.tid, "tag")
        with self.assertRaisesRegex(DesktopError, "status"):
            await check_release(self.service, 42, self.view)
        self.service.outbox.finish(receipt)
        self.service.selected = ("other", "new")
        self.assertIn(CHANGED, await self.press("🔓 Liberar conversa do PC"))

    async def test_timeout_does_not_set_target_or_force_the_lock(self):
        with patch("bot.conversation_release.WATCH_SECONDS", 0):
            await self.confirm()
            await asyncio.gather(*self.ctx.bot_data["reply_tasks"])
        self.assertIn("🔒 Em uso", self.query.edit_message_text.await_args.args[0])
        self.assertNotIn("target", self.data)
        self.writer.return_value = False
        self.assertIn("🟢 Disponível", await self.press("Verificar novamente"))

    async def test_navigation_during_wait_prevents_late_edit(self):
        await self.confirm()
        await self.press("Cancelar")
        calls = self.query.edit_message_text.await_count
        self.writer.return_value = False
        await asyncio.gather(*self.ctx.bot_data["reply_tasks"])
        self.assertEqual(self.query.edit_message_text.await_count, calls)

    async def test_lock_cancels_pending_check(self):
        await self.confirm()
        self.update.callback_query = None
        self.update.message.text = "/lock"
        self.update.message.reply_text = AsyncMock()
        self.ctx.application = SimpleNamespace(bot_data=self.ctx.bot_data)
        tasks = list(self.ctx.bot_data["reply_tasks"])
        with patch("bot.access.AccessGate", return_value=self.gate), self.assertRaises(ApplicationHandlerStop):
            await authorize(self.update, self.ctx)
        await asyncio.gather(*tasks, return_exceptions=True)
        self.assertTrue(tasks[0].cancelled())
        self.assertEqual(self.data, {})

    async def assist(self):
        home = self.index.parent
        self.archived = home / "archived_sessions" / self.path.name
        self.archived.parent.mkdir()
        with closing(sqlite3.connect(home / "queue_1.sqlite")) as db:
            db.execute("CREATE TABLE queued_items (thread_id)")
        with closing(sqlite3.connect(home / "goals_1.sqlite")) as db:
            db.execute("CREATE TABLE thread_goals (thread_id)")
            db.execute("CREATE TABLE thread_goal_continuation_deferrals (thread_id)")

        def move(archived):
            src, dst = (self.path, self.archived) if archived else (self.archived, self.path)
            src.rename(dst)
            with closing(sqlite3.connect(self.index, isolation_level=None)) as db:
                db.execute("UPDATE threads SET archived=?, rollout_path=? WHERE id=?",
                           (int(archived), str(dst), self.tid))
            self.rpc.thread["path"] = str(dst)
            self.writer.return_value = False

        def restore(tid):
            self.assertEqual(tid, self.tid)
            move(False)
            self.rpc.thread["updatedAt"] += 100

        self.restore = AsyncMock(side_effect=restore)

        @asynccontextmanager
        async def local(*, allow_input):
            if allow_input:
                self.rpc.restore_archived = self.restore
            yield self.rpc

        @asynccontextmanager
        async def worker(key):
            yield self.rpc

        self.enterContext(patch("core.conversation_release.registration_lock", return_value=nullcontext()))
        self.service.connector = local
        self.service.worker = worker
        self.service.route = SimpleNamespace(tag=self.view.stamp[0], profile_id="test")
        self.service.session = self.view.stamp[1]
        self.service._check = MagicMock()
        identity = ExecutionIdentity(self.view.number, *self.view.stamp, self.view.workspace_type)
        self.service._bound = AsyncMock(return_value=identity)
        await self.confirm()
        text = await self.press("Trava persistente · liberar no PC")
        self.assertIn("Liberação assistida", text)
        self.restore.assert_not_awaited()
        move(True)

    async def test_restore_needs_a_separate_confirmation_and_is_single_use(self):
        await self.assist()
        text = await self.press("Já arquivei · confirmar restauração")
        self.assertIn("🟢 Disponível", text)
        self.assertNotIn("target", self.data)
        await dispatch(self.update, self.ctx)
        self.assertTrue(self.query.answer.await_args.kwargs["show_alert"])
        self.restore.assert_awaited_once_with(self.tid)
        self.assertEqual(self.path.read_bytes(), b"historico original")

    async def test_native_activity_blocks_instructions_even_if_worker_reports_idle(self):
        from core.conversation_release import prepare_restore
        check = await check_release(self.service, 42, self.view)
        self.service.route = SimpleNamespace(tag=self.view.stamp[0], profile_id="test")
        self.service.session = self.view.stamp[1]
        self.service._check = MagicMock()
        self.rpc.thread["status"] = {"type": "active"}
        with self.assertRaisesRegex(DesktopError, "atividade"):
            await prepare_restore(self.service, 42, check)

    async def test_segmented_file_only_accepted_for_verified_native_reader(self):
        import json
        from core.conversation_release import _fingerprint
        session = str(uuid4())
        target = self.path.with_name(f"rollout-2026-11-04T12-00-00-{self.tid}_{session}.jsonl")
        self.path.rename(target)
        self.rpc.thread.update(path=str(target), sessionId=session)
        with closing(sqlite3.connect(self.index, isolation_level=None)) as db:
            db.execute("UPDATE threads SET rollout_path=?", (str(target),))
        target.write_text(json.dumps(dict(type="session_meta", payload=dict(id=self.tid, session_id=session))))
        self.assertEqual(_fingerprint(self.rpc.thread, native=True)[0], target)
        with self.assertRaises(DesktopError):
            _fingerprint(self.rpc.thread)
        self.rpc.thread["sessionId"] = str(uuid4())
        with self.assertRaises(DesktopError):
            _fingerprint(self.rpc.thread, native=True)

    async def test_membership_guard_can_stop_restore_before_write(self):
        from core.conversation_release import restore_confirmed
        await self.assist()
        request = next(a[1] for a in self.data["panel"][2] if a[0] == "restore_pc")
        guard = AsyncMock(side_effect=DesktopError("Grupo alterado"))
        with self.assertRaisesRegex(DesktopError, "Grupo alterado"):
            await restore_confirmed(self.service, 42, request, guard=guard)
        guard.assert_awaited_once()
        self.restore.assert_not_awaited()

    async def test_restored_audit_only_accepts_verified_mtime_change(self):
        from dataclasses import replace
        from bot.history_audit import restored_origin
        await self.assist()
        request = next(a[1] for a in self.data["panel"][2] if a[0] == "restore_pc")
        check = request.check
        restored = replace(check, modified=check.modified+7, locked=False)
        current = (check.path, *check.file_id, restored.modified, check.name)
        args = (("anchor", current), self.tid, check.view.turn_id, request.local_stamp)
        self.assertEqual(restored_origin(*args, (request, restored)),
                         ("anchor", (check.path, *check.file_id, check.modified, check.name)))
        for changed in (dict(digest=b"modified"), dict(locked=True), dict(modified=0)):
            with self.assertRaises(DesktopError):
                restored_origin(*args, (request, replace(restored, **changed)))
        with self.assertRaises(DesktopError):
            restored_origin(*args[:3], ("other", "session"), (request, restored))

    async def test_restore_stops_if_new_child_is_linked(self):
        await self.assist()
        with closing(sqlite3.connect(self.index, isolation_level=None)) as db:
            db.execute("INSERT INTO thread_spawn_edges VALUES (?,'child')", (self.tid,))
        self.assertIn("vínculo", await self.press("Já arquivei · confirmar restauração"))
        self.restore.assert_not_awaited()

    async def test_locked_receipt_checks_holder_origin_and_persistent_activity(self):
        from core.conversation_release import check_idle_receipt
        with closing(sqlite3.connect(self.index.parent / "queue_1.sqlite")) as db:
            db.execute("CREATE TABLE queued_items (thread_id)")
        with closing(sqlite3.connect(self.index.parent / "goals_1.sqlite")) as db:
            db.execute("CREATE TABLE thread_goals (thread_id)")
            db.execute("CREATE TABLE thread_goal_continuation_deferrals (thread_id)")
        with patch("core.lock_diagnostics.holder", return_value=None) as holder:
            with self.assertRaises(DesktopError):
                check_idle_receipt(self.tid, self.path)
            holder.return_value = "Codex Desktop"
            check_idle_receipt(self.tid, self.path)
            with closing(sqlite3.connect(self.index, isolation_level=None)) as db:
                db.execute("UPDATE threads SET daybreak_enabled=1")
                with self.assertRaises(DesktopError):
                    check_idle_receipt(self.tid, self.path)
                db.execute("UPDATE threads SET daybreak_enabled=NULL")
                check_idle_receipt(self.tid, self.path)
            with self.assertRaises(DesktopError):
                check_idle_receipt(self.tid, self.index)
            for filename, table in (("queue_1.sqlite", "queued_items"),
                                    ("goals_1.sqlite", "thread_goals"),
                                    ("goals_1.sqlite", "thread_goal_continuation_deferrals")):
                with closing(sqlite3.connect(self.index.parent / filename, isolation_level=None)) as db:
                    db.execute(f"INSERT INTO {table} VALUES (?)", (self.tid,))
                    with self.assertRaises(DesktopError):
                        check_idle_receipt(self.tid, self.path)
                    db.execute(f"DELETE FROM {table}")
        self.assertEqual(self.path.read_bytes(), b"historico original")

    async def test_restore_stops_for_new_queue_record(self):
        await self.assist()
        with closing(sqlite3.connect(self.index.parent / "queue_1.sqlite", isolation_level=None)) as db:
            db.execute("INSERT INTO queued_items VALUES (?)", (self.tid,))
        self.assertIn(ACTIVE, await self.press("Já arquivei · confirmar restauração"))
        self.restore.assert_not_awaited()

    async def test_restore_stops_if_archived_file_replaced(self):
        await self.assist()
        self.archived.write_bytes(b"substituido")
        self.assertIn(CHANGED, await self.press("Já arquivei · confirmar restauração"))
        self.restore.assert_not_awaited()

    async def test_restore_stops_if_account_changed(self):
        await self.assist()
        self.gate.desktop_accounts.return_value = (("new",), "new")
        self.assertIn(CHANGED, await self.press("Já arquivei · confirmar restauração"))
        self.restore.assert_not_awaited()

    async def test_expired_restore_cannot_mutate(self):
        await self.assist()
        with patch("core.conversation_release.time", monotonic=MagicMock(return_value=float("inf"))):
            self.assertIn("expirado", await self.press("Já arquivei · confirmar restauração"))
        self.restore.assert_not_awaited()

    async def test_post_restore_integrity_failure_never_offers_continuation(self):
        await self.assist()
        original = self.restore.side_effect

        def altered(tid):
            original(tid)
            self.path.write_bytes(b"historico alterado")

        self.restore.side_effect = altered
        text = await self.press("Já arquivei · confirmar restauração")
        self.assertIn("sem confirmação de integridade", text)
        self.assertEqual(self.data["panel"][2], [("list", None)])
        self.assertNotIn("target", self.data)

    async def test_long_running_turn_and_pending_receipt_hide_release_button(self):
        for state in ("active", "receipt", "older"):
            with self.subTest(state=state):
                if state == "active":
                    self.rpc.turn["status"] = "inProgress"
                elif state == "receipt":
                    self.rpc.turn["status"] = "completed"
                    receipt = self.service.outbox.reserve(self.tid, "tag")
                else:
                    self.service.outbox.finish(receipt)
                await show_history(self.update, self.ctx, self.tid, "previous" if state == "older" else None)
                self.assertNotIn("free_pc", [item[0] for item in self.data["panel"][2]])

    async def test_uncertain_restore_is_not_repeated(self):
        await self.assist()
        self.restore.side_effect = TimeoutError("private error")
        text = await self.press("Já arquivei · confirmar restauração")
        self.assertIn("sem confirmação", text)
        self.assertNotIn("private error", text)
        await dispatch(self.update, self.ctx)
        self.restore.assert_awaited_once_with(self.tid)
        self.assertNotIn("target", self.data)

    async def test_restore_transport_only_on_local_writable_proxy_once(self):
        for allow_input in (False, True):
            rpc = LocalRPC(None, allow_input=allow_input)
            rpc._request = AsyncMock(return_value={"thread": {"id": self.tid}})
            with self.assertRaises(DesktopError):
                await rpc.restore_archived("not-an-id")
            if allow_input:
                await rpc.restore_archived(self.tid)
                rpc._request.assert_awaited_once_with("thread/unarchive", {"threadId": self.tid})
            with self.assertRaises(DesktopError):
                await rpc.restore_archived(self.tid)
            self.assertEqual(rpc._request.await_count, int(allow_input))

    async def test_no_remote_archive_or_arbitrary_goal_operation(self):
        for rpc in (ConversationRPC(None), LocalRPC(None, allow_input=True)):
            for method in ("thread/archive", "thread/unarchive", "thread/goal/clear", "thread/goal/get"):
                with self.assertRaises(DesktopError):
                    await rpc.call(method, {"threadId": self.tid, "extra": True})
