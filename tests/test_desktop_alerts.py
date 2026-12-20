"""Índices, contas e Telegram simulados. Nenhum login ou mensagem real."""

import json
import sqlite3
import time
from datetime import datetime, timezone
import subprocess
import sys
from pathlib import Path
import unittest
from contextlib import asynccontextmanager, closing
from dataclasses import replace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import test_desktop_menu as menu
from bot.desktop_alerts import Alerts, EVENTS, conversation_alert, stop_alerts
from bot.telegram_rich import content
from core.alert_signals import initialize, read_signals
from core.conversation_routes import project_key
from core.desktop_alerts import Activity, activity, live_status
from core.desktop_profiles import login
from core.desktop_rpc import DesktopError
from core.telegram_settings import alerts_enabled, preferences, set_alert_previews, set_alerts, set_copy


class AlertTests(unittest.IsolatedAsyncioTestCase):
    channel = menu.TelegramMenu.channel
    prepare = menu.TelegramMenu.prepare
    command = menu.TelegramMenu.command
    keys = staticmethod(menu.TelegramMenu.keys)
    click = menu.TelegramMenu.click

    async def asyncSetUp(self):
        await menu.TelegramMenu.asyncSetUp(self)
        self.ctx.application.bot = self.bot
        self.monitor = Alerts(self.ctx.application)
        self.data["alerts"] = self.monitor
        self.tid = str(uuid4())
        self.b.thread["id"] = self.tid
        self.item = Activity(self.tid, "turn", "inProgress", "Título", self.accounts[1].tag)
        self.rows = {self.tid: self.item}
        self.index = self.enterContext(patch("bot.desktop_alerts.activity", return_value=self.rows))
        self.live = self.enterContext(patch("bot.desktop_alerts.live_status", return_value={}))
        self.addAsyncCleanup(stop_alerts, self.ctx.application)

    async def tick(self):
        self.monitor.next_live = 0
        await self.monitor.conversations(42, self.scope)
        await self.monitor.deliver(42, self.scope)

    async def test_inactive_account_completion_and_signed_read_only_button(self):
        await self.prepare(0)
        self.ctx.user_data["selected"] = "other"
        selected = self.service.route
        await self.tick()
        self.bot.send_message.assert_not_called()
        self.rows[self.tid] = replace(self.item, status="completed")
        await self.tick()
        await self.tick()
        self.bot.send_message.assert_awaited_once()
        sent = self.bot.send_message.await_args.kwargs
        self.assertTrue(sent["protect_content"])
        self.assertEqual(sent["chat_id"], 42)
        self.assertEqual(sent["text"], f"💬 Título\n\n✅ Execução concluída\n\n📁 {self.root.name}")
        self.assertNotIn("Mensagem original", sent["text"])
        key = self.keys(self.bot.send_message.await_args)["💬 Abrir conversa"]
        self.assertLessEqual(len(key.encode()), 64)
        await self.click(key)
        self.assertIn("Mensagem original", self.message.reply_text.await_args.args[0])
        self.assertEqual(self.ctx.user_data["selected"], "other")
        self.assertEqual(self.service.route, selected)
        self.assertNotIn("target", self.ctx.user_data)
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()
        with self.assertRaises(DesktopError):
            await self.click(key[:-2] + "zz")
        await self.service.permission(42, self.service.routes(42)[1], False)
        with self.assertRaises(DesktopError):
            await self.click(key)

    def test_title_first_and_help_for_non_success_events(self):
        item = replace(self.item, name="Revisão <A> & B")
        for event, label in EVENTS.items():
            with self.subTest(event=event):
                text = conversation_alert(item, event, self.root, "Conteúdo do sucesso")
                self.assertTrue(text.startswith(f"💬 {item.name}\n\n{label}\n\n"))
                self.assertIn("<h3>💬 Revisão &lt;A&gt; &amp; B</h3>", content(text))
                self.assertTrue(text.endswith("📁 " + self.root.name))
                if event not in ("completed", "goal_done"):
                    self.assertNotIn("Conteúdo do sucesso", text)
                    self.assertEqual(len(text.split("\n\n")), 4)

    async def test_signed_opt_in_preview_only_from_exact_final_answer(self):
        await self.prepare(0)
        selected = self.service.route
        self.ctx.user_data["selected"] = "other"
        self.b.turn.update(id=self.item.turn, items=[
            dict(type="userMessage", content=[dict(type="text", text="Texto privado")]),
            dict(type="agentMessage", phase="commentary", text="Trabalho parcial"),
            dict(type="commandExecution", text="Saída privada"),
            dict(type="agentMessage", phase="final_answer", text="**Tudo** <ok> & pronto.\n" + "Passou! " * 50),
        ])
        await self.tick()
        page = await self.click("nav:privacy")
        self.assertNotIn("👁 Ativar prévias", self.keys(page))
        page = await self.click(self.keys(page)["🔔 Alertas do Desktop"])
        self.assertIn("tela bloqueada", page.args[0])
        page = await self.click(self.keys(page)["👁 Ativar prévias"])
        self.assertTrue(preferences(self.gate, 42, self.scope)["alert_previews"])
        self.rows[self.tid] = replace(self.item, status="completed")
        await self.tick()
        await self.tick()
        self.bot.send_message.assert_awaited_once()
        sent = self.bot.send_message.await_args.kwargs
        text = sent["text"]
        self.assertEqual(sent["chat_id"], 42)
        self.assertTrue(sent["protect_content"])
        self.assertIn("✅ Execução concluída\n\n📝 Prévia da resposta\nTudo <ok> & pronto. Passou!", text)
        preview = text.split("📝 Prévia da resposta\n")[1].split("\n\n")[0]
        self.assertLessEqual(len(preview), 180)
        self.assertTrue(preview.endswith("…"))
        self.assertIn("<blockquote><b>📝 Prévia da resposta</b><br>Tudo &lt;ok&gt; &amp;", content(text))
        self.assertNotRegex(text, "Texto privado|Trabalho parcial|Saída privada")
        self.assertIn("💬 Abrir conversa", self.keys(self.bot.send_message.await_args))
        self.assertEqual(self.service.route, selected)
        self.assertEqual(self.ctx.user_data["selected"], "other")
        self.b.resume.assert_not_called()
        self.b.start_turn.assert_not_called()
        await self.click(self.keys(page)["🙈 Desativar prévias"])
        self.assertFalse(preferences(self.gate, 42, self.scope)["alert_previews"])

    async def test_preview_absent_by_default_and_when_unsuitable(self):
        self.b.turn.update(id=self.item.turn, items=[dict(type="agentMessage", phase="final_answer", text="Privado")])
        await self.tick()
        with patch("bot.desktop_alerts.final_preview") as reader:
            self.rows[self.tid] = replace(self.item, status="completed")
            await self.tick()
            reader.assert_not_called()
        self.assertNotIn("Privado", self.bot.send_message.await_args.kwargs["text"])
        set_alert_previews(self.gate, 42, self.scope, True)
        for change in [
                dict(id="outro"), dict(status="interrupted"), dict(itemsView="notLoaded"),
                dict(items=[dict(type="agentMessage", text="Sem fase")]),
                dict(items=[dict(type="agentMessage", phase="commentary", text="Parcial")]),
                dict(items=[dict(type="functionCallOutput", phase="final_answer", text="Ferramenta")]),
                dict(items=[dict(type="agentMessage", phase="final_answer", text="a@exemplo.test")]),
                dict(items=[dict(type="agentMessage", phase="final_answer", text="A" * 200 + " Bearer " + "x"*20)]),
                dict(items=[dict(type="agentMessage", phase="final_answer", text="senha: privada")])]:
            with self.subTest(fields=tuple(change)), patch.dict(self.b.turn, change):
                self.assertFalse(await self.monitor.preview(42, self.scope, self.rows[self.tid]))
        with patch.dict(self.b.thread, archived=True):
            self.assertFalse(await self.monitor.preview(42, self.scope, self.rows[self.tid]))

    async def test_preview_dropped_when_index_or_outbox_changes(self):
        set_alert_previews(self.gate, 42, self.scope, True)
        await self.tick()
        done = replace(self.item, status="completed")
        self.rows[self.tid] = done
        await self.monitor.conversations(42, self.scope)
        self.rows[self.tid] = replace(done, turn="outra")
        with patch("bot.desktop_alerts.final_preview", return_value="Privado") as read:
            await self.monitor.deliver(42, self.scope)
            read.assert_awaited_once()
        self.bot.send_message.assert_awaited_once()
        self.assertNotIn("Privado", self.bot.send_message.await_args.kwargs["text"])

        async def reserve(*args):
            self.service.outbox.reserve(self.tid, self.item.tag)
            return "Privado"

        with patch("bot.desktop_alerts.final_preview", side_effect=reserve) as read:
            await self.tick()
            read.assert_awaited_once()
        self.bot.send_message.assert_awaited_once()

    async def test_preview_failure_does_not_drop_alert_or_disclose_errors(self):
        set_alert_previews(self.gate, 42, self.scope, True)
        await self.tick()
        with patch("bot.desktop_alerts.final_preview", side_effect=TimeoutError("privado")) as read:
            self.rows[self.tid] = replace(self.item, status="completed")
            await self.tick()
            read.assert_awaited_once()
        self.bot.send_message.assert_awaited_once()
        text = self.bot.send_message.await_args.kwargs["text"]
        self.assertIn("Execução concluída", text)
        self.assertNotRegex(text, "privado|Prévia")

    async def test_preview_rechecked_after_read(self):
        set_alert_previews(self.gate, 42, self.scope, True)
        await self.tick()
        self.rows[self.tid] = replace(self.item, status="completed")

        async def revoke(*args):
            set_alert_previews(self.gate, 42, self.scope, False)
            return "Privado"

        with patch("bot.desktop_alerts.final_preview", side_effect=revoke):
            await self.tick()
        self.bot.send_message.assert_awaited_once()
        self.assertNotIn("Privado", self.bot.send_message.await_args.kwargs["text"])

        async def disable(*args):
            set_alerts(self.gate, 42, self.scope, False)
            return "Privado"

        set_alert_previews(self.gate, 42, self.scope, True)
        self.rows[self.tid] = replace(self.rows[self.tid], turn="novo")
        with patch("bot.desktop_alerts.final_preview", side_effect=disable):
            await self.tick()
        self.bot.send_message.assert_awaited_once()

    async def test_rejected_rich_message_rechecks_preview_preference_before_fallback(self):
        set_alert_previews(self.gate, 42, self.scope, True)
        await self.tick()
        self.rows[self.tid] = replace(self.item, status="completed")

        async def rejected(bot, html, **kwargs):
            self.assertIn("Privado", html)
            set_alert_previews(self.gate, 42, self.scope, False)
            return None

        with patch("bot.desktop_alerts.final_preview", return_value="Privado"), \
                patch("bot.desktop_ui.send_rich", side_effect=rejected):
            await self.tick()
        self.bot.send_message.assert_awaited_once()
        sent = self.bot.send_message.await_args.kwargs
        self.assertTrue(sent["protect_content"])
        self.assertIn("Execução concluída", sent["text"])
        self.assertNotIn("Privado", sent["text"])

    async def test_terminal_event_wins_over_stale_question_and_approval(self):
        set_alert_previews(self.gate, 42, self.scope, True)
        await self.tick()
        self.rows[self.tid] = replace(self.item, status="interrupted")
        self.live.return_value = {self.tid: (self.item.tag, "approval")}
        with patch.object(self.monitor.tails, "poll", return_value={self.tid: "question"}), \
                patch("bot.desktop_alerts.final_preview") as read:
            await self.tick()
            read.assert_not_called()
        self.bot.send_message.assert_awaited_once()
        self.assertIn("💬 Título\n\n⏹ Execução interrompida", self.bot.send_message.await_args.kwargs["text"])

    async def test_copy_for_alert_and_opened_history(self):
        set_copy(self.gate, 42, self.scope, True)
        await self.tick()
        self.rows[self.tid] = replace(self.item, status="completed")
        await self.tick()
        sent = self.bot.send_message.await_args
        self.assertFalse(sent.kwargs["protect_content"])
        await self.click(self.keys(sent)["💬 Abrir conversa"])
        self.assertFalse(self.message.reply_text.await_args.kwargs["protect_content"])
        self.assertIn("Mensagem original", self.message.reply_text.await_args.args[0])

    async def test_confirmed_approval_edits_original_only_after_resolution(self):
        self.bot.send_message.return_value.message_id = 761
        self.live.return_value = {self.tid: (self.item.tag, "approval")}
        await self.tick()
        self.bot.send_message.assert_not_awaited()
        self.monitor.approval_since[self.tid, self.item.turn, self.item.tag] -= 6
        await self.tick()
        self.monitor.recent.clear()
        await self.tick()
        self.live.return_value = {}
        await self.tick()
        self.bot.edit_message_text.assert_not_awaited()
        self.live.return_value = {self.tid: (self.item.tag, "active")}
        await self.tick()
        await self.tick()
        self.bot.send_message.assert_awaited_once()
        self.bot.edit_message_text.assert_awaited_once()
        self.assertEqual(self.bot.edit_message_text.await_args.kwargs["message_id"], 761)

    async def test_waiting_changes_and_legacy_visibility(self):
        self.rows[self.tid] = replace(self.item, tag=None)
        for event, label in [("question", "resposta"), ("approval", "Aprovação"), ("visible", "Falha")]:
            self.live.return_value = {self.tid: (self.item.tag, event)}
            if event == "visible":
                self.rows[self.tid] = replace(self.rows[self.tid], status="failed")
            await self.tick()
            if event == "approval":
                self.monitor.approval_since[self.tid, self.item.turn, self.item.tag] -= 6
            await self.tick()
            self.assertIn(label, self.bot.send_message.await_args.kwargs["text"])
        self.assertEqual(self.bot.send_message.await_count, 3)

    async def test_no_backlog_ungranted_or_pending(self):
        self.rows[self.tid] = replace(self.item, status="completed")
        await self.tick()
        self.service.outbox.reserve(self.tid, self.item.tag)
        self.rows[self.tid] = replace(self.item, status="failed")
        await self.tick()
        self.rows[self.tid] = replace(self.item, tag=self.accounts[0].tag)
        await self.tick()
        self.rows[self.tid] = replace(self.rows[self.tid], status="completed")
        await self.tick()
        self.bot.send_message.assert_not_called()

    def test_top3_filters_and_uses_switch_priority(self):
        from bot.desktop_usage import recommendations
        from core.limit_display import Availability
        from core.conversation_routes import Route
        routes = [Route(i, "private@example.com", "plus", i != 1, str(i), "p", "k", "s") for i in range(9)]
        samples = {r.tag: (1000, Availability("", (0, -r.number), "", (70, 35, None), "", True,
                                            resets=(2000, 4600))) for r in routes}
        samples["8"] = (500, samples["8"][1])
        samples["7"] = (1000, replace(samples["7"][1], frozen=True))
        samples["6"] = (1000, replace(samples["6"][1], eligible=False))
        text = recommendations(routes, samples, 1000, "5")
        self.assertEqual([line.split(" · ")[0] for line in text.splitlines()[1:]],
                         ["1. Conta 4", "2. Conta 3", "3. Conta 2"])
        self.assertIn("35% · renova em 1h", text)
        self.assertNotIn("@", text)
        self.assertIn("Nenhuma", recommendations(routes[:2], samples, 1000, "0"))

    async def test_top_command(self):
        from bot.desktop_usage import top_command
        from core.desktop_usage import collect_usage

        async def collect(*args, **kwargs):
            return await collect_usage(*args, **kwargs, isolated=self.channel)

        with patch("bot.desktop_usage.collect_usage", side_effect=collect):
            await top_command(self.update, self.ctx)
            await self.data["usage_task"]
        self.assertIn("Recomendadas", self.message.reply_text.await_args.args[0])

    async def test_rpc_failure_categories(self):
        from core.usage_rpc import UsageRPC, LoginRequired, CommunicationError, IdentityError
        for reason, expected in (("HTTP 401", LoginRequired), ("HTTP 403", IdentityError),
                                 ("HTTP 503", CommunicationError), ("timeout", CommunicationError)):
            rpc = UsageRPC(None)
            rpc._send = AsyncMock()
            rpc._receive = AsyncMock(return_value={"id": rpc.sequence+1, "error": {"message": reason}})
            with self.assertRaises(expected):
                await rpc._request("account/rateLimits/read", {})

    async def test_consultation_recovery_independent_from_quota(self):
        from core.usage_rpc import LoginRequired
        async def poll():
            await self.monitor.quotas(42, self.scope)
            await self.monitor.deliver(42, self.scope)
        self.a.data["rateLimitsByLimitId"]["codex"]["secondary"]["usedPercent"] = 100
        await poll()
        self.bot.send_message.reset_mock()
        for exc, expected in ((TimeoutError("PRIVATE"), "comunicação"), (LoginRequired(), "expirada")):
            with patch.object(self.a, "call", side_effect=exc):
                await poll()
                self.bot.send_message.assert_not_called()
                await poll()
                await poll()
                self.bot.send_message.assert_awaited_once()
                alert = self.bot.send_message.await_args.kwargs["text"]
                self.assertIn(expected, alert)
                self.assertNotIn("PRIVATE", alert)
            if isinstance(exc, TimeoutError):
                primary = self.a.data["rateLimitsByLimitId"]["codex"]["primary"]
                with patch.dict(primary, usedPercent=None):
                    await self.monitor.quotas(42, self.scope)
                    self.assertFalse(any(event == "restored" for _, event, _ in self.monitor.pending))
            await poll()
            await poll()
            self.assertEqual(self.bot.send_message.await_count, 2)
            restored = self.bot.send_message.await_args.kwargs["text"]
            self.assertIn("restabelecida", restored)
            self.assertIn("5h esgotado", restored)
            self.assertNotIn("Cota disponível", restored)
            self.bot.send_message.reset_mock()

    async def test_limits_all_profiles_deduplicate_and_delay_errors(self):
        async def poll():
            await self.monitor.quotas(42, self.scope)
            await self.monitor.deliver(42, self.scope)
        await poll()
        self.a.data["rateLimitsByLimitId"]["codex"]["secondary"]["usedPercent"] = 100
        await poll()
        await poll()
        self.bot.send_message.assert_awaited_once()
        sent = self.bot.send_message.await_args.kwargs
        self.assertIn("5h esgotado", sent["text"])
        self.assertIn("5h · renova em", sent["text"])
        self.assertIn("Conta 1", sent["text"])
        self.assertIn("1. Conta 2", sent["text"])
        self.assertNotIn("Conta 1", sent["text"].split("🏆")[-1])
        self.assertNotIn("@", sent["text"])
        self.a.user = "other"
        await poll()
        self.bot.send_message.assert_awaited_once()
        await poll()
        self.assertIn("Falha de autenticação", self.bot.send_message.await_args.kwargs["text"])
        self.b.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 100
        await poll()
        self.assertIn("semanal", self.bot.send_message.await_args.kwargs["text"])

    async def test_both_exhausted_only_weekly_and_global_prediction(self):
        from core import reset_plan
        now = int(time.time())
        reset_plan.save(self.gate, 42, self.scope, None, now + 7200, 60)
        await self.monitor.quotas(42, self.scope)
        bucket = self.b.data["rateLimitsByLimitId"]["codex"]
        bucket["primary"].update(usedPercent=100, resetsAt=now + 86400)
        bucket["secondary"].update(usedPercent=100, resetsAt=now + 9300)
        await self.monitor.quotas(42, self.scope)
        await self.monitor.deliver(42, self.scope)
        text = self.bot.send_message.await_args.kwargs["text"]
        self.assertIn("Semanal · renova em 1d", text)
        self.assertIn("Possível reset global em 2h", text)
        self.assertNotIn("5h", text)

    async def test_default_on_can_disable_and_reenable(self):
        self.assertTrue(alerts_enabled(self.gate, 42, self.scope))
        page = await self.click("nav:privacy")
        page = await self.click(self.keys(page)["🔔 Alertas do Desktop"])
        page = await self.click(self.keys(page)["🔕 Desativar alertas"])
        self.assertFalse(alerts_enabled(self.gate, 42, self.scope))
        self.assertIsNone(self.monitor.bind())
        await self.click(self.keys(page)["🔔 Ativar alertas"])
        self.assertTrue(alerts_enabled(self.gate, 42, self.scope))
        self.assertIn("alert_task", self.data)

    async def test_disable_and_repair_cancel_queued_delivery(self):
        await self.tick()
        self.rows[self.tid] = replace(self.item, status="completed")
        await self.monitor.conversations(42, self.scope)
        self.assertTrue(self.monitor.pending)
        set_alerts(self.gate, 42, self.scope, False)
        await self.monitor.deliver(42, self.scope)
        self.gate.unpair()
        self.gate.pair(42, desktop_identity="owner")
        self.assertNotEqual(self.monitor.bind(), (42, self.scope))
        self.bot.send_message.assert_not_called()

    async def test_live_flags_require_authorized_proxy(self):
        self.gate.register_account(42, (await login(self.b)).fingerprint, "owner")
        call = self.b.call

        async def handle(method, params):
            if method == "thread/loaded/list":
                return {"data": [self.tid, str(uuid4())]}
            return await call(method, params)

        @asynccontextmanager
        async def proxy(*, allow_input):
            self.assertFalse(allow_input)
            yield self.b

        self.service.connector = proxy
        self.b.call = handle
        for flag, event in [("waitingOnApproval", "approval"), ("waitingOnUserInput", "question")]:
            self.b.thread["status"] = {"type": "active", "activeFlags": [flag]}
            statuses = await live_status(self.service, 42, {self.tid})
            self.assertEqual(statuses, {self.tid: (self.item.tag, event)})

    async def test_read_only_index_filters_and_latest(self):
        with closing(sqlite3.connect(self.root / "state_5.sqlite")) as db:
            db.execute("CREATE TABLE threads(id, name, creator_user_id, creator_account_id, cwd, archived, "
                       "source, model_provider, attached_thread_parent_id, history_mode, rollout_path)")
            db.execute("CREATE TABLE thread_spawn_edges(child_thread_id)")
            db.execute("INSERT INTO threads VALUES (?, ?, 'usr', 'B', ?, 0, 'vscode','openai',NULL,'paginated',NULL)",
                       (self.tid, "exemplo@example.test", str(self.root)))
            db.commit()
        with closing(sqlite3.connect(self.root / "thread_history_1.sqlite")) as db:
            db.execute("CREATE TABLE thread_turns(thread_id, turn_id, status, rollout_ordinal, completed_at)")
            db.executemany("INSERT INTO thread_turns VALUES (?, ?, ?, ?, 123)",
                           [(self.tid, "a", "completed", 1), (self.tid, "b", "failed", 2)])
            db.commit()
        with closing(sqlite3.connect(self.root / "goals_1.sqlite")) as db:
            db.execute("CREATE TABLE thread_goals(thread_id, goal_id, status, updated_at_ms)")
            db.execute("INSERT INTO thread_goals VALUES (?,?,?,?)", (self.tid, "g", "active", 100))
            db.commit()
        result = activity(self.service, 42, self.root)[self.tid]
        self.assertEqual(result.goal, ("g", "active", 100))
        self.assertEqual(result.tag, self.item.tag)
        self.assertEqual(result.status, "failed")
        self.assertNotIn("@", result.name)
        with closing(sqlite3.connect(self.root / "state_5.sqlite")) as db:
            db.execute("UPDATE threads SET archived=1")
            db.commit()
        self.assertFalse(activity(self.service, 42, self.root))

    async def test_hook_is_passive_private_and_scoped(self):
        hook = self.root / "hook.py"
        hook.write_bytes(Path("scripts/desktop_alert_hook.py").read_bytes())
        database = self.root / "events.sqlite"
        initialize(database)
        self.enterContext(patch("core.alert_signals.signal_path", return_value=database))
        key = project_key(self.root)
        event = dict(hook_event_name="PermissionRequest", cwd=str(self.root), turn_id=self.item.turn,
                     tool_name="Bash", tool_input={"command": "private command never retained"})

        def fire(**changes):
            result = subprocess.run([sys.executable, "-I", "-B", "-S", str(hook), key],
                                    input=json.dumps(dict(event, **changes)).encode(),
                                    capture_output=True, timeout=5)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b"", b""))

        fire()
        self.assertFalse(read_signals(self.root))
        fire(cwd=str(self.root.parent))
        fire(hook_event_name="PreToolUse")
        self.assertFalse(read_signals(self.root))
        fire()
        self.assertNotIn(b"private command", database.read_bytes())
        self.live.side_effect = DesktopError("indisponível")
        await self.tick()
        await self.tick()
        self.bot.send_message.assert_not_awaited()
        fire(hook_event_name="PreToolUse", tool_name="request_user_input_async")
        await self.tick()
        self.assertIn("resposta", self.bot.send_message.await_args.kwargs["text"])
        await self.monitor.close_signals()
        fire()
        self.assertFalse(read_signals(self.root))
        self.b.start_turn.assert_not_called()

    async def test_goal_defers_completion_and_reports_transitions_once(self):
        await self.tick()
        for state, label in [("active", None), ("blocked", "bloqueado"), ("budget_limited", "tokens"),
                             ("usage_limited", "Limite de uso"), ("complete", "Objetivo concluído")]:
            self.bot.send_message.reset_mock()
            self.rows[self.tid] = replace(self.item, status="completed", goal=("g", state, time.time()*1000))
            await self.tick()
            await self.tick()
            if label:
                self.bot.send_message.assert_awaited_once()
                self.assertIn(label, self.bot.send_message.await_args.kwargs["text"])
            else:
                self.bot.send_message.assert_not_called()

    async def test_recovery_requires_fresh_positive_balances_and_identity(self):
        async def poll():
            await self.monitor.quotas(42, self.scope)
            await self.monitor.deliver(42, self.scope)
        bucket = self.b.data["rateLimitsByLimitId"]["codex"]
        bucket["primary"].update(usedPercent=100, resetsAt=int(time.time()) + 60)
        await poll()
        self.assertLess(self.monitor.next_quota, 65)
        bucket["primary"]["usedPercent"] = 10
        # Simular apenas a renovação semanal. Aumentar também as 5h poderia
        # gerar um segundo aviso de recarga se o relógio avançasse entre leituras.
        short = bucket["secondary"]["usedPercent"]
        bucket["secondary"]["usedPercent"] = None
        await poll()
        bucket["secondary"]["usedPercent"] = short
        self.bot.send_message.assert_not_called()
        self.b.data["ordinaryUsageAllowed"] = False
        await poll()
        self.bot.send_message.assert_awaited_once()
        notice = self.bot.send_message.await_args.kwargs["text"]
        self.assertIn("Limite semanal renovado", notice)
        self.assertIn("Uso ainda não confirmado", notice)
        self.assertNotIn("Cota disponível novamente", notice)
        self.bot.send_message.reset_mock()
        self.b.data["ordinaryUsageAllowed"] = True
        await poll()
        await poll()
        self.bot.send_message.assert_awaited_once()
        self.assertIn("Cota disponível novamente", self.bot.send_message.await_args.kwargs["text"])
        self.assertIn("Conta 2", self.bot.send_message.await_args.kwargs["text"])

    async def test_desktop_events_partial_records_duplicates_and_limits(self):
        self.monitor.tails.root = self.root / "sessions"
        parent = self.monitor.tails.root / "2026/12/14"
        parent.mkdir(parents=True)
        path = parent / f"rollout-test-{self.tid}.jsonl"
        self.rows[self.tid] = replace(self.item, path=str(path))

        def encode(kind, **payload):
            return json.dumps(dict(type=kind, payload=payload, timestamp=datetime.now(timezone.utc).isoformat()))

        first = encode("session_meta", originator="Codex Desktop", id=self.tid)
        question = encode("response_item", type="function_call", name="request_user_input_async",
                          arguments="hidden secret")
        path.write_text(first + "\n" + question[:-2])
        await self.tick()
        self.bot.send_message.assert_not_called()
        with path.open("a") as f:
            f.write(question[-2:] + "\n")
        self.live.return_value = {self.tid: (self.item.tag, "question")}
        await self.tick()
        await self.tick()
        self.bot.send_message.assert_awaited_once()
        self.assertNotIn("hidden secret", repr(self.bot.send_message.await_args))
        with path.open("a") as f:
            f.write(encode("event_msg", type="turn_aborted", reason="context_window_exceeded") + "\n")
        self.live.return_value = {}
        self.rows[self.tid] = replace(self.rows[self.tid], status="failed")
        await self.tick()
        self.assertEqual(self.bot.send_message.await_count, 2)
        self.assertIn("Limite de contexto", self.bot.send_message.await_args.kwargs["text"])

    async def test_no_rollout_access_without_grant_or_matching_identity(self):
        from core.desktop_events import EventTail
        tails = EventTail(0, self.root)
        folder = self.root / "sessions/2026/12/14"
        folder.mkdir(parents=True)
        path = folder / f"rollout-private-{self.tid}.jsonl"
        row = replace(self.item, path=str(path))
        with patch.object(tails, "read") as read:
            self.assertFalse(tails.poll({self.tid: row}, set()))
            read.assert_not_called()
        for header in (dict(originator="Codex Desktop", id=str(uuid4())),
                       dict(originator="Codex Desktop", id=self.tid, agent_role="worker"),
                       dict(originator="cli", id=self.tid)):
            path.write_text(json.dumps(dict(type="session_meta", payload=header)) + "\n")
            self.assertFalse(tails.poll({self.tid: row}, {row.tag}))
            self.assertNotIn(self.tid, tails.positions)

    async def test_early_check_only_queries_due_profile(self):
        await self.monitor.quotas(42, self.scope)
        self.a.wait.reset_mock()
        self.b.wait.reset_mock()
        self.monitor.due[self.accounts[1].tag] = 0
        await self.monitor.quotas(42, self.scope, scheduled=True)
        self.a.wait.assert_not_called()
        self.b.wait.assert_awaited_once()
