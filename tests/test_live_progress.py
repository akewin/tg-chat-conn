import asyncio
import os
from pathlib import Path
import tempfile
from uuid import uuid4
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

from telegram.error import RetryAfter
from bot.desktop import receive_reply
from bot.desktop_ui import styled
from bot.live_progress import frame, follow, receipt, refresh
from bot.telegram_rich import content
from core import security
from core.conversation_rpc import ConversationRPC
from core.desktop_rpc import DesktopError
from core.live_progress import LiveProgress, safe_section
from core.prompt_usage import Meter
from test_prompt_usage import usage


def item(kind, id="r", **fields):
    return dict(item=dict(type=kind, id=id, **fields))


def part(text, index=0):
    return dict(itemId="r", summaryIndex=index, delta=text)


class Live(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.meter = Meter("client", "chat", ("sample", "high"))
        self.live = self.meter.progress = LiveProgress(True)
        self.route = NS(scope="scope", tag="tag", title="Estúdio · Business")
        self.service = NS(gate=Mock(), _check=Mock(), session="seat", _executor=NS(meter=self.meter))
        self.view = NS(thread_id="chat", stamp=("tag", "seat"))
        self.message = NS(chat_id=42, has_protected_content=True, edit_text=AsyncMock(), reply_text=AsyncMock())
        self.topic = NS(tid="chat", chat=-42, guard=AsyncMock(), bot=AsyncMock(), forum=Mock())
        self.settings = self.enterContext(patch("bot.live_progress.preferences", return_value={}))
        self.enterContext(patch("bot.live_progress.copy_allowed", return_value=False))

    async def test_confirmed_thread_turn_and_public_event_only(self):
        rpc = ConversationRPC(None)
        rpc.bound = "chat"
        rpc.meter = self.meter
        rpc.ready = rpc.request_summary = True
        rpc._request = AsyncMock(return_value={"turn": {"id": "ok"}})
        await rpc.start_turn("chat", "c3c25d1c-a9a0-48f9-b851-a2e3ea107517", "pedido")

        def event(method, data, tid="chat", turn="ok"):
            return dict(method=method, params=dict(data, threadId=tid, turnId=turn))

        delta = "item/reasoning/summaryTextDelta"
        rpc._receive = AsyncMock(side_effect=[
            event("item/started", item("reasoning")),
            event(delta, part("fora"), "outro"),
            event(delta, part("fora"), turn="outro"),
            event(delta, dict(part("fora"), itemId="outro")),
            event("item/reasoning/textDelta", part("interno")),
            event(delta, part("Verificando ")), event(delta, part("as opções.")),
            event("item/reasoning/summaryPartAdded", dict(itemId="r", summaryIndex=1)),
            event("item/started", item("mcpToolCall", "m", server="telecode", tool="project",
                                       arguments=dict(op="read", path="oculto"))),
            event("item/commandExecution/outputDelta", part("saída privada")),
            event("thread/tokenUsage/updated", dict(tokenUsage=usage(100, 30))),
            dict(method="turn/completed", params=dict(threadId="chat", turn=dict(id="ok", status="completed")))])
        self.assertEqual(await rpc.completed("ok"), "completed")
        self.assertEqual(rpc._request.call_args.args[1]["summary"], "auto")
        self.assertEqual(self.live.summary, "Verificando as opções.")
        text, _ = frame(self.meter, True)
        self.assertIn("Lendo arquivo", text)
        self.assertIn("30 tokens", text)
        self.assertNotIn("oculto", text)
        self.assertNotIn("privada", text)
        self.meter.publish(True)
        self.assertIsNone(self.meter.progress)
        self.assertEqual(self.live.summary, "")
        self.assertNotIn("Verificando", self.meter.text())

    @unittest.skipUnless(os.getenv("TELECODEAI_CODEX_INTEGRATION") == "1", "Codex local e loopback")
    async def test_local_app_server_public_summary(self):
        from test_codex_queue_integration import offline_app, serve_model
        calls = []
        sample = "Comparando as alternativas."
        http, port = await serve_model(calls, public_summary=sample)
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "config.toml").write_text(
                'model="gpt-5.4"\nmodel_provider="localtest"\nsandbox_mode="read-only"\n'
                '[model_providers.localtest]\nname="Test"\nwire_api="responses"\n'
                f'base_url="http://127.0.0.1:{port}/v1"\nrequest_max_retries=0\nstream_max_retries=0\n',
                encoding="utf-8")
            async with http, offline_app(home) as app:
                thread = (await app.call("thread/start", {"cwd": str(home)}))["thread"]
                rpc = ConversationRPC(None)
                rpc.bound = self.meter.tid = thread["id"]
                rpc.meter = self.meter
                rpc.ready = rpc.request_summary = True
                rpc._request, rpc._receive = app.call, app.wait_for
                turn = await rpc.start_turn(rpc.bound, str(uuid4()), "teste")
                self.assertEqual(await rpc.completed(turn), "completed")
                self.assertEqual(self.live.summary, sample)
                self.assertEqual(len(calls), 1)
                self.assertIn("130 tokens", frame(self.meter, True)[0])

    def test_animated_steps_and_static_receipt(self):
        from bot.activity_icons import ICONS, GEAR
        from bot.live_progress import started
        for kind, icon in (("reasoning", "🧠"), ("webSearch", "🔎"), ("agentMessage", "✍️"),
                           ("commandExecution", GEAR), ("mcpToolCall", GEAR)):
            self.live.event("item/started", item(kind))
            text, body = frame(self.meter, False, account="Estúdio")
            self.assertIn(f'<tg-emoji emoji-id="{ICONS[icon]}">{icon}</tg-emoji>', body.html)
            self.assertTrue(text.startswith(icon + " "))
            self.assertEqual(body.html.count("<tg-emoji "), 1)
            self.assertNotIn("tg-emoji", text)
            self.live.event("item/completed", item(kind))
        self.live.waiting = "Aguardando aprovação no PC"
        self.assertIn(">✋</tg-emoji> Aguardando aprovação no PC", frame(self.meter, False)[1].html)
        self.assertNotIn("tg-emoji", receipt(self.meter)[1].html)
        for topic in (False, True):
            text, body = started("Oficina & Cia", topic=topic)
            self.assertIn(">⚙️</tg-emoji>", body.html)
            self.assertIn("Oficina &amp; Cia", body.html)
            from bot.telegram_rich import content, payload
            from bot.desktop_ui import styled
            self.assertFalse(payload(content(text, body))["skip_entity_detection"])
            command, = (e for e in styled(text, body=body)["entities"] if e.type == "bot_command")
            self.assertEqual(text.encode("utf-16-le")[2*command.offset:2*(command.offset+command.length)]
                             .decode("utf-16-le"), "/status")
            self.assertNotIn("tg-emoji", text)

    async def test_custom_emoji_rejection_falls_back_once_but_timeout_does_not(self):
        from telegram import Bot
        from telegram.error import BadRequest, TimedOut
        from bot.telegram_rich import edit_rich_at, send_rich
        bot = Mock(spec=Bot)
        html = frame(self.meter, False)[1].html
        bot.edit_message_text = AsyncMock(side_effect=BadRequest("CUSTOM_EMOJI_INVALID"))
        bot.do_api_request = AsyncMock(side_effect=BadRequest("PREMIUM_ACCOUNT_REQUIRED"))
        self.assertIsNone(await edit_rich_at(bot, 42, 1, html))
        self.assertIsNone(await send_rich(bot, html, chat_id=42))
        bot.edit_message_text.assert_awaited_once()
        bot.do_api_request.assert_awaited_once()
        for error in (TimedOut(), BadRequest("chat not found")):
            bot.do_api_request.side_effect = error
            with self.assertRaises(type(error)):
                await send_rich(bot, html, chat_id=42)

    def test_filter_and_partial_credentials_never_rendered(self):
        self.live.event("item/started", item("reasoning"))
        self.live.event("item/reasoning/summaryTextDelta", part("Examinando a sen"))
        text, body = frame(self.meter, True)
        self.assertNotIn("Examinando", text + body.html)
        self.assertNotIn("<details>", body.html)
        self.live.event("item/reasoning/summaryTextDelta", part("ha do serviço"))
        self.live.event("item/completed", item("reasoning", content=["interno"]))
        text, body = frame(self.meter, True)
        self.assertNotIn("senha", text + body.html)
        self.assertNotIn("interno", text + body.html)
        self.assertNotIn("<details>", body.html)
        for value in ["a@b.test", "Arquivo C:\\dados", "ver /home/dados", "git status", "key=abc",
                      "sk-123456789", "valor\u202e", "a"*2050, "🔑 PASSWORD", "<b>link</b>", "dados.env"]:
            self.assertEqual(safe_section(value), "", value)
        self.live.event("item/started", item("reasoning"))
        self.live.event("item/completed", item("reasoning", summary=["Seção anterior", "Etapa final."],
                                                content=["oculto"]))
        self.assertEqual(self.live.summary, "Etapa final.")
        hidden = LiveProgress(False)
        hidden.event("item/started", item("reasoning"))
        hidden.event("item/completed", item("reasoning", summary=["Não publicar"]))
        self.assertEqual(hidden.summary, "")

    async def test_private_rich_and_fallback_offsets(self):
        self.live.summary = "Analisando 🧩 A & B."
        text, body = frame(self.meter, True)
        self.assertIn("Aguardando medição", text)
        self.assertIn("<details><summary>", content(text, body))
        self.assertIn("<i>Analisando 🧩 A &amp; B.</i>", content(text, body))
        entities = styled(text, body=body)["entities"]
        for kind in ("expandable_blockquote", "italic"):
            mark = next(e for e in entities if e.type == kind)
            self.assertEqual(text.encode("utf-16-le")[2*mark.offset:2*(mark.offset+mark.length)].decode("utf-16-le"),
                             self.live.summary)
        args = self.service, 42, self.route, self.view, self.meter, self.message, None, False
        with patch("bot.live_progress.edit_rich", AsyncMock(return_value=True)):
            await refresh(*args, "")
            self.message.edit_text.assert_not_called()
        with patch("bot.live_progress.time.monotonic", return_value=self.meter.started+35):
            previous = await refresh(*args, "")
            await refresh(*args, previous)
        self.message.edit_text.assert_awaited_once()
        self.message.reply_text.assert_not_called()
        self.assertIn("00:30", previous)
        with patch.object(security, "policy", security.Policy(1)):
            self.assertNotIn(self.live.summary, await refresh(*args, ""))
        self.settings.return_value = {"live_summaries": False}
        self.assertNotIn(self.live.summary, await refresh(*args, ""))
        self.settings.return_value = {"monitor": False}
        self.assertIsNone(await refresh(*args, ""))

    async def test_live_account_is_the_confirmed_route_even_if_selection_changes(self):
        self.service.route = NS(title="Outra · Pessoal")
        self.settings.return_value = {"live_summaries": False}
        self.route.title = "A & B · Business"
        args = self.service, 42, self.route, self.view, self.meter, self.message, None, False
        with patch("bot.live_progress.edit_rich", AsyncMock(return_value=True)) as send:
            text = await refresh(*args, "")
        html = send.await_args.args[1]
        self.assertEqual(text.splitlines()[1], "👤 A & B · Business")
        self.assertIn("<br>👤 A &amp; B · Business</p>", html)
        self.assertNotIn("Outra", text + html)
        self.meter.update(usage(12000, 12000))
        self.route.title = "Conta 2 · Pessoal"
        updated = await refresh(*args, text)
        self.assertIn("👤 Conta 2 · Pessoal", updated.split("⚡")[0])

    async def test_topic_fallback_checks_membership_and_protection_again(self):
        args = self.service, 42, self.route, self.view, self.meter, 123, self.topic
        self.topic.forum.protect.return_value = True
        self.assertIsNone(await refresh(*args, False, ""))
        self.topic.guard.side_effect = [None, DesktopError("revogado")]
        with self.assertRaises(DesktopError):
            await refresh(*args, True, "")
        self.topic.bot.edit_message_text.assert_not_called()
        self.topic.guard.side_effect = None
        await refresh(*args, True, "")
        sent = self.topic.bot.edit_message_text.await_args.kwargs
        self.assertEqual((sent["message_id"], sent["chat_id"]), (123, -42))
        self.assertEqual(sent["text"].splitlines()[1], "👤 Estúdio · Business")
        self.topic.tid = "outro"
        self.assertIsNone(await refresh(*args, True, ""))
        self.topic.bot.edit_message_text.assert_awaited_once()

    def test_token_details_and_filtered_summary_have_separate_entities(self):
        self.live.summary = "Conferindo 🧩 A & B."
        self.live.recent = ["Lendo arquivo", "Pesquisando no projeto"]
        self.live.active["w"] = ("webSearch", "Pesquisando na web")
        self.meter.update(usage(15200, 15200))
        text, body = frame(self.meter, True)
        html = content(text, body)
        self.assertIn(">🔎</tg-emoji> Pesquisando na web", html)
        self.assertEqual(html.count("<details>"), 2)
        self.assertIn("<summary>⚡ 15.200 tokens</summary>", html)
        self.assertIn("<footer>sample · Alto<br>Antes · ", html)
        self.assertNotIn("<h3>", html)
        entities = styled(text, body=body)["entities"]
        def fragment(e):
            return text.encode("utf-16-le")[2*e.offset:2*(e.offset+e.length)].decode("utf-16-le")
        first, second = [fragment(e) for e in entities if e.type == "expandable_blockquote"]
        self.assertEqual(first, self.live.summary)
        self.assertTrue(second.startswith("Entrada · 15.198\n↳ Em cache · 1"))
        self.assertIn("Saída · 2\n↳ Raciocínio · 1", second)
        self.assertIn("Contexto da última chamada", second)
        hidden, card = frame(self.meter, False)
        self.assertNotIn("Conferindo", hidden + card.html)
        self.assertEqual(card.html.count("<details>"), 1)

    def test_receipt_keeps_warnings_outside_and_discards_live_text(self):
        self.live.summary = "Trecho transitório."
        self.meter.update(usage(1000000, 1000000))
        self.meter.update(None)
        self.meter.delta = 1.5
        self.meter.publish(True)
        text, body = receipt(self.meter, note="Confira /status.")
        self.assertIn("1.000.000 tokens · parcial", body.html)
        self.assertIn("≈1,5 pp", body.html)
        self.assertNotIn("Trecho transitório", text + body.html)
        self.assertNotIn("Resumo do Codex", text)
        self.assertIn("Consumo alto", body.html.split("</details>")[-1])
        self.assertIn("Confira /status.", body.html.split("</details>")[-1])
        self.assertEqual(receipt(None, "Falha", "Tente /status."), ("Falha\n\nTente /status.", None))

    async def test_private_completion_with_tokens_and_failure_without_answer(self):
        self.meter.update(usage(12000, 12000))
        self.meter.publish(True)
        self.service.gate.paired_user_id.return_value = 42
        self.service.status = AsyncMock(return_value=("failed", None))
        with patch("bot.desktop.asyncio.sleep", new=AsyncMock()), patch("bot.desktop.copy_allowed", return_value=False):
            await receive_reply(self.service, 42, "chat", "client", self.message)
        args = self.message.edit_text.await_args
        self.assertIn("falhou", args.args[0])
        self.assertTrue(args.args[0].startswith("⚠️"))
        self.assertNotIn("⚙", args.args[0])
        self.assertIn("12.000 tokens", args.args[0])
        self.assertTrue(any(e.type == "expandable_blockquote" for e in args.kwargs["entities"]))
        self.message.reply_text.assert_not_called()

    async def test_public_section_changes_edit_same_message_without_partial_deltas(self):
        args = self.service, 42, self.route, self.view, self.meter, self.message, None, False
        self.live.event("item/started", item("reasoning"))
        with patch("bot.live_progress.time.monotonic", return_value=self.meter.started+36):
            previous = await refresh(*args, "")
            self.live.event("item/reasoning/summaryTextDelta", part("Seção segura."))
            self.assertEqual(await refresh(*args, previous), previous)
            self.message.edit_text.assert_awaited_once()
            self.live.event("item/reasoning/summaryPartAdded", dict(itemId="r", summaryIndex=1))
            updated = await refresh(*args, previous)
            self.assertIn("Seção segura.", updated)
            self.live.event("item/reasoning/summaryTextDelta", part("Segunda etapa.", 1))
            self.live.event("item/completed", item("reasoning"))
            updated = await refresh(*args, updated)
            self.assertNotIn("Seção segura.", updated)
            self.assertIn("Segunda etapa.", updated)
            self.meter.update(usage(1100, 1100))
            updated = await refresh(*args, updated)
            self.assertIn("1.100 tokens", updated)
            self.assertEqual(self.message.edit_text.await_count, 4)
            self.message.reply_text.assert_not_called()

    async def test_flood_control_and_error_never_cancel_the_worker(self):
        worker = asyncio.get_running_loop().create_future()
        args = self.service, "client", worker, 42, self.route, self.view, self.message
        try:
            with patch("bot.live_progress.asyncio.wait", AsyncMock(side_effect=[(set(), {}), ({worker}, {})])) as wait:
                with patch("bot.live_progress.refresh", AsyncMock(side_effect=RetryAfter(12))):
                    await follow(*args)
                self.assertEqual([c.kwargs["timeout"] for c in wait.await_args_list], [3, 12])
            with patch("bot.live_progress.asyncio.wait", AsyncMock(return_value=(set(), {}))):
                with patch("bot.live_progress.refresh", AsyncMock(side_effect=TimeoutError)):
                    await follow(*args)
                self.assertFalse(worker.cancelled())
        finally:
            worker.cancel()

    async def test_protected_delivery_ends_preview_and_answers_separately(self):
        self.meter.publish(True)
        self.service.status = AsyncMock(return_value=("completed", "Resposta definitiva"))
        self.service.gate.paired_user_id.return_value = 42
        with patch("bot.desktop.asyncio.sleep", new=AsyncMock()), patch("bot.desktop.copy_allowed", return_value=False):
            await receive_reply(self.service, 42, "chat", "client", self.message)
        self.assertIn("Medição encerrada", self.message.edit_text.await_args.args[0])
        self.assertIn("Resposta definitiva", self.message.reply_text.await_args.args[0])
        self.assertTrue(self.message.reply_text.await_args.kwargs["protect_content"])
