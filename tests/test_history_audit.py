import unittest
from unittest.mock import patch

from bot.history_audit import advance, run_page
from core.desktop_rpc import DesktopError


class Audit(unittest.IsolatedAsyncioTestCase):
    def test_exact_sequence(self):
        ids = [("a", "completed"), ("b", "completed")]
        item = dict(id="a", status="completed", itemsView="full", items=["private"])
        page = dict(data=[item], nextCursor="p")
        state = advance(ids, {}, page, "s", 1)
        self.assertNotIn("private", str(state))
        self.assertFalse(state["done"])
        for change in [dict(itemsView="summary"), dict(status="active"), dict(id="b"), dict(items=None)]:
            with self.assertRaises(DesktopError):
                advance(ids, {}, dict(page, data=[dict(item, **change)]), "s", 1)
        with self.assertRaises(DesktopError):
            advance(ids, {}, dict(page, nextCursor=None), "s", 1)
        with self.assertRaises(DesktopError):
            advance(ids, state, page, "s", 1)
        last = dict(data=[dict(item, id="b")], nextCursor=None)
        self.assertTrue(advance(ids, state, last, "s", 1)["done"])

    async def test_other_workspace_does_not_launch_worker(self):
        from types import SimpleNamespace as NS
        from unittest.mock import MagicMock
        forum = MagicMock()
        forum.desktop.isolated_topics = False
        forum.desktop.routes.return_value = [NS(granted=True, tag="different", kind="personal")]
        row = dict(saved=dict(thread_id="t", account="proof"), recovery=dict(turn="x"))
        with patch("bot.history_audit.connect"), patch("bot.history_audit.profile",
                return_value=NS(active="active", workspace_type="personal")), patch("bot.history_audit.isolated") as worker:
            state = await run_page(forum, 42, row)
        worker.assert_not_called()
        self.assertTrue(state["waiting"])

    async def test_timeout_reduces_page_and_preserves_progress(self):
        with patch("bot.history_audit.inspect_page", side_effect=TimeoutError()):
            state = await run_page(None, 42, dict(audit=dict(count=12, limit=32, cursor="p")))
        self.assertEqual((state["count"], state["limit"], state["cursor"]), (12, 16, "p"))
        self.assertIn("retry", state)

    async def test_resume_rechecks_revision_and_does_not_reuse_stale_cursor(self):
        import json
        from types import SimpleNamespace as NS
        from unittest.mock import MagicMock, AsyncMock
        from bot.history_audit import inspect_page, digest
        forum, service, rpc = MagicMock(), MagicMock(), MagicMock()
        route = NS(granted=True, tag="tag", kind="personal")
        forum.desktop.routes.return_value = [route]
        forum.desktop.isolated_topics = True
        service._channel.return_value.__aenter__.return_value = rpc
        service.route = route
        service._connection.return_value.__aenter__.return_value = (rpc, None)
        account = NS(active="tag", workspace_type="personal", number=1, session="session", stamp=("tag", "session"))
        saved = dict(thread_id="original", account="proof")
        marker = dict(turn=digest("a"), fork="fork")
        row = dict(saved=saved, recovery=marker)
        def mock(name, **kwargs):
            return self.enterContext(patch("bot.history_audit." + name, **kwargs))
        mock("profile", return_value=account)
        mock("account_proof", return_value="proof")
        mock("isolated", return_value=service)
        service.session = "session"
        identity = mock("verify_identity", return_value=NS(session="session"))
        mock("snapshot", return_value=saved)
        proxy = mock("connect")
        mock("Desktop").return_value.connector.return_value.__aenter__.return_value = rpc
        mock("head", return_value=({}, NS(turn_id="a"), marker))
        stamp = mock("history_stamp", return_value=("file", 1))
        mock("chain", return_value=[("a", "completed"), ("b", "completed")])
        def page(method, params):
            older = "cursor" in params
            return dict(data=[dict(id="b" if older else "a", status="completed",
                                   itemsView="full", items=[])], nextCursor=None if older else "p")
        rpc.call = AsyncMock(side_effect=page)
        first = await inspect_page(forum, 42, row)
        proxy.assert_not_called()
        service._channel.assert_called_once_with(route)
        row["audit"] = first
        last = await inspect_page(forum, 42, json.loads(json.dumps(row)))
        self.assertTrue(last["done"])
        self.assertEqual(last["count"], 2)
        stamp.return_value = ("file", 2)
        self.assertFalse((await inspect_page(forum, 42, row))["done"])
        self.assertNotIn("cursor", rpc.call.call_args.args[1])
        identity.return_value = NS(session="different")
        with self.assertRaises(DesktopError):
            await inspect_page(forum, 42, row)
        identity.return_value = NS(session="session")
        stamp.side_effect = [1, 1, 2]
        with self.assertRaises(DesktopError):
            await inspect_page(forum, 42, row)
