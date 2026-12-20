"""App Server real com uma sessão temporária e modelo restrito ao loopback."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock

from core.project_channel import Channel, options
from core.usage_rpc import clean_environment
from test_codex_queue_integration import CLI, OfflineApp, serve_model, offline_app


@unittest.skipUnless(os.environ.get("TELECODEAI_CODEX_INTEGRATION") == "1", "requer Codex local e loopback")
class ProjectIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_mcp_only_on_original_resume(self):
        calls = []

        def reply(n, message):
            if n == 2:
                return dict(type="function_call", namespace="mcp__telecode", name="project",
                            arguments=json.dumps(dict(op="read", path="example.py")), call_id="call_1",id="fc_1")
            return message

        http, port = await serve_model(calls, reply=reply)
        await self.enterAsyncContext(http)
        root = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        (root/"config.toml").write_text('model="gpt-5.4"\nmodel_provider="localtest"\n'
            'sandbox_mode="read-only"\n[model_providers.localtest]\nname="Test"\nwire_api="responses"\n'
            f'base_url="http://127.0.0.1:{port}/v1"\n',encoding="utf8")
        async with offline_app(root) as first:
            tid = (await first.call("thread/start", {"cwd":str(root)}))["thread"]["id"]
            await first.call("turn/start",dict(threadId=tid,input=[dict(type="text",text="original-projeto")]))
            await first.wait_for(method="turn/completed")
        handler = AsyncMock(return_value="resultado-do-projeto")
        async with Channel(handler) as channel:
            cmd = [str(CLI),"app-server","--stdio","-c","features.shell_tool=false",
                   "-c","features.apps=false","-c",'web_search="disabled"']
            env = dict(clean_environment(), CODEX_HOME=str(root), CODEX_SQLITE_HOME=str(root))
            options(cmd, env, channel.port, channel.key, level=3)
            self.assertNotIn(channel.key, repr(cmd))
            proc = await asyncio.create_subprocess_exec(*cmd,env=env,cwd=root,stdin=-1,stdout=-1,
                                                       stderr=asyncio.subprocess.DEVNULL, limit=8000000)
            try:
                client = OfflineApp(proc)
                await client.call("initialize",{"clientInfo":{"name":"test","version":"1"},
                                                "capabilities":{"experimentalApi":True}})
                await client.send({"method":"initialized"})
                result = await client.call("thread/resume",dict(threadId=tid, excludeTurns=True, cwd=str(root),
                                                               sandbox="read-only",approvalPolicy="on-request"))
                self.assertEqual(result["thread"]["id"],tid)
                status = await client.call("mcpServerStatus/list",{})
                self.assertEqual([r["name"] for r in status["data"]], ["telecode"])
                await client.call("turn/start",dict(threadId=tid,input=[dict(type="text",text="teste")],environments=[]))
                done = await client.wait_for(method="turn/completed")
                self.assertEqual(done["params"]["turn"]["status"],"completed")
                handler.assert_awaited_once_with(dict(op="read",path="example.py"))
                self.assertEqual(calls[-1].count(b"original-projeto"), 1)
                self.assertEqual(len(calls), 3)
                self.assertIn(b"edits", json.dumps(json.loads(calls[-1])["tools"]).encode())
                self.assertIn(b"resultado-do-projeto",calls[-1])
                self.assertNotIn(channel.key.encode(),b"".join(calls))
            finally:
                if proc.returncode is None:
                    proc.terminate()
                await proc.communicate()
