"""Prova local de processos curtos da CLI. Sem login nem conversas reais."""
import asyncio
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from core.conversation_lock import _conflicts, _validated_build
from core.cycle_rpc import restrict
from core.desktop_rpc import canonical_id, windows_server
from core.usage_rpc import UsageRPC, clean_environment
from test_codex_queue_integration import serve_model


@unittest.skipUnless(os.name == "nt" and os.getenv("TELECODEAI_CODEX_INTEGRATION") == "1",
                     "requer CLI do Windows e modelo em loopback")
class ManagedCLI(unittest.IsolatedAsyncioTestCase):
    async def test_three_processes_one_history(self):
        import _winapi

        exe = windows_server()
        self.assertTrue(await asyncio.to_thread(_validated_build, exe))
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        first, second, index, project = [root / name for name in ("a", "b", "db", "project")]
        for folder in (first, second, index, project):
            folder.mkdir()
        locks = first / "thread-writer-locks"
        locks.mkdir()
        link = second / locks.name
        _winapi.CreateJunction(str(locks), str(link))
        self.addCleanup(link.rmdir)
        self.assertTrue(link.samefile(locks))
        calls = []
        entered, release = asyncio.Event(), asyncio.Event()

        async def pause(body):
            if len(calls) == 2:
                entered.set()
                await asyncio.wait_for(release.wait(), 45)

        http, port = await serve_model(calls, pause=pause)
        await self.enterAsyncContext(http)
        for home in (first, second):
            (home / "config.toml").write_text(
                'model="gpt-5.4"\nmodel_provider="localtest"\n'
                'cli_auth_credentials_store="file"\n'
                'approval_policy="on-request"\nsandbox_mode="read-only"\n'
                '[model_providers.localtest]\nname="Test"\nwire_api="responses"\n'
                f'base_url="http://127.0.0.1:{port}/v1"\nrequest_max_retries=0\nstream_max_retries=0\n',
                encoding="utf-8")

        async def run(home, text, tid=None, *, conflict=False):
            env = clean_environment()
            env.update(CODEX_HOME=str(home), CODEX_SQLITE_HOME=str(index))
            cmd = [str(exe), "exec"]
            restrict(cmd)
            if tid:
                cmd.append("resume")
            cmd.extend(["--skip-git-repo-check", "--json"])
            if tid:
                cmd.append(tid)
            cmd.append("-")
            proc = await asyncio.create_subprocess_exec(
                *cmd, env=env, cwd=project, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                out, err = await asyncio.wait_for(proc.communicate(text.encode()), 35)
            finally:
                if proc.returncode is None:
                    proc.terminate()
                    await proc.wait()
            events = [json.loads(line) for line in out.splitlines()]
            if conflict:
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn(b"active writer", out + err)
                return
            self.assertEqual(proc.returncode, 0)
            self.assertEqual([e["type"] for e in events if e["type"].startswith("turn.")],
                             ["turn.started", "turn.completed"])
            actual = events[0]["thread_id"]
            self.assertTrue(canonical_id(actual))
            self.assertEqual(actual, tid or actual)
            path = locks / f"{actual}.lock"
            self.assertFalse(path.exists() and _conflicts(path))
            return actual

        tid = await run(first, "alpha-managed")
        original, = root.rglob("rollout-*.jsonl")
        identity = original.stat().st_ino
        pending = asyncio.create_task(run(second, "beta-managed", tid))
        try:
            ready = asyncio.create_task(entered.wait())
            try:
                done, _ = await asyncio.wait([ready, pending], timeout=25, return_when=asyncio.FIRST_COMPLETED)
                self.assertIn(ready, done)
            finally:
                ready.cancel()
                await asyncio.gather(ready, return_exceptions=True)
            self.assertTrue(_conflicts(locks / f"{tid}.lock"))
            await run(first, "conflict-managed", tid, conflict=True)
        finally:
            release.set()
            await pending
        await run(first, "gamma-managed", tid)
        self.assertEqual(list(root.rglob("rollout-*.jsonl")), [original])
        self.assertEqual(original.stat().st_ino, identity)
        self.assertEqual(len(calls), 3)
        self.assertFalse(any(project.iterdir()))
        self.assertNotIn(b"conflict-managed", calls[-1])
        for part in (b"alpha-managed", b"sintetico-1", b"beta-managed", b"sintetico-2", b"gamma-managed"):
            self.assertEqual(calls[-1].count(part), 1)

        # Consultar o índice pelo outro perfil sem retomar nem reservar a conversa.
        cmd = [str(exe), "app-server", "--stdio"]
        restrict(cmd)
        env = clean_environment()
        env.update(CODEX_HOME=str(second), CODEX_SQLITE_HOME=str(index))
        proc = await asyncio.create_subprocess_exec(
            *cmd, env=env, cwd=project, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            rpc = UsageRPC(proc)
            async with asyncio.timeout(30):
                await rpc.start(second)
                result = await rpc._request("thread/read", dict(threadId=tid, includeTurns=False))
                page = await rpc._request("thread/turns/list", dict(threadId=tid, itemsView="full", limit=10))
        finally:
            proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), 10)
            except TimeoutError:
                proc.terminate()
                await proc.wait()
                raise
        thread = result["thread"]
        self.assertEqual((thread["id"], thread["sessionId"]), (tid, tid))
        self.assertTrue(original.samefile(thread["path"]))
        self.assertTrue(project.samefile(thread["cwd"]))
        self.assertEqual(thread["status"]["type"], "notLoaded")
        self.assertFalse(thread.get("forkedFromId"))
        self.assertFalse(page.get("nextCursor"))
        turns = page["data"][::-1]
        self.assertEqual(len(turns), 3)
        self.assertEqual(len({t["id"] for t in turns}), 3)
        for n, (turn, label) in enumerate(zip(turns, ("alpha", "beta", "gamma"), strict=True), 1):
            self.assertEqual(turn["status"], "completed")
            question, answer = turn["items"]
            self.assertEqual(question["type"], "userMessage")
            self.assertEqual([c["text"] for c in question["content"]], [f"{label}-managed"])
            self.assertEqual(answer["type"], "agentMessage")
            self.assertEqual(answer["text"], f"sintetico-{n}")
