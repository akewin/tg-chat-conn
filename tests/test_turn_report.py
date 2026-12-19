import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from bot.live_progress import receipt
from bot.turn_report import Delivery


class Report(unittest.TestCase):
    def test_wait_and_cache_are_not_added_to_processing(self):
        delivery = Delivery("DIE-B", time.monotonic() - 66)
        meter = SimpleNamespace(previous=True, live=False, total=[143854,143839,143810,15,0],
                                window=30, delta=0, elapsed=3, finished=True, partial=False,
                                pair=("gpt-test", "high"))
        text, body = receipt(meter, "✅ Resposta recebida", delivery.report("STARTX-B"))
        for fragment in ("143.854 tokens", "Em cache · 143.810 (99,98%)", "Sem cache · 29",
                         "▰▰▰▱▱▱▱▱▱▱", "sem variação detectável", "Conta usada · STARTX-B",
                         "DIE-B → STARTX-B", "00:03", "Espera total · 1min 06s"):
            self.assertIn(fragment, text)
            self.assertIn(fragment, body.html)
        self.assertNotIn("Troca automática", delivery.report("DIE-B"))


class Reply(unittest.IsolatedAsyncioTestCase):
    async def test_completed_reply_is_immediate_and_reports_the_executing_account_without_meter(self):
        from bot.desktop import receive_reply
        service = MagicMock()
        service.gate.paired_user_id.return_value = 42
        service.route.title = "Outra"
        service.status = AsyncMock(return_value=("completed", "Boa noite"))
        message = SimpleNamespace(has_protected_content=True, reply_text=AsyncMock())
        with (patch("bot.desktop.asyncio.sleep", new=AsyncMock()) as pause,
              patch("bot.prompt_panel.meter_for", return_value=None),
              patch("bot.desktop.copy_allowed", return_value=False),
              patch("bot.desktop.reply_rich", new=AsyncMock(return_value=False)),
              patch("bot.desktop.edit", new=AsyncMock()) as edit):
            await receive_reply(service, 42, "chat", "client", message, Delivery("Antes"), "Usada")
        pause.assert_not_awaited()
        service.status.assert_awaited_once_with(42, "chat", "client")
        receipt_text = edit.await_args.args[1]
        self.assertIn("Conta usada · Usada", receipt_text)
        self.assertIn("Antes → Usada", receipt_text)
        self.assertIn("Espera total", receipt_text)
        self.assertNotIn("Outra", receipt_text)
        self.assertNotIn("/refresh", receipt_text)
        self.assertNotIn("/atualizar", receipt_text)
        message.reply_text.assert_awaited_once()
        self.assertTrue(message.reply_text.await_args.kwargs["protect_content"])
