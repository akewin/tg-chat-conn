"""Exemplos sintéticos de respostas e limites, sem conexão com o Telegram."""
import unittest

from telegram import MessageEntity

from bot.desktop import result_text
from bot.desktop_ui import body_pages, styled
from bot.desktop_usage import pages
from bot.limit_cards import limit_card
from core.limit_display import availability


def labels(body, kind):
    raw = body.text.encode("utf-16-le")
    return [raw[2*start:2*end].decode("utf-16-le") for style, start, end in body.spans if style == kind]


class WeeklyWarning(unittest.TestCase):
    def test_compact_risk_and_native_fallback(self):
        from types import SimpleNamespace
        from bot.desktop_alerts import weekly_warning
        from bot.telegram_rich import content
        from core.usage_goals import Goal
        now = 1800000000
        target = now + 131 * 60
        status = SimpleNamespace(remaining=(95, 3), target=target, forecast_until=target,
                                 goal=Goal(3, now, target, 1.31, (0, 13.45)),
                                 risk="⚠️ Atraso estimado de 7min · ritmo observado")
        text = "🎯 Risco de sobrar saldo semanal\n\n👤 Exemplo · Business\n\n" + weekly_warning(status, now)
        html = content(text)
        visible, details = html.split("<details>")
        self.assertIn("<blockquote>", visible)
        for value in ("0,14 pp", "1,37 pp/h", "0 pp/h", "sem confirmação", "2h 11min"):
            self.assertIn(value, visible)
        self.assertIn("13,45h", details)
        self.assertIn("Em 1h", details)
        self.assertNotIn("Em 5h", text)
        self.assertNotIn("pp/dia", text)
        self.assertIn("Real · 0 pp/h", text)
        self.assertTrue(styled(text)["entities"])
        status.goal = Goal(3, target + 60, target, 1, None)
        self.assertIn("só renova", weekly_warning(status, now))
        status.goal = Goal(3, now, now + 2*86400, 1, None)
        self.assertIn("aguardando", weekly_warning(status, now))
        status.goal = None
        self.assertIn(status.risk, weekly_warning(status, now))


class Answers(unittest.TestCase):
    def test_mobile_results_and_entities(self):
        table = ("| Verificação | Resultado |\n|---|---|\n| Backend | ✅ 199/199 |\n"
                 "| Transferência de 30 filas | ✅ 90 efeitos únicos |\n| 🧭 **Central** | \x6075/75\x60 |\n\nFim")
        text, body = result_text("completed", table)
        self.assertIn("Verificação  →  Resultado\n\n• Backend\n   ✅ 199/199", text)
        self.assertIn("• Transferência de 30 filas\n   ✅ 90 efeitos únicos", text)
        self.assertNotIn("|", text)
        self.assertTrue(text.endswith("75/75\n\nFim"))
        self.assertIn("🧭 Central", labels(body, MessageEntity.BOLD))
        self.assertEqual(labels(body, MessageEntity.CODE), ["75/75"])
        self.assertIsNone(styled(text, body=body)["parse_mode"])

    def test_multi_column_escaped_pipe_and_empty_value(self):
        table = ("Item | Situação | Comando\n:---|:---:|---:\na\\|b | **ok** | \x60x | y\x60\n"
                 "| <b> | | @nome |\n")
        body, = body_pages([("Codex", table)])
        self.assertIn("• a|b\n   Situação · ok\n   Comando · x | y", body.text)
        self.assertIn("• <b>\n   Situação · —\n   Comando · @nome", body.text)
        self.assertEqual(labels(body, MessageEntity.CODE), ["x | y"])

    def test_literal_user_input_code_and_invalid_tables(self):
        table = "| A | B |\n|---|---|\n| um | dois |\n"
        body, = body_pages([("Você", table), ("Codex", "~~~txt\n" + table + "~~~\n")])
        self.assertEqual(body.text.count(table), 2)
        self.assertEqual(labels(body, MessageEntity.PRE), [table])
        for value in ("cat a | grep b\n---\nitem | texto", "a|b\n---|---\na|b|c", "a | b\n--- | texto\n1 | 2"):
            body, = body_pages([("Codex", value)])
            self.assertTrue(body.text.endswith(value))

    def test_pages_keep_rows_intact_and_complete(self):
        table = "Item | Valor\n--- | ---\n" + "".join(f"Teste {n} | 🟢 valor {n}\n" for n in range(135))
        for limit in (96, 3300):
            parts = list(body_pages([("Codex", table)], limit))
            self.assertGreater(len(parts), 1)
            for part in parts:
                self.assertLessEqual(len(part.text.encode("utf-16-le")), 2*limit)
                self.assertLessEqual(len(part.spans), 85)
            for n in range(135):
                self.assertEqual(sum(f"• Teste {n}\n   🟢 valor {n}\n" in p.text for p in parts), 1)


class Limits(unittest.TestCase):
    now = 1800000000

    def status(self, short=100, week=20, target=50):
        data = dict(rateLimits=dict(
            primary=dict(usedPercent=short, windowDurationMins=300, resetsAt=self.now+5400),
            secondary=dict(usedPercent=week, windowDurationMins=10080, resetsAt=self.now+70*3600)),
            rateLimitResetCredits=dict(availableCount=1, credits=[dict(status="available", expiresAt=self.now+7200)]))
        return availability(data, self.now, target=self.now+target*3600, actual=(1.6,14.99))

    def test_blocked_short_shows_week_and_labeled_goals(self):
        card = limit_card(self.status(), self.now)
        self.assertIn("🟠 Limite 5h esgotado", card)
        self.assertIn("📆 Semanal · 80% disponível", card)
        self.assertIn("Resets bancados · 1\n⏰ Expira em 2h", card)
        self.assertIn("A partir da renovação de 5h", card)
        self.assertIn("1h · 0 pp · 0 pp\n5h · 5,77 pp · 5,6 pp", card)
        self.assertIn("Real · 1,6 pp/h · 38,4 pp/dia", card)
        self.assertIn("abaixo da meta", card)
        self.assertIn("Sobra no prazo · 0 pp", card)
        self.assertIn("Estimativa · ", card)
        self.assertIn("Prazo de consumo", card)
        self.assertNotRegex(limit_card(self.status(), self.now, dates=False), r"\d\d/\d\d \d\d:")
        self.assertNotIn("Estimativa · ", limit_card(self.status(), self.now, dates=False))

    def test_status_spaces_notice_limits_model_and_usage(self):
        from unittest.mock import patch
        from bot.limit_cards import status_metrics
        from bot.telegram_rich import content
        with patch("core.prompt_usage.pin_metrics", return_value=("🛠 Modelo <A> · Médio", "119.738.944", "—")):
            metrics = status_metrics(None, 42, "scope", None, "tag")
        text = ("💬 Título\n👤 Conta · Business\n\n📨 Confira o PC.\n\n📊 Limites da conta\n"
                + limit_card(self.status(), self.now, dates=False, compact=True) + "\n\n" + metrics)
        self.assertIn("Médio\n\n📊 Consumo · últimas 24h\nTokens · 119.738.944\nCota semanal usada · —", text)
        html = content(text, limits=True)
        self.assertGreaterEqual(html.count("</p><br><p>"), 4)
        self.assertIn("Modelo &lt;A&gt;", html)
        self.assertIn("119.738.944", html)
        self.assertIn("<code>", html)

    def test_compact_header_compares_identical_windows_without_duplicate_balance(self):
        from bot.desktop_usage import _overview
        from bot.telegram_rich import limits_html, EXPAND
        warning = "⚠️ Pode sobrar saldo semanal em 1 conta."
        summary = _overview({"readings": (7, 7), "bars": [[71.9, 0, 28.1], [47.1, 7.5, 45.4]],
                             "text": "📊 Capacidade geral\n" + warning}, False)
        page, = pages([], True, summary, detailed=False)
        visible = page.partition(EXPAND)[0]
        self.assertIn("Saldo médio · 7 de 7 contas", visible)
        self.assertIn("Disponível · 5h 71,9% · semanal 54,6%", visible)
        self.assertIn("Usável agora · 5h 71,9% · semanal 47,1%", visible)
        self.assertNotIn("tempo até renovar", visible)
        html = limits_html(page).partition("<details>")[0]
        self.assertIn("<th>5h</th><th>Semanal</th>", html)
        self.assertIn("<b>47,1%</b>", html)
        self.assertIn("<td>28,1%</td><td>45,4%</td>", html)
        self.assertIn(warning, html)
        self.assertEqual(_overview({"text": "sem leituras", "bars": []}, False), "sem leituras")

    def test_compact_sections_and_expiry(self):
        from dataclasses import replace
        from bot.telegram_rich import limits_html, EXPAND
        status = self.status(0, target=5)
        page, = pages(["Nome & <A> · Business\nSessão de limites · Só limites\n..."],
                      rows=[("one", status, self.now)], detailed=False)
        summary, extra = page.split(EXPAND)
        self.assertIn("100% · " + "█"*10, summary)
        self.assertIn("Expira em 2h", summary)
        self.assertIn("⚠", summary)
        self.assertIn("Só limites", summary)
        self.assertNotIn("Sessão de limites", page)
        self.assertIn("█"*20, extra)
        self.assertIn("Estimativa", limit_card(self.status(), self.now))
        html = limits_html(page)
        self.assertIn("Nome &amp; &lt;A&gt;", html)
        self.assertIn("<b>100%</b>", html)
        self.assertIn("<summary>Detalhes e metas</summary>", html)
        self.assertEqual(html.count("<details>"), 1)
        details = html.split("<details>")[1]
        self.assertIn("</p><br><p><b>📆 Semanal", details)
        self.assertIn("</p><br><p><b>🎯 Prazo de consumo", details)
        self.assertIn("</p><br><b>🗓 Metas acumuladas</b><table", details)
        self.assertIn("</table><br><p><b>📈 Previsão semanal", details)
        self.assertNotIn("<br><tr>", details)
        empty = replace(self.status(10, 100), credits=0)
        short = limit_card(empty, self.now, compact=True)
        self.assertIn("🔴", short)
        self.assertNotIn("⏳", short)
        self.assertNotIn("Resets bancados", short)
        self.assertIn("0% · " + "░"*10, short)
        unknown = limit_card(availability({}, self.now), self.now, compact=True)
        self.assertNotIn("0%", unknown)
        self.assertIn("⚪", unknown)

    def test_detailed_both_percentages_next_to_bars_and_no_empty_credit(self):
        from dataclasses import replace
        from bot.telegram_rich import limits_html
        status = replace(self.status(0, 16), credits=0, expiry=None)
        page, = pages(["Teste · Business\nSessão de limites\n..."],
                      rows=[("one", status, self.now)], detailed=True)
        html = limits_html(page)
        visible = html.split("<details>")[0]
        for amount in ("100%", "84%"):
            self.assertIn(f"</code> <b>{amount}</b><br>Renova em", visible)
        self.assertNotIn("Resets bancados", html)
        self.assertNotIn("<br><h4>", html)

    def test_many_compact_cards_keep_details_with_the_right_balance(self):
        from bot.telegram_rich import limits_html
        from xml.etree import ElementTree
        rows = [(str(i), self.status(i), self.now) for i in range(1, 25)]
        blocks = ["Mesmo nome · Pessoal\nSessão de limites\n..." for _ in rows]
        parts = list(pages(blocks, rows=rows, detailed=False))
        self.assertGreater(len(parts), 1)
        cards = []
        for part in parts:
            self.assertLessEqual(len(part.encode("utf-16-le")), 7600)
            html = limits_html(part)
            # Normalizar a sintaxe HTML dos atributos booleanos e quebras para validar o aninhamento em XML.
            xml = html.replace("<br>", "<br/>").replace("<table bordered striped>", "<table>")
            ElementTree.fromstring("<root>" + xml + "</root>")
            cards.extend(html.split("<hr/>")[1:])
        self.assertEqual(len(cards), len(rows))
        for i, card in enumerate(cards, 1):
            preview, expanded = card.split("<details>")
            for rendered in preview, expanded:
                self.assertIn(f"<b>{100-i}%</b>", rendered)
            self.assertTrue(expanded.endswith("</details>"))

    def test_other_states_and_pages(self):
        self.assertIn("🔴 Limite semanal esgotado", limit_card(self.status(80, 100), self.now))
        self.assertIn("Sem tempo útil", limit_card(self.status(target=1), self.now))
        self.assertIn("Disponibilidade não confirmada", limit_card(availability({}, self.now), self.now))
        card = limit_card(self.status(0), self.now)
        parts = list(pages([f"Conta {i}\nSessão de limites\n{card}" for i in range(20)]))
        self.assertGreater(len(parts), 1)
        self.assertEqual(sum(p.count(card) for p in parts), 20)
        for part in parts:
            self.assertLessEqual(len(part.encode("utf-16-le")), 7600)
            self.assertLessEqual(len(styled(part)["entities"]), 100)


class Native(unittest.IsolatedAsyncioTestCase):
    def test_table_headers_repeat_after_page_break_and_input_stays_literal(self):
        prompt = "<tg-button data='x'>não executar</tg-button>\n| A | B |\n|---|---|\n| 1 | 2 |"
        table = "Nome | Resultado\n:--- | ---:\n" + "".join(
            f"{i} | ✅ **ok** & <a>\n" for i in range(18))
        parts = list(body_pages([("Você", prompt), ("Codex", table)], 220))
        self.assertGreater(len(parts), 1)
        html = "".join(part.html for part in parts)
        self.assertEqual(html.count("<td>✅ <b>ok</b> &amp; &lt;a&gt;</td>"), 18)
        self.assertIn("&lt;tg-button", html)
        self.assertNotIn("<tg-button", html)
        for part in parts:
            self.assertIn("<table bordered striped>", part.html)
            self.assertIn("<th>Resultado</th>", part.html)
            self.assertEqual(part.html.count("<table "), part.html.count("</table>"))

    def test_table_wider_than_native_limit_preserves_all_columns(self):
        table = "|".join(f"H{i}" for i in range(21)) + "\n" + "|".join(["---"]*21) + "\n" + "|".join(["A"]*21)
        body, = body_pages([("Codex", table)])
        self.assertNotIn("<table", body.html)
        self.assertIn("H20 · A", body.text)

    def test_compact_heading_levels(self):
        text = "\n\n".join("#" * n + f" Título {n}" for n in range(1, 7))
        body, = body_pages([("Codex", text)])
        self.assertNotIn("<h1>", body.html)
        for n, level in enumerate((2, 3, 4, 5, 6, 6), 1):
            self.assertIn(f"<h{level}>Título {n}</h{level}>", body.html)
            self.assertIn(f"Título {n}", body.text)

    def test_headings_quotes_lists_and_code(self):
        text = "## Teste\n> **Nota**\n> linha\n- [x] feito\n- [ ] falta\n2. segundo\n~~~\n<h2>\n~~~\n"
        body, = body_pages([("Codex", text)])
        self.assertIn("<h3>Teste</h3>", body.html)
        self.assertIn("<blockquote><b>Nota</b><br>linha", body.html)
        self.assertIn('<ul><li><input type="checkbox" checked>feito</li>', body.html)
        self.assertIn('<ol><li value="2">segundo</li></ol>', body.html)
        self.assertIn("<pre>&lt;h2&gt;\n</pre>", body.html)

    def test_visible_renewal_and_warning_outside_details(self):
        from bot.telegram_rich import limits_html
        block = "👤 <Nome>\nSessão de limites\n" + limit_card(Limits().status(target=5), Limits.now)
        html = limits_html(block)
        self.assertIn("&lt;Nome&gt;", html)
        self.assertIn("Renova em", html.split("<details>")[0])
        self.assertIn("</p><br><p><b>📆 Semanal", html)
        self.assertIn("</p><br><p><b>Real</b>", html)
        self.assertIn("<th>No ritmo atual</th>", html)
        self.assertIn("<tr><td>5h</td>", html)
        self.assertIn("Metas acumuladas", html.split("</details>")[0])
        self.assertIn("⚠", html.split("</details>")[1])

    def test_account_cards_keep_labels_breaks_and_escape_values(self):
        from bot.telegram_rich import DIVIDER, content
        text = f"👤 Minhas contas\n📁 Exemplo\n\nTotal · 1\n\n{DIVIDER}\n\n" + (
            "✅ Exemplo & <b> · Pessoal\n📧 a&b@example.org\nConversas e limites\n\n"
            "🟢 Disponível\n5h · 75% disponível · renova em 2h\nSemanal · 50% disponível · renova em 2d")
        html = content(text)
        self.assertIn("<h4>✅ Exemplo &amp; &lt;b&gt; · Pessoal</h4>", html)
        self.assertIn("a&amp;b@example.org", html)
        self.assertIn("<td><b>75% disponível</b><br>renova em 2h</td>", html)
        self.assertIn("<td><b>50% disponível</b><br>renova em 2d</td>", html)
        self.assertNotIn("compact", html)

    def test_panel_separates_notices_and_preserves_literal_history(self):
        from bot.telegram_rich import content
        header = "💬 Exemplo\n\n👤 Conta · Pessoal\n\n⚠️ <aviso>\n\n"
        body, = body_pages([("Você", "📊 Saldo médio · <a> · &"), ("Codex", "**🧭 teste**")])
        html = content(header + body.text, body)
        self.assertIn("</p><br><blockquote>", html)
        self.assertIn("&lt;aviso&gt;", html)
        self.assertIn("📊 Saldo médio · &lt;a&gt; · &amp;", html)
        self.assertIn("<b>🧭 teste</b>", html)
        self.assertEqual(content("Aviso curto"), "")

    async def test_private_panel_falls_back_only_on_rejected_format(self):
        from unittest.mock import AsyncMock
        from telegram.ext import ExtBot
        from telegram.request import BaseRequest
        from telegram.error import BadRequest, TimedOut
        from bot.desktop_ui import send_panel
        request = AsyncMock(spec=BaseRequest)
        bot = ExtBot("123456:TEST", request=request)
        msg = dict(message_id=1, date=1, chat=dict(id=42, type="private"))
        text = "🔔 Aviso\n\n💬 <Exemplo>"
        request.post.side_effect = [BadRequest("Can't parse rich message"), msg]
        await send_panel(bot, text, chat_id=42, protect_content=True)
        first, second = request.post.await_args_list
        self.assertIn("&lt;Exemplo&gt;", first.kwargs["request_data"].json_parameters["rich_message"])
        fallback = second.kwargs["request_data"].json_parameters
        self.assertEqual(fallback["text"], text)
        self.assertEqual(fallback["protect_content"], "true")
        request.post.reset_mock()
        request.post.side_effect = TimedOut()
        with self.assertRaises(TimedOut):
            await send_panel(bot, text, chat_id=42, protect_content=True)
        request.post.assert_awaited_once()

    def test_command_spans_skip_body_preview_paths_and_foreign_bot(self):
        from bot.telegram_rich import content, payload
        from bot.desktop_ui import Body
        body = Body("Você\n/lock  /contas\nCodex\n/usage", (), "")
        text = "🔐 Confira /contas.\n\n" + body.text + "\n\nUse /atualizar."
        text += "\nhttps://example.org/usage C:/temp/model /modelo@outro /contas_xyz"
        text += "\n📝 Prévia da resposta\n/desparear"
        raw = text.encode("utf-16-le")
        entities = styled(text, body=body)["entities"]
        self.assertEqual([raw[e.offset*2:(e.offset+e.length)*2].decode("utf-16-le")
                          for e in entities if e.type == MessageEntity.BOT_COMMAND], ["/contas", "/atualizar"])
        self.assertFalse(content(text, body))
        self.assertTrue(payload(content("💬 /lock\n\n📁 Exemplo"))["skip_entity_detection"])
        self.assertTrue(payload(content("Histórico\n" + body.text, body))["skip_entity_detection"])

    async def test_bilingual_commands_in_send_edit_and_native_fallback(self):
        import json
        from unittest.mock import AsyncMock
        from telegram.ext import ExtBot
        from telegram.request import BaseRequest
        from telegram.error import BadRequest
        from bot.i18n import DESKTOP_COMMANDS, help_text
        from bot.desktop_ui import send_panel
        from bot.telegram_rich import content, edit_rich
        request = AsyncMock(spec=BaseRequest)
        bot = ExtBot("123456:TEST", request=request)
        msg = dict(message_id=13, date=1, chat=dict(id=42, type="private"))
        request.post.return_value = msg
        for lang, expected in (("pt", "/contas"), ("en", "/accounts")):
            text = help_text(DESKTOP_COMMANDS, lang)
            result = await send_panel(bot, text, chat_id=42, protect_content=True)
            await edit_rich(result, content(text))
            for call in request.post.await_args_list[-2:]:
                rich = json.loads(call.kwargs["request_data"].json_parameters["rich_message"])
                self.assertFalse(rich["skip_entity_detection"])
                self.assertIn(expected, rich["html"])
            request.post.side_effect = [BadRequest("Can't parse rich message"), msg]
            await send_panel(bot, text, chat_id=42, protect_content=True)
            params = request.post.await_args.kwargs["request_data"].json_parameters
            commands = [e for e in json.loads(params["entities"]) if e["type"] == "bot_command"]
            raw = text.encode("utf-16-le")
            self.assertIn(expected, [raw[e["offset"]*2:(e["offset"]+e["length"])*2].decode("utf-16-le")
                                     for e in commands])
            request.post.side_effect = None

    async def test_telegram_wire_format_and_errors(self):
        from unittest.mock import AsyncMock
        import json
        from telegram import Message, InlineKeyboardButton, InlineKeyboardMarkup
        from telegram.ext import ExtBot
        from telegram.request import BaseRequest
        from telegram.error import BadRequest, TimedOut
        from bot.telegram_rich import send_rich, edit_rich
        request = AsyncMock(spec=BaseRequest)
        bot = ExtBot("123456:TEST", request=request)
        msg = dict(message_id=13, date=1, chat=dict(id=-100111, type="supergroup"), message_thread_id=72)
        request.post.return_value = msg
        keys = InlineKeyboardMarkup([[InlineKeyboardButton("Voltar", callback_data="nav:home")]])
        html = "<h2>Relatório</h2>"
        result = await send_rich(bot, html, chat_id=-100111, message_thread_id=72,
                                 protect_content=True, reply_markup=keys)
        self.assertIsInstance(result, Message)
        self.assertEqual(result.message_thread_id, 72)
        call = request.post.await_args.kwargs
        self.assertTrue(call["url"].endswith("/sendRichMessage"))
        payload = call["request_data"].json_parameters
        self.assertEqual(json.loads(payload["rich_message"]), {"html": html, "skip_entity_detection": True})
        self.assertEqual(payload["protect_content"], "true")
        self.assertEqual(payload["message_thread_id"], "72")
        self.assertIn("nav:home", payload["reply_markup"])
        await edit_rich(result, html, keys)
        call = request.post.await_args.kwargs
        self.assertTrue(call["url"].endswith("/editMessageText"))
        payload = call["request_data"].json_parameters
        self.assertNotIn("text", payload)
        self.assertEqual(json.loads(payload["rich_message"]), {"html": html, "skip_entity_detection": True})
        self.assertEqual(payload["message_id"], "13")
        request.post.side_effect = BadRequest("Can't parse rich message")
        self.assertIsNone(await send_rich(bot, html, chat_id=42))
        self.assertIsNone(await edit_rich(result, html))
        for err in (TimedOut(), BadRequest("Chat not found")):
            request.post.reset_mock()
            request.post.side_effect = err
            with self.assertRaises(type(err)):
                await send_rich(bot, html, chat_id=42)
            request.post.assert_awaited_once()
