import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from bot import windows_admin as admin
from core.access_key import AccessGate
from core.desktop_outbox import Outbox
from core.telegram_settings import preferences, save_forum
from core.usage_profiles import write_catalog, scope_for, read_catalog


@unittest.skipUnless(os.name == "nt", "Windows")
class WindowsAdmin(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.project = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.project)))
        self.gate = AccessGate(self.project / "access.json")
        self.gate.pair(42, desktop_identity="local")
        self.scope = scope_for(self.gate, 42)
        self.enterContext(patch.object(admin, "Bot", return_value=AsyncMock()))
        self.box = Outbox(self.project / "pending.sqlite")
        self.enterContext(patch("core.desktop.AccessGate", return_value=self.gate))
        self.enterContext(patch("core.desktop.Outbox", return_value=self.box))
        self.records = {"c"*64: dict(profile="e"*32, kind="business")}
        write_catalog(self.gate, 42, self.scope, self.records)

    async def call(self, op, panel=None, value="", **kw):
        data = dict(op=op, value=value, **kw)
        if panel:
            data.update(revision=panel["revision"], account=panel["rows"][0]["id"])
        return await admin.manage(dict(project=str(self.project), token="123456:TEST", input=True, options=data))

    async def test_delivery_performance_without_remote_queries(self):
        result = await self.call("performance")
        self.assertEqual(result, {"summary": self.box.performance(self.scope)})
        admin.Bot.assert_not_called()

    async def test_reserve_settings_and_stale_panel(self):
        panel = await self.call("panel")
        self.assertFalse(panel["reserveOn"])
        await self.call("reserve", panel, "toggle")
        with self.assertRaises(admin.PanelError):
            await self.call("reserve", panel, "toggle")
        panel = await self.call("panel")
        ref = panel["rows"][0]["refId"]
        self.assertTrue(panel["reserveOn"])
        with self.assertRaises(admin.PanelError):
            await self.call("reserve", panel, "individual|16", refId=ref)
        await self.call("reserve", panel, "individual|5", refId=ref)
        panel = await self.call("panel")
        self.assertIn("5%", panel["rows"][0]["reserveInfo"])
        await self.call("reserve", panel, "inherit", refId=ref)
        self.assertIn("padrão", (await self.call("panel"))["rows"][0]["reserveInfo"])
        from core.consumption import record
        import time
        end = int(time.time()) + 86400
        with record(self.gate, 42, self.scope, "c"*64, time.time()) as state:
            state["end"] = end
        panel = await self.call("panel")
        with self.assertRaises(admin.PanelError):
            await self.call("reserve", panel, f"release|{end-1}", refId=ref)
        await self.call("reserve", panel, f"release|{end}", refId=ref)
        self.assertIn("liberada", (await self.call("panel"))["rows"][0]["reserveInfo"])

    async def test_cycle_settings_and_stale_panel(self):
        self.records["c"*64]["projects"] = [admin.project_key(self.project)]
        write_catalog(self.gate, 42, self.scope, self.records)
        panel = await self.call("panel")
        self.assertFalse(panel["cycleEnabled"])
        self.assertTrue(panel["rows"][0]["cycle"])
        await self.call("cycle_remove", panel)
        with self.assertRaises(admin.PanelError):
            await self.call("cycle_start", panel)
        await self.call("cycle_add", await self.call("panel"))
        await self.call("cycle_hours", await self.call("panel"), "07:30 23:00 23456")
        await self.call("cycle_start", await self.call("panel"))
        updated = await self.call("panel")
        self.assertTrue(updated["cycleEnabled"] and updated["rows"][0]["cycle"])
        self.assertEqual(updated["cycleHours"], "07:30 23:00 23456")
        await self.call("cycle_manual", updated)
        manual = await self.call("panel")
        self.assertTrue(manual["cycleManual"] and manual["rows"][0]["cycle"] and manual["cycleEnabled"])
        with self.assertRaises(admin.PanelError):
            await self.call("cycle_auto", updated)
        await self.call("cycle_auto", manual)
        updated = await self.call("panel")
        self.assertFalse(updated["cycleManual"])
        self.assertTrue(updated["rows"][0]["cycle"])
        await self.call("cycle_remove", updated)
        self.assertFalse((await self.call("panel"))["rows"][0]["cycle"])

    async def test_forecast_preview_before_confirmation(self):
        panel = await self.call("panel")
        preview = await self.call("forecast_preview", panel, "tomorrow by 4pm PST|60")
        self.assertIn("PST", preview["summary"])
        self.assertTrue(preview["cursor"].endswith("00:00 UTC|60"))
        self.assertFalse((await self.call("panel"))["hasForecast"])
        await self.call("forecast_set", panel, preview["cursor"])
        self.assertIn((await self.call("panel"))["forecast"], preview["summary"])

    async def test_forecast_rejects_stale_revision(self):
        import time
        panel = await self.call("panel")
        self.assertFalse(panel["hasForecast"])
        date = time.strftime("%d/%m/%Y %H:%M UTC", time.gmtime(time.time()+86400))
        await self.call("forecast_set", panel, date+"|60")
        updated = await self.call("panel")
        self.assertTrue(updated["hasForecast"])
        self.assertIn("Meta geral", updated["forecast"])
        with self.assertRaises(admin.PanelError):
            await self.call("forecast_clear", panel)
        await self.call("forecast_clear", updated)
        self.assertFalse((await self.call("panel"))["hasForecast"])

    async def test_deadline_revision_and_remove(self):
        panel = await self.call("panel")
        ref = panel["rows"][0]["refId"]
        await self.call("deadline", panel, "24", refId=ref, mode="lead")
        with self.assertRaises(admin.PanelError):
            await self.call("deadline", panel, refId=ref, mode="off")
        updated = await self.call("panel")
        self.assertEqual(updated["rows"][0]["deadline"], "24")
        await self.call("deadline", updated, refId=ref, mode="off")
        self.assertEqual((await self.call("panel"))["rows"][0]["mode"], "off")

    async def test_select_and_reject_changed_tree(self):
        self.records["c"*64]["projects"] = [admin.project_key(self.project)]
        write_catalog(self.gate, 42, self.scope, self.records)
        panel = await self.call("panel")

        async def choose(service, owner, route):
            service.route, service.session = route, "test-session"

        with patch.object(admin.AccountDesktop, "choose", choose):
            await self.call("select", panel)
            self.assertTrue((await self.call("panel"))["rows"][0]["active"])
            saved = preferences(self.gate, 42, self.scope)["selection"]
            saved.update(thread_id="chat", tree="f"*64)
            admin.save_selection(self.gate, 42, self.scope, saved)
            view = admin.SimpleNamespace(thread_id="chat", session="changed", provider="other")
            with patch.object(admin.AccountDesktop, "history", AsyncMock(return_value=(view, "", [], None))):
                with self.assertRaises(admin.PanelError):
                    await self.call("select", await self.call("panel"))
            self.assertEqual(preferences(self.gate, 42, self.scope)["selection"], saved)

    async def test_model_save_rechecks_choice(self):
        from core.desktop import Revision
        self.records["c"*64]["projects"] = [admin.project_key(self.project)]
        write_catalog(self.gate, 42, self.scope, self.records)
        panel = await self.call("panel")
        async def choose(service, owner, route):
            service.route, service.session = route, "session"
        view = Revision("chat","turn",0,None,"tree","openai",("a","b"),(),1,"business")
        with patch.object(admin.AccountDesktop, "choose", choose), patch.object(
                admin.AccountDesktop, "history", AsyncMock(return_value=(view,"",[],None))), patch(
                    "core.prompt_usage.options", AsyncMock(return_value=[("test","high")])):
            result = await self.call("models", panel, thread="chat")
            value = result["rows"][0]["id"] + "/fixed"
            await self.call("model_save", panel, value, thread="chat")
            with self.assertRaises(admin.DesktopError):
                await self.call("model_save", panel, value, thread="chat")

    async def test_group_authorization_requires_verified_owner_and_confirmation(self):
        bot = AsyncMock()
        bot.__aenter__.return_value = bot
        with patch.object(admin, "Bot", return_value=bot), \
                patch.object(admin, "inspect_group", AsyncMock(return_value="Grupo")), \
                patch("bot.forum.inspect_group", AsyncMock(return_value="Grupo")), \
                patch("bot.forum.confirm_at_pc", return_value=True) as confirm:
            await self.call("group", await self.call("panel"), "-100123")
            confirm.assert_called_once()
        with patch.object(admin, "Bot", return_value=bot):
            self.assertTrue((await self.call("panel"))["linked"])

    async def test_alias_and_stale_requests(self):
        panel = await self.call("panel")
        self.assertNotIn("e"*32, str(panel))
        await self.call("rename", panel, "Principal")
        self.assertEqual((await self.call("panel"))["rows"][0]["name"], "Principal")
        with self.assertRaises(admin.PanelError):
            await self.call("switch", panel)
        fresh = await self.call("panel")
        await self.call("switch", fresh)
        self.assertTrue((await self.call("panel"))["automatic"])

    async def test_stats_filters(self):
        with patch("core.usage_charts.report", return_value=b"png") as chart:
            data = await self.call("charts", value="3/14")
            self.assertEqual(data["image"], "cG5n")
            self.assertEqual(len(data["rows"]), 3)
            await self.call("charts", value="1/7", refId=data["rows"][1]["refId"])
            self.assertEqual(chart.call_args.args[-3:], (1, "c"*64, 7))
            await self.call("charts", value="10/14")
            self.assertEqual(chart.call_args.args[-3:], (10, "all", 14))
            with self.assertRaises(admin.PanelError):
                await self.call("charts", value="0/14", refId="forged")

    async def test_capacity_threshold_revision(self):
        before = await self.call("panel")
        self.assertEqual(before["threshold"], 0)
        await self.call("threshold", before, "30")
        with self.assertRaises(admin.PanelError):
            await self.call("threshold", before, "50")
        self.assertEqual((await self.call("panel"))["threshold"], 30)

    async def test_limits_match_usage(self):
        panel = await self.call("panel")
        from core.limit_display import availability
        from bot.limit_cards import pace_line
        data = dict(rateLimits=dict(primary=dict(windowDurationMins=300, usedPercent=0, resetsAt=18000),
                                    secondary=dict(windowDurationMins=10080, usedPercent=40, resetsAt=360000)))
        async def collect(*args, report_rows, ranking, **kwargs):
            report_rows.append(("c"*64, status, 0))
            ranking.append(0)
            return ["Conta\nOrigem\n" + status.text]

        with patch.object(admin, "collect_usage", side_effect=collect):
            for speed, pos, color in ((.75, 3, "yellow"), (1, 4, "green"), (1.5, 6, "orange"),
                                      (0, 0, "red"), (None, None, "gray")):
                status = availability(data, 0, target=60*3600, actual=None if speed is None else (speed, 12))
                result = await self.call("limits", panel)
                self.assertEqual(result["limits"], [status.text])
                pace, = result["paces"]
                self.assertEqual((pace["position"], pace["color"]), (pos, color))
                self.assertTrue(pace_line(status).endswith(pace["label"]))
                self.assertTrue(status.text.splitlines()[pace["windowLines"]].startswith("Resets bancados"))
            status = availability(data, 0, target=12*3600, actual=(5, 12))
            self.assertEqual((await self.call("limits", panel))["paces"][0]["warning"],
                             "Sobra mínima estimada · 15 pp")
            status = availability(data, 0, target=60*3600, measured=True, hours_full=100)
            self.assertEqual((await self.call("limits", panel))["paces"][0]["label"], "1× · ideal")
            status = availability(data, 10, target=5)
            self.assertEqual((await self.call("limits", panel))["paces"], [None])
            data["rateLimits"]["primary"]["usedPercent"] = 100
            status = availability(data, 0, target=3600)
            pace = (await self.call("limits", panel))["paces"][0]
            self.assertEqual((pace["position"], pace["windowLines"], pace["label"]),
                             (None, 2, "Sem janela até o prazo"))
            data["rateLimits"]["secondary"]["usedPercent"] = 100
            status = availability(data, 0, target=3600)
            self.assertEqual((await self.call("limits", panel))["paces"], [None])

    async def test_limits_keep_pace_with_account_when_ranked(self):
        from core.limit_display import availability
        self.records["d"*64] = dict(profile="f"*32, kind="personal")
        write_catalog(self.gate, 42, self.scope, self.records)
        panel = await self.call("panel")
        data = dict(rateLimits=dict(primary=dict(windowDurationMins=300, usedPercent=10, resetsAt=18000),
                                    secondary=dict(windowDurationMins=10080, usedPercent=40, resetsAt=360000)))
        status = availability(data, 0, target=60*3600, actual=(.75, 12))
        async def collect(*args, report_rows, ranking, **kwargs):
            report_rows.extend([("c"*64, None, 0), ("d"*64, status, 0)])
            ranking.extend([1, 0])
            return ["Conta\nOrigem\n⚪ Sessão expirada", "Conta\nOrigem\n" + status.text]
        with patch.object(admin, "collect_usage", side_effect=collect):
            result = await self.call("limits", panel)
            first, second = result["ranking"]
            self.assertEqual(result["paces"][first]["label"], "0,75× · +20h")
            self.assertIsNone(result["paces"][second])
            self.assertEqual(result["limits"][second], "⚪ Sessão expirada")

    async def test_queue_grants_and_removal(self):
        panel = await self.call("panel")
        receipt = self.box.reserve("thread", "tag")
        with self.assertRaises(admin.PanelError):
            await self.call("remove", panel)
        self.box.finish(receipt)
        self.records["c"*64]["projects"] = [admin.project_key(self.project)]
        write_catalog(self.gate, 42, self.scope, self.records)
        with self.assertRaises(admin.PanelError):
            await self.call("remove", await self.call("panel"))
        self.records["c"*64]["projects"] = []
        write_catalog(self.gate, 42, self.scope, self.records)
        with patch.object(admin, "retire_profile", AsyncMock(return_value=True)) as retire:
            await self.call("remove", await self.call("panel"))
            retire.assert_awaited_once_with("e"*32)
        self.assertFalse(read_catalog(self.gate, 42, self.scope))

    async def test_topics_preserve_siblings_and_reject_stale_detach(self):
        panel = await self.call("panel")
        group = dict(chat=-100123, project=admin.project_key(self.project), key="safe",
                     topics={k: dict(saved=dict(thread_id="t"+k, account=panel["rows"][0]["id"])) for k in ["4","6"]})
        save_forum(self.gate, 42, self.scope, group)
        panel = await self.call("panel")
        with self.assertRaises(admin.PanelError):
            await self.call("remove", panel)
        group["topics"]["6"].update(indicator="🔒", applied_icon="80", icon_uncertain=True)
        save_forum(self.gate, 42, self.scope, group, expected=group["key"])
        self.assertEqual(panel["revision"], (await self.call("panel"))["revision"])
        await self.call("detach", panel, "4")
        with self.assertRaises(admin.PanelError):
            await self.call("unlink", panel)
        saved = preferences(self.gate, 42, self.scope)["forum"]
        self.assertEqual(list(saved["topics"]), ["6"])
        with patch.object(admin, "Bot", return_value=AsyncMock()) as bot:
            await self.call("unlink", await self.call("panel"))
            removed = bot.return_value.__aenter__.return_value.delete_my_commands
            self.assertEqual(removed.await_count, 3)
            self.assertEqual({c.kwargs.get("language_code") for c in removed.await_args_list}, {None, "pt", "en"})
        self.assertNotIn("forum", preferences(self.gate, 42, self.scope))

    async def test_exclusive_locked_windows_and_rename(self):
        from core.telegram_settings import reserve_exclusive
        key = admin.project_key(self.project)
        self.records["c"*64]["projects"] = [key]
        write_catalog(self.gate, 42, self.scope, self.records)
        panel = await self.call("panel")
        route = admin.AccountDesktop(self.project, True).routes(42)[0]
        for tid in (None, "exclusive"):
            reserve_exclusive(self.gate, 42, route, tid)
        saved = dict(thread_id="exclusive", account=panel["rows"][0]["id"], tree="f"*64, session="b"*64)
        admin.save_selection(self.gate, 42, self.scope, saved)
        row = dict(saved=saved, version="first", pin=12)
        save_forum(self.gate, 42, self.scope, dict(chat=-100123, project=key, key="safe", topics={"7": row}))
        locked = await self.call("panel")
        self.assertTrue(locked["privateExclusive"])
        self.assertFalse(locked["privateReady"])
        self.assertTrue(locked["topics"][0]["exclusive"])
        self.assertFalse(locked["topics"][0]["canPrioritize"])
        for op in ("change", "select", "topic_priority", "private_priority"):
            with self.assertRaises(admin.PanelError):
                await self.call(op, locked, "7")
        await self.call("rename", locked, "Estudo")
        prefs = preferences(self.gate, 42, self.scope)
        self.assertEqual(prefs["selection"], saved)
        self.assertEqual(prefs["exclusive_renames"], [key + route.tag])

    async def test_priority_windows_scoped_private_topic_and_stale_panel(self):
        key = admin.project_key(self.project)
        self.records["c"*64]["projects"] = [key]
        write_catalog(self.gate, 42, self.scope, self.records)
        panel = await self.call("panel")
        saved = dict(thread_id="chat", account=panel["rows"][0]["id"], tree="f"*64, session="b"*64)
        admin.save_selection(self.gate, 42, self.scope, saved)
        row = dict(saved=saved, version="initial", pin=12)
        group = dict(chat=-100123, project=key, key="safe", topics={"4": row, "5": dict(row, native_topic={"tid":"chat"})})
        save_forum(self.gate, 42, self.scope, group)
        panel = await self.call("panel")
        self.assertTrue(panel["privateReady"])
        self.assertFalse(panel["privatePriority"])
        with patch.object(admin, "inspect_group", AsyncMock(return_value="Grupo")):
            await self.call("topic_priority", panel, "4")
        with self.assertRaises(admin.PanelError):
            await self.call("private_priority", panel)
        current = await self.call("panel")
        self.assertTrue(current["topics"][0]["priority"])
        self.assertFalse(current["topics"][1]["canPrioritize"])
        with self.assertRaises(admin.PanelError):
            await self.call("topic_priority", current, "5")
        self.assertFalse(current["privatePriority"])
        await self.call("private_priority", current)
        self.assertTrue((await self.call("panel"))["privatePriority"])
        self.assertEqual(preferences(self.gate, 42, self.scope)["selection"], saved)

    async def test_unauthorized_route_and_invalid_group(self):
        panel = await self.call("panel")
        for op in ("group", "chats", "create", "select"):
            with self.assertRaises(admin.PanelError):
                await self.call(op, panel, "123")

    async def test_group_cannot_be_claimed_by_another_project(self):
        other = self.project / "another"
        other.mkdir()
        save_forum(self.gate, 42, self.scope,
                   dict(chat=-98, key="other", project=admin.project_key(other), topics={}))
        panel = await self.call("panel")
        self.assertFalse(panel["linked"])
        self.assertNotIn("-98", str(panel))
        with self.assertRaises(admin.PanelError):
            await self.call("group", panel, "-98")
        self.assertEqual(preferences(self.gate, 42, self.scope)["forum"]["chat"], -98)

    async def test_topic_search_batch_and_sync_revision(self):
        self.records["c"*64]["projects"] = [admin.project_key(self.project)]
        write_catalog(self.gate, 42, self.scope, self.records)
        save_forum(self.gate, 42, self.scope, dict(chat=-100123, project=admin.project_key(self.project),
                                                  key="safe", topics={}))
        panel = await self.call("panel")
        self.assertEqual(panel["sync"], "assist")

        async def choose(service, owner, route):
            service.route, service.session = route, "test-session"
        self.enterContext(patch.object(admin.AccountDesktop, "choose", choose))
        bot = AsyncMock()
        bot.__aenter__.return_value = bot
        self.enterContext(patch.object(admin, "Bot", return_value=bot))
        # Simular o Telegram na borda. A migração importa inspect_group sob demanda.
        bot.id = 900
        bot.get_chat_member_count.return_value = 2
        bot.get_chat_member.side_effect = lambda chat, uid: admin.SimpleNamespace(
            user=admin.SimpleNamespace(id=uid), status="creator" if uid == 42 else "administrator",
            can_pin_messages=True, can_manage_topics=True)
        confirm = self.enterContext(patch.object(admin, "confirm_at_pc", return_value=True))
        search = AsyncMock(return_value=([("one", "Ações", 1)], None))
        with patch.object(admin.AccountDesktop, "topic_candidates", search):
            rows = await self.call("chats", panel, query="acoes")
            search.assert_awaited_once_with(42, "acoes", None)
            self.assertEqual(rows["chats"][0]["id"], "one")
        bot.get_chat.return_value = admin.SimpleNamespace(
            id=-100123, title="Meu grupo", type="supergroup", is_forum=True, username=None,
            active_usernames=(), linked_chat_id=None, location=None)
        await self.call("sync", panel, "auto", reverse="manual")
        with self.assertRaises(admin.PanelError):
            await self.call("sync", panel, "manual")
        current = await self.call("panel")
        self.assertEqual(current["sync"], "auto")
        self.assertEqual(current["reverse"], "manual")
        self.assertEqual(current["groups"][0]["name"], "Meu grupo")
        self.assertEqual(current["syncId"], panel["rows"][0]["id"])
        batch = [(dict(thread_id=t), t, None) for t in ("one","two")]
        with patch.object(admin, "preview", AsyncMock(return_value=batch)), patch.object(
                admin, "apply_batch", AsyncMock(return_value="feito")) as apply:
            confirm.return_value = False
            with self.assertRaises(admin.PanelError):
                await self.call("batch", current, threads=["one","two"])
            apply.assert_not_called()
            confirm.return_value = True
            await self.call("batch", current, threads=["one","two"])
            apply.assert_awaited_once()
        with patch.object(admin.AccountDesktop, "topic_candidates", search):
            await self.call("import", current)
        running = await self.call("panel")
        self.assertIn("Em andamento · 0%", running["importStatus"])
        self.assertIn("0 de 1", running["importStatus"])
        self.assertIn("Na fila · 1", running["importStatus"])
        await self.call("control", running, "pause")
        paused = await self.call("panel")
        self.assertTrue(paused["paused"])
        await self.call("control", paused, "cancel")
        self.assertFalse((await self.call("panel"))["importStatus"])

    async def test_pending_import_control_and_recovery_require_current_panel(self):
        proof = dict(account="a", session="s", thread_id=None, tree=None)
        job = dict(account=proof, token="t", pending={"original":["hash",1]}, queue={}, done=0,
                   total=1, skipped=0, paused=True, mid=None)
        row = dict(version="version", pin=22, saved=dict(proof, thread_id="other"), recovery={"turn":"a"})
        group = dict(chat=-100123, project=admin.project_key(self.project), key="safe", topics={"12":row},
                     sync_account=proof, job=job)
        save_forum(self.gate, 42, self.scope, group)
        panel = await self.call("panel")
        self.assertTrue(panel["retryPending"])
        self.assertTrue(panel["topics"][0]["recovery"])
        await self.call("control", panel, "reserve")
        with self.assertRaises(admin.PanelError):
            await self.call("recover", panel, "12")
        current = await self.call("panel")
        self.assertIn("Recuperação necessária", current["importStatus"])
        with patch("bot.topic_recovery.recover", return_value="confirmado") as recover:
            self.assertEqual(await self.call("recover", current, "12"), {"message":"confirmado"})
            self.assertEqual(recover.await_args.args[1:], (42, "safe", 12, "version"))
        with self.assertRaises(admin.PanelError):
            await self.call("change", current, "12")

    async def test_archive_restore_keeps_login_and_revokes_all_projects(self):
        key = admin.project_key(self.project)
        self.records["c"*64]["projects"] = [key, "b"*64]
        write_catalog(self.gate, 42, self.scope, self.records)
        panel = await self.call("panel")
        await self.call("rename", panel, "Trabalho")
        panel = await self.call("panel")
        receipt = self.box.reserve("pending", "tag")
        with self.assertRaises(admin.PanelError):
            await self.call("archive", panel)
        self.box.finish(receipt)
        await self.call("archive", panel)
        archived = await self.call("panel")
        self.assertFalse(archived["rows"])
        self.assertEqual(archived["archived"][0]["name"], "Trabalho")
        self.assertFalse(admin.list_accounts(self.gate, 42, self.scope))
        self.assertEqual((await self.call("limits", revision=archived["revision"]))["limits"], [])
        with self.assertRaises(admin.PanelError):
            await self.call("remove", panel)
        await self.call("restore", revision=archived["revision"], account=archived["archived"][0]["id"])
        row, = admin.list_accounts(self.gate, 42, self.scope)
        self.assertEqual(row.profile_id, "e"*32)
        self.assertFalse(row.projects)
        self.assertFalse((await self.call("panel"))["archived"])

    async def test_archive_rejects_other_project_sync_or_topic(self):
        from bot.selection import project_account_proof
        service = admin.AccountDesktop(self.project, True)
        other = "a"*64
        route, = service.routes(42)
        proof = project_account_proof(service, 42, self.scope, route, other)
        group = dict(chat=-100123, project=other, key="safe", topics={}, sync_account=dict(account=proof))
        save_forum(self.gate, 42, self.scope, group)
        for op in ("archive", "remove"):
            with self.assertRaisesRegex(admin.PanelError, "sincronização"):
                await self.call(op, await self.call("panel"))
        group.pop("sync_account")
        group["topics"]["7"] = dict(saved=dict(account=proof))
        save_forum(self.gate, 42, self.scope, group, expected="safe")
        for op in ("archive", "remove"):
            with self.assertRaisesRegex(admin.PanelError, "tópicos"):
                await self.call(op, await self.call("panel"))
