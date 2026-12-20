import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from core.desktop_rpc import DesktopError
from core.history_sources import expose


@unittest.skipUnless(os.name == "nt", "Travas do Windows")
class Sources(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home, self.root, self.project = root / "worker", root / "desktop", root / "project"
        self.home.mkdir()
        self.project.mkdir()
        self.folder = self.root / "sessions/2026/12/16"
        self.folder.mkdir(parents=True)
        self.tid, self.uid = str(uuid4()), str(uuid4())
        self.target = self.folder / f"rollout-2026-{self.tid}.jsonl"
        self.source = self.folder / f"rollout-2026-{self.uid}.jsonl"
        self.write(self.target, self.tid, self.project, dict(thread_id=self.uid, end_byte_offset=1))
        self.write(self.source, self.uid, self.project)
        self.busy = self.enterContext(patch("core.conversation_lock.writer_in_use", return_value=False))

    def write(self, path, tid, project, base=None):
        meta = dict(id=tid, cwd=str(project), history_base=base)
        path.write_text(json.dumps(dict(type="session_meta", payload=meta)) + "\n", encoding="utf8")

    def open(self, stack):
        return expose(stack, self.home, self.root, self.target, self.tid, self.project)

    def test_integrated_guards_original_with_no_extra_link(self):
        with ExitStack() as stack:
            sources = expose(stack, None, self.root, self.target, self.tid, self.project)
            self.assertEqual(sources[0][:2], (self.source, self.source))
            self.assertEqual(self.source.stat().st_nlink, 1)
            with self.assertRaises(PermissionError):
                self.source.open("ab").close()
        self.busy.return_value = True
        with ExitStack() as stack, self.assertRaises(DesktopError):
            expose(stack, None, self.root, self.target, self.tid, self.project)
        self.assertTrue(self.source.exists())

    def test_open_writer_identifies_source_without_making_alias(self):
        from core.history_sources import SourceBusy
        with self.source.open("ab"), ExitStack() as stack:
            with self.assertRaises(SourceBusy) as error:
                self.open(stack)
            self.assertEqual(error.exception.tid, self.uid)
            self.assertEqual(self.source.stat().st_nlink, 1)

    def test_busy_and_other_project(self):
        self.busy.return_value = True
        with self.assertRaises(DesktopError), ExitStack() as stack:
            self.open(stack)
        self.busy.return_value = False
        self.write(self.source, self.uid, self.home)
        with self.assertRaises(DesktopError), ExitStack() as stack:
            self.open(stack)
        self.assertEqual(self.source.stat().st_nlink, 1)

    def test_duplicate_and_cycle_cleanup(self):
        other = self.folder / f"rollout-2025-{self.uid}.jsonl"
        self.write(other, self.uid, self.project)
        with self.assertRaises(DesktopError), ExitStack() as stack:
            self.open(stack)
        other.unlink()
        self.write(self.source, self.uid, self.project, dict(thread_id=self.tid, end_byte_offset=1))
        with self.assertRaises(DesktopError), ExitStack() as stack:
            self.open(stack)
        self.assertEqual(self.source.stat().st_nlink, 1)
        self.assertFalse(list(self.home.rglob("*.jsonl")))

    def test_segmented_history_returns_to_first_file_under_same_lock(self):
        from compression import zstd
        latest, previous = str(uuid4()), str(uuid4())
        initial = self.target.with_suffix(".jsonl.zst")
        self.write(self.target, self.tid, self.project)
        initial.write_bytes(zstd.compress(self.target.read_bytes()))
        self.target.unlink()
        middle = self.folder / f"rollout-2026-{self.tid}_{previous}.jsonl"
        self.write(middle, self.tid, self.project, dict(thread_id=self.tid, end_byte_offset=1))
        middle.with_suffix(".jsonl.zst").write_bytes(zstd.compress(middle.read_bytes()))
        middle.unlink()
        self.target = self.folder / f"rollout-2026-{self.tid}_{latest}.jsonl"
        self.write(self.target, self.tid, self.project, dict(thread_id=previous, end_byte_offset=1))
        self.busy.return_value = True
        with ExitStack() as stack:
            links = self.open(stack)
            self.assertEqual(len(links), 2)
            for original, alias, _ in links:
                self.assertFalse(self.target.samefile(alias))
                with self.assertRaises(PermissionError), original.open("ab"):
                    pass
        self.assertTrue(all(not link.exists() for _, link, _ in links))
        self.write(self.target, self.tid, self.project, dict(thread_id=latest, end_byte_offset=1))
        with self.assertRaises(DesktopError), ExitStack() as stack:
            self.open(stack)

    def test_busy_parent_requires_proven_compressed_chain(self):
        import sqlite3
        from compression import zstd
        from core.history_sources import verify

        segment = self.folder / f"rollout-2026-{self.uid}_{uuid4()}.jsonl"
        compressed = self.source.with_suffix(".jsonl.zst")

        def write(path, base, session):
            self.write(path, self.uid, self.project, dict(thread_id=base, end_byte_offset=1) if base else None)
            value = json.loads(path.read_text())
            value["payload"]["session_id"] = session
            path.write_text(json.dumps(value) + "\n", encoding="utf8")

        write(self.source, None, self.uid)
        compressed.write_bytes(zstd.compress(self.source.read_bytes()))
        self.source.unlink()
        self.busy.return_value = True
        with self.assertRaises(DesktopError), ExitStack() as stack:
            self.open(stack)
        db = sqlite3.connect(self.root / "state_5.sqlite")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE threads(id TEXT PRIMARY KEY, rollout_path TEXT, cwd TEXT, archived INT)")
        db.execute("INSERT INTO threads VALUES (?,?,?,0)", (self.uid, str(segment), str(self.project)))
        db.commit()
        for base, session in [(str(uuid4()), self.uid), (self.uid, str(uuid4()))]:
            write(segment, base, session)
            with self.assertRaises(DesktopError), ExitStack() as stack:
                self.open(stack)
        intermediate = str(uuid4())
        middle = self.folder / f"rollout-2026-{self.uid}_{intermediate}.jsonl.zst"
        for base, session in [(intermediate, self.uid), (self.uid, str(uuid4())), (self.uid, self.uid)]:
            write(segment, base, session)
            middle.write_bytes(zstd.compress(segment.read_bytes()))
            write(segment, intermediate, self.uid)
            if base != self.uid or session != self.uid:
                with self.assertRaises(DesktopError), ExitStack() as stack:
                    self.open(stack)
        with ExitStack() as stack:
            links = self.open(stack)
            verify(links)
            middle.unlink()
            with self.assertRaises(DesktopError):
                verify(links)
        write(segment, self.uid, self.uid)
        middle.write_bytes(zstd.compress(segment.read_bytes()))
        write(segment, intermediate, self.uid)
        self.write(self.target, self.tid, self.project, dict(rollout_id=intermediate, end_byte_offset=1))
        with ExitStack() as stack:
            links = self.open(stack)
            self.assertEqual(len(links), 2)
            verify(links)
        middle.unlink()
        plain = middle.with_suffix("")
        write(plain, self.uid, self.uid)
        for home in (None, self.home):
            write(segment, intermediate, self.uid)
            with segment.open("ab") as writer, ExitStack() as stack:
                links = expose(stack, home, self.root, self.target, self.tid, self.project)
                self.assertEqual(len(links.predecessors), 2)
                writer.write(b"\n")
                writer.flush()
                verify(links)
                for path in links[0][:2]:
                    with self.assertRaises(PermissionError):
                        path.open("ab").close()
                db.execute("UPDATE threads SET rollout_path=?", (str(plain),))
                db.commit()
                with self.assertRaises(DesktopError):
                    verify(links)
            self.assertEqual(plain.stat().st_nlink, 1)
            db.execute("UPDATE threads SET rollout_path=?", (str(segment),))
            db.commit()
        segment.write_bytes(segment.read_bytes().replace(b'"end_byte_offset": 1', b'"end_byte_offset": 999999'))
        with self.assertRaises(DesktopError), ExitStack() as stack:
            self.open(stack)
        write(segment, intermediate, str(uuid4()))
        with self.assertRaises(DesktopError), ExitStack() as stack:
            self.open(stack)
        self.write(self.target, self.tid, self.project, dict(thread_id=self.uid, end_byte_offset=1))
        write(segment, self.uid, self.uid)
        with ExitStack() as stack:
            links = self.open(stack)
            source, link, _ = links[0]
            self.assertTrue(source.samefile(compressed))
            with self.assertRaises(PermissionError), link.open("ab"):
                pass
            with segment.open("ab") as stream:
                stream.write(b"\n")
            verify(links)
            db.execute("UPDATE threads SET archived=1")
            db.commit()
            with self.assertRaises(DesktopError):
                verify(links)
        self.assertFalse(link.exists())
        self.assertEqual(compressed.stat().st_nlink, 1)

    def test_private_branch_retries_only_the_read(self):
        import asyncio
        from compression import zstd
        from unittest.mock import AsyncMock
        from core.conversation_rpc import ConversationRPC, MissingHistory
        archived = self.root / "archived_sessions" / (self.source.name + ".zst")
        archived.parent.mkdir()
        raw = self.source.read_bytes()
        archived.write_bytes(zstd.compress(raw))
        self.source.unlink()
        self.write(self.target, self.tid, self.project, dict(thread_id=self.uid, end_byte_offset=len(raw)))
        params = {"threadId": self.tid}
        thread = dict(id=self.tid, path=str(self.target), cwd=str(self.project),
                      historyMode="paginated", modelProvider="openai", sessionId=self.tid)
        rpc = ConversationRPC(None)
        rpc.private_reader, rpc.project, rpc.home = True, self.project, self.home
        rpc.sources = None
        rpc._request = AsyncMock(side_effect=[{"thread": thread}, MissingHistory("missing"), {"data": [1]}])
        async def run():
            await rpc.call("thread/read", params)
            self.assertEqual(await rpc.call("thread/turns/list", params), {"data": [1]})
            with self.assertRaises(DesktopError):
                await rpc.call("thread/turns/list", {"threadId": self.uid})
        with ExitStack() as stack, patch.object(Path, "home", return_value=self.root.parent):
            self.root.rename(self.root.parent / ".codex")
            self.root = self.root.parent / ".codex"
            archived = self.root / "archived_sessions" / archived.name
            thread["path"] = str(self.root / "sessions/2026/12/16" / self.target.name)
            rpc.handles = stack
            asyncio.run(run())
            self.assertTrue(rpc.sources[0][1].samefile(archived))
            self.assertEqual([c.args[0] for c in rpc._request.await_args_list],
                             ["thread/read", "thread/turns/list", "thread/turns/list"])
        self.assertFalse(rpc.sources[0][1].exists())
        self.assertEqual(zstd.decompress(archived.read_bytes()), raw)

    def test_reject_truncated_or_invalid_cut(self):
        from compression import zstd
        from core.history_sources import validate_compressed, SourceError
        raw = self.source.read_bytes()
        compressed = zstd.compress(raw)
        for data, offset in ((compressed[:-1], len(raw)), (compressed, len(raw)+1), (compressed, 2)):
            self.source.write_bytes(data)
            with self.assertRaises(SourceError):
                validate_compressed([(self.source, offset)])

    def test_archived_compressed_read_only(self):
        from compression import zstd
        archived = self.root / "archived_sessions" / (self.source.name + ".zst")
        archived.parent.mkdir()
        archived.write_bytes(zstd.compress(self.source.read_bytes()))
        self.source.unlink()
        with ExitStack() as stack:
            original, alias, info = self.open(stack)[0]
            self.assertTrue(alias.samefile(archived))
            for path in (original, alias):
                with self.assertRaises(PermissionError):
                    with path.open("ab"):
                        pass
        self.assertFalse(alias.exists())
        self.assertEqual(archived.stat().st_nlink, 1)
