"""Saldos sintéticos, sem resgate real ou publicação externa."""
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch
import time
import unittest
import test_desktop_menu as menu
from core.reset_history import DEFAULT, observe, prune, claim, gain
from core.consumption import record, observed
from core.usage_charts import render


def sample(f=20, w=10, c=1, soon=18000, end=604800, expiry=90000):
    return SimpleNamespace(remaining=(f,w), resets=(soon,end), credits=c, expiry=expiry)


class Events(unittest.TestCase):
    def test_independent_renewals_and_status(self):
        from bot.reset_panel import renewal_messages
        for balances, kinds, count in [((83,0), ["short"], 1), ((0,72), ["weekly"], 1),
                                       ((83,72), ["short","weekly"], 2)]:
            status = sample(*balances)
            status.eligible = all(balances)
            events = [dict(kinds=kinds)]
            messages = list(renewal_messages("Exemplo", status, events, DEFAULT, (0,0)))
            self.assertEqual(len(messages), count)
            for kind, text in zip(kinds, messages):
                self.assertIn("5h renovado" if kind == "short" else "semanal renovado", text)
                self.assertIn(f"5h · {balances[0]}%", text)
                self.assertIn(f"Semanal · {balances[1]}%", text)
                self.assertIn("Conta disponível" if status.eligible else "Conta indisponível", text)
            self.assertFalse(list(renewal_messages("Exemplo", status, events, (), (0,0))))
            self.assertFalse(list(renewal_messages("Exemplo", status, [], DEFAULT, balances)))

    def test_priority_checks_in_same_second_record_one_renewal(self):
        state = {}
        observe(state, sample(w=0, end=160), 100.1)
        event = observe(state, sample(w=90, end=160), 100.5)
        self.assertEqual(event["kinds"], ["weekly"])
        self.assertEqual(claim(state, 100.6, DEFAULT), [event])
        self.assertIsNone(observe(state, sample(w=0, end=160), 100.2))
        self.assertIsNone(observe(state, sample(w=90, end=160), 101))
        self.assertFalse(claim(state, 102, DEFAULT))

    def test_classification(self):
        for old,new,kind in [
                (sample(),sample(100,100,0),"bank"),
                (sample(),sample(100,100),"early"),
                (sample(soon=200),sample(100),"short"),
                (sample(end=200),sample(w=100),"weekly"),
                (sample(expiry=200),sample(c=0),"expired"),
                (sample(),sample(c=2),"added"),
                (sample(),sample(c=0),"unknown"),
                (sample(expiry=None),sample(100,100,0),"unknown")]:
            state = {}
            self.assertIsNone(observe(state, old, 1))
            event = observe(state, new, 301)
            self.assertIn(kind, event["kinds"])
            self.assertIsNone(observe(state,new,302))
            self.assertIsNone(observe(state,old,300))
            self.assertEqual(len(claim(state,310,DEFAULT)), 1)
            self.assertFalse(claim(state,320,DEFAULT))
            prune(state, 90*86400+302)
            self.assertEqual(state["resets"], [])

    def test_reset_is_not_negative_consumption(self):
        from core.usage_goals import intervals
        history = [[0,100,604800,100], [900,10,604800,10], [1000,100,604800,100], [1900,40,604800,20]]
        self.assertEqual(sum(a[1]-b[1] for a,b in intervals(history)),150)

    def test_daily_marker_requires_early_weekly_gain(self):
        from core.reset_history import probable_weekly_reset, describe
        for before, after, elapsed, expected in (
            (sample(soon=200), sample(100), 300, False),
            (sample(end=200), sample(w=100), 300, False),
            (sample(), sample(100), 300, False),
            (sample(), sample(100,100), 1800, True),
            (sample(), sample(100,100,0), 300, True),
            (sample(end=200), sample(100,100), 300, False),
            (sample(), sample(100,100,0), 1801, False),
            (sample(), sample(100,100,soon=40000), 28800, False),
        ):
            with self.subTest(before=before, after=after, elapsed=elapsed):
                state = {}
                observe(state, before, 1)
                event = observe(state, after, elapsed+1)
                self.assertEqual(probable_weekly_reset(event), expected)
                if elapsed > 1800:
                    self.assertIn("pausa", describe(event))
                    self.assertEqual(event["kinds"], ["unknown"])

    def test_missing_and_long_interval(self):
        state = {}
        observe(state,sample(),1)
        observe(state,sample(f=None),100)
        e = observe(state,sample(100,100,0),3601)
        self.assertEqual(e["kinds"], ["unknown"])
        self.assertEqual(gain(e), 90)
        self.assertFalse(claim(state,5000,DEFAULT))


class Resets(unittest.IsolatedAsyncioTestCase):
    channel = menu.TelegramMenu.channel
    prepare = menu.TelegramMenu.prepare
    command = menu.TelegramMenu.command
    click = menu.TelegramMenu.click
    keys = staticmethod(menu.TelegramMenu.keys)

    async def asyncSetUp(self):
        await menu.TelegramMenu.asyncSetUp(self)
        self.ctx.application.bot = self.bot
        self.tag = self.accounts[1].tag
        self.args = self.gate, 42, self.scope, self.tag
        self.now = int(time.time())
        self.data1 = dict(rateLimits=dict(
            primary=dict(windowDurationMins=300,usedPercent=100,resetsAt=self.now+12000),
            secondary=dict(windowDurationMins=10080,usedPercent=90,resetsAt=self.now+600000)),
            ordinaryUsageAllowed=True,rateLimitResetCredits=dict(availableCount=1,
            credits=[dict(status="available",expiresAt=self.now+70000)]))
        self.before = observed(*self.args,self.data1,self.now-300)
        for item in self.data1["rateLimits"].values():
            item["usedPercent"] = 0
        self.data1["rateLimitResetCredits"] = dict(availableCount=0)
        self.after = observed(*self.args,self.data1,self.now)

    async def test_goals_priority_and_charts(self):
        self.assertFalse(self.before.eligible)
        self.assertTrue(self.after.eligible)
        self.assertLess(self.after.priority,self.before.priority)
        self.assertIsNotNone(self.after.goal)
        with record(*self.args,self.now) as state:
            self.assertEqual(state["points"], [[self.now,100]])
            self.assertEqual(len(state["resets"]),1)
            self.assertEqual([p[1] for p in state["history"]], [10,100])
            for mode in (12,13):
                image = render(dict(now=datetime.fromtimestamp(self.now), labels={"x":"Conta"},
                               rows=[],history={"x":state["history"]},resets={"x":state["resets"]}),mode,"x")
                self.assertTrue(image.startswith(b"\x89PNG"))

    async def test_monitor_and_filters(self):
        from bot.desktop_alerts import Alerts
        monitor = self.data["alerts"] = Alerts(self.ctx.application)
        with patch("bot.reset_panel.send_panel") as send:
            monitor.blocked.add(self.tag)
            await monitor.quotas(42,self.scope)
            send.assert_awaited_once()
            self.assertIn("bancado provável",send.await_args.args[1])
            self.assertIn("Cota disponível novamente",send.await_args.args[1])
            self.assertFalse(any(e == "recovered" for _,e,_ in monitor.pending))
        panel = await self.command("/resets")
        with patch("bot.usage_charts.report",return_value=b"image") as report:
            await self.click(self.keys(panel)["📊 Resets · 90 dias"])
            self.assertEqual(report.call_args.args[-3:],(12,"all",14))
            self.assertIn("90 dias",self.bot.send_photo.await_args.kwargs["caption"])

    async def test_panel_and_alert(self):
        from bot.desktop_alerts import Alerts
        from bot.reset_panel import notify
        panel = await self.command("/resets")
        self.assertIn("Reset bancado provável",panel.args[0])
        options = await self.click(self.keys(panel)["🔔 Configurar avisos"])
        new = await self.click(self.keys(options)["🔔 Renovação de 5h prevista"])
        self.assertIn("🔕 Renovação de 5h prevista",self.keys(new))
        with patch("bot.reset_panel.send_panel") as send:
            for _ in range(2):
                monitor = Alerts(self.ctx.application)
                await notify(monitor,42,self.scope,{self.tag:self.after})
            send.assert_awaited_once()
            self.assertEqual(send.await_args.kwargs["chat_id"],42)
            self.assertTrue(send.await_args.kwargs["protect_content"])
        self.b.start_turn.assert_not_called()
