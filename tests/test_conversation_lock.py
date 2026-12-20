"""Provas de exclusão no Windows sem ler credenciais ou conversas do PC."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from core.conversation_lock import ConversationBusy, check_clients, check_writer, writer_in_use
from core.conversation_rpc import ConversationRPC, check_handoff, history_stamp
from core.desktop_rpc import DesktopError


@unittest.skipUnless(os.name == "nt", "travas de arquivo do Windows")
class WindowsLocks(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.base))
        self.desktop = self.base / ".codex"
        self.worker = self.base / "profile"
        self.root = self.desktop / "thread-writer-locks"
        self.link = self.worker / "thread-writer-locks"
        self.desktop.mkdir()
        self.worker.mkdir()
        self.tid = str(uuid4())

    def test_indicator_does_not_create_any_lock_or_profile_link(self):
        with self.assertRaises(DesktopError):
            writer_in_use(self.tid)
        self.assertFalse(self.root.exists())
        self.root.mkdir()
        self.assertFalse(writer_in_use(self.tid))
        self.assertFalse(list(self.root.iterdir()))
        path = self.root / f"{self.tid}.lock"
        path.touch()
        self.assertFalse(writer_in_use(self.tid))
        with patch("core.conversation_lock._conflicts", side_effect=PermissionError()):
            with self.assertRaises(DesktopError):
                writer_in_use(self.tid)
        self.assertFalse(self.link.exists())
        self.assertEqual(path.read_bytes(), b"")

    def test_requires_native_lock_on_exact_file_not_just_a_link_or_stale_file(self):
        import msvcrt

        check_writer(self.worker, self.tid, prepare=True)
        check_writer(self.worker, self.tid, prepare=True)
        self.assertTrue(self.link.samefile(self.root))
        with self.assertRaises(DesktopError):
            check_writer(self.worker, self.tid)
        lock = self.root / f"{self.tid}.lock"
        lock.touch()
        with self.assertRaises(DesktopError):
            check_writer(self.worker, self.tid)
        with lock.open("r+b") as handle:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            try:
                self.assertTrue(writer_in_use(self.tid))
                self.assertFalse(writer_in_use(str(uuid4())))
                check_writer(self.worker, self.tid)
                with self.assertRaises(DesktopError):
                    check_writer(self.worker, str(uuid4()))
            finally:
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        with self.assertRaises(DesktopError):
            check_writer(self.worker, self.tid)
        self.assertFalse(writer_in_use(self.tid))
        self.assertEqual(lock.read_bytes(), b"")

    def test_does_not_follow_unexpected_junction_or_replace_an_existing_directory(self):
        import _winapi

        foreign = self.base / "foreign"
        foreign.mkdir()
        _winapi.CreateJunction(str(foreign), str(self.link))
        for prepare in (True, False):
            with self.assertRaises(DesktopError):
                check_writer(self.worker, self.tid, prepare=prepare)
        self.assertTrue(self.link.samefile(foreign))
        self.assertFalse(list(foreign.iterdir()))
        second = self.base / "other"
        existing = second / self.link.name
        existing.mkdir(parents=True)
        note = existing / "preserve"
        note.write_bytes(b"keep")
        with self.assertRaises(DesktopError):
            check_writer(second, self.tid, prepare=True)
        self.assertEqual(note.read_bytes(), b"keep")

    def test_rejects_redirected_root_invalid_id_and_hardlinked_file(self):
        import _winapi

        for tid in ("../escape", "not-a-thread", None):
            with self.assertRaises(DesktopError):
                check_writer(self.worker, tid, prepare=True)
        with self.assertRaises(DesktopError):
            check_writer(self.desktop, self.tid, prepare=True)
        self.assertFalse(self.root.exists())
        other = self.base / "elsewhere"
        other.mkdir()
        _winapi.CreateJunction(str(other), str(self.root))
        with self.assertRaises(DesktopError):
            check_writer(self.worker, self.tid, prepare=True)
        self.root.rmdir()
        self.root.mkdir()
        sensitive = self.base / "untouched"
        sensitive.write_bytes(b"private")
        (self.root / f"{self.tid}.lock").hardlink_to(sensitive)
        with self.assertRaises(DesktopError):
            check_writer(self.worker, self.tid, prepare=True)
        self.assertFalse(self.link.exists())
        self.assertEqual(sensitive.read_bytes(), b"private")

    def test_transient_inventory_is_rechecked_but_unknown_version_fails_closed(self):
        from core.conversation_lock import ClientCheckError
        with (patch("core.conversation_lock.subprocess.run") as run,
              patch("core.conversation_lock._validated_build", return_value=True) as validate):
            result = SimpleNamespace(stdout=b'["codex.exe"]')
            run.side_effect = [subprocess.CalledProcessError(3, "private"), result]
            check_clients(42)
            self.assertEqual(run.call_count, 2)
            validate.return_value = False
            run.side_effect = [result]
            with self.assertRaises(ClientCheckError) as err:
                check_clients(42)
            self.assertEqual(err.exception.stage, "client_version")
            run.side_effect = subprocess.TimeoutExpired("private", 12)
            with self.assertRaises(ClientCheckError) as err:
                check_clients(42)
            self.assertEqual(err.exception.stage, "client_timeout")

    def test_read_retry_requires_a_fresh_complete_inventory(self):
        from core.conversation_lock import ClientCheckError
        first = SimpleNamespace(stdout=b'["old"]')
        second = SimpleNamespace(stdout=b'["new"]')
        with (patch("core.conversation_lock.subprocess.run") as run,
              patch("core.conversation_lock.time.sleep"),
              patch("core.conversation_lock._validated_build") as validate):
            run.side_effect = [first, second]
            validate.side_effect = [FileNotFoundError("private"), "ok"]
            check_clients(42)
            self.assertEqual([c.args[0] for c in validate.call_args_list], ["old", "new"])
            run.side_effect = [first, second]
            validate.side_effect = [OSError("private"), None]
            with self.assertRaises(ClientCheckError) as error:
                check_clients(42)
            self.assertEqual(error.exception.stage, "client_version")

    def test_inventory_io_diagnostics_are_private_and_bounded(self):
        from core.conversation_lock import ClientCheckError
        from core.desktop_outbox import Receipt
        from bot.topic_receipt import STAGES
        sharing = PermissionError("private")
        sharing.winerror = 32
        for failure, stage, attempts in (
            (FileNotFoundError("private"), "client_missing", 2),
            (sharing, "client_sharing", 2),
            (PermissionError("private"), "client_denied", 1),
            (OSError("private"), "client_read", 2),
            (ClientCheckError("client_changed"), "client_changed", 1),
            (FileNotFoundError("private"), "client_launch", 2),
        ):
            with (self.subTest(stage=stage), patch("core.conversation_lock.subprocess.run") as run,
                  patch("core.conversation_lock.time.sleep"),
                  patch("core.conversation_lock._validated_build", side_effect=failure)):
                run.return_value = SimpleNamespace(stdout=b'["private"]')
                if stage == "client_launch":
                    run.side_effect = failure
                with self.assertRaises(ClientCheckError) as err:
                    check_clients(42)
                self.assertEqual(run.call_count, attempts)
                self.assertEqual(err.exception.stage, stage)
                self.assertNotIn("private", err.exception.diagnostic())
                self.assertIn(stage, STAGES)
                self.assertTrue(Receipt("id", "owner", self.tid, stage).accepted)

    def test_cached_hash_invalidated_when_file_changes(self):
        import hashlib
        from core.conversation_lock import _validated_build, _build
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fixture.dat"
            content = b"x" * (4 * 1024 * 1024 + 73)
            path.write_bytes(content)
            with patch.dict("core.conversation_lock._BUILDS", {hashlib.sha256(content).hexdigest(): "test"}):
                self.assertEqual(_validated_build(path), "test")
                hits = _build.cache_info().hits
                self.assertEqual(_validated_build(path), "test")
                self.assertEqual(_build.cache_info().hits, hits + 1)
                path.write_bytes(content[:-1])
                self.assertIsNone(_validated_build(path))

    def test_inventory_requires_known_clients_and_does_not_expose_paths(self):
        binary = self.base / "never-execute-this.exe"
        binary.write_bytes(b"unknown version")
        with patch("core.conversation_lock.subprocess.run") as inventory:
            for output in (b"[]", b"not json", json.dumps([str(binary)]).encode()):
                inventory.return_value = SimpleNamespace(stdout=output)
                with self.assertRaises(DesktopError) as error:
                    check_clients(42)
                self.assertNotIn(str(binary), str(error.exception))
            inventory.side_effect = subprocess.TimeoutExpired("private", 12)
            with self.assertRaises(DesktopError):
                check_clients(42)


class Handoff(unittest.IsolatedAsyncioTestCase):
    async def test_loaded_timestamp_may_differ_only_with_the_original_rollout_intact(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=base))
        tid = str(uuid4())
        path = base / ".codex/sessions/2026/01/01" / f"rollout-{tid}.jsonl"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"first")
        thread = dict(id=tid, path=str(path), updatedAt=100, modelProvider="openai",
                      historyMode="paginated", name="Original", sessionId="tree")
        client = ConversationRPC(MagicMock())
        client.bound = tid
        client.snapshot = history_stamp(thread)
        client.original_updated = thread["updatedAt"]
        thread["updatedAt"] += 1
        self.assertEqual(client.verified_update(thread), 100)
        with self.assertRaises(DesktopError):
            client.verified_update(dict(thread, updatedAt=102))
        with self.assertRaises(DesktopError):
            client.verified_update(dict(thread, name="Changed"))
        path.write_bytes(b"first+second")
        with self.assertRaises(DesktopError):
            client.verified_update(thread)

    async def test_conflict_message_stays_private_even_with_a_401_in_the_id(self):
        client = ConversationRPC(MagicMock())
        client._send = AsyncMock()
        client._receive = AsyncMock(return_value={"id": 1, "error": {
            "message": "private 401ab1cd-1234-1234-1234-123456789012 already has an active writer"}})
        with self.assertRaises(ConversationBusy) as error:
            await client._request("thread/resume", {})
        self.assertNotIn("private", str(error.exception))
        self.assertIn("/atualizar", str(error.exception))

    async def test_proxy_rejects_only_same_id_across_pages(self):
        proxy, rpc = MagicMock(), MagicMock(bound=None)
        proxy.call = AsyncMock(side_effect=[{"data": ["other"], "nextCursor": "next"},
                                            {"data": ["target"]}, {"data": ["other"]}])
        with (patch("core.conversation_rpc.check_clients"),
              patch.object(Path, "exists", return_value=True),
              patch("core.conversation_rpc.connect") as connect):
            connect.return_value.__aenter__.return_value = proxy
            with self.assertRaises(ConversationBusy):
                await check_handoff("target", rpc)
            await check_handoff("target", rpc)
        self.assertTrue(all(call.kwargs == {"allow_input": False} for call in connect.call_args_list))
        self.assertTrue(all(call.args[0] == "thread/loaded/list" for call in proxy.call.await_args_list))
