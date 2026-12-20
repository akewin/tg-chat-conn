"""Previsão local e edição integral no privado, sem Codex nem Telegram reais."""
from datetime import datetime
import time
import unittest
from unittest.mock import patch

from bot.limit_cards import limit_card
from core.limit_display import availability

import test_desktop_menu as menu
from bot.desktop_alerts import Alerts
from core.consumption import FORMAT, configure, current, estimate, observed, parse
from core.desktop_rpc import DesktopError
from core.usage_profiles import account_emails, list_accounts, read_catalog, write_catalog


class Consumption(unittest.IsolatedAsyncioTestCase):
    channel = menu.TelegramMenu.channel
    prepare = menu.TelegramMenu.prepare
    command = menu.TelegramMenu.command
    click = menu.TelegramMenu.click
    keys = staticmethod(menu.TelegramMenu.keys)
    enable_switch = menu.TelegramMenu.enable_switch
    enter = menu.TelegramMenu.enter

    async def asyncSetUp(self):
        await menu.TelegramMenu.asyncSetUp(self)
        self.ctx.application.bot = self.bot
        self.args = self.gate, 42, self.scope
        self.row = self.accounts[1]

    async def options(self):
        options = await self.click(self.keys(await self.command("/accounts"))["⚙️ Opções de contas"])
        page = await self.click(self.keys(options)["🎯 Prazos de consumo"])
        return self.keys(await self.click(next(v for k, v in self.keys(page).items() if "Business" in k)))

    async def test_global_forecast_private_confirmation_and_removal(self):
        from core import reset_plan
        async def menu_page():
            options = await self.click(self.keys(await self.command("/accounts"))["⚙️ Opções de contas"])
            page = await self.click(self.keys(options)["🎯 Prazos de consumo"])
            return await self.click(self.keys(page)["🌐 Reset geral"])
        page = await menu_page()
        await self.click(self.keys(page)["📅 Definir previsão"])
        pending = await self.command("Reset landing tomorrow by 4pm PST")
        self.assertIn("PST", pending.args[0])
        self.assertIn("Horário local do PC", pending.args[0])
        await self.click(self.keys(pending)["Cancelar"])
        self.assertIsNone(reset_plan.read(*self.args))
        await self.click(self.keys(await menu_page())["📅 Definir previsão"])
        stamp = (int(time.time()) // 60 + 240) * 60
        text = time.strftime(FORMAT + " UTC", time.gmtime(stamp))
        review = await self.command(text)
        self.assertIsNone(reset_plan.read(*self.args))
        review = await self.click(self.keys(review)["Antecipar 60 min"])
        self.assertIn(reset_plan.label(stamp-3600), review.args[0])
        await self.click(self.keys(review)["✅ Aplicar a todas"])
        event = reset_plan.read(*self.args)
        self.assertEqual(event["target"], stamp-3600)
        with self.assertRaises(DesktopError):
            reset_plan.save(*self.args, None, stamp)
        page = await self.click(self.keys(await menu_page())["Remover previsão"])
        self.assertEqual(reset_plan.read(*self.args), event)
        await self.click(self.keys(page)["Confirmar remoção"])
        self.assertIsNone(reset_plan.read(*self.args))
        self.b.start_turn.assert_not_called()

    def test_pacific_forecasts(self):
        from core.reset_plan import interpret, parse_time
        from datetime import timezone
        def utc(month, day, hour=0):
            return datetime(2026, month, day, hour, tzinfo=timezone.utc).timestamp()
        now = utc(12, 19, 2)  # Ainda é dia 18 no Pacífico.
        for phrase in ("Reset landing tomorrow by 4pm PST.", "amanhã às 16h PT",
                       "19/12/2026 16:00 PST", "December 19, 2026 at 4 PM PT"):
            self.assertEqual(parse_time(phrase, now), utc(12, 20))
        self.assertEqual(parse_time("hoje às 7pm PST", now), utc(12, 19, 3))
        self.assertEqual(parse_time("today at 12pm PDT", utc(7, 1, 9)), utc(7, 1, 19))
        self.assertEqual(parse_time("tomorrow at 12am PT", utc(7, 1, 9)), utc(7, 2, 7))
        text = ("⚠️ 93% chance of a Codex reset by Dec 20, 00:00 UTC\n"
                "Reset landing tomorrow by 4pm PST. Merry GPT-6.3 Astra. https://example.pt/")
        stamp, source = interpret(text, utc(12, 19, 18))
        self.assertEqual(stamp, utc(12, 20))
        self.assertIn("data explícita", source)
        self.assertNotIn("https", source)
        for invalid in ("08/03/2026 02:30 PT", "01/11/2026 01:30 PT", "today by 13pm PDT",
                        "tomorrow at 4pm PST or today at 4pm PT", "today at 4pm UTC+3"):
            with self.assertRaises(DesktopError):
                parse_time(invalid, utc(1, 1, 9))

    def test_announcement_parser(self):
        from core.reset_plan import parse_time
        from datetime import timezone
        stamp = datetime(2026,12,20,tzinfo=timezone.utc).timestamp()
        text = "⚠️ 93% chance of a Codex reset by Dec 20, 00:00 UTC\nhttps://example.invalid"
        self.assertEqual(parse_time(text, stamp-7200), stamp)
        self.assertEqual(parse_time("20/12/2026 00:00 UTC", stamp-7200), stamp)
        self.assertEqual(parse_time("Codex reset by Jan 1, 00:00 UTC", stamp+11*86400), stamp+12*86400)
        for invalid in (text+text, "https://example.invalid", "tomorrow by 4pm EST", "35/12/2026 12:00"):
            with self.assertRaises(DesktopError):
                parse_time(invalid, stamp-7200)
        with self.assertRaises(DesktopError):
            parse_time(text, stamp)

    async def test_exhaustion_uses_forecast_time_not_margin_or_personal_deadline(self):
        from core import reset_plan
        from core.limit_display import exhausted_countdown
        now = int(time.time()) + 2
        configure(*self.args, self.row, None, "fixed", datetime.fromtimestamp(now+900).strftime(FORMAT))
        reset_plan.save(*self.args, None, now+7200, 60)
        bucket = self.b.data["rateLimitsByLimitId"]["codex"]
        bucket["primary"].update(usedPercent=100, resetsAt=now+172800)
        bucket["secondary"].update(usedPercent=100, resetsAt=now+9000)
        def read():
            return observed(*self.args, self.row.tag, self.b.data, now)
        status = read()
        self.assertEqual(status.remaining[2], "2d · 🌐? 2h")
        for text in (status.compact, status.text, limit_card(status, now), exhausted_countdown(status, now)):
            self.assertIn("2d", text)
            self.assertIn("Possível reset global em 2h", text)
            self.assertNotIn("2h 30min", text)
        bucket["primary"]["resetsAt"] = now+3600
        self.assertNotIn("global", read().text)
        bucket["primary"]["usedPercent"] = 20
        self.assertEqual(exhausted_countdown(read(), now), "⏳ 5h · renova em 2h 30min")

    async def test_shared_target_priority_renewals_and_fallback(self):
        from core import reset_plan
        now = int(time.time()) + 5
        first, second = self.accounts[:2]
        own = configure(*self.args, first, None, "fixed", datetime.fromtimestamp(now+1800).strftime(FORMAT))
        recurring = configure(*self.args, second, None, "lead", "24")
        forecast = reset_plan.save(*self.args, None, now+7200, 30)
        bucket = self.b.data["rateLimitsByLimitId"]["codex"]
        week, short = bucket["primary"], bucket["secondary"]
        week.update(resetsAt=now+4*86400, usedPercent=70)
        short.update(resetsAt=now+120, usedPercent=70)
        def read(row, delta):
            return observed(*self.args, row.tag, self.b.data, now+delta)
        self.assertEqual(read(first, 1).target, own[1])
        self.assertEqual(read(second, 1).target, forecast["target"])
        short.update(resetsAt=now+18120, usedPercent=0)
        self.assertEqual(read(second, 150).target, forecast["target"])
        self.assertEqual(read(first, 150).target, own[1])
        week.update(usedPercent=0)
        self.assertEqual(read(second, 200).target, week["resetsAt"]-86400)
        week.update(usedPercent=70)
        configure(*self.args, first, own, "off", "")
        self.assertEqual(read(first, 250).target, forecast["target"])
        self.assertTrue(read(first, 5500).overdue)
        self.assertEqual(read(first, 7200).target, week["resetsAt"])
        self.assertEqual(current(*self.args, second.tag), recurring)
        self.assertIsNone(current(*self.args, first.tag))

    async def test_forecast_removal_suppresses_stale_alert_and_margin_is_bounded(self):
        from core import reset_plan
        from core.consumption import risk_notice
        now = int(time.time())
        with self.assertRaises(DesktopError):
            reset_plan.save(*self.args, None, now+900, 30)
        event = reset_plan.save(*self.args, None, now+900)
        status = observed(*self.args, self.row.tag, self.b.data, now+1)
        self.assertTrue(risk_notice(*self.args, self.row.tag, status))
        reset_plan.save(*self.args, event, None)
        self.assertFalse(risk_notice(*self.args, self.row.tag, status))

    async def test_only_telegram(self):
        await self.click((await self.options())["📅 Data fixa"])
        stamp = datetime.fromtimestamp(time.time() + 7200).strftime(FORMAT)
        self.assertIn(stamp, (await self.command(stamp)).args[0])
        self.assertEqual(current(*self.args, self.row.tag), parse("fixed", stamp, time.time()))
        await self.click((await self.options())["🔁 Antecipação recorrente"])
        self.assertIn("24h antes", (await self.command("24")).args[0])
        self.assertEqual(current(*self.args, self.row.tag), ["lead", 24])
        self.assertIsNone(current(*self.args, self.accounts[0].tag))
        await self.click((await self.options())["Remover prazo"])
        self.assertIsNone(current(*self.args, self.row.tag))
        self.b.start_turn.assert_not_called()

    async def test_stale_cancel_and_validation(self):
        for value in ("168", "-1", "0", "x"):
            with self.assertRaises(DesktopError):
                parse("lead", value, 0)
        with self.assertRaises(DesktopError):
            parse("fixed", "30/02/2030 20:00", time.time())
        prompt = await self.click((await self.options())["📅 Data fixa"])
        await self.click(self.keys(prompt)["Cancelar"])
        self.assertNotIn("editing_deadline", self.ctx.user_data)
        await self.click((await self.options())["🔁 Antecipação recorrente"])
        configure(*self.args, self.row, None, "lead", "10")
        self.assertIn("Nada alterado", (await self.command("20")).args[0])
        self.assertEqual(current(*self.args, self.row.tag), ["lead", 10])
        self.b.start_turn.assert_not_called()

    async def test_alert_once_even_on_restart(self):
        configure(*self.args, self.row, None, "lead", "24")
        notices = []
        self.data["capacity_notice"] = notices.append
        for _ in range(2):
            monitor = self.data["alerts"] = Alerts(self.ctx.application)
            await monitor.quotas(42, self.scope)
            await monitor.deliver(42, self.scope)
        self.bot.send_message.assert_awaited_once()
        msg = self.bot.send_message.await_args.kwargs
        self.assertTrue(msg["protect_content"])
        self.assertEqual(msg["chat_id"], 42)
        self.assertIn("Risco", msg["text"])
        self.assertIn("Sobra estimada", msg["text"])
        self.assertEqual(len(notices), 1)
        self.assertRegex(notices[0], r"^SURPLUS\|[0-9]+$")
        self.assertNotIn("@", msg["text"])

    async def test_cancel_pending_alert(self):
        plan = configure(*self.args, self.row, None, "lead", "24")
        monitor = self.data["alerts"] = Alerts(self.ctx.application)
        await monitor.quotas(42, self.scope)
        self.assertTrue(monitor.pending)
        configure(*self.args, self.row, plan, "off", "")
        await monitor.deliver(42, self.scope)
        self.bot.send_message.assert_not_called()

    async def test_priority_and_switch(self):
        catalog = read_catalog(*self.args)
        server = self.sessions["3"*32] = menu.fixtures.Server("B", self.root)
        server.user = "seat-3"
        identity = await menu.fixtures.login(server)
        tag = menu.fixtures.identify(self.gate, 42, identity)
        catalog[tag] = dict(profile="3"*32, label=identity.label, kind=identity.workspace_type)
        write_catalog(*self.args, catalog)
        await self.service.permission(42, self.service.routes(42)[2], True)
        configure(*self.args, list_accounts(*self.args)[2], None, "lead", "24")
        page = await self.enable_switch()
        self.assertIn("Próxima conta · Conta 3", page.args[0])
        self.assertEqual(self.service.route.number, 2)
        self.b.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 100
        await self.enter()
        await self.command("novo")
        self.assertEqual(self.service.route.number, 3)

    def fixed(self):
        now = int(time.time())
        date = datetime.fromtimestamp(now + 120).strftime(FORMAT)
        plan = configure(*self.args, self.row, None, "fixed", date)
        return now, plan, self.b.data["rateLimitsByLimitId"]["codex"]

    async def test_overdue_until_weekly_zero_even_when_five_hours_exhausted(self):
        now, plan, bucket = self.fixed()
        due = plan[1]
        bucket["primary"]["usedPercent"] = 95
        bucket["secondary"]["usedPercent"] = 100
        def read(t):
            return observed(*self.args, self.row.tag, self.b.data, t)
        self.assertFalse(read(now).overdue)
        with patch("time.time", return_value=due):
            self.assertEqual(current(*self.args, self.row.tag), plan)
            blocked = read(due)
            self.assertTrue(blocked.overdue)
            self.assertFalse(blocked.eligible)
            for text in (blocked.text, blocked.compact, limit_card(blocked, due, compact=True)):
                self.assertIn("Prazo vencido", text)
                self.assertIn("5%", text)
            self.assertIn(datetime.fromtimestamp(due).strftime("%d/%m %H:%M"), limit_card(blocked, due))
            bucket["secondary"]["usedPercent"] = 6
            bucket["primary"]["usedPercent"] = 97
            ready = read(due + 1)
            self.assertTrue(ready.eligible)
            self.assertEqual(ready.target, due)
            competing = availability(self.b.data, due + 1, target=due + 2, hours_full=168)
            self.assertLess(ready.priority, competing.priority)
            self.assertGreater(blocked.priority, competing.priority)
            self.b.data["ordinaryUsageAllowed"] = False
            self.assertFalse(read(due + 2).eligible)
            bucket["primary"]["usedPercent"] = 100
            self.assertFalse(read(due + 3).overdue)
            self.assertIsNone(current(*self.args, self.row.tag))

    async def test_distinct_risk_and_overdue_alerts_across_restarts(self):
        now, plan, _ = self.fixed()
        notices = []
        self.data["capacity_notice"] = notices.append
        for t in (now, plan[1], plan[1] + 5):
            with patch("time.time", return_value=t):
                monitor = self.data["alerts"] = Alerts(self.ctx.application)
                await monitor.quotas(42, self.scope)
                await monitor.deliver(42, self.scope)
        self.assertEqual(self.bot.send_message.await_count, 2)
        self.assertEqual(len(notices), 2)
        self.assertTrue(notices[0].startswith("SURPLUS|"))
        self.assertEqual(notices[1], "OVERDUE|2500")
        first, second = self.bot.send_message.await_args_list
        self.assertIn("Risco", first.kwargs["text"])
        self.assertIn("Prazo de consumo vencido", second.kwargs["text"])
        self.assertIn("25%", second.kwargs["text"])
        self.assertEqual(second.kwargs["chat_id"], 42)
        self.b.start_turn.assert_not_called()

    async def test_overdue_five_hour_block_alert_and_cache_boundary(self):
        now, plan, bucket = self.fixed()
        bucket["secondary"]["usedPercent"] = 100
        cache, limits = {}, {}
        async def panel(t):
            with patch("time.time", return_value=t):
                await account_emails(*self.args, self.accounts, {self.row.tag},
                                     limits=limits, display_cache=cache)
                return limits[self.row.tag]
        self.assertFalse((await panel(plan[1] - 1)).overdue)
        refreshed = await panel(plan[1])
        self.assertTrue(refreshed.overdue)
        self.assertIs(await panel(plan[1] + 1), refreshed)
        with patch("time.time", return_value=plan[1] + 2):
            monitor = self.data["alerts"] = Alerts(self.ctx.application)
            await monitor.quotas(42, self.scope)
            await monitor.deliver(42, self.scope)
            self.assertIn("Aguarde a renovação das 5h", self.bot.send_message.await_args.kwargs["text"])

    async def test_legacy_recovery_requires_exact_date_same_account_and_cycle(self):
        now, plan, bucket = self.fixed()
        observed(*self.args, self.row.tag, self.b.data, now)
        date = datetime.fromtimestamp(plan[1]).strftime(FORMAT)
        with patch("time.time", return_value=plan[1] + 950):
            # Simula o estado assinado de versões que descartavam a data.
            configure(*self.args, self.row, plan, "off", "")
            status = observed(*self.args, self.row.tag, self.b.data, time.time())
            self.assertFalse(status.overdue)
            with self.assertRaises(DesktopError):
                configure(*self.args, self.accounts[0], None, "fixed", date)
            with self.assertRaises(DesktopError):
                configure(*self.args, self.row, None, "fixed", datetime.fromtimestamp(now).strftime(FORMAT))
            self.assertEqual(configure(*self.args, self.row, None, "fixed", date), plan)
            self.assertTrue(observed(*self.args, self.row.tag, self.b.data, time.time()).overdue)
            configure(*self.args, self.row, plan, "off", "")
            self.assertIsNone(current(*self.args, self.row.tag))
        with patch("time.time", return_value=bucket["primary"]["resetsAt"]):
            with self.assertRaises(DesktopError):
                configure(*self.args, self.row, None, "fixed", date)

    async def test_overdue_expires_at_weekly_boundary_without_new_sample(self):
        now, plan, bucket = self.fixed()
        observed(*self.args, self.row.tag, self.b.data, now)
        with patch("time.time", return_value=bucket["primary"]["resetsAt"]):
            self.assertIsNone(current(*self.args, self.row.tag))

    async def test_fixed_survives_zero_and_early_global_reset(self):
        from core import reset_plan
        now = int(time.time()) + 5
        date = datetime.fromtimestamp(now + 86400).strftime(FORMAT)
        own = configure(*self.args, self.row, None, "fixed", date)
        week = self.b.data["rateLimitsByLimitId"]["codex"]["primary"]
        week.update(resetsAt=now + 4*86400, usedPercent=100)

        def read(delta):
            return observed(*self.args, self.row.tag, self.b.data, now + delta)

        self.assertFalse(read(0).eligible)
        self.assertEqual(current(*self.args, self.row.tag), own)
        forecast = reset_plan.save(*self.args, None, now + 7200, 30)
        self.assertEqual(read(60).target, forecast["target"])
        week.update(resetsAt=now + 7*86400, usedPercent=0)
        self.assertEqual(read(120).target, own[1])
        self.assertEqual(read(130).target, own[1])
        self.assertEqual(read(7300).target, own[1])
        self.assertEqual(current(*self.args, self.row.tag), own)

    async def test_reserved_switch_and_alerts(self):
        from core import weekly_reserve as reserve
        await self.enable_switch()
        reserve.change(*self.args, {}, "toggle")
        now = int(time.time())
        bucket = self.b.data["rateLimitsByLimitId"]["codex"]
        bucket["primary"].update(usedPercent=98, resetsAt=now+9*3600)
        bucket["secondary"].update(usedPercent=10, resetsAt=now+5*3600)
        notices = []
        self.data["capacity_notice"] = notices.append
        for _ in range(2):
            monitor = self.data["alerts"] = Alerts(self.ctx.application)
            await monitor.quotas(42, self.scope)
        self.assertEqual(notices.count("RESERVED"), 1)
        self.assertTrue(any("Conta reservada" in c.kwargs["text"] for c in self.bot.send_message.await_args_list))
        await self.enter()
        reply = await self.command("texto privado")
        self.assertIn("Reserva semanal atingida", reply.args[0])
        self.assertEqual(self.service.route.number, 1)
        self.b.start_turn.assert_not_called()
        bucket["primary"]["resetsAt"] = now + 3600
        await monitor.quotas(42, self.scope)
        self.assertIn("RELEASED", notices)

    async def test_reserve_aggregate_and_early_deadline(self):
        from core import weekly_reserve as reserve, reset_plan
        reserve.change(*self.args, {}, "set", None, 12)
        reserve.change(*self.args, reserve.settings(*self.args), "toggle")
        now = int(time.time())
        bucket = self.b.data["rateLimitsByLimitId"]["codex"]
        bucket["primary"].update(usedPercent=80, resetsAt=now+9*3600)
        bucket["secondary"].update(usedPercent=10, resetsAt=now+5*3600)
        def read(row):
            return observed(*self.args, row.tag, self.b.data, now)
        self.assertEqual(read(self.row).reserved, 12)
        self.assertEqual(read(self.accounts[0]).reserved, 6)
        self.assertEqual(read(self.row).reserved, 6)
        reset_plan.save(*self.args, None, now+4500)
        self.assertEqual(read(self.row).reserved, 0)
        self.assertIn("última janela", read(self.row).reserve_note)

    async def test_weekly_reserve(self):
        from core import weekly_reserve as reserve
        now = int(time.time())
        opts = await self.click(self.keys(await self.command("/accounts"))["⚙️ Opções de contas"])
        page = await self.click(self.keys(opts)["❄️ Reserva semanal"])
        confirm = await self.click(self.keys(page)["Ativar reserva"])
        self.assertFalse(reserve.settings(*self.args))
        page = await self.click(self.keys(confirm)["✅ Confirmar"])
        cfg = reserve.settings(*self.args)
        self.assertEqual(reserve.percent(cfg, self.row.tag), 3)
        with self.assertRaises(DesktopError):
            reserve.change(*self.args, {}, "toggle")
        bucket = self.b.data["rateLimitsByLimitId"]["codex"]
        week, short = bucket["primary"], bucket["secondary"]
        week.update(usedPercent=97, resetsAt=now+7*3600)
        short.update(usedPercent=10, resetsAt=now+5*3600)
        def read():
            return observed(*self.args, self.row.tag, self.b.data, now)
        status = read()
        self.assertTrue(status.frozen)
        self.assertFalse(status.eligible)
        self.assertIn("Reserva", limit_card(status, now))
        with self.assertRaises(DesktopError):
            reserve.guard(*self.args, self.row.tag, self.b.data)
        account = next(v for k, v in self.keys(page).items() if "Business" in k)
        detail = await self.click(account)
        confirm = await self.click(self.keys(detail)["🔓 Liberar neste ciclo"])
        self.assertTrue(read().frozen)
        await self.click(self.keys(confirm)["✅ Confirmar"])
        self.assertTrue(read().eligible)
        week.update(resetsAt=now+12*3600)
        self.assertTrue(read().frozen)
        reserve.change(*self.args, reserve.settings(*self.args), "set", self.row.tag, 10)
        self.assertEqual(read().reserved, 3)
        week.update(usedPercent=80)
        self.assertEqual(read().reserved, 6)
        week.update(resetsAt=short["resetsAt"])
        self.assertEqual(read().reserved, 0)
        self.assertTrue(read().eligible)
        self.b.start_turn.assert_not_called()

    async def test_fixed_and_recurring(self):
        now = int(time.time())
        week = self.b.data["rateLimitsByLimitId"]["codex"]["primary"]
        end = week["resetsAt"]
        plan = configure(*self.args, self.row, None, "fixed", datetime.fromtimestamp(end + 600).strftime(FORMAT))
        def read():
            return observed(*self.args, self.row.tag, self.b.data, now)
        self.assertEqual(read().target, end)
        week["resetsAt"] += 604800
        self.assertEqual(read().target, plan[1])
        self.assertEqual(current(*self.args, self.row.tag), plan)
        configure(*self.args, self.row, plan, "lead", "24")
        self.assertEqual(read().target, end + 604800 - 86400)
        week["resetsAt"] = now + 3600
        self.assertIn("vencido", read().risk)

    async def test_tamper(self):
        import sqlite3
        from contextlib import closing
        from core.usage_profiles import catalog_path
        configure(*self.args, self.row, None, "lead", "24")
        path = catalog_path(self.scope).with_suffix(".pace.sqlite")
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE pace SET payload='{}' WHERE tag=?", (self.row.tag,))
        with self.assertRaises(DesktopError):
            current(*self.args, self.row.tag)
        status = observed(*self.args, self.row.tag, self.b.data, time.time())
        self.assertIsNone(status.target)
        self.assertTrue(status.eligible)

    def test_estimate(self):
        state = {}
        for i in range(4):
            result = estimate(state, 100 - 10*i, 604800, i*7200)
        self.assertEqual(result, (20, True))
        self.assertEqual(estimate(state, 99, 604800, 23000), (48, False))
        for i in range(49):
            result = estimate(state, 99, 604800, 23000 + i*900)
        self.assertEqual(result, (144, True))
        self.assertEqual(estimate(state, 80, 1209600, 70000), (48, False))
