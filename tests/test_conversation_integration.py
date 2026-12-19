"""Integração de ida e volta, sem credenciais ou conversas reais."""

import asyncio
import json
import os
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

from test_codex_queue_integration import CLI, offline_app, serve_model
from test_desktop_usage import Account
from config import Config
from core.access_key import AccessGate
from core.account_desktop import AccountDesktop
from core.conversation_routes import project_key
from core.conversation_lock import ConversationBusy, writer_in_use
from core.conversation_release import check_release, prepare_restore, restore_confirmed, still_locked
from core.conversation_rpc import ConversationRPC, check_handoff
from core.desktop_outbox import Outbox
from core.desktop_profiles import login
from core.desktop_rpc import LocalRPC, DesktopError
from core.usage_profiles import identify, scope_for, write_catalog
from core.usage_rpc import clean_environment, run_profile


@unittest.skipUnless(os.environ.get("TELECODEAI_CODEX_INTEGRATION") == "1", "requer Codex local e loopback")
class ConversationIntegration(unittest.IsolatedAsyncioTestCase):
    async def turn(self, client, tid, prompt):
        await client.call("turn/start", {"threadId": tid, "input": [{"type": "text", "text": prompt}]})
        event = await client.wait_for(method="turn/completed")
        self.assertEqual(event["params"]["threadId"], tid)
        self.assertEqual(event["params"]["turn"]["status"], "completed")

    async def release(self, client, tid):
        await client.call("thread/unsubscribe", {"threadId": tid})
        async with asyncio.timeout(12):
            while tid in (await client.call("thread/loaded/list", {}))["data"]:
                await asyncio.sleep(.15)

    def temporary_root(self):
        directory = tempfile.TemporaryDirectory()
        base = Path(directory.name)

        async def cleanup():
            # Os processos temporários podem reter o diretório por instantes no Windows.
            deadline = asyncio.get_running_loop().time() + 75
            while True:
                try:
                    directory.cleanup()
                    return
                except OSError as exc:
                    if (getattr(exc, "winerror", None) not in (32, 145)
                            or asyncio.get_running_loop().time() >= deadline):
                        raise
                    await asyncio.sleep(.5)

        self.addAsyncCleanup(cleanup)
        return base

    async def test_simultaneous_resume_has_one_writer_and_preserves_turns(self):
        """Disputa nativa antes da admissão de um executável. Não altera a lista de versões."""
        base = self.temporary_root()
        desktop = base / ".codex"
        desktop.mkdir()
        project = base / "project"
        project.mkdir()
        calls = []
        http, port = await serve_model(calls)
        await self.enterAsyncContext(http)
        (desktop / "config.toml").write_text(
            'model = "gpt-5.4"\nmodel_provider = "localtest"\nthread_unload_delay_secs=2\n'
            'approval_policy = "on-request"\nsandbox_mode = "read-only"\n'
            '[model_providers.localtest]\nname = "Test"\nwire_api = "responses"\n'
            f'base_url = "http://127.0.0.1:{port}/v1"\nrequest_max_retries=0\nstream_max_retries=0\n',
            encoding="utf-8")
        clients = [await self.enterAsyncContext(offline_app(
            desktop, executable=os.getenv("TELECODEAI_TEST_" + name, CLI)))
            for name in ("DESKTOP", "IDE", "CLI")]
        first = clients[0]
        tid = (await first.call("thread/start", {"cwd": str(project)}))["thread"]["id"]
        await self.turn(first, tid, "writer-original")
        params = {"threadId": tid, "excludeTurns": True}

        def locked():
            with patch.object(Path, "home", return_value=base):
                return writer_in_use(tid)

        self.assertTrue(locked())
        for client in clients[1:]:
            with self.assertRaisesRegex(RuntimeError, "already has an active writer"):
                await client.call("thread/resume", params)
        await self.release(first, tid)
        self.assertFalse(locked())
        results = await asyncio.gather(*(client.call("thread/resume", params) for client in clients),
                                       return_exceptions=True)
        winners = []
        for client, result in zip(clients, results):
            if isinstance(result, RuntimeError):
                self.assertIn("already has an active writer", str(result))
            else:
                self.assertIsInstance(result, dict)
                self.assertEqual(result["thread"]["id"], tid)
                winners.append(client)
        self.assertEqual(len(winners), 1)
        self.assertTrue(locked())
        self.assertEqual(len(calls), 1)
        winner = winners[0]
        await self.turn(winner, tid, "writer-winner")
        await self.release(winner, tid)
        self.assertFalse(locked())
        next_client = next(client for client in clients if client is not winner)
        self.assertEqual((await next_client.call("thread/resume", params))["thread"]["id"], tid)
        await self.turn(next_client, tid, "writer-after")
        self.assertEqual(len(calls), 3)
        for value in (b"writer-original", b"sintetico-1", b"writer-winner", b"sintetico-2", b"writer-after"):
            self.assertEqual(calls[-1].count(value), 1)
        self.assertEqual(len(list(desktop.rglob(f"rollout-*-{tid}.jsonl"))), 1)

    async def test_managed_cli_switches_authorized_profiles_and_keeps_receipts(self):
        from core import managed_cli
        from core.conversation_lock import _validated_build

        if await asyncio.to_thread(_validated_build, CLI) != managed_cli.VERSION:
            self.skipTest("A integração exige a versão da CLI validada para exec resume --remote.")
        base = self.temporary_root()
        desktop, project = base / ".codex", base / "project"
        project.mkdir()
        profiles = {"1" * 32: Account("B"), "2" * 32: Account("A")}
        paths = {key: base / key for key in profiles}
        calls, drivers = [], []
        http, port = await serve_model(calls)
        await self.enterAsyncContext(http)
        for home in [desktop, *paths.values()]:
            home.mkdir()
            (home / "config.toml").write_text(
                'model="gpt-5.4"\nmodel_provider="localtest"\nthread_unload_delay_secs=1\n'
                'approval_policy="on-request"\nsandbox_mode="read-only"\n'
                'cli_auth_credentials_store="file"\n[model_providers.localtest]\n'
                f'name="Test"\nwire_api="responses"\nbase_url="http://127.0.0.1:{port}/v1"\n'
                'request_max_retries=0\nstream_max_retries=0\n', encoding="utf-8")
        pc = await self.enterAsyncContext(offline_app(desktop))
        tid = (await pc.call("thread/start", {"cwd": str(project)}))["thread"]["id"]
        await self.turn(pc, tid, "original-managed")
        await self.release(pc, tid)
        original, = desktop.rglob("rollout-*.jsonl")
        inode = original.stat().st_ino

        self.enterContext(patch.object(Config, "TELEGRAM_BOT_TOKEN", "111:test"))
        self.enterContext(patch.object(Path, "home", return_value=base))
        self.enterContext(patch("core.usage_profiles.usage_root", return_value=base))
        self.enterContext(patch("core.conversation_rpc.PROVIDER", "localtest"))
        self.enterContext(patch("core.conversation_rpc.profile_path", side_effect=paths.__getitem__))

        @asynccontextmanager
        async def identity(key):
            yield profiles[key]

        class OfflineSession(ConversationRPC):
            async def call(self, method, params):
                if method.startswith("account"):
                    return await profiles[self.home.name].call(method, params)
                return await super().call(method, params)

            async def start_turn(self, tid, client_id, text):
                drivers.append((self.home, self.cli, client_id))
                return await super().start_turn(tid, client_id, text)

        self.enterContext(patch("core.account_desktop.profile_connection", identity))
        self.enterContext(patch("core.conversation_rpc.ConversationRPC", OfflineSession))
        self.enterContext(patch("core.usage_rpc.process_options", side_effect=lambda home: (
            [str(CLI), "app-server", "--stdio"], dict(clean_environment(), CODEX_HOME=str(home)))))
        gate = AccessGate(base / "pair.json")
        gate.pair(42, desktop_identity="owner")
        entries = {}
        for key, account in profiles.items():
            account.data["ordinaryUsageAllowed"] = True
            user = await login(account)
            entries[identify(gate, 42, user)] = dict(profile=key, label=user.label,
                kind=user.workspace_type, projects=[project_key(project)])
        write_catalog(gate, 42, scope_for(gate, 42), entries)
        service = AccountDesktop(project, True, gate=gate, outbox=Outbox(base / "test.sqlite"))
        self.addAsyncCleanup(service.stop_worker)
        routes = {row.kind: row for row in service.routes(42)}
        for n, kind in enumerate(("business", "personal", "business"), 1):
            route = routes[kind]
            await service.choose(42, route)
            view, *_ = await service.history(42, tid)
            cid = await service.send(42, view, f"managed-message-{n}")
            if service.running:
                await asyncio.wait_for(service.running[1], timeout=45)
            folder, driver, sent = drivers[-1]
            self.assertEqual((folder, sent), (paths[route.profile_id], cid))
            self.assertTrue(driver.claimed)
            self.assertTrue(driver.released)
            self.assertEqual(driver.process.returncode, 0)
            self.assertFalse(writer_in_use(tid))
            self.assertEqual(await service.status(42, tid, cid), ("completed", f"sintetico-{n+1}"))
            self.assertFalse(service.outbox.busy())
            self.assertEqual(original.stat().st_ino, inode)
            self.assertEqual(list(base.rglob("rollout-*.jsonl")), [original])
        self.assertEqual(len(calls), 4)
        self.assertEqual(len(drivers), 3)
        for value in (b"original-managed", b"managed-message-1", b"managed-message-2",
                      b"managed-message-3", b"sintetico-1", b"sintetico-2", b"sintetico-3"):
            self.assertEqual(calls[-1].count(value), 1)

    async def test_desktop_to_selected_profile_and_back(self):
        base = self.temporary_root()
        desktop = base / ".codex"
        desktop.mkdir()
        worker = base / "worker"
        worker.mkdir()
        project = base / "project"
        project.mkdir()
        calls = []
        received, respond = asyncio.Event(), asyncio.Event()

        interrupted = asyncio.Event()
        unblock = asyncio.Event()

        async def pause(body):
            if b"pedido-interrompido" in body and not interrupted.is_set():
                interrupted.set()
                await asyncio.wait_for(unblock.wait(), timeout=30)
            if b"telegram-test" in body and b"ide-test" not in body:
                received.set()
                await asyncio.wait_for(respond.wait(), timeout=30)

        def reply(n, message):
            if n == 9:
                return dict(type="function_call", namespace="mcp__telecode", name="project",
                            arguments=json.dumps(dict(op="replace", path="local.py", old="old", text="new")),
                            call_id="call_9", id="fc_9")
            return message

        http, port = await serve_model(calls, pause=pause, reply=reply)
        await self.enterAsyncContext(http)
        for home in (desktop, worker):
            (home / "config.toml").write_text(
                'model = "gpt-5.4"\nmodel_provider = "localtest"\nthread_unload_delay_secs=2\n'
                'approval_policy = "on-request"\nsandbox_mode = "read-only"\n'
                '[model_providers.localtest]\nname = "Test"\nwire_api = "responses"\n'
                f'base_url = "http://127.0.0.1:{port}/v1"\nrequest_max_retries=0\nstream_max_retries=0\n',
                encoding="utf-8")
        original = (desktop / "config.toml").read_bytes()

        first = await self.enterAsyncContext(offline_app(
            desktop, executable=os.getenv("TELECODEAI_TEST_DESKTOP", CLI)))
        ide = await self.enterAsyncContext(offline_app(
            desktop, executable=os.getenv("TELECODEAI_TEST_IDE", CLI)))
        cli = await self.enterAsyncContext(offline_app(
            desktop, executable=os.getenv("TELECODEAI_TEST_CLI", CLI)))
        tid = (await first.call("thread/start", {"cwd": str(project)}))["thread"]["id"]
        await self.turn(first, tid, "original-test")
        others = []
        for client, label in ((first, "other-pc"), (ide, "other-ide")):
            other = (await client.call("thread/start", {"cwd": str(project)}))["thread"]["id"]
            await self.turn(client, other, label)
            others.append((client, other))

        self.enterContext(patch.object(Config, "TELEGRAM_BOT_TOKEN", "111:test"))
        self.enterContext(patch("core.usage_profiles.usage_root", return_value=base))
        self.enterContext(patch("core.conversation_rpc.PROVIDER", "localtest"))
        self.enterContext(patch.object(Path, "home", return_value=base))
        account = Account("B")
        account.data["ordinaryUsageAllowed"] = True
        gate = AccessGate(base / "pair.json")
        gate.pair(42, desktop_identity="owner")
        gate.register_account(42, (await login(cli)).fingerprint, "owner")
        tag = identify(gate, 42, await login(account))
        key = "a" * 32
        write_catalog(gate, 42, scope_for(gate, 42), {
            tag: {"profile": key, "label": "exe***lo@example.test", "kind": "business",
                  "projects": [project_key(project)]},
        })

        def options(home):
            self.assertEqual(home, worker)
            return [str(CLI), "app-server", "--stdio"], dict(clean_environment(), CODEX_HOME=str(home))

        class OfflineSession(ConversationRPC):
            async def call(self, method, params):
                if method.startswith("account"):
                    return await account.call(method, params)
                return await super().call(method, params)

        @asynccontextmanager
        async def channel(profile_id):
            self.assertEqual(profile_id, key)
            async with run_profile(worker, OfflineSession, conversation=True) as rpc:
                yield rpc

        self.enterContext(patch("core.usage_rpc.process_options", options))
        self.enterContext(patch("core.account_desktop.profile_connection", channel))
        guard = AsyncMock(wraps=check_handoff)
        service = AccountDesktop(project, True, gate=gate, outbox=Outbox(base / "test.sqlite"),
                                 worker=channel, handoff=guard)
        self.addAsyncCleanup(service.stop_worker)
        await service.choose(42, service.routes(42)[0])
        view, _, body, _ = await service.history(42, tid)
        # O Desktop está em outro assunto, mas o ID anterior ainda está carregado.
        self.assertEqual(view.availability, "busy")
        self.assertIsNone(view.method)
        self.assertIn("original-test", body)
        self.assertTrue(view.writer_locked)
        before = await check_release(service, 42, view)
        self.assertTrue(before.locked)
        self.assertTrue(still_locked(before))
        await self.release(first, tid)
        self.assertFalse(still_locked(before))
        after = await check_release(service, 42, view, before)
        self.assertFalse(after.locked)
        self.assertEqual(before.digest, after.digest)
        view, *_ = await service.history(42, tid)
        self.assertEqual(view.availability, "available")
        self.assertEqual(view.method, "turn/start")
        self.assertFalse((worker / "thread-writer-locks").exists())
        # Outra janela assume a conversa entre o indicador verde e o envio.
        await first.call("thread/resume", {"threadId": tid, "excludeTurns": True})
        with self.assertRaises(ConversationBusy):
            await service.send(42, view, "blocked-test")
        self.assertFalse(service.outbox.busy())
        self.assertEqual(len(calls), 3)
        self.assertFalse((worker / "thread-writer-locks").exists())

        # Só o próprio Desktop arquiva. A restauração passa pelo perfil nativo,
        # que tem o mesmo armazenamento do Desktop e outra conexão.
        @asynccontextmanager
        async def local(*, allow_input):
            native = LocalRPC(None, allow_input=allow_input)
            native._request = cli.call
            yield native

        service.connector = local
        busy, *_ = await service.history(42, tid)
        check = await check_release(service, 42, busy)
        request = await prepare_restore(service, 42, check)
        await first.call("thread/archive", {"threadId": tid})
        self.assertFalse(check.path.exists())
        restored = await restore_confirmed(service, 42, request)
        self.assertFalse(restored.locked)
        self.assertEqual(check.digest, restored.digest)
        self.assertEqual(check.file_id, restored.file_id)
        self.assertTrue(check.path.exists())
        for client, other in others:
            self.assertIn(other, (await client.call("thread/loaded/list", {}))["data"])
        view, *_ = await service.history(42, tid)
        self.assertEqual(view.availability, "available")
        client_id = await service.send(42, view, "telegram-test")
        await asyncio.wait_for(received.wait(), timeout=10)
        try:
            self.assertTrue((worker / "thread-writer-locks").samefile(desktop / "thread-writer-locks"))
            for client, other in others:
                self.assertIn(other, (await client.call("thread/loaded/list", {}))["data"])
            for client in (first, ide, cli):
                with self.assertRaisesRegex(RuntimeError, "already has an active writer"):
                    await client.call("thread/resume", {"threadId": tid, "excludeTurns": True})
            self.assertEqual(await service.status(42, tid, client_id), ("running", ""))
        finally:
            respond.set()
        if service.running:
            await asyncio.wait_for(service.running[1], timeout=35)
        self.assertGreaterEqual(guard.await_count, 3)
        self.assertEqual(service._executor.meter.total, [130,120,80,10,2])
        self.assertEqual(await service.status(42, tid, client_id), ("completed", "sintetico-4"))
        self.assertFalse(service.outbox.busy())
        self.assertEqual(len(calls), 4)
        for value in (b"original-test", b"sintetico-1", b"telegram-test"):
            self.assertIn(value, calls[-1])
        self.assertEqual((desktop / "config.toml").read_bytes(), original)
        self.assertEqual(len(list(desktop.rglob(f"rollout-*-{tid}.jsonl"))), 1)
        self.assertFalse(list(worker.rglob("rollout-*.jsonl")))

        for client, prompt in ((ide, "ide-test"), (first, "desktop-test")):
            resumed = await client.call("thread/resume", {"threadId": tid, "excludeTurns": True})
            self.assertEqual(resumed["thread"]["id"], tid)
            await self.turn(client, tid, prompt)
            for value in (b"original-test", b"sintetico-1", b"telegram-test", b"sintetico-4", b"ide-test"):
                self.assertIn(value, calls[-1])
            if client is ide:
                await self.release(ide, tid)
        self.assertIn(b"sintetico-5", calls[-1])
        self.assertIn(b"desktop-test", calls[-1])
        self.assertEqual(len(calls), 6)
        for body in calls[3:]:
            for unrelated in (b"blocked-test", b"other-pc", b"other-ide"):
                self.assertNotIn(unrelated, body)
        turns = await first.call("thread/turns/list", {"threadId": tid, "itemsView": "full", "limit": 5})
        self.assertEqual(len(turns["data"]), 4)
        from bot.topic_recovery import chain
        index = await chain(first, tid, "notLoaded")
        self.assertEqual(len(index), 4)
        self.assertEqual(index, await chain(first, tid, "full"))
        self.assertEqual(json.dumps(turns).count(client_id), 1)
        # Os quatro processos tentam adquirir uma conversa recém-liberada.
        await self.release(first, tid)
        async with channel(key) as candidate:
            thread = (await candidate.call("thread/read", {"threadId": tid, "includeTurns": False}))["thread"]
            results = await asyncio.gather(
                candidate.resume(thread, project),
                *(client.call("thread/resume", {"threadId": tid, "excludeTurns": True})
                  for client in (first, ide, cli)), return_exceptions=True)
            self.assertEqual(sum(not isinstance(r, BaseException) for r in results), 1)
            for result in results:
                if isinstance(result, BaseException) and not isinstance(result, ConversationBusy):
                    self.assertIn("already has an active writer", str(result))
        self.assertFalse(service.outbox.busy())
        self.assertEqual(len(calls), 6)

        # Um tópico cria só a sessão nativa. O primeiro envio passa pelo perfil
        # isolado, com as mesmas garantias de exclusão, identidade e recibo.
        fresh = service.topic_session(None)
        await fresh.choose(42, service.route)
        reserved = []
        new_id = await fresh.create_topic(42, "Novo tópico", reserved.append, AsyncMock())
        self.assertEqual(reserved, [new_id])
        self.assertEqual(len(calls), 6)
        async with asyncio.timeout(15):
            while new_id in (await cli.call("thread/loaded/list", {}))["data"]:
                await asyncio.sleep(.1)
        empty, name, body, _ = await fresh.history(42, new_id)
        self.assertEqual(name, "Novo tópico")
        self.assertEqual(empty.turn_id, "")
        self.assertEqual(empty.method, "turn/start")
        self.assertIn("primeira mensagem", body)
        from core.telegram_settings import reserve_exclusive, rename
        from core.usage_profiles import list_accounts
        for value in (None, new_id):
            reserve_exclusive(gate, 42, fresh.route, value)
        scope = scope_for(gate, 42)
        rename(gate, 42, scope, next(a for a in list_accounts(gate, 42, scope) if a.tag == tag), "Trabalho")
        fresh.route = fresh.routes(42)[0]
        empty = await fresh.rename_exclusive(42, new_id)
        self.assertEqual(len(calls), 6)
        cid = await fresh.send(42, empty, "primeiro-turno")
        if fresh.running:
            await asyncio.wait_for(fresh.running[1], timeout=35)
        self.assertEqual(await fresh.status(42, new_id, cid), ("completed", "sintetico-7"))
        self.assertEqual(len(calls), 7)
        view, name, body, _ = await service.history(42, new_id)
        self.assertEqual(name, "Trabalho")
        self.assertIn("primeiro-turno", body)
        self.assertNotEqual(view.turn_id, "")
        # Uma recuperação só lê o histórico já existente e nunca consulta o modelo.
        from bot.selection import snapshot
        from bot.topic_recovery import head, verify
        scope = scope_for(gate, 42)
        async with service._connection(42) as (rpc, identity):
            _, metadata, marker = await head(service, rpc, identity, new_id)
        self.assertIsNone(metadata.method)
        recovered, label = await verify(service, 42, scope, snapshot(service, 42, scope, metadata), marker)
        self.assertEqual((recovered.thread_id, recovered.turn_id, label), (new_id, view.turn_id, name))
        self.assertEqual(len(calls), 7)

        # A base herdada fica exclusivamente no perfil nativo. O ID do ramo não pode mudar.
        branch = (await first.call("thread/fork", {"threadId": new_id, "excludeTurns": True}))["thread"]["id"]
        await self.turn(first, branch, "ramo-test")
        await self.release(first, branch)

        @asynccontextmanager
        async def active(*, allow_input):
            self.assertFalse(allow_input)
            yield account

        def native_options(home, *, native=False):
            self.assertIn(home, (worker, desktop))
            return [str(CLI), "app-server", "--stdio"], dict(clean_environment(), CODEX_HOME=str(home))

        self.enterContext(patch("core.usage_rpc.process_options", native_options))
        self.enterContext(patch("core.conversation_rpc.ConversationRPC", OfflineSession))
        from bot.topic_recovery import digest
        native = service.topic_session(AsyncMock())
        native.connector = active
        mode = dict(session=(await login(account)).session, fork=digest(new_id))
        native.configure_topic(dict(saved=dict(thread_id=branch), desktop_mode=mode))
        await native.choose(42, service.route)
        current, *_ = await native.history(42, branch)
        self.assertEqual(current.method, "turn/start")
        self.assertTrue(current.native_revision)
        with patch("core.account_desktop.writer_in_use", return_value=True), self.assertRaises(ConversationBusy):
            await native.send(42, current, "integrated-blocked")
        self.assertFalse(native.outbox.busy())
        with patch.dict(mode, session="stale"), self.assertRaises(DesktopError):
            await native.history(42, branch)
        async with native._connection(42) as (rpc, _):
            await native._read(rpc, branch)
            source, path, _ = rpc.sources[0]
            self.assertEqual(source, path)
            self.assertEqual(source.stat().st_nlink, 1)
            with self.assertRaises(PermissionError):
                with path.open("ab"):
                    pass
        with patch.object(account, "space", "A"), self.assertRaises(DesktopError):
            await native.history(42, branch)
        self.assertEqual(len(calls), 8)
        from core import security, project_access
        self.enterContext(patch.object(project_access, "INSTALLED", True))
        self.enterContext(patch.object(security, "policy", security.Policy(audit=security.Audit(base/"events.db"))))
        project_access.configure(gate, project, 2)
        sample = project / "local.py"
        sample.write_bytes(b"old")
        review = AsyncMock(return_value=True)
        with self.assertRaisesRegex(DesktopError, "Permissões do projeto alteradas"):
            await native.send(42, current, "stale-access", review=review)
        self.assertFalse(native.outbox.busy())
        current, *_ = await native.history(42, branch)
        self.assertEqual(current.desktop_access, 2)
        cid = await native.send(42, current, "retomada-test", review=review)
        if native.running:
            await asyncio.wait_for(native.running[1], timeout=45)
        self.assertEqual((await native.status(42, branch, cid))[0], "completed")
        for original_text in (b"primeiro-turno", b"ramo-test", b"retomada-test"):
            self.assertIn(original_text, calls[-1])
        self.assertEqual(len(calls), 10)
        review.assert_awaited_once()
        self.assertEqual(sample.read_bytes(), b"new")
        self.assertEqual(security.policy.audit.history()[0][1], "tool_write")

        # O perfil vinculado não depende da identidade ativa no proxy.
        from core.conversation_rpc import conversation_connection
        native.worker = conversation_connection
        native.configure_topic(dict(native_topic=dict(tid=branch, fork=digest(new_id))))
        self.enterContext(patch("core.conversation_rpc.profile_path", return_value=worker))
        native.connector = AsyncMock(side_effect=AssertionError("proxy não autorizado"))
        current, *_ = await native.history(42, branch)
        self.assertEqual(current.method, "turn/start")
        async with native._connection(42) as (rpc, account_stamp):
            await native._read(rpc, branch)
            source, link, _ = rpc.sources[0]
            self.assertTrue(link.samefile(source))
            with self.assertRaises(PermissionError):
                with link.open("ab"):
                    pass
        self.assertFalse(link.exists())
        self.assertTrue(source.exists())
        project_access.configure(gate, project, 0)
        cid = await native.send(42, current, "isolado-test")
        if native.running:
            await asyncio.wait_for(native.running[1], timeout=45)
        self.assertEqual((await native.status(42, branch, cid))[0], "completed")
        for original_text in (b"primeiro-turno", b"ramo-test", b"retomada-test", b"isolado-test"):
            self.assertIn(original_text, calls[-1])
        self.assertFalse(link.exists())
        self.assertEqual((desktop / "config.toml").read_bytes(), original)

        # Uma interrupção real no perfil descartável não pode duplicar o pedido.
        await first.call("thread/resume", {"threadId": branch, "excludeTurns": True})
        receipt = native.outbox.reserve(branch, native.route.tag)
        started = await first.call("turn/start", {"threadId": branch, "clientUserMessageId": receipt.client_id,
                                   "input": [{"type": "text", "text": "pedido-interrompido"}]})
        try:
            await asyncio.wait_for(interrupted.wait(), 20)
            await first.call("turn/interrupt", {"threadId": branch, "turnId": started["turn"]["id"]})
        finally:
            unblock.set()
        await self.release(first, branch)
        self.assertEqual((await native.status(42, branch, receipt.client_id))[0], "uncertain")
        view, *_ = await native.history(42, branch)
        proof = await native.review_receipt(42, view, receipt)
        await native.review_receipt(42, view, receipt, confirm=proof)
        view, *_ = await native.history(42, branch)
        self.assertEqual(view.status, ("notLoaded", "interrupted"))
        self.assertEqual(view.method, "turn/start")
        cid = await native.send(42, view, "continuar-teste")
        if native.running:
            await asyncio.wait_for(native.running[1], timeout=45)
        self.assertEqual((await native.status(42, branch, cid))[0], "completed")
        for value in (b"primeiro-turno", b"isolado-test", b"pedido-interrompido", b"continuar-teste"):
            self.assertEqual(calls[-1].count(value), 1)
