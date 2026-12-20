"""Provar a janela móvel sem credenciais, rede externa nem conversas persistentes."""
import asyncio
from contextlib import asynccontextmanager, nullcontext
from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from core import cycles
from core.cycle_rpc import CycleRPC, MODEL, restrict
from core.desktop_rpc import DesktopError
from core.usage_rpc import process_options, run_profile
from test_codex_queue_integration import serve_model
import test_conversation_accounts as fixtures


class Schedule(unittest.TestCase):
    def test_sunday_first_all_days_and_overnight_boundary(self):
        for number in range(1, 8):
            hours = f"07:00 03:00 {number}"
            for day in range(1, 8):
                # 13/12/2026 foi domingo.
                for date, hour in ((12 + day, 7), (13 + day, 2)):
                    active = cycles.period(hours, datetime(2026, 12, date, hour).timestamp())
                    self.assertEqual(bool(active), day == number)
        self.assertIn("dom · sáb", cycles.describe("09:00 18:00 17"))
        self.assertIn("seg · ter · qua · qui · sex", cycles.describe("09:00 18:00 23456"))

    def test_weekend_and_midnight(self):
        hours = cycles.parse("07:00 03:00 65432")
        self.assertEqual(hours, "07:00 03:00 23456")
        for stamp, day in [("18 06:59", None), ("18 07:00", "2026-12-18"),
                           ("19 02:59", "2026-12-18"), ("19 03:00", None), ("19 08:00", None)]:
            now = datetime.strptime("2026-12-" + stamp, "%Y-%m-%d %H:%M").timestamp()
            self.assertEqual(cycles.period(hours, now), day)
        for bad in ("24:30 22:00", "03:00 03:00", "07:00 17:00 0", "07:00 17:00 8"):
            with self.assertRaises(DesktopError):
                cycles.parse(bad)


class Cycles(unittest.IsolatedAsyncioTestCase):
    channel = fixtures.Accounts.channel
    prepare = fixtures.Accounts.prepare

    async def asyncSetUp(self):
        await fixtures.Accounts.asyncSetUp(self)
        await self.prepare()
        self.enterContext(patch("core.cycles.registration_lock", return_value=nullcontext()))
        self.now = int(datetime(2026,12,18,9).timestamp())
        self.enterContext(patch("core.cycles.time.time", side_effect=lambda: self.now))
        self.row = self.service.route
        self.bucket = self.b.data["rateLimitsByLimitId"]["codex"]
        self.bucket.update(credits=dict(hasCredits=False, unlimited=False), spendControlReached=False)
        self.bucket["primary"]["resetsAt"] = self.now + 100000
        self.short = self.bucket["secondary"]
        self.short.update(usedPercent=0, resetsAt=self.now + 18000)
        self.b.prepare = AsyncMock()
        self.b.tokens = 47
        self.b.once = AsyncMock(return_value=True)

        async def sleep(seconds):
            self.now += seconds
            if not self.b.once.await_count:
                self.short["resetsAt"] += seconds

        self.enterContext(patch("core.cycles.asyncio.sleep", sleep))

        @asynccontextmanager
        async def channel(*args, **kwargs):
            self.assertEqual(kwargs, {"cycle": True})
            yield self.b

        self.enterContext(patch("core.cycles.profile_path", return_value=self.root))
        self.enterContext(patch("core.cycles.run_profile", channel))

    def read(self):
        return cycles.settings(self.service, 42)

    def change(self, op, value=None):
        cycles.change(self.service, 42, self.read()[-1], op, value)

    async def tick(self):
        return await cycles.execute(self.service, 42, self.row, self.read()[-1], lambda: False)

    def test_quota(self):
        def result():
            return cycles.classify(self.b.data, self.now)[0]
        self.assertEqual(result(), "candidate")
        self.short.update(resetsAt=self.now + 3600)
        self.assertEqual(result(), "active")
        self.short.update(usedPercent=100)
        self.assertEqual(result(), "short")
        self.bucket["primary"]["usedPercent"] = 100
        self.assertEqual(result(), "week")
        self.bucket["primary"]["usedPercent"] = 33
        self.short.update(usedPercent=0, resetsAt=self.now+18000)
        self.bucket["credits"]["hasCredits"] = True
        self.assertEqual(result(), "blocked")
        del self.bucket["credits"]
        self.assertEqual(result(), "blocked")
        self.short["resetsAt"] = None
        self.assertEqual(result(), "unknown")

    async def test_frozen_account_does_not_start_a_cycle(self):
        from core.weekly_reserve import change
        change(self.service.gate, 42, self.row.scope, {}, "toggle")
        self.bucket["primary"].update(usedPercent=98, resetsAt=self.now + 9*3600)
        self.change("start")
        await self.tick()
        self.b.prepare.assert_not_awaited()
        self.b.once.assert_not_awaited()
        lines, _ = cycles.overview(self.service, 42, [self.row], [self.row])
        self.assertIn("Reserva semanal protegida", lines[0])

    async def test_one_turn_and_no_duplicate_after_restart(self):
        enabled, _, _, selected, _, rev = self.read()
        self.assertFalse(enabled)
        self.assertEqual(selected, [self.row])
        self.change("hours", "07:00 03:00")
        with self.assertRaises(DesktopError):
            cycles.change(self.service, 42, rev, "start")
        self.change("start")
        await self.tick()
        await self.tick()
        self.b.once.assert_awaited_once()
        _, log = cycles.overview(self.service, 42, [self.row], [self.row])
        self.assertEqual((log[0]["tokens"], log[0]["result"]), (47, "done"))
        self.change("pause")
        with self.assertRaises(DesktopError):
            await self.tick()
        self.b.start_turn.assert_not_awaited()
        self.proxy.assert_not_called()

    async def test_weekly_reset_rechecks_without_waiting_for_old_date(self):
        self.change("start")
        self.bucket["primary"]["usedPercent"] = 100
        await self.tick()
        self.b.once.assert_not_awaited()
        self.now += 300
        self.bucket["primary"].update(usedPercent=0, resetsAt=self.now+604800)
        self.short["resetsAt"] = self.now + 18000
        with cycles.state_for(self.service, 42, self.row, self.now) as state:
            state["sample"] = [self.now, 100, 100, self.now+18000, self.now+604800, 0, None]
        await self.tick()
        await self.tick()
        self.b.once.assert_awaited_once()

    def test_reset_override_requires_confirmed_previous_turn_and_both_windows(self):
        state = dict(cycle_check=["done", self.now+5000],
                     cycle_log=[dict(at=self.now-900, result="pending")],
                     history=[[self.now-300, 0, self.now+86400, 30]],
                     resets=[dict(at=self.now, since=self.now-300, kinds=["early"],
                                  before=[30,0,0], after=[100,100,0])])
        self.assertTrue(cycles.recheck(state, self.now))
        self.assertFalse(cycles.reserve(state, self.now))
        state["cycle_log"][0]["result"] = "done"
        state["resets"][0]["after"][0] = 99
        self.assertFalse(cycles.reserve(state, self.now))
        state["resets"][0]["after"][0] = 100
        self.assertTrue(cycles.reserve(state, self.now))
        self.assertFalse(cycles.recheck(state, self.now+1))
        self.assertFalse(cycles.reserve(state, self.now+1))

    async def test_timeout_is_reserved_and_not_replayed(self):
        self.change("start")
        self.b.once.side_effect = TimeoutError
        self.assertIn("sem confirmação", await self.tick())
        self.now += 1200
        await self.tick()
        self.b.once.assert_awaited_once()
        self.assertEqual(cycles.overview(self.service, 42, [self.row], [])[1][0]["result"], "pending")

    async def test_paused_between_samples(self):
        self.change("start")
        self.b.prepare.side_effect = lambda path: self.change("pause")
        await self.tick()
        self.b.once.assert_not_awaited()

    async def test_future_grant_and_exclusion_survive_reactivation(self):
        self.change("start")
        self.assertEqual(self.read()[3], [self.row])
        self.service.route = self.service.session = None
        await self.service.permission(42, self.service.routes(42)[0], True)
        self.assertEqual(len(self.read()[3]), 2)
        self.change("remove", self.row)
        self.change("pause")
        self.change("start")
        self.assertNotIn(self.row, self.read()[3])
        self.change("add", self.row)
        self.assertIn(self.row, self.read()[3])

    async def test_manual_round_trip_and_future_grants(self):
        self.change("start")
        self.change("manual")
        self.assertTrue(self.read()[0])
        self.service.route = self.service.session = None
        await self.service.permission(42, self.service.routes(42)[0], True)
        self.assertEqual(self.read()[3], [self.row])
        self.change("auto")
        self.assertEqual(self.read()[3], [self.row])
        self.change("add", self.read()[2][0])
        self.change("manual")
        self.change("pause")
        self.change("auto")
        self.assertFalse(self.read()[0])
        self.assertEqual(len(self.read()[3]), 2)

    async def test_legacy_selected_account_stays_manual(self):
        from core.telegram_settings import preferences, _save
        from core.usage_profiles import read_catalog, write_catalog
        catalog = read_catalog(self.gate, 42, self.scope)
        catalog[self.row.tag]["cycle_project"] = self.row.project_key
        write_catalog(self.gate, 42, self.scope, catalog)
        prefs = preferences(self.gate, 42, self.scope)
        prefs["cycles"] = {self.row.project_key: dict(enabled=True, hours="08:00 23:00 17")}
        _save(self.gate, 42, self.scope, prefs)
        self.assertEqual(self.read()[3:5], ([self.row], True))
        self.assertTrue(self.read()[0])
        self.change("auto")
        self.assertEqual(self.read()[3:5], ([self.row], False))

    async def test_manual_plan_requires_global_consent(self):
        from core.telegram_settings import preferences, _save
        prefs = preferences(self.gate, 42, self.scope)
        prefs["cycles"] = {self.row.project_key: dict(enabled=True, hours="08:00 23:00 17")}
        _save(self.gate, 42, self.scope, prefs)
        self.assertEqual(self.read()[:2], (False, "08:00 23:00 17"))
        self.assertFalse(self.read()[3])
        self.change("add", self.row)
        self.change("start")
        self.assertTrue(self.read()[0])

    async def test_reauthorization_preserves_exclusion(self):
        self.change("remove", self.row)
        self.service.route = self.service.session = None
        await self.service.permission(42, self.row, False)
        await self.service.permission(42, self.service.routes(42)[1], True)
        self.assertFalse(self.read()[3])

    async def test_scheduler_private_summary_and_single_attempt(self):
        from types import SimpleNamespace
        from bot.cycle_panel import poll
        app = SimpleNamespace(bot_data={"desktop": self.service}, running=True, bot=object())
        with patch("bot.cycle_panel.send_panel", new_callable=AsyncMock) as notify:
            await poll(app)
            self.b.once.assert_not_awaited()
            self.change("start")
            await poll(app)
            await poll(app)
            self.b.once.assert_awaited_once()
            notify.assert_not_awaited()
            self.now += 86400
            self.short["resetsAt"] = self.now + 3600
            await poll(app)
            await poll(app)
            notify.assert_awaited_once()
            self.assertEqual(notify.await_args.kwargs["chat_id"], 42)
            self.assertIn("47", notify.await_args.args[1])
            self.assertNotIn("@", notify.await_args.args[1])

    async def test_fixed_at_full_balance_is_not_idle(self):
        self.change("start")
        async def active(seconds):
            self.now += seconds
        with patch("core.cycles.asyncio.sleep", active):
            await self.tick()
        self.b.once.assert_not_awaited()

    async def test_automatic_lock_loss_does_not_send(self):
        self.change("start")
        self.b.prepare.side_effect = lambda path: self.gate.unpair()
        with self.assertRaises(DesktopError):
            await self.tick()
        self.b.once.assert_not_awaited()

    async def test_budget_90_days_and_pending_marker(self):
        with cycles.state_for(self.service, 42, self.row, self.now) as state:
            self.assertTrue(cycles.reserve(state, self.now))
            self.assertFalse(cycles.reserve(state, self.now + 60))
        self.now += 91 * 86400
        self.assertFalse(cycles.overview(self.service, 42, [self.row], [])[1])

    async def test_other_account_receipt_does_not_block_cycle(self):
        self.change("start")
        receipt = self.service.outbox.reserve("original", "other")
        await self.tick()
        self.b.once.assert_awaited_once()
        self.assertEqual(self.service.outbox.pending("original"), receipt)
        self.assertTrue(self.service.outbox.busy())
        self.assertFalse(self.service.outbox.busy_for(self.row.tag))
        self.assertTrue(self.service.outbox.busy_for("other"))

    async def test_receipt_arriving_during_probe_blocks_attempt(self):
        self.change("start")
        self.b.prepare.side_effect = lambda *_: self.service.outbox.reserve("original", self.row.tag)
        await self.tick()
        self.b.once.assert_not_awaited()
        lines, log = cycles.overview(self.service, 42, [self.row], [self.row])
        self.assertIn("Recibo pendente", lines[0])
        self.assertFalse(log)

    async def test_natural_start_and_pending_receipt(self):
        self.change("start")
        receipt = self.service.outbox.reserve("original", self.row.tag)
        await self.tick()
        self.b.prepare.assert_not_awaited()
        self.service.outbox.finish(receipt)
        self.short["resetsAt"] -= 60
        await self.tick()
        self.b.once.assert_not_awaited()


@unittest.skipUnless(os.environ.get("TELECODEAI_CODEX_INTEGRATION") == "1", "requer Codex e loopback")
class Ephemeral(unittest.IsolatedAsyncioTestCase):
    async def test_offline_empty_single_turn(self):
        calls = []
        def reply(n, message):
            message["content"][0]["text"] = "OK"
            return message
        def opts(home):
            cmd, env = process_options(home)
            restrict(cmd)
            return cmd, env
        http, port = await serve_model(calls, reply=reply)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
            home = Path(temp)
            cwd = home / "empty"
            cwd.mkdir()
            (home/"config.toml").write_text('model_provider="localtest"\n[model_providers.localtest]\n'
                'name="Test"\nwire_api="responses"\n'
                f'base_url="http://127.0.0.1:{port}/v1"\nrequest_max_retries=0\nstream_max_retries=0\n')
            async with http, asyncio.timeout(45):
                with patch("core.usage_rpc.process_options", opts):
                    async with run_profile(home, CycleRPC) as rpc:
                        original = rpc._request
                        async def request(method, params):
                            if method == "model/list":
                                return {"data": [dict(model=MODEL, supportedReasoningEfforts=[dict(reasoningEffort="low")])]}
                            result = await original(method, params)
                            if method == "thread/start":
                                self.assertEqual(result["modelProvider"], "localtest")
                                result["modelProvider"] = result["thread"]["modelProvider"] = "openai"
                            return result
                        rpc._request = request
                        await rpc.prepare(cwd)
                        self.assertTrue(await rpc.once())
                        self.assertEqual(rpc.tokens, 130)
                        with self.assertRaises(DesktopError):
                            await rpc.once()
            self.assertEqual(len(calls), 1)
            self.assertFalse(json.loads(calls[0]).get("tools"))
            self.assertFalse(list(home.rglob("rollout-*.jsonl")))
