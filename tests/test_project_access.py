"""Controles de projeto e revisão privada com perfis temporários."""
import asyncio
import sys
from core import project_process as process
import os
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch
import unittest

from bot.project_review import reviewer, decide
from core import security, project_access as access
from core.desktop_rpc import DesktopError
import test_conversation_accounts as fixture


class ProjectAccess(unittest.IsolatedAsyncioTestCase):
    channel = fixture.Accounts.channel
    prepare = fixture.Accounts.prepare

    async def asyncSetUp(self):
        await fixture.Accounts.asyncSetUp(self)
        self.view = await self.prepare()
        self.enterContext(patch.object(access, "INSTALLED", True))
        self.enterContext(patch.object(security, "policy", security.Policy(audit=security.Audit(self.root/"audit.db"))))
        self.path = self.root / "script.py"
        self.path.write_bytes(b"first\r\nsecond\r\n")
        self.edit = dict(op="replace", path="script.py", old="first", text="edited")

    def run_for(self, level, confirm=None):
        access.configure(self.gate, self.root, level)
        run = access.Execution(self.service, 42, self.service.route, self.view, confirm, 'client')
        self.service._executor.running = (NS(thread_id=self.view.thread_id, client_id='client'), None)
        self.addCleanup(setattr, self.service._executor, "running", None)
        run.rpc = self.b
        return run

    async def test_readonly_isolated_grant_and_revocation(self):
        self.assertEqual(access.mode(self.service), 0)
        run = self.run_for(1)
        nested = self.root/"other"
        nested.mkdir()
        self.assertEqual(access.configure(self.gate, nested), 0)
        self.assertIn("second", await run(dict(op="read", path="script.py")))
        with self.assertRaises(DesktopError):
            await run(self.edit)
        access.configure(self.gate, self.root, 0)
        with self.assertRaises(DesktopError):
            await run(dict(op="list"))

    async def test_paths_links_and_sensitive_data(self):
        run = self.run_for(2, AsyncMock(return_value=True))
        for name in ("../script.py", ".git/config", ".env", "script.py:ads", "C:\\a.py", "NUL.py",
                     "token.txt", "foo/../script.py", ".codex/agent.md", "script.py."):
            with self.assertRaises((DesktopError, OSError)):
                await run(dict(op="create", path=name, text="example"))
        os.link(self.path, self.root / "linked.py")
        with self.assertRaises(DesktopError):
            await run(self.edit)
        self.path.unlink()
        self.path.write_text('password = "not-a-real-password"')
        with self.assertRaises(DesktopError):
            await run(dict(op="read", path="script.py"))
        run.review.assert_not_awaited()

    async def test_change_during_review_never_overwrites(self):
        async def change(*args):
            self.path.write_text("parallel")
            return True
        run = self.run_for(2, change)
        with self.assertRaises(DesktopError):
            await run(self.edit)
        self.assertEqual(self.path.read_text(),"parallel")

    async def test_private_review_and_single_use(self):
        bot = AsyncMock()
        bot.id = 88
        bot.send_message.return_value.message_id = 543
        ctx = NS(bot=bot, bot_data={})
        run = self.run_for(2, reviewer(ctx,"Title"))
        progress = NS(waiting="")
        run.rpc.meter = NS(client=run.client_id, progress=progress)
        pending = asyncio.create_task(run(self.edit))
        await asyncio.sleep(0)
        if pending.done():
            await pending
        self.assertTrue(bot.send_message.await_args.kwargs["protect_content"])
        self.assertIn("− first\n+ edited", bot.send_message.await_args.kwargs["text"])
        self.assertEqual(progress.waiting, "Aguardando aprovação no privado")
        key = next(iter(ctx.bot_data["project_reviews"]))
        query = NS(message=NS(message_id=543,from_user=NS(id=88)), data=f"review:{key}:yes",answer=AsyncMock())
        update = NS(callback_query=query, effective_user=NS(id=7), effective_chat=NS(type="private", id=42))
        await decide(update,ctx)
        self.assertFalse(pending.done())
        update.effective_user.id = 42
        update.effective_chat.type = 'supergroup'
        await decide(update,ctx)
        self.assertFalse(ctx.bot_data["project_reviews"][key][3].done())
        update.effective_chat.type = 'private'
        entry = ctx.bot_data["project_reviews"][key]
        ctx.bot_data["project_reviews"][key] = (*entry[:2], 0, entry[3])
        await decide(update,ctx)
        self.assertFalse(entry[3].done())
        ctx.bot_data["project_reviews"][key] = entry
        await decide(update,ctx)
        await decide(update,ctx)
        self.assertIn("expirado",query.answer.await_args.args[0])
        await pending
        self.assertEqual(progress.waiting, "")
        self.assertEqual(self.path.read_bytes(), b"edited\r\nsecond\r\n")
        self.assertEqual(security.policy.audit.history()[0][1], "tool_write")

    async def test_paged_topic_review_and_replay(self):
        bot = AsyncMock()
        bot.id = 88
        msg = bot.send_message.return_value
        msg.message_id, msg.chat_id, msg.message_thread_id = 50, -400, 12
        msg.from_user, msg.is_topic_message = NS(id=88), True
        topic = NS(chat=-400, destination=12)
        ctx = NS(bot=bot, bot_data={})
        run = self.run_for(2, reviewer(ctx, "Title", topic))
        self.service.before_turn = AsyncMock()
        text = "novo\n"*1300
        work = asyncio.create_task(run(dict(self.edit, text=text)))
        self.addCleanup(work.cancel)
        await asyncio.sleep(0)
        options = bot.send_message.await_args.kwargs
        self.assertEqual((options["chat_id"], options["message_thread_id"]), (-400,12))
        self.assertTrue(options["protect_content"])
        query = NS(message=msg, answer=AsyncMock())
        update = NS(callback_query=query, effective_user=NS(id=42), effective_chat=NS(type="supergroup", id=-400))
        for page in range(16):
            key = next(iter(ctx.bot_data["project_reviews"]))
            if not page:
                query.data = f"review:{key}:yes"
                await decide(update, ctx)
                msg.message_thread_id = 99
                query.data = f"review:{key}:next"
                await decide(update, ctx)
                msg.message_thread_id = 12
                self.assertIn(key, ctx.bot_data["project_reviews"])
            self.assertEqual(self.path.read_bytes(), b"first\r\nsecond\r\n")
            query.data = f"review:{key}:{run.review_action}"
            await decide(update, ctx)
            await decide(update, ctx)
            self.assertIn("expirado",query.answer.await_args.args[0])
            if query.data.endswith(":yes"):
                break
            async with asyncio.timeout(2):
                while not ctx.bot_data["project_reviews"] and not work.done():
                    await asyncio.sleep(0)
        self.assertGreater(page, 1)
        await asyncio.wait_for(work, 2)
        self.assertTrue(self.path.read_text().startswith(text))
        self.assertGreaterEqual(self.service.before_turn.await_count, page+3)
        self.assertIn("gravada",msg.edit_text.await_args.args[0])

    async def test_limit_diagnosis_and_large_unique_edit(self):
        run = self.run_for(2, AsyncMock(return_value=True))
        for extra,code in ((dict(old="unknown"),"edit_missing"),(dict(old="s"),"edit_many"),
                           (dict(text="x"*16000),"edit_size")):
            with self.assertRaises(access.EditError) as error:
                await run(dict(self.edit, **extra))
            self.assertEqual(error.exception.code, code)
            self.assertIn(code, [r[1] for r in security.policy.audit.history()])
        run.review.assert_not_awaited()
        await run(dict(self.edit,text="x"*2807))
        self.assertEqual(self.path.read_text(),"x"*2807+"\nsecond\n")

    async def test_private_setting_and_security_override(self):
        from bot.project_review import destination
        from core.telegram_settings import set_private_reviews
        topic = NS(chat=-400,destination=12)
        run = self.run_for(2)
        self.assertEqual(destination(run,topic),(-400,12))
        set_private_reviews(self.gate,42,self.scope,True)
        self.assertEqual(destination(run,topic),(42,None))
        set_private_reviews(self.gate,42,self.scope,False)
        with patch.object(security.policy,"level",1):
            self.assertEqual(destination(run,topic),(42,None))
        self.assertEqual(destination(run,NS(destination=None)),(42,None))

    async def test_interruption_diagnostics_keep_unexpected_requests_blocked(self):
        from core.conversation_rpc import ConversationRPC
        from core.usage_rpc import UsageRPC, EventError
        for raw, stage in [(b"", "rpc_closed"), (b"bad", "rpc_invalid"),
                           (b'{"method":"request","id":1}', "rpc_request"),
                           (b'{"method":"turn/completed","params":{"threadId":"x","turn":{"id":"y","status":"completed"}}}', "rpc_turn")]:
            rpc = NS(process=NS(stdout=NS(readline=AsyncMock(return_value=raw))), bound="original")
            rpc._receive = lambda: UsageRPC._receive(rpc)
            with self.assertRaises(EventError) as caught:
                await ConversationRPC.completed(rpc, "original-turn")
            self.assertEqual(caught.exception.stage, stage)

    async def test_fresh_review_after_refusal_uses_current_file(self):
        denied = self.run_for(2, AsyncMock(return_value=False))
        with self.assertRaisesRegex(access.EditError, "recusada pelo usuário"):
            await denied(self.edit)
        self.assertEqual(self.path.read_text(), "first\nsecond\n")
        self.path.write_text("changed\nsecond\n")
        fresh = self.run_for(2, AsyncMock(return_value=True))
        with self.assertRaisesRegex(access.EditError, "não encontrado"):
            await fresh(self.edit)
        fresh.review.assert_not_awaited()
        self.assertIn("changed", await fresh(dict(op="read", path="script.py")))
        await fresh(dict(self.edit, old="changed"))
        fresh.review.assert_awaited_once()
        self.assertEqual(self.path.read_text(), "edited\nsecond\n")

    def test_tool_describes_capabilities_without_behavior_rules(self):
        import runpy
        import os
        for level in ("1", "2", "3"):
            with patch.dict(os.environ, TC_LEVEL=level):
                tool = runpy.run_path("core/project_mcp.py")["TOOL"]
            description = tool["description"]
            self.assertNotRegex(description.lower(), r"never|retry|continue|ask the user|must|do not")
            self.assertEqual("single-use approval" in description, level != "1")
            self.assertEqual("replace" in tool["inputSchema"]["properties"]["op"]["enum"], level != "1")
            if level != "1":
                self.assertIn("16000", description)
                self.assertIn("Checks and commits require single-use approval", description)

    async def test_denied_expired_and_no_free_command(self):
        run = self.run_for(2, AsyncMock(return_value=False))
        with self.assertRaises(DesktopError):
            await run(self.edit)
        run.review.return_value = True
        with self.assertRaises(KeyError):
            await run(dict(op="check",text="unknown"))
        await run(dict(op="create",path="new.py",text="answer = 42"))
        self.assertTrue((self.root/"new.py").is_file())
        run.deadline = 0
        with self.assertRaises(DesktopError):
            await run(self.edit)
        self.assertTrue(self.path.read_text().startswith("first"))

    async def test_local_approval_required(self):
        run = self.run_for(2)
        with patch.object(access, "confirm_at_pc", return_value=False) as pc, \
                patch("asyncio.create_subprocess_exec") as start:
            with self.assertRaises(DesktopError):
                await run(dict(op="check",text="git-check"))
            pc.assert_called_once()
            start.assert_not_called()

    async def test_change_of_account_or_request_after_approval(self):
        async def switch(run, preview):
            run.service.session = "changed"
            return True
        run = self.run_for(2, switch)
        with self.assertRaises(DesktopError):
            await run(self.edit)
        self.service.session = self.view.stamp[1]
        self.service.running[0].client_id = "changed"
        with self.assertRaises(DesktopError):
            await run(self.edit)
        self.assertEqual(self.path.read_bytes(), b"first\r\nsecond\r\n")

    async def test_rules_readable_but_never_writable(self):
        run = self.run_for(2, AsyncMock(return_value=True))
        (self.root / "AGENTS.md").write_text("local rules")
        self.assertEqual(await run(dict(op="read", path="AGENTS.md")), "local rules")
        with self.assertRaises(DesktopError):
            await run(dict(op="replace",path="AGENTS.md",old="rules",text="changed"))
        run.review.assert_not_awaited()

    async def test_grouped_review_one_write_and_no_partial_changes(self):
        request = dict(op="replace", path="script.py", edits=[
            dict(old="second", text="B"), dict(old="first", text="A")])
        run = self.run_for(3, AsyncMock(return_value=False))
        self.assertEqual(await run(dict(op="read", path="script.py", count=1)), "first\r\n")
        with self.assertRaises(access.EditError):
            await run(request)
        self.assertEqual(self.path.read_bytes(), b"first\r\nsecond\r\n")
        run = self.run_for(3, AsyncMock(return_value=True))
        for old in ("missing", "irst"):
            with self.assertRaises(access.EditError):
                await run(dict(request, edits=[dict(old=old, text="C"),request["edits"][1]]))
        run.review.assert_not_awaited()
        await run(request)
        run.review.assert_awaited_once()
        preview = run.review.await_args.args[1]
        self.assertIn("− first\n+ A", preview)
        self.assertIn("− second\n+ B", preview)
        self.assertEqual(self.path.read_bytes(), b"A\r\nB\r\n")

    async def test_remote_topic_command_once(self):
        bot = AsyncMock()
        bot.id = 88
        msg = bot.send_message.return_value
        msg.message_id, msg.chat_id, msg.message_thread_id = 50, -400, 12
        msg.from_user, msg.is_topic_message = NS(id=88), True
        ctx = NS(bot=bot, bot_data={})
        run = self.run_for(3, reviewer(ctx, "Title", NS(chat=-400, destination=12)))
        with patch.object(access, "confirm_at_pc", side_effect=AssertionError), patch("asyncio.create_subprocess_exec") as start:
            start.return_value = NS(returncode=0, wait=AsyncMock(return_value=0))
            task = asyncio.create_task(run(dict(op="check", text="git-check")))
            self.addCleanup(task.cancel)
            async with asyncio.timeout(10):
                while not ctx.bot_data.get("project_reviews"):
                    if task.done():
                        await task
                        self.fail("Sem revisão")
                    await asyncio.sleep(.02)
            key = next(iter(ctx.bot_data["project_reviews"]))
            options = bot.send_message.await_args.kwargs
            self.assertIn("diff --check", options["text"])
            self.assertTrue(options["protect_content"])
            query = NS(message=msg, data=f"review:{key}:yes", answer=AsyncMock())
            update = NS(callback_query=query, effective_user=NS(id=42), effective_chat=NS(type="supergroup", id=-400))
            msg.message_thread_id = 99
            await decide(update, ctx)
            self.assertIn(key, ctx.bot_data["project_reviews"])
            msg.message_thread_id = 12
            await decide(update, ctx)
            await decide(update, ctx)
            self.assertIn("expirado", query.answer.await_args.args[0])
            await task
            start.assert_awaited_once()
            self.assertIn("código 0", msg.edit_text.await_args.args[0])

    async def test_remote_refusal_change_expiry_and_restricted(self):
        review = AsyncMock(return_value=False)
        run = self.run_for(3, review)
        with patch("asyncio.create_subprocess_exec") as start, patch.object(access, "confirm_at_pc", return_value=False) as pc:
            with self.assertRaisesRegex(access.EditError, "recusado pelo usuário"):
                await run(dict(op="check", text="git-check"))
            async def change(run, preview):
                run.review_valid = lambda: True
                self.path.write_text("changed")
                return True
            review.side_effect = change
            with self.assertRaisesRegex(access.EditError, "alterado durante"):
                await run(dict(op="check", text="git-check"))
            review.side_effect = None
            review.return_value = True
            with self.assertRaises(DesktopError):
                await run(dict(op="check", text="git-check"))
            pc.assert_not_called()
            with patch.object(security, "policy", security.Policy(2, int(access.time.time())+300, security.policy.audit)):
                with self.assertRaises(DesktopError):
                    await run(dict(op="check", text="git-check"))
            pc.assert_called_once()
            start.assert_not_awaited()

    async def test_remote_build_commit_and_protection(self):
        calls = []
        async def approve(run, preview):
            calls.append(preview)
            run.review_valid = lambda: True
            return True

        run = self.run_for(3, approve)
        await run(self.edit)
        with patch.object(access, "confirm_at_pc", side_effect=AssertionError), patch("asyncio.create_subprocess_exec") as start:
            start.return_value = NS(returncode=0, wait=AsyncMock(return_value=0))
            await run(dict(op="check", text="python-build"))
            self.assertIn("compileall", calls[-1])
            with patch("subprocess.run",side_effect=[NS(returncode=0,stdout=b"first\nsecond\n"), NS(returncode=0)]):
                await run(dict(op="commit",text="fix: teste"))
            self.assertIn("commit --only", calls[-1])
            self.assertEqual(len(calls), 3)
            self.assertEqual(start.await_count, 2)
            self.assertFalse(run.files)
            with self.assertRaises(DesktopError):
                await run(dict(op="commit",text="fix: teste"))
            self.assertEqual(start.await_count, 2)

    async def test_remote_protected_private_and_revocation(self):
        from bot.project_review import destination
        async def revoke(run, preview):
            self.assertEqual(destination(run, NS(chat=-400, destination=12)), (42, None))
            run.review_valid = lambda: True
            access.configure(self.gate, self.root, 2)
            return True

        run = self.run_for(3, revoke)
        with patch.object(security, "policy", security.Policy(1, audit=security.policy.audit)), patch("asyncio.create_subprocess_exec") as start:
            with self.assertRaises(DesktopError):
                await run(dict(op="check", text="git-check"))
            start.assert_not_awaited()

    async def test_local_check_and_staged_conflict(self):
        run = self.run_for(2, AsyncMock(return_value=True))
        await run(self.edit)
        with patch.object(access, "confirm_at_pc", return_value=True), \
                patch("asyncio.create_subprocess_exec") as start:
            start.return_value = NS(returncode=0, wait=AsyncMock(return_value=0))
            result = await run(dict(op="check",text="git-check"))
            self.assertIn("código 0", result)
            self.assertEqual(start.await_args.args[-2:], ("diff", "--check"))
            self.assertNotIn("TC_KEY",start.await_args.kwargs["env"])
            with patch("subprocess.run",side_effect=[NS(returncode=0,stdout=b"first\nsecond\n"), NS(returncode=1)]):
                with self.assertRaises(DesktopError):
                    await run(dict(op="commit",text="fix: teste"))
            start.assert_awaited_once()

    async def test_protected_worker_and_sanitized_failure(self):
        run = self.run_for(3)
        run.review_message = AsyncMock()
        run.progress_valid = lambda: True
        self.assertEqual([process.budget(key)[0] for key in ("dotnet-build", "npm-test", "commit")],
                         [900, 1800, 60])
        async with asyncio.timeout(10) as deadline:
            run.turn_timeout = deadline
            end = deadline.when()
            result, report = await process.execute(run, [sys.executable, "-I", "-c",
                "print('x'*200000);print('error CS1234: Password=TEST_ONLY C:/private');raise SystemExit(4)"],
                access.clean_environment(), "dotnet-build")
            self.assertGreater(deadline.when(), end)
            self.assertLess(deadline.when(), end+10)
        self.assertEqual(result, 4)
        self.assertIn("CS1234", report)
        self.assertNotIn("TEST_ONLY", report)
        self.assertNotIn("private", report)
        self.assertIn("em execução", run.review_message.edit_text.await_args.args[0])

    async def test_timeout_stops_worker(self):
        run = self.run_for(3)
        run.review_message = None
        with patch.object(process, "budget", return_value=(1, "Testes")):
            with self.assertRaisesRegex(access.EditError, "Tempo de execução"):
                await asyncio.wait_for(process.execute(run, [sys.executable, "-I", "-c",
                    "import time;time.sleep(10)"], access.clean_environment(), "python-test"), 5)

    async def test_postgres_explicit_profile(self):
        run = self.run_for(3)
        with self.assertRaisesRegex(access.EditError, "perfil PostgreSQL"):
            await run(dict(op="check", text="dotnet-postgres"))
        access.configure(self.gate, self.root, 3, postgres=True)
        self.assertTrue(access.postgres_enabled(self.gate, self.root))
        access.configure(self.gate, self.root, 1)
        self.assertFalse(access.postgres_enabled(self.gate, self.root))

    async def test_renew_command_requires_new_approval(self):
        bot = AsyncMock()
        bot.id = 88
        msg = bot.send_message.return_value
        msg.message_id, msg.from_user = 45, NS(id=88)
        ctx = NS(bot=bot, bot_data={})
        run = self.run_for(3, reviewer(ctx, "Title"))
        query = NS(message=msg, answer=AsyncMock())
        update = NS(callback_query=query, effective_user=NS(id=42), effective_chat=NS(type="private", id=42))
        original = asyncio.wait
        async def expire_once(*args, **kwargs):
            if bot.send_message.await_count == 1:
                raise TimeoutError
            return await original(*args, **kwargs)
        with patch("asyncio.wait", side_effect=expire_once), patch("asyncio.create_subprocess_exec") as start:
            task = asyncio.create_task(run(dict(op="check", text="git-check")))
            self.addCleanup(task.cancel)
            async with asyncio.timeout(8):
                for action in ("renew", "no"):
                    while not ctx.bot_data.get("project_reviews"):
                        if task.done():
                            await task
                        await asyncio.sleep(.01)
                    key = next(iter(ctx.bot_data["project_reviews"]))
                    query.data = f"review:{key}:{action}"
                    await decide(update, ctx)
                    await decide(update, ctx)
                    self.assertIn("expirado", query.answer.await_args.args[0])
                with self.assertRaisesRegex(access.EditError, "recusado pelo usuário"):
                    await task
            self.assertEqual(bot.send_message.await_count, 2)
            start.assert_not_awaited()

    async def test_postgres_disposable_lifecycle(self):
        from core.project_worker import postgres_test
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def exercise(cmd, **kwargs):
                self.assertFalse((root/"init.pw").exists())
                self.assertIn("Host=127.0.0.1;", kwargs["env"]["SPOROS_TEST_POSTGRES"])
                self.assertEqual(cmd, ["dotnet.exe", "test"])
                raise ValueError("test failed")
            with patch("subprocess.run") as invoke, patch("subprocess.call", side_effect=exercise):
                with self.assertRaisesRegex(ValueError, "test failed"):
                    postgres_test(root, root, ["dotnet.exe", "test"])
                self.assertEqual(invoke.call_count, 3)
                self.assertIn("--auth=scram-sha-256", invoke.call_args_list[0].args[0])
                self.assertEqual(invoke.call_args.args[0][-1], "stop")

    async def test_periodic_check_before_result(self):
        run = self.run_for(3)
        run.review_message = None
        real_wait = asyncio.wait
        calls = []
        async def tick(*args, **kwargs):
            calls.append(True)
            if len(calls) == 1:
                return set(), set(args[0])
            return await real_wait(*args, **kwargs)
        with patch("asyncio.wait", side_effect=tick):
            code, _ = await process.execute(run, [sys.executable, "-I", "-c", "pass"],
                                            access.clean_environment(), "python-test")
        self.assertEqual(code, 0)
        self.assertGreaterEqual(len(calls), 2)
