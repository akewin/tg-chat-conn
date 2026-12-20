from unittest.mock import AsyncMock, patch

import test_forum
from bot.topic_lifecycle import index as real_index
from bot import topic_lifecycle as life
from core.desktop_rpc import DesktopError


class Lifecycle(test_forum.PersonalForum):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.create()
        for name in ("close_forum_topic", "reopen_forum_topic", "delete_forum_topic", "edit_forum_topic"):
            setattr(self.bot, name, AsyncMock())
        self.local = self.enterContext(patch.object(life, "index"))
        self.enterContext(patch.object(life, "writer_in_use", return_value=False))
        self.enterContext(patch.object(life, "GRACE", 0))
        self.b.thread["name"] = "Original"

    async def tick(self, state, name="Original"):
        self.local.return_value = {"original": (state, name)}
        await life.step(self.forum, 42)

    def test_index_respects_project_and_windows_long_paths(self):
        import sqlite3
        import tempfile
        from pathlib import Path
        from contextlib import closing
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            (home / ".codex").mkdir()
            with closing(sqlite3.connect(home / ".codex/state_5.sqlite")) as db:
                db.execute("CREATE TABLE threads (id TEXT, archived INT, name TEXT, cwd TEXT)")
                db.executemany("INSERT INTO threads VALUES (?,?,?,?)",
                               [("one", 1, "Example", "\\\\?\\" + str(home)), ("other", 0, "Other", str(home.parent))])
                db.commit()
            with patch.object(Path, "home", return_value=home):
                # A sondagem real é exercitada fora do mock do agendador.
                self.assertEqual(real_index(home, ["one", "other", "lost"]),
                                 {"one": ("archive", "Example"), "lost": ("missing", None)})

    async def test_archive_and_restore(self):
        with patch.object(life, "GRACE", 300):
            await self.tick("archive")
            self.bot.close_forum_topic.assert_not_called()
        await self.tick("archive")
        await self.tick("archive")
        self.bot.close_forum_topic.assert_awaited_once()
        await self.tick("active")
        self.bot.reopen_forum_topic.assert_awaited_once()
        self.bot.delete_forum_topic.assert_not_called()

    async def test_manual_and_release(self):
        from types import SimpleNamespace as NS
        self.forum.release_requests[12] = NS(request=NS(expires=float("inf")))
        await self.tick("archive")
        self.forum.release_requests.clear()
        group = self.forum.group
        row = dict(group["topics"]["12"], manual_closed=True)
        self.forum.save(42, dict(group, topics={"12": row}))
        await self.tick("archive")
        await self.tick("active")
        self.bot.close_forum_topic.assert_not_called()
        self.bot.reopen_forum_topic.assert_not_called()

    async def test_rename_and_custom(self):
        self.b.thread["name"] = "Novo"
        await self.tick("active", "Novo")
        self.bot.edit_forum_topic.assert_awaited_once()
        self.assertEqual(self.forum.topic_names[12], "Novo")
        self.forum.remember_name(42, 12, "Escolhido", edited=True)
        await self.tick("active", "Outro")
        self.bot.edit_forum_topic.assert_awaited_once()

    async def test_missing_is_not_deletion(self):
        with self.assertRaises(DesktopError):
            await self.tick("missing", None)
        self.bot.delete_forum_topic.assert_not_called()
        self.bot.close_forum_topic.assert_not_called()
        self.assertNotIn("missing_notice", self.forum.group["topics"]["12"])

    async def test_missing_private_review_and_reappearance(self):
        from types import SimpleNamespace as NS
        from bot.topic_lifecycle import review
        from bot.topic_sync import isolated
        key = self.forum.group["key"]
        row = self.forum.group["topics"]["12"]
        service = await isolated(self.forum, 42, dict(row["saved"], thread_id=None, tree=None))
        with (patch.object(life, "isolated", return_value=service),
              patch.object(service, "_list", return_value={"data": [], "nextCursor": None})):
            await self.tick("missing", None)
            self.assertTrue(self.forum.group["topics"]["12"]["missing_notice"])
            self.bot.delete_forum_topic.assert_not_called()
            update = NS(effective_user=NS(id=42))
            args = (key, 12, row["version"], self.forum.group["topics"]["12"]["missing_notice"])
            with patch("bot.desktop_panels.panel", new_callable=AsyncMock) as panel:
                await review(self.forum, update, None, "topics_life_warn", *args)
                self.assertIn("Não há como desfazer", panel.await_args.args[2])
                self.bot.delete_forum_topic.assert_not_called()
                with self.assertRaises(DesktopError):
                    await review(self.forum, update, None, "topics_life_delete", *args)
                original = self.bot.get_chat_member.side_effect

                def admin(chat, uid):
                    member = original(chat, uid)
                    member.can_delete_messages = True
                    return member

                self.bot.get_chat_member.side_effect = admin
                self.local.return_value = {"original": ("active", "Original")}
                with self.assertRaises(DesktopError):
                    await review(self.forum, update, None, "topics_life_delete", *args)
                self.bot.delete_forum_topic.assert_not_called()
                self.local.return_value = {"original": ("missing", None)}
                await review(self.forum, update, None, "topics_life_delete", *args)
                self.bot.delete_forum_topic.assert_awaited_once()
                self.assertNotIn("12", self.forum.group["topics"])

    async def test_refuse_changed_tree_or_draft(self):
        self.b.thread["sessionId"] = "different"
        with self.assertRaises(DesktopError):
            await self.tick("archive")
        self.forum.sessions[12].pending = ("draft",)
        await self.tick("archive")
        self.forum.sessions[12].pending = None
        self.bot.close_forum_topic.assert_not_called()


def load_tests(loader, tests, pattern):
    # Só os casos desta extensão, sem repetir os testes herdados de PersonalForum.
    import unittest
    return unittest.TestSuite(Lifecycle(name) for name in vars(Lifecycle) if name.startswith("test_"))
