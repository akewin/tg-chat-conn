"""A CLI pode pedir uma única retomada e exatamente o texto confirmado."""
from contextlib import asynccontextmanager
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from aiohttp import web
import test_conversation_accounts as fixtures
from core.account_desktop import PreparationError
from core.conversation_rpc import ConversationRPC, conversation_connection
from core.desktop_rpc import DesktopError
from core.managed_cli import Client, managed_cli, validate_request


class Protocol(unittest.IsolatedAsyncioTestCase):
    def test_tool_restrictions_do_not_set_the_conversation_effort(self):
        from core.cycle_rpc import restrict_tools
        cmd = []
        restrict_tools(cmd)
        self.assertIn("features.shell_tool=false", cmd)
        self.assertIn("mcp_servers={}", cmd)
        self.assertFalse(any(v.startswith(("model", "service_tier=")) for v in cmd))

    def test_only_the_authorized_turn_and_original_thread(self):
        tid = str(uuid4())
        text = "  mensagem original\ncom acentuação  "
        for method, values in [
            ("thread/resume", dict(threadId=tid, excludeTurns=True, path=None)),
            ("turn/start", dict(threadId=tid, turnTrigger="exec",
                                input=[dict(type="text", text=text, text_elements=[])])),
        ]:
            packet = dict(method=method, id=42, params=values)
            self.assertEqual(validate_request(packet, method, tid, text), 42)
            for change in (dict(threadId=str(uuid4())), dict(path="another"),
                           dict(history=[]), dict(cwd="other"), dict(sandbox="danger-full-access"),
                           dict(model="other"), dict(clientUserMessageId=str(uuid4())),
                           dict(input=[dict(type="text", text=text.strip(), text_elements=[])]),
                           dict(input=[dict(type="text", text=text, text_elements=[{}])]),
                           dict(input=[dict(type="image", url="another")])):
                with self.subTest(method=method, fields=list(change)), self.assertRaises(DesktopError):
                    validate_request(dict(packet, params=values | change), method, tid, text)
            for other in ("thread/fork", "thread/archive", "thread/queue/add", "command/exec"):
                with self.assertRaises(DesktopError):
                    validate_request(dict(packet, method=other), method, tid, text)

    async def test_private_connection_rejects_wrong_peer_browser_and_reuse(self):
        client = Client(str(uuid4()))
        header = {"Authorization": "Bearer " + client.key}

        async def attempt(remote="127.0.0.1", headers=header):
            await client.accept(SimpleNamespace(remote=remote, headers=headers))

        for kwargs in (dict(remote="192.0.2.1"), dict(headers={}), dict(headers={"Authorization": "wrong"}),
                       dict(headers=header | {"Origin": "https://example.test"})):
            with self.assertRaises(web.HTTPForbidden):
                await attempt(**kwargs)
        self.assertFalse(client.claimed)
        client.stop.set()
        with patch("core.managed_cli.web.WebSocketResponse", return_value=AsyncMock()):
            await attempt()
            with self.assertRaises(web.HTTPForbidden):
                await attempt()

    async def test_unknown_binary_cannot_launch(self):
        with (patch("core.managed_cli._validated_build", return_value=None),
              patch("core.managed_cli.asyncio.create_subprocess_exec") as spawn):
            with self.assertRaises(DesktopError):
                async with managed_cli("other.exe", str(uuid4()), "text"):
                    self.fail()
            spawn.assert_not_called()

    async def test_cli_disconnect_after_submission_preserves_receipt_and_terminal_event(self):
        tid, turn, receipt = (str(uuid4()) for _ in range(3))
        client = Client(tid)
        client.seq = 2
        client.ws = AsyncMock()
        client.ws.send_json.side_effect = ConnectionResetError()
        rpc = ConversationRPC(None)
        rpc.bound, rpc.ready, rpc.cli = tid, True, client
        rpc.turn_options = {"model": "sample", "effort": "low"}
        rpc._request = AsyncMock(return_value={"turn": {"id": turn}})
        rpc._receive = AsyncMock(return_value=dict(method="turn/completed", params=dict(
            threadId=tid, turn=dict(id=turn, status="completed"))))
        self.assertEqual(await rpc.start_turn(tid, receipt, "test"), turn)
        self.assertEqual(await rpc.completed(turn), "completed")
        await client.finish(rpc, rpc.terminal_event)
        with self.assertRaises(DesktopError):
            await rpc.start_turn(tid, receipt, "test")
        rpc._request.assert_awaited_once_with("turn/start", {
            "threadId": tid, "clientUserMessageId": receipt, "turnTrigger": "exec",
            "input": [{"type": "text", "text": "test"}], "environments": [],
            "model": "sample", "effort": "low",
        })


class Routing(unittest.IsolatedAsyncioTestCase):
    channel = fixtures.Accounts.channel
    prepare = fixtures.Accounts.prepare

    async def asyncSetUp(self):
        await fixtures.Accounts.asyncSetUp(self)
        self.view = await self.prepare()
        self.service.worker = conversation_connection

    async def test_preparation_failure_does_not_fall_back_or_leave_receipt(self):
        self.b.cli_executable = "cli.exe"
        cli = MagicMock()
        cli.resume = AsyncMock(side_effect=DesktopError("CLI indisponível"))

        @asynccontextmanager
        async def disposable(*args):
            yield cli

        with (patch.object(self.service, "_channel", return_value=self.channel("2" * 32)) as channel,
              patch("core.managed_cli.managed_cli", disposable)):
            with self.assertRaises(PreparationError):
                await self.service.send(42, self.view, "test")
            channel.assert_called_once_with(self.service.route, managed=True)
        cli.resume.assert_awaited_once()
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()
        self.assertFalse(self.service.outbox.busy())
        self.proxy.assert_not_called()

    async def test_project_tools_use_server_instead_of_noninteractive_cli(self):
        for level in (1, 2):
            with (patch("core.project_access.mode", return_value=level),
                  patch("core.project_channel.Channel") as channel,
                  patch.object(self.service, "_channel", return_value=self.channel("2" * 32)) as connect):
                async with self.service._turn_channel(42, self.service.route, self.view, AsyncMock(), str(uuid4())) as (_, run):
                    self.assertEqual(run.level, level)
                    connect.assert_called_once_with(self.service.route, channel.return_value.__aenter__.return_value)
