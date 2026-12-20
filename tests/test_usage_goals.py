from datetime import datetime, timedelta
import unittest

from core.limit_display import availability
from core.usage_goals import Goal, daily_goals, goal_summary, recent


class Goals(unittest.TestCase):
    def test_telegram_pace_and_capacity(self):
        from bot.limit_cards import pace_line, limit_card
        from bot.telegram_rich import limits_html
        from core.usage_goals import window_share
        data = dict(rateLimits=dict(primary=dict(windowDurationMins=300, usedPercent=0, resetsAt=18000),
                                    secondary=dict(windowDurationMins=10080, usedPercent=40, resetsAt=360000)))
        def status(rate, hours=60):
            return availability(data, 0, target=hours*3600, actual=(rate, 12))
        self.assertIn("────●──── 🟢 1× · ideal", pace_line(status(1)))
        self.assertIn("───●┼──── 🟡 0,75× · +20h", pace_line(status(.75)))
        self.assertIn("🟠 1,5× · −20h", pace_line(status(1.5)))
        self.assertIn("parado", pace_line(status(0)))
        blocked = status(5, 12)
        self.assertEqual(blocked.goal.minimum_left, 15)
        self.assertIn("🔴 1× · +6h", pace_line(blocked))
        card = limit_card(blocked, 0, compact=True)
        self.assertIn("Sobra mínima estimada · 15 pp", card)
        self.assertIn("<code>────●────</code>", limits_html(card))
        from bot.desktop_usage import pages
        from bot.telegram_rich import EXPAND
        for detailed in (False, True):
            page, = pages(["Teste\nSessão de limites\n..."], rows=[("tag", blocked, 0)], detailed=detailed)
            self.assertEqual(page.count("────●────"), 1)
            self.assertIn("────●────", page.partition(EXPAND)[0])
        self.assertEqual(blocked.goal.projected(12*3600, 5), 40)
        self.assertEqual(blocked.goal.projected(18*3600, 5), 60)
        self.assertEqual(status(5, 10).goal.minimum_left, 30)
        self.assertIn("Aguardando histórico", pace_line(availability(data, 0, target=36000)))
        points = [[i*900, 100-i*5, 360000, 100-i*25] for i in range(5)]
        resets = {str(p[0]): 18000 for p in points}
        self.assertEqual(window_share(points, resets), 20)
        resets["3600"] = 19000
        self.assertEqual(window_share(points, resets), 15)

    def test_pause_deadline_and_cap(self):
        status = availability(dict(rateLimits=dict(
            primary=dict(windowDurationMins=300, usedPercent=100, resetsAt=7200),
            secondary=dict(windowDurationMins=10080, usedPercent=40, resetsAt=86400))),
            0, target=50400, hours_full=50, actual=(3, 4))
        goal = status.goal
        self.assertEqual(goal.rate, 5)
        self.assertEqual(goal.left, 36)
        self.assertEqual([goal.amount(t*3600) for t in (1,5,24,48)], [0,15,60,60])
        self.assertIn("2 pp/h abaixo", status.text)
        self.assertIn("Sobra prevista no prazo · 36 pp", status.text)
        rows = [(None, status)]
        summary = goal_summary([("Todas", rows*2), ("Projeto", rows)], 0)
        self.assertIn("Real · 6 de 10 pp/h · 2/2 medidas", summary)
        self.assertIn("Próximas 24h · 60 pp", summary)

    def test_no_time_or_data(self):
        goal = Goal(45, 3601, 3600, 2, None)
        self.assertIsNone(goal.rate)
        self.assertEqual(goal.left, 45)
        self.assertEqual(goal.amount(86400), 0)
        self.assertIsNone(recent([[0,50,86400],[3600,48,86400]], 3600))

    def test_measured_ignores_refill_reset_gaps_and_old_data(self):
        points = [[0,100,170000],[7200,60,170000],[90000,50,170000],
                  [97200,46,170000],[98000,70,170000],[99000,30,180000]]
        self.assertEqual(recent(points, 99000), (2,2))
        self.assertEqual(recent([[0,50,86400],[7200,50,86400]], 7200), (0,2))

    def test_chart_midnight_and_old_samples(self):
        day = datetime(2026,12,10,23)
        t = day.timestamp()
        dates = [day.date()+timedelta(days=i) for i in range(3)]
        history = {"a":[[t,48,t+86400],[t+7200,40,t+86400]]}
        self.assertEqual(daily_goals(history, {}, ["a"], dates), [None]*3)
        self.assertEqual(daily_goals(history, {"a":[[t,t,t+86400]]}, ["a"], dates),
                         [[2,4],[2,4],None])
