"""Canal efêmero para uma única execução. A autorização permanece no processo do bot."""
import asyncio
import json
from pathlib import Path
import secrets
import sys

from core.project_access import EditError


def options(command, env, port, key, level=1):
    env.update(TC_PORT=str(port), TC_KEY=key, TC_LEVEL=str(level))
    script = Path(__file__).with_name("project_mcp.py").resolve(strict=True)
    command.extend(["-c", "mcp_servers={telecode={command=" + json.dumps(sys.executable, ensure_ascii=False)
                    + ',args=["-I","-S","-B","-X","utf8",' + json.dumps(str(script), ensure_ascii=False)
                    + '],env_vars=["TC_PORT","TC_KEY","TC_LEVEL"],required=true,tool_timeout_sec=2550,'
                      'default_tools_approval_mode="approve"}}',
                    "-c", "features.hooks=false", "-c", "features.plugins=false",
                    "-c", "features.multi_agent=false", "-c", "features.unified_exec=false",
                    "-c", "features.in_app_browser=false", "-c", "notify=[]"])


class Channel:
    def __init__(self, handler):
        self.handler = handler
        self.key = secrets.token_hex(32)
        self.tasks = set()
        self.lock = asyncio.Lock()

    async def __aenter__(self):
        self.server = await asyncio.start_server(self.accept, "127.0.0.1", 0, limit=262144)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *args):
        self.server.close()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        await self.server.wait_closed()

    async def accept(self, reader, writer):
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            key, args = json.loads(await asyncio.wait_for(reader.readline(), 3))
            if not secrets.compare_digest(self.key, key) or self.lock.locked():
                return
            async with self.lock:
                try:
                    # Transporte inclui duas revisões, janela de renovação e execução.
                    # Cada aprovação e processo tem um limite menor no executor.
                    async with asyncio.timeout(2520 if args.get("op") in ("commit", "check") else 330):
                        result = True, await self.handler(args)
                except EditError as exc:
                    result = False, str(exc)
                except Exception:
                    result = False, "Operação não confirmada. Acesso restrito ou falha na execução."
                writer.write(json.dumps(result).encode() + b"\n")
                await writer.drain()
        except (ValueError, TypeError, OSError, TimeoutError):
            pass
        finally:
            writer.close()
            self.tasks.discard(task)
