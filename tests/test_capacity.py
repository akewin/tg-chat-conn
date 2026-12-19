from datetime import datetime, timedelta
import unittest
from unittest.mock import Mock
from dataclasses import replace

from core.capacity import overview, compact
from core.limit_display import availability
from core.usage_charts import daily_capacity
from core.usage_profiles import UsageAccount
from core.telegram_settings import capacity_threshold
import test_desktop_alerts as alerts


def status(five, week, now=1000, allowed=True):
    return availability(dict(ordinaryUsageAllowed=allowed, rateLimits=dict(
        primary=dict(windowDurationMins=300, usedPercent=100-five, resetsAt=now+3600),
        secondary=dict(windowDurationMins=10080, usedPercent=100-week, resetsAt=now+86400)),
        rateLimitResetCredits=dict(availableCount=1, credits=[dict(status="available", expiresAt=now+7200)])),
        now, hours_full=24, measured=True)


class Capacity(unittest.TestCase):
    def setUp(self):
        self.rows = [UsageAccount(k, None, None, profile_id="test", projects=("project",)) for k in "abcd"]
        self.limits = dict(a=status(100,80), b=status(60,40), c=status(20,0), d=status(0,60))

    def test_held_balance_is_not_spendable_or_consumed(self):
        self.limits["a"] = replace(self.limits["a"], reserved=4)
        out = overview(self.rows, self.limits, "project", {}, 1000)
        self.assertEqual(out["bars"][1], [29, 16, 55])
        self.assertIn("Reserva semanal", out["text"])
        now = datetime.now()
        stamp = int(now.timestamp())
        day = daily_capacity({"a": [[stamp, 80, stamp+3600, 50]]}, ["a"],
                             [now.date()], now, {"a": {str(stamp): 4}})
        self.assertEqual(day, [(1, 50, 80, 4)])

    def test_usable_blocked_spent(self):
        out = overview(self.rows, self.limits, "project", {}, 1000)
        self.assertEqual(out["bars"], [[40,5,55],[30,15,55]])
        self.assertEqual(out["low"], 30)
        for phrase in ("1d 4h 48min", "+5h · 100% / 45%", "+24h · 100% / 100%", "bancados · 4", "Primeiro expira"):
            self.assertIn(phrase, out["text"])
        self.assertIn("45%", compact("abcd", self.limits))

    def test_incomplete_or_revoked(self):
        self.limits.pop("d")
        self.rows[0] = replace(self.rows[0], projects=())
        self.limits["b"] = status(60,40,allowed=False)
        out = overview(self.rows, self.limits, "project", {}, 1000)
        self.assertIsNone(out["low"])
        self.assertEqual(out["bars"][0], [0,60,40])
        self.assertIn("3/4", out["text"])
        self.assertFalse(overview(self.rows, self.limits, "project", {}, 6000)["bars"])

    def test_daily_no_double_count_and_no_zero_fill(self):
        now = datetime(2026,12,1,14)
        t = now.timestamp()
        history = {"a":[[t-50,5,0,10],[t,40,0,60]],"b":[[t,60,0,0]],"c":[[t,50,0,None]]}
        self.assertEqual(daily_capacity(history, history, [now.date()-timedelta(days=1),now.date()], now),
                         [(0,None,None),(2,30,50)])


class LowAlert(unittest.IsolatedAsyncioTestCase):
    channel = alerts.AlertTests.channel
    prepare = alerts.AlertTests.prepare
    command = alerts.AlertTests.command
    click = alerts.AlertTests.click
    keys = staticmethod(alerts.AlertTests.keys)

    async def asyncSetUp(self):
        await alerts.menu.TelegramMenu.asyncSetUp(self)
        self.ctx.application.bot = self.bot
        self.monitor = self.data["alerts"] = alerts.Alerts(self.ctx.application)
        self.monitor.reset((42,self.scope))

    async def test_private_settings_and_rearm(self):
        import time
        page = await self.click("nav:capacity")
        await self.click(self.keys(page)["30%"])
        self.assertEqual(capacity_threshold(self.gate,42,self.scope),30)
        toast = self.data["capacity_notice"] = Mock()
        key = alerts.project_key(self.service.project)
        rows = [replace(a, projects=(key,)) for a in self.accounts]
        self.monitor.due = {a.tag:0 for a in rows}
        async def poll(value):
            limits = {a.tag:status(value,95,time.time()) for a in rows}
            await self.monitor.capacity_alert(42,self.scope,rows,limits,set(limits))
        for value in (25,25,32,29):
            await poll(value)
        toast.assert_called_once()
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.bot.send_message.await_args.kwargs["chat_id"],42)
        await poll(80)
        await poll(20)
        self.assertEqual(toast.call_count,2)
        capacity_threshold(self.gate,42,self.scope,0)
        await poll(5)
        self.assertEqual(toast.call_count,2)
