"""Controles de projeto e revisão privada com perfis temporários."""
import asyncio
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

    async def test_local_check_and_staged_conflict(self):
        run = self.run_for(2, AsyncMock(return_value=True))
        await run(self.edit)
        with patch.object(access, "confirm_at_pc", return_value=True), \
                patch("asyncio.create_subprocess_exec") as start:
            start.return_value = NS(returncode=0, wait=AsyncMock(return_value=0))
            result = await run(dict(op="check",text="git-check"))
            self.assertIn("código 0", result)
            self.assertEqual(start.await_args.args[1:], ("diff", "--check"))
            self.assertNotIn("TC_KEY",start.await_args.kwargs["env"])
            with patch("subprocess.run",side_effect=[NS(returncode=0,stdout=b"first\nsecond\n"), NS(returncode=1)]):
                with self.assertRaises(DesktopError):
                    await run(dict(op="commit",text="fix: teste"))
            start.assert_awaited_once()
