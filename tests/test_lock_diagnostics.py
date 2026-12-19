import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import json

from core.lock_diagnostics import classify, inspect, links, worktree
from core.desktop_rpc import DesktopError
from core.conversation_release import _check_links, LINKED


class Diagnostics(unittest.TestCase):
    def test_known_processes_and_unknown_names(self):
        self.assertEqual(classify(r"C:\Program Files\WindowsApps\OpenAI.Codex_1\app\resources\codex.exe"), "Codex Desktop")
        self.assertEqual(classify(r"C:\.vscode\extensions\openai.chatgpt-1\bin\codex.exe"), "Extensão do VS Code")
        self.assertEqual(classify(r"C:\node_modules\@openai\codex\bin\codex.exe"), "Codex CLI")
        self.assertEqual(classify(r"C:\packages\app-server-daemon\bin\codex.exe"), "Servidor local do Codex")
        self.assertIsNone(classify(r"C:\private\secret.exe"))

    def test_no_ambiguous_paths_or_network_probes(self):
        with patch.object(Path, "lstat", side_effect=AssertionError):
            for path in (None, r"\\server\worktrees\a\b", r"C:\tmp\worktrees\a\..\test",
                         r"C:\home\worktrees\a\CON", r"C:\home\worktrees\..\test", r"C:\home\worktrees\a\file:stream"):
                self.assertIn("não confirmado", worktree(Path(r"C:\home"), path))

    def test_missing_shared_worktree_is_not_permission_to_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            root = home / "worktrees" / "old" / "private-folder"
            tid = str(uuid4())
            original = home / "history"
            original.write_text("fake")
            with closing(sqlite3.connect(home / "state_5.sqlite")) as db:
                db.executescript("""
                    CREATE TABLE threads (id,rollout_path,archived,daybreak_enabled,attached_thread_parent_id);
                    CREATE TABLE thread_spawn_edges(parent_thread_id,child_thread_id);
                    CREATE TABLE thread_attachments(thread_id,attachment_type,identity_key,payload,created_at);
                """)
                db.execute("INSERT INTO threads VALUES(?,?,0,0,NULL)", (tid, str(original)))
                for key in (tid, "other", "third"):
                    db.execute("INSERT INTO thread_attachments VALUES(?,'worktree','key',?,1)",
                               (key, json.dumps(dict(root=str(root)))))
                db.commit()
            text = " ".join(links(home, tid))
            self.assertIn("3 conversas", text)
            self.assertNotIn("private-folder", text)
            if home.drive:
                self.assertIn("possível vínculo antigo", text)
                (root / ".git").mkdir(parents=True)
                self.assertIn("metadados Git presentes", " ".join(links(home, tid)))
            with self.assertRaisesRegex(DesktopError, LINKED):
                _check_links(home, tid, original, False)

    def test_details_on_queue_goal_and_active_task(self):
        with (patch("core.lock_diagnostics.writer_in_use", return_value=True),
              patch("core.lock_diagnostics.holder", return_value="Codex Desktop"),
              patch("core.lock_diagnostics._query", side_effect=[(2,), (1,), (1, 0, 0)])):
            text = inspect(str(uuid4()), ("active", "inProgress"))
        for label in ("Tarefa em andamento", "Fila do Codex · 2", "Objetivo", "Codex Desktop", "Conversas vinculadas"):
            self.assertIn(label, text)

    def test_failure_is_neither_available_nor_a_path_leak(self):
        with (patch("core.lock_diagnostics.writer_in_use", side_effect=DesktopError("private-path")),
              patch("core.lock_diagnostics._query", side_effect=sqlite3.Error("private-path"))):
            text = inspect(str(uuid4()), None)
        self.assertNotIn("private-path", text)
        self.assertNotIn("disponível", text)
        self.assertIn("não confirmado", text)
